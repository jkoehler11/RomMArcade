//! What the page is playing and the media keys waiting for it
//! (`PlayerState` in `rommarcade/mpris.py`).
//!
//! The page owns playback: it reports here, and takes one queued command at a
//! time on its next poll.

use std::collections::VecDeque;
use std::sync::{Mutex, MutexGuard, PoisonError};

use serde_json::{json, Map, Value};

use super::config::truthy;

const QUEUE_LIMIT: usize = 32;

type Listener = Box<dyn Fn(&Value) + Send>;

pub struct PlayerState {
    state: Mutex<Value>,
    commands: Mutex<VecDeque<Value>>,
    listener: Mutex<Option<Listener>>,
}

impl Default for PlayerState {
    fn default() -> Self {
        PlayerState {
            state: Mutex::new(json!({
                "title": "", "artist": "", "album": "", "art": "", "playing": false,
                "position": 0.0, "duration": 0.0, "shuffle": false, "loop": "None",
                "volume": 1.0, "track_id": "", "can_next": false, "can_prev": false,
            })),
            commands: Mutex::default(),
            listener: Mutex::default(),
        }
    }
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

impl PlayerState {
    /// Take the fields the page sent; a field it left out keeps its value.
    pub fn update(&self, payload: &Value) -> Value {
        let snapshot = {
            let mut state = lock(&self.state);
            if let Some(fields) = state.as_object_mut() {
                for (key, value) in fields.iter_mut() {
                    if let Some(sent) = payload.get(key) {
                        *value = sent.clone();
                    }
                }
            }
            state["playing"] = json!(truthy(&state["playing"]));
            state.clone()
        };
        if let Some(listener) = lock(&self.listener).as_ref() {
            listener(&snapshot);
        }
        snapshot
    }

    pub fn snapshot(&self) -> Value {
        lock(&self.state).clone()
    }

    /// The oldest waiting command, flat: `command` names the action and the
    /// other fields are its argument.
    pub fn take_command(&self) -> Value {
        lock(&self.commands)
            .pop_front()
            .unwrap_or_else(|| json!({"command": null}))
    }

    pub fn push(&self, command: &str, argument: Option<(&str, Value)>) {
        let mut row = Map::new();
        row.insert("command".into(), json!(command));
        if let Some((name, value)) = argument {
            row.insert(name.into(), value);
        }
        let mut commands = lock(&self.commands);
        commands.push_back(Value::Object(row));
        while commands.len() > QUEUE_LIMIT {
            commands.pop_front();
        }
    }

    pub fn on_change(&self, listener: impl Fn(&Value) + Send + 'static) {
        *lock(&self.listener) = Some(Box::new(listener));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn the_page_reports_fields_and_the_listener_sees_the_result() {
        let player = PlayerState::default();
        let seen = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        player.on_change(move |state| log.lock().unwrap().push(state["title"].clone()));
        player.update(&json!({"title": "One", "playing": 1, "unknown": "x"}));
        let state = player.update(&json!({"position": 3.5}));
        assert_eq!(state["title"], "One");
        assert_eq!(state["playing"], true);
        assert!(state.get("unknown").is_none());
        assert_eq!(player.snapshot()["position"], 3.5);
        assert_eq!(*seen.lock().unwrap(), vec![json!("One"), json!("One")]);
    }

    #[test]
    fn commands_come_out_once_in_order_and_the_queue_is_bounded() {
        let player = PlayerState::default();
        player.push("next", None);
        player.push("seek", Some(("offset", json!(-5.0))));
        assert_eq!(player.take_command(), json!({"command": "next"}));
        assert_eq!(
            player.take_command(),
            json!({"command": "seek", "offset": -5.0})
        );
        assert_eq!(player.take_command(), json!({"command": null}));
        for index in 0..40 {
            player.push("volume", Some(("value", json!(index))));
        }
        assert_eq!(player.take_command()["value"], 8);
    }
}
