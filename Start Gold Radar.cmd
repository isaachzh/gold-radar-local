@echo off
setlocal
cd /d "%~dp0"
set "PY=py -3"
where py >nul 2>nul || set "PY=python"
%PY% --version >nul 2>nul
if errorlevel 1 goto nopython
%PY% -c "import websocket" >nul 2>nul
if not errorlevel 1 goto run
echo First start: installing the package for streaming prices...
%PY% -m pip install --quiet --disable-pip-version-check --retries 0 --timeout 15 -r requirements.txt
if errorlevel 1 echo Not installed. Gold Radar still works and asks for prices every two minutes.
:run
%PY% app.py --open %*
if not errorlevel 1 exit /b 0
goto failed
:nopython
echo Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/
:failed
echo Gold Radar could not start.
pause
exit /b 1
