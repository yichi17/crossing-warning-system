@echo off
rem First-time setup: create .venv, install packages, run self-tests.
cd /d "%~dp0"

if exist .venv\Scripts\python.exe goto install

echo Creating .venv ...
set "PYEXE="
py -3.12 -c "import sys" >nul 2>nul && set "PYEXE=py -3.12"
if not defined PYEXE (
    python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
    echo [ERROR] Python 3.10 or newer not found ^(3.12 recommended^).
    echo         Install it from python.org and tick "Add python.exe to PATH", then run setup.bat again.
    pause
    exit /b 1
)
%PYEXE% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Could not create .venv with %PYEXE%.
    pause
    exit /b 1
)

:install
echo Installing packages ...
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo [ERROR] pip install failed. Check the network and try again.
    pause
    exit /b 1
)

echo Running self-tests ^(about 15 s^) ...
.venv\Scripts\python -m pytest -q
if errorlevel 1 (
    echo [ERROR] Self-tests failed. Send the output above to the simulator owner.
    pause
    exit /b 1
)

echo.
echo Setup OK. Use run.bat to start the simulator ^(run.bat --fake for no hardware^).
pause
