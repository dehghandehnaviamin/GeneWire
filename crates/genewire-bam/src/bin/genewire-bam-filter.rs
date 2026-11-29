//! Diagnostic CLI: `genewire-bam-filter REFERENCE START END [THREADS]`.
//!
//! Reads BAM on stdin and writes the filtered BAM on stdout. Exit status 0
//! means a complete filtered stream was written; any failure exits 1 and
//! writes nothing to stderr, so diagnostics never carry genomic content.

use std::num::NonZero;
use std::process::ExitCode;

fn run() -> Option<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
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
    match run() {
        Some(()) => ExitCode::SUCCESS,
        None => ExitCode::FAILURE,
    }
}
