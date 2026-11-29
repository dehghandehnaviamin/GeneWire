# RFC 0005: release redundant immutable chunks after verified spooling

State: Proposed ownership contract, moved to D030 M17, 2026-11-29. Preparatory
design only; no retention or recovery implementation changed. Its storage effect
is arithmetic and is reported as such, not as a measured efficiency finding.
The [local lifecycle study](../benchmarks/bam-component-results.md) measures
three independent payload copies at Committed, plus a hardlinked public name.

## Explicit retention choice

Propose an immutable-source-only opt-in `until_verified` cache retention mode.
Keep `until_clean` as the existing default so callers can retain redundant input
copies until explicit cleanup. Reject invalid modes and use outside the
ImmutableBamObject profile before effects. This setting controls only the owned
workspace source cache; it does not delete the destination or all genomic copies.
It is not secure erasure, physical disk accounting or an operator retention SLA.

A full source is streamed into the private job spool, verified against external
full/chunk identity, file-synced, atomically renamed and directory-synced. Only
after the Verified receipt is successfully persisted and the complete source
is independently established may `until_verified` release redundant cache chunks.
The lock and cache identity receipt remain. The verified job source stays until
the ordinary Committed/Releasing/Released source cleanup contract.

For a Verified retry, verify full source bytes/digest before releasing anything.
For Downloading, incomplete or mismatching sources, never use this release path.
The policy is an invocation retention choice, not a new encoded source identity;
chunk/full digests and manifest query identity remain unchanged. Document this
explicitly rather than changing the version-1 source/receipt schema incidentally.

## Resource ownership and report truth

Close the input stream/cache owner before reacquiring the same stable cache lock.
Retain nonblocking exclusive ownership, strict known-entry/layout/permissions
checks, whole-candidate preflight and idempotent unlink/directory sync. Do not
recreate a missing initialized lock or recursively delete a recovery workspace.
A corrupt redundant chunk may be removed only after verified full-source proof;
foreign entries, unsafe types or changed identity still fail closed.

Preserve this invocation's actual downloaded/reused byte counters when adding
cache release results; do not reset them by replacing the report. Retained bytes,
verified-prefix bytes, sync and cleanup status describe the post-release cache.
They are distinct from historical source bytes in the job receipt and native
transport payload/copy counters. A retry that uses the complete verified job
source needs no source cache, network or new decoder until the existing state
requires decode. An already accepted output follows its original inode/hash
contract and is never deleted by this optimization.

Cancellation/storage/process failure after Verified or during cache release
leaves a valid job source/receipt. A fresh invocation verifies that source,
completes partial release idempotently and continues without downloading it
again. Incomplete cleanup/sync remains unconfirmed; no success is manufactured.
The existing accepted-output rules remain authoritative after later failures.

## Changed-boundary qualification

Exercise both retention choices, initial full recovery and an interrupted prefix
resume. Cover Verified/Ready/Committed/Released retries, missing/redundantly
corrupt cache input, cancellation before/within/after release, busy owner,
foreign/symlink/FIFO/mode/layout/receipt conflicts and exact accepted inode.
Use fresh subprocess clients for actual SIGKILL and EIO before/after Verified
receipt publication, redundant chunk unlinks and cache directory sync, including
partial release. Retain each executed point and fresh invocation truth; do not
count a structural reference index as a crash observation.

Require all BAM full-record/header semantics, native/Python suites, existing
cache/storage matrices and exact installed-artifact demos. A complete source
reused after release must show zero input network; a Released accepted retry
also shows no decoder invocation and unchanged output inode.

## Useful-effect gate and tradeoff

Predeclare paired artifact-based accounting of default versus opt-in under the
same chunk/source/query/recovery cells. Measure unique-inode payload separately
from logical names, metadata and sampled process-tree RSS. Physical I/O/allocation
remain unavailable unless actually measured. Record all elapsed/CPU/network
regressions and the full repeated fetch/lifecycle matrix on both observed targets.

If source bytes B and result bytes O are retained, the existing Committed payload
is 2B+O; the proposed mode is B+O. This is a predicted logical-payload difference,
not measured product behavior. Peak depends on when the source/result coexist:
a tiny result may yield little peak benefit. Require the cycle's 20% disclosed
effect rule before a scoped measured benefit label. Do not claim lower physical
storage or a general advantage over indexed tools from these formulas.

Opt-in releases a redundant source copy sooner. Operators wanting that extra
copy until explicit clean use the default. The current contract already fails
closed on a corrupted verified job source; this proposal does not promise new
forensic repair, generic resume, cross-job cache sharing or broader formats.
