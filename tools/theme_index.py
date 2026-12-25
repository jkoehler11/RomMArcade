"""Write the theme store's list, themes/index.json, from the folders beside it.

    python3 tools/theme_index.py          write it
    python3 tools/theme_index.py --check  fail when it is out of date

RomMArcade reads the list from the main branch and takes only files that match
it (src-tauri/src/domain/theme_store.rs), so run this after every change to a
theme.  It refuses what the store would not serve, and a style sheet that loads
anything from outside the theme.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

THEMES = Path(__file__).resolve().parent.parent / "themes"
FORMAT = 1
KINDS = {".css", ".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".svg", ".woff2", ".woff", ".ttf", ".otf"}
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".avif"}
FILE_LIMIT = 32 * 1024 * 1024
THEME_LIMIT = 64 * 1024 * 1024


class Refused(Exception):
    pass


def outside(text: str) -> bool:
    """Whether a style sheet or a drawing loads something that isn't the theme's."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r'xmlns(:\w+)?="[^"]*"', "", text)
    return bool(re.search(r"@import|<script|https?:|url\(\s*['\"]?\s*//|\\", text, flags=re.I))


def entry(folder: Path) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", folder.name):
        raise Refused(f"{folder.name}: a theme's folder is lower case letters, digits and -")
    manifest = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
    for key in ("name", "author", "description", "preview"):
        if not str(manifest.get(key) or "").strip():
            raise Refused(f"{folder.name}: theme.json has no {key}")
    files = []
    for path in sorted(folder.rglob("*")):
        if path.is_dir():
            continue
        name = path.relative_to(folder).as_posix()
        if path.is_symlink() or any(part.startswith(".") for part in name.split("/")):
            raise Refused(f"{folder.name}/{name}: not a file the store can serve")
        if name != "theme.json" and path.suffix.lower() not in KINDS:
            raise Refused(f"{folder.name}/{name}: not a kind of file a theme can hold")
        data = path.read_bytes()
        if len(data) > FILE_LIMIT:
            raise Refused(f"{folder.name}/{name}: larger than 32 MB")
        if path.suffix.lower() in (".css", ".svg") and outside(data.decode("utf-8")):
            raise Refused(f"{folder.name}/{name}: loads something from outside the theme")
        files.append({"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    names = {row["path"] for row in files}
    if manifest["preview"] not in names or Path(manifest["preview"]).suffix.lower() not in PICTURES:
        raise Refused(f"{folder.name}: its preview is not a picture in the folder")
    if sum(row["size"] for row in files) > THEME_LIMIT:
        raise Refused(f"{folder.name}: larger than 64 MB")
    # Any change to any file is a new version.
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {
        "id": folder.name,
        "name": manifest["name"],
        "author": manifest["author"],
        "description": manifest["description"],
        "colors": manifest.get("colors", {}),
        "app": manifest.get("app", {}),
        "preview": manifest["preview"],
        "digest": digest,
        "files": files,
    }


def index(root: Path = THEMES) -> str:
    folders = [path for path in root.iterdir() if path.is_dir()]
    themes = sorted((entry(folder) for folder in folders), key=lambda row: row["name"].lower())
    return json.dumps({"format": FORMAT, "themes": themes}, indent=1, ensure_ascii=False) + "\n"


def main() -> int:
    path = THEMES / "index.json"
    try:
        text = index()
    except (Refused, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    if "--check" not in sys.argv:
        path.write_text(text, encoding="utf-8", newline="\n")
        return 0
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        print("themes/index.json is out of date: run python3 tools/theme_index.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
