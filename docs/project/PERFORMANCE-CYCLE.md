# D030 — Competitive performance and presentation cycle, M13–M17

State: approved by the owner on 2026-11-29; supersedes the D029 M13/M14 plan
(RFC 0005 retention first, then an envelope). M11 and the M12 phase-A no-go
remain valid evidence. This plan is not an implementation or performance claim.

## Goals and the honest target

The owner's goals are (1) GeneWire is faster and more efficient than existing
regional-access tools while keeping guarantees they lack, and (2) the project
can be presented to genetics/bioinformatics academic reviewers.

M11 measured where time goes. On the million-record fast fetch cell, frozen 0.2
took 2.638 s against 0.670 s for indexed standalone samtools 1.25. In the full-scan
component study, the pysam paths took 5.2–5.6 s and samtools 1.775 s. A fresh
immutable job takes about 1.4 s, but a decode-free retry takes about 0.1 s. So
decode/filter/encode costs most, then process/import overhead and RSS. Transport
setup costs most only for small TLS ranges.

The target claim is therefore scoped, not "faster in every respect":

- **Local decode:** reach measured parity with standalone samtools, within the
  predeclared 20% band, on the same bytes, threads and output contract. A large
  lead over libdeflate-backed C on identical work is not expected.
- **Remote access:** measurably faster under disclosed latency, loss and
  interruption profiles, where connection reuse, bounded parallel ranges,
  fetch/decode overlap and verified resume avoid work that other tools repeat.
- **Guarantees:** explicit completion, verified recovery and trusted source
  identity stay mandatory. A speed path that weakens them is rejected.

Every benefit label still needs the 20% paired rule with all cells and losses
retained. If a dimension misses, report the result without a benefit label.

## M13 — Native decode parity

Write the [RFC 0006](../rfcs/0006-native-bam-filter.md) contract first.
Then add a Rust `genewire-bam-filter` executable as a drop-in replacement for
the supervised pysam child. Supervision, staging, the output limit and admission
stay the same. It must keep the existing mapped-read overlap predicate,
BAM-only/reference admission and fail-closed malformed-input behavior. It uses
libdeflate-backed BGZF and optional bounded worker threads.

Gate: B01–B16 full-field/multiplicity/header truth plus mapped-without-CIGAR,
zero-span CIGAR, unknown reference, mislabeled SAM, invalid reference ID,
truncation and omission controls. Run a paired component matrix against the
current pysam worker and samtools 1.25 at one thread and at matched threads.
Then integrate it as the product decoder with the existing analysis, recovery,
cancellation and installed-artifact suites, and qualify it in Linux/macOS CI.

## M14 — Remote efficiency envelope

Add a controlled latency/loss/interruption proxy, measured on both observed targets,
with predeclared RTT and loss profiles. Then evaluate these changes, each one
separately and in order:

1. RFC 0004 phase 2: at most one idle HTTP/1.1 connection per cached origin.
   It is evaluated on its own merits, not gated on the rejected phase A.
2. Bounded parallel range or htsget-URL fetch with ordered delivery.
3. Overlapping fetch with native decode.

Compare against frozen 0.2, samtools indexed remote, samtools htsget and the
existing full-copy baseline. Report latency, CPU, RSS, requests and body bytes,
plus interruption-to-completion work. Accept each change only with its own
correctness and failure checks and the 20% rule.

## M15 — Real public data use case

Retrieve regions such as BRCA1/BRCA2 from open-access public alignments
(for example GIAB or 1000 Genomes) at benchmark time. Never commit the data.
Show that downstream variant calls are identical to a full-download baseline,
including after an injected interruption. Record exact source URLs, sizes,
digests and access dates. No clinical interpretation follows.

## M16 — CRAM read support

Real cohort data is mostly CRAM. Specify reference resolution first: a local
FASTA with MD5 checks and optional refget, with no ambient downloads. Then add
CRAM decode under the same truth, failure and measurement gates. Recovery and
source identity contracts must explicitly cover the reference dependency.

## M17 — Presentation and qualified 0.3 release

- Rewrite the README for a five-minute reader: the problem, the measured
  envelope figure, one-command demo, guarantees and honest limits.
- Write a short technical report suitable for arXiv/bioRxiv or JOSS.
- Fold RFC 0005 retention in as a small opt-in feature with correctness gates.
  Its logical-storage reduction is arithmetic and is reported as such, not as a
  measured efficiency finding.
- Ship the RFC 0006 filter as a native executable launched directly by the
  supervisor, as a second qualified artifact in the wheel and sdist. This
  removes the decoder child's Python floor (18.0 MiB and about 33 ms, against
  1.8 MiB and 3 ms native, informal). It is gated by the same exact-bytes
  package checks, and the installed child is measured with the launcher.
- Qualify CPython 3.12–3.14 where they pass, then publish qualified 0.3 bytes.

After M17, replan from observed results.

## D031 amendment — claim targets and M14 execution

State: recorded 2026-12-20 under the owner's D030 delegation and their explicit
instruction to start the speed plan. It refines M14 and moves one M17 item
forward. It is a plan, not an implementation or performance claim.

### Target claims

| Code | Claim | Acceptance |
| --- | --- | --- |
| C1 | Local product decode at least at parity with samtools 1.25 | Same bytes, threads and output contract; no cost label (≥1.25) in any million-record cell on either runner; a benefit label still needs ≤0.8 |
| C2 | Faster remote access | ≤0.8 against samtools indexed remote and samtools htsget under the predeclared [envelope](../benchmarks/bam-envelope.md) RTT/bandwidth profiles; packet loss is not emulated and is stated as such |
| C3 | Less work after interruption | Interruption-to-completion time and bytes ≤0.8 against a baseline that restarts; labeled separately per comparator (full-copy rerun, samtools indexed rerun) |
| C4 | Guarantees retained | Every existing and new suite passes |

Not claimed: general WAN speed, every size, tail latency, or CRAM before M16.

### Fixed guarantees

G1 explicit completion; G2 private staging and atomic no-overwrite links;
G3 verified recovery (digest, `If-Match`, exact Content-Range); G4 trusted
source identity; G5 fail-closed BGZF CRC/ISIZE and malformed-input rejection;
G6 B01–B16 truth plus every RFC 0006 negative control; G7 bounded threads,
buffers, requests and output; G8 diagnostics without record names, sequences
or URLs. A faster path that weakens any of them is rejected.

### Phases

- **A — measurement (M14.0).** A1 the candidate baseline (declared). A2 stage
  counters in the native filter (decompress, parse/filter, compress, write;
  counts and durations only) plus a local profile. A3 a stage trace of one
  product job (import, ticket, connect/TLS, first/last byte, staging, child
  spawn, decode, link). A4 a latency/loss/bandwidth/interruption proxy with
  profiles declared before any run. A5 the M14 measurement protocol, bound by
  SHA-256. Exit: a stage-share table; B and C are reordered from it.
- **B — local path (C1).** B1 RFC 0007 BGZF block pass-through: an input block
  that starts and ends on record boundaries, whose records are all accepted with
  unchanged `bin`, is copied compressed after the writer flushes to a block
  boundary; other spans are re-encoded. The eligible-block share is a reported
  metric. B2 bounded parallel compression of re-encoded spans. B3 direct native
  launch, moved forward from M17, as a second qualified wheel/sdist artifact
  with no Python fallback. B4 allocation/layout work only if A2 shows parse
  cost. B5 optional uncompressed output, compared only with `samtools -u`. B6
  (added after A3) client start-up reduction that changes no behavior.
- **C — transport (C2), in order.** Connection reuse (RFC 0004 phase 2) and TLS
  resumption; bounded parallel ranges (2–4) with ordered delivery; fetch/decode
  overlap with output still staged; request coalescing only if A3 shows request
  cost. Each passes its own interruption, reordering, 200-fallback, validator,
  partial-body, slow-server, cancellation and budget checks.
- **D — recovery (C3).** Inject interruptions at fixed byte fractions and
  measure time and bytes to completion for resume, samtools rerun and full-copy
  rerun; measure the decode-free retry path.
- **E — integration (then M15).** Full product suites and Linux/macOS CI on the
  final candidate, then the M15 public-data equivalence study.

### Decision rules

A change without a 20% benefit is rejected and recorded. A change that breaks a
G item is reverted regardless of speed. A missed claim is reported without a
benefit label. Replan if A2/A3 show the dominant cost outside this list, for
example Python client start-up in 100,000-record cells.
