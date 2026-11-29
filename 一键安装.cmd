@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title 手机当电脑外设 - 一键安装

rem ---------- 免安装版：已经内置 Python 和全部依赖，跳过安装 ----------
if exist "%~dp0runtime\python\python.exe" (
  echo ==================================================
  echo    这是「免安装版」，已经自带 Python 和全部依赖
  echo ==================================================
  echo.
  echo 不用安装任何东西，直接双击「启动手机副屏.cmd」就能用。
  echo.
  echo 想装虚拟手柄驱动的话，双击「安装手柄驱动.cmd」。
  echo.
  pause
  exit /b 0
)

echo ==================================================
echo    手机当电脑外设  ·  一键安装
echo ==================================================
echo.

rem ---------- 1. 找 Python（优先问 py 启动器，再问 PATH，最后扫常见安装位置）----------
set "PY="
for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%i"
if not defined PY (
  for /f "delims=" %%i in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%i"
)
if not defined PY (
  for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~d\python.exe" set "PY=%%~d\python.exe"
  )
)
if not defined PY (
  for /d %%d in ("C:\Python3*") do (
    if exist "%%~d\python.exe" set "PY=%%~d\python.exe"
  )
)
if not defined PY (
  for /d %%d in ("%ProgramFiles%\Python3*") do (
    if exist "%%~d\python.exe" set "PY=%%~d\python.exe"
  )
)

if not defined PY (
  echo [x] 没找到 Python。
  echo.
  echo     请先安装 Python：
  echo       Windows 10 / 11：装 3.12 或更新版本
  echo       Windows 7 / 8 / 8.1：最高只能装 Python 3.8.10（3.9 以后不支持老系统）
  echo       https://www.python.org/downloads/
  echo     安装第一页最下面那个 "Add python.exe to PATH" 一定要勾上。
  echo.
  echo     装完关掉这个窗口，重新双击「一键安装.cmd」。
  echo.
  pause
  exit /b 1
)

echo [1/3] Python 环境
"%PY%" -V
echo       位置: %PY%
"%PY%" -c "import sys;sys.exit(0 if sys.version_info>=(3,8) else 1)" >nul 2>nul
if errorlevel 1 (
  echo.
  echo [x] 这个 Python 版本太老，最低要 3.8。
  echo.
  pause
  exit /b 1
)
"%PY%" -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo       [!] Python 3.8/3.9 只在老系统上才需要；能用 3.10+ 就用 3.10+。
)

rem ---------- 系统版本（Windows 7 没有 Windows Graphics Capture，走 GDI 抓屏）----------
set "WINREL="
for /f "delims=" %%i in ('"%PY%" -c "import platform;print(platform.release())" 2^>nul') do set "WINREL=%%i"
if "!WINREL!"=="7" (
  echo.
  echo       [i] 检测到 Windows 7：
  echo           - 抓屏会自动改用 GDI（没有 Windows Graphics Capture），能正常用
  echo           - 只能镜像主屏，不能做扩展屏（虚拟显示器要 Win10 以上）
  echo           - 帧率建议 20 左右，画质 50 左右
)
if "!WINREL!"=="8" (
  echo.
  echo       [i] 检测到 Windows 8：抓屏用 GDI，只能镜像，不能扩展屏。
)
if "!WINREL!"=="8.1" (
  echo.
  echo       [i] 检测到 Windows 8.1：抓屏用 GDI，只能镜像，不能扩展屏。
)
echo.

rem ---------- 2. 建虚拟环境 ----------
if not exist ".venv\Scripts\python.exe" (
  echo [2/3] 正在创建运行环境 .venv ...
  "%PY%" -m venv .venv
  if errorlevel 1 (
    echo [x] 创建失败，请检查 Python 安装是否完整。
    pause
    exit /b 1
  )
) else (
  echo [2/3] 运行环境已存在，跳过创建
)
echo.

rem ---------- 3. 装依赖 ----------
echo [3/3] 正在安装依赖（第一次需要几分钟，请耐心等）...
echo.
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet --disable-pip-version-check
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
  echo.
  echo [x] 依赖安装失败，最常见的原因是网络。
  echo     可以换国内镜像重试：
  echo.
  echo     .venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  echo.
  pause
  exit /b 1
)

echo.
echo 正在自检 ...
".venv\Scripts\python.exe" -c "import numpy, PIL, soundcard, websocket"
if errorlevel 1 (
  echo [x] 自检没通过，请把上面的报错发给作者。
  pause
  exit /b 1
)
echo       基础依赖就绪

".venv\Scripts\python.exe" -c "import windows_capture" >nul 2>nul
if errorlevel 1 (
  echo       WGC 抓屏不可用，将自动改用 GDI 抓屏（Windows 7/8/8.1 上正常）
) else (
  echo       WGC 抓屏可用
)

".venv\Scripts\python.exe" -c "import vgamepad" >nul 2>nul
if errorlevel 1 (
  echo       [!] 没有 vgamepad，手柄功能不可用（其它功能不受影响）
) else (
  echo       手柄模块就绪
)

if exist "tools\platform-tools\adb.exe" (
  echo       adb 已内置
) else (
  echo       [!] 没找到 tools\platform-tools\adb.exe，USB 连接会不可用
)

echo.
echo ==================================================
echo    安装完成
echo ==================================================
echo.
echo  接下来：
echo    1) 把 PhoneMonitor.apk 装到手机上（包里有）
echo    2) 想用手柄的话，双击「安装手柄驱动.cmd」装一次驱动（需要管理员）
echo    3) 用数据线把手机连到电脑
echo    4) 双击「启动手机副屏.cmd」
echo.
pause
