#!/bin/bash
# Does this binary own the pixels next to it?
#
#   verify_artifact.sh <path-to-AppImage>
#
# PyInstaller and AppImage embed timestamps, so a rebuild of the same source is
# not bit-identical. Before an AppImage row is claimed for a tag, run this
# against the asset people downloaded: OK means these captures are of that
# binary, MISMATCH means they are of a different build and the row needs one
# fresh capture. Never transfer the claim on the filename alone.
set -u
APP=$1
HERE=$(cd "$(dirname "$0")" && pwd)
WANT=$(python3 -c "import json;print(json.load(open('$HERE/provenance.json'))['artifact_sha256'])")
GOT=$(sha256sum "$APP" | cut -d' ' -f1)
if [ "$WANT" = "$GOT" ]; then
  echo "OK: the captures here belong to this binary (${GOT:0:16}...)."
  exit 0
fi
echo "MISMATCH: captures are of ${WANT:0:16}..., this file is ${GOT:0:16}... - re-capture for this build."
exit 1
