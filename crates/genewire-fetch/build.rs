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
