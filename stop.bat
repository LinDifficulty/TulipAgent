@echo off
title Stop TulipAgent

echo ============================================
echo   Stopping all TulipAgent services...
echo ============================================

:: Kill backend window
taskkill /FI "WINDOWTITLE eq TulipAgent-Backend*" /T /F 2>nul && echo [OK] Backend stopped || echo [!] Backend not running

:: Kill frontend window
taskkill /FI "WINDOWTITLE eq TulipAgent-Frontend*" /T /F 2>nul && echo [OK] Frontend stopped || echo [!] Frontend not running

:: Kill launcher window
taskkill /FI "WINDOWTITLE eq TulipAgent Launcher" /T /F 2>nul

:: Kill any process on port 8000
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000.*LISTENING" 2^>nul') do (
    taskkill /PID %%a /F 2>nul && echo [OK] Port 8000 released
)

:: Kill any process on port 3000
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":3000.*LISTENING" 2^>nul') do (
    taskkill /PID %%a /F 2>nul && echo [OK] Port 3000 released
)

echo.
echo ============================================
echo   All services stopped.
echo ============================================

timeout /t 2 /nobreak >nul
exit
