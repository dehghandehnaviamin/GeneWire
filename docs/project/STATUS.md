# Project status

**Experimental — scoped M3–M12 complete; public 0.2 verified; M13 planned**

Snapshot: 2026-11-29. Status must be updated when verified evidence changes.

| Area | State | Evidence or next gate |
| --- | --- | --- |
| Public repository | Created | [GeneWire](https://github.com/dehghandehnaviamin/GeneWire) |
| Branding and community documentation | Published in bootstrap | README, local assets, policies and templates |
| License decision | Approved for bootstrap | Apache-2.0 for original project material; see DECISIONS |
| Bootstrap publication | Verified | [4549e772eab116b3ec0c1566ecd33e7ebae630a2](https://github.com/dehghandehnaviamin/GeneWire/commit/4549e772eab116b3ec0c1566ecd33e7ebae630a2); remote main rechecked before M0 |
| Bootstrap owner review | Approved to proceed to M0 | Owner instructed start after the post-push report, 2026-11-26 |
| Lead use case | Owner selected | Regional retrieval and streaming for analysis tools |
| Technology direction | Owner selected | Rust core; Python can provide high-level integration |
| M0 research | Published; direction accepted for M1 | [5e28a62](https://github.com/dehghandehnaviamin/GeneWire/commit/5e28a6283fed0445b89c09df17c3ec3087a6c5ec); no independent domain sign-off or experiments |
| M1 design | Direction adopted for local prototype | [RFC 0001](../rfcs/0001-regional-streaming-profile.md); complete contract remains provisional |
| M2 reference implementation | Narrow engineering gate complete | Rust/Python byte reader and supervised BAM adapter; [exit evidence and limits](CI-VALIDATION.md) |
| M3 recovery | Scoped BAM operational contract adopted under D026 | [RFC 0002](../rfcs/0002-recoverable-bam-jobs.md) and [evidence](M3-LOCAL.md); complete-source reuse and publication receipts; broader recovery deferred |
| M3 workspace/storage follow-up | Published and checked on observed Linux/macOS runners | Existing-job inspection, accepted-output recovery, recoverable source release and expanded BAM truth; [contract evidence](M3-LOCAL.md#admission-accepted-result-and-contract-qualification) |
| Testing and CI | Complete M11 studies qualified on observed Linux/macOS runners | Source 361afd5 passed 51 Rust/167 Python tests per runner, repeated 104 and 192 candidate comparative observations; additional 288 fetch/144 component/264 lifecycle operations and all gates pass in [46244318956](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46244318956); no skips/ResourceWarnings, macOS capacity notice only |
| Correctness evaluation | Controlled oracles and negative controls exercised | Q1–Q5 and B01–B16 span/flag/multiplicity/field cases, independent indexed HTSlib paths and source-bound failure evidence; broader formats/query shapes remain undefined |
| Current engineering cycle | D029 M11 complete; M12 phase-A no-go verified | [M11 exact CI evidence](M11-QUALIFICATION.md#complete-m11-ci-qualification) preserves stronger baseline losses; [M12 paired no-go](M12-QUALIFICATION.md#phase-a-configuration-cache-no-go) retains 216 observations and its exact rejected candidate passed Linux/macOS CI in [46270595522](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46270595522); M13 remains unstarted |
| Performance and interoperability | Repeated correctness-gated observations | Q1–Q5 independent server/HTSlib; three repetitions of 1/16/64 MiB in two retention modes and a 60,000-record BAM lifecycle; no speed ranking or full resource certification |
| Release and security support | Public experimental 0.2.0a1; development 0.3.0a1 | [M10 exact bytes and verification follow-up](M10-QUALIFICATION.md); corrected remote public-install evidence verified; observed CPython 3.14 targets only; no production readiness |

Diagrams show the design target and partial local components. Only the behavior
in the M2/M3 ledgers has evidence; broader format support remains prospective.
[Local setup and checks](../development.md) work in the recorded environment.
A proposed lifecycle is not a stable protocol or complete implementation claim.

## Evidence policy

Use `Proposed`, `Under research`, `Planned`, `In development`, `Implemented`, and
`Verified` deliberately. Call a capability verified only when the applicable
checks and their scope are recorded. Distinguish local preparation, a local
commit, remote publication, and deployment; none implies another.

Keep immutable initial-publication evidence outside its own commit to avoid
self-referential commit hashes. The bootstrap SHA above is now known and can be
recorded in this later research update.

M0 was published and then merged into GitHub main through PR #5 at 4f765fc.
On 2026-11-27 the owner explicitly requested integrating all prepared branches
into main and pushing main. M1 b684087 and the local M2 history through 8c8b132
are now integrated on main at merge commit e9be690. Original commits and branches
are retained. The integrated source tree matches the tested prototype; the
remaining changes record publication authorization and integration status.

The main publication was verified at bb6eba53e832ce030e8b9911fe02670a58f8cfb8:
all 70 file hashes matched the local tree, and no Actions workflow/run existed.
On 2026-11-27, the owner raised issue maintenance; #1–#3 were reconciled and closed
as published documentation deliverables. #4 remains open for independent domain
feedback. See D013 and the task register for the scope of those closures.
No release or deployment is included. That publication did not supply real-server
or performance evidence; later local evidence is distinguished below.

The owner's subsequent M2 instruction continued local development under D014.
Ticket retries and richer failure reports have local executable evidence; these
changes are not part of the previously verified remote publication.

Under D015 the owner instructed continued development and will arrange the final
university review. The local tree now includes the supervised BAM path,
failure/race/cleanup tests, configured CA/TLS and IPv6 checks, independently run
htsget-rs/HTSlib comparison and source-bound resource reports. CI is prepared
locally but has no verified remote run. Full memory/copy/dependency qualification
and further failure/lifetime variants remain. M2 and scientific review are not
marked complete; no new push, release or deployment occurred.

The [university review handoff](UNIVERSITY-REVIEW.md) identifies the current
demonstration, original truth cases, reproducible evidence and review questions.

D016 authorizes publishing the prepared M2 work and necessary follow-up fixes.
D017 adds explicit accepted-payload/output-copy counters and actual process
failure checks. The initial implementation is preserved at f4d8866. Publication
and CI results will be appended when observed; no release/deployment is included.

**D018 verified update:** f4d8866 and da92bc9 were pushed to main. The complete
Linux/macOS workflow for da92bc9 succeeded; downloaded artifacts matched its
source hashes, tiny truth and payload/copy gates. The narrow M2 reference exit
is complete, with the [scope and permanent raw evidence](CI-VALIDATION.md)
recorded. Earlier pending/local-only statements above describe their respective
snapshots. M3–M6 remain planned and university review remains pending. No software
release or deployment has occurred.

**D019 verified update:** dc46c2b upgrades the four action pins to declared
Node.js 24 runtimes. Fresh run 46021619658 succeeded on both runners with the same
test counts, source-checked Q1–Q5 and resource gates. The Node.js 20 warnings are
absent; the macOS hosted-capacity notice remains. The final evidence-only update
does not change the tested implementation or workflow; no later milestone starts.

**D020 local M3 update:** The owner's subsequent instruction starts the recovery
increment in RFC 0002. The local tree now contains private locked receipts,
SHA-256-pinned full input spools and recoverable no-overwrite result publication.
Local Python/native and Rust suites plus process/storage fault evidence are
recorded in the M3 ledger. The earlier CI result qualifies its historical M2
revision; this new increment has not been pushed or observed in remote CI.
Full M3, power-loss durability and scientific review remain open.

**D021 verified M3 publication:** a32062f, a06ccc2 and the retry-test fixture fix
87732e7 are published on main. The fresh workflow for 87732e7 succeeded on both
observed runners. Recovery, independent-server and resource JSON matched its
source hashes and are [archived](CI-VALIDATION.md#m3-verified-source-bam-jobs).
The first failed macOS run is preserved as a separate observation. This closes
publication/CI qualification of the first job subset, not full M3, broader
platform qualification, scientific review or release approval.

**D022 current workflow:** The owner moved external scientific review to an
optional post-stable side task. It is not a milestone, development or release
prerequisite. Earlier references above are historical snapshots; the current
engineering gates are executable correctness, failure handling, interoperability
and stability. Routine reports should focus on those gates.

**D023 continuation:** The current M3 job-lifecycle increment adds explicit
Cancellation tokens, native-read interruption, cancellable hashing/supervision
and a serialized output-publication boundary. Local evidence and subsequent CI
qualification are tracked in the M3 ledger; the 87732e7 run remains historical
evidence for the preceding version.

**D023 verified continuation:** 7f15c77 is published on main and passed the fresh
Linux/macOS run 46039605642. The cancellation/publication/cleanup cases and
existing recovery, independent-server and resource gates passed. Source-bound
reports are [archived](CI-VALIDATION.md#m3-cooperative-cancellation). The final
evidence update preserves the tested implementation and workflow; full M3 remains
open for its separately listed engineering gates.

**D024 local follow-up:** Existing-workspace inspection and explicit safe source
release are implemented with Releasing/Released receipts and the stable job lock.
The complete 81-case Python/native suite, 47 Rust tests and repeated 47-case job
harness passed locally without skips; 48 storage points each passed SIGKILL and
EIO retry, plus 12 file-I/O faults. Independent-server/resource regressions passed.
Source-bound reports are in the [M3 ledger](M3-LOCAL.md#workspace-and-storage-follow-up).
Publication/CI qualification for this increment remains pending; older CI reports
do not qualify these new changes. Full M3 remains open.

**D024 verified publication:** e599df7 is published on main and passed the fresh
Linux/macOS run 46068024173. Both runners passed all counts/gates above, including
108 storage observations. The six downloaded reports matched all 31 source inputs;
ZIP digests matched GitHub metadata. [Archived evidence](CI-VALIDATION.md#m3-workspace-management-and-storage-faults)
records actual runner results and annotations. The final evidence-only update
preserves the tested implementation/build/workflow/assets. Full M3 remains open.

**D025 autonomous qualification:** The owner authorized exhausting defined work
without repeated confirmation. Local admission/Committed recovery fixes,
B01–B16 BAM controls and the structural C01–C30 reference index are complete:
88 Python/native and 47 Rust tests passed; the repeated 54-case job harness and
independent-server/resource checks passed. Fresh CI qualification remains pending.
The [contract review and planning boundary](CONTRACT-REVIEW.md) separates the
completed concrete RFC 0002 backlog from undefined full-M3 and later scope.

**D025 verified boundary:** d27beca passed run 46072529338 on both observed
runners with the counts above, all 108 storage and 16 semantic observations,
nine workspace observations, independent-server/resource gates and the 30-case
structural reference index (zero behavior tests executed by that index). All
eight downloaded reports matched 35 source inputs and both ZIP digests matched
GitHub metadata. [Permanent evidence](CI-VALIDATION.md#m3-accepted-output-and-contract-qualification)
is archived. The current defined BAM-job implementation/failure tasks are done;
the owner's requested stopping point for milestone replanning is reached. Full
M3 and M4–M6 are not declared complete; the cosmetic social-preview side task
remains unverified. The final evidence update preserves tested code/build/
workflow/vector/assets and attributes success to the actual d27beca run.

**D026 in progress:** The owner approved the scoped M3–M6 cycle and autonomous
implementation/publication decisions. The [operational contract](../spec/bam-operational-contract.md)
adopts the tested BAM subset as this cycle's M3 exit. The CLI, source-derived
artifact/install checks, focused review and repeated workload gates are implemented;
final frozen-source local and fresh Linux/macOS evidence is still pending. Earlier
D025 planning-stop language is historical and superseded. Broader format/recovery
contracts remain deferred; no registry upload or deployment is included.

**D026 local gate passed:** 47 Rust, 106 Python/native and the repeated 65-case
job harness passed without skips, along with all nine 51-input source-bound
alpha reports. Isolated artifact installation, current advisory/license checks,
independent-server comparison and repeated measurements passed the composite gate.
[Local evidence](evidence/2026-11-28-alpha/summary.json) is preserved. Fresh CI and
candidate artifact download/hash qualification are the remaining cycle gates.

**D026 first CI attempt:** Ubuntu passed all candidate gates at 46b0a03; macOS
hit the demo test's 30-second outer watchdog. This is a failed two-runner run,
[preserved with verified Ubuntu artifacts](evidence/ci-46175406968/summary.json).
The aggregate watchdog is corrected without changing per-command operation
bounds; fresh local CLI and package checks passed. Corrected-source CI is pending.

**D026 qualified completion:** 6fd32a7 passed fresh run 46176221926 on both
observed runners. Each passed 47 Rust and 106 Python/native tests without skips,
then repeated 65 job cases. All candidate gates, 174-version OSV queries (no
advisory results at recorded times), 129-package license inventories, isolated
source-derived artifacts and repeated workloads passed. All 18 raw reports match
51 source inputs; four downloaded ZIP digests and eight candidate-file hashes
were verified. [Permanent summary](evidence/ci-46176221926/summary.json) records
actual jobs, artifacts, timings, platforms and annotations. Only the macOS
capacity notice remains; no warning/failure annotation remains in this run.

The corrected-source [local composite](evidence/2026-11-28-alpha-corrected/summary.json)
also passed. Its local OSV request returned HTTP 403 and is explicitly not counted
as success; it uses the byte-identical fresh same-source Ubuntu advisory report,
with its original timestamp/provenance. No report's source map or freshness was
rewritten. Earlier pending statements above are historical snapshots.

M3–M6 are complete only for D026's scope. GitHub milestones reflect that scope;
M0/M2 published narrow gates are closed and M1's broader provisional contract
remains open for next-cycle definition. Further engineering needs accepted
contracts/oracles for the [preserved next-cycle scope](../../ROADMAP.md#preserved-next-cycle-scope).
No registry upload, GitHub software release/tag or deployment occurred.

**D026 compiler refinement:** The source-derived wheels in the successful run
used the runner-default compiler, unlike the pinned native/dev checks. Embedded
standard-library revisions exposed this reproducibility gap. Rust 1.93.0 now
applies job-wide; package reports record actual compiler metadata and the
composite gate rejects drift. M5/M6 final qualification is reopened for this
stronger gate; earlier installed-artifact results remain historical, not erased.

**Final D026 compiler-pinned completion:** 915237e passed run 46177630775 on
both observed runners, each with 47 Rust, 107 Python/native and the repeated
65-case job subset, no skips. All nine gates passed. Actual package compiler
metadata and the embedded standard-library revision both match Rust 1.93.0.
All 18 raw reports, four ZIP digests and eight candidate files were checked and
[permanently archived](evidence/ci-46177630775/summary.json). Current advisory
queries again returned no result for 174 public versions at recorded times;
license inventories retained 129 packages. No warning/failure annotations remain;
macOS has only the capacity notice. M3–M6 are closed for D026's scope. Further
engineering needs next-cycle contracts/oracles; no registry/software release,
tag or deployment occurred. This supersedes the compiler-requalification status
above. Final documentation/evidence changes preserve tested source/build/workflow/
assets and attribute CI success to 915237e, not the subsequent evidence commit.

**D027 started:** The owner authorized benchmark-first execution through M10.
M7's first [qualified-wheel local comparison](evidence/2026-11-28-m7/summary.json)
passed 192 full-record observations with an immutable 0.1.0a1 client. Results do
not show a general speed/memory advantage over indexed HTSlib. Public distribution
is being prepared through OIDC with exact qualified bytes; no package/software
release has occurred yet. Current M8/M9/M10 contracts are in RFCs 0003/0004; their
implementation/CI gates remain open. Fresh comparative CI will select the final
public alpha snapshot, preserving all historical 915237e results as such.

**D027 M7 CI verified:** Source 7d82d53 passed run 46187225194 on both observed
targets: each 47 Rust, 113 Python/native tests, repeated 65-case subset and 192
qualified-wheel comparative observations. Twenty raw reports and all four ZIPs
are [archived](evidence/ci-46187225194/summary.json). Scoped PyPI publisher
registration is verified; actual upload/install remains pending. See
[M7 ledger](M7-QUALIFICATION.md). M8–M10 remain in development/planned.

**D027 M7 public exit verified:** 0.1.0a1 GitHub prerelease and PyPI distribution
contain unchanged 7d82d53/46187225194 artifacts. Publication run 46199737027
passed upload and both isolated public-install/lifecycle checks. Public bytes,
three ZIPs and four raw files are [archived](evidence/pypi-0.1.0a1/summary.json).
M7 is complete in scope. Current development continues as 0.2.0a1 for M8–M10;
these later features are not included in the published alpha.

**D027 M8 local gate:** Candidate 0.2.0a1 adds preflighted bounded independent
batches and a complete synthetic analysis example. Fresh 122 Python/native,
47 Rust and repeated 74-case job checks passed without skips; final source-bound
package/install and license checks passed. [Local evidence](evidence/2026-11-29-m8/summary.json)
binds 60 inputs. Fresh Linux/macOS/composite qualification remains pending.

**D027 M9 local gate:** Strict trusted manifests/producer and CLI query/version/
length/full/chunk binding pass 136 Python/native tests and repeated 88-case job
checks without skips. Twelve manifest observations and the installed producer/
workflow pass; [reports](evidence/2026-11-29-m9/summary.json) match 63 source inputs.
Native immutable-object ranges/cache remain M10 work; final CI is pending.

**D027 M8/M9 CI exits verified:** M8 6fbcac2 passed 46200650409 (47 Rust/122
Python, repeated 74) and M9 7b4f047 passed 46201449129 (47 Rust/136 Python,
repeated 88) on both targets. Each passed the full 192-observation installed-
artifact comparison and all ten gates; no skips/warnings. Both sets of 20 raw
reports/four ZIPs/eight files are archived against their own 60/63 source inputs.
M8 and M9 are complete; M10 native range/cache work is local and unqualified.
D028 authorizes defining and executing efficiency-focused milestones after M10.

**D027 M10 local implementation:** Native immutable ranges, verified private
chunk cache and existing BAM/output gates pass 51 Rust/152 Python tests and the
repeated 104-case harness (44 cache-storage and 34 resume observations), no skips.
The installed artifact gate caught a stale reused-target binary; fresh isolated
build/source-byte/API/workflow checks now pass. The exact fresh wheel passed a
separate 192-observation local comparison. [70-input evidence](evidence/2026-11-29-m10/summary.json)
retains failures/limits. Local OSV returned 403; final Linux/macOS/current-advisory
and composite qualification remains pending. M10 is not closed yet.

**D027 M10 verified exit:** Corrected 14971e8 passed both runners in 46207567423
with 51 Rust/152 Python tests, repeated 104 job cases and all ten gates each.
[Archived evidence](evidence/ci-46207567423/summary.json) verifies 20 raw reports,
four ZIP digests, eight files and 70 source inputs. All 192 comparative trials
per runner match full-record truth; no general latency/RSS lead follows. M10
is closed in scope. Earlier local/pending statements are historical. Public
0.2.0a1 upload/install remains separate; next-cycle replanning is authorized.

**D029 activated:** [M11–M14](EFFICIENCY-CYCLE.md) define the next autonomous
efficiency cycle. M11 is in progress; later transport/data optimizations are
hypotheses until measured correctness/effect or no-go gates pass. No CRAM/beta
contract is inferred. Version 0.2.0a1 public upload/install is tracked separately.

**Public verification correction:** 0.2.0a1 OIDC upload succeeded, but initial
46235514014 failed macOS installation and the additional-workflow reporter
overrode its public-file observations. The exact hash-locked macOS failure
reproduced locally, then passed with a refreshed genewire index. Corrected local
verification passes all three public-file hashes and all workflows; its new
provenance regression rejects the original tool. [Initial evidence](evidence/pypi-0.2.0a1-initial/summary.json)
retains the failure. Corrected remote verification is pending. Development is
now 0.3.0a1, with unchanged dependency versions and immutable public 0.2 bytes.

**Public 0.2 verified:** 46236899215 passed unchanged-byte preparation and both
independent public installations with all three features. [Exact public evidence](evidence/pypi-0.2.0a1/summary.json)
retains seven raw files, three ZIP digests and original release/registry hashes.
M7–M10 are complete in scope. Candidate 0.3 CI at ee194d7 is separate and pending;
M11 profiling/stronger-baseline qualification continues.

**D029 evidence update:** Early candidate 0.3 corrections at ee194d7 passed both
runners in 46236876110; all 20 reports/four ZIPs/eight files match 70 inputs.
The [local six-client baseline](../benchmarks/bam-efficiency-results.md) separately
retains 288 correct frozen-0.2 observations and its own 73-input source snapshot.
Standalone samtools is the stronger measured reference; no general latency/RSS
lead is established. M11 still needs component/cache/retry accounting and wider
measurement qualification before M12/M13 optimization.
