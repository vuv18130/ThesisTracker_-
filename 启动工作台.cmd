@echo off
setlocal
set "PYTHONUTF8=1"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
pushd "%~dp0" || exit /b 1
set "APPDIR="
for /d %%D in (03_*) do if exist "%%D\start_dashboard.py" set "APPDIR=%%~fD"
if not defined APPDIR goto failed
cd /d "%APPDIR%" || goto failed
set "VENV=.venv\Scripts\python.exe"
if exist "%VENV%" "%VENV%" -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if exist "%VENV%" if not errorlevel 1 goto ready
echo Creating a local Python environment for ThesisTracker...
py -3 -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if errorlevel 1 goto fallback
py -3 -m venv .venv || goto failed
goto ready
:fallback
python -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1 || goto failed
python -m venv .venv || goto failed
:ready
"%VENV%" start_dashboard.py %*
if errorlevel 1 goto failed
popd
exit /b 0
:failed
echo Could not start ThesisTracker. Check Python 3.11+ and see 03_*/README.md.
popd
if "%~1"=="" pause
exit /b 1
