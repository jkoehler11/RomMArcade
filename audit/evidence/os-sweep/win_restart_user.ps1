$ErrorActionPreference = 'Continue'
schtasks /End /TN RomMArcade 2>$null
Start-Sleep 2
taskkill /F /IM RomMArcade.exe 2>$null
Start-Sleep 2
schtasks /Delete /TN RomMArcade /F
schtasks /Create /TN RomMArcade /TR "C:\Users\build\start_app.bat" /SC ONCE /ST 00:00 /RU build /RL LIMITED /IT /F
schtasks /Run /TN RomMArcade
Start-Sleep 25
$p = Get-Process RomMArcade | Select-Object -First 1
"pid=" + $p.Id + " elevated_window=" + $p.MainWindowTitle
try { $s = Invoke-RestMethod http://127.0.0.1:8790/api/status -TimeoutSec 8; "version=" + $s.version + " build=" + $s.build } catch { "api=down " + $_.Exception.Message }
"core_win=" + (Test-Path 'C:\RetroArch-Win64\cores\pcsx_rearmed_libretro.dll')
