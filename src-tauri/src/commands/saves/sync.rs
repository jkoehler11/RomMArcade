//! Keeping a game's saves in step around a launch.
//!
//! RomM decides by time when it has no history for a device, which is how a
//! save gets lost: a fresh install's starter save is "newer" than years of
//! progress.  What both sides last agreed on breaks the tie, and a save here
//! that would replace a different one there is a conflict, never an upload.

use super::*;
use crate::domain::saves::parse_iso;

#[derive(Debug, PartialEq)]
enum Do {
    /// The same bytes on both sides.
    Agree,
    Download,
    Upload {
        overwrite: bool,
    },
    Conflict,
    Skip,
}

#[derive(Debug)]
struct Step {
    todo: Do,
    slot: String,
    local: Option<LocalSave>,
    /// What RomM said about this slot.
    op: Value,
    reason: String,
}

impl Step {
    fn public(&self, file: &str, bytes: usize) -> Value {
        let action = match self.todo {
            Do::Agree => "noop",
            Do::Download => "download",
            Do::Upload { .. } => "upload",
            Do::Conflict => "conflict",
            Do::Skip => "skip",
        };
        let local = self.local.as_ref().map_or("", |save| &save.name);
        let mut out = json!({
            "action": action,
            "slot": self.slot,
            "file": if file.is_empty() { local } else { file },
            "reason": self.reason,
        });
        if bytes > 0 {
            out["bytes"] = json!(bytes);
        }
        out
    }
}

/// What this launch does about each slot.  `agreed` is what both sides last
/// held, `policy` what to do when both have changed.
fn plan(
    saves: &[LocalSave],
    operations: &[Value],
    agreed: &dyn Fn(&str) -> Value,
    policy: &str,
    active: &str,
) -> Vec<Step> {
    let mut steps = Vec::new();
    let mut answered = HashSet::new();
    let text = |row: &Value, key: &str| or_empty(row.get(key));
    for op in operations {
        let slot = text(op, "slot");
        if slot.is_empty() {
            continue;
        }
        answered.insert(slot.clone());
        let local = saves.iter().find(|save| save.slot == slot);
        let theirs = text(op, "server_content_hash");
        let record = agreed(&slot);
        let same = local.is_some_and(|save| !theirs.is_empty() && save.hash == theirs);
        let changed = local
            .is_some_and(|save| save.hash.is_empty() || text(&record, "local_hash") != save.hash);
        let differs = !theirs.is_empty() && !same;
        let mut action = text(op, "action");
        if action.is_empty() || action == "no_op" {
            action = match local {
                None => continue,
                Some(_) if !differs => "agree",
                Some(_) if changed => "upload",
                Some(_) => "download",
            }
            .into();
        }
        let said = text(op, "reason");
        let (todo, reason) = match action.as_str() {
            "delete" => (Do::Skip, "Removed on the server; left alone here.".into()),
            _ if same => (Do::Agree, String::new()),
            "agree" => (Do::Agree, String::new()),
            "download" if changed => (
                Do::Conflict,
                "This machine's save and the server's both changed.".into(),
            ),
            "download" if local.is_none() && !is_ours(&slot, active) => {
                (Do::Skip, "Another device's slot.".into())
            }
            "download" => (Do::Download, said),
            "upload" if local.is_none() => (
                Do::Skip,
                "The server expects a save this machine no longer has.".into(),
            ),
            "upload" if record.is_null() && differs => (
                Do::Conflict,
                "A save here was never synced and the server holds a different one.".into(),
            ),
            "upload" => (Do::Upload { overwrite: false }, said),
            "conflict" => {
                let keep = match (policy, local) {
                    ("newest", Some(save)) => {
                        let here = parse_iso(&save.modified);
                        let there = parse_iso(&text(op, "server_updated_at"));
                        // Without both times neither is known to be newer.
                        match here.zip(there) {
                            Some((here, there)) if here >= there => "local",
                            Some(_) => "server",
                            None => "block",
                        }
                    }
                    ("local", None) => "block",
                    (policy, _) => policy,
                };
                match keep {
                    "local" => (
                        Do::Upload { overwrite: true },
                        "Conflict: keeping this machine's copy.".into(),
                    ),
                    "server" => (Do::Download, "Conflict: keeping the server copy.".into()),
                    _ if said.is_empty() => (Do::Conflict, "Changed on both sides.".into()),
                    _ => (Do::Conflict, said),
                }
            }
            other => (Do::Skip, format!("Unknown operation {other}.")),
        };
        steps.push(Step {
            todo,
            slot,
            local: local.cloned(),
            op: op.clone(),
            reason,
        });
    }
    // A save the server did not answer for still has to go up, or the server
    // silently falls behind this machine.
    for save in saves.iter().filter(|save| !answered.contains(&save.slot)) {
        let held = text(&agreed(&save.slot), "server_hash");
        let (todo, reason) = if !save.hash.is_empty() && held == save.hash {
            (Do::Skip, "Already in step with the server.")
        } else {
            let upload = Do::Upload { overwrite: false };
            (upload, "The server has no copy of this save.")
        };
        steps.push(Step {
            todo,
            slot: save.slot.clone(),
            local: Some(save.clone()),
            op: Value::Null,
            reason: reason.into(),
        });
    }
    steps
}

/// The slot this game syncs, or one of the files beside its save.
fn is_ours(slot: &str, active: &str) -> bool {
    let rest = slot.strip_prefix(active);
    rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('-'))
}

/// A platform's saves by id, with enough to see which the emulator touches.
type Seen = HashMap<String, (String, u64)>;

fn seen(inventory: &Inventory) -> Seen {
    let rows = inventory.artifacts.iter();
    rows.map(|row| {
        let size = row["size_bytes"].as_u64().unwrap_or(0);
        (or_empty(row.get("id")), (or_empty(row.get("mtime")), size))
    })
    .collect()
}

/// What a launch leaves for the sync after it.
pub(in crate::commands) struct Synced {
    pub summary: Value,
    /// The platform's saves before the emulator ran, when they were read.
    before: Option<Seen>,
    /// Both sides were in step, so what the emulator writes next is the newest.
    in_step: bool,
}

fn settings(config: &ConfigStore) -> (bool, bool, String) {
    let section = &config.get()["save_sync"];
    let on = |key: &str| section.get(key).is_none_or(truthy);
    let policy = or_empty(section.get("conflicts")).to_lowercase();
    (on("enabled"), on("play_gate"), policy)
}

/// Why a game was not started.
fn held_back(summary: &Value, message: String) -> CommandError {
    let mut error = CommandError::new(409, message);
    let conflict = summary["status"] == "conflict";
    for (key, value) in [
        ("rom_id", summary["rom_id"].clone()),
        ("save_sync", summary.clone()),
        ("save_conflict", json!(conflict)),
    ] {
        error.extra.insert(key.into(), value);
    }
    error
}

fn unsupported(summary: &mut Value, reason: &str) -> Result<(), CommandError> {
    summary["status"] = json!("unsupported");
    summary["reason"] = json!(reason);
    Ok(())
}

fn moved_on(error: &CommandError) -> bool {
    error.romm_status == Some(409)
}

/// What a launch asks RomM about a game's saves while it is still finding out
/// about the game (#439).  Only read: nothing is decided from it until the
/// launch has its turn, and `Game::early` drops it if anything changed since.
pub(in crate::commands) struct Ahead {
    turns: u64,
    server: String,
    id: i64,
    rows: Vec<Value>,
    /// The channel of the newest save, when RomM has it filed already.
    filed: String,
}

/// `None` when there is nothing to gain or RomM did not answer: the launch
/// then asks for itself, and says what is wrong.
pub(in crate::commands) fn read_ahead(core: &CoreState, rom_id: i64) -> Option<Ahead> {
    let config = core.status.config();
    if !settings(config).0 {
        return None;
    }
    let turns = core.saves.quiet()?;
    let server = server_key(config);
    let client = active_client(config).ok()?;
    let rows = client.saves(rom_id).ok()?;
    let slot = core.saves.record.slot(&server, rom_id);
    let channel = head_of(&rows, &slot).map(|row| or_empty(row.get("channel_id")));
    let channel = channel.filter(|id| !id.is_empty());
    let filed = channel.filter(|id| {
        let found = client.channels("channel_id", id).unwrap_or_default();
        let mut found = found.iter();
        found.any(|row| or_empty(row.get("id")) == *id && truthy(&row["current"]))
    });
    Some(Ahead {
        turns,
        server,
        id: rom_id,
        rows,
        filed: filed.unwrap_or_default(),
    })
}

impl Game<'_> {
    /// What was read ahead, if it still holds.  Asked with the turn taken, so
    /// that turn is the only one that may have begun since.
    fn early(&self, ahead: Option<Ahead>) -> Option<Ahead> {
        let now = self.core.saves.turns.load(Ordering::SeqCst);
        ahead.filter(|read| {
            read.turns + 1 == now && read.server == self.server && read.id == self.id
        })
    }

    fn title(&self, otherwise: &str) -> String {
        let name = or_empty(self.rom.get("name"));
        if name.is_empty() {
            otherwise.to_string()
        } else {
            name
        }
    }

    /// Bring the game's saves in step before its emulator starts.  An error
    /// means the game must not start: it would play an old save.
    pub(in crate::commands) fn before_play(
        &self,
        ahead: impl FnOnce() -> Option<Ahead>,
    ) -> Result<Synced, CommandError> {
        let (enabled, gate, policy) = settings(self.config());
        let mut out = Synced {
            summary: json!({
                "enabled": enabled, "status": "skipped", "rom_id": self.id,
                "downloaded": 0, "uploaded": 0, "conflicts": 0, "failed": 0, "skipped": 0,
                "items": [],
            }),
            before: None,
            in_step: false,
        };
        if !enabled {
            return Ok(out);
        }
        let ahead = ahead();
        let _turn = self.core.saves.one_at_a_time();
        match self.sync(&mut out, gate, &policy, self.early(ahead)) {
            Ok(()) => {}
            // Already says why, with the summary in it.
            Err(error) if error.extra.contains_key("save_conflict") => return Err(error),
            Err(error) => {
                out.summary["status"] = json!("error");
                out.summary["reason"] = json!(error.error);
                log(format!("rom {} failed: {}", self.id, error.error));
                if gate {
                    let message = format!(
                        "Saves did not sync ({}). The emulator was not started.",
                        error.error.trim_end_matches('.')
                    );
                    return Err(held_back(&out.summary, message));
                }
            }
        }
        Ok(out)
    }

    fn sync(
        &self,
        out: &mut Synced,
        gate: bool,
        policy: &str,
        early: Option<Ahead>,
    ) -> Result<(), CommandError> {
        let summary = &mut out.summary;
        let slot = self.slot();
        let Some(device) = self.device()? else {
            return unsupported(summary, NO_SYNC);
        };
        // What RomM calls this game's saves says which local file is this
        // game's: a memory card is not named after the ROM.
        let (rows, filed) = match early {
            Some(read) => (read.rows, read.filed),
            None => match self.client.saves(self.id) {
                Ok(rows) => (rows, String::new()),
                Err(error) if no_such_route(&error) => return unsupported(summary, NO_SYNC),
                Err(error) => return Err(romm_said(error)),
            },
        };
        let inventory = self.inventory();
        out.before = Some(seen(&inventory));
        let names = names_of(&rows, &rom_stem(&self.rom));
        let find = || context(&self.rom, &inventory, &slot, &self.claims(names.clone()));
        let mut here = find();
        if !here.reason.is_empty() {
            return unsupported(summary, &here.reason);
        }
        if here.root.is_empty() {
            summary["reason"] = json!("No save folder is known for this platform.");
            return Ok(());
        }
        if !self.claim_named(&here.bindable)?.is_empty() {
            here = find();
        }
        if let Some(row) = head_of(&rows, &slot) {
            self.file_as_snapshot(row, &device, &filed);
        }
        summary["slot"] = json!(slot);
        summary["root"] = json!(here.root);
        summary["device"] = json!(if device.is_empty() { "token" } else { &device });
        let states = here.saves.iter().map(|save| {
            json!({
                "rom_id": self.id,
                "file_name": save.name,
                "slot": save.slot,
                "content_hash": save.hash,
                "updated_at": save.modified,
                "file_size_bytes": save.size,
            })
        });
        let mut asked = json!({"saves": states.collect::<Vec<_>>(), "rom_ids": [self.id]});
        if !device.is_empty() {
            asked["device_id"] = json!(device);
        }
        let answer = match self.client.sync_negotiate(&asked) {
            Ok(answer) => answer,
            Err(error) if no_such_route(&error) => return unsupported(summary, NO_SYNC),
            Err(error) => return Err(romm_said(error)),
        };
        let operations = answer["operations"].as_array().into_iter().flatten();
        let operations: Vec<Value> = operations
            .filter(|op| int_of(op.get("rom_id")) == self.id)
            .cloned()
            .collect();
        let agreed = |slot: &str| self.record().agreed(&self.server, self.id, slot);
        let steps = plan(&here.saves, &operations, &agreed, policy, &slot);

        let conflicts = steps.iter().filter(|step| step.todo == Do::Conflict);
        if let Some(first) = conflicts.clone().next() {
            summary["conflicts"] = json!(conflicts.count());
            summary["status"] = json!("conflict");
            summary["reason"] = json!(first.reason);
            summary["items"] = steps.iter().map(|step| step.public("", 0)).collect();
            log(format!("conflict for rom {} ({})", self.id, first.slot));
            if gate {
                let message = format!(
                    "Your save for {} changed here and on the server. \
                     Open RomM to choose which copy to keep, then play again.",
                    self.title("this game")
                );
                return Err(held_back(summary, message));
            }
            summary["items"] = json!([]);
        }
        let count = |summary: &mut Value, key: &str| {
            summary[key] = json!(int_of(summary.get(key)) + 1);
        };
        let item = |summary: &mut Value, item: Value| {
            if let Some(items) = summary["items"].as_array_mut() {
                items.push(item);
            }
        };
        // What the server has comes first: an upload must not start from a
        // game whose other files are still the old ones.
        for step in steps.iter().filter(|step| step.todo == Do::Download) {
            match self.take(&here, &rows, step, &device) {
                Ok((file, bytes)) => {
                    count(summary, "downloaded");
                    item(summary, step.public(&file, bytes));
                }
                Err(error) => {
                    count(summary, "failed");
                    summary["status"] = json!("error");
                    let why = error.error.trim_end_matches('.');
                    summary["reason"] = json!(format!("Could not restore the server save: {why}"));
                    log(format!("download failed for rom {}: {why}", self.id));
                    if gate {
                        let message = format!(
                            "{}'s save could not be restored from RomM ({why}). \
                             The emulator was not started.",
                            self.title("This game")
                        );
                        return Err(held_back(summary, message));
                    }
                }
            }
        }
        for step in &steps {
            let mut save = match (&step.todo, &step.local) {
                (Do::Upload { .. }, Some(save)) => save.clone(),
                (Do::Agree, Some(save)) => {
                    self.agree(save, &save.hash, &step.op["save_id"])?;
                    count(summary, "skipped");
                    continue;
                }
                (Do::Skip, _) => {
                    count(summary, "skipped");
                    continue;
                }
                _ => continue,
            };
            let over = if step.todo == (Do::Upload { overwrite: true }) {
                Over::Always
            } else {
                Over::Never
            };
            match self.push(&mut save, &device, over) {
                Ok((_, bytes)) => {
                    count(summary, "uploaded");
                    item(summary, step.public(&save.name, bytes));
                }
                Err(error) if moved_on(&error) => {
                    count(summary, "conflicts");
                    summary["status"] = json!("conflict");
                    summary["reason"] = json!("The server copy changed while syncing.");
                    log(format!("upload conflict for rom {}", self.id));
                    if gate {
                        let message = format!(
                            "{}'s save changed on the server while syncing. \
                             Open RomM to choose which copy to keep, then play again.",
                            self.title("This game")
                        );
                        return Err(held_back(summary, message));
                    }
                }
                // The save is still here, and goes up after the game.
                Err(error) => {
                    count(summary, "failed");
                    let why = &error.error;
                    summary["reason"] =
                        json!(format!("The local save could not be uploaded: {why}"));
                    log(format!("upload failed for rom {}: {why}", self.id));
                }
            }
        }
        if summary["status"] == "skipped" {
            summary["status"] = json!("synced");
            out.in_step = true;
        }
        Ok(())
    }

    /// Write the server's save here, over the one it replaces.
    fn take(
        &self,
        here: &Context,
        rows: &[Value],
        step: &Step,
        device: &str,
    ) -> Result<(String, usize), CommandError> {
        let id = int_of(step.op.get("save_id"));
        if id <= 0 {
            let message = "The server offered no save to download.";
            return Err(stopped(message, "error"));
        }
        let row = rows.iter().find(|row| int_of(row.get("id")) == id);
        let mut row = row.cloned().unwrap_or_else(|| step.op.clone());
        row["id"] = json!(id);
        for (key, from) in [
            ("file_name", "file_name"),
            ("updated_at", "server_updated_at"),
            ("content_hash", "server_content_hash"),
        ] {
            if or_empty(row.get(key)).is_empty() {
                row[key] = step.op[from].clone();
            }
        }
        let got = self.bring(here, &row, &step.slot, step.local.as_ref(), device)?;
        let theirs = or_empty(step.op.get("server_content_hash"));
        let theirs = if theirs.is_empty() {
            &got.save.hash
        } else {
            &theirs
        };
        self.agree(&got.save, theirs, &json!(id))?;
        self.confirm(&row, device);
        Ok((got.save.name, got.bytes))
    }

    /// Send what the emulator wrote, once it has closed.
    pub(in crate::commands) fn after_play(&self, synced: &Synced) -> Result<usize, CommandError> {
        if !settings(self.config()).0 || synced.summary["status"] == "unsupported" {
            return Ok(0);
        }
        let _turn = self.core.saves.one_at_a_time();
        let Some(device) = self.device()? else {
            return Ok(0);
        };
        let rows = self.client.saves(self.id).map_err(romm_said)?;
        let inventory = self.inventory();
        // Without knowing what was there before, every unclaimed save would
        // look like this game's.
        if let Some(before) = &synced.before {
            self.learn(&inventory, before)?;
        }
        let claims = self.claims(names_of(&rows, &rom_stem(&self.rom)));
        let here = context(&self.rom, &inventory, &self.slot(), &claims);
        // Only a game that started in step has the newest save for certain.
        // Otherwise the next launch asks which copy to keep.
        let over = if synced.in_step {
            Over::IfMoved
        } else {
            Over::Never
        };
        let (mut sent, mut failed) = (0, None);
        for mut save in here.saves {
            let agreed = self.record().agreed(&self.server, self.id, &save.slot);
            if !save.hash.is_empty() && agreed["local_hash"] == save.hash.as_str() {
                continue;
            }
            match self.push(&mut save, &device, over) {
                Ok(_) => sent += 1,
                Err(error) => failed = Some(error),
            }
        }
        failed.map_or(Ok(sent), Err)
    }

    /// Bind the saves the emulator wrote for the game that just closed: a card
    /// or folder named by a product code says nothing else about its game.
    /// Only ones that changed meanwhile and that no other game has.
    fn learn(&self, inventory: &Inventory, before: &Seen) -> Result<(), CommandError> {
        let config = self.config();
        let mut mine = owned(config, "bindings", self.id);
        let elsewhere = owned_elsewhere(config, self.id);
        let now = seen(inventory);
        let written: Vec<String> = inventory
            .artifacts
            .iter()
            .filter(|row| row["kind"] == "save" || row["kind"] == "memory_card")
            // RetroArch's one folder holds every system's saves, so a change
            // there says nothing about this game; its names do.
            .filter(|row| row["platform_scope"] != "shared")
            .map(|row| or_empty(row.get("id")))
            .filter(|id| !mine.contains(id) && !elsewhere.contains(id))
            .filter(|id| before.get(id) != now.get(id))
            .collect();
        if written.is_empty() {
            return Ok(());
        }
        let count = written.len();
        mine.extend(written);
        config
            .set_save_bindings(self.id, &sorted(mine))
            .map_err(CommandError::from_config)?;
        log(format!(
            "rom {} now owns {count} save(s) its emulator wrote",
            self.id
        ));
        Ok(())
    }

    /// The same game for a thread that outlives this launch.
    pub(in crate::commands) fn parts(&self) -> (RomMClient, String, Value, Value) {
        (
            self.client.clone(),
            self.server.clone(),
            self.rom.clone(),
            self.mapping.clone(),
        )
    }
}

impl<'a> Game<'a> {
    pub(in crate::commands) fn of_parts(
        core: &'a CoreState,
        (client, server, rom, mapping): (RomMClient, String, Value, Value),
    ) -> Self {
        Game {
            core,
            client,
            server,
            id: int_of(rom.get("id")),
            rom,
            mapping,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn save(hash: &str) -> LocalSave {
        LocalSave {
            name: "Game.srm".into(),
            slot: "autosave".into(),
            hash: hash.into(),
            modified: "2026-12-10T10:00:00+00:00".into(),
            ..Default::default()
        }
    }

    /// What one slot gets: the save here, the bytes last agreed, RomM's action
    /// and the bytes it holds.
    fn one(here: &str, agreed: &str, action: &str, there: &str, policy: &str) -> Do {
        let saves: Vec<_> = (!here.is_empty()).then(|| save(here)).into_iter().collect();
        let op = json!({
            "slot": "autosave", "action": action, "server_content_hash": there, "save_id": 1,
            "server_updated_at": "2026-12-11T10:00:00Z",
        });
        let record = |_: &str| match agreed {
            "" => Value::Null,
            hash => json!({"local_hash": hash, "server_hash": hash}),
        };
        let mut steps = plan(&saves, &[op], &record, policy, "autosave");
        assert!(steps.len() <= 1);
        steps.pop().map_or(Do::Skip, |step| step.todo)
    }

    const UP: Do = Do::Upload { overwrite: false };

    #[test]
    fn a_save_never_synced_does_not_replace_a_different_one() {
        assert_eq!(one("new", "", "upload", "old", "block"), Do::Conflict);
        assert_eq!(one("new", "", "no_op", "old", "block"), Do::Conflict);
        assert_eq!(one("new", "", "download", "old", "block"), Do::Conflict);
        assert_eq!(one("new", "", "upload", "", "block"), UP);
    }

    #[test]
    fn the_side_that_changed_wins_and_equal_bytes_are_left_alone() {
        assert_eq!(one("new", "old", "upload", "old", "block"), UP);
        assert_eq!(one("new", "old", "no_op", "old", "block"), UP);
        assert_eq!(one("old", "old", "download", "new", "block"), Do::Download);
        assert_eq!(one("old", "old", "no_op", "new", "block"), Do::Download);
        assert_eq!(one("new", "old", "download", "new2", "block"), Do::Conflict);
        assert_eq!(one("", "", "download", "new", "block"), Do::Download);
        for action in ["upload", "download", "conflict", "no_op"] {
            assert_eq!(one("a", "", action, "a", "block"), Do::Agree);
        }
    }

    #[test]
    fn nothing_is_deleted_here_and_a_missing_save_sends_nothing() {
        assert_eq!(one("a", "a", "delete", "", "block"), Do::Skip);
        assert_eq!(one("", "a", "upload", "b", "block"), Do::Skip);
        assert_eq!(one("a", "a", "explode", "b", "block"), Do::Skip);
    }

    #[test]
    fn a_conflict_follows_the_setting() {
        let over = Do::Upload { overwrite: true };
        assert_eq!(one("a", "b", "conflict", "c", "block"), Do::Conflict);
        assert_eq!(one("a", "b", "conflict", "c", ""), Do::Conflict);
        assert_eq!(one("a", "b", "conflict", "c", "local"), over);
        assert_eq!(one("", "b", "conflict", "c", "local"), Do::Conflict);
        assert_eq!(one("a", "b", "conflict", "c", "server"), Do::Download);
        assert_eq!(one("a", "b", "conflict", "c", "newest"), Do::Download);
        assert_eq!(one("", "b", "conflict", "c", "newest"), Do::Conflict);
    }

    #[test]
    fn only_this_games_slots_come_down_and_unanswered_saves_go_up() {
        let op = |slot: &str| json!({"slot": slot, "action": "download", "server_content_hash": "x", "save_id": 1});
        let none = |_: &str| Value::Null;
        let operations = ["autosave-rtc", "deck", "autosave2"].map(op);
        let steps = plan(&[], &operations, &none, "block", "autosave");
        let todo: Vec<_> = steps.into_iter().map(|step| step.todo).collect();
        assert_eq!(todo, [Do::Download, Do::Skip, Do::Skip]);
        let held = |_: &str| json!({"server_hash": "a"});
        let alone = |hash: &str, agreed: &dyn Fn(&str) -> Value| {
            plan(&[save(hash)], &[], agreed, "block", "autosave")
                .remove(0)
                .todo
        };
        assert_eq!(alone("a", &held), Do::Skip);
        assert_eq!(alone("b", &held), UP);
        assert_eq!(alone("a", &none), UP);
    }

    fn game(core: &CoreState) -> Game<'_> {
        let config = core.status.config();
        Game {
            core,
            client: active_client(config).unwrap(),
            server: server_key(config),
            id: 7,
            rom: json!({"id": 7}),
            mapping: Value::Null,
        }
    }

    #[test]
    fn what_was_read_ahead_is_dropped_once_a_save_changes() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        let saves = json!([{"id": 3, "slot": "autosave", "channel_id": "c1"}]);
        let filed = json!([{"id": "c1", "current": {"id": "s1"}}]);
        let unfiled = json!([{"id": "c1", "current": null}]);
        let (url, log) = stub_log(vec![
            (200, saves.clone()),
            (200, filed.clone()),
            (200, saves.clone()),
            (200, unfiled),
            (200, saves.clone()),
            (200, filed),
        ]);
        let core = core_for(&temp_dir("read-ahead"), &url);
        let game = game(&core);

        let read = read_ahead(&core, 7);
        let asked = log.lock().unwrap().clone();
        assert_eq!(asked.len(), 2, "{asked:?}");
        assert!(asked.iter().all(|line| line.starts_with("GET ")));
        let turn = core.saves.one_at_a_time();
        let held = game.early(read).expect("nothing changed since");
        assert_eq!((held.rows.len(), held.filed.as_str()), (1, "c1"));
        // While a save is being changed there is nothing worth reading.
        assert!(read_ahead(&core, 7).is_none());
        drop(turn);

        // A channel with no snapshot yet is still looked at again.
        let read = read_ahead(&core, 7);
        assert_eq!(read.as_ref().unwrap().filed, "");
        // The last game's save went up between the read and this launch.
        drop(core.saves.one_at_a_time());
        let _turn = core.saves.one_at_a_time();
        assert!(game.early(read).is_none());
        drop(_turn);

        let read = read_ahead(&core, 7).map(|read| Ahead { id: 8, ..read });
        let _turn = core.saves.one_at_a_time();
        assert!(game.early(read).is_none(), "another game's saves");
    }

    #[test]
    fn a_server_that_does_not_answer_is_asked_again_by_the_launch() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        let (url, _log) = stub_log(vec![(500, json!({"detail": "busy"}))]);
        let core = core_for(&temp_dir("read-ahead-down"), &url);
        assert!(read_ahead(&core, 7).is_none());
        let off = json!({"save_sync": {"enabled": false}});
        core.status.config().update(&off).unwrap();
        assert!(read_ahead(&core, 7).is_none());
    }
}
