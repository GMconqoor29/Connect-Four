@echo off
title Connect Four - GUI Demo - Mock Server
pushd "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto missing
.venv\Scripts\python.exe scripts\demo_gui.py
popd
pause
exit /b
:missing
echo Missing project virtual environment .venv. Install requirements first.
popd
pause
exit /b 1
