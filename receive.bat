@echo off
setlocal
set "PATH=%~dp0.venv\Scripts;%~dp0venv\Scripts;%PATH%"
python "%~dp0src\receive_hdmi.py" %*
exit /b %errorlevel%
