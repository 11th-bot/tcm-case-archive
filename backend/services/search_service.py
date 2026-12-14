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
    "syndrome.text": {"number_of_fragments": 0},
}

# 检索字段与权重。title 最高；医家/证型次之（检索页要能按人按证找医案）；
# category / dynasty 是 keyword，放在这里是为了让"内科""宋"这种直接输入也能命中，
# 不必强迫用户一定去点左侧筛选
SEARCH_FIELDS = [
    "title^3",
    "physician.text^2",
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

    先整段 html.escape，再把 \u0001/\u0002 标记换回真正的 <em>。
    escape 不会动这两个控制字符，所以标记能原样找回来。
    """
    if not fragment:
        return fragment
    return (html.escape(fragment, quote=False)
            .replace(HL_OPEN, '<em class="hl">')
            .replace(HL_CLOSE, "</em>"))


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

    顺序：删旧索引 → 按 INDEX_MAPPING 重建 → bulk 写入 → refresh
    删和建之间索引是空的，所以 bulk 必须紧跟其后；任一步失败都会让索引没数据。
    返回 dict 而不是 True/False：前端要显示同步了多少条、数据从哪来。
    """
    # ES 没起时 recreate_index 会抛连接异常，先自己挡掉，给一句人话
    if not es_client.ping(force=True):
        return {"ok": False, "count": 0, "source": "-",
                "message": "Elasticsearch 未连接，请先启动 ES 再同步"}

    es_client.recreate_index()
    docs, source = _collect_docs()
    ok, failed = es_client.bulk_index(docs)
    # ES 是近实时的，不 refresh 的话写入后 1 秒内搜不到，演示时会被当成 bug
    es_client.get_es().indices.refresh(index=config.INDEX_NAME)

    if failed:
        # 失败条数必须显式返回：raise_on_error=False 时错误不会抛出，
        # 不看返回值就会出现"同步成功但索引是空的"
        return {"ok": False, "count": ok, "source": source,
                "message": "同步完成 %d 条，失败 %d 条（数据源 %s）"
                           % (ok, failed, SOURCE_LABEL[source])}
    return {"ok": True, "count": ok, "source": source,
            "message": "同步完成：%d 条（数据源 %s）" % (ok, SOURCE_LABEL[source])}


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
        "pages": max(1, (total + size - 1) // size),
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

    if es_client.ping():
        try:
            return _search_by_es(q, dynasty, category, page, size)
        except Exception:
            # 索引还没建（index_not_found）时落到这里，用 MySQL 兜底
            return _search_by_mysql(q, dynasty, category, page, size)
    return _search_by_mysql(q, dynasty, category, page, size)
