//! Which platforms a device is likely to run, and how to notice a Pi.
//!
//! These are emulator limits: they move with cores, overclocks and the game.
//! The settings page offers them as a checklist and never applies them.

const TIERS: [&str; 3] = ["pi4", "pi5", "desktop"];

/// 2D consoles and handhelds: fine on a Pi 4 with RetroArch.
const EVERYWHERE: &str = "nes fds snes sfc gb gbc gba genesis megadrive megacd sega32 sega32x \
    mastersystem gamegear sg1000 atari2600 atari5200 atari7800 atari800 lynx pcengine \
    turbografx16 pcenginecd turbografxcd neogeopocket neogeopocketcolor wonderswan \
    wonderswancolor virtualboy c64 amiga amstradcpc zxspectrum msx vectrex intellivision \
    colecovision ngp psx ps1 playstation arcade fbneo mame neogeo cps1 cps2 cps3 naomi";
/// Playable on a Pi 5, marginal on a Pi 4.
const PI5: &str = "n64 nintendo64 dreamcast psp nds nintendods saturn saturnjp";
/// Needs a desktop GPU, or a lot of patience.
const DESKTOP: &str = "gc gamecube wii wiiu ps2 ps3 ps4 xbox xbox360 3ds n3ds switch psvita \
    vita cdi pcfx jaguar 3do";

/// A Pi 5, Pi 500 or Compute Module 5, by its device tree model.
fn is_pi5(model: &str) -> bool {
    model.contains("Raspberry Pi") && (model.contains("Pi 5") || model.contains("Module 5"))
}

pub fn detect_tier() -> &'static str {
    let model = std::fs::read("/proc/device-tree/model").unwrap_or_default();
    let model = String::from_utf8_lossy(&model);
    if is_pi5(&model) {
        "pi5"
    } else if std::path::Path::new("/proc/device-tree").exists() {
        "pi4"
    } else {
        "desktop"
    }
}

/// The tier set in Settings, or this machine's own for anything else.
pub fn effective_tier(configured: &str) -> &'static str {
    let wanted = configured.trim().to_lowercase();
    let known = TIERS.iter().find(|tier| **tier == wanted);
    known.copied().unwrap_or_else(detect_tier)
}

pub fn label(tier: &str) -> &'static str {
    match tier {
        "pi4" => "Raspberry Pi 4",
        "pi5" => "Raspberry Pi 5",
        _ => "desktop",
    }
}

/// The tier a platform needs, or nothing when the tables do not know it.
pub fn platform_tier(keys: &[String]) -> &'static str {
    let tables = [(EVERYWHERE, "pi4"), (PI5, "pi5"), (DESKTOP, "desktop")];
    keys.iter()
        .map(|key| key.trim().to_lowercase())
        .find_map(|key| {
            let table = tables
                .iter()
                .find(|(slugs, _)| slugs.split_whitespace().any(|slug| slug == key));
            table.map(|(_, tier)| *tier)
        })
        .unwrap_or("")
}

pub fn too_heavy(needs: &str, has: &str) -> bool {
    let rank = |tier: &str| TIERS.iter().position(|known| *known == tier);
    matches!((rank(needs), rank(has)), (Some(needs), Some(has)) if needs > has)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_pi_5_board_is_one() {
        for model in [
            "5 Model B Rev 1.0",
            "500 Rev 1.0",
            "Compute Module 5 Rev 1.0",
        ] {
            assert!(is_pi5(&format!("Raspberry Pi {model}\0")), "{model}");
        }
        for model in [
            "4 Model B Rev 1.2",
            "400 Rev 1.0",
            "Compute Module 4 Rev 1.1",
        ] {
            assert!(!is_pi5(&format!("Raspberry Pi {model}\0")), "{model}");
        }
    }

    #[test]
    fn a_platform_is_too_heavy_only_when_the_table_says_so() {
        let tier = |slug: &str| platform_tier(&[String::new(), slug.to_string()]);
        assert_eq!(
            (tier("SNES"), tier("n64"), tier("ps2")),
            ("pi4", "pi5", "desktop")
        );
        assert!(too_heavy(tier("ps2"), "pi5") && !too_heavy(tier("snes"), "pi4"));
        assert!(!too_heavy(tier("unheard-of"), "pi4"));
        assert_eq!(effective_tier("PI4"), "pi4");
        assert_eq!(effective_tier("auto"), detect_tier());
    }
}
