@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"

rem ============================================================
rem  中医医案文献检索馆 - 一键启动
rem  本项目是单端口设计：Flask 同时托管 frontend/ 静态页，
rem  所以不用另起前端服务器，跑这一个 bat 就够了。
rem ============================================================

rem ---------------- 可修改区（换电脑只改这三行） ----------------
set "PY=D:\anaconda\python.exe"
set "ES_HOME=C:\Users\Yanyifan\Downloads\elasticsearch-7.17.21"
set "APP_PORT=5000"
rem -------------------------------------------------------------

set "PING=%SystemRoot%\System32\ping.exe"
rem 让 Python 的输出编码跟 chcp 936 对齐，否则 Flask 启动横幅里的中文会乱码
set "PYTHONUTF8=0"
set "PYTHONIOENCODING=gbk"

title 中医医案文献检索馆

echo ============================================================
echo   中医医案文献检索馆 - 一键启动
echo   MySQL 3306  /  Elasticsearch 9200  /  Flask %APP_PORT%
echo ============================================================
echo.

rem ---------- 1. 找 Python ----------
if exist "%PY%" goto :py_ok
where python >nul 2>&1
if errorlevel 1 (
    echo [X] 没找到 Python。
    echo     请装上 Python，或者把 start.bat 第 13 行的 PY 改成你的 python.exe 路径。
    echo.
    pause
    exit /b 1
)
set "PY=python"

:py_ok
"%PY%" -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo [X] 这个 Python 跑不起来: %PY%
    pause
    exit /b 1
)
echo [1/5] Python  OK   %PY%

rem ---------- 2. 检查依赖 ----------
"%PY%" -c "import flask, pymysql, elasticsearch" >nul 2>&1
if not errorlevel 1 (
    echo [2/5] 依赖已就绪   Flask / PyMySQL / elasticsearch
    goto :dep_ok
)
echo [2/5] 缺依赖，正在安装 requirements.txt ...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [X] 依赖安装失败，把上面的报错发我。
    pause
    exit /b 1
)
:dep_ok

rem ---------- 3. 检查 MySQL ----------
netstat -ano | findstr /c:"LISTENING" | findstr /c:":3306" >nul
if errorlevel 1 (
    echo [3/5] [!] MySQL 3306 没在监听，页面会显示 mysql:false
    echo       请先在服务里启动 MySQL，services.msc 里找 MySQL 那一项。
) else (
    echo [3/5] MySQL 3306 正常
)

rem ---------- 4. 检查 / 拉起 Elasticsearch ----------
curl -s -m 2 http://127.0.0.1:9200 >nul 2>&1
if not errorlevel 1 (
    echo [4/5] Elasticsearch 已在运行
    goto :es_ok
)
if not exist "%ES_HOME%\start-es.bat" (
    echo [4/5] [!] ES 没启动，也找不到 %ES_HOME%\start-es.bat
    echo       检索会自动降级走 MySQL LIKE，页面会标明 MySQL 降级匹配。
    goto :es_ok
)
echo [4/5] Elasticsearch 未启动，正在拉起 ... 首次约 20-40 秒，别关那个最小化窗口
start "Elasticsearch" /min "%ES_HOME%\start-es.bat"
call :wait_es

:es_ok

rem ---------- 5. 端口占用检查 / 启动 Flask ----------
netstat -ano | findstr /c:"LISTENING" | findstr /c:":%APP_PORT%" >nul
if errorlevel 1 goto :run_app

echo [5/5] [!] 端口 %APP_PORT% 已被占用，服务可能已经在跑了。
echo       这次直接给你打开页面。要重启的话，先双击 stop.bat 再跑本脚本。
echo.
start http://127.0.0.1:%APP_PORT%/
"%PING%" -n 3 127.0.0.1 >nul
exit /b 0

:run_app
echo [5/5] 启动 Flask ...  地址 http://127.0.0.1:%APP_PORT%/
echo.
echo       停止服务: 在本窗口按 Ctrl+C，或直接关掉本窗口
echo       重建索引: 检索页点重建索引，或 curl -X POST http://127.0.0.1:%APP_PORT%/api/sync
echo.

rem 等 3 秒再开浏览器，避免页面比服务先到
start "" cmd /c "%PING% -n 4 127.0.0.1 >nul & start http://127.0.0.1:%APP_PORT%/"

cd /d "%~dp0backend"
"%PY%" app.py
set "RC=%errorlevel%"

echo.
echo ------------------------------------------------------------
echo 服务已退出，返回码 %RC%
if not "%RC%"=="0" echo 如果不是你自己按 Ctrl+C 停的，把上面的报错发我。
echo ------------------------------------------------------------
pause
exit /b %RC%

rem ============================================================
rem  等待 ES 就绪: 最多 40 次 x 2 秒
rem ============================================================
:wait_es
set /a _n=0
:wait_es_loop
curl -s -m 2 http://127.0.0.1:9200 >nul 2>&1
if not errorlevel 1 (
    echo       ES 已就绪  http://127.0.0.1:9200
    goto :eof
)
set /a _n+=1
if %_n% geq 40 (
    echo       [!] 等了 80 秒还没起来，先继续启动服务，检索会自动降级 MySQL
    goto :eof
)
"%PING%" -n 3 127.0.0.1 >nul
goto :wait_es_loop
