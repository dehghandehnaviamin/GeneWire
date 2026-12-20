# RFC 0007: BGZF block pass-through for the native BAM filter

State: Implemented locally for D031 M14 phase B1, 2026-12-20, in
`crates/genewire-bam`; proposed the same day before implementation. It amends
one output rule of [RFC 0006](0006-native-bam-filter.md). Since M14 B3 the
`genewire-bam-filter` product child runs it with one thread. No performance
claim is made here. An [informal before/after run](../benchmarks/bam-pass-through-informal.md)
is recorded; the formal gate is the later predeclared component study.

## Problem

The [A2 stage accounting](../benchmarks/bam-filter-stages.md) is an informal
diagnostic run on one machine. It found that, with one thread, output BGZF
compression is 63–76% of the native filter's time for the `half`, `remaining`
and `full` queries of the seeded million-record fixture. Record parsing and the
predicate cost about 2%. On the same fixture, 97.6–100% of kept bytes are in
input blocks that meet all of these conditions:

- they start and end on record boundaries;
- they contain only accepted records;
- they need no `bin` rewrite.

The filter inflates such a block, validates it, and then deflates the same
bytes again at level 6.

## Contract

The filter copies the exact compressed bytes of an eligible input block into
the output, instead of re-encoding its records. Everything else in RFC 0006
stays the same: admission, record validation, the `MappedReadOverlapBam`
predicate, the recomputed `bin`, failure behavior, thread bounds and the
semantic truth contract.

### Eligibility

An input block is copied verbatim only when all of these hold:

1. Its BGZF frame passed the same checks as every other block. The header is
   checked by noodles-bgzf 0.53 (gzip magic, deflate, `FEXTRA`, a single
   `BC` subfield with `XLEN` 6). Its CRC32 and ISIZE match its inflated data.
2. Its decompressed data is non-empty. Empty blocks, including any EOF
   marker in the input, are never copied.
3. It contains no header bytes. The block holding the end of the BAM header
   is never copied, even when records follow the header in that block.
4. It starts on a record boundary: no record continues into it from an
   earlier block.
5. It ends on a record boundary: no record continues from it into a later
   block.
6. Every record in it passes RFC 0006 validation and is accepted by the
   unchanged predicate.
7. For every record in it, the RFC 0006 output `bin` equals the input `bin`.

A block that fails any condition is processed as before. Each kept record is
written, with its RFC 0006 `bin`, into the re-encoded stream. In a block that
fails only because of a later record, the records before that point are
unchanged input bytes, so they are written into the re-encoded stream as they
are.

The decision for a block is made only after the whole block was validated and
every record in it was inspected. A record that spans blocks is assembled in
the existing bounded record buffer. It makes each block it touches
ineligible.

### Output framing

- The header block bytes are written into the re-encoded stream, as before.
- Re-encoded spans use libdeflate through noodles-bgzf at the default level 6.
  Each block holds up to 65,495 payload bytes, as the noodles-bgzf 0.53 writer
  does. With `Framing::Reencode`, a comparison mode that the product does not
  use, the output is byte-identical to the RFC 0006 implementation.
- Before a copied block is written, the writer ends the pending re-encoded span
  with a complete block. A copied block therefore never shares a block with
  re-encoded bytes, and the output order equals the input order.
- A copied block keeps the source writer's compression and its gzip header
  fields (`MTIME`, `XFL`, `OS`).
- The filter appends the BGZF EOF block exactly once, after all other blocks,
  only when the whole input was accepted. It never writes an empty block
  anywhere else.

### Amendment to RFC 0006

RFC 0006's output rule "Use BGZF compression level 6 and append the EOF block"
is replaced by: re-encoded spans use BGZF compression level 6. Blocks copied
under RFC 0007 keep the source's compression. The EOF block is appended once.

### Threads

With one thread (the product setting), frames are read, inflated, filtered,
compressed and written on the calling thread. With 2–8 threads, the filter
uses two fixed pools of that many workers: one inflates input blocks and one
compresses re-encoded spans. Frame I/O, record validation and the order of
output stay on the calling thread. RFC 0006 used the noodles-bgzf
multithreaded reader and writer, each with that many workers and one I/O
thread. The new design keeps the same worker budget and does not add the
two I/O threads. Copied blocks and compressed spans enter one ordered output
queue, so thread count does not change the output bytes.

### Resources

- One thread: one input frame (at most 64 KiB) and its inflated data (at most
  64 KiB), one staged span (at most 65,495 bytes), and its compressed form.
  These replace the noodles-bgzf reader and writer buffers, so pass-through
  adds no per-block buffer. A record that crosses a block edge is held in the
  record buffer, which RFC 0006 already bounds by `MAX_RECORD_BYTES`.
- 2–8 threads: at most `threads + 1` input blocks in flight (frame and
  inflated data) and at most `threads + 1` output blocks in flight (staged
  spans being compressed, or copies of input frames). That is at most 9 of
  each, about 64 KiB per buffer. The previous noodles-bgzf multithreaded
  reader and writer held queues of a similar size.

### Failure behavior (G5, G8)

Any detected failure still exits with status 1 and writes nothing to stderr
(a panic exits non-zero under the binary's silent panic hook, which also
covers the worker pools). This includes framing, CRC/ISIZE, header, record, predicate input or I/O
failures. The filter never writes the EOF block after a failure. Before a
failure, stdout may already hold the header, re-encoded blocks and copied
blocks, as it could hold re-encoded blocks before. The supervisor
(`genewire.analysis`) treats any non-zero exit as `ConsumerFailed`. It never
links its private staging file to the destination and removes it. A Python
test injects a CRC failure after copied blocks and checks that nothing is
published.

One framing check is stricter than before. RFC 0006 read frames through
noodles-bgzf, which treats fewer than 18 trailing bytes as a clean end of
stream. RFC 0007 reads frames itself and rejects a partial frame header. Only
an end of input at a frame boundary is a clean end. A missing EOF marker stays
accepted.

## Consequences

- **Semantics unchanged.** The decompressed header and record stream are
  identical to RFC 0006 output for every input and query. That is the
  existing semantic truth contract: B01–B16 parity and pysam/HTSlib-decoded
  comparison.
- **Compressed bytes differ.** Output bytes differ from RFC 0006 output
  whenever at least one block is copied. Anything that compared compressed
  digests across implementations must compare decompressed payloads, as the
  component study already does.
- **Output may be larger.** On the A2 fixture, pysam-written input blocks are
  about 10% larger than level-6 re-encoding (`full`: 39,217,215 input bytes
  against 35,627,636 output bytes). Copied output inherits the source's
  ratio; it can also be smaller when the source used a stronger level.
- **Input-writer dependence.** The benefit depends on the input writer. HTSlib
  and pysam start a new block rather than split a record, which is the best
  case. Writers that split records across blocks make edge blocks
  ineligible. A writer that splits every record gets no pass-through and the
  RFC 0006 cost.
- **Small outputs.** The `one-percent` query stays bound by inflating the whole
  input. G5 needs every block's CRC and every record's validation, so
  pass-through cannot remove that work.

## Qualification

1. Rust tests. Pass-through and re-encode-only runs must produce identical
   decoded streams and identical failure results. This is checked on fixed
   cases and on randomized BAMs written by a test BGZF writer. The test writer
   puts the header in a block with records and splits records across blocks,
   including records spanning several blocks. It also writes stale `bin`
   values, partially accepted blocks, empty mid-stream blocks, empty results
   and a missing EOF marker, and it varies the compression level. The tests
   also check the following:
   - the EOF block appears exactly once and last;
   - the copied-block counts on fixed layouts;
   - byte-identical output across thread counts;
   - re-encode-only framing equals the noodles-bgzf writer's framing;
   - the RFC 0006 negative controls (truncation mid-block, partial record,
     bad CRC, bad ISIZE, a partial frame header, invalid records after copied
     blocks).
2. Python tests through the product extension. Crafted BAMs with straddling
   records, a header sharing a block with records, and stale `bin` values must
   match the pysam oracle. Output must be readable by pysam with one EOF
   block. A late CRC failure must not publish anything.
3. The `genewire-bam-stages` diagnostic reports copied blocks and bytes. It
   fails if they differ from its independent eligibility count.
4. An informal before/after run, labeled as such. The formal gate is the
   predeclared component study under the D031 20% rule. Until it passes,
   RFC 0007 carries no benefit label.

## Open decisions for the coordinator

- Whether the output-size cost (about +10% against level 6 on pysam input) is
  acceptable for the product. The alternative is a policy that re-encodes
  when copied blocks would be much larger.
- Whether the formal study should report output size and the copied-block
  share as metrics next to time, CPU and RSS.
- Whether B2 (bounded parallel compression of re-encoded spans) is
  still worthwhile, given the remaining re-encoded share.
