//! RFC 0007 checks: block pass-through must not change the decoded output or
//! any failure, on BAMs whose block layout the tests choose.

use std::io::Cursor;

use super::*;

/// An in-memory sink that stays readable after a failed run.
#[derive(Clone, Default)]
struct Sink(Arc<Mutex<Vec<u8>>>);

impl Write for Sink {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().extend_from_slice(data);
        Ok(data.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn run_filter(
    input: &[u8],
    query: &Query,
    threads: usize,
    framing: Framing,
) -> (Result<Stats, FilterError>, Vec<u8>) {
    let sink = Sink::default();
    let result = filter_probed(
        Cursor::new(input.to_vec()),
        sink.clone(),
        query,
        NonZero::new(threads).unwrap(),
        framing,
        &mut NoProbe,
    );
    let output = sink.0.lock().unwrap().clone();
    (result, output)
}

/// Deterministic SplitMix64, so failures are reproducible from the seed.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }

    fn below(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }
}

#[derive(Clone)]
struct Rec {
    ref_id: i32,
    pos: i32,
    flag: u16,
    /// (length, op) pairs.
    cigar: Vec<(u32, u32)>,
    l_seq: usize,
    stale_bin: bool,
}

impl Rec {
    fn mapped(pos: i32, l_seq: usize) -> Rec {
        Rec {
            ref_id: 0,
            pos,
            flag: 0,
            cigar: vec![(l_seq as u32, 0)],
            l_seq,
            stale_bin: false,
        }
    }

    fn rlen(&self) -> i64 {
        self.cigar
            .iter()
            .filter(|(_, op)| matches!(op, 0 | 2 | 3 | 7 | 8))
            .map(|&(len, _)| i64::from(len))
            .sum()
    }

    /// The RFC 0006 predicate, restated for the test model.
    fn kept(&self, reference: i32, start: i64, end: i64) -> bool {
        self.flag & UNMAPPED == 0
            && self.ref_id == reference
            && !self.cigar.is_empty()
            && i64::from(self.pos) < end
            && i64::from(self.pos) + self.rlen().max(1) > start
    }

    fn bin(&self) -> u16 {
        let pos = i64::from(self.pos);
        reg2bin(pos, pos + self.rlen().max(1))
    }

    /// Encodes the record with its length prefix and the given `bin`.
    fn encode(&self, bin: u16) -> Vec<u8> {
        let name = b"r\0";
        let mut body = Vec::new();
        body.extend_from_slice(&self.ref_id.to_le_bytes());
        body.extend_from_slice(&self.pos.to_le_bytes());
        body.push(name.len() as u8);
        body.push(60);
        body.extend_from_slice(&bin.to_le_bytes());
        body.extend_from_slice(&(self.cigar.len() as u16).to_le_bytes());
        body.extend_from_slice(&self.flag.to_le_bytes());
        body.extend_from_slice(&(self.l_seq as i32).to_le_bytes());
        body.extend_from_slice(&(-1i32).to_le_bytes());
        body.extend_from_slice(&(-1i32).to_le_bytes());
        body.extend_from_slice(&0i32.to_le_bytes());
        body.extend_from_slice(name);
        for &(len, op) in &self.cigar {
            body.extend_from_slice(&((len << 4) | op).to_le_bytes());
        }
        body.extend(std::iter::repeat_n(0x12, self.l_seq.div_ceil(2)));
        body.extend(std::iter::repeat_n(30, self.l_seq));
        let mut record = (body.len() as u32).to_le_bytes().to_vec();
        record.extend_from_slice(&body);
        record
    }

    fn input_bytes(&self) -> Vec<u8> {
        let bin = self.bin();
        self.encode(if self.stale_bin { bin ^ 0x0101 } else { bin })
    }
}

fn header(refs: &[&str]) -> Vec<u8> {
    let text = b"@HD\tVN:1.6\n";
    let mut header = b"BAM\x01".to_vec();
    header.extend_from_slice(&(text.len() as i32).to_le_bytes());
    header.extend_from_slice(text);
    header.extend_from_slice(&(refs.len() as i32).to_le_bytes());
    for name in refs {
        header.extend_from_slice(&(name.len() as i32 + 1).to_le_bytes());
        header.extend_from_slice(name.as_bytes());
        header.push(0);
        header.extend_from_slice(&1_000_000i32.to_le_bytes());
    }
    header
}

/// A decompressed BAM stream plus the offset where each record ends.
struct Stream {
    bytes: Vec<u8>,
    header_len: usize,
    ends: Vec<usize>,
}

fn stream(records: &[Rec]) -> Stream {
    let mut bytes = header(&["chr1", "chr2"]);
    let header_len = bytes.len();
    let mut ends = Vec::new();
    for record in records {
        bytes.extend_from_slice(&record.input_bytes());
        ends.push(bytes.len());
    }
    Stream {
        bytes,
        header_len,
        ends,
    }
}

/// Writes `bytes` as one BGZF block per cut (cuts are block end offsets, the
/// last one included), at `level`, then the EOF block when `eof`.
fn bgzf_blocks(bytes: &[u8], cuts: &[usize], level: u8, eof: bool) -> Vec<u8> {
    let mut writer = bgzf::io::writer::Builder::default()
        .set_compression_level(bgzf::io::writer::CompressionLevel::new(level).unwrap())
        .build_from_writer(Vec::new());
    let mut start = 0;
    for &end in cuts {
        assert!(end > start && end - start <= MAX_STAGED);
        writer.write_all(&bytes[start..end]).unwrap();
        writer.flush().unwrap();
        start = end;
    }
    assert_eq!(start, bytes.len());
    let mut out = writer.into_inner();
    if eof {
        out.extend_from_slice(&BGZF_EOF);
    }
    out
}

/// Splits [from, to) into chunks no larger than `MAX_STAGED`.
fn push_cuts(cuts: &mut Vec<usize>, from: usize, to: usize) {
    let mut at = from;
    while to - at > MAX_STAGED {
        at += MAX_STAGED;
        cuts.push(at);
    }
    if to > at {
        cuts.push(to);
    }
}

/// Splits BGZF bytes into frames by `BSIZE`, without the code under test.
fn frames(data: &[u8]) -> Vec<Vec<u8>> {
    let mut all = Vec::new();
    let mut at = 0;
    while at < data.len() {
        let size = usize::from(u16::from_le_bytes([data[at + 16], data[at + 17]])) + 1;
        all.push(data[at..at + size].to_vec());
        at += size;
    }
    all
}

/// Decodes BGZF bytes with an oracle independent of libdeflate, noodles and
/// the code under test: zlib-rs must consume the whole deflate body, produce
/// exactly ISIZE bytes and match the stored CRC32.
fn decompress(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    for frame in frames(data) {
        assert_eq!(frame[..4], [0x1f, 0x8b, 0x08, 0x04]);
        let body = &frame[18..frame.len() - 8];
        let crc32 = le_u32(&frame[frame.len() - 8..]);
        let isize = le_u32(&frame[frame.len() - 4..]) as usize;
        assert!(isize <= MAX_BLOCK_DATA);
        let mut block = vec![0u8; isize + 1];
        let mut inflater = zlib_rs::Inflate::new(false, 15);
        let status = inflater
            .decompress(body, &mut block, zlib_rs::InflateFlush::Finish)
            .unwrap();
        assert_eq!(status, zlib_rs::Status::StreamEnd);
        assert_eq!(inflater.total_in(), body.len() as u64);
        assert_eq!(inflater.total_out(), isize as u64);
        block.truncate(isize);
        assert_eq!(zlib_rs::crc32::crc32(0, &block), crc32);
        out.extend_from_slice(&block);
    }
    out
}

/// A BGZF frame with the given deflate body and trailer fields, unchecked.
fn raw_frame(body: &[u8], crc32: u32, isize: u32) -> Vec<u8> {
    let mut frame = vec![
        0x1f, 0x8b, 0x08, 0x04, 0, 0, 0, 0, 0, 0xff, 6, 0, b'B', b'C', 2, 0,
    ];
    frame.extend_from_slice(&((FRAME_HEADER + body.len() + 8 - 1) as u16).to_le_bytes());
    frame.extend_from_slice(body);
    frame.extend_from_slice(&crc32.to_le_bytes());
    frame.extend_from_slice(&isize.to_le_bytes());
    frame
}

fn raw_deflate(data: &[u8]) -> Vec<u8> {
    let mut compressor = libdeflater::Compressor::new(libdeflater::CompressionLvl::default());
    let mut body = vec![0u8; compressor.deflate_compress_bound(data.len())];
    let len = compressor.deflate_compress(data, &mut body).unwrap();
    body.truncate(len);
    body
}

/// The output ends with the EOF block, and no other block is empty.
fn assert_one_eof(output: &[u8]) {
    let all = frames(output);
    let empty: Vec<usize> = (0..all.len())
        .filter(|&i| le_u32(&all[i][all[i].len() - 4..]) == 0)
        .collect();
    assert_eq!(empty, vec![all.len() - 1]);
    assert_eq!(all.last().unwrap()[..], BGZF_EOF[..]);
}

fn expected(stream: &Stream, records: &[Rec], query: (i32, i64, i64)) -> Vec<u8> {
    let mut out = stream.bytes[..stream.header_len].to_vec();
    for record in records.iter().filter(|r| r.kept(query.0, query.1, query.2)) {
        out.extend_from_slice(&record.encode(record.bin()));
    }
    out
}

/// Runs both framings at 1 and 3 threads and checks every RFC 0007 property
/// that does not depend on the layout. Returns the pass-through stats.
fn check(input: &[u8], stream: &Stream, records: &[Rec], query: (i32, i64, i64)) -> Stats {
    let name = ["chr1", "chr2"][query.0 as usize];
    let q = Query::new(name, query.1 as u32, query.2 as u32).unwrap();
    let want = expected(stream, records, query);
    let (copy_stats, copy_out) = run_filter(input, &q, 1, Framing::PassThrough);
    let (plain_stats, plain_out) = run_filter(input, &q, 1, Framing::Reencode);
    let (copy_stats, plain_stats) = (copy_stats.unwrap(), plain_stats.unwrap());
    assert_eq!(decompress(&copy_out), want);
    assert_eq!(decompress(&plain_out), want);
    assert_one_eof(&copy_out);
    assert_one_eof(&plain_out);
    assert_eq!(
        (copy_stats.records_read, copy_stats.records_kept),
        (plain_stats.records_read, plain_stats.records_kept)
    );
    assert_eq!(plain_stats.blocks_copied, 0);
    // Re-encode-only framing is the noodles-bgzf writer's, i.e. RFC 0006 output.
    let mut writer = bgzf::io::Writer::new(Vec::new());
    writer.write_all(&want).unwrap();
    assert_eq!(plain_out, writer.finish().unwrap());
    // Every copied input frame appears verbatim in the output.
    let output_frames = frames(&copy_out);
    let copied = frames(input)
        .iter()
        .filter(|f| output_frames.contains(f))
        .count();
    assert!(copied as u64 >= copy_stats.blocks_copied);
    // Thread count changes neither the bytes nor the counts.
    for framing in [Framing::PassThrough, Framing::Reencode] {
        let (stats, out) = run_filter(input, &q, 3, framing);
        let reference = match framing {
            Framing::PassThrough => (&copy_stats, &copy_out),
            Framing::Reencode => (&plain_stats, &plain_out),
        };
        assert_eq!((&stats.unwrap(), &out), reference);
    }
    copy_stats
}

/// Ten kept 100-base records per block, each block aligned: the A2 best case.
fn aligned_records(count: usize) -> Vec<Rec> {
    (0..count)
        .map(|i| Rec::mapped(i as i32 * 10, 100))
        .collect()
}

fn aligned_cuts(stream: &Stream, per_block: usize, header_alone: bool) -> Vec<usize> {
    let mut cuts = Vec::new();
    if header_alone {
        cuts.push(stream.header_len);
    }
    cuts.extend(
        stream
            .ends
            .chunks(per_block)
            .map(|chunk| *chunk.last().unwrap()),
    );
    cuts
}

#[test]
fn aligned_fully_kept_blocks_are_copied() {
    let records = aligned_records(40);
    let s = stream(&records);
    let input = bgzf_blocks(&s.bytes, &aligned_cuts(&s, 10, true), 1, true);
    let stats = check(&input, &s, &records, (0, 0, 1_000_000));
    assert_eq!(stats.blocks_copied, 4);
    assert_eq!(stats.records_kept, 40);
}

#[test]
fn header_sharing_a_block_with_records_is_not_copied() {
    let records = aligned_records(40);
    let s = stream(&records);
    // Block 0 holds the header and the first ten records.
    let input = bgzf_blocks(&s.bytes, &aligned_cuts(&s, 10, false), 6, true);
    assert_eq!(
        check(&input, &s, &records, (0, 0, 1_000_000)).blocks_copied,
        3
    );
}

#[test]
fn straddling_records_dirty_both_blocks() {
    let records = aligned_records(40);
    let s = stream(&records);
    let mut cuts = aligned_cuts(&s, 10, true);
    // Move the end of block 2 (records 10..20) into record 20.
    cuts[2] += 7;
    let input = bgzf_blocks(&s.bytes, &cuts, 1, true);
    assert_eq!(
        check(&input, &s, &records, (0, 0, 1_000_000)).blocks_copied,
        2
    );
    // A cut inside a length prefix behaves the same.
    let mut cuts = aligned_cuts(&s, 10, true);
    cuts[2] += 2;
    let input = bgzf_blocks(&s.bytes, &cuts, 1, true);
    assert_eq!(
        check(&input, &s, &records, (0, 0, 1_000_000)).blocks_copied,
        2
    );
}

#[test]
fn stale_bin_and_rejected_records_prevent_copying() {
    let mut records = aligned_records(40);
    records[13].stale_bin = true;
    records[25].flag = UNMAPPED;
    let s = stream(&records);
    let input = bgzf_blocks(&s.bytes, &aligned_cuts(&s, 10, true), 1, true);
    let stats = check(&input, &s, &records, (0, 0, 1_000_000));
    assert_eq!((stats.blocks_copied, stats.records_kept), (2, 39));
    // The query edge (record 20 ends at 300) and record 25 make block 3
    // partially accepted; only block 4 copies.
    let stats = check(&input, &s, &records, (0, 300, 1_000_000));
    assert_eq!((stats.blocks_copied, stats.records_kept), (1, 18));
}

#[test]
fn multi_block_records_are_reencoded() {
    let mut records = aligned_records(30);
    records[15] = Rec::mapped(150, 100_000);
    let s = stream(&records);
    let mut cuts = vec![s.header_len];
    let mut start = s.header_len;
    for chunk in s.ends.chunks(10) {
        let end = *chunk.last().unwrap();
        push_cuts(&mut cuts, start, end);
        start = end;
    }
    let input = bgzf_blocks(&s.bytes, &cuts, 1, true);
    assert!(frames(&input).len() > 6);
    // The blocks of records 10..20 hold the large record; blocks 0..10 and 20..30 copy.
    assert_eq!(
        check(&input, &s, &records, (0, 0, 1_000_000)).blocks_copied,
        2
    );
}

#[test]
fn empty_result_and_empty_blocks_and_missing_eof() {
    let records = aligned_records(20);
    let s = stream(&records);
    let cuts = aligned_cuts(&s, 10, true);
    let mut input = bgzf_blocks(&s.bytes[..cuts[1]], &cuts[..2], 1, false);
    // An empty block in mid-stream is skipped, never copied.
    input.extend_from_slice(&BGZF_EOF);
    input.extend_from_slice(&bgzf_blocks(
        &s.bytes[cuts[1]..],
        &[cuts[2] - cuts[1]],
        1,
        false,
    ));
    let stats = check(&input, &s, &records, (0, 0, 1_000_000));
    assert_eq!(stats.blocks_copied, 2);
    let stats = check(&input, &s, &records, (1, 0, 1_000_000));
    assert_eq!((stats.blocks_copied, stats.records_kept), (0, 0));
}

/// Random record mixes, block layouts and compression levels.
#[test]
fn randomized_pass_through_matches_reencoding() {
    let mut rng = Rng(20261220);
    let mut copied = 0;
    let mut uncopied_blocks = 0;
    for _ in 0..60 {
        let count = 1 + rng.below(300);
        // Share of records drawn from the full mix; the rest are clean kept
        // candidates, so aligned blocks can copy.
        let noise = [0, 2, 10, 50, 100][rng.below(5)];
        let mut pos = 0i32;
        let records: Vec<Rec> = (0..count)
            .map(|_| {
                pos += rng.below(40) as i32;
                if rng.below(100) >= noise {
                    let mut record = Rec::mapped(pos, 20 + rng.below(200));
                    record.flag = [0, 16, 256][rng.below(3)];
                    return record;
                }
                let l_seq = match rng.below(50) {
                    0 => 20_000 + rng.below(90_000),
                    1 => 0,
                    _ => 20 + rng.below(200),
                };
                let q = l_seq as u32;
                let cigar = match (rng.below(6), q) {
                    (0, _) => vec![],
                    (_, 0) => vec![(5, 0)],
                    (1, q) if q > 4 => vec![(2, 4), (q - 2, 0)],
                    (2, q) if q > 4 => vec![(q / 2, 0), (30, 2), (q - q / 2, 0)],
                    (3, q) if q > 4 => vec![(q / 2, 0), (500, 3), (q - q / 2, 0)],
                    (4, q) if q > 4 => vec![(q / 2, 0), (2, 1), (q - q / 2 - 2, 7)],
                    (_, q) => vec![(q, 0)],
                };
                Rec {
                    ref_id: [-1, 0, 0, 0, 1][rng.below(5)],
                    pos,
                    flag: [0, 0, 0, 16, 256, UNMAPPED][rng.below(6)],
                    cigar,
                    l_seq,
                    stale_bin: rng.below(25) == 0,
                }
            })
            .map(|mut r| {
                if r.ref_id < 0 {
                    r.flag |= UNMAPPED;
                }
                r
            })
            .collect();
        let s = stream(&records);
        // Mostly aligned blocks of a few records, with some random cuts.
        let mut boundaries: Vec<usize> = s.ends.clone();
        if rng.below(2) == 0 {
            boundaries.insert(0, s.header_len);
        }
        let mut cuts = Vec::new();
        let mut start = 0;
        let mut index = 0;
        while index < boundaries.len() {
            index = (index + 1 + rng.below(12)).min(boundaries.len());
            let mut end = boundaries[index - 1];
            if rng.below(6) == 0 && index < boundaries.len() {
                end += 1 + rng.below(boundaries[index] - end);
            }
            if end > start {
                push_cuts(&mut cuts, start, end);
                start = end;
            }
        }
        push_cuts(&mut cuts, start, s.bytes.len());
        let level = [1, 6, 9, 12][rng.below(4)];
        let input = bgzf_blocks(&s.bytes, &cuts, level, rng.below(5) != 0);
        let begin = rng.below(pos as usize + 1) as i64;
        let query = match rng.below(4) {
            0 => (1, 0, i64::from(pos) + 1000),
            1 => (0, 0, i64::from(pos) + 1000),
            _ => (0, begin, begin + 1 + rng.below(pos as usize + 200) as i64),
        };
        let stats = check(&input, &s, &records, query);
        copied += stats.blocks_copied;
        uncopied_blocks += cuts.len() as u64 - stats.blocks_copied;
    }
    // The generator exercises both paths.
    assert!(
        copied > 50 && uncopied_blocks > 50,
        "{copied} {uncopied_blocks}"
    );
}

/// The RFC 0006 negative controls, applied to inputs whose earlier blocks
/// would be copied. Every run fails at every thread count and framing, and
/// no output ends with an EOF block.
#[test]
fn failures_after_copied_blocks_stay_failures() {
    let records = aligned_records(60);
    let s = stream(&records);
    let cuts = aligned_cuts(&s, 10, true);
    let good = bgzf_blocks(&s.bytes, &cuts, 1, true);
    let all = frames(&good);
    let body_end = good.len() - BGZF_EOF.len();
    let last = body_end - all[all.len() - 2].len();

    let mut bad_crc = good.clone();
    bad_crc[body_end - 8] ^= 1;
    let mut bad_isize = good.clone();
    bad_isize[body_end - 4] ^= 1;
    let mut partial_header = good.clone();
    partial_header.extend_from_slice(&BGZF_EOF[..10]);
    let mut bad_reference = s.bytes.clone();
    let late = s.ends[55];
    bad_reference[late + 4..late + 8].copy_from_slice(&9i32.to_le_bytes());
    let mut short_record = s.bytes.clone();
    short_record[late..late + 4].copy_from_slice(&20u32.to_le_bytes());
    let partial_record = bgzf_blocks(
        &s.bytes[..s.bytes.len() - 5],
        &[&cuts[..cuts.len() - 1], &[s.bytes.len() - 5]].concat(),
        1,
        true,
    );
    let mut bad_bsize = good.clone();
    bad_bsize[last + 16..last + 18].copy_from_slice(&10u16.to_le_bytes());
    let mut bad_magic = good.clone();
    bad_magic[last + 1] ^= 1;
    let cases: Vec<(&str, Vec<u8>, &str, bool)> = vec![
        (
            "truncated-mid-block",
            good[..good.len() - 40].to_vec(),
            "chr1",
            true,
        ),
        ("partial-frame-header", partial_header, "chr1", true),
        ("bad-crc", bad_crc, "chr1", true),
        ("bad-isize", bad_isize, "chr1", true),
        ("bad-block-size", bad_bsize, "chr1", true),
        ("bad-gzip-magic", bad_magic, "chr1", true),
        ("partial-record", partial_record, "chr1", true),
        (
            "reference-id-out-of-range",
            bgzf_blocks(&bad_reference, &cuts, 1, true),
            "chr1",
            true,
        ),
        (
            "record-too-short",
            bgzf_blocks(&short_record, &cuts, 1, true),
            "chr1",
            true,
        ),
        ("unknown-reference", good.clone(), "chr9", false),
        (
            "mislabeled-sam",
            b"@HD\tVN:1.6\n@SQ\tSN:chr1\tLN:9\n".to_vec(),
            "chr1",
            false,
        ),
        ("uncompressed-bam", s.bytes.clone(), "chr1", false),
        ("empty-input", Vec::new(), "chr1", false),
    ];
    let query = |name| Query::new(name, 0, 1_000_000).unwrap();
    for (name, input, reference, admitted) in cases {
        for threads in [1, 3] {
            for framing in [Framing::PassThrough, Framing::Reencode] {
                let (result, output) = run_filter(&input, &query(reference), threads, framing);
                assert!(result.is_err(), "{name} {threads} {framing:?}");
                assert!(!output.ends_with(&BGZF_EOF), "{name}");
                if !admitted {
                    assert!(output.is_empty(), "{name}");
                }
            }
        }
        // With one thread, copied blocks written before a late failure are
        // visible here; the supervisor discards them with the rest.
        if name == "bad-crc" {
            let (_, output) = run_filter(&input, &query(reference), 1, Framing::PassThrough);
            assert!(output.windows(all[1].len()).any(|w| w == all[1]));
        }
    }
}

/// An input whose header block and ten-record block are valid and copyable,
/// followed by `tail` frames and the EOF block. Also returns that block's
/// payload and one more record of the same size.
fn after_copyable_block(tail: &[Vec<u8>]) -> (Vec<u8>, Vec<u8>, Vec<u8>) {
    let records = aligned_records(10);
    let s = stream(&records);
    let block = s.bytes[s.header_len..].to_vec();
    let mut input = bgzf_blocks(&s.bytes, &[s.header_len, s.bytes.len()], 1, false);
    for frame in tail {
        input.extend_from_slice(frame);
    }
    input.extend_from_slice(&BGZF_EOF);
    let one = Rec::mapped(100, 100).input_bytes();
    (input, block, one)
}

/// RFC 0007 review regression: ISIZE must equal the real inflated length.
/// Each case fails at 1 and 3 threads in both framings, and leaves no EOF.
#[test]
fn isize_must_equal_the_inflated_length() {
    let (_, a, b) = after_copyable_block(&[]);
    assert_eq!(a.len(), 10 * b.len());
    let body = raw_deflate(&b);
    // The review's proof of concept: a short block whose ISIZE and CRC cover
    // the previous block's leftover bytes, which used to publish nine copies.
    let stale = [&b[..], &a[b.len()..]].concat();
    let stale_frame = raw_frame(&body, libdeflater::crc32(&stale), a.len() as u32);
    // A short block whose ISIZE and CRC cover zero padding.
    let padded = [&b[..], &[0u8; 40][..]].concat();
    let zero_frame = raw_frame(&body, libdeflater::crc32(&padded), padded.len() as u32);
    // The review's truncated frame: the deflate data lacks the block's last 40
    // bytes, while ISIZE and CRC describe the full length with zero padding.
    // The zeros fall in the last record's qualities, so the records still
    // validate and the old code copied this frame verbatim.
    let short = &a[..a.len() - 40];
    let zero_tail = [short, &[0u8; 40][..]].concat();
    let truncated_frame = raw_frame(
        &raw_deflate(short),
        libdeflater::crc32(&zero_tail),
        a.len() as u32,
    );
    let cases = [
        ("stale-previous-block", stale_frame),
        ("zero-padding", zero_frame),
        ("truncated-deflate", truncated_frame),
        (
            "isize-over-64k",
            raw_frame(&body, libdeflater::crc32(&b), 65537),
        ),
        (
            "isize-larger",
            raw_frame(&body, libdeflater::crc32(&b), b.len() as u32 + 1),
        ),
        (
            "isize-smaller",
            raw_frame(
                &body,
                libdeflater::crc32(&b[..b.len() - 1]),
                b.len() as u32 - 1,
            ),
        ),
    ];
    let query = Query::new("chr1", 0, 1_000_000).unwrap();
    for (name, frame) in cases {
        let (input, _, _) = after_copyable_block(std::slice::from_ref(&frame));
        for threads in [1, 3] {
            for framing in [Framing::PassThrough, Framing::Reencode] {
                let (result, output) = run_filter(&input, &query, threads, framing);
                assert!(result.is_err(), "{name} {threads} {framing:?}");
                assert!(!output.ends_with(&BGZF_EOF), "{name}");
            }
        }
        // A failed inflate leaves no earlier block's bytes observable.
        let mut data = a.clone();
        assert!(inflate(&frame, &mut data).is_err(), "{name}");
        assert!(data.is_empty(), "{name}");
    }
    // The same frame with an honest trailer is accepted.
    let honest = raw_frame(&body, libdeflater::crc32(&b), b.len() as u32);
    let (input, _, _) = after_copyable_block(&[honest]);
    let (result, output) = run_filter(&input, &query, 1, Framing::PassThrough);
    assert_eq!(result.unwrap().records_kept, 11);
    assert_one_eof(&output);
}
