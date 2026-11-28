@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在按上次保存的布局摆放桌面图标 ...
.\.venv\Scripts\python.exe icon_layout.py restore
timeout /t 3 >nul