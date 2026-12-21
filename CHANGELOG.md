# Changelog

## 0.3.0a1 — development candidate

- Narrow the job configuration to the shared RFC 0009 contract (behavior
  change):
  - **JSON:** RFC 8259 JSON in UTF-8 only. A byte-order mark, UTF-16/32,
    invalid UTF-8, `NaN`/`Infinity`, numbers that overflow a double (`1e400`),
    lone surrogate escapes and nesting deeper than 32 are now `InvalidConfig`
    with field `schema`. Some of these files were accepted before; others
    failed at a later field.
  - **Addresses:** only the native core's IP grammar is accepted. A scoped
    IPv6 address such as `fe80::1%en0` is now `InvalidConfig`/`schema`,
    exit 2, instead of `InvalidQuery`, exit 1.
  - **Scope of the narrowing:** the JSON and address rules apply to every
    operation that reads a job file through `load_job`: `fetch`, `recover`,
    `inspect`, `clean`, `manifest` and each batch member. The batch plan file
    and the source manifest file themselves still use the lenient parser.
  - **Credentials:** a token variable whose value is not valid UTF-8 is now
    `InvalidConfig`/`control_token_env`, exit 2. For `fetch`, `recover`,
    `inspect`, `clean` and `manifest` it was `InternalFailure`, exit 1. For a
    batch member it was `InvalidConfig`/`batch_plan`, exit 2.
  - **Fetch without pysam:** `fetch` no longer requires the analysis extra and
    never returns `MissingAnalysisDependency`. `recover` keeps that check.
  - **Contract corpus:** `tests/fetch_contract/` checks this contract.

- Add the native `genewire-fetch` executable (RFC 0009 phase 2): the same
  `fetch --config PATH` job contract as `genewire fetch` (configuration,
  credentials, gates, signals, supervision of the unchanged
  `genewire-bam-filter` child, staging, publication and the report envelope)
  without starting Python. It accepts exactly `--config PATH`,
  `--config=PATH`, `--version` and `--help`, and covers `fetch` only: a job
  with `source_manifest` or `source_version` is `Unsupported`, and
  `recover`, `inspect`, `clean`, `manifest`, `batch` and the demos stay in
  Python. The wheel ships it as `genewire/genewire-fetch` beside the decoder,
  built from source by the in-tree backend; the sdist carries only its
  source. The shared corpus and `tests/test_fetch_entry_points.py` check both
  entry points; the documented differences are listed in RFC 0009. A failed
  stdout write exits 120, Python's status, without writing to stderr.
  No speed or efficiency benefit is claimed until the per-change envelope run
  decides it.

- Replace the supervised pysam decoder child with the native RFC 0006 BAM
  overlap filter (Rust, libdeflate-backed BGZF). The predicate, admission and
  supervision contract are unchanged; malformed input is rejected at least as
  strictly as HTSlib. pysam remains the test oracle and demo fixture writer.
- Launch the native filter directly: the wheel ships `genewire-bam-filter`
  inside the package, built from source by an in-tree PEP 517 backend around
  maturin, and the supervisor executes only that file. A missing or
  non-executable decoder fails the job; the Python decoder module and the
  extension's `filter_bam_stdio` entry are removed.
- Copy eligible BGZF blocks verbatim (RFC 0007) and require each frame's
  ISIZE to equal the inflated length; output can be ~10% larger because copied
  blocks keep the source's compression.
- Keep one idle HTTP/1.1 socket per cached origin (RFC 0004 phase 2, at most
  four entries per Client); control and data never share a socket, and data
  requests with ticket headers beyond `Range`/`If-Match` stay unpooled.
  On Linux, the delayed ACK of each response head on a reused socket is
  flushed (`TCP_QUICKACK`), so a server's Nagle hold does not cost ~40 ms per
  request. Accepted under envelope amendment A2.
- Fetch up to three htsget data ranges of one query in parallel (RFC 0008),
  delivered strictly in order; prefetched bytes are copied into owned
  storage under a 512 KiB credit inside the existing 2 MiB per-query window.
  Accepted under envelope amendment A2.
- Update serde_json to 1.0.157 for RUSTSEC-2026-0649, -0650 and -0659.
- Adopt D030: the M13–M17 performance and presentation cycle replaces D029's
  M13/M14 plan.
- Start D029 efficiency measurement and stronger-baseline qualification; no new
  transport/data optimization or competitive advantage is claimed.
- Preserve public distribution observations across additional workflow reports
  and refresh the package index during exact-hash public-install verification.
- Continue bounded pipe/stream/staging cleanup after a denied process-group
  signal and report cleanup as incomplete instead of escaping the supervisor.

## 0.2.0a1 — public experimental alpha, 2026-11-29

- Add bounded independent batches, complete preflight, failure isolation and a
  synthetic all-results-before-aggregate workflow.
- Bind trusted source manifests to query/version/length/full and chunk hashes;
  provide a private trusted-local producer and sanitized CLI integration.
- Add opt-in immutable-object ranges using native policy, strong validators and
  exact response checks; reuse only rehashed/synced verified cache chunks.
- Preserve complete-source BAM/output admission, original accepted inode and
  network-free accepted retry; report local reuse/network/storage/cleanup separately.
- Add actual cache SIGKILL/storage/corruption/validator/cancellation checks and an
  installed synthetic resume example. Exact qualification/publication is recorded
  in the project ledger; 0.1.0a1 public bytes are unchanged.

## 0.1.0a1 — public experimental alpha, 2026-11-29

- Add fetch/recover/inspect/clean CLI and a generated loopback BAM example.
- Add bounded private version-1 configuration, environment credential references,
  sanitized JSON reports and explicit exit codes.
- Handle SIGINT/SIGTERM during native reads and publication without retracting
  accepted output; retain dispatcher/resource cleanup status.
- Restrict the decoder to BAM and stop inheriting caller credentials/proxy/Python
  injection environment variables.
- Build source-derived wheel artifacts and exercise isolated installed workflows.
- Limit candidate Python metadata to the qualified 3.14 line; retain actual
  third-party license materials and locked analysis requirement hashes.
- Add repeated correctness-gated workload measurements, current known-advisory
  queries and a source/artifact-bound alpha preparation gate.

Published unchanged qualified artifacts through GitHub/PyPI; both independent
public installations passed. The [M7 ledger](docs/project/M7-QUALIFICATION.md)
owns exact provenance, comparative evidence and the observed support scope.
Broader formats, offset/multi-object recovery, production use and physical
power-loss guarantees are outside this scoped alpha.

## Historical development entries

The following unreleased entries retain their original snapshot language and
counts; later ledgers supersede pending status at those revisions.


The following statements describe their historical unreleased snapshots.

## [Unreleased]

### Added

- Cooperative BAM job cancellation through blocked native reads, spool hashing,
  decoder pipes and final child waits; serialized output-link admission and
  recoverable receipts and a separate cleanup status, with 12 additional
  cancellation behavior/failure checks.
  The follow-up passed Linux/macOS CI: 47 Rust and 65 Python/native tests per
  runner, including the repeated 31-case recovery/cancellation evidence harness.

- Local M3 SHA-256-pinned complete-source BAM jobs with private locked receipts,
  recoverable no-overwrite publication, actual process-crash and storage-failure
  checks; 19 recovery tests, Q1–Q5 reuse and source-bound evaluation harness.
  The first subset passed Linux/macOS CI with 47 Rust and 53 Python/native tests
  per runner; full M3 and power-loss durability remain open.

- Published M2 narrow-reference engineering exit with successful Linux/macOS CI,
  47 Rust and 34 Python/native tests per runner, source-checked synthetic server/
  resource artifacts, payload/copy counters and additional process-failure checks.
- Local supervised BAM filtering with separate transport/analysis outcomes,
  atomic staging and bounded process cleanup; configured-profile/cleanup reports,
  explicit CA trust, IPv6 and native race/panic tests.
- Reproducible independent htsget-rs/HTSlib checks and 64 MiB resource probes with
  source-file hashes; pinned CI workflow prepared locally, remote runs unverified.
- Bounded ticket retries with shared phase/overall deadlines and cancellation;
  Rust/Python reports retain the transport phase and mark exposed partial output
  after failure or early close. Local evidence only; no release or CI claim.
- First local Rust/Tokio htsget byte-stream core and synchronous PyO3/Python binding.
- Locked build/test dependencies, local development guide and M2 evidence ledger.
- Rust HTTP/failure checks and Python/native tests, including five tiny BAM queries
  and invalid-BAM/omitted-record negative controls. M2 remains in progress.

- Draft RFC 0001 and M1 profile/lifecycle, Rust/Python boundary, proposed security
  model and conformance plan with 30 unrun scenario expectations.

- Initial M0 use cases, primary-source comparison, synthetic evaluation plan,
  source register and proposed feasibility recommendation.
- Rust-core/Python-integration technology assessment following the owner's direction.

- Project overview, explicit pre-alpha status, conceptual architecture, and roadmap.
- Original SVG identity, README banner, social preview, and proposed design diagrams.
- Apache-2.0 licensing for original project material and third-party attribution.
- Contribution, governance, conduct, support, and security policies.
- GitHub issue forms, pull request template, and project decision/task registers.

The bootstrap itself contained no protocol or application implementation; the
later local M2 increment introduces the partial client described above.

### Changed

- Widened the shared ticket-deadline test fixture's scheduling margins after an
  observed macOS CI failure; production timeout policy remains unchanged.

- Upgraded all four CI actions to official Node.js 24 releases pinned by commit;
  kept the Rust/Python/uv evaluation versions and Linux/macOS arm64 matrix.
  Fresh CI passed on both runners without Node.js 20 warning annotations;
  the hosted macOS capacity notice remains.
- M0 publication/owner continuation recorded; M1 is a draft for review.
- Three conceptual diagrams now show the proposed regional-streaming subset and
  distinguish transport completion from analysis/oracle outcomes.

- Lead use case is regional retrieval and streaming for analysis tools.
- Rust replaces the bootstrap's proposed Python/asyncio core; Python remains a
  possible high-level integration.
- Bootstrap approval/publication evidence and M0 review status are reconciled.
