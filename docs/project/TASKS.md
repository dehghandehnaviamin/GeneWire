# Task register

This is a curated backlog, not a record of completed research. GitHub milestones
track the same sequence as [ROADMAP.md](../../ROADMAP.md). No deadline is promised.

## Bootstrap checklist

- [x] Inspect local Git state and preserve the existing `main` branch and remote.
- [x] Verify authenticated owner and the existing public, empty repository.
- [x] Prepare original branding and conceptual architecture diagrams.
- [x] Prepare README, contributor guidance, community files, and issue forms.
- [x] Record the approved license scope and preserve official license text.
- [x] Complete rendering, local/external link, template, and sensitive-content checks.
- [x] Configure topics, Discussions, private reporting, labels, and milestones.
- [x] Inspect the complete staged diff, commit, and verify the remote push.
- [ ] Set the social preview through GitHub's repository settings.
- [x] Obtain the owner's post-push approval before M0.

Bootstrap commit: [4549e77](https://github.com/dehghandehnaviamin/GeneWire/commit/4549e772eab116b3ec0c1566ecd33e7ebae630a2).
The owner authorized M0 on 2026-11-26. Social-preview upload remains unverified.

## M0 — Research and Feasibility (published; direction accepted for M1)

| Task | Output | State |
| --- | --- | --- |
| [#1: use cases and boundaries](https://github.com/dehghandehnaviamin/GeneWire/issues/1) | [Regional scenarios and requirements](../research/use-cases.md) | Closed: document delivered and published; domain/deployment assumptions remain provisional |
| [#2: standards comparison](https://github.com/dehghandehnaviamin/GeneWire/issues/2) | [Comparison](../research/standards-comparison.md) and [source register](../research/sources.md) | Closed: desk comparison delivered; no runtime-conformance claim |
| [#3: evaluation plan](https://github.com/dehghandehnaviamin/GeneWire/issues/3) | [Synthetic workloads, truth table, faults and metrics](../research/evaluation-plan.md) | Closed: plan delivered; tiny oracle later exercised, broader experiments unrun |
| [#4: feasibility decision](https://github.com/dehghandehnaviamin/GeneWire/issues/4) | [Conditional reuse-first recommendation](../research/feasibility-decision.md) | Open feedback channel; decision published and engineering direction accepted; optional external feedback is not a development gate (D022) |
| Owner technology constraint | [Rust core and Python integration options](../research/technology-direction.md) | Language direction accepted; initial Tokio/PyO3 choices now recorded in local M2 |

The owner selected regional retrieval/streaming and a Rust core with possible
Python high-level access. Bulk transfer remains a secondary comparison.
The initial review does not establish a need for a new binary wire protocol.

## Remaining M0 review and publication

- [x] Owner authorizes advancing the proposed scope and reuse-first direction into M1.
- [x] Choose a Python/HTSlib evaluation consumer with provisional-output policy.
- [ ] Identify a production consumer beyond the tiny evaluation harness.
- [x] Select and qualify pinned htsget-rs, indexed HTSlib and independent HTSlib
  htsget baselines on the observed CI runners.
- [ ] Select controlled comparative benchmark hardware/workloads in replanning;
  hosted functional CI is not that benchmark qualification.
- [x] Approve and verify M0 publication at 5e28a6283fed0445b89c09df17c3ec3087a6c5ec.

On 2026-11-27, issues #1–#3 were updated with published evidence and closed as
documentation deliverables; #3 explicitly planned experiments rather than requiring
benchmark execution. Issue #4 remains open for actual domain-review feedback.
That open feedback channel no longer blocks engineering progression under D022.
M1 is the prototype's design basis; the full contract is not verified. See D013
for the historical issue state and D022 for the current review policy.

## M1 — Design draft

| Output | State |
| --- | --- |
| [RFC 0001](../rfcs/0001-regional-streaming-profile.md) | Proposed first subset and tradeoffs |
| [Profile](../spec/regional-streaming.md) and [lifecycle](../spec/stream-lifecycle.md) | Proposed P01–P18; no replay after block exposure |
| [Rust/Python boundary](../spec/rust-python.md) | Synchronous native interface now partially implemented locally |
| [Security model](../spec/security-model.md) | Proposed controls and residual risks; no audit claim |
| [Conformance plan](../spec/conformance.md) and [30 vectors](../spec/vectors/cases.json) | Design expectations; selected behaviors have separate local executable evidence |
| Updated three architecture/lifecycle diagrams | Design target with partial local components labeled |

- [x] Select evaluation consumer and require transport/decode success before the test oracle gate.
- [x] Review retry, cleanup, outbound policy, budgets and native lifetime choices
  for the implemented subset; [review and explicit limits](CONTRACT-REVIEW.md).
- [ ] Specify expanded query semantics and independent expected outputs before
  qualifying broader behavior with executable tests and baselines.
- [x] Qualify pinned independent baselines and actual dependency/build versions
  on the observed targets; broader platforms remain next-cycle scope.
- [x] Owner authorizes integration and publication of the prepared M1 history on main.
- [x] Owner instructs local continuation and delegates product/business decisions.

## M2 — Narrow reference implementation (engineering gate complete)

- [x] Build a Python-independent Rust core and synchronous PyO3 binding.
- [x] Exercise ordered bytes, strict ticket/range/encoding checks and retry admission.
- [x] Exercise cancellation, concurrent reads, deadlines and explicit cleanup.
- [x] Check Python-owned output and retained runtime lifetime.
- [x] Match Q1–Q5 through an external decoder; add invalid-BAM and omission controls.
- [x] Verify local setup, formatting, static checks and Rust/Python suites.
- [x] Run pinned htsget-rs locally on generated BAM/BAI; match Q1–Q5 through
  GeneWire, independent HTSlib htsget retrieval and direct indexed HTSlib.
- [x] Implement bounded ticket retries and exercise admission, exhaustion,
  cancellation, shared deadlines and nonretryable failures locally.
- [x] Expose retained transport phase and partial-output failure flag in Rust/Python.
- [x] Report the configured upstream subset assumption and separate cleanup states.
- [x] Exercise cleanup timeout/retry, panic translation and both sides of the
  committed-handoff cancellation boundary with test-only scheduling hooks.
- [x] Implement supervised full BAM decode/filter with bounded process shutdown,
  provisional staging, existing-file protection and failure-path tests.
- [x] Measure one 64 MiB opaque transfer per caller-retention mode; exercise
  configured-CA TLS, hostname rejection, IPv6 pins and normal interpreter shutdown.
- [x] Inspect and record the current target's resolved Rust feature/license graph.
- [x] Add explicit accepted-payload/output-copy counters, test retained fragment
  extents and mixed large blocks, and check the counters on 64 MiB transfers.
- [x] Exercise abrupt decoder/native-process exit and supervisor SIGINT cleanup.
- [x] Qualify the current counters/failure checks on CI and record their scope;
  allocator/TLS/HTTP/JSON memory and crash recovery remain distinct exclusions.
- [x] Prepare pinned CI workflow with Rust/Python and independent-server checks.
- [x] Publish under D016 approval and verify actual Linux/macOS CI before M2 exit.
- [x] Upgrade the four action pins to Node.js 24; verify a fresh successful
  Linux/macOS run and archive results with no Node.js 20 warnings (D019).

See [M2 evidence/gaps](M2-LOCAL.md) and [working local commands](../development.md).
On 2026-11-27 the owner authorized integrating the prepared history into main and
pushing main. This publication does not complete the remaining M2 evidence gates.

The owner instructed continued engineering; optional post-stable review is
tracked separately below and does not block this work (D022).

Under D018, [the narrow M2 reference gates passed](CI-VALIDATION.md): both hosted
runners completed 47 Rust and 34 Python/native tests without skips, independent
server/baseline comparisons and resource assertions. Full conformance, allocator/
TLS/HTTP/JSON accounting, hard-crash recovery and wider qualification remain
explicitly outside this exit claim and part of later qualification work.

## M3 — Scoped BAM operational contract (D026)

- [x] Define complete-source reuse, query binding, receipt transitions and limits
  in [RFC 0002](../rfcs/0002-recoverable-bam-jobs.md) under the owner's M3 instruction.
- [x] Require an externally trusted digest; discard incomplete input instead of
  appending bytes from a fresh ticket.
- [x] Implement private locked state, synced source/result files and no-overwrite
  publication with post-link crash reconciliation.
- [x] Exercise SIGKILL boundaries, interrupted downloads, corrupt/stale receipts,
  changed/truncated files, lock contention, limits and storage/sync errors.
- [x] Recover Q1–Q5 from verified source without new network requests; preserve
  existing M2 independent-server and resource checks locally.
- [x] Obtain authorization for M3 remote publication and observe successful
  Linux/macOS CI for 87732e7; source-check and archive each runner's reports.
- [x] Add cooperative cancellation for blocked native reads, bounded hash work
  and supervised workers, with serialized publication admission and resume checks.
- [x] Qualify the cancellation follow-up on Linux/macOS at 7f15c77 and retain
  source-bound evidence for its 31-case recovery/cancellation harness; each
  runner also passed the complete 65-case Python/native suite without skips.
- [x] Adopt the tested single-region BAM/POSIX operational contract under D026.
  Broader durable acceptance, offset/multi-object recovery and generic analysis
  effects are preserved in the next-cycle backlog rather than claimed complete.
- [x] Add read-only existing-workspace inspection and safe source release through
  Releasing/Released; preserve accepted output and the original lock inode.
- [x] Exercise 48 storage boundaries with SIGKILL and EIO, plus 12 file-I/O fault
  cases, fresh-process retry and phase-preserving cleanup locally; archive hashes.
- [x] Follow the D024 storage increment through Linux/macOS CI and archive each
  runner's source-checked reports before claiming cross-platform qualification.
- [x] Align recovery admission with native dot-ID rejection and make Committed
  recovery independent of redundant source content while rejecting unsafe files.
- [x] Add B01–B16 explicit BAM span/flag/multiplicity/field controls, indexed
  samtools comparison, a 6,000-record replay and omission/truncation controls.
- [x] Map C01–C30 to real named checks with subset limits; validate the index
  structurally without counting it as behavioral conformance execution.
- [x] Qualify D025 on fresh Linux/macOS CI and archive the four reports per runner.

D025 exhausted the concrete RFC 0002 backlog. D026 supersedes that planning stop
with the scoped M3–M6 cycle; [historical review](CONTRACT-REVIEW.md) and
[M3 evidence/exclusions](M3-LOCAL.md) remain preserved.

## M4 — Complete BAM CLI workflow

- [x] Reuse fetch/recovery/inspection/cleanup APIs through an installed CLI.
- [x] Bound private versioned config; reject unsafe metadata/unknown fields;
  reference credentials through the environment and sanitize errors/exit codes.
- [x] Exercise actual SIGINT/SIGTERM during native waits and publication, with
  restored handlers/FDs and accepted output preserved.
- [x] Provide a generated synthetic loopback lifecycle using fresh subprocesses.
- [x] Freeze source and qualify full Rust/Python and repeated job checks on CI.

## M5 — Installable alpha candidate artifacts

- [x] Define 0.1.0a1 and CPython 3.14 / observed Linux x86_64/macOS arm64 scope.
- [x] Implement source-derived wheel, metadata/license/content checks and isolated
  installation outside the checkout, including the installed console lifecycle.
- [x] Retain target Rust license texts and hash-locked optional Python requirements.
- [x] Qualify compiler-pinned final artifacts on both CI runners and verify downloaded bytes.

## M6 — Scoped alpha preparation

- [x] Resolve focused signal/config/decoder review findings and record limitations.
- [x] Implement complete paginated exact-version OSV queries and failure controls.
- [x] Implement repeated synthetic byte/BAM measurements with independent truth,
  retained raw timings/variability and no speedup claim.
- [x] Prepare CLI/install guide, support matrix, changelog and release checklist.
- [x] Pass the composite source/report/artifact/compiler gate on final source and CI.
- [x] Archive exact raw reports and artifact hashes; commit/push evidence updates.

[Qualification ledger](ALPHA-QUALIFICATION.md) owns actual executed counts and
candidate identities. Registry publication, GitHub releases/tags and deployment
are separate later work. The [preserved next-cycle scope](../../ROADMAP.md#preserved-next-cycle-scope)
requires new contracts/oracles before implementation.

## Optional side tasks after a complete stable version

- [ ] If the owner chooses, take the stable version for external scientific
  review using the [optional handoff](UNIVERSITY-REVIEW.md). This is not a
  development, milestone or release prerequisite; do not repeat it in routine reports.

## D026 completion and next planning boundary

[Run 46176221926](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46176221926)
qualifies scoped M3–M6 at 6fd32a7. Each runner passed 47 Rust, 106 Python/native
and the repeated 65-case subset harness without skips. Eighteen raw reports,
four ZIP digests and eight candidate files were source/hash checked and archived.
The first failed macOS watchdog attempt remains separate historical evidence.
GitHub M3–M6 now use the approved scoped names and are closed; M0/M2 published
narrow gates are closed. M1 remains provisional/open beyond the implemented
subset. Remaining unchecked production/expanded-contract/controlled-comparison
items above require next-cycle scope, not further implementation under D026.
The unverified cosmetic social preview remains separate from engineering gates.

**Final compiler-pinned gate:** 915237e passed run 46177630775 on both targets:
47 Rust and 107 Python/native tests each, repeated 65-case subset, no skips.
Package compiler metadata and actual embedded std revision match Rust 1.93.0;
18 raw reports/four ZIPs/eight candidate files were verified. GitHub M3–M6 are
closed with the current evidence link. Defined D026 engineering is complete;
M1's broader contract and preserved next-cycle items need new planning.

## D027 — Approved execution through M10

- [x] M7: implement and validate the four-baseline comparative harness, run the
  predeclared repeated matrix, retain raw observations and publish honest findings.
- [x] M7: publish exact qualified 0.1.0a1 GitHub/PyPI artifacts and verify installed
  public bytes; record any actual authentication dependency without claiming done.
- [x] M8: bounded private batch plans, independent-job failure/cancellation/retry,
  complete reference workflow, installed command and fault checks.
- [x] M9: strict private trusted manifests/producer, query/version/length/digest/
  chunk identity and pre-effect mismatch/metadata checks.
- [x] M10: native immutable-object validated ranges and synced verified chunk
  cache; actual crash/storage/corruption/expiry/cancellation/retry checks.
- [x] Qualify current source/artifacts on both observed CI targets, verify exact
  reports/downloads, reconcile milestones/status/docs and preserve history.
- [x] Publish unchanged qualified 0.2.0a1 files and verify public installations
  of batch, trusted manifests and immutable resume on both observed targets.

## D029 — Measured efficiency cycle

- [x] M11: pinned standalone samtools baseline, component/lifecycle accounting,
  exact BAM truth, reproducible source/artifact-bound cost observations.
- [x] M12: bounded transport reuse with every-hop policy and actual connection/
  cancellation controls; configuration-cache phase rejected after exact-artifact
  Linux/macOS no-go qualification.
- D029 M13/M14 are superseded by D030 below; RFC 0005 moves into M17.

## D030 — Competitive performance and presentation cycle

See the [performance cycle](PERFORMANCE-CYCLE.md).

- [x] Record D030 and rewrite the roadmap, cycle plan and status ledger.
- [x] M13: RFC 0006 contract for the native BAM filter.
- [x] M13: Rust `genewire-bam-filter` with truth parity and negative controls.
- [x] M13: paired component matrix against pysam and samtools 1.25 (local
  macOS; [results](../benchmarks/bam-native-filter-results.md)).
- [x] M13: integrate as the product decoder; local Rust/Python/recovery/package
  gates pass.
- [x] M13: Linux/macOS CI with the component study on both runners (protocol v1,
  [46286821703](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46286821703);
  Linux RSS invalid, elapsed/CPU valid).
- [x] M13: protocol v2 launcher RSS measurement; local macOS run.
- [ ] M13: protocol v2 component study in Linux/macOS CI.
- [x] M13: evaluate launching the native executable directly; moved to M17
  packaging (second wheel/sdist artifact), floor measured and not claimed.
- [x] M14: post-M13 candidate baseline against samtools 1.25 under the
  efficiency matrix ([amendment](../benchmarks/bam-efficiency-candidate.md)), both runners.
- [x] Record D031 claim targets and the M14 phase plan ([amendment](PERFORMANCE-CYCLE.md#d031-amendment--claim-targets-and-m14-execution)).
- [x] M14 A2: native filter stage counters and local profile ([informal](../benchmarks/bam-filter-stages.md)).
- [x] M14 A3: product job stage trace ([informal](../benchmarks/bam-job-stages.md)).
- [x] M14 A3 retrace on current main: start-up/import/exit 79.6 of 100.9 ms at 100k; relay residual ≤ ~9 ms ([informal](../benchmarks/bam-job-stages.md#current-main-trace-2026-12-21)).
- [x] M14 B6: client start-up reduction; lazy `--version` kept, fetch-path import trimming not accepted (0.94–1.00, no benefit cell) and reverted ([result](../benchmarks/bam-envelope-b6-results.md)).
- [ ] M14 B7: native `fetch` entry point without a CPython interpreter; [RFC 0009](../rfcs/0009-native-fetch-entry-point.md) drafted (proposed; open questions and P1–P6 alignment pending), then implementation with job-contract checks.
- [x] M14 A4/A5: shaped link, exact interruptions and the predeclared [envelope protocol](../benchmarks/bam-envelope.md); Linux drain path first exercised in CI.
- [x] M14 A4: envelope harness and local calibration pilot (diagnostic).
- [x] M14 A4: amendment A1, T_ic origin, separate envelope workflow; baseline envelope run (ubuntu valid; macOS shaped links failed calibration).
- [x] M14 A4: shaper precision on hosted macOS runners (all links calibrated in run 50757716105).
- [x] M14 B1: RFC 0007 BGZF block pass-through with truth and new controls (local; [informal](../benchmarks/bam-pass-through-informal.md)).
- [x] M14 B1: [protocol v3](../benchmarks/bam-native-filter-v3.md) component study in Linux/macOS CI (benefit in all cells; output ~11% larger).
- [ ] M14 B2: deferred until M15 data shows a large re-encoded share.
- [x] M14 B4: dropped; A2 measured parsing at ~2%.
- [x] M14 B3: direct native decoder launch as a qualified wheel/sdist artifact (local gates pass; Linux/macOS CI pending).
- [ ] M14 C: connection reuse, bounded parallel ranges, fetch/decode overlap,
  each separately measured and accepted or rejected.
- [x] M14 C-1: one idle socket per cached origin with the Linux delayed-ACK flush; accepted under A2 ([result](../benchmarks/bam-envelope-c1-results.md)).
- [x] M14 C-2: bounded parallel ranges (RFC 0008); accepted against C-1 ([result](../benchmarks/bam-envelope-c2-results.md)).
- [x] M14 C-4: not built; the pinned server's tickets have no adjacent ranges ([evidence](../benchmarks/htsget-ticket-ranges.md)).
- [x] M14 C-5: rejected; no benefit cell and a reviewed regression ([result](../benchmarks/bam-envelope-c5-results.md)).
- [ ] M14 C-3: fetch/decode overlap and the relay residual (≤ ~9 ms at 100k on current main; lowered).
- [ ] M14 D: interruption-to-completion study against restarting baselines.
- [ ] M15: real open-access region use case with variant-call equivalence.
- [ ] M16: CRAM reference contract and decode.
- [ ] M17: README rewrite, technical report, RFC 0005, CPython 3.12–3.14, 0.3.
