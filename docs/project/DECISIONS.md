# Decision register

Decisions record rationale and limits, not implementation claims.

## D001 — Bootstrap before research

- **Date:** 2026-11-26
- **State:** Accepted
- **Decision:** Publish a documentation-only open-source bootstrap, verify the
  initial push, and obtain owner approval before research or implementation.
- **Reason:** Preserve the evolution of design decisions in public history.
- **Consequence:** No production source, wire specification, package metadata,
  installation commands, CI claims, or performance results at bootstrap.

## D002 — One license for original project material

- **Date:** 2026-11-26
- **State:** Accepted for bootstrap following owner instruction to continue after
  presentation of the Apache-2.0 recommendation and scope.
- **Decision:** Apache-2.0 applies to original code, protocol specifications,
  documentation, and visual assets. Copyright holder: Amin Dehghan; initial year:
  2026. Third-party material retains its own license and attribution.
- **Alternatives:** MIT is simpler and permissive, but has no explicit patent
  grant. Apache-2.0 expressly addresses contributor patent rights, termination of
  that grant in specified litigation, modification notices and attribution. A
  separate documentation license would add reuse and contribution complexity.
- **Reason:** A common license supports a reusable infrastructure ecosystem and
  avoids splitting original prose, examples, diagrams and future implementations.
- **Limits:** This is not a claim of patent clearance, a standards-body patent
  commitment, or a grant of trademark rights. External specifications are linked,
  not relicensed. Contributor Covenant 2.1 retains its CC-BY-4.0 attribution.
- **Follow-up:** Future package metadata must declare `Apache-2.0`. Revisit a
  separate documentation license only through an explicit, reviewed decision.
- **Sources:** [Apache text](https://www.apache.org/licenses/LICENSE-2.0),
  [MIT text](https://choosealicense.com/licenses/mit/),
  [Covenant license](https://github.com/EthicalSource/contributor_covenant/blob/91532d80ea5f39b6685aff4892bc6854bf2f6d6f/LICENSE.md).

## D003 — Conceptual architecture, open transport choice

- **Date:** 2026-11-26
- **State:** Proposed
- **Direction:** Separate session control, bounded transfer, integrity/checkpoint
  persistence, optional format adapters, and transport integration.
- **Open questions:** Existing-standard extension versus a new protocol; transport;
  framing; identifiers; integrity granularity; authentication/authorization;
  durable acceptance; reference and coordinate semantics.
- **Limits:** Diagrams do not assign wire fields, algorithms, normative behavior,
  compatibility or performance. The original Python/asyncio core direction is
  superseded by the owner's Rust/Python direction in D007.
- **Next gate:** Review [RFC 0001](../rfcs/0001-regional-streaming-profile.md).
  M1 diagrams replace the bootstrap model with a proposed regional-access subset.

## D004 — Preserve the existing repository identity

- **Date:** 2026-11-26
- **State:** Accepted
- **Decision:** Use the existing public `dehghandehnaviamin/GeneWire` repository,
  its `main` branch and SSH `origin`; do not create a competing lowercase repository.
- **Evidence:** GitHub CLI verified the authenticated owner, public visibility,
  empty remote and expected description before local file creation.
- **Consequence:** All contributor links use the observed canonical repository name.

## D005 — Bootstrap approved; regional access leads M0

- **Date:** 2026-11-26
- **State:** Accepted owner direction
- **Evidence:** After the verified-push report and next-step explanation, the owner
  instructed start and selected regional retrieval/streaming for analysis tools.
- **Decision:** Begin M0 around that scenario. Keep bulk-object exchange secondary.
- **Limits:** This authorizes research, not implementation or later remote pushes.
  The current public bootstrap commit is 4549e772eab116b3ec0c1566ecd33e7ebae630a2.
- **Outputs:** [Research pack](../research/README.md).

## D006 — Reuse existing regional access before defining new wire behavior

- **Date:** 2026-11-26
- **State:** Owner accepted advancing this direction into M1; independent domain review outstanding
- **Recommendation:** Conditional go for a reuse-first M1 design review. Compare
  existing regional mechanisms and clients before proposing a new binary protocol.
- **Evidence:** [Primary-source comparison](../research/standards-comparison.md),
  [requirements](../research/use-cases.md), and [evaluation plan](../research/evaluation-plan.md).
- **Limits:** No conformance, throughput, demand or production-feasibility result.
  No claim that the candidate integration gap is novel or unsolved.
- **Alternatives and stopping conditions:** [Feasibility recommendation](../research/feasibility-decision.md).

## D007 — Rust core with possible Python high-level access

- **Date:** 2026-11-26
- **State:** Accepted owner technology direction
- **Decision:** Pursue Rust for the performance-sensitive core. Python can provide
  a convenient high-level interface and analysis/workflow integration.
- **Supersedes:** The bootstrap's proposed Python/asyncio reference core; it does
  not supersede the principle of protocol interoperability.
- **Limits:** Responsibilities are a proposed split; runtime, format libraries,
  binding, package layout and support matrix remain unselected. No speedup,
  zero-copy behavior or memory-safety guarantee is inferred from language alone.
- **Follow-up:** Evaluate native bindings versus a process boundary and measure
  core-only and end-to-end overhead. See [technology direction](../research/technology-direction.md).

## D008 — M0 publication verified; proceed to M1 design

- **Date:** 2026-11-26
- **State:** Accepted owner direction
- **Evidence:** Owner approved publishing M0; Git/CLI verified branch
  docs/m0-feasibility at 5e28a6283fed0445b89c09df17c3ec3087a6c5ec and all 43 file
  hashes. After the publication report, the owner instructed continuation.
- **Decision:** Develop the reuse-first regional-access architecture and
  specification draft with Rust/Python boundaries. Do not infer scientific
  sign-off, implementation approval or permission for subsequent pushes.
- **Outstanding:** Domain review, actual baseline runs and M1 draft review.

## D009 — Narrow htsget client subset and explicit incomplete results

- **Date:** 2026-11-26
- **State:** Adopted as direction for local evaluation under D010; partial implementation
- **Proposal:** One mapped-read interval/BAM over existing htsget behavior;
  bounded encoded-byte streaming; separate transport/analysis/oracle outcomes;
  retry a block only before any of its output is exposed.
- **Technology preference:** Tokio Rust core; synchronous PyO3 binding and
  maturin packaging candidate. Versions, build features and support remain M2 work.
- **Tradeoff:** Conservative failure/restart behavior rather than ambiguous
  transparent replay; no persistent checkpoint or new wire format in P0.
- **Evidence and tests:** [RFC](../rfcs/0001-regional-streaming-profile.md),
  [lifecycle](../spec/stream-lifecycle.md), [conformance plan](../spec/conformance.md).

## D010 — Local implementation and delegated product decisions

- **Date:** 2026-11-26
- **State:** Accepted owner instruction
- **Evidence:** After the M1 report, the owner instructed continuing locally and
  explicitly delegated business/product decisions to the agent.
- **Decision:** Start the narrow M2 local prototype from RFC 0001. Retain the
  regional/BAM focus and Rust/Python stack; record technical tradeoffs and evidence.
- **Publication:** No subsequent remote push, merge, issue update, release or
  deployment is included. Keep existing public history and remotes unchanged.
- **Limits:** The instruction does not supply independent domain/security review
  or measured performance. M2 exit remains governed by observed evidence.

## D011 — Pull-based prototype with explicit destination pins

- **Date:** 2026-11-26
- **State:** Implemented locally; broader qualification pending
- **Decision:** Use a synchronous pull reader over Tokio/reqwest, with an overall
  watchdog, owned outputs and explicit close. No producer queue/prefetch in the
  first increment. Use operator-supplied IP pins without ambient DNS so address
  policy binds to actual connections without an unowned blocking DNS lookup.
- **Tradeoffs:** HTTP/1 only; per-hop HTTP client; cross-origin redirects rejected;
  ticket retries initially deferred (implemented in D014); product analysis
  supervision still deferred. Reject an HTTP body
  fragment above 256 KiB. No performance or complete resource-bound claim.
- **Evidence:** [M2 ledger](M2-LOCAL.md), Rust HTTP/fault tests, Python/native and
  synthetic BAM checks. This does not establish real-server interoperability.

## D012 — Integrate and publish the prepared history on main

- **Date:** 2026-11-27
- **State:** Accepted owner instruction; history integrated locally
- **Evidence:** The owner explicitly requested merging all prepared branches into
  main and pushing. Before integration, origin/main was refreshed and found to
  include M0 through PR #5, merge 4f765fc.
- **Action:** Fast-forward local main to origin/main, then merge
  feat/local-regional-stream through 8c8b132 with a merge commit e9be690. The M0
  and M1 branches are ancestors of the integrated history; no rewrite or branch
  deletion is needed.
- **Checks:** All 28 Rust and 12 Python/native tests passed before integration.
  The merged source tree exactly matches the tested prototype. Publication
  metadata updates do not change runtime behavior.
- **Scope:** Push main, verify its exact GitHub head and inspect Actions state.
  Preserve all source commits, existing branches and remotes. No release,
  deployment, issue closure or claim of M2 completion is included.

## D013 — Reconcile M0 issue states with published deliverables

- **Date:** 2026-11-27
- **Trigger:** The owner asked whether issues needed updating after publication;
  routine project decisions had already been delegated.
- **Decision:** Close #1–#3 as completed document-delivery tasks, retaining their
  original acceptance criteria and linking immutable published evidence at
  bb6eba53e832ce030e8b9911fe02670a58f8cfb8. #3 required an evaluation plan, not
  execution of the full benchmark matrix.
- **Outstanding:** Keep #4 open because actual independent domain-review feedback
  and resulting changes/dissent have not been recorded. The owner-authorized
  conditional engineering direction does not supply that review.
- **Verification:** GitHub returned closed/completed for #1–#3 and open for #4;
  issue bodies now distinguish completed documents, later tiny-fixture checks
  and unqualified M2 work. Labels, assignees and milestones were preserved.
- **Limits:** This updates the publication/project record; it does not complete
  M0's remaining review, M2, a real-server evaluation, security audit or release.

## D014 — Continue M2 with bounded ticket retries and explicit failure context

- **Date:** 2026-11-27
- **Trigger:** The owner instructed starting M2; the existing partial prototype
  and remaining gates were inspected before continuing local implementation.
- **Decision:** Retry unaccepted ticket GETs for selected transient transport
  failures and 429/500/502/503/504, with three total attempts independent of each
  block's attempt budget. One ticket-phase deadline covers all attempts and waits;
  overall deadline and cancellation also interrupt them. Reapply destination and
  credential policy on every attempt. Discard an incomplete unaccepted ticket.
- **Failure policy:** Authorization, policy, JSON, encoding, resource and declared
  length failures remain terminal. Connection/TLS setup remains conservatively
  nonretryable. Release unsuccessful responses before retry waits. An excessive
  Retry-After cannot overflow the timer or cause an earlier retry.
- **Reporting:** Retain the active phase on terminal outcomes. Set
  `may_have_partial_output` only when an unsuccessful query has exposed bytes.
  Count retries admitted after completed waits; interrupted waits add no retry.
  Preserve terminal report fields across later cancel/close calls.
- **Evidence:** [M2 ledger](M2-LOCAL.md); 38 Rust and 14 Python/native tests passed,
  including new retry/deadline/cancellation/report cases. Clippy and formatting
  passed. No real-server, full race/panic/cleanup or performance qualification.
- **Publication:** Local work only; the earlier D012 authorization covered the
  then-prepared history. No new push, issue update, release or deployment.

## D015 — Continue engineering; defer scientific review to the university

- **Date:** 2026-11-27
- **Owner instruction:** Continue development; the owner will arrange the final
  university review. This does not supply independent scientific findings,
  publication authorization or release approval.
- **Analysis boundary:** Implement an optional POSIX Python supervisor using a
  separate mature pysam/HTSlib decoder. Fully decode and apply the explicit mapped
  read-overlap filter for the original query. Bound the input queue, output,
  diagnostic bytes and child shutdown. Stage output beside the destination and
  create the final name only after transport, decoder and owned cleanup succeed.
  Refuse existing files. Do not claim arbitrary downstream rollback or clinical
  correctness. `analysis` is an optional dependency extra, not required for bytes.
- **Core lifecycle:** Expose NotStarted/InProgress/Complete/Failed cleanup and a
  separate sanitized cleanup error. Serialize competing closes under a finite
  wait; keep admission occupied after a cleanup timeout until a later successful
  close. Test panic translation and both handoff/cancel orderings using hooks
  compiled only into Rust unit tests, with no public injection interface.
- **Configured capability:** Report HtsgetBamRegional with Configured evidence;
  no service-info discovery, version inference or conformance claim. Reject an
  unsupported Python profile before network access.
- **TLS:** Permit one bounded operator-supplied PEM trust anchor in addition to
  platform roots. Validate it before query admission; retain hostname/certificate
  verification. No ticket may choose a root. Positive local CA and wrong-name
  negative controls exercise the distinction.
- **Resource finding:** The initial 64 MiB opaque probe failed the prototype's
  256 KiB HTTP-fragment restriction. Public reads remain ≤256 KiB; library body
  fragments may now use the remaining draft 2 MiB window after reserving inline
  bytes and one read copy. Release empty retained Bytes storage before polling
  again. Oversized fragments still fail; this is not certified RSS accounting.
- **Independent evaluation:** Pin MIT-licensed htsget-rs source at
  `2a91e661e6a287e3adf30e65c26a8f47697f3548`, no default features, local generated
  BAM/BAI only. Q1–Q5 matched through GeneWire, independent HTSlib htsget retrieval
  and direct indexed HTSlib. Service-info and CLI version strings differ and are
  retained as observed in the [raw report](evidence/2026-11-27-interop.json).
- **Evidence:** 45 Rust and 31 Python/native tests passed without skips on this
  macOS runner. Normal interpreter exit, IPv6 loopback and TLS controls passed.
  [Resource probe](evidence/2026-11-27-resources.json) records one 64 MiB transfer
  in each caller-retention mode, source hashes and method limits. No ranking.
  [Dependency metadata](evidence/2026-11-27-dependencies.json) records 128 resolved
  packages' effective features and declared licenses on the current target;
  this is not a vulnerability scan or distribution-compliance attestation.
- **CI/publication:** Prepare an immutable-action-pinned Linux/macOS workflow.
  Local commands and YAML parsing are checked; no GitHub run or new push occurred.
  M2 remains in progress until its remaining qualification and CI gates pass.

## D016 — Authorize the M2 follow-up, publication and CI verification

- **Date:** 2026-11-27
- **Owner approval:** After the proposed next steps (native/Python resource and
  copy accounting, abrupt process/timeout/cleanup tests, then commit/push and
  Linux/macOS CI), the owner explicitly instructed proceeding and approved them.
- **Scope:** Preserve the prepared M2 work and history, complete those checks,
  commit and push main without rewriting history, fix failures exposed by CI,
  and publish the accompanying evidence/status updates. Follow CI to its terminal
  result; local checks alone are not evidence of a passing remote workflow.
- **Limits:** No release/deployment or scientific sign-off is implied. Continue
  the narrow synthetic BAM subset; record any remaining unsupported failure or
  resource behavior honestly. University review remains the owner's later step.

## D017 — Account for accepted payload/copies and extend process-failure checks

- **Date:** 2026-11-27; execution under D016.
- **Decision:** Expose a nested MemoryReport through Rust/Python. Count retained
  inline bytes and each pending fragment's original accepted extent, including
  empty Bytes views; account for a Rust output Vec until handoff. Track current
  and peak accepted payload, largest observed HTTP fragment, bytes copied into
  Rust read results, and bytes copied into Python-owned outputs.
- **Scope:** These are logical data-plane extents and named copy operations, not
  allocator-capacity/TLS/HTTP/JSON accounting or a process-memory cap. Caller
  retention and bridge copies are additional to native retained payload. Counts
  can change during cleanup/handoff; compare them after exhaustion/close.
- **Checks:** A sliced-buffer unit test retains the original allocation extent;
  a mixed million-byte inline/HTTP/inline test preserves order and the accepted
  payload budget. The 64 MiB probe checks zero retained payload after close,
  accepted payload peak ≤2 MiB and exactly 64 MiB counted at each output-copy
  boundary. RSS/tracemalloc and limitations remain recorded separately.
- **Process lifetime:** Add actual decoder SIGKILL, supervisor SIGINT and native
  process os._exit checks. Interruption reaps the owned child, cancels native I/O
  and removes staging; abrupt native process exit returns promptly. A hard-killed
  supervisor cannot run finalizers or promise removal of its staging files or
  daemonized descendants; crash recovery remains outside this P0 contract.
- **Observed locally:** 47 Rust and 34 Python/native tests passed without skips,
  clippy/formatting passed, independent-server cases still matched. CI will retain
  synthetic source-bound JSON artifacts for verification on each runner.
- **Evidence chronology:** Reports from D015 are anchored to prepared commit
  f4d886692f8b4c32f4803ef8556b164db2ea1060. Follow-up reports contain the new
  source hashes. Neither report set implies that a different revision was tested.

## D018 — Record the narrow M2 engineering exit from actual CI evidence

- **Date:** 2026-11-27; execution under D016 and delegated engineering decisions.
- **Observed:** Published implementation da92bc9a1d56b51bed7f7035e980c71da026b424
  passed GitHub Actions run 45995255517. Ubuntu 26.04.1 x86_64 and macOS 26.7.2
  arm64 each passed 47 Rust and 34 Python/native tests without skips, static/build
  checks, independently built htsget-rs/HTSlib Q1–Q5 and both resource modes.
- **Verification:** Downloaded JSON artifacts matched the published implementation
  file hashes. Expected/observed/indexed/htsget-baseline record sets agreed.
  Both copy counters equaled each 64 MiB result; accepted payload peaks were
  within 2 MiB and zero remained after close. Archive identities, test counts,
  normalized raw reports and method limits are retained in [CI evidence](CI-VALIDATION.md).
- **Exit decision:** The [minimum M2 reference gates](CI-VALIDATION.md#m2-exit-scope)
  are met for the implemented single-region BAM subset. This closes the narrow
  engineering prototype milestone, not every provisional M1 requirement/vector
  or general native allocation/security/platform qualification. Preserve those
  limits explicitly; do not recast logical payload counts as a process-memory cap.
- **Remaining phases:** Durable/crash recovery remains M3; expanded genomic
  semantics require later review; packaging/release, comparative benchmarks and
  security qualification remain later work. No M3 implementation, release or
  deployment is included in this publication. University review remains pending.
- **Final publication:** Publish the evidence/status documentation with all
  implementation/build/workflow inputs byte-identical to da92bc9. Use a CI-skip
  marker only for that documentation update; its evidence points to the actual
  successful run rather than inventing a new successful check for the final SHA.

## D019 — Migrate CI actions to their declared Node.js 24 runtime

- **Date:** 2026-11-27, under the owner's explicit continuation and CI-fix approval.
- **Trigger:** The owner supplied two Node.js 20 deprecation warnings from run
  45995255517 and one hosted macOS arm64 capacity notice.
- **Decision:** Upgrade checkout v7.0.1, setup-python v7.1.0, upload-artifact
  v7.0.2 and setup-uv v10.4.0. Resolve official release tags to commit SHAs and
  verify `runs.using: node24` at each pinned commit. Preserve the existing
  toolchain/interpreter/uv versions, permissions and arm64 coverage. Explicitly
  keep ZIP archival enabled for the two synthetic report files.
- **Sources:** [Verified action metadata](CI-VALIDATION.md#action-runtime-maintenance)
  and [GitHub migration guidance](https://github.blog/changelog/2025-09-19-deprecation-of-node-20-on-github-actions-runners/).
- **Capacity notice:** Queue scheduling belongs to hosted infrastructure; keeping
  the observed arm64 target is preferable to changing the qualification matrix
  merely to suppress a notice. No runner-capacity or queue-time guarantee is made.
- **Publication chronology:** The previous final documentation commit did not
  execute because automatic approval review hit a usage limit, not because its
  action was classified unsafe. After the owner requested continuation, that
  reviewed evidence was preserved at 6e433d3. Publish it with this CI fix and
  observe a fresh complete run; D018's proposed docs-only CI skip is superseded
  because this update changes the workflow.
- **Verification:** YAML/input/runtime metadata checked before push. Record actual
  run results and annotation counts after execution; do not infer their absence
  from a local configuration change.
- **Observed outcome:** dc46c2b8eb045149de396f439f6e4c445cf6ceba passed run
  46021619658 on Ubuntu and macOS. Each passed 47 Rust and 34 Python/native tests
  without skips, independent-server Q1–Q5 and both 64 MiB resource modes.
  Downloaded report hashes matched the tested source; normalized reports and
  workflow hash are [archived](evidence/ci-46021619658/summary.json).
  Both jobs have zero warning annotations; Ubuntu has no annotations and macOS
  retains only the hosted-capacity notice. Logs contain no Node.js 20 warning.
- **Evidence publication:** The final update changes only documentation and
  synthetic evidence. Verify all implementation/build/workflow inputs remain
  byte-identical to dc46c2b and use a docs-only CI skip. Attribute successful CI
  to the tested revision; do not imply another run for the evidence commit.

## D020 — Start local M3 with verified complete-source BAM job recovery

- **Date:** 2026-11-27. After the M3 proposal, the owner instructed proceeding.
- **Authorization:** Local design, implementation and tests. Preserve previous
  work; the earlier M2 push/CI approval does not authorize an unrelated M3 push,
  release or deployment. University review remains deferred to the owner.
- **Decision:** Adopt [RFC 0002](../rfcs/0002-recoverable-bam-jobs.md) for the first
  recovery subset. The existing htsget stream lacks a safe authenticated offset
  resume contract. Restart incomplete input; reuse only a complete synced source
  matching an externally trusted expected SHA-256. Do not join fresh-ticket bytes
  to old bytes or pretend a checksum establishes scientific completeness.
- **Implementation:** A Python job wrapper retains mode-0600 files in a private
  sibling workspace, holds a nonblocking advisory lock and atomically records
  Downloading/Verified/Ready/Committed receipts. Reuse the existing supervised
  decoder. A synced result is published by no-overwrite hard link; the retained
  result inode reconciles a crash after publication but before the final receipt.
- **Failure policy:** Corruption, unknown/stale state, wrong query/destination or
  limits and unrelated output fail closed. A failed post-link sync reports the
  recognized publication separately from unconfirmed sync completion. Never
  signal a stored PID or fabricate a recovered network transport report.
- **Evidence:** [M3 ledger](M3-LOCAL.md) records local source-bound process/storage
  checks and regression results. This is a first local M3 increment, not full M3
  exit, power-loss qualification, byte-offset resume, a stable API or scientific
  approval. Sync confirmation means successful fsync calls on the observed host.

## D021 — Publish the prepared M3 increment and observe cross-platform CI

- **Date:** 2026-11-27. After reviewing the local result and commit a32062f,
  the owner explicitly approved the requested push and Linux/macOS CI run.
- **Scope:** Publish the prepared M3 job subset, run its recovery fault harness
  alongside the full Rust/Python and independent-server/resource checks, fix
  failures exposed by CI and publish accompanying evidence/status updates.
  Preserve immutable action pins and existing evaluation versions.
- **Evidence:** Retain source-bound recovery JSON alongside interoperability and
  resource artifacts. Inspect actual terminal jobs, test outcomes, artifact
  source hashes and annotations before claiming cross-platform qualification.
- **Limits:** This approval does not close the full M3 milestone or authorize
  release/deployment, power-loss claims, broader APIs or scientific sign-off.
- **First CI observation:** Run 46034485690 failed on macOS before the M3 tests:
  `ticket_phase_budget_does_not_restart_after_a_retry` observed zero retries when
  the old 300 ms total deadline expired before its delayed first response could
  admit a retry. This is a pre-existing wall-clock fixture with only 100 ms
  admission headroom, not evidence of a recovery failure.
- **CI fix:** Preserve the shared-phase deadline behavior. Give the fixture a
  five-second phase budget, two-second initial transient response and four-second
  successful retry. Each response fits an incorrectly reset per-attempt budget,
  while their six-second total must fail the correct shared deadline. This widens
  initial scheduling headroom and strengthens the negative control without
  changing production timeouts or removing the retry-count assertions.
- **Observed final result:** 87732e7c41dde4cdda181d7807a1b80f869ba576 passed
  run 46035043779 on Ubuntu x86_64 and macOS arm64. Each passed 47 Rust and
  53 Python/native tests without skips, then repeated the 19-case recovery subset
  for evidence. The eight SIGKILL boundaries, recovered Q1–Q5 and existing
  independent-server/resource gates passed. Source-checked reports, annotations
  and initial failure chronology are [archived](evidence/ci-46035043779/summary.json).
  No warning annotations remain; only the hosted macOS capacity notice persists.
- **Qualification/publication:** The first RFC 0002 job subset has observed
  cross-platform evidence; full M3 remains open. Publish the final documentation
  and evidence with a docs-only CI skip after verifying implementation/build/
  workflow inputs are unchanged from 87732e7. Attribute success to that actual
  run, not an unrun documentation revision. No release/deployment is included.

## D022 — Continue stability engineering; make external review optional

- **Date:** 2026-11-27. The owner clarified that external scientific review belongs
  to an optional side task after a complete stable version. It is not required
  for development, milestone progression or release, and should not be repeated
  in routine progress/final reports. This supersedes earlier review-gate wording.
- **Engineering policy:** Keep correctness expectations, negative controls and
  independent executable comparisons. Removing an institutional review gate does
  not supply evidence for an untested format, guarantee or performance claim.
- **Next M3 increment:** Add explicit cancellation through download, spool
  verification and supervised decoding, with a serialized output-publication
  boundary. Preserve valid receipts for a later fresh invocation; never delete a
  published result merely because a later cancellation arrives. Exercise actual
  native I/O interruption, stalled decoder cleanup and both sides of publication.

## D023 — Add cooperative BAM job cancellation with publication admission

- **Date:** 2026-11-27; continued M3 job-lifecycle engineering under the owner's
  latest continuation instruction, following the existing M3 validation workflow.
- **API:** Export a one-way thread-safe Cancellation token; accept it optionally
  in filter_bam/recover_bam. Signal a subscribed native stream to interrupt blocked
  I/O, check bounded file hashing and poll both supervisor pipe traffic and the
  final child wait. Unsubscribe completed operations so a token does not retain
  native streams. Invalid token types fail before changing a stream/workspace.
- **Publication:** Serialize token cancellation with no-overwrite link admission.
  Cancellation before admission prevents output; after admission, finish the
  accepted result's sync/receipt path. A late signal cannot retract published
  bytes. Filesystem/kernel blocking still has no hard termination guarantee.
- **Recovery:** Cancelled attempts retain their last valid receipt. A fresh token
  restarts incomplete input or reuses verified source/result, preserving existing
  budgets and preventing cross-query byte-offset splicing.
- **Evidence:** Exercise real blocked native I/O, hashing and stalled/reaped
  workers, a pipe-closed/live child, both sides of publication, subscription
  lifetime and subsequent recovery. Record local/CI results separately in the
  M3 ledger. No new format, release or deployment is included.
- **Cleanup result:** Expose RecoveryReport.cleanup_complete separately from
  Cancelled and publication/sync state. A network stream can already be clean
  while supervisor cleanup is incomplete; preserve that distinction in the job
  result instead of implying cancellation synchronously stopped all resources.
- **Observed locally:** 65 Python/native tests and the repeated 31-case
  recovery/cancellation harness passed without skips. Independent htsget-rs and
  HTSlib Q1–Q5 still matched. Follow this M3 lifecycle increment through the
  established publication/CI workflow and archive the actual runner results.
- **Observed CI:** Published 7f15c77132861ddda0192e5cd130976e158407f3 passed
  run 46039605642 on Ubuntu x86_64 and macOS arm64. Each passed 47 Rust and
  65 Python/native tests without skips, then repeated the 31-case job harness.
  All six downloaded reports matched source hashes. The ten cancellation
  observation points, previous SIGKILL/truth gates and independent-server/
  resource checks passed; [runner evidence](evidence/ci-46039605642/summary.json)
  records actual annotations (no warnings; one macOS capacity notice).
- **Final evidence update:** Publish only documentation/evidence changes after
  verifying implementation/build/workflow/assets match the tested 7f15c77;
  use a docs-only CI skip and attribute success to the actual observed run.
  Keep the local report anchors and earlier CI records intact.

## D024 — Inspect and clean BAM workspaces without losing accepted results

- **Date:** 2026-11-27. The owner approved the proposed next M3 storage step.
- **Scope:** Continue the existing M3 implementation/check/publication workflow;
  add read-only job inspection, explicit safe cleanup and storage-boundary fault
  evidence. No next milestone, new format, release or deployment is included.
- **Decision:** Reuse query binding and the existing nonblocking workspace lock.
  Keep validated inputs/results needed by incomplete jobs. After Committed,
  persist Releasing before deleting source artifacts, then record Released after
  successful directory sync. Retain the lock inode, receipt and result alias;
  never delete the final destination or recursively remove a caller's directory.
- **Recovery:** Releasing/Released do not depend on the old source. Verify the
  original result inode/content and finish release idempotently. Inspection and
  cleanup create no missing job or replacement lock and make no network request.
- **Evidence policy:** Check actual short-write/storage failures and process death
  around file sync, rename, receipt replacement, publication and release. Keep
  those observations separate from physical power-loss guarantees and preserve
  all historical source-bound reports.
- **Observed locally:** 81 Python/native and 47 Rust tests passed without skips,
  with formatting/clippy clean. The repeated 47-case job harness records seven
  workspace points and 108 storage observations: 48 boundaries each with SIGKILL
  and EIO plus 12 short-write/ENOSPC/flush/close cases. All fresh-process retries,
  Q1–Q5 independent comparisons and both resource modes passed. Source-bound
  [reports and method limits](M3-LOCAL.md#workspace-and-storage-follow-up) are
  retained. Publication/CI qualification of this increment is pending.
- **Observed CI:** Published e599df7f668951449dde21a26224bc76dfea2b20 passed
  run 46068024173 on Ubuntu x86_64 and macOS arm64. Each passed 47 Rust and
  81 Python/native tests, zero skips, and the repeated 47-case job harness.
  The 108 storage observations, seven workspace points and independent-server/
  resource gates passed. All six reports matched the 31 source inputs; downloaded
  ZIP digests matched GitHub metadata. Neither runner has warnings; macOS has
  only the capacity notice. [Permanent evidence](evidence/ci-46068024173/summary.json)
  preserves runner/artifact identities and exact source/workflow/report hashes.
- **Final evidence publication:** Keep implementation/build/workflow/assets
  byte-identical to e599df7 and publish documentation/evidence with a docs-only
  CI skip. Attribute observed success to that tested run; full M3 remains open.

## D025 — Exhaust defined engineering work autonomously before replanning

- **Date:** 2026-11-27. The owner instructed autonomous continuation without
  repeated confirmation until no executable defined work remains and further
  progress needs milestone replanning. This supersedes repeated approval gates
  for routine engineering/publication of checked increments, not evidence gates.
- **Sequence:** Finish concrete gaps in the existing BAM/transport/recovery
  contract before treating later format/product/release headings as implemented.
  Preserve historical CI and report the exact boundary if a broad milestone lacks
  acceptance criteria that the existing architecture can actually satisfy.
- **Admission:** Match the native query rejection of dot-only object IDs before
  creating a workspace or making a network request.
- **Accepted result:** Committed recovery verifies retained result/destination,
  not redundant source content. Missing/corrupt redundant input cannot invalidate
  already accepted output. Unsafe source artifacts still fail closed. For this
  phase source_reused is false; only Verified/Ready actually use a pinned source.
- **Correctness:** Add explicit BAM span/multiplicity/flag/field truth and indexed
  samtools comparisons, a 6,000-record multiblock replay, omission negative
  control, truncation and missing-reference failures. No additional genomic
  format, biological-completeness or power-loss guarantee follows from this.
- **Contract review:** Map candidate C01–C30 to actual named checks with explicit
  partial-coverage limits; a reference map is not another executable test or
  evidence that every possible variant passed. Keep unimplemented contracts
  separate from tested behavior and carry remaining scope decisions to replanning.
- **Local results:** 88 Python/native and 47 Rust tests passed without skips;
  formatting/clippy clean. The repeated 54-case harness records nine workspace,
  108 storage and 16 semantic observations. All four local reports match 35
  source inputs; independent-server/resource gates passed. The structural
  reference index validates 30 candidate IDs and executes zero behavior tests.
  [Review and remaining definition boundary](CONTRACT-REVIEW.md) are explicit;
  fresh Linux/macOS qualification of this source is still pending.
- **Observed CI:** d27beca49b31f1b82deeb9c34e3c338a87ab39f7 passed
  run 46072529338 on Ubuntu x86_64 and macOS arm64. Each passed 47 Rust and
  88 Python/native tests without skips, then repeated 54 job cases. All nine
  workspace, 108 storage and 16 semantic observations, independent-server and
  resource gates passed. C01–C30 references were structurally checked; zero
  behavior tests were executed by that checker. Eight downloaded reports matched
  35 source inputs; both ZIP digests matched GitHub metadata. No warnings remain;
  macOS retains only its capacity notice. [Permanent evidence](evidence/ci-46072529338/summary.json)
  anchors these results to the tested source/workflow and actual job/artifact IDs.
- **Stopping boundary reached:** The current concrete RFC 0002 implementation/
  failure backlog is complete. Full M3 and M4–M6 remain open for the explicitly
  listed new contracts/targets in the review. Do not invent missing scope or
  declare broad roadmap completion; the owner's requested next step is milestone
  replanning. Preserve the cosmetic unverified side task separately.
- **Final evidence publication:** Publish documentation/evidence only with a
  docs-only CI skip after checking implementation/build/workflow/vectors/assets
  remain byte-identical to d27beca; successful CI belongs to that actual run.

## D026 — Execute the scoped BAM alpha milestones

- **Date:** 2026-11-28. The owner explicitly approved the proposed M3–M6
  redefinition, delegated decisions and instructed completing all of it without
  repeated confirmation. This supersedes D025's planning stop.
- **M3 contract:** Adopt the tested RFC 0002 single-region BAM/POSIX contract as
  this cycle's exit, with original output inode/hash, synced receipts, explicit
  cancellation/cleanup and source release. No offset resume, generic distributed
  acknowledgements or physical power-loss certification is implied. Preserve
  those original broad-roadmap requirements in the next-cycle backlog.
- **M4 product:** Python CLI with fetch/recover/inspect/clean, bounded private
  versioned JSON configuration, environment-referenced credentials, sanitized
  reports/exit codes and a fully synthetic loopback end-to-end example. Reuse the
  existing transport/analysis/job APIs; do not create another transfer engine.
- **M5 artifacts:** Candidate 0.1.0a1; CPython 3.14 on observed Linux x86_64 and
  macOS arm64 targets. Build from an sdist, install the resulting wheel in an
  isolated environment and exercise the installed console script and lifecycle.
  Wheel tags are not evidence for untested interpreters/distributions/platforms.
- **M6 preparation:** Focused Python/process/configuration review and Rust
  boundary review with method limits; current known-advisory checks; repeated
  synthetic workload measurements with correctness gates and no speedup claim;
  changelog, support matrix, reproducible installation and release checklist.
  No production use, registry upload, public release or deployment is required.
- **Sequence/evidence:** Complete these gates in order, then qualify the exact
  candidate source/artifacts on Linux/macOS CI. Preserve all earlier reports,
  action pins and public history. Record failures and remaining limits honestly.

- **Local qualification:** Frozen candidate inputs passed 47 Rust and 106 Python/
  native tests without skips, fmt/clippy and the repeated 65-case job harness.
  All nine source-bound reports match 51 inputs; isolated source-derived package,
  current 174-version OSV query (no result), 129-package license inventory,
  independent htsget/HTSlib and repeated workloads passed the composite gate.
  [Raw evidence](evidence/2026-11-28-alpha/summary.json) preserves exact report bytes;
  fresh Linux/macOS qualification remains pending.

- **Observed completion:** Corrected watchdog source 6fd32a7 passed run
  46176221926 on both observed runners: each 47 Rust, 106 Python/native and
  repeated 65-case subset checks, no skips. All nine candidate gates passed.
  Eighteen raw JSON reports, four ZIP digests and eight candidate files were
  checked against 51 source inputs and [archived](evidence/ci-46176221926/summary.json).
  The first macOS timeout run is retained separately. A local HTTP-403 OSV query
  is not a clean result; the corrected local composite explicitly uses the exact
  same-source CI advisory bytes and original timestamp. GitHub M3–M6 scoped
  milestones and published M0/M2 gates are closed; M1 beyond the implemented
  subset stays provisional/open. No registry release, tag or deployment occurred.
- **Final evidence:** Only documentation/raw evidence changes after 6fd32a7;
  all source/build/README/review/contract/license inputs, workflow and assets must
  remain identical before a docs-only CI skip. Further engineering requires
  next-cycle contracts/oracles for the explicitly preserved broader scope.

- **Compiler refinement:** Binary inspection found 46176221926 source-derived
  wheels inherited runner-default Rust despite pinned native/dev checks. Preserve
  that run's true installed-artifact results; close the reproducibility gap by
  pinning 1.93.0 job-wide, recording actual rustc metadata and rejecting compiler
  drift in the composite gate. Requalify M5/M6 rather than imply prior compiler
  metadata was recorded. A real historical-bundle negative control covers drift.

- **Final compiler-pinned completion:** 915237e passed run 46177630775 on both
  targets: each 47 Rust, 107 Python/native and repeated 65-case subset checks,
  no skips. All nine gates passed. Package rustc metadata and embedded std source
  revision independently match 1.93.0. Eighteen raw reports, four ZIP digests and
  eight files were verified and [archived](evidence/ci-46177630775/summary.json).
  Fresh OSV queries reported no result for 174 versions; license inventories have
  129 packages. M3–M6 are closed in their approved scope. The local isolated
  package and six guard tests passed; all earlier evidence remains historical.
  Final evidence-only publication preserves tested inputs/workflow/assets with
  a docs-only CI skip. Further work requires next-cycle definition; no registry
  release, GitHub software release/tag or deployment occurred.

## D027 — Benchmark-first BAM cycle through M10

- **Authorization:** 2026-11-28, owner instructed completing everything through
  M10 after the proposed M7–M12 sequence and benchmark-first correction.
  Routine decisions, checked commits/pushes/CI, qualified GitHub/PyPI alpha
  publication are authorized. Missing external authentication is a real access
  dependency, not a repeated permission gate. No M11/CRAM, beta or deployment.
- **M7:** Controlled comparative BAM experiments precede competitive claims.
  Four real client paths: GeneWire fetch, HTSlib htsget, indexed remote HTSlib,
  full HTTP copy then local filter. Same original synthetic sources, record oracle,
  default BAM compression/one decoder thread and atomic no-overwrite output.
  Two recorded sizes/queries and two disclosed application-paced loopback
  profiles; two warmups and ten randomized measured rounds. Whole client-process
  tree sampled RSS, CPU, elapsed, response-body bytes, requests and logical temp
  footprint. Preserve all failed/timeout/negative results; no cold-cache/WAN/
  real-cohort or universal performance claim. Predeclare a 20% median effect plus
  descriptive paired-bootstrap interval excluding equality before highlighting
  any observed advantage; no guarantee an advantage will be found.
- **M7 distribution:** Publish the exact already-qualified 0.1.0a1 files for
  915237e/46177630775, never rebuild that version under a different identity.
  Registry namespace and permissions must be observed; PyPI trusted-publisher
  setup requires an authenticated owner account. Read-only check observed no
  existing PyPI project (404), no local publishing credentials. Current access
  does not establish a name reservation. Record original artifact provenance.
- **M8:** Private bounded batch plan of existing versioned job configurations;
  independent per-job output/workspace, preflight all configs/path collisions,
  bounded concurrent jobs and ordered sanitized summary. One failure does not
  erase successful jobs; rerun recovers accepted jobs without fetching again.
  Cancellation propagates to all active jobs and stops further admission. Provide
  an original synthetic reference analysis workflow with explicit completeness
  gates, not a claim of a real production adopter or merged-region semantics.
- **M9:** Owner-private versioned source manifest binding service/object/region,
  source version, exact encoded byte length/digest and per-chunk digests; optional
  immutable HTTP object URL and strong ETag. Trust comes from the operator's
  authenticated external provenance, not from self-hashing an untrusted download.
  Reject malformed/stale/mismatched input before job/network effects. No new
  genomic format or invented server capability. Publish a local manifest producer
  for trusted original synthetic/operator-controlled source files.
- **M10:** Opt-in immutable-object BAM profile reusing native pinned HTTP and
  existing analysis/publication semantics. Retain only digest-verified synced
  chunks; revalidate retained bytes and request exact remaining ranges with strong
  validator. Validate 206/range/total/length/ETag and final full-source digest.
  Never append a whole 200 response or mix source versions. Unsupported ranges
  may explicitly restart safely or fail, without pretending to resume. Existing
  htsget jobs retain their restart-from-zero behavior. Test real process kills,
  storage faults, corruption, validators, denial/expiry, cancellation and fresh
  retry; never publish a partial result. Qualification is local POSIX process-
  crash behavior, not device power-loss or distributed exactly-once proof.
- **Version/evidence:** Later engineering uses a new candidate version after
  preserving 0.1.0a1. Pin actual compilers/dependencies, preserve historical raw
  reports, extend relevant native/Python/installed-package gates and follow Linux/
  macOS CI to terminal. Benchmark reports identify exact measured code and tools;
  a later source change cannot inherit an old performance claim automatically.

- **Publication candidate refinement before any upload:** The first local study
  measured the exact 915237e wheels, with method source df6ffa5. Preserve that
  result unchanged. The new publication workflow, explicit comparative CI gate
  and evergreen package-status description now require a fresh qualification
  snapshot. Select the exact files of that new successful source/run for public
  0.1.0a1 instead of rebuilding/relabeling the old 915237e evidence. No 0.1.0a1
  registry/software release existed when this choice was made. This supersedes
  the earlier choice to publish 915237e; the rule against changing any already-
  published identity remains absolute. Both CI targets must run the same complete
  matrix on their actual installed candidate wheels before a comparative claim.
- **Initial observed result:** All 192 local qualified-wheel observations passed
  full-record truth. GeneWire had higher sampled process-tree RSS and no general
  latency lead over indexed HTSlib. The million-record paced case was faster than
  full-copy-then-filter, a coarse baseline; this does not establish superiority
  over indexed retrieval or standalone samtools. An exploratory shared-cwd index
  cache error was diagnosed and discarded before the corrected qualifying run.

- **M7 observed qualification:** 7d82d53 passed 46187225194 on both targets,
  each 47 Rust/113 Python tests and 192 comparative observations; all ten gates
  passed. Twenty exact reports/four ZIPs/eight files match 58 source inputs.
  [M7 evidence](evidence/ci-46187225194/summary.json) preserves runner variability
  and the lack of a general indexed-HTSlib advantage. Owner-approved scoped PyPI
  pending publisher registration was observed; upload/install is still pending.

- **M7 distribution observed:** Public GitHub/PyPI 0.1.0a1 contains the exact
  qualified 7d82d53 files. Run 46199737027 passed OIDC upload and isolated public
  installs/lifecycle on both targets; hashes and raw reports are
  [retained](evidence/pypi-0.1.0a1/summary.json). Scoped M7 is complete.
  Later M8–M10 source uses 0.2.0a1; published 0.1.0a1 bytes remain immutable.

- **M8 local implementation:** Candidate 0.2.0a1 implements RFC 0004 with whole-
  plan preflight, 1–4 active independent clients, cancellation admission, ordered
  per-job results and complete synthetic analysis. Local 47 Rust/122 Python
  checks and repeated 74-case harness passed, eight batch observations, no skips;
  exact isolated package and license gates passed. [Evidence](evidence/2026-11-29-m8/summary.json)
  binds 60 inputs. Mandatory comparative and installed-batch composite gates
  cannot be omitted. Final Linux/macOS qualification remains pending.

- **M9 local implementation:** RFC 0003 identity/producer and htsget stream
  integrity gates are implemented in 0.2.0a1. Fresh 136 Python/native tests,
  repeated 88-case job checks and isolated installed producer/lifecycle passed;
  [63-input evidence](evidence/2026-11-29-m9/summary.json) includes 12 manifest
  observations. Trust is external and operator-controlled. Native immutable
  ranges/cache remain explicit Unsupported at this increment until M10.

## D028 — Continue with evidence-led efficiency milestones after M10

- **Authorization:** 2026-11-29, owner explicitly instructed defining the next
  milestone list after completing the current cycle, then proceeding
  autonomously with efficiency and multiple competitive benefits as the focus.
  Keep GitHub milestones/status/publication evidence aligned as needed.
- **Sequence:** Finish M10's native/cache/failure/installed/CI gates first. Then
  inspect the measured bottlenecks and existing tool baselines, define concrete
  next-cycle acceptance criteria and implement them without repeated permission.
- **Integrity:** Seek measured latency, RSS, network, logical storage and recovery
  benefits across disclosed workloads. Preserve failures, losses and tradeoffs;
  never turn a chosen Rust implementation or a desired benefit into evidence of
  superiority. Further format/platform expansion requires its own contract and
  truth fixtures. Production deployment and private genomic data remain outside
  this engineering authorization.

- **M8/M9 observed exits:** 6fbcac2/46200650409 and 7b4f047/46201449129
  both passed Linux/macOS: each 47 Rust, respectively 122/136 Python tests,
  repeated 74/88-case subsets and 192 comparative observations. All ten gates,
  actual pinned compilers, eight candidate files and four ZIP digests per run
  passed. [M8](evidence/ci-46200650409/summary.json) and
  [M9](evidence/ci-46201449129/summary.json) preserve 20 raw reports per run,
  bound to 60/63 distinct snapshot inputs. Scoped M8/M9 are complete; M10 remains
  separately in development. No public 0.2.0a1 release is implied.

- **M10 frozen local gate:** 51 Rust, 152 Python and repeated 104 job checks
  passed without skips, including 44 new cache faults and 34 resume observations.
  Exact fresh-target installed artifacts pass all three demos and a separate
  192-trial comparison; [70-input raw evidence](evidence/2026-11-29-m10/summary.json)
  retains honest losses. No general indexed-HTSlib latency/RSS advantage follows.
  The first local source archive had current bytes but a reused build target
  yielded stale native code; actual installed resume rejected it. Fresh target,
  archive/wheel source-byte and native API checks are now mandatory. No bad
  M10 artifact was published. Local OSV 403 is unavailable, not clean evidence;
  final remote current-advisory/composite gates remain required before M10 exit.

- **M10 report-semantics correction:** Accepted-output recovery intentionally
  avoids scanning redundant cache, so NotUsed retained bytes are unknown/null;
  only observed absence implies zero. Added both regression assertions. The
  initial fce743d CI run 46206552502 was cancelled, not passed; its replacement
  must freshly qualify all gates. Targeted resume/cache faults and a new isolated
  source-derived installed package passed; historical local reports are preserved.

- **M10 observed exit:** Corrected 14971e8 passed 46207567423 on both targets:
  51 Rust, 152 Python/native tests and repeated 104 job cases each, no skips;
  34 resume/44 cache faults and 192 comparative observations each. All ten gates,
  fresh-target installed artifacts, actual/embedded Rust 1.93.0 and current package
  advisory queries passed. [Twenty raw reports](evidence/ci-46207567423/summary.json),
  four ZIP digests, eight files and 70 frozen source inputs are verified. No
  warning/failure annotations; macOS capacity notice only. Scoped M10 is complete;
  public 0.2 upload/install remains pending and no general indexed-HTSlib lead follows.

## D029 — Execute the measured efficiency cycle

- **Basis:** D028 authorizes autonomous replanning after the completed M10
  engineering gate; 14971e8/46207567423 supplies the frozen reference artifacts.
- **Sequence:** [M11–M14 contract](EFFICIENCY-CYCLE.md): measure component and
  lifecycle costs with stronger current baselines, evaluate bounded transport
  reuse, reduce demonstrated local data/filter costs, then publish the measured
  efficiency envelope. Current M11 is in progress; later features are hypotheses.
- **Gate:** Exact output/policy/cancellation/storage truth precedes measured
  benefit. Retain negative results, including the slower preparatory HTSlib
  expression prototype. Declare multiple benefits only when actual independent
  dimensions support them; no-go/revert is a valid engineering outcome.
- **Versions:** Preserve 0.1.0a1 and qualified 0.2.0a1 bytes. Next engineering
  candidate is 0.3.0a1; 0.2 actual public installation is tracked independently.
  No beta/stable/production or broader-format contract is inferred.

- **Publication follow-up:** Initial 0.2 OIDC upload succeeded but verification
  run 46235514014 failed on macOS cached index resolution. Local reproduction
  passed the same exact hash lock after genewire metadata refresh. The verifier
  also overwrote public-file observations in its additional-workflow loop;
  separate variables and a regression that rejects the original tool correct
  this. Corrected local installation passes all files/features; corrected remote
  proof remains required. Keep qualified 14971e8/46207567423 distribution bytes
  unchanged. Start development 0.3.0a1 with only project-version lock changes.

- **D029 early robustness finding:** The first 153-case local regression hit
  real EPERM during process-group cleanup; the isolated original 16-case analysis
  rerun passed, so the OS cause is unconfirmed. The uncaught OSError path could
  skip later cleanup. Development 0.3 now continues bounded cleanup, leaves it
  unconfirmed and forbids output admission after signal failure. Injected exited/
  live-child controls and all 17 analysis tests pass; final full-source checks
  remain pending in the [M11 ledger](M11-QUALIFICATION.md).

- **Public 0.2 verified:** Corrected 46236899215 succeeded on both targets;
  exact public downloads, isolated installs and all three features pass. The
  repeat skipped upload because registry bytes already matched qualification.
  [Three ZIPs/seven raw files](evidence/pypi-0.2.0a1/summary.json), original
  release/tag/assets and unchanged 14971e8 distributions are verified. Original
  pre-upload and repeat post-upload provenance are both retained distinctly.
  M7–M10 are closed in scope; M11 and candidate 0.3 CI continue separately.

- **Early 0.3 CI:** ee194d7 passed 46236876110 on both observed targets: 51 Rust,
  154 Python/native, repeated 104 and 192 comparative observations each; no skips.
  Twenty raw reports/four ZIPs/eight files match 70 frozen inputs and Rust 1.93.
  M11 measurement-source changes remain separate and unqualified by that run.
- **M11 frozen-baseline finding:** The predeclared six-client local matrix passes
  288 full-record/header observations, including 240 measured and 48 warmups.
  [Complete losses and source snapshot](evidence/2026-11-29-m11-fetch/summary.json)
  show standalone samtools materially faster/lower sampled RSS than frozen 0.2.
  This motivates component measurement, not a general superiority claim or M11
  exit. Kernel/combined statistics remain diagnostic; inherited-launch ambiguity
  prevents using them as universal post-exec/process-tree benefit labels.

- **M11 observed exit:** 361afd5 passed 46244318956 on Linux/macOS, each 51 Rust,
  167 Python/native, repeated 104 and 192 candidate comparative observations;
  frozen 0.2 studies add 288 fetch/144 component/264 lifecycle observations and
  43 component controls per runner. Both gates reproduced exactly from 81 inputs;
  [34 reports/four ZIPs/eight files](evidence/ci-46244318956/summary.json) verified.
  Original 64a6881/46242504852 also passed, with its two ResourceWarnings per
  runner explicitly retained. The dispatcher fails the 20% rule on both targets;
  do not adopt it. Select RFC 0004 native transport evaluation next, then RFC 0005
  verified-input retention under its own failure contract. M11 completion makes
  no new product/competitive benefit or public 0.3 claim.

- **M12 phase-A no-go:** A bounded four-origin native configuration-cache
  candidate retained every-hop admission, zero idle pooling and explicit close
  controls. Its source-derived artifact passed local Rust/Python/recovery and
  installed-workflow gates. The 216-trial paired exact-artifact transport matrix
  has no elapsed/CPU/RSS observation meeting the predeclared 20% criterion; the
  strongest elapsed result is TLS/64 KiB, ratio 0.879 (0.849–0.935). Revert the
  candidate and preserve [source-bound raw evidence](evidence/2026-11-29-m12-config-no-go/summary.json).
  Do not evaluate socket pooling from this result. Linux/macOS repetition remains
  necessary before closing M12; M13 does not start from an unqualified win.

- **M12 phase-A no-go verified:** The precise 85-input rejected candidate was
  reconstructed from its source archive and passed Linux/macOS CI
  [46270595522](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46270595522).
  All four downloaded artifact ZIP digests matched GitHub metadata. The macOS
  capacity notice was a queue annotation only. Close M12 without merging the
  reverted cache; socket pooling remains out of scope and M13 is still planned.

## D030 — Competitive performance and presentation cycle

- **Date:** 2026-11-29
- **State:** Accepted
- **Authorization:** After reviewing the project plan, the owner set two goals:
  GeneWire should be faster and more efficient than existing regional-access
  tools while keeping its extra guarantees, and it should be presentable for
  genetics/bioinformatics academic applications. The owner approved rewriting
  the plans at the maintainer's discretion and continuing implementation.
- **Reason:** M11 shows decode/filter/encode dominates elapsed time and that a
  Python/pysam child process sets the RSS floor. M12 phase A targeted client
  configuration, which was not the measured bottleneck. RFC 0005's storage
  reduction is arithmetic rather than a speed lever. Every result so far is
  synthetic, on loopback, which hides the remote/interruption scenarios where
  GeneWire's design can avoid repeated work.
- **Decision:** Replace D029's M13/M14 with the
  [M13–M17 performance cycle](PERFORMANCE-CYCLE.md): native decode parity,
  a remote latency/loss/interruption envelope (RFC 0004 phase 2 reopened on
  its own merits), a real public-data use case, CRAM read support, then
  presentation and a qualified 0.3 release with RFC 0005 folded in.
- **Claim policy:** The target is a scoped claim. Expect parity with standalone
  samtools for local decode, and measured leads only for remote scenarios whose
  profiles are disclosed. "Faster in every respect" is not a goal the evidence
  can support. The 20% paired rule, retained losses and mandatory correctness
  gates are unchanged.
- **Limits:** No production deployment, private genomic data or registry
  publication without qualified bytes. Public open-access data may be fetched
  at benchmark time but is never committed.

- **M13 local result:** The RFC 0006 native filter replaced the pysam decoder
  child. It passes 9 parity/rejection tests, 53 Rust and 179 Python/native
  tests, the repeated 104-case recovery harness and the source-derived package
  gate. Its [component study](../benchmarks/bam-native-filter-results.md) has 240
  trials whose decompressed outputs are byte-identical across all methods.
  Paired elapsed time against the pysam worker is 0.248–0.291, which meets the
  20% rule. Against samtools 1.25 the medians are lower in all eight cells
  (0.169–0.787), which is reported descriptively. The Python host leaves an
  18 MiB RSS floor.
- **M13 first CI and RSS correction:** Source 295eda0 passed 53 Rust, 179
  Python/native and 104 recovery-harness tests on both runners in
  [46286821703](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46286821703),
  with no skips ([evidence](evidence/ci-46286821703/summary.json)). Its Linux
  component study showed one RSS value for all five methods per query,
  rising with the parent's memory. Linux keeps `ru_maxrss` across fork and
  exec, so protocol v1's kernel peak RSS is not a child measurement on Linux.
  Those figures are retained but not reported as results. Linux elapsed and
  CPU are unaffected and agree with macOS: native_1/pysam 0.226–0.232 and
  native_1/samtools_1 0.336–0.643. The
  [v2 amendment](../benchmarks/bam-native-filter-v2.md), declared before any
  v2 trial, measures through a small C launcher and reports a no-op floor.
- **M13 direct-launch evaluation:** Informal launcher measurements on macOS
  (three runs each) put the Python-hosted child's floor at 11.5 MiB for
  `python -I -S`, 14.9 MiB when only the extension is loaded and 18.0 MiB with
  `import genewire`. The native executable on empty input is 1.8 MiB. Trimming
  Python start-up cannot get below samtools' 6.6 MiB and saves under 20%, so
  it is not pursued. The maturin 1.16 configuration builds only the PyO3
  extension. Shipping a second native executable changes the wheel/sdist
  build and its exact-bytes qualification, so direct launch moves to M17
  packaging. Until then, end-to-end memory figures count the Python child floor.
- **M13 end-to-end effect, four-client study:** In
  [46286821703](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46286821703),
  the existing predeclared four-client study measured the candidate wheel with
  the native decoder against pysam/HTSlib 1.24 clients without libdeflate.
  - **Million-record cells:** elapsed time is lower in 10 of 12 runner cells
    (paired medians 0.258–0.507). The macOS paced htsget and indexed cells
    show no clear difference (0.877, 0.967). CPU is lower in all 12. In M11
    these cells were near 1.0.
  - **100,000-record cells:** elapsed time is higher or shows no clear
    difference in every cell, so start-up still dominates at this size.
  - **Memory:** sampled tree RSS is higher in all 24 cells (1.35–1.64×).
    These are retained losses.
  The comparison against standalone samtools 1.25 is the
  [M14 baseline](../benchmarks/bam-efficiency-candidate.md), now run in CI
  beside the unchanged frozen-wheel study.

## D031 — Claim targets and phased M14 speed plan

- **Date:** 2026-12-20
- **State:** Accepted
- **Authorization:** The owner asked for faster protocol speed while keeping
  GeneWire's guarantees, reviewed the phased plan and instructed starting it
  with subagents. D030's delegation of implementation decisions applies.
- **Reason:** M13 made the native filter faster than samtools in the
  component study, but M11 end-to-end fetch remained several times slower and
  the candidate still loses on RSS and at 100,000 records. The filter
  re-encodes every kept record at BGZF level 6, so recompression of blocks
  that pass unchanged is avoidable work. A custom wire codec was considered and
  rejected: it would require server transcoding, break standard htsget
  interoperability and detach recovery and source identity from the immutable
  source bytes.
- **Decision:** Adopt the [D031 amendment](PERFORMANCE-CYCLE.md#d031-amendment--claim-targets-and-m14-execution):
  claims C1–C4, guarantees G1–G8, and phases A (measurement), B (local path,
  including RFC 0007 block pass-through and direct native launch moved from
  M17), C (transport), D (recovery) and E (integration).
- **Limits:** No result is claimed by this entry. Every change keeps the 20%
  paired rule, retained losses and the G1–G8 gates.
- **A2 result (informal):** On the seeded million-record fixture at one
  thread, output compression is 63–76% of filter time for the half, remaining
  and full queries; decompression is a constant ~0.18 s floor and parsing
  ~2%. Of kept bytes, 97.6–100% are in blocks that RFC 0007 could copy
  verbatim. The fixture is a best case (its writer never splits records), so
  B1 proceeds with straddling-record tests, and B4 is dropped for lack of
  parse cost. [Diagnostic](../benchmarks/bam-filter-stages.md).
- **A4/A5 choices:** A userspace link cannot emulate packet loss, so C2 is
  scoped to RTT/bandwidth profiles with loss stated as not emulated; a
  kernel-loss probe would need its own amendment before any run. C3 is
  labeled separately against a full-copy rerun and a samtools indexed rerun,
  since the immutable recovery path fetches the whole object and is
  structurally unfavorable against a region-only rerun for small queries.
  The matrix size is fixed after a per-runner calibration pilot and before
  any reported cell.
- **A3 result (informal):** In a traced product fetch on macOS loopback, the
  100,000-record job (median 167 ms) spends about half in the parent
  interpreter's start, `import genewire.cli` (46 ms) and exit; the Python
  decoder child adds ~32 ms start-up and ~7.5 ms teardown on the critical
  path; about 30 ms of relay residual after the child is ready is unexplained.
  At 1,000,000 records (669 ms) the native filter is ~85%.
  [Diagnostic](../benchmarks/bam-job-stages.md).
- **Replan from A3:** The 100,000-record cells are dominated by start-up,
  which triggers D031's replan rule. B6 is added: reduce client start-up
  where it changes no behavior. Its first step resolves package metadata only
  for `--version` (~11 ms). The recovery module is still needed on the fetch
  path for configuration validation, so no further import split is made now.
  B3 (direct launch) addresses the child cost, and the relay residual is
  investigated with C-3 after B3 lands. The fetch/recover admission still
  requires pysam to be installed although decode is native; whether that
  requirement can be dropped is a separate contract question, not changed here.
- **B3 direct launch (local):** maturin 1.16 builds only one Cargo target per
  wheel, so a thin in-tree PEP 517 backend (`build_backend/`) builds
  `genewire-bam-filter` from source before delegating to maturin and the wheel
  includes it at `genewire/genewire-bam-filter`. The sdist carries the source,
  never the binary. The supervisor resolves only that package path, requires a
  regular executable (no symlink) and fails closed without a fallback; the
  Python consumer and `filter_bam_stdio` are removed. Local macOS: 61 Rust and
  214 Python tests, the 104-case recovery harness and the source-derived package
  gate pass. Informal child-only launcher figures: peak RSS 18.3 → 2.55 MiB and
  about 30 ms less elapsed per job (100,000 one-percent 54.9 → 22.8 ms).
  End-to-end effect awaits the candidate matrix. Linux wheel tagging and the
  glibc check are first exercised in CI.
- **B1 RFC 0007 pass-through (local, informal):** Eligible input blocks are
  copied verbatim after their CRC32/ISIZE and every record are validated;
  other kept records are re-encoded at level 6 and EOF is written only after
  the whole input is accepted. (Corrected below: before the review fix, ISIZE
  was not checked against the inflated length.) On the A2 fixture, paired launcher medians put
  one-thread elapsed at 0.179–0.291 of RFC 0006 for half/remaining/full and
  0.886 for one-percent, with copied-block counts equal to A2's eligible counts.
  Part of the gain is the new I/O pipeline alone (re-encode-only build 0.91–0.92
  at one thread). Output is 9.8–10.1% larger because copied blocks keep the
  source's compression; this is accepted and reported, with no size-based
  re-encode policy. A partial trailing frame header is now rejected (stricter).
  [Informal run](../benchmarks/bam-pass-through-informal.md). The formal
  component study must also report output bytes and copied-block share.
- **B2 deferred:** almost nothing is re-encoded on the synthetic fixture, so
  parallel compression of re-encoded spans is reconsidered only if M15 public
  data shows a large re-encoded share. `Framing::Reencode` stays public for
  tests and comparisons; the product always uses pass-through.
- **B1 formal gate declared:** [Component protocol v3](../benchmarks/bam-native-filter-v3.md)
  was committed before any v3 trial. It adds output bytes and copied-block
  share and applies the C1 benefit/parity/cost labels against same-thread
  samtools at component level. Output size is not part of the semantic output
  contract; the ~10% larger output is reported as a retained loss and must be
  disclosed with any C1 statement. The first v3 run is CI on both runners.
- **Review finding and fix (ISIZE):** An independent review of RFC 0007 found
  that noodles-bgzf 0.53 with libdeflate discards the produced length and
  checks CRC32 over all ISIZE bytes. A short deflate stream whose CRC covered
  leftover buffer bytes was accepted: at one thread, records from the previous
  block could be published, and the verdict depended on thread count. The gap
  existed in the RFC 0006 filter on main since M13 (fa09f8f); no published
  release contained it, because 0.2.0a1 decodes with pysam. RFC 0007 made it
  worse by copying such frames. The filter now parses each frame, inflates with
  libdeflater into exactly ISIZE bytes, requires the produced length to equal
  ISIZE and checks the CRC over those bytes, with buffers cleared on failure.
  Six regression cases (including the review's layouts) fail at 1 and 3
  threads in both framings and through `filter_bam`, against a zlib-rs oracle
  independent of noodles and libdeflate. Bytes after the final deflate block
  inside a frame are still accepted, as HTSlib does; this is documented in
  RFC 0007. Local macOS: 70 Rust, 228 Python and 105 recovery tests pass; the
  informal timing re-check moved by at most ~0.04 in paired ratio.
- **A4 harness and pilot:** `tools/check_envelope.py` implements the declared
  envelope matrix, and `--pilot` is schema-barred from carrying labels or
  claims. The local macOS pilot (diagnostic, [evidence](evidence/2026-12-20-m14-envelope-pilot/macos-pilot.json))
  estimates the full matrix at 157–170 minutes per runner, beyond one CI job.
  Decisions made before any reported run: amendment A1 keeps rounds, clients,
  accounting and labels, but reduces cells. C2 covers both sizes × L0,
  R20-100, R80-25 and R200-100. C3 resets run at 1,000,000 records only,
  because the 100,000-record source is one 4 MiB chunk and recovery cannot
  reuse anything there. Stalls run at 100,000 records. The frozen 0.2 wheel
  joins C3 descriptively. samtools indexed remote uses the smaller of two
  non-reproducible warmups as B_ref, with its B_ic descriptive only. T_ic
  starts at the client-visible interruption the shaper forwards, not the
  gateway fire. The matrix runs in a separate manually dispatched workflow;
  the 100,000-record pilot stays in every push's checks.
- **First M14 CI results (source d5a9605; checks run
  [50673212892](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50673212892),
  envelope run [50673221414](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50673221414)):**
  - **C1, component (protocol v3):** All eight cells on both runners carry a
    benefit label against same-thread samtools 1.25. One-thread medians on
    ubuntu: one-percent 0.187 s vs 0.600 s, full 0.214 s vs 1.897 s; peak RSS
    2.5–2.9 MiB vs 10.3 MiB. Output is ~11% larger (retained loss). Copied
    blocks equal the eligible counts. [Results](../benchmarks/bam-native-filter-v3-results.md).
  - **C1, end to end (candidate efficiency matrix, loopback):** Against samtools
    indexed remote, million-record fast cells are 0.31 (ubuntu) and 0.59
    (macOS) in elapsed time, a benefit label; paced cells are 1.16 and 1.09 (no
    label). Million-record CPU is 0.38–0.43 against indexed remote and
    0.28–0.32 against htsget. Sampled client-tree RSS carries a cost label in
    all 16 cells against both samtools paths (2.26–2.35× on ubuntu, 3.31–4.52×
    on macOS). Every 100,000-record cell against indexed remote carries an
    elapsed cost label (start-up: 123 ms vs 20 ms on ubuntu fast); against
    htsget the 100,000-record paced cells have no label (1.21, 0.90). So C1
    holds for time at a million records and does not hold for memory or small
    queries. [Results](../benchmarks/bam-efficiency-candidate-results.md).
  - **Envelope (A1), ubuntu:** All four links passed the declared calibration
    bounds (reused exchanges within 0.78 ms; fresh R80-25 1.04 ms over). C2 does
    not hold: at a million records the candidate is level with samtools
    htsget (0.996–0.999) and slower than samtools indexed remote (1.05 at
    R20-100, 1.14 at R80-25, 1.41 at R200-100); at 100,000 records it is slower
    than both. CPU stays lower at a million records. C3 holds against a
    full-copy rerun at I25/I50/I75 (T_ic 0.54/0.43/0.26, B_ic 0.79/0.57/0.25),
    against a samtools htsget rerun only at I75 (T_ic 0.30, B_ic 0.44), and not
    against a samtools indexed rerun (T_ic 1.63–1.77; its I25 cells are invalid,
    `prefix_not_drained` and `client_visible_instant_missing`, because the client
    completed inside the interrupted attempt). [Results](../benchmarks/bam-envelope-results.md).
  - **Envelope, macOS:** All three shaped links failed calibration on the
    hosted runner (20 ms RTT measured ~110 ms), so every shaped macOS cell is
    invalid by rule and only unlabeled L0 comparisons exist; C2 labels exist
    only on ubuntu. The 240 failed macOS observations are all C3 and stall
    observations on the failed link.
  - **Next:** The remote gap matches per-request connection cost: the
    candidate, like samtools htsget, opens a new connection for each of its 8–9
    htsget requests, while samtools indexed remote uses 4–5 requests on 3–4
    connections. C-1 (one idle connection per origin) goes
    first, then C-2; client start-up and RSS remain open for B6. The macOS
    shaper precision is investigated separately.
- **Shaper precision on Darwin (6bec08d):** The macOS calibration failures
  match Darwin timer coalescing. When the shaper ran under a utility or
  background QoS clamp, its timed waits woke tens of milliseconds late, which
  reproduces the 2–5× RTT exchanges and the low R200-100 rate locally. On
  Darwin the shaper now waits on kqueue `EVFILT_TIMER` with `NOTE_CRITICAL`
  against absolute monotonic deadlines. Linux is unchanged, and so are byte
  transparency, interruption offsets and the declared calibration bounds.
  Calibration now records host timer overshoot and the Darwin background state.
  This is a local result only: a hosted macOS run has not yet passed
  calibration. **Limit:** the same clamp may also slow the measured clients
  on hosted macOS. Macro wall-time comparisons there stay labeled per runner
  and are not pooled with Linux, and the recorded timer evidence is reported
  with each macOS envelope run.
- **C-1 implemented as a candidate, not yet accepted ([RFC 0004 phase 2](../rfcs/0004-bounded-native-transport-reuse.md#phase-2-specification-m14-c-1)):**
  - Each native Client owner holds an LRU cache of at most four pinned HTTP/1.1
    clients, each keeping one idle socket.
  - The cache key is origin + admitted address set + credential class.
  - Control and data use separate entries, so the control token never shares a
    socket with ticket-directed requests. This costs one handshake per query
    whose ticket and data share an origin, and is kept for threat T02.
  - A data request is pooled only if its headers are limited to `Range`,
    `If-Match` and GeneWire's `Accept-Encoding`. Any other ticket header gets a
    fresh unpooled client.
  - The socket bound is 4 idle + 4 busy + pending background connects, each
    limited by `connect_timeout`.
  - hyper re-pools a socket before GeneWire's peer check. Every later response
    is checked again, so the check still fails closed.
  - The stale-socket race (FIN after checkout) ends in either hyper's
    unsent-request resend or a counted GeneWire retry. It has no deterministic
    test and is recorded as untested.
  - Local gates pass, including 20 transport-reuse integration tests, so the
    change is a candidate. The per-change envelope run against `d5a9605` and
    the 20% rule decide acceptance.
- **C-1 per-change envelope (run 50757716105, efef10c vs d5a9605):** C-1 is
  not accepted as measured.
  - **Benefit on both runners:** R80-25 and R200-100 at 100,000 records
    (0.63–0.75) and R200-100 at 1,000,000 records (0.76–0.77).
  - **Cost on ubuntu only:** loopback L0 is 1.97 at 100,000 records and 1.35
    at 1,000,000 records, about +130–170 ms with high variance. The working
    hypothesis is a delayed-ACK and Nagle stall on reused sockets; it is
    being diagnosed, and the fix will be client-side.
  - **Unchanged:** C2 still does not hold, at 1.08–1.16 against indexed
    remote at 1,000,000 records. C3 verdicts are the same as the baseline.
  - **Shaper fix:** this run is the first with valid macOS shaped links, so
    the Darwin shaper fix is verified on hosted macOS.
  - [Result](../benchmarks/bam-envelope-c1-results.md).
- **C-1 loopback cost diagnosed; client fix and amendment A2:** The ubuntu L0
  cost is Nagle on the server plus Linux delayed ACK on a reused connection.
  The server sends the response head and a small body separately, and holds
  the body until the head is ACKed. A reused Linux socket delays that ACK by
  about 40 ms, while a fresh socket ACKs at once. In a local Linux container
  this measured about 42 ms per small response, against 0.2–0.5 ms on a fresh
  socket. These are informal observations; no report is retained.
  - **Which socket stalled in CI:** the delayed ACK came from the shaper's
    upstream socket, which is reused one-to-one with each client connection,
    so it stalled every reused client connection. The pinned htsget-axum
    server also writes a response head as a separate segment, so the cost is
    real for the product.
  - **Product fix ([RFC 0004](../rfcs/0004-bounded-native-transport-reuse.md)):**
    on Linux, the client sets `TCP_QUICKACK` after each response head that
    arrives on a reused pooled socket.
    - The socket is found through a background scan of `/proc/self/fd`,
      cached with LRU eviction, and re-checked by address before each use.
    - It never reads, writes or closes the descriptor. These are the first
      `unsafe` blocks in the project, recorded under T10.
  - **Harness rule, a declared correction ([A2](../benchmarks/bam-envelope.md)):**
    on Linux, the shaper's upstream socket now ACKs every receive at once,
    for every client.
    - An earlier relay that paced these ACKs by the client's own ACKs was
      rejected after review: at RTT/2 ≥ 40 ms the shaper's own timer ACKs
      first, so the relay could not model client timing there.
    - Under A2 the harness charges no Nagle wait to any client, samtools
      included. The real-world cost and the fix are measured separately and
      directly against the server by the manual ack-diagnostic workflow.
    - Absolute Linux times from earlier envelope runs are not comparable
      with A2 runs.
  - **Unverified:** the native flush has not yet run on Linux.
- **C-1 accepted (run 50782748165 under A2; 58178e7 vs d5a9605):**
  - **Benefit on both runners:** R80-25 and R200-100 at 100,000 records
    (0.63–0.76) and R200-100 at 1,000,000 records (0.76–0.77). On ubuntu,
    R20-100 at 100,000 records is also a benefit (0.75).
  - **No cost cell.** The ubuntu L0 cells are now 0.84 and 0.93. Peak RSS is
    unchanged.
  - **Cause and fix confirmed directly on ubuntu** by diagnostic run
    50782742242, against the test server and the pinned htsget-axum: about
    41 ms per small response without the flush, 0.1–0.7 ms with it. The
    native client measured 41.0 ms against 0.25 ms.
  - **Unchanged:** C2 still does not hold (0.98–1.17 against indexed remote
    at 1,000,000 records); C3 verdicts are the same.
  - **Next:** C-1 at 58178e7 becomes the previous candidate for C-2.
  - [Result](../benchmarks/bam-envelope-c1-results.md).
- **C-2 implemented as a candidate, not yet accepted ([RFC 0008](../rfcs/0008-bounded-parallel-ranges.md)):**
  - **Concurrency:** one query keeps up to `parallel_ranges` htsget data
    requests in flight (default 3, valid 1–4; 1 behaves as C-1) and delivers
    bytes strictly in ticket order.
  - **Prefetch memory:**
    - Prefetched bytes are copied into owned allocations of at most 64 KiB.
    - The credit (at most 512 KiB) is charged per allocation, inside the
      unchanged 2 MiB per-query payload window.
    - An independent review found the first version retained hyper's read
      buffers, about 697 MB for 100 KB prefetched from a hostile server.
      After the fix the same probe measures about 2 MB.
  - **Unchanged:** every response is validated as before, control and data
    stay separate, and retries run in ticket order within the same attempt
    budget.
  - **Lifecycle:** close waits for every prefetch task through a tracker and
    reports a panic.
  - **Sockets:** the data-entry idle bound rises to p sockets per entry, and
    the Linux ACK cache is sized from the RFC 0008 bound (32 entries).
  - **Open points:**
    - the Linux ACK paths after the merge are confirmed only by CI;
    - no RSS test is in the gate;
    - the `Client::close` InvalidState race is pre-existing and documented.
  - **Acceptance:** the per-change envelope against the accepted C-1
    (58178e7) decides.
- **C-2 accepted (run 50796966408 under A2; 8d44524 vs C-1 at 58178e7):**
  - **Benefit on both runners:** R20-100, R80-25 and R200-100 at 100,000
    records (0.56–0.70), and R200-100 at 1,000,000 records (0.73–0.74). On
    macOS, L0 at 100,000 records is also a benefit (0.78).
  - **No cost cell.** RSS and CPU are unchanged.
  - **C2 still does not hold.** Against samtools indexed remote, C-2 is
    0.81–0.98 on R20-100 and R200-100 and 1.03–1.28 on R80-25. Against
    samtools htsget, every shaped cell is at most 0.92.
  - **C3** verdicts are unchanged.
  - [Result](../benchmarks/bam-envelope-c2-results.md).
- **Next phase C items, recorded before implementation from the C-2
  evidence:**
  - **The gap:** on R80-25 at 100,000 records, C-2 makes 9 requests on 4
    connections, against samtools indexed remote's 4 requests on 3. The
    remaining time beyond the ~0.58 s transfer is a chain of round trips:
    control connect and ticket, a separate data handshake, then eight
    ranges at most three in flight.
  - **C-4, range coalescing:** merge ticket data blocks that address
    adjacent or overlapping byte ranges of the same URL and origin, with
    identical admitted headers, into fewer range requests. Every block's
    bytes and validators stay checked as before. The expected effect is
    fewer round trips and connections.
  - **C-5, data pre-connect:** while the ticket request is in flight, open a
    data-class socket to the service origin. No request is sent. The data
    entry and the credential separation stay unchanged, and the connect is
    bounded like a background connect and wasted if the data is elsewhere.
    The expected effect is to remove the data handshake from the critical
    path.
  - **C-3, fetch/decode overlap and the ~30 ms relay residual:** follows
    C-4 and C-5. It targets loopback and short-RTT cells.
  - **Measurement:** each item is measured per change against the last
    accepted candidate, under the unchanged 20% rule. Losses are retained.
- **C-4 not built (negative result retained):** the pinned htsget-rs server
  merges overlapping or touching byte ranges before it builds a ticket
  (`BytesPosition::merge_all`). Every envelope ticket therefore has the same
  URL, origin and headers but no adjacent or overlapping block pair, and a
  zero-gap coalescing rule would remove no request.
  - **Gap rules, by arithmetic only:** at 100,000 records nothing merges
    below a 74,376-byte gap; merging across gaps would add 8–20% discarded
    bytes. At R80-25 that is about 49–186 ms of extra transfer, for round
    trips that C-2 already overlaps.
  - **Scope:** this is one server and one fixture family. A server that
    splits ranges into adjacent pieces could reopen C-4.
  - [Evidence](../benchmarks/htsget-ticket-ranges.md), informal and not a
    claim.
- **C-2 credit counter race fixed (checks run 50818066156 failure):**
  - **Symptom:** on ubuntu, `peak_prefetch_bytes` read 534,288 against the
    524,288-byte credit.
  - **Cause:** `Buffer::pop` and `Buffer::drop` returned credit permits before
    removing the charge from the prefetch counter, so a woken prefetch task
    could charge its allocation in between.
  - **Scope:** only the counter overcounted. Real owned allocations were
    always covered by held permits.
  - **Fix:** the charge is now removed first. Debug builds assert
    `prefetched ≤ granted` and `current_payload_bytes ≤ PAYLOAD_WINDOW` at
    every change.
  - **Tests:** a deterministic test reproduces the old interleaving, and a
    one-byte peak test with a wrong expectation was corrected.
  - **Acceptance:** C-2's acceptance stands. The fix changes the order of two
    counter updates, not when data is fetched.
- **C-5 rejected (run 50818078604; branch m14-c5-candidate 936c7b1 vs C-2
  at 8d44524):**
  - **Measurement:** no benefit cell and no cost cell on either runner; the
    best cells are 0.88–0.89 at R80-25 with 100,000 records.
  - **Review:** found no security defect, but one confirmed availability
    regression. When the service has several addresses and one does not
    answer, queries fail.
  - **Decision:** C-5 is not merged into main. C-2 remains the accepted
    candidate. [Result](../benchmarks/bam-envelope-c5-results.md).
- **M14 order after the current-main trace (informal,
  [trace](../benchmarks/bam-job-stages.md#current-main-trace-2026-12-21)):**
  - **Evidence:** on one laptop at 100,000 records the job took 100.9 ms.
    Interpreter start, import, parser build and exit took 79.6 ms; the bare
    interpreter is 23.6 ms of that. Streaming took 17.5 ms against 7.9 ms
    fetch and about 8.5 ms decode, so the relay residual is at most about
    9 ms, down from about 30 ms in A3. At 1,000,000 records the job is
    decoder-bound.
  - **B6 continues first:** remove import cost from the `fetch` path without
    behavior change (deferred `tempfile`/`shutil`, `hashlib` and other
    modules not needed before their first use). Its ceiling is the ~49 ms of
    import above the bare interpreter.
  - **B7 added (candidate, design first):** a native `fetch` entry point
    that runs the job without a CPython interpreter, removing the
    interpreter floor as well. It must keep the job contract (configuration,
    receipts, no-overwrite publication, supervision, cancellation, sanitized
    reports and exit codes) and the Python API. It needs an RFC and its own
    behavior and failure checks before any implementation; B6 does not wait
    for it.
  - **C-3 is lowered:** at most ~9 ms remains at 100,000 records and its
    critical-path share was not isolated. It stays open for later.
  - Each change is still accepted or rejected by its own per-change
    envelope run.
- **RFC 0009 drafted (proposed, not implemented):**
  [native fetch entry point](../rfcs/0009-native-fetch-entry-point.md).
  - **Design:** a separate native executable for `fetch --config` only. The
    decoder stays a separate child process; only the supervisor moves to
    Rust. There is no fallback in either direction, and a shared contract
    (J1–J13) with a differential corpus keeps the two paths from drifting.
  - **Its own estimate:** a fixed saving reaches the 0.8 bar only where it
    is at least 20% of the cell median. That is plausible in L0 cells and
    perhaps R20-100 at 100,000 records, not in R80-25 or R200-100. B7 is
    therefore not expected to make C2 hold against samtools in shaped cells.
  - **Order:** implementation waits for the B6 envelope result, because B6
    removes part of the same cost and so changes B7's remaining headroom.
    The prerequisite alignments P1–P6, three of which narrow what Python
    accepts, each need their own recorded decision first.
- **B6 import trimming not accepted (run 50841825517; 454ad76 vs C-2 with
  the counter fix at 15b5402):**
  - **Measurement:** no benefit cell and no cost cell on either runner.
    Elapsed is 0.94–1.00. The job got about 5–7 ms faster on ubuntu and
    3–14 ms faster on macOS. Peak client RSS is 0.80–0.81 on ubuntu, a
    secondary metric that cannot qualify a change on its own.
  - **Decision:** the code is reverted on main. Its private replacement for
    `tempfile.mkstemp` duplicates standard-library code on the security
    path, and a gain of this size does not justify carrying it. C-2 remains
    the accepted candidate. [Result](../benchmarks/bam-envelope-b6-results.md).
  - **Boundary result, not a claim:** the run reports C2 holding in one
    cell, ubuntu at 1,000,000 records on R200-100, at 0.796 against samtools
    indexed remote. The C-2 run gave 0.809 in the same cell, B6 over C-2 is
    1.00 there, macOS gives 0.84, and the measured commit is reverted. It is
    not stated as a project claim unless a run of an accepted candidate
    repeats it.
  - **B7 thresholds from this run's medians (ubuntu, 100,000 records,
    R20-100):** C2 against samtools indexed remote needs at least 44 ms
    removed, and a per-change benefit needs at least 61 ms. The ubuntu L0
    gap to samtools is 67.7 ms. On macOS, C2 in the same cell needs at least
    95 ms removed, against an L0 gap of 106 ms. B7 can reach these only if
    it removes nearly all the interpreter cost; this is a threshold, not a
    prediction.
- **B7 approved for implementation (owner, 2026-12-21); RFC 0009 open
  questions decided:**
  - **P1:** the pysam gate is dropped for `fetch` in Python first. `recover`
    keeps its gate, and that is out of B7's scope.
  - **P2/P3:** Python narrows to the shared grammar before any field check.
    That grammar is RFC 8259 JSON in UTF-8 with no BOM, no non-finite
    numbers, no lone surrogates, bounded depth and duplicate keys rejected,
    and addresses in the core `IpAddr` grammar (no scope IDs). Violations
    are `InvalidConfig`/`schema`, exit 2. This narrowing is a recorded
    behavior change with a changelog entry.
  - **P4:** the documented divergence is accepted. A native signal before
    the client exists is cancellation before admission.
  - **P5:** the native report keeps `python_output_copy_bytes` and reports 0.
  - **P6:** a non-UTF-8 token value is `InvalidConfig`/`control_token_env`,
    exit 2, in both entry points; Python changes first.
  - **Scope:** phase 1 handles only `genewire-fetch --config PATH`,
    `--version` and `--help`, installed in the package directory. There is
    no PATH entry and no native `genewire` front binary yet. Manifest fetch
    is `Unsupported` natively.
  - **Isolation:** the decoder stays a separate process.
  - **Fault injection:** any fault-injection seams exist only behind a
    Cargo feature in a separate test build. The packaging check proves the
    product binary lacks them.
  - **Both implementations:** both stay supported until a later decision.
  - **Name:** `genewire-fetch`.
  - **Measurement:** the comparator is the last accepted candidate at run
    time, C-2 today. L0 cells never carry labels. An envelope amendment
    declaring the native client's command line comes before the run.
