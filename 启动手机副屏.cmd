@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 启动手机副屏

if not exist ".venv\Scripts\python.exe" (
  echo 还没装运行环境。
  echo 请先双击「一键安装.cmd」，装完再回来双击这个。
  echo.
  pause
  exit /b 1
)

set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0.venv\Scripts\python.exe"

echo 正在启动守护进程 ...
start "" "%PYW%" "%~dp0agent.py"
timeout /t 2 >nul 2>nul

if exist "%~dp0scripts\watchdog.py" (
  set "WD="
  for /f %%i in ('powershell -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*watchdog.py*' }) { 'yes' }"') do set "WD=%%i"
  if not defined WD (
    start "" "%PYW%" "%~dp0scripts\watchdog.py"
    echo 看门狗已启动（守护进程万一掉了，30 秒内自动拉起）
  )
)

echo.
echo 完成。现在用数据线把手机连到电脑即可：
echo   - 手机会自动打开画面
echo   - 用 Wi-Fi 的话，在手机浏览器打开 http://本机IP:8787/
echo.
pause