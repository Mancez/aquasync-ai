@echo off
cd /d "%~dp0"
title AquaSync AI - ESP32 test mode
set "LOG=%~dp0launcher_log.txt"
echo ===== %date% %time% ===== > "%LOG%"
set "PY="
if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
if defined PY set "CONDA=%USERPROFILE%\anaconda3"
if defined CONDA set "PATH=%CONDA%;%CONDA%\Library\mingw-w64\bin;%CONDA%\Library\usr\bin;%CONDA%\Library\bin;%CONDA%\Scripts;%CONDA%\bin;%PATH%"
if not defined PY if exist "C:\Python315\python.exe" set "PY=C:\Python315\python.exe"
if not defined PY set "PY=python"
echo Python: %PY% >> "%LOG%"
"%PY%" --version >> "%LOG%" 2>&1
"%PY%" -c "import numpy, sklearn; print('numpy', numpy.__version__, 'sklearn', sklearn.__version__)" >> "%LOG%" 2>&1
if errorlevel 1 goto missing
echo Make sure this laptop is joined to the AquaSync-AI Wi-Fi and the ESP32 is powered.
echo Starting AquaSync AI - ESP32 runs its own controller, laptop adds the AI ...
echo On the dashboard: Control = Automatic, then tap Test mode ON, then pick a scenario.
echo The dashboard opens in your browser in a few seconds: http://localhost:8000
echo Keep this window open. Close it or press Ctrl+C to stop.
echo starting server >> "%LOG%"
"%PY%" server.py --mode live --open 2>> "%LOG%"
echo server stopped, exit code %errorlevel% >> "%LOG%"
pause
exit /b 0
:missing
echo MISSING PACKAGES >> "%LOG%"
echo Python with numpy and scikit-learn was not found.
echo With internet, open a terminal in this folder and run:
echo     python -m pip install -r requirements.txt
pause
