@echo off
cd /d "%~dp0"
python -m venv .venv || goto error
.venv\Scripts\python -m pip install -r requirements.txt || goto error
.venv\Scripts\python run.py || goto error
.venv\Scripts\python report.py || goto error
.venv\Scripts\python -m unittest || goto error
start "" "output\dashboard.html"
exit /b 0
:error
pause
exit /b 1
