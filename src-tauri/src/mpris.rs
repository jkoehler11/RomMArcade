//! MPRIS, so the desktop's media widget and media keys drive the jukebox.
//!
//! WebKitGTK registers a player of its own for the page, but it offers neither
//! volume, shuffle nor loop, and its seek is not always there.  Every widget
//! action here becomes the same action name the page's own buttons use
//! (`domain/player.rs`).

use std::collections::HashMap;
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};
use zbus::blocking::{connection, Connection};
use zbus::interface;
use zbus::zvariant::{ObjectPath, OwnedObjectPath, Value as Variant};

use crate::domain::player::PlayerState;

const BUS_NAME: &str = "org.mpris.MediaPlayer2.rommarcade";
const PATH: &str = "/org/mpris/MediaPlayer2";
const MICROS: f64 = 1_000_000.0;

type Fields = HashMap<&'static str, Variant<'static>>;

fn text(state: &Value, key: &str) -> String {
    state[key].as_str().unwrap_or("").to_string()
}

fn number(state: &Value, key: &str) -> f64 {
    state[key].as_f64().unwrap_or(0.0)
}

fn flag(state: &Value, key: &str) -> bool {
    state[key].as_bool().unwrap_or(false)
}

fn loop_status(state: &Value) -> String {
    match state["loop"].as_str() {
        Some(mode @ ("Track" | "Playlist")) => mode.to_string(),
        _ => "None".to_string(),
    }
}

fn playback_status(state: &Value) -> &'static str {
    if flag(state, "playing") {
        "Playing"
    } else {
        "Paused"
    }
}

/// `mpris:trackid` is an object path: a widget that type-checks the map
/// rejects all of it when it gets a string there.
fn track_path(id: &str) -> OwnedObjectPath {
    let id = id.trim();
    let id = if id.is_empty() { "rommarcade" } else { id };
    let safe: String = id
        .chars()
        .map(|ch| if ch.is_ascii_alphanumeric() { ch } else { '_' })
        .collect();
    ObjectPath::try_from(format!("/org/rommarcade/track/{safe}"))
        .expect("the characters were filtered above")
        .into()
}

fn metadata(state: &Value) -> Fields {
    let mut out: Fields = HashMap::from([
        (
            "mpris:trackid",
            Variant::from(track_path(&text(state, "track_id")).into_inner()),
        ),
        ("xesam:title", Variant::from(text(state, "title"))),
        ("xesam:album", Variant::from(text(state, "album"))),
    ]);
    let artist = text(state, "artist");
    let artists: Vec<String> = (!artist.is_empty()).then_some(artist).into_iter().collect();
    out.insert("xesam:artist", Variant::from(artists));
    let duration = number(state, "duration");
    if duration > 0.0 {
        out.insert("mpris:length", Variant::from((duration * MICROS) as i64));
    }
    // A relative path would leave the widget with nothing it can load.
    let art = text(state, "art");
    if art.contains("://") {
        out.insert("xesam:artUrl", Variant::from(art));
    }
    out
}

struct Root {
    raise: Box<dyn Fn() + Send + Sync>,
}

#[interface(name = "org.mpris.MediaPlayer2")]
impl Root {
    fn raise(&self) {
        (self.raise)();
    }

    /// Declared by the standard; `CanQuit` says it does nothing here.
    fn quit(&self) {}

    #[zbus(property)]
    fn identity(&self) -> &str {
        "RomMArcade"
    }

    #[zbus(property)]
    fn desktop_entry(&self) -> &str {
        "rommarcade"
    }

    #[zbus(property)]
    fn can_quit(&self) -> bool {
        false
    }

    #[zbus(property)]
    fn can_raise(&self) -> bool {
        true
    }

    #[zbus(property)]
    fn has_track_list(&self) -> bool {
        false
    }

    #[zbus(property)]
    fn supported_uri_schemes(&self) -> Vec<String> {
        Vec::new()
    }

    #[zbus(property)]
    fn supported_mime_types(&self) -> Vec<String> {
        ["audio/mpeg", "audio/flac", "audio/ogg"]
            .map(str::to_string)
            .to_vec()
    }
}

struct Player {
    state: Arc<PlayerState>,
}

impl Player {
    fn has_track(&self) -> bool {
        !text(&self.state.snapshot(), "title").is_empty()
    }
}

#[interface(name = "org.mpris.MediaPlayer2.Player")]
impl Player {
    fn play(&self) {
        self.state.push("play", None);
    }

    fn pause(&self) {
        self.state.push("pause", None);
    }

    fn play_pause(&self) {
        self.state.push("toggle", None);
    }

    fn stop(&self) {
        self.state.push("stop", None);
    }

    fn next(&self) {
        self.state.push("next", None);
    }

    fn previous(&self) {
        self.state.push("previous", None);
    }

    /// Relative, unlike `SetPosition`: two different page operations.
    fn seek(&self, offset: i64) {
        let offset = json!(offset as f64 / MICROS);
        self.state.push("seek", Some(("offset", offset)));
    }

    fn set_position(&self, _track: ObjectPath<'_>, position: i64) {
        let position = json!(position as f64 / MICROS);
        self.state.push("seek", Some(("position", position)));
    }

    /// Declared by the standard; no URI scheme is offered.
    fn open_uri(&self, _uri: &str) {}

    #[zbus(property)]
    fn playback_status(&self) -> String {
        playback_status(&self.state.snapshot()).to_string()
    }

    #[zbus(property)]
    fn metadata(&self) -> Fields {
        metadata(&self.state.snapshot())
    }

    /// Polled by the widget, never announced: it changes all the time.
    #[zbus(property(emits_changed_signal = "false"))]
    fn position(&self) -> i64 {
        (number(&self.state.snapshot(), "position") * MICROS) as i64
    }

    #[zbus(property)]
    fn volume(&self) -> f64 {
        number(&self.state.snapshot(), "volume")
    }

    #[zbus(property)]
    fn set_volume(&self, value: f64) {
        self.state.push("volume", Some(("value", json!(value))));
    }

    #[zbus(property)]
    fn shuffle(&self) -> bool {
        flag(&self.state.snapshot(), "shuffle")
    }

    #[zbus(property)]
    fn set_shuffle(&self, value: bool) {
        self.state.push("shuffle", Some(("value", json!(value))));
    }

    #[zbus(property)]
    fn loop_status(&self) -> String {
        loop_status(&self.state.snapshot())
    }

    #[zbus(property)]
    fn set_loop_status(&self, value: String) {
        self.state.push("loop", Some(("value", json!(value))));
    }

    #[zbus(property)]
    fn rate(&self) -> f64 {
        1.0
    }

    /// The page plays at one speed only.
    #[zbus(property)]
    fn set_rate(&self, _value: f64) {}

    #[zbus(property)]
    fn minimum_rate(&self) -> f64 {
        1.0
    }

    #[zbus(property)]
    fn maximum_rate(&self) -> f64 {
        1.0
    }

    #[zbus(property)]
    fn can_go_next(&self) -> bool {
        flag(&self.state.snapshot(), "can_next")
    }

    #[zbus(property)]
    fn can_go_previous(&self) -> bool {
        flag(&self.state.snapshot(), "can_prev")
    }

    #[zbus(property)]
    fn can_play(&self) -> bool {
        self.has_track()
    }

    #[zbus(property)]
    fn can_pause(&self) -> bool {
        self.has_track()
    }

    #[zbus(property)]
    fn can_seek(&self) -> bool {
        self.has_track()
    }

    #[zbus(property)]
    fn can_control(&self) -> bool {
        true
    }
}

/// Everything the widget draws, for one `PropertiesChanged`.
fn changed(state: &Value) -> Fields {
    let has_track = !text(state, "title").is_empty();
    HashMap::from([
        ("PlaybackStatus", Variant::from(playback_status(state))),
        ("Metadata", Variant::from(metadata(state))),
        ("CanGoNext", Variant::from(flag(state, "can_next"))),
        ("CanGoPrevious", Variant::from(flag(state, "can_prev"))),
        ("CanPlay", Variant::from(has_track)),
        ("CanPause", Variant::from(has_track)),
        ("CanSeek", Variant::from(has_track)),
        ("Volume", Variant::from(number(state, "volume"))),
        ("Shuffle", Variant::from(flag(state, "shuffle"))),
        ("LoopStatus", Variant::from(loop_status(state))),
    ])
}

/// Claim the name and follow the player until the process ends.
pub fn start(
    state: &Arc<PlayerState>,
    raise: impl Fn() + Send + Sync + 'static,
) -> zbus::Result<()> {
    let raise = Box::new(raise);
    let connection: Connection = connection::Builder::session()?
        .serve_at(PATH, Root { raise })?
        .serve_at(
            PATH,
            Player {
                state: state.clone(),
            },
        )?
        .name(BUS_NAME)?
        .build()?;
    // The page reports its position about once a second while it plays; the
    // widget only needs a signal when something it draws has changed.
    let last = Mutex::new(Value::Null);
    state.on_change(move |snapshot| {
        let mut drawn = snapshot.clone();
        drawn["position"] = Value::Null;
        let mut last = last.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        if *last == drawn {
            return;
        }
        let gone: &[&str] = &[];
        let body = ("org.mpris.MediaPlayer2.Player", changed(snapshot), gone);
        let _ = connection.emit_signal(
            None::<&str>,
            PATH,
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            &body,
        );
        *last = drawn;
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn metadata_has_the_types_the_widgets_check() {
        let fields = metadata(&json!({
            "title": "Go", "artist": "", "album": "OST", "track_id": "a-1",
            "duration": 1.5, "art": "/api/music/cover/1",
        }));
        assert_eq!(fields["mpris:trackid"].value_signature(), "o");
        assert_eq!(fields["xesam:artist"].value_signature(), "as");
        assert_eq!(fields["mpris:length"], Variant::from(1_500_000_i64));
        assert!(!fields.contains_key("xesam:artUrl"));
        assert_eq!(track_path("a-1").as_str(), "/org/rommarcade/track/a_1");
        assert_eq!(track_path(" ").as_str(), "/org/rommarcade/track/rommarcade");
        let loaded = metadata(&json!({"art": "http://127.0.0.1:1/c"}));
        assert!(loaded.contains_key("xesam:artUrl"));
    }
}
