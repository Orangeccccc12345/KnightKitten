@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_CMD=python"
where python >nul 2>nul
if errorlevel 1 (
    where py >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_CMD=py -3"
    ) else (
        echo Python was not found. Install Python 3 and enable Add Python to PATH.
        pause
        exit /b 1
    )
)

%PYTHON_CMD% -m pip install --upgrade pyinstaller
if errorlevel 1 (pause & exit /b 1)

%PYTHON_CMD% -m PyInstaller --noconfirm --clean --onefile --windowed --name KnightKitten --distpath "dist\SummonRelease" --workpath "build\SummonRelease" --specpath "build\SummonRelease" --add-data "%CD%\roles;roles" desktop_pet.py
if errorlevel 1 (pause & exit /b 1)

echo.
echo Portable app created: dist\SummonRelease\KnightKitten.exe
echo Copy that EXE to another Windows 10 or 11 computer and double-click it to run.
pause
