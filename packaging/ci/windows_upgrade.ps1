# Install the released RomMArcade, then the new setup over it with the flags the
# released app's updater passes, and check what is left.
#
# Usage: windows_upgrade.ps1 -Old <setup.exe> -New <setup.exe> -Version <x.y.z>
param(
  [Parameter(Mandatory)] [string]$Old,
  [Parameter(Mandatory)] [string]$New,
  [Parameter(Mandatory)] [string]$Version
)
$ErrorActionPreference = 'Stop'
$app = Join-Path $env:LOCALAPPDATA 'Programs\RomMArcade'
$exe = Join-Path $app 'RomMArcade.exe'
$env:ROMARCADE_HOME = Join-Path $env:RUNNER_TEMP 'rommarcade-home'
New-Item -ItemType Directory -Force $env:ROMARCADE_HOME | Out-Null

function Install([string]$setup) {
  $flags = '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-'
  $run = Start-Process $setup -ArgumentList $flags -Wait -PassThru
  if ($run.ExitCode -ne 0) { throw "$setup exited with $($run.ExitCode)" }
  if (-not (Test-Path $exe)) { throw "$setup did not install $exe" }
}

# The app is not a console program, so its output is read from a file.
function Ask([string]$command) {
  $out = Join-Path $env:RUNNER_TEMP 'rommarcade.out'
  $run = Start-Process $exe -ArgumentList $command -Wait -PassThru -RedirectStandardOutput $out
  if ($run.ExitCode -ne 0) { throw "$command exited with $($run.ExitCode)" }
  Get-Content $out -Raw -Encoding utf8
}

Install $Old
if (-not (Test-Path (Join-Path $app '_internal'))) { throw 'the old setup is not the Python build' }
Install $New
if (Test-Path (Join-Path $app '_internal')) { throw 'the Python runtime is still there' }

$said = Ask '--version'
Write-Output $said
if (-not $said.StartsWith("RomMArcade $Version (")) { throw "expected version $Version with its commit" }
$status = Ask 'status'
Write-Output $status
if ($status -notmatch 'EmuLibrary \d') { throw 'EmuLibrary did not load' }

$said = Join-Path $env:RUNNER_TEMP 'window.out'
$wrong = Join-Path $env:RUNNER_TEMP 'window.err'
$window = Start-Process $exe -PassThru -RedirectStandardOutput $said -RedirectStandardError $wrong
$ready = $false
foreach ($second in 1..40) {
  Start-Sleep 1
  $window.Refresh()
  if ($window.HasExited) { throw "the app closed by itself with $($window.ExitCode)" }
  $port = Get-NetTCPConnection -OwningProcess $window.Id -State Listen -ErrorAction SilentlyContinue
  if ($window.MainWindowHandle -ne 0 -and $port) { $ready = $true; break }
}
if (-not $ready) { throw 'no window and loopback port within 40 s' }
$page = Invoke-WebRequest "http://127.0.0.1:$(@($port)[0].LocalPort)/" -UseBasicParsing
if ($page.Content -notmatch 'RomMArcade') { throw 'the app did not serve its page' }
Write-Output "window $($window.MainWindowHandle), page on port $(@($port)[0].LocalPort)"

# #549: the page's renderer dies twice and comes back, and the third time the
# app says why it closes.
function Renderer {
  $all = Get-CimInstance Win32_Process
  $mine = @($window.Id)
  do {
    $before = $mine.Count
    $mine = @($all | Where-Object { $mine -contains $_.ParentProcessId -or $mine -contains $_.ProcessId } |
      ForEach-Object ProcessId)
  } while ($mine.Count -ne $before)
  $all | Where-Object { $mine -contains $_.ProcessId -and $_.CommandLine -match '--type=renderer' }
}
function WaitFor([string]$what, [scriptblock]$test) {
  foreach ($try in 1..60) {
    if (& $test) { return }
    Start-Sleep -Milliseconds 500
  }
  $window.Refresh()
  Write-Output "app exited: $($window.HasExited)"
  Get-Content $said, $wrong
  throw "no $what within 30 s"
}
try {
  WaitFor 'armed guard' { Select-String 'web process guard armed' $said }
  WaitFor 'renderer' { Renderer }
  foreach ($kill in 1..3) {
    $old = @(Renderer | ForEach-Object ProcessId)
    $old | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
    if ($kill -eq 3) { break }
    WaitFor "reload $kill" { @(Select-String 'web process reload finished' $said).Count -ge $kill }
    $new = @(Renderer | ForEach-Object ProcessId)
    if (-not $new -or ($new | Where-Object { $old -contains $_ })) { throw 'no new renderer' }
    Write-Output "renderer $old -> $new"
  }
  WaitFor 'closing message' { Select-String 'page renderer stopped 3 times' $wrong }
  Get-Content $said, $wrong | Select-String 'web process|reloading|closed because'
} finally {
  Stop-Process -Id $window.Id -Force -ErrorAction SilentlyContinue
}
