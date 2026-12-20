//! Native BAM mapped-read overlap filter (RFC 0006, RFC 0007).
//!
//! Reads one BGZF BAM stream and writes one BGZF BAM stream containing the
//! header block unchanged and each kept record's bytes, with HTSlib's
//! recomputed `bin`. Input blocks that hold only kept, unchanged records on
//! record boundaries are copied compressed (RFC 0007); everything else is
//! re-encoded. Validation follows HTSlib 1.24 `bam_read1`/`sam_read1` where
//! accepting more input would be unsafe; it is stricter elsewhere. Errors
//! never carry record contents.

use std::collections::VecDeque;
use std::io::{self, Read, Write};
use std::mem;
use std::num::NonZero;
use std::sync::mpsc::{self, Receiver};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};

use noodles_bgzf as bgzf;

/// Largest accepted header block (magic, text and reference list).
pub const MAX_HEADER_BYTES: u64 = 256 * 1024 * 1024;
/// Largest accepted single record (`block_size`).
pub const MAX_RECORD_BYTES: u32 = 256 * 1024 * 1024;
/// Largest accepted worker-thread count.
pub const MAX_THREADS: usize = 8;

const UNMAPPED: u16 = 0x4;
const FIXED_LEN: usize = 32;

/// Largest BGZF block payload (ISIZE).
const MAX_BLOCK_DATA: usize = 1 << 16;
/// Payload per re-encoded block: the noodles-bgzf 0.53 writer's limit, so
/// re-encoded spans are framed exactly as RFC 0006 output was.
const MAX_STAGED: usize = MAX_BLOCK_DATA - 18 - 8 - 15;
/// BGZF frame header length, up to and including `BSIZE`.
const FRAME_HEADER: usize = 18;
/// The BGZF end-of-file marker block.
const BGZF_EOF: [u8; 28] = [
    0x1f, 0x8b, 0x08, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0x06, 0x00, 0x42, 0x43, 0x02, 0x00,
    0x1b, 0x00, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
];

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
    /// Input blocks copied compressed under RFC 0007.
    pub blocks_copied: u64,
}

/// How kept records are framed in the output.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Framing {
    /// RFC 0007, the product setting: copy eligible input blocks compressed.
    PassThrough,
    /// RFC 0006: re-encode every kept byte at level 6 (for comparison).
    Reencode,
}

/// A unit of work inside one filter run, as seen by a [`Probe`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Stage {
    /// Reader calls: input read plus BGZF decompression (header included).
    Read,
    /// Record validation and the overlap predicate.
    Parse,
    /// Writer calls: BGZF compression, block copies and output write (header
    /// and finish included).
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

    /// One input block copied compressed; `len` is its decompressed length.
    fn copied(&mut self, _len: u64) {}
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
/// are admitted, and the BGZF EOF block is written only after the whole input
/// was accepted. On error, partial output must be discarded by the caller.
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
    filter_probed(
        input,
        output,
        query,
        threads,
        Framing::PassThrough,
        &mut NoProbe,
    )
}

/// [`filter`] with a chosen [`Framing`] and a diagnostic [`Probe`]. Decoded
/// output and errors do not depend on either.
pub fn filter_probed<R, W, P>(
    input: R,
    output: W,
    query: &Query,
    threads: NonZero<usize>,
    framing: Framing,
    probe: &mut P,
) -> Result<Stats, FilterError>
where
    R: Read + Send + 'static,
    W: Write + Send + 'static,
    P: Probe,
{
    let threads = threads.get();
    if threads > MAX_THREADS {
        return Err(FilterError::InvalidQuery);
    }
    let pool = || (threads > 1).then(|| Pool::new(threads));
    let blocks = Blocks {
        input,
        pool: pool(),
        ahead: VecDeque::new(),
        depth: threads + 1,
        ended: false,
        current: Block::default(),
        pos: 0,
    };
    let output = Output {
        sink: output,
        staged: Vec::with_capacity(MAX_STAGED),
        pool: pool(),
        pending: VecDeque::new(),
        depth: threads + 1,
    };
    run(blocks, output, query, framing, probe)
}

fn worker_failed<E>(_: E) -> io::Error {
    io::Error::other("worker failed")
}

type Job = Box<dyn FnOnce() + Send>;

/// Fixed worker threads; each job returns its result on its own channel, so
/// callers keep results in submission order.
struct Pool {
    jobs: Option<mpsc::Sender<Job>>,
    workers: Vec<JoinHandle<()>>,
}

impl Pool {
    fn new(threads: usize) -> Self {
        let (jobs, queue) = mpsc::channel::<Job>();
        let queue = Arc::new(Mutex::new(queue));
        let workers = (0..threads)
            .map(|_| {
                let queue = Arc::clone(&queue);
                thread::spawn(move || {
                    loop {
                        let job = match queue.lock() {
                            Ok(queue) => queue.recv(),
                            Err(_) => return,
                        };
                        let Ok(job) = job else { return };
                        // A failed job drops its result sender; the receiver reports it.
                        let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(job));
                    }
                })
            })
            .collect();
        Pool {
            jobs: Some(jobs),
            workers,
        }
    }

    fn submit<T: Send + 'static>(&self, work: impl FnOnce() -> T + Send + 'static) -> Receiver<T> {
        let (done, result) = mpsc::sync_channel(1);
        if let Some(jobs) = &self.jobs {
            let _ = jobs.send(Box::new(move || {
                let _ = done.send(work());
            }));
        }
        result
    }
}

impl Drop for Pool {
    fn drop(&mut self) {
        drop(self.jobs.take());
        for worker in self.workers.drain(..) {
            let _ = worker.join();
        }
    }
}

/// One input BGZF block: its exact compressed frame and its validated data.
#[derive(Default)]
struct Block {
    frame: Vec<u8>,
    data: Vec<u8>,
}

/// Reads one raw BGZF frame into `frame`. Returns `false` at a clean end of
/// stream; a partial frame, including a partial frame header, fails.
fn read_frame<R: Read>(input: &mut R, frame: &mut Vec<u8>) -> io::Result<bool> {
    frame.resize(FRAME_HEADER, 0);
    match read_full(input, frame)? {
        0 => return Ok(false),
        FRAME_HEADER => {}
        _ => return Err(io::ErrorKind::UnexpectedEof.into()),
    }
    let size = usize::from(le_u16(&frame[16..])) + 1;
    if size < FRAME_HEADER + 8 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    frame.resize(size, 0);
    if read_full(input, &mut frame[FRAME_HEADER..])? != size - FRAME_HEADER {
        return Err(io::ErrorKind::UnexpectedEof.into());
    }
    Ok(true)
}

/// Validates one raw frame (from [`read_frame`]) and inflates it into `data`.
///
/// The header must be a BGZF header as noodles-bgzf accepts it (gzip magic,
/// deflate, `FEXTRA`, one `BC` subfield). ISIZE must be at most 64 KiB, the
/// deflate data must produce exactly ISIZE bytes, and CRC32 is computed over
/// exactly those bytes. On failure `data` is empty, so no earlier block's
/// bytes can be observed. Bytes after the final deflate block inside a frame
/// are not detected (libdeflater does not report consumed input); HTSlib
/// tolerates them as well, and the produced data is still fully checked.
fn inflate(frame: &[u8], data: &mut Vec<u8>) -> io::Result<()> {
    data.clear();
    let invalid = || io::Error::from(io::ErrorKind::InvalidData);
    let (body, trailer) = frame
        .get(FRAME_HEADER..)
        .and_then(|rest| rest.split_at_checked(rest.len().checked_sub(8)?))
        .ok_or_else(invalid)?;
    if frame[..4] != [0x1f, 0x8b, 0x08, 0x04] || frame[10..16] != [6, 0, b'B', b'C', 2, 0] {
        return Err(invalid());
    }
    let crc32 = le_u32(trailer);
    let isize = le_u32(&trailer[4..]) as usize;
    if isize > MAX_BLOCK_DATA {
        return Err(invalid());
    }
    data.resize(isize, 0);
    let produced = libdeflater::Decompressor::new().deflate_decompress(body, data);
    if produced != Ok(isize) || libdeflater::crc32(data) != crc32 {
        data.clear();
        return Err(invalid());
    }
    Ok(())
}

/// Compresses at most one block's payload into one BGZF frame (level 6).
fn deflate(data: &[u8]) -> io::Result<Vec<u8>> {
    let mut writer = bgzf::io::Writer::new(Vec::new());
    writer.write_all(data)?;
    writer.flush()?;
    Ok(writer.into_inner())
}

/// Input blocks in order, inflated inline or on a pool with bounded read-ahead.
/// Reading through [`Read`] yields the decompressed stream (used for the header).
struct Blocks<R> {
    input: R,
    pool: Option<Pool>,
    ahead: VecDeque<Receiver<io::Result<Block>>>,
    depth: usize,
    ended: bool,
    current: Block,
    /// Read position in `current.data`.
    pos: usize,
}

impl<R: Read> Blocks<R> {
    /// Makes the next non-empty block current; `false` at end of stream.
    fn advance(&mut self) -> io::Result<bool> {
        self.pos = 0;
        loop {
            let loaded = match &self.pool {
                None => {
                    let loaded = read_frame(&mut self.input, &mut self.current.frame)?;
                    if loaded {
                        inflate(&self.current.frame, &mut self.current.data)?;
                    }
                    loaded
                }
                Some(pool) => {
                    while !self.ended && self.ahead.len() < self.depth {
                        let mut frame = Vec::new();
                        if !read_frame(&mut self.input, &mut frame)? {
                            self.ended = true;
                            break;
                        }
                        self.ahead.push_back(pool.submit(move || {
                            let mut data = Vec::new();
                            inflate(&frame, &mut data).map(|()| Block { frame, data })
                        }));
                    }
                    match self.ahead.pop_front() {
                        Some(result) => {
                            self.current = result.recv().map_err(worker_failed)??;
                            true
                        }
                        None => false,
                    }
                }
            };
            if !loaded {
                self.current.data.clear();
                return Ok(false);
            }
            if !self.current.data.is_empty() {
                return Ok(true);
            }
        }
    }
}

impl<R: Read> Read for Blocks<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() {
            return Ok(0);
        }
        while self.pos == self.current.data.len() {
            if !self.advance()? {
                return Ok(0);
            }
        }
        let len = buf.len().min(self.current.data.len() - self.pos);
        buf[..len].copy_from_slice(&self.current.data[self.pos..self.pos + len]);
        self.pos += len;
        Ok(len)
    }
}

/// Ordered BGZF output. Staged bytes are compressed at level 6, inline or on a
/// pool; copied input frames are written between them unchanged. Nothing is
/// written implicitly, so an abandoned output never gains an EOF block.
struct Output<W> {
    sink: W,
    staged: Vec<u8>,
    pool: Option<Pool>,
    pending: VecDeque<Receiver<io::Result<Vec<u8>>>>,
    depth: usize,
}

impl<W: Write> Output<W> {
    fn write(&mut self, mut data: &[u8]) -> io::Result<()> {
        while !data.is_empty() {
            let len = data.len().min(MAX_STAGED - self.staged.len());
            self.staged.extend_from_slice(&data[..len]);
            data = &data[len..];
            if self.staged.len() == MAX_STAGED {
                self.seal()?;
            }
        }
        Ok(())
    }

    /// Ends the staged span with a complete block.
    fn seal(&mut self) -> io::Result<()> {
        if self.staged.is_empty() {
            return Ok(());
        }
        match &self.pool {
            None => {
                let frame = deflate(&self.staged)?;
                self.staged.clear();
                self.sink.write_all(&frame)
            }
            Some(pool) => {
                let staged = mem::replace(&mut self.staged, Vec::with_capacity(MAX_STAGED));
                let frame = pool.submit(move || deflate(&staged));
                self.queue(frame)
            }
        }
    }

    /// Writes one validated input frame unchanged, after everything staged.
    fn copy(&mut self, frame: &[u8]) -> io::Result<()> {
        self.seal()?;
        if self.pool.is_none() {
            return self.sink.write_all(frame);
        }
        let (done, result) = mpsc::sync_channel(1);
        let _ = done.send(Ok(frame.to_vec()));
        self.queue(result)
    }

    fn queue(&mut self, frame: Receiver<io::Result<Vec<u8>>>) -> io::Result<()> {
        self.pending.push_back(frame);
        while self.pending.len() > self.depth {
            self.write_next()?;
        }
        Ok(())
    }

    fn write_next(&mut self) -> io::Result<()> {
        if let Some(frame) = self.pending.pop_front() {
            self.sink
                .write_all(&frame.recv().map_err(worker_failed)??)?;
        }
        Ok(())
    }

    /// Writes everything left, then the EOF block once.
    fn finish(mut self) -> io::Result<()> {
        self.seal()?;
        while !self.pending.is_empty() {
            self.write_next()?;
        }
        self.sink.write_all(&BGZF_EOF)?;
        self.sink.flush()
    }
}

/// Per-run record state: header facts, the query and counts.
struct Records<'q> {
    selected: Vec<bool>,
    query: &'q Query,
    cigar: Vec<u32>,
    stats: Stats,
}

impl Records<'_> {
    /// Validates one record (length prefix included). Returns its output `bin`
    /// and whether that differs from the input when kept, or `None`.
    fn inspect<P: Probe>(
        &mut self,
        record: &[u8],
        probe: &mut P,
    ) -> Result<Option<(u16, bool)>, FilterError> {
        self.stats.records_read += 1;
        let body = &record[4..];
        let (selected, query, cigar) = (&self.selected, self.query, &mut self.cigar);
        let verdict = probe.stage(Stage::Parse, || {
            inspect(body, selected.len(), selected, query, cigar)
        })?;
        let kept = verdict.map(|bin| (bin, bin != le_u16(&body[10..])));
        probe.record(
            record.len() as u64,
            kept.is_some(),
            kept.is_some_and(|(_, changed)| changed),
        );
        self.stats.records_kept += u64::from(kept.is_some());
        Ok(kept)
    }
}

/// Writes a kept record (length prefix included) with its output `bin`.
fn emit<W: Write>(output: &mut Output<W>, record: &[u8], bin: u16) -> io::Result<()> {
    output.write(&record[..14])?;
    output.write(&bin.to_le_bytes())?;
    output.write(&record[16..])
}

/// Checks a record's length prefix and returns its `block_size`.
fn record_size(prefix: &[u8]) -> Result<usize, FilterError> {
    let block_size = le_u32(prefix);
    if (block_size as usize) < FIXED_LEN {
        return Err(FilterError::Malformed("record too short"));
    }
    if block_size > MAX_RECORD_BYTES {
        return Err(FilterError::Malformed("record too large"));
    }
    Ok(block_size as usize)
}

/// Bytes still missing from a record that crosses block edges.
fn missing(carry: &[u8]) -> Result<usize, FilterError> {
    if carry.len() < 4 {
        return Ok(4 - carry.len());
    }
    Ok(4 + record_size(carry)? - carry.len())
}

fn run<R, W, P>(
    mut blocks: Blocks<R>,
    mut output: Output<W>,
    query: &Query,
    framing: Framing,
    probe: &mut P,
) -> Result<Stats, FilterError>
where
    R: Read,
    W: Write,
    P: Probe,
{
    let (header, selected) =
        probe.stage(Stage::Read, || read_header(&mut blocks, &query.reference))?;
    if !selected.iter().any(|&s| s) {
        return Err(FilterError::UnknownReference);
    }
    probe.stage(Stage::Write, || output.write(&header))?;
    probe.header(header.len() as u64);
    drop(header);

    let mut records = Records {
        selected,
        query,
        cigar: Vec::new(),
        stats: Stats::default(),
    };
    // A record crossing block edges, length prefix included.
    let mut carry = Vec::new();
    // The rest of the header's last block is processed first; it holds header
    // bytes, so it is never copied.
    let mut at = blocks.pos;
    let mut aligned = false;
    loop {
        let block = &blocks.current;
        let data = &block.data[..];
        if !carry.is_empty() {
            loop {
                let need = missing(&carry)?;
                if need == 0 || at == data.len() {
                    break;
                }
                let len = need.min(data.len() - at);
                carry.extend_from_slice(&data[at..at + len]);
                at += len;
            }
            if missing(&carry)? == 0 {
                if let Some((bin, _)) = records.inspect(&carry, probe)? {
                    probe.stage(Stage::Write, || emit(&mut output, &carry, bin))?;
                }
                carry.clear();
            }
        }
        // While `copying`, data[..at] holds only kept records with unchanged bytes.
        let mut copying = aligned && framing == Framing::PassThrough;
        while at < data.len() {
            let rest = &data[at..];
            let size = match rest.get(..4) {
                Some(prefix) => 4 + record_size(prefix)?,
                None => usize::MAX,
            };
            let Some(record) = rest.get(..size) else {
                // The record continues in the next block.
                if copying {
                    probe.stage(Stage::Write, || output.write(&data[..at]))?;
                    copying = false;
                }
                carry.extend_from_slice(rest);
                break;
            };
            let kept = records.inspect(record, probe)?;
            if copying && !matches!(kept, Some((_, false))) {
                probe.stage(Stage::Write, || output.write(&data[..at]))?;
                copying = false;
            }
            if !copying && let Some((bin, _)) = kept {
                probe.stage(Stage::Write, || emit(&mut output, record, bin))?;
            }
            at += size;
        }
        if copying {
            probe.stage(Stage::Write, || output.copy(&block.frame))?;
            probe.copied(data.len() as u64);
            records.stats.blocks_copied += 1;
        }
        if !probe.stage(Stage::Read, || blocks.advance())? {
            break;
        }
        at = 0;
        aligned = carry.is_empty();
    }
    match carry.len() {
        0 => {}
        1..4 => return Err(FilterError::Malformed("partial record length")),
        _ => return Err(FilterError::Malformed("partial record")),
    }
    probe.stage(Stage::Write, || output.finish())?;
    Ok(records.stats)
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
mod pass_through_tests;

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
