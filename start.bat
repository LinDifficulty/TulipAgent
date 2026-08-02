@echo off
title TulipAgent Launcher
color 0A

echo ============================================
echo         TulipAgent Launcher
echo ============================================
echo.

cd /d "%~dp0"

:: Start backend
echo [1/2] Starting backend (http://localhost:8000)...
start "TulipAgent-Backend" cmd /k "cd /d %~dp0 && uv run main.py"

timeout /t 4 /nobreak >nul

:: Start frontend
echo [2/2] Starting frontend (http://localhost:3000)...
start "TulipAgent-Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

echo.
echo ============================================
echo   Backend:  http://localhost:8000
echo   API Doc:  http://localhost:8000/docs
echo   Frontend: http://localhost:3000
echo ============================================
echo.
echo   Press any key to stop all services...

pause >nul

:: Stop all services
call "%~dp0stop.bat"
exit
