//! Controller hardware detection and profiles (`rommarcade/controllers.py`).
//!
//! Linux sysfs supply the kernel's own view of each input node; SDL (loaded at
//! run time through `libloading`, the same library the emulator uses) supplies
//! the GUID view.  The profile follows the hardware attached: the first row's
//! family wins unless Settings remembers an override.

use serde_json::{json, Map, Value};
use std::ffi::{c_char, c_int, c_uint, CStr};
use std::fs;
use std::path::Path;
use std::sync::Mutex;

const PROFILE_LABELS: &[(&str, &str)] = &[
    ("keyboard", "Keyboard"),
    ("xbox", "Xbox controller"),
    ("playstation", "PlayStation controller"),
    ("nintendo", "Nintendo Switch controller"),
    ("arcade", "Arcade joystick"),
    ("generic", "Controller"),
];

const PROFILES: &[(&str, &str)] = &[
    ("auto", "Detect automatically"),
    ("xbox", "Xbox controller"),
    ("playstation", "PlayStation controller"),
    ("nintendo", "Nintendo Switch controller"),
    ("arcade", "Arcade joystick"),
    ("keyboard", "Keyboard"),
];

const KEYBOARD_ENCODER_HINTS: &[&str] = &[
    "i-pac",
    "ipac",
    "ultimarc",
    "keyboard encoder",
    "keystick",
    "arcade encoder",
];

const ARCADE_HINTS: &[&str] = &[
    "arcade",
    "joystick",
    "fight stick",
    "fightstick",
    "hitbox",
    "mayflash",
    "qanba",
    "zero delay",
    "zero-delay",
    "xin-mo",
    "xinmo",
    "dragonrise",
    "dragon rise",
];

const DEVICE_NAME_HINTS: &[&str] = &[
    "i-pac",
    "ipac",
    "ultimarc",
    "keyboard encoder",
    "keystick",
    "arcade encoder",
    "arcade",
    "joystick",
    "fight stick",
    "fightstick",
    "hitbox",
    "mayflash",
    "qanba",
    "zero delay",
    "zero-delay",
    "xin-mo",
    "xinmo",
    "dragonrise",
    "dragon rise",
];

const PLAYSTATION_HINTS: &[&str] = &[
    "playstation",
    "dualshock",
    "dualsense",
    "ps4",
    "ps5",
    "sony",
    "wireless controller",
    "054c",
];

const NINTENDO_HINTS: &[&str] = &[
    "nintendo",
    "switch",
    "joy-con",
    "joycon",
    "pro controller",
    "057e",
];

const XBOX_HINTS: &[&str] = &["xbox", "x-box", "xinput", "xpad", "microsoft", "045e"];

const GAMEPAD_BUTTON_CODES: &[usize] = &[
    0x120, 0x121, 0x122, 0x123, 0x124, 0x125, 0x126, 0x127, 0x130, 0x131, 0x132, 0x133, 0x134,
    0x135, 0x136, 0x137, 0x138, 0x139, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E, 0x13F, 0x220, 0x221,
    0x222, 0x223,
];

const ABS_HAT0X: usize = 0x10;
const ABS_HAT0Y: usize = 0x11;
/// Joysticks, and SDL's knowledge of which button is which on them.
const SDL_INIT_PADS: u32 = 0x0000_0200 | 0x0000_2000;
static SDL_LOCK: Mutex<()> = Mutex::new(());

fn text(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(text)) => text.clone(),
        Some(Value::Bool(flag)) => {
            if *flag {
                "True".to_string()
            } else {
                "False".to_string()
            }
        }
        Some(Value::Number(number)) => number.to_string(),
        Some(other) => other.to_string(),
    }
}

fn kind_allowed(kind: &str) -> bool {
    matches!(
        kind,
        "xbox" | "playstation" | "nintendo" | "arcade" | "keyboard"
    )
}

fn profile_ids() -> Vec<&'static str> {
    let mut ids: Vec<&'static str> = PROFILES.iter().map(|(id, _)| *id).collect();
    ids.push("generic");
    ids
}

pub fn classify(name: &str, guid: &str, keyboard_encoder: bool, has_hat: bool) -> String {
    let lowered = format!("{name} {guid}").to_lowercase();
    if keyboard_encoder
        || KEYBOARD_ENCODER_HINTS
            .iter()
            .any(|hint| lowered.contains(hint))
    {
        return "arcade".to_string();
    }
    if PLAYSTATION_HINTS.iter().any(|hint| lowered.contains(hint)) {
        return "playstation".to_string();
    }
    if NINTENDO_HINTS.iter().any(|hint| lowered.contains(hint)) {
        return "nintendo".to_string();
    }
    if XBOX_HINTS.iter().any(|hint| lowered.contains(hint)) {
        return "xbox".to_string();
    }
    if ARCADE_HINTS.iter().any(|hint| lowered.contains(hint)) {
        return "arcade".to_string();
    }
    if !has_hat {
        return "generic".to_string();
    }
    "generic".to_string()
}

// -- Linux sysfs -----------------------------------------------------------

/// One sysfs capability bitmap.  sysfs prints the words most-significant
/// first; store them least-significant first so bit `code` is a plain index.
#[derive(Clone, Debug, Default)]
struct Bitmap {
    words: Vec<u64>,
}

impl Bitmap {
    fn parse(text: &str) -> Bitmap {
        let mut words: Vec<u64> = Vec::new();
        for token in text.split_whitespace().rev() {
            match u64::from_str_radix(token, 16) {
                Ok(word) => words.push(word),
                Err(_) => return Bitmap::default(),
            }
        }
        Bitmap { words }
    }

    fn bit(&self, code: usize) -> bool {
        self.words
            .get(code / 64)
            .map(|word| (word >> (code % 64)) & 1 == 1)
            .unwrap_or(false)
    }

    fn is_zero(&self) -> bool {
        self.words.iter().all(|word| *word == 0)
    }
}

fn read_text(path: &Path) -> String {
    fs::read(path)
        .map(|bytes| String::from_utf8_lossy(&bytes).trim().to_string())
        .unwrap_or_default()
}

fn read_hex_int(path: &Path) -> u64 {
    let raw = read_text(path);
    if raw.is_empty() {
        return 0;
    }
    let cleaned = raw.trim_start_matches("0x").trim_start_matches("0X");
    u64::from_str_radix(cleaned, 16).unwrap_or(0)
}

fn bitmap_at(event_dir: &Path, name: &str) -> Bitmap {
    let path = event_dir.join("device").join("capabilities").join(name);
    match fs::read_to_string(path) {
        Ok(raw) => Bitmap::parse(&raw),
        Err(_) => Bitmap::default(),
    }
}

fn lower(text: &str) -> String {
    text.trim().to_lowercase()
}

fn has_hint(lowered: &str, hints: &[&str]) -> bool {
    hints.iter().any(|hint| lowered.contains(hint))
}

fn kind_label(kind: &str) -> String {
    PROFILE_LABELS
        .iter()
        .find(|(id, _)| *id == kind)
        .map(|(_, label)| (*label).to_string())
        .unwrap_or_else(|| {
            let mut chars = kind.chars();
            match chars.next() {
                Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
                None => String::new(),
            }
        })
}

fn device_row(event_dir: &Path, event_name: &str) -> Option<Value> {
    let device = event_dir.join("device");
    let name = read_text(&device.join("name"));
    if name.is_empty() {
        return None;
    }
    let key = bitmap_at(event_dir, "key");
    let abs_ = bitmap_at(event_dir, "abs");
    let lowered = name.to_lowercase();
    let keyboard_encoder = has_hint(&lowered, KEYBOARD_ENCODER_HINTS);
    let named_controller = has_hint(&lowered, DEVICE_NAME_HINTS);
    let has_gamepad_button = GAMEPAD_BUTTON_CODES.iter().any(|code| key.bit(*code));
    let has_abs = !abs_.is_zero();
    if !named_controller && !(has_gamepad_button && has_abs) {
        return None;
    }
    let vendor = read_hex_int(&device.join("id").join("vendor"));
    let product = read_hex_int(&device.join("id").join("product"));
    let mut capabilities: Vec<String> = Vec::new();
    if abs_.bit(0) || abs_.bit(1) {
        capabilities.push("analog stick".to_string());
    }
    if abs_.bit(ABS_HAT0X) || abs_.bit(ABS_HAT0Y) {
        capabilities.push("hat".to_string());
    }
    if [0x220, 0x221, 0x222, 0x223]
        .iter()
        .any(|code| key.bit(*code))
    {
        capabilities.push("d-pad buttons".to_string());
    }
    if [0x130, 0x131, 0x132, 0x133]
        .iter()
        .any(|code| key.bit(*code))
    {
        capabilities.push("face buttons".to_string());
    }
    if key.bit(0x13B) {
        capabilities.push("start".to_string());
    }
    if keyboard_encoder {
        capabilities.push("keyboard encoder".to_string());
    }
    let kind = classify(&name, "", keyboard_encoder, abs_.bit(ABS_HAT0X));
    Some(json!({
        "name": name,
        "kind": kind,
        "kind_label": kind_label(&kind),
        "path": format!("/dev/input/{event_name}"),
        "source": "linux",
        "vendor": if vendor != 0 { format!("{vendor:04x}") } else { String::new() },
        "product": if product != 0 { format!("{product:04x}") } else { String::new() },
        "capabilities": capabilities,
    }))
}

/// Controllers the kernel exposes under `/sys/class/input`.
pub fn linux_controllers_at(root: &Path) -> Vec<Value> {
    let Ok(entries) = fs::read_dir(root) else {
        return Vec::new();
    };
    let mut names: Vec<String> = entries
        .filter_map(Result::ok)
        .filter_map(|entry| entry.file_name().into_string().ok())
        .filter(|name| name.starts_with("event"))
        .collect();
    names.sort();
    let mut found: Vec<Value> = Vec::new();
    for name in names {
        let event_dir = root.join(&name);
        if let Some(row) = device_row(&event_dir, &name) {
            found.push(row);
        }
    }
    found
}

/// An input device that can drive the cabinet.
pub struct Pad {
    pub path: String,
    pub name: String,
    pub kind: String,
}

/// The devices under `root` with a controller button and an absolute axis, or,
/// when the settings name one, only that device whatever it has.  Buttons
/// alone are not enough: a virtual keyboard announces every one of them.
pub fn pads_at(root: &Path, wanted: &str) -> Vec<Pad> {
    let wanted = lower(wanted);
    let entries = fs::read_dir(root).into_iter().flatten().flatten();
    let mut nodes: Vec<String> = entries
        .filter_map(|entry| entry.file_name().into_string().ok())
        .filter(|name| name.starts_with("event"))
        .collect();
    nodes.sort();
    let mut pads = Vec::new();
    for node in nodes {
        let dir = root.join(&node);
        let path = format!("/dev/input/{node}");
        let name = read_text(&dir.join("device").join("name"));
        let abs = bitmap_at(&dir, "abs");
        let fits = if wanted.is_empty() {
            let key = bitmap_at(&dir, "key");
            !abs.is_zero() && GAMEPAD_BUTTON_CODES.iter().any(|code| key.bit(*code))
        } else {
            path == wanted || lower(&name).contains(&wanted)
        };
        if fits {
            let kind = classify(&name, "", false, abs.bit(ABS_HAT0X));
            pads.push(Pad { path, name, kind });
        }
    }
    pads
}

// -- SDL -------------------------------------------------------------------

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct SdlGuid {
    data: [u8; 16],
}

fn sdl_candidates() -> &'static [&'static str] {
    if cfg!(target_os = "windows") {
        &["SDL2.dll", "SDL2"]
    } else if cfg!(target_os = "macos") {
        &["libSDL2-2.0.0.dylib", "libSDL2.dylib"]
    } else {
        &[
            "libSDL2-2.0.so.0",
            "libSDL2.so.0",
            "libSDL2.so",
            "/usr/lib/libSDL2-2.0.so.0",
            "/usr/lib/x86_64-linux-gnu/libSDL2-2.0.so.0",
            "/usr/lib64/libSDL2-2.0.so.0",
            "/usr/local/lib/libSDL2-2.0.so.0",
        ]
    }
}

fn load_sdl() -> Option<libloading::Library> {
    for name in sdl_candidates() {
        if let Ok(library) = unsafe { libloading::Library::new(*name) } {
            return Some(library);
        }
    }
    None
}

/// Every joystick SDL can see, with the GUID, name and layout emulators bind
/// against.  `label` and `mapping` are empty for one SDL has no layout for.
pub fn sdl_pads() -> Vec<Value> {
    let lock = SDL_LOCK.lock();
    let _guard = match lock {
        Ok(guard) => guard,
        Err(_) => return Vec::new(),
    };
    let Some(library) = load_sdl() else {
        return Vec::new();
    };
    unsafe {
        let Ok(init) = library.get::<unsafe extern "C" fn(c_uint) -> c_int>(b"SDL_InitSubSystem\0")
        else {
            return Vec::new();
        };
        if init(SDL_INIT_PADS) != 0 {
            return Vec::new();
        }
        type Text = unsafe extern "C" fn(c_int) -> *const c_char;
        let label_fn = library
            .get::<Text>(b"SDL_GameControllerNameForIndex\0")
            .ok();
        // The caller frees this one.
        let mapping_fn = library
            .get::<Text>(b"SDL_GameControllerMappingForDeviceIndex\0")
            .ok();
        let free = library
            .get::<unsafe extern "C" fn(*mut std::ffi::c_void)>(b"SDL_free\0")
            .ok();
        let owned = |text: *const c_char| match text.is_null() {
            true => String::new(),
            false => CStr::from_ptr(text).to_string_lossy().into_owned(),
        };
        let mut out: Vec<Value> = Vec::new();
        if let (Ok(num), Ok(name_fn), Ok(guid_fn)) = (
            library.get::<unsafe extern "C" fn() -> c_int>(b"SDL_NumJoysticks\0"),
            library
                .get::<unsafe extern "C" fn(c_int) -> *const c_char>(b"SDL_JoystickNameForIndex\0"),
            library.get::<unsafe extern "C" fn(c_int) -> SdlGuid>(b"SDL_JoystickGetDeviceGUID\0"),
        ) {
            let count = num();
            for index in 0..count.clamp(0, 16) {
                let name = owned(name_fn(index));
                let label = label_fn.as_ref().map(|label| owned(label(index)));
                let mapping = mapping_fn.as_ref().map(|mapping| {
                    let pointer = mapping(index);
                    let text = owned(pointer);
                    if let Some(free) = free.as_ref().filter(|_| !pointer.is_null()) {
                        free(pointer.cast_mut().cast());
                    }
                    text
                });
                let guid = guid_fn(index);
                let guid_text: String =
                    guid.data.iter().map(|byte| format!("{byte:02x}")).collect();
                out.push(json!({
                    "index": index,
                    "name": name,
                    "guid": guid_text,
                    "label": label.unwrap_or_default(),
                    "mapping": mapping.unwrap_or_default(),
                }));
            }
        }
        if let Ok(quit) = library.get::<unsafe extern "C" fn(c_uint)>(b"SDL_QuitSubSystem\0") {
            quit(SDL_INIT_PADS);
        }
        out
    }
}

fn normalise_sdl_row(row: &Value) -> Option<Value> {
    let map = row.as_object()?;
    let name = text(map.get("name")).trim().to_string();
    if name.is_empty() {
        return None;
    }
    let mut out: Map<String, Value> = map.clone();
    let guid = text(out.get("guid"));
    let kind_present = out
        .get("kind")
        .map(crate::domain::config::truthy)
        .unwrap_or(false);
    if !kind_present {
        let kind = classify(&name, &guid, false, true);
        out.insert("kind".to_string(), json!(kind));
    }
    if !out.contains_key("kind_label") {
        let kind = text(out.get("kind"));
        out.insert("kind_label".to_string(), json!(kind_label(&kind)));
    }
    out.entry("path".to_string()).or_insert_with(|| json!(""));
    out.entry("source".to_string())
        .or_insert_with(|| json!("sdl"));
    out.entry("guid".to_string()).or_insert_with(|| json!(guid));
    out.entry("capabilities".to_string())
        .or_insert_with(|| json!([]));
    Some(Value::Object(out))
}

fn sdl_rows() -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for row in sdl_pads() {
        if let Some(normalised) = normalise_sdl_row(&row) {
            out.push(normalised);
        }
    }
    out
}

fn detect_controllers_with(root: &Path, linux: bool, sdl: Option<Vec<Value>>) -> Vec<Value> {
    let mut rows = if linux {
        linux_controllers_at(root)
    } else {
        Vec::new()
    };
    let extra = match sdl {
        Some(rows) => rows,
        None => sdl_rows(),
    };
    let mut seen: Vec<String> = rows
        .iter()
        .map(|row| lower(&text(row.get("name"))))
        .collect();
    for row in extra {
        if !row.is_object() {
            continue;
        }
        let Some(normalised) = normalise_sdl_row(&row) else {
            continue;
        };
        let key = lower(&text(normalised.get("name")));
        if seen.contains(&key) {
            continue;
        }
        if seen.iter().any(|existing| {
            !existing.is_empty() && (key.contains(existing) || existing.contains(&key))
        }) {
            continue;
        }
        seen.push(key);
        rows.push(normalised);
    }
    rows
}

/// Every controller this machine can see, kernel rows first.
pub fn detect_controllers() -> Vec<Value> {
    detect_controllers_with(
        Path::new("/sys/class/input"),
        cfg!(target_os = "linux"),
        None,
    )
}

// -- profiles and status ---------------------------------------------------

fn labels_for(profile: &str) -> Value {
    let labels: [(&str, &str); 6] = match profile {
        "keyboard" => [
            ("move", "Arrows"),
            ("accept", "Enter"),
            ("back", "Esc"),
            ("prev", "["),
            ("next", "]"),
            ("start", "1"),
        ],
        "xbox" => [
            ("move", "D-pad"),
            ("accept", "A"),
            ("back", "B"),
            ("prev", "LB"),
            ("next", "RB"),
            ("start", "Start"),
        ],
        "playstation" => [
            ("move", "D-pad"),
            ("accept", "Cross"),
            ("back", "Circle"),
            ("prev", "L1"),
            ("next", "R1"),
            ("start", "Start"),
        ],
        "nintendo" => [
            ("move", "D-pad"),
            ("accept", "A"),
            ("back", "B"),
            ("prev", "L"),
            ("next", "R"),
            ("start", "Start"),
        ],
        "arcade" => [
            ("move", "Stick"),
            ("accept", "Button 1"),
            ("back", "Button 2"),
            ("prev", "L button"),
            ("next", "R button"),
            ("start", "Start"),
        ],
        _ => [
            ("move", "D-pad"),
            ("accept", "A"),
            ("back", "B"),
            ("prev", "LB"),
            ("next", "RB"),
            ("start", "Start"),
        ],
    };
    let mut map: Map<String, Value> = Map::new();
    for (key, value) in labels {
        map.insert(key.to_string(), json!(value));
    }
    Value::Object(map)
}

fn mapping_rows(profile: &str) -> Vec<Value> {
    let labels = labels_for(profile);
    let get = |key: &str| text(labels.get(key));
    let menu = match get("accept") {
        accept if accept.is_empty() => accept,
        accept => format!("Hold {accept}"),
    };
    let rows = [
        ("Move", get("move")),
        ("Play or select", get("accept")),
        ("Menu of a game or platform", menu),
        ("Back", get("back")),
        ("Previous tab", get("prev")),
        ("Next tab", get("next")),
        ("Exit game or leave", get("start")),
    ];
    rows.into_iter()
        .filter(|(_, input)| !input.is_empty())
        .map(|(action, input)| json!({"action": action, "input": input}))
        .collect()
}

pub fn resolve_profile(override_value: &Value, rows: &[Value]) -> String {
    let wanted = lower(&text(Some(override_value)));
    if profile_ids().contains(&wanted.as_str()) && wanted != "auto" && wanted != "generic" {
        return wanted;
    }
    if wanted == "generic" {
        return "generic".to_string();
    }
    for row in rows {
        let kind = text(row.get("kind"));
        if kind_allowed(&kind) {
            return kind;
        }
    }
    "keyboard".to_string()
}

/// The payload Settings and the cabinet read.
pub fn status(override_value: &Value, start_exits_game: bool, rows: &[Value]) -> Value {
    let active = resolve_profile(override_value, rows);
    let wanted = lower(&text(Some(override_value)));
    let override_name = if profile_ids().contains(&wanted.as_str()) {
        wanted
    } else {
        "auto".to_string()
    };
    let profiles: Vec<Value> = PROFILES
        .iter()
        .map(|(id, label)| json!({"id": id, "label": label}))
        .collect();
    json!({
        "profile": active,
        "profile_label": kind_label(&active),
        "override": override_name,
        "controllers": rows,
        "keyboard": rows.is_empty(),
        "labels": labels_for(&active),
        "mappings": mapping_rows(&active),
        "profiles": profiles,
        "start_exits_game": start_exits_game,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-controllers-test-{name}-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write_input_node(
        root: &Path,
        node: &str,
        name: &str,
        key_bits: &[usize],
        abs_bits: &[usize],
    ) {
        let device = root.join(node).join("device");
        fs::create_dir_all(device.join("capabilities")).unwrap();
        fs::create_dir_all(device.join("id")).unwrap();
        fs::write(device.join("name"), format!("{name}\n")).unwrap();
        let cap = |bits: &[usize]| -> String {
            let max = bits.iter().copied().max().unwrap_or(0);
            let words_len = max / 64 + 1;
            let mut words = vec![0u64; words_len];
            for bit in bits {
                words[bit / 64] |= 1u64 << (bit % 64);
            }
            words
                .iter()
                .rev()
                .map(|word| format!("{word:x}"))
                .collect::<Vec<_>>()
                .join(" ")
        };
        fs::write(device.join("capabilities").join("key"), cap(key_bits)).unwrap();
        fs::write(device.join("capabilities").join("abs"), cap(abs_bits)).unwrap();
        fs::write(device.join("id").join("vendor"), "045e\n").unwrap();
        fs::write(device.join("id").join("product"), "028e\n").unwrap();
    }

    #[test]
    fn linux_detection_reads_sysfs_bitmaps_most_significant_word_first() {
        let root = temp_dir("sysfs");
        write_input_node(
            &root,
            "event0",
            "Microsoft X-Box 360 pad",
            &[0x130, 0x131, 0x13B],
            &[0, 1, ABS_HAT0X],
        );
        // A virtual keyboard announces gamepad buttons but has no absolute axis.
        write_input_node(&root, "event1", "RustDesk UInput Keyboard", &[0x130], &[]);
        // A named arcade encoder is a controller even before the axis check.
        write_input_node(&root, "event2", "I-PAC 2", &[0x120], &[0]);

        let rows = linux_controllers_at(&root);
        assert_eq!(rows.len(), 2);
        let pad = &rows[0];
        assert_eq!(pad["name"], json!("Microsoft X-Box 360 pad"));
        assert_eq!(pad["kind"], json!("xbox"));
        assert_eq!(pad["kind_label"], json!("Xbox controller"));
        assert_eq!(pad["path"], json!("/dev/input/event0"));
        assert_eq!(pad["source"], json!("linux"));
        assert_eq!(pad["vendor"], json!("045e"));
        assert_eq!(pad["product"], json!("028e"));
        assert_eq!(
            pad["capabilities"],
            json!(["analog stick", "hat", "face buttons", "start"])
        );
        let encoder = &rows[1];
        assert_eq!(encoder["kind"], json!("arcade"));
        assert_eq!(encoder["kind_label"], json!("Arcade joystick"));
        assert_eq!(
            encoder["capabilities"],
            json!(["analog stick", "keyboard encoder"])
        );
    }

    #[test]
    fn the_cabinet_reads_pads_and_the_device_the_settings_name() {
        let root = temp_dir("pads");
        // #370: direction buttons and a stick, no hat.
        let buttons = [0x130, 0x131, 0x220, 0x221, 0x222, 0x223];
        write_input_node(&root, "event0", "USB Gamepad", &buttons, &[0, 1]);
        write_input_node(&root, "event1", "RustDesk UInput Keyboard", &[0x130], &[]);
        // What a DualSense has beside the pad itself.
        write_input_node(
            &root,
            "event2",
            "DualSense Touchpad",
            &[0x110, 0x14a],
            &[0, 1],
        );
        write_input_node(&root, "event3", "DualSense Motion Sensors", &[], &[0, 1]);
        let found = |wanted: &str| -> Vec<String> {
            let pads = pads_at(&root, wanted).into_iter();
            pads.map(|pad| pad.path).collect()
        };
        assert_eq!(found(""), ["/dev/input/event0"]);
        assert_eq!(found("rustdesk"), ["/dev/input/event1"]);
        assert_eq!(found("/dev/input/event3"), ["/dev/input/event3"]);
        assert!(found("another").is_empty());
        assert!(pads_at(&root.join("none"), "").is_empty());
    }

    #[test]
    fn sdl_rows_normalise_and_dedupe_by_name_and_containment() {
        let root = temp_dir("merge");
        write_input_node(
            &root,
            "event0",
            "Xbox Controller",
            &[0x130],
            &[0, ABS_HAT0X],
        );
        let extra = vec![
            json!({"index": 0, "name": "xbox controller", "guid": "aaaa"}),
            json!({"index": 1, "name": "Xbox Controller (SDL)", "guid": "bbbb"}),
            json!({"index": 2, "name": "Switch Pro Controller", "guid": "0500000000000000"}),
            json!({"index": 3, "name": "   ", "guid": "cccc"}),
        ];
        let rows = detect_controllers_with(&root, true, Some(extra));
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["source"], json!("linux"));
        let sdl = &rows[1];
        assert_eq!(sdl["name"], json!("Switch Pro Controller"));
        assert_eq!(sdl["kind"], json!("nintendo"));
        assert_eq!(sdl["kind_label"], json!("Nintendo Switch controller"));
        assert_eq!(sdl["source"], json!("sdl"));
        assert_eq!(sdl["path"], json!(""));
        assert_eq!(sdl["guid"], json!("0500000000000000"));
        assert_eq!(sdl["capabilities"], json!([]));
        assert_eq!(sdl["index"], json!(2));

        let normalised = normalise_sdl_row(&json!({
            "name": "DualSense Wireless Controller",
            "guid": "054c0ce6",
            "kind": "arcade",
            "kind_label": "",
        }))
        .unwrap();
        assert_eq!(normalised["kind"], json!("arcade"));
        assert_eq!(normalised["kind_label"], json!(""));
    }

    #[test]
    fn classify_matches_the_python_families() {
        assert_eq!(classify("I-PAC 2", "", false, true), "arcade");
        assert_eq!(classify("Sony DualSense", "", false, true), "playstation");
        assert_eq!(
            classify("Nintendo Switch Pro Controller", "", false, true),
            "nintendo"
        );
        assert_eq!(classify("Microsoft X-Box One pad", "", false, true), "xbox");
        assert_eq!(classify("Zero Delay Arcade USB", "", false, true), "arcade");
        assert_eq!(classify("Generic USB HID", "", false, true), "generic");
        assert_eq!(classify("Generic USB HID", "", false, false), "generic");
        assert_eq!(classify("054c:0ce6", "", false, true), "playstation");
    }

    #[test]
    fn status_resolves_profiles_labels_and_mappings() {
        let controllers = vec![
            json!({"name": "Pad", "kind": "xbox"}),
            json!({"name": "Switch", "kind": "nintendo"}),
        ];
        let payload = status(&json!("auto"), true, &controllers);
        assert_eq!(payload["profile"], json!("xbox"));
        assert_eq!(payload["profile_label"], json!("Xbox controller"));
        assert_eq!(payload["override"], json!("auto"));
        assert_eq!(payload["keyboard"], json!(false));
        assert_eq!(payload["start_exits_game"], json!(true));
        assert_eq!(payload["labels"]["accept"], json!("A"));
        assert_eq!(payload["labels"]["prev"], json!("LB"));
        assert_eq!(
            payload["mappings"][0],
            json!({"action": "Move", "input": "D-pad"})
        );
        assert_eq!(
            payload["mappings"][2],
            json!({"action": "Menu of a game or platform", "input": "Hold A"})
        );
        assert_eq!(
            payload["mappings"][6],
            json!({"action": "Exit game or leave", "input": "Start"})
        );
        assert_eq!(
            payload["profiles"][0],
            json!({"id": "auto", "label": "Detect automatically"})
        );
        assert_eq!(payload["profiles"].as_array().unwrap().len(), 6);

        let forced = status(&json!("playstation"), false, &[]);
        assert_eq!(forced["profile"], json!("playstation"));
        assert_eq!(forced["profile_label"], json!("PlayStation controller"));
        assert_eq!(forced["override"], json!("playstation"));
        assert_eq!(forced["keyboard"], json!(true));
        assert_eq!(forced["labels"]["accept"], json!("Cross"));
        assert_eq!(forced["start_exits_game"], json!(false));

        let unknown = status(&json!("bogus"), true, &controllers);
        assert_eq!(unknown["profile"], json!("xbox"));
        assert_eq!(unknown["override"], json!("auto"));

        let generic = status(&json!("generic"), true, &controllers);
        assert_eq!(generic["profile"], json!("generic"));
        assert_eq!(generic["profile_label"], json!("Controller"));
        assert_eq!(generic["labels"]["accept"], json!("A"));

        let keyboard = resolve_profile(&json!("auto"), &[json!({"kind": "generic"})]);
        assert_eq!(keyboard, "keyboard");
        let empty = status(&json!(""), true, &[]);
        assert_eq!(empty["profile"], json!("keyboard"));
        assert_eq!(empty["override"], json!("auto"));
        assert_eq!(empty["labels"]["move"], json!("Arrows"));
        assert_eq!(empty["labels"]["start"], json!("1"));
    }
}
