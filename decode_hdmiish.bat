@echo off
python .\src\decoder.py --input-video .\output_hdmiish.avi %*
exit /b %errorlevel%
