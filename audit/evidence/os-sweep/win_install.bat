@echo off
C:\Users\build\ra-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL
echo INSTALL_EXIT %ERRORLEVEL% > C:\Users\build\install.log
