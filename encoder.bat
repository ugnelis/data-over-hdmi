@echo off
powershell -Command "Write-Host 'Encoding file' -ForegroundColor Green"
python .\src\encoder.py --input-file .\sample_small.pdf --output-video .\output.mp4
vlc output.mp4
