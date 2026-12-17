@echo off
rem ============================================================
rem  Smart Study Room - Alembic helper (Windows)
rem
rem  Equivalent to:  .venv\Scripts\python.exe -m alembic <args>
rem  so the command works without activating the virtual
rem  environment and without hitting the PowerShell execution
rem  policy on Activate.ps1.
rem
rem  Usage (from anywhere):
rem      alembic.bat current
rem      alembic.bat history
rem      alembic.bat upgrade head
rem      alembic.bat downgrade -1
rem      alembic.bat check
rem      alembic.bat revision --autogenerate -m "add xxx"
rem
rem  Requires backend\.venv created by start.bat.
rem  ASCII only: Windows cmd may parse a .bat with the OEM code
rem  page, so keep messages in English.
rem ============================================================
setlocal EnableExtensions
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto :no_venv
if "%~1"=="" goto :usage

".venv\Scripts\python.exe" -m alembic %*
exit /b %ERRORLEVEL%

:usage
echo.
echo Usage: alembic.bat ^<command^> [options]
echo.
echo   alembic.bat current
echo   alembic.bat history
echo   alembic.bat upgrade head
echo   alembic.bat downgrade -1
echo   alembic.bat check
echo   alembic.bat revision --autogenerate -m "add xxx"
echo.
echo Alembic help:
echo.
".venv\Scripts\python.exe" -m alembic --help
set "RC=%ERRORLEVEL%"
echo.
echo Press any key to close this window.
pause >nul
exit /b %RC%

:no_venv
echo [ERROR] Virtual environment not found: backend\.venv
echo         Run start.bat first to create it, then try again.
echo.
echo Press any key to close this window.
pause >nul
exit /b 1
