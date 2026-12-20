@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto python
py -3 app.py --open
if errorlevel 1 goto failed
exit /b 0
:python
python app.py --open
if errorlevel 1 goto failed
exit /b 0
:failed
echo Gold Radar could not start. Check Python 3.10 or newer is installed and port 8765 is available.
pause
exit /b 1
