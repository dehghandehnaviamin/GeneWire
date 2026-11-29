# Focused alpha security review

Date: 2026-11-28. Scope: the Python CLI/configuration/supervisor and existing
Rust transport/job trust boundaries for D026 candidate 0.1.0a1. This is a source
and executable-control review by the implementing agent, not an independent
security audit, penetration test or certification. Rust memory safety and the
bundled native parser are not formally verified. Open blocking findings: 0

## Resolved findings

| ID | Severity / impact | Resolution and evidence |
| --- | --- | --- |
| R01 | High availability: a synchronous Python signal handler could deadlock on the publication lock, or remain pending while detached native I/O blocks | [cli.py:166](../../python/genewire/cli.py#L166) uses a nonblocking wakeup pipe plus separate dispatcher; the Python handler never locks the token/native state. Real SIGINT/SIGTERM interrupt a stalled native read and permit fresh recovery. A signal inside accepted publication does not deadlock or retract output. Handler/FD restoration is checked on repeated exceptions. |
| R02 | Medium confidentiality: default subprocess inheritance exposes caller tokens/proxies/Python injection variables to the decoder | [analysis.py:130](../../python/genewire/analysis.py#L130) supplies a minimal environment. An actual supervised child proves synthetic credentials and injection variables are absent. This does not sandbox the child from filesystem/network access. |
| R03 | Medium scope/integrity: HTSlib auto-detection can accept SAM/CRAM under rb and enter undeclared format/reference behavior | [_bam_consumer.py:12](../../python/genewire/_bam_consumer.py#L12) requires BAM before record iteration. Valid mislabeled SAM and no-reference CRAM controls fail without publishing output. No CRAM support is claimed. |
| R04 | Medium metadata exposure/unsafe configuration: argument errors or loosely parsed config could expose values, follow unsafe files or silently ignore query typos | [cli.py:37](../../python/genewire/cli.py#L37) sanitizes parser errors; [cli.py:64](../../python/genewire/cli.py#L64) and [cli.py:84](../../python/genewire/cli.py#L84) bound private single-link regular-file reads, reject unsafe file types/permissions, duplicate/unknown fields and invalid scalar/query values. Subprocess tests inspect actual reports and synthetic request headers. |

These findings were corrected before candidate publication. The original library
did not advertise signal-handler-safe Cancellation; the CLI now owns that signal
adapter. Runtime cleanup remains a separately observed property. The fixes do not
grant a general-purpose process sandbox or hard kernel-I/O cancellation bound.

## Reviewed existing controls

Explicit immutable origin/IP pins bind to actual sockets; TLS/hostname checks
remain active; ambient proxies/credentials, automatic redirects/retries and HTTP
decoding are disabled in the native transport. Control credentials are not sent
to data origins; cross-origin redirects are refused. Ticket/parser/header/result/
time budgets and nonretryable authorization/policy errors retain executable
controls in C01–C30's reference index. That index executes zero behavior tests.

Recovery uses externally pinned full input, a stable private local workspace and
the original lock/result inode. Unknown/unsafe artifacts and mismatched receipts
fail closed. Atomic acceptance is separate from successful sync calls and owned
resource cleanup. Input release preserves accepted output and never recursively
deletes caller directories. The [scoped operational contract](../spec/bam-operational-contract.md)
and existing failure harness define the actual guarantee.

## Dependency and artifact checks

`check_advisories.py` queries [OSV's versioned batch API](https://google.github.io/osv.dev/post-v1-querybatch/)
for exact public Cargo.lock/uv.lock registry versions, handles pagination and
fails incomplete/invalid responses. Only public package names/versions are sent.
The raw timestamped report determines current known-advisory findings; absence
of results is not proof of security and does not independently audit bundled C
or system libraries. Local unpublished packages are not queried as registry code.

`generate_notices.py` retains actual license/copyright texts from the union of the
two selected locked Rust target graphs in THIRD-PARTY-NOTICES.txt, with source
names, versions, declared expressions and file hashes. Identical texts are grouped
without dropping their package/file identities. Python build/analysis dependencies
are separate distributions with their own bundled-library notices. The inventory
is not a legal opinion or claim that every listed crate is linked on every target.

The package gate builds from a source archive, checks license/source contents,
installs the wheel outside the checkout and runs the installed CLI/lifecycle with
hash-locked analysis dependencies. No credentials, genomic files or generated
native libraries are included in the source archive. An observed macOS 27 loader
failure was addressed by retaining the linker's layout (`strip = "none"`), consistent
with the [upstream Rust LINKEDIT issue](https://github.com/rust-lang/rust/issues/157750).
Actual isolated wheel import is the qualification, not inference from that issue.

## Accepted scope limits and next-cycle work

An incorrect authorized service can omit records without transport detecting
biological incompleteness. Expected digests need external trust. Same-user hostile
mutation, parser exploitation, inherited clients after fork, general descendant
reaping after SIGKILL, broad platform/FFI qualification, physical power-loss tests,
network filesystems and production/private-data deployment are outside this alpha
preparation. No unresolved issue is hidden behind a claim of universal security;
these boundaries are retained in support/release documentation. Any future public
distribution must use the exact qualified artifacts and recheck advisory freshness.

## D027 focused extension review — 0.2.0a1 line

Reviewed 2026-11-29 by the implementing agent. This extends the same limited
source/control review, not an independent audit. Native HTTP policy is shared
with explicit immutable ranges: static admission occurs before job effects;
every redirect still uses origin/IP/TLS checks, and control credentials remain
absent from data requests. Strong validators and exact 206/range/total/length,
identity encoding and full/chunk digests are separately exercised.

| ID | Finding | Resolution/control |
| --- | --- | --- |
| R05 | A late-invalid batch configuration or colliding input/output could start earlier work | Parse and retain the entire private plan, validate native policy/credentials and canonical parent/ancestor collisions before admission; actual bad-later-config and alias tests prove zero requests/workspaces. |
| R06 | A deadline timer can retain an immutable inner stream after its outer integrity wrapper is dropped | Client tracks the actual resource owner, serializes immutable stream admission/close, cancels native waits and joins timers; client-close test confirms timer and original cache-lock release. |
| R07 | Cache content could become stale, corrupt or mixed across source versions; premature cleanup could erase recoverable work | Identity-bound stable flock, bounded known names and complete metadata preflight; rehash/sync retained prefixes before requests, verify complete chunk before rename, retain full-source/BAM output gates. Actual process/storage/corruption/validator tests exercise fresh retry; explicit clean alone repairs known corrupt suffixes. |
| R08 | Redundant corrupt cache content could block release after output acceptance | Accepted recovery uses result hash/original inode independently; accepted clean validates metadata without requiring redundant payload contents, including oversized corrupted chunks. Unsafe metadata still prevents all deletion. |

Private cache/manifest data is plaintext under the same owner-controlled local
POSIX assumptions. Source authenticity still comes from external provenance;
checksums/ETags do not establish consent, latest source, server completeness or
clinical correctness. No device power-loss, network filesystem, malicious same-
user, decoder sandbox or total-RSS guarantee is added. Kernel/filesystem calls
have no hard cancellation bound. Storage errors conservatively leave cleanup or
retention unconfirmed. Native byte counters exclude cache replay/hash allocations.

## D029 early follow-up — development 0.3.0a1

Implementer source/control review, 2026-11-29; no independent audit claim.

| ID | Finding | Resolution/control |
| --- | --- | --- |
| R09 | A real local EPERM during process-group cleanup escaped the supervisor, skipping later cleanup/report assembly | Preserve ProcessLookupError as absent group; other signal OSErrors leave cleanup unconfirmed while bounded waits, pipes, stream and staging cleanup continue. Do not admit output after unconfirmed cleanup or overwrite the primary failure. Injected signal denial covers both exited and live children, with explicit test-owned final reaping. |
| R10 | Additional public workflows overwrote downloaded distribution observations; a cached registry index hid a newly published version | Keep downloaded-file provenance separate from workflow JSON; refresh genewire index metadata with exact version/hash/binary requirements unchanged. The all-feature regression rejects the original report assembly. Actual corrected local public installation checks all three original distributions and all installed workflows; remote follow-up is recorded in the M10 ledger. |

An OS refusal to signal a live process cannot be presented as completed cleanup.
The report remains conservative; this change does not add a decoder sandbox or a
hard bound on kernel/filesystem calls. Public 0.2.0a1 artifacts retain their
original bytes and historical qualification; fixes are in the new candidate.
