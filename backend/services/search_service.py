# -*- coding: utf-8 -*-
"""知识检索服务：索引同步 + 原文全文检索。

Must 清单第 4、5 条。检索对象是医案原文（content），不是分类标签，
这是本课题区别于"体质辨识"的关键。
"""
import html
from datetime import datetime

import config
import db
import es_client

HIGHLIGHT_FIELDS = {
    "title": {"number_of_fragments": 0},
    "content": {"fragment_size": 80, "number_of_fragments": 1, "no_match_size": 100},
    # 命中在医家/证型上时也要标出来，否则用户搜"张仲景"看到 5 条结果一条都没标红，会以为搜错了
    "physician.text": {"number_of_fragments": 0},
    "physician.ngram": {"number_of_fragments": 0},
    "syndrome.text": {"number_of_fragments": 0},
}

# 检索字段与权重。title 最高；医家/证型次之（检索页要能按人按证找医案）；
# category / dynasty 是 keyword，放在这里是为了让"内科""宋"这种直接输入也能命中，
# 不必强迫用户一定去点左侧筛选。
# physician.ngram 权重略低于 physician.text：完整人名命中排在前，部分人名（"仲景"）也能兜住
SEARCH_FIELDS = [
    "title^3",
    "physician.text^2",
    "physician.ngram^1.5",
    "syndrome.text^2",
    "content",
    "source.text",
    "category",
    "dynasty",
]

# 高亮标记用私用区字符（U+E000/E001），不用 <em> 直接拼。
# 原因：ES 返回的片段 = 医案原文 + 我们的标记，而原文是用户录入的，
# 拿 <em> 当标记就等于让原文里的标签也变成真标签，等于开了个 XSS 口子。
# 注意别用 \u0001 这类控制字符：Lucene 内部自己也在用它，
# 实测命中词在字段开头时 ES 会把开头的 \u0001 吃掉，拼出来变成 "肝</em>"。
HL_OPEN = "\ue000"
HL_CLOSE = "\ue001"

SOURCE_LABEL = {"mysql": "MySQL", "json": "JSON 种子"}


def _safe_highlight(fragment):
    """把 ES 的高亮片段变成"只有 <em> 是标签"的安全 HTML。

    先整段 html.escape，再把 \uE000/\uE001 标记换回真正的 <em>。
    escape 不会动这两个私用区字符，所以标记能原样找回来。
    """
    if not fragment:
        return fragment
    return (html.escape(fragment, quote=False)
            .replace(HL_OPEN, '<em class="hl">')
            .replace(HL_CLOSE, "</em>"))


def _mark_substring(text, q):
    """转义整段文本后，把检索词逐个子串标成 <em class="hl">（ngram 兜底高亮用）。"""
    safe = html.escape(text or "", quote=False)
    for word in (q or "").split():
        if word and word in safe:
            safe = safe.replace(html.escape(word, quote=False),
                                '<em class="hl">' + html.escape(word, quote=False) + "</em>")
    return safe


def _to_doc(row):
    """MySQL 行 → ES 文档。

    两处必须处理：
    1. created_at 是 datetime 对象，mapping 里 date 字段只认字符串，
       不转就会整批 mapper_parsing_exception
    2. 空字段是 None，统一成 ""，跟 JSON 种子的结构一致，前端少一层判空
    """
    doc = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            doc[k] = v.strftime("%Y-%m-%d %H:%M:%S")
        else:
            doc[k] = "" if v is None else v
    return doc


def _collect_docs():
    """取要写进索引的文档，返回 (docs, 数据源标记)。

    数据源以 MySQL 为准。以前读的是 data/cases_seed.json，
    台账页新增的医案点了同步也进不了索引，表现就是"刚录的搜不到"。
    JSON 只在库里取不到数据时兜底（库还没建好时也能先把检索跑起来）。
    """
    try:
        rows = db.query(
            "SELECT id, title, physician, dynasty, category, syndrome, source,"
            " content, created_at FROM cases ORDER BY id"
        )
    except Exception:
        rows = []
    if not rows:
        return es_client.load_seed(), "json"
    return [_to_doc(r) for r in rows], "mysql"


def ensure_index_and_sync():
    """把医案全量灌进 ES。

    顺序：建临时索引 → bulk 写入 → refresh → 校验条数 → 切换别名（promote）。
    旧索引在新索引完整写好之前一直可用，中途失败只清理临时索引、不动线上数据；
    以前是「先删旧索引再建」，bulk 失败索引直接变空，检索全挂。
    返回 dict 而不是 True/False：前端要显示同步了多少条、数据从哪来。
    """
    # ES 没起时先自己挡掉，给一句人话
    if not es_client.ping(force=True):
        return {"ok": False, "count": 0, "source": "-",
                "message": "Elasticsearch 未连接，请先启动 ES 再同步"}

    docs, source = _collect_docs()
    if not docs:
        # 0 条也 promote 的话等于把索引清空，直接拒绝
        return {"ok": False, "count": 0, "source": source,
                "message": "没有可同步的医案数据"}

    staging = None
    try:
        staging = es_client.staging_create()
        ok, failed = es_client.bulk_index(docs, index=staging)
        # ES 是近实时的，不 refresh 的话写入后 1 秒内搜不到，演示时会被当成 bug
        es_client.get_es().indices.refresh(index=staging)
        if failed or ok != len(docs):
            # 失败条数必须显式返回：raise_on_error=False 时错误不会抛出，
            # 不看返回值就会出现"同步成功但索引是空的"
            es_client.staging_drop(staging)
            return {"ok": False, "count": ok, "source": source,
                    "message": "同步中断：写入 %d 条、失败 %d 条，旧索引保持不变"
                               % (ok, failed or (len(docs) - ok))}
        es_client.promote_staging(staging)
    except Exception as e:
        if staging:
            es_client.staging_drop(staging)
        print("[search] 重建索引失败：", repr(e))
        return {"ok": False, "count": 0, "source": source,
                "message": "重建索引失败：%s，旧索引保持不变" % str(e)[:120]}

    return {"ok": True, "count": ok, "source": source,
            "message": "同步完成：%d 条（数据源 %s）" % (ok, SOURCE_LABEL[source])}


def index_case(case_row):
    """把单条医案写进索引（新增/修改后调用）。失败只返回 False，不影响主流程。

    返回值给前端/接口提示用：同步成功就不必再让用户手动点「重建索引」。
    """
    if not es_client.ping():
        return False
    try:
        doc = _to_doc(case_row)
        doc.pop("favorited", None)       # 详情接口多带的字段，不属于索引文档
        return es_client.index_doc(doc)
    except Exception as e:
        print("[search] 单条写入索引失败：", repr(e))
        return False


def delete_case_index(case_id):
    """从索引里删掉一条医案（删除后调用）。失败只返回 False。"""
    if not es_client.ping():
        return False
    try:
        return es_client.delete_doc(case_id)
    except Exception as e:
        print("[search] 从索引删除失败：", repr(e))
        return False


def _search_by_es(q, dynasty, category, page, size):
    must = []
    # 按空格切开，每个词一个 multi_match，词与词之间是 AND
    # operator="and" 是词内约束：不加的话"肝郁脾虚"会被拆成 肝 OR 郁 OR 脾 OR 虚，
    # 只要正文出现"脾"字就算命中，噪声会非常大
    for word in (q or "").split():
        must.append({
            "multi_match": {
                "query": word,
                "fields": SEARCH_FIELDS,
                "operator": "and",
            }
        })

    filters = []
    if dynasty:
        filters.append({"term": {"dynasty": dynasty}})
    if category:
        filters.append({"term": {"category": category}})

    body = {
        "from": (page - 1) * size,
        "size": size,
        "track_total_hits": True,      # 不加的话 total 超过 1 万会被截断成 10000
        "query": {"bool": {"must": must or [{"match_all": {}}], "filter": filters}},
        "highlight": {
            # 标记用控制字符，拿到片段后再自己转义 + 换回 <em>（见 _safe_highlight）
            "pre_tags": [HL_OPEN],
            "post_tags": [HL_CLOSE],
            "fields": HIGHLIGHT_FIELDS,
        },
    }

    resp = es_client.get_es().search(index=config.INDEX_NAME, body=body)
    total = resp["hits"]["total"]["value"]

    items = []
    for hit in resp["hits"]["hits"]:
        item = dict(hit["_source"])
        item["score"] = round(hit["_score"], 3)
        hl = hit.get("highlight") or {}
        if hl.get("title"):
            item["highlight_title"] = _safe_highlight(hl["title"][0])
        if hl.get("content"):
            item["highlight_content"] = _safe_highlight(hl["content"][0])
        if hl.get("physician.text"):
            item["highlight_physician"] = _safe_highlight(hl["physician.text"][0])
        elif hl.get("physician.ngram"):
            # 走 ngram 命中的（如搜"仲景"命中"张仲景"）高亮片段可能带重叠标记，
            # 只取纯文本再手动标出检索词，避免出现嵌套 <em>
            frag = hl["physician.ngram"][0].replace(HL_OPEN, "").replace(HL_CLOSE, "")
            item["highlight_physician"] = _mark_substring(frag, q)
        if hl.get("syndrome.text"):
            item["highlight_syndrome"] = _safe_highlight(hl["syndrome.text"][0])
        items.append(item)

    return {
        "total": total,
        "page": page,
        "size": size,
        "pages": max(1, (total + size - 1) // size),
        "engine": "elasticsearch",
        "items": items,
    }


def _search_by_mysql(q, dynasty, category, page, size):
    """ES 没起来时的降级方案：只能 LIKE 匹配，没有分词也没有相关度排序。

    作用是保证"演示时 ES 挂了页面不至于空白"，正式检索仍以 ES 为准。
    """
    where, args = [], []
    for w in (q or "").split():
        # 与 ES 侧字段对齐，否则 ES 挂了以后同一个词搜出不同结果，更难解释
        where.append("(title LIKE %s OR content LIKE %s OR physician LIKE %s"
                     " OR syndrome LIKE %s OR source LIKE %s"
                     " OR category LIKE %s OR dynasty LIKE %s)")
        args += ["%" + w + "%"] * 7
    if dynasty:
        where.append("dynasty = %s")
        args.append(dynasty)
    if category:
        where.append("category = %s")
        args.append(category)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    total = db.query_one("SELECT COUNT(*) AS n FROM cases " + where_sql, args)["n"]
    pages = max(1, (total + size - 1) // size)
    if page > pages:
        page = pages          # 越界页码钳到最后一页
    rows = db.query(
        "SELECT id, title, physician, dynasty, category, syndrome, source,"
        " content, LEFT(content, 160) AS highlight_content"
        " FROM cases " + where_sql + " ORDER BY id DESC LIMIT %s OFFSET %s",
        args + [size, (page - 1) * size],
    )
    # 降级路径没有高亮，但 highlight_content 前端是直接插入的，
    # 所以这里也必须转义，否则原文里的标签会被当代码执行
    for r in rows:
        r["highlight_content"] = html.escape(r["highlight_content"] or "", quote=False)
    return {
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
        "engine": "mysql-fallback",
        "items": rows,
    }


def search_cases(q="", dynasty="", category="", page=1, size=10):
    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1
    try:
        size = min(50, max(1, int(size)))
    except (TypeError, ValueError):
        size = 10

    q = (q or "").strip()
    if not q and not dynasty and not category:
        raise ValueError("请输入检索关键词或选择筛选条件")

    def _run(query_fn):
        data = query_fn(q, dynasty, category, page, size)
        if data["page"] > data["pages"]:
            # 页码越界时 ES 的 from 超出范围，只会回空 hits；回到最后一页重查
            data = query_fn(q, dynasty, category, data["pages"], size)
        return data

    if es_client.ping():
        try:
            return _run(_search_by_es)
        except Exception as e:
            # 索引还没建（index_not_found）时落到这里，用 MySQL 兜底。
            # 必须打日志：以前 except 静默吞掉，ES 侧 mapping/字段写错页面上完全看不出来
            print("[search] ES 检索失败，降级 MySQL：", repr(e))
    return _run(_search_by_mysql)
