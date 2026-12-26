//! The operator lock: the PIN, the attempt ladder and the operator session.
//!
//! A port of `rommarcade/kiosk.py` and the `kiosk_*` methods of
//! `rommarcade/server.py`.  It is a lock against the person holding the
//! joystick on a cabinet, not against someone with the config file on disk.
//!
//! The Tauri window is the only client, so the session is one deadline in
//! memory rather than a table of cookies: a reload keeps the unlock and a
//! restart of the app re-locks.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use serde_json::{json, Map, Value};

use crate::domain::config::{py_string, truthy, ConfigError, ConfigStore};

pub const PIN_LENGTH: usize = 4;
const SCRYPT_LOG_N: u8 = 14;
const SCRYPT_R: u32 = 8;
const SCRYPT_P: u32 = 1;
const DKLEN: usize = 32;

/// Free tries before the first wait, then the ladder in seconds.
const BACKOFF_SECONDS: [i64; 7] = [0, 0, 0, 30, 120, 600, 1800];
const MAX_BACKOFF: i64 = BACKOFF_SECONDS[BACKOFF_SECONDS.len() - 1];
const MAX_ATTEMPTS: i64 = 3;

const LOCKED_SENTENCE: &str =
    "Big Picture is locked. Enter the PIN in Settings → Big Picture, then try again.";
const PIN_SHAPE_SENTENCE: &str = "A kiosk PIN is four digits.";

/// A refusal with the status and extra fields the Python route answered.
#[derive(Debug)]
pub struct LockError {
    pub status: u16,
    pub message: String,
    pub extra: Map<String, Value>,
}

impl LockError {
    fn new(status: u16, message: impl Into<String>, extra: Value) -> Self {
        LockError {
            status,
            message: message.into(),
            extra: extra.as_object().cloned().unwrap_or_default(),
        }
    }

    pub fn locked() -> Self {
        Self::new(403, LOCKED_SENTENCE, json!({"kiosk": true}))
    }
}

impl From<ConfigError> for LockError {
    fn from(error: ConfigError) -> Self {
        Self::new(400, error.0, json!({}))
    }
}

/// A wait, rounded up and spoken: "30 seconds", "1 minute", "2 minutes".
fn human_wait(seconds: i64) -> String {
    let plural = |count: i64, unit: &str| {
        let ending = if count == 1 { "" } else { "s" };
        format!("{count} {unit}{ending}")
    };
    if seconds < 60 {
        plural(seconds, "second")
    } else {
        plural((seconds + 59) / 60, "minute")
    }
}

fn refusal_sentence(attempts_left: Option<i64>, retry_after: i64) -> String {
    if retry_after <= 0 {
        let left = attempts_left.unwrap_or(0).max(0);
        let noun = if left == 1 { "try" } else { "tries" };
        return format!("Wrong PIN. {left} {noun} left.");
    }
    let wait = human_wait(retry_after);
    match attempts_left {
        None => format!("Too many tries. Wait {wait} before trying again."),
        Some(_) => format!("Wrong PIN. Wait {wait} before trying again."),
    }
}

fn backoff_seconds(failed_attempts: i64) -> i64 {
    let top = BACKOFF_SECONDS.len() as i64 - 1;
    BACKOFF_SECONDS[failed_attempts.clamp(0, top) as usize]
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn unhex(text: &str) -> Option<Vec<u8>> {
    if !text.len().is_multiple_of(2) || !text.is_ascii() {
        return None;
    }
    (0..text.len())
        .step_by(2)
        .map(|at| u8::from_str_radix(&text[at..at + 2], 16).ok())
        .collect()
}

fn digest(pin: &str, salt: &[u8]) -> Option<[u8; DKLEN]> {
    let params = scrypt::Params::new(SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P, DKLEN).ok()?;
    let mut out = [0u8; DKLEN];
    scrypt::scrypt(pin.as_bytes(), salt, &params, &mut out).ok()?;
    Some(out)
}

/// `str(value or "")`, the way the Python routes read a PIN from the body.
fn pin_text(value: &Value) -> String {
    if truthy(value) {
        py_string(value)
    } else {
        String::new()
    }
}

fn valid_pin(pin: &str) -> bool {
    pin.len() == PIN_LENGTH && pin.bytes().all(|byte| byte.is_ascii_digit())
}

/// A fresh salt and the PIN's hash, both hex, as the config file stores them.
fn hash_pin(pin: &str) -> Result<(String, String), ConfigError> {
    let failed = || ConfigError("The kiosk PIN could not be stored.".to_string());
    let mut salt = [0u8; 16];
    getrandom::fill(&mut salt).map_err(|_| failed())?;
    let hash = digest(pin, &salt).ok_or_else(failed)?;
    Ok((hex(&salt), hex(&hash)))
}

fn pin_matches(pin: &str, salt_hex: &str, hash_hex: &str) -> bool {
    if salt_hex.is_empty() || hash_hex.is_empty() {
        return false;
    }
    let (Some(salt), Some(stored)) = (unhex(salt_hex), unhex(hash_hex)) else {
        return false;
    };
    let Some(candidate) = digest(pin, &salt) else {
        return false;
    };
    // Every byte is compared, so the time does not say how many matched.
    stored.len() == candidate.len()
        && stored
            .iter()
            .zip(candidate)
            .fold(0u8, |seen, (a, b)| seen | (a ^ b))
            == 0
}

fn wall_clock() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|since| since.as_secs_f64())
        .unwrap_or(0.0)
}

fn number(value: Option<&Value>) -> f64 {
    match value {
        Some(Value::Number(number)) => number.as_f64().unwrap_or(0.0),
        Some(Value::String(text)) => text.trim().parse().unwrap_or(0.0),
        Some(Value::Bool(true)) => 1.0,
        _ => 0.0,
    }
}

/// The `lock` section of the config file, read once per decision.
static FORCED: AtomicBool = AtomicBool::new(false);

/// `rommarcade kiosk`: the lock is on for this run, whatever is stored.
pub fn force() {
    FORCED.store(true, Ordering::Relaxed);
}

fn forced() -> bool {
    FORCED.load(Ordering::Relaxed)
}

struct LockConfig(Value);

impl LockConfig {
    fn read(config: &ConfigStore) -> Self {
        LockConfig(config.get().get("lock").cloned().unwrap_or(Value::Null))
    }

    fn text(&self, key: &str) -> &str {
        self.0.get(key).and_then(Value::as_str).unwrap_or("")
    }

    fn enabled(&self) -> bool {
        forced() || self.0.get("enabled").is_some_and(truthy)
    }

    fn has_pin(&self) -> bool {
        !self.text("pin_salt").is_empty() && !self.text("pin_hash").is_empty()
    }

    fn locked_until(&self) -> f64 {
        number(self.0.get("locked_until"))
    }

    fn failed_attempts(&self) -> i64 {
        number(self.0.get("failed_attempts")) as i64
    }

    fn unlock_minutes(&self) -> u64 {
        match number(self.0.get("unlock_minutes")) as i64 {
            0 => 10,
            minutes => minutes.clamp(1, 240) as u64,
        }
    }

    fn idle_seconds(&self) -> i64 {
        (number(self.0.get("idle_seconds")) as i64).clamp(0, 3600)
    }

    fn platforms(&self) -> Vec<String> {
        self.0
            .get("platforms")
            .and_then(Value::as_array)
            .map(|slugs| slugs.iter().map(py_string).collect())
            .unwrap_or_default()
    }

    fn status(&self) -> Map<String, Value> {
        let status = json!({
            "enabled": self.enabled(),
            "forced": forced(),
            "has_pin": self.has_pin(),
            "locked_until": self.locked_until(),
            "unlock_minutes": self.unlock_minutes(),
            "idle_seconds": self.idle_seconds(),
            "platforms": self.platforms(),
        });
        status.as_object().cloned().unwrap_or_default()
    }
}

/// The lock's status under both names, for one release (`_both_names`).
fn both_names(status: Map<String, Value>) -> Map<String, Value> {
    let mut out = Map::new();
    out.insert("lock".to_string(), Value::Object(status.clone()));
    out.insert("kiosk".to_string(), Value::Object(status));
    out
}

fn status_with_authorized(config: &ConfigStore, authorized: bool) -> Map<String, Value> {
    let mut status = LockConfig::read(config).status();
    status.insert("authorized".to_string(), json!(authorized));
    both_names(status)
}

struct Session {
    expires: Option<Instant>,
    /// The window the session was last held to, so a lowered setting is seen.
    minutes: Option<u64>,
}

/// The operator session and the PIN operations over the config file.
pub struct OperatorLock {
    session: Mutex<Session>,
    /// Held across a whole PIN check, so parallel guesses each count.
    ladder: Mutex<()>,
}

fn guard<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

impl Default for OperatorLock {
    fn default() -> Self {
        Self::new()
    }
}

impl OperatorLock {
    pub fn new() -> Self {
        OperatorLock {
            session: Mutex::new(Session {
                expires: None,
                minutes: None,
            }),
            ladder: Mutex::new(()),
        }
    }

    fn grant(&self, config: &LockConfig) -> Duration {
        let window = Duration::from_secs(config.unlock_minutes() * 60);
        let mut session = guard(&self.session);
        session.minutes = Some(config.unlock_minutes());
        session.expires = Some(Instant::now() + window);
        window
    }

    pub fn revoke(&self) {
        guard(&self.session).expires = None;
    }

    /// Is there a live session?  With `slide`, a live one starts its window
    /// again, in the same step, so a write racing with "lock" cannot bring the
    /// session back.  Lowering `unlock_minutes` is a tightening, so it ends the
    /// session instead of sliding it onto the shorter window (#291).
    fn session_live(&self, config: &LockConfig, slide: bool) -> bool {
        let minutes = config.unlock_minutes();
        let mut session = guard(&self.session);
        let lowered = session.minutes.is_some_and(|before| minutes < before);
        session.minutes = Some(minutes);
        if session.expires.is_none_or(|at| at <= Instant::now()) {
            return false;
        }
        if lowered {
            println!("rommarcade: kiosk: unlock window lowered; operator session ended");
            session.expires = None;
            return false;
        }
        if slide {
            session.expires = Some(Instant::now() + Duration::from_secs(minutes * 60));
        }
        true
    }

    /// Whether a person is present who unlocked this cabinet (`authorized`).
    pub fn authorized(&self, config: &ConfigStore) -> bool {
        let lock = LockConfig::read(config);
        lock.enabled() && self.session_live(&lock, false)
    }

    /// The one predicate every mutating command consults.  An allowed write
    /// slides the idle window.
    pub fn writes_allowed(&self, config: &ConfigStore) -> bool {
        self.allowed(config, true)
    }

    /// The same answer for a write nobody asked for just now: it does not
    /// slide the window.
    pub fn quiet_writes_allowed(&self, config: &ConfigStore) -> bool {
        self.allowed(config, false)
    }

    fn allowed(&self, config: &ConfigStore, slide: bool) -> bool {
        let lock = LockConfig::read(config);
        // A lock with no key cannot be enforced: refusing every write would
        // offer a remedy that does not exist.
        if !lock.enabled() || !lock.has_pin() {
            return true;
        }
        self.session_live(&lock, slide)
    }

    /// Check a PIN against the stored one, keeping the shared attempt ladder.
    fn verify(&self, config: &ConfigStore, pin: &Value) -> Result<(), LockError> {
        let _one_at_a_time = guard(&self.ladder);
        let lock = LockConfig::read(config);
        let mut remaining = lock.locked_until() - wall_clock();
        if remaining > MAX_BACKOFF as f64 {
            // Beyond the ladder's ceiling the stamp is a broken clock, not a
            // penalty.  Repair it, and keep the counter at the cap (#300).
            println!("rommarcade: kiosk: cleared a locked_until beyond the longest wait");
            let attempts = lock.failed_attempts().max(BACKOFF_SECONDS.len() as i64 - 1);
            config.update(&json!({"lock": {"locked_until": 0, "failed_attempts": attempts}}))?;
            remaining = 0.0;
        }
        if remaining > 0.0 {
            let wait = (remaining as i64 + 1).min(MAX_BACKOFF);
            return Err(LockError::new(
                429,
                refusal_sentence(None, wait),
                json!({"retry_after": wait}),
            ));
        }
        let lock = LockConfig::read(config);
        if pin_matches(&pin_text(pin), lock.text("pin_salt"), lock.text("pin_hash")) {
            config.update(&json!({"lock": {"failed_attempts": 0, "locked_until": 0}}))?;
            return Ok(());
        }
        let attempts = lock.failed_attempts() + 1;
        let wait = backoff_seconds(attempts);
        let until = if wait > 0 {
            wall_clock() + wait as f64
        } else {
            0.0
        };
        config.update(&json!({"lock": {"failed_attempts": attempts, "locked_until": until}}))?;
        println!("rommarcade: kiosk: wrong PIN ({attempts} in a row)");
        let left = (MAX_ATTEMPTS - attempts).max(0);
        let mut extra = json!({"attempts": attempts, "retry_after": wait});
        if left > 0 {
            extra["attempts_left"] = json!(left);
        }
        Err(LockError::new(
            401,
            refusal_sentence(Some(left), wait),
            extra,
        ))
    }

    /// The state under both names, each saying whether this window may write.
    pub fn both_states(&self, config: &ConfigStore) -> Map<String, Value> {
        status_with_authorized(config, self.authorized(config))
    }

    /// `GET /api/kiosk`
    pub fn status(&self, config: &ConfigStore) -> Value {
        let mut out = both_names(LockConfig::read(config).status());
        out.insert("authorized".to_string(), json!(self.authorized(config)));
        Value::Object(out)
    }

    /// `POST /api/kiosk/unlock`
    pub fn unlock(&self, config: &ConfigStore, pin: &Value) -> Result<Value, LockError> {
        // With no PIN there is nothing to check: the person is entitled to the
        // session they ask for (#333).
        if LockConfig::read(config).has_pin() {
            self.verify(config, pin)?;
            println!("rommarcade: kiosk: unlocked by PIN");
        }
        let window = self.grant(&LockConfig::read(config));
        let mut out = status_with_authorized(config, true);
        out.insert("expires_in".to_string(), json!(window.as_secs()));
        Ok(Value::Object(out))
    }

    /// `POST /api/kiosk/lock`
    pub fn relock(&self, config: &ConfigStore) -> Value {
        self.revoke();
        Value::Object(status_with_authorized(config, false))
    }

    /// `POST /api/kiosk/enable`: an existing PIN is confirmed, never replaced (#512).
    pub fn enable(&self, config: &ConfigStore, pin: &Value) -> Result<Value, LockError> {
        let text = pin_text(pin);
        if !valid_pin(&text) {
            return Err(ConfigError(PIN_SHAPE_SENTENCE.to_string()).into());
        }
        if LockConfig::read(config).has_pin() {
            self.verify(config, pin)?;
        } else {
            let (salt, hash) = hash_pin(&text)?;
            config.set_kiosk_secret(&salt, &hash)?;
        }
        config.update(&json!({"lock": {"enabled": true}}))?;
        if !LockConfig::read(config).has_pin() {
            return Err(ConfigError("The kiosk PIN could not be stored.".to_string()).into());
        }
        println!("rommarcade: kiosk: enabled");
        Ok(self.status_and_config(config))
    }

    /// `POST /api/kiosk/disable`
    pub fn disable(&self, config: &ConfigStore, pin: &Value) -> Result<Value, LockError> {
        if LockConfig::read(config).has_pin() {
            self.verify(config, pin)?;
        }
        config.update(&json!({"lock": {"enabled": false}}))?;
        self.revoke();
        println!("rommarcade: kiosk: disabled by PIN");
        Ok(self.status_and_config(config))
    }

    /// `POST /api/kiosk/pin`
    pub fn set_pin(
        &self,
        config: &ConfigStore,
        current: &Value,
        pin: &Value,
    ) -> Result<Value, LockError> {
        let text = pin_text(pin);
        if !valid_pin(&text) {
            return Err(ConfigError(PIN_SHAPE_SENTENCE.to_string()).into());
        }
        if LockConfig::read(config).has_pin() {
            self.verify(config, current)?;
        }
        let (salt, hash) = hash_pin(&text)?;
        config.set_kiosk_secret(&salt, &hash)?;
        println!("rommarcade: kiosk: PIN changed");
        Ok(Value::Object(both_names(LockConfig::read(config).status())))
    }

    fn status_and_config(&self, config: &ConfigStore) -> Value {
        let mut out = both_names(LockConfig::read(config).status());
        out.insert("config".to_string(), config.masked());
        Value::Object(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const PIN: &str = "4821";

    fn store(name: &str) -> ConfigStore {
        let dir =
            std::env::temp_dir().join(format!("rommarcade-lock-{}-{}", name, std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        ConfigStore::new(Some(dir.join("config.json")))
    }

    fn enabled(name: &str) -> (ConfigStore, OperatorLock) {
        let config = store(name);
        let lock = OperatorLock::new();
        let answer = lock.enable(&config, &json!(PIN)).unwrap();
        assert_eq!(answer["kiosk"]["enabled"], json!(true));
        assert_eq!(answer["lock"], answer["kiosk"]);
        (config, lock)
    }

    #[test]
    fn a_pin_hashed_by_python_still_opens_the_lock() {
        // rommarcade.kiosk._digest("4821", bytes(range(16))).hex()
        let salt = "000102030405060708090a0b0c0d0e0f";
        let hash = "562a0930ed08d206fa0babae19d6abde87b1a63915370f44504709c4de80d925";
        assert!(pin_matches(PIN, salt, hash));
        assert!(!pin_matches("4822", salt, hash));
        assert!(!pin_matches(PIN, "", hash));
        assert!(!pin_matches(PIN, "zz", hash));
        assert!(!pin_matches(PIN, salt, "é"));
    }

    #[test]
    fn waits_round_up_and_sentences_match_python() {
        assert_eq!(human_wait(1), "1 second");
        assert_eq!(human_wait(59), "59 seconds");
        assert_eq!(human_wait(60), "1 minute");
        assert_eq!(human_wait(61), "2 minutes");
        assert_eq!(refusal_sentence(Some(1), 0), "Wrong PIN. 1 try left.");
        assert_eq!(
            refusal_sentence(Some(0), 30),
            "Wrong PIN. Wait 30 seconds before trying again."
        );
        assert_eq!(
            refusal_sentence(None, 1800),
            "Too many tries. Wait 30 minutes before trying again."
        );
    }

    #[test]
    fn the_pin_is_stored_hashed_and_never_answered() {
        let (config, lock) = enabled("hashed");
        let stored = config.get()["lock"].clone();
        assert!(pin_matches(
            PIN,
            stored["pin_salt"].as_str().unwrap(),
            stored["pin_hash"].as_str().unwrap()
        ));
        let answer = lock.status(&config).to_string();
        assert!(!answer.contains("pin_hash") && !answer.contains("pin_salt"));
    }

    #[test]
    fn enable_wants_four_digits() {
        let config = store("digits");
        let lock = OperatorLock::new();
        for bad in [
            json!(""),
            json!("123"),
            json!("12345"),
            json!("abcd"),
            json!(null),
        ] {
            assert_eq!(lock.enable(&config, &bad).unwrap_err().status, 400);
        }
        assert_eq!(config.get()["lock"]["enabled"], json!(false));
    }

    #[test]
    fn writes_need_the_unlock_and_relocking_ends_it() {
        let (config, lock) = enabled("writes");
        assert!(!lock.writes_allowed(&config));
        assert_eq!(lock.status(&config)["authorized"], json!(false));
        let answer = lock.unlock(&config, &json!(PIN)).unwrap();
        assert_eq!(answer["lock"]["authorized"], json!(true));
        assert_eq!(answer["expires_in"], json!(600));
        assert!(lock.writes_allowed(&config));
        assert_eq!(lock.status(&config)["authorized"], json!(true));
        let answer = lock.relock(&config);
        assert_eq!(answer["kiosk"]["authorized"], json!(false));
        assert!(!lock.writes_allowed(&config));
    }

    #[test]
    fn no_lock_or_no_pin_refuses_nothing_and_reports_no_session() {
        let config = store("keyless");
        let lock = OperatorLock::new();
        assert!(lock.writes_allowed(&config));
        config.update(&json!({"lock": {"enabled": true}})).unwrap();
        assert!(lock.writes_allowed(&config));
        assert!(!lock.authorized(&config));
        // A home with no PIN still gets the session it asks for (#333).
        lock.unlock(&config, &json!("")).unwrap();
        assert!(lock.authorized(&config));
    }

    #[test]
    fn wrong_pins_climb_the_ladder_and_the_wait_outlives_a_right_one() {
        let (config, lock) = enabled("ladder");
        let wrong = || lock.unlock(&config, &json!("9999")).unwrap_err();
        let first = wrong();
        assert_eq!(first.status, 401);
        assert_eq!(first.message, "Wrong PIN. 2 tries left.");
        assert_eq!(first.extra["attempts"], json!(1));
        assert_eq!(first.extra["attempts_left"], json!(2));
        assert_eq!(first.extra["retry_after"], json!(0));
        wrong();
        let third = wrong();
        assert_eq!(third.status, 401);
        assert_eq!(third.extra["retry_after"], json!(30));
        assert!(!third.extra.contains_key("attempts_left"));
        assert_eq!(wrong().status, 429);
        let refused = OperatorLock::new()
            .unlock(&config, &json!(PIN))
            .unwrap_err();
        assert_eq!(refused.status, 429, "the wait survives a restart");
        assert!(refused.extra["retry_after"].as_i64().unwrap() >= 25);
    }

    #[test]
    fn a_stamp_beyond_the_longest_wait_is_repaired() {
        let (config, lock) = enabled("stamp");
        config
            .update(&json!({"lock": {"locked_until": wall_clock() + 9.0e7}}))
            .unwrap();
        let refused = lock.unlock(&config, &json!("9999")).unwrap_err();
        assert_eq!(refused.status, 401);
        assert_eq!(refused.extra["retry_after"], json!(1800));
        config
            .update(&json!({"lock": {"locked_until": 0}}))
            .unwrap();
        lock.unlock(&config, &json!(PIN)).unwrap();
        assert_eq!(config.get()["lock"]["failed_attempts"], json!(0));
    }

    #[test]
    fn enable_and_pin_change_confirm_the_existing_pin() {
        let (config, lock) = enabled("confirm");
        lock.disable(&config, &json!(PIN)).unwrap();
        let before = config.get()["lock"]["pin_hash"].clone();
        assert_eq!(
            lock.enable(&config, &json!("0000")).unwrap_err().status,
            401
        );
        assert_eq!(config.get()["lock"]["enabled"], json!(false));
        assert_eq!(config.get()["lock"]["pin_hash"], before);
        let refused = lock.set_pin(&config, &json!("0000"), &json!("1234"));
        assert_eq!(refused.unwrap_err().status, 401);
        lock.set_pin(&config, &json!(PIN), &json!("1234")).unwrap();
        lock.enable(&config, &json!("1234")).unwrap();
        assert!(!lock.writes_allowed(&config), "enabling is not an unlock");
    }

    #[test]
    fn disable_needs_the_pin() {
        let (config, lock) = enabled("disable");
        assert_eq!(
            lock.disable(&config, &json!("9999")).unwrap_err().status,
            401
        );
        assert!(!lock.writes_allowed(&config));
        let answer = lock.disable(&config, &json!(PIN)).unwrap();
        assert_eq!(answer["lock"]["enabled"], json!(false));
        assert!(answer["config"].is_object());
        assert!(lock.writes_allowed(&config));
    }

    #[test]
    fn lowering_the_window_ends_the_session_and_raising_it_does_not() {
        let (config, lock) = enabled("window");
        lock.unlock(&config, &json!(PIN)).unwrap();
        config
            .update(&json!({"lock": {"unlock_minutes": 30}}))
            .unwrap();
        assert!(lock.writes_allowed(&config));
        config
            .update(&json!({"lock": {"unlock_minutes": 5}}))
            .unwrap();
        assert!(!lock.writes_allowed(&config));
        assert!(!lock.writes_allowed(&config), "and it stays ended");
    }

    #[test]
    fn a_quiet_write_needs_the_session_and_does_not_lengthen_it() {
        let (config, lock) = enabled("quiet");
        assert!(!lock.quiet_writes_allowed(&config));
        lock.unlock(&config, &json!(PIN)).unwrap();
        let ends = guard(&lock.session).expires;
        assert!(lock.quiet_writes_allowed(&config));
        assert_eq!(guard(&lock.session).expires, ends);
        assert!(lock.writes_allowed(&config));
        assert!(guard(&lock.session).expires > ends);
    }

    #[test]
    fn an_expired_session_is_locked() {
        let (config, lock) = enabled("expiry");
        lock.unlock(&config, &json!(PIN)).unwrap();
        guard(&lock.session).expires = Some(Instant::now());
        assert!(!lock.writes_allowed(&config));
        assert!(!lock.authorized(&config));
    }

    /// Names to type words, the form the fixture records.
    fn shape(value: &Value) -> Value {
        match value {
            Value::Object(map) => map.iter().map(|(k, v)| (k.clone(), shape(v))).collect(),
            Value::Array(items) => items.iter().map(shape).collect(),
            Value::Bool(_) => json!("bool"),
            Value::Number(_) => json!("number"),
            Value::String(_) => json!("str"),
            Value::Null => json!("null"),
        }
    }

    /// The page's half of `lock_routes.json` is `routeParity.spec.ts`.
    #[test]
    fn every_answer_has_the_shape_the_fixture_records() {
        let fixture: Value =
            serde_json::from_str(include_str!("../../tests/fixtures/lock_routes.json")).unwrap();
        let (config, lock) = enabled("fixture");
        let answered = |name: &str, body: &Value| {
            assert_eq!(fixture[name]["status"], json!(200), "{name}");
            assert_eq!(fixture[name]["body"], shape(body), "{name}");
        };
        let refused = |name: &str, error: LockError| {
            let mut body = error.extra.clone();
            body.insert("error".to_string(), json!(error.message));
            assert_eq!(fixture[name]["status"], json!(error.status), "{name}");
            assert_eq!(fixture[name]["body"], shape(&Value::Object(body)), "{name}");
        };
        answered("lock.kiosk.status", &lock.status(&config));
        answered("lock.unlock", &lock.unlock(&config, &json!(PIN)).unwrap());
        answered("lock.lock", &lock.relock(&config));
        let pin = json!(PIN);
        // These two also send the masked config, which is not the lock's.
        let lock_only = |mut body: Value| {
            assert!(body.as_object_mut().unwrap().remove("config").is_some());
            body
        };
        answered(
            "lock.enable",
            &lock_only(lock.enable(&config, &pin).unwrap()),
        );
        answered("lock.pin", &lock.set_pin(&config, &pin, &pin).unwrap());
        answered(
            "lock.disable",
            &lock_only(lock.disable(&config, &pin).unwrap()),
        );
        lock.enable(&config, &pin).unwrap();
        refused("lock.enable.gate", LockError::locked());
        refused("lock.pin.gate", LockError::locked());
        let wrong = json!("9999");
        refused(
            "lock.disable.wrong",
            lock.disable(&config, &wrong).unwrap_err(),
        );
        config
            .update(&json!({"lock": {"failed_attempts": 0}}))
            .unwrap();
        for name in [
            "lock.refusal.1",
            "lock.refusal.2",
            "lock.refusal.3",
            "lock.refusal.locked",
        ] {
            refused(name, lock.unlock(&config, &wrong).unwrap_err());
        }
    }
}
