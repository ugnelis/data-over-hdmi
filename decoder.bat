@echo off
python .\src\decoder.py --input-video .\output.avi %*
exit /b %errorlevel%
