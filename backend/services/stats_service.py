# -*- coding: utf-8 -*-
"""统计服务：看板用的分布数据。

Must 清单第 6 条，要求至少 1 个维度。这里给朝代和科别两个维度，
前端用纯 CSS 条形图渲染，不依赖任何图表库。

数据口径优先取自 Elasticsearch 聚合（terms / cardinality），和检索共用同一份索引；
ES 没起、索引还没建时退回 MySQL GROUP BY 兜底，看板不会因为 ES 掉线而空白。
"""
import config
import db
import es_client


def _es_terms(field):
    """按 keyword 字段做 terms 聚合，返回 [{"name": ..., "count": ...}]。

    传入空串的文档（库里该字段是 NULL）不算进任何一个桶。
    """
    resp = es_client.get_es().search(index=config.INDEX_NAME, body={
        "size": 0,
        "query": {"bool": {"must_not": [{"term": {field: ""}}]}},
        "aggs": {"buckets": {"terms": {"field": field, "size": 1000}}},
    })
    return [{"name": b["key"], "count": b["doc_count"]}
            for b in resp["aggregations"]["buckets"]["buckets"]]


def _mysql_terms(field):
    """MySQL 侧的同一口径查询，ES 不可用时的兜底。field 只由本模块传入常量。"""
    return db.query(
        "SELECT " + field + " AS name, COUNT(*) AS count FROM cases"
        " WHERE " + field + " IS NOT NULL AND " + field + " <> ''"
        " GROUP BY " + field + " ORDER BY count DESC"
    )


def _by(field):
    try:
        if es_client.ping():
            buckets = _es_terms(field)
            return {"dimension": field, "total": sum(b["count"] for b in buckets),
                    "buckets": buckets, "source": "elasticsearch"}
    except Exception as e:
        # 索引没建或 mapping 变了会落到这里；打日志，不要把错误静默吞掉
        print("[stats] ES 聚合失败，降级 MySQL：", repr(e))
    rows = _mysql_terms(field)
    return {"dimension": field, "total": sum(r["count"] for r in rows),
            "buckets": rows, "source": "mysql"}


def by_dynasty():
    return _by("dynasty")


def by_category():
    return _by("category")


def overview():
    """首页/看板顶部的三个数字。"""
    try:
        if es_client.ping():
            resp = es_client.get_es().search(index=config.INDEX_NAME, body={
                "size": 0,
                "track_total_hits": True,
                "aggs": {
                    # 外层用 filter 排除空字段，只影响 cardinality 的统计范围，
                    # 不影响 hits.total（没有医家/朝代的医案照样算进总条数）
                    "physicians": {
                        "filter": {"bool": {"must_not": [{"term": {"physician": ""}}]}},
                        "aggs": {"n": {"cardinality": {"field": "physician",
                                                       "precision_threshold": 40000}}},
                    },
                    "dynasties": {
                        "filter": {"bool": {"must_not": [{"term": {"dynasty": ""}}]}},
                        "aggs": {"n": {"cardinality": {"field": "dynasty",
                                                       "precision_threshold": 40000}}},
                    },
                },
            })
            agg = resp["aggregations"]
            return {
                "cases": resp["hits"]["total"]["value"],
                "physicians": int(agg["physicians"]["n"]["value"]),
                "dynasties": int(agg["dynasties"]["n"]["value"]),
                "source": "elasticsearch",
            }
    except Exception as e:
        print("[stats] ES 聚合失败，降级 MySQL：", repr(e))

    total = db.query_one("SELECT COUNT(*) AS n FROM cases")["n"]
    physicians = db.query_one(
        "SELECT COUNT(DISTINCT physician) AS n FROM cases WHERE physician IS NOT NULL AND physician <> ''"
    )["n"]
    dynasties = db.query_one(
        "SELECT COUNT(DISTINCT dynasty) AS n FROM cases WHERE dynasty IS NOT NULL AND dynasty <> ''"
    )["n"]
    return {"cases": total, "physicians": physicians, "dynasties": dynasties, "source": "mysql"}
