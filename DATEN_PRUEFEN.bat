@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
    py -3 pruefe_laden.py
) else (
    python pruefe_laden.py
)
pause
endlocal
