# -*- coding: utf-8 -*-
"""MySQL 访问层。

只对外暴露三个函数：query / query_one / execute，service 层不碰 pymysql 细节。
连接失败时抛异常，由 app.py 统一转成 JSON 错误，不让接口直接 500 崩掉。
"""
import pymysql
from pymysql.cursors import DictCursor

import config


def get_conn():
    """新建一条连接。autocommit=True，单条语句不用手动 commit。"""
    return pymysql.connect(
        host=config.MYSQL["host"],
        port=config.MYSQL["port"],
        user=config.MYSQL["user"],
        password=config.MYSQL["password"],
        database=config.MYSQL["database"],
        charset=config.MYSQL["charset"],
        cursorclass=DictCursor,
        autocommit=True,
        connect_timeout=3,
    )


def query(sql, args=None):
    """返回 list[dict]。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()
    finally:
        conn.close()


def query_one(sql, args=None):
    """返回 dict 或 None。"""
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql, args=None):
    """INSERT / UPDATE / DELETE，返回 (lastrowid, rowcount)。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.lastrowid, cur.rowcount
    finally:
        conn.close()


def ping():
    """健康检查用，连不上返回 False 而不是抛异常。"""
    try:
        query_one("SELECT 1 AS ok")
        return True
    except Exception:
        return False
