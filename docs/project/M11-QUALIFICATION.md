# M11 cost profiling and stronger baselines

State: in progress, 2026-11-29. [D029](EFFICIENCY-CYCLE.md) defines the cycle;
no M12/M13 transport/data optimization or new competitive benefit is claimed.
Public 0.2.0a1 retains exact 14971e8/46207567423 bytes. Development is 0.3.0a1.

## Publication verification correction

The initial public workflow uploaded exact 0.2 bytes but failed macOS install;
its cached package index did not expose the new version. Local reproduction
failed the same exact hash lock and passed after refreshing genewire metadata.
The verifier now refreshes that package index while retaining exact version,
binary-only and required-hash constraints. Additional workflow JSON no longer
replaces downloaded-file provenance. An all-feature regression rejects the
original tool and passes the correction. Corrected local public installation
checks all three distribution hashes, B/C/D, trusted manifests, complete batch
analysis and 8,000-record immutable resume. Corrected remote proof is pending;
[initial negative evidence](evidence/pypi-0.2.0a1-initial/summary.json) is retained.

## Supervisor cleanup failure found during regression

The first fresh 153-case run failed one stderr-budget subcase: process-group
signalling raised real EPERM and escaped the finally block. A fresh isolated
16-case analysis run passed; the underlying OS refusal was not reproduced, so
its environmental cause is unconfirmed. The unhandled code path was real.

Non-absent signal OSErrors now preserve incomplete cleanup while bounded child
waits, pipe/stream closure and staging deletion continue. Unconfirmed cleanup
prevents output admission and retains any primary failure. Injected denial
covers an exited child and a live child; the test explicitly kills/reaps its
live child after restoring permission. All 17 analysis tests passed. This is a
conservative report, not a guarantee that OS-denied signalling terminates a child.
Public 0.2 bytes are unchanged; the correction is in the new candidate.

## Measurement preparation

The [preparatory component prototype](evidence/2026-11-29-efficiency-prep/summary.json)
was slower and is rejected. It is not an M11 exit or competitor ranking.
Standalone samtools 1.25 / HTSlib 1.25 builds from the original 9,521,878-byte
release asset, SHA-256 8bbd2b3cb447953149a74ab0b00e3ec4e88a789a27b8373a31fa6b5b2dee02b1.
The first external build omitted libdeflate; it is not used as a performance
baseline. A fresh build enables installed libdeflate and HTTP. Exact binary,
compiler/configuration and source hashes remain required with observations.
No standalone comparative measurement or M11 completion is established yet.

## Corrected local increment

[Two raw reports and check summary](evidence/2026-11-29-m11-corrections/summary.json)
match 70 frozen inputs. Fresh 154 Python/native tests, repeated 104 job cases,
51 Rust tests and fmt/clippy passed without skips; fresh isolated source-derived
0.3 artifacts pass all three installed demos. The original 153-case EPERM
failure is retained separately. No new advisory/comparative success or M11 exit
is claimed. Corrected remote public verification and fresh CI are pending.

Corrected public 0.2 verification subsequently passed both targets in 46236899215;
[exact evidence](evidence/pypi-0.2.0a1/summary.json) retains all three public files
and features. Candidate 0.3 remains a separate development/CI result.
The libdeflate-enabled standalone baseline passed B01–B12 indexed full-field/
multiplicity/header controls and actual remote indexed/htsget paths on the
pinned server. These are baseline truth checks, not comparative observations.
