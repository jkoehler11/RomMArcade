@echo off
cd /d "%LOCALAPPDATA%\Programs\RomMArcade"
RomMArcade.exe > C:\Users\build\app.log 2>&1
echo EXIT %ERRORLEVEL% >> C:\Users\build\app.log
