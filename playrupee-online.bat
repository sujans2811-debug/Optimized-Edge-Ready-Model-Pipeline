@echo off
rem Puts Playrupee online for the Vercel page. Edit the two addresses below once.
rem Needs ngrok installed and signed in (see START_HERE.md). Close both windows to go offline.
cd /d "%~dp0"
set PLAYRUPEE_ORIGINS=https://CHANGE-ME.vercel.app
set TUNNEL=retiree-crux-decent.ngrok-free.dev
set PY=python
if exist C:\unsloth_env\Scripts\python.exe set PY=C:\unsloth_env\Scripts\python.exe
%PY% -c "import requests" 2>nul || %PY% -m pip install requests
start "ngrok tunnel" ngrok http --url=%TUNNEL% 8000
%PY% playrupee\server.py --no-browser
pause
