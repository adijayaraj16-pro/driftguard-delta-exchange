@echo off
rem One-time setup for teammates: creates .venv and installs the dashboard requirements.
cd /d "%~dp0"
python -m venv .venv || (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r dashboard\requirements.txt
echo.
echo Setup done. Now double-click START_DEMO.bat (or START_DEMO_OFFLINE.bat with no internet).
pause
