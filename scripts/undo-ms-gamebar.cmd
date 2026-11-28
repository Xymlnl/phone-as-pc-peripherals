@echo off
rem 撤销 fix-ms-gamebar.cmd 做的注册表改动
setlocal
reg delete "HKCU\Software\Classes\ms-gamebar" /f >nul 2>&1
echo [完成] 已删除 ms-gamebar 的静默处理器
exit /b 0
