"""Assert `pick_asset()` picks the right binary on the machine it is running on.

Run by `.github/workflows/arm64-run.yml` on an aarch64 runner. It lives here and
not inside the workflow's `run:` block because a shell heredoc keeps the YAML
indentation, so an inline script arrives as `IndentationError: unexpected
indent` — which is how this row failed the first time it reached it.

The first assertion is the property, not a literal: this machine's family is the
family the aarch64 asset claims. A fifth family in the vocabulary must not need
an edit here, and a machine the filter cannot name must not pass.
"""

from __future__ import annotations

import os
import platform
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rommarcade.updates import asset_arch, machine_arch, pick_asset  # noqa: E402


def asset(name: str) -> dict[str, object]:
    return {"name": name, "size": 1, "browser_download_url": "https://example.invalid/" + name}


def main() -> int:
    arm = asset("RomMArcade-0.20.3-linux-aarch64.AppImage")
    x86 = asset("RomMArcade-0.20.3-linux-x86_64.AppImage")
    family = machine_arch()
    print("machine:", platform.machine(), "family:", family)
    assert family, "machine_arch() names nothing on this machine"
    assert asset_arch(str(arm["name"])) == family, "the aarch64 asset does not claim this machine's family"

    chosen = pick_asset([x86, arm], platform="linux", version="0.20.3")
    assert chosen is not None, "both listed and nothing offered"
    assert chosen["name"] == arm["name"], (
        "on an aarch64 machine, [x86_64, aarch64] must pick the aarch64 asset, got %r" % (chosen,)
    )
    print("both in the list     ->", chosen["name"])

    chosen = pick_asset([arm, x86], platform="linux", version="0.20.3")
    assert chosen is not None and chosen["name"] == arm["name"], "order must not decide, got %r" % (chosen,)
    print("aarch64 listed first ->", chosen["name"])

    chosen = pick_asset([x86], platform="linux", version="0.20.3")
    assert chosen is None, "an x86_64-only release must offer this machine nothing, got %r" % (chosen,)
    print("x86_64 only          -> None")

    chosen = pick_asset([arm], platform="linux", version="0.20.3")
    assert chosen is not None and chosen["name"] == arm["name"], "an aarch64-only release must still be offered"
    print("aarch64 only         ->", chosen["name"])

    assert pick_asset([], platform="linux", version="0.20.3") is None, "an empty asset list is nothing for this machine"
    print("no assets            -> None")
    return 0


if __name__ == "__main__":
    sys.exit(main())
