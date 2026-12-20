fn main() {
    // The commit a packaged build names in `--version`; CI sets it, and a
    // local build has none.
    println!("cargo:rerun-if-env-changed=ROMMARCADE_BUILD");
    let build = std::env::var("ROMMARCADE_BUILD").unwrap_or_default();
    println!("cargo:rustc-env=ROMMARCADE_BUILD={}", build.trim());
    let version = std::env::var("CARGO_PKG_VERSION").expect("cargo package version");
    println!("cargo:rustc-env=ROMMARCADE_VERSION={version}");
    tauri_build::build()
}
