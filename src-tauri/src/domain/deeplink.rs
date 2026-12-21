//! Deep links: `rommarcade://open?rom=…&platform=…&name=…&play=1`,
//! ported from `rommarcade/deeplink.py`.  A link names a game or a platform;
//! the Tauri shell's URL handler pushes targets here and the page takes them
//! once, which is what keeps a reload from navigating again.

use serde_json::{json, Value};

pub const SCHEME: &str = "rommarcade";

/// `parse_deeplink`: a `rommarcade://open|play` URL to a target object.
/// Errors are the Python `DeepLinkError` sentences.
pub fn parse_deeplink(raw: &str) -> Result<Value, String> {
    let text = raw.trim();
    if text.is_empty() {
        return Err("An empty deep link.".to_string());
    }
    let lower = text.to_lowercase();
    let (action, query) = if lower.starts_with("rommarcade://") {
        let rest = &text["rommarcade://".len()..];
        let (base, query) = split_fragment_query(rest);
        let (netloc, path) = match base.split_once('/') {
            Some((netloc, path)) => (netloc, path),
            None => (base, ""),
        };
        let action = if !netloc.is_empty() {
            netloc.to_string()
        } else {
            path.trim_matches('/').to_string()
        };
        (action, query)
    } else if lower.starts_with("rommarcade:") {
        let rest = &text["rommarcade:".len()..];
        let (base, query) = split_fragment_query(rest);
        (base.trim_matches('/').to_string(), query)
    } else {
        return Err(format!("A RomMArcade link starts with {SCHEME}://"));
    };
    let action = action.to_lowercase();
    // An arcade's setup code (#626): the page opens the link screen with it.
    if action == "link" {
        return Ok(json!({"link": text, "at": local_stamp()}));
    }
    if action != "open" && action != "play" {
        return Err(format!(
            "Unknown RomMArcade action: {}",
            if action.is_empty() {
                "none"
            } else {
                action.as_str()
            }
        ));
    }
    let values = query_values(query);
    let get = |key: &str| -> String { values.get(key).cloned().unwrap_or_default() };
    let rom_text = {
        let first = get("rom");
        if !first.is_empty() {
            first
        } else {
            let second = get("rom_id");
            if !second.is_empty() {
                second
            } else {
                "0".to_string()
            }
        }
    };
    let rom_id: i64 = parse_py_int(&rom_text)
        .ok_or_else(|| "The link has a ROM id that is not a number.".to_string())?;
    let platform = {
        let first = get("platform");
        if !first.is_empty() {
            first
        } else {
            get("platform_slug")
        }
    };
    if rom_id <= 0 && platform.is_empty() {
        return Err("The link does not name a ROM id or a platform.".to_string());
    }
    let name = {
        let first = get("name");
        if !first.is_empty() {
            first
        } else {
            get("rom_name")
        }
    };
    let play_value = get("play").to_lowercase();
    let play =
        (action == "play" || matches!(play_value.as_str(), "1" | "true" | "yes")) && rom_id > 0;
    Ok(json!({
        "rom": rom_id.max(0),
        "platform": platform,
        "name": name,
        "play": play,
        "server": get("server"),
        "at": local_stamp(),
    }))
}

/// `urlsplit(...).query` for a URL that has already had its scheme removed;
/// the fragment is never part of the query.
fn split_fragment_query(rest: &str) -> (&str, &str) {
    let without_fragment = rest.split('#').next().unwrap_or("");
    match without_fragment.split_once('?') {
        Some((base, query)) => (base, query),
        None => (without_fragment, ""),
    }
}

/// `urllib.parse.parse_qs` with `keep_blank_values=False`: first non-empty
/// value per key, percent-decoded with `+` as space.
pub(crate) fn query_values(query: &str) -> std::collections::HashMap<String, String> {
    let mut values = std::collections::HashMap::new();
    for pair in query.split('&') {
        let Some((key, value)) = pair.split_once('=') else {
            continue;
        };
        if value.is_empty() {
            continue;
        }
        let key = url_decode(key);
        let value = url_decode(value);
        values.entry(key).or_insert(value);
    }
    values
}

fn url_decode(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        match bytes[index] {
            b'+' => {
                out.push(b' ');
                index += 1;
            }
            b'%' if index + 2 < bytes.len() => {
                let high = hex_digit(bytes[index + 1]);
                let low = hex_digit(bytes[index + 2]);
                match (high, low) {
                    (Some(high), Some(low)) => {
                        out.push(high * 16 + low);
                        index += 3;
                    }
                    _ => {
                        out.push(bytes[index]);
                        index += 1;
                    }
                }
            }
            byte => {
                out.push(byte);
                index += 1;
            }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn hex_digit(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

/// Python `int(text)` for the shapes a link carries: whitespace, a sign and
/// digits (with `_` separators allowed between digits).
fn parse_py_int(text: &str) -> Option<i64> {
    let trimmed = text.trim();
    if trimmed.is_empty() {
        return None;
    }
    let cleaned: String = trimmed.chars().filter(|ch| *ch != '_').collect();
    cleaned.parse::<i64>().ok()
}

/// `strftime("%Y-%m-%dT%H:%M:%S%z")`: local wall clock with its UTC offset.
pub fn local_stamp() -> String {
    #[cfg(not(target_os = "windows"))]
    {
        if let Ok(output) = std::process::Command::new("date")
            .arg("+%Y-%m-%dT%H:%M:%S%z")
            .output()
        {
            if output.status.success() {
                let text = String::from_utf8_lossy(&output.stdout).trim().to_string();
                if !text.is_empty() {
                    return text;
                }
            }
        }
    }
    #[cfg(target_os = "windows")]
    {
        if let Ok(output) = std::process::Command::new("powershell")
            .args([
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-Date -Format yyyy-MM-ddTHH:mm:sszzz",
            ])
            .output()
        {
            if output.status.success() {
                let text = String::from_utf8_lossy(&output.stdout).trim().to_string();
                if text.len() >= 6 {
                    let (head, tail) = text.split_at(text.len() - 6);
                    if tail.starts_with('+') || tail.starts_with('-') {
                        return format!("{head}{}", tail.replace(':', ""));
                    }
                }
                if !text.is_empty() {
                    return text;
                }
            }
        }
    }
    utc_stamp()
}

/// Fallback when the `date` helper is missing: UTC with a `+0000` offset.
fn utc_stamp() -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs() as i64)
        .unwrap_or(0);
    let days = seconds.div_euclid(86_400);
    let rest = seconds.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}+0000",
        rest / 3600,
        (rest % 3600) / 60,
        rest % 60
    )
}

fn civil_from_days(days_since_epoch: i64) -> (i64, u32, u32) {
    let z = days_since_epoch + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let year = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let month = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if month <= 2 { year + 1 } else { year }, month, day)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn game_links_carry_id_name_and_play() {
        let target = parse_deeplink("rommarcade://open?rom=180&play=1&name=1942").unwrap();
        assert_eq!(target["rom"], json!(180));
        assert_eq!(target["play"], json!(true));
        assert_eq!(target["name"], json!("1942"));
        assert_eq!(target["platform"], json!(""));
        assert_eq!(target["server"], json!(""));
        assert!(target["at"].as_str().unwrap().contains('T'));

        let target = parse_deeplink("rommarcade://play?rom_id=12&play=true").unwrap();
        assert_eq!(target["rom"], json!(12));
        assert_eq!(target["play"], json!(true));

        let target = parse_deeplink("rommarcade://open?rom=180").unwrap();
        assert_eq!(target["play"], json!(false));
    }

    #[test]
    fn arcade_setup_links_are_handed_to_the_page_whole() {
        let raw = "rommarcade://link?v=1&host=192.168.1.5%3A4000&key=k&name=Cab&id=x";
        let target = parse_deeplink(raw).unwrap();
        assert_eq!(target["link"], json!(raw));
        assert!(target.get("rom").is_none());
    }

    #[test]
    fn platform_links_need_no_rom_and_decode_percent_escapes() {
        let target =
            parse_deeplink("rommarcade://open?platform=gba&name=Game%20Boy%20Advance").unwrap();
        assert_eq!(target["rom"], json!(0));
        assert_eq!(target["platform"], json!("gba"));
        assert_eq!(target["name"], json!("Game Boy Advance"));
        assert_eq!(target["play"], json!(false));

        let target = parse_deeplink("rommarcade:open?platform_slug=psx&rom_name=&#x").unwrap();
        assert_eq!(target["platform"], json!("psx"));
        assert_eq!(target["name"], json!(""));
    }

    #[test]
    fn malformed_links_answer_with_the_python_sentences() {
        assert_eq!(parse_deeplink("   ").unwrap_err(), "An empty deep link.");
        assert_eq!(
            parse_deeplink("http://rommarcade/open?rom=1").unwrap_err(),
            "A RomMArcade link starts with rommarcade://"
        );
        assert_eq!(
            parse_deeplink("rommarcade://launch?rom=1").unwrap_err(),
            "Unknown RomMArcade action: launch"
        );
        assert_eq!(
            parse_deeplink("rommarcade://?rom=1").unwrap_err(),
            "Unknown RomMArcade action: none"
        );
        assert_eq!(
            parse_deeplink("rommarcade://open?rom=abc").unwrap_err(),
            "The link has a ROM id that is not a number."
        );
        assert_eq!(
            parse_deeplink("rommarcade://open").unwrap_err(),
            "The link does not name a ROM id or a platform."
        );
        assert_eq!(
            parse_deeplink("rommarcade://open?rom=-4").unwrap_err(),
            "The link does not name a ROM id or a platform."
        );
    }

    #[test]
    fn play_only_counts_with_a_rom_and_the_query_keeps_the_first_value() {
        let target = parse_deeplink("rommarcade://play?platform=gba&rom=7&rom=9&play=yes").unwrap();
        assert_eq!(target["rom"], json!(7));
        assert_eq!(target["play"], json!(true));
        let target = parse_deeplink("rommarcade://play?platform=gba").unwrap();
        assert_eq!(target["play"], json!(false));
        let target = parse_deeplink("rommarcade://open?rom=-4&platform=psx&play=1").unwrap();
        assert_eq!(target["rom"], json!(0));
        assert_eq!(target["play"], json!(false));
    }

    #[test]
    fn the_stamp_is_an_iso_wall_clock_with_an_offset() {
        let stamp = local_stamp();
        assert!(stamp.len() >= 20, "{stamp}");
        assert_eq!(&stamp[4..5], "-");
        assert_eq!(&stamp[10..11], "T");
        let offset = &stamp[stamp.len() - 5..];
        assert!(
            offset.starts_with('+') || offset.starts_with('-'),
            "no offset in {stamp}"
        );
        assert!(
            offset[1..].chars().all(|ch| ch.is_ascii_digit()),
            "{offset}"
        );
        let fallback = utc_stamp();
        assert_eq!(&fallback[fallback.len() - 5..], "+0000");
        assert_eq!(civil_from_days(0), (1970, 1, 1));
    }
}
