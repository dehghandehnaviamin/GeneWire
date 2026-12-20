//! Native BAM mapped-read overlap filter (RFC 0006).
//!
//! Reads one BGZF BAM stream and writes one BGZF BAM stream containing the
//! header block unchanged and each kept record's bytes, with HTSlib's
//! recomputed `bin`. Validation follows HTSlib 1.24 `bam_read1`/`sam_read1`
//! where accepting more input would be unsafe; it is stricter elsewhere.
//! Errors never carry record contents.

use std::io::{self, BufRead, Read, Write};
use std::num::NonZero;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use noodles_bgzf as bgzf;

/// Largest accepted header block (magic, text and reference list).
pub const MAX_HEADER_BYTES: u64 = 256 * 1024 * 1024;
/// Largest accepted single record (`block_size`).
pub const MAX_RECORD_BYTES: u32 = 256 * 1024 * 1024;
/// Largest accepted worker-thread count.
pub const MAX_THREADS: usize = 8;

const UNMAPPED: u16 = 0x4;
const FIXED_LEN: usize = 32;

/// Why a stream was rejected. Variants carry no input data.
#[derive(Debug)]
pub enum FilterError {
    /// Reading, decompressing or writing failed (includes BGZF framing/CRC).
    Io(io::ErrorKind),
    /// The BAM header or a record violates the accepted structure.
    Malformed(&'static str),
    /// The requested reference name is absent from the header.
    UnknownReference,
    /// Query arguments are outside the supported range.
    InvalidQuery,
}

impl From<io::Error> for FilterError {
    fn from(error: io::Error) -> Self {
        FilterError::Io(error.kind())
    }
}

impl std::fmt::Display for FilterError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            FilterError::Io(kind) => write!(f, "io: {kind:?}"),
            FilterError::Malformed(what) => write!(f, "malformed: {what}"),
            FilterError::UnknownReference => f.write_str("unknown reference"),
            FilterError::InvalidQuery => f.write_str("invalid query"),
        }
    }
}

impl std::error::Error for FilterError {}

/// Unbuffered handle on this process's stdin (avoids `Stdin`'s small buffer).
pub fn stdin_file() -> io::Result<std::fs::File> {
    use std::os::fd::AsFd;
    Ok(std::fs::File::from(
        io::stdin().as_fd().try_clone_to_owned()?,
    ))
}

/// Unbuffered handle on this process's stdout (avoids `Stdout`'s line buffering).
pub fn stdout_file() -> io::Result<std::fs::File> {
    use std::os::fd::AsFd;
    Ok(std::fs::File::from(
        io::stdout().as_fd().try_clone_to_owned()?,
    ))
}

/// Counts for one completed filter run.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Stats {
    pub records_read: u64,
    pub records_kept: u64,
}

/// A unit of work inside one filter run, as seen by a [`Probe`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Stage {
    /// Reader calls: input read plus BGZF decompression (header included).
    Read,
    /// Record validation and the overlap predicate.
    Parse,
    /// Writer calls: BGZF compression plus output write (header and finish included).
    Write,
}

/// Observes a filter run without changing its output. It receives only stage
/// work, lengths and verdicts, never record contents. Diagnostic use only.
pub trait Probe {
    /// Runs one stage's work and returns its result unchanged.
    fn stage<T>(&mut self, _stage: Stage, work: impl FnOnce() -> T) -> T {
        work()
    }

    /// The admitted header block's decompressed length.
    fn header(&mut self, _len: u64) {}

    /// One record's decompressed length, including its 4-byte length prefix,
    /// whether it was kept and whether its written `bin` differs from the input.
    fn record(&mut self, _len: u64, _kept: bool, _bin_changed: bool) {}
}

/// The product's probe: observes nothing.
pub struct NoProbe;

impl Probe for NoProbe {}

/// A zero-based half-open interval on one named reference.
#[derive(Debug, Clone)]
pub struct Query {
    reference: Vec<u8>,
    start: i64,
    end: i64,
}

impl Query {
    /// Mirrors the product's `filter_bam` admission.
    pub fn new(reference: &str, start: u32, end: u32) -> Result<Self, FilterError> {
        if reference.is_empty()
            || reference == "*"
            || reference.len() > 4096
            || reference.chars().any(|c| (c as u32) < 32)
            || start >= end
        {
            return Err(FilterError::InvalidQuery);
        }
        Ok(Query {
            reference: reference.as_bytes().to_vec(),
            start: i64::from(start),
            end: i64::from(end),
        })
    }
}

/// Filter `input` to `output`. `threads` bounds BGZF worker threads (1 = none).
///
/// Nothing is written to `output` before the header and requested reference
/// are admitted. On error, partial output must be discarded by the caller.
pub fn filter<R, W>(
    input: R,
    output: W,
    query: &Query,
    threads: NonZero<usize>,
) -> Result<Stats, FilterError>
where
    R: Read + Send + 'static,
    W: Write + Send + 'static,
{
    filter_probed(input, output, query, threads, &mut NoProbe)
}

/// [`filter`] with a diagnostic [`Probe`]; output and errors are identical.
pub fn filter_probed<R, W, P>(
    input: R,
    output: W,
    query: &Query,
    threads: NonZero<usize>,
    probe: &mut P,
) -> Result<Stats, FilterError>
where
    R: Read + Send + 'static,
    W: Write + Send + 'static,
    P: Probe,
{
    if threads.get() > MAX_THREADS {
        return Err(FilterError::InvalidQuery);
    }
    let open = Arc::new(AtomicBool::new(true));
    let gated = Gate {
        inner: output,
        open: Arc::clone(&open),
    };
    if threads.get() == 1 {
        let reader = bgzf::io::Reader::new(input);
        run(
            reader,
            move || Output::Single(bgzf::io::Writer::new(gated)),
            query,
            open,
            probe,
        )
    } else {
        let reader = bgzf::io::MultithreadedReader::with_worker_count(threads, input);
        run(
            io::BufReader::new(reader),
            move || {
                Output::Multi(bgzf::io::MultithreadedWriter::with_worker_count(
                    threads, gated,
                ))
            },
            query,
            open,
            probe,
        )
    }
}

/// Refuses writes once closed, so a BGZF writer finishing on drop after a
/// failure cannot append an EOF block that makes partial output look complete.
struct Gate<W> {
    inner: W,
    open: Arc<AtomicBool>,
}

impl<W: Write> Write for Gate<W> {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        if !self.open.load(Ordering::Acquire) {
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        self.inner.write(data)
    }

    fn flush(&mut self) -> io::Result<()> {
        if !self.open.load(Ordering::Acquire) {
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        self.inner.flush()
    }
}

/// Closes the gate on every exit path except a completed finish.
struct CloseOnDrop {
    open: Arc<AtomicBool>,
    armed: bool,
}

impl Drop for CloseOnDrop {
    fn drop(&mut self) {
        if self.armed {
            self.open.store(false, Ordering::Release);
        }
    }
}

enum Output<W: Write + Send + 'static> {
    Single(bgzf::io::Writer<W>),
    Multi(bgzf::io::MultithreadedWriter<W>),
}

impl<W: Write + Send + 'static> Output<W> {
    fn write_all(&mut self, data: &[u8]) -> io::Result<()> {
        match self {
            Output::Single(w) => w.write_all(data),
            Output::Multi(w) => w.write_all(data),
        }
    }

    fn finish(self) -> io::Result<()> {
        match self {
            Output::Single(w) => w.finish().and_then(|mut inner| inner.flush()),
            Output::Multi(w) => w.finish().and_then(|mut inner| inner.flush()),
        }
    }
}

fn run<R, W, F, P>(
    mut reader: R,
    make_output: F,
    query: &Query,
    open: Arc<AtomicBool>,
    probe: &mut P,
) -> Result<Stats, FilterError>
where
    R: BufRead,
    W: Write + Send + 'static,
    F: FnOnce() -> Output<W>,
    P: Probe,
{
    let (header, selected) =
        probe.stage(Stage::Read, || read_header(&mut reader, &query.reference))?;
    if !selected.iter().any(|&s| s) {
        return Err(FilterError::UnknownReference);
    }
    let n_ref = selected.len();
    // Declared before the guard so the guard drops first and closes the gate.
    let mut output = make_output();
    let mut guard = CloseOnDrop { open, armed: true };
    probe.stage(Stage::Write, || output.write_all(&header))?;
    probe.header(header.len() as u64);
    drop(header);

    let mut stats = Stats::default();
    let mut record = Vec::new();
    let mut size = [0u8; 4];
    let mut cigar = Vec::new();
    while probe.stage(Stage::Read, || {
        read_record(&mut reader, &mut size, &mut record)
    })? {
        stats.records_read += 1;
        let len = 4 + record.len() as u64;
        let verdict = probe.stage(Stage::Parse, || {
            inspect(&record, n_ref, &selected, query, &mut cigar)
        })?;
        if let Some(bin) = verdict {
            probe.record(len, true, bin != le_u16(&record[10..]));
            record[10..12].copy_from_slice(&bin.to_le_bytes());
            probe.stage(Stage::Write, || {
                output.write_all(&size)?;
                output.write_all(&record)
            })?;
            stats.records_kept += 1;
        } else {
            probe.record(len, false, false);
        }
    }
    probe.stage(Stage::Write, || output.finish())?;
    guard.armed = false;
    Ok(stats)
}

/// Reads the next record's length prefix into `size` and its body into
/// `record`. Returns `false` at a clean end of stream.
fn read_record<R: Read>(
    reader: &mut R,
    size: &mut [u8; 4],
    record: &mut Vec<u8>,
) -> Result<bool, FilterError> {
    match read_full(reader, size)? {
        0 => return Ok(false),
        4 => {}
        _ => return Err(FilterError::Malformed("partial record length")),
    }
    let block_size = u32::from_le_bytes(*size);
    if (block_size as usize) < FIXED_LEN {
        return Err(FilterError::Malformed("record too short"));
    }
    if block_size > MAX_RECORD_BYTES {
        return Err(FilterError::Malformed("record too large"));
    }
    record.clear();
    // Grow with arriving data rather than trusting block_size up front.
    let got = reader.take(u64::from(block_size)).read_to_end(record)?;
    if got != block_size as usize {
        return Err(FilterError::Malformed("partial record"));
    }
    Ok(true)
}

fn read_full<R: Read>(reader: &mut R, buf: &mut [u8]) -> io::Result<usize> {
    let mut filled = 0;
    while filled < buf.len() {
        match reader.read(&mut buf[filled..]) {
            Ok(0) => break,
            Ok(n) => filled += n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
    Ok(filled)
}

fn take_exact<R: Read>(
    reader: &mut R,
    header: &mut Vec<u8>,
    n: u64,
    what: &'static str,
) -> Result<(), FilterError> {
    if header.len() as u64 + n > MAX_HEADER_BYTES {
        return Err(FilterError::Malformed("header too large"));
    }
    let start = header.len();
    let got = reader.take(n).read_to_end(header)?;
    if got as u64 != n {
        header.truncate(start);
        return Err(FilterError::Malformed(what));
    }
    Ok(())
}

fn le_i32(bytes: &[u8]) -> i32 {
    i32::from_le_bytes(bytes[..4].try_into().unwrap())
}

fn le_u32(bytes: &[u8]) -> u32 {
    u32::from_le_bytes(bytes[..4].try_into().unwrap())
}

fn le_u16(bytes: &[u8]) -> u16 {
    u16::from_le_bytes(bytes[..2].try_into().unwrap())
}

/// Returns the raw header block and, per reference ID, whether it is selected.
fn read_header<R: Read>(
    reader: &mut R,
    reference: &[u8],
) -> Result<(Vec<u8>, Vec<bool>), FilterError> {
    let mut header = Vec::new();
    take_exact(reader, &mut header, 8, "truncated header")?;
    if &header[..4] != b"BAM\x01" {
        return Err(FilterError::Malformed("not BAM"));
    }
    let l_text = le_i32(&header[4..]);
    if l_text < 0 {
        return Err(FilterError::Malformed("negative header text length"));
    }
    take_exact(reader, &mut header, l_text as u64, "truncated header text")?;
    take_exact(reader, &mut header, 4, "truncated reference count")?;
    let n_ref = le_i32(&header[header.len() - 4..]);
    if n_ref < 0 {
        return Err(FilterError::Malformed("negative reference count"));
    }
    let mut selected = Vec::new();
    for _ in 0..n_ref {
        take_exact(reader, &mut header, 4, "truncated reference")?;
        let l_name = le_i32(&header[header.len() - 4..]);
        if l_name < 1 {
            return Err(FilterError::Malformed("empty reference name"));
        }
        let at = header.len();
        take_exact(
            reader,
            &mut header,
            l_name as u64,
            "truncated reference name",
        )?;
        let name = &header[at..];
        let (last, body) = name.split_last().unwrap();
        if *last != 0 || body.is_empty() || body.contains(&0) {
            return Err(FilterError::Malformed("invalid reference name"));
        }
        selected.push(body == reference);
        take_exact(reader, &mut header, 4, "truncated reference length")?;
        if le_i32(&header[header.len() - 4..]) < 0 {
            return Err(FilterError::Malformed("negative reference length"));
        }
    }
    Ok((header, selected))
}

/// Validates one record (without its length prefix). Returns the bin to
/// write when the record is kept, or `None` when it is excluded.
fn inspect(
    record: &[u8],
    n_ref: usize,
    selected: &[bool],
    query: &Query,
    cigar: &mut Vec<u32>,
) -> Result<Option<u16>, FilterError> {
    let ref_id = le_i32(&record[0..]);
    let pos = le_i32(&record[4..]);
    let l_read_name = record[8] as usize;
    let bin = le_u16(&record[10..]);
    let n_cigar = le_u16(&record[12..]) as usize;
    let flag = le_u16(&record[14..]);
    let l_seq = le_i32(&record[16..]);
    let next_ref_id = le_i32(&record[20..]);

    if l_read_name < 1 || l_seq < 0 {
        return Err(FilterError::Malformed("invalid record lengths"));
    }
    let l_seq = l_seq as u64;
    let variable = (n_cigar as u64) * 4 + l_read_name as u64 + l_seq.div_ceil(2) + l_seq;
    if FIXED_LEN as u64 + variable > record.len() as u64 {
        return Err(FilterError::Malformed("record fields exceed length"));
    }
    if record[FIXED_LEN + l_read_name - 1] != 0 {
        return Err(FilterError::Malformed("unterminated read name"));
    }
    let n = n_ref as i64;
    if !(-1..n).contains(&i64::from(ref_id)) || !(-1..n).contains(&i64::from(next_ref_id)) {
        return Err(FilterError::Malformed("reference ID out of range"));
    }

    let cigar_at = FIXED_LEN + l_read_name;
    cigar.clear();
    cigar.extend(
        record[cigar_at..cigar_at + n_cigar * 4]
            .chunks_exact(4)
            .map(le_u32),
    );
    let aux_at = cigar_at + n_cigar * 4 + l_seq.div_ceil(2) as usize + l_seq as usize;

    // HTSlib bam_tag2cigar: a soft-clip-of-l_seq first op triggers a CG scan.
    if n_cigar > 0
        && ref_id >= 0
        && pos >= 0
        && cigar[0] & 0xf == 4
        && u64::from(cigar[0] >> 4) == l_seq
        && let Some(real) = find_long_cigar(&record[aux_at..], n_cigar)?
    {
        cigar.clear();
        cigar.extend(real.chunks_exact(4).map(le_u32));
    }

    let mut rlen: i64 = 0;
    let mut qlen: u64 = 0;
    for &op in cigar.iter() {
        let len = u64::from(op >> 4);
        match op & 0xf {
            0 | 7 | 8 => {
                rlen += len as i64;
                qlen += len;
            }
            1 | 4 => qlen += len,
            2 | 3 => rlen += len as i64,
            5 | 6 => {}
            _ => return Err(FilterError::Malformed("unknown CIGAR operation")),
        }
    }
    let unmapped = flag & UNMAPPED != 0;
    if !cigar.is_empty() && l_seq > 0 && !unmapped && qlen != l_seq {
        return Err(FilterError::Malformed("CIGAR and sequence lengths differ"));
    }

    let keep = !unmapped
        && ref_id >= 0
        && selected[ref_id as usize]
        && !cigar.is_empty()
        && i64::from(pos) < query.end
        && i64::from(pos) + rlen.max(1) > query.start;
    if !keep {
        return Ok(None);
    }
    // bam_read1 recomputes bin only when n_cigar > 0; pysam re-encodes it.
    let bin = if n_cigar > 0 {
        reg2bin(i64::from(pos), i64::from(pos) + rlen.max(1))
    } else {
        bin
    };
    Ok(Some(bin))
}

/// HTSlib `hts_reg2bin(beg, end, 14, 5)`, truncated to the 16-bit field.
fn reg2bin(beg: i64, end: i64) -> u16 {
    let end = end - 1;
    let mut shift = 14;
    let mut t: i64 = ((1 << 15) - 1) / 7;
    let mut level = 5;
    while level > 0 {
        if beg >> shift == end >> shift {
            return (t + (beg >> shift)) as u16;
        }
        level -= 1;
        shift += 3;
        t -= 1 << (3 * level);
    }
    0
}

/// Finds a usable `CG:B:I`/`CG:B:i` array. Malformed auxiliary data fails, as
/// `bam_aux_get` failing makes `bam_read1` fail.
fn find_long_cigar(aux: &[u8], n_cigar: usize) -> Result<Option<&[u8]>, FilterError> {
    let bad = FilterError::Malformed("invalid auxiliary data");
    let mut at = 0;
    while at < aux.len() {
        if aux.len() - at < 3 {
            return Err(bad);
        }
        let tag = &aux[at..at + 2];
        let kind = aux[at + 2];
        at += 3;
        let value_at = at;
        let size = match kind {
            b'A' | b'c' | b'C' => 1,
            b's' | b'S' => 2,
            b'i' | b'I' | b'f' => 4,
            b'd' => 8,
            b'Z' | b'H' => match aux[at..].iter().position(|&b| b == 0) {
                Some(n) => n + 1,
                None => return Err(bad),
            },
            b'B' => {
                if aux.len() - at < 5 {
                    return Err(bad);
                }
                let width = match aux[at] {
                    b'c' | b'C' => 1,
                    b's' | b'S' => 2,
                    b'i' | b'I' | b'f' => 4,
                    _ => return Err(bad),
                };
                5 + width * le_u32(&aux[at + 1..]) as usize
            }
            _ => return Err(bad),
        };
        if aux.len() - at < size {
            return Err(bad);
        }
        at += size;
        if tag == b"CG" {
            if kind != b'B' || !matches!(aux[value_at], b'I' | b'i') {
                return Ok(None);
            }
            let count = le_u32(&aux[value_at + 1..]) as usize;
            if count < n_cigar || count >= 1 << 29 {
                return Ok(None);
            }
            return Ok(Some(&aux[value_at + 5..value_at + 5 + count * 4]));
        }
    }
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reg2bin_matches_htslib_values() {
        assert_eq!(reg2bin(0, 1), 4681);
        assert_eq!(reg2bin(-1, 0), 4680);
        assert_eq!(reg2bin(16383, 16385), 585);
        assert_eq!(reg2bin(0, 1 << 29), 0);
    }

    #[test]
    fn query_admission_matches_product() {
        assert!(Query::new("chr1", 0, 1).is_ok());
        for (name, start, end) in [("", 0, 1), ("*", 0, 1), ("chr\t1", 0, 1), ("chr1", 5, 5)] {
            assert!(matches!(
                Query::new(name, start, end),
                Err(FilterError::InvalidQuery)
            ));
        }
    }
}
