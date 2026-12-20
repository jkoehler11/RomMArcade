//! Whether the installed emulators are behind their upstream release.
//!
//! EmuLibrary owns the inventory; this module asks whoever can answer "is there
//! a newer one?" for each install:
//!
//! * a Flatpak is compared by `flatpak remote-ls --updates`, the list
//!   `flatpak update` would act on;
//! * an AppImage is compared with the release its project publishes.  The
//!   installed version is read from where that emulator records it, and a build
//!   that cannot name its version is compared by SHA-256.  A release without a
//!   checksum is never offered;
//! * a winget package is an update when `winget upgrade` lists it;
//! * what a package manager owns is listed as update-by-hand.
//!
//! The answer is kept for a few minutes.  A launch and the status card read the
//! kept answer and never wait for a check.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant, UNIX_EPOCH};

use regex::Regex;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

use super::program::{self, Ran};

const CHECK_TTL: Duration = Duration::from_secs(300);
const FLATPAK_TIMEOUT: Duration = Duration::from_secs(90);
const WINGET_TIMEOUT: Duration = Duration::from_secs(240);
const PROBE_TIMEOUT: Duration = Duration::from_secs(20);
const FEED_TIMEOUT: Duration = Duration::from_secs(20);

/// Where the version of a release is written.
#[derive(PartialEq)]
enum VersionIn {
    Tag,
    Asset,
    /// A rolling release: the file's own bytes are the only identity it has.
    Nothing,
}

/// The release channel of an AppImage, read off the real repositories.
struct Channel {
    emulator: &'static str,
    repo: &'static str,
    asset: &'static str,
    version: VersionIn,
    /// Nightlies are published as prereleases, and those are what is installed.
    prerelease: bool,
    /// Log files, below the home folder, in which a running build names itself.
    logs: &'static [(&'static str, &'static str)],
    /// What `--version` prints.
    probe: &'static str,
}

const CHANNELS: &[Channel] = &[
    Channel {
        emulator: "azahar",
        repo: "azahar-emu/azahar",
        asset: r"^azahar\.AppImage$",
        version: VersionIn::Tag,
        prerelease: false,
        // Both: a build that has not run since the update is in the old one.
        logs: &[
            (
                ".local/share/azahar-emu/log/azahar_log.txt",
                r"(?m)Azahar Version:\s*([0-9][0-9.]*)",
            ),
            (
                ".local/share/azahar-emu/log/azahar_log.old.txt",
                r"(?m)Azahar Version:\s*([0-9][0-9.]*)",
            ),
        ],
        probe: "",
    },
    Channel {
        emulator: "cemu",
        repo: "cemu-project/Cemu",
        asset: r"^Cemu-(?P<version>[^-]+)-x86_64\.AppImage$",
        version: VersionIn::Asset,
        prerelease: false,
        logs: &[(".local/share/Cemu/log.txt", r"(?m)Init Cemu ([0-9][0-9.]*)")],
        probe: r"(?m)^\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)\s*$",
    },
    Channel {
        emulator: "xemu",
        repo: "xemu-project/xemu",
        asset: r"^xemu-(?P<version>[0-9.]+)-x86_64\.AppImage$",
        version: VersionIn::Asset,
        prerelease: false,
        logs: &[],
        probe: r"(?m)xemu_version:\s*([0-9][0-9.]*)",
    },
    Channel {
        emulator: "pcsx2",
        repo: "PCSX2/pcsx2",
        asset: r"^pcsx2-v(?P<version>[^-]+)-linux-appimage-x64-Qt\.AppImage$",
        version: VersionIn::Asset,
        prerelease: true,
        logs: &[],
        probe: "",
    },
    Channel {
        emulator: "rpcs3",
        repo: "RPCS3/rpcs3-binaries-linux",
        asset: r"^rpcs3-(?P<version>v[0-9.]+-[0-9]+-[0-9a-f]+)_linux64\.AppImage$",
        version: VersionIn::Asset,
        prerelease: false,
        logs: &[],
        probe: "",
    },
    Channel {
        emulator: "duckstation",
        repo: "stenzek/duckstation",
        asset: r"^DuckStation-x64\.AppImage$",
        version: VersionIn::Nothing,
        prerelease: false,
        logs: &[],
        probe: "",
    },
];

/// A release, or why there is none: a cause code the page has words for, and
/// the machine's own text for its Details.
pub type Feed = Result<Value, (String, String)>;

/// How the check reaches the outside, so tests can answer instead.
pub struct Sources<'a> {
    pub home: PathBuf,
    pub run: &'a dyn Fn(&[&str], Duration) -> Ran,
    pub feed: &'a dyn Fn(&str, bool) -> Feed,
}

fn text(value: &Value, key: &str) -> String {
    value[key].as_str().unwrap_or("").to_string()
}

fn rows<'a>(value: &'a Value, key: &str) -> impl Iterator<Item = &'a Value> {
    value[key].as_array().into_iter().flatten()
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

fn write_json(path: &Path, value: &Value) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let temp = path.with_extension("json.part");
    fs::write(&temp, value.to_string())?;
    fs::rename(&temp, path)
}

fn utc_now() -> String {
    super::config::now_utc_iso().replace("+00:00", "Z")
}

fn capture(pattern: &str, text: &str) -> String {
    Regex::new(pattern)
        .ok()
        .and_then(|regex| Some(regex.captures(text)?.get(1)?.as_str().to_string()))
        .unwrap_or_default()
}

/// Up to four numbers of a version, padded with zeros.
fn version_key(value: &str) -> Option<[u64; 4]> {
    let mut parts = value
        .split(|c: char| !c.is_ascii_digit())
        .filter(|part| !part.is_empty())
        .map(|part| part.parse().unwrap_or(u64::MAX))
        .peekable();
    parts.peek()?;
    let mut out = [0; 4];
    out.iter_mut()
        .zip(parts)
        .for_each(|(slot, part)| *slot = part);
    Some(out)
}

/// Whether `latest` is a later version; nothing when either cannot be read.
fn is_newer(latest: &str, current: &str) -> Option<bool> {
    Some(version_key(latest)? > version_key(current)?)
}

/// The start and the end of a log: the version stands at the top.
fn read_log(path: &Path) -> String {
    const HALF: u64 = 20_000;
    let read = || -> std::io::Result<String> {
        let mut file = fs::File::open(path)?;
        let size = file.metadata()?.len();
        let mut bytes = Vec::new();
        (&mut file).take(HALF).read_to_end(&mut bytes)?;
        if size > HALF {
            bytes.push(b'\n');
            file.seek(SeekFrom::Start(HALF.max(size.saturating_sub(HALF))))?;
            file.read_to_end(&mut bytes)?;
        }
        Ok(String::from_utf8_lossy(&bytes).into_owned())
    };
    read().unwrap_or_default()
}

fn file_stamp(path: &Path) -> Option<(u64, u64)> {
    let meta = fs::metadata(path).ok()?;
    let modified = meta.modified().ok()?.duration_since(UNIX_EPOCH).ok()?;
    Some((meta.len(), modified.as_secs()))
}

fn sha256_of(path: &Path) -> Option<String> {
    let mut file = fs::File::open(path).ok()?;
    let mut hasher = Sha256::new();
    std::io::copy(&mut file, &mut hasher).ok()?;
    Some(format!("{:x}", hasher.finalize()))
}

/// A line as terminal cells: a CJK character takes two, so one filler follows.
fn cells_of(line: &str) -> Vec<char> {
    line.chars()
        .flat_map(|c| {
            let wide = matches!(c, '\u{1100}'..='\u{115f}' | '\u{2e80}'..='\u{a4cf}'
                | '\u{ac00}'..='\u{d7a3}' | '\u{f900}'..='\u{faff}' | '\u{ff00}'..='\u{ff60}');
            std::iter::once(c).chain(wide.then_some('\0'))
        })
        .collect()
}

/// Rows of a `winget` table, cut at the columns of its header: names hold
/// single spaces, and the header's words are translated.
fn winget_table(text: &str) -> Vec<[String; 4]> {
    let lines: Vec<Vec<char>> = text
        .lines()
        // Progress is drawn over the same line before the table starts.
        .map(|line| line.rsplit('\r').next().unwrap_or("").trim_end())
        .map(cells_of)
        .collect();
    let rule = lines
        .iter()
        .position(|line| line.len() > 20 && line.iter().all(|c| *c == '-'));
    let Some(rule) = rule.filter(|rule| *rule > 0) else {
        return Vec::new();
    };
    let header = &lines[rule - 1];
    let starts: Vec<usize> = (0..header.len())
        .filter(|&at| header[at] != ' ' && (at == 0 || header[at - 1] == ' '))
        .collect();
    // Name, Id, Version, Available, Source: an older winget has no Source.
    if starts.len() < 4 {
        return Vec::new();
    }
    let cell = |line: &Vec<char>, column: usize| -> String {
        let from = starts[column].min(line.len());
        let to = starts.get(column + 1).map_or(line.len(), |end| *end);
        line[from..to.min(line.len()).max(from)]
            .iter()
            .filter(|c| **c != '\0')
            .collect::<String>()
            .trim()
            .to_string()
    };
    lines[rule + 1..]
        .iter()
        // A sentence below the table runs across the column edges.
        .filter(|line| starts[1..4].iter().all(|at| line.get(at - 1) == Some(&' ')))
        .map(|line| [0, 1, 2, 3].map(|column| cell(line, column)))
        .filter(|row| !row[1].is_empty() && !row[1].contains(' '))
        .collect()
}

/// The newest release of `repo` from GitHub.
pub fn latest_release(repo: &str, prerelease: bool) -> Feed {
    let failed = |code: &str, detail: String| {
        Err((
            code.to_string(),
            detail.chars().take(300).collect::<String>(),
        ))
    };
    let tail = if prerelease {
        "releases?per_page=10"
    } else {
        "releases/latest"
    };
    let client = reqwest::blocking::Client::builder()
        .timeout(FEED_TIMEOUT)
        .user_agent(super::romm::USER_AGENT)
        .build();
    let request = client.map(|client| {
        let request = client
            .get(format!("https://api.github.com/repos/{repo}/{tail}"))
            .header("Accept", "application/vnd.github+json");
        let token = std::env::var("GITHUB_TOKEN").or_else(|_| std::env::var("GH_TOKEN"));
        match token {
            Ok(token) if !token.is_empty() => request.bearer_auth(token),
            _ => request,
        }
    });
    let response = match request.and_then(|request| request.send()) {
        Ok(response) => response,
        Err(error) => return failed("feed_unreadable", error.to_string()),
    };
    let status = response.status();
    if !status.is_success() {
        let code = match status.as_u16() {
            403 | 429 => "rate_limited",
            404 => "no_release",
            _ => "feed_unreadable",
        };
        return failed(code, format!("HTTP {status}"));
    }
    let answer: Value = match response.json() {
        Ok(answer) => answer,
        Err(error) => return failed("feed_unreadable", error.to_string()),
    };
    let release = match answer {
        Value::Array(releases) => releases
            .into_iter()
            .find(|release| rows(release, "assets").next().is_some())
            .unwrap_or(Value::Null),
        release => release,
    };
    if text(&release, "tag_name").is_empty() {
        return failed("no_release", String::new());
    }
    Ok(release)
}

/// What is remembered about each AppImage, so its digest is not read again.
type Files = Map<String, Value>;

enum Finding {
    Current,
    Update(Value),
    ByHand(String),
    Failed(String, String),
}

fn appimage(emulator: &str, name: &str, path: &Path, files: &mut Files, from: &Sources) -> Finding {
    let Some(channel) = CHANNELS.iter().find(|row| row.emulator == emulator) else {
        return Finding::ByHand("EmuLibrary knows no release channel for this build.".into());
    };
    let key = path.to_string_lossy().into_owned();
    let Some((size, mtime)) = file_stamp(path) else {
        return Finding::ByHand(format!("{key} is not on disk any more."));
    };
    let release = match (from.feed)(channel.repo, channel.prerelease) {
        Ok(release) => release,
        Err((code, detail)) => return Finding::Failed(code, detail),
    };
    let tag = text(&release, "tag_name");
    let pattern = Regex::new(channel.asset).expect("the channel table holds valid patterns");
    let asset = rows(&release, "assets").find(|asset| {
        pattern.is_match(asset["name"].as_str().unwrap_or(""))
            && asset["browser_download_url"]
                .as_str()
                .is_some_and(|url| !url.is_empty())
    });
    let Some(asset) = asset else {
        return Finding::ByHand(format!(
            "The latest release ({tag}) publishes no Linux AppImage."
        ));
    };
    let asset_name = text(asset, "name");
    let latest = match channel.version {
        VersionIn::Nothing => String::new(),
        VersionIn::Asset => capture(channel.asset, &asset_name),
        VersionIn::Tag => capture(r"^v?([0-9][0-9.]*)$", &tag),
    };
    let published = asset["digest"]
        .as_str()
        .and_then(|digest| digest.strip_prefix("sha256:"))
        .unwrap_or("")
        .to_lowercase();

    let mut record = files.get(&key).cloned().unwrap_or(json!({}));
    if record["size"] != size || record["mtime"] != mtime {
        // An update replaced the file: nothing known about the old one holds.
        record = json!({"size": size, "mtime": mtime});
    }
    let mut current = text(&record, "version");
    let mut source = if current.is_empty() { "" } else { "recorded" };
    for (log, pattern) in channel.logs {
        if current.is_empty() {
            current = capture(pattern, &read_log(&from.home.join(log)));
            source = if current.is_empty() { "" } else { "log" };
        }
    }
    if current.is_empty() && !channel.probe.is_empty() {
        let ran = (from.run)(&[&key, "--version"], PROBE_TIMEOUT);
        current = capture(channel.probe, &format!("{}\n{}", ran.out, ran.err));
        if !current.is_empty() {
            // The file itself said so; a log may be another build's.
            source = "probe";
            record["version"] = json!(current);
        }
    }
    if text(&record, "sha256").is_empty() {
        if let Some(digest) = sha256_of(path) {
            record["sha256"] = json!(digest);
        }
    }
    record["checked_at"] = json!(utc_now());
    let same = !published.is_empty() && text(&record, "sha256") == published;
    if same && !latest.is_empty() {
        record["version"] = json!(latest);
    }
    files.insert(key.clone(), record);
    if same || is_newer(&latest, &current) == Some(false) {
        return Finding::Current;
    }
    if published.is_empty() {
        return Finding::ByHand(format!(
            "{tag} publishes no SHA-256, so RomMArcade will not download it. \
             Update this build by hand."
        ));
    }
    Finding::Update(json!({
        "emulator": emulator, "name": name, "kind": "appimage", "app_id": "", "path": key,
        "current_version": current, "current_source": source, "latest_version": latest,
        "version_unknown": current.is_empty() || latest.is_empty(),
        "asset": asset_name, "asset_url": text(asset, "browser_download_url"),
        "asset_sha256": published, "asset_size": asset["size"].as_u64().unwrap_or(0),
        "published_at": text(&release, "published_at"),
        "branch": "", "scope": "user", "source": channel.repo, "can_update": true,
    }))
}

/// Look at every installed emulator.  `files` is what earlier checks remember.
pub fn collect(inventory: &Value, files: &mut Files, from: &Sources) -> Value {
    let emulators: Vec<&Value> = rows(inventory, "emulators").collect();
    let installed = || {
        emulators
            .iter()
            .filter(|row| row["installed"] == true)
            .copied()
    };
    let mut error = String::new();

    // Flatpak and winget list every pending update in one answer.
    let mut flatpaks: HashMap<String, (String, String)> = HashMap::new();
    if installed().any(|row| rows(row, "installs").any(|item| item["kind"] == "flatpak")) {
        let columns = "--columns=application,branch,version,origin";
        let ran = (from.run)(
            &["flatpak", "remote-ls", "--updates", columns],
            FLATPAK_TIMEOUT,
        );
        if !ran.ok() {
            let said = if ran.err.trim().is_empty() {
                &ran.out
            } else {
                &ran.err
            };
            error = last_chars(said.trim(), 400);
            if error.is_empty() {
                error = "flatpak could not list its updates.".into();
            }
        }
        for line in ran.out.lines().filter(|_| ran.ok()) {
            let cells: Vec<&str> = line.split('\t').map(str::trim).collect();
            if cells.len() > 1 && !cells[0].is_empty() {
                let cell = |index: usize| cells.get(index).unwrap_or(&"").to_string();
                flatpaks.insert(cell(0), (cell(2), cell(3)));
            }
        }
    }
    let mut winget: HashMap<String, (String, String)> = HashMap::new();
    if installed().any(|row| winget_package(row).is_some()) {
        let ran = (from.run)(
            &[
                "winget",
                "upgrade",
                "--include-unknown",
                "--accept-source-agreements",
                "--disable-interactivity",
            ],
            WINGET_TIMEOUT,
        );
        for [_, id, version, available] in winget_table(&ran.out) {
            winget.insert(id, (version, available));
        }
        if ran.code.is_none() {
            error = last_chars(ran.err.trim(), 400);
        }
    }

    let (mut updates, mut manual, mut system, mut failed) = (vec![], vec![], vec![], vec![]);
    let windows = text(inventory, "host_os").starts_with("windows");
    for row in installed() {
        let emulator = text(row, "id");
        let name = match text(row, "name") {
            name if name.is_empty() => emulator.clone(),
            name => name,
        };
        for install in rows(row, "installs") {
            let path = text(install, "path");
            match install["kind"].as_str().unwrap_or("") {
                "flatpak" => {
                    let app_id = text(install, "app_id");
                    let Some((version, origin)) = flatpaks.get(&app_id) else {
                        continue;
                    };
                    let shared = install["scope"] == "system";
                    let mut item = json!({
                        "emulator": emulator, "name": name, "kind": "flatpak", "app_id": app_id,
                        "branch": text(install, "branch"), "scope": text(install, "scope"),
                        "current_version": text(install, "version"), "latest_version": version,
                        "source": origin, "can_update": !shared,
                    });
                    if shared {
                        item["reason"] = json!(
                            "This Flatpak is installed system-wide; update it from your package manager."
                        );
                        system.push(item);
                    } else {
                        updates.push(item);
                    }
                }
                "appimage" => {
                    let mut item = json!({
                        "emulator": emulator, "name": name, "kind": "appimage", "path": path,
                        "can_update": false,
                    });
                    match appimage(&emulator, &name, Path::new(&path), files, from) {
                        Finding::Current => {}
                        Finding::Update(update) => updates.push(update),
                        Finding::ByHand(reason) => {
                            item["reason"] = json!(reason);
                            manual.push(item);
                        }
                        Finding::Failed(code, detail) => {
                            item["reason_code"] = json!(code);
                            item["detail"] = json!(detail);
                            failed.push(item);
                        }
                    }
                }
                "native" => system.push(json!({
                    "emulator": emulator, "name": name, "kind": "native", "path": path,
                    "can_update": false,
                    "reason": if windows {
                        "No winget update is pending for this install; RomMArcade will not replace an installer's files."
                    } else {
                        "Installed by the system package manager or built here — those files are not RomMArcade's to replace."
                    },
                })),
                _ => {}
            }
        }
        // winget lists only what it manages, so a hit also proves the install.
        if let Some((package, (current, latest))) =
            winget_package(row).and_then(|package| Some((package, winget.get(package)?)))
        {
            updates.push(json!({
                "emulator": emulator, "name": name, "kind": "winget", "app_id": package, "path": "",
                "current_version": current, "latest_version": latest,
                "version_unknown": current.is_empty() || latest.is_empty(),
                "scope": "user", "source": "winget", "can_update": true,
            }));
        }
    }
    // The first updatable install is the one an update would touch; a second
    // build of the same emulator is not another update.
    let mut listed = BTreeSet::new();
    updates.retain(|row| listed.insert(text(row, "emulator")));
    listed.extend(manual.iter().map(|row| text(row, "emulator")));
    listed.extend(
        installed()
            .filter(|row| {
                rows(row, "installs")
                    .any(|item| item["kind"] == "flatpak" && item["scope"] != "system")
            })
            .map(|row| text(row, "id")),
    );
    system.retain(|row| !listed.contains(&text(row, "emulator")));
    json!({
        "checked_at": utc_now(), "count": updates.len(), "updates": updates, "manual": manual,
        "system": system, "failed": failed, "supported": !emulators.is_empty(), "error": error,
        "host_os": text(inventory, "host_os"),
    })
}

fn winget_package(row: &Value) -> Option<&str> {
    rows(row, "install_methods")
        .find(|method| method["type"] == "winget" && method["applicable"] == true)
        .and_then(|method| method["package"].as_str())
}

fn last_chars(text: &str, count: usize) -> String {
    let skip = text.chars().count().saturating_sub(count);
    text.chars().skip(skip).collect()
}

/// The last check, and the releases it read.
pub struct EmulatorUpdates {
    state_file: PathBuf,
    last: Mutex<Option<(Instant, Value)>>,
    feeds: Mutex<BTreeMap<String, (Instant, Feed)>>,
    /// One check at a time: a second caller waits for the first one's answer.
    checking: Mutex<()>,
}

impl EmulatorUpdates {
    pub fn new(state_file: PathBuf) -> Self {
        EmulatorUpdates {
            state_file,
            last: Mutex::new(None),
            feeds: Mutex::new(BTreeMap::new()),
            checking: Mutex::new(()),
        }
    }

    fn kept(&self, since: Option<Instant>) -> Option<Value> {
        let last = lock(&self.last);
        let (at, data) = last.as_ref()?;
        let fresh = match since {
            Some(since) => *at >= since,
            None => at.elapsed() < CHECK_TTL,
        };
        fresh.then(|| data.clone())
    }

    /// The last check for the Python service, which still runs Play and asks
    /// whether the emulator it is about to start has an update.
    fn shared_file(&self) -> PathBuf {
        self.state_file.with_file_name("emulator-updates.json")
    }

    /// The next reader looks at the disk again: an install changed it.
    pub fn invalidate(&self) {
        let _ = fs::remove_file(self.shared_file());
        *lock(&self.last) = None;
    }

    fn feed(&self, repo: &str, prerelease: bool) -> Feed {
        let key = format!("{repo}:{prerelease}");
        if let Some((at, feed)) = lock(&self.feeds).get(&key) {
            if at.elapsed() < CHECK_TTL {
                return feed.clone();
            }
        }
        let feed = latest_release(repo, prerelease);
        lock(&self.feeds).insert(key, (Instant::now(), feed.clone()));
        feed
    }

    pub fn check(&self, force: bool, inventory: impl FnOnce() -> Result<Value, String>) -> Value {
        let asked = Instant::now();
        if let Some(data) = self.kept(None).filter(|_| !force) {
            return data;
        }
        let _one = lock(&self.checking);
        if let Some(data) = self.kept(Some(asked)) {
            return data;
        }
        let data = match inventory() {
            Ok(inventory) => {
                let mut state: Value = fs::read(&self.state_file)
                    .ok()
                    .and_then(|bytes| serde_json::from_slice(&bytes).ok())
                    .unwrap_or(Value::Null);
                let mut files = match state["files"].take() {
                    Value::Object(files) => files,
                    _ => Map::new(),
                };
                let data = collect(
                    &inventory,
                    &mut files,
                    &Sources {
                        home: crate::native::service::home_dir(),
                        run: &program::run,
                        feed: &|repo, prerelease| self.feed(repo, prerelease),
                    },
                );
                let _ = write_json(&self.state_file, &json!({"files": files}));
                data
            }
            Err(error) => json!({
                "checked_at": utc_now(), "count": 0, "updates": [], "manual": [], "system": [],
                "failed": [], "supported": false, "error": error, "host_os": "",
            }),
        };
        let _ = write_json(&self.shared_file(), &data);
        *lock(&self.last) = Some((Instant::now(), data.clone()));
        data
    }

    /// What the status card may say without running anything.
    pub fn summary(&self) -> Value {
        match lock(&self.last).as_ref() {
            None => json!({"checked": false, "count": 0, "checked_at": ""}),
            Some((_, data)) => json!({
                "checked": true, "count": data["count"], "checked_at": data["checked_at"],
                "error": data["error"],
            }),
        }
    }

    /// The pending update of one emulator in the last check; a launch asks.
    pub fn pending(&self, emulator: &str) -> Option<Value> {
        let data = self.kept(None)?;
        let found = rows(&data, "updates").find(|row| row["emulator"] == emulator);
        found.cloned()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn offline(_: &[&str], _: Duration) -> Ran {
        Ran::default()
    }

    fn release(digest: &str) -> Value {
        json!({"tag_name": "v2.6", "published_at": "2026-12-01", "assets": [
            {"name": "notes.txt"},
            {"name": "Cemu-2.6-x86_64.AppImage", "browser_download_url": "https://example.org/c",
             "size": 9, "digest": digest}]})
    }

    fn cemu(dir: &Path) -> Value {
        json!({"host_os": "linux/arch", "emulators": [{"id": "cemu", "name": "Cemu", "installed": true,
            "installs": [{"kind": "appimage", "path": dir.join("Cemu.AppImage")}]}]})
    }

    fn folder() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("rommarcade-updates-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("Cemu.AppImage"), "abc").unwrap();
        dir
    }

    fn check(dir: &Path, files: &mut Files, says: &str, feed: Feed) -> Value {
        let run = |argv: &[&str], _| Ran {
            code: Some(0),
            out: if argv[1] == "--version" {
                says.to_string()
            } else {
                String::new()
            },
            err: String::new(),
        };
        let from = Sources {
            home: dir.to_path_buf(),
            run: &run,
            feed: &|_, _| feed.clone(),
        };
        collect(&cemu(dir), files, &from)
    }

    #[test]
    fn an_appimage_is_compared_by_version_then_by_its_bytes() {
        let dir = folder();
        let other = format!("sha256:{}", "0".repeat(64));
        let mut files = Map::new();
        let found = check(&dir, &mut files, "2.5\n", Ok(release(&other)));
        assert_eq!(found["count"], 1, "{found}");
        assert_eq!(found["updates"][0]["current_version"], "2.5");
        assert_eq!(found["updates"][0]["latest_version"], "2.6");
        // A newer local build is not offered a downgrade.
        let mut files = Map::new();
        assert_eq!(
            check(&dir, &mut files, "2.7\n", Ok(release(&other)))["count"],
            0
        );
        // The release's own bytes are current whatever the build says.
        let own = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        let mut files = Map::new();
        assert_eq!(check(&dir, &mut files, "", Ok(release(own)))["count"], 0);
        let key = dir.join("Cemu.AppImage").to_string_lossy().into_owned();
        assert_eq!(files[&key]["version"], "2.6");
        // New bytes forget the old build's version.
        fs::write(dir.join("Cemu.AppImage"), "abcd").unwrap();
        let found = check(&dir, &mut files, "", Ok(release(&other)));
        assert_eq!(found["updates"][0]["version_unknown"], true, "{found}");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_release_that_cannot_be_trusted_or_read_is_never_an_update() {
        let dir = folder();
        let mut files = Map::new();
        let found = check(&dir, &mut files, "", Ok(release("")));
        assert!(text(&found["manual"][0], "reason").contains("no SHA-256"));
        let limited = Err(("rate_limited".to_string(), "HTTP 403".to_string()));
        let found = check(&dir, &mut files, "", limited);
        assert_eq!(found["failed"][0]["reason_code"], "rate_limited");
        assert_eq!(found["manual"], json!([]));
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn flatpaks_follow_their_remote_and_a_shared_one_is_left_alone() {
        let inventory = json!({"host_os": "linux", "emulators": [
            {"id": "ppsspp", "installed": true, "installs": [
                {"kind": "flatpak", "app_id": "org.ppsspp", "scope": "user", "version": "1.0"},
                {"kind": "native", "path": "/usr/bin/ppsspp"}]},
            {"id": "mgba", "installed": true, "installs": [
                {"kind": "flatpak", "app_id": "io.mgba", "scope": "system"}]},
            {"id": "dolphin", "installed": true, "installs": [
                {"kind": "flatpak", "app_id": "org.dolphin", "scope": "user"}]},
            {"id": "mame", "installed": true, "installs": [{"kind": "native", "path": "/usr/bin/mame"}]}]});
        let run = |_: &[&str], _| Ran {
            code: Some(0),
            out: "org.ppsspp\tstable\t1.1\tflathub\nio.mgba\tstable\t2\tflathub\n".into(),
            err: String::new(),
        };
        let feed = |_: &str, _| Err((String::new(), String::new()));
        let from = Sources {
            home: PathBuf::new(),
            run: &run,
            feed: &feed,
        };
        let found = collect(&inventory, &mut Map::new(), &from);
        assert_eq!(found["count"], 1, "{found}");
        assert_eq!(found["updates"][0]["latest_version"], "1.1");
        let system: Vec<String> = rows(&found, "system")
            .map(|row| text(row, "emulator"))
            .collect();
        assert_eq!(system, ["mgba", "mame"]);
        // A failed list is said, not taken for "everything is current".
        let from = Sources {
            home: PathBuf::new(),
            run: &offline,
            feed: &feed,
        };
        let found = collect(&inventory, &mut Map::new(), &from);
        assert_ne!(found["error"], "");
    }

    #[test]
    fn a_winget_table_is_read_by_its_columns_in_any_language() {
        let rule = "-".repeat(60);
        let row = "PPSSPP 64 bit    PPSSPPTeam.PPSSPP 1.0     1.1         winget";
        for header in [
            "\r   - \r     \rNaam             Id                Versie  Beschikbaar Bron",
            "名称             ID                版本    可用        源",
        ] {
            assert_eq!(
                winget_table(&format!("{header}\n{rule}\n{row}\n2 upgrades available.\n")),
                [["PPSSPP 64 bit", "PPSSPPTeam.PPSSPP", "1.0", "1.1"].map(String::from)]
            );
        }
        assert!(winget_table("No installed package found.").is_empty());
    }

    #[test]
    fn a_check_is_kept_until_it_is_forced_or_forgotten() {
        let dir = folder();
        let updates = EmulatorUpdates::new(dir.join("emulator-appimages.json"));
        assert_eq!(updates.summary()["checked"], false);
        let empty = || Ok(json!({"emulators": []}));
        updates.check(false, empty);
        updates.check(false, || panic!("the kept answer was not used"));
        assert_eq!(updates.summary()["checked"], true);
        let asked = std::cell::Cell::new(false);
        updates.check(true, || {
            asked.set(true);
            Err("gone".into())
        });
        assert!(asked.get());
        assert_eq!(updates.summary()["error"], "gone");
        updates.invalidate();
        assert!(updates.pending("cemu").is_none());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn versions_compare_by_number() {
        assert_eq!(is_newer("v2.10", "2.9"), Some(true));
        assert_eq!(is_newer("2.0", "2"), Some(false));
        assert_eq!(is_newer("latest", "2"), None);
    }
}
