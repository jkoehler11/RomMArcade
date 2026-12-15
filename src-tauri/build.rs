use std::env;
use std::fs;
use std::path::{Path, PathBuf};

/// Read the commit stamp `packaging/stamp_build.py` writes into
/// `rommarcade/_build.py`.  A source checkout carries the empty default.
fn build_stamp(root: &Path) -> String {
    let path = root.join("rommarcade").join("_build.py");
    println!("cargo:rerun-if-changed={}", path.display());
    let text = fs::read_to_string(&path).unwrap_or_default();
    for line in text.lines() {
        let line = line.trim();
        let Some(rest) = line.strip_prefix("COMMIT") else {
            continue;
        };
        let Some((_, value)) = rest.split_once('=') else {
            continue;
        };
        return value
            .trim()
            .trim_matches('"')
            .trim_matches('\'')
            .to_string();
    }
    String::new()
}

/// Read the `[project] version` from pyproject.toml, the same number the
/// Python package reports and the release workflow bumps.
fn python_version(root: &Path) -> String {
    let path = root.join("pyproject.toml");
    println!("cargo:rerun-if-changed={}", path.display());
    let text = fs::read_to_string(&path).unwrap_or_default();
    let mut in_project = false;
    for line in text.lines() {
        let line = line.trim();
        if line.starts_with('[') {
            in_project = line == "[project]";
            continue;
        }
        if !in_project {
            continue;
        }
        if let Some(rest) = line.strip_prefix("version") {
            if let Some((_, value)) = rest.split_once('=') {
                return value
                    .trim()
                    .trim_matches('"')
                    .trim_matches('\'')
                    .to_string();
            }
        }
    }
    String::new()
}

fn main() {
    let manifest = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("manifest dir"));
    let root = manifest.parent().expect("src-tauri has a parent");
    let build = build_stamp(root);
    let version = python_version(root);
    println!("cargo:rustc-env=ROMMARCADE_BUILD={build}");
    if !version.is_empty() {
        println!("cargo:rustc-env=ROMMARCADE_VERSION={version}");
    } else {
        println!(
            "cargo:rustc-env=ROMMARCADE_VERSION={}",
            env::var("CARGO_PKG_VERSION").expect("cargo package version")
        );
    }
    tauri_build::build()
}
