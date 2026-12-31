//! Keeping a game's saves in step around a launch.
//!
//! RomM decides by time when it has no history for a device, which is how a
//! save gets lost: a fresh install's starter save is "newer" than years of
//! progress.  What both sides last agreed on breaks the tie, and a save here
//! that would replace a different one there is a conflict, never an upload.

use super::*;
use crate::domain::saves::{parse_iso, Owner};

#[derive(Debug, PartialEq)]
enum Do {
    /// The same bytes on both sides.
    Agree,
    Download,
    Upload {
        overwrite: bool,
    },
    Conflict,
    /// Another account's progress, which this one must not take by itself.
    Theirs,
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
            Do::Theirs => "other_account",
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
/// held, `policy` what to do when both have changed.  `theirs` says a save here
/// is another account's, and the bytes that account's RomM already holds.
fn plan(
    saves: &[LocalSave],
    operations: &[Value],
    agreed: &dyn Fn(&str) -> Value,
    theirs: &dyn Fn(&LocalSave) -> Option<String>,
    policy: &str,
    active: &str,
) -> Vec<Step> {
    // A save its owner has on RomM can make way for this account's own.
    let another = "This save is another account's.";
    let spare =
        |save: &LocalSave| theirs(save).map(|synced| !save.hash.is_empty() && synced == save.hash);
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
        let there = text(op, "server_content_hash");
        let record = agreed(&slot);
        let same = local.is_some_and(|save| !there.is_empty() && save.hash == there);
        let changed = local
            .is_some_and(|save| save.hash.is_empty() || text(&record, "local_hash") != save.hash);
        let differs = !there.is_empty() && !same;
        if let Some(spare) = local.and_then(spare).filter(|_| !same) {
            let ours = differs && int_of(op.get("save_id")) > 0 && text(op, "action") != "delete";
            steps.push(Step {
                todo: if spare && ours {
                    Do::Download
                } else {
                    Do::Theirs
                },
                slot,
                local: local.cloned(),
                op: op.clone(),
                reason: another.into(),
            });
            continue;
        }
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
        let (todo, reason) = if spare(save).is_some() {
            (Do::Theirs, another)
        } else if !save.hash.is_empty() && held == save.hash {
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

/// A game without the app's state, for a thread that outlives its launch.
pub(in crate::commands) type Parts = (RomMClient, String, Vec<String>, Who, Value, Value);

/// What a launch leaves for the sync after it.
pub(in crate::commands) struct Synced {
    pub summary: Value,
    /// The platform's saves before the emulator ran, when they were read.
    before: Option<Seen>,
    /// The saves that were another account's when the emulator started, when
    /// that was found out.
    others: Option<HashSet<PathBuf>>,
    /// Both sides were in step, so what the emulator writes next is the newest.
    in_step: bool,
}

fn settings(config: &ConfigStore) -> (bool, bool, String) {
    let section = &config.get()["save_sync"];
    let on = |key: &str| section.get(key).is_none_or(truthy);
    let policy = or_empty(section.get("conflicts")).to_lowercase();
    (on("enabled"), on("play_gate"), policy)
}

/// Whose save stopped a launch, for the page to ask about.
fn asks(summary: &Value, message: String, owner: &Account, me: &str) -> CommandError {
    let mut error = held_back(summary, message);
    let owner = json!({"name": owner.name, "me": me});
    error.extra.insert("save_owner".into(), owner);
    error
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
    /// What a sync did is in the app's log, where Settings shows it (#439).
    pub(super) fn log(&self, line: String) {
        self.core.downloads.log(&format!("save sync: {line}"));
        log(line);
    }

    /// Whose a save here is, when it is not this account's.
    fn theirs(&self, save: &LocalSave) -> Option<Owner> {
        let owner = self.record().owner(&self.server, self.id, save);
        let owner = owner.or_else(|| self.firsts(save))?;
        let mine = self.who.account().is_some_and(|me| owner.account.same(me));
        (!mine).then_some(owner)
    }

    /// A save outside an added account's own folder was there before it, so
    /// it is the first account's unless something says otherwise.
    fn firsts(&self, save: &LocalSave) -> Option<Owner> {
        let config = self.core.status.config();
        let own = own_folder(config, &self.core.play.data)?;
        if save.path.starts_with(own) {
            return None;
        }
        let server = or_empty(config.active_server()?.get("id"));
        self.record().first_owner(&server, self.id, save)
    }

    fn agreed(&self, slot: &str) -> Value {
        self.record()
            .agreed(&self.server, self.id, slot, self.who.account())
    }

    /// Say whose save it is before it is sent, so one that does not get there
    /// is not the next account's.
    fn own(&self, save: &LocalSave) -> Result<(), CommandError> {
        let Some(me) = self.who.account() else {
            return Ok(());
        };
        let owned = self.record().own(save, me);
        owned.map_err(|error| disk_said("write the sync record", error))
    }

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
    /// means the game must not start: it would play an old save.  `claim` takes
    /// another account's save for this one, as the player answered.
    pub(in crate::commands) fn before_play(
        &self,
        claim: bool,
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
            others: None,
            in_step: false,
        };
        if !enabled {
            return Ok(out);
        }
        let ahead = ahead();
        let _turn = self.core.saves.one_at_a_time();
        match self.sync(&mut out, (gate, &policy, claim), self.early(ahead), || {
            self.inventory()
        }) {
            Ok(()) => {}
            // Already says why, with the summary in it.
            Err(error) if error.extra.contains_key("save_conflict") => return Err(error),
            Err(error) => {
                out.summary["status"] = json!("error");
                out.summary["reason"] = json!(error.error);
                self.log(format!("rom {} failed: {}", self.id, error.error));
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
        (gate, policy, claim): (bool, &str, bool),
        early: Option<Ahead>,
        inventory: impl FnOnce() -> Inventory,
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
        let inventory = inventory();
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
        let agreed = |slot: &str| self.agreed(slot);
        let theirs = |save: &LocalSave| {
            let owner = self.theirs(save).filter(|_| !claim)?;
            Some(owner.synced)
        };
        let steps = plan(&here.saves, &operations, &agreed, &theirs, policy, &slot);

        let held = steps.iter().filter(|step| step.todo == Do::Theirs);
        let held = held
            .filter_map(|step| self.theirs(step.local.as_ref()?))
            .next();
        if let Some(owner) = held {
            if self.who == Who::Unsure {
                let message = "RomM did not say which account is signed in";
                return Err(stopped(message, "error"));
            }
            let owner = owner.account;
            let me = self.who.account().map_or("", |me| me.name.as_str());
            summary["status"] = json!("other_account");
            summary["reason"] = json!(format!("The save here is {}'s.", owner.name));
            summary["items"] = steps.iter().map(|step| step.public("", 0)).collect();
            self.log(format!(
                "rom {}: the save here is another account's",
                self.id
            ));
            if gate {
                let signed_in = if me.is_empty() {
                    "you're signed in with another login".to_string()
                } else {
                    format!("you're signed in as {me}")
                };
                let message = format!(
                    "The save for {} on this machine is {}'s, and {signed_in}. The game didn't \
                     start and nothing was uploaded. Sign in as {}, or press Play on the game's \
                     page to use the save yourself.",
                    self.title("this game"),
                    owner.name,
                    owner.name
                );
                return Err(asks(summary, message, &owner, me));
            }
            summary["items"] = json!([]);
        }

        let conflicts = steps.iter().filter(|step| step.todo == Do::Conflict);
        if let Some(first) = conflicts.clone().next() {
            summary["conflicts"] = json!(conflicts.count());
            summary["status"] = json!("conflict");
            summary["reason"] = json!(first.reason);
            summary["items"] = steps.iter().map(|step| step.public("", 0)).collect();
            self.log(format!("conflict for rom {} ({})", self.id, first.slot));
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
                    self.log(format!("download failed for rom {}: {why}", self.id));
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
            self.own(&save)?;
            match self.push(&mut save, &device, over) {
                Ok((_, bytes)) => {
                    count(summary, "uploaded");
                    item(summary, step.public(&save.name, bytes));
                }
                Err(error) if moved_on(&error) => {
                    count(summary, "conflicts");
                    summary["status"] = json!("conflict");
                    summary["reason"] = json!("The server copy changed while syncing.");
                    self.log(format!("upload conflict for rom {}", self.id));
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
                    self.log(format!("upload failed for rom {}: {why}", self.id));
                }
            }
        }
        let others = here.saves.iter().filter(|save| self.theirs(save).is_some());
        out.others = Some(others.map(|save| save.path.clone()).collect());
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
        self.send(synced, || self.inventory())
    }

    fn send(
        &self,
        synced: &Synced,
        inventory: impl FnOnce() -> Inventory,
    ) -> Result<usize, CommandError> {
        if !settings(self.config()).0 || synced.summary["status"] == "unsupported" {
            return Ok(0);
        }
        let _turn = self.core.saves.one_at_a_time();
        let Some(device) = self.device()? else {
            return Ok(0);
        };
        let rows = self.client.saves(self.id).map_err(romm_said)?;
        let inventory = inventory();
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
            // Played without asking, with the play gate off: still theirs.
            // One written where theirs used to be is not.
            let theirs = match &synced.others {
                Some(others) => others.contains(&save.path),
                None => self.theirs(&save).is_some(),
            };
            if theirs {
                self.log(format!(
                    "rom {}: another account's save is not sent",
                    self.id
                ));
                continue;
            }
            let agreed = self.agreed(&save.slot);
            if !save.hash.is_empty() && agreed["local_hash"] == save.hash.as_str() {
                continue;
            }
            self.own(&save)?;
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
    pub(super) fn learn(&self, inventory: &Inventory, before: &Seen) -> Result<(), CommandError> {
        let mut mine = self.owned("bindings", self.id);
        let mut elsewhere = self.owned_elsewhere();
        elsewhere.extend(self.owned_abroad());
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
        self.set_owned("bindings", self.id, mine)?;
        self.log(format!(
            "rom {} now owns {count} save(s) its emulator wrote",
            self.id
        ));
        Ok(())
    }

    /// The same game for a thread that outlives this launch.
    pub(in crate::commands) fn parts(&self) -> Parts {
        (
            self.client.clone(),
            self.server.clone(),
            self.names.clone(),
            self.who.clone(),
            self.rom.clone(),
            self.mapping.clone(),
        )
    }
}

impl<'a> Game<'a> {
    pub(in crate::commands) fn of_parts(
        core: &'a CoreState,
        (client, server, names, who, rom, mapping): Parts,
    ) -> Self {
        Game {
            core,
            client,
            server,
            names,
            who,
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
        let mut steps = plan(&saves, &[op], &record, &mine, policy, "autosave");
        assert!(steps.len() <= 1);
        steps.pop().map_or(Do::Skip, |step| step.todo)
    }

    const UP: Do = Do::Upload { overwrite: false };

    fn mine(_: &LocalSave) -> Option<String> {
        None
    }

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
        let steps = plan(&[], &operations, &none, &mine, "block", "autosave");
        let todo: Vec<_> = steps.into_iter().map(|step| step.todo).collect();
        assert_eq!(todo, [Do::Download, Do::Skip, Do::Skip]);
        let held = |_: &str| json!({"server_hash": "a"});
        let alone = |hash: &str, agreed: &dyn Fn(&str) -> Value| {
            plan(&[save(hash)], &[], agreed, &mine, "block", "autosave")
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
            names: vec![server_key(config)],
            who: Who::Hidden,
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
    fn a_sync_that_fails_is_in_the_apps_log() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        use crate::domain::downloads::DownloadManager;
        let dir = temp_dir("sync-log");
        let (url, _log) = stub_log(vec![(500, json!({"detail": "busy"})); 4]);
        let mut core = core_for(&dir, &url);
        let file = dir.join("rommarcade.log");
        core.downloads = DownloadManager::new(core.state.clone(), Some(file.clone()), None, 1);
        assert!(game(&core).before_play(false, || None).is_err());
        let text = std::fs::read_to_string(file).unwrap();
        assert!(text.contains("save sync: rom 7 failed: "), "{text}");
        std::fs::remove_dir_all(dir).unwrap();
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

    #[test]
    fn another_accounts_save_makes_way_only_when_it_is_safe_and_replaceable() {
        let op = |action: &str, there: &str| json!({"slot": "autosave", "action": action, "server_content_hash": there, "save_id": 1});
        let todo = |operations: &[Value], synced: &str| {
            let theirs = |_: &LocalSave| Some(synced.to_string());
            let held = |_: &str| json!({"local_hash": "a", "server_hash": "a"});
            // Not even the setting that keeps this machine's copy sends it.
            plan(
                &[save("a")],
                operations,
                &held,
                &theirs,
                "local",
                "autosave",
            )
            .remove(0)
            .todo
        };
        // Nothing of this account's on RomM: the case that used to upload.
        assert_eq!(todo(&[], "a"), Do::Theirs);
        assert_eq!(todo(&[op("upload", "")], "a"), Do::Theirs);
        for action in ["upload", "download", "conflict", "no_op"] {
            assert_eq!(todo(&[op(action, "b")], "a"), Do::Download, "{action}");
            // Its owner's RomM does not have these bytes.
            assert_eq!(todo(&[op(action, "b")], "old"), Do::Theirs, "{action}");
            assert_eq!(todo(&[op(action, "a")], ""), Do::Agree, "{action}");
        }
        assert_eq!(todo(&[op("delete", "b")], "a"), Do::Theirs);
    }

    /// Alice's save, with Bob signed in and nothing of his on RomM.
    #[test]
    fn a_launch_asks_before_it_sends_another_accounts_save() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        let dir = temp_dir("other-account");
        let (url, log) = stub_log(vec![(200, json!({"id": 9, "content_hash": ""}))]);
        let core = core_for(&dir, &url);
        let named =
            |id: i64, name: &str| Account::new(&url, &json!({"id": id, "username": name})).unwrap();
        let (alice, bob) = (named(1, "alice"), named(2, "bob"));
        let path = dir.join("Game.srm");
        std::fs::write(&path, "alice").unwrap();
        let mut here = LocalSave::read(&path, "autosave");
        let mut game = game(&core);
        game.who = Who::Known(alice);
        game.agree(&here, &here.hash, &json!(3)).unwrap();
        assert!(game.theirs(&here).is_none());

        game.who = Who::Known(bob.clone());
        assert_eq!(game.theirs(&here).unwrap().account.name, "alice");
        assert!(game.agreed("autosave").is_null());
        let summary = json!({"rom_id": 7, "status": "other_account"});
        let owner = game.theirs(&here).unwrap().account;
        let error = asks(&summary, "Whose?".into(), &owner, "bob");
        assert_eq!(
            error.extra["save_owner"],
            json!({"name": "alice", "me": "bob"})
        );
        assert_eq!(error.extra["save_conflict"], json!(false));
        assert!(log.lock().unwrap().is_empty(), "nothing was sent");

        // Bob takes it: sent once, and his from then on.
        game.own(&here).unwrap();
        game.push(&mut here, "", Over::Never).unwrap();
        assert!(game.theirs(&here).is_none());
        assert_eq!(game.agreed("autosave")["account"]["name"], "bob");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_sign_in_is_asked_for_once_and_a_new_one_again() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        let (url, log) = stub_log(vec![
            (500, json!({"detail": "busy"})),
            (200, json!({"id": 1, "username": "alice"})),
            (200, json!({"id": 2, "username": "bob"})),
            (403, json!({"detail": "Forbidden"})),
        ]);
        let core = core_for(&temp_dir("who"), &url);
        let config = core.status.config();
        let ask = || {
            let client = active_client(config).unwrap();
            who_is(&core, &client, &config.active_server().unwrap())
        };
        let name = |who: Who| who.account().map(|me| me.name.clone());
        let sign_in = |token: &str| {
            let auth = json!({"auth": {"mode": "token", "token": token}});
            config.update_server("srv1", &auth).unwrap();
        };
        assert_eq!(ask(), Who::Unsure);
        assert_eq!(name(ask()).as_deref(), Some("alice"));
        assert_eq!(name(ask()).as_deref(), Some("alice"));
        sign_in("rmm_bob");
        assert_eq!(name(ask()).as_deref(), Some("bob"));
        sign_in("rmm_small");
        assert_eq!(ask(), Who::Hidden);
        assert_eq!(ask(), Who::Hidden);
        sign_in("rmm_token");
        assert_eq!(name(ask()).as_deref(), Some("alice"));
        assert_eq!(log.lock().unwrap().len(), 4);
    }

    /// Alice's synced save is here and Bob, who has none on RomM, plays: the
    /// launch that used to upload it to his account.
    #[test]
    fn an_added_account_owns_only_what_is_in_its_own_folder() {
        use crate::commands::core::tests::{core_for, temp_dir};
        let dir = temp_dir("own-saves");
        let core = core_for(&dir, "http://127.0.0.1:1");
        let config = core.status.config();
        let auth = json!({"mode": "token", "token": "rmm_x"});
        config.put_account("srv1", 1, "alice", &auth).unwrap();
        config.put_account("srv1", 2, "bob", &auth).unwrap();
        let account = |id: i64, name: &str| {
            Account::new("http://127.0.0.1:1", &json!({"id": id, "username": name})).unwrap()
        };
        core.saves.meet("srv1", &account(1, "alice")).unwrap();
        let mut game = game(&core);
        assert_eq!(game.server, "srv1-u2");
        game.who = Who::Known(account(2, "bob"));
        core.saves.meet(&game.server, &account(2, "bob")).unwrap();

        let shared = dir.join("Shared.mcd");
        std::fs::write(&shared, "alice").unwrap();
        let shared = LocalSave::read(&shared, "autosave");
        let owner = game.theirs(&shared).unwrap();
        assert_eq!(
            (owner.account.name.as_str(), owner.synced.as_str()),
            ("alice", "")
        );

        let folder = own_folder(config, &core.play.data).unwrap();
        std::fs::create_dir_all(&folder).unwrap();
        std::fs::write(folder.join("Game.srm"), "bob").unwrap();
        let own = LocalSave::read(&folder.join("Game.srm"), "autosave");
        assert!(game.theirs(&own).is_none());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_whole_launch_keeps_two_accounts_apart() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        let dir = temp_dir("two-accounts");
        let path = dir.join("Game.srm");
        std::fs::write(&path, "alice").unwrap();
        let nothing = json!({"operations": []});
        let (url, log) = stub_log(vec![
            // Asked, and held back.
            (200, json!([])),
            (200, nothing.clone()),
            // With the play gate off: played, and not sent after either.
            (200, json!([])),
            (200, nothing.clone()),
            (200, json!([])),
            // Claimed.
            (200, json!([])),
            (200, nothing),
            (200, json!({"id": 9})),
        ]);
        let core = core_for(&dir, &url);
        let auth = json!({"mode": "token", "token": "rmm_token"});
        let key = format!("srv1:{}", crate::domain::config::sign_in_name(&auth));
        let kept = json!({"save_sync": {"devices": {key: {"mode": "token", "device_id": ""}}}});
        core.status.config().update(&kept).unwrap();
        let account = |id: i64, name: &str| {
            Who::Known(Account::new(&url, &json!({"id": id, "username": name})).unwrap())
        };
        let mut game = game(&core);
        game.rom = json!({
            "id": 7, "name": "Game", "fs_name": "Game.sfc",
            "files": [{"file_name": "Game.sfc", "is_top_level": true}],
        });
        let inventory = || Inventory {
            artifacts: vec![json!({
                "id": "a", "kind": "save", "emulator": "retroarch", "format": "",
                "platform_scope": "shared", "path": path, "filename": "Game.srm", "is_dir": false,
                "rom_key": "Game", "size_bytes": 5, "mtime": "2026-12-18T03:57:41Z",
            })],
            ..Default::default()
        };
        let fresh = || Synced {
            summary: json!({
                "status": "skipped", "rom_id": 7, "downloaded": 0, "uploaded": 0,
                "conflicts": 0, "failed": 0, "skipped": 0, "items": [],
            }),
            before: None,
            others: None,
            in_step: false,
        };
        let uploads = || {
            let log = log.lock().unwrap();
            let sent = log
                .iter()
                .filter(|line| line.starts_with("POST /api/saves"));
            sent.count()
        };
        game.who = account(1, "alice");
        let mine = LocalSave::read(&path, "autosave");
        game.agree(&mine, &mine.hash, &json!(3)).unwrap();

        game.who = account(2, "bob");
        let mut out = fresh();
        let error = game
            .sync(&mut out, (true, "block", false), None, inventory)
            .unwrap_err();
        assert_eq!(
            error.extra["save_owner"],
            json!({"name": "alice", "me": "bob"})
        );
        assert!(
            error.error.contains("nothing was uploaded"),
            "{}",
            error.error
        );

        let mut out = fresh();
        game.sync(&mut out, (false, "local", false), None, inventory)
            .unwrap();
        std::fs::write(&path, "alice, played by bob").unwrap();
        assert_eq!(game.send(&out, inventory).unwrap(), 0);
        assert_eq!(uploads(), 0, "{:?}", log.lock().unwrap());

        let mut out = fresh();
        game.sync(&mut out, (true, "block", true), None, inventory)
            .unwrap();
        assert_eq!(out.summary["uploaded"], 1);
        assert_eq!(out.summary["status"], "synced");
        assert_eq!(uploads(), 1, "{:?}", log.lock().unwrap());
        assert!(game.theirs(&LocalSave::read(&path, "autosave")).is_none());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn each_sign_in_syncs_as_its_own_device() {
        use crate::commands::core::tests::{core_for, stub_log, temp_dir};
        let refused = || (400, json!({"detail": "device_id is required"}));
        let (url, log) = stub_log(vec![
            // By hand, with a device an older version kept: still there.
            refused(),
            (200, json!({"id": "old"})),
            // Paired: RomM knows the device from the token.
            (200, json!({"operations": []})),
            // Another player's password: that device is not theirs.
            refused(),
            (404, json!({"detail": "Device with ID old not found"})),
            (201, json!({"device_id": "new"})),
        ]);
        let dir = temp_dir("sign-in-device");
        let core = core_for(&dir, &url);
        let config = core.status.config();
        let kept =
            json!({"save_sync": {"devices": {"srv1": {"mode": "explicit", "device_id": "old"}}}});
        config.update(&kept).unwrap();
        let device = |auth: Value| {
            config
                .update_server("srv1", &json!({"auth": auth}))
                .unwrap();
            let mut game = game(&core);
            game.client = crate::commands::core::active_client(config).unwrap();
            game.device().unwrap().unwrap()
        };
        let by_hand = json!({"mode": "password", "username": "james", "password": "a"});
        let paired = json!({"mode": "token", "token": "rmm_paired"});
        let other = json!({"mode": "password", "username": "bob", "password": "b"});
        assert_eq!(device(by_hand.clone()), "old");
        assert_eq!(device(paired.clone()), "");
        assert_eq!(device(other), "new");
        // Each is asked once, and a new password is still the same player.
        let changed = json!({"mode": "password", "username": "james", "password": "c"});
        assert_eq!(
            (device(by_hand), device(changed), device(paired)),
            ("old".into(), "old".into(), String::new())
        );
        assert_eq!(log.lock().unwrap().len(), 6);
        let saved = config.get()["save_sync"]["devices"].to_string();
        assert!(!saved.contains("rmm_") && !saved.contains("bob"), "{saved}");
        std::fs::remove_dir_all(dir).unwrap();
    }
}
