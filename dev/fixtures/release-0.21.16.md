This release was built from commit `f569026`.

## Big Picture game sessions and controllers

- Big Picture now runs a game as a session: the launcher window steps aside while the emulator runs, the cabinet shows which game is playing, and Start ends the emulator and returns to the cabinet.
- Controllers are detected by hardware type: Xbox, PlayStation, Switch, arcade sticks and keyboard-clone arcade encoders. Settings → Controllers shows what was detected, the active profile and the bindings it uses, with a profile override.
- Hints next to actions follow the active hardware profile, on the shelf and on the focused card or tile. D-pad-as-buttons, arcade stick axes with per-device ranges, Nintendo label swap and I-PAC Ctrl/Alt/Z/X/1 keys are supported.
- Start (or `1` on an I-PAC) exits a running game; the controller watcher handles the emulator's process group.
- A kiosk-forced service starts its own kiosk instance instead of reusing a normal one.

## Local API requests from other web pages are refused

- The local service now checks `Host` and `Origin` before running a request and rejects JSON routes sent as `text/plain`, urlencoded or multipart, answering `403` with a code (`forbidden_host`, `forbidden_origin`, `forbidden_content_type`). A DNS-rebound page or a cross-site POST can no longer read the library, rewrite `config.json` or queue a deep link.
- The wildcard `Access-Control-Allow-Origin: *` header is gone.
- `rommarcade serve`, the default config and `packaging/install.sh` now bind `127.0.0.1`. A headless server reached by IP or by hostname on the LAN still works; other DNS names go in `web.allowed_hosts`. An existing config with `bind: 0.0.0.0` is left as it is.
- There is still no login on a network bind.

## Library list view and icons

- List rows show RomM's metadata columns (platform, size, added, released, rating, length, language and region pills) with sortable headers, and the Platform column drops off on single-platform shelves.
- The actions column sticks to the right edge while scrolling, and installed/installing shows as an icon chip on the cover corner.
- Platform and emulator names show their icon beside the text, with plated tiles behind dark emulator marks.

Requires EmuLibrary 1.5.8.

