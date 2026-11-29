@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 启动手机副屏

rem 免安装版自带 runtime\python，优先用它；小包用 .venv
set "PYW=%~dp0runtime\python\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0runtime\python\python.exe"
if not exist "%PYW%" set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0.venv\Scripts\python.exe"

if not exist "%PYW%" (
  echo 还没装运行环境。
  echo   免安装版：把压缩包完整解压出来再双击这个（别在压缩包里直接点）
  echo   小包：先双击「一键安装.cmd」，装完再回来双击这个
  echo.
  pause
  exit /b 1
)

rem ---------- 便携版先自检一下：Python 能不能起来 ----------
if exist "%~dp0runtime\python\python.exe" (
  "%~dp0runtime\python\python.exe" -c "import sys" >nul 2>nul
  if errorlevel 1 (
    echo [x] 内置的 Python 起不来。
    echo.
    echo     最常见的原因：Windows 7 缺少 VC++ 运行库（通用 C 运行库）。
    echo     装一下微软官方的 vc_redist.x64.exe 就好，地址：
    echo       https://aka.ms/vs/17/release/vc_redist.x64.exe
    echo     装完再双击这个文件。
    echo.
    echo     如果是"找不到 api-ms-win-crt-*.dll"，就是这个原因。
    echo.
    pause
    exit /b 1
  )
)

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