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

$window = Start-Process $exe -PassThru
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
Stop-Process -Id $window.Id -Force
