@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在保存当前桌面图标布局 ...
.\.venv\Scripts\python.exe icon_layout.py save
echo.
echo 以后图标被弄乱了，运行「桌面图标-恢复布局.cmd」就能摆回来。
timeout /t 3 >nul