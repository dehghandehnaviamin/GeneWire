//! `genewire-fetch --config PATH`: the RFC 0009 native entry point for one
//! `genewire fetch` job, without a CPython interpreter.
//!
//! It implements the shared job contract J1–J13 of
//! `docs/rfcs/0009-native-fetch-entry-point.md` with the documented
//! differences (P4 pre-admission signals, P5 `python_output_copy_bytes` = 0,
//! the J1 argument grammar, J7 manifest keys and a silent J12 stdout
//! failure). The decoder stays the separate `genewire-bam-filter` child;
//! only the supervisor is native. Transport, policy and credential handling
//! stay in `genewire-core`.

pub mod args;
pub mod config;
pub mod envelope;
#[cfg(feature = "fault-injection")]
mod fault;
pub mod json;
pub mod paths;
mod signals;
pub mod supervise;
mod sys;
pub mod token;

use std::ffi::OsString;
use std::io::Write;
use std::sync::Arc;

use envelope::Out;

/// `importlib.metadata.version("genewire")`, from `pyproject.toml`.
pub const VERSION: &str = env!("GENEWIRE_PACKAGE_VERSION");
/// Python's `cli.ERRORS`: categories a top-level failure may report.
pub const ERRORS: [&str; 21] = [
    "InvalidQuery",
    "InvalidState",
    "Unsupported",
    "TicketInvalid",
    "AccessDenied",
    "NetworkPolicy",
    "ResponseInvalid",
    "TransportFailed",
    "ResourceLimit",
    "DeadlineExceeded",
    "Cancelled",
    "ConsumerFailed",
    "InternalFailure",
    "CleanupTimeout",
    "CheckpointInvalid",
    "CheckpointMissing",
    "CheckpointMismatch",
    "RecoveryBusy",
    "StorageFailure",
    "IntegrityFailed",
    "DestinationExists",
];
const OPERATION: &str = "fetch";

/// `cli._category`: an unknown category becomes `InternalFailure`.
fn category(error: &genewire_core::Error) -> String {
    let name = format!("{:?}", error.category);
    if ERRORS.contains(&name.as_str()) {
        name
    } else {
        "InternalFailure".into()
    }
}

enum Outcome {
    Text(String),
    Envelope(Out, i32),
}

/// What ended the work inside the signal block.
enum Inside {
    /// A result produced inside the block: carries `signal_cleanup_complete`.
    Result(Out, i32),
    /// Errors that leave the block as exceptions do in Python (J5, J6).
    Config(&'static str),
    Category(String),
    /// P4: a signal before the client exists.
    BeforeAdmission(i32),
}

fn cancelled_code(signals: &signals::Signals) -> i32 {
    128 + signals.first().unwrap_or(libc::SIGINT)
}

fn build_client(job: &config::Job) -> Result<genewire_core::Client, Inside> {
    let token = match &job.control_token_env {
        None => None,
        Some(name) => {
            // Raw bytes (P6): absent, empty, oversized or non-UTF-8 is J5.
            let raw = std::env::var_os(name).map(OsString::into_encoded_bytes);
            match raw {
                Some(raw) if !raw.is_empty() && raw.len() <= 65536 => {
                    Some(String::from_utf8(raw).map_err(|_| Inside::Config("control_token_env"))?)
                }
                _ => return Err(Inside::Config("control_token_env")),
            }
        }
    };
    let core = |e: genewire_core::Error| Inside::Category(category(&e));
    // The same construction as the PyO3 NativeClient and the Python wrapper.
    if let Some(pem) = &job.additional_ca_pem
        && (pem.is_empty() || pem.len() > 65536)
    {
        return Err(Inside::Category("InvalidQuery".into()));
    }
    let mut destinations = Vec::new();
    for destination in &job.destinations {
        let addresses = destination
            .addresses
            .iter()
            .map(|address| genewire_core::ip(address))
            .collect::<genewire_core::Result<Vec<_>>>()
            .map_err(core)?;
        let mut parsed =
            genewire_core::Destination::new(&destination.origin, addresses).map_err(core)?;
        parsed.allow_ticket_authorization = destination.allow_ticket_authorization;
        destinations.push(parsed);
    }
    let mut configuration =
        genewire_core::Configuration::new(&job.service, destinations).map_err(core)?;
    configuration.control_token = token;
    configuration.loopback_http_for_tests = job.loopback_http_for_tests;
    configuration.limits.query_timeout = std::time::Duration::from_millis(job.timeout_ms);
    // J6: max_source_bytes is the transport result budget.
    configuration.limits.result_bytes = job.max_source_bytes;
    configuration.additional_ca_pem = job.additional_ca_pem.clone();
    genewire_core::Client::new(configuration).map_err(core)
}

fn inside(job: &config::Job, token: &token::Cancellation, signals: &signals::Signals) -> Inside {
    // J7 gates, before any request or disk write.
    if job.manifest {
        return Inside::Result(envelope::failure(OPERATION, "Unsupported"), 1);
    }
    if std::fs::symlink_metadata(job.destination.to_path_buf()).is_ok() {
        return Inside::Result(envelope::failure(OPERATION, "DestinationExists"), 1);
    }
    if token.is_cancelled() {
        return Inside::BeforeAdmission(cancelled_code(signals));
    }
    let client = match build_client(job) {
        Ok(client) => client,
        Err(outcome) => return outcome,
    };
    let query = genewire_core::Query::new(&job.object_id, &job.reference, job.start, job.end);
    let stream = match query.and_then(|query| client.open(query)) {
        Ok(stream) => stream,
        Err(error) => {
            // A close error while the open failure propagates is dropped.
            let _ = client.close();
            return Inside::Category(category(&error));
        }
    };
    let limits = supervise::Limits {
        timeout_s: job.timeout_s,
        cleanup_timeout_s: job.cleanup_timeout_s,
        max_output_bytes: job.max_output_bytes,
    };
    let report = supervise::filter_bam(
        &stream,
        &job.destination,
        &job.reference,
        job.start,
        job.end,
        &limits,
        token,
    );
    drop(stream);
    let close_error = client.close().err().map(|e| category(&e));
    if report.internal {
        // As an unexpected Python exception after `finally` cleanup: a bare
        // InternalFailure envelope, exit 1.
        return Inside::Category("InternalFailure".into());
    }
    let ok = report.error.is_none() && close_error.is_none();
    let mut result = Out::object([
        ("operation", Out::text(OPERATION)),
        ("ok", Out::Bool(ok)),
        ("report", report.to_out()),
    ]);
    if let Some(error) = &close_error {
        result.insert("client_cleanup_error", Out::text(error));
    }
    let code = if report.error.as_deref() == Some("Cancelled") {
        cancelled_code(signals)
    } else if ok {
        0
    } else {
        1
    };
    Inside::Result(result, code)
}

fn execute(arguments: &[OsString]) -> Outcome {
    let path = match args::parse(arguments) {
        args::Command::Help => return Outcome::Text(args::HELP.to_string()),
        args::Command::Version => return Outcome::Text(format!("{VERSION}\n")),
        args::Command::Invalid => {
            return Outcome::Envelope(envelope::invalid("arguments", "arguments"), 2);
        }
        args::Command::Fetch(path) => path,
    };
    let job = match config::current_directory().and_then(|cwd| config::load_job(&path, &cwd)) {
        Ok(job) => job,
        Err(config::ConfigError(field)) => {
            return Outcome::Envelope(envelope::invalid(OPERATION, field), 2);
        }
    };
    let token = Arc::new(token::Cancellation::new());
    let Ok(signals) = signals::Signals::start(token.clone()) else {
        return Outcome::Envelope(envelope::failure(OPERATION, "StorageFailure"), 1);
    };
    let outcome = inside(&job, &token, &signals);
    let complete = signals.stop();
    match outcome {
        Inside::Result(mut result, mut code) => {
            result.insert("signal_cleanup_complete", Out::Bool(complete));
            if !complete {
                result.insert("ok", Out::Bool(false));
                code = 1;
            }
            Outcome::Envelope(result, code)
        }
        Inside::Config(field) => Outcome::Envelope(envelope::invalid(OPERATION, field), 2),
        Inside::Category(error) => Outcome::Envelope(envelope::failure(OPERATION, &error), 1),
        Inside::BeforeAdmission(code) => {
            Outcome::Envelope(envelope::failure(OPERATION, "Cancelled"), code)
        }
    }
}

/// The whole process. Returns the exit status (J13).
pub fn run() -> i32 {
    // First action, before any other thread exists (J8, P4).
    let original_mask = sys::block_job_signals().ok();
    sys::close_inherited_descriptors_on_exec();
    // Nothing on stderr, ever (J12); a panic is InternalFailure.
    std::panic::set_hook(Box::new(|_| {}));
    #[cfg(feature = "fault-injection")]
    let _ = fault::marker();
    let arguments: Vec<OsString> = std::env::args_os().skip(1).collect();
    let outcome = std::panic::catch_unwind(|| execute(&arguments)).unwrap_or_else(|_| {
        let operation = match args::parse(&arguments) {
            args::Command::Invalid => "arguments",
            _ => OPERATION,
        };
        Outcome::Envelope(envelope::failure(operation, "InternalFailure"), 1)
    });
    let (text, code) = match outcome {
        Outcome::Text(text) => (text, 0),
        Outcome::Envelope(result, code) => (envelope::dumps(&result), code),
    };
    // The signal machinery has stopped and the previous dispositions are
    // back: as in Python, a signal during the final write takes its normal
    // effect instead of staying blocked.
    if let Some(mask) = &original_mask {
        sys::restore_signal_mask(mask);
    }
    let mut stdout = std::io::stdout().lock();
    // A failed stdout write is exit 120, silently: CPython's status when the
    // buffered envelope cannot be flushed at exit (RFC 0009 phase 2
    // deviation; the silence is the J12 documented difference).
    match stdout
        .write_all(text.as_bytes())
        .and_then(|()| stdout.flush())
    {
        Ok(()) => code,
        Err(_) => STDOUT_FAILURE,
    }
}

/// Exit status after a failed stdout write (Python's flush-at-exit status).
pub const STDOUT_FAILURE: i32 = 120;

/// Test-build exports of the shared vocabulary (RFC 0009 drift control).
#[cfg(test)]
pub mod vocabulary {
    pub use crate::config::{
        DEFAULT_BYTES, DEFAULT_CLEANUP_TIMEOUT_S, DEFAULT_TIMEOUT_MS, DEFAULT_TIMEOUT_S,
        MAX_ADDRESSES, MAX_DESTINATIONS, OPTIONAL, REQUIRED,
    };
    pub use crate::{ERRORS, VERSION};
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn version_is_the_python_package_version() {
        let pyproject = include_str!("../../../pyproject.toml");
        assert!(pyproject.contains(&format!("\nversion = \"{VERSION}\"\n")));
        // The Cargo version is the same release in Cargo's spelling.
        let pep440 = env!("CARGO_PKG_VERSION")
            .replace("-alpha.", "a")
            .replace("-beta.", "b")
            .replace("-rc.", "rc");
        assert_eq!(pep440, VERSION);
    }

    #[test]
    fn vocabulary_matches_python_constants() {
        let cli = include_str!("../../../python/genewire/cli.py");
        for name in vocabulary::ERRORS {
            assert!(cli.contains(&format!("\"{name}\"")), "{name}");
        }
        for key in vocabulary::REQUIRED
            .iter()
            .chain(vocabulary::OPTIONAL.iter())
        {
            assert!(cli.contains(&format!("\"{key}\"")), "{key}");
        }
        for expected in [
            "\"max_source_bytes\": 1024**3, \"max_output_bytes\": 1024**3",
            "\"timeout_s\": 600, \"cleanup_timeout_s\": 5, \"timeout_ms\": 600000",
            "1 <= len(destinations) <= 32",
            "1 <= len(addresses) <= 16",
        ] {
            assert!(cli.contains(expected), "{expected}");
        }
        assert_eq!(vocabulary::DEFAULT_BYTES, 1024 * 1024 * 1024);
        assert_eq!(
            (
                vocabulary::DEFAULT_TIMEOUT_S,
                vocabulary::DEFAULT_CLEANUP_TIMEOUT_S
            ),
            (600.0, 5.0)
        );
        assert_eq!(vocabulary::DEFAULT_TIMEOUT_MS, 600_000);
        assert_eq!(
            (vocabulary::MAX_DESTINATIONS, vocabulary::MAX_ADDRESSES),
            (32, 16)
        );
        let analysis = include_str!("../../../python/genewire/analysis.py");
        for expected in [
            "DECODER_NAME = \"genewire-bam-filter\"",
            "_DECODER_THREADS = 1",
            "read_chunk(65536)",
            "diagnostics > 65536",
            "{\"PATH\": os.defpath, \"PYTHONNOUSERSITE\": \"1\", \"LC_ALL\": \"C\", \"LANG\": \"C\"}",
            "prefix=\".genewire-\", suffix=\".partial\"",
        ] {
            assert!(analysis.contains(expected), "{expected}");
        }
        assert_eq!(supervise::DECODER_NAME, "genewire-bam-filter");
        assert_eq!(
            (supervise::CHUNK, supervise::MAX_DIAGNOSTICS),
            (65536, 65536)
        );
    }
}
