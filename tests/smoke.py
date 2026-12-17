# -*- coding: utf-8 -*-
"""接口冒烟测试：一条命令跑完主路径 + 异常路径，结束时清掉自己产生的数据。

前提：MySQL / ES / Flask 都已启动（双击 start.bat 即可）。

用法：
    python tests/smoke.py
    set TCM_BASE=http://127.0.0.1:5000 && python tests/smoke.py    # 指定地址

退出码 0 表示全部通过，1 表示有失败项（可直接用于交作业前的自检）。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("TCM_BASE", "http://127.0.0.1:5000").rstrip("/")
sys.path.insert(0, os.path.join(ROOT, "backend"))

PASS, FAIL = [], []


def call(method, path, body=None, uid=None):
    """发请求，返回 (HTTP 状态码, 解析后的 JSON 或 {'_raw': 文本})。"""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if uid:
        req.add_header("X-User-Id", str(uid))
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            status, raw = resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read().decode("utf-8", "replace")
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = {"_raw": raw[:200]}
    return status, payload


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [OK]   " if cond else "  [FAIL] ") + name + ("" if cond else "  -> " + str(detail)[:300]))


def search(q):
    _, p = call("GET", "/api/search?q=" + quote(q) + "&size=50")
    return p


def main():
    ts = str(int(time.time()))
    username = "smoke_" + ts
    cid = None
    uid = None

    print("==", BASE, "==")
    print("-- 健康检查与基础读接口")
    s, p = call("GET", "/api/health")
    check("health 返回 mysql/elasticsearch 均为 true",
          p.get("code") == 0 and p["data"]["mysql"] and p["data"]["elasticsearch"], p)
    s, p = call("GET", "/api/cases?page=1&size=5")
    check("台账列表可读且总数 >= 16", p.get("code") == 0 and p["data"]["total"] >= 16, p)
    s, p = call("GET", "/api/cases?page=999&size=8")
    check("台账越界页码钳到最后一页", p.get("code") == 0 and p["data"]["page"] == p["data"]["pages"]
          and len(p["data"]["items"]) > 0, p.get("data"))
    s, p = call("GET", "/api/cases/999999")
    check("不存在的医案详情返回 404", s == 404 and p.get("code") == 404, p)

    print("-- 检索")
    s, p = call("GET", "/api/search?q=" + quote("肝郁"))
    check("检索「肝郁」走 ES 且有命中",
          p.get("code") == 0 and p["data"]["engine"] == "elasticsearch" and p["data"]["total"] > 0, p)
    s, p = call("GET", "/api/search?q=" + quote("仲景"))
    hits = p.get("data", {}).get("items", [])
    ok = p.get("code") == 0 and p["data"]["total"] >= 1 and any(
        i.get("physician") == "张仲景" and "<em" in (i.get("highlight_physician") or "") for i in hits)
    check("检索「仲景」经 ngram 命中「张仲景」并高亮", ok, hits[:1])
    s, p = call("GET", "/api/search?q=&page=999&size=5")
    check("检索空条件返回 code=1", p.get("code") == 1, p)
    s, p = call("GET", "/api/search?category=" + quote("内科") + "&page=999&size=5")
    check("检索越界页码钳到最后一页",
          p.get("code") == 0 and p["data"]["page"] == p["data"]["pages"] and len(p["data"]["items"]) > 0,
          p.get("data"))

    print("-- 未登录限制")
    s, p = call("POST", "/api/cases/1/favorite")
    check("未登录收藏返回 HTTP 401 + code=401", s == 401 and p.get("code") == 401, (s, p))
    s, p = call("POST", "/api/sync")
    check("未登录重建索引返回 401", s == 401 and p.get("code") == 401, (s, p))

    print("-- 账号")
    s, p = call("POST", "/api/auth/register", {"username": username, "password": "smoke123"})
    check("注册新用户成功", p.get("code") == 0 and p["data"].get("id"), p)
    uid = p.get("data", {}).get("id")
    s, p = call("POST", "/api/auth/register", {"username": username, "password": "smoke123"})
    check("重复用户名注册返回 code=1 / HTTP 400", s == 400 and p.get("code") == 1, (s, p))
    s, p = call("POST", "/api/auth/login", {"username": username, "password": "wrong-pass"})
    check("密码错误返回 HTTP 401 + code=401", s == 401 and p.get("code") == 401, (s, p))
    s, p = call("POST", "/api/auth/login", {"username": username, "password": "smoke123"})
    check("正确密码登录成功", p.get("code") == 0 and p["data"]["id"] == uid, p)

    print("-- 台账新增 / 校验")
    s, p = call("POST", "/api/cases", {"title": "", "content": "x"}, uid)
    check("空标题被拒（code=1）", p.get("code") == 1, p)
    s, p = call("POST", "/api/cases", {"title": "长" * 121, "content": "x"}, uid)
    check("超长标题被拒且提示字符数（不是 503 数据库错误）",
          p.get("code") == 1 and "120" in (p.get("message") or ""), p)
    payload = {
        "title": "冒烟测试医案 " + ts, "physician": "测试医家", "dynasty": "清",
        "category": "内科", "syndrome": "测试证型", "source": "冒烟测试",
        "content": "冒烟测试原文，含唯一关键词甲乙丙丁。",
    }
    s, p = call("POST", "/api/cases", payload, uid)
    check("新增成功且立即写入检索索引（indexed=true）",
          p.get("code") == 0 and p["data"].get("indexed") is True, p)
    cid = p.get("data", {}).get("case", {}).get("id")

    p = search("甲乙丙丁")
    check("刚新增的医案不重建索引就能搜到",
          p.get("code") == 0 and any(i.get("id") == cid for i in p["data"]["items"]), p.get("data", {}).get("total"))
    p = search(payload["title"])
    check("按新医案标题也能搜到", p.get("code") == 0 and any(i.get("id") == cid for i in p["data"]["items"]))

    print("-- 台账修改 / 删除（需登录）")
    payload2 = dict(payload, title=payload["title"] + "（改）", content="修改后的原文，关键词换成戊己庚辛。")
    s, p = call("PUT", "/api/cases/" + str(cid), payload2)
    check("未登录修改返回 401", s == 401, (s, p))
    s, p = call("DELETE", "/api/cases/" + str(cid))
    check("未登录删除返回 401", s == 401, (s, p))
    s, p = call("PUT", "/api/cases/" + str(cid), payload2, uid)
    check("修改成功并同步索引", p.get("code") == 0 and p["data"].get("indexed") is True, p)
    p = search("戊己庚辛")
    check("修改后的关键词命中新内容", p.get("code") == 0 and any(i.get("id") == cid for i in p["data"]["items"]))
    p = search("甲乙丙丁")
    check("修改前的旧关键词不再命中", p.get("code") == 0 and not any(i.get("id") == cid for i in p["data"]["items"]))

    print("-- 收藏 / 批注")
    s, p = call("POST", "/api/cases/" + str(cid) + "/favorite", uid=uid)
    check("收藏成功", p.get("code") == 0 and p["data"]["favorited"] is True, p)
    s, p = call("GET", "/api/favorites", uid=uid)
    check("我的收藏包含该医案", p.get("code") == 0 and any(i["id"] == cid for i in p["data"]["items"]), p)
    s, p = call("POST", "/api/cases/" + str(cid) + "/notes", {"note": "冒烟批注 " + ts}, uid)
    check("写批注成功", p.get("code") == 0, p)
    s, p = call("GET", "/api/cases/" + str(cid) + "/notes")
    check("批注列表可读", p.get("code") == 0 and any(n["note"] == "冒烟批注 " + ts for n in p["data"]), p)
    s, p = call("POST", "/api/cases/999999/favorite", uid=uid)
    check("收藏不存在的医案返回 404（不是 503 外键错误）", s == 404, (s, p))
    s, p = call("POST", "/api/cases/999999/notes", {"note": "x"}, uid)
    check("给不存在的医案写批注返回 404", s == 404, (s, p))
    s, p = call("GET", "/api/cases/999999/notes")
    check("不存在的医案批注列表返回 404", s == 404, (s, p))

    s, p = call("DELETE", "/api/cases/" + str(cid), uid=uid)
    check("删除成功", p.get("code") == 0, p)
    s, p = call("GET", "/api/cases/" + str(cid))
    check("删除后详情返回 404", p.get("code") == 404, p)
    cid = None
    p = search("戊己庚辛")
    check("删除后检索不再命中", p.get("code") == 0 and not any(i.get("title", "").startswith("冒烟测试医案")
          for i in p["data"]["items"]))

    print("-- 看板 / 杂项")
    s, p = call("GET", "/api/stats/overview")
    check("看板总览走 ES 聚合且条数 >= 16",
          p.get("code") == 0 and p["data"]["cases"] >= 16 and p["data"].get("source") == "elasticsearch", p)
    s, p = call("GET", "/api/stats/dynasty")
    check("朝代分布走 ES 聚合且有桶",
          p.get("code") == 0 and len(p["data"]["buckets"]) > 0 and p["data"].get("source") == "elasticsearch", p)
    s, p = call("GET", "/api/stats/category")
    check("科别分布走 ES 聚合且有桶",
          p.get("code") == 0 and len(p["data"]["buckets"]) > 0 and p["data"].get("source") == "elasticsearch", p)
    s, p = call("PATCH", "/api/cases")
    check("不允许的方法返回 JSON 405 而不是 HTML", s == 405 and p.get("code") == 405, (s, p))
    s, p = call("GET", "/favicon.ico")
    check("/favicon.ico 不再 404", s == 200, s)
    for page in ["/", "/index.html", "/cases.html", "/case_detail.html?id=1",
                 "/search.html", "/stats.html", "/login.html", "/favorites.html"]:
        s, _ = call("GET", page)
        check("页面可访问 " + page, s == 200, s)

    return 0


def cleanup(username_prefix="smoke_", case_prefix="冒烟测试医案"):
    """删掉测试用户（级联删收藏/批注）和可能残留的测试医案（MySQL + ES）。"""
    try:
        import db
        db.execute("DELETE FROM cases WHERE title LIKE %s", (case_prefix + "%",))
        db.execute("DELETE FROM users WHERE username LIKE %s", (username_prefix + "%",))
    except Exception as e:      # 清理失败不影响测试结论，只提示
        print("  [warn] 清理测试数据失败：", repr(e))
    try:
        # 上次跑挂在中途时可能留下「MySQL 已删但 ES 还留着」的孤儿文档，这里一并扫掉
        import config
        import es_client
        es = es_client.get_es()
        resp = es.search(index=config.INDEX_NAME, body={"size": 100, "query": {"match": {"title": case_prefix}}})
        for hit in resp["hits"]["hits"]:
            if (hit["_source"].get("title") or "").startswith(case_prefix):
                es.delete(index=config.INDEX_NAME, id=hit["_id"], refresh=True)
    except Exception as e:
        print("  [warn] 清理 ES 残留文档失败：", repr(e))


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        cleanup()
    print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项：")
        for f in FAIL:
            print("  - " + f)
    sys.exit(0 if code == 0 and not FAIL else 1)
