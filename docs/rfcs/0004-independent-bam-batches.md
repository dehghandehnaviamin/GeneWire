# RFC 0004 — Bounded independent BAM batch jobs

State: D027 M8 implementation contract. The batch unit is an existing independent
recoverable job, not merged multi-region output or distributed acknowledgement.

A mode-0600 owner-private regular single-link version-1 plan contains ordered
paths to at most 64 private job configurations and a maximum parallelism of 1–4
(default 2). Relative paths resolve from the plan's parent. The plan is bounded
at 64 KiB and rejects duplicate/unknown keys and invalid scalar values. Reports
identify jobs by input index, not by genomic identifiers, URLs or filesystem paths.

Before any workspace/network effects, parse all job configurations, verify native
admission/required credentials and reject overlapping destinations/workspaces/
cache paths or any output overlapping a plan/config/manifest input. Store parsed
configurations for execution rather than reread changed files after preflight.
Threads create independent clients only within the active concurrency bound.
There is no unbounded queued submission or transfer engine separate from the
existing recovery/analysis/native APIs.

One failed job does not cancel independent successful work. The summary remains
in input order, contains every success/failure/not-started cancellation and exposes
cleanup separately from output acceptance. A common token propagates to all
active operations; after cancellation no new job is admitted. Already accepted
publication is preserved. A later invocation recovers accepted jobs without new
requests and retries incomplete jobs under their original individual contracts.

The synthetic reference workflow verifies all intended BAM outputs before
publishing an aggregate analysis result. A partial batch is not a complete
analysis. It demonstrates executable integration, not an actual production adopter.
Qualification covers bad-later-config preflight, path aliases/ancestors and input
collisions, concurrency maximum, mixed success/failure, real cancellation,
accepted-job network-free retry and the installed command/workflow. Time/storage
budgets are per job; total application/decoder/process RSS is measured rather
than claimed universally bounded by the native payload window.
