//! Installing an emulator from its own APK, on Android.
//!
//! A phone opens the emulator's download page in its browser.  A TV has no
//! browser, so the app downloads the build EmuLibrary names for this processor
//! and hands it to Android's package installer.  It runs as a job with the
//! shape of EmuLibrary's own, so a page follows both the same way.

use std::sync::{Arc, Mutex, PoisonError};

use serde_json::{json, Value};

use super::core::{CommandError, CoreState};
use crate::domain::emulator_updates::latest_release;
use crate::domain::update_install;

const PREFIX: &str = "apk_";
/// Finished jobs kept for a page that asks late.
const KEPT: usize = 20;

#[derive(Default)]
pub struct ApkJobs(Mutex<Vec<Value>>);

impl ApkJobs {
    fn with<T>(&self, act: impl FnOnce(&mut Vec<Value>) -> T) -> T {
        act(&mut self.0.lock().unwrap_or_else(PoisonError::into_inner))
    }

    /// The job, when it is one of these.
    pub fn get(&self, id: &str) -> Option<Value> {
        if !id.starts_with(PREFIX) {
            return None;
        }
        self.with(|jobs| jobs.iter().find(|job| job["id"] == id).cloned())
    }

    /// A new job for `emulator`, or the one that is already installing it.
    fn begin(&self, emulator: &str) -> (Value, bool) {
        self.with(|jobs| {
            let going = |job: &&Value| job["emulator"] == emulator && job["state"] == "running";
            if let Some(job) = jobs.iter().find(going) {
                return (job.clone(), false);
            }
            let job = json!({
                "id": format!("{PREFIX}{}", uuid::Uuid::new_v4().simple()), "emulator": emulator,
                "action": "install", "state": "running", "phase": "download", "progress": 0,
                "message": "Finding the download", "dry_run": false,
            });
            jobs.push(job.clone());
            let extra = jobs.len().saturating_sub(KEPT);
            jobs.drain(..extra);
            (job, true)
        })
    }

    fn update(&self, id: &str, fields: Value) {
        self.with(|jobs| {
            let Some(job) = jobs.iter_mut().find(|job| job["id"] == id) else {
                return;
            };
            for (key, value) in fields.as_object().into_iter().flatten() {
                job[key] = value.clone();
            }
        });
    }
}

/// The APK of the install method the page asked for: EmuLibrary puts the one
/// for this processor on the method.  `None` when the method has none, and
/// EmuLibrary answers for it.
pub fn apk_of(answer: &Value, emulator: &str, method: &str) -> Option<Value> {
    let rows = answer["emulators"].as_array()?;
    let row = rows.iter().find(|row| row["id"] == emulator)?;
    let methods = row["install_methods"].as_array()?;
    let method = methods.iter().find(|entry| entry["id"] == method)?;
    let apk = &method["apk"];
    (method["applicable"] == true && apk.is_object()).then(|| apk.clone())
}

/// Where to download it, in the form `update_install::download` takes.  A build
/// on GitHub is looked up in the project's newest release; any other has its
/// address and checksum in the catalogue.
fn asset_of(
    apk: &Value,
    release: impl FnOnce(&str) -> Result<Value, String>,
) -> Result<Value, String> {
    let package = apk["package"].as_str().unwrap_or("app");
    if let Some(url) = apk["url"].as_str() {
        return Ok(json!({
            "url": url, "name": format!("{package}.apk"),
            "digest": apk["sha256"], "size": apk["size_bytes"],
        }));
    }
    let (repo, pattern) = (
        apk["repo"].as_str().unwrap_or(""),
        apk["asset"].as_str().unwrap_or(""),
    );
    let wanted = regex::Regex::new(&format!("^(?:{pattern})$"))
        .map_err(|error| format!("EmuLibrary names no usable download for this app: {error}"))?;
    let release = release(repo)?;
    let found = release["assets"]
        .as_array()
        .into_iter()
        .flatten()
        .find(|asset| {
            asset["name"]
                .as_str()
                .is_some_and(|name| wanted.is_match(name))
        });
    let Some(asset) = found else {
        return Err(format!(
            "The newest release of {repo} has no build for this device."
        ));
    };
    // Without a checksum nothing says the file is the one the project made.
    if !asset["digest"]
        .as_str()
        .is_some_and(|digest| digest.starts_with("sha256:"))
    {
        return Err(format!(
            "GitHub lists no checksum for {repo}'s build, so it was not downloaded."
        ));
    }
    Ok(json!({
        "url": asset["browser_download_url"], "name": format!("{package}.apk"),
        "digest": asset["digest"], "size": asset["size"],
    }))
}

fn newest(repo: &str) -> Result<Value, String> {
    latest_release(repo, false).map_err(|(code, detail)| match code.as_str() {
        "rate_limited" => {
            "GitHub answers no more questions from this network for now. Try again in an hour."
                .to_string()
        }
        "no_release" => format!("{repo} has no release to download."),
        _ => format!("GitHub did not answer: {detail}"),
    })
}

fn run(core: &CoreState, id: &str, apk: &Value) -> Result<(), String> {
    let jobs = &core.emulation.apks;
    // Asked before the download, which would otherwise be for nothing.
    update_install::android_may_install()?;
    let asset = asset_of(apk, newest)?;
    jobs.update(id, json!({"message": "Downloading"}));
    let folder = crate::domain::paths::data_dir().join("apks");
    let file = update_install::download(&asset, &folder, |received, total| {
        // The last step is Android's question, which has no progress.
        let progress = received.saturating_mul(95) / total.max(1);
        jobs.update(id, json!({"progress": progress.min(95)}));
    })?;
    jobs.update(
        id,
        json!({"phase": "install", "progress": 96, "message": "Waiting for Android's question"}),
    );
    let package = apk["package"].as_str().unwrap_or("");
    let result = update_install::install_android(&file, package);
    let _ = std::fs::remove_file(&file);
    result
}

/// Start the install and answer its job at once.
pub fn start(core: &Arc<CoreState>, emulator: &str, apk: Value) -> Result<Value, CommandError> {
    let (job, new) = core.emulation.apks.begin(emulator);
    if !new {
        return Ok(job);
    }
    let id = job["id"].as_str().unwrap_or("").to_string();
    let core = core.clone();
    std::thread::spawn(move || {
        let end = match run(&core, &id, &apk) {
            Ok(()) => json!({"state": "succeeded", "progress": 100, "message": "Installed"}),
            Err(error) => {
                println!("rommarcade: apk: {error}");
                json!({"state": "failed", "message": error, "error": error})
            }
        };
        // The list is read again before the page hears that the job ended.
        core.emulation.changed();
        core.emulation.apks.update(&id, end);
    });
    Ok(job)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn answer() -> Value {
        json!({"emulators": [
            {"id": "flycast", "install_methods": [
                {"id": "android", "applicable": true, "apk": null},
                {"id": "android-github", "applicable": true, "apk": {"package": "com.flycast.emulator"}},
                {"id": "elsewhere", "applicable": false, "apk": {"package": "x"}},
            ]},
        ]})
    }

    #[test]
    fn only_a_method_with_an_apk_for_this_device_is_installed_from_one() {
        let apk = |emulator, method| apk_of(&answer(), emulator, method);
        assert_eq!(
            apk("flycast", "android-github").unwrap()["package"],
            "com.flycast.emulator"
        );
        assert!(apk("flycast", "android").is_none());
        assert!(apk("flycast", "elsewhere").is_none());
        assert!(apk("flycast", "").is_none() && apk("nope", "android").is_none());
    }

    #[test]
    fn a_pinned_download_keeps_its_checksum() {
        let apk = json!({"package": "org.ppsspp.ppsspp", "url": "https://x/ppsspp.apk", "sha256": "ab", "size_bytes": 7});
        let asset = asset_of(&apk, |_| panic!("no release is read")).unwrap();
        assert_eq!(
            asset,
            json!({"url": "https://x/ppsspp.apk", "name": "org.ppsspp.ppsspp.apk", "digest": "ab", "size": 7})
        );
    }

    #[test]
    fn a_build_on_github_needs_its_whole_name_and_a_checksum() {
        let apk = json!({"package": "com.flycast.emulator", "repo": "flyinghead/flycast", "asset": r"flycast-[0-9.]+\.apk"});
        let release = |assets: Value| move |_: &str| Ok(json!({"assets": assets}));
        let named = |name: &str, digest: &str| {
            json!([
                {"name": format!("{name}.idsig"), "browser_download_url": "https://x/no", "digest": "sha256:1"},
                {"name": name, "browser_download_url": "https://x/yes", "digest": digest, "size": 9},
            ])
        };
        let good = asset_of(&apk, release(named("flycast-2.5.apk", "sha256:2"))).unwrap();
        assert_eq!(
            (&good["url"], &good["digest"]),
            (&json!("https://x/yes"), &json!("sha256:2"))
        );
        let error = |assets| asset_of(&apk, release(assets)).unwrap_err();
        assert!(error(named("flycast-2.5.apk", "")).contains("no checksum"));
        assert!(error(named("flycast-2.5.ipa", "sha256:2")).contains("no build for this device"));
        let offline = asset_of(&apk, |_| Err("offline".to_string())).unwrap_err();
        assert_eq!(offline, "offline");
    }

    #[test]
    fn a_second_press_follows_the_install_that_runs() {
        let jobs = ApkJobs::default();
        let (first, new) = jobs.begin("ppsspp");
        assert!(new);
        let id = first["id"].as_str().unwrap();
        assert_eq!(jobs.begin("ppsspp"), (first.clone(), false));
        assert!(jobs.begin("flycast").1);
        jobs.update(id, json!({"state": "failed", "error": "no space"}));
        assert_eq!(jobs.get(id).unwrap()["error"], "no space");
        assert!(jobs.begin("ppsspp").1);
        assert!(jobs.get("job_1").is_none());
        for number in 0..30 {
            jobs.begin(&number.to_string());
        }
        assert!(jobs.get(id).is_none());
    }
}
