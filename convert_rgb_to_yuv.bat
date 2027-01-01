@echo off
setlocal
REM Keep offsets even for YUV 4:2:0.
set /a "PAD_LEFT=(%RANDOM% %% 26)*2"
set /a "PAD_RIGHT=(%RANDOM% %% 26)*2"
set /a "PAD_TOP=(%RANDOM% %% 26)*2"
set /a "PAD_BOTTOM=(%RANDOM% %% 26)*2"
echo Padding left=%PAD_LEFT% right=%PAD_RIGHT% top=%PAD_TOP% bottom=%PAD_BOTTOM%

ffmpeg -n -i "output.avi" ^
-vf "colorspace=all=bt709:iall=bt709:fast=1,format=yuv420p,setrange=tv,pad=iw+%PAD_LEFT%+%PAD_RIGHT%:ih+%PAD_TOP%+%PAD_BOTTOM%:%PAD_LEFT%:%PAD_TOP%:black" ^
-color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 ^
-c:v libx264 -crf 0 -preset veryslow -an ^
"output_hdmiish.avi"
exit /b %errorlevel%
