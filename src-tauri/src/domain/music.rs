//! Jukebox shaping for RomM's soundtrack API (`rommarcade/music.py`).
//!
//! Only the browsing shapes that carry no stream/cover index URLs are ported
//! here so far: game pages, facet pages, playlists and the query filter list.
//! Track pages still stay in the sidecar alongside the music index that serves
//! `/api/music/stream/{id}`.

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

#[cfg(test)]
mod tests {
    use super::*;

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
