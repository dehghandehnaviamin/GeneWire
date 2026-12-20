# M14 native BAM filter component protocol, version 3

Declared on 2026-12-20, before any version 3 trial, for D031 M14 phase B1.
This amends [version 2](bam-native-filter-v2.md), which amends
[version 1](bam-native-filter.md). Both stay unchanged because their retained
evidence is bound to their digests. This version inherits them as declared
with these SHA-256 digests, and the harness refuses to run if either file
differs:

| Document | SHA-256 |
| --- | --- |
| `bam-native-filter.md` (v1) | `a422409fe8b92f618ae0b5710b7386ae0274295b3a321b34a297a9bee2307e30` |
| `bam-native-filter-v2.md` (v2) | `3b31cd9c99b2a387714f253c3a3d442e59e596a398a410f675933720afc27561` |

Everything not named here is inherited: the workload, the five methods and
their command lines, the queries, two warmups and ten measured rounds, the
shuffled method order with seed 20261129, fresh processes, the v2 launcher
accounting and its `/usr/bin/true` RSS floor trials, the v1 truth checks and
the 20% rule. Every trial, floor trial, validation result and diagnostic run is
retained.

## Why version 2 is amended

[RFC 0007](../rfcs/0007-bgzf-block-pass-through.md) changed the native filter.
It now copies eligible input BGZF blocks verbatim instead of re-encoding them,
so the version 2 native cells describe a filter the product no longer runs.
RFC 0007 also changes the output's compressed bytes and size without changing
its decoded content. An [informal run](bam-pass-through-informal.md) on one
machine suggested a large gain. It is not a protocol run, and none of its
numbers enter or are pooled with version 3 cells.

## Changes

1. **Native methods.** `native_1` and `native_4` run the packaged
   `genewire-bam-filter`: the file at `genewire/genewire-bam-filter` in the
   installed package, which the product launches. Its SHA-256 must equal that
   of a `cargo build --release --locked` of `genewire-bam` from the measured
   checkout, passed to the harness as `--native`. A mismatch stops the run
   before any trial. The report records that digest and the source-input
   digests. With four threads, RFC 0007 uses two fixed pools of four workers
   (inflate and compress) and no separate I/O threads. That differs from both
   RFC 0006 and samtools, so the four-thread pair stays approximate.
2. **Output bytes.** Each trial, including warmups and validation, records the
   size in bytes of the compressed BAM it wrote. Each query reports the median
   per method, the paired per-round ratios for the four inherited comparisons
   and whether a method's size was constant across its trials.
3. **Copied-block share.** For each query, after validation and outside every
   timed trial, the harness runs the diagnostic `genewire-bam-stages` from the
   same checkout (`--stages`). It runs once with one thread and once with four,
   directly and not through the launcher. The timed product binary is never
   replaced or instrumented. Each diagnostic run must:
   - exit 0;
   - write stdout byte-identical to the validated `native_1` or `native_4`
     output of that query, which ties its counts to the measured product's
     output;
   - pass its own check that copied blocks equal its independent eligibility
     count.

   The harness reads the number of non-empty and empty BGZF blocks from the
   product's validated output. Each query reports:
   - copied blocks, copied decompressed bytes and the diagnostic's input-block
     and eligibility-loss counts;
   - the **copied-block share**: copied blocks divided by the non-empty blocks
     of the output;
   - the **copied-payload share**: copied decompressed bytes divided by the
     decompressed output length.

   A failed diagnostic stops the run, and the run is reported as failed.
4. **Labels against samtools (C1).** The 20% rule is unchanged. D031 C1 adds
   labels for each native method against the samtools method with the same
   thread count. The labels use the median paired elapsed ratio:
   - at most 0.80 is a component **benefit** label;
   - 1.25 or more is a component **cost** label;
   - between them is parity, and parity is not a benefit.

   The label against `pysam_worker` is unchanged: a benefit needs a median of
   at most 0.80.

## Truth

Truth is the existing semantic contract: decoded records and header, not
compressed bytes. Before timing, every method's output must decode with a
header equal to the source's. Its full-record SAM-text count and digest must
match an independent pysam scan of the source. Each timed trial must exit 0
with an empty stderr. The SHA-256 of its decompressed output must equal its
method's validated digest. Different compressed bytes or sizes across methods,
or against the input, are expected under RFC 0007. They are not truth failures
and are reported as output-size results. The report still states whether the
decompressed outputs are byte-identical across methods.

## Claim informed

This study informs D031 claim **C1 at component level only**. It measures the
child filter on a local file with warm caches. It does not include the client,
transport, staging or Python start-up. End-to-end C1 evidence is the
[candidate efficiency matrix](bam-efficiency-candidate.md). C2, C3 and C4 are
not informed, and C4 needs its own suites. Results are reported per host and
runner, and one runner's cells say nothing about the other's. C1's "either
runner" condition needs both CI runners.

## Regressions and losses

All cells are reported, including losses, for every query, method pair and
metric (elapsed, CPU, peak RSS and output bytes).

- **Invalid run.** Any truth, provenance, launcher or diagnostic failure makes
  the run invalid. It is retained as failed, and none of its cells are
  reported as results.
- **Loss.** A median paired ratio above 1.00 for a native method against a
  comparator, in any metric, is reported as a loss in that metric and query.
  RSS losses are subject to the v2 floor rule. Larger output than samtools or
  `pysam_worker` is expected from copied blocks keeping the source's
  compression. It is reported as an output-size loss, not hidden.
- **C1 component miss.** A cost label (median elapsed at least 1.25 against
  same-thread samtools) in any million-record query is a C1 miss at component
  level on that runner.
- **Regression against RFC 0006.** Version 3 trials are not paired with
  version 2 trials, so the RFC 0006 to RFC 0007 change is described, not
  labeled. If a native method loses the version 2 benefit label against
  `pysam_worker` in any query (median elapsed above 0.80), that is reported
  as a regression. A worse elapsed ratio against samtools than in the
  version 2 evidence on the same host is also a regression. Both are
  descriptive.

## Harness

`tools/check_native_filter.py` runs version 3 only and is the CI default. It
cannot reproduce version 2 at this checkout, because the RFC 0006 filter that
version 2 measured is no longer in the source tree. The version 2 evidence is
bound to the files committed with it, so version 2 is reproduced from that
commit.

## Limits

The version 1 and version 2 limits apply. In addition:

- The fixture's writer (pysam/HTSlib) never splits a record across blocks.
  That is the best case for pass-through, so copied shares on other writers'
  files may be much lower.
- Output size depends on the input writer's compression.
- The diagnostic runs outside timing. Its counts describe the output, not the
  time spent.
- Version 2 and version 3 elapsed figures are not paired with each other.
