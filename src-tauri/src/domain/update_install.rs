//! Downloading and installing an update (`UpdateService._run` and below in
//! `rommarcade/updates.py`).
//!
//! The release check lives in `updates.rs`; this is everything that touches
//! the installed copy.  An AppImage is replaced in place and restarted, and
//! Windows hands over to the setup program.

use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::romm::USER_AGENT;
use super::updates::{machine_arch, verify_file_sha256};

/// Where the Windows helper leaves the setup's exit code, and the setup its log.
const RESULT_NAME: &str = "rommarcade-update.result";
const LOG_NAME: &str = "rommarcade-update.log";
const VERIFY_TIMEOUT: Duration = Duration::from_secs(120);

/// The release is either an Inno Setup or an NSIS program, and each ignores
/// the other's switches.  Without them a message box would sit for ever over
/// an app that already closed.
const SETUP_FLAGS: &str = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /S /UPDATE";

fn log(message: &str) {
    println!("rommarcade: update: {message}");
}

/// Fetch the release asset into `folder`; `progress` gets received and total.
pub fn download(
    asset: &Value,
    folder: &Path,
    progress: impl Fn(u64, u64),
) -> Result<PathBuf, String> {
    let url = asset["url"].as_str().unwrap_or("");
    if url.is_empty() {
        return Err("That release has no download link for this platform.".into());
    }
    // The name comes from the release page; only its last part may be used.
    let name = asset["name"].as_str().unwrap_or("");
    let name = name.rsplit(['/', '\\']).next().unwrap_or("");
    let name = if name.is_empty() || name == ".." {
        "rommarcade-update"
    } else {
        name
    };
    let target = folder.join(name);
    let partial = folder.join(format!("{name}.part"));
    let failed = |error: String| format!("The update download failed: {error}");
    fs::create_dir_all(folder).map_err(|error| failed(error.to_string()))?;
    let result = fetch(url, asset["size"].as_u64().unwrap_or(0), &partial, progress)
        .map_err(failed)
        .and_then(|(received, total)| {
            if received == 0 {
                Err("GitHub sent an empty file for that release.".into())
            } else if total != 0 && received != total {
                Err(format!(
                    "The download stopped after {received} of {total} bytes. Try again when the network settles."
                ))
            } else {
                verify_file_sha256(&partial, asset["digest"].as_str().unwrap_or(""))
            }
        })
        .and_then(|()| {
            fs::rename(&partial, &target).map_err(|error| failed(error.to_string()))
        });
    if result.is_err() {
        let _ = fs::remove_file(&partial);
    }
    result.map(|()| target)
}

fn fetch(
    url: &str,
    size: u64,
    partial: &Path,
    progress: impl Fn(u64, u64),
) -> Result<(u64, u64), String> {
    // A blocking client's own timeout bounds each wait, not the download.
    let mut response = crate::domain::tls::roots(reqwest::blocking::Client::builder())
        .user_agent(USER_AGENT)
        .timeout(Duration::from_secs(60))
        .build()
        .and_then(|client| {
            client
                .get(url)
                .header("Accept", "application/octet-stream")
                .send()
        })
        .and_then(|response| response.error_for_status())
        .map_err(|error| error.without_url().to_string())?;
    let total = response.content_length().unwrap_or(size);
    let mut file = File::create(partial).map_err(|error| error.to_string())?;
    let mut chunk = vec![0; 256 * 1024];
    let mut received = 0;
    loop {
        let read = response
            .read(&mut chunk)
            .map_err(|error| error.to_string())?;
        if read == 0 {
            return Ok((received, total));
        }
        file.write_all(&chunk[..read])
            .map_err(|error| error.to_string())?;
        received += read as u64;
        progress(received, total);
    }
}

// -- AppImage ---------------------------------------------------------------

/// What CPU an ELF header names: `None` for a file that is not an ELF.
fn elf_machine(header: &[u8]) -> Option<Result<&'static str, String>> {
    if !header.starts_with(b"\x7fELF") {
        return None;
    }
    let Some(field) = header.get(18..20) else {
        return Some(Err("a header that stops early".into()));
    };
    let field = if header[5] == 2 {
        u16::from_be_bytes([field[0], field[1]])
    } else {
        u16::from_le_bytes([field[0], field[1]])
    };
    Some(match field {
        0x03 => Ok("x86_32"),
        0x28 => Ok("arm32"),
        0x3E => Ok("x86_64"),
        0xB7 => Ok("arm64"),
        other => Err(format!("an unknown machine (ELF 0x{other:04x})")),
    })
}

/// Refuse a binary for another CPU with a sentence, before it is run.
fn require_arch(path: &Path, machine: &str) -> Result<(), String> {
    let mut header = Vec::new();
    File::open(path)
        .and_then(|file| file.take(20).read_to_end(&mut header))
        .map_err(|error| {
            format!("The downloaded AppImage could not be read ({error}), so RomMArcade was left unchanged.")
        })?;
    let theirs = match elf_machine(&header) {
        // Not an ELF: running it is the test that settles it.
        None => return Ok(()),
        Some(Ok(claimed)) if claimed == machine => return Ok(()),
        Some(Ok(claimed)) => claimed.to_string(),
        Some(Err(reason)) => reason,
    };
    Err(format!(
        "The downloaded AppImage is built for {theirs} and this machine is {machine}, so RomMArcade was left unchanged. Download the build for this machine from the release page."
    ))
}

/// Run the new AppImage once and require it to name its version: this install
/// replaces the only working copy, so a file that cannot start must not.
fn verify_runs(staged: &Path) -> Result<(), String> {
    let refused = |detail: String| {
        format!("The downloaded AppImage would not start on this machine, so RomMArcade was left unchanged ({detail}).")
    };
    let io = |error: std::io::Error| refused(error.to_string());
    // The runtime unpacks itself into TMPDIR; keep that away from the install.
    let temp = std::env::temp_dir().join(format!("rommarcade-verify-{}", uuid::Uuid::new_v4()));
    fs::create_dir_all(&temp).map_err(io)?;
    let output = temp.join("stdout");
    let result = File::create(&output).and_then(|stdout| {
        let mut command = Command::new(staged);
        command
            .arg("--version")
            .env_clear()
            .envs(
                ["PATH", "HOME", "LANG"]
                    .into_iter()
                    .filter_map(|name| std::env::var_os(name).map(|value| (name, value))),
            )
            // Works on a machine without FUSE too.
            .env("APPIMAGE_EXTRACT_AND_RUN", "1")
            .env("TMPDIR", &temp)
            .stdin(Stdio::null())
            .stdout(stdout)
            .stderr(Stdio::null());
        let started = Instant::now();
        let mut child = loop {
            match command.spawn() {
                // Another thread's child can hold the file we just wrote open
                // for an instant.
                Err(error)
                    if error.kind() == std::io::ErrorKind::ExecutableFileBusy
                        && started.elapsed() < Duration::from_secs(5) =>
                {
                    std::thread::sleep(Duration::from_millis(20));
                }
                spawned => break spawned?,
            }
        };
        loop {
            if let Some(status) = child.try_wait()? {
                return Ok(Some(status));
            }
            if started.elapsed() > VERIFY_TIMEOUT {
                child.kill()?;
                child.wait()?;
                return Ok(None);
            }
            std::thread::sleep(Duration::from_millis(50));
        }
    });
    let printed = fs::read(&output).unwrap_or_default();
    let _ = fs::remove_dir_all(&temp);
    let printed = String::from_utf8_lossy(&printed);
    let first: String = printed
        .lines()
        .next()
        .unwrap_or("")
        .chars()
        .take(120)
        .collect();
    match result.map_err(io)? {
        None => Err(refused("it did not answer in time".into())),
        // A wrapper can exit cleanly and print nothing.
        Some(status) if status.success() && first.starts_with("RomMArcade ") => {
            log(&format!("the new AppImage runs: {first}"));
            Ok(())
        }
        Some(status) => Err(refused(format!(
            "{status}: {}",
            if first.is_empty() {
                "no output"
            } else {
                &first
            }
        ))),
    }
}

fn beside(path: &Path, suffix: &str) -> PathBuf {
    let mut name = path.as_os_str().to_owned();
    name.push(suffix);
    PathBuf::from(name)
}

/// Replace the running AppImage, keeping exactly one copy to go back to.  The
/// file keeps its name, even one with a version in it: menu entries and
/// shortcuts this app cannot find point at it.
pub fn install_appimage(target: &Path, downloaded: &Path, current: &str) -> Result<(), String> {
    let staged = beside(target, &format!(".new-{}", std::process::id()));
    let result = stage_appimage(&staged, downloaded).and_then(|()| swap(target, &staged, current));
    let _ = fs::remove_file(&staged);
    result
}

fn stage_appimage(staged: &Path, downloaded: &Path) -> Result<(), String> {
    fs::copy(downloaded, staged)
        .map_err(|error| format!("The update could not be written: {error}"))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(staged, fs::Permissions::from_mode(0o755))
            .map_err(|error| format!("The update could not be made executable: {error}"))?;
    }
    require_arch(staged, &machine_arch(None))?;
    verify_runs(staged)
}

fn swap(target: &Path, staged: &Path, current: &str) -> Result<(), String> {
    let failed = |error: std::io::Error| {
        format!("The AppImage could not be replaced, so RomMArcade was left unchanged: {error}")
    };
    let stamp = super::deeplink::local_stamp().replace([' ', ':'], "-");
    let backup = beside(target, &format!(".old-{current}-{stamp}"));
    let old = previous_copies(target);
    fs::rename(target, &backup).map_err(failed)?;
    if let Err(error) = fs::rename(staged, target) {
        let _ = fs::rename(&backup, target);
        return Err(failed(error));
    }
    for path in old {
        if path != backup {
            let _ = fs::remove_file(path);
        }
    }
    Ok(())
}

/// The `.old-` files earlier updates left; each is a whole AppImage.
fn previous_copies(target: &Path) -> Vec<PathBuf> {
    let (Some(folder), Some(name)) = (target.parent(), target.file_name()) else {
        return Vec::new();
    };
    let prefix = format!("{}.old-", name.to_string_lossy());
    fs::read_dir(folder)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|entry| entry.file_name().to_string_lossy().starts_with(&prefix))
        .map(|entry| entry.path())
        .collect()
}

/// The value a variable has outside this AppImage: the new copy must not load
/// libraries from the mount of the one it replaced.
fn outside_appdir(value: &str, appdir: &str) -> Option<String> {
    if appdir.is_empty() || !value.contains(appdir) {
        return Some(value.to_string());
    }
    let kept: Vec<&str> = value
        .split(':')
        .filter(|part| !part.is_empty() && !part.contains(appdir))
        .collect();
    (!kept.is_empty()).then(|| kept.join(":"))
}

/// Start `target` as soon as this process is gone.
pub fn relaunch_after_exit(target: &Path) -> Result<(), String> {
    const WAIT: &str = r#"while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; shift; exec "$@""#;
    let appdir = std::env::var("APPDIR").unwrap_or_default();
    let mut command = Command::new("/bin/sh");
    command
        .args(["-c", WAIT, "rommarcade-update"])
        .arg(std::process::id().to_string())
        .arg(target)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    for (name, value) in std::env::vars_os() {
        // A value that is not text cannot name the mount; it is inherited.
        let Some(value) = value.to_str() else {
            continue;
        };
        let own = ["APPDIR", "APPIMAGE", "ARGV0", "OWD", "LD_LIBRARY_PATH"];
        match outside_appdir(value, &appdir).filter(|_| !own.iter().any(|own| name == *own)) {
            Some(value) => command.env(name, value),
            None => command.env_remove(name),
        };
    }
    #[cfg(unix)]
    {
        // Closing the terminal RomMArcade was started from must not reach it.
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    if let Some(folder) = target.parent() {
        command.current_dir(folder);
    }
    command
        .spawn()
        .map(|_| log(&format!("restarting into {}", target.display())))
        .map_err(|error| {
            format!("The update is installed, but RomMArcade could not restart itself: {error}. Open it again to run the new version.")
        })
}

// -- Windows ----------------------------------------------------------------

/// A failed setup is only known after the restart: its helper leaves a file,
/// which is read and removed once.
pub fn take_failed_update(folder: &Path, current: &str) -> Value {
    let path = folder.join(RESULT_NAME);
    let text = fs::read_to_string(&path);
    let _ = fs::remove_file(&path);
    let Some(result) = text
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
    else {
        return Value::Null;
    };
    let from = result["from"].as_str().unwrap_or("");
    let to = result["to"].as_str().unwrap_or("");
    // Still the version that started the update, so it did not land, whatever
    // the setup answered.
    if from.is_empty() || current != from || current == to {
        return Value::Null;
    }
    let log = folder.join(LOG_NAME);
    json!({
        "from": from,
        "to": to,
        "exit": result["exit"].as_i64(),
        "log": log.to_string_lossy(),
        "log_exists": log.is_file(),
    })
}

/// Downloaded setups outlive the restart; drop all but the one to keep (the
/// newest when none is named).
pub fn prune_setups(folder: &Path, keep: Option<&Path>) {
    let mut setups = Vec::new();
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        let name = entry.file_name().to_string_lossy().to_lowercase();
        // Android closes the app during an update, so its APK is still here.
        if name.starts_with("rommarcade-") && (name.ends_with(".part") || name.ends_with(".apk")) {
            let _ = fs::remove_file(entry.path());
        } else if name.ends_with(".exe") {
            let modified = entry.metadata().and_then(|meta| meta.modified()).ok();
            setups.push((modified, entry.path()));
        }
    }
    setups.sort();
    let newest = setups.last().map(|(_, path)| path.clone());
    let keep = keep.map(Path::to_path_buf).or(newest);
    for (_, path) in setups {
        if Some(&path) != keep.as_ref() {
            let _ = fs::remove_file(path);
        }
    }
}

/// The helper: wait until this process is gone and its files are free, run the
/// setup, note how it ended, and open RomMArcade again whatever it answered.
/// After half a minute the setup starts anyway, and closes the app itself.
fn setup_script(pid: u32, setup: &Path, exe: &Path, from: &str, to: &str, folder: &Path) -> String {
    let quote = |path: &Path| format!("\"{}\"", path.to_string_lossy().replace('%', "%%"));
    let versions = json!({"from": from, "to": to}).to_string();
    [
        "@echo off".to_string(),
        "rem Written by RomMArcade: finish the silent update, then reopen the app.".to_string(),
        // Full paths: another `find` can come first in PATH.
        "set \"sys=%SystemRoot%\\System32\"".to_string(),
        "set tries=0".to_string(),
        ":wait".to_string(),
        format!("\"%sys%\\tasklist.exe\" /FI \"PID eq {pid}\" /NH /FO CSV 2>nul | \"%sys%\\find.exe\" \"{pid}\" >nul || goto gone"),
        "set /a tries+=1".to_string(),
        "if %tries% geq 30 goto gone".to_string(),
        "\"%sys%\\ping.exe\" -n 2 127.0.0.1 >nul".to_string(),
        "goto wait".to_string(),
        ":gone".to_string(),
        // For the paths below.  Not above: cmd can lose its place in a loop.
        "chcp 65001 >nul".to_string(),
        format!(
            "{} {SETUP_FLAGS} /LOG={}",
            quote(setup),
            quote(&folder.join(LOG_NAME))
        ),
        "set \"rc=%ERRORLEVEL%\"".to_string(),
        format!(
            ">{} echo {},\"exit\":%rc%}}",
            quote(&folder.join(RESULT_NAME)),
            versions.trim_end_matches('}')
        ),
        format!("start \"\" {}", quote(exe)),
        "del \"%~f0\" >nul 2>&1".to_string(),
        String::new(),
    ]
    .join("\r\n")
}

pub fn install_windows(setup: &Path, from: &str, to: &str) -> Result<(), String> {
    let failed = |error: std::io::Error| format!("The setup program could not be started: {error}");
    let folder = std::env::temp_dir();
    let exe = std::env::current_exe().map_err(failed)?;
    let pid = std::process::id();
    let script = folder.join(format!("rommarcade-update-{pid}.cmd"));
    let text = setup_script(pid, setup, &exe, from, to, &folder);
    fs::write(&script, text).map_err(failed)?;
    run_script(&script).map(|_| ()).map_err(failed)
}

fn run_script(script: &Path) -> std::io::Result<std::process::Child> {
    let mut command = Command::new("cmd");
    command.arg("/c").arg(script);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    command.spawn()
}

/// Android asks the player once whether RomMArcade may install apps.
pub fn android_may_install() -> Result<(), String> {
    #[cfg(target_os = "android")]
    {
        crate::android::may_install()
    }
    #[cfg(not(target_os = "android"))]
    Ok(())
}

/// Hand `file`, the APK of `package`, to Android's package installer and wait
/// for its answer.  No package means RomMArcade itself.
pub fn install_android(file: &Path, package: &str) -> Result<(), String> {
    #[cfg(target_os = "android")]
    {
        crate::android::install_apk(file, package)
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = (file, package);
        Err("Only the Android app installs an APK.".into())
    }
}

pub fn install_macos(package: &Path) -> Result<(), String> {
    Command::new("open")
        .arg(package)
        .spawn()
        .map(|_| ())
        .map_err(|error| format!("The installer could not be opened: {error}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("rma-install-{name}-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn names(dir: &Path) -> Vec<String> {
        let mut names: Vec<String> = fs::read_dir(dir)
            .unwrap()
            .flatten()
            .map(|entry| entry.file_name().to_string_lossy().into_owned())
            .collect();
        names.sort();
        names
    }

    #[cfg(unix)]
    #[test]
    fn a_working_appimage_replaces_the_target_and_keeps_one_rollback() {
        let dir = temp("swap");
        let target = dir.join("RomMArcade.AppImage");
        fs::write(&target, "old").unwrap();
        fs::write(dir.join("RomMArcade.AppImage.old-1"), "older").unwrap();
        let new = dir.join("download");
        let script =
            "#!/bin/sh\n[ -n \"$APPIMAGE_EXTRACT_AND_RUN\" ] && echo \"RomMArcade 9.9 $1\"\n";
        fs::write(&new, script).unwrap();
        install_appimage(&target, &new, "9.8").unwrap();
        assert_eq!(fs::read_to_string(&target).unwrap(), script);
        let left = names(&dir);
        assert_eq!(left.len(), 3, "{left:?}");
        let backup = left.iter().find(|name| name.contains(".old-9.8-")).unwrap();
        assert_eq!(fs::read_to_string(dir.join(backup)).unwrap(), "old");
    }

    #[cfg(unix)]
    #[test]
    fn an_appimage_that_does_not_name_itself_changes_nothing() {
        let dir = temp("refuse");
        let target = dir.join("RomMArcade.AppImage");
        let new = dir.join("download");
        let foreign = [&b"\x7fELF\x02\x01"[..], &[0; 12], &[0x03, 0x00]].concat();
        let cases: [(&[u8], &str); 4] = [
            (b"#!/bin/sh\necho Something else\n", "Something else"),
            (b"#!/bin/sh\nexit 0\n", "no output"),
            (b"#!/bin/sh\necho RomMArcade 1; exit 3\n", "exit status: 3"),
            (&foreign, "built for x86_32"),
        ];
        for (bytes, reason) in cases {
            fs::write(&target, "old").unwrap();
            fs::write(&new, bytes).unwrap();
            let error = install_appimage(&target, &new, "9.8").unwrap_err();
            assert!(error.contains(reason), "{error}");
            assert!(error.contains("left unchanged"), "{error}");
            assert_eq!(names(&dir), ["RomMArcade.AppImage", "download"]);
            assert_eq!(fs::read_to_string(&target).unwrap(), "old");
        }
    }

    #[test]
    fn the_new_copy_starts_without_this_ones_library_paths() {
        assert_eq!(
            outside_appdir("/usr/lib", "/tmp/.mount"),
            Some("/usr/lib".into())
        );
        assert_eq!(
            outside_appdir("/tmp/.mount/usr/lib:/usr/lib:", "/tmp/.mount"),
            Some("/usr/lib".into())
        );
        assert_eq!(outside_appdir("/tmp/.mount/x", "/tmp/.mount"), None);
        assert_eq!(outside_appdir("anything", ""), Some("anything".into()));
    }

    #[test]
    fn a_failed_setup_is_reported_once_and_only_by_the_old_version() {
        let dir = temp("result");
        let write = |text: &str| fs::write(dir.join(RESULT_NAME), text).unwrap();
        write(r#"{"from":"1.0","to":"1.1","exit":5}"#);
        let failed = take_failed_update(&dir, "1.0");
        assert_eq!((&failed["to"], &failed["exit"]), (&json!("1.1"), &json!(5)));
        assert_eq!(failed["log_exists"], false);
        assert!(take_failed_update(&dir, "1.0").is_null(), "it was removed");
        write(r#"{"from":"1.0","to":"1.1","exit":5}"#);
        assert!(take_failed_update(&dir, "1.1").is_null());
        write("junk");
        assert!(take_failed_update(&dir, "1.0").is_null());
        assert!(names(&dir).is_empty());
    }

    #[test]
    fn the_windows_helper_waits_records_the_exit_code_and_reopens() {
        let (setup, exe) = (Path::new("a 100%.exe"), Path::new("R.exe"));
        let text = setup_script(4711, setup, exe, "1", "2", Path::new("T"));
        let at = |part: &str| text.find(part).unwrap_or_else(|| panic!("{part}: {text}"));
        let wait = at("/FI \"PID eq 4711\"");
        let setup = at("\r\n\"a 100%%.exe\" /VERYSILENT");
        let note = at(r#"echo {"from":"1","to":"2","exit":%rc%}"#);
        assert!(wait < setup && setup < note && note < at("start \"\" \"R.exe\""));
    }

    /// The helper as Windows runs it, with a program that lasts some seconds
    /// as the app and one that ends at once as the setup.
    #[cfg(windows)]
    #[test]
    fn the_setup_starts_after_the_app_is_gone() {
        let dir = temp("helper");
        let mut app = Command::new("ping")
            .args(["-n", "6", "127.0.0.1"])
            .stdout(Stdio::null())
            .spawn()
            .unwrap();
        let program = Path::new(r"C:\Windows\System32\whoami.exe");
        let script = dir.join("helper.cmd");
        let text = setup_script(app.id(), program, program, "1", "2", &dir);
        fs::write(&script, text).unwrap();
        let started = Instant::now();
        let mut helper = run_script(&script).unwrap();
        while !dir.join(RESULT_NAME).exists() {
            assert!(started.elapsed() < Duration::from_secs(60));
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(app.try_wait().unwrap().is_some(), "the app still ran");
        let waited = started.elapsed();
        assert!(waited < Duration::from_secs(20), "{waited:?}");
        helper.wait().unwrap();
    }

    #[test]
    fn old_setups_go_and_the_kept_one_stays() {
        let dir = temp("prune");
        for name in [
            "RomMArcade-1-setup.exe",
            "RomMArcade-2-setup.exe",
            "RomMArcade-3.exe.part",
        ] {
            fs::write(dir.join(name), "x").unwrap();
        }
        prune_setups(&dir, Some(&dir.join("RomMArcade-1-setup.exe")));
        assert_eq!(names(&dir), ["RomMArcade-1-setup.exe"]);
        prune_setups(&dir, None);
        assert_eq!(names(&dir), ["RomMArcade-1-setup.exe"]);
    }
}
