$ErrorActionPreference = 'SilentlyContinue'
function Show($p) { "FILE[" + $p + "]=" + (Test-Path $p) }
"== RetroArch installs =="
foreach ($d in @('C:\RetroArch-Win64', "$env:APPDATA\RetroArch", "$env:LOCALAPPDATA\RetroArch", "$env:USERPROFILE\RetroArch-Win64")) {
  Show $d
}
$cfg = 'C:\RetroArch-Win64\retroarch.cfg'
Show $cfg
if (Test-Path $cfg) {
  $keys = 'savefile_directory','savestate_directory','system_directory','libretro_directory','libretro_info_path','core_updater_buildbot_url','core_updater_buildbot_cores_url','video_driver','menu_driver','config_save_on_exit','screenshot_directory','playlist_directory','thumbnails_directory'
  foreach ($k in $keys) {
    $m = Select-String -Path $cfg -Pattern ('^' + $k + '\s*=\s*"([^"]*)"') | Select-Object -First 1
    if ($m) { "CFG " + $k + " = " + $m.Matches[0].Groups[1].Value }
  }
}
"== resolved dirs =="
foreach ($d in @('C:\RetroArch-Win64\saves','C:\RetroArch-Win64\states','C:\RetroArch-Win64\system','C:\RetroArch-Win64\cores','C:\RetroArch-Win64\info','C:\RetroArch-Win64\downloads')) {
  "DIR[" + $d + "]=" + (Test-Path $d) + " files=" + ((Get-ChildItem $d -File).Count)
}
"== cores count =="
(Get-ChildItem 'C:\RetroArch-Win64\cores' -Filter *_libretro.dll).Count
"== saves content =="
Get-ChildItem 'C:\RetroArch-Win64\saves' -Recurse -File | Select-Object -First 12 | ForEach-Object { "SAVE " + $_.FullName + " " + $_.Length }
"== states content =="
Get-ChildItem 'C:\RetroArch-Win64\states' -Recurse -File | Select-Object -First 12 | ForEach-Object { "STATE " + $_.FullName + " " + $_.Length }
"== appdata retroarch =="
Get-ChildItem "$env:APPDATA\RetroArch" -Recurse -File | Select-Object -First 10 | ForEach-Object { "APPDATA " + $_.FullName }
"== other emulator configs =="
foreach ($p in @("$env:APPDATA\Dolphin Emulator\Dolphin.ini","$env:USERPROFILE\Documents\PCSX2\inis\PCSX2.ini","$env:APPDATA\Cemu\settings.xml","$env:APPDATA\xemu\xemu.toml","$env:APPDATA\Azahar\qt-config.ini","$env:APPDATA\mGBA\config.ini","$env:APPDATA\rpcs3\config.yml","$env:APPDATA\DuckStation\settings.ini","$env:APPDATA\PPSSPP\memstick\PSP\SYSTEM\ppsspp.ini","$env:APPDATA\Ryujinx\Config.json","$env:APPDATA\xenia\xenia.config.toml","$env:LOCALAPPDATA\mame\mame.ini")) {
  "CFGPATH[" + $p + "]=" + (Test-Path $p)
}
"== emu install dirs =="
foreach ($p in @('C:\RetroArch-Win64','C:\Program Files\Dolphin','C:\Program Files\PCSX2','C:\Users\build\AppData\Local\Programs\Dolphin','C:\Users\build\AppData\Local\Programs\PCSX2','C:\Users\build\AppData\Local\Programs\Cemu','C:\Users\build\AppData\Local\Microsoft\WinGet\Links')) {
  "EMUDIR[" + $p + "]=" + (Test-Path $p)
}
