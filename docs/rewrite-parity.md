# Python route parity

Every route the Python API answers has one row below. State is one of `ported`
(the Rust command is the only implementation and the Vue transport calls it),
`in progress` (planned or partly written, still served by the Python sidecar),
`stays in Python` (a route that will not move) or `dropped` (no longer needed).
A route with no row is a defect. `in progress` rows name the module, command or
blocker; the cutover phase cannot start while any remain.

Phase 6's EmuLibrary C ABI wrapper lives at `src-tauri/src/native/emulibrary.rs`
(`emulibrary_version` 1.5.9, ABI 1, smoke-tested on Linux and Windows), opened
lazily from `native/service.rs` with the resource directory Tauri publishes. The
read-only `GET /api/emulation` and `GET /api/emulation/layout` routes are on it;
`PUT /api/emulation/layout` is also on it; the sidecar reopens its native
handle when that config file changes (`EmuLibraryService._sync_native`), so
its Python-library routes see the new layout. The other `/api/emulation/*`
rows move to `ported` as their commands land.

Summary: 179 routes, 84 ported, 95 in progress, 0 stays in Python, 0 dropped.

## Flipped namespaces

| Method | Route | State | Rust command | Evidence |
|---|---|---|---|---|
| GET | `/api/config` | ported | `core_config_get` | `commands/core.rs`: `config_get_payload`; Python route `GET /api/config` |
| POST | `/api/config/test` | ported | `core_config_test` | `commands/core.rs`: `config_test_payload` (missing URL 400, refused token 401, probe payload) |
| GET | `/api/servers` | ported | `core_servers_list` | `commands/core.rs`: `servers_list_payload` (8-bullet mask, active id) |
| POST | `/api/servers` | ported | `core_servers_add` | `commands/core.rs`: `servers_add_payload` (url, auth, name, `activate` default true) |
| DELETE | `/api/servers/{id}` | ported | `core_servers_remove` | `commands/core.rs`: `servers_remove_payload` |
| POST | `/api/servers/{id}/activate` | ported | `core_servers_activate` | `commands/core.rs`: `servers_activate_payload` (masked server plus fresh status) |
| POST | `/api/config/pair/start` | ported | `core_pair_start` | `commands/core.rs`: `pair_start_payload` |
| POST | `/api/config/pair/poll` | ported | `core_pair_poll` | `commands/core.rs`: `pair_poll_payload` (pending, denied, expired, approved) |
| GET | `/api/emulation` | ported | `core_emulation_status` | `commands/core.rs`: `emulation_status_from` over native `status`; off/unavailable/ready providers |
| GET | `/api/emulation/layout` | ported | `core_emulation_layout` | `commands/core.rs`: `emulation_layout_from` over native `layout` |
| PUT | `/api/emulation/layout` | ported | `core_emulation_layout_set` | `commands/core.rs`: `emulation_layout_set_from` over native `layout.set`; sidecar reopens handle (`tests/test_emulibrary_layout_reopen.py`) |
| GET | `/api/emulation/launch-plan` | ported | `core_emulation_launch_plan` | `commands/core.rs`: `emulation_launch_plan_from` over native `launch_plan`, default-emulator fallback, 404 `PLATFORM_NOT_FOUND` shape |
| GET | `/api/log` | ported | `core_log_tail` | `commands/core.rs`: `log_tail_payload` (last N lines of the final 256 KiB, clamp 10–2000) |
| GET | `/api/roms/{id}/achievements` | ported | `core_rom_achievements` | `commands/core.rs`: `rom_achievements_from` / `rom_achievements_payload` (300 s cache, earned/hardcore dates, badge URLs still Python) |
| GET | `/api/achievements` | ported | `core_achievements` | `commands/core.rs`: `achievements_overview_from` / `achievements_overview_payload` (120 s cache, library + `ra_progression`) |
| GET | `/api/genres` | ported | `core_genres` | `commands/core.rs`: `genres_from` over the visible shelf (`visibility_sets`, platform-key filter) / `genres_payload` |
| GET | `/api/history` | ported | `core_history` | `commands/core.rs`: `game_history_from` (library IDs + `StateStore.history(100)`, first 30) |
| GET | `/api/installs` | ported | `core_installs` | `commands/core.rs`: `installs_payload` (library IDs, platform visibility, genres per install, 20 history) |
| POST | `/api/installs/repair` | ported | `core_installs_repair` | `commands/core.rs`: `installs_repair_payload` over `StateStore::repair` |
| GET | `/api/roms/{id}/playtime` | ported | `core_rom_playtime` | `commands/core.rs`: `rom_playtime_payload` over `StateStore::playtime_summary` |
| POST | `/api/roms/{id}/playtime/reset` | ported | `core_rom_playtime_reset` | `commands/core.rs`: `rom_playtime_reset_payload` |
| GET | `/api/roms/by-igdb/{id}` | ported | `core_rom_by_igdb` | `commands/core.rs`: `rom_by_igdb_from` over RomM `by-metadata-provider`, 600 s cache, 404 sentence |
| GET | `/api/tasks/{id}` | ported | `core_task` | `commands/core.rs`: `task_from` over RomM `/api/tasks/{id}` (covers `/api/tasks/scan`) |
| GET | `/api/platforms/supported` | ported | `core_supported_platforms` | `commands/core.rs`: `supported_platforms_from` / `platform_choice` (catalogue minus used keys, sorted) |
| GET | `/api/favorites` | ported | `core_favorites` | `commands/core.rs`: `favorites_from` / `favorite_selection` (40 s cache; owner match, single-row fallback) |
| POST | `/api/roms/{id}/favorite` | ported | `core_set_favorite` | `commands/core.rs`: `set_favorite_from` (creates Favorites via multipart when absent, add/remove ROM, 403/409 sentences) |
| GET | `/api/collections` | ported | `core_collections` | `commands/core.rs`: `collections_from` / `collection_row` (40 s cache, 403 can_write, smart rows merged) |
| POST | `/api/collections` | ported | `core_collection_create` | `commands/core.rs`: `collection_create_from` (name required 400, named roms added after create) |
| GET | `/api/collections/{id}` | ported | `core_collection_get` | `commands/core.rs`: `collection_get_from` (snapshot lookup, 404 sentence) |
| PUT | `/api/collections/{id}` | ported | `core_collection_update` | `commands/core.rs`: `collection_update_from` (omitted rom_ids resend the current membership) |
| DELETE | `/api/collections/{id}` | ported | `core_collection_delete` | `commands/core.rs`: `collection_delete_from` (`{deleted}`, cache dropped) |
| POST | `/api/collections/{id}/roms` | ported | `core_collection_roms_add` | `commands/core.rs`: `collection_membership_from` (400 empty, refetched row) |
| DELETE | `/api/collections/{id}/roms` | ported | `core_collection_roms_remove` | `commands/core.rs`: `collection_membership_from` (400 empty, refetched row) |
| GET | `/api/collections/virtual` | ported | `core_virtual_collections` | `commands/core.rs`: `virtual_collections_from` (kind fallback, 404/422 read empty, 40 s cache) |
| GET | `/api/play-next` | ported | `core_play_next` | `commands/core.rs`: `play_next_from` (40 s cache; owner match, non-smart/non-virtual, empty queue default) |
| POST | `/api/roms/{id}/play-next` | ported | `core_set_play_next` | `commands/core.rs`: `set_play_next_from` (creates the queue on first use, 403/409 sentences, adopts a 409 race) |
| GET | `/api/emulation/emulators` | ported | `core_emulation_emulators` | `commands/core.rs`: `emulation_emulators_from` over native `emulators` (platform filter) |
| GET | `/api/emulation/bios` | ported | `core_emulation_bios` | `commands/core.rs`: `emulation_bios_from` over native `bios` (emulator choice fallback, unknown platform reads `platform_known: false`) |
| GET | `/api/emulation/saves` | ported | `core_emulation_saves` | `commands/core.rs`: `emulation_saves_from` over native `saves` (unknown platform reads empty) |
| GET | `/api/emulation/configs` | ported | `core_emulation_configs` | `commands/core.rs`: `emulation_configs_from` over native `configs` (Rust filters device/q, sorts by name, caps limit) |
| GET | `/api/debug` | ported | `core_debug` | `commands/core.rs`: `debug_payload` (masked config, paths, pid; `python: null` in the Tauri build) |
| GET | `/api/displays` | ported | `core_displays` | `commands/core.rs`: `displays_payload` / `domain/displays.rs` (kscreen, xrandr, wlr-randr, Windows, macOS parsers; launch display) |
| GET | `/api/controllers` | ported | `core_controllers` | `commands/core.rs`: `controllers_payload` / `domain/controllers.rs` (Linux sysfs bitmaps, SDL GUID pads via libloading, classification, profile labels/mappings) |
| GET | `/api/firmware/{id}` | ported | `core_firmware` | `commands/core.rs`: `firmware_from` / `firmware_rows` / `emulation_bios_root` |
| POST | `/api/firmware/{id}/delete` | ported | `core_firmware_delete` | `commands/core.rs`: `delete_firmware_from` |
| POST | `/api/firmware/upload` | ported | `core_firmware_upload` | `commands/core.rs`: `upload_firmware_from` / `RomMClient::upload_firmware_file` |
| GET | `/api/music` | ported | `core_music_home` | `commands/core.rs`: `music_home_from` |
| GET | `/api/music/games` | ported | `core_music_games` | `commands/core.rs`: `music_games_from` / `domain/music.rs` |
| GET | `/api/music/facets/{kind}` | ported | `core_music_facets` | `commands/core.rs`: `music_facets_from` / `domain/music.rs` |
| GET | `/api/music/playlists` | ported | `core_music_playlists` | `commands/core.rs`: `music_playlists_from` |
| POST | `/api/music/favorite` | ported | `core_music_favorite` | `commands/core.rs`: `set_music_favorite_from` |
| POST | `/api/window/{action}` (close, drag, maximize, minimize) | ported | `core_window_action` | `commands/window.rs`; the Tauri client now routes `api.windowAction` through the transport |
| POST | `/api/window/fullscreen` | ported | `core_window_fullscreen` | `commands/window.rs`; `api.windowFullscreen` routes through the transport |
| GET | `/api/emulation/input` | ported | `core_emulation_input` | `commands/core.rs`: `emulation_input_from` / `domain/inputs.rs` |
| POST | `/api/emulation/input` | ported | `core_emulation_prepare_input` | `commands/core.rs`: `emulation_prepare_input_from` / `domain/inputs.rs` |
| GET | `/api/highscores/status` | ported | `core_highscores_status` | `commands/core.rs`: `highscores_status_payload` / `domain/highscores.rs` (hi2txt lookup, Java, definitions, bundled games list) |
| GET | `/api/roms/{id}/similar` | ported | `core_rom_similar` | `commands/core.rs`: `similar_roms_from` (RomM `/similar` rows resolved onto the shelf, deduped, 300 s cache; 404/405 reads `unsupported: true`) |
| POST | `/api/roms/{id}/rescan` | ported | `core_rom_rescan` | `commands/core.rs`: `rescan_rom_from` (quick scan of one game; 400 tasks.run refusal) |
| GET | `/api/roms/{id}/media` | ported | `core_rom_media` | `commands/core.rs`: `rom_media_from` / `rom_media_payload` (no 120 s detail cache: reads RomM each call) |
| POST | `/api/soundtracks/inspect` | ported | `core_soundtrack_inspect` | `commands/core.rs`: `inspect_soundtrack_payload` / `domain/audiotags.rs` (`_soundtrack_body` validation, strict base64, ID3v2/FLAC tag read, format, rewritable) |
| DELETE | `/api/roms/{id}/files/{file_id}` | ported | `core_rom_file_delete` | `commands/core.rs`: `delete_rom_file_from` (last ROM file goes through `/api/roms/delete`; mirrors `game_removed`/`files_left`) |
| POST | `/api/roms/{id}/media/{manual|walkthrough}/upload` | ported | `core_rom_doc_upload` | `commands/core.rs`: `upload_rom_doc_from` / `media_upload_body` (multipart file part, 64 MB cap, repaints media) |
| POST | `/api/roms/{id}/media/walkthrough/gamefaqs` | ported | `core_rom_gamefaqs` | `commands/core.rs`: `add_gamefaqs_walkthrough_from` |
| POST | `/api/roms/{id}/media/doc/delete` | ported | `core_rom_doc_delete` | `commands/core.rs`: `delete_rom_doc_from` |
| POST | `/api/roms/{id}/media/manual/redownload` | ported | `core_rom_manual_redownload` | `commands/core.rs`: `redownload_manual_from` |
| DELETE | `/api/media/{id}/manual` | ported | `core_rom_manual_delete` | `commands/core.rs`: `delete_scraped_manual_from` (GET media bytes still HTTP) |
| POST | `/api/roms/{id}/media/screenshot/upload` | ported | `core_rom_screenshot_upload` | `commands/core.rs`: `upload_rom_screenshot_from` (`screenshotFile` part + `rom_id` query, 24 MB cap) |
| DELETE | `/api/roms/{id}/media/screenshot/{screenshot_id}` | ported | `core_rom_screenshot_delete` | `commands/core.rs`: `delete_rom_screenshot_from` |
| GET | `/api/deeplink` | ported | `core_deeplink_get` | `commands/core.rs`: `deeplink_take_payload` (the Tauri URL handler pushes into the same queue) |
| POST | `/api/deeplink` | ported | `core_deeplink_push` | `commands/core.rs`: `deeplink_push_payload` / `domain/deeplink.rs` (url or rom body, server switch, 400 sentences) |
| GET | `/api/roms/{id}/notes` | ported | `core_rom_notes` | `commands/core.rs`: `rom_notes_from` / `notes_payload` (30 s cache, me 300 s, can_write reason) |
| POST | `/api/roms/{id}/notes` | ported | `core_rom_note_save` | `commands/core.rs`: `save_note_from` (create; validation, 403 capability) |
| PUT | `/api/roms/{id}/notes/{note}` | ported | `core_rom_note_save` | `commands/core.rs`: `save_note_from` (update by id) |
| DELETE | `/api/roms/{id}/notes/{note}` | ported | `core_rom_note_delete` | `commands/core.rs`: `delete_note_from` |
| GET | `/api/kiosk` | ported | `core_lock_status` | `domain/lock.rs`: `OperatorLock::status`; shapes pinned by `tests/fixtures/lock_routes.json` |
| POST | `/api/kiosk/disable` | ported | `core_lock_disable` | `domain/lock.rs`: `OperatorLock::disable`; shapes pinned by `tests/fixtures/lock_routes.json` |
| POST | `/api/kiosk/enable` | ported | `core_lock_enable` | `domain/lock.rs`: `OperatorLock::enable` (confirms an existing PIN, never replaces it); shapes pinned by `tests/fixtures/lock_routes.json` |
| POST | `/api/kiosk/lock` | ported | `core_lock_relock` | `domain/lock.rs`: `OperatorLock::relock`; shapes pinned by `tests/fixtures/lock_routes.json` |
| POST | `/api/kiosk/pin` | ported | `core_lock_set_pin` | `domain/lock.rs`: `OperatorLock::set_pin`; shapes pinned by `tests/fixtures/lock_routes.json` |
| POST | `/api/kiosk/unlock` | ported | `core_lock_unlock` | `domain/lock.rs`: `OperatorLock::unlock` (shared attempt ladder, 401/429 fields); shapes pinned by `tests/fixtures/lock_routes.json` |

The config reads are read-only over the config file (or a live probe): Rust reads
`config.json` from disk on each call, so it matches the sidecar after any write
the sidecar has made. The sidecar's `ConfigStore` and `StateStore` reload when
another writer replaces the file (`tests/test_external_state_bridge.py`), and the
server reloads the config and clears its caches (`_sync_external_config`) on the
next request after an external change, so a Rust server-profile write or a pairing
approval is visible to Python without a restart. `PUT /api/config`, downloads,
updates and the library still stay on HTTP until the remaining payload sections
(`emulation_status`, the lock answer) have Rust owners and the other shared
caches follow the same file.

Every command passes one operator gate (`commands/lock.rs`: `gate`) before it
runs. A command that is not on its open list is refused with the Python 403 while
Big Picture is locked, so a newly ported write is locked by default. The unlock
session lives in Rust; the shell sends its remaining time to the sidecar over the
stdin pipe (`operator <seconds>`), so routes still served by Python follow it.

## Every route

| Method | Route | State | Rust module / command | Notes |
|---|---|---|---|---|
| GET | `/api/achievements` | ported | `core_achievements` | `commands/core.rs`: `achievements_overview_payload` |
| GET | `/api/badge/({id})/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/bios` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/bios/local/({id})` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/bios/local/delete` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/bios/local/upload` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/bios/repair` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/collections` | ported | `core_collections` | `commands/core.rs`: `collections_from` |
| POST | `/api/collections` | ported | `core_collection_create` | `commands/core.rs`: `collection_create_from` |
| DELETE | `/api/collections/({id})` | ported | `core_collection_delete` | `commands/core.rs`: `collection_delete_from` |
| GET | `/api/collections/({id})` | ported | `core_collection_get` | `commands/core.rs`: `collection_get_from` |
| PUT | `/api/collections/({id})` | ported | `core_collection_update` | `commands/core.rs`: `collection_update_from` |
| GET | `/api/collections/({id})/cover(?:/({id}))?` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| DELETE | `/api/collections/({id})/roms` | ported | `core_collection_roms_remove` | `commands/core.rs`: `collection_membership_from` |
| GET | `/api/collections/({id})/roms` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/collections/({id})/roms` | ported | `core_collection_roms_add` | `commands/core.rs`: `collection_membership_from` |
| GET | `/api/collections/virtual` | ported | `core_virtual_collections` | `commands/core.rs`: `virtual_collections_from` |
| GET | `/api/collections/virtual/cover` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/collections/virtual/roms` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| PUT | `/api/config` | in progress | `domain/config.rs`, `commands/core.rs` | the file bridge lets Python see a Rust write, but the sidecar's in-memory caches still need clearing on an external change |
| POST | `/api/config/pair/poll` | ported | `core_pair_poll` | `commands/core.rs`: `pair_poll_payload` |
| POST | `/api/config/pair/start` | ported | `core_pair_start` | `commands/core.rs`: `pair_start_payload` |
| GET | `/api/controllers` | ported | `core_controllers` | `commands/core.rs`: `controllers_payload` / `domain/controllers.rs` (sysfs + SDL detection, 2 s Python probe cache dropped, profile override/start_exits_game from config) |
| GET | `/api/cover/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/debug` | ported | `core_debug` | `commands/core.rs`: `debug_payload` |
| GET | `/api/deeplink` | ported | `core_deeplink_get` | `commands/core.rs`: `deeplink_take_payload` (takes the pending target once, focuses the window) |
| POST | `/api/deeplink` | ported | `core_deeplink_push` | `commands/core.rs`: `deeplink_push_payload` / `domain/deeplink.rs` (url or rom body, server switch) |
| GET | `/api/displays` | ported | `core_displays` | `commands/core.rs`: `displays_payload` / `domain/displays.rs` |
| GET | `/api/downloads` | in progress | `domain/downloads.rs`, `commands/core.rs` (`core_downloads_list/cancel/clear`) | commands exist; transport stays on HTTP while the sidecar still runs installs and owns the live job list |
| POST | `/api/downloads/([A-Za-z0-9_-]+)/cancel` | in progress | `domain/downloads.rs`, `commands/core.rs` (`core_downloads_list/cancel/clear`) | commands exist; transport stays on HTTP while the sidecar still runs installs and owns the live job list |
| POST | `/api/downloads/clear` | in progress | `domain/downloads.rs`, `commands/core.rs` (`core_downloads_list/cancel/clear`) | commands exist; transport stays on HTTP while the sidecar still runs installs and owns the live job list |
| GET | `/api/emulation` | ported | `core_emulation_status` | `commands/core.rs`: `emulation_status_from` |
| GET | `/api/emulation/bios` | ported | `core_emulation_bios` | `commands/core.rs`: `emulation_bios_from` |
| GET | `/api/emulation/cheevos` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/cheevos/login` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/cheevos/logout` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/configs` | ported | `core_emulation_configs` | `commands/core.rs`: `emulation_configs_from` |
| GET | `/api/emulation/configs/([^/]+)` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/cores` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/cores/install` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/cores/uninstall` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/emulators` | ported | `core_emulation_emulators` | `commands/core.rs`: `emulation_emulators_from` |
| GET | `/api/emulation/input` | ported | `core_emulation_input` | `commands/core.rs`: `emulation_input_from`; `domain/inputs.rs` Azahar status (native `platform_mapping` + config choice) |
| POST | `/api/emulation/input` | ported | `core_emulation_prepare_input` | `commands/core.rs`: `emulation_prepare_input_from`; `domain/inputs.rs` `ensure_azahar_pad` (profile rewrite, backup, state file) |
| POST | `/api/emulation/install` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/jobs` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/jobs/([A-Za-z0-9_-]+)` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/launch-plan` | ported | `core_emulation_launch_plan` | `commands/core.rs`: `emulation_launch_plan_from` |
| GET | `/api/emulation/layout` | ported | `core_emulation_layout` | `commands/core.rs`: `emulation_layout_from` |
| PUT | `/api/emulation/layout` | ported | `core_emulation_layout_set` | `commands/core.rs`: `emulation_layout_set_from` |
| GET | `/api/emulation/platform/([^/]+)` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/platform/([^/]+)/emulator` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/saves` | ported | `core_emulation_saves` | `commands/core.rs`: `emulation_saves_from` |
| POST | `/api/emulation/uninstall` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/update` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/emulation/updates` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/emulation/updates/check` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/favorites` | ported | `core_favorites` | `commands/core.rs`: `favorites_from` |
| GET | `/api/firmware/({id})` | ported | `core_firmware` | `commands/core.rs`: `firmware_from` / `firmware_rows` (RomM firmware list plus bios target/installed/platform via native layout) |
| POST | `/api/firmware/({id})/delete` | ported | `core_firmware_delete` | `commands/core.rs`: `delete_firmware_from` (RomM `/api/firmware/delete`, firmware.write 403 sentence) |
| POST | `/api/firmware/upload` | ported | `core_firmware_upload` | `commands/core.rs`: `upload_firmware_from` / `RomMClient::upload_firmware_file` (4 MB strict base64 chunks, 2 GB cap, spool, streamed multipart with Content-Length) |
| GET | `/api/game-session` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/genre-shelves` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/genres` | ported | `core_genres` | `commands/core.rs`: `genres_from` |
| GET | `/api/hero/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/highscores/status` | ported | `core_highscores_status` | `commands/core.rs`: `highscores_status_payload` / `domain/highscores.rs` |
| GET | `/api/history` | ported | `core_history` | `commands/core.rs`: `game_history_from` |
| POST | `/api/install` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/installs` | ported | `core_installs` | `commands/core.rs`: `installs_payload` |
| POST | `/api/installs/({id})/uninstall` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| POST | `/api/installs/repair` | ported | `core_installs_repair` | `commands/core.rs`: `installs_repair_payload` |
| GET | `/api/kiosk` | ported | `core_lock_status` | `domain/lock.rs`: `OperatorLock::status` |
| POST | `/api/kiosk/disable` | ported | `core_lock_disable` | `domain/lock.rs`: `OperatorLock::disable` |
| POST | `/api/kiosk/enable` | ported | `core_lock_enable` | `domain/lock.rs`: `OperatorLock::enable` (confirms an existing PIN, never replaces it) |
| POST | `/api/kiosk/lock` | ported | `core_lock_relock` | `domain/lock.rs`: `OperatorLock::relock` |
| POST | `/api/kiosk/pin` | ported | `core_lock_set_pin` | `domain/lock.rs`: `OperatorLock::set_pin` |
| POST | `/api/kiosk/unlock` | ported | `core_lock_unlock` | `domain/lock.rs`: `OperatorLock::unlock` (shared attempt ladder, 401/429 fields) |
| GET | `/api/library` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/library` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/library/refresh` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/log` | ported | `core_log_tail` | `commands/core.rs`: `log_tail_payload` |
| GET | `/api/media/({id})/asset` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/media/({id})/doc/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| DELETE | `/api/media/({id})/manual` | ported | `core_rom_manual_delete` | `commands/core.rs`: `delete_scraped_manual_from` (DELETE `/api/roms/{id}/manuals`, media refresh) |
| GET | `/api/media/({id})/manual` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/music` | ported | `core_music_home` | `commands/core.rs`: `music_home_from` (stats, games facet, playlists; 45 s cache dropped; stream routes stay sidecar) |
| GET | `/api/music/cover/({id})` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/music/facets/([a-z-]+)` | ported | `core_music_facets` | `commands/core.rs`: `music_facets_from` / `domain/music.rs` (`music_params`, `facet_page`, `platform_facet`; 404 for unknown list) |
| POST | `/api/music/favorite` | ported | `core_music_favorite` | `commands/core.rs`: `set_music_favorite_from` (POST/DELETE `/api/music/favorites`, 403 roms.user.write sentence) |
| GET | `/api/music/favorites` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/music/games` | ported | `core_music_games` | `commands/core.rs`: `music_games_from` / `game_page` (RomM 502 sentence) |
| GET | `/api/music/playlists` | ported | `core_music_playlists` | `commands/core.rs`: `music_playlists_from` / `domain/music.rs` `playlist` |
| GET | `/api/music/playlists/({id})/tracks` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/music/stream/({id})` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| HEAD | `/api/music/stream/({id})` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/music/tracks` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/pad/edges` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/platform-icon/([A-Za-z0-9][A-Za-z0-9._-]{0,80})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/platform-logo/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/platforms` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/platforms` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/platforms/([^/]+)/upload` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/platforms/supported` | ported | `core_supported_platforms` | `commands/core.rs`: `supported_platforms_from` |
| POST | `/api/play` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/play-next` | ported | `core_play_next` | `commands/core.rs`: `play_next_from` |
| POST | `/api/play/stop` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/player` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| POST | `/api/player` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/player/command` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/pulse` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/roms` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/roms/({id})` | in progress | no Rust module yet (Phase 6/7, #271/#272) | Python route still serves the browser and the sidecar |
| GET | `/api/roms/{id}/achievements` | ported | `core_rom_achievements` | `commands/core.rs`: `rom_achievements_payload` |
| POST | `/api/roms/{id}/favorite` | ported | `core_set_favorite` | `commands/core.rs`: `set_favorite_from` |
| DELETE | `/api/roms/({id})/files/({id})` | ported | `core_rom_file_delete` | `commands/core.rs`: `delete_rom_file_from` (last ROM file removes the game, 400/403/404/409 sentences, drops the shelf cache) |
| GET | `/api/roms/({id})/highscores` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| GET | `/api/roms/({id})/media` | ported | `core_rom_media` | `commands/core.rs`: `rom_media_from` / `rom_media_payload` (scraped + file manuals, walkthroughs, screenshots, game/visibility refusals) |
| POST | `/api/roms/({id})/media/(manual|walkthrough)/upload` | ported | `core_rom_doc_upload` | `commands/core.rs`: `upload_rom_doc_from` (multipart file part + `X-Upload-Filename`, 64 MB cap, media refresh) |
| POST | `/api/roms/({id})/media/doc/delete` | ported | `core_rom_doc_delete` | `commands/core.rs`: `delete_rom_doc_from` (manual/walkthrough file delete, media refresh) |
| POST | `/api/roms/({id})/media/manual/redownload` | ported | `core_rom_manual_redownload` | `commands/core.rs`: `redownload_manual_from` |
| DELETE | `/api/roms/({id})/media/screenshot/({id})` | ported | `core_rom_screenshot_delete` | `commands/core.rs`: `delete_rom_screenshot_from` (`assets.write` scope sentence) |
| POST | `/api/roms/({id})/media/screenshot/upload` | ported | `core_rom_screenshot_upload` | `commands/core.rs`: `upload_rom_screenshot_from` (`screenshotFile` part, 24 MB cap) |
| POST | `/api/roms/({id})/media/walkthrough/gamefaqs` | ported | `core_rom_gamefaqs` | `commands/core.rs`: `add_gamefaqs_walkthrough_from` (Gamespot URL check, 120 s timeout) |
| GET | `/api/roms/{id}/notes` | ported | `core_rom_notes` | `commands/core.rs`: `rom_notes_from` |
| POST | `/api/roms/{id}/notes` | ported | `core_rom_note_save` | `commands/core.rs`: `save_note_from` |
| DELETE | `/api/roms/{id}/notes/{note}` | ported | `core_rom_note_delete` | `commands/core.rs`: `delete_note_from` |
| PUT | `/api/roms/{id}/notes/{note}` | ported | `core_rom_note_save` | `commands/core.rs`: `save_note_from` |
| POST | `/api/roms/({id})/patch` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| POST | `/api/roms/({id})/play-next` | ported | `core_set_play_next` | `commands/core.rs`: `set_play_next_from` |
| GET | `/api/roms/{id}/playtime` | ported | `core_rom_playtime` | `commands/core.rs`: `rom_playtime_payload` |
| POST | `/api/roms/{id}/playtime/reset` | ported | `core_rom_playtime_reset` | `commands/core.rs`: `rom_playtime_reset_payload` |
| GET | `/api/roms/by-igdb/{id}` | ported | `core_rom_by_igdb` | `commands/core.rs`: `rom_by_igdb_from` over RomM `by-metadata-provider`, 600 s cache, 404 sentence |
| GET | `/api/tasks/{id}` | ported | `core_task` | `commands/core.rs`: `task_from` over RomM `/api/tasks/{id}` (covers `/api/tasks/scan`) |
| GET | `/api/platforms/supported` | ported | `core_supported_platforms` | `commands/core.rs`: `supported_platforms_from` / `platform_choice` (catalogue minus used keys, sorted) |
| GET | `/api/favorites` | ported | `core_favorites` | `commands/core.rs`: `favorites_from` / `favorite_selection` (40 s cache; owner match, single-row fallback) |
| POST | `/api/roms/{id}/favorite` | ported | `core_set_favorite` | `commands/core.rs`: `set_favorite_from` (creates Favorites via multipart when absent, add/remove ROM, 403/409 sentences) |
| POST | `/api/roms/({id})/rescan` | ported | `core_rom_rescan` | `commands/core.rs`: `rescan_rom_from` (POST `/api/tasks/scan` quick, `roms_ids`, 400 scope / 409 / 502) |
| GET | `/api/roms/({id})/saves` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/saves/bind` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| GET | `/api/roms/({id})/saves/channels` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/saves/restore` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/saves/slot` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/saves/slots` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/saves/snapshots` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/saves/upload` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| GET | `/api/roms/({id})/similar` | ported | `core_rom_similar` | `commands/core.rs`: `similar_roms_from` (`similar_payload` / `playable_similar`, 300 s cache, unsupported on 404/405) |
| GET | `/api/roms/({id})/soundtracks` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| POST | `/api/roms/({id})/soundtracks` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| DELETE | `/api/roms/({id})/soundtracks/({id})` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| POST | `/api/roms/({id})/soundtracks/retag` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| GET | `/api/roms/({id})/states` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/states/({id})/download` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/states/({id})/play` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/states/clear` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/roms/({id})/states/upload` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| GET | `/api/roms/({id})/troubleshoot` | in progress | Phase 5/6 | route depends on a RomM write or a subsystem with no Rust command yet |
| GET | `/api/roms/by-igdb/{id}` | ported | `core_rom_by_igdb` | `commands/core.rs`: `rom_by_igdb_from` |
| POST | `/api/saves/({id})/(favorite|rename|visibility|delete|labels)` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| GET | `/api/saves/({id})/download` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| POST | `/api/saves/delete` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| GET | `/api/screenshot/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| GET | `/api/search` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/servers` | ported | `core_servers_add` | `commands/core.rs`: `servers_add_payload` |
| DELETE | `/api/servers/{id}` | ported | `core_servers_remove` | `commands/core.rs`: `servers_remove_payload` |
| POST | `/api/servers/{id}/activate` | ported | `core_servers_activate` | `commands/core.rs`: `servers_activate_payload` |
| POST | `/api/soundtracks/inspect` | ported | `core_soundtrack_inspect` | `commands/core.rs`: `inspect_soundtrack_payload` / `domain/audiotags.rs` (body validation, base64, ID3/FLAC tag read, rewritable) |
| GET | `/api/state-screenshot/({id})` | in progress | `domain/library.rs`, `domain/media.rs`, `domain/naming.rs` | Rust fetch/page/genre/media primitives and tests exist; the command layer and transport are not wired yet (media URLs are fetched by the page directly, so they need a blob route) |
| POST | `/api/states/delete` | in progress | Phase 6 (#271): save sync | `rommarcade/saves.py` and `states.py` stay in the sidecar until the ABI call map is ported |
| GET | `/api/status` | in progress | `domain/status.rs` (`status_base`, `config_payload`) | payload still carries emulation, kiosk and jukebox sections owned by Phase 6 |
| POST | `/api/storage/download` | in progress | Phase 6 (#271): EmuLibrary C ABI | `src-tauri/src/native/emulibrary.rs` does not exist yet |
| GET | `/api/tasks/{id}` | ported | `core_task` | `commands/core.rs`: `task_from` (also `/api/tasks/scan`) |
| GET | `/api/tasks/scan` | ported | `core_task` | `commands/core.rs`: `task_from` (`scan` matches the id pattern) |
| GET | `/api/update` | in progress | `domain/updates.rs`, `commands/core.rs` (`core_update_get/check/dismiss`) | commands exist, transport not mapped while the sidecar shares `update-state.json`; `POST /api/update/install` is not ported |
| POST | `/api/update/check` | in progress | `domain/updates.rs`, `commands/core.rs` (`core_update_get/check/dismiss`) | commands exist, transport not mapped while the sidecar shares `update-state.json`; `POST /api/update/install` is not ported |
| POST | `/api/update/dismiss` | in progress | `domain/updates.rs`, `commands/core.rs` (`core_update_get/check/dismiss`) | commands exist, transport not mapped while the sidecar shares `update-state.json`; `POST /api/update/install` is not ported |
| POST | `/api/update/install` | in progress | `domain/updates.rs`, `commands/core.rs` (`core_update_get/check/dismiss`) | commands exist, transport not mapped while the sidecar shares `update-state.json`; `POST /api/update/install` is not ported |
| POST | `/api/window/close` | ported | `core_window_action` | `commands/window.rs`: `core_window_action` (close; Tauri `WebviewWindow::close`) |
| POST | `/api/window/drag` | ported | `core_window_action` | `commands/window.rs`: `core_window_action` (drag via `start_dragging`) |
| POST | `/api/window/fullscreen` | ported | `core_window_fullscreen` | `commands/window.rs`: `core_window_fullscreen` (`fullscreen_wanted` toggle/true/false) |
| POST | `/api/window/maximize` | ported | `core_window_action` | `commands/window.rs`: `core_window_action` (toggle maximize, returns `maximized`) |
| POST | `/api/window/minimize` | ported | `core_window_action` | `commands/window.rs`: `core_window_action` (minimize) |

`/api/lock` and `/api/lock/*` are rewritten to `/api/kiosk` and `/api/kiosk/*` before dispatch, so they share the kiosk rows. Rows marked `RE` in the Python source are listed with `{id}` or `{slug}` placeholders.

## Dropped and static routes

| Route | State | Notes |
|---|---|---|
| `GET /`, `GET /index.html` and the other `rommarcade/web` assets | in progress | The Tauri window serves the bundled `frontend/` tree in Phase 1; the Python service still serves the same files for the browser and headless `serve` mode until Phase 7 removes it. |
| `GET /assets/romm/*` | dropped | It is the RomM asset pass-through the browser used before covers were proxied through `/api/*`; the proxy routes stay and are listed above. |