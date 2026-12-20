//! Run another program and read what it says.

use std::io::Read;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// What an AppImage or the macOS bundle puts in its own environment.  Another
/// program that inherits it loads our libraries instead of its own.
const OWN_ENV: [&str; 6] = [
    "LD_LIBRARY_PATH",
    "LD_PRELOAD",
    "APPDIR",
    "APPIMAGE",
    "ARGV0",
    "OWD",
];

#[derive(Default)]
pub struct Ran {
    /// Nothing when the program is missing, was killed or ran out of time.
    pub code: Option<i32>,
    pub out: String,
    pub err: String,
}

impl Ran {
    pub fn ok(&self) -> bool {
        self.code == Some(0)
    }
}

/// A command without our packaging variables or, on Windows, a console window.
pub fn command(program: &str) -> Command {
    let mut command = Command::new(program);
    for name in OWN_ENV {
        command.env_remove(name);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    command
}

pub fn run(argv: &[&str], timeout: Duration) -> Ran {
    let failed = |message: String| Ran {
        err: message,
        ..Ran::default()
    };
    let Some((program, args)) = argv.split_first() else {
        return Ran::default();
    };
    let child = command(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn();
    let mut child = match child {
        Ok(child) => child,
        Err(error) => return failed(format!("{program}: {error}")),
    };
    // Read both while it runs: a full pipe would stop it.
    fn reader(pipe: Option<impl Read + Send + 'static>) -> std::sync::mpsc::Receiver<String> {
        let (sender, receiver) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            if let Some(mut pipe) = pipe {
                let _ = pipe.read_to_end(&mut bytes);
            }
            let _ = sender.send(String::from_utf8_lossy(&bytes).into_owned());
        });
        receiver
    }
    let out = reader(child.stdout.take());
    let err = reader(child.stderr.take());
    let deadline = Instant::now() + timeout;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) if Instant::now() < deadline => {
                std::thread::sleep(Duration::from_millis(25));
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return failed(format!("{program} did not answer in time"));
            }
        }
    };
    // A child it left behind may keep the pipe open; its answer is complete.
    let wait = Duration::from_secs(2);
    Ran {
        code: status.code(),
        out: out.recv_timeout(wait).unwrap_or_default(),
        err: err.recv_timeout(wait).unwrap_or_default(),
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    #[test]
    fn output_exit_codes_and_timeouts_are_told_apart() {
        let second = Duration::from_secs(5);
        let ran = run(&["sh", "-c", "echo hi; echo no >&2; exit 3"], second);
        assert_eq!(
            (ran.code, ran.out.trim(), ran.err.trim()),
            (Some(3), "hi", "no")
        );
        assert!(run(&["no-such-program-here"], second).code.is_none());
        let slow = run(&["sh", "-c", "sleep 30"], Duration::from_millis(100));
        assert!(slow.code.is_none() && slow.err.contains("in time"));
    }
}
