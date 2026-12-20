# Local development

GeneWire now has an experimental Rust core and synchronous Python binding.
The scoped BAM alpha candidate adds a CLI and independently installed artifacts;
no registry release or production service is claimed. See the
[CLI/install guide](cli.md) and [qualification ledger](project/ALPHA-QUALIFICATION.md).
Read the [implementation evidence and gaps](project/M2-LOCAL.md).

## Verified environment and setup

The initial checks used macOS 27.0 on arm64, Rust/Cargo 1.93.0, CPython 3.14.6,
uv 0.13.10 and maturin 1.16.0. [Actual CI](project/CI-VALIDATION.md) also passed on
Ubuntu 26.04.1 x86_64 and macOS 26.7.2 arm64 with CPython 3.14.10. This records
those runners; the abi3 wheel tag/Python metadata do not establish broader support.
The M3 cancellation follow-up also passed these CI targets with 65 Python/native
tests and its repeated 31-case job harness; see the separate M3 evidence scope.
The subsequent workspace/storage increment passed 81 Python/native tests and
its repeated 47-case job harness on both targets. Each also passed 47 Rust tests.
Rust and uv must already be installed. From the repository root:

```bash
uv sync --locked --group test --group benchmark --extra analysis --python 3.14 --reinstall-package genewire
cargo test --workspace --locked
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo fmt --all -- --check
.venv/bin/python -m unittest discover -s tests -v
```

The first command creates/updates the local environment and builds both native
artifacts through the in-tree build backend: the PyO3 extension and the
`genewire-bam-filter` decoder executable, which it places (untracked) at
`python/genewire/genewire-bam-filter`. Reinstalling the package ensures Rust
source changes are rebuilt. `maturin develop` and the bare `maturin build` CLI
bypass that backend: they rebuild only the extension and leave a missing or
stale decoder, so use the `uv sync` command above after Rust changes.

The Python test group pins pysam 0.24.1, whose installed HTSlib/samtools reports
1.24. It is also the optional `analysis` extra; the byte reader alone does not
require it. TLS fixture tests need an OpenSSL CLI and report a skip if absent.
No test was skipped on the recorded runner. Tests bind ephemeral loopback ports
and create synthetic BAM/certificate material only in temporary directories.
They require permission to open local sockets; they do not contact a genomic
service or send data outside the machine.

## Current public Python operations

Import Client, Destination, Stream, Report, Cancellation and GeneWireError from genewire.
Client takes a reads-service URL ending in a slash and a mapping from allowed
origin to Destination(addresses, allow_ticket_authorization=False). The IPs are
explicit connection pins; the core does not discover them through ambient DNS.
The hostname remains in the URL for HTTP authority and TLS validation.
The explicit default upstream_profile is HtsgetBamRegional; other profiles fail
Unsupported. Reports label its capability_evidence Configured. The core does not
fetch service-info or infer server support/version from successful requests.

Client.open(object_id, reference, start, end) accepts one BAM region with explicit
zero-based half-open coordinates. It returns a lazy Stream; network I/O starts
on the first read. Boolean/float/overflow/empty coordinates fail locally.
Only this supported query shape is exposed; there is no whole-file fallback.

Stream.read_chunk(max_bytes=262144) returns owned immutable bytes. Empty bytes
mean completed transport EOF. iter_chunks, result, finish, cancel and close are
available. finish requires exhaustion. Use client/stream context managers or
explicit close; cleanup status remains inspectable. A stream retains the runtime
if the client object is collected. Dropping a live stream is best-effort cleanup.

Ticket GETs and each data block have independent limits of three attempts for
eligible transient failures. Ticket requests and retry waits share one ticket
phase deadline; the overall deadline and cancellation interrupt waits as well.
Malformed tickets, authorization/policy failures and declared-length violations
do not retry. A retry never refreshes a ticket after data has been exposed.

Reads block the calling Python thread while allowing other Python threads to
run. One reader per stream is supported; concurrent reads fail InvalidState.
There is no asyncio adapter or decoded-record iterator. The optional supervised
BAM file adapter is described below. Do not reuse native clients after fork or during
interpreter shutdown. Blocking Rust entry points reject invocation from inside
an active Tokio runtime.

HTTPS requires valid certificates and TLS 1.2 or later. Plain HTTP is disabled
unless loopback_http_for_tests=True and every pinned target is loopback. Control
tokens are scoped to the configured service; data credentials require separate
explicit policy. Errors contain local categories, not URLs, IDs or remote bodies.
For an operator-controlled private CA, additional_ca_pem accepts one PEM
certificate as bytes (≤64 KiB) and extends platform trust. It is validated before
queries. Hostname verification remains active; tickets cannot change trust roots.

All bytes are provisional until transport finishes. The result is an upstream
regional response that may overreturn records. Decoding/filtering and invalidating
partial downstream effects remain the caller's responsibility. Report states
are CamelCase spellings of the draft states; source_consistency is Unverified
and integrity is TransportOnly. These are unstable pre-alpha interfaces.

Reports also expose phase (Admission, Ticketing, Fetching or Draining), retained
after completion/failure and during retry waits. may_have_partial_output is true
when a failed/cancelled query has already exposed bytes. Invalidate those bytes
and their downstream effects; close cannot retract them. The retries count
includes admitted attempts after completed waits, excluding an interrupted wait.
cleanup is NotStarted, InProgress, Complete or Failed with separate cleanup_error;
cleanup_complete is retained for compatibility. CleanupTimeout leaves InProgress
and occupies the client slot until a later close actually completes. A terminal
transport error is preserved even if a later cleanup operation also fails.

Report.memory exposes current_payload_bytes, peak_payload_bytes,
largest_http_fragment_bytes, rust_output_copy_bytes and python_output_copy_bytes.
Payload counts include retained inline blocks, the original accepted extent of
a sliced pending fragment, and a native output Vec until handoff. The largest
HTTP fragment is observed even if admission rejects it. Copy counters name the
Rust read-Vec and Python-owned-bytes operations, excluding JSON/base64/TLS/HTTP
internals and allocator slack. Read after exhaustion/close for stable comparison;
concurrent handoff can temporarily precede the corresponding Python copy count.

## Optional supervised BAM output

Import filter_bam and AnalysisReport from genewire.analysis. With an open stream,
call filter_bam(stream, destination, reference, start, end). It fully consumes and
closes the stream and returns an AnalysisReport; inspect its state, error,
transport, exit_code, output_committed and cleanup_complete fields. The filter
region must match stream.region, the tuple from the original Client.open call.
Local invalid configuration raises GeneWireError before altering the stream.

The supervisor executes the packaged native [RFC 0006](rfcs/0006-native-bam-filter.md)
filter (Rust, libdeflate-backed BGZF) directly, with no Python in the child. It
uses only the executable inside the installed package, never `PATH` or the
working directory; if that file is missing or not executable the job fails
`ConsumerFailed` with nothing published. The filter writes mapped records whose reference
matches and whose alignment overlaps [start, end). pysam is the test oracle;
`tests/test_native_filter.py` checks parity and stricter-rejection cases.
AnalysisComplete requires both transport and decoder success. Existing output
paths are refused. Output is written to a mode-0600 temporary file in the target
directory and exposed by atomic no-overwrite hard-link creation after the gates.
Failure removes staging; it does not undo unrelated caller effects.

Defaults: 600 s analysis deadline, 5 s child-cleanup policy, 1 GiB output budget,
64 KiB discarded diagnostics and one queued 64 KiB input chunk. Child TERM/KILL
waits share cleanup_timeout_s; input-thread join gets another such budget, then
stream.close uses its native cleanup budget. Reports identify unfinished cleanup.
Blocking filesystem/kernel operations are not given a hard termination guarantee.
The supervisor currently requires POSIX and passed on the recorded macOS/Linux
runners. Windows, arbitrary spawned descendants and clinical analysis are
outside this adapter's qualification. No general-purpose subprocess API is public.
SIGINT cleanup and abrupt decoder death have dedicated checks. A hard-killed
supervisor cannot run finalizers or promise removal of its provisional files;
crash recovery is outside the current contract.

## Optional recoverable BAM jobs

Import `recover_bam` and `RecoveryReport` from `genewire.recovery`. This separate
local M3 adapter takes `(client, object_id, reference, start, end, destination,
workspace, *, expected_sha256=...)`. Pass an expected lowercase SHA-256 for the
exact encoded upstream regional response obtained through a trusted external
channel. It is not the digest of a separately re-encoded filtered BAM. Digest
discovery and server manifest support are not implemented.

Use an absent destination and an absent or existing private mode-0700 workspace
in the same parent directory on a local POSIX filesystem. Keep both outside the
repository. Reinvoke with the same service/object/region/destination/limits/digest
to recover. Incomplete downloads restart from zero. A synced, complete, verified
source is reused for supervised decoding without another network request. The
verified result and receipt remain retained after publication to recognize a
post-link crash or retry without creating a new output inode. Do not remove or
replace the workspace/lock while another job owns it.

Import `inspect_bam_job`, `clean_bam_job` and `WorkspaceReport` from
`genewire.jobs`. Both operations take the same client/query/destination/workspace,
expected digest and byte budgets as recovery, plus optional cancellation; they
do not take decoder timeouts. They use the existing nonblocking lock, create no
missing workspace/lock and issue no network request. Inspection verifies the
phase-appropriate retained files without writing job files or receipts; `sync_confirmed`
is false because it performs no storage writes. Missing jobs return
CheckpointMissing; invalid layouts or a removed initialized lock fail closed.

Cleanup validates the receipt, known layout and deletion candidates before any
deletion. Downloading discards incomplete artifacts; Verified retains the pinned
source; Ready retains source/result and any original published alias. After
Committed, cleanup records Releasing, deletes source/temporary artifacts, syncs
the directory and records Released. It retains the lock, receipt and result.bam
alias, never removes the public destination or recursively deletes a directory.
The alias shares the final output inode. Releasing/Released can be recovered
without the old input, network or decoder. Older pre-alpha readers reject these
new phases; the receipt schema/fingerprint remain version 1.

Inspect `state` (Inspected, Cleaned or Failed), `error`, `phase`,
`retained_source_bytes`, `retained_result_bytes`, `source_verified`,
`result_verified`, `output_verified`, `removed_files`, `sync_confirmed` and
`cleanup_complete`. Retained counts are logical bytes across known file names,
not physical disk allocation. Source content is verified for Verified/Ready;
committed cleanup can discard a corrupt or missing redundant source after
verifying the accepted result/output. RecoveryReport.source_bytes keeps the
historical input length after release. A partial/cancelled cleanup is retryable;
removed_files lists only successfully unlinked basenames, and a failure does not
confirm sync. RecoveryBusy means another operation owns the lock. Keep the lock
inode and destination stable even after cleanup.
`cleanup_complete` describes closing this invocation's owned resources; only a
Cleaned state confirms the requested artifact policy. A busy/failed inspection
does not establish that the workspace was cleaned. Filesystem read-access times
are controlled by the host's mount policy even during read-only inspection.

For `recover_bam`, inspect `state`, `error`, `phase`, `source_reused`, `source_bytes`, `output_bytes`,
`output_committed`, `sync_confirmed` and `transport`. Complete means the required
sync calls and original output publication were confirmed. A post-link failure
can report `output_committed=True`, `sync_confirmed=False`; retry the same job.
False does not assert no conflicting path exists. A recovered invocation has
`transport=None` when it uses retained input/result; an incomplete-input restart
reports its actual new network attempt. Local invalid scalar
options raise GeneWireError before touching disk; runtime failures return
categories including CheckpointInvalid, CheckpointMismatch, IntegrityFailed,
DestinationExists, RecoveryBusy, StorageFailure and the existing stream/consumer
categories. KeyboardInterrupt propagates; the next invocation can recover.

Committed recovery needs only the accepted result hash and original destination
inode; missing/corrupt redundant source content is no longer required. Unsafe
source file types/permissions/links still fail closed. `source_reused=False` for
Committed/Releasing/Released; Verified/Ready validate the retained source and
report true. Dot-only object IDs fail locally before workspace creation.

Import `Cancellation` from `genewire` to request a cooperative stop from another
thread. Both `filter_bam` and `recover_bam` accept `cancellation=token`; call
`token.cancel()` and inspect `token.is_cancelled`. A runtime cancellation returns
a Failed report with error Cancelled and preserves a valid job receipt. An
already-cancelled recovery token performs no new disk/network work; the direct
filter still closes its supplied stream. A token cannot be reset; use a fresh
one for the next attempt. RecoveryReport.cleanup_complete separately records
owned cleanup; Cancelled alone does not establish that cleanup finished.

Cancellation interrupts a blocked native read, checks bounded spool/hash reads
and stops/reaps the supervised worker. The final child wait remains cancellable
even if the child closed its pipes first. Cancelling before output-link admission
prevents publication; cancelling after admission preserves the accepted output
and finishes its sync/receipt path. cancel() is a request, not confirmation that
cleanup finished. Blocking filesystem/kernel calls do not have a hard termination
guarantee. Completed operations release their native cancellation subscriptions.

Defaults are 1 GiB each for `max_source_bytes` and `max_output_bytes`, plus the
same decoder deadline/cleanup defaults as `filter_bam`. Network deadlines still
come from Client. File payload is bounded separately from filesystem metadata,
device caches and process memory. Sync confirmation is not proof against power
loss. The local recovery harness and its source-bound report were exercised:

```bash
.venv/bin/python tools/check_recovery.py --report /tmp/genewire-recovery.json
```

It uses synthetic loopback data, fresh child clients, actual SIGKILL, controlled
cancellation races and injected storage errors. It includes recovery,
cancellation, workspace management and storage-boundary cases, with structured
observations for each group. See [M3 evidence and remaining gates](project/M3-LOCAL.md).
The full unittest discovery command above also includes the recovery tests.

The harness also records B01–B16 span/flag/multiplicity/header/field controls and
a 6,000-record multiblock replay against explicit truth and indexed samtools.
The local D025 run passed 88 Python/native tests and the repeated 54-case job
harness without skips. The fresh D025 Linux/macOS CI run also passed those counts;
each runner passed 47 Rust tests. Preceding CI counts remain historical. Verify draft
test references separately with this exercised command:

```bash
.venv/bin/python tools/check_contract.py --report /tmp/genewire-contract-index.json
```

That command checks the C01–C30 reference index and executes zero behavior tests.
See the [contract review and replanning boundary](project/CONTRACT-REVIEW.md).

## Independent server and resource checks

The recorded htsget-axum build uses MIT-licensed
[htsget-rs source 2a91e661](https://github.com/umccr/htsget-rs/tree/2a91e661e6a287e3adf30e65c26a8f47697f3548),
Rust 1.93.0, its Cargo.lock and `-p htsget-axum --no-default-features`.
Build it separately from this workspace. Keep the upstream checkout/build outside
the repository and exclude bundled data; the prepared CI workflow records the
source checkout/build steps. Set HTSGET_AXUM_BIN to that build's executable.

These commands were exercised with a separately built binary:

```bash
.venv/bin/python tools/check_interop.py --server "$HTSGET_AXUM_BIN" --report /tmp/genewire-interop.json
.venv/bin/python tools/check_resources.py --report /tmp/genewire-resources.json
```

The interoperability runner starts two loopback HTTP listeners, generates original
synthetic BAM/BAI, checks Q1–Q5 through the supervised adapter and compares with
HTSlib's independent htsget retrieval and indexed local reads. It stops the server
and removes genomic/config files. The configured server source pin is a build
input; the harness records the supplied binary hash, not a verified source-to-
binary attestation. Source hashes and raw reports are in the M2 ledger.

The resource runner serves 64 MiB of opaque pattern bytes from a separate process
context and measures fresh clients that discard or retain returned chunks. It
checks byte count and SHA-256. It records RSS high-water marks, Python tracemalloc
and elapsed time once per mode. The payload is not valid BAM, and timings are not
a benchmark or advantage claim. Native allocation/copy accounting remains open.

## Continuous integration evidence

[checks.yml](../.github/workflows/checks.yml) pins action commits, Rust/uv versions,
the Python minor line and the independent server source. Its Linux/macOS jobs run
native, Python, server and resource checks without publishing packages. The
M3 workflow also runs the recovery fault harness and retains its JSON report.
The [recorded run](project/CI-VALIDATION.md) passed and its synthetic JSON artifacts
were downloaded, source-checked and archived. This qualifies the tested revision
and observed runners, not future changes or all Python/OS versions.

## Source layout

- crates/genewire-core: query validation, strict tickets, pinned HTTP, ordered
  reads, retry admission, cancellation, deadlines and explicit close.
- crates/genewire-python: PyO3 bridge; blocking Rust work detaches from Python.
- python/genewire: typed Python convenience interface and context management.
- crates/genewire-core/tests and tests: loopback behavior/fault and native/BAM tests.
- Cargo.lock and uv.lock: dependency resolution for this development build.

Generated native libraries, virtual environments, build output, certificates and
genomic files must stay untracked. Evaluation JSON contains synthetic outputs and
method/source hashes only. Candidate artifacts are generated by the package gate and CI; public alpha provenance is recorded in the [M7 ledger](project/M7-QUALIFICATION.md).

## Scoped alpha qualification

D026 limits qualification to CPython 3.14 on observed Linux x86_64 and macOS
arm64. Historical counts above qualify their respective revisions; the
[alpha ledger](project/ALPHA-QUALIFICATION.md) records current source-bound counts.
The installed CLI is also available in development as `.venv/bin/genewire` or
`.venv/bin/python -m genewire`. Its private config and synthetic example are in
the [CLI guide](cli.md). The decoder has a minimal environment and explicitly
rejects SAM/CRAM; it is not a filesystem/network sandbox.

After lockfile changes, fetch the locked cross-target packages, regenerate actual
target notice texts and review them:

```bash
cargo fetch --locked
.venv/bin/python tools/generate_notices.py --inventory /tmp/genewire-licenses.json
.venv/bin/python tools/generate_notices.py --check --inventory /tmp/genewire-licenses.json
```

For the candidate, CI runs `check_package.py`, `check_benchmark.py`,
`check_advisories.py` and the composite `check_release.py` in addition to the
existing behavior/interop/resource gates. Package artifacts need a new output
directory whose parent already exists. Isolated installation needs the locked
optional analysis distribution from the public package index/cache; builds use
locked offline Rust dependencies already fetched by the native checks. Advisory
queries send exact public dependency versions to OSV. The workflow archives
ten raw JSON reports per runner plus separate wheel/source/requirements/checksum
bundles. Raw report bytes must remain unchanged: release.json binds their hashes.
All reports must share the same implementation source map. A successful source
build, installed lifecycle and current advisory query are separate gates.

Repeated measurements use three fresh-process repetitions of 1/16/64 MiB in two
caller-retention modes and a deterministic 60,000-record BAM lifecycle. The local
indexed baseline has different I/O/policy; do not turn timings into language or
transfer speed rankings. Keep generated fixtures, build products and private
job files outside version control. See the [preparation checklist](project/RELEASE-CHECKLIST.md)
for the exact evidence and later publication boundary.

The final D026 run at 6fd32a7 passed 47 Rust and 106 Python/native tests per
observed runner, with no skips, plus the repeated 65-case job subset. Source-
derived wheel/installed CLI and all alpha gates passed on both targets. The
[permanent CI summary](project/evidence/ci-46176221926/summary.json) owns exact
artifact bytes, platform versions and counts; the [alpha ledger](project/ALPHA-QUALIFICATION.md)
retains the failed first watchdog attempt and local advisory-query provenance.
Final evidence-only updates preserve that tested implementation/workflow/assets.

The final compiler-pinned qualification is 915237e / run 46177630775: 47 Rust,
107 Python/native and repeated 65-case subset checks per runner, no skips. Rust
1.93.0 now applies job-wide; package reports record actual compiler metadata and
the composite rejects drift. Downloaded native std revisions independently match.
[Final evidence](project/evidence/ci-46177630775/summary.json) owns exact current
bytes/counts; previous run references above retain their historical scope.

## D027 batch development

0.2.0a1 separates later work from immutable public 0.1.0a1 artifacts. The batch
contract is [RFC 0004](rfcs/0004-independent-bam-batches.md). Full unittest
discovery includes real batch preflight/concurrency/failure/signal tests; the
job harness repeats them with structured `batch` observations. The package gate
also runs the actually installed `batch-demo` outside the checkout. The composite
now requires comparative evidence and installed batch completeness; missing
comparative reports cannot silently bypass that gate. Historical compiler-drift
negative controls adapt only their in-memory version field to the new candidate.

## D027 immutable-source range/cache extension

`Client.open_range(url, etag, total, start, end)` reads an explicit inclusive
immutable byte range with no inferred genomic meaning. The private CLI manifest
adapter validates admission before filesystem effects, uses native HTTP for each
missing chunk and replays only verified cached bytes into existing recovery.
The exercised `genewire resume-demo --directory ./synthetic-resume-example`
workflow covers trusted producer, one retained chunk, missing-only retry,
8,000 full-record truth and network-free accepted output after clean.

Full discovery and the repeated harness include `test_resume.py` and
`test_cache_storage.py`. The latter runs actual SIGKILL and EIO before/after
20 cache receipt/file/rename/directory/close/release boundaries plus four chunk
short-write/ENOSPC/flush/close controls. The first local parent-directory fixture
comparison used an unresolved macOS temporary alias and failed to reach two
points; canonical path matching was corrected before all 44 observations passed.
This was an injection-fixture error, not a passing crash observation.
The package/composite gates require the actually installed resume workflow and
complete structured cache matrix. Native payload counters exclude local replay
and Python hashing. See [RFC 0003](rfcs/0003-trusted-bam-source-manifests.md).

D029 development uses 0.3.0a1, distinct from the immutable public 0.2.0a1 files
qualified at 14971e8/46207567423. The [M10 ledger](project/M10-QUALIFICATION.md)
tracks the initial public-verifier failure and corrected follow-up separately.
The [efficiency cycle](project/EFFICIENCY-CYCLE.md) strengthens tool baselines
and accounting before transport/data optimizations.

## M11 standalone reference and measurement tools

The local reference tools require a C compiler, make, pkg-config and libdeflate
development files. Obtain the original [samtools 1.25 source archive](https://github.com/samtools/samtools/releases/tag/1.25)
outside the checkout; the builder requires its exact 9,521,878 bytes and SHA-256
8bbd2b3cb447953149a74ab0b00e3ec4e88a789a27b8373a31fa6b5b2dee02b1.
The output directory must be new and outside the checkout. The following tool
interfaces were exercised locally; choose existing source/server input paths.

```bash
.venv/bin/python tools/build_samtools.py --source ../samtools-1.25.tar.bz2 --output ../samtools-reference --report ../reference-build.json
.venv/bin/python tools/check_samtools.py --binary ../samtools-reference/samtools-1.25/samtools --build-report ../reference-build.json --server ../htsget-build/debug/htsget-axum --report ../reference-truth.json
```

The first builds pinned standalone samtools/HTSlib with HTTP and libdeflate;
the second checks original full-field/multiplicity/header semantics and actual
remote indexed/htsget paths. They are measurement infrastructure, not product
distributions or additional format support. `check_efficiency.py` requires an
original qualified four-file bundle and its package report, plus that exact
standalone binary/build report. The [predeclared method](benchmarks/bam-efficiency.md)
and [local observations](benchmarks/bam-efficiency-results.md) distinguish fixed
0.2 client artifacts from measurement code and retain a complete source snapshot.
Smoke runs are not qualifying performance evidence. Kernel/combined RSS remains
diagnostic and is excluded from benefit labels; sampled tree RSS is still a
lower bound, not physical allocation. The complete M11 component/cache/retry and
wider-target gates now pass; [exact CI evidence and results](project/M11-QUALIFICATION.md#complete-m11-ci-qualification)
remain separate from later transport/data optimizations.


The separately [predeclared component/lifecycle method](benchmarks/bam-components.md)
uses `check_components.py` and `check_lifecycle_costs.py`. Their local smoke
interfaces passed 43 component admission/semantic controls plus 12 trials, and
22 lifecycle operations respectively. Complete repeated studies and new CI are
separate gates. The diagnostic pysam dispatch is not installed product code;
its internally captured stderr remains an unresolved production resource bound.
`fetch_frozen_baseline.py` retrieves unchanged public 0.2 files and reconstructs
the original platform checksum file byte-identically from the archived package
report. Local public fetch and negative admission tests passed. Never use a new
candidate as the fixed 0.2 baseline. `check_efficiency_gate.py` requires every
client/query/profile/repetition and warmup classification, not just total counts.
The CI extension passed complete source-bound studies on both observed targets,
retaining all losses in run 46244318956. [All table cells](benchmarks/bam-efficiency-ci-results.md)
and raw reports preserve their exact frozen source and public 0.2 artifacts.
