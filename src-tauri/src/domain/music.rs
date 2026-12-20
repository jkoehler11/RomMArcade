//! Jukebox shaping for RomM's soundtrack API (`rommarcade/music.py`).
//!
//! Track rows carry RomM's own stream and cover paths as `Source`, kept apart
//! from the row because the page only gets this app's addresses.

use std::sync::LazyLock;

use regex::Regex;
use serde_json::{json, Value};

pub const TRACK_PARAMS: [&str; 16] = [
    "rom_id",
    "limit",
    "offset",
    "search",
    "artist",
    "album",
    "genre",
    "game_genre",
    "platform_ids",
    "year",
    "min_year",
    "max_year",
    "min_duration",
    "max_duration",
    "order_by",
    "order_dir",
];

fn text(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(other) => crate::domain::config::py_string(other).trim().to_string(),
    }
}

fn parse_int_value(value: &Value) -> Option<i64> {
    match value {
        Value::Number(number) => number
            .as_i64()
            .or_else(|| number.as_f64().map(|float| float as i64)),
        Value::String(raw) => raw.trim().parse::<i64>().ok(),
        Value::Bool(flag) => Some(i64::from(*flag)),
        _ => None,
    }
}

fn int_field(value: Option<&Value>) -> i64 {
    value.and_then(parse_int_value).unwrap_or(0)
}

fn int_with_default(value: Option<&Value>, fallback: i64) -> i64 {
    match value {
        Some(found) if crate::domain::config::truthy(found) => int_field(Some(found)),
        _ => fallback,
    }
}

fn parse_float_value(value: &Value) -> Option<f64> {
    match value {
        Value::Number(number) => number.as_f64(),
        Value::String(raw) => raw.trim().parse::<f64>().ok(),
        Value::Bool(flag) => Some(if *flag { 1.0 } else { 0.0 }),
        _ => None,
    }
}

fn empty_param(value: &Value) -> bool {
    match value {
        Value::Null => true,
        Value::String(raw) => raw.is_empty(),
        Value::Array(rows) => rows.is_empty(),
        _ => false,
    }
}

/// Forward only the filters RomM knows, with empty ones dropped.
pub fn music_params(raw: &Value) -> Vec<(String, String)> {
    let Some(map) = raw.as_object() else {
        return Vec::new();
    };
    let mut out: Vec<(String, String)> = Vec::new();
    for (key, value) in map {
        if !TRACK_PARAMS.contains(&key.as_str()) || empty_param(value) {
            continue;
        }
        if key == "platform_ids" {
            let values: Vec<&Value> = match value {
                Value::Array(rows) => rows.iter().collect(),
                other => vec![other],
            };
            let mut ids: Vec<i64> = Vec::new();
            for item in values {
                let ident = int_field(Some(item));
                if ident > 0 && !ids.contains(&ident) {
                    ids.push(ident);
                }
            }
            for ident in ids {
                out.push(("platform_ids".to_string(), ident.to_string()));
            }
            continue;
        }
        if matches!(
            key.as_str(),
            "limit" | "offset" | "rom_id" | "year" | "min_year" | "max_year"
        ) {
            let Some(parsed) = parse_int_value(value) else {
                continue;
            };
            out.push((key.clone(), parsed.to_string()));
            continue;
        }
        if matches!(key.as_str(), "min_duration" | "max_duration") {
            let Some(parsed) = parse_float_value(value) else {
                continue;
            };
            out.push((key.clone(), format!("{parsed}")));
            continue;
        }
        out.push((key.clone(), crate::domain::config::py_string(value)));
    }
    out
}

/// One `MusicGameFacetSchema` row: a game that has soundtrack tracks.
pub fn game(row: &Value) -> Value {
    let rom_id = int_field(row.get("rom_id"));
    json!({
        "rom_id": rom_id,
        "name": text(row.get("name")),
        "platform": text(row.get("platform_name")),
        "platform_slug": text(row.get("platform_slug")),
        "platform_id": int_field(row.get("platform_id")),
        "count": int_field(row.get("count")),
        "cover": if rom_id != 0 {
            format!("/api/cover/{rom_id}?size=small")
        } else {
            String::new()
        },
        "has_cover": row
            .get("cover_url")
            .map(crate::domain::config::truthy)
            .unwrap_or(false),
    })
}

pub fn game_page(raw: &Value) -> Value {
    let items: Vec<Value> = raw
        .get("items")
        .and_then(Value::as_array)
        .map(|rows| {
            rows.iter()
                .filter(|row| row.is_object())
                .map(game)
                .collect()
        })
        .unwrap_or_default();
    let total = int_with_default(raw.get("total"), items.len() as i64);
    let limit = int_with_default(raw.get("limit"), items.len() as i64);
    let offset = int_with_default(raw.get("offset"), 0);
    json!({
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    })
}

/// A paged facet (`albums`, `artists`, …): value plus how many tracks carry it.
pub fn facet_page(raw: &Value) -> Value {
    let mut items: Vec<Value> = Vec::new();
    if let Some(rows) = raw.get("items").and_then(Value::as_array) {
        for row in rows {
            if !row.is_object() {
                continue;
            }
            let Some(value) = row.get("value") else {
                continue;
            };
            if matches!(value, Value::Null) || value.as_str() == Some("") {
                continue;
            }
            items.push(json!({
                "value": text(Some(value)),
                "count": int_field(row.get("count")),
            }));
        }
    }
    let total = int_with_default(raw.get("total"), items.len() as i64);
    let limit = int_with_default(raw.get("limit"), items.len() as i64);
    let offset = int_with_default(raw.get("offset"), 0);
    json!({
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    })
}

pub fn platform_facet(row: &Value) -> Value {
    json!({
        "id": int_field(row.get("id")),
        "slug": text(row.get("slug")),
        "name": text(row.get("name")),
        "count": int_field(row.get("count")),
    })
}

pub fn playlist(row: &Value) -> Value {
    json!({
        "id": int_field(row.get("id")),
        "name": text(row.get("name")),
        "description": text(row.get("description")),
        "public": row
            .get("is_public")
            .map(crate::domain::config::truthy)
            .unwrap_or(false),
        "owner": text(row.get("owner_username")),
        "tracks": int_field(row.get("track_count")),
        "created_at": text(row.get("created_at")),
        "updated_at": text(row.get("updated_at")),
    })
}

fn is_true(value: Option<&Value>) -> bool {
    value.is_some_and(crate::domain::config::truthy)
}

fn whole(value: Option<&Value>) -> Option<i64> {
    value.and_then(Value::as_i64)
}

/// `_number`: a length in seconds, `None` when RomM does not know it.
fn seconds(value: Option<&Value>) -> Option<f64> {
    value
        .filter(|value| !value.is_boolean())
        .and_then(parse_float_value)
        .filter(|number| *number >= 0.0)
}

/// Where RomM keeps one track; the stream and cover routes are by file id.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Source {
    pub stream: String,
    pub cover: String,
}

fn track_routes(id: i64) -> (String, String) {
    if id == 0 {
        return Default::default();
    }
    (
        format!("/api/music/stream/{id}"),
        format!("/api/music/cover/{id}"),
    )
}

/// One `MusicTrackSchema` row, as the jukebox needs it.
pub fn track(row: &Value) -> (Value, Source) {
    let id = int_field(row.get("rom_file_id"));
    let (stream, cover) = track_routes(id);
    let game = text(row.get("game_name"));
    let album = text(row.get("album"));
    let file_name = text(row.get("file_name"));
    let title = [text(row.get("title")), file_name.clone()]
        .into_iter()
        .find(|name| !name.is_empty())
        .unwrap_or_else(|| "Untitled track".to_string());
    let cover_url = ["cover_url", "game_cover_url"]
        .into_iter()
        .map(|key| text(row.get(key)))
        .find(|url| !url.is_empty())
        .unwrap_or_default();
    let genres: Vec<String> = row
        .get("game_genres")
        .and_then(Value::as_array)
        .map(|rows| rows.iter().map(|genre| text(Some(genre))).collect())
        .unwrap_or_default();
    let shaped = json!({
        "id": id,
        "rom_id": int_field(row.get("rom_id")),
        "file_name": file_name,
        "title": title,
        "artist": text(row.get("artist")),
        // The jukebox groups by album; an untagged rip still needs a name.
        "group": if album.is_empty() { &game } else { &album },
        "album": album,
        "genre": text(row.get("genre")),
        "year": whole(row.get("year")),
        "track": whole(row.get("track")),
        "disc": whole(row.get("disc")),
        "duration": seconds(row.get("duration_seconds")),
        "favorite": is_true(row.get("is_favorite")),
        "game": game,
        "game_genres": genres.into_iter().filter(|genre| !genre.is_empty()).collect::<Vec<_>>(),
        "platform": text(row.get("platform_name")),
        "platform_slug": text(row.get("platform_slug")),
        "platform_id": int_field(row.get("platform_id")),
        "added_at": text(row.get("added_at")),
        "stream": stream,
        "cover": cover,
        "has_cover": !cover_url.is_empty(),
    });
    let source = Source {
        stream: text(row.get("stream_url")),
        cover: cover_url,
    };
    (shaped, source)
}

/// A page of tracks plus where each one is, by file id.
pub fn track_page(raw: &Value) -> (Value, Vec<(i64, Source)>) {
    let mut items = Vec::new();
    let mut sources = Vec::new();
    for row in raw
        .get("items")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        if row.is_object() {
            let (item, source) = track(row);
            sources.push((int_field(item.get("id")), source));
            items.push(item);
        }
    }
    let count = items.len() as i64;
    let page = json!({
        "items": items,
        "total": int_with_default(raw.get("total"), count),
        "limit": int_with_default(raw.get("limit"), count),
        "offset": int_with_default(raw.get("offset"), 0),
    });
    (page, sources)
}

/// Whether a file name is a soundtrack RomM can play.  The console formats
/// carry no tags, so they show their file name.
pub fn is_audio_name(name: &str) -> bool {
    let lowered = name.trim().to_lowercase();
    [
        ".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".flac", ".spc", ".vgm", ".vgz",
        ".gym",
    ]
    .iter()
    .any(|extension| lowered.ends_with(extension))
}

pub fn soundtrack_content_path(file_id: i64, name: &str) -> String {
    format!(
        "/api/roms/{file_id}/files/content/{}",
        crate::domain::romm::quote_segment(name)
    )
}

/// One soundtrack file of a game, with the tags RomM read from it.
pub fn soundtrack_file(row: &Value) -> (Value, Source) {
    let meta = row
        .get("track_meta")
        .filter(|meta| meta.is_object())
        .cloned()
        .unwrap_or_else(|| json!({}));
    let id = int_field(row.get("file_id"));
    let (stream, cover) = track_routes(id);
    let name = text(row.get("file_name"));
    // Without a resource path there is no art to fetch, so the player bar
    // shows its placeholder instead of a broken image.
    let cover_path = text(meta.get("cover_path"));
    let cover_path = cover_path.trim_start_matches('/');
    let has_cover = !cover_path.is_empty();
    let title = text(meta.get("title"));
    let shaped = json!({
        "file_id": id,
        "file_name": name,
        "size": int_field(row.get("file_size_bytes")),
        "title": if title.is_empty() {
            name.rsplit_once('.').map_or(name.as_str(), |(stem, _)| stem)
        } else {
            &title
        },
        "artist": text(meta.get("artist")),
        "album": text(meta.get("album")),
        "genre": text(meta.get("genre")),
        "year": whole(meta.get("year")),
        "track": whole(meta.get("track")),
        "disc": whole(meta.get("disc")),
        "duration": seconds(meta.get("duration_seconds")),
        "tagged": is_true(Some(&meta)),
        "playable": is_audio_name(&name),
        "stream": stream,
        "cover": if has_cover { cover } else { String::new() },
        "has_cover": has_cover,
    });
    let source = Source {
        stream: soundtrack_content_path(id, &name),
        cover: if has_cover {
            format!("/assets/romm/resources/{cover_path}")
        } else {
            String::new()
        },
    };
    (shaped, source)
}

/// Track, disc and title from a file name, the way a soundtrack folder reads.
///
/// Names come as `01 - Title.flac`, `1-01 - Title.flac` (disc-track),
/// `CD2/03 - Title.flac` or `02. Title.flac`.  A title that still starts with
/// its own number loses it, or a rename would write `01 - 1 - Title`.
pub fn tags_from_name(file_name: &str) -> NameTags {
    static FOLDER_DISC: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)(?:disc|cd|d)\s*([0-9]{1,2})\b").unwrap());
    static DISC_TRACK: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^\s*(?:disc|cd|d)\s*([0-9]{1,2})\s*[-._)\]]+\s*",
            r"(?:track\s*)?([0-9]{1,3})\s*[-._)\]]+\s*(.+)$"
        ))
        .unwrap()
    });
    static NAME_DISC: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^\s*([0-9]{1,2})\s*-\s*([0-9]{1,3})\s*[-._)]+\s*(.+)$").unwrap()
    });
    static PLAIN: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^\s*([0-9]{1,3})\s*[-._)\]]*\s*(.+)$").unwrap());
    static EMBEDDED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)^\s*(?:track\s*)?([0-9]{1,3})\s*[-._)]+\s+").unwrap());

    let number = |text: &str| text.parse::<i64>().ok();
    let raw = file_name.replace('\\', "/");
    let (folder, leaf) = raw.rsplit_once('/').unwrap_or(("", &raw));
    let (stem, _) = crate::domain::library::splitext(leaf);
    let mut out = NameTags {
        disc: FOLDER_DISC
            .captures(folder)
            .and_then(|found| number(&found[1])),
        ..NameTags::default()
    };
    let mut title = stem.clone();
    if let Some(found) = DISC_TRACK
        .captures(&stem)
        .or_else(|| NAME_DISC.captures(&stem))
    {
        out.disc = number(&found[1]);
        out.track = number(&found[2]);
        title = found[3].to_string();
    } else if let Some(found) = PLAIN
        .captures(&stem)
        .filter(|found| !found[2].trim().is_empty())
    {
        out.track = number(&found[1]);
        title = found[2].to_string();
    }
    if let Some(found) = EMBEDDED.captures(&title) {
        out.track = number(&found[1]);
        title = title[found[0].len()..].to_string();
    }
    out.title = title
        .replace('_', " ")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    out
}

#[derive(Debug, Default, PartialEq)]
pub struct NameTags {
    pub title: String,
    pub track: Option<i64>,
    pub disc: Option<i64>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_track_row_keeps_romms_paths_out_of_the_page() {
        let (page, sources) = track_page(&json!({"items": [
            {"rom_file_id": 7, "rom_id": 3, "file_name": "a.mp3", "game_name": "Metroid",
             "stream_url": "/api/roms/7/files/content/a.mp3", "game_cover_url": "/c.png",
             "duration_seconds": 61.5, "year": "1994", "game_genres": ["Action", ""]},
            "junk"
        ], "total": 9}));
        let row = &page["items"][0];
        assert_eq!(row["title"], "a.mp3");
        assert_eq!(row["group"], "Metroid");
        assert_eq!(row["stream"], "/api/music/stream/7");
        assert_eq!(row["duration"], json!(61.5));
        assert_eq!(row["year"], Value::Null);
        assert_eq!(row["game_genres"], json!(["Action"]));
        assert_eq!(page["total"], 9);
        assert!(!page.to_string().contains("/files/content/"));
        assert_eq!(sources[0].0, 7);
        assert_eq!(sources[0].1.cover, "/c.png");
        let (empty, _) = track(&json!({}));
        assert_eq!(empty["title"], "Untitled track");
        assert_eq!(empty["stream"], "");
    }

    #[test]
    fn a_soundtrack_file_reports_tags_cover_and_playability() {
        let (row, source) = soundtrack_file(&json!({
            "file_id": 4, "file_name": "01 a#b.flac", "file_size_bytes": 10,
            "track_meta": {"cover_path": "/roms/1/cover.png", "duration_seconds": true}
        }));
        assert_eq!(row["title"], "01 a#b");
        assert_eq!(row["duration"], Value::Null);
        assert_eq!(row["tagged"], true);
        assert_eq!(row["cover"], "/api/music/cover/4");
        assert_eq!(source.stream, "/api/roms/4/files/content/01%20a%23b.flac");
        assert_eq!(source.cover, "/assets/romm/resources/roms/1/cover.png");
        let (bare, _) = soundtrack_file(&json!({"file_id": 5, "file_name": "cover.jpg"}));
        assert_eq!(bare["playable"], false);
        assert_eq!(bare["tagged"], false);
        assert_eq!(bare["has_cover"], false);
    }

    #[test]
    fn names_read_like_a_soundtrack_folder() {
        let read = |name: &str| {
            let tags = tags_from_name(name);
            (tags.disc, tags.track, tags.title)
        };
        let want = |disc, track, title: &str| (disc, track, title.to_string());
        assert_eq!(read("01 - Title.flac"), want(None, Some(1), "Title"));
        assert_eq!(
            read("2-03 - Slow_Song.flac"),
            want(Some(2), Some(3), "Slow Song")
        );
        assert_eq!(read("CD2/03 - Slow.flac"), want(Some(2), Some(3), "Slow"));
        assert_eq!(
            read("Disc 1 - Track 4 - Go.mp3"),
            want(Some(1), Some(4), "Go")
        );
        assert_eq!(read("02. Title.flac"), want(None, Some(2), "Title"));
        assert_eq!(
            read("01 - 1 - Let Mom Sleep.mp3"),
            want(Some(1), Some(1), "Let Mom Sleep")
        );
        assert_eq!(read("Overture.ogg"), want(None, None, "Overture"));
    }

    #[test]
    fn music_params_forward_only_known_non_empty_filters() {
        let raw = json!({
            "limit": "25",
            "offset": 10,
            "search": "metroid",
            "album": "",
            "bogus": "drop me",
            "order_by": "value",
            "platform_ids": ["1", "2", "1", "x", "0"],
            "min_duration": "10",
            "year": "not-a-number",
        });
        let params = music_params(&raw);
        assert!(params.contains(&("limit".to_string(), "25".to_string())));
        assert!(params.contains(&("offset".to_string(), "10".to_string())));
        assert!(params.contains(&("search".to_string(), "metroid".to_string())));
        assert!(params.contains(&("order_by".to_string(), "value".to_string())));
        assert!(params.contains(&("min_duration".to_string(), "10".to_string())));
        assert_eq!(
            params
                .iter()
                .filter(|(key, _)| key == "platform_ids")
                .map(|(_, value)| value.as_str())
                .collect::<Vec<_>>(),
            vec!["1", "2"]
        );
        assert!(!params.iter().any(|(key, _)| key == "bogus"));
        assert!(!params.iter().any(|(key, _)| key == "album"));
        assert!(!params.iter().any(|(key, _)| key == "year"));
    }

    #[test]
    fn game_and_facet_pages_shape_rows_and_defaults() {
        let page = game_page(&json!({
            "items": [
                {
                    "rom_id": 5,
                    "name": "Metroid OST",
                    "platform_name": "SNES",
                    "platform_slug": "snes",
                    "platform_id": 3,
                    "count": 4,
                    "cover_url": "cover.png",
                },
                "not a row",
            ],
        }));
        assert_eq!(page["items"].as_array().unwrap().len(), 1);
        assert_eq!(page["items"][0]["cover"], json!("/api/cover/5?size=small"));
        assert_eq!(page["items"][0]["has_cover"], json!(true));
        assert_eq!(page["total"], json!(1));
        assert_eq!(page["limit"], json!(1));
        assert_eq!(page["offset"], json!(0));

        let empty_cover = game(&json!({"rom_id": 0, "name": "No Rom"}));
        assert_eq!(empty_cover["cover"], json!(""));
        assert_eq!(empty_cover["has_cover"], json!(false));

        let facets = facet_page(&json!({
            "items": [
                {"value": "OST", "count": "2"},
                {"value": "", "count": 9},
                {"count": 1},
            ],
            "total": 7,
        }));
        assert_eq!(facets["items"], json!([{"value": "OST", "count": 2}]));
        assert_eq!(facets["total"], json!(7));
        assert_eq!(facets["limit"], json!(1));
    }

    #[test]
    fn playlist_and_platform_facets_use_the_python_field_names() {
        let row = playlist(&json!({
            "id": "9",
            "name": "Favorites",
            "description": "Starred tracks",
            "is_public": true,
            "owner_username": "james",
            "track_count": 3,
            "created_at": "2026-01-01",
            "updated_at": "2026-01-02",
        }));
        assert_eq!(row["id"], json!(9));
        assert_eq!(row["public"], json!(true));
        assert_eq!(row["owner"], json!("james"));
        assert_eq!(row["tracks"], json!(3));

        let platform = platform_facet(&json!({
            "id": "3",
            "slug": "snes",
            "name": "SNES",
            "count": 12,
        }));
        assert_eq!(
            platform,
            json!({"id": 3, "slug": "snes", "name": "SNES", "count": 12})
        );
    }
}
