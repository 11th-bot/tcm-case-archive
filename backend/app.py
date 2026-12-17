# -*- coding: utf-8 -*-
"""后端入口。

统一响应格式：
    成功 {"code": 0, "data": ..., "message": null}
    失败 {"code": 非0, "message": "错误说明"}

启动：
    cd backend
    python app.py
然后访问 http://127.0.0.1:5000/ 即前端首页（Flask 同时托管 frontend 目录）。
"""
import os
from datetime import date, datetime

import pymysql
from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

import config
import db
import es_client
from services import auth_service, case_service, search_service, stats_service
from services.auth_service import AuthError, Unauthorized

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(BASE_DIR, "..", "frontend")

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
app.json.ensure_ascii = False      # 返回中文而不是 \uXXXX

# datetime 默认会被序列化成 "Mon, 14 Dec 2026 09:14:00 GMT"，
# 前端展示和 ES 都不认这个格式，统一输出成 "2026-12-14 09:14:00"
_origin_default = app.json.default


def _json_default(o):
    if isinstance(o, datetime):
        return o.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(o, date):
        return o.strftime("%Y-%m-%d")
    return _origin_default(o)


app.json.default = _json_default


# ---------------- 统一响应 ----------------

def ok(data=None, message=None):
    return jsonify({"code": 0, "message": message, "data": data})


def fail(message, code=1, http=400):
    return jsonify({"code": code, "message": message, "data": None}), http


def current_user_id():
    """教学项目简化处理：前端登录后把 user_id 放进请求头 X-User-Id。

    正式项目应改成 token/session，这里不做，避免把作业重心带偏。
    """
    raw = request.headers.get("X-User-Id", "")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def require_login():
    uid = current_user_id()
    if not uid:
        raise Unauthorized("请先登录")
    return uid


# ---------------- 异常转 JSON ----------------

@app.errorhandler(Unauthorized)
def _on_unauthorized(e):
    # 未登录 / 账号密码错误：HTTP 状态码也用 401，和 body 里的 code 对齐
    return fail(str(e), 401, 401)


@app.errorhandler(AuthError)
def _on_auth_error(e):
    # 注册参数不合法这类业务校验失败属于 code=1（参数错误），不是登录态问题
    return fail(str(e), 1, 400)


@app.errorhandler(ValueError)
def _on_value_error(e):
    return fail(str(e), 1, 400)


@app.errorhandler(LookupError)
def _on_lookup_error(e):
    return fail(str(e), 404, 404)


@app.errorhandler(pymysql.err.MySQLError)
def _on_mysql_error(e):
    return fail("数据库连接或执行失败：%s" % str(e)[:120], 503, 503)


@app.errorhandler(404)
def _on_404(e):
    return fail("接口不存在", 404, 404)


@app.errorhandler(HTTPException)
def _on_http_error(e):
    # 405 Method Not Allowed、413 等 Flask 自带的 HTTP 异常也返回统一 JSON，
    # 不再吐 HTML 错误页（前端 res.json() 解析失败时只能显示「请求失败 HTTP xxx」）
    msg = {405: "请求方法不允许", 400: "请求格式错误", 415: "不支持的 Content-Type"}.get(
        e.code, e.description or e.name
    )
    code = e.code or 500
    return fail(msg, code, code)


@app.errorhandler(Exception)
def _on_unexpected_error(e):
    # 兜底：任何没被上面接住的异常都记堆栈、返回统一 JSON，
    # 否则前端只拿到 Flask 默认 HTML 错误页，排查看不出原因
    app.logger.exception("未处理异常：%s %s", request.method, request.path)
    return fail("服务器内部错误，请查看后端控制台日志", 500, 500)


# ---------------- 健康检查 ----------------

@app.route("/api/health")
def api_health():
    # force=True：不用缓存结果，否则 ES 后启动时页面会一直显示未连接
    es_ok = es_client.ping(force=True)
    mysql_ok = db.ping()
    return ok({
        "app": "ok",
        "mysql": mysql_ok,
        "elasticsearch": es_ok,
        "es_index": config.INDEX_NAME,
    })


# ---------------- 账号 ----------------

@app.route("/api/auth/register", methods=["POST"])
def api_register():
    body = request.get_json(silent=True) or {}
    return ok(auth_service.register(body.get("username"), body.get("password")), "注册成功")


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    body = request.get_json(silent=True) or {}
    return ok(auth_service.login(body.get("username"), body.get("password")), "登录成功")


# ---------------- 医案台账 ----------------

@app.route("/api/cases", methods=["GET"])
def api_cases():
    return ok(case_service.list_cases(
        q=request.args.get("q", ""),
        dynasty=request.args.get("dynasty", ""),
        category=request.args.get("category", ""),
        page=request.args.get("page", 1),
        size=request.args.get("size", 10),
    ))


@app.route("/api/cases", methods=["POST"])
def api_case_create():
    body = request.get_json(silent=True) or {}
    case = case_service.create_case(body)
    # 新增后立刻单条写入 ES，不必再手动点「重建索引」
    indexed = search_service.index_case(case)
    msg = "新增成功" if indexed else "新增成功，但检索索引未同步（Elasticsearch 未连接或索引未建立），可稍后在检索页点「重建索引」"
    return ok({"case": case, "indexed": indexed}, msg)


@app.route("/api/cases/<int:case_id>", methods=["GET"])
def api_case_detail(case_id):
    return ok(case_service.get_case(case_id, current_user_id()))


@app.route("/api/cases/<int:case_id>", methods=["PUT"])
def api_case_update(case_id):
    require_login()
    body = request.get_json(silent=True) or {}
    case = case_service.update_case(case_id, body)
    indexed = search_service.index_case(case)
    msg = "修改成功" if indexed else "修改成功，但检索索引未同步（Elasticsearch 未连接或索引未建立），可稍后在检索页点「重建索引」"
    return ok({"case": case, "indexed": indexed}, msg)


@app.route("/api/cases/<int:case_id>", methods=["DELETE"])
def api_case_delete(case_id):
    require_login()
    case_service.delete_case(case_id)
    # MySQL 里的收藏/批注靠外键级联删除；ES 是另一套存储，必须显式删
    search_service.delete_case_index(case_id)
    return ok({"id": case_id}, "删除成功")


# ---------------- 收藏 ----------------

@app.route("/api/cases/<int:case_id>/favorite", methods=["POST"])
def api_favorite(case_id):
    uid = require_login()
    return ok(case_service.toggle_favorite(uid, case_id))


@app.route("/api/favorites", methods=["GET"])
def api_favorites():
    uid = require_login()
    return ok(case_service.list_favorites(uid, request.args.get("page", 1), request.args.get("size", 10)))


# ---------------- 批注 ----------------

@app.route("/api/cases/<int:case_id>/notes", methods=["GET"])
def api_notes(case_id):
    return ok(case_service.list_notes(case_id))


@app.route("/api/cases/<int:case_id>/notes", methods=["POST"])
def api_note_add(case_id):
    uid = require_login()
    body = request.get_json(silent=True) or {}
    return ok(case_service.add_note(uid, case_id, body.get("note")), "批注已保存")


# ---------------- 检索 ----------------

@app.route("/api/sync", methods=["POST"])
def api_sync():
    """把 MySQL 里的医案全量同步到 ES（库里没数据时退回 JSON 种子）。

    需要登录：这是一个会删旧索引、重灌全量数据的重操作，不能谁都能调。
    """
    require_login()
    res = search_service.ensure_index_and_sync()
    data = {"synced": res["ok"], "count": res["count"], "source": res["source"]}
    return ok(data, res["message"]) if res["ok"] else fail(res["message"], 1, 500)


@app.route("/api/search", methods=["GET"])
def api_search():
    return ok(search_service.search_cases(
        q=request.args.get("q", ""),
        dynasty=request.args.get("dynasty", ""),
        category=request.args.get("category", ""),
        page=request.args.get("page", 1),
        size=request.args.get("size", 10),
    ))


# ---------------- 看板 ----------------

@app.route("/api/stats/overview")
def api_stats_overview():
    return ok(stats_service.overview())


@app.route("/api/stats/dynasty")
def api_stats_dynasty():
    return ok(stats_service.by_dynasty())


@app.route("/api/stats/category")
def api_stats_category():
    return ok(stats_service.by_category())


# ---------------- 前端页面 ----------------

@app.route("/")
def index():
    # 根路径给馆藏首页；登录页仍可通过 /login.html 直接访问
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/favicon.ico")
def favicon():
    # 浏览器默认还会请求 /favicon.ico；页面里已带 <link rel="icon" href="/favicon.svg">，
    # 这里再兜一层，避免没带 link 的请求一直 404
    return send_from_directory(FRONTEND_DIR, "favicon.svg", mimetype="image/svg+xml")


@app.after_request
def _cors(resp):
    # 前端如果用别的端口单独起（比如 8080 静态服务器），没有这三个头就会被浏览器拦截
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-User-Id"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    return resp


if __name__ == "__main__":
    print("MySQL :", config.MYSQL["host"], config.MYSQL["port"], config.MYSQL["database"])
    print("ES    :", config.ES_HOSTS[0], "| index:", config.INDEX_NAME)
    print("前端  : http://%s:%d/" % (config.HOST, config.PORT))
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG, use_reloader=False)
