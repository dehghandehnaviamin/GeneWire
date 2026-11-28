# M9 trusted source manifests

State: local implementation; final source-bound and Linux/macOS qualification
pending, 2026-11-29. [RFC 0003](../rfcs/0003-trusted-bam-source-manifests.md)
defines the M9 identity contract and separately planned M10 range/cache gates.

The strict private manifest parser, bounded trusted-local producer and CLI
configuration binding are implemented. Htsget streams verify encoded length,
full SHA-256 and every chunk digest using the existing native transfer engine.
Analysis/output admission still requires its existing complete decode and atomic
publication gates. Changed source versions/identity cannot reuse receipts.
ImmutableBamObject is represented in the schema but transport is Unsupported in
this increment; native range/cache implementation is M10 work.

Tests exercise producer exact chunk/full truth, private metadata/schema/scalar/
URL/validator limits, file mutation, source budgets and expected hash mismatch,
pre/during/late cancellation, short write/ENOSPC/flush/close/fsync failures,
post-link sync failure, independent CLI generation/recovery, no-effect query/
version/budget mismatch, chunked native reads, wrong length/full/chunk digest,
changed-identity receipt rejection and batch input collision. No untrusted
self-hash is presented as authenticity. The installed example now exercises the
producer and bound lifecycle; its exact final package gate remains pending.

Trust is external/operator-controlled, not a signature/latest-version discovery
service. Local POSIX owner-controlled filesystem assumptions and residual M3
risks remain. Extra Python hashing allocations are outside native payload-only
memory counters; no total process-memory or performance advantage is inferred.

## Frozen local observations

Fresh full discovery passed 136 Python/native tests without skips. The repeated
88-case job harness passed with 12 manifest observations, alongside earlier
batch/storage/semantic controls. The exact source-derived wheel, installed
producer/bound lifecycle and independent batch example passed outside checkout.
[Local reports](evidence/2026-11-29-m9/summary.json) bind 63 source inputs and exact
artifact bytes. No native Rust source changed in this increment; fresh native
and complete comparative/composite checks remain CI gates. The local producer
hashes encoded bytes; semantic BAM validation remains the subsequent decoder's
responsibility.

## Observed Linux/macOS exit

Source `7b4f0471882937ff37912ab0f0b25f35f1dedafa` passed
[run 46201449129](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46201449129)
on both observed targets: each 47 Rust and 136 Python/native tests, repeated
88-case job subset, no skips. All ten composite gates and 192 actual installed-
wheel comparative observations per runner passed. Twenty exact reports, four
GitHub ZIP digests and eight candidate files match 63 historical source inputs.
[Permanent evidence](evidence/ci-46201449129/summary.json) includes actual Rust 1.93.0
metadata/embedded std revision and annotations: no warnings, only macOS capacity
notice. M9 is complete in its D027 scope. Candidate 0.2.0a1 remains unpublished;
M10 changes are a separate later qualification and cannot inherit these results.
