//! Which certificate authorities HTTPS trusts.
//!
//! On the desktop reqwest asks the system through `rustls-platform-verifier`.
//! On Android that verifier needs a JNI start-up this app does not make, and
//! without it every HTTPS request failed.  Android keeps the authorities the
//! phone trusts as readable PEM files, so the app reads those instead.

use reqwest::blocking::ClientBuilder;

/// The same trust as the rest of the system, wherever the client is built.
pub fn roots(builder: ClientBuilder) -> ClientBuilder {
    #[cfg(target_os = "android")]
    {
        let certs = android::system_roots();
        if !certs.is_empty() {
            return builder.tls_certs_only(certs.iter().cloned());
        }
    }
    builder
}

#[cfg(target_os = "android")]
mod android {
    use reqwest::Certificate;
    use std::sync::OnceLock;

    /// Android 14 and later update the list through the Conscrypt module; older
    /// versions keep it in the system image.  User-added authorities are not
    /// readable by apps, and a server signed by one needs certificate checks
    /// turned off in the server settings, as on the desktop.
    const FOLDERS: [&str; 2] = [
        "/apex/com.android.conscrypt/cacerts",
        "/system/etc/security/cacerts",
    ];

    pub(super) fn system_roots() -> &'static [Certificate] {
        static ROOTS: OnceLock<Vec<Certificate>> = OnceLock::new();
        ROOTS.get_or_init(|| {
            for folder in FOLDERS {
                let Ok(entries) = std::fs::read_dir(folder) else {
                    continue;
                };
                let certs: Vec<Certificate> = entries
                    .flatten()
                    .filter_map(|entry| std::fs::read(entry.path()).ok())
                    .filter_map(|pem| Certificate::from_pem(&pem).ok())
                    .collect();
                if !certs.is_empty() {
                    println!(
                        "rommarcade: {} trusted authorities from {folder}",
                        certs.len()
                    );
                    return certs;
                }
            }
            println!("rommarcade: no trusted authorities found on this device");
            Vec::new()
        })
    }
}
