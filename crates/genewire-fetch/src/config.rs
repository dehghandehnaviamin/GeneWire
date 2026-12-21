//! J2–J4: read and validate one job file exactly as `genewire.cli.load_job`
//! does for `fetch`, reporting only the first failing field.

use std::ffi::OsStr;
use std::fs::OpenOptions;
use std::io::Read;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::PathBuf;

use crate::json::{self, Json};
use crate::paths::PurePath;
use crate::sys;

/// Largest job and CA file (bytes).
pub const FILE_LIMIT: u64 = 65536;
pub const REQUIRED: [&str; 8] = [
    "version",
    "service",
    "destinations",
    "object_id",
    "reference",
    "start",
    "end",
    "destination",
];
pub const OPTIONAL: [&str; 12] = [
    "workspace",
    "expected_sha256",
    "max_source_bytes",
    "max_output_bytes",
    "timeout_s",
    "cleanup_timeout_s",
    "timeout_ms",
    "loopback_http_for_tests",
    "control_token_env",
    "additional_ca_file",
    "source_manifest",
    "source_version",
];
pub const DEFAULT_BYTES: u64 = 1024 * 1024 * 1024;
pub const DEFAULT_TIMEOUT_S: f64 = 600.0;
pub const DEFAULT_CLEANUP_TIMEOUT_S: f64 = 5.0;
pub const DEFAULT_TIMEOUT_MS: u64 = 600_000;
pub const MAX_TIMEOUT_MS: i128 = 86_400_000;
pub const MAX_SECONDS: f64 = 86_400.0;
pub const MAX_DESTINATIONS: usize = 32;
pub const MAX_ADDRESSES: usize = 16;

/// An `InvalidConfig` failure; the value is the reported `field`.
#[derive(Debug, PartialEq, Eq)]
pub struct ConfigError(pub &'static str);

const SCHEMA: ConfigError = ConfigError("schema");

#[derive(Debug)]
pub struct Destination {
    pub origin: String,
    pub addresses: Vec<String>,
    pub allow_ticket_authorization: bool,
}

#[derive(Debug)]
pub struct Job {
    pub service: String,
    pub destinations: Vec<Destination>,
    pub object_id: String,
    pub reference: String,
    pub start: u64,
    pub end: u64,
    pub destination: PurePath,
    pub max_source_bytes: u64,
    pub max_output_bytes: u64,
    pub timeout_s: f64,
    pub cleanup_timeout_s: f64,
    pub timeout_ms: u64,
    pub loopback_http_for_tests: bool,
    pub control_token_env: Option<String>,
    pub additional_ca_pem: Option<Vec<u8>>,
    /// `source_manifest`/`source_version` present: `Unsupported` at the
    /// first gate (J7, phase 1). The manifest file is never opened.
    pub manifest: bool,
}

/// `recovery._valid_text`.
pub fn valid_text(value: Option<&Json>) -> Option<&str> {
    match value {
        Some(Json::Str(text)) if valid_str(text) => Some(text),
        _ => None,
    }
}

/// The text rule of `recovery._valid_text` for a string already in hand.
fn valid_str(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 4096
        && !text
            .chars()
            .any(|c| (c as u32) < 32 || (127..=159).contains(&(c as u32)))
}

/// `cli._read`: one bounded descriptor-checked read. An error from the open
/// or the read is `schema`; a failed check is `failed`.
fn read(path: &PurePath, private: bool, failed: &'static str) -> Result<Vec<u8>, ConfigError> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path.to_path_buf())
        .map_err(|_| SCHEMA)?;
    let info = file.metadata().map_err(|_| SCHEMA)?;
    let euid = sys::effective_uid();
    let mask = if private { 0o077 } else { 0o022 };
    if !info.file_type().is_file()
        || info.size() > FILE_LIMIT
        || info.mode() & mask != 0
        || !(info.uid() == euid || (!private && info.uid() == 0))
        || (private && info.nlink() != 1)
    {
        return Err(ConfigError(failed));
    }
    let mut data = Vec::new();
    file.take(FILE_LIMIT + 1)
        .read_to_end(&mut data)
        .map_err(|_| SCHEMA)?;
    if data.len() as u64 > FILE_LIMIT {
        return Err(ConfigError(failed));
    }
    Ok(data)
}

fn int(value: &Json) -> Option<i128> {
    match value {
        Json::Int(n) => Some(*n),
        _ => None,
    }
}

fn token_name(text: &str) -> bool {
    let bytes = text.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= 128
        && (bytes[0].is_ascii_uppercase() || bytes[0] == b'_')
        && bytes[1..]
            .iter()
            .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || *b == b'_')
}

fn digest(text: &str) -> bool {
    text.len() == 64
        && text
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Load the job file at `argument` (the `--config` value) against `cwd`.
pub fn load_job(argument: &OsStr, cwd: &PurePath) -> Result<Job, ConfigError> {
    let config_path = cwd.join(&PurePath::from_os(argument));
    let parent = std::fs::canonicalize(config_path.parent().to_path_buf()).map_err(|_| SCHEMA)?;
    let parent = PurePath::from_os(parent.as_os_str());
    let data = json::parse(&read(&config_path, true, "configuration_file")?).map_err(|_| SCHEMA)?;
    validate(&data, &parent)
}

/// The J3/J4 checks, in Python's order, on a parsed document.
pub fn validate(data: &Json, parent: &PurePath) -> Result<Job, ConfigError> {
    let Json::Object(members) = data else {
        return Err(SCHEMA);
    };
    if !REQUIRED.iter().all(|key| data.get(key).is_some())
        || members
            .iter()
            .any(|(key, _)| !REQUIRED.contains(&key.as_str()) && !OPTIONAL.contains(&key.as_str()))
    {
        return Err(SCHEMA);
    }
    let field = |key: &str| data.get(key);
    if field("version").and_then(int) != Some(1) {
        return Err(ConfigError("version"));
    }
    let mut texts = Vec::new();
    for key in ["service", "object_id", "reference", "destination"] {
        texts.push(valid_text(field(key)).ok_or(ConfigError(key))?.to_string());
    }
    let [service, object_id, reference, destination_text] =
        <[String; 4]>::try_from(texts).map_err(|_| SCHEMA)?;
    if object_id == "." || object_id == ".." || reference == "*" {
        return Err(ConfigError("query"));
    }
    let coordinate = |key: &str| {
        field(key)
            .and_then(int)
            .filter(|n| (0..=u32::MAX as i128).contains(n))
    };
    let (Some(start), Some(end)) = (coordinate("start"), coordinate("end")) else {
        return Err(ConfigError("query"));
    };
    if start >= end {
        return Err(ConfigError("query"));
    }
    let mut limits = [DEFAULT_BYTES, DEFAULT_BYTES, DEFAULT_TIMEOUT_MS];
    for (slot, key) in limits
        .iter_mut()
        .zip(["max_source_bytes", "max_output_bytes", "timeout_ms"])
    {
        let maximum = if key == "timeout_ms" {
            MAX_TIMEOUT_MS
        } else {
            i64::MAX as i128
        };
        if let Some(value) = field(key) {
            match int(value) {
                Some(n) if 0 < n && n <= maximum => *slot = n as u64,
                _ => return Err(ConfigError(key)),
            }
        }
    }
    let mut seconds = [DEFAULT_TIMEOUT_S, DEFAULT_CLEANUP_TIMEOUT_S];
    for (slot, key) in seconds.iter_mut().zip(["timeout_s", "cleanup_timeout_s"]) {
        if let Some(value) = field(key) {
            let number = match value {
                Json::Int(n) if 0 < *n && *n <= MAX_SECONDS as i128 => *n as f64,
                Json::Float(f) if 0.0 < *f && *f <= MAX_SECONDS => *f,
                _ => return Err(ConfigError(key)),
            };
            *slot = number;
        }
    }
    let loopback = match field("loopback_http_for_tests") {
        None => false,
        Some(Json::Bool(flag)) => *flag,
        Some(_) => return Err(ConfigError("loopback_http_for_tests")),
    };
    let control_token_env = match field("control_token_env") {
        None | Some(Json::Null) => None,
        Some(Json::Str(name)) if token_name(name) => Some(name.clone()),
        Some(_) => return Err(ConfigError("control_token_env")),
    };
    let destinations = match field("destinations") {
        Some(Json::Object(entries)) if (1..=MAX_DESTINATIONS).contains(&entries.len()) => entries,
        _ => return Err(ConfigError("destinations")),
    };
    // File order, one origin's checks completing before the next (J3).
    let mut parsed = Vec::new();
    for (origin, policy) in destinations {
        let origin_value = Json::Str(origin.clone());
        let Json::Object(policy_members) = policy else {
            return Err(ConfigError("destinations"));
        };
        if valid_text(Some(&origin_value)).is_none()
            || policy.get("addresses").is_none()
            || policy_members
                .iter()
                .any(|(key, _)| key != "addresses" && key != "allow_ticket_authorization")
        {
            return Err(ConfigError("destinations"));
        }
        let allowed = match policy.get("allow_ticket_authorization") {
            None => Some(false),
            Some(Json::Bool(flag)) => Some(*flag),
            Some(_) => None,
        };
        let addresses: Option<Vec<String>> = match policy.get("addresses") {
            Some(Json::Array(items)) if (1..=MAX_ADDRESSES).contains(&items.len()) => items
                .iter()
                .map(|item| match item {
                    Json::Str(text) => Some(text.clone()),
                    _ => None,
                })
                .collect(),
            _ => None,
        };
        let (Some(addresses), Some(allowed)) = (addresses, allowed) else {
            return Err(ConfigError("destinations"));
        };
        // P3: exactly the core grammar; anything else is schema.
        if !addresses
            .iter()
            .all(|address| genewire_core::ip(address).is_ok())
        {
            return Err(SCHEMA);
        }
        parsed.push(Destination {
            origin: origin.clone(),
            addresses,
            allow_ticket_authorization: allowed,
        });
    }
    let local = |value: Option<&Json>, key: &'static str| -> Result<PurePath, ConfigError> {
        let text = valid_text(value).ok_or(ConfigError(key))?;
        Ok(parent.join(&PurePath::new(text.as_bytes())))
    };
    let target = parent.join(&PurePath::new(destination_text.as_bytes()));
    // Python evaluates the default workspace eagerly: `with_name` fails on
    // an empty name (`/`) even when a workspace is given.
    if target.name().is_empty() {
        return Err(SCHEMA);
    }
    if let Some(workspace) = field("workspace") {
        local(Some(workspace), "workspace")?;
    } else {
        // `local(str(target.with_name(target.name + ".job")), "workspace")`:
        // the default is checked like a given value. A path that is not
        // valid UTF-8 cannot be encoded by Python (surrogate escapes).
        let mut name = target.name().to_vec();
        name.extend_from_slice(b".job");
        let default = target.parent().join(&PurePath::new(&name)).to_bytes();
        if !std::str::from_utf8(&default).is_ok_and(valid_str) {
            return Err(ConfigError("workspace"));
        }
    }
    let manifest = if field("source_manifest").is_some() {
        valid_text(field("source_version")).ok_or(ConfigError("source_version"))?;
        local(field("source_manifest"), "source_manifest")?;
        true
    } else if field("source_version").is_some() {
        return Err(ConfigError("source_manifest"));
    } else {
        false
    };
    match field("expected_sha256") {
        None | Some(Json::Null) => {}
        Some(Json::Str(text)) if digest(text) => {}
        Some(_) => return Err(ConfigError("expected_sha256")),
    }
    let additional_ca_pem = match field("additional_ca_file") {
        None => None,
        Some(value) => Some(read(
            &local(Some(value), "additional_ca_file")?,
            false,
            "additional_ca_file",
        )?),
    };
    Ok(Job {
        service,
        destinations: parsed,
        object_id,
        reference,
        start: start as u64,
        end: end as u64,
        destination: target,
        max_source_bytes: limits[0],
        max_output_bytes: limits[1],
        timeout_s: seconds[0],
        cleanup_timeout_s: seconds[1],
        timeout_ms: limits[2],
        loopback_http_for_tests: loopback,
        control_token_env,
        additional_ca_pem,
        manifest,
    })
}

/// The `--config` value's working directory (`os.getcwd()`).
pub fn current_directory() -> Result<PurePath, ConfigError> {
    let cwd: PathBuf = std::env::current_dir().map_err(|_| SCHEMA)?;
    Ok(PurePath::from_os(cwd.as_os_str()))
}

#[cfg(test)]
mod tests {
    use super::*;

    type Members = Vec<(String, Json)>;

    fn base() -> Members {
        let s = |t: &str| Json::Str(t.into());
        vec![
            ("version".into(), Json::Int(1)),
            ("service".into(), s("http://127.0.0.1:1/reads/")),
            (
                "destinations".into(),
                Json::Object(vec![(
                    "http://127.0.0.1:1".into(),
                    Json::Object(vec![(
                        "addresses".into(),
                        Json::Array(vec![s("127.0.0.1")]),
                    )]),
                )]),
            ),
            ("object_id".into(), s("synthetic")),
            ("reference".into(), s("chr")),
            ("start".into(), Json::Int(0)),
            ("end".into(), Json::Int(1)),
            ("destination".into(), s("out.bam")),
        ]
    }

    fn check(edit: impl FnOnce(&mut Vec<(String, Json)>)) -> Result<Job, ConfigError> {
        let mut members = base();
        edit(&mut members);
        validate(&Json::Object(members), &PurePath::new(b"/root"))
    }

    fn set(members: &mut Vec<(String, Json)>, key: &str, value: Json) {
        members.retain(|(k, _)| k != key);
        members.push((key.into(), value));
    }

    #[test]
    fn defaults_and_paths() {
        let job = check(|_| {}).unwrap();
        assert_eq!(job.destination, PurePath::new(b"/root/out.bam"));
        assert_eq!(
            (job.max_source_bytes, job.max_output_bytes, job.timeout_ms),
            (1 << 30, 1 << 30, 600_000)
        );
        assert_eq!((job.timeout_s, job.cleanup_timeout_s), (600.0, 5.0));
        assert!(!job.loopback_http_for_tests && job.control_token_env.is_none() && !job.manifest);
        assert_eq!(
            check(|m| set(m, "destination", Json::Str("/".into()))).unwrap_err(),
            SCHEMA
        );
    }

    #[test]
    fn default_workspace_is_checked_like_a_given_one() {
        let members = || Json::Object(base());
        let at = |parent: &[u8]| validate(&members(), &PurePath::new(parent));
        assert!(at(b"/root").is_ok());
        // Python cannot encode a surrogate-escaped (non-UTF-8) path.
        assert_eq!(at(b"/root/\xff").unwrap_err().0, "workspace");
        assert_eq!(at(b"/root/a\x7fb").unwrap_err().0, "workspace");
        // The default adds ".job", which can pass the 4096-byte bound.
        let long = [b"/".as_slice(), &[b'd'; 4084]].concat();
        assert_eq!(at(&long).unwrap_err().0, "workspace");
        // A given workspace replaces the default entirely.
        let given = |parent: &[u8]| {
            let mut m = base();
            set(&mut m, "workspace", Json::Str("/elsewhere/job".into()));
            validate(&Json::Object(m), &PurePath::new(parent))
        };
        assert!(given(b"/root/\xff").is_ok());
    }

    #[test]
    fn first_failing_field_in_python_order() {
        let r = |edit: &dyn Fn(&mut Members)| check(|m| edit(m)).unwrap_err().0;
        assert_eq!(r(&|m| set(m, "unknown", Json::Null)), "schema");
        assert_eq!(r(&|m| m.retain(|(k, _)| k != "end")), "schema");
        assert_eq!(r(&|m| set(m, "version", Json::Bool(true))), "version");
        assert_eq!(
            r(&|m| {
                set(m, "version", Json::Int(2));
                set(m, "service", Json::Null)
            }),
            "version"
        );
        assert_eq!(
            r(&|m| {
                set(m, "service", Json::Null);
                set(m, "start", Json::Int(5))
            }),
            "service"
        );
        assert_eq!(r(&|m| set(m, "object_id", Json::Str("..".into()))), "query");
        assert_eq!(r(&|m| set(m, "start", Json::Float(0.0))), "query");
        assert_eq!(r(&|m| set(m, "start", Json::BigInt)), "query");
        assert_eq!(
            r(&|m| {
                set(m, "start", Json::Int(1));
                set(m, "timeout_ms", Json::Int(0))
            }),
            "query"
        );
        assert_eq!(
            r(&|m| {
                set(m, "timeout_ms", Json::Int(0));
                set(m, "timeout_s", Json::Int(0))
            }),
            "timeout_ms"
        );
        assert_eq!(
            r(&|m| set(m, "max_source_bytes", Json::Int(1 << 63))),
            "max_source_bytes"
        );
        assert_eq!(r(&|m| set(m, "timeout_s", Json::BigInt)), "timeout_s");
        assert_eq!(
            r(&|m| set(m, "cleanup_timeout_s", Json::Float(86400.5))),
            "cleanup_timeout_s"
        );
        assert_eq!(
            r(&|m| set(m, "loopback_http_for_tests", Json::Int(1))),
            "loopback_http_for_tests"
        );
        assert_eq!(
            r(&|m| set(m, "control_token_env", Json::Str("lower".into()))),
            "control_token_env"
        );
        assert_eq!(
            r(&|m| set(m, "destinations", Json::Object(vec![]))),
            "destinations"
        );
        assert_eq!(
            r(&|m| set(m, "source_version", Json::Str("v".into()))),
            "source_manifest"
        );
        assert_eq!(
            r(&|m| set(m, "source_manifest", Json::Str("m".into()))),
            "source_version"
        );
        assert_eq!(
            r(&|m| set(m, "expected_sha256", Json::Str("A".repeat(64)))),
            "expected_sha256"
        );
        assert_eq!(
            r(&|m| set(m, "workspace", Json::Str(String::new()))),
            "workspace"
        );
        assert_eq!(
            r(&|m| set(m, "additional_ca_file", Json::Null)),
            "additional_ca_file"
        );
    }

    #[test]
    fn origins_are_checked_in_file_order() {
        let policy = |addresses: Json| Json::Object(vec![("addresses".into(), addresses)]);
        let order = |first: Json, second: Json| {
            check(|m| {
                set(
                    m,
                    "destinations",
                    Json::Object(vec![
                        ("http://b/".into(), first),
                        ("http://a/".into(), second),
                    ]),
                )
            })
            .unwrap_err()
            .0
        };
        let bad_address = policy(Json::Array(vec![Json::Str("1.2.3".into())]));
        let bad_policy = policy(Json::Str("x".into()));
        assert_eq!(order(bad_address.clone(), bad_policy.clone()), "schema");
        assert_eq!(order(bad_policy, bad_address), "destinations");
    }

    #[test]
    fn manifest_keys_are_flagged_without_opening_the_file() {
        let job = check(|m| {
            set(
                m,
                "source_manifest",
                Json::Str("absent/manifest.json".into()),
            );
            set(m, "source_version", Json::Str("v1".into()));
        })
        .unwrap();
        assert!(job.manifest);
    }
}
