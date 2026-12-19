@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if not errorlevel 1 (
    python -m pip install -r requirements.txt
    if errorlevel 1 pause
    exit /b
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m pip install -r requirements.txt
    if errorlevel 1 pause
    exit /b
)

echo Python 3 was not found. Install Python and enable Add Python to PATH.
pause
exit /b 1
