@echo off
chcp 936 >nul
setlocal
set "APP_PORT=5000"

title 停止 中医医案文献检索馆

echo ============================================================
echo   停止后端服务（端口 %APP_PORT%）
echo ============================================================
echo.

set "FOUND="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /c:"LISTENING" ^| findstr /c:":%APP_PORT%"') do (
    echo 结束进程 PID %%p
    taskkill /f /pid %%p >nul 2>&1
    set "FOUND=1"
)

if not defined FOUND (
    echo 端口 %APP_PORT% 上没有服务在跑，不用停。
) else (
    echo.
    echo 已停止。Elasticsearch 要停的话，关掉那个最小化的 ES 窗口即可。
)
echo.
pause
