@echo off
rem Double-click to start Playrupee. Close this window to stop it.
cd /d "%~dp0"
set PY=python
if exist C:\unsloth_env\Scripts\python.exe set PY=C:\unsloth_env\Scripts\python.exe
%PY% -c "import requests" 2>nul || %PY% -m pip install requests
%PY% playrupee\server.py
pause
