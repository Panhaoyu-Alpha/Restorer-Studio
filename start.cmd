@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.11+ is required. Install Python and enable "Add to PATH".
  pause
  exit /b 1
)
python -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>nul
if errorlevel 1 (
  echo Python 3.11+ is required.
  pause
  exit /b 1
)
python -c "import psutil, cryptography" >nul 2>nul
if errorlevel 1 (
  echo Installing required dependencies
  python -m pip install -r requirements.txt
  if errorlevel 1 goto error
)
python app.py %*
if errorlevel 1 goto error
exit /b 0
:error
echo.
echo Failed to start. Review the error above.
pause
exit /b 1
