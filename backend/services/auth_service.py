# -*- coding: utf-8 -*-
"""账号服务：注册、登录。

密码只存哈希，不存明文（werkzeug.security 用 pbkdf2，自带盐）。
"""
from werkzeug.security import check_password_hash, generate_password_hash

import db


class AuthError(Exception):
    """业务校验失败，由 app.py 转成 400 + message。"""


def register(username, password):
    username = (username or "").strip()
    password = password or ""

    if len(username) < 2:
        raise AuthError("用户名至少 2 个字符")
    if len(password) < 6:
        raise AuthError("密码至少 6 位")
    if db.query_one("SELECT id FROM users WHERE username = %s", (username,)):
        raise AuthError("用户名已存在")

    uid, _ = db.execute(
        "INSERT INTO users (username, password_hash) VALUES (%s, %s)",
        (username, generate_password_hash(password)),
    )
    return {"id": uid, "username": username}


def login(username, password):
    row = db.query_one(
        "SELECT id, username, password_hash FROM users WHERE username = %s",
        ((username or "").strip(),),
    )
    if not row or not check_password_hash(row["password_hash"], password or ""):
        raise AuthError("用户名或密码错误")
    return {"id": row["id"], "username": row["username"]}
