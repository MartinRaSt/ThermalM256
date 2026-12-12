@echo off
rem Run the full test suite (GUI tests run offscreen).
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
set QT_QPA_PLATFORM=offscreen
venv\Scripts\python.exe -m pytest -q %*
if errorlevel 1 pause
