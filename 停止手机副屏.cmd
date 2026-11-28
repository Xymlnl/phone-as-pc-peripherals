@echo off
chcp 65001 >nul
rem 停止「手机副屏」：守护进程和主机端服务一起关掉
echo 正在停止手机副屏 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*phone-monitor*agent.py*' -or $_.CommandLine -like '*phone-monitor*server.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo 已停止。手机上的画面会停在最后一帧，重新连接后自动恢复。
timeout /t 2 >nul