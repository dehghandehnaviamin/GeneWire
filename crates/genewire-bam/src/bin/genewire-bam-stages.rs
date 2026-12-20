//! Diagnostic-only stage accounting (D031 M14 A2); not part of the product.
//!
//! `genewire-bam-stages PATH REFERENCE START END [THREADS]` filters the BAM
//! file at PATH exactly as `genewire-bam-filter` does, writes the filtered BAM
//! on stdout and one JSON object of numbers on stderr: stage durations, counts,
//! the input BGZF blocks a block pass-through could copy unchanged and the
//! blocks the RFC 0007 filter actually copied. It fails if those two counts
//! differ. It never prints record names, sequences or paths. Any failure
//! exits 1.

use std::fs::File;
use std::io::{self, BufReader, Read, Write};
use std::num::NonZero;
use std::process::ExitCode;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Instant;

use genewire_bam::{Framing, Probe, Stage};

/// Decompressed sizes (ISIZE) of every BGZF block, read without inflating.
fn block_sizes(path: &str) -> io::Result<Vec<u64>> {
    let mut input = BufReader::new(File::open(path)?);
    let mut sizes = Vec::new();
    let mut fixed = [0u8; 12];
    loop {
        match input.read(&mut fixed[..1])? {
            0 => return Ok(sizes),
            _ => input.read_exact(&mut fixed[1..])?,
        }
        if fixed[..4] != [31, 139, 8, 4] {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let mut extra = vec![0u8; usize::from(u16::from_le_bytes([fixed[10], fixed[11]]))];
        input.read_exact(&mut extra)?;
        let mut bsize = None;
        let mut at = 0;
        while at + 4 <= extra.len() {
            let len = usize::from(u16::from_le_bytes([extra[at + 2], extra[at + 3]]));
            if extra[at..at + 2] == *b"BC" && len == 2 && at + 6 <= extra.len() {
                bsize = Some(u64::from(u16::from_le_bytes([
                    extra[at + 4],
                    extra[at + 5],
                ])));
            }
            at += 4 + len;
        }
        let rest = bsize.ok_or(io::ErrorKind::InvalidData)? + 1;
        let skip = rest
            .checked_sub(12 + extra.len() as u64 + 4)
            .ok_or(io::ErrorKind::InvalidData)?;
        io::copy(&mut (&mut input).take(skip), &mut io::sink())?;
        let mut isize = [0u8; 4];
        input.read_exact(&mut isize)?;
        sizes.push(u64::from(u32::from_le_bytes(isize)));
    }
}

/// One contiguous decompressed span of the input stream.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Span {
    Header,
    Rejected,
    Kept { bin_changed: bool },
}

/// Why a block is (in)eligible, in priority order.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
struct Flags {
    header: bool,
    dirty_edge: bool,
    rejected: bool,
    bin_changed: bool,
}

/// Classifies input blocks for a block pass-through. A block is eligible when
/// the header is not in it, no span crosses either of its edges, and every
/// record in it is kept with an unchanged `bin`. Empty blocks are ignored.
#[derive(Debug, Default)]
struct Eligibility {
    sizes: Vec<u64>,
    block: usize,
    block_end: u64,
    offset: u64,
    flags: Flags,
    eligible: u64,
    eligible_bytes: u64,
    /// Ineligible blocks by first reason: header, edge, rejection, bin.
    lost: [u64; 4],
}

impl Eligibility {
    fn new(sizes: &[u64]) -> Self {
        let sizes: Vec<u64> = sizes.iter().copied().filter(|&s| s > 0).collect();
        let block_end = sizes.first().copied().unwrap_or(0);
        Eligibility {
            sizes,
            block_end,
            ..Default::default()
        }
    }

    /// Accounts the next span; fails if it runs past the last block.
    fn span(&mut self, len: u64, span: Span) -> Result<(), ()> {
        let end = self.offset + len;
        while self.block < self.sizes.len() {
            match span {
                Span::Header => self.flags.header = true,
                Span::Rejected => self.flags.rejected = true,
                Span::Kept { bin_changed } => self.flags.bin_changed |= bin_changed,
            }
            if end < self.block_end {
                break;
            }
            let crosses = end > self.block_end;
            self.flags.dirty_edge |= crosses;
            self.close_block();
            if !crosses {
                break;
            }
            // The span continues into the next block, so that block's start is dirty.
            self.flags.dirty_edge = true;
        }
        if end > self.block_end {
            return Err(());
        }
        self.offset = end;
        Ok(())
    }

    fn close_block(&mut self) {
        let f = self.flags;
        let reason = [f.header, f.dirty_edge, f.rejected, f.bin_changed]
            .iter()
            .position(|&lost| lost);
        match reason {
            Some(i) => self.lost[i] += 1,
            None => {
                self.eligible += 1;
                self.eligible_bytes += self.sizes[self.block];
            }
        }
        self.block += 1;
        self.block_end += self.sizes.get(self.block).copied().unwrap_or(0);
        self.flags = Flags::default();
    }

    /// True when the spans covered every non-empty block exactly.
    fn complete(&self) -> bool {
        self.block == self.sizes.len() && self.offset == self.block_end
    }
}

#[derive(Default)]
struct Recorder {
    nanos: [u64; 3],
    header_bytes: u64,
    kept_bytes: u64,
    bin_changed: u64,
    copied_bytes: u64,
    eligibility: Eligibility,
    failed: bool,
}

impl Probe for Recorder {
    fn stage<T>(&mut self, stage: Stage, work: impl FnOnce() -> T) -> T {
        let started = Instant::now();
        let result = work();
        self.nanos[stage as usize] += started.elapsed().as_nanos() as u64;
        result
    }

    fn header(&mut self, len: u64) {
        self.header_bytes = len;
        self.failed |= self.eligibility.span(len, Span::Header).is_err();
    }

    fn record(&mut self, len: u64, kept: bool, bin_changed: bool) {
        let span = if kept {
            self.kept_bytes += len;
            self.bin_changed += u64::from(bin_changed);
            Span::Kept { bin_changed }
        } else {
            Span::Rejected
        };
        self.failed |= self.eligibility.span(len, span).is_err();
    }

    fn copied(&mut self, len: u64) {
        self.copied_bytes += len;
    }
}

struct Counted<W> {
    inner: W,
    bytes: Arc<AtomicU64>,
}

impl<W: Write> Write for Counted<W> {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        let n = self.inner.write(data)?;
        self.bytes.fetch_add(n as u64, Ordering::Relaxed);
        Ok(n)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.inner.flush()
    }
}

fn run() -> Option<String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if !(4..=5).contains(&args.len()) {
        return None;
    }
    let query =
        genewire_bam::Query::new(&args[1], args[2].parse().ok()?, args[3].parse().ok()?).ok()?;
    let threads = match args.get(4) {
        Some(value) => NonZero::new(value.parse::<usize>().ok()?)?,
        None => NonZero::<usize>::MIN,
    };
    let sizes = block_sizes(&args[0]).ok()?;
    let input = File::open(&args[0]).ok()?;
    let input_compressed = input.metadata().ok()?.len();
    let bytes = Arc::new(AtomicU64::new(0));
    let output = Counted {
        inner: genewire_bam::stdout_file().ok()?,
        bytes: Arc::clone(&bytes),
    };
    let mut recorder = Recorder {
        eligibility: Eligibility::new(&sizes),
        ..Default::default()
    };
    let started = Instant::now();
    let stats = genewire_bam::filter_probed(
        input,
        output,
        &query,
        threads,
        Framing::PassThrough,
        &mut recorder,
    )
    .ok()?;
    let total = started.elapsed().as_nanos() as u64;
    let e = &recorder.eligibility;
    let copied_matches =
        stats.blocks_copied == e.eligible && recorder.copied_bytes == e.eligible_bytes;
    if recorder.failed || !e.complete() || !copied_matches {
        return None;
    }
    let [read, parse, write] = recorder.nanos;
    Some(format!(
        concat!(
            "{{\"threads\":{},\"total_ns\":{},\"read_ns\":{},\"parse_ns\":{},\"write_ns\":{},",
            "\"input_compressed_bytes\":{},\"input_blocks\":{},\"input_empty_blocks\":{},",
            "\"input_bytes\":{},\"header_bytes\":{},\"records_read\":{},\"records_kept\":{},",
            "\"kept_bytes\":{},\"kept_bin_changed\":{},\"output_bytes\":{},",
            "\"eligible_blocks\":{},\"eligible_bytes\":{},\"lost_to_header\":{},",
            "\"lost_to_edges\":{},\"lost_to_rejection\":{},\"lost_to_bin\":{},",
            "\"copied_blocks\":{},\"copied_bytes\":{}}}"
        ),
        threads,
        total,
        read,
        parse,
        write,
        input_compressed,
        sizes.len(),
        sizes.iter().filter(|&&s| s == 0).count(),
        e.offset,
        recorder.header_bytes,
        stats.records_read,
        stats.records_kept,
        recorder.kept_bytes,
        recorder.bin_changed,
        bytes.load(Ordering::Relaxed),
        e.eligible,
        e.eligible_bytes,
        e.lost[0],
        e.lost[1],
        e.lost[2],
        e.lost[3],
        stats.blocks_copied,
        recorder.copied_bytes,
    ))
}

fn main() -> ExitCode {
    match run() {
        Some(report) => {
            eprintln!("{report}");
            ExitCode::SUCCESS
        }
        None => ExitCode::FAILURE,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const KEPT: Span = Span::Kept { bin_changed: false };
    const BIN: Span = Span::Kept { bin_changed: true };
    const DROP: Span = Span::Rejected;

    /// Feeds a header and record spans; returns [eligible, eligible_bytes,
    /// lost to header, edges, rejection, bin].
    fn classify(sizes: &[u64], header: u64, spans: &[(u64, Span)]) -> [u64; 6] {
        let mut e = Eligibility::new(sizes);
        e.span(header, Span::Header).unwrap();
        for &(len, span) in spans {
            e.span(len, span).unwrap();
        }
        assert!(e.complete());
        let [h, d, r, b] = e.lost;
        [e.eligible, e.eligible_bytes, h, d, r, b]
    }

    #[test]
    fn aligned_fully_kept_blocks_are_eligible() {
        // Header block, two blocks of two records, then an empty EOF block.
        let spans = [(10, KEPT), (10, KEPT), (15, KEPT), (15, KEPT)];
        assert_eq!(classify(&[50, 20, 30, 0], 50, &spans), [2, 50, 1, 0, 0, 0]);
    }

    #[test]
    fn header_block_is_ineligible_even_with_kept_records() {
        let spans = [(10, KEPT), (20, KEPT)];
        assert_eq!(classify(&[60, 20], 50, &spans), [1, 20, 1, 0, 0, 0]);
    }

    #[test]
    fn straddling_record_dirties_both_blocks() {
        // Blocks [50,70), [70,90), [90,110); the second record spans 65..85.
        let spans = [(15, KEPT), (20, KEPT), (5, KEPT), (20, KEPT)];
        assert_eq!(classify(&[50, 20, 20, 20], 50, &spans), [1, 20, 1, 2, 0, 0]);
    }

    #[test]
    fn header_spanning_two_blocks_excludes_both() {
        let spans = [(10, KEPT), (20, KEPT)];
        assert_eq!(classify(&[40, 20, 20], 50, &spans), [1, 20, 2, 0, 0, 0]);
    }

    #[test]
    fn record_spanning_several_blocks_dirties_all_of_them() {
        let spans = [(5, KEPT), (30, KEPT), (5, KEPT)];
        assert_eq!(
            classify(&[50, 10, 10, 10, 10], 50, &spans),
            [0, 0, 1, 4, 0, 0]
        );
    }

    #[test]
    fn partially_accepted_block_is_ineligible() {
        let spans = [(10, KEPT), (10, DROP), (10, KEPT), (10, KEPT)];
        assert_eq!(classify(&[50, 20, 20], 50, &spans), [1, 20, 1, 0, 1, 0]);
    }

    #[test]
    fn bin_change_makes_block_ineligible() {
        let spans = [(10, BIN), (10, KEPT), (10, KEPT), (10, KEPT)];
        assert_eq!(classify(&[50, 20, 20], 50, &spans), [1, 20, 1, 0, 0, 1]);
    }

    #[test]
    fn spans_must_match_the_block_layout() {
        let mut e = Eligibility::new(&[10]);
        assert!(e.span(20, DROP).is_err());
        let mut e = Eligibility::new(&[10, 10]);
        e.span(10, Span::Header).unwrap();
        assert!(!e.complete());
    }
}
