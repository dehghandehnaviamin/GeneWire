# M10 verified immutable-source recovery

State: scoped M10 and public 0.2.0a1 distribution/install verification complete. Snapshot 2026-11-29. Earlier pending statements below are historical.
[RFC 0003](../rfcs/0003-trusted-bam-source-manifests.md) defines this opt-in
immutable-object subset; ordinary htsget partials still restart.

## Implemented contract and observed local checks

Explicit native ranges share the existing pinned origin/IP/TLS, credential,
redirect, retry, cancellation and payload policies. Strong If-Match, 206, exact
range/total/length, identity encoding and matching ETag are required. Private
identity-bound chunks are fully verified/synced before rename/exposure, retained
prefixes are rehashed before requests, and full source/BAM/output gates remain.
A cache replay still reads/writes the complete-source spool locally. Native
payload/copy counters exclude local replay, Python hashing and decoder/process RSS.

Fresh local checks passed 51 Rust and 152 Python/native tests without skips,
then the repeated 104-case job harness. That subset includes 34 resume and 44
cache-storage observations: 20 actual SIGKILL boundaries, the same 20 EIO
boundaries and four chunk short-write/ENOSPC/flush/close cases. Earlier M3's 108
storage observations and semantic/workspace/batch/manifest controls remain
separate; repeated harness cases are not additional unique tests.

Failure controls include 200 fallback, wrong/weak/missing ETag, incorrect range/
total/length, nonidentity encoding, corruption/truncation, 401/403/412/416, stale
identity, unsafe metadata/foreign files, missing initialized locks, contention,
actual signals, overall deadline and concurrent client close. Fresh retry requests
only missing verified chunks and preserves full decoded-record truth/original
accepted inode. Complete cached replay after a spool-receipt fault needs zero
new native transfer. Accepted/released recovery needs no redundant cache contents;
explicit clean alone repairs a known corrupt/gapped suffix after metadata
preflight. Unsafe metadata still blocks deletion and cannot erase public output.

The source-derived wheel installed outside checkout and exercised demo,
batch-demo and resume-demo. The last generates 8,000 original alignments,
retains 65,536 verified bytes after denial, fetches only the remaining encoded
bytes, checks full-record digest/header truth, releases input and retries without
requests. This is a controlled failure/reuse observation, not superiority over
indexed retrieval or a production adoption claim.

## Artifact freshness correction

The first local M10 package check failed: its archive contained current Rust and
Python source, but a reused build target supplied an older native binary lacking
open_range/validate_range. The installed resume gate rejected it. No such M10
artifact was published. Sdists had normalized source timestamps; fresh-target
rebuilding produced the current native APIs and passed all installed workflows.
The package gate now always uses a new isolated target, checks archive Rust/
Python and wheel Python bytes, checks installed native API presence and exercises
the actual workflows. Compiler identity alone cannot prove current source code.
The original failed files remain a negative local observation; published 0.1.0a1
and historical M8/M9 evidence retain their actual scope.

## Qualification limits and pending gates

Independent htsget-rs/HTSlib Q1–Q5 and resource/copy regressions passed. The local
OSV request returned HTTP 403; this is unavailable evidence, not a clean result.
Final CI must run a fresh successful query and complete all ten source/artifact-
bound gates. Comparative timings are run separately after other local test jobs,
with exact installed wheel bytes; an early overlapping run was interrupted and
will not be used as performance evidence. Final raw counts/hashes and observed
CI conclusions will be appended only after verification.

Local POSIX cooperating-owner process-crash behavior only. No device power-loss,
network filesystem, hostile same-user, clinical/biological completeness, secure
erasure, exactly-once distributed work or universal performance guarantee. A
manifest requires authenticated external provenance; it does not discover trust.

## Frozen local evidence retained

[Eight raw reports and negative controls](evidence/2026-11-29-m10/summary.json)
match 70 source inputs. The separately executed comparative matrix passed all
192 trials on the exact fresh-target installed wheel. In the million-record
paced cell, medians were 2.930 s GeneWire, 3.057 s HTSlib htsget, 2.676 s indexed
HTSlib and 6.597 s full-copy; sampled tree RSS was 55.0/31.3/31.6/32.0 MiB.
This still establishes no general latency/RSS lead over indexed retrieval.
All trials/cells and methods remain raw; the simple repeated benchmark ran
alongside qualification and its timings are not controlled competitive evidence.
The local full composite is explicitly unexecuted because OSV was unavailable.
Final CI must independently rebuild, measure and check current advisories before
M10/publication can be declared complete.

## Final report-semantics correction

The initial remote run [46206552502](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46206552502)
for fce743d was deliberately cancelled and is not qualification evidence.
Review found that accepted-output recovery skips the redundant cache, so its
`NotUsed` retention must be null rather than an unobserved zero. An inspected
absent cache still reports zero without creating a directory or making requests.
The new assertions cover both cases. The synthetic global-deadline fixture now
allows 2,000 ms for CI scheduling; production deadlines are unchanged.

Fresh targeted checks passed 13 resume and three cache-storage tests (all 44
fault observations). A fresh isolated source-derived package passes all three
installed demos. The eight archived local reports above remain the historical
fce743d snapshot; final replacement CI must qualify the corrected source.

[Corrected-source local evidence](evidence/2026-11-29-m10-retention/summary.json)
binds 70 current inputs: fresh 152 Python/native tests and the repeated 104-case
harness passed without skips, with byte-identical package/recovery reports.
No new local comparative, advisory or composite success is claimed.

## Verified Linux/macOS exit

Corrected source `14971e85228d45cef63c18d6d9a03f137df9deac` passed
[run 46207567423](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46207567423)
on both observed targets. Each passed 51 Rust and 152 Python/native tests without
skips, then repeated the 104-case job subset, including 34 resume and 44 cache
storage observations. All ten gates passed, including fresh isolated builds,
all three installed demos, 192 full-record competitive observations, current
package advisory queries and the source/artifact-bound composite.

[Permanent evidence](evidence/ci-46207567423/summary.json) retains all 20 raw JSON
reports against 70 frozen inputs, four verified GitHub ZIP digests and eight
candidate-file hashes. Both actual compilers and embedded standard-library
revisions match Rust 1.93.0. There are no warning/failure annotations; macOS has
only the hosted-capacity notice. The cancelled fce743d run remains superseded.

| Runner | Million-record paced client | Median seconds | Sampled tree RSS MiB |
| --- | --- | --- | --- |
| Ubuntu | GeneWire | 3.697 | 55.6 |
| Ubuntu | HTSlib htsget | 3.728 | 34.3 |
| Ubuntu | indexed HTSlib | 3.504 | 34.4 |
| Ubuntu | full-copy | 6.134 | 31.2 |
| macOS | GeneWire | 7.197 | 57.7 |
| macOS | HTSlib htsget | 8.107 | 32.7 |
| macOS | indexed HTSlib | 7.586 | 32.9 |
| macOS | full-copy | 14.474 | 33.2 |

These are separate shared-runner observations, not a general speed/RSS lead or
a standalone-samtools ranking. All cells and costs remain in the raw reports.
M10 is complete for its stated subset. Public distribution uses these exact
qualified bytes and requires separate upload/install evidence.

## Public 0.2.0a1 verification follow-up

The GitHub prerelease and OIDC upload succeeded in
[46235514014](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46235514014),
but that workflow failed overall: macOS could not resolve the newly published
version from the cached package index. Local macOS reproduced that resolver
error and passed the same hash-locked installation after explicitly refreshing
the genewire index. Ubuntu installed and ran all workflows, but review found
the verifier overwrote its downloaded-file observations with workflow JSON.

The verifier now refreshes genewire metadata and preserves public file records
separately. Its new all-feature provenance regression fails the original tool
and passes the correction. Corrected local public installation verifies all
three distribution hashes and demo/batch/resume. [Initial negative evidence](evidence/pypi-0.2.0a1-initial/summary.json)
retains actual failed/successful jobs and original ZIP/report hashes. Corrected
remote verification remains required; public version bytes are unchanged.
Development moves to 0.3.0a1 under D029, separate from these qualified artifacts.

## Verified public 0.2.0a1 exit

[Corrected workflow 46236899215](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46236899215)
passed all three jobs. It detected identical already-published files and skipped
upload, preserving the original distribution bytes. Both observed CPython 3.14
platforms installed from PyPI outside checkout under the exact hash lock and ran
demo, trusted manifests, complete independent batches and immutable-source
resume. Downloaded distribution observations remain separate from workflow JSON.

[Public evidence](evidence/pypi-0.2.0a1/summary.json) verifies three ZIP digests,
seven raw files, original GitHub release assets/tag and all three public file
hashes. Original release provenance records registry absence before first upload;
the unchanged-byte retry records its later presence. Both exact provenance and
checksum files are retained with that distinction. Qualified source remains
14971e8/46207567423; verification tooling is ee194d7. M7–M10 are complete for
the defined alpha cycle. Earlier pending/failed statements remain historical.

Known development follow-up: an OS-denied process-group signal could escape the
0.2 supervisor cleanup path. [M11](M11-QUALIFICATION.md) records the conservative
0.3 candidate correction; it is not silently backported into public 0.2 bytes.
No stable/production, broader platform or general performance claim follows.
