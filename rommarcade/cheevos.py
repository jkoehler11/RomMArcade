"""The RetroAchievements account RomMArcade remembers between sign-ins.

The emulators each keep their own copy; this is only what lets the app offer the
same account to an emulator installed tomorrow, and what the page shows as "signed
in as".  It is a secret: the file is 0600 and the API never returns the token.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .config import data_dir


class AccountStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else Path(data_dir()) / "cheevos.json"

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def account(self) -> dict[str, str]:
        data = self._read()
        return {
            "username": str(data.get("username") or ""),
            "token": str(data.get("token") or ""),
        }

    def summary(self) -> dict[str, Any]:
        account = self.account()
        return {"username": account["username"], "token_set": bool(account["token"])}

    def save(self, username: str, token: str) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"username": str(username), "token": str(token)}).encode("utf-8")
        handle, temp = tempfile.mkstemp(prefix=".cheevos-", dir=str(self.path.parent))
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(payload)
            os.chmod(temp, 0o600)
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return self.summary()

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
