# M14 A2: native BAM filter stage accounting

**Informal local diagnostic.** This is not a protocol cell, a predeclared
study or a claim. It was run once on one machine with a temporary harness that
is not in the repository. Its purpose is D031 phase A2: show where the
[RFC 0006](../rfcs/0006-native-bam-filter.md) filter spends time, and how much
of its output a future BGZF block pass-through (B1, RFC 0007, not yet written)
could copy without recompression. No pass-through exists.

## Instrument

`genewire_bam::filter_probed` takes a `Probe`. The product's `filter` passes
`NoProbe`, whose methods do nothing, so the product path is unchanged. Output,
errors, exit status, empty stderr and resource bounds stay the same. The probe
sees stage work, lengths and keep/`bin` verdicts only, never record contents.

`genewire-bam-stages PATH REFERENCE START END [THREADS]` is a diagnostic-only
binary in the `genewire-bam` crate. The wheel does not ship it; maturin builds
only `genewire-python`. It first reads the BGZF block headers and ISIZE fields
of PATH without inflating them. Then it runs the same filter on PATH with a
recording probe, writes the filtered BAM to stdout and prints one JSON object
of numbers to stderr.

### Stage attribution

Each stage is the summed `Instant` time around these calls:

- **Read:** reader calls. This covers BGZF frame read, CRC/ISIZE check and
  libdeflate inflation when a block runs out, the copy into the record buffer,
  and the 90-byte header read and parse.
- **Parse:** `inspect` only. This covers record validation, CIGAR and `CG`
  handling, the overlap predicate and `reg2bin`.
- **Write:** writer calls. This covers the copy into the BGZF block buffer,
  libdeflate level-6 compression when a block fills, CRC, the frame write
  system call, and `finish` (last block, EOF block, flush).
- **Other:** total minus the three stages. This covers loop control, probe
  bookkeeping and timer overhead.

With one thread, inflation and deflation happen inside these calls, so the
split is direct. With four threads, Read and Write measure only time on the
main thread inside reader/writer calls. That includes waiting on and handing
work to the workers. Worker CPU is not attributed, so four-thread shares are
weak evidence.

The probe adds overhead: two or three timed spans per record. The in-process
probed total exceeded the unprobed product's whole-process wall time by about
7% (full, one thread) to 30% (one-percent, one thread), and by up to 74%
(one-percent, four threads). Shares for small outputs are therefore distorted
toward Other. The macOS `sample` profile below has no probe and corroborates
the one-thread split.

### Pass-through eligibility

An input block with a non-zero ISIZE is **eligible** when all of these hold:

- the header is not in it;
- no record straddles either of its edges;
- every record in it is kept;
- no kept record's `bin` changes under the RFC 0006 recomputation.

Ineligible blocks are counted by their first failing reason in that order. The
eligible kept-byte share is the decompressed size of eligible blocks divided by
the decompressed size of all kept records, length prefixes included. Unit tests
in the binary cover a straddling record, a record spanning several blocks, a
partially accepted block, a `bin` change, a header block, a header spanning two
blocks and a span/layout mismatch.

## Run

- **Machine:** Apple M1, 8 CPUs, 8 GiB; macOS 27.2.1; rustc 1.93.0, release
  profile; noodles-bgzf 0.53.0 with libdeflate 1.26.1. 2026-12-20.
- **Input:** the seeded million-record synthetic BAM from
  `tools/_competitive_support.py` `fixture`, written by pysam 0.24.1. It is
  39,217,215 bytes, SHA-256 `46c285191437cafcdfa741f14bde5f24116c5fe752616e18091fe5d60261a518`.
  It has 3,176 BGZF blocks: a 90-byte header block, 3,174 record blocks and
  one EOF block. Decompressed, it is 206,888,980 bytes.
- **Queries:** `one-percent`, `half`, `remaining` and `full` on `chrSynthetic`,
  as defined in `tools/check_native_filter.py`.
- **Procedure:** warm page cache, output to a file in a temporary directory.
  Before timing, for every query and thread count, the compressed outputs of
  the pre-change filter binary, the refactored product binary and the stages
  binary were byte-identical by SHA-256. Each method then ran in one warm-up
  and seven measured rounds, with order shuffled per round (seed 20261220).
  Every product run exited 0 with empty stderr. Values are medians of the
  seven rounds.

## Stage shares

Seconds are medians. Other is the median of per-run residuals, so a row need
not sum exactly. "Product wall" is the unprobed product binary's
whole-process wall time from the same rounds, process spawn included.

| Query | Threads | Total s | Read s | Parse s | Write s | Other s | Read / Parse / Write / Other % | Product wall s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| one-percent | 1 | 0.263 | 0.183 | 0.021 | 0.009 | 0.051 | 69.4 / 7.8 / 3.6 / 19.3 | 0.202 |
| half | 1 | 0.736 | 0.186 | 0.021 | 0.464 | 0.064 | 25.3 / 2.8 / 63.0 / 8.7 | 0.660 |
| remaining | 1 | 0.961 | 0.184 | 0.021 | 0.686 | 0.070 | 19.2 / 2.2 / 71.4 / 7.3 | 0.878 |
| full | 1 | 1.189 | 0.186 | 0.021 | 0.905 | 0.076 | 15.6 / 1.8 / 76.2 / 6.4 | 1.106 |
| one-percent | 4 | 0.119 | 0.041 | 0.022 | 0.002 | 0.054 | 34.7 / 18.4 / 1.9 / 45.1 | 0.068 |
| half | 4 | 0.240 | 0.047 | 0.023 | 0.101 | 0.070 | 19.7 / 9.7 / 41.9 / 29.0 | 0.211 |
| remaining | 4 | 0.348 | 0.056 | 0.028 | 0.183 | 0.085 | 16.2 / 8.1 / 52.7 / 24.4 | 0.310 |
| full | 4 | 0.415 | 0.055 | 0.028 | 0.243 | 0.090 | 13.3 / 6.6 / 58.6 / 21.8 | 0.411 |

The one-thread Read time is nearly constant (0.183–0.186 s) because every
query inflates the whole input. One `remaining`, four-thread round took
0.963 s against a 0.299 s minimum. It is retained in the median.

## Counts and eligibility

All queries read 1,000,000 records. No kept record's `bin` changed. No record
straddled a block edge. pysam's HTSlib writer starts a new block rather than
split a record, so this fixture is a best case for straddling. Files from other
writers were not measured. The 3,175 non-empty blocks are the denominator.

| Query | Records kept | Kept bytes | Output bytes | Eligible blocks | Eligible kept-byte share | Lost: header / edge / rejection / bin |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| one-percent | 10,009 | 2,071,863 | 357,236 | 31 (0.98%) | 97.56% | 1 / 0 / 3,143 / 0 |
| half | 500,009 | 103,501,863 | 17,815,571 | 1,586 (49.95%) | 99.92% | 1 / 0 / 1,588 / 0 |
| remaining | 750,009 | 155,251,863 | 26,721,930 | 2,381 (74.99%) | 99.97% | 1 / 0 / 793 / 0 |
| full | 1,000,000 | 206,888,890 | 35,627,636 | 3,174 (99.97%) | 100.00% | 1 / 0 / 0 / 0 |

Counts were identical in every round and at both thread counts. "Lost:
rejection" counts blocks with at least one excluded record. In these
contiguous queries, all but one or two of them hold no kept record.

## Profile

macOS `sample` sampled one unprobed `full`, one-thread product run every 1 ms:
593 main-thread samples. It recorded each function's top-of-stack and
inclusive counts.

| Work | Samples | Share |
| --- | ---: | ---: |
| `noodles_bgzf::deflate::encode` (libdeflate compression, compressor setup, CRC) | 421 | 71% |
| BGZF frame write (header, CRC, `write` system call) | 53 | 9% |
| Reader calls | 107 | 18% |
| …of which block parse and libdeflate inflation | 98 | 17% |
| `inspect` | 5 | 1% |

A minor observation: noodles-bgzf builds a new libdeflate compressor for each
block (3 samples, under 1%).

## Observations, including negative ones

- One-thread time is dominated by output compression whenever the output is
  large: 63–76% of the probed total for `half` to `full`, and 71% of profile
  samples for `full`. Record parsing and the predicate cost about 2%, so
  allocation or layout work (D031 B4) has little to gain here.
- For `one-percent`, compression is under 4%. Inflating the whole input is the
  floor at 0.18 s with one thread. Pass-through cannot reduce it, because CRC
  and record validation (G5) need the decompressed bytes.
- Eligibility is very high whenever records are kept: 97.6–100% of kept bytes
  sit in eligible blocks. The loss comes only from the one or two blocks at
  each query edge and the header block.
- Pass-through has a size cost. The filter's level-6 output is smaller than
  the pysam-written input: 35,627,636 against 39,217,215 bytes for `full`. A
  pass-through `full` output would carry the input's compressed blocks, about
  10% more bytes. RFC 0006's "compression level 6" output rule would need an
  amendment.
- With four threads, compression already runs on workers. Write is 42–59% of
  main-thread time, but this includes waiting, and the probe's overhead is
  large. Wall-time gains from pass-through would be smaller than with one
  thread; worker CPU would fall.
- Refactor check: a separate paired run of 2 warm-ups and 15 measured rounds
  compared the pre-change product binary with the refactored one. Median
  wall-time ratios (refactored / pre-change) were 1.011 (`half`, 1 thread),
  1.008 (`full`, 1), 0.983 (`half`, 4) and 0.987 (`full`, 4). Every
  10th–90th percentile range included 1. This run is informal and not a
  claim, and it shows no measurable change.

## Implication for B1 (arithmetic, not a measurement)

If eligible blocks were copied compressed, the removable work is at most the
compression part of Write for eligible bytes. For `full` with one thread, that
is about 71% of profile samples, which would leave roughly 0.3–0.4 s of the
1.1 s. For `half`, roughly half of the 0.66 s would remain. `one-percent` would
not change. These are upper bounds that ignore pass-through's own costs:
flushing to a block boundary, copying the raw block, and the less regular
output framing. B1's actual effect needs its own correctness gates and a
predeclared paired measurement under the 20% rule.
