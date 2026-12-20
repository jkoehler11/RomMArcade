//! What a list of games can be narrowed by, and how many each choice would
//! show (#192).  The shelf and the search share it, so a filter means the same
//! in both.
//!
//! Values of one facet add up, facets narrow each other.  The counts of a
//! facet leave its own choice out: they say what picking another value does.

use std::collections::{HashMap, HashSet};

use serde_json::{json, Map, Value};

use super::core::{or_empty, CommandError};
use super::shelf::{all, first, text_list, Query};
use crate::domain::library::{release_year, rom_genres};

pub const FACETS: [&str; 11] = [
    "platform",
    "genre",
    "franchise",
    "region",
    "players",
    "status",
    "installed",
    "favorite",
    "company",
    "collection",
    "year",
];
const PLATFORM: usize = 0;
/// Values listed per facet; the chosen ones are always among them.
const LISTED: usize = 40;

/// One value a game has.
#[derive(Clone, Debug, PartialEq)]
pub struct Tag {
    value: String,
    label: String,
}

/// A game's values, by facet.
pub type Tags = [Vec<Tag>; FACETS.len()];

/// The form a value is sent and compared in.  No comma: that separates two.
pub fn key(text: &str) -> String {
    let mut out = String::new();
    for ch in text.to_lowercase().chars() {
        if ch.is_alphanumeric() {
            out.push(ch);
        } else if !out.ends_with('-') {
            out.push('-');
        }
    }
    out.trim_matches('-').to_string()
}

fn tags(names: Vec<String>) -> Vec<Tag> {
    names
        .into_iter()
        .map(|label| Tag {
            value: key(&label),
            label,
        })
        .filter(|tag| !tag.value.is_empty())
        .collect()
}

fn flagged(on: bool, label: &str) -> Vec<Tag> {
    let tag = || Tag {
        value: "1".into(),
        label: label.into(),
    };
    on.then(tag).into_iter().collect()
}

/// A platform, under the first name that says something.
pub fn platform_tag(slug: &str, name: &str) -> Vec<Tag> {
    let label = if name.is_empty() { slug } else { name };
    vec![Tag {
        value: key(slug),
        label: label.to_string(),
    }]
    .into_iter()
    .filter(|tag| !tag.value.is_empty())
    .collect()
}

/// What RomM says about a game, as facet values.
pub fn tags_of(rom: &Value, installed: bool, favorite: bool) -> Tags {
    let meta = &rom["metadatum"];
    let either = |keys: [&str; 2]| {
        let mut found = keys.iter().map(|key| or_empty(rom.get(*key)));
        found.find(|value| !value.is_empty()).unwrap_or_default()
    };
    let status = match or_empty(rom.pointer("/rom_user/status")).as_str() {
        "" => Vec::new(),
        "completed_100" => vec!["Completed 100%".to_string()],
        status => {
            let text = status.replace('_', " ");
            let (head, rest) = text.split_at(text.chars().next().map_or(0, char::len_utf8));
            vec![format!("{}{rest}", head.to_uppercase())]
        }
    };
    let year = release_year(rom).map(|year| year.to_string());
    [
        platform_tag(
            &either(["platform_fs_slug", "platform_slug"]),
            &either(["platform_display_name", "platform_name"]),
        ),
        tags(rom_genres(rom)),
        tags(text_list(&meta["franchises"])),
        tags(text_list(&rom["regions"])),
        tags(text_list(&meta["player_count"])),
        tags(status),
        flagged(installed, "Installed"),
        flagged(favorite, "Favorite"),
        tags(text_list(&meta["companies"])),
        tags(text_list(&meta["collections"])),
        tags(year.into_iter().collect()),
    ]
}

#[derive(Default)]
struct Chosen {
    values: HashSet<String>,
    /// Games with one of the values are left out instead.
    exclude: bool,
}

impl Chosen {
    fn lets_in(&self, tags: &[Tag]) -> bool {
        let has = tags.iter().any(|tag| self.values.contains(&tag.value));
        self.values.is_empty() || has != self.exclude
    }
}

/// The filters of one request, and the facets it wants counted.
pub struct Filters {
    chosen: [Chosen; FACETS.len()],
    asked: Vec<usize>,
}

fn unknown(name: &str) -> CommandError {
    let message = format!(
        "unknown filter: {name}. Allowed filters: {}.",
        FACETS.join(", ")
    );
    CommandError::new(400, message)
}

impl Filters {
    /// With `names`, the other parameters this request takes, any further one
    /// is a filter spelled wrong and must not read as "nothing was filtered".
    pub fn parse(query: &Query, names: Option<&[&str]>) -> Result<Self, CommandError> {
        for (name, _) in names.is_some().then_some(query).into_iter().flatten() {
            let facet = name.strip_suffix("_logic").unwrap_or(name);
            let taken = names.is_some_and(|names| names.contains(&name.as_str()));
            if !taken && !FACETS.contains(&facet) {
                return Err(unknown(name));
            }
        }
        let mut chosen: [Chosen; FACETS.len()] = Default::default();
        for (chosen, name) in chosen.iter_mut().zip(FACETS) {
            let values = all(query, name);
            chosen.values = values.iter().map(|value| key(value)).collect();
            chosen.values.remove("");
            let logic = format!("{name}_logic");
            chosen.exclude = match first(query, &logic) {
                "" | "any" => false,
                "none" => true,
                other => {
                    let message = format!("{logic} is any or none, not {other}.");
                    return Err(CommandError::new(400, message));
                }
            };
        }
        let asked = all(query, "facets");
        let asked = asked.iter().map(|name| {
            let place = FACETS.iter().position(|facet| facet == name);
            place.ok_or_else(|| unknown(name))
        });
        Ok(Filters {
            chosen,
            asked: asked.collect::<Result<_, _>>()?,
        })
    }

    /// The platforms as their shelf calls them, whatever the request did.
    pub fn platforms(&mut self, slugs: &[String]) {
        self.chosen[PLATFORM].values = slugs.iter().map(|slug| key(slug)).collect();
    }

    /// Nothing is filtered or counted, so no game's values are needed.
    pub fn idle(&self) -> bool {
        self.asked.is_empty() && self.chosen.iter().all(|chosen| chosen.values.is_empty())
    }

    pub fn counter(&self) -> Counter<'_> {
        Counter {
            filters: self,
            counts: self.asked.iter().map(|_| HashMap::new()).collect(),
            totals: vec![0; self.asked.len()],
        }
    }
}

/// Filters rows one at a time and counts as it goes.
pub struct Counter<'a> {
    filters: &'a Filters,
    counts: Vec<HashMap<&'a str, (&'a str, usize)>>,
    /// Rows there would be without each facet's own choice.
    totals: Vec<usize>,
}

impl<'a> Counter<'a> {
    /// Whether this row stays.  `found` is whether the search term matched it:
    /// the others only lend their names to a choice that no longer matches.
    pub fn keep(&mut self, tags: &'a Tags, found: bool) -> bool {
        let chosen = &self.filters.chosen;
        let mut against = (0..FACETS.len()).filter(|at| !chosen[*at].lets_in(&tags[*at]));
        let (first, second) = (against.next(), against.next());
        let counted = self.counts.iter_mut().zip(&mut self.totals);
        for (at, (counts, total)) in self.filters.asked.iter().zip(counted) {
            // Kept, or only kept out by this facet's own choice.
            let counted = found && second.is_none() && first.is_none_or(|first| first == *at);
            *total += usize::from(counted);
            for tag in &tags[*at] {
                if counted || chosen[*at].values.contains(&tag.value) {
                    let count = counts.entry(&tag.value).or_insert((&tag.label, 0));
                    count.1 += usize::from(counted);
                }
            }
        }
        found && first.is_none()
    }

    /// The `facets` block.  With `partial`, some rows could not be read, and
    /// a floor is not a count.
    pub fn facets(self, partial: bool) -> Value {
        let mut out = Map::new();
        let counted = self.counts.into_iter().zip(self.totals);
        for (at, (counts, total)) in self.filters.asked.iter().zip(counted) {
            let chosen = &self.filters.chosen[*at].values;
            let mut rows: Vec<(&str, &str, usize)> = counts
                .into_iter()
                .map(|(value, (label, count))| (value, label, count))
                .collect();
            for value in chosen {
                if !rows.iter().any(|row| row.0 == value) {
                    rows.push((value, value, 0));
                }
            }
            rows.sort_by(|a, b| (b.2, a.1, a.0).cmp(&(a.2, b.1, b.0)));
            let more = rows.len() > LISTED;
            let mut listed = 0;
            rows.retain(|row| {
                listed += 1;
                listed <= LISTED || chosen.contains(row.0)
            });
            let values: Vec<Value> = rows
                .iter()
                .map(|(value, label, count)| {
                    let count = (!partial).then_some(count);
                    json!({"value": value, "label": label, "count": count})
                })
                .collect();
            out.insert(
                FACETS[*at].into(),
                json!({
                    "values": values, "more": more, "partial": partial,
                    "total": (!partial).then_some(total),
                }),
            );
        }
        Value::Object(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn query(text: &str) -> Query {
        let url = reqwest::Url::parse(&format!("http://x/?{text}")).unwrap();
        url.query_pairs().into_owned().collect()
    }

    fn games() -> Vec<Value> {
        let game = |id: i64, slug: &str, name: &str, genres: &[&str], region: &str| {
            json!({
                "id": id, "platform_fs_slug": slug, "platform_display_name": name,
                "regions": [region], "rom_user": {"status": "never_playing"},
                "metadatum": {
                    "genres": genres, "companies": ["Rare, Ltd."], "player_count": "1-2",
                    "first_release_date": 825_638_400,
                },
            })
        };
        vec![
            game(1, "snes", "Super Nintendo", &["RPG"], "USA"),
            game(2, "snes", "Super Nintendo", &["RPG", "Action"], "Europe"),
            game(3, "genesis", "Mega Drive", &["RPG"], "USA"),
            game(4, "nes", "NES", &["Action"], "Europe"),
        ]
    }

    /// The ids a filter keeps of `games`, and its facets.
    fn narrowed(text: &str) -> (Vec<i64>, Value) {
        let filters = Filters::parse(&query(text), Some(&["q", "facets"])).unwrap();
        let rows = games();
        let tagged: Vec<(i64, Tags)> = rows
            .iter()
            .map(|rom| {
                let id = rom["id"].as_i64().unwrap();
                (id, tags_of(rom, id == 1, id == 4))
            })
            .collect();
        let mut counter = filters.counter();
        let kept = tagged.iter().filter(|(_, tags)| counter.keep(tags, true));
        let kept = kept.map(|(id, _)| *id).collect();
        (kept, counter.facets(false))
    }

    fn counts(facets: &Value, name: &str) -> Vec<(String, i64)> {
        let values = facets[name]["values"].as_array().unwrap().iter();
        values
            .map(|row| (or_empty(row.get("value")), row["count"].as_i64().unwrap()))
            .collect()
    }

    fn pairs(rows: &[(&str, i64)]) -> Vec<(String, i64)> {
        rows.iter()
            .map(|(value, count)| (value.to_string(), *count))
            .collect()
    }

    #[test]
    fn values_add_up_in_a_facet_and_facets_narrow_each_other() {
        assert_eq!(narrowed("platform=snes,genesis").0, [1, 2, 3]);
        assert_eq!(narrowed("platform=snes&platform=genesis").0, [1, 2, 3]);
        assert_eq!(narrowed("platform=snes,genesis&region=usa").0, [1, 3]);
        assert_eq!(narrowed("platform=snes&platform_logic=none").0, [3, 4]);
        assert_eq!(narrowed("installed=1").0, [1]);
        assert_eq!(narrowed("favorite=1").0, [4]);
        assert_eq!(narrowed("year=1996&players=1-2").0, [1, 2, 3, 4]);
        // A name with a comma in it can still be asked for.
        let (kept, facets) = narrowed("company=rare-ltd&facets=company,status");
        assert_eq!(kept.len(), 4);
        assert_eq!(facets["company"]["values"][0]["label"], "Rare, Ltd.");
        assert_eq!(facets["status"]["values"][0]["label"], "Never playing");
    }

    #[test]
    fn a_facet_counts_without_its_own_choice_and_with_every_other() {
        let (kept, facets) = narrowed("platform=snes&genre=rpg&facets=platform,genre");
        assert_eq!(kept, [1, 2]);
        assert_eq!(
            counts(&facets, "platform"),
            pairs(&[("snes", 2), ("genesis", 1)])
        );
        assert_eq!(
            counts(&facets, "genre"),
            pairs(&[("rpg", 2), ("action", 1)])
        );
        // What a count promises is what choosing it gives.
        for (value, count) in counts(&facets, "platform") {
            let picked = narrowed(&format!("platform={value}&genre=rpg")).0;
            assert_eq!(picked.len() as i64, count, "{value}");
        }
        assert!(facets.get("region").is_none(), "nobody asked");
    }

    #[test]
    fn a_choice_with_nothing_left_is_still_listed_by_name() {
        let (kept, facets) = narrowed("platform=nes,gone&region=usa&facets=platform");
        assert!(kept.is_empty());
        assert_eq!(
            facets["platform"]["total"], 2,
            "what dropping it brings back"
        );
        let rows = facets["platform"]["values"].as_array().unwrap();
        let nes = rows.iter().find(|row| row["value"] == "nes").unwrap();
        assert_eq!((&nes["label"], &nes["count"]), (&json!("NES"), &json!(0)));
        assert!(rows.iter().any(|row| row["value"] == "gone"));
    }

    #[test]
    fn a_long_list_is_cut_but_keeps_what_is_chosen() {
        let filters = Filters::parse(&query("genre=g59&facets=genre"), None).unwrap();
        let all: Vec<Tags> = (0..60)
            .map(|n| {
                let rom = json!({"metadatum": {"genres": [format!("G{n}")]}});
                tags_of(&rom, false, false)
            })
            .collect();
        let mut counter = filters.counter();
        for tags in &all {
            counter.keep(tags, true);
        }
        let facet = counter.facets(true)["genre"].take();
        let values = facet["values"].as_array().unwrap();
        assert_eq!((values.len(), &facet["more"]), (41, &json!(true)));
        assert_eq!(values[40]["value"], "g59");
        // A floor is not a count.
        assert_eq!(
            (&facet["partial"], &values[0]["count"]),
            (&json!(true), &Value::Null)
        );
    }

    #[test]
    fn a_misspelled_filter_is_refused_with_the_names_there_are() {
        for text in ["platfrom=snes", "facets=genres", "genre_logic=all"] {
            let error = Filters::parse(&query(text), Some(&["q", "facets"]))
                .err()
                .unwrap();
            assert_eq!(error.status, 400, "{text}");
        }
        let error = Filters::parse(&query("facets=x"), None).err().unwrap();
        assert!(error.error.contains("platform, genre, franchise"));
    }
}
