@echo off
rem Start the M256 thermal GUI (uses venv if present).
cd /d "%~dp0"
if exist venv\Scripts\python.exe (venv\Scripts\python.exe src\m256_gui.py) else (python src\m256_gui.py)
if errorlevel 1 pause
