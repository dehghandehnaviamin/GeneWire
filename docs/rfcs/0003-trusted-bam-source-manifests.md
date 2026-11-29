# RFC 0003 — Trusted BAM source identity and verified partial recovery

State: D027 implementation contract, M9/M10. Scope: one BAM source and one
declared region on observed local POSIX targets. Existing htsget recovery keeps
its version-1 receipt and restart-from-zero behavior. No CRAM or new wire format.

## Trusted manifest

The operator supplies a bounded owner-private single-link regular JSON file.
Version 1 binds the configured service/object/reference/half-open interval,
an opaque operator-selected source version, exact encoded source byte length,
full SHA-256, chunk size and ordered chunk SHA-256 values. Supported profiles are
`HtsgetBamRegional` and opt-in `ImmutableBamObject`. The latter additionally
supplies one explicit HTTPS object locator and a strong quoted ASCII ETag. Local test
HTTP remains loopback-only. The source can be a complete BAM object; output is
still filtered to the bound query. It is not advertised as an htsget response.

The configured expected source version must match the manifest. A producer reads
an operator-trusted local file and writes a new mode-0600 manifest without
overwriting another file; it does not discover authenticity from a downloaded
file. Provenance is an operator-controlled authenticated channel, not a manifest's
self-assertion. No signature or latest-server-version discovery is invented.

Canonical source identity binds profile, source version, query, full length/hash
and chunk hashes. Access locator/ETag may be refreshed through a newly trusted
manifest for the same encoded source identity; they are not persisted as secrets
in local receipts or echoed in reports. A changed source/query identity cannot
reuse an existing job. Native policy still checks origin, IPs, TLS, credentials,
redirects and resource budgets. A manifest cannot authorize a new destination.

## Partial cache and HTTP contract

Immutable-object recovery uses a separate private sibling cache, with its own
stable nonblocking advisory lock, identity receipt and bounded known chunk names.
Only fully read, expected-length, digest-verified, file-synced and renamed chunks
are reusable. Incomplete temporary chunks are discarded. Every retained prefix
chunk is rehashed on the next download invocation before any new request.
Unknown entries, missing initialized locks, links/unsafe file metadata and
identity mismatches fail closed. Chunk hashes are not inferred from HTTP ETags.

For each missing chunk, use the existing native pinned HTTP engine with exact
inclusive Range and If-Match. Require 206, exact Content-Range including total,
Content-Length, identity content encoding and the configured strong ETag. A 200,
weak/changed/missing validator, wrong range/total, truncated body, denial or expiry
does not append bytes or create accepted output. Retained verified chunks remain
available for a fresh invocation or trusted locator refresh. Unsupported server
behavior fails explicitly; the old htsget profile remains available for complete
restart. This profile does not silently switch endpoints or semantics.

The cache is replayed into the existing verified-source spool. After full-source
digest verification, reuse the existing BAM supervisor, result checks and atomic
no-overwrite publication. Thus retained prefix bytes are read/written locally
again; the benefit is avoided network transfer, not zero-copy disk append.
Cancellation interrupts native reads and bounded hash work. Accepted results
remain accepted after late cancellation. Cache/native cleanup and sync statuses
are reported separately from destination acceptance.

Inspection never creates a cache or issues requests. Explicit clean releases
owned cache chunks after the ordinary job clean gate while retaining the cache
identity/lock. For incomplete jobs, explicit clean can discard a known corrupt
or gapped suffix after preflighting every file type/owner/link/permission, keeping
only the verified prefix. It never recursively removes arbitrary directories or erases the
accepted destination. It cannot claim all genomic copies were securely erased.
Corrupt redundant cache content cannot invalidate an accepted result; unsafe
metadata still prevents cache deletion. Contending operations report busy.

## Qualification

Use original synthetic BAM, a real independent htsget baseline, and controlled
static HTTP range servers for precise fault injection. Exercise interrupted
chunks, actual SIGKILL before/after sync/rename, EIO/ENOSPC/short write, corrupt
prefix, changed source/version/ETag, 200 fallback, wrong range/total/length,
401/403 expiry, cancellation, lock contention, foreign/symlink/FIFO artifacts,
final-source mismatch and accepted-result retry. Fresh clients must request only
missing chunks and preserve original accepted inode/record truth. Inspect/clean
and released retry must avoid network/decode. Counters distinguish bytes replayed
from cache and newly delivered network body bytes; aborted transfers are not
reconstructed from receipts. No physical power-loss, network-filesystem,
malicious same-user or generic exactly-once guarantee follows.

Primary references: [HTTP semantics, validators and ranges](https://www.rfc-editor.org/rfc/rfc9110.html),
[htsget](https://samtools.github.io/hts-specs/htsget.html). Htsget permits server
transformation; this RFC never assumes a refreshed ticket has identical bytes.
