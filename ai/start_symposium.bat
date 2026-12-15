@echo off
cd /d "%~dp0"
title AquaSync AI - REAL pumps
set "PY=python"
if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
"%PY%" -c "import numpy, sklearn" >nul 2>&1
if errorlevel 1 goto missing
echo Make sure this laptop is joined to the AquaSync-AI Wi-Fi and the ESP32 is powered.
echo Starting AquaSync AI - REAL pumps ...
echo The dashboard opens in your browser at http://localhost:8000
echo Keep this window open. Close it or press Ctrl+C to stop.
start "" http://localhost:8000
"%PY%" server.py --mode hil --pulse-scale 0.5
pause
exit /b 0
:missing
echo Python with numpy and scikit-learn was not found.
echo With internet, open a terminal in this folder and run:
echo     python -m pip install -r requirements.txt
pause
