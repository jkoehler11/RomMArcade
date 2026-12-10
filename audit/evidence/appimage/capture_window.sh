#!/bin/bash
# Capture the packaged RomMArcade window at a chosen size, in isolation.
#
#   capture_window.sh <path-to-AppImage> <width> <height> <out.png> [state-dir]
#
# The workstation's own desktop has a second RomMArcade installed with the same
# window title, so an active-window grab there can photograph the wrong build -
# it did once (pid 195036, port 8790, /api/status 0.18.9). A nested compositor
# is off that desktop, so whatever is captured is the binary we launched.
#
# The virtual screen is 2200x1300 regardless of the window size: desktop.py opens
# at 1440x900 by default, and a screen narrower than the window clips it, which
# photographs as the B1 overflow bug and is not.
set -u
APPIMAGE=$1
W=$2
H=$3
OUT=$4
STATE=${5:-/tmp/capture-state}
PORT=$((8900 + (W / 100) % 90))
XR=/tmp/xdg-capture-$W

test -f "$APPIMAGE" || { echo "no such AppImage: $APPIMAGE" >&2; exit 2; }
export XDG_RUNTIME_DIR=$XR
rm -rf "$XR" "$OUT"; mkdir -p "$XR"; chmod 700 "$XR"
[ -d "$STATE" ] || { echo "no state dir: $STATE (point ROMARCADE_HOME at a seeded config)" >&2; exit 2; }
python3 - "$STATE" "$W" "$H" <<'PY'
import json, sys
path, w, h = sys.argv[1] + "/config.json", int(sys.argv[2]), int(sys.argv[3])
d = json.load(open(path))
d.setdefault("web", {})["window"] = {"width": w, "height": h, "maximized": False}
json.dump(d, open(path, "w"), indent=2)
PY

dbus-run-session -- bash -c '
  export XDG_RUNTIME_DIR='"$XR"'
  kwin_wayland --virtual --socket nested-kwin --width 2200 --height 1300 >/tmp/kwin-'"$W"'.log 2>&1 &
  KW=$!
  sleep 4
  export WAYLAND_DISPLAY=nested-kwin QT_QPA_PLATFORM=wayland
  APPIMAGE_EXTRACT_AND_RUN=1 ROMARCADE_HOME='"$STATE"' "'"$APPIMAGE"'" --no-reuse --port '"$PORT"' >/tmp/capture-app-'"$W"'.log 2>&1 &
  APP=$!
  sleep 18
  if kill -0 $APP 2>/dev/null; then echo "app alive=yes pid=$APP"; else echo "app alive=no"; tail -5 /tmp/capture-app-'"$W"'.log; fi
  echo "identity: $(curl -s -m 4 http://127.0.0.1:'"$PORT"'/api/status | head -c 120)"
  spectacle -a -b -n -o '"$OUT"'; echo "spectacle rc=$?"
  kill $APP 2>/dev/null; kill $KW 2>/dev/null
'
python3 - "$OUT" <<'PY'
import sys
from PIL import Image
try:
    print("captured", Image.open(sys.argv[1]).size)
except Exception as exc:
    print("no capture:", exc)
PY
