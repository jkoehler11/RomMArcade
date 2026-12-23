//! Links that leave the app: `target="_blank"` and `window.open`.
//!
//! WebKitGTK opens nothing for them unless the app does, so every such link
//! was dead on Linux.  They go to the player's own browser.

use tauri::Url;

/// The program that hands a link to the default browser, and its arguments.
fn opener(url: &str) -> (&'static str, Vec<&str>) {
    if cfg!(target_os = "windows") {
        ("rundll32", vec!["url.dll,FileProtocolHandler", url])
    } else if cfg!(target_os = "macos") {
        ("open", vec![url])
    } else {
        ("xdg-open", vec![url])
    }
}

/// Only web pages: another scheme could start any program on the machine.
fn is_web(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
}

pub fn open(url: &Url) {
    if !is_web(url) {
        println!(
            "rommarcade: link not opened: {} is not a web link",
            url.scheme()
        );
        return;
    }
    let (program, args) = opener(url.as_str());
    match crate::domain::program::command(program).args(args).spawn() {
        // Waited for on the side, so it does not stay behind as a zombie.
        Ok(mut child) => drop(std::thread::spawn(move || child.wait())),
        Err(error) => println!("rommarcade: link not opened: {program}: {error}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_web_links_leave_the_app() {
        let web = |url: &str| is_web(&url.parse().unwrap());
        assert!(web("https://github.com/a?b=c&d=e") && web("http://romm.local:7676"));
        assert!(!web("file:///etc/passwd") && !web("steam://run/1") && !web("about:blank"));
    }

    #[test]
    fn the_link_is_one_argument() {
        let url = "https://romm.local/search?q=a%20b&x=1";
        assert_eq!(opener(url).1.last(), Some(&url));
    }
}
