@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import pypdf, openpyxl, reportlab, flask, waitress" >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" server.py --open
if not errorlevel 1 exit /b 0
:failed
echo Could not start. Check that Python 3.10+ is installed and review the message above.
pause
exit /b 1
