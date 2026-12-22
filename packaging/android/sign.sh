#!/usr/bin/env bash
# Sign a release APK: packaging/android/sign.sh <unsigned.apk> <signed.apk>
#
# Releases up to 0.26.0 were signed with the debug key in this repository.
# Android installs an update only when its key follows from the installed
# one, so every APK carries `lineage.bin`: the debug key's own statement that
# the release key replaces it. Android 9 and later then install a release over
# those copies, keep their settings, and accept only the release key from then
# on. Android 7 and 8 do not know about replaced keys and see the debug key.
#
# The release key is a secret:
#   ANDROID_KEYSTORE            the keystore file
#   ANDROID_KEYSTORE_PASSWORD   its password (the key has the same one)
set -euo pipefail

unsigned=$1
signed=$2
here=$(cd "$(dirname "$0")" && pwd)
debug=$here/../../src-tauri/gen/android/app/debug.keystore
: "${ANDROID_KEYSTORE:?the release keystore}" "${ANDROID_KEYSTORE_PASSWORD:?its password}"
export ANDROID_KEYSTORE_PASSWORD
sdk=${ANDROID_HOME:-$HOME/android-sdk}
tools=$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)

"$tools/zipalign" -f -P 16 4 "$unsigned" "$signed"
"$tools/apksigner" sign \
  --lineage "$here/lineage.bin" --rotation-min-sdk-version 28 \
  --ks "$debug" --ks-key-alias androiddebugkey --ks-pass pass:android \
  --next-signer \
  --ks "$ANDROID_KEYSTORE" --ks-key-alias rommarcade --ks-pass env:ANDROID_KEYSTORE_PASSWORD \
  "$signed"
rm -f "$signed.idsig"

# The one that matters: the key Android 9 and later see is the release key.
wanted=$(cat "$here/release-cert.sha256")
certs=$("$tools/apksigner" verify --min-sdk-version 28 --print-certs "$signed")
echo "$certs"
if [[ $certs != *"$wanted"* ]]; then
  echo "$signed is not signed with the release key" >&2
  exit 1
fi
badging=$("$tools/aapt2" dump badging "$signed")
if [[ $badging == *application-debuggable* ]]; then
  echo "$signed is debuggable" >&2
  exit 1
fi
