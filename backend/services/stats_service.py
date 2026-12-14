# -*- coding: utf-8 -*-
"""统计服务：看板用的分布数据。

Must 清单第 6 条，要求至少 1 个维度。这里给朝代和科别两个维度，
前端用纯 CSS 条形图渲染，不依赖任何图表库。
"""
import db


def by_dynasty():
    rows = db.query(
        "SELECT dynasty AS name, COUNT(*) AS count FROM cases"
        " WHERE dynasty IS NOT NULL AND dynasty <> ''"
        " GROUP BY dynasty ORDER BY count DESC"
    )
    return {"dimension": "dynasty", "total": sum(r["count"] for r in rows), "buckets": rows}


def by_category():
    rows = db.query(
        "SELECT category AS name, COUNT(*) AS count FROM cases"
        " WHERE category IS NOT NULL AND category <> ''"
        " GROUP BY category ORDER BY count DESC"
    )
    return {"dimension": "category", "total": sum(r["count"] for r in rows), "buckets": rows}


def overview():
    """首页/看板顶部的三个数字。"""
    total = db.query_one("SELECT COUNT(*) AS n FROM cases")["n"]
    physicians = db.query_one(
        "SELECT COUNT(DISTINCT physician) AS n FROM cases WHERE physician IS NOT NULL"
    )["n"]
    dynasties = db.query_one(
        "SELECT COUNT(DISTINCT dynasty) AS n FROM cases WHERE dynasty IS NOT NULL"
    )["n"]
    return {"cases": total, "physicians": physicians, "dynasties": dynasties}
