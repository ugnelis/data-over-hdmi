@echo off
powershell -Command "Write-Host 'Encoding file and converting to YUV' -ForegroundColor Green"
python .\src\encoder.py --input-file .\sample.pdf --output-video .\output.avi
.\convert_rgb_to_yuv.bat
vlc output_hdmiish.avi
