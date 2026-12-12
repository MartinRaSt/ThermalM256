@echo off
rem Start M256 Thermal Studio (project venv, src on PYTHONPATH).
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
venv\Scripts\python.exe -m m256app %*
if errorlevel 1 pause
