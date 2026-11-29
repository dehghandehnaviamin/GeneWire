# M13 native BAM filter component protocol, version 1

Declared before the first full matrix, 2026-11-29, under
[RFC 0006](../rfcs/0006-native-bam-filter.md). This is a component study of
the supervised decoder's work. It is not an end-to-end product or remote-access
ranking, and it does not qualify product integration.

## Workload

- Source: the original seeded million-record BAM from
  `_competitive_support.fixture`, kept outside the checkout with warm caches.
- Queries on `chrSynthetic`, as in M11: start at 25% of the span and select
  1%, 50% or the remaining 75%; also query the full span.
- Every method reads the source BAM on stdin and writes BGZF BAM on stdout
  to a new file. Default compression is used and no `@PG` line is added.

## Methods

1. `pysam_worker`: the current product child, `python -m genewire._bam_consumer`
   (pysam 0.24.1 / HTSlib 1.24, no libdeflate).
2. `native_1`: `genewire-bam-filter`, release build, one thread.
3. `native_4`: the same binary with four BGZF reader and four writer workers.
4. `samtools_1`: pinned standalone samtools 1.25 / HTSlib 1.25 with libdeflate,
   `view --no-PG -@ 0 -b -F 4 -e 'ncigar > 0 && refid == 0 && pos <= END &&
   endpos > START'`.
5. `samtools_4`: the same with `-@ 4`.

Thread counts differ in structure: noodles uses separate reader and writer
pools, while samtools shares one pool. The matched-thread pair is disclosed
as approximate.

## Truth

Before timing, run one validation trial per method and query. Decode its
output and require the full-record SAM-text count and digest to match an
independent pysam scan of the source, plus an unchanged header. Each measured
trial must then exit 0 with an empty stderr, and the SHA-256 of its
decompressed output must equal that method's validated digest. Report
whether the decompressed outputs are byte-identical across methods.

## Measurement

Use two warmups and ten measured rounds per query. Within each round the
method order is shuffled with seed 20261129. Each trial is a fresh process.
`os.wait4` supplies the child's user+system CPU and maximum RSS; elapsed time
is wall time from spawn to exit. Every trial is retained.

## Effect rule

For each query, compute paired per-round ratios of elapsed time and CPU for
each native method against `pysam_worker` and against the samtools method with
the same thread count. Report the median ratio with its 10th–90th percentile
range. A native benefit label against `pysam_worker` requires a median elapsed
ratio of at most 0.80. Parity with samtools means a median ratio within
0.80–1.20, which is reported descriptively and is not a benefit label. Losses
are reported as losses.

## Limits

This runs on one shared host with warm caches. The pysam and samtools HTSlib
versions differ (1.24 against 1.25), and only samtools has libdeflate. RSS is
the child's peak only; process-tree and Python-parent costs are excluded until
product integration. No remote, WAN or recovery claim follows.
