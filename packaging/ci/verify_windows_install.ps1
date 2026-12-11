# Verify a RomMArcade Windows installer by running it.
#
# The subject is never assumed: the caller names an installer and, optionally,
# the commit that installer is supposed to have been built from, and this script
# either meets that claim or fails on it. Nothing here reads the artifact's own
# opinion of itself as proof.
#
# Two modes:
#   -Mode pass   the installer must put the app on the user PATH, resolve by
#                name in a fresh process, register the App Paths key, identify
#                itself, survive a reinstall with a single entry, and on
#                uninstall remove the executable, the entry and the key.
#   -Mode fail   the negative control: everything except the PATH lines must
#                still hold, and the PATH lines must NOT. A published installer
#                that never added itself to PATH is what makes the positive run
#                meaningful, so this mode reports those misses as the pass.
#
# The user PATH is snapshotted before anything is touched and restored at the
# end (and again by the workflow's always() step via -RestoreOnly), so two runs
# on one runner cannot contaminate each other.

[CmdletBinding()]
param(
    [string]$InstallerDir = '',
    [ValidateSet('pass', 'fail')][string]$Mode = 'pass',
    [string]$ExpectVersion = '',
    [string]$ExpectSha = '',
    [switch]$RestoreOnly
)

$ErrorActionPreference = 'Stop'

$AppName    = 'RomMArcade'
$installDir = Join-Path $env:LOCALAPPDATA "Programs\$AppName"
$exePath    = Join-Path $installDir "$AppName.exe"
$envKey     = 'HKCU:\Environment'
$machineKey = 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
$snapshotPath = if ($env:RUNNER_TEMP) {
    Join-Path $env:RUNNER_TEMP 'hkcu-environment-path.json'
} else {
    Join-Path ([System.IO.Path]::GetTempPath()) 'hkcu-environment-path.json'
}

$script:failures = 0

function Get-RawPath {
    param([string]$Key)
    $item = Get-Item -LiteralPath $Key -ErrorAction SilentlyContinue
    if (-not $item) { return $null }
    if ($item.GetValueNames() -notcontains 'Path') { return $null }
    return [string]$item.GetValue('Path', $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
}

function Get-PathKind {
    param([string]$Key)
    $item = Get-Item -LiteralPath $Key -ErrorAction SilentlyContinue
    if (-not $item) { return $null }
    if ($item.GetValueNames() -notcontains 'Path') { return $null }
    return [string]$item.GetValueKind('Path')
}

function Restore-UserPath {
    param($Snapshot)
    if ($null -eq $Snapshot -or $null -eq $Snapshot.Value) {
        Remove-ItemProperty -LiteralPath $envKey -Name 'Path' -ErrorAction SilentlyContinue
        Write-Host 'restore: HKCU\Environment\Path removed (nothing there before)'
        return
    }
    $kind = if ($Snapshot.Kind -eq 'String') { 'String' } else { 'ExpandString' }
    New-ItemProperty -LiteralPath $envKey -Name 'Path' -Value $Snapshot.Value `
        -PropertyType $kind -Force | Out-Null
    Write-Host "restore: HKCU\Environment\Path written back as $kind"
}

function Split-Entries {
    param([string]$Value)
    if ($null -eq $Value) { return @() }
    return @($Value -split ';' | Where-Object { $_.Trim() -ne '' })
}

$appPathsKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\$AppName.exe"

function Get-AppPathsValue {
    $item = Get-Item -LiteralPath $appPathsKey -ErrorAction SilentlyContinue
    if (-not $item) { return $null }
    if ($item.GetValueNames() -notcontains '') { return $null }
    return [string]$item.GetValue('')
}

function Normalize {
    param([string]$Entry)
    return ($Entry.Trim().Trim('"') -replace '[\\/]+$', '').ToLowerInvariant()
}

function Count-Entry {
    param([string]$Value, [string]$Entry)
    if ($null -eq $Value) { return 0 }
    $want = Normalize $Entry
    return @(Split-Entries $Value | Where-Object { (Normalize $_) -eq $want }).Count
}

# Runs a command in a child PowerShell whose PATH is rebuilt from the raw
# machine and user values. A child inherits the parent's stale environment, so
# without the rebuild this would fail for a correct installer as well.
function Resolve-InFreshProcess {
    param([string]$MachinePath, [string]$UserPath)
    # Expand on the way in only: the values are read unexpanded so the raw
    # registry state is what gets compared, but a child needs '%VAR%' resolved
    # or those entries are dead to it.
    $expanded = [Environment]::ExpandEnvironmentVariables((@($MachinePath, $UserPath) | Where-Object { $_ }) -join ';')
    $joined = $expanded
    $file = Join-Path ([System.IO.Path]::GetTempPath()) ("resolve-" + [guid]::NewGuid().ToString('N') + ".ps1")
    $body = @"
`$env:Path = '$($joined -replace "'", "''")'
`$found = Get-Command $AppName -CommandType Application -ErrorAction SilentlyContinue
if (`$found) { Write-Output @(`$found)[0].Source } else { Write-Output '' }
"@
    Set-Content -LiteralPath $file -Value $body -Encoding utf8
    try {
        $out = & (Get-Process -Id $PID).Path -NoProfile -NonInteractive -File $file 2>&1
        return (@($out) -join "`n").Trim()
    } finally {
        Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue
    }
}

function Report {
    param([string]$Label, [bool]$Ok, [string]$Detail)
    if ($Ok) {
        Write-Host "PASS $Label :: $Detail"
    } else {
        Write-Host "FAIL $Label :: $Detail"
        $script:failures++
    }
}

function Note {
    param([string]$Text)
    Write-Host "NOTE $Text"
    Write-Host "::warning::$Text"
}

# --- restore-only path -------------------------------------------------------
if ($RestoreOnly) {
    if (Test-Path -LiteralPath $snapshotPath) {
        Restore-UserPath (Get-Content -LiteralPath $snapshotPath -Raw | ConvertFrom-Json)
        Remove-Item -LiteralPath $snapshotPath -ErrorAction SilentlyContinue
    } else {
        Write-Host 'restore: no snapshot, nothing to do'
    }
    exit 0
}

if (-not $InstallerDir) { throw 'InstallerDir is required' }
if (-not (Test-Path -LiteralPath $InstallerDir)) { throw "InstallerDir not found: $InstallerDir" }

# --- snapshot ----------------------------------------------------------------
$snapshot = [pscustomobject]@{
    Value = (Get-RawPath $envKey)
    Kind  = (Get-PathKind $envKey)
}
$snapshot | ConvertTo-Json -Compress | Set-Content -LiteralPath $snapshotPath -Encoding utf8
Write-Host "before: user Path = $($snapshot.Value)"

try {
    $installers = @(Get-ChildItem -LiteralPath $InstallerDir -Filter '*-setup.exe' -Recurse -File)
    if ($installers.Count -ne 1) {
        throw "expected exactly one *-setup.exe under $InstallerDir, found $($installers.Count)"
    }
    $installer = $installers[0]
    Write-Host "subject: $($installer.Name) ($($installer.Length) bytes) sha256=$((Get-FileHash -Algorithm SHA256 -LiteralPath $installer.FullName).Hash)"

    # RUNNER_TEMP is where the workflow uploads from; the user temp is only a
    # fallback so the script still works when run by hand.
    $logDir = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [System.IO.Path]::GetTempPath() }
    $installLog = Join-Path $logDir 'rommarcade-install.log'
    $install = Start-Process -FilePath $installer.FullName `
        -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', "/LOG=$installLog" `
        -Wait -PassThru
    Report '0/5 install' ($install.ExitCode -eq 0 -and (Test-Path -LiteralPath $exePath)) `
        "exit=$($install.ExitCode) exe=$(Test-Path -LiteralPath $exePath) log=$installLog"
    if (-not (Test-Path -LiteralPath $exePath)) {
        if (Test-Path -LiteralPath $installLog) { Get-Content -LiteralPath $installLog -Tail 40 }
        throw 'the install left no executable, nothing further can be asserted'
    }
    if ($install.ExitCode -ne 0 -and (Test-Path -LiteralPath $installLog)) {
        Get-Content -LiteralPath $installLog -Tail 40
    }

    # --- line 1: the user PATH names the install directory exactly once -------
    $userPath = Get-RawPath $envKey
    $count = Count-Entry $userPath $installDir
    if ($Mode -eq 'pass') {
        Report '1/5 user Path' ($count -eq 1) "entries naming '$installDir' = $count; raw='$userPath'"
    } else {
        Report '1/5 user Path (control: must be absent)' ($count -eq 0) "entries naming '$installDir' = $count; raw='$userPath'"
    }

    # --- line 2: a fresh process resolves the name to that exe ---------------
    $machinePath = Get-RawPath $machineKey
    $resolved = Resolve-InFreshProcess -MachinePath $machinePath -UserPath $userPath
    $sameExe = ($resolved -ne '') -and ((Normalize $resolved) -eq (Normalize $exePath))
    # App Paths is what answers ShellExecute (Run dialog, Start-Process) whether
    # or not PATH has the directory. Asserting it here is what keeps the two
    # claims apart: a name that resolves in the Run dialog must also resolve in
    # a shell, and line 5 must remove both.
    $appPaths = Get-AppPathsValue
    $appPathsOk = ($null -ne $appPaths) -and ((Normalize $appPaths) -eq (Normalize $exePath))
    if ($Mode -eq 'pass') {
        Report '2/5 fresh shell' ($sameExe -and $appPathsOk) "resolved='$resolved' expected='$exePath' app-paths='$appPaths' (Get-Command, not Start-Process: App Paths answers ShellExecute independently, so a Start-Process check stays green even if the PATH write regresses)"
    } else {
        Report '2/5 fresh shell (control: must not resolve)' (($resolved -eq '') -and ($null -eq $appPaths)) "resolved='$resolved' app-paths='$appPaths'"
    }

    # --- line 3: the installed build names version and commit ----------------
    $outFile = Join-Path ([System.IO.Path]::GetTempPath()) 'rommarcade-version.out'
    $errFile = Join-Path ([System.IO.Path]::GetTempPath()) 'rommarcade-version.err'
    Remove-Item -LiteralPath $outFile, $errFile -ErrorAction SilentlyContinue
    $vp = Start-Process -FilePath $exePath -ArgumentList '--version' -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput $outFile -RedirectStandardError $errFile
    $printed = ''
    if (Test-Path -LiteralPath $outFile) { $printed = (Get-Content -LiteralPath $outFile -Raw) }
    $printed = ($printed -as [string])
    if ($printed) { $printed = $printed.Trim() }
    Write-Host "identity: --version exit=$($vp.ExitCode) stdout='$printed'"

    $version = ''
    $sha = ''
    $source = ''
    if ($printed -match '^RomMArcade\s+(\S+)\s+\(([0-9a-fA-F]{7,})\)') {
        $version = $Matches[1]
        $sha = $Matches[2]
        $source = '--version'
    } elseif ($printed -match '^RomMArcade\s+(\S+)') {
        $version = $Matches[1]
        $source = '--version (no commit)'
    }

    if (-not $source) {
        Note "--version printed nothing on Windows (console=False in packaging/RomMArcade.spec); identifying the build through /api/status instead. A user typing 'RomMArcade --version' in cmd gets no output, which is its own finding."
        $port = 8799
        $serve = Start-Process -FilePath $exePath -ArgumentList 'serve', '--port', "$port" -PassThru
        try {
            $deadline = (Get-Date).AddSeconds(40)
            $status = $null
            while ((Get-Date) -lt $deadline -and -not $status) {
                try { $status = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/status" -TimeoutSec 3 } catch {
                    Start-Sleep -Milliseconds 500
                }
            }
            if ($status) {
                $version = [string]$status.version
                $sha = [string]$status.build
                $source = '/api/status'
                Write-Host "identity: /api/status product=$($status.product) version=$version build=$sha"
            } else {
                Write-Host 'identity: /api/status never answered'
            }
        } finally {
            Stop-Process -Id $serve.Id -Force -ErrorAction SilentlyContinue
        }
    }

    $versionOk = ($version -ne '') -and ($version -eq $ExpectVersion)
    $shaOk = $true
    if ($ExpectSha) { $shaOk = ($sha -ne '') -and ($sha.ToLowerInvariant() -eq $ExpectSha.ToLowerInvariant()) }
    # In control mode there is no expected commit: the control *is* the absence
    # check.  Printing expected-commit='' inside a PASS reads as a comparison
    # against nothing, so say what it is instead of leaving it empty.
    $expectShaShown = if ($ExpectSha) { "'$ExpectSha'" } else { "'(not asserted in control)'" }
    $detail = "source=$source version='$version' expected='$ExpectVersion' commit='$sha' expected-commit=$expectShaShown"
    Report '3/5 build identity' ($versionOk -and $shaOk) $detail

    # --- line 4: a reinstall leaves one entry, not two ----------------------
    $again = Start-Process -FilePath $installer.FullName `
        -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-' -Wait -PassThru
    $countAgain = Count-Entry (Get-RawPath $envKey) $installDir
    if ($Mode -eq 'pass') {
        Report '4/5 reinstall' ($again.ExitCode -eq 0 -and $countAgain -eq 1) `
            "exit=$($again.ExitCode) entries after reinstall = $countAgain"
    } else {
        Report '4/5 reinstall (control)' ($again.ExitCode -eq 0 -and $countAgain -eq 0) `
            "exit=$($again.ExitCode) entries after reinstall = $countAgain"
    }

    # --- line 5: uninstall removes the executable and the PATH entry ---------
    $uninstaller = Join-Path $installDir 'unins000.exe'
    if (-not (Test-Path -LiteralPath $uninstaller)) { throw "no uninstaller at $uninstaller" }
    $null = Start-Process -FilePath $uninstaller `
        -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
    # The Inno uninstaller re-launches itself from %TEMP%, so -Wait returns
    # before the files are gone: poll instead of asserting immediately.
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline -and ((Test-Path -LiteralPath $exePath) -or (Test-Path -LiteralPath $installDir))) {
        Start-Sleep -Milliseconds 500
    }
    $dirGone = -not (Test-Path -LiteralPath $installDir)
    $after = Get-RawPath $envKey
    $countAfter = Count-Entry $after $installDir
    if ($null -eq $snapshot.Value) {
        $pathRestored = $null -eq $after
    } else {
        # Entries, not bytes: AddToUserPath re-serialises the whole value and
        # drops empty pieces (';;' and a trailing ';', which the runner's own
        # Path has), so a raw-string comparison fails on a correct installer.
        $beforeEntries = @(Split-Entries $snapshot.Value | ForEach-Object { Normalize $_ })
        $afterEntries = @(Split-Entries $after | ForEach-Object { Normalize $_ })
        $pathRestored = (($beforeEntries -join ';') -eq ($afterEntries -join ';'))
        if ($pathRestored -and $after -ne $snapshot.Value) {
            Note "uninstall restored every entry but re-serialised the value (empty pieces dropped by design): before='$($snapshot.Value)' after='$after'"
        }
    }
    $appPathsGone = $null -eq (Get-AppPathsValue)
    Report '5/5 uninstall' ($dirGone -and $countAfter -eq 0 -and $pathRestored -and $appPathsGone) `
        "dir gone=$dirGone entries=$countAfter value-matches-pre-install=$pathRestored app-paths-key-gone=$appPathsGone; raw='$after'"
} finally {
    if (Test-Path -LiteralPath $snapshotPath) {
        Restore-UserPath (Get-Content -LiteralPath $snapshotPath -Raw | ConvertFrom-Json)
        Remove-Item -LiteralPath $snapshotPath -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $installDir) {
        Write-Host "cleanup: $installDir still present, removing"
        Remove-Item -LiteralPath $installDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$total = 6
if ($script:failures -gt 0) {
    if ($Mode -eq 'fail') {
        # The rows are inverted in control mode, so a failed row here means the
        # control caught the tip's behaviour rather than a broken harness.
        Write-Host "RESULT control-broken: $($script:failures) of $total inverted rows did not hold — this installer still behaves like the tip"
    } else {
        Write-Host "RESULT fail: $($script:failures) of $total checks failed"
    }
    exit 1
}
# `RESULT` names the kind of claim, and the verdict has to be of that kind.  A
# control that passes is not a failed job; it is a control that held, and the
# job that has to fail is the one where the tip's behaviour shows through.
if ($Mode -eq 'fail') {
    Write-Host "RESULT control-ok: $total/$total inverted rows held — this installer did not add itself to PATH"
} else {
    Write-Host "RESULT pass: all $total checks passed"
}
exit 0
