@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 查看配对码

echo.
echo   配对码 = 手机第一次用 Wi-Fi 连这台电脑时要输的 6 位数字。
echo   用数据线的手机不用输（走本机回环，直接放行）。
echo.

set "PAIR="
for /f "delims=" %%p in ('powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\show_pair_code.ps1"') do set "PAIR=%%p"

if /i "%PAIR%"=="__OFF__" (
  echo    配对鉴权现在是关掉的（启动时带了 --no-auth）。
  echo    这种情况下局域网里任何设备都能直接连，不需要配对码。
) else if defined PAIR (
  echo    当前配对码:  %PAIR%
  echo.
  echo   在手机的配对界面上输这 6 位数字就行。
) else (
  echo   拿不到配对码：电脑端的服务好像没在运行。
  echo   先双击「启动手机副屏.cmd」，等服务起来，再回来双击这个。
)

echo.
echo   说明：
echo     - 服务每次重启都会换一个新配对码；
echo     - 配对过的手机不用再输（令牌存在手机浏览器里，十年有效）；
echo     - 手机清缓存 / 换浏览器 / 换手机，才需要重新配对一次。
echo.
pause