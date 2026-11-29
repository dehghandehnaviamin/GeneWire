# Scoped alpha preparation and later publication checklist

Version: 0.1.0a1 candidate. D026 defines preparation as the current task.

## Preparation gates

- The scoped operational contract, support matrix and explicit next-cycle scope
  are recorded; historical broader requirements are not marked implemented.
- Rust/Python/CLI behavior and failure tests pass at one frozen source revision,
  with no skips on both observed runners. The job harness is a subset rerun.
- Independent htsget-rs/HTSlib Q1–Q5, expanded BAM semantics, cancellation and
  actual SIGKILL/storage boundaries pass with original synthetic data only.
- Source archive builds a wheel. License/source contents and metadata are
  checked; the wheel installs outside the checkout and the installed CLI/lifecycle
  pass with hash-locked optional analysis dependencies.
- Focused security review has no unresolved blocking finding for this scope;
  parser/process isolation and remaining native/platform limits stay explicit.
- Current exact-version known-advisory checks complete successfully. API failures
  or incomplete pages cannot become a clean finding. License materials are bound
  to the selected lock/target graphs and included in source/wheel artifacts.
- Repeated workload observations pass record/byte/digest/cleanup gates; raw
  measurements, repetitions, environment, methods and limits are retained without
  unsupported speedup or universal memory claims.
- The composite release.json gate checks source maps, raw report hashes and the
  actual wheel/source/requirements/checksum files; metadata/docs match reality.
- CI reaches terminal success; downloaded report/artifact ZIP and file hashes,
  source inputs and annotations are checked and permanently archived.

The [alpha qualification ledger](ALPHA-QUALIFICATION.md) records which of these
gates actually passed. A checklist alone is not execution evidence.

## Separate later publication work

Registry upload, a GitHub software release, tags and deployment have not been
performed by this preparation cycle. Before any later publication, preserve the
qualified source/artifacts, verify permissions/identity and destination, recheck
advisory freshness and release notes, and maintain the recorded support/limitation
scope. Do not rebuild and publish different bytes under an already qualified
artifact identity. Checksums detect byte changes; they are not independent
publisher authentication. No credential or private genomic fixture belongs in
source, reports, logs or downloadable bundles.

Preparation is complete for compiler-pinned 915237e under
[run 46177630775](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46177630775).
[Exact final evidence](evidence/ci-46177630775/summary.json) records all gates and
verified bytes. The separate later-publication boundary above remains unchanged.

## D027 public and 0.2.0a1 candidate refinements

M7 public 0.1.0a1 distribution and independent PyPI installations are verified in
[its ledger](M7-QUALIFICATION.md). Historical preparation statements above refer
to D026. M8/M9 are CI-qualified at their own snapshots; M10's current gate is
[tracked separately](M10-QUALIFICATION.md). Do not publish an unqualified 0.2.0a1.
Each source archive now builds in a fresh isolated target to prevent stale native
objects under normalized archive mtimes. Require source-byte/native-API checks
and the installed batch/manifest/resume workflows, all source-bound failure
observations and the actual complete comparative matrix on both targets.
Before upload, retain exact artifact/provenance hashes and a successful fresh
known-advisory query. After upload, verify all public bytes and all features
recorded in that qualified package's provenance, not merely an import/version.
