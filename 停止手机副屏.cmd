@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 停止手机副屏

echo 正在停止手机副屏 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$b = '%~dp0'; Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -and $_.CommandLine.Contains($b) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

echo 已停止。手机上的画面会停在最后一帧，重新连接后自动恢复。
timeout /t 2 >nul 2>nul