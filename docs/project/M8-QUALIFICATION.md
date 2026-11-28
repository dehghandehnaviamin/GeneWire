# M8 independent batch qualification

State: local implementation and behavior checks, 2026-11-29; fresh final-source
Linux/macOS qualification pending. [RFC 0004](../rfcs/0004-independent-bam-batches.md)
is the contract. This work is candidate 0.2.0a1; public 0.1.0a1 is unchanged.

Nine new tests exercise complete configuration/credential preflight, plan
schema/size/private-file failures, output/workspace/input and alias/ancestor
collisions, bounded admission, one-job failure isolation, input-order reports,
accepted-output network-free/inode-preserving retry, pre-cancellation and actual
SIGINT/SIGTERM in fresh CLI processes. The original synthetic reference workflow
checks both intended outputs before atomically admitting an aggregate count;
its negative control cannot publish an aggregate for a failed batch.

The local source-derived 0.2.0a1 wheel installed outside the checkout and ran both
the existing lifecycle and new batch analysis example successfully with pinned
Rust 1.93.0 and locked optional analysis requirements. This first package check
was exploratory before the final test/README freeze; it is not the final
source-bound qualification. The final CI run must rebuild and qualify exact
committed inputs and expose installed batch/competitive gates in its composite.

Budgets remain per job. The bound limits concurrently executing independent
clients, not total decoder/application RSS or all filesystem calls. No merged
region semantics, distributed scheduling, exactly-once guarantee or real adopter
is claimed. Inspect per-job output/sync/cleanup even if the batch fails.

## Frozen local gate

The final local inputs passed 47 Rust and 122 Python/native tests without skips,
then the repeated 74-case job harness with eight batch observations. The final
source-derived wheel/installed batch workflow and license check passed.
[Raw reports](evidence/2026-11-29-m8/summary.json) bind 60 inputs and artifact
hashes. The initial full run had one historical-version negative-control failure;
its in-memory fixture version was corrected, the six guard tests and fresh full
122-case suite passed. Final Linux/macOS CI and complete comparative/composite
gates remain pending; no new candidate release is claimed.

## Observed Linux/macOS exit

Source `6fbcac24c52c1b7d763597928c4f98f34368bd12` passed
[run 46200650409](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46200650409)
on both observed targets: each 47 Rust and 122 Python/native tests, repeated
74-case job subset, no skips. All ten composite gates and 192 actual installed-
wheel comparative observations per runner passed. Twenty exact reports, four
GitHub ZIP digests and eight candidate files match 60 historical source inputs.
[Permanent evidence](evidence/ci-46200650409/summary.json) includes actual Rust 1.93.0
metadata/embedded std revision and annotations: no warnings, only macOS capacity
notice. M8 is complete in its D027 scope. Candidate 0.2.0a1 remains unpublished;
M10 changes are a separate later qualification and cannot inherit these results.
