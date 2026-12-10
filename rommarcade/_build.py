"""Build stamp: empty in a source checkout, written by CI before PyInstaller.

A frozen app has no `.git`, so the commit has to be a file, not a `git rev-parse`
at runtime.  `packaging/stamp_build.py` overwrites this module in the release
workflow; the committed value stays empty, which keeps `--version` and
`/api/status` bare in a checkout and leaves `__version__` — the string the
updater compares and RomM sees — exactly as it was.
"""

COMMIT = ""
