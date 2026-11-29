# M11 local BAM component and lifecycle protocol, version 1

Declared before the complete component study, 2026-11-29. This diagnoses the
losses in the [six-client study](bam-efficiency-results.md); it does not qualify
an optimization or establish an equivalent durable-recovery competitor.

## Decode/filter/write component

Use the original seeded million-record BAM from `_competitive_support.fixture`,
with warm local filesystem caches, outside checkout. Query chrSynthetic starting
at 25% of its span, selecting 1%, 50%, and the remaining 75%; additionally query
the full span. A complete matrix uses two warmups and ten measured repetitions
per method/query, shuffled in paired rounds with seed 20261129. Retain every
observation and exact source/protocol, artifact, dependency and binary hashes.

Compare fresh processes doing a full sequential scan, one compression thread,
default BAM compression and no PG header addition:

1. The current BAM worker's Python predicate and Python output loop.
2. A diagnostic pysam samtools dispatch doing selection and writing in C.
3. Pinned standalone samtools 1.25 / HTSlib 1.25, libdeflate and HTTP enabled.

The C expression must include `ncigar > 0`, mapped status, numeric reference,
and exact half-open overlap conversion. Validate BAM-only input and reference
before dispatch. Check original B01–B12 full fields, multiplicity and header,
a mapped-without-CIGAR negative control, unknown reference and mislabeled SAM
before admitting observations. Whole-process elapsed/child CPU/sampled tree RSS
include startup, imports and output close. Python-side import and combined
scan/filter/write timings are separately reported when observable; standalone
internal phases remain unavailable. Do not infer isolated filter/compression
CPU by subtracting unlike implementations. Full-field/header truth is outside
timing. Atomic no-overwrite publication uses the same common orchestrator.

The diagnostic dispatch captures stderr internally; this is an unresolved
resource boundary for production. A positive component result would require a
separate ownership/resource/failure contract and qualification before adoption.
Keep all negative results. Apply the existing 20% paired descriptive effect rule
only to disclosed component measurements, never to end-to-end product claims.

## Immutable lifecycle accounting

Separately use the fixed qualified 0.2 artifact and original seeded BAM with
64 KiB and 4 MiB manifest chunks. A controlled loopback range server counts
requests, accepted TCP connections and response-body bytes. Explicitly force
connection close for this baseline. No WAN or transport-pooling claim follows.

For each fresh job, deny ranges after one complete chunk, then allow recovery;
measure interrupted, resumed, accepted retry, inspect, clean and Released retry
as distinct fresh invocations. Also observe an uninterrupted fresh recovery.
Use two warmups and ten measured repetitions for a full lifecycle study. Validate
expected prefix reuse/missing suffix, full-record/header truth, accepted inode,
zero-network accepted/Released retries and post-clean retained source payload.
Report elapsed, child CPU, sampled RSS, request/body counts and retained logical
names/unique-inode file payload. Separate source cache, job source and result
aliases; hardlinks add names without duplicating payload. Physical I/O/allocation
are unavailable unless independently measured. These are operational costs,
not new unique correctness tests or a restart-versus-competitor speed ranking.

Fixture generation/indexing, expected truth, manifest production, server setup,
and report validation are excluded from operation timing. Retain source-bound
raw data, every failure and all cells. Component and lifecycle gates can be
completed separately; a smoke run never completes either repeated matrix.
