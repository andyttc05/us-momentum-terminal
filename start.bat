@echo off
setlocal
cd /d "%~dp0"

rem Ready means: interpreter runs, packages import, completion marker present
rem and the compiled frontend exists. install.py --check tests all of them.
".venv\Scripts\python.exe" -c "" >nul 2>&1
if errorlevel 1 goto setup
".venv\Scripts\python.exe" install.py --check >nul 2>&1
if errorlevel 1 goto setup
goto run

:setup
echo Preparing the Python environment.
echo This needs internet, takes about a minute and only happens once.

set "BOOT="
py -3.13 -c "import sys" >nul 2>&1
if not errorlevel 1 set "BOOT=py -3.13"

if not defined BOOT (
  py -3.12 -c "import sys" >nul 2>&1
  if not errorlevel 1 set "BOOT=py -3.12"
)

if not defined BOOT (
  py -3.11 -c "import sys" >nul 2>&1
  if not errorlevel 1 set "BOOT=py -3.11"
)

if not defined BOOT (
  python -c "import sys; raise SystemExit(0 if sys.version_info[:2] in ((3,11),(3,12),(3,13)) else 1)" >nul 2>&1
  if not errorlevel 1 set "BOOT=python"
)

if not defined BOOT (
  echo.
  echo No Python 3.11, 3.12 or 3.13 was found on this computer.
  echo Install one from https://www.python.org/downloads/ and run start.bat again.
  pause
  exit /b 1
)

echo Using %BOOT%
%BOOT% install.py
if errorlevel 1 goto failed

".venv\Scripts\python.exe" install.py --check
if errorlevel 1 goto incomplete
goto run

:failed
echo.
echo Setup did not finish, so the application cannot start yet.
echo Run install.py in this folder to see the full message, then run start.bat again.
pause
exit /b 1

:incomplete
echo.
echo The environment is still not ready. Correct the points listed above and run start.bat again.
pause
exit /b 1

:run
echo Starting US Momentum Terminal...
".venv\Scripts\python.exe" -m backend.server --open
if errorlevel 1 pause
