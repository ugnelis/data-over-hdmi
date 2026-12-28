@echo off
powershell -Command "Write-Host 'Encoding file' -ForegroundColor Green"
python .\src\encoder.py --input-file .\sample.pdf --output-video .\output.avi
vlc output.avi
