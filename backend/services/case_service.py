# -*- coding: utf-8 -*-
"""医案台账服务：列表 / 详情 / 新增，以及收藏、批注。

对应 Must 清单第 2、3 条。所有 SQL 都用参数化占位符 %s，不要拼字符串。
"""

import db

# 列表页只返回摘要，content 太长会拖慢首屏；详情页再取全文
LIST_FIELDS = "id, title, physician, dynasty, category, syndrome, source, LEFT(content, 120) AS brief"


def _norm_paging(page, size):
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = 10
    page = max(1, page)
    size = min(50, max(1, size))          # 上限 50，防止一次拉全表
    return page, size


def list_cases(q="", dynasty="", category="", page=1, size=10):
    """条件查询 + 分页。q 同时匹配标题和正文。"""
    page, size = _norm_paging(page, size)

    where, args = [], []
    q = (q or "").strip()
    if q:
        # 台账页检索框写的是「病名 / 证型 / 医家 / 原文片段」，
        # 只匹配 title+content 的话搜"张仲景"会返回 0 条，和提示语自相矛盾。
        # 科别/朝代也一并 LIKE，这样直接输"内科""宋"和检索页的结果口径一致。
        where.append("(title LIKE %s OR content LIKE %s OR physician LIKE %s"
                     " OR syndrome LIKE %s OR source LIKE %s"
                     " OR category LIKE %s OR dynasty LIKE %s)")
        args += ["%" + q + "%"] * 7
    if dynasty:
        where.append("dynasty = %s")
        args.append(dynasty)
    if category:
        where.append("category = %s")
        args.append(category)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    total = db.query_one("SELECT COUNT(*) AS n FROM cases " + where_sql, args)["n"]
    rows = db.query(
        "SELECT " + LIST_FIELDS + " FROM cases " + where_sql
        + " ORDER BY id DESC LIMIT %s OFFSET %s",
        args + [size, (page - 1) * size],
    )
    return {
        "total": total,
        "page": page,
        "size": size,
        "pages": max(1, (total + size - 1) // size),
        "items": rows,
    }


def get_case(case_id, user_id=None):
    """详情。带 user_id 时顺带返回当前用户是否已收藏，省一次请求。"""
    row = db.query_one("SELECT * FROM cases WHERE id = %s", (case_id,))
    if not row:
        raise LookupError("医案不存在")
    row["favorited"] = bool(user_id) and bool(db.query_one(
        "SELECT id FROM favorites WHERE user_id = %s AND case_id = %s",
        (user_id, case_id),
    ))
    return row


def create_case(data):
    """新增一条医案。title 和 content 必填。"""
    title = (data.get("title") or "").strip()
    content = (data.get("content") or "").strip()
    if not title:
        raise ValueError("病名/医案名不能为空")
    if not content:
        raise ValueError("医案原文不能为空")

    cid, _ = db.execute(
        "INSERT INTO cases (title, physician, dynasty, category, syndrome, source, content)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            title,
            (data.get("physician") or "").strip() or None,
            (data.get("dynasty") or "").strip() or None,
            (data.get("category") or "").strip() or None,
            (data.get("syndrome") or "").strip() or None,
            (data.get("source") or "").strip() or None,
            content,
        ),
    )
    return get_case(cid)


# ---------------- 收藏 ----------------

def toggle_favorite(user_id, case_id):
    """收藏 / 取消收藏。已收藏则删除，未收藏则新增。"""
    exists = db.query_one(
        "SELECT id FROM favorites WHERE user_id = %s AND case_id = %s",
        (user_id, case_id),
    )
    if exists:
        db.execute("DELETE FROM favorites WHERE id = %s", (exists["id"],))
        return {"favorited": False}
    db.execute(
        "INSERT INTO favorites (user_id, case_id) VALUES (%s, %s)",
        (user_id, case_id),
    )
    return {"favorited": True}


def list_favorites(user_id, page=1, size=10):
    page, size = _norm_paging(page, size)
    total = db.query_one(
        "SELECT COUNT(*) AS n FROM favorites WHERE user_id = %s", (user_id,)
    )["n"]
    rows = db.query(
        "SELECT c.id, c.title, c.physician, c.dynasty, c.category, f.created_at AS fav_at"
        " FROM favorites f JOIN cases c ON c.id = f.case_id"
        " WHERE f.user_id = %s ORDER BY f.id DESC LIMIT %s OFFSET %s",
        (user_id, size, (page - 1) * size),
    )
    return {
        "total": total,
        "page": page,
        "size": size,
        "pages": max(1, (total + size - 1) // size),
        "items": rows,
    }


# ---------------- 批注 ----------------

def add_note(user_id, case_id, note):
    note = (note or "").strip()
    if not note:
        raise ValueError("批注内容不能为空")
    nid, _ = db.execute(
        "INSERT INTO case_notes (user_id, case_id, note) VALUES (%s, %s, %s)",
        (user_id, case_id, note),
    )
    return {"id": nid, "note": note}


def list_notes(case_id):
    return db.query(
        "SELECT n.id, n.note, n.created_at, u.username"
        " FROM case_notes n JOIN users u ON u.id = n.user_id"
        " WHERE n.case_id = %s ORDER BY n.id DESC",
        (case_id,),
    )
