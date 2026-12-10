$ErrorActionPreference = 'SilentlyContinue'
"date=" + (Get-Date).ToString('o')
"host=" + $env:COMPUTERNAME
"user=" + $env:USERNAME
"== app install =="
$app = Join-Path $env:LOCALAPPDATA 'Programs\RomMArcade\RomMArcade.exe'
"app_exe=" + (Test-Path $app)
if (Test-Path $app) { "app_version=" + (Get-Item $app).VersionInfo.FileVersion }
"== processes =="
Get-Process RomMArcade | ForEach-Object { "pid=" + $_.Id + " start=" + $_.StartTime.ToString('o') }
"== listening =="
Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 8790,8765,8080 } | ForEach-Object { "listen=" + $_.LocalAddress + ":" + $_.LocalPort }
"== romm =="
"romm7676=" + (Test-NetConnection 192.168.86.30 -Port 7676).TcpTestSucceeded
"== retroarch paths =="
"ra_portable=" + (Test-Path 'C:\RetroArch-Win64')
"ra_appdata=" + (Test-Path (Join-Path $env:APPDATA 'RetroArch'))
"== emulator binaries (winget list) =="
$w = winget list --source winget 2>$null
$w | Select-String -Pattern 'RetroArch|PCSX2|Dolphin|DuckStation|Cemu|RPCS3|Ryujinx|xemu|PPSSPP|Flycast|Azahar|mGBA|PrimeHack|ScummVM|shadPS4|supermodel|Supermodel' | ForEach-Object { "pkg=" + $_.Line }
"== config dirs =="
foreach ($p in @("$env:APPDATA\RetroArch", "$env:APPDATA\Dolphin Emulator", "$env:APPDATA\Cemu", "$env:APPDATA\xemu", "$env:APPDATA\Azahar", "$env:APPDATA\PPSSPP", "$env:APPDATA\Ryujinx", "$env:USERPROFILE\Documents\PCSX2", "$env:USERPROFILE\Documents\DuckStation", "$env:USERPROFILE\Emulation")) {
  "exists[" + $p + "]=" + (Test-Path $p)
}
