#!/usr/bin/env bash
#
# Render the published Linux build headlessly and read the page, or prove the
# same row fails on a build that shipped blank.
#
# The subject is always a published asset: the x86_64 AppImage is downloaded
# from the release tag and its sha256 is matched against the tag's
# SHA256SUMS. Both halves of the Linux artifact are exercised and reported
# separately: `APPIMAGE_EXTRACT_AND_RUN=1 <AppImage> --version` runs the real
# runtime (no FUSE), and the page is served from `squashfs-root/AppRun`, which
# is the same payload without the mount. Headless Chrome dumps the DOM twice
# and packaging/ci/dom_counts.py counts `.game-card` and the direct children of
# `.view`; the two dumps must agree on counts, never on bytes, because the
# player region changes between reads.
#
# The home the artifact reads is the cohort these rows exist for: a configured
# server, a legacy `kiosk` block, and `ui.last_seen_version` set to the release
# the user came from. The update check is pinned at a local `releases/latest`
# naming the tag under test, so "no update offered" is reproducible forever
# instead of expiring the day the next release ships.
#
# Mode `pass` requires a drawn library *and* the card's own contents (heading,
# bullet count, notes href), plus the dismiss path: click `Got it`, the card is
# gone, `.game-card` is unchanged, and focus did not fall back to <body> on a
# release that carries the focus fix (`--expect-focus-return yes`). Mode `fail`
# requires the state the broken releases shipped — a card drawn *instead of* the
# page (`.game-card` 0, one child in `.view`, the card present) — so a green
# dispatch means the row can tell the two apart rather than "it ran".
#
# Every port is ephemeral and the build that answers is checked by version,
# build stamp and served chunk: a stale listener on a fixed port is otherwise
# indistinguishable from the artifact, and has been mistaken for it before.
set -uo pipefail

TAG=""
MODE=""
ROOT=""
PREVIOUS=""
FOCUS_RETURN=""
CARD_ITEMS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --tag) TAG="${2:-}"; shift 2 ;;
    --mode) MODE="${2:-}"; shift 2 ;;
    --root) ROOT="${2:-}"; shift 2 ;;
    --previous) PREVIOUS="${2:-}"; shift 2 ;;
    --expect-focus-return) FOCUS_RETURN="${2:-}"; shift 2 ;;
    --expect-card-items) CARD_ITEMS="${2:-}"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

say() { echo "ROW $*"; }
die() { echo "ROW $*" >&2; exit 1; }

[ -n "$TAG" ] || die "missing --tag (e.g. --tag v0.20.8)"
[ -n "$MODE" ] || die "missing --mode pass|fail"
[ -n "$ROOT" ] || die "missing --root (the checkout holding dev/mock_stack.py)"
[ -n "$PREVIOUS" ] || die "missing --previous: pass the version the user came from (the row asserts it)"
if [ "$MODE" = "pass" ]; then
  [ -n "$FOCUS_RETURN" ] || die "missing --expect-focus-return yes|no (pass mode: does this release carry the dismiss focus fix?)"
  case "$FOCUS_RETURN" in yes|no) ;; *) die "--expect-focus-return must be yes or no, got $FOCUS_RETURN" ;; esac
  # How many bullets the card must carry for THIS crossing, counted from the
  # artifact's own change table with Big Picture off (frontend/src/lib/changes.ts
  # at the tagged commit: every entry newer than --previous and no newer than
  # the tag, minus the bigPicture-only lines). A literal here expires the first
  # time a release adds or gates a line: 0.20.5 -> 0.20.8 is 2, and
  # 0.20.8 -> 0.21.0 is 1 because that release's second line is Big Picture
  # only. No default, because a guessed count compares a correct artifact
  # against the wrong number.
  [ -n "$CARD_ITEMS" ] || die "missing --expect-card-items: count the bullets for this crossing in frontend/src/lib/changes.ts at the tag"
  case "$CARD_ITEMS" in ''|*[!0-9]*) die "--expect-card-items must be a number, got '$CARD_ITEMS'" ;; esac
fi
case "$MODE" in pass|fail) ;; *) die "mode must be pass or fail, got $MODE" ;; esac
case "$TAG" in v[0-9]*.[0-9]*.[0-9]*) ;; *) die "not a release tag: $TAG" ;; esac
case "$PREVIOUS" in v*) die "--previous takes a bare version (0.20.5), not a tag";; esac

VERSION="${TAG#v}"
WORK="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/row-linux-$MODE"
rm -rf "$WORK"
mkdir -p "$WORK"

PIDS=()
cleanup() {
  for pid in "${PIDS[@]:-}"; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null
  done
}
trap cleanup EXIT

free_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()'
}

# --- 1. the published asset and its sha -----------------------------------
DL="$WORK/dl"
mkdir -p "$DL"
gh release download "$TAG" --repo "${GITHUB_REPOSITORY:-jkoehler11/RomMArcade}" --dir "$DL" \
  --pattern 'RomMArcade-*-linux-x86_64.AppImage' --pattern 'SHA256SUMS' --pattern 'BUILD' \
  || die "gh release download failed for $TAG"
APPIMAGE="$(find "$DL" -maxdepth 1 -name 'RomMArcade-*-linux-x86_64.AppImage' | head -1)"
[ -n "$APPIMAGE" ] || die "no x86_64 AppImage among the assets of $TAG"
ASSET="$(basename "$APPIMAGE")"
WANT="$(awk -v n="$ASSET" '$2 == n || $2 == "*"n {print $1}' "$DL/SHA256SUMS" | head -1)"
GOT="$(sha256sum "$APPIMAGE" | awk '{print $1}')"
[ -n "$WANT" ] || die "SHA256SUMS has no line for $ASSET"
say "asset=$ASSET sums=$WANT file=$GOT"
[ "$WANT" = "$GOT" ] || die "sha256 mismatch: sums=$WANT file=$GOT"
BUILD="$(tr -d '[:space:]' < "$DL/BUILD")"
say "build_asset=$BUILD tag=$TAG"

chmod +x "$APPIMAGE"
# --- 2. both halves of the artifact: the runtime, and the payload ----------
REPORTED_RUNTIME="$(APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGE" --version 2>&1 | tail -1)"
say "runtime_version=$REPORTED_RUNTIME"
case "$REPORTED_RUNTIME" in *"$VERSION"*) ;; *) die "runtime reports the wrong version: $REPORTED_RUNTIME (want $VERSION)" ;; esac
case "$REPORTED_RUNTIME" in *"$BUILD"*) ;; *) die "runtime does not carry the release's build stamp $BUILD: $REPORTED_RUNTIME" ;; esac

( cd "$DL" && "./$ASSET" --appimage-extract >/dev/null 2>&1 )
APPDIR="$DL/squashfs-root"
[ -x "$APPDIR/AppRun" ] || die "extraction produced no AppRun"
REPORTED_PAYLOAD="$("$APPDIR/AppRun" --version 2>&1 | tail -1)"
say "payload_version=$REPORTED_PAYLOAD"
[ "$REPORTED_PAYLOAD" = "$REPORTED_RUNTIME" ] || die "runtime and payload disagree: '$REPORTED_RUNTIME' vs '$REPORTED_PAYLOAD'"

INDEX="$(find "$APPDIR" -path '*_internal/rommarcade/web/index.html' | head -1)"
[ -n "$INDEX" ] || die "the artifact ships no rommarcade/web/index.html"
CHUNK="$(grep -o 'assets/app-[A-Za-z0-9_-]*\.js' "$INDEX" | head -1)"
[ -n "$CHUNK" ] || die "the artifact's index.html names no assets/app-*.js"
say "chunk_expected=$CHUNK source=artifact"

# --- 3. the fake RomM ------------------------------------------------------
# The mock imports the package and the git-tagged emulibrary; without the
# second it dies at set_layout with a traceback, having briefly listened, which
# reads like a port problem rather than a missing dependency.
python3 -c 'import emulibrary, rommarcade' 2>/dev/null \
  || die "emulibrary/rommarcade not importable here: pip install -e . (CI) or set PYTHONPATH to an emulibrary checkout"
FAKE_PORT="$(free_port)"
MOCK_PORT="$(free_port)"
( cd "$ROOT" && EMULIBRARY_PATH="$WORK/emulation" python3 dev/mock_stack.py \
    --port "$MOCK_PORT" --fake-port "$FAKE_PORT" > "$WORK/mock.log" 2>&1 ) &
MOCK_PID=$!
PIDS+=("$MOCK_PID")
for _ in $(seq 1 60); do
  grep -q "MOCK_ROMM_PORT=$FAKE_PORT" "$WORK/mock.log" 2>/dev/null && break
  kill -0 "$MOCK_PID" 2>/dev/null || { tail -20 "$WORK/mock.log" >&2; die "the mock stack exited during startup"; }
  sleep 1
done
grep -q "MOCK_ROMM_PORT=$FAKE_PORT" "$WORK/mock.log" || { tail -20 "$WORK/mock.log" >&2; die "mock RomM never listened on $FAKE_PORT"; }
code="$(curl -sS -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$FAKE_PORT/api/platforms" 2>/dev/null)"
case "${code:-000}" in 000) die "the pinned fake port $FAKE_PORT answered nothing";; esac
say "mock_romm=127.0.0.1:$FAKE_PORT app=$MOCK_PORT http=$code"

# --- 4. the home, and the pinned update channel ----------------------------
APP_PORT="$(free_port)"
API_PORT="$(free_port)"
HOME_DIR="$WORK/home"
mkdir -p "$HOME_DIR" "$WORK/api/releases"
python3 - "$HOME_DIR" "$FAKE_PORT" "$APP_PORT" "$PREVIOUS" <<'PY' || die "could not seed the config home"
import json, sys
home, fake_port, app_port, previous = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
config = {
    "version": 1,
    "active_server": "qa-mock",
    "servers": [{
        "id": "qa-mock", "name": "Mock RomM",
        "url": f"http://127.0.0.1:{fake_port}",
        "auth": {"mode": "token", "token": "rmm_mocktoken"},
        "added_at": "2026-12-13T00:00:00+00:00",
    }],
    # The legacy section is what the kiosk -> lock migration keys on; a config
    # without it reads as a fresh install and no card is ever selected (#325).
    "kiosk": {"enabled": False, "failed_attempts": 0, "idle_seconds": 120,
              "locked_until": 0, "pin_hash": "", "pin_salt": "", "pin_set_at": "",
              "platforms": [], "unlock_minutes": 10},
    "emulation": {"enabled": True, "platform_emulators": {}},
    # The state the previous release leaves behind, so the card is reachable.
    "ui": {"last_seen_version": previous},
    "web": {"bind": "127.0.0.1", "port": app_port, "window": {}},
}
with open(f"{home}/config.json", "w", encoding="utf-8") as fh:
    json.dump(config, fh, indent=1)
PY
say "home_seeded=server,kiosk,ui.last_seen_version=$PREVIOUS"

SIZE="$(stat -c%s "$APPIMAGE")"
python3 - "$WORK/api/releases/latest.json" "$TAG" "$ASSET" "$SIZE" "$BUILD" <<'PY' || die "could not write the pinned latest.json"
import json, sys
path, tag, asset, size, build = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
latest = {"tag_name": tag, "name": f"RomMArcade {tag}",
          "body": f"This release was built from commit `{build}`.",
          "published_at": "2026-12-13T00:00:00Z",
          "assets": [{"name": asset, "size": size,
                      "browser_download_url": "http://127.0.0.1/qa"}]}
with open(path, "w", encoding="utf-8") as fh:
    json.dump(latest, fh, indent=1)
PY
python3 -m http.server "$API_PORT" --bind 127.0.0.1 --directory "$WORK/api" > "$WORK/api.log" 2>&1 &
PIDS+=($!)
sleep 1
UPDATE_API="http://127.0.0.1:$API_PORT/releases/latest.json"
say "update_api=$UPDATE_API names=$TAG"

# --- 5. serve the artifact itself -----------------------------------------
ROMARCADE_HOME="$HOME_DIR" ROMMARCADE_UPDATE_API="$UPDATE_API" \
  "$APPDIR/AppRun" serve --host 127.0.0.1 --port "$APP_PORT" > "$WORK/app.log" 2>&1 &
PIDS+=($!)
STATUS="$WORK/status.json"
ok=""
for _ in $(seq 1 90); do
  if curl -sS -m 3 -o "$STATUS" "http://127.0.0.1:$APP_PORT/api/status" 2>/dev/null && [ -s "$STATUS" ]; then ok=1; break; fi
  sleep 1
done
[ -n "$ok" ] || { tail -20 "$WORK/app.log" >&2; die "the artifact's serve never answered on $APP_PORT"; }

STATUS_LINES="$(python3 - "$STATUS" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print("status_version=%s" % d.get("version"))
print("status_build=%s" % d.get("build"))
print("status_previous_version=%s" % (d.get("previous_version") or ""))
print("status_configured=%s" % str(bool(d.get("configured"))).lower())
print("status_reachable=%s" % str(bool((d.get("server") or {}).get("reachable"))).lower())
print("status_platforms=%s" % (d.get("server") or {}).get("platforms"))
print("status_update_available=%s" % str(bool((d.get("update") or {}).get("available"))).lower())
PY
)" || die "could not read /api/status"
while IFS= read -r line; do say "$line"; done <<< "$STATUS_LINES"
get() { printf '%s\n' "$STATUS_LINES" | awk -F= -v k="$1" '$1 == k {print substr($0, length(k)+2)}'; }

# --- 6. two dumps of the same page ----------------------------------------
CHROME="${CHROME_BIN:-}"
if [ -z "$CHROME" ]; then
  for cand in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v "$cand" >/dev/null 2>&1; then CHROME="$(command -v "$cand")"; break; fi
  done
fi
[ -n "$CHROME" ] || die "no chrome/chromium on this runner (set CHROME_BIN)"
say "chrome=$CHROME"
URL="http://127.0.0.1:$APP_PORT/#/"
DUMPS=()
for i in 1 2; do
  out="$WORK/dom$i.html"
  # A hung browser must red the row, not hang the job: a headless Chrome under
  # a loaded box can sit in --dump-dom for minutes.
  timeout 240 "$CHROME" --headless=new --no-sandbox --disable-gpu --no-first-run --no-default-browser-check \
    --user-data-dir="$WORK/chrome$i" --virtual-time-budget=20000 --dump-dom "$URL" \
    > "$out" 2>"$WORK/chrome$i.err" || say "note=chrome dump$i exited $?"
  DUMPS+=("$out")
  say "dump$i bytes=$(stat -c%s "$out")"
done

COUNTS="$WORK/counts.json"
python3 "$ROOT/packaging/ci/dom_counts.py" "${DUMPS[@]}" --chunk "$CHUNK" --card > "$COUNTS" 2>"$WORK/counts.err"
COUNTS_RC=$?
cat "$COUNTS"
[ $COUNTS_RC -eq 0 ] || die "the two dumps disagree on counts (see counts.json)"

field() { python3 - "$COUNTS" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
key = sys.argv[2]
if key in d:
    print(d[key])
else:
    print(d["dumps"][0].get(key))
PY
}
card_field() { python3 - "$COUNTS" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
facts = d["dumps"][0].get("card_facts") or {}
value = facts.get(sys.argv[2])
print(len(value) if isinstance(value, list) else value)
PY
}

# --- 7. the access log: cards that were fetched, not cards that happened ---
ACCESS_LOG="$HOME_DIR/rommarcade.log"
ROMS_READS=0
[ -f "$ACCESS_LOG" ] && ROMS_READS="$(grep -c 'GET /api/roms' "$ACCESS_LOG" || true)"
say "access_log=$ACCESS_LOG api_roms_reads=$ROMS_READS"
[ -f "$ACCESS_LOG" ] || say "note=no rommarcade.log in the artifact's home"

CARDS="$(field game_cards)"
VIEW_CHILDREN="$(field view_children)"
CARD="$(field card)"
STABLE="$(field stable)"
CHUNK_MATCHES="$(field chunk_matches)"
HEADING="$(card_field heading)"
ITEMS="$(card_field items)"
HREF="$(card_field href)"
KIOSK="$(card_field kiosk)"

if [ "$MODE" = "pass" ]; then
  # --- 8. the dismiss path, which --dump-dom cannot reach -----------------
  DISMISS="$WORK/dismiss.json"
  DISMISS_OK=false
  DBG_PORT="$(free_port)"
  "$CHROME" --headless=new --no-sandbox --disable-gpu --no-first-run --no-default-browser-check \
    --user-data-dir="$WORK/chrome-dismiss" --remote-debugging-port="$DBG_PORT" "$URL" \
    > "$WORK/chrome-dismiss.log" 2>&1 &
  DISMISS_PID=$!
  PIDS+=("$DISMISS_PID")
  if timeout 300 python3 "$ROOT/packaging/ci/dom_dismiss.py" "$DBG_PORT" "$URL" > "$DISMISS" 2>"$WORK/dismiss.err"; then
    DISMISS_OK=true
  fi
  cat "$DISMISS" 2>/dev/null
  [ -s "$WORK/dismiss.err" ] && tail -5 "$WORK/dismiss.err"
  kill "$DISMISS_PID" 2>/dev/null
  dfield() { python3 - "$DISMISS" "$1" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("")
    raise SystemExit
print(d.get(sys.argv[2]))
PY
  }
  CARD_BEFORE="$(dfield card_before)"
  CARD_AFTER="$(dfield card_after)"
  VIEW_DELTA="$(dfield view_children_delta)"
  GRID_BEFORE="$(dfield game_cards_before)"
  GRID_AFTER="$(dfield game_cards_after)"
  ACTIVE="$(dfield active_after)"

  say "assert version got=$(get status_version) want=$VERSION"
  say "assert previous_version got=$(get status_previous_version) want=$PREVIOUS"
  say "assert configured got=$(get status_configured)"
  say "assert server_reachable got=$(get status_reachable)"
  say "assert update_available got=$(get status_update_available) want=false"
  say "assert cards>0 got=$CARDS"
  say "assert view_children>1 got=$VIEW_CHILDREN"
  say "assert card_drawn got=$CARD"
  say "assert stable got=$STABLE"
  say "assert chunk_matches got=$CHUNK_MATCHES"
  say "assert card_heading got=$HEADING want=What's new in $VERSION"
  say "assert card_items got=$ITEMS want=$CARD_ITEMS"
  say "assert card_href got=$HREF want=…/tag/$TAG"
  say "assert kiosk_screen got=$KIOSK want=false"
  say "assert api_roms_reads>0 got=$ROMS_READS"
  say "assert dismiss_ran got=$DISMISS_OK (json=$DISMISS)"
  say "assert card_before got=$CARD_BEFORE want=1"
  say "assert card_after got=$CARD_AFTER want=0"
  say "assert view_children_delta got=$VIEW_DELTA want=-1 (the card is one child of .view)"
  say "assert game_cards_unchanged got=$GRID_BEFORE->$GRID_AFTER"
  say "observe focus_after_dismiss got=$ACTIVE (expect_focus_return=$FOCUS_RETURN)"

  OK=true
  [ "$(get status_version)" = "$VERSION" ] || OK=false
  [ "$(get status_previous_version)" = "$PREVIOUS" ] || OK=false
  [ "$(get status_configured)" = "true" ] || OK=false
  [ "$(get status_reachable)" = "true" ] || OK=false
  [ "$(get status_update_available)" = "false" ] || OK=false
  [ "${CARDS:-0}" -gt 0 ] 2>/dev/null || OK=false
  [ "${VIEW_CHILDREN:-0}" -gt 1 ] 2>/dev/null || OK=false
  [ "$CARD" = "True" ] || OK=false
  [ "$STABLE" = "True" ] || OK=false
  [ "$CHUNK_MATCHES" = "True" ] || OK=false
  [ "$HEADING" = "What's new in $VERSION" ] || OK=false
  [ "$ITEMS" = "$CARD_ITEMS" ] || OK=false
  case "$HREF" in *"/tag/$TAG") ;; *) OK=false ;; esac
  [ "$KIOSK" = "False" ] || OK=false
  [ "${ROMS_READS:-0}" -gt 0 ] 2>/dev/null || OK=false
  [ "$DISMISS_OK" = "true" ] || OK=false
  [ "$CARD_BEFORE" = "1" ] || OK=false
  [ "$CARD_AFTER" = "0" ] || OK=false
  [ "$VIEW_DELTA" = "-1" ] || OK=false
  [ -n "$GRID_BEFORE" ] && [ "$GRID_BEFORE" = "$GRID_AFTER" ] || OK=false
  # The focus half is a contract of the release, not of the row: 0.20.8 predates
  # #344, so asking it to return focus would red a correct build.
  if [ "$FOCUS_RETURN" = "yes" ]; then
    say "assert focus_returned got=$ACTIVE want=not BODY"
    [ -n "$ACTIVE" ] && [ "$ACTIVE" != "BODY" ] || OK=false
  else
    say "note=focus_return not asserted: --expect-focus-return no for $TAG"
  fi
else
  # --- 8c. the control must be blank *for the shipped reason* -------------
  # A cabinet screen is also 0 cards / <=1 child, so the row asserts the card
  # was drawn and the desktop route is what drew it. Otherwise the control
  # passes on a page that has nothing to do with the defect.
  say "assert cards==0 got=$CARDS"
  say "assert view_children<=1 got=$VIEW_CHILDREN"
  say "assert card_drawn got=$CARD (the defect: the card *instead of* the page)"
  say "assert stable got=$STABLE"
  say "assert chunk_matches got=$CHUNK_MATCHES"
  say "assert kiosk_screen got=$KIOSK want=false"
  say "assert previous_version got=$(get status_previous_version) want=$PREVIOUS"
  OK=true
  [ "${CARDS:-1}" = "0" ] || OK=false
  [ "${VIEW_CHILDREN:-2}" -le 1 ] 2>/dev/null || OK=false
  [ "$CARD" = "True" ] || OK=false
  [ "$STABLE" = "True" ] || OK=false
  [ "$CHUNK_MATCHES" = "True" ] || OK=false
  [ "$KIOSK" = "False" ] || OK=false
  [ "$(get status_previous_version)" = "$PREVIOUS" ] || OK=false
fi

say "ROW_RESULT mode=$MODE tag=$TAG ok=$OK"
[ "$OK" = "true" ] || exit 1
exit 0
