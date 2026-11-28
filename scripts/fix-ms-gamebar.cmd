@echo off
rem Silence the Windows dialog: "Get an app to open this 'ms-gamebar' link"
rem
rem Cause: something opens the ms-gamebar: URI (Xbox Game Bar). Game Bar is
rem not installed on this PC, so Windows shows a "no app" dialog.
rem
rem Fix: register a do-nothing handler for ms-gamebar: under HKCU (no admin
rem needed). It also appends a timestamp to %TEMP%\dsh-gamebar.log so we can
rem see when it gets triggered. Undo with undo-ms-gamebar.cmd.
setlocal
set "LOG=%TEMP%\dsh-gamebar.log"

reg add "HKCU\Software\Classes\ms-gamebar" /ve /d "URL:ms-gamebar" /f >nul
reg add "HKCU\Software\Classes\ms-gamebar" /v "URL Protocol" /d "" /f >nul
reg add "HKCU\Software\Classes\ms-gamebar\shell\open\command" /ve /d "cmd.exe /c echo %%DATE%% %%TIME%% %%*>> \"%LOG%\"" /f >nul

if errorlevel 1 (
  echo [FAIL] cannot write registry
  exit /b 1
)
echo [OK] ms-gamebar is now registered to a silent handler.
echo      Trigger log: %LOG%
echo      Undo: undo-ms-gamebar.cmd
exit /b 0
