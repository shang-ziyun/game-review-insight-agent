@echo off
cd /d "%~dp0"
echo Starting Tap Guide Agent at http://127.0.0.1:8000
echo Close this window to stop the server.
python -m app.server
pause
