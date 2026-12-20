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
