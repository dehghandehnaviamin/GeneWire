# RFC 0006: native BAM overlap filter

State: Adopted for D030 M13, 2026-11-29. The prototype and its component study
come before product integration; no product decoder has changed at adoption.

## Problem

The supervised BAM child imports pysam, decodes every record into a Python
object, applies the overlap predicate in Python and re-encodes each kept record.
M11 measured 5.2–5.6 s for a million-record full scan, against 1.775 s for
standalone samtools 1.25 with libdeflate. A fresh immutable job also pays the
Python/pysam import and RSS floor. The decode, filter and encode step is the
largest measured product cost.

## Contract

`genewire-bam` is a Rust library, with a diagnostic `genewire-bam-filter`
executable, that reads one BGZF BAM stream and writes one BGZF BAM stream. It
replaces only the pysam work done inside the existing supervised child. Process
supervision, staging, the output limit, cancellation, no-overwrite publication
and the recovery receipts do not change.

Output equivalence is semantic. The header block bytes and every kept record's
bytes are copied, except for the `bin` field described below. BGZF framing and
compression may differ from HTSlib; truth compares decoded records and headers.

### Admission

- Input must be BGZF-framed. Each block's CRC32 and ISIZE are checked. Plain
  gzip and uncompressed BAM are rejected, which is stricter than HTSlib.
- Magic must be `BAM\1`. `l_text` and `n_ref` must be non-negative. Every
  reference name must be non-empty, NUL-terminated with no interior NUL, and
  its length must be non-negative. Header size is bounded.
- The requested reference must equal at least one reference name. Duplicate
  names select every matching ID, as pysam's name comparison does.

### Record validation (HTSlib 1.24 `bam_read1`/`sam_read1` parity)

- `block_size` must be at least 32, and the full record must be present.
  A partial record at end of stream fails.
- `l_read_name` must be at least 1 and `l_seq` non-negative. The name, CIGAR,
  sequence and quality lengths must fit `block_size`.
- A missing read-name NUL fails. HTSlib repairs it, so this is stricter.
- `refID` and `next_refID` must be in `[-1, n_ref)`.
- CIGAR operation codes above 8 fail. HTSlib treats them as consuming nothing,
  so this is stricter.
- Long-CIGAR (`CG`) records follow HTSlib `bam_tag2cigar`. When `n_cigar > 0`,
  `refID >= 0`, `pos >= 0` and the first operation is a soft clip of length
  `l_seq`, scan the auxiliary data for `CG`. Malformed auxiliary data fails.
  A `B:I`/`B:i` tag with `n_cigar <= count < 2^29` supplies the real CIGAR used
  for every check below. The record bytes are still copied unchanged.
- When the record is mapped and `l_seq > 0`, the query length of the effective
  CIGAR must equal `l_seq`.
- A missing BGZF EOF marker is accepted, as HTSlib accepts it with a warning.
  Transport completeness stays the stream layer's responsibility.

### Predicate (unchanged `MappedReadOverlapBam`)

Keep a record when all of these hold:

- the unmapped flag `0x4` is clear;
- `refID` names the requested reference;
- the effective CIGAR is non-empty;
- `pos < end` and `pos + max(rlen, 1) > start`, where `rlen` counts M, D, N, =
  and X.

This equals pysam's `reference_end`, which is `None` without CIGAR and
otherwise HTSlib `bam_endpos`.

### Output

- Copy the header block bytes unchanged.
- For every kept record with `n_cigar > 0`, write HTSlib's recomputed bin,
  `reg2bin(pos, pos + max(rlen, 1))`, as `bam_read1` does before pysam
  re-encodes the record. Keep the remaining record bytes as they are.
- Use BGZF compression level 6 and append the EOF block.
- Any failure exits with status 1 and writes nothing to stderr. Diagnostics
  never carry record names, sequences or URLs.

### Resources

Worker threads are bounded to 1–8 and default to one. There is no unbounded
buffering: one record of at most `block_size` bytes is held, plus the BGZF
reader and writer buffers per worker.

## Qualification

1. Truth: B01–B16-style full-field/multiplicity/header parity with the pysam
   worker, and the six-thousand-record multiblock replay. Negative controls
   cover mapped-without-CIGAR, zero-span CIGAR, unknown reference, mislabeled
   SAM, invalid reference ID, CIGAR/sequence mismatch, a malformed long-CIGAR
   record, truncation mid-block and a partial record.
2. Component study: the M11 protocol with a fourth method, the native filter,
   at one thread and with matched worker threads against samtools `-@`. Apply
   the 20% paired rule against the pysam worker. Report the ratio to samtools
   with its interval and no benefit label unless the rule passes.
3. Integration: the native filter becomes the product child. It must pass the
   full Python/native suites, the recovery and cancellation harnesses, the
   installed artifacts and Linux/macOS CI. pysam stays a test-only oracle.
