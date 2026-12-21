# Shared fetch contract corpus

Declarative cases for the `fetch --config PATH` job contract of
[RFC 0009](../../docs/rfcs/0009-native-fetch-entry-point.md) (J1–J7, J12, J13
and the P1–P6 alignment). Phase 1 checks them against the Python entry point
only. The same cases are meant to run against the future native
`genewire-fetch`; no native entry point exists yet.

## Running

The runner is [`tests/test_fetch_contract.py`](../test_fetch_contract.py) and is
part of the normal suite:

```bash
.venv/bin/python -m unittest discover -s tests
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
| `cases/arguments.json` | J1 argument grammar, `--help`, `--version` | 9 |
| `cases/config_file.json` | J2 configuration-file and CA-file reads: size, mode, link, FIFO, directory, missing file or parent | 25 |
| `cases/grammar.json` | P2 JSON grammar: encodings and BOM, non-finite numbers, surrogates, invalid UTF-8, depth, duplicates | 34 |
| `cases/fields.json` | J3 field checks, boundaries, check order, `-0` and destination file order | 122 |
| `cases/paths.json` | J4 `pathlib` destination forms; the workspace is never created | 6 |
| `cases/credentials.json` | J5/P6 token variable: absent, empty, oversized, non-UTF-8, gate order | 7 |
| `cases/gates.json` | J7 destination-exists and manifest gates | 7 |
| `cases/scenarios.json` | Runs against the runner's loopback service with a synthetic BAM: success with and without a token, invalid BAM | 3 |

That is 278 cases in total, each run in a fresh private directory against its
own loopback service.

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
- **File:** `config_file` is `regular` (the default), `symlink`,
  `dangling_symlink`, `hardlink`, `fifo`, `directory`, `missing` or
  `missing_parent`. `config_mode` defaults to `0600`.
- **Setup:** `setup` lists files to create before the run. Each is a `file`,
  `directory`, `symlink` or a valid synthetic `manifest`.
- **Environment:** `env` (text), `env_hex` (raw bytes) and `env_gen` (repeated
  text). Variables named `GENEWIRE_CONTRACT_*` are removed from the inherited
  environment first.
- **Service:** `server` is `none` (the default, which still records requests),
  `bam` (a synthetic BAM) or `invalid_bam`.
- **Expectations:** `expect` holds:
  - `exit`;
  - `stdout`, the exact envelope, compared byte for byte as
    `json.dumps(value, sort_keys=True) + "\n"`;
  - or `stdout_subset`, a recursive subset of the parsed envelope;
  - or `stdout_text`, which is `version` or `nonempty`;
  - `requests`, an exact count (default 0) or `{"min": n}`;
  - `authorization`: `control_only` means the token is on the ticket request
    only, and `none` means no request carries it;
  - `files`, the outputs that may appear, with an optional mode;
  - `p5`.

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

The corpus does not exercise the P4 pre-handler signal window or the J12
stdout-write failure.

## Not pinned here

- The configuration owner check (`st_uid`) and a root-owned CA file need a
  second user.
- Float rounding within one unit in the last place of the largest double.
  Grammar cases use clear overflow (`1e400`) and clear underflow (`1e-400`).
- A repeated `--config` (argparse keeps the last value). No native grammar
  has been decided for it.

## Pending for phase 2

These need a native seam, fault injection, signals or richer service scripts.
They are tracked against the RFC 0009 failure checks:

| Area | Failure checks |
| --- | --- |
| Signals and cancellation: SIGINT/SIGTERM during a blocked read, after the link, pre-admission (P4), second signal, signal-thread cleanup | F06, F07, F09, F17, F25, F26, F27, F28, F29 |
| Decoder environment, mask, session and inherited descriptors | F09, F11 |
| Q1–Q5 regions with byte-identical output across entry points | F12 (one region only here) |
| Mislabeled SAM/CRAM, non-zero decoder exit | F13 (invalid BAM only here) |
| Late transport failure after decoder success; early decoder exit; abrupt kill | F14, F15, F16 |
| Deadline, stdout/stderr budgets, cleanup budget, denied `killpg` | F18, F19, F20, F21 |
| Destination created after the gate, spawn failure, write/close failure | F22, F23 |
| Missing, non-executable, symlinked or directory decoder; copied package; no Python in the job tree | F24 |
| Transport failures: ticket 403, malformed ticket, truncated body, 200 for a range, `timeout_ms` exceeded, result budget exceeded | RFC case family 10 |
| Packaging of `genewire-fetch` | F31 |
