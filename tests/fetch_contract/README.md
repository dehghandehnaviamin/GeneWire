# Shared fetch contract corpus

Declarative cases for the `fetch --config PATH` job contract of
[RFC 0009](../../docs/rfcs/0009-native-fetch-entry-point.md) (J1–J13 and the
P1–P6 alignment). Every case runs against the Python entry point and, when
`GENEWIRE_FETCH_UNDER_TEST` names it, against the native `genewire-fetch`
(RFC 0009 phase 2).

## Running

The runner is [`tests/test_fetch_contract.py`](../test_fetch_contract.py) and is
part of the normal suite:

```bash
.venv/bin/python -m unittest discover -s tests
GENEWIRE_FETCH_UNDER_TEST=python/genewire/genewire-fetch \
  .venv/bin/python -m unittest tests.test_fetch_contract
```

By default every case runs as `python -m genewire fetch <argv>`. When
`GENEWIRE_FETCH_UNDER_TEST` names an executable, every case also runs as
`<executable> <argv>`. Each run is checked against its own expectations, and
then the two runs are compared: exit code, stdout bytes after the
normalization below, and the published destination's bytes and mode. Cases
that declare a documented difference skip the comparison, but each side must
still meet its own expectation, so the runner fails if a documented
difference disappears or changes.

## Layout

| Path | Contents | Cases |
| --- | --- | ---: |
| `addresses.json` | P3 address corpus: strings the core `IpAddr` grammar accepts or rejects. The runner turns each into a case. | 65 |
| `cases/arguments.json` | J1 argument grammar, repeated `--config`, `--help`, `--version` | 11 |
| `cases/config_file.json` | J2 configuration-file and CA-file reads: size, mode, link, FIFO, directory, missing file or parent | 25 |
| `cases/grammar.json` | P2 JSON grammar: encodings and BOM, non-finite numbers, surrogates, invalid UTF-8, depth, duplicates | 34 |
| `cases/fields.json` | J3 field checks, boundaries, check order, `-0`, destination file order and the default workspace | 124 |
| `cases/paths.json` | J4 `pathlib` destination forms; the workspace is never created | 6 |
| `cases/credentials.json` | J5/P6 token variable: absent, empty, oversized, non-UTF-8, gate order | 7 |
| `cases/gates.json` | J7 destination-exists and manifest gates | 7 |
| `cases/scenarios.json` | Runs against the runner's loopback service with a synthetic BAM: success with and without a token, invalid BAM | 3 |
| `cases/decoder.json` | J9/J10 decoder launch, supervision and cleanup: copied package with the real decoder; missing, non-executable, symlinked or directory decoder; spawn failure; destination created after the gate; early and late non-zero exit; abrupt kill; deadline; stdout and stderr budgets; a decoder that ignores TERM; late transport failure after decoder success; mislabeled SAM and CRAM | 17 |
| `cases/transport.json` | RFC case family 10 from a scripted service: ticket 403, malformed ticket, truncated body, 200 for a range, `timeout_ms` exceeded, result budget exceeded | 6 |

That is 305 cases in total, each run in a fresh private directory against its
own loopback service. The CA-file cases are listed in `config_file.json` with
the `ca_file.` prefix.

Scenarios that need signals, fault seams or a probe decoder are in
[`tests/test_fetch_entry_points.py`](../test_fetch_entry_points.py) (below).

## Case format

Each `cases/*.json` file is `{"family", "rfc", "description", "cases": [...]}`.
A case holds:

- `id` (unique), with optional `rfc` and `f` (the RFC failure-check rows it covers).
- **Arguments:** `argv`, which defaults to `["--config", "{config}"]`. Setting
  `invocation: "version"` runs `genewire --version` for Python and
  `<executable> --version` for the native entry point.
- **Configuration:** the runner's base configuration (`BASE` in the runner) is
  edited with `config: {"set": {...}, "unset": [...]}`. Other options:
  - `raw_members` appends raw JSON members (for tokens such as `NaN`).
  - `text_replace` edits the serialized text.
  - `encoding` re-encodes the text (`utf-8-bom`, `utf-16`, `utf-32`, ...).
  - `byte_replace` swaps in raw bytes, given as hex.
  - `pad_to` appends spaces up to a total size.
  - `config_raw` (with `config_raw_repeat`) replaces the whole text.
  - Generators written as `{"$gen": ...}` build long values (`repeat`, `list`,
    `origins`, `nested`, `digits`).
  - Placeholders: `{origin}`, `{root}` (the case directory) and `{config}`.
- **Directory:** `config_dir` places the configuration in that new private
  subdirectory of the case directory (so it becomes the configuration's
  parent).
- **File:** `config_file` is `regular` (the default), `symlink`,
  `dangling_symlink`, `hardlink`, `fifo`, `directory`, `missing` or
  `missing_parent`. `config_mode` defaults to `0600`.
- **Setup:** `setup` lists files to create before the run. Each is a `file`,
  `directory`, `symlink` or a valid synthetic `manifest`.
- **Environment:** `env` (text), `env_hex` (raw bytes) and `env_gen` (repeated
  text). Variables named `GENEWIRE_CONTRACT_*` are removed from the inherited
  environment first.
- **Service:** `server` is the payload: `none` (the default, which still
  records requests), `bam` (a synthetic BAM), `invalid_bam`, or `sam`/`cram`
  (the same records in another format, served as BAM). Options:
  - `delay` (seconds before each response) and `custom_ticket` (a literal
    ticket) for the standard service;
  - `service_script` for a scripted service: `ticket_status`, `ticket_raw`,
    `block_headers`, `block_status`, `block_sent` (truncate the body after n
    bytes) and `block_delay`.
- **Package:** `package` runs the entry point from a copied package directory
  whose decoder is `kind`: `script` (a `/bin/sh` script, the default),
  `real`, `copy` (of `source`), `not_executable`, `symlink`, `directory`,
  `bad_interpreter` or `missing`. Both entry points resolve the decoder only
  beside themselves, so no seam is involved.
- **Expectations:** `expect` holds:
  - `exit`;
  - `stdout`, the exact envelope, compared byte for byte as
    `json.dumps(value, sort_keys=True) + "\n"`;
  - or `stdout_subset`, a recursive subset of the parsed envelope;
  - or `stdout_text`, which is `version` or `nonempty`;
  - `requests`, an exact count (default 0) or `{"min": n}`;
  - `authorization`: `control_only` means the token is on the ticket request
    only, and `none` means no request carries it;
  - `files`, the outputs that may appear, with an optional mode or exact
    `content`;
  - `p5`.

  `volatile` lists further timing-dependent report fields (for example
  `report.transport.bytes_delivered` when a decoder exits mid-stream). They are
  normalized before the cross-entry comparison but still checked by
  `stdout_subset`.

  `expect_by_entry.native` overrides the expectation for the native entry
  point. It is allowed only together with `differs`.

Every case also checks these invariants:

- stderr is empty;
- a JSON stdout is the canonical single-line envelope (J12);
- stdout and stderr never contain the case path, the origin, the reference,
  the test token or any `no_echo` string;
- no file other than the declared outputs appears, so there is no workspace
  and no `.genewire-*.partial`, and every setup file is unchanged;
- a committed output's size equals `report.output_bytes`.

## Documented differences

| Name | What differs |
| --- | --- |
| `J1-argument-grammar` | argparse accepts prefix abbreviations (`--conf`); the native grammar is exactly `--config PATH` or `--config=PATH`. |
| `J1-help-text` | argparse help text versus fixed native text. Both must exit 0 with plain text and empty stderr. |
| `J7-manifest-keys` | Native phase 1 answers any `source_manifest`/`source_version` configuration that passes the other J3 checks with `Unsupported` and never opens the manifest. Python loads and checks it. |
| P5 | `report.transport.memory.python_output_copy_bytes` must equal `bytes_delivered` for Python and be 0 for the native entry point (`p5: true`). It is normalized to 0 before comparison. |
| volatile counters | `largest_http_fragment_bytes` and `peak_payload_bytes` depend on transport segmentation. They must be integers and are normalized before comparison. |

The P4 pre-handler signal window and the J12 stdout-write failure are
asserted in `tests/test_fetch_entry_points.py`.

## Not pinned here

- The configuration owner check (`st_uid`) and a root-owned CA file need a
  second user.
- Float rounding within one unit in the last place of the largest double.
  Grammar cases use clear overflow (`1e400`) and clear underflow (`1e-400`).

## Signal, fault and probe checks

[`tests/test_fetch_entry_points.py`](../test_fetch_entry_points.py) runs each
scenario against `python -m genewire fetch` and, with
`GENEWIRE_FETCH_UNDER_TEST`, against the native entry point, then compares the
contract fields. Fault seams differ by entry point: Python patches the
standard library in-process; the native side uses the separate
`fault-injection` build named by `GENEWIRE_FETCH_FAULT_UNDER_TEST`
(`cargo build -p genewire-fetch --features fault-injection`). Product
binaries contain no seam; `tools/check_package.py` verifies that.

| Failure checks | Scenario |
| --- | --- |
| F06, F27 | SIGINT or SIGTERM during a blocked ticket or data read, then a fresh run |
| F07 | A signal right after the no-overwrite link keeps the output (fault build) |
| F09, F11 | A C probe decoder records its environment, mask, signal defaults, session and descriptors (needs `cc`) |
| F12 | Q1–Q5 regions, byte-identical across entry points |
| F17, F25 | A decoder blocked mid-stream, or lingering with its pipes closed, is ended by a signal to the supervisor |
| F20, F28 | Denied group signals (fault build) |
| F23 | Flush and close failures of the provisional output (fault build) |
| F24 | Decoys on `PATH` and in the working directory are never run |
| F26 (P4) | A signal pending before admission: native `Cancelled` with no request; Python completes (documented difference) |
| F29 | A second signal is ignored; signal machinery that does not stop fails the job (fault build) |
| J12 | A failed stdout write |
| J10 (native) | A panic in supervision or the input pump still cleans up and reports `InternalFailure` (fault build) |

Native-only internals (JSON grammar, path normalization, argument parsing,
cancellation token, vocabulary drift, default workspace) are Rust unit tests
in `crates/genewire-fetch`. `crates/genewire-fetch/tests/process_signals.rs`
checks the executable with signals at random start-up moments (it must never
hang) and an envelope write that blocks and must stay interruptible.

## Not covered

| Area | Why |
| --- | --- |
| Configuration owner (`st_uid`) and a root-owned CA file | Need a second user |
| F31 packaging | Checked by `tools/check_package.py` and `tests/test_release_tools.py` |
