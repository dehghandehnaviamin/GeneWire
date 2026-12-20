//! `genewire-bam-filter REFERENCE START END [THREADS]`.
//!
//! The supervised product decoder: `genewire.analysis` executes the copy
//! packaged inside the installed `genewire` package directly. It reads BAM on
//! stdin and writes the filtered BAM on stdout. Exit status 0 means a complete
//! filtered stream was written; any failure exits non-zero and writes nothing
//! to stderr, so diagnostics never carry genomic content or query values.

use std::num::NonZero;
use std::process::ExitCode;

fn run() -> Option<()> {
    // Non-UTF-8 arguments are rejected here rather than by a panicking
    // `std::env::args`.
    let args = std::env::args_os()
        .skip(1)
        .map(|value| value.into_string().ok())
        .collect::<Option<Vec<String>>>()?;
    if !(3..=4).contains(&args.len()) {
        return None;
    }
    let start: u32 = args[1].parse().ok()?;
    let end: u32 = args[2].parse().ok()?;
    let threads = match args.get(3) {
        Some(value) => NonZero::new(value.parse::<usize>().ok()?)?,
        None => NonZero::<usize>::MIN,
    };
    let query = genewire_bam::Query::new(&args[0], start, end).ok()?;
    let (input, output) = (
        genewire_bam::stdin_file().ok()?,
        genewire_bam::stdout_file().ok()?,
    );
    genewire_bam::filter(input, output, &query, threads).ok()?;
    Some(())
}

fn main() -> ExitCode {
    // A panic must not print its message (which may carry values) to stderr;
    // it still ends the process with a non-zero status.
    std::panic::set_hook(Box::new(|_| {}));
    match run() {
        Some(()) => ExitCode::SUCCESS,
        None => ExitCode::FAILURE,
    }
}
