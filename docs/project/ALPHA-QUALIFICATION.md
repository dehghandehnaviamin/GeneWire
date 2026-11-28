# BAM alpha candidate qualification

Candidate 0.1.0a1. D026, 2026-11-28. The owner approved redefining and completing
the proposed M3–M6 cycle autonomously. Earlier milestone meanings/evidence remain
historical; broader formats, distributed acknowledgement/manifest/offset recovery
and production deployment are explicitly deferred in [ROADMAP](../../ROADMAP.md).

## Acceptance gates

| Milestone | Scoped gate | Evidence path |
| --- | --- | --- |
| M3 | Adopt the verified single-region BAM/POSIX operational contract, retain limits and original fault evidence | [Contract](../spec/bam-operational-contract.md), D025 and [M3 ledger](M3-LOCAL.md) |
| M4 | Actual CLI fetch/recover/inspect/clean, private bounded config, sanitized errors, real signals and runnable synthetic lifecycle | CLI unittest suite and expanded job harness |
| M5 | Build an sdist-derived release wheel; license/source checks; install outside checkout; run installed console/lifecycle with locked analysis hashes | package.json, candidate wheel/source/requirements/checksums |
| M6 | Current known-advisory query, target license inventory, focused source review, repeated correctness-gated measurements and one composite gate | advisories.json, licenses.json, benchmark.json, release.json and [review](SECURITY-REVIEW-ALPHA.md) |

Only the recorded final source-bound local/CI runs qualify a candidate. Early
local CLI/installation experiments passed, but their reports do not qualify later
source changes. The final bundle has recovery, interop, resources, contract-index,
package, benchmark, advisories, licenses and release JSON per runner. The reference
index executes zero behavior tests; the job harness repeats a Python-suite subset.

## Decisions and corrected failures

- Private version-1 JSON config is bounded at 64 KiB and rejects duplicate/unknown
  keys and unsafe file metadata before any request/workspace. Credentials are
  environment references; reports never echo config/argument values.
- SIGINT/SIGTERM use a low-level nonblocking wakeup pipe plus a dispatcher.
  A Python-only handler initially could not interrupt detached native reads;
  synchronous token cancellation could deadlock during publication. Both sides
  now have actual signal/process tests. Dispatcher cleanup stays observable.
- The decoder gets a minimal environment, excluding caller tokens, proxies and
  Python injection variables. Explicit BAM detection rejects mislabeled SAM/CRAM
  before record iteration; the built-in worker does not broaden the format scope.
- An initial release build failed native loading on the local macOS 27 host with
  a LINKEDIT alignment error. Retaining linker layout with `strip = "none"`
  corrected it; source-derived isolated wheel import is checked on each runner.
- Python metadata now limits the candidate to 3.14. Removing the former broad
  range drops unused old-interpreter lock entries without upgrading third-party
  package versions. The abi3 tag alone is not a tested interpreter/support matrix.

## Measurement method and limits

Three repetitions each of 1/16/64 MiB opaque transfer and two caller-retention
modes use fresh client processes, byte/SHA-256 truth, payload/copy counters and
RSS/tracemalloc observations. A deterministic 60,000-record BAM measures fresh
recovery, accepted retry, release and released retry, with full-record digest and
request-count gates. A local indexed samtools baseline is recorded separately.
Raw observations and min/median/max are retained. Loopback, warm caches, host load
and different baseline I/O/policies prevent a language/transfer speed ranking.

OSV checks the exact public registry versions in both lockfiles and records UTC
time, results and limitations. Source/private credentials/query data are not sent.
It does not audit unpublished project code, unknown defects or bundled C/system
libraries independently. Advisory absence is a time-bound observation.

129 third-party packages in the union of selected Rust target graphs have actual
notice/license material retained with source/version/file hashes. Python analysis
and build dependencies are installed separately with their own distribution
notices. This inventory is not an independent license-compliance opinion.

## Candidate distribution and release boundary

The [CLI/install guide](../cli.md) describes the exercised artifact workflow.
Supported qualification targets are conventional CPython 3.14 on the observed
Linux x86_64 and macOS arm64 runners. Local macOS 27 / Python 3.14.6 is an
additional recorded environment; runner versions are reported rather than
inferred. Other interpreters, Windows, free-threading and broad OS compatibility
remain unqualified even if a wheel tag appears wider.

No package registry upload, GitHub software release, production deployment,
clinical/scientific completeness or physical power-loss qualification is part of
this cycle. These gates prepare an alpha candidate and actual installable files.
Any later public release must use the exact qualified artifacts, their recorded
source and checksums, current advisory results and this explicit support scope.

## Final local frozen-input qualification

The [raw local bundle](evidence/2026-11-28-alpha/summary.json) records 47 Rust and
106 Python/native tests passed without skips; fmt/clippy passed. The repeated
65-case job harness is a subset rerun, with 108 storage, 16 semantic, nine workspace
and six CLI observations. Five independent htsget-rs/indexed HTSlib/HTSlib-htsget
cases matched. All nine reports share 51 source inputs; raw bytes are retained so
release.json's input hashes remain verifiable.

The source-derived 0.1.0a1 wheel installed outside the checkout, then passed the
installed console/lifecycle with locked analysis dependencies. The local candidate
bundle is generated under ignored `dist/alpha-0.1.0a1`; package.json records every
file's actual bytes/hash. The union license inventory has 129 packages. OSV queried
174 exact public dependency versions with no advisory result at its recorded time.
Three repetitions of every stated workload passed their correctness gates. These
measurements establish observations, not a speed ranking.

306 local Markdown links and SVG structure passed validation; the regenerated
architecture PNG was visually inspected. An initial restricted Rust run could not
bind loopback sockets; its permission-enabled rerun passed. The old temporary
independent-server binary was absent, so the pinned source was rebuilt and the
comparison rerun. Fresh Linux/macOS qualification of this exact source remains
pending; earlier CI does not qualify the candidate's new code or artifacts.

## First CI attempt and watchdog correction

[Run 46175406968](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46175406968)
qualified all gates on Ubuntu for 46b0a03, but macOS failed one Python test when
the outer demo subprocess exceeded 30 seconds. The test runs six independently
30-second-bounded commands sequentially; its outer watchdog was shorter than the
aggregate permitted work. It now allows 210 seconds, including startup margin;
the product's per-command timeout and all result/cleanup gates are unchanged.
The package wrapper uses the same aggregate bound. A fresh local 11-case CLI
suite and isolated package lifecycle passed after this correction. The failed
run is [preserved separately](evidence/ci-46175406968/summary.json): its Ubuntu
nine-report bundle and both ZIP/file hashes were checked against the actual
46b0a03 source. It is not a successful two-runner qualification. Fresh CI for
the corrected watchdog is still required.
