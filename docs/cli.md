# GeneWire BAM command-line guide

Public alpha: **0.1.0a1**; development candidate: **0.2.0a1**. CPython **3.14**, conventional GIL-enabled interpreter.
The qualification targets are the observed Linux x86_64 and macOS arm64 runners;
wheel tags do not expand the tested support matrix. [Public alpha evidence](project/M7-QUALIFICATION.md) binds the exact PyPI/GitHub bytes. New development features below are absent from 0.1.0a1.

## Install a qualified candidate bundle

Use the artifact bundle for your recorded platform from the project's CI, or a
locally qualified build. It contains one wheel, one source archive,
`analysis-requirements.txt` and `SHA256SUMS`. Keep the bundle in a new directory.
The source-derived wheel and these installation operations are checked in an
isolated environment outside the checkout. With Python 3.14 and uv installed:

```bash
python3.14 -m venv --without-pip .venv
uv pip install --python .venv/bin/python --no-index --no-deps ./genewire-0.1.0a1-*.whl
uv pip install --python .venv/bin/python --require-hashes -r analysis-requirements.txt
.venv/bin/genewire --version
.venv/bin/genewire demo --directory ./synthetic-example
```

The wheel alone supports the byte reader, job management and `fetch`, which runs
only the packaged native decoder. `recover` and the demos need the pinned
optional analysis dependency. Install it from the provided hash-locked
requirements, not an unrelated package with a similar registry name.
The `cp310-abi3` wheel tag reflects the binding ABI floor; package metadata and
this candidate's qualification restrict the interpreter to Python 3.14.

`demo` creates a new private directory, original A/B/C/D synthetic BAM and a
loopback-only service. It runs fetch → recover → inspect → clean → recover →
inspect in fresh processes, checks B/C/D, preserves the accepted inode and proves
the released retry makes no request. No genomic service or patient data is used.
It refuses an existing directory. Generated files remain for inspection; the
temporary service stops when the command returns. The generated Released job can
still be inspected/recovered with its saved config after the service has stopped.

## Operations and output

```bash
genewire fetch --config /path/to/private-job.json
genewire recover --config /path/to/private-job.json
genewire inspect --config /path/to/private-job.json
genewire clean --config /path/to/private-job.json
```

`python -m genewire` exposes the same interface. Use `--help` or the subcommand's
`--help` for usage. Each operation writes one JSON envelope to stdout with
`operation`, `ok` and a sanitized report or error. Help/version are plain text.
Successful reports expose the existing analysis/recovery/workspace fields and
`signal_cleanup_complete`. A failed command may still report accepted output;
inspect `output_committed`, `sync_confirmed`, phase and cleanup rather than
assuming a nonzero exit means no destination exists.

| Exit code | Meaning |
| --- | --- |
| 0 | Requested operation completed |
| 1 | Operation, storage, admission or cleanup failed; inspect the report |
| 2 | Invalid arguments/configuration or missing configured credential |
| 3 | Analysis dependency missing for `recover` or a demo; `fetch` and management remain available |
| 130 / 143 | SIGINT / SIGTERM caused cooperative cancellation |

A signal requests cancellation; it does not retract an already admitted result.
A completed accepted publication can therefore return success after a late signal.
Blocking filesystem/kernel calls have no hard termination guarantee.

## Private version-1 configuration

Create a regular owner-private file (normally mode 0600), outside the repository,
under a trusted stable directory. Paths are relative to the config's parent,
not the invocation directory. Existing destinations and symlink destinations are
refused. Unknown/duplicate fields, unsafe config links/types/permissions,
oversized JSON and invalid scalar/query values fail before a request/workspace.
The file must be RFC 8259 JSON in UTF-8 without a byte-order mark, with no
`NaN`/`Infinity` tokens or numbers that overflow a double (such as `1e400`),
no lone surrogate escapes, at most 32 levels of nested arrays/objects and no
duplicate key at any level; any violation is `InvalidConfig` with field
`schema` before other fields are checked.

This is an illustrative configuration, **not a live service or runnable job**:

```json
{
  "version": 1,
  "service": "https://service.example/reads/",
  "destinations": {
    "https://service.example": {"addresses": ["192.0.2.10"]}
  },
  "object_id": "operator-selected-object",
  "reference": "operator-selected-reference",
  "start": 99,
  "end": 101,
  "destination": "result.bam",
  "workspace": "job",
  "control_token_env": "GENEWIRE_CONTROL_TOKEN"
}
```

Replace service, pins, object/reference and interval with your authorized
operator configuration. Add every allowed data origin explicitly. Each address
is an IP literal in the native core's grammar: dotted-quad IPv4 without leading
zeros, or IPv6 without brackets, prefix or zone/scope ID (`fe80::1%en0` is
refused); anything else is `InvalidConfig` with field `schema`. There is no
ambient DNS fallback or cross-origin credential forwarding. Credentials are read
from the named environment variable, never a CLI argument or config token field;
an absent or empty value, one over 65,536 bytes, or one that is not valid UTF-8
is `InvalidConfig` with field `control_token_env` before any request. The
decoder receives a minimal environment. Privileged/same-user processes and
an exploited decoder are outside the process-isolation guarantee.

For recover/inspect/clean, add `expected_sha256`: 64 lowercase hexadecimal digits
from a trusted external source for the **exact encoded upstream regional BAM
response**. It is not a hash of the separately filtered output. A digest computed
from an untrusted download does not independently authenticate it. Fetch does
not require or claim digest verification. `workspace` defaults to a sibling named
`<destination>.job`. Do not move a job/destination or replace its lock inode.

Optional fields: `max_source_bytes`/`max_output_bytes` (default 1 GiB each),
`timeout_s` (600), `cleanup_timeout_s` (5), `timeout_ms` for the native overall
query (600000), `additional_ca_file` (one operator-selected bounded PEM trust
anchor) and `loopback_http_for_tests` (false). Timeouts are finite and at most one
day. Test HTTP remains restricted to loopback addresses. Ticket headers cannot
change roots or destination policy. The CA file may be publicly readable but
must be a regular trusted-owner file without group/world write access.

`inspect` is read-only and does not create missing jobs. `clean` applies the
[operational contract](spec/bam-operational-contract.md); it retains the accepted
destination, result alias, lock and receipt. Configs, original fixture copies and
other genomic copies are not erased automatically. Protect and retain them under
your own policy. Error output omits paths, identifiers, coordinates and secrets;
fixed `field` labels identify schema errors without echoing their values.

## Independent batches (0.2.0a1 development)

The development command and isolated wheel installation have exercised:

```bash
genewire batch --plan /path/to/private-plan.json
genewire batch-demo --directory ./synthetic-batch-example
```

The private regular single-link mode-0600 plan is bounded to 64 KiB. This schema
illustrates two existing independent job configurations, relative to the plan:

```json
{"version":1,"jobs":["first.json","second.json"],"max_parallel":2}
```

There are 1–64 jobs and 1–4 active jobs (default 2). All configurations and native
policy/credential admission are checked before workspace/network effects. Outputs,
workspaces and inputs must not overlap, including resolved parent aliases and
ancestor paths. Parsed configurations are retained for execution. Each job uses
its own existing recovery client and budgets; concurrency bounds jobs, not total
application RSS, disk allocation or aggregate duration.

A failure leaves independent accepted outputs intact. Reports stay in input
order and identify jobs by index; a rerun validates/reuses accepted outputs
without fetching them. SIGINT/SIGTERM cancels active work and stops new admission;
not-started jobs remain explicit. Read each job's acceptance/sync/cleanup fields
and overall `cleanup_complete`, `started_jobs` and `peak_active_jobs`.
`BatchIncomplete` is a failed batch, even when some jobs succeeded.

`batch-demo` creates only original synthetic loopback data. It runs two
independent queries, verifies all B/C/D and A outputs, reruns without requests,
and only then atomically admits private `analysis.json` with per-query record
counts. A partial batch cannot produce a complete analysis. Counts do not merge
regions or deduplicate records. The temporary service stops on return; generated
files remain. This demonstrates integration, not an actual production adopter.

## Trusted source manifests (0.2.0a1 development)

A job can supply `source_manifest` (path relative to its configuration) and an
explicit `source_version`. Both are required together. The owner-private regular
single-link manifest is bounded to 128 KiB. Its version-1 schema binds the exact
service/object/region, operator-selected version, encoded byte count, full
SHA-256, chunk size and ordered chunk digests. The job inherits its expected
full hash from the manifest; an explicitly supplied different hash is rejected.
Query/version/budget mismatch fails before requests or workspace creation.

Trust must come from your authenticated external provenance. Generating a
manifest from an untrusted downloaded file does not authenticate that file.
The exercised producer uses a trusted private local source and a private JSON
descriptor; it does not contact the server:

```bash
genewire manifest --config /path/to/private-job.json --source /path/to/trusted.bam --descriptor /path/to/private-descriptor.json --output /path/to/new-manifest.json
```

Example descriptor schema (operator-supplied version, not a live source):

```json
{"version":1,"profile":"HtsgetBamRegional","source_version":"operator-selected-version","chunk_bytes":4194304}
```

Chunks are 64 KiB–16 MiB in 64 KiB multiples, at most 1024. The producer verifies
file size/modification stability while hashing, writes/syncs a private temporary
file and atomically admits a new manifest without overwriting a destination.
A configured expected hash must also match the local source. Report acceptance,
sync and cleanup separately; a post-link sync failure can leave a visible valid
manifest. Reports omit source versions, locators and private paths.

For htsget, the native stream is additionally checked for exact full length,
full hash and each chunk hash before analysis can accept output. Changed source
identity/version binds a different job fingerprint and cannot reuse an old
receipt. Complete retained sources keep the existing M3 integrity/recovery gate;
partial htsget responses still restart. `demo` now exercises the actual local
producer, bound recover/inspect/clean and network-free accepted retry.

`ImmutableBamObject` adds a strong quoted ETag and explicit object URL. The M10
extension implements it for recover/inspect/clean; direct `fetch` of this profile
remains Unsupported. Locators may contain credentials; keep the manifest private.
A locator cannot authorize an origin/IP absent from native policy. URL/ETag
refresh alone preserves identity only for otherwise identical trusted encoded
source metadata. Control credentials are never forwarded to this object.

## Verified immutable-object recovery (0.2.0a1 line)

The exercised synthetic example creates a private manifest, stops after one
verified chunk, requests only the remaining chunks, checks all 8,000 records,
releases retained input and retries without network or decode:

```bash
genewire resume-demo --directory ./synthetic-resume-example
```

In an operator-trusted private producer descriptor, select `ImmutableBamObject`
and include `object_url` and a quoted strong ASCII `etag` alongside the version fields.
This source can be a whole BAM object; output is still filtered to the bound
region. This profile is not an htsget response, generic offset appending or
format-aware ranged decoding. Missing chunks use the same native pinned HTTP
engine with exact Range/If-Match and require 206, exact range/total/length,
identity encoding and matching ETag. 200 fallback, denial/expiry, changed or weak
validators, truncation and incorrect chunk/full hashes fail without accepting
partial output. Refresh a locator only through newly trusted metadata.

A private `<workspace>.source` sibling holds a stable lock, identity receipt and
at most 1024 known chunk files. Only complete length/digest-verified, file-synced,
renamed and directory-synced chunks are reused. Every retained prefix is rehashed
before requests; incomplete `chunk.partial` is discarded. Verified prefix bytes
are replayed locally into the ordinary complete-source spool, so this avoids
network transfer while retaining extra local reads/writes and storage. It does
not provide a zero-copy append or physical power-loss guarantee.

`source_cache` reports actual invocation `bytes_reused`/`bytes_downloaded`, logical
`retained_source_bytes`, `verified_prefix_bytes`, sync and cleanup separately.
Unknown retention is null, including `NotUsed` when accepted-output recovery
does not inspect redundant cache contents. An observed absent cache reports zero.
Native payload/copy counters
cover new native transfers, not Python cache replay, hashing allocations, the
spool, decoder or total process RSS. A complete cached replay can therefore have
`transport=null`; no network attempt was needed. Source bytes in the ordinary
receipt remain historical as before. `source_reused` keeps its M3 complete-spool
meaning; chunk replay is reported separately in `source_cache`.

Inspection creates nothing and performs no sync or requests. Clean preflights
all cache metadata under its original lock before changing the job; it preserves
valid incomplete prefixes, removes a known corrupt/gapped suffix only through
explicit clean, and releases accepted-job chunks while retaining lock/identity.
Accepted output recovery needs no redundant cache contents. Unsafe metadata or
foreign entries still prevent deletion. Cache release is retryable after crash;
public output and original accepted inode are preserved. These are cooperating-
owner local POSIX process-crash checks, not secure erasure or network-filesystem
qualification. Keep all private configs, manifests, caches and fixtures outside Git.
