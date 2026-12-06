@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 exit /b 1
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 start_local.py %*
) else (
  python start_local.py %*
)
set "rc=%errorlevel%"
if not "%rc%"=="0" (
  echo.
  echo Performance LAB failed to start. See the error above.
  pause
)
exit /b %rc%
