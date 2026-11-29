@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 安装虚拟手柄驱动

echo ==================================================
echo    ViGEmBus 虚拟手柄驱动
echo ==================================================
echo.
echo 说明：
echo   - 装了之后，手机才能被电脑当成一个真的 Xbox 360 手柄
echo   - 不装也能用其他模式（投屏 / 指针 / 键盘 / 麦克风 / 听筒），只是没有手柄
echo   - 安装需要管理员权限，Windows 会弹一次 UAC 确认
echo   - 装完建议重启一次电脑
echo.

if not exist "driver\ViGEmBusSetup_x64.msi" (
  echo [x] 没找到 driver\ViGEmBusSetup_x64.msi
  echo     可以去 https://github.com/nefarius/ViGEmBus/releases 自己下载安装
  echo.
  pause
  exit /b 1
)

net session >nul 2>&1
if errorlevel 1 (
  echo 需要管理员权限，正在重新以管理员身份打开 ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

echo 正在安装 ...
msiexec /i "driver\ViGEmBusSetup_x64.msi" /qb
if errorlevel 1 (
  echo.
  echo [x] 安装失败（返回码 %errorlevel%）。可以手动双击 driver\ViGEmBusSetup_x64.msi 试试。
) else (
  echo.
  echo [OK] 装好了，建议重启一次电脑
)
echo.
pause