//! Binds the connected pad in the emulators that start bound to a keyboard, or
//! to nothing.  A Steam Deck has no keyboard, so there nothing would respond.
//!
//! Only bindings nobody chose are replaced: a fresh install's, and ones written
//! here for a pad that has changed since.  A Deck's own pad has another
//! identity in Game Mode than on its desktop.

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{json, Map, Value};

use super::inputs::{read_state, utc_iso, write_state};
use super::launching::merge_ini;

/// What a pad's button is before SDL gives it a name.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Raw {
    Button(u32),
    /// The hat, and 1, 2, 4 or 8 for up, right, down or left.
    Hat(u32, u32),
    Axis(u32),
}

/// A pad, as SDL describes it.
pub struct Pad {
    /// The name of the device, and the one emulators show it by.
    name: String,
    pub label: String,
    pub guid: String,
    raw: BTreeMap<String, Raw>,
}

type Bindings = Vec<(String, String)>;

impl Pad {
    /// None for a pad SDL has no layout for: nobody knows which button is which.
    pub fn read(row: &Value) -> Option<Self> {
        let raw = raw_buttons(row["mapping"].as_str()?);
        let text = |key: &str| row[key].as_str().unwrap_or("").trim().to_string();
        let name = text("name");
        let label = [text("label"), name.clone()]
            .into_iter()
            .find(|name| !name.is_empty())?;
        let guid = text("guid");
        (raw.contains_key("a") && guid.len() == 32).then_some(Self {
            name,
            label,
            guid,
            raw,
        })
    }

    pub fn raw(&self, name: &str) -> Option<Raw> {
        self.raw.get(name).copied()
    }

    /// The pad's axes come first where hats are counted as more of them.
    fn axes(&self) -> u32 {
        let axes = self.raw.values().filter_map(|raw| match raw {
            Raw::Axis(axis) => Some(axis + 1),
            _ => None,
        });
        axes.max().unwrap_or(0)
    }
}

/// The buttons in SDL's mapping text: `guid,name,a:b0,dpup:h0.1,leftx:a0,`.
pub fn raw_buttons(mapping: &str) -> BTreeMap<String, Raw> {
    let read = |part: &str| {
        let (name, value) = part.split_once(':')?;
        let value = value.trim_start_matches(['+', '-']).trim_end_matches('~');
        let raw = match value.split_at_checked(1)? {
            ("b", number) => Raw::Button(number.parse().ok()?),
            ("a", number) => Raw::Axis(number.parse().ok()?),
            ("h", number) => {
                let (hat, direction) = number.split_once('.')?;
                Raw::Hat(hat.parse().ok()?, direction.parse().ok()?)
            }
            _ => return None,
        };
        Some((name.to_string(), raw))
    };
    mapping.split(',').skip(2).filter_map(read).collect()
}

fn pairs(rows: &[(&str, &str)]) -> Bindings {
    let own = |(key, value): &(&str, &str)| (key.to_string(), value.to_string());
    rows.iter().map(own).collect()
}

// -- Dolphin ---------------------------------------------------------------

/// Dolphin's own `SDL Gamepad` profile.
const GAMECUBE: &[(&str, &str)] = &[
    ("Buttons/A", "`Button A`"),
    ("Buttons/B", "`Button B`"),
    ("Buttons/X", "`Button X`"),
    ("Buttons/Y", "`Button Y`"),
    ("Buttons/Z", "`Shoulder R`"),
    ("Buttons/Start", "`Start`"),
    ("Main Stick/Up", "`Left Y+`"),
    ("Main Stick/Down", "`Left Y-`"),
    ("Main Stick/Left", "`Left X-`"),
    ("Main Stick/Right", "`Left X+`"),
    ("Main Stick/Calibration", "100.00"),
    ("C-Stick/Up", "`Right Y+`"),
    ("C-Stick/Down", "`Right Y-`"),
    ("C-Stick/Left", "`Right X-`"),
    ("C-Stick/Right", "`Right X+`"),
    ("C-Stick/Calibration", "100.00"),
    ("Triggers/L", "`Trigger L`"),
    ("Triggers/R", "`Trigger R`"),
    ("Triggers/L-Analog", "`Trigger L`"),
    ("Triggers/R-Analog", "`Trigger R`"),
    ("D-Pad/Up", "`Pad N`"),
    ("D-Pad/Down", "`Pad S`"),
    ("D-Pad/Left", "`Pad W`"),
    ("D-Pad/Right", "`Pad E`"),
    ("Rumble/Motor", "`Motor L` | `Motor R`"),
];

/// Dolphin has no pad profile for a Wii Remote.  The right stick points, the
/// right trigger is B, and the left half is the Nunchuk.
const WII: &[(&str, &str)] = &[
    ("Buttons/A", "`Button A`"),
    ("Buttons/B", "`Trigger R` | `Button B`"),
    ("Buttons/1", "`Button X`"),
    ("Buttons/2", "`Button Y`"),
    ("Buttons/-", "`Back`"),
    ("Buttons/+", "`Start`"),
    ("Buttons/Home", "`Guide`"),
    ("D-Pad/Up", "`Pad N`"),
    ("D-Pad/Down", "`Pad S`"),
    ("D-Pad/Left", "`Pad W`"),
    ("D-Pad/Right", "`Pad E`"),
    ("IR/Up", "`Right Y+`"),
    ("IR/Down", "`Right Y-`"),
    ("IR/Left", "`Right X-`"),
    ("IR/Right", "`Right X+`"),
    ("Shake/X", "`Shoulder R`"),
    ("Shake/Y", "`Shoulder R`"),
    ("Shake/Z", "`Shoulder R`"),
    ("Extension", "Nunchuk"),
    ("Nunchuk/Buttons/C", "`Shoulder L`"),
    ("Nunchuk/Buttons/Z", "`Trigger L`"),
    ("Nunchuk/Stick/Up", "`Left Y+`"),
    ("Nunchuk/Stick/Down", "`Left Y-`"),
    ("Nunchuk/Stick/Left", "`Left X-`"),
    ("Nunchuk/Stick/Right", "`Left X+`"),
    ("Nunchuk/Stick/Calibration", "100.00"),
    ("Rumble/Motor", "`Motor L` | `Motor R`"),
];

fn dolphin(pad: &Pad, buttons: &[(&str, &str)]) -> Bindings {
    let mut out = vec![("Device".to_string(), format!("SDL/0/{}", pad.label))];
    out.extend(pairs(buttons));
    out
}

// -- PCSX2 and DuckStation ---------------------------------------------------

/// The names both programs have for everything but the four face buttons.
const PLAYSTATION: &[(&str, &str)] = &[
    ("Up", "SDL-0/DPadUp"),
    ("Right", "SDL-0/DPadRight"),
    ("Down", "SDL-0/DPadDown"),
    ("Left", "SDL-0/DPadLeft"),
    ("Select", "SDL-0/Back"),
    ("Start", "SDL-0/Start"),
    ("L1", "SDL-0/LeftShoulder"),
    ("L2", "SDL-0/+LeftTrigger"),
    ("R1", "SDL-0/RightShoulder"),
    ("R2", "SDL-0/+RightTrigger"),
    ("L3", "SDL-0/LeftStick"),
    ("R3", "SDL-0/RightStick"),
    ("LUp", "SDL-0/-LeftY"),
    ("LRight", "SDL-0/+LeftX"),
    ("LDown", "SDL-0/+LeftY"),
    ("LLeft", "SDL-0/-LeftX"),
    ("RUp", "SDL-0/-RightY"),
    ("RRight", "SDL-0/+RightX"),
    ("RDown", "SDL-0/+RightY"),
    ("RLeft", "SDL-0/-RightX"),
    ("LargeMotor", "SDL-0/LargeMotor"),
    ("SmallMotor", "SDL-0/SmallMotor"),
];

fn playstation(face: [&str; 4]) -> Bindings {
    let mut out = pairs(PLAYSTATION);
    for (key, name) in ["Triangle", "Circle", "Cross", "Square"].iter().zip(face) {
        out.push((key.to_string(), format!("SDL-0/{name}")));
    }
    out
}

// -- melonDS and Snes9x --------------------------------------------------------

/// Nintendo's buttons, by where they sit on the pad and not by letter.
const NINTENDO: &[(&str, &str)] = &[
    ("A", "b"),
    ("B", "a"),
    ("X", "y"),
    ("Y", "x"),
    ("L", "leftshoulder"),
    ("R", "rightshoulder"),
    ("Select", "back"),
    ("Start", "start"),
];

/// Each direction's d-pad button, stick axis, and whether that is its low end.
const DIRECTIONS: &[(&str, &str, &str, bool)] = &[
    ("Up", "dpup", "lefty", true),
    ("Down", "dpdown", "lefty", false),
    ("Left", "dpleft", "leftx", true),
    ("Right", "dpright", "leftx", false),
];

/// melonDS packs a button and an axis into one number, so the d-pad and the
/// stick both move (`EmuInstance::joystickButtonDown`).
fn melonds(pad: &Pad) -> Bindings {
    let button = |name: &str| match pad.raw(name) {
        Some(Raw::Button(number)) => number,
        Some(Raw::Hat(hat, direction)) => 0x100 | (hat << 4) | direction,
        // An axis that rests at its low end, as a trigger does.
        Some(Raw::Axis(axis)) => 0x1ffff | (2 << 20) | (axis << 24),
        None => 0xffff,
    };
    let mut out = Bindings::new();
    let mut add = |key: &str, value: u32| {
        if value != 0xffff {
            out.push((key.to_string(), value.to_string()));
        }
    };
    for (key, name) in NINTENDO {
        add(key, button(name));
    }
    for (key, name, stick, low) in DIRECTIONS {
        let axis = match pad.raw(stick) {
            Some(Raw::Axis(axis)) => 0x10000 | (u32::from(*low) << 20) | (axis << 24),
            _ => 0,
        };
        add(key, button(name) | axis);
    }
    out
}

/// Snes9x has one input to a button.  It counts a hat as two more axes, up and
/// right being their high ends.
fn snes9x(pad: &Pad) -> Bindings {
    let axis = |number: u32, high: bool| {
        let end = if high { '+' } else { '-' };
        format!("Joystick 1 Axis {number} {end} 50%")
    };
    let input = |name: &str| match pad.raw(name)? {
        Raw::Button(number) => Some(format!("Joystick 1 Button {number}")),
        Raw::Axis(number) => Some(axis(number, true)),
        Raw::Hat(hat, direction) => {
            let sideways = u32::from(matches!(direction, 2 | 8));
            let number = pad.axes() + hat * 2 + sideways;
            Some(axis(number, matches!(direction, 1 | 2)))
        }
    };
    let names = NINTENDO.iter().copied();
    let names = names.chain(DIRECTIONS.iter().map(|(key, name, ..)| (*key, *name)));
    let bound = names.filter_map(|(key, name)| Some((key.to_string(), input(name)?)));
    bound.collect()
}

/// mGBA knows pads by name, from a list that lacks a Steam Deck's.  It counts a
/// stick's throw from -32768 to 32767, and numbers the d-pad's four keys.
fn mgba(pad: &Pad) -> Bindings {
    let mut out = Bindings::new();
    let mut add = |key: String, value: String| out.push((key, value));
    let keys = NINTENDO.iter().filter(|(key, _)| !["X", "Y"].contains(key));
    for (key, name) in keys {
        match pad.raw(name) {
            Some(Raw::Button(number)) => add(format!("key{key}"), number.to_string()),
            Some(Raw::Axis(axis)) => {
                add(format!("axis{key}Axis"), format!("+{axis}"));
                add(format!("axis{key}Value"), "12288".into());
            }
            _ => {}
        }
    }
    for ((key, name, stick, low), number) in DIRECTIONS.iter().zip([6, 7, 5, 4]) {
        match pad.raw(name) {
            Some(Raw::Hat(hat, _)) => add(format!("hat{hat}{key}"), number.to_string()),
            Some(Raw::Button(button)) => add(format!("key{key}"), button.to_string()),
            _ => {}
        }
        if let Some(Raw::Axis(axis)) = pad.raw(stick) {
            let end = if *low { "-" } else { "+" };
            let turn = if *low { "-12288" } else { "12288" };
            add(format!("axis{key}Axis"), format!("{end}{axis}"));
            add(format!("axis{key}Value"), turn.into());
        }
    }
    out
}

// -- Settings files with sections ----------------------------------------------

/// One section of one settings file, and how to tell that nobody bound it.
struct Section {
    file: PathBuf,
    /// A section that has to be there too: melonDS cannot save a table that
    /// only its inner tables name.
    outer: Option<&'static str>,
    name: String,
    wanted: Bindings,
    /// Whether this value is what a fresh install has.
    fresh: fn(&str, &str) -> bool,
}

fn sections(emulator: &str, home: &Path, sandboxed: bool, pad: &Pad) -> Vec<Section> {
    let file = |app: &str, inside: &str, native: &str| match sandboxed {
        true => home.join(".var/app").join(app).join("config").join(inside),
        false => home.join(native),
    };
    let one = |file, name: &str, wanted, fresh| {
        vec![Section {
            file,
            outer: name.starts_with("Instance0.").then_some("Instance0"),
            name: name.to_string(),
            wanted,
            fresh,
        }]
    };
    let keyboard = |_: &str, value: &str| value.is_empty() || value.starts_with("Keyboard/");
    match emulator {
        "dolphin" => {
            // Its default device is the X server's keyboard and mouse.
            let fresh = |key: &str, value: &str| key != "Device" || value.starts_with("XInput2/");
            let folder = file(
                "org.DolphinEmu.dolphin-emu",
                "dolphin-emu",
                ".config/dolphin-emu",
            );
            let rows = [
                ("GCPadNew.ini", "GCPad1", GAMECUBE),
                ("WiimoteNew.ini", "Wiimote1", WII),
            ];
            let rows = rows.map(|(file, name, buttons)| Section {
                file: folder.join(file),
                outer: None,
                name: name.to_string(),
                wanted: dolphin(pad, buttons),
                fresh,
            });
            rows.into()
        }
        "pcsx2" => {
            let path = "PCSX2/inis/PCSX2.ini";
            let path = file("net.pcsx2.PCSX2", path, ".config/PCSX2/inis/PCSX2.ini");
            let face = ["FaceNorth", "FaceEast", "FaceSouth", "FaceWest"];
            one(path, "Pad1", playstation(face), keyboard)
        }
        "duckstation" => {
            let path = file(
                "org.duckstation.DuckStation",
                "duckstation/settings.ini",
                ".local/share/duckstation/settings.ini",
            );
            one(path, "Pad1", playstation(["Y", "B", "A", "X"]), keyboard)
        }
        "melonds" => {
            let path = "melonDS/melonDS.toml";
            let path = file("net.kuribo64.melonDS", path, ".config/melonDS/melonDS.toml");
            one(path, "Instance0.Joystick", melonds(pad), |_, value| {
                value == "-1"
            })
        }
        "mgba" => {
            let path = file("io.mgba.mGBA", "mgba/config.ini", ".config/mgba/config.ini");
            let name = format!("gba.input-profile.{}", pad.name);
            one(path, &name, mgba(pad), |_, value| {
                value.is_empty() || value == "-1"
            })
        }
        "snes9x" => {
            let path = "snes9x/snes9x.conf";
            let path = file("com.snes9x.Snes9x", path, ".config/snes9x/snes9x.conf");
            one(path, "Joypad 0", snes9x(pad), |_, value| {
                value.is_empty() || value == "Unset" || value.starts_with("Keyboard")
            })
        }
        _ => Vec::new(),
    }
}

/// The settings in one section of an INI or simple TOML file.
pub(super) fn section_values(text: &str, name: &str) -> BTreeMap<String, String> {
    let header = format!("[{name}]");
    let lines = text.lines().map(str::trim);
    let inside = lines
        .skip_while(|line| !line.eq_ignore_ascii_case(&header))
        .skip(1)
        .take_while(|line| !(line.starts_with('[') && line.ends_with(']')));
    inside
        .filter_map(|line| line.split_once('='))
        .map(|(key, value)| (key.trim().to_string(), value.trim().to_string()))
        .collect()
}

// -- What was written before -----------------------------------------------------

/// Whose bindings a file has.
#[derive(Debug, PartialEq)]
enum Owner {
    /// The connected pad is bound already.
    Ready,
    /// Nobody's yet, or this app's for a pad that has changed.
    Ours,
    /// Somebody bound a pad, or went back to the keyboard after this app had.
    Theirs,
}

/// `now` is what the file has for each wanted key, `before` what this app last
/// wrote there.  An emulator writes a stick's calibration its own way.
fn owner(
    wanted: &Bindings,
    now: &BTreeMap<String, String>,
    before: Option<&Map<String, Value>>,
    fresh: impl Fn(&str, &str) -> bool,
) -> Owner {
    let has = |key: &str, value: &str| {
        key.ends_with("/Calibration") || now.get(key).is_some_and(|now| now == value)
    };
    if wanted.iter().all(|(key, value)| has(key, value)) {
        return Owner::Ready;
    }
    let untouched = |before: &Map<String, Value>| {
        before
            .iter()
            .all(|(key, value)| has(key, value.as_str().unwrap_or("")))
    };
    // A file that lost every one of them was reset, not set by hand.
    let gone = !wanted.iter().any(|(key, _)| now.contains_key(key));
    let ours = match before {
        Some(before) => gone || untouched(before),
        None => wanted
            .iter()
            .all(|(key, _)| now.get(key).is_none_or(|value| fresh(key, value))),
    };
    if ours {
        Owner::Ours
    } else {
        Owner::Theirs
    }
}

/// The file as it was before this app first changed it, kept beside it.
fn write_with_backup(path: &Path, text: &str) -> std::io::Result<()> {
    if let Some(folder) = path.parent() {
        fs::create_dir_all(folder)?;
    }
    let mut backup = path.as_os_str().to_owned();
    backup.push(".rommarcade.bak");
    if path.is_file() && !Path::new(&backup).exists() {
        fs::copy(path, &backup)?;
    }
    super::saves::write_atomic(path, text.as_bytes())
}

// -- Cemu ------------------------------------------------------------------------

/// Cemu's buttons and SDL's, by number: `VPADController::ButtonId` and
/// `Controller::Buttons2`.  This is the layout Cemu's own dialog gives an SDL pad.
const CEMU: [(u8, u8); 24] = [
    (1, 1),   // A
    (2, 0),   // B
    (3, 3),   // X
    (4, 2),   // Y
    (5, 9),   // L
    (6, 10),  // R
    (7, 42),  // ZL
    (8, 43),  // ZR
    (9, 6),   // +
    (10, 4),  // -
    (11, 11), // up
    (12, 12), // down
    (13, 13), // left
    (14, 14), // right
    (15, 7),  // left stick, pressed
    (16, 8),  // right stick, pressed
    (17, 45), // left stick, up to right
    (18, 39),
    (19, 44),
    (20, 38),
    (21, 47), // right stick, up to right
    (22, 41),
    (23, 46),
    (24, 40),
];

fn cemu_file(home: &Path, sandboxed: bool) -> PathBuf {
    let folder = match sandboxed {
        true => ".var/app/info.cemu.Cemu/config/Cemu",
        false => ".config/Cemu",
    };
    home.join(folder).join("controllerProfiles/controller0.xml")
}

fn cemu_profile(pad: &Pad, uuid: &str) -> String {
    let label = pad.label.replace('&', "&amp;").replace('<', "&lt;");
    let entry = |(button, input): (u8, u8)| {
        format!(
            "\t\t\t<entry>\n\t\t\t\t<mapping>{button}</mapping>\n\t\t\t\t<button>{input}</button>\n\
             \t\t\t</entry>\n"
        )
    };
    let entries: String = CEMU.into_iter().map(entry).collect();
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<emulated_controller>\n\
         \t<type>Wii U GamePad</type>\n\t<controller>\n\t\t<api>SDLController</api>\n\
         \t\t<uuid>{uuid}</uuid>\n\t\t<display_name>{label}</display_name>\n\
         \t\t<mappings>\n{entries}\t\t</mappings>\n\t</controller>\n</emulated_controller>\n"
    )
}

/// The file with this pad bound, if that is this app's to do.
fn cemu(text: &str, pad: &Pad, before: Option<&Map<String, Value>>) -> (Owner, String, Bindings) {
    // SDL numbers equal pads from 0.
    let uuid = format!("0_{}", pad.guid);
    let wanted = vec![("uuid".to_string(), uuid.clone())];
    let bound = text
        .split_once("<uuid>")
        .and_then(|(_, rest)| rest.split_once("</uuid>"));
    let now = bound.map(|(uuid, _)| ("uuid".to_string(), uuid.trim().to_string()));
    let now: BTreeMap<_, _> = now.into_iter().collect();
    let owner = owner(&wanted, &now, before, |_, _| false);
    // The same pad under another identity keeps what was changed about it.
    let text = match (now.get("uuid"), before) {
        (Some(old), Some(_)) => text.replace(old.as_str(), &uuid),
        _ => cemu_profile(pad, &uuid),
    };
    (owner, text, wanted)
}

// -- Ryujinx -----------------------------------------------------------------------

fn ryujinx_file(home: &Path) -> PathBuf {
    home.join(".config/Ryujinx/Config.json")
}

/// The pad's id in Ryujinx: its SDL identity in .NET's byte order, without the
/// checksum of its name (`SDL3GamepadDriver.GenerateGamepadId`).
fn ryujinx_profiles(config: &Path) -> usize {
    let file = config.with_file_name("system/Profiles.json");
    let profiles = fs::read_to_string(file).unwrap_or_default();
    let profiles: Value = serde_json::from_str(&profiles).unwrap_or_default();
    profiles["profiles"].as_array().map_or(0, Vec::len)
}

fn ryujinx_id(guid: &str) -> String {
    let part = |from: usize, to: usize| &guid[from..to];
    format!(
        "0-0000{}{}-{}{}-{}-{}-{}",
        part(2, 4),
        part(0, 2),
        part(10, 12),
        part(8, 10),
        part(12, 16),
        part(16, 20),
        part(20, 32)
    )
}

fn ryujinx_pad(pad: &Pad, id: &str) -> Value {
    let stick = |side: &str| {
        json!({
            "joystick": side, "stick_button": format!("{side}Stick"), "invert_stick_x": false,
            "invert_stick_y": false, "rotate90_cw": false,
        })
    };
    json!({
        "left_joycon_stick": stick("Left"),
        "right_joycon_stick": stick("Right"),
        "deadzone_left": 0.1, "deadzone_right": 0.1, "range_left": 1, "range_right": 1,
        "trigger_threshold": 0.5,
        "motion": {
            "motion_backend": "GamepadDriver", "sensitivity": 100, "gyro_deadzone": 1,
            "enable_motion": true,
        },
        "rumble": {"strong_rumble": 1, "weak_rumble": 1, "enable_rumble": true},
        "left_joycon": {
            "button_minus": "Back", "button_l": "LeftShoulder", "button_zl": "LeftTrigger",
            "button_sl": "Unbound", "button_sr": "Unbound", "dpad_up": "DpadUp",
            "dpad_down": "DpadDown", "dpad_left": "DpadLeft", "dpad_right": "DpadRight",
        },
        "right_joycon": {
            "button_plus": "Start", "button_r": "RightShoulder", "button_zr": "RightTrigger",
            "button_sl": "Unbound", "button_sr": "Unbound", "button_x": "Y", "button_b": "A",
            "button_y": "X", "button_a": "B",
        },
        // The name every version knows; newer ones write GamepadSDL3.
        "version": 1, "backend": "GamepadSDL2", "id": id, "name": pad.label,
        "controller_type": "ProController", "player_index": "Player1",
        "enable_dynamic_gamepad_swap": false,
    })
}

fn ryujinx(
    config: &mut Value,
    pad: &Pad,
    before: Option<&Map<String, Value>>,
) -> (Owner, Bindings) {
    let id = ryujinx_id(&pad.guid);
    let wanted = vec![("id".to_string(), id.clone())];
    let players = config["input_config"].as_array().cloned();
    let mut players = players.unwrap_or_default();
    let first = players
        .iter()
        .position(|row| row["player_index"] == "Player1");
    let now = first.map(|at| {
        let row = &players[at];
        let id = match row["backend"].as_str() {
            Some("WindowKeyboard") => "keyboard",
            _ => row["id"].as_str().unwrap_or(""),
        };
        ("id".to_string(), id.to_string())
    });
    let now: BTreeMap<_, _> = now.into_iter().collect();
    let owner = owner(&wanted, &now, before, |_, value| value == "keyboard");
    match first {
        // The same pad under another identity keeps what was changed about it.
        Some(at) if before.is_some() => players[at]["id"] = json!(id),
        Some(at) => players[at] = ryujinx_pad(pad, &id),
        None => players.push(ryujinx_pad(pad, &id)),
    }
    config["input_config"] = json!(players);
    // From 1.4 a second list says which devices each player has.
    let assigned = config["player_input_assignments"].as_array_mut();
    for row in assigned.into_iter().flatten() {
        if row["player_index"] == "Player1" {
            row["devices"] = json!([{"type": "Controller", "id": id, "profile_name": null}]);
        }
    }
    (owner, wanted)
}

// -- Before a launch -----------------------------------------------------------------

/// Bind the first pad SDL knows.  Null for an emulator that finds pads itself.
pub fn prepare(
    emulator: &str,
    sandboxed: bool,
    home: &Path,
    data_root: &Path,
    pads: &[Value],
) -> Value {
    const HANDLED: [&str; 8] = [
        "dolphin",
        "mgba",
        "pcsx2",
        "duckstation",
        "melonds",
        "snes9x",
        "cemu",
        "ryujinx",
    ];
    if !HANDLED.contains(&emulator) {
        return Value::Null;
    }
    let Some(pad) = pads.iter().find_map(Pad::read) else {
        let reason = "No controller is connected, so the emulator keeps its own bindings.";
        return json!({"changed": false, "reason": reason});
    };
    let mut state = read_state(Some(data_root));
    let mut changed = false;
    let mut reason = String::new();
    // One file: whose it is, what to write, and what to remember.
    let mut settle = |file: &Path, key: String, owner: Owner, text: &str, wanted: Bindings| {
        match owner {
            Owner::Ready => return,
            Owner::Theirs => {
                reason = "This emulator's controls were set by somebody, so they stay as they are."
                    .into();
                return;
            }
            Owner::Ours => {}
        }
        if let Err(error) = write_with_backup(file, text) {
            reason = format!("{} could not be written: {error}", file.display());
            return;
        }
        let bindings: Map<_, _> = wanted
            .into_iter()
            .map(|(key, value)| (key, json!(value)))
            .collect();
        state.insert(key, json!({"bindings": bindings, "at": utc_iso()}));
        changed = true;
    };
    let kept = read_state(Some(data_root));
    let before = |key: &str| kept.get(key).and_then(|row| row["bindings"].as_object());
    let read = |file: &Path| fs::read_to_string(file).unwrap_or_default();

    for section in sections(emulator, home, sandboxed, &pad) {
        let key = section.file.to_string_lossy().into_owned();
        let text = read(&section.file);
        let now = section_values(&text, &section.name);
        let owner = owner(&section.wanted, &now, before(&key), section.fresh);
        let rows: Vec<_> = section
            .wanted
            .iter()
            .map(|(key, value)| (key.as_str(), value.as_str()))
            .collect();
        let outer = section.outer.iter().map(|outer| (*outer, &[][..]));
        let parts: Vec<_> = outer.chain([(section.name.as_str(), &rows[..])]).collect();
        let text = merge_ini(&text, &parts);
        settle(&section.file, key, owner, &text, section.wanted);
    }
    if emulator == "cemu" {
        let file = cemu_file(home, sandboxed);
        let key = file.to_string_lossy().into_owned();
        let (owner, text, wanted) = cemu(&read(&file), &pad, before(&key));
        settle(&file, key, owner, &text, wanted);
    }
    if emulator == "ryujinx" {
        let file = ryujinx_file(home);
        let key = file.to_string_lossy().into_owned();
        // Ryujinx resets a file that lacks settings, so it writes the first.
        match serde_json::from_str::<Value>(&read(&file)) {
            Ok(mut config) if config.is_object() => {
                let (owner, wanted) = ryujinx(&mut config, &pad, before(&key));
                // Some games ask who is playing, in a window no pad reaches.
                if ryujinx_profiles(&file) < 2 && config["skip_user_profiles"] == false {
                    config["skip_user_profiles"] = json!(true);
                }
                let text = serde_json::to_string_pretty(&config).unwrap_or_default();
                settle(&file, key, owner, &text, wanted);
            }
            _ => {
                reason =
                    "Ryujinx has no settings yet; its controls are set at the next start.".into();
            }
        }
    }
    if changed {
        write_state(data_root, &state);
        reason.clear();
    }
    json!({"changed": changed, "profile": format!("SDL: {}", pad.label), "reason": reason})
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A Steam Deck's own pad on its desktop, as SDL 2 and 3 both report it.
    fn deck() -> Value {
        json!({
            "index": 0, "name": "Steam Deck", "label": "Steam Deck Controller",
            "guid": "0300f617de2800000512000000016800",
            "mapping": "0300f617de2800000512000000016800,Steam Deck Controller,a:b0,b:b1,back:b4,\
                dpdown:h0.4,dpleft:h0.8,dpright:h0.2,dpup:h0.1,guide:b5,leftshoulder:b9,\
                leftstick:b7,lefttrigger:a4,leftx:a0,lefty:a1,misc1:b11,rightshoulder:b10,\
                rightstick:b8,righttrigger:a5,rightx:a2,righty:a3,start:b6,x:b2,y:b3,",
        })
    }

    /// The same Deck in Game Mode, where Steam puts its own pad in front.
    fn game_mode() -> Value {
        let mut pad = deck();
        pad["label"] = json!("Steam Virtual Gamepad");
        pad["guid"] = json!("0300fd6ade280000ff11000001000000");
        pad
    }

    struct Machine {
        home: PathBuf,
        data: PathBuf,
    }

    impl Machine {
        fn new() -> Self {
            let root =
                std::env::temp_dir().join(format!("rommarcade-pads-{}", uuid::Uuid::new_v4()));
            fs::create_dir_all(&root).unwrap();
            Self {
                home: root.join("home"),
                data: root.join("data"),
            }
        }
        fn play(&self, emulator: &str, pad: Value) -> Value {
            prepare(emulator, true, &self.home, &self.data, &[pad])
        }
        fn path(&self, file: &str) -> PathBuf {
            self.home.join(".var/app").join(file)
        }
        fn text(&self, file: &str) -> String {
            fs::read_to_string(self.path(file)).unwrap()
        }
        fn write(&self, file: &str, text: &str) {
            let path = self.path(file);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, text).unwrap();
        }
        fn value(&self, file: &str, section: &str, key: &str) -> String {
            section_values(&self.text(file), section)[key].clone()
        }
    }

    const PCSX2: &str = "net.pcsx2.PCSX2/config/PCSX2/inis/PCSX2.ini";
    const GAMECUBE_FILE: &str = "org.DolphinEmu.dolphin-emu/config/dolphin-emu/GCPadNew.ini";

    #[test]
    fn a_keyboard_is_replaced_and_other_settings_stay() {
        let machine = Machine::new();
        machine.write(
            PCSX2,
            "[UI]\nSettingsVersion = 1\n\n[Pad1]\nType = DualShock2\nCross = Keyboard/K\n\n[Pad2]\nCross = Keyboard/K\n",
        );
        assert_eq!(machine.play("pcsx2", deck())["changed"], true);
        assert_eq!(machine.value(PCSX2, "Pad1", "Cross"), "SDL-0/FaceSouth");
        assert_eq!(machine.value(PCSX2, "Pad1", "Type"), "DualShock2");
        assert_eq!(machine.value(PCSX2, "Pad2", "Cross"), "Keyboard/K");
        assert_eq!(machine.value(PCSX2, "UI", "SettingsVersion"), "1");
        assert_eq!(machine.play("pcsx2", deck())["changed"], false);
    }

    #[test]
    fn a_persons_own_bindings_stay() {
        let machine = Machine::new();
        machine.write(PCSX2, "[Pad1]\nCross = SDL-0/FaceEast\n");
        let told = machine.play("pcsx2", deck());
        assert_eq!(told["changed"], false);
        assert!(told["reason"].as_str().unwrap().contains("set by somebody"));
        assert_eq!(machine.value(PCSX2, "Pad1", "Cross"), "SDL-0/FaceEast");

        // Back on the keyboard after this app had bound a pad: a choice too.
        let machine = Machine::new();
        machine.play("pcsx2", deck());
        let text = machine.text(PCSX2);
        machine.write(PCSX2, &text.replace("SDL-0/FaceSouth", "Keyboard/K"));
        assert_eq!(machine.play("pcsx2", deck())["changed"], false);
        assert_eq!(machine.value(PCSX2, "Pad1", "Cross"), "Keyboard/K");

        // An emulator that lost its settings has no choice left to keep.
        machine.write(PCSX2, "");
        assert_eq!(machine.play("pcsx2", deck())["changed"], true);
        assert_eq!(machine.value(PCSX2, "Pad1", "Cross"), "SDL-0/FaceSouth");
    }

    #[test]
    fn a_decks_other_mode_is_bound_again() {
        let machine = Machine::new();
        let device = || machine.value(GAMECUBE_FILE, "GCPad1", "Device");
        machine.write(
            GAMECUBE_FILE,
            "[GCPad1]\nDevice = XInput2/0/Virtual core pointer\nButtons/A = `X`\n[GCPad2]\n",
        );
        machine.play("dolphin", deck());
        assert_eq!(device(), "SDL/0/Steam Deck Controller");
        // Dolphin writes a stick's shape its own way when it closes.
        let text = machine.text(GAMECUBE_FILE);
        machine.write(
            GAMECUBE_FILE,
            &text.replace("Calibration = 100.00", "Calibration = 100.00 100.00"),
        );
        assert_eq!(machine.play("dolphin", game_mode())["changed"], true);
        assert_eq!(device(), "SDL/0/Steam Virtual Gamepad");
        let remote = "org.DolphinEmu.dolphin-emu/config/dolphin-emu/WiimoteNew.ini";
        assert_eq!(
            machine.value(remote, "Wiimote1", "Device"),
            "SDL/0/Steam Virtual Gamepad"
        );
    }

    #[test]
    fn numbers_come_from_the_pads_own_layout() {
        let machine = Machine::new();
        machine.play("melonds", deck());
        let ds = |key| {
            let file = "net.kuribo64.melonDS/config/melonDS/melonDS.toml";
            machine.value(file, "Instance0.Joystick", key)
        };
        assert_eq!(
            (ds("A"), ds("B"), ds("L")),
            ("1".into(), "0".into(), "9".into())
        );
        // The hat's up, or the left stick's second axis at its low end.
        assert_eq!(
            ds("Up"),
            (0x101 | 0x10000 | (1 << 20) | (1 << 24)).to_string()
        );
        assert_eq!(ds("Right"), (0x102 | 0x10000).to_string());

        let text = machine.text("net.kuribo64.melonDS/config/melonDS/melonDS.toml");
        assert!(text.starts_with("[Instance0]\n"), "{text}");

        machine.play("mgba", deck());
        let gba = |key| {
            let file = "io.mgba.mGBA/config/mgba/config.ini";
            machine.value(file, "gba.input-profile.Steam Deck", key)
        };
        assert_eq!((gba("keyA"), gba("keyL")), ("1".into(), "9".into()));
        assert_eq!((gba("hat0Up"), gba("hat0Left")), ("6".into(), "5".into()));
        assert_eq!(
            (gba("axisUpAxis"), gba("axisUpValue")),
            ("-1".into(), "-12288".into())
        );

        machine.play("snes9x", deck());
        let snes = |key| {
            let file = "com.snes9x.Snes9x/config/snes9x/snes9x.conf";
            machine.value(file, "Joypad 0", key)
        };
        assert_eq!(snes("B"), "Joystick 1 Button 0");
        assert_eq!(snes("Up"), "Joystick 1 Axis 6 + 50%");
        assert_eq!(snes("Down"), "Joystick 1 Axis 6 - 50%");
        assert_eq!(snes("Left"), "Joystick 1 Axis 7 - 50%");
        assert_eq!(snes("Right"), "Joystick 1 Axis 7 + 50%");
    }

    #[test]
    fn cemu_gets_a_profile_and_keeps_changes_to_it() {
        let file = "info.cemu.Cemu/config/Cemu/controllerProfiles/controller0.xml";
        let machine = Machine::new();
        machine.play("cemu", deck());
        let text = machine.text(file);
        assert!(text.contains("<uuid>0_0300f617de2800000512000000016800</uuid>"));
        assert!(text.contains("<mapping>1</mapping>\n\t\t\t\t<button>1</button>"));
        machine.write(
            file,
            &text.replace("<button>9</button>", "<button>10</button>"),
        );
        machine.play("cemu", game_mode());
        let text = machine.text(file);
        assert!(text.contains("<uuid>0_0300fd6ade280000ff11000001000000</uuid>"));
        assert!(!text.contains("<button>9</button>"));

        let machine = Machine::new();
        machine.write(file, "<uuid>0_somebodys</uuid>");
        assert_eq!(machine.play("cemu", deck())["changed"], false);
    }

    #[test]
    fn ryujinx_binds_player_one_in_both_its_lists() {
        let machine = Machine::new();
        let path = ryujinx_file(&machine.home);
        // Its first start writes the file.
        assert_eq!(machine.play("ryujinx", deck())["changed"], false);
        assert!(!path.exists());
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        let config = json!({
            "version": 73, "vsync": true, "skip_user_profiles": false,
            "input_config": [{"backend": "WindowKeyboard", "id": "0", "player_index": "Player1"}],
            "player_input_assignments": [{
                "player_index": "Player1", "devices": [{"type": "Keyboard", "id": "0"}],
            }],
        });
        fs::write(&path, config.to_string()).unwrap();
        assert_eq!(machine.play("ryujinx", deck())["changed"], true);
        let config: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        let id = "0-00000003-28de-0000-0512-000000016800";
        assert_eq!(config["input_config"][0]["id"], id);
        assert_eq!(config["input_config"][0]["right_joycon"]["button_a"], "B");
        let devices = &config["player_input_assignments"][0]["devices"];
        assert_eq!(devices[0]["id"], id);
        assert_eq!(devices[0]["type"], "Controller");
        assert_eq!(config["vsync"], true);
        assert_eq!(config["skip_user_profiles"], true);

        // With somebody else to choose, the question stays.
        let system = path.with_file_name("system");
        fs::create_dir_all(&system).unwrap();
        let two = r#"{"profiles": [{"name": "A"}, {"name": "B"}]}"#;
        fs::write(system.join("Profiles.json"), two).unwrap();
        let mut asks = config.clone();
        asks["skip_user_profiles"] = json!(false);
        fs::write(&path, asks.to_string()).unwrap();
        assert_eq!(machine.play("ryujinx", game_mode())["changed"], true);
        let config: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(config["skip_user_profiles"], false);
    }

    #[test]
    fn a_pad_sdl_has_no_layout_for_changes_nothing() {
        let machine = Machine::new();
        let mut pad = deck();
        pad["mapping"] = json!("");
        assert_eq!(machine.play("pcsx2", pad)["changed"], false);
        assert!(!machine.path(PCSX2).exists());
        assert!(machine.play("retroarch", deck()).is_null());
    }
}
