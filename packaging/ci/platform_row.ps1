<#
.SYNOPSIS
  Render the published Windows build headlessly and read the page, or prove the
  same row fails on a build that shipped blank.

.DESCRIPTION
  The subject is always a published asset: the setup.exe is downloaded from the
  release tag, its sha256 is matched against the tag's SHA256SUMS, installed
  silently, then served with `RomMArcade.exe serve` against dev/mock_stack.py.
  Headless Edge dumps the DOM twice and packaging/ci/dom_counts.py counts
  `.game-card` and the direct children of `.view`; the two dumps must agree, or
  a page caught mid-paint is reported as blank (which is how a good 0.20.5 read
  as `1` element and `0` cards on the desktop).

  Mode `pass` requires a drawn library, a drawn route and the release's own
  bundle chunk. Mode `fail` requires the blank page the control shipped, so a
  green dispatch means the row can tell the two apart rather than "it ran".
#>
param(
  [Parameter(Mandatory)] [string] $Tag,
  [Parameter(Mandatory)] [ValidateSet('pass', 'fail')] [string] $Mode,
  [Parameter(Mandatory)] [string] $Root,
  # The version the user came from. Only the control uses it (it seeds
  # `ui.last_seen_version`); the subject deliberately relies on the migration
  # sentinel instead. Required rather than defaulted: a guessed crossing
  # compares a correct artifact against the wrong number.
  [Parameter(Mandatory)] [string] $Previous
)

$ErrorActionPreference = 'Stop'
$work = Join-Path $env:RUNNER_TEMP "row-$Mode"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$version = $Tag.TrimStart('v')

function Say($line) { Write-Output "ROW $line" }

# 1. The published asset, and its sha.
$dl = Join-Path $work 'dl'
New-Item -ItemType Directory -Force -Path $dl | Out-Null
gh release download $Tag --repo $env:GITHUB_REPOSITORY --dir $dl `
  --pattern 'RomMArcade-*-windows-x64-setup.exe' --pattern 'SHA256SUMS' --pattern 'BUILD'
$setup = Get-ChildItem $dl -Filter '*-windows-x64-setup.exe' | Select-Object -First 1
$sums = Join-Path $dl 'SHA256SUMS'
$line = Select-String -Path $sums -Pattern ([regex]::Escape($setup.Name)) | Select-Object -First 1
if (-not $line) { throw "SHA256SUMS has no line for $($setup.Name)" }
$want = ($line.Line -split '\s+')[0].ToLower()
$got = (Get-FileHash $setup.FullName -Algorithm SHA256).Hash.ToLower()
Say "asset=$($setup.Name) sha_match=$($want -eq $got)"
if ($want -ne $got) { throw "sha256 mismatch: sums=$want file=$got" }

$buildAsset = (Get-Content (Join-Path $dl 'BUILD') -Raw).Trim()
Say "build_asset=$buildAsset tag=$Tag"

# 2. Install it the way the release notes say.
$setupPath = $setup.FullName
$p = Start-Process -FilePath $setupPath -Wait -PassThru -ArgumentList @(
  '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOCANCEL')
Say "installer_exit=$($p.ExitCode)"
$exe = Join-Path $env:LOCALAPPDATA 'Programs\RomMArcade\RomMArcade.exe'
if (-not (Test-Path $exe)) { throw "another install location than expected; $exe is missing" }
Say "exe_size=$((Get-Item $exe).Length)"

# 3. The fake RomM, on a fixed port so nothing has to be parsed.
$fakePort = 8899
$mockLog = Join-Path $work 'mock.log'
$mock = Start-Process -FilePath 'python' -PassThru -NoNewWindow `
  -RedirectStandardOutput $mockLog -RedirectStandardError (Join-Path $work 'mock.err') `
  -ArgumentList @('dev/mock_stack.py', '--port', '8898', '--fake-port', "$fakePort") `
  -WorkingDirectory $Root
$deadline = (Get-Date).AddSeconds(90)
$up = $false
while ((Get-Date) -lt $deadline -and -not $up) {
  try {
    $c = New-Object Net.Sockets.TcpClient
    $c.Connect('127.0.0.1', $fakePort); $up = $c.Connected; $c.Close()
  } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $up) { Get-Content $mockLog -Tail 20; throw "mock RomM never listened on $fakePort" }
Say "mock_romm=127.0.0.1:$fakePort"

# 4. A home that has a server, a legacy `kiosk` block and no `ui.last_seen_version`.
#    The `kiosk` block is the part that matters: config.py only writes the
#    MIGRATED_SEEN_VERSION sentinel inside the kiosk->lock migration, so a config
#    with no `kiosk` reads as a fresh install (`previous_version` "") and no card
#    can ever be selected (#325). Measured both ways on 0.20.8.
$appHome = Join-Path $work 'home'
New-Item -ItemType Directory -Force -Path $appHome | Out-Null
$config = [ordered]@{
  version       = 1
  active_server = 'qa-mock'
  servers       = @([ordered]@{
      id       = 'qa-mock'
      name     = 'Mock RomM'
      url      = "http://127.0.0.1:$fakePort"
      auth     = @{ mode = 'token'; token = 'rmm_mocktoken' }
      added_at = '2026-12-13T00:00:00+00:00'
    })
  kiosk         = [ordered]@{
    enabled = $false; failed_attempts = 0; idle_seconds = 120; locked_until = 0
    pin_hash = ''; pin_salt = ''; pin_set_at = ''; platforms = @(); unlock_minutes = 10
  }
  emulation     = @{ enabled = $true; platform_emulators = @{} }
  web           = @{ bind = '127.0.0.1'; port = 8790; window = @{} }
}
# The control has to reproduce the *card instead of the page*, and with no
# `ui.last_seen_version` v0.20.6 selects no card at all: measured on run
# 49153235398, its window held the shell, "Connected / Up to date", the jukebox
# bar and `<main class="view"><!----><!----></main>` — blank, but with no card,
# so the row's own claim was not what it measured. Seeding the crossing gives it
# the state the defect is about. The subject keeps the sentinel path, so both
# shapes stay covered across the two jobs.
if ($Mode -eq 'fail') {
  $config['ui'] = @{ last_seen_version = $Previous }
}
($config | ConvertTo-Json -Depth 6) | Set-Content -Path (Join-Path $appHome 'config.json') -Encoding utf8
if ($Mode -eq 'fail') { Say "home_seeded=server,kiosk,ui.last_seen_version=$Previous" }
else { Say "home_seeded=server,kiosk,no_ui_key (migration sentinel path)" }

# 4b. Pin the update check at a local "latest" that names the running version.
#     Without this the row measures whatever GitHub's latest happens to be: with
#     a newer release out, `update.available` is true, the card is deferred, and
#     the subject silently stops testing the card at all. This is also what makes
#     the control reproduce the defect forever instead of only while its tag is
#     the newest release.
$apiPort = 8897
$apiDir = Join-Path $work 'api\releases'
New-Item -ItemType Directory -Force -Path $apiDir | Out-Null
$sha = (Get-FileHash $setup.FullName -Algorithm SHA256).Hash.ToLower()
$latest = [ordered]@{
  tag_name     = $Tag
  name         = "RomMArcade $Tag"
  body         = "This release was built from commit ``$buildAsset``."
  published_at = '2026-12-13T00:00:00Z'
  assets       = @(@{ name = $setup.Name; size = $setup.Length; browser_download_url = 'http://127.0.0.1/qa' })
}
($latest | ConvertTo-Json -Depth 5) | Set-Content -Path (Join-Path $apiDir 'latest.json') -Encoding utf8
$api = Start-Process -FilePath 'python' -PassThru -NoNewWindow `
  -ArgumentList @('-m', 'http.server', "$apiPort", '--bind', '127.0.0.1', '--directory', (Join-Path $work 'api')) `
  -RedirectStandardOutput (Join-Path $work 'api.log') -RedirectStandardError (Join-Path $work 'api.err')
Start-Sleep -Seconds 2
$env:ROMMARCADE_UPDATE_API = "http://127.0.0.1:$apiPort/releases/latest.json"
Say "update_api=$($env:ROMMARCADE_UPDATE_API) names=$Tag"

# 5. Serve the installed build with its own bundle.
$env:ROMARCADE_HOME = $appHome
$appLog = Join-Path $work 'app.log'
$app = Start-Process -FilePath $exe -PassThru -NoNewWindow `
  -RedirectStandardOutput $appLog -RedirectStandardError (Join-Path $work 'app.err') `
  -ArgumentList @('serve', '--host', '127.0.0.1', '--port', '8790')
$status = $null
$deadline = (Get-Date).AddSeconds(90)
while ((Get-Date) -lt $deadline) {
  try { $status = Invoke-RestMethod -Uri 'http://127.0.0.1:8790/api/status' -TimeoutSec 3; break }
  catch { Start-Sleep -Milliseconds 750 }
}
if (-not $status) { Get-Content $appLog -Tail 20 -ErrorAction SilentlyContinue; throw "serve never answered on 8790" }
Say "status version=$($status.version) previous_version=$($status.previous_version) build=$($status.build)"
Say "status configured=$($status.configured) server_reachable=$($status.server.reachable) platforms=$($status.server.platforms)"

# 6. Two dumps of the same page. One snapshot is not a measurement.
$edge = @(
  'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
  'C:\Program Files\Microsoft\Edge\Application\msedge.exe'
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw "msedge.exe not found on this runner" }
Say "edge=$edge"

$dumps = @()
for ($i = 1; $i -le 2; $i++) {
  $out = Join-Path $work "dom$i.html"
  $profile = Join-Path $work "edge$i"
  & $edge --headless=new --disable-gpu --no-first-run --no-default-browser-check `
    "--user-data-dir=$profile" --virtual-time-budget=20000 --dump-dom `
    'http://127.0.0.1:8790/#/' 2>$null | Out-File -FilePath $out -Encoding utf8
  $dumps += $out
  Say "dump$i bytes=$((Get-Item $out).Length)"
}

# 7. What bundle the *served page* must be carrying.
#    Read it from the artifact's own HTTP surface, never from this checkout:
#    `$Root/rommarcade/web/index.html` is the default branch, so the moment
#    `main` moves past the tag the row compares a correct artifact against the
#    next release's chunk and goes red forever. Measured on run 49123554297:
#    chunk_expected=assets/app-B-OFKwXU.js (main) against an artifact serving
#    app-CdzSbzIg.js, with every other assertion green.
#
#    The throw is the point of this block, not the fetch. `dom_counts.py` emits
#    `chunk_matches` only when it is handed `--chunk`, and the pass assertion
#    reads that key, so an empty chunk does fail the row — but only because two
#    files agree about a missing key, and `catch {}` beside an `if ($chunk)`
#    reads like a silent skip to the next person, who will "fix" it into a
#    warning. Say the reason here instead, and pass `--chunk` unconditionally
#    below: an unreadable index means the row cannot prove which program it
#    measured, which is never a warning.
$chunk = ''
$chunkError = ''
try {
  $indexHtml = (Invoke-WebRequest -Uri 'http://127.0.0.1:8790/' -TimeoutSec 10 -UseBasicParsing).Content
  $m = [regex]::Match($indexHtml, 'assets/app-[A-Za-z0-9_-]+\.js')
  if ($m.Success) { $chunk = $m.Value } else { $chunkError = 'the served index.html names no assets/app-*.js' }
} catch {
  $chunkError = "GET / on 8790 failed: $($_.Exception.Message)"
}
if (-not $chunk) { throw "cannot verify the served bundle: $chunkError" }
Say "chunk_expected=$chunk source=artifact"

$countsPath = Join-Path $work 'counts.json'
# `--card` is not decoration: the control's whole claim is that the card was
# drawn *instead of* the page, and a blank window is also what a cabinet screen
# and a failed fetch look like. Without the card facts the fail branch below can
# only say "empty", which is the assertion that stayed green through 0.20.6.
$pythonArgs = @((Join-Path $Root 'packaging/ci/dom_counts.py')) + $dumps + @('--chunk', $chunk, '--card')
$countsJson = & python @pythonArgs
$countsJson | Set-Content -Path $countsPath -Encoding utf8
Write-Output $countsJson
$counts = $countsJson | ConvertFrom-Json
$d = $counts.dumps[0]

if ($Mode -eq 'pass') {
  Say "assert update_available=false got=$($status.update.available)"
  Say "assert cards>0 got=$($d.game_cards)"
  Say "assert view_children>1 got=$($d.view_children)"
  Say "assert card_drawn got=$($d.card)"
  Say "assert stable got=$($counts.stable)"
  Say "assert chunk_matches got=$($counts.chunk_matches)"
  Say "assert version got=$($status.version) want=$version"
  # The sentinel, not the tag: this home is seeded with no `ui.last_seen_version`
  # and a legacy `kiosk` block, so `previous_version` is whatever
  # `config.MIGRATED_SEEN_VERSION` writes. That literal now exists in three
  # places - `rommarcade/config.py:308`, `frontend/src/lib/changes.ts:54` and
  # here - and only the frontend copy is pinned by a test
  # (`frontend/tests/changes.spec.ts:39`, against its own literal). A sentinel
  # bump therefore reds this row at the next dispatch and nothing before it.
  Say "assert previous_version got=$($status.previous_version) want=0.20.5 (MIGRATED_SEEN_VERSION)"
  Say "assert kiosk_screen got=$($d.card_facts.kiosk) want=false"
  $ok = (-not [bool]$status.update.available) -and $d.game_cards -gt 0 `
    -and $d.view_children -gt 1 -and $d.card -and $counts.stable `
    -and $counts.chunk_matches -and $status.version -eq $version `
    -and $status.previous_version -eq '0.20.5' -and (-not [bool]$d.card_facts.kiosk)
} else {
  # The control shipped the card *instead of* the route: with a card selected
  # `.view` holds the card alone, without one it holds nothing. Either way the
  # library is not there, which is the defect, so the assertion is about cards.
  Say "assert cards==0 got=$($d.game_cards)"
  Say "assert view_children<=1 got=$($d.view_children)"
  Say "assert card_drawn got=$($d.card) (the defect: the card *instead of* the page)"
  Say "assert stable got=$($counts.stable)"
  Say "assert previous_version got=$($status.previous_version) want=$Previous"
  Say "assert kiosk_screen got=$($d.card_facts.kiosk) want=false"
  # Blank is not the claim. A cabinet screen and an unrendered page are both 0
  # cards / <=1 child; the card being present is what separates the defect from
  # every other empty page, and it is what the Linux control already asserts.
  $ok = $d.game_cards -eq 0 -and $d.view_children -le 1 -and $counts.stable `
    -and [bool]$d.card -and (-not [bool]$d.card_facts.kiosk) `
    -and $status.previous_version -eq $Previous
}

try { Stop-Process -Id $app.Id -Force } catch {}
try { Stop-Process -Id $mock.Id -Force } catch {}
Say "ROW_RESULT mode=$Mode tag=$Tag ok=$ok"
if (-not $ok) { exit 1 }
