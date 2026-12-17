# -*- coding: utf-8 -*-
"""配置模板 —— 复制成 config.py 之后再改。

    cd backend
    copy config.example.py config.py      # Windows
    cp   config.example.py config.py      # macOS / Linux

config.py 已在 .gitignore 里，不会进仓库：里面有你的数据库密码。
也可以不改文件，直接用环境变量覆盖（优先级高于这里的默认值）：

    set TCM_DB_PASSWORD=你的密码
"""
import os

# ---------------- MySQL ----------------
MYSQL = {
    "host": os.getenv("TCM_DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("TCM_DB_PORT", "3306")),
    "user": os.getenv("TCM_DB_USER", "root"),
    "password": os.getenv("TCM_DB_PASSWORD", ""),   # 填你本机的 root 密码
    "database": os.getenv("TCM_DB_NAME", "tcm_cases"),
    "charset": "utf8mb4",
}

# ---------------- Elasticsearch ----------------
ES_HOSTS = [os.getenv("TCM_ES_URL", "http://127.0.0.1:9200")]
ES_TIMEOUT = 3

# ES 索引名（与 MySQL 表名区分开，避免混淆）
INDEX_NAME = "tcm_cases"

# 种子数据文件（JSON），建索引/同步时读取
DATA_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "cases_seed.json"
)

# ---------------- 服务 ----------------
HOST = os.getenv("TCM_HOST", "127.0.0.1")
PORT = int(os.getenv("TCM_PORT", "5000"))
# 调试模式默认关闭：开着时未捕获异常会弹 Werkzeug 交互式调试页（可在浏览器里执行代码），
# 演示/投屏/局域网访问都不该开。排查问题时可临时 `set TCM_DEBUG=1` 再启动。
DEBUG = os.getenv("TCM_DEBUG", "0") == "1"
