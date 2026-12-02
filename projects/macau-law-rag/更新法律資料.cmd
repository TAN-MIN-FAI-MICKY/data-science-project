@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"

if not exist ".venv\Scripts\python.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -File ".\bootstrap.ps1"
    if errorlevel 1 goto failed
) else (
    rem Reinstall the editable project so a moved checkout cannot keep an old source path.
    ".venv\Scripts\python.exe" -m pip install -q -e .
    if errorlevel 1 goto failed
)

echo.
".venv\Scripts\python.exe" scripts\update_laws.py
if errorlevel 1 goto failed

echo.
echo 更新及覆蓋清單已完成。法律效力仍須以官方資料另行核實。
pause
exit /b 0

:failed
echo.
echo 更新未完成。請查看上方錯誤；候選資料完成前會保留上一版語料及清單。
pause
exit /b 1
