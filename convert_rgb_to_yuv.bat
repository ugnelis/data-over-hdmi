@echo off
powershell -Command "Write-Host 'Converting RGB to YUV and adding padding' -ForegroundColor Green"

REM Generate random padding values (0-50 pixels)
set /a PAD_LEFT=%RANDOM% %% 51
set /a PAD_RIGHT=%RANDOM% %% 51
set /a PAD_TOP=%RANDOM% %% 51
set /a PAD_BOTTOM=%RANDOM% %% 51

powershell -Command "Write-Host 'Adding random padding: Left=%PAD_LEFT%, Right=%PAD_RIGHT%, Top=%PAD_TOP%, Bottom=%PAD_BOTTOM%' -ForegroundColor Green"

ffmpeg -y -i "output.avi" ^
-vf "colorspace=all=bt709:iall=bt709:fast=1,format=yuv420p,setrange=tv,pad=iw+%PAD_LEFT%+%PAD_RIGHT%:ih+%PAD_TOP%+%PAD_BOTTOM%:%PAD_LEFT%:%PAD_TOP%:black" ^
-color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 ^
-c:v libx264 -crf 0 -preset veryslow -c:a copy ^
"output_hdmiish.avi"

