@echo off
powershell -Command "Write-Host 'Decoding output_hdmiish.mp4' -ForegroundColor Green"
python .\src\decoder.py --input-video .\output_hdmiish.mp4
