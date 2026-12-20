# Project status

**Experimental — scoped M3–M12 complete; public 0.2 verified; D030 M13 in progress**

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
| Current engineering cycle | D030 M13 native decode in progress | The RFC 0006 native filter is the product decoder locally. Its [component study](../benchmarks/bam-native-filter-results.md) shows about 0.25× the pysam worker's elapsed time in every query (20% rule met), and lower median elapsed than samtools 1.25 in every cell (descriptive). Source 295eda0 passed Linux/macOS CI with the same elapsed/CPU pattern ([46286821703](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46286821703)). Its Linux RSS was invalid (inherited `ru_maxrss`), so [protocol v2](../benchmarks/bam-native-filter-v2.md) measures through a launcher. The v2 run is local macOS only; v2 CI is pending. D031 records the M14 claim targets and phases; M14 phase A has started. [Performance cycle](PERFORMANCE-CYCLE.md) |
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

Earlier snapshots, D013 through the M12 no-go, are preserved in
[STATUS-HISTORY.md](STATUS-HISTORY.md).
