//! Soundtrack tag reading and writing, ported from `rommarcade/audiotags.py`.
//!
//! Supported: MP3 (ID3v2.3 and v2.4 read, v2.4 written, unknown frames kept)
//! and FLAC (Vorbis comments, other blocks kept).  Everything else is left
//! alone.  The inspect route only reads; `write_tags` and `cleaned_name` are
//! here for the soundtrack upload routes still to move out of the sidecar.

use std::collections::HashMap;

use serde_json::{json, Map, Value};

pub const TEXT_FIELDS: [&str; 7] = ["title", "artist", "album", "genre", "year", "track", "disc"];

pub fn format_of(file_name: &str) -> &'static str {
    let name = file_name.to_lowercase();
    if name.ends_with(".mp3") {
        "mp3"
    } else if name.ends_with(".flac") {
        "flac"
    } else {
        ""
    }
}

fn unsyncsafe(raw: &[u8]) -> usize {
    let mut total = 0usize;
    for byte in raw.iter().take(4) {
        total = (total << 7) | (*byte as usize & 0x7F);
    }
    total
}

fn syncsafe(value: usize) -> [u8; 4] {
    [
        ((value >> 21) & 0x7F) as u8,
        ((value >> 14) & 0x7F) as u8,
        ((value >> 7) & 0x7F) as u8,
        (value & 0x7F) as u8,
    ]
}

// -- ID3 (MP3) ---------------------------------------------------------------

fn decode_utf16_lossy(body: &[u8]) -> String {
    let (data, big_endian) = if body.starts_with(&[0xFF, 0xFE]) {
        (&body[2..], false)
    } else if body.starts_with(&[0xFE, 0xFF]) {
        (&body[2..], true)
    } else {
        (body, false)
    };
    let mut units: Vec<u16> = Vec::with_capacity(data.len() / 2 + 1);
    let mut index = 0;
    while index + 1 < data.len() {
        let pair = [data[index], data[index + 1]];
        units.push(if big_endian {
            u16::from_be_bytes(pair)
        } else {
            u16::from_le_bytes(pair)
        });
        index += 2;
    }
    if index < data.len() {
        units.push(0xFFFD);
    }
    String::from_utf16_lossy(&units)
}

/// `_decode_text`: the encoding byte picks UTF-16 (1) or UTF-8 lossy (the
/// rest), then NULs and whitespace are stripped from the ends.
fn decode_text(payload: &[u8]) -> String {
    if payload.is_empty() {
        return String::new();
    }
    let encoding = payload[0];
    let body = &payload[1..];
    let decoded = if encoding == 1 {
        decode_utf16_lossy(body)
    } else {
        String::from_utf8_lossy(body).into_owned()
    };
    decoded.trim_matches('\0').trim().to_string()
}

fn id3_read_field(frame_id: &str) -> Option<&'static str> {
    match frame_id {
        "TIT2" => Some("title"),
        "TPE1" => Some("artist"),
        "TALB" => Some("album"),
        "TCON" => Some("genre"),
        "TRCK" => Some("track"),
        "TPOS" => Some("disc"),
        "TYER" | "TDRC" | "TDOR" => Some("year"),
        _ => None,
    }
}

fn id3_text_frame(field: &str) -> &'static str {
    match field {
        "title" => "TIT2",
        "artist" => "TPE1",
        "album" => "TALB",
        "genre" => "TCON",
        "year" => "TDRC",
        "track" => "TRCK",
        "disc" => "TPOS",
        _ => "",
    }
}

fn deunsync(body: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(body.len());
    let mut index = 0;
    while index < body.len() {
        if body[index] == 0xFF && body.get(index + 1) == Some(&0x00) {
            out.push(0xFF);
            index += 2;
        } else {
            out.push(body[index]);
            index += 1;
        }
    }
    out
}

type Id3Frames = (HashMap<String, String>, Vec<(String, Vec<u8>)>, usize);

/// Read an ID3v2 tag: the known fields, every frame and the bytes the tag
/// occupies at the front of the file.
fn id3_frames(data: &[u8]) -> Id3Frames {
    if !data.starts_with(b"ID3") || data.len() < 10 {
        return (HashMap::new(), Vec::new(), 0);
    }
    let major = data[3];
    let flags = data[5];
    let size = unsyncsafe(&data[6..10]);
    let end = 10 + size;
    let raw_body = &data[10..end.min(data.len())];
    let body = if flags & 0x80 != 0 {
        deunsync(raw_body)
    } else {
        raw_body.to_vec()
    };
    let mut fields: HashMap<String, String> = HashMap::new();
    let mut frames: Vec<(String, Vec<u8>)> = Vec::new();
    let mut offset = 0usize;
    while offset + 10 <= body.len() {
        let ident = &body[offset..offset + 4];
        if !ident.iter().all(|byte| byte.is_ascii_alphanumeric()) {
            break;
        }
        let frame_id = String::from_utf8_lossy(ident).into_owned();
        let length = if major >= 4 {
            unsyncsafe(&body[offset + 4..offset + 8])
        } else {
            u32::from_be_bytes([
                body[offset + 4],
                body[offset + 5],
                body[offset + 6],
                body[offset + 7],
            ]) as usize
        };
        if length == 0 || offset + 10 + length > body.len() {
            break;
        }
        let payload = body[offset + 10..offset + 10 + length].to_vec();
        if let Some(key) = id3_read_field(&frame_id) {
            if !fields.contains_key(key) && !frame_id.starts_with("TXXX") {
                fields.insert(key.to_string(), decode_text(&payload));
            }
        }
        frames.push((frame_id, payload));
        offset += 10 + length;
    }
    (fields, frames, end.min(data.len()))
}

fn clean_fields(fields: &Value) -> Vec<(&'static str, String)> {
    let mut out = Vec::new();
    for key in TEXT_FIELDS {
        let Some(value) = fields.get(key) else {
            continue;
        };
        if value.is_null() {
            continue;
        }
        if matches!(value, Value::String(text) if text.is_empty()) {
            continue;
        }
        let text = crate::domain::config::py_string(value);
        out.push((key, text.trim().to_string()));
    }
    out
}

fn id3_build(frames: &[(String, Vec<u8>)], clean: &[(&'static str, String)]) -> Vec<u8> {
    let wanted: Vec<(&'static str, &str)> = clean
        .iter()
        .filter(|(_, value)| !value.is_empty())
        .map(|(key, value)| (id3_text_frame(key), value.as_str()))
        .filter(|(frame, _)| !frame.is_empty())
        .collect();
    let mut out: Vec<(String, Vec<u8>)> = Vec::new();
    for (frame_id, payload) in frames {
        if wanted.iter().any(|(frame, _)| *frame == frame_id) || id3_read_field(frame_id).is_some()
        {
            continue;
        }
        out.push((frame_id.clone(), payload.clone()));
    }
    for (frame_id, value) in &wanted {
        let mut payload = vec![3u8];
        payload.extend_from_slice(value.as_bytes());
        out.push((frame_id.to_string(), payload));
    }
    out.sort_by(|left, right| left.0.cmp(&right.0));
    let mut body: Vec<u8> = Vec::new();
    for (frame_id, payload) in &out {
        body.extend_from_slice(frame_id.as_bytes());
        body.extend_from_slice(&syncsafe(payload.len()));
        body.extend_from_slice(&[0, 0]);
        body.extend_from_slice(payload);
    }
    let mut tag = b"ID3\x04\x00\x00".to_vec();
    tag.extend_from_slice(&syncsafe(body.len()));
    tag.extend_from_slice(&body);
    tag
}

fn id3_write(data: &[u8], clean: &[(&'static str, String)]) -> Vec<u8> {
    let (_fields, frames, size) = id3_frames(data);
    let rest = if size > 0 && size <= data.len() {
        &data[size..]
    } else {
        data
    };
    let mut out = id3_build(&frames, clean);
    out.extend_from_slice(rest);
    out
}

// -- FLAC (Vorbis comments) ---------------------------------------------------

fn vorbis_parse(block: &[u8]) -> Option<(String, Vec<String>)> {
    let le_u32 = |at: usize| -> Option<usize> {
        let bytes = block.get(at..at.checked_add(4)?)?;
        Some(u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]) as usize)
    };
    let vendor_len = le_u32(0)?;
    let vendor_end = 4usize.checked_add(vendor_len)?;
    if vendor_end > block.len() {
        return None;
    }
    let vendor = String::from_utf8_lossy(&block[4..vendor_end]).into_owned();
    let count = le_u32(vendor_end)?;
    let mut offset = vendor_end + 4;
    let mut comments: Vec<String> = Vec::new();
    for _ in 0..count {
        if offset + 4 > block.len() {
            break;
        }
        let length = le_u32(offset)?;
        offset += 4;
        let end = offset.saturating_add(length).min(block.len());
        comments.push(String::from_utf8_lossy(&block[offset..end]).into_owned());
        offset = offset.saturating_add(length);
    }
    Some((vendor, comments))
}

fn vorbis_build(vendor: &str, comments: &[String]) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::new();
    let vendor_bytes = vendor.as_bytes();
    out.extend_from_slice(&(vendor_bytes.len() as u32).to_le_bytes());
    out.extend_from_slice(vendor_bytes);
    out.extend_from_slice(&(comments.len() as u32).to_le_bytes());
    for comment in comments {
        let raw = comment.as_bytes();
        out.extend_from_slice(&(raw.len() as u32).to_le_bytes());
        out.extend_from_slice(raw);
    }
    out
}

fn flac_blocks(data: &[u8]) -> (Vec<(u8, Vec<u8>)>, usize) {
    if !data.starts_with(b"fLaC") {
        return (Vec::new(), 0);
    }
    let mut offset = 4usize;
    let mut blocks: Vec<(u8, Vec<u8>)> = Vec::new();
    while offset + 4 <= data.len() {
        let first = data[offset];
        let last = first & 0x80 != 0;
        let kind = first & 0x7F;
        let length = ((data[offset + 1] as usize) << 16)
            | ((data[offset + 2] as usize) << 8)
            | data[offset + 3] as usize;
        let start = offset + 4;
        let end = start.saturating_add(length).min(data.len());
        blocks.push((kind, data[start..end].to_vec()));
        offset = start.saturating_add(length);
        if last {
            break;
        }
    }
    (blocks, offset)
}

fn vorbis_field(key: &str) -> Option<&'static str> {
    match key {
        "TITLE" => Some("title"),
        "ARTIST" => Some("artist"),
        "ALBUM" => Some("album"),
        "GENRE" => Some("genre"),
        "DATE" => Some("year"),
        "TRACKNUMBER" => Some("track"),
        "DISCNUMBER" => Some("disc"),
        "YEAR" => Some("year"),
        "TRACKTOTAL" | "DISCTOTAL" => Some(""),
        _ => None,
    }
}

fn vorbis_key(field: &str) -> &'static str {
    match field {
        "title" => "TITLE",
        "artist" => "ARTIST",
        "album" => "ALBUM",
        "genre" => "GENRE",
        "year" => "DATE",
        "track" => "TRACKNUMBER",
        "disc" => "DISCNUMBER",
        _ => "",
    }
}

fn flac_fields(blocks: &[(u8, Vec<u8>)]) -> Option<HashMap<String, String>> {
    let mut fields: HashMap<String, String> = HashMap::new();
    for (kind, payload) in blocks {
        if *kind != 4 {
            continue;
        }
        let (_vendor, comments) = vorbis_parse(payload)?;
        for comment in comments {
            let (key, value) = match comment.split_once('=') {
                Some((key, value)) => (key.to_string(), value.to_string()),
                None => (comment.clone(), String::new()),
            };
            if let Some(field) = vorbis_field(&key.to_uppercase()) {
                if !field.is_empty() && !fields.contains_key(field) {
                    fields.insert(field.to_string(), value);
                }
            }
        }
    }
    Some(fields)
}

const VORBIS_REPLACED: [&str; 8] = [
    "TITLE",
    "ARTIST",
    "ALBUM",
    "GENRE",
    "DATE",
    "TRACKNUMBER",
    "DISCNUMBER",
    "YEAR",
];

fn flac_write(data: &[u8], clean: &[(&'static str, String)]) -> Option<Vec<u8>> {
    let (blocks, offset) = flac_blocks(data);
    if blocks.is_empty() {
        return Some(data.to_vec());
    }
    let mut vendor = String::new();
    let mut comments: Vec<String> = Vec::new();
    let mut kept: Vec<(u8, Vec<u8>)> = Vec::new();
    for (kind, payload) in &blocks {
        if *kind == 4 {
            let (parsed_vendor, parsed_comments) = vorbis_parse(payload)?;
            vendor = parsed_vendor;
            comments = parsed_comments;
            continue;
        }
        kept.push((*kind, payload.clone()));
    }
    comments.retain(|comment| {
        let key = comment.split('=').next().unwrap_or("").to_uppercase();
        !VORBIS_REPLACED.contains(&key.as_str())
    });
    for (key, value) in clean {
        if value.is_empty() {
            continue;
        }
        let vorbis = vorbis_key(key);
        if !vorbis.is_empty() {
            comments.push(format!("{vorbis}={value}"));
        }
    }
    let final_vendor = if vendor.is_empty() {
        "RomMArcade".to_string()
    } else {
        vendor
    };
    kept.push((4, vorbis_build(&final_vendor, &comments)));
    kept.sort_by_key(|(kind, _)| *kind);
    let mut out = b"fLaC".to_vec();
    let total = kept.len();
    for (index, (kind, payload)) in kept.iter().enumerate() {
        let last = if index + 1 == total { 0x80 } else { 0x00 };
        let length = payload.len();
        out.push(last | kind);
        out.push(((length >> 16) & 0xFF) as u8);
        out.push(((length >> 8) & 0xFF) as u8);
        out.push((length & 0xFF) as u8);
        out.extend_from_slice(payload);
    }
    out.extend_from_slice(&data[offset.min(data.len())..]);
    Some(out)
}

// -- the surface --------------------------------------------------------------

/// What the file says about itself, or `{}` for a format this cannot read.
pub fn read_tags(file_name: &str, data: &[u8]) -> Value {
    let fields: HashMap<String, String> = match format_of(file_name) {
        "mp3" => id3_frames(data).0,
        "flac" => match flac_fields(&flac_blocks(data).0) {
            Some(fields) => fields,
            None => return json!({}),
        },
        _ => return json!({}),
    };
    let mut out = Map::new();
    for key in TEXT_FIELDS {
        if let Some(value) = fields.get(key) {
            let trimmed = value.trim();
            if !trimmed.is_empty() {
                out.insert(key.to_string(), json!(trimmed));
            }
        }
    }
    Value::Object(out)
}

/// Whether the bytes really are the format the name claims.
pub fn looks_like(file_name: &str, data: &[u8]) -> bool {
    match format_of(file_name) {
        "mp3" => {
            data.starts_with(b"ID3")
                || (data.len() > 2 && data[0] == 0xFF && (data[1] & 0xE0) == 0xE0)
        }
        "flac" => data.starts_with(b"fLaC"),
        _ => false,
    }
}

/// The same audio with the given fields written in; untouched for other
/// formats.
pub fn write_tags(file_name: &str, data: &[u8], fields: &Value) -> Vec<u8> {
    if !looks_like(file_name, data) {
        return data.to_vec();
    }
    let clean = clean_fields(fields);
    match format_of(file_name) {
        "mp3" => id3_write(data, &clean),
        "flac" => flac_write(data, &clean).unwrap_or_else(|| data.to_vec()),
        _ => data.to_vec(),
    }
}

/// `NN - Title.ext`, or `D-NN - Title.ext` for a set with more than one disc.
pub fn cleaned_name(file_name: &str, track: &Value, title: &str, disc: &Value) -> String {
    let lower = file_name.to_lowercase();
    let mut extension = "";
    for candidate in [
        ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".spc", ".vgm", ".vgz",
        ".gym",
    ] {
        if lower.ends_with(candidate) {
            extension = candidate;
            break;
        }
    }
    let sanitized: String = title
        .trim()
        .chars()
        .map(|ch| {
            if matches!(ch, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|') {
                '-'
            } else {
                ch
            }
        })
        .collect();
    let collapsed = sanitized.split_whitespace().collect::<Vec<_>>().join(" ");
    let safe: String = collapsed.chars().take(90).collect();
    let safe = if safe.is_empty() {
        "Track".to_string()
    } else {
        safe
    };
    let parse_number = |value: &Value| -> i64 {
        let text = crate::domain::config::py_string(value);
        let head = text.split('/').next().unwrap_or("").trim().to_string();
        head.parse::<i64>().unwrap_or(0)
    };
    let number = parse_number(track);
    let disc_number = if disc.is_null() || matches!(disc, Value::String(text) if text.is_empty()) {
        0
    } else {
        parse_number(disc)
    };
    let mut prefix = if number > 0 {
        format!("{number:02} - ")
    } else {
        String::new()
    };
    if disc_number > 0 {
        prefix = if number > 0 {
            format!("{disc_number}-{number:02} - ")
        } else {
            format!("{disc_number}-")
        };
    }
    let extension = if extension.is_empty() {
        ".mp3"
    } else {
        extension
    };
    format!("{prefix}{safe}{extension}")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn id3_tag(frames: &[(&str, Vec<u8>)]) -> Vec<u8> {
        let mut body: Vec<u8> = Vec::new();
        for (frame_id, payload) in frames {
            body.extend_from_slice(frame_id.as_bytes());
            body.extend_from_slice(&syncsafe(payload.len()));
            body.extend_from_slice(&[0, 0]);
            body.extend_from_slice(payload);
        }
        let mut tag = b"ID3\x04\x00\x00".to_vec();
        tag.extend_from_slice(&syncsafe(body.len()));
        tag.extend_from_slice(&body);
        tag
    }

    #[test]
    fn id3_frames_read_title_artist_year_and_track() {
        let tag = id3_tag(&[
            ("TIT2", [3u8].iter().chain(b"Green Hill").copied().collect()),
            ("TPE1", [3u8].iter().chain(b"Sega").copied().collect()),
            ("TALB", [3u8].iter().chain(b"Sonic OST").copied().collect()),
            ("TYER", [3u8].iter().chain(b"1991").copied().collect()),
            ("TRCK", [3u8].iter().chain(b"3/12").copied().collect()),
            ("COMM", vec![0u8, 1, 2]),
        ]);
        let mut data = tag.clone();
        data.extend_from_slice(&[0xFF, 0xFB, 0x90, 0x00, 1, 2, 3]);
        let tags = read_tags("sample.mp3", &data);
        assert_eq!(tags["title"], json!("Green Hill"));
        assert_eq!(tags["artist"], json!("Sega"));
        assert_eq!(tags["album"], json!("Sonic OST"));
        assert_eq!(tags["year"], json!("1991"));
        assert_eq!(tags["track"], json!("3/12"));
        assert!(tags.get("genre").is_none());
        assert!(looks_like("sample.mp3", &data));
    }

    #[test]
    fn id3_utf16_text_and_bare_mpeg_frames_are_understood() {
        let mut payload = vec![1u8]; // UTF-16 with BOM
        payload.extend_from_slice(&[0xFF, 0xFE]);
        for unit in "Hyrule".encode_utf16() {
            payload.extend_from_slice(&unit.to_le_bytes());
        }
        let tag = id3_tag(&[("TIT2", payload)]);
        assert_eq!(read_tags("a.mp3", &tag)["title"], json!("Hyrule"));
        let bare = [0xFF, 0xFB, 0x90, 0x00, 9, 9];
        assert!(looks_like("a.mp3", &bare));
        assert_eq!(read_tags("a.mp3", &bare), json!({}));
        assert_eq!(read_tags("a.ogg", &tag), json!({}));
    }

    #[test]
    fn mp3_tags_are_rewritten_keeping_unknown_frames_and_audio() {
        let tag = id3_tag(&[
            ("TIT2", [3u8].iter().chain(b"Wrong").copied().collect()),
            ("TXXX", [3u8].iter().chain(b"keep me").copied().collect()),
            ("APIC", vec![1, 2, 3]),
        ]);
        let mut data = tag.clone();
        let audio = vec![0xFF, 0xFB, 0x90, 0x00, 7, 7, 7];
        data.extend_from_slice(&audio);
        let fixed = write_tags(
            "sample.mp3",
            &data,
            &json!({"title": "Hyrule Field", "artist": "RomMArcade Test Tones",
                    "year": "1991", "track": "1", "empty": ""}),
        );
        assert!(fixed.starts_with(b"ID3\x04"));
        assert!(fixed.ends_with(&audio), "the audio is kept byte for byte");
        let tags = read_tags("sample.mp3", &fixed);
        assert_eq!(tags["title"], json!("Hyrule Field"));
        assert_eq!(tags["artist"], json!("RomMArcade Test Tones"));
        assert_eq!(tags["year"], json!("1991"));
        assert_eq!(tags["track"], json!("1"));
        let (_fields, frames, _size) = id3_frames(&fixed);
        let ids: Vec<&str> = frames.iter().map(|(id, _)| id.as_str()).collect();
        assert!(ids.contains(&"TXXX"));
        assert!(ids.contains(&"APIC"));
        assert!(ids.contains(&"TIT2"));
    }

    #[test]
    fn an_mp3_without_a_tag_gains_one() {
        let bare: Vec<u8> = [0xFFu8, 0xFB, 0x90, 0x00]
            .iter()
            .chain(&(0u8..=255).collect::<Vec<u8>>())
            .copied()
            .collect();
        let fixed = write_tags("sample.mp3", &bare, &json!({"title": "New", "track": "2"}));
        assert!(fixed.starts_with(b"ID3"));
        let tags = read_tags("sample.mp3", &fixed);
        assert_eq!(tags["title"], json!("New"));
        assert_eq!(tags["track"], json!("2"));
        assert!(fixed.ends_with(&bare), "the audio is kept byte for byte");
        assert_eq!(
            write_tags("x.mp3", b"not audio", &json!({"title": "y"})),
            b"not audio"
        );
        assert_eq!(read_tags("x.mp3", &[0xFFu8; 40]), json!({}));
    }

    fn flac_with(comment_block: Vec<u8>, keep_picture: bool) -> Vec<u8> {
        let mut out = b"fLaC".to_vec();
        out.push(0x00);
        out.extend_from_slice(&[0, 0, 4]);
        out.extend_from_slice(&[0x12, 0x34, 0x56, 0x78]); // streaminfo stub
        if keep_picture {
            out.push(0x06);
            out.extend_from_slice(&[0, 0, 3]);
            out.extend_from_slice(&[1, 2, 3]); // picture block kept
        }
        out.push(0x84);
        let length = comment_block.len();
        out.push(((length >> 16) & 0xFF) as u8);
        out.push(((length >> 8) & 0xFF) as u8);
        out.push((length & 0xFF) as u8);
        out.extend_from_slice(&comment_block);
        out.extend_from_slice(&[0xFF, 0xF8, 1, 2, 3, 4]); // audio frames
        out
    }

    #[test]
    fn flac_tags_are_read_and_rewritten_and_other_blocks_survive() {
        let comments = vec![
            "TITLE=Temple".to_string(),
            "ARTIST=Koji Kondo".to_string(),
            "ALBUM=Ocarina".to_string(),
            "DATE=1998".to_string(),
            "TRACKNUMBER=4".to_string(),
            "REPLAYGAIN_TRACK_GAIN=-3.1 dB".to_string(),
        ];
        let data = flac_with(vorbis_build("ffmpeg", &comments), true);
        let tags = read_tags("sample.flac", &data);
        assert_eq!(tags["title"], json!("Temple"));
        assert_eq!(tags["artist"], json!("Koji Kondo"));
        assert_eq!(tags["year"], json!("1998"));
        assert_eq!(tags["track"], json!("4"));
        assert!(looks_like("sample.flac", &data));

        let fixed = write_tags(
            "sample.flac",
            &data,
            &json!({"title": "Temple of Time", "album": "Ocarina of Time",
                    "year": "1998", "track": "1", "artist": "Test Tones"}),
        );
        assert!(fixed.starts_with(b"fLaC"));
        assert!(fixed.ends_with(&[0xFF, 0xF8, 1, 2, 3, 4]));
        let got = read_tags("sample.flac", &fixed);
        assert_eq!(got["title"], json!("Temple of Time"));
        assert_eq!(got["track"], json!("1"));
        assert_eq!(got["album"], json!("Ocarina of Time"));
        let (blocks, _offset) = flac_blocks(&fixed);
        let kinds: Vec<u8> = blocks.iter().map(|(kind, _)| *kind).collect();
        assert!(kinds.contains(&6), "picture block kept");
        let comment_payload = blocks
            .iter()
            .find(|(kind, _)| *kind == 4)
            .unwrap()
            .1
            .clone();
        let (_vendor, written) = vorbis_parse(&comment_payload).unwrap();
        assert!(written
            .iter()
            .any(|line| line == "REPLAYGAIN_TRACK_GAIN=-3.1 dB"));
        assert!(written.iter().any(|line| line == "DATE=1998"));
    }

    #[test]
    fn broken_or_unknown_files_are_left_alone() {
        let ogg = b"OggS\x00\x00\x00\x00\x00".to_vec();
        assert_eq!(write_tags("x.ogg", &ogg, &json!({"title": "y"})), ogg);
        assert_eq!(read_tags("x.ogg", &ogg), json!({}));
        assert!(!looks_like("x.flac", b"fLa"));
        let broken = b"fLaC\x84\x00\x00\x09short".to_vec();
        assert_eq!(read_tags("x.flac", &broken), json!({}));
    }

    #[test]
    fn naming_follows_track_title_and_disc() {
        assert_eq!(
            cleaned_name("whatever.mp3", &json!(3), "Ride Out", &Value::Null),
            "03 - Ride Out.mp3"
        );
        assert_eq!(
            cleaned_name("a.FLAC", &json!("2/9"), "Two: Part One", &Value::Null),
            "02 - Two- Part One.flac"
        );
        assert_eq!(
            cleaned_name("a.spc", &json!(0), "  spaced  ", &Value::Null),
            "spaced.spc"
        );
        assert_eq!(
            cleaned_name("a.mp3", &Value::Null, "", &Value::Null),
            "Track.mp3"
        );
        assert_eq!(
            cleaned_name("a.mp3", &json!(1), "Intro", &json!(1)),
            "1-01 - Intro.mp3"
        );
    }
}
