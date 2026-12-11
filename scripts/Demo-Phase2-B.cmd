@echo off
title Connect Four - Phase 2 - Nguyen Duc Hoang
wsl -d Ubuntu -u root -- service postgresql start
if errorlevel 1 goto failed
pushd "%~dp0.."
wsl -d Ubuntu -- python3 scripts/demo_phase2_b.py
set "demo_exit=%errorlevel%"
popd
if not "%demo_exit%"=="0" goto failed
echo.
echo Demo hoan tat. Ban co the cuon len de xem PostgreSQL, unit test va engine.
pause
exit /b 0
:failed
echo Demo failed. Please read the error above.
pause
exit /b 1
