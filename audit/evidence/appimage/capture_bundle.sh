#!/bin/bash
# Capture the packaged bundle at exact client widths, in isolation.
#
#   capture_bundle.sh <path-to-AppImage> <state-dir> <out-prefix> <w1> <w2> <w3>
#
# Starts the packaged binary's own service in a nested compositor (so no window
# appears on anyone's desktop), then renders it with audit/gtk_probe.py at each
# width and keeps the get_snapshot() PNG - client-exact, no window chrome.
set -u
APPIMAGE=$1
STATE=${2:-/tmp/capture-state}
PREFIX=$3
shift 3
PORT=8895
XR=/tmp/xdg-bundle-capture
SOCK=nested-bundle

export XDG_RUNTIME_DIR=$XR
rm -rf "$XR"; mkdir -p "$XR"; chmod 700 "$XR"

dbus-run-session -- bash -c '
  export XDG_RUNTIME_DIR='"$XR"'
  kwin_wayland --virtual --socket '"$SOCK"' --width 2200 --height 1300 >/tmp/kwin-bundle.log 2>&1 &
  KW=$!
  sleep 4
  export WAYLAND_DISPLAY='"$SOCK"' QT_QPA_PLATFORM=wayland
  APPIMAGE_EXTRACT_AND_RUN=1 ROMARCADE_HOME='"$STATE"' "'"$APPIMAGE"'" --no-reuse --port '"$PORT"' >/tmp/capture-bundle-app.log 2>&1 &
  APP=$!
  sleep 18
  if kill -0 $APP 2>/dev/null; then echo "app alive=yes pid=$APP"; else echo "app alive=no"; tail -5 /tmp/capture-bundle-app.log; fi
  echo "identity: $(curl -s -m 4 http://127.0.0.1:'"$PORT"'/api/status | head -c 110)"
  for spec in '"$*"'; do
    W=${spec%x*}; H=${spec#*x}
    rm -f /tmp/probe-$W.log
    python3 /tmp/gtk_probe.py $W $H "http://127.0.0.1:'"$PORT"'/#/" '"$PREFIX"'$W.png > /tmp/probe-$W.log 2>&1 &
    P=$!
    for i in $(seq 1 20); do grep -q SNAP /tmp/probe-$W.log 2>/dev/null && break; sleep 2; done
    echo "== $W: $(grep READY /tmp/probe-$W.log | sed s/READY\ // | head -c 260)"
    kill $P 2>/dev/null
  done
  kill $APP 2>/dev/null; kill $KW 2>/dev/null
'
python3 - "$PREFIX" "$*" <<'PY'
import sys
from PIL import Image
prefix, specs = sys.argv[1], sys.argv[2].split()
for spec in specs:
    w = spec.split("x")[0]
    try:
        print(prefix + w + ".png", Image.open(prefix + w + ".png").size)
    except Exception as exc:
        print(prefix + w + ".png", "missing:", exc)
PY
