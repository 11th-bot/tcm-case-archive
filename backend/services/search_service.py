# -*- coding: utf-8 -*-
"""知识检索服务：索引同步 + 原文全文检索。

Must 清单第 4、5 条。检索对象是医案原文（content），不是分类标签，
这是本课题区别于"体质辨识"的关键。
"""
import config
import db
import es_client

HIGHLIGHT_FIELDS = {
    "title": {"number_of_fragments": 0},
    "content": {"fragment_size": 80, "number_of_fragments": 1, "no_match_size": 100},
}


def ensure_index_and_sync():
    """把 cases_seed.json 全量灌进 ES。

    顺序：删旧索引 → 按 INDEX_MAPPING 重建 → bulk 写入 → refresh
    删和建之间索引是空的，所以 bulk 必须紧跟其后；任一步失败都会让索引没数据。
    """
    es_client.recreate_index()
    docs = es_client.load_seed()
    ok, failed = es_client.bulk_index(docs)
    # ES 是近实时的，不 refresh 的话写入后 1 秒内搜不到，演示时会被当成 bug
    es_client.get_es().indices.refresh(index=config.INDEX_NAME)

    if failed:
        # 失败条数必须显式返回：raise_on_error=False 时错误不会抛出，
        # 不看返回值就会出现"同步成功但索引是空的"
        return False, "同步完成 %d 条，失败 %d 条" % (ok, failed)
    return True, "同步完成：%d 条" % ok


def _search_by_es(q, dynasty, category, page, size):
    must = []
    # 按空格切开，每个词一个 multi_match，词与词之间是 AND
    # operator="and" 是词内约束：不加的话"肝郁脾虚"会被拆成 肝 OR 郁 OR 脾 OR 虚，
    # 只要正文出现"脾"字就算命中，噪声会非常大
    for word in (q or "").split():
        must.append({
            "multi_match": {
                "query": word,
                "fields": ["title^2", "content"],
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
            "pre_tags": ['<em class="hl">'],
            "post_tags": ["</em>"],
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
            item["highlight_title"] = hl["title"][0]
        if hl.get("content"):
            item["highlight_content"] = hl["content"][0]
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
        where.append("(title LIKE %s OR content LIKE %s)")
        args += ["%" + w + "%", "%" + w + "%"]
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
