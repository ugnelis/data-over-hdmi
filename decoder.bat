@echo off
powershell -Command "Write-Host 'Decoding file' -ForegroundColor Green"
python .\src\decoder.py --input-video .\output.avi
