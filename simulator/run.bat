@echo off
rem Start the simulator. Arguments are passed through, e.g.:
rem   run.bat                 auto-detect Pico by USB VID
rem   run.bat --port COM5     use a specific port
rem   run.bat --fake          no hardware, use the fake Pico
rem   run.bat --run 2 --repeat 10 --exit-when-done
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo [ERROR] .venv not found. Run setup.bat first.
    pause
    exit /b 1
)

.venv\Scripts\python main.py %*
if errorlevel 1 pause
