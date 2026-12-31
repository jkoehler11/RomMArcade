#!/usr/bin/env bash
# Make the F-Droid repository: packaging/fdroid/build.sh <release.apk> <folder>
#
# The folder gets what F-Droid's app reads: the APK, an index signed with the
# release key, and the texts and pictures. The `pages` workflow publishes it.
#
# The APK is the release's own file, so a copy from either place updates from
# the other. update_index.py says how its two keys go into the index.
#
# Needs fdroidserver, and apksigner from the Android build tools. The release
# key, which signs the index here, is a secret, as in sign.sh:
#   ANDROID_KEYSTORE, ANDROID_KEYSTORE_PASSWORD
set -euo pipefail

apk=$(realpath "$1")
out=$2
here=$(cd "$(dirname "$0")" && pwd)
root=$here/../..
: "${ANDROID_KEYSTORE:?the release keystore}" "${ANDROID_KEYSTORE_PASSWORD:?its password}"
export ANDROID_KEYSTORE_PASSWORD
keystore=$(realpath "$ANDROID_KEYSTORE")

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/repo"
cp -r "$here/metadata" "$work/"
cp "$here/config.yml" "$work/config.yml"
printf 'keystore: %s\n' "$keystore" >> "$work/config.yml"
chmod 600 "$work/config.yml"

cp "$root/site/img/icon.png" "$work/icon.png"
shots=$work/metadata/com.rommarcade.app/en-US/phoneScreenshots
mkdir -p "$shots"
cp "$root/site/img/icon.png" "$shots/../icon.png"
# F-Droid takes PNG and JPEG only; the website's pictures are WebP.
python3 - "$root/site/img" "$shots" <<'PY'
import sys
from pathlib import Path
from PIL import Image
source, target = map(Path, sys.argv[1:])
for number, name in enumerate(("phone-home", "phone-game", "phone-search"), 1):
    Image.open(source / f"{name}.webp").convert("RGB").save(target / f"{number}-{name}.png")
PY

cp "$apk" "$work/repo/"
release=$(cat "$root/packaging/android/release-cert.sha256")
certs=$(apksigner verify --min-sdk-version 28 --print-certs "$apk")
if [[ $certs != *"$release"* ]]; then
  echo "$apk is not signed with the release key" >&2
  exit 1
fi
keytool -exportcert -keystore "$root/src-tauri/gen/android/app/debug.keystore" \
  -storepass android -alias androiddebugkey -file "$work/debug.der"
old=$(sha256sum < "$work/debug.der" | cut -d' ' -f1)

(cd "$work" && python3 "$here/update_index.py" "$work/debug.der" "$release")

# fdroid leaves out an APK it does not like and still succeeds.
python3 - "$work/repo/index-v2.json" "$(basename "$apk")" "$old" "$release" <<'PY'
import json
import sys
index = json.load(open(sys.argv[1], encoding="utf-8"))
versions = index["packages"]["com.rommarcade.app"]["versions"].values()
names = [version["file"]["name"] for version in versions]
if names != ["/" + sys.argv[2]]:
    sys.exit(f"the index lists {names}, not {sys.argv[2]}")
signers = [version["manifest"]["signer"]["sha256"] for version in versions]
if signers != [sys.argv[3:]]:
    sys.exit(f"the index names the keys {signers}, not {sys.argv[3:]}")
PY

mkdir -p "$out"
cp -r "$work/repo/." "$out/"
