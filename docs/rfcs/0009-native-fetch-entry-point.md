# RFC 0009: native `fetch` entry point

State: **Approved for implementation**, 2026-12-21, for D031 M14 B7
([decisions](../project/DECISIONS.md), "B7 approved for implementation").
**Phase 1 (Python alignment and contract corpus) is implemented:** P1
`0d7ba24`, P2 `4e32853`, P3 `6f6d8d4`, P6 `114cf10`, and the
[corpus](../../tests/fetch_contract/README.md) `a256f03` with the review
follow-ups `9ff48fa`, checked against Python only. P4 and P5 concern only the native entry point.
**Phase 2 (native entry point) is implemented** on branch `m14-b7-native`,
not merged: the crate, backend and wheel entry `86048e7`, the decoder signal mask
`521b7f9`, pre-admission signals and the stdout status `604e897`, the
decoder, transport, signal and fault checks `7e5ff4b`, and the package check
and CI wiring `1218be2`. After the first Linux CI run and the independent
security review: the manylinux glibc fix `40c1e2f`, the start-up signal,
signal-state and panic-cleanup fixes `1f76fdd` and the default-workspace
check `cf3b500`. Checked locally on macOS arm64 and in an Ubuntu 24.04
x86_64 container; Linux/macOS CI has not passed yet. The envelope run of the
[acceptance](#acceptance) list is still open. Where phase 2 departs from the text below, see
[Phase 2 deviations](#phase-2-deviations). The sections marked "proposed"
keep their original wording.
No performance claim is made. The expected effect is an estimate from one
informal trace, not a result. B6 does not wait for this RFC
([M14 order](../project/DECISIONS.md), last M14 bullet).

## Problem

The [current-main trace](../benchmarks/bam-job-stages.md#current-main-trace-2026-12-21)
timed one product `genewire fetch` job on one laptop. It is an informal
diagnostic, unpaired, not a protocol cell. At 100,000 records the job took
100.9 ms (medians of nine):

| Segment | 100k ms | 1M ms |
| --- | ---: | ---: |
| interpreter_start | 23.0 | 22.6 |
| import_genewire | 44.3 | 43.7 |
| cli_parser_build | 4.9 | 4.9 |
| interpreter_exit | 7.4 | 8.1 |
| **subtotal, CPython only** | **79.6** | **79.3** |
| everything else (argument parse, config, client, staging, streaming, decode, link) | 21.3 | 128.1 |
| elapsed | 100.9 | 207.4 |

B6 can remove part of the ~49 ms of import above the bare interpreter
(`python -c pass` was 23.6 ms). It cannot remove interpreter start-up, parser
construction or interpreter exit. Recovery is still imported on the fetch path
for configuration validation. B7 asks whether the job can run with no CPython
interpreter at all, while keeping the job contract and the Python API.

## Scope

**Proposed native scope (phase 1):** one command, equivalent to
`genewire fetch --config PATH`, for a configuration without `source_manifest`
or `source_version`. That covers an htsget `HtsgetBamRegional` query with
optional `control_token_env`, `additional_ca_file`, `loopback_http_for_tests`,
limits and timeouts, decoded by the packaged `genewire-bam-filter`, staged and
published without overwrite.

**Stays Python, unchanged:**

- the Python API (`Client`, `Stream`, `Cancellation`, `filter_bam`,
  `recover_bam`, `inspect_bam_job`, `clean_bam_job`, manifests, batches);
- `genewire fetch` itself, with its current behavior apart from the
  [prerequisite alignment](#prerequisite-alignment-decide-before-implementation)
  below;
- `recover`, `inspect`, `clean`, `batch`, `manifest`, `demo`, `batch-demo`
  and `resume-demo`;
- every receipt, lock, workspace and source-cache path. `fetch` uses none of
  them today: [`execute`](../../python/genewire/cli.py) calls `filter_bam`
  directly, and `test_fetch_uses_environment_credentials_and_sanitizes_report`
  asserts that no workspace is created. The native entry point must not
  create a workspace, receipt or lock either.

**Excluded from phase 1 (proposed):** manifest-bearing fetch. The Python path
loads the manifest through `private_json` and `SourceManifest.validate`, which
checks URLs with `urllib.parse.urlsplit`, and wraps the stream in
`ManifestStream` (full and per-chunk SHA-256, report fields
`TrustedManifest`/`Sha256AndChunksVerified`). Re-implementing `urlsplit`
semantics in Rust is a separate drift risk. The native entry point rejects such
a configuration explicitly (see [J7](#j7-pre-network-gates)); it never hands it
to Python. See open question 3.

**Non-goals:** a native `recover`, a daemon, a new configuration version, a
new report schema, Windows support (the supervisor is POSIX-only today), and
any change to transport or decoder behavior.

## Prerequisite alignment (decide before implementation)

Reading the code shows six places where the current Python behavior either
cannot be reproduced without an interpreter or depends on Python library
grammar. Each needs a recorded decision. Where Python changes, it changes first
in its own commit with its own tests, so that both implementations implement
one written contract.

- **P1, the pysam gate.** `execute` returns `MissingAnalysisDependency` (exit
  3) for `fetch` when `importlib.util.find_spec("pysam")` is `None`. Since B3
  no fetch code uses pysam; RFC 0006 calls pysam a test-only oracle, and
  DECISIONS already records this as an open contract question. A native
  process cannot run `find_spec`. **Proposed:** drop the gate for `fetch` in
  Python first (and decide `recover` separately), with
  `test_missing_analysis_dependency_is_explicit_and_management_stays_available`
  updated. Keeping the gate in Python only would make the two entry points
  disagree on exit 3.
- **P2, JSON grammar.** `json.loads(bytes)` accepts input that serde_json
  rejects, verified locally on CPython: a UTF-8 BOM, UTF-16/32 auto-detection,
  `NaN`/`Infinity` tokens, `1e400` as `inf`, and lone surrogate escapes such as
  `"\ud800"`. Python then usually fails a later field check (for example
  `timeout_s`), where serde_json would fail as `schema`, so the reported
  `field` would differ. Nesting depth also differs (Python's recursion limit
  against serde_json's 128). **Proposed:** a shared grammar, RFC 8259 JSON in
  UTF-8 with no BOM, no non-finite tokens, no lone surrogates, bounded depth
  and duplicate keys rejected at every level, all reported as `schema`. Python
  enforces it before field checks. This narrows Python: a UTF-16 configuration
  that works today would fail with `InvalidConfig`.
- **P3, IP address grammar.** `load_job` checks addresses with
  `ipaddress.ip_address`. It accepts scoped IPv6 such as `fe80::1%en0` (checked
  locally), which `genewire_core::ip` (`str::parse::<IpAddr>`) then rejects in
  client construction as `InvalidQuery`, exit 1. An address Python rejects
  raises `ValueError` and becomes field `schema`, exit 2, not `destinations`.
  **Proposed:** the config step accepts exactly the core grammar, so a bad
  address is always `InvalidConfig`/`schema`, exit 2, in both. A corpus of
  address strings pins it.
- **P4, signals before handler installation.** Python installs its handlers
  only after `load_job`, so a signal during start-up, import or config loading
  behaves differently by signal. SIGINT raises `KeyboardInterrupt` and prints
  `{"error": "Cancelled", ...}` with exit 130. SIGTERM kills the process with no
  JSON. A native process can block both signals as its first action, so this
  window shrinks to almost nothing. **Proposed:** an explicit, documented
  divergence. The native entry point treats a signal received before the
  client exists as cancellation before admission: no network, no disk writes,
  `{"operation": "fetch", "ok": false, "error": "Cancelled"}` and exit
  128 + signal number. Differential tests exclude the pre-handler window.
- **P5, `memory.python_output_copy_bytes`.** It counts bytes copied into Python
  `bytes` objects by `NativeStream.read_chunk`; in a Python fetch it equals
  the delivered bytes. A native job makes no Python copy. **Proposed:** the
  native report keeps the field and reports 0, and the differential comparison
  states this one expected difference. See open question 5.
- **P6, non-UTF-8 credential values.** By reading the code (not tested), a
  token variable whose value is not valid UTF-8 reaches `secret.encode()` as a
  surrogate-escaped `str`. That raises `UnicodeEncodeError` and ends as
  `InternalFailure`, exit 1. **Proposed:** both report
  `InvalidConfig`/`control_token_env`, exit 2, like an empty or oversized
  value; Python changes first.

## Invocation and packaging (proposed)

- **A third native artifact.** A new binary target, `genewire-fetch`, in a new
  workspace crate `crates/genewire-fetch`. It depends on `genewire-core` and
  only on crates already in the locked graph (`serde_json`, `libc`). The in-tree
  backend, which today builds `genewire-bam-filter` before maturin, builds both
  binaries with the same forwarded `--locked`/`--offline`/`--target-dir`/
  `--target` arguments. `[tool.maturin] include` adds `genewire/genewire-fetch`
  (mode 0755) to the wheel, and the sdist excludes it, exactly as for the
  decoder ([RFC 0006 Launch](0006-native-bam-filter.md#launch-d031-m14-phase-b3)).
- **Location.** The executable lives in the installed package directory, beside
  `genewire-bam-filter`. It finds the decoder only as a sibling of its own
  resolved executable path: `std::env::current_exe()`, canonicalized, then the
  parent directory joined with `genewire-bam-filter`, checked with `lstat` as a
  regular file and `access(X_OK)`. It never consults `PATH` or the working
  directory, which mirrors `_decoder_path()`. A missing or unusable decoder is
  `ConsumerFailed` inside the gate, as in Python.
- **Command line.** `genewire-fetch --config PATH` (also `--config=PATH`).
  `--version` prints the same string as `importlib.metadata.version("genewire")`
  (today `0.3.0a1`, not Cargo's `0.3.0-alpha.1`), and `--help` prints fixed
  text. Anything else is an argument error ([J1](#j1-arguments)). argparse's
  prefix abbreviations (`--conf`) are not accepted. That difference only
  affects which strings are argument errors, and each entry point documents its
  own grammar.
- **No silent fallback.** The native entry point never starts Python, and
  `genewire fetch` never starts the native entry point. A configuration
  outside the native scope fails explicitly. Users choose the entry point, and
  each reports which one ran only through its documented behavior, not through
  a hidden switch.
- **Why not dispatch from the `genewire` console script.** A console script is
  a Python program. Dispatching from it would still pay interpreter start-up
  and exit (about 30 ms in the trace), so it is at most B6. A native binary
  named `genewire` that execs Python for other commands is listed under
  [alternatives](#alternatives).
- **Why not a PATH entry yet.** A wheel can install native files into `bin/`
  through its `.data/scripts` directory (maturin's `data` option). But
  `bin/` and `site-packages/genewire/` are not in a fixed relation across
  install schemes (venv, `--user`, `--target`, `--prefix`), so a `bin/` copy
  could not find its decoder without consulting the environment. See open
  question 2. Until that is settled, callers use the package path, as
  `tools/trace_job.py` already does for the decoder.

## Shared contract and drift control (proposed)

Two implementations of one job are a drift hazard. The proposal has four
parts:

1. **One written contract.** A new section of
   [`docs/cli.md`](../cli.md) (or a separate spec page) states the J items
   below: argument grammar, config grammar and field order, error categories,
   envelope keys and exit codes. Both implementations cite it.
2. **One case corpus.** A proposed `tests/fetch_contract/` directory of cases.
   Each case has a config template, environment, server script, optional
   filesystem setup and the expected envelope, exit code, files and requests.
   The Python implementation is checked against it first, before any native
   code exists, which pins today's behavior after P1–P6.
3. **A differential runner.** It runs both entry points on fresh copies of
   every case against the same synthetic loopback service
   ([below](#differential-test-plan)).
4. **Shared vocabulary checks.** A test asserts that the native category list,
   config field names, limits and exit codes equal the Python constants
   (`cli.ERRORS`, the `load_job` key sets and defaults). It obtains the native
   values from a `#[cfg(test)]` export compiled into the test build only, not
   from a flag on the product binary.

CI runs the corpus and the differential suite on Linux and macOS for every
change, not only for changes that touch the fetch path.

## Job contract to preserve

Every item is taken from the code on main at `cd50d96`. "Python" means the
current implementation; the native entry point must produce the same
observable result unless a P item says otherwise.

### J1. Arguments

- An argument error never echoes argv: `Parser.error` raises
  `ConfigError("arguments")`.
- Envelope `{"operation": "arguments", "ok": false, "error": "InvalidConfig",
  "field": "arguments"}`, exit 2.

### J2. Configuration file read

- The path is made absolute against the working directory. Its parent is
  resolved strictly (`resolve(strict=True)`); relative paths inside the config
  are taken against that resolved parent.
- Open with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, then `fstat` on the
  descriptor. It must be a regular file of at most 65,536 bytes with no group
  or other permission bits (`mode & 0o077 == 0`), owned by the effective uid,
  with exactly one link. Read at most 65,537 bytes; more fails. A failed check
  is `InvalidConfig` with field `configuration_file`. An error from the open
  itself is field `schema`: a missing file, a missing parent, or a final
  symlink refused by `O_NOFOLLOW` (`ELOOP`). A FIFO opens without blocking
  and then fails the regular-file check, so it is `configuration_file`.
- `additional_ca_file` uses the same read with the non-private rule: regular,
  at most 65,536 bytes, not group- or world-writable (`mode & 0o022 == 0`),
  owned by root or the effective uid, any link count. Failure is field
  `additional_ca_file`. An empty CA file passes this check, but the `Client`
  wrapper then rejects it as `InvalidQuery`, exit 1, with no report.

### J3. Configuration grammar and fields

- The JSON grammar is the one decided in P2. Duplicate keys fail at every
  level.
- Keys: required `version`, `service`, `destinations`, `object_id`,
  `reference`, `start`, `end`, `destination`. Optional: `workspace`,
  `expected_sha256`, `max_source_bytes`, `max_output_bytes`, `timeout_s`,
  `cleanup_timeout_s`, `timeout_ms`, `loopback_http_for_tests`,
  `control_token_env`, `additional_ca_file`, `source_manifest`,
  `source_version`. A non-object, a missing required key or an unknown key is
  field `schema`.
- **Check order matters**, because only the first failing field is reported:
  `version` (int 1, not bool) → text fields `service`, `object_id`,
  `reference`, `destination` → `query` (`object_id` not `.`/`..`, `reference`
  not `*`) → `query` (`start`, `end` ints in [0, 2³²−1], `start < end`) →
  `max_source_bytes`, `max_output_bytes` (int, 1..2⁶³−1), `timeout_ms` (int,
  1..86,400,000) → `timeout_s`, `cleanup_timeout_s` (int or float, in
  (0, 86400]) → `loopback_http_for_tests` (bool) → `control_token_env` (null
  or `[A-Z_][A-Z0-9_]{0,127}`) → `destinations` (object of 1–32 origins; each
  value has only `addresses`, a list of 1–16 strings, and an optional bool
  `allow_ticket_authorization`; invalid address per P3) → `destination` and
  `workspace` paths → `source_manifest`/`source_version` → `expected_sha256`
  (64 lowercase hex digits if present; optional for fetch, and never verified
  by fetch) → `additional_ca_file`.
- Text validity is `recovery._valid_text`: a non-empty string of at most 4,096
  UTF-8 bytes with no code point below 32 and none in 127–159.
- Booleans are not integers anywhere (`type(x) is int`).
- `-0` is the integer 0 wherever an integer is read (Python's `int("-0")`);
  `-0.0` is a float. So `"start": -0` is accepted as 0, and
  `"timeout_ms": -0` fails as `timeout_ms`, not as `schema`.
- Destination origins are checked in file order, each origin's checks
  completing before the next origin starts. The first failing origin decides
  the field (`destinations` or `schema`), not the first in sorted order.
- Nesting depth is bounded before or while parsing, and every over-deep
  outcome (the explicit bound, a parser recursion limit) is `schema`.
- Defaults: 1 GiB for both byte limits, `timeout_s` 600, `cleanup_timeout_s` 5,
  `timeout_ms` 600,000, loopback false, no token, no CA.

### J4. Paths

- `destination` and `workspace` follow `pathlib` semantics: an absolute value is
  kept, a relative one is joined to the resolved config parent. `pathlib`
  normalizes, so `out.bam/` becomes `out.bam`, `a//b` becomes `a/b` and `./a`
  becomes `a`; `..` is kept. The default workspace is
  `destination.with_name(name + ".job")`. A destination whose name is empty
  (for example `/`) raises `ValueError` there and is field `schema`.
- The workspace is validated but unused by fetch, and it is never created.

### J5. Credentials

- The token comes only from the environment variable named by
  `control_token_env`, read when the client is built (after the signal setup).
  An absent, empty or over-65,536-byte value is `InvalidConfig` with field
  `control_token_env`, exit 2, before any request. The envelope has no
  `signal_cleanup_complete` key, because the error leaves the signal block as
  an exception. A non-UTF-8 value follows P6.
- The token is sent only to the control origin. A data request carries an
  `Authorization` header only when the ticket supplies one and that
  destination sets `allow_ticket_authorization`; that check stays in the core.
  The token never appears on stdout or stderr, nor in the decoder's
  environment.

### J6. Client construction and open

- The client is built with `service`, the destinations, the token,
  `loopback_http_for_tests`, `timeout_ms` as the query timeout,
  **`max_source_bytes` as the transport result budget**, and the CA bytes.
- A construction or `open` failure is `{"operation": "fetch", "ok": false,
  "error": <category>}`, exit 1, with no report and no
  `signal_cleanup_complete`. A client close error raised while that exception
  propagates is dropped, as in `execute`.
- `open` sends no request. The first request is made by the first read.

### J7. Pre-network gates

These run in this order, before any request or disk write:

1. An `ImmutableBamObject` manifest gives `{"error": "Unsupported"}`, exit 1.
   This exists in Python today, after the whole J3 validation, including the
   manifest load. Natively (phase 1 scope), a configuration that passes every
   other J3 check but has a `source_manifest` or `source_version` key gets the
   same envelope at this point, and the manifest file is never opened.
2. The pysam gate, if P1 keeps it (exit 3 with `hint`).
3. `os.path.lexists(destination)`, which also catches a dangling symlink,
   gives `{"error": "DestinationExists"}`, exit 1. The destination is not
   touched.

These envelopes carry `signal_cleanup_complete`, because they are returned
from inside the signal block.

### J8. Signals and cancellation

- SIGINT and SIGTERM request cooperative cancellation of one shared token. The
  first signal is recorded; later ones are ignored, with no forced kill on a
  second Ctrl-C.
- Cancellation must wake a read blocked in the native transport. Python does
  this with a wakeup file descriptor and a dispatcher thread that calls
  `token.cancel()`, which calls `stream.cancel()`. Signal context never takes
  the token's publication lock or a native lock.
- Publication already admitted under the token (`token._commit` around
  `os.link`) is not rolled back. A signal after the link still returns exit 0
  with `output_committed: true`.
- If the report's error is `Cancelled`, the exit code is 128 plus the first
  received signal (130 or 143). Any other error after a signal is exit 1.
- `signal_cleanup_complete` is true only if the signal machinery stopped
  within 1 s (the dispatcher join). If it is false, `ok` becomes false and the
  exit code becomes 1, overriding 128 + n.
- Native requirement (proposed): block SIGINT and SIGTERM in the main thread
  before any other thread exists (`genewire_core::Client::new` starts runtime
  threads), receive them on one dedicated thread, and unblock them and reset
  dispositions in the decoder child before `exec`. Otherwise a decoder that
  inherits a blocked SIGTERM would ignore the supervisor's TERM and change the
  reported `exit_code` from −15 to −9.

### J9. Decoder launch and supervision

From `filter_bam` and `_supervise`:

- The region is re-checked against the stream's region. The supervisor is
  POSIX-only. Timeouts must be finite and in (0, 86400];
  `max_output_bytes` must be in 1..2⁶³−1.
- The deadline `timeout_s` starts when supervision starts, after client
  construction and `open`.
- `target.exists()` (which follows symlinks) is re-checked inside the gate;
  true is `ConsumerFailed`.
- The decoder path is resolved inside the gate, so a missing decoder still
  cancels and closes the stream and produces a normal report.
- argv is `[decoder, reference, start, end, "1"]`, with one decoder thread.
- The environment is exactly `PATH=os.defpath` (`/bin:/usr/bin`),
  `PYTHONNOUSERSITE=1`, `LC_ALL=C`, `LANG=C`. The child starts a new session
  (`start_new_session=True`, so `setsid`: new session and process group), has
  only its three pipes open (`close_fds=True`), and has SIGPIPE restored to its
  default (`restore_signals=True`). The native entry point must match these:
  a new session, not only a process group.
- Relay: network input in 65,536-byte `read_chunk` calls. At EOF,
  `stream.finish()` runs **before** the decoder's stdin is closed, so a late
  transport failure is never hidden by a successful child. Output is written to
  the staging file and counted; more than `max_output_bytes` is `ResourceLimit`.
  stderr is read, counted and discarded; more than 65,536 bytes is
  `ResourceLimit`. A child that exits before input is closed is
  `ConsumerFailed`.
- After all pipes reach EOF, the supervisor waits for exit while staying
  responsive to cancellation and the deadline. A non-zero status, or input
  not closed, is `ConsumerFailed`.
- Errors map as follows: a GeneWire category stays itself; a subprocess
  timeout is `DeadlineExceeded`; `OSError`/`ValueError` are `ConsumerFailed`;
  anything else is `InternalFailure` after cleanup.

### J10. Cleanup

In this order, always:

1. Stop the relay. On error, `stream.cancel()`.
2. Send SIGTERM to the decoder's process group even after success, wait up to
   `cleanup_timeout_s / 2`, then SIGKILL and wait again. `ESRCH` is ignored.
   Any other signal error makes cleanup incomplete but does not stop the
   remaining steps.
3. Cleanup is complete only if the child was reaped and every pipe closed.
4. Join the input pump within `cleanup_timeout_s`.
5. `stream.close()`; cleanup also needs the transport's `cleanup_complete`.
6. Flush and close the staging file. A flush or close failure is
   `ConsumerFailed`; a close failure also makes cleanup incomplete.
7. Publish (J11) only if there is no error and cleanup is complete.
8. Unlink the staging file; a failure makes cleanup incomplete.
9. If cleanup is incomplete and there is no other error, the error is
   `CleanupTimeout`.

After the analysis report, `client.close()` runs. A failure adds
`client_cleanup_error` and makes `ok` false.

### J11. Staging and publication

- The staging file is created with `mkstemp` in the destination's parent
  directory: name `.genewire-XXXXXXXX.partial` (eight characters from
  `[a-z0-9_]`), `O_CREAT | O_EXCL`, mode 0600. The published file therefore
  has mode 0600. A missing parent is `ConsumerFailed` with the stream
  cancelled.
- Publication is `os.link(stage, target)` inside the token's commit lock: a
  no-overwrite hard link, refused if the token is already cancelled. `EEXIST`
  is `ConsumerFailed`. The stage is then unlinked.
- **No `fsync`** of the output or the directory on the fetch path (unlike
  `recover`), and the report makes no sync claim. The native entry point must
  not add one silently. That would change timing and comparability, not
  correctness.

### J12. Report envelope and sanitization

- Exactly one line on stdout: `json.dumps(result, sort_keys=True)` with the
  default separators (`", "`, `": "`) and `ensure_ascii=True`, then a newline.
  Nothing on stderr. The decoder's stderr is discarded, and its panic hook is
  silent.
- Report envelope: `operation`, `ok`, `report` and `signal_cleanup_complete`,
  plus `client_cleanup_error` when present. `report` is
  `asdict(AnalysisReport)`:
  - top level: `state` (`AnalysisComplete` or `Failed`), `error`,
    `exit_code`, `output_bytes`, `output_committed`, `cleanup_complete` and
    `policy` (`MappedReadOverlapBam`);
  - `exit_code` is the child's status, negative for a signal (−9, −15), or
    null if no child started;
  - `transport` holds the core report fields, with the three Python constants
    `output_kind: "UpstreamRegionalResponse"`,
    `source_consistency: "Unverified"` and `integrity: "TransportOnly"`, and a
    nested `memory` object (P5).
- Error envelopes have `operation`, `ok: false` and `error`, plus `field` for
  `InvalidConfig` and `hint` for `MissingAnalysisDependency`.
  `signal_cleanup_complete` is present exactly when the result was produced
  inside the signal block (J5–J7).
- Category vocabulary: the Rust core categories plus `ConsumerFailed`,
  `StorageFailure`, `IntegrityFailed`, `DestinationExists` and the checkpoint
  categories. An unknown category becomes `InternalFailure`. A top-level OS
  error is `StorageFailure`, exit 1.
- No URL, origin, object id, reference, coordinate, path, token or record
  content appears in any output.
- A failed stdout write (for example a closed pipe) is exit 1. Python also
  prints a traceback to stderr there; the native entry point stays silent. This
  is a documented difference. (Phase 2 observed exit 120 for Python; see
  [Phase 2 deviations](#phase-2-deviations).)

### J13. Exit codes

| Code | When |
| --- | --- |
| 0 | `ok` true, including accepted publication after a late signal |
| 1 | operation, storage, admission or cleanup failure; `Unsupported`; `DestinationExists`; category errors without a report |
| 2 | `InvalidConfig` (arguments, configuration, missing or invalid credential) |
| 3 | `MissingAnalysisDependency`, only if P1 keeps the gate |
| 128 + n | report error `Cancelled` after signal n, with signal cleanup complete |

## Decoder isolation: keep the separate process (recommendation)

**Recommendation:** the native entry point keeps `genewire-bam-filter` as a
separate supervised child, launched exactly as today. Only the supervisor
moves from Python to Rust.

What the child boundary gives today, and what an in-process decoder would lose:

- **Memory separation from credentials and state.** The decoder parses
  untrusted BAM through libdeflate, which is C code. In a separate process, a
  memory-safety fault cannot read the control token from the supervisor's
  memory, and it cannot corrupt the transport, the report or the
  publication decision. The child has no token in its environment and no
  inherited sockets. This is defense in depth, not a sandbox. The
  [operational contract](../spec/bam-operational-contract.md) states that a
  sandbox against a parser exploit, and protection from same-user processes,
  are not established.
- **Hard termination.** Deadline and cancellation can end a stuck decoder with
  a process-group TERM and KILL, and the supervisor can still unlink staging,
  report cleanup and exit with a status. A decoder thread in the same process
  cannot be stopped from outside. A hang there would need process exit, which
  loses the cleanup report and leaves staging behind.
- **Failure containment.** A panic or abort in the child is only a non-zero
  status with empty stderr. In-process, a panic would need `catch_unwind`, and
  an abort or a C fault would end the whole job without a report.
- **Qualified bytes.** The decoder artifact is already qualified: exact wheel
  bytes, the RFC 0006/0007 truth suites and the v3 component study. Reusing
  it unchanged keeps B7 to the launcher. The differential suite can then
  require byte-identical output files.

**The cost is small and already known:** about 2.2 ms for staging and spawn,
and at most 3.8 ms of exec, start-up and exit (the decoder's empty-input
floor), from the same trace. The relay residual of at most ~9 ms belongs to
C-3. An in-process decoder could save at most these few milliseconds, below
the 20% bar in every shaped cell, at the cost of all four properties.
Revisit only with C-3 evidence.

## Native design sketch (proposed, not binding)

- **Threads.** The main thread blocks the signals and parses the config. It
  then starts the signal thread, builds the core client, opens the stream and
  runs the supervisor loop: `poll` on the decoder's stdout and stderr, with
  a bounded tick for the deadline and cancellation checks. A pump thread
  calls `Stream::read_chunk(65536)`, which is the blocking core API used by
  the binding, and hands chunks to the writer. A one-slot handoff like
  Python's queue keeps memory bounded. Whether the pump writes stdin directly
  is an implementation choice, but the J9 ordering (`finish()` before closing
  stdin, child exit before input close means `ConsumerFailed`) is fixed.
- **Spawn.** `std::process::Command` with an explicit cleared environment, the
  four variables, piped stdio and a new session. The child's signal mask and
  dispositions are reset (J8). The supervisor keeps SIGPIPE ignored, so a
  write to a dead child returns `EPIPE`.
- **`unsafe` inventory.** Only `libc` calls with no safe std equivalent:
  `pthread_sigmask`/`sigwait` (or a self-pipe handler), `killpg`, `setsid` or
  the spawn attribute, and `access`. Each needs a `SAFETY` comment, and
  [T10](../spec/security-model.md) lists them as it lists the RFC 0004 blocks.
- **Duplicate keys.** serde_json's `Value` keeps the last duplicate silently.
  Parsing needs a custom visitor that rejects duplicates at every level.
- **No new dependency.** If one becomes necessary (for example for signals), it
  goes through the existing pin and advisory review.

## Differential test plan

Proposed `tests/test_fetch_differential.py`, using the synthetic loopback
service from `test_python_stream`:

- **Execution.** For each case, two fresh copies of the case directory. Run
  `python -m genewire fetch --config job.json` and the installed
  `genewire-fetch --config job.json` against fresh service instances with the
  same script.
- **Compared:**
  - exit code;
  - stdout, byte for byte, after replacing only the P5 field (Python: the
    delivered bytes; native: 0);
  - stderr empty in both;
  - destination present or absent, its bytes (the same decoder gives
    identical output) and mode 0600;
  - no `.genewire-*.partial` left behind, and no workspace;
  - the service log: request count, paths, and the `Authorization` header only
    on the ticket request.
- **Allowed differences:** only those named in P4, P5, J7 (manifest keys in
  phase 1) and J12 (stdout write failure). The runner also asserts each of
  them, so that it fails if one
  disappears or grows.
- **Case families:**
  1. Argument errors.
  2. Every `test_bad_configurations_fail_without_network_or_workspace` variant,
     run for `fetch`, plus generated boundaries for every J3 field: type,
     minimum − 1, minimum, maximum, maximum + 1, bool for int, float for int.
  3. The P2 grammar cases and the P3 address corpus.
  4. File faults: too large, duplicate key, mode, symlink, hardlink, FIFO,
     directory, missing file, missing parent.
  5. J4 path forms.
  6. Destination exists: file, dangling symlink, directory.
  7. Immutable manifest, and (native) any manifest key.
  8. Missing, empty, oversized and non-UTF-8 token.
  9. Empty CA file.
  10. Transport failures: ticket 403, malformed ticket, truncated body, 200
      for a range, `timeout_ms` exceeded, result budget exceeded.
  11. Decoder failures: invalid BAM, mislabeled SAM and CRAM, output budget.
  12. Success for the Q1–Q5 regions.
  13. The signal cases below.
- **Fault injection.** Some Python checks patch `os.link`, `os.killpg`,
  `os.fdopen` or `subprocess.Popen`, or pass a misbehaving child command to
  `_supervise`. Native equivalents need seams: a cargo feature (proposed name
  `fault-injection`) compiled only into a separate test build. It allows a
  decoder override and failure hooks for link, killpg, write and close. The
  packaged product binary is built without it, and the package check fails if
  the hook marker string is present (open question 7).

## Failure-path checks required before acceptance

Each row maps an existing Python check to a required native check. Rows marked
**(new)** have no Python counterpart today. Each is also added to the Python
suite, so both paths are covered.

| ID | Existing Python check (file: test) | Native check |
| --- | --- | --- |
| F01 | cli: `test_fetch_uses_environment_credentials_and_sanitizes_report` | Bearer token only on the ticket; no secret, origin, reference or path on stdout or stderr; no workspace |
| F02 | cli: `test_bad_configurations_fail_without_network_or_workspace` (runs `recover`) | Same variants with fetch: exit 2, same `field`, no request, no echo |
| F03 | cli: `test_config_file_limits_duplicates_permissions_links_and_fifo_fail_closed` | Same faults, plus directory and missing-parent cases |
| F04 | cli: `test_missing_digest_is_allowed_only_for_fetch_and_existing_destination_is_preserved` | Missing digest accepted; dangling-symlink destination preserved, no request |
| F05 | cli: `test_decoder_failure_and_missing_token_do_not_publish_or_leak` | Invalid BAM is `ConsumerFailed` with nothing published; missing token is exit 2 with no request |
| F06 | cli: `test_sigint_and_sigterm_interrupt_native_wait_and_allow_fresh_recovery` (runs `recover`) | **(new for fetch)** SIGINT/SIGTERM during a blocked data read: exit 130/143, report `Cancelled`, no output, no staging, decoder reaped |
| F07 | cli: `test_signal_inside_publication_does_not_deadlock_or_retract_accepted_output` | Signal injected right after the link: exit 0, `output_committed` true |
| F08 | cli: `test_invalid_arguments_are_sanitized_and_demo_is_reproducible` | Unknown argument not echoed, exit 2, `operation: "arguments"` |
| F09 | cli: `test_signal_context_restores_handlers_and_closes_fds_on_exception` | Signal thread joined; `signal_cleanup_complete` reported; decoder inherits only fds 0–2 **(new)** |
| F10 | manifests: `test_batch_output_cannot_overlap_manifest_and_immutable_fetch_is_explicitly_unsupported` | Immutable manifest (and any manifest key, natively) is `Unsupported` with no request and no workspace |
| F11 | analysis: `test_decoder_does_not_inherit_caller_credentials_or_python_injection` | Decoder environment is exactly the four variables; empty signal mask, default SIGTERM/SIGPIPE, new session **(new)** |
| F12 | analysis: `test_full_decode_overlap_filter_and_staged_commit_for_q1_to_q5` | Q1–Q5 published with bytes identical to the Python run |
| F13 | analysis: `test_mislabeled_sam_and_cram_do_not_expand_the_bam_adapter`, `test_decoder_failure_does_not_promote_invalid_bam`, `test_decoder_nonzero_exit_and_malformed_input_fail_closed` | `ConsumerFailed`, nothing published |
| F14 | analysis: `test_child_success_cannot_hide_late_transport_failure` | Transport failure after decoder success fails the job |
| F15 | analysis: `test_early_exit_nonzero_and_broken_input_do_not_promote_output`, `test_decoder_failure_preserves_an_already_complete_transport` | Early exit is `ConsumerFailed`; `exit_code` 7 reported; transport stays complete |
| F16 | analysis: `test_abrupt_decoder_kill_cancels_transport_and_removes_staging` | `exit_code` −9, transport `Cancelled`, staging removed |
| F17 | analysis: `test_interrupting_the_supervisor_reaps_child_and_closes_the_native_stream` | Signal to the supervisor mid-stream: child reaped, stream closed |
| F18 | analysis: `test_stalled_process_is_killed_and_a_blocked_native_read_is_cancelled`, `test_deadline_terminates_a_blocked_native_decoder` | `DeadlineExceeded` within the bound; cleanup complete |
| F19 | analysis: `test_stdout_and_stderr_have_finite_budgets` | `ResourceLimit` for each pipe; nothing published |
| F20 | analysis: `test_denied_group_signals_report_incomplete_cleanup_and_remove_staging` | Injected `killpg` failure: cleanup incomplete, `CleanupTimeout` or `DeadlineExceeded`, staging removed |
| F21 | analysis: `test_process_ignoring_termination_is_killed_under_the_cleanup_budget` | `exit_code` −9 within the cleanup budget |
| F22 | analysis: `test_existing_destination_and_start_failure_preserve_files` | Destination created after the gate, or spawn failure: existing file intact, `ConsumerFailed` |
| F23 | analysis: `test_flush_and_close_errors_still_remove_provisional_output` | Injected write/close failure: `ConsumerFailed`, staging removed |
| F24 | analysis: `test_missing_or_unusable_decoder_fails_closed_without_fallback`, `test_copied_package_directory_decoder_is_used`, `test_product_execs_the_packaged_decoder_without_python` | Missing, non-executable, symlinked or directory decoder fails closed; a copied package directory uses its own sibling; no Python process starts in the job tree |
| F25 | analysis: `test_cancellation_terminates_a_blocked_native_decoder`; cancellation: `test_child_that_closes_pipes_but_stays_alive_can_still_be_cancelled` | Cancellation ends a blocked or lingering decoder |
| F26 | cancellation: `test_precancelled_job_does_not_touch_disk_or_network`, `test_precancelled_direct_filter_closes_native_stream_without_output` | Signal before the client exists (P4): no request, no file, `Cancelled` |
| F27 | cancellation: `test_cancellation_interrupts_blocked_native_data_read_then_restarts_cleanly` | Signal during a blocked ticket read and during a data read; a fresh run then succeeds |
| F28 | cancellation: `test_cancelled_job_preserves_incomplete_supervisor_cleanup_status`, `test_cancellation_after_publication_does_not_retract_valid_output` | Cancelled job keeps incomplete cleanup status; late cancel keeps output |
| F29 | **(new)** | Second signal ignored; `signal_cleanup_complete` false gives exit 1 (injected) |
| F30 | **(new)** | `--version` equals the installed package metadata version |
| F31 | release tools: `tests/test_release_tools.py` decoder entry checks; `tools/check_package.py` | Wheel entry `genewire/genewire-fetch`: regular 0755 native file for the platform tag; glibc symbols within the manylinux tag; absent from the sdist; installed copy runs one loopback fetch; no fault-injection marker |

The Rust crate also needs unit tests for the config visitor, the field order
and the envelope serializer (sorted keys, ASCII escaping, separators).

## Measurement plan

- **Gate.** One D031 per-change envelope run: the C2 per-change matrix of
  [amendment A1](../benchmarks/bam-envelope.md#adopted-matrix), 2 sizes × 4 links
  × 6 clients × 12 rounds per runner, under A2 and the inherited 20% rule.
  - **Candidate client:** the native entry point from the candidate wheel.
  - **Comparator:** the last accepted candidate's `genewire fetch`, as the
    sixth client. Today that is C-2 at `8d44524`; if B6 is accepted first, it
    is B6.
  - **Harness change:** the envelope gets a client-argv amendment declared
    before any run. The candidate client's outputs pass the same record and
    digest checks.
  - **Labels:** elapsed is primary. CPU and RSS are secondary, with cost
    labels shown beside any benefit.
  - **Decision:** without a 20% benefit, B7 is rejected and recorded, and the
    branch is not merged, as with C-5. A broken J item reverts it regardless of
    speed. Every cell and loss is retained.
- **Expected ceiling (estimate, not a result).** On the trace laptop at
  100,000 records, the CPython-only segments are 79.6 ms of 100.9 ms. The
  native entry point still pays its own exec, dynamic loading and exit.
  - **Native floor:** unmeasured. The only native floor on record is the
    smaller decoder's 3.8 ms on empty input.
  - **Laptop arithmetic:** with an assumed 3–8 ms floor, the job would fall to
    about 24–29 ms at 100,000 records (about 0.24–0.29 of the trace) and to
    about 131–136 ms at 1,000,000 (about 0.63–0.66).
  - **If B6 lands first:** whatever B6 removes from import comes off B7's
    increment.
  - **Hosted runners:** interpreter costs on the hosted runners were never
    measured, so per-cell ratios cannot be predicted from the laptop.
- **What a fixed saving needs.** A fixed start-up saving S reaches the 0.8
  bar in a cell of median T only if S ≥ 0.2 T. From the
  [C-2 medians](../benchmarks/bam-envelope-c2-results.md):

  | Runner | Cell | C-2 median T | S needed |
  | --- | --- | ---: | ---: |
  | ubuntu | L0, 100k | 91 ms | 18 ms |
  | ubuntu | L0, 1M | 221 ms | 44 ms |
  | ubuntu | R20-100, 100k | 320 ms | 64 ms |
  | ubuntu | R80-25, 100k | 1,065 ms | 213 ms |
  | ubuntu | R200-100, 100k | 1,367 ms | 273 ms |
  | macOS | L0, 100k | 180 ms | 36 ms |
  | macOS | R20-100, 100k | 403 ms | 81 ms |

  So a benefit label is plausible only in L0 cells, and perhaps in R20-100 at
  100,000 records. The other shaped cells are bound by transfer and round
  trips, which B7 does not touch. B7 does not advance C2 against samtools in
  shaped cells, and this RFC claims no such effect.
- **Optional diagnostic.** An informal retrace with an adapted
  `tools/trace_job.py`. Its stamps are Python wrappers around the supervisor,
  so a native process could be timed only from outside, or with stamps
  compiled into a separate diagnostic build. It explains a result; it does
  not decide one.

## Risks

- **Drift.** Two implementations of one contract can diverge in ways the
  corpus does not cover. The corpus is only as good as its cases, and every
  later fetch change must be made, and reviewed, twice.
- **Narrowing Python.** P2 and P3 change what `genewire fetch` accepts. A user
  config that works today (UTF-16, scoped IPv6) would fail. This needs a
  recorded decision and a changelog entry.
- **New native attack surface.** Config parsing, signal handling, process spawn
  and file operations move into new Rust code with new `unsafe` blocks. It
  needs its own review before acceptance, like the C-2 review.
- **Signals in a multi-threaded process.** If any thread starts before the mask
  is set, a signal can land on a runtime thread. A mask leaked into the child
  changes decoder termination. F09, F11 and F29 target this.
- **Packaging.** A third binary statically links the transport, TLS and
  crypto, so wheel size and build time grow (unmeasured). maturin's audit
  covers only the extension, so the glibc check must cover the new binary.
- **Uncertain benefit.** The saving is fixed per job. It may fail the 20% rule
  everywhere except L0, and how L0 cells weigh in per-change acceptance
  follows the protocol as already applied in the C-1/C-2 runs, which this RFC
  does not change.
- **User confusion.** Two fetch commands with slightly different argument
  grammar, P4 behavior and location need clear documentation.

## Alternatives

- **B6 import trimming alone.**
  - **For:** one implementation, no new contract surface, already ordered
    first.
  - **Against:** its ceiling is the ~49 ms of import above the bare
    interpreter. The ~23 ms interpreter floor, the ~5 ms parser and the ~7 ms
    exit stay, and some imports cannot be deferred (`json`, `argparse`, the
    extension).
  - **Verdict:** proceed regardless. B7 is measured against B6 if B6 is
    accepted.
- **Persistent daemon.** A long-lived Python or native process serves fetch
  requests over a local socket.
  - **For:** amortizes start-up across jobs.
  - **Against:** it keeps credentials and genomic state in a long-lived
    process, contrary to the "no default persistence" posture of the
    [security model](../spec/security-model.md). It needs local client
    authentication, socket permissions, a lifecycle owner, cancellation and
    cleanup reports across IPC, and multi-job isolation. The client side still
    needs a launcher, which is a native process anyway (half of B7) or Python
    (no saving). The envelope measures fresh processes, so excluding daemon
    start would not be a fair comparison.
  - **Verdict:** rejected for M14.
- **Embedding or freezing CPython** (a frozen application, a vendored
  interpreter, `-I -S` launch flags).
  - **For:** keeps one Python implementation.
  - **Against:** interpreter initialization and exit still run, and freezing
    reduces only module loading. A vendored CPython adds security updates,
    license notices and platform builds. Console-script shebangs cannot carry
    custom flags. Homebrew's `sitecustomize` (~4.5 ms under `-X importtime`)
    is host-specific and not ours to remove.
  - **Verdict:** not proposed. A `-I -S` timing could be recorded as a
    diagnostic.
- **A native `genewire` front binary** that handles `fetch` and execs Python
  for every other command.
  - **For:** one command name.
  - **Against:** it changes how the installed `genewire` command works, adds an
    exec hop to every other command, and still has the PATH and decoder-lookup
    problem. `python -m genewire` would remain Python.
  - **Verdict:** deferred (open question 2).
- **Decoder in-process.** Rejected [above](#decoder-isolation-keep-the-separate-process-recommendation).

## Open questions

1. **P1:** drop the pysam gate for `fetch` (and `recover`) in Python first?
2. **Invocation:** is the package-directory executable enough, or should the
   wheel also install a PATH entry (`.data/scripts`) or a native `genewire`
   front binary? Either needs a decoder lookup that does not consult the
   environment.
3. **Manifest fetch:** keep `HtsgetBamRegional` manifest fetch out of phase 1
   (`Unsupported` natively), or include it with a native `urlsplit`-compatible
   validator, SHA-256 and a manifest corpus?
4. **P2/P3:** narrow Python to the shared JSON and address grammar (proposed),
   or emulate Python's grammar natively?
5. **P5:** native `python_output_copy_bytes` reported as 0 (proposed), or
   renamed or redefined in a versioned report?
6. **Measurement:** confirm that the comparator is the last accepted candidate
   at run time, and how L0 cells weigh in B7's per-change decision.
7. **Fault injection:** is a cargo feature in a separate test build acceptable,
   and is a marker-string check enough to prove the product binary lacks it?
8. **Long term:** if B7 is accepted, does `genewire fetch` stay a supported
   second implementation indefinitely, or is it later documented as the
   portable path, with the native entry point as the product fetch for
   claims?
9. **Name:** `genewire-fetch` is a placeholder.

## Phase 2 deviations

Where the implementation differs from the text above, it follows Python as
closely as possible. Each item is pinned by a test.

- **J12 stdout failure status: 120, not 1.** The RFC said Python exits 1. In
  fact Python buffers the one-line envelope for a pipe or file, `print`
  succeeds, and the flush at interpreter exit fails. CPython then prints
  `Exception ignored while flushing sys.stdout: BrokenPipeError` and exits
  120 (observed with a closed pipe). Python exits 1 only if the write itself
  fails earlier, for example on a line-buffered terminal. The native entry
  point exits 120 and writes nothing to stderr. The silence remains the
  documented difference. Test: `test_stdout_write_failure`.
- **Repeated `--config`: the last value wins.** J1 left this open. argparse
  keeps the last value, and so does the native grammar. Corpus:
  `arguments.repeated-config-*`.
- **JSON parser.** Instead of serde_json with a custom visitor, the crate has
  its own strict RFC 8259 parser (`src/json.rs`, no new crate). It keeps
  members in file order (J3 origin order), bounds depth while parsing
  (every outcome is `schema`), rejects duplicates at every level and reads
  `-0` and `-0.0` as Python's `_finite_int` does. serde_json would sort keys
  (default `Map`) and parse `-0` as a float.
- **Wider `unsafe` inventory.** Besides the calls named in the design sketch,
  the crate needs `sigaction` and an errno-preserving `write` for the
  self-pipe handler, saving and restoring the previous dispositions and mask,
  `sigpending`/`sigwait` (macOS) or a zero-timeout `sigtimedwait` (Linux) for
  P4 (below), `fcntl`, `poll`, `geteuid` and `close` (to observe close errors
  on the staging file). All are in `src/sys.rs`, each with a `SAFETY`
  comment, and [T10](../spec/security-model.md) lists them.
- **P4 on macOS and Linux.** A signal that arrives while every thread blocks
  it (before exec, or before the signal thread unblocks) stays pending on
  macOS's main thread instead of moving to the thread that later unblocks
  it. The main thread therefore takes such signals once the signal thread is
  ready. On macOS, `sigpending` reports only the calling thread's set, so the
  following `sigwait` returns at once. On Linux, `sigpending` also reports
  process-wide signals that the signal thread may take first, so a blocking
  `sigwait` could wait forever (found in review); Linux uses
  `sigtimedwait` with a zero timeout, which never blocks and takes only a
  signal still pending (for example one sent to the main thread before
  exec). The P4 behavior is the same on both. Tests:
  `test_signal_before_admission` and the Rust test
  `a_signal_at_any_moment_of_start_up_never_hangs` (300 signals at start-up
  offsets from 0 to 2 ms, each bounded).
- **Signal state after the job.** As Python's signal context does on exit,
  the previous SIGINT/SIGTERM dispositions and the caller's mask are
  restored before the envelope is written, so a signal during a blocked
  stdout write takes its normal effect. Rust test:
  `a_blocked_envelope_write_stays_interruptible`. The decoder child calls
  `setsid` before it opens its mask.
- **Panic in supervision.** A Rust panic inside supervision or in the input
  pump is caught. The whole J10 cleanup still runs (group signals, reap,
  pump join, stream close, staging removal, no publication), as Python's
  `finally` does for any exception, and the result is the bare
  `{"operation": "fetch", "ok": false, "error": "InternalFailure"}`, exit 1,
  that Python prints for an unexpected exception. A panicked pump ends the
  relay at once instead of at `timeout_s`. If the signal machinery is
  dropped during an unwind, it still stops and restores the dispositions.
  Test: `test_native_panic_in_supervision_still_cleans_up` (fault build).
- **Default workspace.** When `workspace` is absent, the default
  `destination.job` path is checked like a given one (at most 4096 bytes,
  no control characters, valid UTF-8): field `workspace`, as in Python.
  Corpus: `fields.default-workspace-*`; Rust test for a non-UTF-8 parent.
- **glibc symbol versions.** std's `Command::spawn` links its `posix_spawn`
  path, whose weak references to `pidfd_spawnp` and `pidfd_getpid` carry a
  hard `GLIBC_2.39` version need when linked on glibc 2.39 (the Linux CI
  runner). That exceeded the wheel's `manylinux_2_38` tag and would stop the
  binary from loading on an older glibc. `genewire-fetch` never reaches
  that path (its `pre_exec` closure selects fork/exec, and pidfds need the
  unstable `create_pidfd`), so `build.rs` defines both symbols as address 0
  for the Linux executable: the null weak symbol std already handles on any
  glibc older than 2.39. Checked with `objdump -T` and `check_package.py`'s
  wheel-entry check on an Ubuntu 24.04 x86_64 build.
- **Decoder environment order.** The decoder receives the same four
  variables in sorted order (std's `Command`); Python passes them in
  insertion order. The set is the contract, and no decoder depends on order.
  Test: the probe check compares the sorted set.
- **Pipe close errors.** The decoder's pipes are closed by dropping std's
  handles, which does not report a `close(2)` error; Python would count an
  `OSError` there as incomplete cleanup. On a pipe, `close(2)` fails only
  with `EBADF` or `EINTR`, which neither entry point can provoke in a test.
  The staging file's close error is observed, as J10 step 6 requires.
- **Stage path.** `tempfile.mkstemp` returns `os.path.abspath` of the staging
  path, which normalizes it; the native entry point applies the same
  `normpath` before linking, so `..` components resolve the same way.

One shared behavior is a risk, not a deviation. Both entry points treat any
`killpg` error other than `ESRCH` as incomplete cleanup (J10 step 2). On
macOS, `killpg` on a process group whose members are all zombies returns
`EPERM`. A decoder that exits by itself and is not reaped before cleanup, or
leaves zombie children, can therefore report `CleanupTimeout` on macOS in both
entry points. The real decoder is reaped before cleanup on the success path,
so the corpus decoders that test budgets stay alive instead of exiting.
Unchanged from Python.

Two more known limits are shared with Python and deliberately unchanged:

- **Group signals after reaping.** J10 step 2 signals the decoder's process
  group even after the decoder was reaped on the success path. If every
  member has exited, the group id can in principle be reused by an
  unrelated session before the signal is sent, which would signal that
  group. Both entry points behave the same.
- **`..` after a symlink in the destination.** The staging file is created
  in the destination's lexical parent, which the kernel resolves through any
  symlink, while the staging path used for linking and unlinking is
  normalized lexically (`os.path.abspath`, mirrored natively). A destination
  such as `link/../out.bam`, where `link` is a symlink, can therefore leave
  the staging file behind and fail. Both entry points behave the same.

## Acceptance

Before implementation:

- the open questions answered and recorded in DECISIONS;
- P1–P6 landed in Python with their tests;
- the corpus checked against Python alone.

Then:

- the native crate, packaging and F01–F31 passing locally and in Linux/macOS
  CI;
- a security review of the new native code;
- the per-change envelope run decides, under the unchanged 20% rule, with
  every cell retained.

This RFC does not specify native recovery, a daemon, a new configuration or
report version, CRAM, beta or production behavior.
