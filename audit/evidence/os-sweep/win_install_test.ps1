$ErrorActionPreference = 'Continue'
$base = 'http://127.0.0.1:8790'
function J($o) { $o | ConvertTo-Json -Depth 8 -Compress }

"== install duckstation (winget) =="
$body = J @{ emulator = 'duckstation'; dry_run = $false; method = 'winget' }
$r = Invoke-RestMethod -Method Post -Uri "$base/api/emulation/install" -ContentType 'application/json' -Body $body
$id = $r.job.id
"job=" + $id + " state=" + $r.job.state + " method=" + $r.job.method + " command=" + $r.job.plan.steps[0].command
for ($i = 0; $i -lt 90; $i++) {
  Start-Sleep 5
  $j = (Invoke-RestMethod -Uri "$base/api/emulation/jobs/$id").job
  "poll " + $i + " " + $j.state + " " + $j.phase + " " + $j.progress + " " + $j.error
  if ($j.state -in @('succeeded', 'failed', 'cancelled')) { break }
}
"== winget verify =="
winget list --id DuckStation.DuckStation --exact
"== platform psx row =="
$p = Invoke-RestMethod -Uri "$base/api/emulation/platform/psx"
foreach ($e in $p.emulators) { "emu " + $e.id + " installed=" + $e.installed + " state=" + $e.install_state + " variant=" + $e.preferred_variant }
"== core install psx/pcsx_rearmed =="
$body = J @{ platform = 'psx'; core = 'pcsx_rearmed'; allow_download = $true }
try {
  $c = Invoke-RestMethod -Method Post -Uri "$base/api/emulation/cores/install" -ContentType 'application/json' -Body $body
  "core installed=" + $c.core.installed + " path=" + $c.core.path + " size=" + $c.core.size_bytes
} catch {
  "core install FAILED: " + $_.ErrorDetails.Message
}
$k = Invoke-RestMethod -Uri "$base/api/emulation/cores?platform=psx"
"cores missing=" + ($k.missing -join ',') + " installed_count=" + $k.installed.Count + " dirs=" + ($k.core_dirs -join ';')
