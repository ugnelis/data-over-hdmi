@echo off
setlocal
set "SOURCE=%~1"
if not defined SOURCE set "SOURCE=README.md"
python .\src\encoder.py --input-file "%SOURCE%" --output-video .\output.avi
if errorlevel 1 exit /b 1
call .\convert_rgb_to_yuv.bat
if errorlevel 1 exit /b 1
vlc output_hdmiish.avi
