//! Display listing for the launch display picker, ported from
//! `rommarcade/launching.py` (`list_displays` and its parsers).
//!
//! Emulators index monitors in this order, so the route returns the enabled
//! outputs in the order each desktop backend reports them, with their origins
//! and sizes.  Each backend is probed with its own CLI; a missing tool or a
//! failed command reads as an empty list, never an error.

use std::sync::OnceLock;
use std::time::{Duration, Instant};

use regex::Regex;
use serde_json::{json, Value};

fn truthy(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) => false,
        Some(Value::Bool(flag)) => *flag,
        Some(Value::Number(number)) => number.as_f64().map(|n| n != 0.0).unwrap_or(false),
        Some(Value::String(text)) => !text.is_empty(),
        Some(Value::Array(items)) => !items.is_empty(),
        Some(Value::Object(map)) => !map.is_empty(),
    }
}

/// `str(value or "")` for the scalar fields a display row carries.
fn text_or_empty(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(text)) => text.clone(),
        Some(Value::Bool(false)) => String::new(),
        Some(Value::Number(number)) if number.as_f64() == Some(0.0) => String::new(),
        Some(other) => other.to_string(),
    }
}

/// `_int_or_none`: bools and non-scalars are not numbers.
fn int_or_none(value: Option<&Value>) -> Option<i64> {
    match value {
        Some(Value::Number(number)) => number
            .as_i64()
            .or_else(|| number.as_f64().map(|float| float as i64)),
        Some(Value::String(text)) => text
            .trim()
            .parse::<i64>()
            .ok()
            .or_else(|| text.trim().parse::<f64>().ok().map(|float| float as i64)),
        _ => None,
    }
}

fn int_or_zero(value: Option<&Value>) -> i64 {
    int_or_none(value).unwrap_or(0)
}

/// `a or b or 0` for width/height fields.
fn first_truthy<'a>(values: &[Option<&'a Value>]) -> Option<&'a Value> {
    values
        .iter()
        .find(|value| truthy(**value))
        .copied()
        .flatten()
}

/// `_finish_displays`: index in backend order and the shared row shape.
fn finish_displays(displays: Vec<Value>) -> Vec<Value> {
    displays
        .into_iter()
        .enumerate()
        .map(|(index, row)| {
            let mut map = row.as_object().cloned().unwrap_or_default();
            map.insert("index".to_string(), json!(index));
            if !map.contains_key("label") {
                let name = text_or_empty(map.get("name"));
                let label = if name.is_empty() {
                    format!("Display {}", index + 1)
                } else {
                    name
                };
                map.insert("label".to_string(), json!(label));
            }
            map.entry("width".to_string()).or_insert_with(|| json!(0));
            map.entry("height".to_string()).or_insert_with(|| json!(0));
            map.entry("primary".to_string())
                .or_insert_with(|| json!(false));
            map.entry("x".to_string()).or_insert(Value::Null);
            map.entry("y".to_string()).or_insert(Value::Null);
            Value::Object(map)
        })
        .collect()
}

/// KDE Plasma: `kscreen-doctor -j`, one entry per enabled output.
pub fn parse_kscreen(text: &str) -> Vec<Value> {
    let Ok(data) = serde_json::from_str::<Value>(text) else {
        return Vec::new();
    };
    let mut displays: Vec<Value> = Vec::new();
    let Some(outputs) = data.get("outputs").and_then(Value::as_array) else {
        return finish_displays(displays);
    };
    for output in outputs {
        if !output.is_object() {
            continue;
        }
        let connected = match output.get("connected") {
            None => true,
            Some(value) => truthy(Some(value)),
        };
        let enabled = match output.get("enabled") {
            None => true,
            Some(value) => truthy(Some(value)),
        };
        if !connected || !enabled {
            continue;
        }
        let current_id = text_or_empty(output.get("currentModeId"));
        let mut size = Value::Null;
        if let Some(modes) = output.get("modes").and_then(Value::as_array) {
            for mode in modes {
                if text_or_empty(mode.get("id")) == current_id {
                    size = mode.get("size").cloned().unwrap_or(Value::Null);
                    break;
                }
            }
        }
        let geometry = output
            .get("geometry")
            .filter(|value| value.is_object())
            .cloned()
            .unwrap_or(Value::Null);
        let name = {
            let raw = text_or_empty(output.get("name"));
            if raw.is_empty() {
                format!("output-{}", text_or_empty(output.get("id")))
            } else {
                raw
            }
        };
        let width = int_or_zero(first_truthy(&[size.get("width"), geometry.get("width")]));
        let height = int_or_zero(first_truthy(&[size.get("height"), geometry.get("height")]));
        displays.push(json!({
            "name": name,
            "label": name,
            "width": width,
            "height": height,
            "x": int_or_none(geometry.get("x")),
            "y": int_or_none(geometry.get("y")),
            "primary": output.get("priority").map(|value| int_or_zero(Some(value)) == 1).unwrap_or(false),
        }));
    }
    finish_displays(displays)
}

/// X11: `xrandr --list-monitors` lines such as
/// `0: +*DP-3 2560/597x1440/336+1920+0  DP-3`.
pub fn parse_xrandr(text: &str) -> Vec<Value> {
    static PATTERN: OnceLock<Regex> = OnceLock::new();
    let pattern = PATTERN.get_or_init(|| {
        Regex::new(r"^\s*\d+:\s+\+?(\*?)(\S+)\s+(\d+)/\d+x(\d+)/\d+([+-]\d+)([+-]\d+)")
            .expect("xrandr pattern")
    });
    let mut displays: Vec<Value> = Vec::new();
    for line in text.lines() {
        let Some(captures) = pattern.captures(line) else {
            continue;
        };
        let name = captures.get(2).map(|m| m.as_str()).unwrap_or("");
        let width = captures
            .get(3)
            .and_then(|m| m.as_str().parse::<i64>().ok())
            .unwrap_or(0);
        let height = captures
            .get(4)
            .and_then(|m| m.as_str().parse::<i64>().ok())
            .unwrap_or(0);
        let x = captures.get(5).and_then(|m| m.as_str().parse::<i64>().ok());
        let y = captures.get(6).and_then(|m| m.as_str().parse::<i64>().ok());
        displays.push(json!({
            "name": name,
            "label": name,
            "primary": captures.get(1).map(|m| m.as_str() == "*").unwrap_or(false),
            "width": width,
            "height": height,
            "x": x,
            "y": y,
        }));
    }
    finish_displays(displays)
}

/// Windows: PowerShell `Screen.AllScreens` rows,
/// `name|primary|x|y|width|height`.
pub fn parse_windows(text: &str) -> Vec<Value> {
    let mut displays: Vec<Value> = Vec::new();
    for line in text.lines() {
        let parts: Vec<&str> = line.trim().split('|').map(str::trim).collect();
        if parts.len() != 6 {
            continue;
        }
        let name = if parts[0].is_empty() {
            format!("DISPLAY{}", displays.len() + 1)
        } else {
            parts[0].to_string()
        };
        let label = name.rsplit('\\').next().unwrap_or(&name).to_string();
        displays.push(json!({
            "name": name,
            "label": label,
            "primary": parts[1].to_lowercase() == "true",
            "width": int_or_zero(Some(&json!(parts[4]))),
            "height": int_or_zero(Some(&json!(parts[5]))),
            "x": int_or_none(Some(&json!(parts[2]))),
            "y": int_or_none(Some(&json!(parts[3]))),
        }));
    }
    finish_displays(displays)
}

/// wlroots: `wlr-randr --json`.
pub fn parse_wlr(text: &str) -> Vec<Value> {
    let Ok(data) = serde_json::from_str::<Value>(text) else {
        return finish_displays(Vec::new());
    };
    let mut displays: Vec<Value> = Vec::new();
    let Some(rows) = data.as_array() else {
        return finish_displays(displays);
    };
    for row in rows {
        if !row.is_object() {
            continue;
        }
        let enabled = match row.get("enabled") {
            None => true,
            Some(value) => truthy(Some(value)),
        };
        if !enabled {
            continue;
        }
        let current = row
            .get("modes")
            .and_then(Value::as_array)
            .and_then(|modes| modes.iter().find(|mode| truthy(mode.get("current"))))
            .cloned()
            .unwrap_or(Value::Null);
        let position = row
            .get("position")
            .filter(|value| value.is_object())
            .cloned()
            .unwrap_or(Value::Null);
        let name = {
            let raw = text_or_empty(row.get("name"));
            if raw.is_empty() {
                format!("output-{}", displays.len())
            } else {
                raw
            }
        };
        let (x, y) = if position.is_object() {
            (
                int_or_none(position.get("x")),
                int_or_none(position.get("y")),
            )
        } else {
            (None, None)
        };
        displays.push(json!({
            "name": name,
            "label": name,
            "primary": false,
            "width": int_or_zero(current.get("width")),
            "height": int_or_zero(current.get("height")),
            "x": x,
            "y": y,
        }));
    }
    finish_displays(displays)
}

/// macOS: `system_profiler SPDisplaysDataType -json` (names only).
pub fn parse_macos(text: &str) -> Vec<Value> {
    let Ok(data) = serde_json::from_str::<Value>(text) else {
        return finish_displays(Vec::new());
    };
    let mut displays: Vec<Value> = Vec::new();
    let Some(gpus) = data.get("SPDisplaysDataType").and_then(Value::as_array) else {
        return finish_displays(displays);
    };
    for gpu in gpus {
        let Some(rows) = gpu.get("spdisplays_ndrvs").and_then(Value::as_array) else {
            continue;
        };
        for row in rows {
            let raw = text_or_empty(row.get("_name"));
            let name = if raw.is_empty() {
                format!("Display {}", displays.len() + 1)
            } else {
                raw
            };
            displays.push(json!({
                "name": name,
                "label": name,
                "primary": displays.is_empty(),
            }));
        }
    }
    finish_displays(displays)
}

/// Fill missing output origins from another backend's answer, by name.
pub fn merge_positions(rows: &mut [Value], source: &[Value]) {
    for row in rows.iter_mut() {
        let missing = row.get("x").map(Value::is_null).unwrap_or(true)
            || row.get("y").map(Value::is_null).unwrap_or(true);
        if !missing {
            continue;
        }
        let name = text_or_empty(row.get("name"));
        let Some(other) = source
            .iter()
            .find(|candidate| text_or_empty(candidate.get("name")) == name)
        else {
            continue;
        };
        if let Some(map) = row.as_object_mut() {
            map.insert(
                "x".to_string(),
                other.get("x").cloned().unwrap_or(Value::Null),
            );
            map.insert(
                "y".to_string(),
                other.get("y").cloned().unwrap_or(Value::Null),
            );
        }
    }
}

/// Note where each output is in X11's own list, by name: RetroArch counts
/// monitors there, and Plasma lists the same ones in another order.
#[cfg_attr(any(windows, target_os = "macos"), allow(dead_code))]
fn note_x11_order(rows: &mut [Value], x11: &[Value]) {
    for row in rows {
        if let Some(other) = x11.iter().find(|other| other["name"] == row["name"]) {
            row["x11_index"] = other["index"].clone();
        }
    }
}

/// Run one CLI probe; a missing tool, a failed exit or a timeout reads as an
/// empty string.
fn probe(command: &[&str], timeout: Duration) -> String {
    use std::io::Read;
    use std::process::Stdio;

    let Some((program, args)) = command.split_first() else {
        return String::new();
    };
    let child = super::program::command(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn();
    let Ok(mut child) = child else {
        return String::new();
    };
    let stdout = child.stdout.take();
    let reader = std::thread::spawn(move || {
        let mut out = String::new();
        if let Some(mut pipe) = stdout {
            let _ = pipe.read_to_string(&mut out);
        }
        out
    });
    let deadline = Instant::now() + timeout;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    break None;
                }
                std::thread::sleep(Duration::from_millis(25));
            }
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
        }
    };
    let output = reader.join().unwrap_or_default();
    match status {
        Some(status) if status.success() => output,
        _ => String::new(),
    }
}

#[cfg(target_os = "windows")]
const WINDOWS_DISPLAYS: &str = concat!(
    "Add-Type -AssemblyName System.Windows.Forms; ",
    "[System.Windows.Forms.Screen]::AllScreens | ForEach-Object { ",
    "'{0}|{1}|{2}|{3}|{4}|{5}' -f $_.DeviceName, $_.Primary, ",
    "$_.Bounds.X, $_.Bounds.Y, $_.Bounds.Width, $_.Bounds.Height }"
);

/// `GET /api/displays` without the `current` field: enabled displays in the
/// order emulators index them, plus the backend that answered.
pub fn list_displays() -> Value {
    #[cfg(target_os = "windows")]
    {
        let text = probe(
            &[
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                WINDOWS_DISPLAYS,
            ],
            Duration::from_secs(6),
        );
        let displays = parse_windows(&text);
        let source = if displays.is_empty() {
            "none"
        } else {
            "windows"
        };
        json!({"source": source, "displays": displays})
    }
    #[cfg(target_os = "macos")]
    {
        let text = probe(
            &["system_profiler", "SPDisplaysDataType", "-json"],
            Duration::from_secs(12),
        );
        let displays = parse_macos(&text);
        let source = if displays.is_empty() { "none" } else { "macos" };
        json!({"source": source, "displays": displays})
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        let mut displays = parse_kscreen(&probe(&["kscreen-doctor", "-j"], Duration::from_secs(6)));
        let mut source = "kscreen";
        if displays.is_empty() {
            displays = parse_xrandr(&probe(
                &["xrandr", "--list-monitors"],
                Duration::from_secs(6),
            ));
            source = "xrandr";
        }
        if displays.is_empty() {
            displays = parse_wlr(&probe(&["wlr-randr", "--json"], Duration::from_secs(6)));
            source = "wlr-randr";
        }
        // Plasma's JSON has no geometry on some layouts; XWayland still knows
        // the origins an X11 emulator sees, and the order it counts them in.
        if !displays.is_empty() && source != "xrandr" {
            let xrandr = parse_xrandr(&probe(
                &["xrandr", "--list-monitors"],
                Duration::from_secs(6),
            ));
            merge_positions(&mut displays, &xrandr);
            note_x11_order(&mut displays, &xrandr);
        }
        let source = if displays.is_empty() { "none" } else { source };
        json!({"source": source, "displays": displays})
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kscreen_reads_enabled_outputs_and_current_mode_size() {
        let text = r#"{
            "outputs": [
                {"name": "DP-1", "connected": true, "enabled": true, "priority": 1,
                 "currentModeId": "2",
                 "modes": [{"id": "1", "size": {"width": 1280, "height": 720}},
                           {"id": "2", "size": {"width": 2560, "height": 1440}}],
                 "geometry": {"x": 0, "y": 0, "width": 1280, "height": 720}},
                {"name": "HDMI-1", "connected": false, "enabled": true},
                {"name": "DP-2", "enabled": true, "priority": 2,
                 "modes": [], "geometry": {"x": 2560, "y": 0, "width": 1920, "height": 1080}}
            ]
        }"#;
        let rows = parse_kscreen(text);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["name"], json!("DP-1"));
        assert_eq!(rows[0]["width"], json!(2560));
        assert_eq!(rows[0]["height"], json!(1440));
        assert_eq!(rows[0]["primary"], json!(true));
        assert_eq!(rows[0]["index"], json!(0));
        assert_eq!(rows[1]["name"], json!("DP-2"));
        assert_eq!(rows[1]["width"], json!(1920));
        assert_eq!(rows[1]["x"], json!(2560));
        assert_eq!(rows[1]["primary"], json!(false));
        assert_eq!(rows[1]["index"], json!(1));
    }

    #[test]
    fn xrandr_parses_monitors_and_primary_flag() {
        let text = "Monitors: 2\n 0: +*DP-3 2560/597x1440/336+1920+0  DP-3\n 1: +HDMI-1 1920/509x1080/286+0+0  HDMI-1\n";
        let rows = parse_xrandr(text);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["name"], json!("DP-3"));
        assert_eq!(rows[0]["primary"], json!(true));
        assert_eq!(rows[0]["width"], json!(2560));
        assert_eq!(rows[0]["height"], json!(1440));
        assert_eq!(rows[0]["x"], json!(1920));
        assert_eq!(rows[0]["y"], json!(0));
        assert_eq!(rows[1]["name"], json!("HDMI-1"));
        assert_eq!(rows[1]["primary"], json!(false));
    }

    #[test]
    fn windows_lines_need_six_fields() {
        let text = "\\\\.\\DISPLAY1|True|0|0|2560|1440\njunk line\n\\\\.\\DISPLAY2|False|-1920|0|1920|1080\n";
        let rows = parse_windows(text);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["name"], json!("\\\\.\\DISPLAY1"));
        assert_eq!(rows[0]["label"], json!("DISPLAY1"));
        assert_eq!(rows[0]["primary"], json!(true));
        assert_eq!(rows[0]["width"], json!(2560));
        assert_eq!(rows[1]["primary"], json!(false));
        assert_eq!(rows[1]["x"], json!(-1920));
    }

    #[test]
    fn wlr_reads_current_mode_and_position() {
        let text = r#"[{"name": "eDP-1", "enabled": true, "position": {"x": 0, "y": 0},
            "modes": [{"width": 1280, "height": 720, "current": false},
                      {"width": 1920, "height": 1080, "current": true}]},
            {"name": "HDMI-A-1", "enabled": false}]"#;
        let rows = parse_wlr(text);
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0]["name"], json!("eDP-1"));
        assert_eq!(rows[0]["width"], json!(1920));
        assert_eq!(rows[0]["height"], json!(1080));
        assert_eq!(rows[0]["x"], json!(0));
        assert_eq!(rows[0]["primary"], json!(false));
    }

    #[test]
    fn macos_names_are_numbered_and_primary_is_the_first() {
        let text = r#"{"SPDisplaysDataType": [{"spdisplays_ndrvs": [
            {"_name": "Built-in Retina Display"}, {"_name": "LG UltraFine"}]}]}"#;
        let rows = parse_macos(text);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["name"], json!("Built-in Retina Display"));
        assert_eq!(rows[0]["primary"], json!(true));
        assert_eq!(rows[0]["width"], json!(0));
        assert_eq!(rows[0]["x"], Value::Null);
        assert_eq!(rows[1]["name"], json!("LG UltraFine"));
        assert_eq!(rows[1]["primary"], json!(false));
    }

    #[test]
    fn missing_origins_merge_from_another_backend() {
        let mut rows = parse_kscreen(
            r#"{"outputs": [{"name": "DP-1", "currentModeId": "1",
                 "modes": [{"id": "1", "size": {"width": 2560, "height": 1440}}],
                 "geometry": {"width": 2560, "height": 1440}}]}"#,
        );
        assert_eq!(rows[0]["x"], Value::Null);
        let xrandr = parse_xrandr(" 0: +*DP-1 2560/597x1440/336+1920+0  DP-1\n");
        merge_positions(&mut rows, &xrandr);
        assert_eq!(rows[0]["x"], json!(1920));
        assert_eq!(rows[0]["y"], json!(0));
        assert_eq!(rows[0]["width"], json!(2560));
    }

    #[test]
    fn x11_order_is_noted_by_name() {
        let mut rows = finish_displays(vec![
            json!({"name": "HDMI-A-1"}),
            json!({"name": "DP-3"}),
            json!({"name": "DP-9"}),
        ]);
        let x11 = parse_xrandr(
            " 0: +*DP-3 2560/597x1440/336+1920+0  DP-3\n 1: +HDMI-A-1 1920/598x1080/336+0+0  HDMI-A-1\n",
        );
        note_x11_order(&mut rows, &x11);
        assert_eq!(rows[0]["x11_index"], json!(1));
        assert_eq!(rows[1]["x11_index"], json!(0));
        assert!(rows[2].get("x11_index").is_none());
    }

    #[test]
    fn list_displays_always_answers_a_source_and_rows() {
        let data = list_displays();
        assert!(data.get("source").and_then(Value::as_str).is_some());
        assert!(data["displays"].is_array());
    }
}
