#!/usr/bin/env bash
# What an installed RomMArcade.app has to do. Usage: macos_check.sh <app> <version>
set -euo pipefail
app=$1
version=$2
exe="$app/Contents/MacOS/RomMArcade"
fail() { echo "$*" >&2; exit 1; }

codesign --verify --deep --strict "$app"
# With no certificate, the hardened runtime makes macOS refuse libemulibrary.dylib.
# The runner loads it anyway, so the signature itself has to be checked.
case "$(codesign -dv "$app" 2>&1 | grep 'flags=')" in
  *runtime*) fail "the ad-hoc signature has the hardened runtime, which blocks EmuLibrary" ;;
esac
for file in "$exe" "$app/Contents/Resources/native/libemulibrary.dylib"; do
  archs=$(lipo -archs "$file")
  echo "$file: $archs"
  for arch in arm64 x86_64; do
    case " $archs " in *" $arch "*) ;; *) fail "missing the $arch half of $file" ;; esac
    floor=$(vtool -arch "$arch" -show-build "$file" | awk '/minos|^ *version/ {print $2; exit}')
    [ "$floor" = 11.0 ] || fail "$file needs macOS ${floor:-?} on $arch, not 11.0"
  done
done
/usr/libexec/PlistBuddy -c 'Print :CFBundleURLTypes' "$app/Contents/Info.plist" | grep -q rommarcade \
  || fail "the app does not claim rommarcade:// links"
for key in NSLocalNetworkUsageDescription NSDocumentsFolderUsageDescription NSRemovableVolumesUsageDescription; do
  /usr/libexec/PlistBuddy -c "Print :$key" "$app/Contents/Info.plist" >/dev/null || fail "no $key: macOS asks without a reason"
done

ROMARCADE_HOME=$(mktemp -d)
export ROMARCADE_HOME
for arch in $(arch -arm64 true 2>/dev/null && echo arm64) x86_64; do
  said=$(arch "-$arch" "$exe" --version)
  echo "$arch: $said"
  case "$said" in "RomMArcade $version"*) ;; *) fail "expected version $version" ;; esac
  arch "-$arch" "$exe" status | tee "$ROMARCADE_HOME/status"
  grep -q "EmuLibrary [0-9]" "$ROMARCADE_HOME/status" || fail "EmuLibrary did not load on $arch"
done

log="$ROMARCADE_HOME/app.log"
"$exe" > "$log" 2>&1 &
pid=$!
trap 'kill $pid 2>/dev/null || true' EXIT
cat > "$ROMARCADE_HOME/window.swift" <<'SWIFT'
import CoreGraphics
let pid = Int(CommandLine.arguments[1])!
let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as! [[String: Any]]
for window in list where window["kCGWindowOwnerPID"] as? Int == pid && window["kCGWindowLayer"] as? Int == 0 {
    print(window["kCGWindowBounds"]!)
}
SWIFT
swiftc -o "$ROMARCADE_HOME/window" "$ROMARCADE_HOME/window.swift"
for _ in $(seq 40); do
  sleep 1
  page=$(lsof -a -p "$pid" -iTCP -sTCP:LISTEN -Fn 2>/dev/null | sed -n 's/^n/http:\/\//p' | head -1)
  window=$("$ROMARCADE_HOME/window" "$pid")
  if [ -n "$page" ] && [ -n "$window" ]; then
    curl -fsS "$page" | grep -q RomMArcade || fail "the page did not answer"
    echo "window open: $window, page at $page"
    exit 0
  fi
done
cat "$log"
fail "no window"
