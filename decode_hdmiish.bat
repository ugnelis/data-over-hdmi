@echo off
powershell -Command "Write-Host 'Decoding output_hdmiish.avi' -ForegroundColor Green"
python .\src\decoder.py --input-video .\output_hdmiish.avi
