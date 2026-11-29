# M11 six-client efficiency protocol

State: predeclared before the full matrix, 2026-11-29. Preliminary one-cell smoke
runs verify the harness and are not qualifying performance evidence. D029's
[cycle contract](../project/EFFICIENCY-CYCLE.md) precedes optimization work.

## Frozen reference and workloads

Use exact 0.2.0a1 artifacts from source 14971e8 / CI 46207567423, with their
original package report and hash-locked analysis dependency. The measurement
source, artifact qualification source and standalone reference build are separate
identities. This study characterizes the frozen baseline before M12/M13; it does
not qualify new product code or silently relabel prior reports.

Retain the existing four real paths: GeneWire fetch, pysam/HTSlib htsget, remote
indexed pysam/HTSlib, and full-copy then filter. Add actual standalone samtools
indexed HTTP and htsget paths, built from the pinned official 1.25 source archive
with HTSlib 1.25, HTTP and libdeflate enabled. Record exact binary, source,
compiler/build flags and dependency versions; build outside the checkout.
No Python wrapper/import is charged to standalone samtools.

| Dimension | Fixed method |
| --- | --- |
| Source | Original seeded 100,000- and 1,000,000-record synthetic BAM/BAI; identical to the initial four-client fixtures |
| Query | Start at 25% of the source coordinate span; select 1% for 100,000 and 50% for 1,000,000, with exact overlap truth |
| Server | Pinned real htsget-rs 2a91e661e6a287e3adf30e65c26a8f47697f3548 through the existing metered gateway |
| Profiles | fast: no intentional delay; paced: 25 ms application delay/request and 16 MiB/s per data response; this is not a measured WAN or global bandwidth cap |
| Trials | Two warmup and ten measured rounds per cell, six fresh-process clients in randomized order; seed 20261129 |
| Counts | Four cells × twelve rounds × six paths = 288 observations, including 240 measured and 48 disclosed warmups |
| Common output | Default BAM compression, one decoder thread, exact header/full-record count/digest truth; standalone uses --no-PG and no extra compression threads |

Each trial has a fresh private cwd/index cache; operating-system filesystem
caches are warm. Standalone writes a new private staging file; after successful
exit the common orchestrator performs atomic no-overwrite link/unlink within
elapsed timing. Orchestrator CPU/RSS is excluded, as is the shared server/gateway.
This is a fetch comparison, not equivalent hash/fsync/recovery qualification.

## Accounting and failure policy

Measure complete elapsed time, child-specific wait4 CPU, sampled simultaneous
client-tree RSS, kernel-reported child max RSS, temporary logical named bytes,
unique file payload, requests and gateway response-body bytes. Sample every
2 ms. Elapsed time is polling-quantized and sampling can miss short peaks.

Kernel max RSS is a high-water process statistic, not the sum of simultaneously
resident parent/decoder processes. Report it separately. The maximum of that
statistic and the sampled tree sum is only an observed lower bound for tree
peak. Linux KiB/Darwin byte normalization is guarded by an actual child that
allocates and touches 32 MiB; process exit status and reaping are also checked.
Do not call either statistic exact total-tree RSS or physical memory allocation.

Unique payload deduplicates device/inode and still uses file length, not disk
blocks or physical I/O. Report logical named bytes separately. Source fixtures
live outside the client cwd. Header and decoded-record truth run outside the
timed interval. Missing measurements remain null, never zero; no relative ratio
is formed from unavailable or zero-denominator observations. A zero exit with
invalid BAM remains a failed observation. Retain every failure and all cells.

The existing two warmup/ten-round descriptive rule remains: a benefit label
requires a paired median ratio at most 0.8 and descriptive bootstrap interval
excluding equality; a cost label requires at least 1.25 and the interval excluding
equality. Bootstrap uses 2,000 resamples with inherited seed 20261128. This is
not population significance, a tail-latency claim or universal superiority.
Do not pool separate hosts/runners as interchangeable replications.

## Scope and sources

No real cohorts, cold caches, general WAN, extra formats, first-record latency,
clinical completeness or durable-recovery speed ranking. M11 still needs
component/cache/retry accounting before selecting M12/M13 changes. An advantage
over full-copy alone is not a general advantage over strong indexed tools.

Primary references: [samtools 1.25 release](https://github.com/samtools/samtools/releases/tag/1.25),
[samtools view](https://www.htslib.org/doc/samtools-view.html),
[Python wait4](https://docs.python.org/3.14/library/os.html#os.wait4),
[Linux resource accounting](https://man7.org/linux/man-pages/man2/getrusage.2.html),
and the [initial comparison method and limits](bam-alpha.md).
