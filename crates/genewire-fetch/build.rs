//! `--version` prints the Python package version (`importlib.metadata`), so
//! the one source of truth is `[project] version` in the repository's
//! `pyproject.toml`, not a second hand-maintained copy. A missing or
//! unreadable version fails the build.

use std::path::Path;

fn main() {
    let manifest = std::env::var("CARGO_MANIFEST_DIR").expect("Cargo sets CARGO_MANIFEST_DIR");
    let path = Path::new(&manifest).join("../../pyproject.toml");
    println!("cargo:rerun-if-changed={}", path.display());
    let text = std::fs::read_to_string(&path).expect("pyproject.toml beside the workspace");
    let version = project_version(&text).expect("pyproject.toml [project] version");
    println!("cargo:rustc-env=GENEWIRE_PACKAGE_VERSION={version}");
    glibc_spawn_symbols();
}

/// Keep the executable within the glibc of the wheel's manylinux tag.
///
/// std's `Command::spawn` links its `posix_spawn` path, which takes weak
/// references to `pidfd_spawnp` and `pidfd_getpid`. Linked on glibc 2.39 or
/// newer, those references carry a hard `GLIBC_2.39` version need, so the
/// binary would not load on an older glibc and exceeds the manylinux tag
/// maturin derives from the extension. `genewire-fetch` never reaches that
/// path: its `pre_exec` closure makes std use fork/exec (std returns early
/// from `posix_spawn` when closures are set), and pidfds are used only with
/// the unstable `create_pidfd` option. Defining both symbols as address 0
/// gives exactly what the dynamic loader gives on glibc older than 2.39: a
/// null weak symbol, which std already treats as "unsupported".
fn glibc_spawn_symbols() {
    let os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let env = std::env::var("CARGO_CFG_TARGET_ENV").unwrap_or_default();
    if os == "linux" && env == "gnu" {
        for symbol in ["pidfd_spawnp", "pidfd_getpid"] {
            println!("cargo:rustc-link-arg-bins=-Wl,--defsym={symbol}=0");
        }
    }
}

fn project_version(text: &str) -> Option<String> {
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
        let Some(rest) = line.strip_prefix("version") else {
            continue;
        };
        let value = rest.trim_start().strip_prefix('=')?.trim();
        let value = value.strip_prefix('"')?.strip_suffix('"')?;
        if value.is_empty()
            || !value
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'.')
        {
            return None;
        }
        return Some(value.to_string());
    }
    None
}
