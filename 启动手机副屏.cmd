@echo off
chcp 65001 >nul
rem 启动「手机副屏」守护进程：插上数据线就会自动把桌面投到手机
cd /d "%~dp0"
set PY=%~dp0\.venv\Scripts\pythonw.exe
if not exist "%PY%" set PY=pythonw

tasklist /fi "imagename eq pythonw.exe" 2>nul | find /i "pythonw.exe" >nul
echo 正在启动守护进程 ...
start "" "%PY%" "%~dp0agent.py"
timeout /t 2 >nul
echo 完成。现在用数据线把手机连到电脑即可。
echo   - 手机端会自动打开「手机副屏」App
echo   - Wi-Fi 使用时，在手机浏览器打开 http://本机IP:8787/ （IP 见项目说明）
echo.
pause