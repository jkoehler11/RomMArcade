#!/usr/bin/env python3
"""Run `fdroid update` for an APK whose signing key was replaced once.

    update_index.py <old key's certificate, DER> <release key's SHA-256>

A release is signed with the old debug key for Android 7 and 8, and with the
release key, which carries the debug key's statement that it takes over, for
Android 9 and later (packaging/android/sign.sh).  `fdroid update` refuses an
APK with two keys.

F-Droid's app reads an installed copy's key the old way, and there Android
gives the oldest key, so to the app every copy of a release is signed with the
debug key.  An index that names only the release key makes it say "Signature
mismatch, can't install" (it did, on 2026-12-31).  So the debug key goes first,
which is the one the app shows and compares.  The release key goes second, for
copies of the first repository, which carried that key alone.

What may replace an installed copy is still Android's decision.
"""

import sys
from pathlib import Path

from fdroidserver import common, index, update

certificate, release = Path(sys.argv[1]).read_bytes(), sys.argv[2]
old = common.signer_fingerprint(certificate)
convert = index.convert_version


def convert_version(*args, **kwargs):
    version = convert(*args, **kwargs)
    version["manifest"]["signer"] = {"sha256": [old, release]}
    return version


common.get_first_signer_certificate = lambda path: certificate
index.convert_version = convert_version
sys.argv = ["fdroid update", "--pretty"]
update.main()
