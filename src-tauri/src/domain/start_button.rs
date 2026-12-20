//! The controller's Start button ends a game.  Devices are only read: the
//! emulator gets every press too.  Linux only, as before.

#[cfg(any(target_os = "linux", test))]
mod detect {
    use std::collections::HashSet;

    const EV_KEY: u16 = 1;
    const BTN_START: u16 = 0x13b;
    /// 1P Start on an arcade encoder that says it is a keyboard.
    const KEY_1: u16 = 2;

    /// One device's keys, so a held button counts once.
    #[derive(Default)]
    pub struct Presses(HashSet<u16>);

    impl Presses {
        /// Whether this event is a new press of Start.  `is_encoder` is asked
        /// only about the `1` key.
        pub fn feed(&mut self, event: (u16, u16, i32), is_encoder: &dyn Fn() -> bool) -> bool {
            let (kind, code, value) = event;
            if kind != EV_KEY {
                return false;
            }
            match value {
                0 => {
                    self.0.remove(&code);
                    false
                }
                1 if code == BTN_START || (code == KEY_1 && is_encoder()) => self.0.insert(code),
                _ => false,
            }
        }
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn one_press_counts_once_and_the_one_key_only_on_an_encoder() {
            let mut presses = Presses::default();
            let (yes, no) = (|| true, || false);
            assert!(presses.feed((1, BTN_START, 1), &no));
            assert!(!presses.feed((1, BTN_START, 2), &no));
            assert!(!presses.feed((1, BTN_START, 0), &no));
            assert!(presses.feed((1, BTN_START, 1), &no));
            assert!(!presses.feed((1, KEY_1, 1), &no));
            assert!(presses.feed((1, KEY_1, 1), &yes));
            assert!(!presses.feed((3, BTN_START, 1), &yes));
        }
    }
}

/// Watch the controllers until `playing` says no, and run `pressed` on the
/// first press of Start.
#[cfg(target_os = "linux")]
pub fn watch(
    playing: impl Fn() -> bool + Send + 'static,
    is_encoder: impl Fn() -> bool + Send + 'static,
    pressed: impl FnOnce() + Send + 'static,
) {
    use std::io::Read;
    use std::os::fd::AsRawFd;
    use std::os::unix::fs::OpenOptionsExt;

    let rows = super::controllers::linux_controllers_at(std::path::Path::new("/sys/class/input"));
    let open = |row: &serde_json::Value| {
        std::fs::File::options()
            .read(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(row["path"].as_str()?)
            .ok()
    };
    let mut devices: Vec<_> = rows
        .iter()
        .filter_map(open)
        .map(|file| (file, detect::Presses::default()))
        .collect();
    if devices.is_empty() {
        return;
    }
    std::thread::spawn(move || {
        const SIZE: usize = std::mem::size_of::<libc::input_event>();
        let mut buffer = [0_u8; SIZE * 16];
        while playing() && !devices.is_empty() {
            let mut waits: Vec<_> = devices
                .iter()
                .map(|(file, _)| libc::pollfd {
                    fd: file.as_raw_fd(),
                    events: libc::POLLIN,
                    revents: 0,
                })
                .collect();
            // SAFETY: a valid array of the length given, open for the call.
            let ready = unsafe { libc::poll(waits.as_mut_ptr(), waits.len() as libc::nfds_t, 250) };
            if ready <= 0 {
                continue;
            }
            let mut waits = waits.into_iter();
            let mut start = false;
            devices.retain_mut(|(file, presses)| {
                if waits.next().is_none_or(|wait| wait.revents == 0) {
                    return true;
                }
                let count = match file.read(&mut buffer) {
                    Ok(0) => return false,
                    Ok(count) => count,
                    // An unplugged controller is gone for good.
                    Err(error) => return error.kind() == std::io::ErrorKind::WouldBlock,
                };
                for at in 0..count / SIZE {
                    let event = &buffer[at * SIZE..][..SIZE];
                    // The time comes first; type, code and value end the record.
                    let end = &event[SIZE - 8..];
                    let event = (
                        u16::from_ne_bytes([end[0], end[1]]),
                        u16::from_ne_bytes([end[2], end[3]]),
                        i32::from_ne_bytes([end[4], end[5], end[6], end[7]]),
                    );
                    start |= presses.feed(event, &is_encoder);
                }
                true
            });
            if start {
                pressed();
                return;
            }
        }
    });
}

#[cfg(not(target_os = "linux"))]
pub fn watch(
    _: impl Fn() -> bool + Send + 'static,
    _: impl Fn() -> bool + Send + 'static,
    _: impl FnOnce() + Send + 'static,
) {
}
