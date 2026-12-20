"""The operator lock: the PIN, the attempt policy and the operator session.

The PIN is checked here, on the service, never in the page.  A browser-side
gate is a suggestion: `curl` does not run JavaScript.  Everything in this
module is stdlib so `rommarcade serve` keeps its no-dependency rule.

What this is: a lock against the person holding the joystick on a cabinet.
What this is not: protection against someone with the config file on disk.
That distinction belongs in `docs/kiosk.md`, in the first paragraph.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from typing import Any

PIN_LENGTH = 4
# scrypt at 2**14 costs ~60-100 ms on a Raspberry Pi Zero 2 W, which is the
# delay a 4-digit PIN needs to not be brute-forced by hand.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
DKLEN = 32

# Free tries before the first wait, then the ladder in seconds.
BACKOFF_SECONDS = (0, 0, 0, 30, 120, 600, 1800)
MAX_ATTEMPTS = 3


def human_wait(seconds: int) -> str:
    """A wait, rounded up and spoken: "30 seconds", "1 minute", "2 minutes".

    Rounding up is the rule that matters — `retry_after: 61` is not "1 minute"
    to anyone watching a disabled field for sixty-one seconds.  A table of
    answers rather than arithmetic, because a formatter nobody re-reads once it
    looks plausible is where the boundary bugs live.
    """
    total = int(seconds)
    if total <= 0:
        raise ValueError("human_wait needs a positive wait")
    if total < 60:
        return f"{total} second" if total == 1 else f"{total} seconds"
    # The ceiling is deliberate and is not to be floored to match the client's
    # countdown readout (#354): the penalty must not end before the field says
    # it will, and a second rounding rule next to the server's would disagree
    # with the control it is attached to.
    minutes = -(-total // 60)  # ceil
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


def refusal_sentence(attempts_left: int | None, retry_after: int) -> str:
    """One sentence for four states, composed where the numbers already are.

    Rows three and four differ by their first word on purpose: the attempt that
    *starts* a lockout is still a failed attempt, and the next one is not.
    """
    if retry_after <= 0:
        left = max(0, int(attempts_left or 0))
        return f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left."
    wait = human_wait(retry_after)
    if attempts_left is None:
        return f"Too many tries. Wait {wait} before trying again."
    return f"Wrong PIN. Wait {wait} before trying again."
MAX_BACKOFF = BACKOFF_SECONDS[-1]

OPERATOR_COOKIE = "ra_operator"


def _digest(pin: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        pin.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=DKLEN
    )


def valid_pin(pin: Any) -> bool:
    """A kiosk PIN is exactly four digits: it is entered on a numpad."""
    text = str(pin or "")
    return len(text) == PIN_LENGTH and text.isdigit()


def hash_pin(pin: str) -> dict[str, str]:
    salt = os.urandom(16)
    return {"pin_salt": salt.hex(), "pin_hash": _digest(str(pin), salt).hex()}


def pin_matches(pin: Any, salt_hex: Any, hash_hex: Any) -> bool:
    salt_text = str(salt_hex or "")
    hash_text = str(hash_hex or "")
    if not salt_text or not hash_text:
        return False
    try:
        salt = bytes.fromhex(salt_text)
    except ValueError:
        return False
    try:
        candidate = _digest(str(pin or ""), salt).hex()
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(candidate, hash_text)


def backoff_seconds(failed_attempts: int) -> int:
    """How long the door stays shut after this many consecutive misses."""
    index = min(max(int(failed_attempts or 0), 0), len(BACKOFF_SECONDS) - 1)
    return BACKOFF_SECONDS[index]


def new_operator_token() -> str:
    return secrets.token_hex(32)


class OperatorSession:
    """Short-lived unlocks, in memory on purpose.

    A page reload keeps the unlock; a service restart re-locks.  That asymmetry
    is the point: restarting the app is operator action, refreshing a tab is not.
    """

    def __init__(self, unlock_minutes: int = 10):
        self._tokens: dict[str, float] = {}
        # The Tauri shell's own session, on the monotonic clock (0 is none).
        self._shell_until = 0.0
        self._window = max(1, int(unlock_minutes or 10)) * 60

    def set_window(self, unlock_minutes: int) -> None:
        self._window = max(1, int(unlock_minutes or 10)) * 60

    @property
    def window(self) -> int:
        return self._window

    def grant(self) -> str:
        token = new_operator_token()
        self._tokens[token] = time.time() + self._window
        self._prune()
        return token

    def share_shell(self, seconds: float) -> None:
        """The Tauri shell unlocked (or, with 0, locked) its window.

        Only the parent process can write to this service's stdin, and its
        window is the one client, so the session needs no token here.
        """
        self._shell_until = time.monotonic() + seconds if seconds > 0 else 0.0

    def _shell_live(self) -> bool:
        return self._shell_until > time.monotonic()

    def valid(self, token: str | None) -> bool:
        if self._shell_live():
            return True
        if not token:
            return False
        expiry = self._tokens.get(token)
        if expiry is None:
            return False
        if expiry <= time.time():
            self._tokens.pop(token, None)
            return False
        return True

    def touch(self, token: str | None) -> None:
        """Slide the idle window on every allowed write."""
        if self._shell_live():
            self._shell_until = time.monotonic() + self._window
        if token and token in self._tokens:
            self._tokens[token] = time.time() + self._window

    def revoke(self, token: str | None) -> None:
        if token:
            self._tokens.pop(token, None)

    def revoke_all(self) -> None:
        self._tokens.clear()
        self._shell_until = 0.0

    def expires_at(self, token: str | None) -> float:
        return self._tokens.get(token or "", 0.0)

    def _prune(self) -> None:
        now = time.time()
        for token in [key for key, expiry in self._tokens.items() if expiry <= now]:
            self._tokens.pop(token, None)
