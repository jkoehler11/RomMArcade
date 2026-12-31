//! Playing a game: what has to be in place first, starting the emulator, and
//! what follows once it has closed.

use std::path::{Path, PathBuf};
use std::process::Child;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, PoisonError};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use super::accounts::own_folder;
use super::core::{
    controllers_payload, earned_achievements, emulation_launch_plan_from, forget_progress, int_of,
    log_tail_payload, or_empty, require_emulation_core, CommandError, CoreState,
};
use super::emulation::away;
use super::saves::{read_ahead, Ahead, Game, Synced};
use super::states;
use crate::domain::config::truthy;
use crate::domain::state::Files;
use crate::domain::{discs, displays, inputs, launching, start_button};
use crate::native::emulibrary::EmuLibrary;

/// An emulator that ends sooner than this with an error never started.
const SETTLE: Duration = Duration::from_millis(2500);
/// How long an emulator may take to close after it is asked to.
const PATIENCE: Duration = Duration::from_secs(3);
/// An emulator may still be writing its save as its process ends.
const WRITING: Duration = Duration::from_secs(2);
const TICK: Duration = Duration::from_millis(100);
const AWARDS_EVERY: Duration = Duration::from_secs(5);
const AWARDS_TRIES: usize = 24;
/// The slot RetroArch is told to load a chosen state from.
const ENTRY_SLOT: u8 = 9;
/// Dolphin stops at a warning for each of these unless told not to.
const NKIT: [&str; 3] = [".nkit.iso", ".nkit.gcz", ".nkit.rvz"];

type Process = Arc<Mutex<Child>>;
type Screen = Box<dyn Fn(bool) + Send + Sync>;

/// The game this app started, while it runs.
pub struct PlayState {
    running: Mutex<Option<(Value, Process)>>,
    starting: AtomicBool,
    /// Games that have closed and whose time and saves are still being kept.
    closing: AtomicUsize,
    pub(super) data: PathBuf,
    /// Told `true` as a game takes the screen, and `false` once it has ended.
    screen: OnceLock<Screen>,
    /// On Android the launch returns before the game ends; what after_play
    /// needs is kept here until the page comes back to the foreground.
    #[cfg(target_os = "android")]
    after: Mutex<Option<PendingAfter>>,
}

#[cfg(target_os = "android")]
struct PendingAfter {
    parts: super::saves::Parts,
    synced: Synced,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

fn log(line: String) {
    println!("rommarcade: {line}");
}

/// In the app's log too, not only on a console nobody has open (#439).
fn note(core: &CoreState, line: String) {
    core.downloads.log(&line);
    log(line);
}

/// The exit code once the process has ended; `None` while it runs.
fn ended(process: &Process) -> Option<i32> {
    match lock(process).try_wait() {
        Ok(status) => status.map(|status| status.code().unwrap_or(-1)),
        Err(_) => Some(-1),
    }
}

impl PlayState {
    pub fn new(data: &Path) -> Self {
        PlayState {
            running: Mutex::default(),
            starting: AtomicBool::new(false),
            closing: AtomicUsize::new(0),
            data: data.to_path_buf(),
            screen: OnceLock::new(),
            #[cfg(target_os = "android")]
            after: Mutex::default(),
        }
    }

    /// Android starts an emulator by intent and does not wait for it to close.
    /// Keep what `after_play` needs on the launch that just started.
    #[cfg(target_os = "android")]
    fn remember_after(&self, parts: super::saves::Parts, synced: Synced) {
        *lock(&self.after) = Some(PendingAfter { parts, synced });
    }

    #[cfg(target_os = "android")]
    fn take_after(&self) -> Option<PendingAfter> {
        lock(&self.after).take()
    }

    /// No game starts while this is held, and none is running or closing.
    pub(super) fn hold_still(&self) -> Result<impl Drop + '_, CommandError> {
        let busy = "A game is running. Close it, then switch.";
        let still = Starting::new(&self.starting)?;
        if lock(&self.running).is_some() {
            return Err(CommandError::new(409, busy));
        }
        if self.closing.load(Ordering::SeqCst) > 0 {
            let message = "The last game's save is still syncing. Try again in a moment.";
            return Err(CommandError::new(409, message));
        }
        Ok(still)
    }

    /// `GET /api/game-session`.
    pub fn session(&self) -> Value {
        let running = lock(&self.running);
        let session = running.as_ref().map(|(session, _)| session.clone());
        session.unwrap_or_else(|| json!({"active": false}))
    }

    /// Who gives a game the screen, and takes it back.
    #[cfg(desktop)]
    pub fn on_screen(&self, tell: impl Fn(bool) + Send + Sync + 'static) {
        let _ = self.screen.set(Box::new(tell));
    }

    fn tell_screen(&self, playing: bool) {
        if let Some(tell) = self.screen.get() {
            tell(playing);
        }
    }

    fn begin(&self, session: Value, process: &Process) {
        *lock(&self.running) = Some((session, process.clone()));
        self.tell_screen(true);
    }

    /// Forget this game, unless another has started since.
    fn finish(&self, process: &Process) {
        let mut running = lock(&self.running);
        if running
            .as_ref()
            .is_some_and(|(_, held)| Arc::ptr_eq(held, process))
        {
            *running = None;
            drop(running);
            self.tell_screen(false);
        }
    }

    /// `POST /api/play/stop`.
    pub fn stop(&self, why: &str) -> Value {
        let running = lock(&self.running).clone();
        let mut stopped = false;
        if let Some((session, process)) = running {
            // Ended processes are reaped here, so a signal cannot reach
            // another program that was given the same id.
            let ask = |force: bool| {
                let mut child = lock(&process);
                let alive = matches!(child.try_wait(), Ok(None));
                if alive {
                    launching::end(&mut child, force);
                }
                alive
            };
            stopped = ask(false);
            if stopped {
                log(format!("stopping rom {} ({why})", session["rom_id"]));
                let leader = lock(&process).id();
                let until = Instant::now() + PATIENCE;
                while ended(&process).is_none() || launching::group_runs(leader) {
                    if Instant::now() >= until {
                        if !ask(true) {
                            launching::end_group(leader);
                        }
                        break;
                    }
                    std::thread::sleep(TICK);
                }
            }
        }
        let mut out = self.session();
        out["stopped"] = json!(stopped);
        out
    }
}

/// One launch at a time: two clicks must not start two emulators.
struct Starting<'a>(&'a AtomicBool);

impl<'a> Starting<'a> {
    fn new(flag: &'a AtomicBool) -> Result<Self, CommandError> {
        if flag.swap(true, Ordering::SeqCst) {
            return Err(CommandError::new(409, "A game is already starting."));
        }
        Ok(Starting(flag))
    }
}

impl Drop for Starting<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

struct Closing<'a>(&'a AtomicUsize);

impl<'a> Closing<'a> {
    fn new(count: &'a AtomicUsize) -> Self {
        count.fetch_add(1, Ordering::SeqCst);
        Closing(count)
    }
}

impl Drop for Closing<'_> {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::SeqCst);
    }
}

/// Where the wait before an emulator starts goes (#439).
struct Phases(Instant, Vec<String>);

impl Phases {
    fn new() -> Self {
        Phases(Instant::now(), Vec::new())
    }

    /// The work since the last mark was this.
    fn mark(&mut self, name: &str) {
        let took = std::mem::replace(&mut self.0, Instant::now()).elapsed();
        self.1.push(format!("{name} {} ms", took.as_millis()));
    }
}

#[derive(Default)]
struct Asked {
    dry_run: bool,
    allow_outdated: bool,
    game_mode: bool,
    /// Play on with a save that is another account's.
    claim_saves: bool,
    /// A save state to start from.
    state: Option<i64>,
}

/// The core that can read a state: the mapped one, or the one that wrote it.
fn state_core(mapping: &Value, state: &Value) -> Result<String, CommandError> {
    let mapped = or_empty(mapping.get("core")).trim().to_string();
    let reported = [state.get("core"), state.get("emulator")].map(or_empty);
    let reported = reported.into_iter().find(|name| !name.trim().is_empty());
    let reported = reported.unwrap_or_default();
    let reported = reported.trim();
    let reported = reported.strip_suffix("_libretro").unwrap_or(reported);
    let unknown = ["", "unknown", "retroarch"].contains(&reported.to_lowercase().as_str());
    if unknown && mapped.is_empty() {
        let message = "This state does not say which RetroArch core wrote it.";
        return Err(CommandError::new(409, message));
    }
    if unknown || reported.eq_ignore_ascii_case(&mapped) {
        return Ok(mapped);
    }
    Ok(reported.to_string())
}

/// Whether a launch plan's core file is this core.
fn is_core(plan: &Value, core: &str) -> bool {
    let file = or_empty(plan.get("core"));
    let name = file.rsplit(['/', '\\']).next().unwrap_or("");
    name.strip_prefix(core)
        .is_some_and(|rest| rest.starts_with("_libretro."))
}

/// Give the emulator what it needs to reach the game and not its own setup.
/// None of it may stop a launch.  Returns a system update that the emulator has
/// to install itself.
fn make_ready(
    library: &EmuLibrary,
    emulator: &str,
    platform: &str,
    file: &Path,
) -> Option<PathBuf> {
    let tell = |doing: &str, method: &str, payload: Value| match library.call(method, &payload) {
        Ok(answer) => Some(answer),
        Err(error) => {
            log(format!("play: {doing} for {emulator}: {}", error.message));
            None
        }
    };
    tell(
        "first-run settings",
        "config.first_run",
        json!({"emulator": emulator, "dry_run": false}),
    );
    // Android keeps Dolphin's Dolphin.ini in its private folder, where
    // EmuLibrary's config paths cannot reach it.  The connected Dolphin
    // DocumentsProvider tree can: write the same first-run answers there so
    // the NKit warning and usage-statistics question never appear.
    #[cfg(target_os = "android")]
    if emulator == "dolphin" {
        match crate::android::prepare_dolphin_first_run() {
            Ok(answer) if answer["changed"] == true => {
                log("play: wrote Dolphin first-run settings".into());
            }
            Ok(_) => {}
            Err(error) => log(format!("play: Dolphin first-run settings: {error}")),
        }
    }
    let name = file.to_string_lossy().to_lowercase();
    if emulator == "dolphin" && NKIT.iter().any(|end| name.ends_with(end)) {
        tell(
            "the NKit warning",
            "config.apply",
            json!({
                "emulator": "dolphin", "target": "dolphin-main", "dry_run": false,
                "settings": {"Interface": {"SkipNKitWarning": "True"}},
            }),
        );
    }
    let bios = json!({"platform": platform, "emulator": emulator, "dry_run": false});
    let done = tell("BIOS files", "bios.repair", bios)?;
    for (key, doing) in [("copied", "copied"), ("failed", "could not copy")] {
        for row in done[key].as_array().into_iter().flatten() {
            let name = row["name"].as_str().or(row.as_str()).unwrap_or("a file");
            log(format!("play: {doing} BIOS {name} for {emulator}"));
        }
    }
    done["installers"][0]["path"].as_str().map(PathBuf::from)
}

/// Android keeps games in shared storage, where emulators can read them: a
/// game downloaded to the app's own folder moves there before it is played.
#[cfg(target_os = "android")]
fn on_shared_storage(
    core: &CoreState,
    library: &EmuLibrary,
    game: &Game,
    installed: &mut Value,
    platform: &str,
) -> Result<(), CommandError> {
    let path = PathBuf::from(or_empty(installed.get("path")));
    if crate::android::is_shared(&path) {
        return Ok(());
    }
    if !path.exists() {
        core.state.forget(game.id);
        let mut error = CommandError::new(
            409,
            "The downloaded game is no longer on this phone. Install it again.".to_string(),
        );
        error.extra.insert("needs_install".into(), json!(true));
        return Err(error);
    }
    if !crate::android::storage_granted() {
        let opened = crate::android::ask_storage();
        let mut error = CommandError::new(
            409,
            crate::android::storage_help(opened, "press Play again"),
        );
        error
            .extra
            .insert("needs_storage_access".into(), json!(true));
        return Err(error);
    }
    let layout = library.call("layout", &json!({})).unwrap_or_default();
    let roms = PathBuf::from(or_empty(layout.get("roms_root")));
    let roms = if roms.as_os_str().is_empty() || !crate::android::is_shared(&roms) {
        crate::android::library_root().join("roms")
    } else {
        roms
    };
    let moved = crate::android::into_shared(&path, &roms).map_err(|error| {
        CommandError::new(
            409,
            format!("Could not move the game to {}: {error}", roms.display()),
        )
    })?;
    let size = ["size", "size_bytes"].map(|key| int_of(installed.get(key)));
    let size = size.into_iter().find(|size| *size > 0).unwrap_or(0);
    log(format!(
        "play rom {}: moved to {}",
        game.id,
        moved.display()
    ));
    *installed = core
        .state
        .record_install(&game.rom, &moved.to_string_lossy(), size, platform);
    Ok(())
}

/// Start an Android emulator with the intent EmuLibrary planned.  Android
/// gives no process to wait on, so saves are synced before the game starts
/// and not sent back when it closes.
#[cfg(target_os = "android")]
fn play_intent(
    core: &Arc<CoreState>,
    game: &Game,
    plan: &Value,
    file: &Path,
    installed: &Value,
    asked: &Asked,
    ahead: impl FnOnce() -> Option<Ahead>,
) -> Result<Value, CommandError> {
    let emulator = &or_empty(plan.get("emulator"));
    let mut answer = json!({
        "command": plan["command"], "path": installed["path"], "play_path": file,
        "launcher": emulator, "core": plan["core"], "provider": "emulibrary", "launch": plan,
    });
    if asked.dry_run {
        answer["dry_run"] = json!(true);
        return Ok(answer);
    }
    let title = or_empty(plan.get("emulator_name"));
    let title = if title.is_empty() {
        emulator.to_string()
    } else {
        title
    };
    // RetroArch opens its own menu, saying nothing, when the core is missing.
    let package = or_empty(plan.get("package"));
    let core_name = or_empty(plan["core"].get("name"));
    let mut intent = plan["intent"].clone();
    match crate::android::retroarch_core(&package, &core_name) {
        crate::android::RetroArchCore::Missing(module) => {
            let mut error = CommandError::new(
                409,
                format!(
                    "{title} does not have the {module} core yet. Open {title}, go to Online \
                     Updater → Core Downloader, download {module}, then press Play again."
                ),
            );
            error.extra.insert("rom_id".into(), json!(game.id));
            error.extra.insert("missing_core".into(), json!(module));
            error.extra.insert("open_app".into(), json!(package));
            error.extra.insert("open_app_name".into(), json!(title));
            return Err(error);
        }
        // The installed build of the core may have its own name: load that.
        crate::android::RetroArchCore::Installed(found) if found != core_name => {
            let path = format!("/data/data/{package}/cores/{found}_libretro_android.so");
            log(format!(
                "play rom {}: core {core_name} is {found} here",
                game.id
            ));
            intent["extras"]["LIBRETRO"] = json!(path);
            answer["core"] = json!({"name": found, "verified": true});
        }
        _ => {}
    }
    // An emulator that opens the game by path (RetroArch) gets a copy in its
    // own media folder: the Play Store build cannot read RomMArcade's.
    let played = file.to_string_lossy().to_string();
    if let Some(extras) = intent["extras"].as_object_mut() {
        if extras
            .values()
            .any(|value| value.as_str() == Some(played.as_str()))
        {
            let media =
                crate::domain::readable::media_folder(&crate::android::shared_storage(), &package);
            let installed_path = PathBuf::from(or_empty(installed.get("path")));
            let source = if installed_path.is_dir() && file.starts_with(&installed_path) {
                installed_path
            } else {
                file.to_path_buf()
            };
            let copy =
                crate::domain::readable::copy_for(&source, file, &media).map_err(|error| {
                    let mut refused = CommandError::new(
                        409,
                        format!(
                        "{title} can only open games in its own folder, and the game could not be \
                         copied to {}: {error}. Open {title} once so it makes that folder, then \
                         press Play again.",
                        media.display()
                    ),
                    );
                    refused.extra.insert("rom_id".into(), json!(game.id));
                    refused
                })?;
            let copy_text = copy.to_string_lossy().to_string();
            for value in extras.values_mut() {
                if value.as_str() == Some(played.as_str()) {
                    *value = json!(copy_text);
                }
            }
            log(format!("play rom {}: {title} opens {copy_text}", game.id));
            answer["play_path"] = json!(copy_text);
        }
    }
    let synced = game.before_play(asked.claim_saves, ahead)?;
    crate::android::push_dolphin_saves().map_err(|error| {
        let mut refused = CommandError::new(
            409,
            format!("Dolphin's saves could not be updated before starting: {error}"),
        );
        refused.extra.insert("rom_id".into(), json!(game.id));
        refused
    })?;
    crate::android::start_intent(&intent).map_err(|error| {
        let mut refused = CommandError::new(409, format!("{title} could not be started: {error}"));
        refused.extra.insert("rom_id".into(), json!(game.id));
        refused
    })?;
    let slug = or_empty(game.rom.get("platform_fs_slug"));
    core.state.mark_played(&game.rom, &slug);
    log(format!("play rom {} with {title} (intent)", game.id));
    answer["launched"] = json!(true);
    answer["saves"] = synced.summary.clone();
    core.play.remember_after(game.parts(), synced);
    Ok(answer)
}

/// Called when the page comes back after an Android launch: the emulator has
/// closed (or the player left it), so read what Dolphin wrote and upload it.
pub fn finish_pending(core: &CoreState) -> Value {
    #[cfg(target_os = "android")]
    {
        let Some(pending) = core.play.take_after() else {
            return json!({"handled": false});
        };
        let game = Game::of_parts(core, pending.parts);
        match game.after_play(&pending.synced) {
            Ok(sent) => {
                if sent > 0 {
                    log(format!(
                        "save sync: sent {sent} save(s) after Dolphin closed"
                    ));
                }
                json!({"handled": true, "uploaded": sent})
            }
            Err(error) => {
                log(format!("save sync: after Dolphin: {}", error.error));
                json!({"handled": true, "uploaded": 0, "error": error.error})
            }
        }
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = core;
        json!({"handled": false})
    }
}

/// Start the game.  Everything that can refuse comes before the saves are
/// synced, and nothing after that changes a file but the emulator.
fn play(core: &Arc<CoreState>, rom_id: i64, asked: &Asked) -> Result<Value, CommandError> {
    let library = require_emulation_core(core)?;
    let _starting = Starting::new(&core.play.starting)?;
    let mut phases = Phases::new();
    // RomM is asked about the saves while the rest is worked out (#439).  What
    // it says is used only once nothing can refuse the launch any more.
    let ahead = (!asked.dry_run).then(|| {
        let core = core.clone();
        std::thread::spawn(move || read_ahead(&core, rom_id))
    });
    let ahead = move || -> Option<Ahead> { ahead?.join().ok()? };
    let game = Game::open(core, rom_id)?;
    // The time goes to whoever started it, whatever server is in use by then.
    let files = core.state.here();
    let refused = |message: String| {
        let mut error = CommandError::new(409, message);
        error.extra.insert("rom_id".into(), json!(rom_id));
        error
    };
    phases.mark("game");
    let mapping = &game.mapping;
    let platform = [mapping.get("platform"), game.rom.get("platform_fs_slug")].map(or_empty);
    let platform = platform.into_iter().find(|name| !name.is_empty());
    let platform = platform.unwrap_or_default();
    let launcher = or_empty(mapping.get("launcher"));

    let state = asked
        .state
        .map(|id| states::wanted(&game, id))
        .transpose()?;
    let wanted_core = match &state {
        Some(_) if launcher != "retroarch" => {
            let message = "Playing from a save state is only supported for RetroArch right now.";
            return Err(refused(message.into()));
        }
        Some(state) => state_core(mapping, state)?,
        None => or_empty(mapping.get("core")),
    };

    let Some(mut installed) = core.state.install_for(rom_id) else {
        let name = or_empty(game.rom.get("name"));
        let name = if name.is_empty() { "This game" } else { &name };
        let mut error = refused(format!("{name} is not installed yet."));
        error.extra.insert("needs_install".into(), json!(true));
        return Err(error);
    };
    #[cfg(target_os = "android")]
    if !asked.dry_run {
        on_shared_storage(core, &library, &game, &mut installed, &platform)?;
    }
    // A dry run only says what would be started, so it changes nothing.
    let mut file = discs::playable(Path::new(&or_empty(installed.get("path"))), !asked.dry_run);
    file = discs::readable_by(&launcher, file, !asked.dry_run);
    if !asked.dry_run && discs::is_romset(&platform) {
        if let Some(archive) = discs::repack(&file) {
            let size = ["fs_size_bytes", "size"].map(|key| int_of(game.rom.get(key)));
            let size = size.into_iter().find(|size| *size > 0).unwrap_or(0);
            let path = archive.to_string_lossy();
            installed = core.state.record_install(&game.rom, &path, size, &platform);
            file = archive;
        }
    }
    // Flycast reads an m3u's tracks through DocumentsContract, which cannot
    // resolve a FileProvider parent on Android.  A one-image playlist can hand
    // Flycast the disc image directly.
    #[cfg(target_os = "android")]
    if launcher == "flycast" {
        if let Some(image) = discs::standalone_image(&file) {
            file = image;
        }
    }
    // Dolphin's private folder has to be connected before the first play:
    // that is how RomMArcade answers its first-run prompts and syncs saves.
    #[cfg(target_os = "android")]
    if !asked.dry_run && launcher == "dolphin" {
        let status = crate::android::dolphin_status();
        if status["supported"] == true && status["connected"] != true {
            let mut error = refused(
                "Connect Dolphin's folder so RomMArcade can set Dolphin up and sync saves.".into(),
            );
            error
                .extra
                .insert("needs_emulator_files".into(), json!("dolphin"));
            error.extra.insert("emulator_name".into(), json!("Dolphin"));
            return Err(error);
        }
    }
    let mut system_update = None;
    if !asked.dry_run && !launcher.is_empty() {
        system_update = make_ready(&library, &launcher, &platform, &file);
    }
    phases.mark("setup");

    let named = |message: String| {
        let name = or_empty(mapping.get("name"));
        let name = if name.is_empty() { &platform } else { &name };
        let mut error = refused(format!("{name}: {message}"));
        error.extra.insert("provider".into(), json!("emulibrary"));
        error
    };
    #[allow(unused_mut)]
    let mut request = json!({
        "platform": platform, "rom_path": file, "emulator": launcher, "core": wanted_core,
    });
    // Every emulator but RetroArch opens a game on Android by a content://
    // link, which RomMArcade grants for the launch.  Flycast's file handling
    // needs RomMArcade's DocumentsProvider URI, not its FileProvider one.
    #[cfg(target_os = "android")]
    {
        let uri = if launcher == "flycast" {
            crate::android::document_uri(&file)
        } else {
            crate::android::content_uri(&file)
        };
        if let Some(uri) = uri {
            request["rom_uri"] = json!(uri);
        }
    }
    let plan = emulation_launch_plan_from(&core.native, core.status.config(), &request)
        .map_err(|error| named(error.error))?;
    if !truthy(&plan["available"]) {
        let message = or_empty(plan.get("message"));
        return Err(named(if message.is_empty() {
            "EmuLibrary could not build a launch plan.".into()
        } else {
            message
        }));
    }
    // The mapped emulator may be gone, and another one used.
    let emulator = or_empty(plan.get("emulator"));
    if state.is_some() && !(emulator == "retroarch" && is_core(&plan, &wanted_core)) {
        return Err(refused(format!(
            "This state was saved with the {wanted_core} core, which is not installed. Install \
             {wanted_core} in RetroArch or choose a state from another core."
        )));
    }
    phases.mark("plan");
    #[cfg(target_os = "android")]
    if plan["launch"] == "android_intent" {
        return play_intent(core, &game, &plan, &file, &installed, asked, ahead);
    }
    let parts = plan["command"].as_array().into_iter().flatten();
    let mut command: Vec<String> = parts.map(|part| or_empty(Some(part))).collect();
    if command.is_empty() {
        return Err(named("EmuLibrary gave no command to run.".into()));
    }
    let env = plan["env"].as_object().into_iter().flatten();
    let mut env = env
        .map(|(name, value)| (name.clone(), or_empty(Some(value))))
        .collect();
    if state.is_some() {
        let before_rom = command.len() - 1;
        command.splice(
            before_rom..before_rom,
            ["-e".into(), ENTRY_SLOT.to_string()],
        );
    }
    let config = core.status.config().get();
    let launch = &config["launch"];
    let fullscreen = launching::fullscreen_enabled(&launch["fullscreen"], &emulator);
    if fullscreen {
        launching::apply_fullscreen(&mut command, &emulator);
        if !asked.dry_run {
            launching::fullscreen_setting(&command, &emulator, &crate::domain::paths::home_dir());
        }
    }
    let display = or_empty(launch.get("display"));
    #[cfg(target_os = "linux")]
    let mut screen = None;
    if !display.trim().is_empty() {
        let rows = displays::list_displays();
        let mut rows = rows["displays"].as_array().into_iter().flatten();
        if let Some(row) = rows.find(|row| row["name"] == display.trim()) {
            let write = !asked.dry_run;
            #[cfg(target_os = "linux")]
            {
                screen = Some(display.trim().to_string());
            }
            launching::apply_display(
                &mut command,
                &mut env,
                row,
                &emulator,
                &core.play.data,
                write,
            );
        }
    }
    if emulator == "retroarch" {
        if let Some(folder) = own_folder(core.status.config(), &core.play.data) {
            launching::apply_own_folders(&mut command, &folder, !asked.dry_run).map_err(
                |error| {
                    refused(format!(
                        "Could not prepare this account's saves folder: {error}"
                    ))
                },
            )?;
        }
    }
    if asked.dry_run {
        return Ok(json!({
            "dry_run": true, "command": command, "rom": rom_id, "path": installed["path"],
            "play_path": file, "provider": "emulibrary", "launch": plan,
        }));
    }

    // Asked before a save is synced: an update changes the program that reads it.
    let skip = std::env::var("ROMMARCADE_SKIP_UPDATE_GATE").is_ok_and(|value| !value.is_empty());
    let pending = core.emulation.updates.pending(&emulator);
    let pending =
        pending.filter(|row| !asked.allow_outdated && !skip && truthy(&row["can_update"]));
    if let Some(update) = pending {
        let text = |key: &str, other: &str| match or_empty(update.get(key)) {
            text if text.is_empty() => other.to_string(),
            text => text,
        };
        let mut error = refused(format!(
            "{} {} can be updated to {}.",
            text("name", &emulator),
            text("current_version", ""),
            text("latest_version", "a newer version")
        ));
        error.extra.insert("needs_emulator_update".into(), update);
        return Err(error);
    }
    let title = or_empty(plan.get("emulator_name"));
    let title = if title.is_empty() { &emulator } else { &title };
    if !launching::exists(&command[0]) {
        return Err(refused(format!("The {title} launcher is missing.")));
    }
    let home = crate::domain::paths::home_dir();
    let output = core.play.data.join("launcher.log");
    match launching::first_start(&command, &emulator, &home) {
        Ok(true) => log(format!("play rom {rom_id}: wrote {title}'s first settings")),
        Ok(false) => {}
        Err(error) => log(format!(
            "play rom {rom_id}: {title}'s first settings: {error}"
        )),
    }
    if let Some(update) = system_update.filter(|_| emulator == "rpcs3") {
        if cfg!(target_os = "linux")
            && launching::install_ps3_firmware(&command, &env, &update, &home, &output)
                .map_err(refused)?
        {
            log(format!(
                "play rom {rom_id}: RPCS3 installed the PS3 system files"
            ));
        }
    }
    let sandboxed = launching::is_sandboxed(&command);
    let pad = inputs::prepare(&emulator, sandboxed, &core.play.data);
    if pad["changed"] == true {
        log(format!("play rom {rom_id}: bound {}", pad["profile"]));
    } else if pad["reason"].as_str().is_some_and(|why| !why.is_empty()) {
        log(format!("play rom {rom_id}: controller: {}", pad["reason"]));
    }
    phases.mark("checks");
    let synced = game.before_play(asked.claim_saves, ahead)?;
    phases.mark("saves");
    let staged = match &state {
        Some(state) => Some(states::stage(&game, state, ENTRY_SLOT)?),
        None => None,
    };
    phases.mark("state");
    note(core, format!("play rom {rom_id}: {}", phases.1.join(", ")));

    let started = SystemTime::now();
    let cwd = or_empty(plan.get("cwd"));
    let child = launching::spawn(&command, &env, &cwd, &output)
        .map_err(|error| refused(format!("{title} could not be started: {error}")))?;
    let pid = child.id();
    let process: Process = Arc::new(Mutex::new(child));
    #[cfg(target_os = "linux")]
    if let Some(screen) = screen {
        place(screen, pid, &process, &core.play.data);
    }
    let until = Instant::now() + SETTLE;
    let mut early = ended(&process);
    while early.is_none() && Instant::now() < until {
        std::thread::sleep(TICK);
        early = ended(&process);
    }
    if let Some(code) = early.filter(|code| *code != 0) {
        let lines = log_tail_payload(&output, 6)["lines"].take();
        let tail = lines.as_array().into_iter().flatten();
        let tail: Vec<_> = tail.map(|line| or_empty(Some(line))).collect();
        let tail = tail.join("\n").trim().to_string();
        let hint = match launching::missing_bios(mapping) {
            hint if hint.is_empty() => launching::failure_hint(&emulator, &tail).to_string(),
            hint => hint,
        };
        let message = format!("{title} stopped right after starting (exit {code}). {tail} {hint}");
        let mut error = refused(message.trim_end().into());
        error.extra.insert("launch_log".into(), lines);
        error.extra.insert("provider".into(), json!("emulibrary"));
        return Err(error);
    }

    let slug = or_empty(game.rom.get("platform_fs_slug"));
    let slug = if slug.is_empty() { &platform } else { &slug };
    core.state.mark_played(&game.rom, slug);
    let since = started.duration_since(UNIX_EPOCH).unwrap_or_default();
    let session = json!({
        "active": true, "rom_id": rom_id, "name": or_empty(game.rom.get("name")),
        "platform": slug, "emulator": emulator, "pid": pid,
        "started_at": since.as_secs_f64(), "game_mode": asked.game_mode,
    });
    core.play.begin(session, &process);
    let status = &synced.summary["status"];
    let told = format!(
        "play rom {rom_id} with {} pid={pid}, saves {status}",
        command[0]
    );
    note(core, told);
    let mut answer = json!({
        "launched": true, "pid": pid, "command": command, "path": installed["path"],
        "play_path": file, "launcher": emulator,
        "core": if plan["core"].is_null() { &mapping["core"] } else { &plan["core"] },
        "provider": "emulibrary", "fullscreen": fullscreen, "launch": plan, "log": output,
        "saves": synced.summary, "input": pad,
    });
    if let Some(staged) = staged {
        answer["state"] = staged;
    }
    watch_start(core, &process);
    let (core, parts) = (core.clone(), game.parts());
    std::thread::spawn(move || {
        while ended(&process).is_none() {
            std::thread::sleep(TICK);
        }
        // A sandboxed emulator can outlive what started it, with its save
        // still to write. Not for long: what else it started may stay.
        let until = Instant::now() + PATIENCE;
        while launching::group_runs(pid) && Instant::now() < until {
            std::thread::sleep(TICK);
        }
        // Counted before the game is forgotten, so no moment looks idle.
        let closing = Closing::new(&core.play.closing);
        core.play.finish(&process);
        let game = Game::of_parts(&core, parts);
        after(&core, &game, &synced, &files, since);
        drop(closing);
        awards(&core, &game);
    });
    Ok(answer)
}

/// Keep the game's windows on the chosen display until it ends.  On a thread of
/// its own, so a desktop that is slow to answer does not hold up the game.
#[cfg(target_os = "linux")]
fn place(output: String, pid: u32, process: &Process, data: &Path) {
    let (process, data) = (process.clone(), data.to_path_buf());
    std::thread::spawn(move || {
        let placement = crate::domain::placement::Placement::start(&output, pid, &data);
        while placement.is_some() && ended(&process).is_none() {
            std::thread::sleep(TICK);
        }
    });
}

/// End the game at a press of Start, when the cabinet is set to.
fn watch_start(core: &Arc<CoreState>, process: &Process) {
    let encoder = |core: &CoreState| {
        let profile = controllers_payload(&core.status, false)["profile"].take();
        profile == "keyboard" || profile == "arcade"
    };
    if core.status.config().get()["controller"]["start_exits_game"] == false {
        return;
    }
    let (process, asks, ends) = (process.clone(), core.clone(), core.clone());
    let same = process.clone();
    start_button::watch(
        move || ended(&process).is_none(),
        move || encoder(&asks),
        move || {
            let running = lock(&ends.play.running).clone();
            // Another game may have been started since.
            if running.is_some_and(|(_, held)| Arc::ptr_eq(&held, &same)) {
                ends.play.stop("Start");
            }
        },
    );
}

/// The emulator has closed: keep the time and send the save.
fn after(core: &CoreState, game: &Game, synced: &Synced, files: &Files, since: Duration) {
    let now = SystemTime::now().duration_since(UNIX_EPOCH);
    let now = now.unwrap_or_default();
    let played = now.saturating_sub(since).as_secs_f64();
    let start = since.as_secs() as i64;
    core.state
        .record_playtime_in(files, &game.rom, start, played, Some(now.as_secs() as i64));
    note(core, format!("rom {} closed after {played:.0}s", game.id));
    std::thread::sleep(WRITING);
    match game.after_play(synced) {
        Ok(0) => {}
        Ok(sent) => note(
            core,
            format!("save sync: sent {sent} save(s) of rom {}", game.id),
        ),
        Err(error) => note(
            core,
            format!(
                "save sync: rom {} is not sent yet: {}",
                game.id, error.error
            ),
        ),
    }
}

/// Not part of closing: RomM can take minutes to answer.
fn awards(core: &CoreState, game: &Game) {
    if let Err(error) = fetch_awards(game) {
        log(format!("achievements: rom {}: {error}", game.id));
    }
    forget_progress(core);
}

/// RomM does not know this session happened, so ask it to read
/// RetroAchievements again, and wait for the answer.
fn fetch_awards(game: &Game) -> Result<(), String> {
    let set = int_of(game.rom.get("ra_id"));
    if set == 0 {
        return Ok(());
    }
    let read = || game.client.me().map_err(|error| error.message);
    let me = read()?;
    let user = int_of(me.get("id"));
    if user == 0 || or_empty(me.get("ra_username")).is_empty() {
        return Ok(());
    }
    let earned = |me: &Value| earned_achievements(me.get("ra_progression"), set);
    let before = earned(&me);
    match game.client.refresh_achievements(user) {
        Err(error) if matches!(error.status, 404 | 405) => return Ok(()),
        result => result.map_err(|error| error.message)?,
    };
    for _ in 0..AWARDS_TRIES {
        std::thread::sleep(AWARDS_EVERY);
        if earned(&read()?) != before {
            break;
        }
    }
    Ok(())
}

/// `POST /api/play`.
pub fn play_from(core: &Arc<CoreState>, body: &Value) -> Result<Value, CommandError> {
    let rom_id = int_of(body.get("rom_id"));
    if rom_id <= 0 {
        return Err(CommandError::new(400, "A rom_id is required."));
    }
    let on = |key: &str| body.get(key).is_some_and(truthy);
    let asked = Asked {
        dry_run: on("dry_run"),
        allow_outdated: on("allow_outdated"),
        game_mode: on("game_mode"),
        claim_saves: on("claim_saves"),
        state: None,
    };
    play(core, rom_id, &asked)
}

/// `POST /api/roms/{id}/states/{state}/play`.
pub fn play_state_from(core: &Arc<CoreState>, rom: i64, state: i64) -> Result<Value, CommandError> {
    let asked = Asked {
        state: Some(state),
        ..Default::default()
    };
    play(core, rom, &asked)
}

type Core<'a> = tauri::State<'a, Arc<CoreState>>;
type Answer = Result<Value, CommandError>;

#[tauri::command]
pub async fn core_play(core: Core<'_>, body: Value) -> Answer {
    away(core, move |core| play_from(core, &body)).await
}

#[tauri::command]
pub async fn core_play_stop(core: Core<'_>) -> Answer {
    away(core, |core| Ok(core.play.stop("requested"))).await
}

#[tauri::command]
pub fn core_game_session(core: Core<'_>) -> Value {
    core.play.session()
}

#[tauri::command]
pub async fn core_state_play(core: Core<'_>, rom: i64, state: i64) -> Answer {
    away(core, move |core| play_state_from(core, rom, state)).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_state_goes_to_the_core_that_wrote_it() {
        let core = |mapped: &str, reported: &str| {
            state_core(
                &json!({"core": mapped}),
                &json!({"core": "", "emulator": reported}),
            )
        };
        assert_eq!(core("snes9x", "Snes9x_libretro").unwrap(), "snes9x");
        assert_eq!(core("snes9x", "retroarch").unwrap(), "snes9x");
        assert_eq!(core("snes9x", "bsnes").unwrap(), "bsnes");
        assert_eq!(core("", "").unwrap_err().status, 409);
        let plan = json!({"core": "/cores/snes9x_libretro.so"});
        assert!(is_core(&plan, "snes9x") && !is_core(&plan, "snes9"));
        assert!(!is_core(&json!({"core": null}), "snes9x"));
    }

    #[test]
    fn only_one_launch_runs_at_a_time() {
        let flag = AtomicBool::new(false);
        let first = Starting::new(&flag).unwrap();
        assert!(Starting::new(&flag).is_err());
        drop(first);
        assert!(Starting::new(&flag).is_ok());
    }

    #[cfg(unix)]
    #[test]
    fn a_stopped_game_ends_its_session_and_only_its_own() {
        let dir = super::super::core::tests::temp_dir("play-stop");
        let play = PlayState::new(&dir);
        assert_eq!(play.session(), json!({"active": false}));
        assert_eq!(
            play.stop("test"),
            json!({"active": false, "stopped": false})
        );
        let start = || -> Process {
            let command = ["sleep", "60"].map(String::from);
            let log = dir.join("launcher.log");
            let child = launching::spawn(&command, &Default::default(), "", &log).unwrap();
            Arc::new(Mutex::new(child))
        };
        let (old, new) = (start(), start());
        let told = Arc::new(Mutex::new(Vec::new()));
        let tells = told.clone();
        play.on_screen(move |playing| lock(&tells).push(playing));
        play.begin(json!({"active": true, "rom_id": 1}), &old);
        play.begin(json!({"active": true, "rom_id": 2}), &new);
        play.finish(&old);
        assert_eq!(play.session()["rom_id"], 2);
        assert_eq!(*lock(&told), [true, true]);
        assert_eq!(play.stop("test")["stopped"], true);
        assert!(ended(&new).is_some() && ended(&old).is_none());
        play.finish(&new);
        assert_eq!(play.session(), json!({"active": false}));
        assert_eq!(*lock(&told), [true, true, false]);
        launching::end(&mut lock(&old), true);
        lock(&old).wait().unwrap();
        std::fs::remove_dir_all(dir).unwrap();
    }

    /// As `flatpak run` does: what was started ends at the signal, and the
    /// emulator it started does not.
    #[cfg(unix)]
    #[test]
    fn stopping_ends_an_emulator_that_outlives_its_wrapper() {
        let dir = super::super::core::tests::temp_dir("play-group");
        let play = PlayState::new(&dir);
        let script = "sh -c 'trap \"\" TERM; echo up; while :; do sleep 0.1; done' & \
                      trap 'exit 0' TERM; while :; do sleep 0.1; done";
        let command = ["sh", "-c", script].map(String::from);
        let log = dir.join("launcher.log");
        let child = launching::spawn(&command, &Default::default(), "", &log).unwrap();
        let leader = child.id();
        let process: Process = Arc::new(Mutex::new(child));
        let up = || std::fs::read_to_string(&log).is_ok_and(|text| text.contains("up"));
        while !up() {
            std::thread::sleep(TICK);
        }
        play.begin(json!({"active": true, "rom_id": 1}), &process);
        assert_eq!(play.stop("test")["stopped"], true);
        assert!(ended(&process).is_some());
        let until = Instant::now() + PATIENCE;
        while launching::group_runs(leader) && Instant::now() < until {
            std::thread::sleep(TICK);
        }
        assert!(!launching::group_runs(leader));
        std::fs::remove_dir_all(dir).unwrap();
    }
}
