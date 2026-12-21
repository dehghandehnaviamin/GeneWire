//! RFC 0009 fault-injection seams, compiled only with the `fault-injection`
//! feature into a separate test build. The packaged binary never contains
//! this module; `tools/check_package.py` rejects an executable that carries
//! `MARKER` or the variable prefix.
//!
//! Variables (any non-empty value enables a seam):
//! - `GENEWIRE_FETCH_FAULT_DENY_KILLPG`: every group signal fails with EPERM.
//! - `GENEWIRE_FETCH_FAULT_OUTPUT`: staging flush and close fail.
//! - `GENEWIRE_FETCH_FAULT_SIGNAL_AFTER_LINK`: SIGINT is sent to the process
//!   right after the no-overwrite link, inside the publication lock.
//! - `GENEWIRE_FETCH_FAULT_SIGNAL_STALL`: the signal thread does not stop
//!   within its 1 s bound.
//! - `GENEWIRE_FETCH_FAULT_PANIC`: `supervise` panics once the decoder and
//!   the input pump run; `pump` panics in the input pump instead.

pub const MARKER: &str = "genewire-fetch-fault-injection-build";

fn enabled(name: &str) -> bool {
    std::env::var_os(format!("GENEWIRE_FETCH_FAULT_{name}")).is_some_and(|v| !v.is_empty())
}

pub fn deny_killpg() -> bool {
    enabled("DENY_KILLPG")
}

pub fn output() -> bool {
    enabled("OUTPUT")
}

pub fn signal_after_link() -> bool {
    enabled("SIGNAL_AFTER_LINK")
}

pub fn signal_stall() -> bool {
    enabled("SIGNAL_STALL")
}

/// The panic seam's location, if enabled.
pub fn panic_in(location: &str) -> bool {
    std::env::var_os("GENEWIRE_FETCH_FAULT_PANIC").is_some_and(|v| v == location)
}

/// Keep `MARKER` in the binary's data.
pub fn marker() -> &'static str {
    std::hint::black_box(MARKER)
}
