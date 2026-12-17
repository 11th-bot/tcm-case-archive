# -*- coding: utf-8 -*-
"""医案台账服务：列表 / 详情 / 新增，以及收藏、批注。

对应 Must 清单第 2、3 条。所有 SQL 都用参数化占位符 %s，不要拼字符串。
"""

import db

# 列表页只返回摘要，content 太长会拖慢首屏；详情页再取全文
LIST_FIELDS = "id, title, physician, dynasty, category, syndrome, source, LEFT(content, 120) AS brief"

# 字段长度上限，与 sql/schema.sql 的列定义对齐。不先挡的话超长会触发 MySQL 1406，
# 又被 app.py 的 MySQLError 兜底包成 503「数据库连接或执行失败」，提示完全误导。
# content 是 TEXT（65535 字节），utf8mb4 按最坏 4 字节/字算最多 16383 字，留余量取 15000。
FIELD_LIMITS = {
    "title": 120,
    "physician": 50,
    "dynasty": 20,
    "category": 20,
    "syndrome": 120,
    "source": 200,
    "content": 15000,
}
FIELD_LABELS = {
    "title": "病名/医案名",
    "physician": "医家",
    "dynasty": "朝代",
    "category": "科别",
    "syndrome": "证型",
    "source": "出处",
    "content": "医案原文",
}


def _clean_fields(data):
    """取出 7 个可录入字段、去首尾空白并校验长度，返回 dict。"""
    out = {}
    for key, limit in FIELD_LIMITS.items():
        value = (data.get(key) or "").strip()
        if len(value) > limit:
            raise ValueError("%s不能超过 %d 个字符（当前 %d 个）"
                             % (FIELD_LABELS[key], limit, len(value)))
        out[key] = value
    return out


def _ensure_case(case_id):
    """医案必须存在，否则抛 LookupError（app.py 转 404）。

    收藏、批注以前不校验，传个不存在的 id 会直接撞外键报 503；
    批注列表则静默返回 []，和详情接口的 404 口径不一致。
    """
    row = db.query_one("SELECT id FROM cases WHERE id = %s", (case_id,))
    if not row:
        raise LookupError("医案不存在")
    return row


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
    pages = max(1, (total + size - 1) // size)
    if page > pages:
        page = pages          # 越界页码（如 ?page=999）钳到最后一页，而不是返回空列表
    rows = db.query(
        "SELECT " + LIST_FIELDS + " FROM cases " + where_sql
        + " ORDER BY id DESC LIMIT %s OFFSET %s",
        args + [size, (page - 1) * size],
    )
    return {
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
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
    fields = _clean_fields(data)
    if not fields["title"]:
        raise ValueError("病名/医案名不能为空")
    if not fields["content"]:
        raise ValueError("医案原文不能为空")

    cid, _ = db.execute(
        "INSERT INTO cases (title, physician, dynasty, category, syndrome, source, content)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            fields["title"],
            fields["physician"] or None,
            fields["dynasty"] or None,
            fields["category"] or None,
            fields["syndrome"] or None,
            fields["source"] or None,
            fields["content"],
        ),
    )
    return get_case(cid)


def update_case(case_id, data):
    """整条修改（PUT 语义：7 个字段全部提交，空值即清空）。"""
    _ensure_case(case_id)
    fields = _clean_fields(data)
    if not fields["title"]:
        raise ValueError("病名/医案名不能为空")
    if not fields["content"]:
        raise ValueError("医案原文不能为空")

    db.execute(
        "UPDATE cases SET title = %s, physician = %s, dynasty = %s, category = %s,"
        " syndrome = %s, source = %s, content = %s WHERE id = %s",
        (
            fields["title"],
            fields["physician"] or None,
            fields["dynasty"] or None,
            fields["category"] or None,
            fields["syndrome"] or None,
            fields["source"] or None,
            fields["content"],
            case_id,
        ),
    )
    return get_case(case_id)


def delete_case(case_id):
    """删除医案。收藏与批注靠 favorites / case_notes 的外键 ON DELETE CASCADE 一起删。"""
    _ensure_case(case_id)
    db.execute("DELETE FROM cases WHERE id = %s", (case_id,))
    return {"id": case_id}


# ---------------- 收藏 ----------------

def toggle_favorite(user_id, case_id):
    """收藏 / 取消收藏。已收藏则删除，未收藏则新增。"""
    _ensure_case(case_id)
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
    _ensure_case(case_id)
    note = (note or "").strip()
    if not note:
        raise ValueError("批注内容不能为空")
    if len(note) > 5000:
        raise ValueError("批注不能超过 5000 个字符（当前 %d 个）" % len(note))
    nid, _ = db.execute(
        "INSERT INTO case_notes (user_id, case_id, note) VALUES (%s, %s, %s)",
        (user_id, case_id, note),
    )
    return {"id": nid, "note": note}


def list_notes(case_id):
    _ensure_case(case_id)
    return db.query(
        "SELECT n.id, n.note, n.created_at, u.username"
        " FROM case_notes n JOIN users u ON u.id = n.user_id"
        " WHERE n.case_id = %s ORDER BY n.id DESC",
        (case_id,),
    )
