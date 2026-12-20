# GeneWire roadmap

**Current cycle: [D030 M13–M17](docs/project/PERFORMANCE-CYCLE.md) — native decode parity,
remote efficiency envelope, real public data, CRAM, presentation.** Earlier cycles
below are retained as history.

**M0 is published; M1 is the design basis. The narrow M2 reference gate is complete.**
D026 adopts that verified BAM-job subset as M3's exit for this cycle. M4–M6 now
target a usable, installable and qualified BAM alpha candidate. The owner selected regional retrieval/streaming, a Rust core
and Python high-level integration. The first subset and integration details
remain provisional beyond the implemented subset. The owner authorized local work
and delegated product/business decisions. This roadmap has evidence gates rather than delivery dates. Feasibility
may lead to a scope reduction, an extension of an existing standard, or a no-go.

| Milestone | Scope | Exit criteria |
| --- | --- | --- |
| M0 — Research and Feasibility | Regional use cases, constraints, existing standards, Rust/Python direction, evaluation plan | [Published desk review](docs/research/README.md); direction accepted for M1; domain review and experiments unclaimed |
| M1 — Protocol Specification | [RFC 0001](docs/rfcs/0001-regional-streaming-profile.md), client profile, lifecycle, boundaries, security and 30 candidate scenarios | Draft prepared; review subset/retry/consumer policy and budgets; no new binary wire format justified |
| M2 — Core Protocol | Rust/Python transport, supervised BAM adapter, real-server/HTSlib comparison, failure/race checks and payload/copy/RSS probes; [scope](docs/project/M2-LOCAL.md) | Complete for the narrow single-region BAM reference path: [observed Linux/macOS CI and exit gates](docs/project/CI-VALIDATION.md); full M1 conformance, broader qualification and scientific sign-off unclaimed |
| M3 — BAM operational contract | Adopt the verified single-region BAM/POSIX recovery subset and explicit limits | Complete for this cycle under D026 using D025 evidence; original broader recovery requirements remain next-cycle work |
| M4 — Complete BAM workflow | fetch/recover/inspect/clean CLI, private configuration, sanitized reports, cancellation and synthetic example | CLI success/failure/process tests and executable end-to-end lifecycle pass; no incomplete output accepted |
| M5 — Installable artifacts | Candidate 0.1.0a1, sdist-to-wheel build and isolated installation on CPython 3.14 / observed Linux x86_64 and macOS arm64 | Installed console script and job lifecycle pass outside the checkout; license/source contents and support metadata verified |
| M6 — Alpha preparation | Focused security/dependency review, repeated correctness-gated workload measurements, changelog/support/release documentation | Current advisory results and limits recorded; exact source/artifacts pass Linux/macOS CI; registry publication and deployment are separate from preparation |

## Sequence and review gates

The bootstrap's initial push was verified and the owner authorized M0 on
2026-11-26. After M0 publication, the owner instructed continuation into M1.
The owner subsequently instructed local M2 continuation and delegated product/business
decisions. M1 contracts are provisional beyond verified local behavior. Research precedes specification;
specification review precedes application or protocol implementation. Testing and
security review accompany implementation, while comparative benchmarking and
release preparation require a functioning, correctness-checked system.

External scientific review is an optional side task after a complete stable
version (D022), not a development, milestone or release prerequisite. Engineering
continues through executable correctness, failure, interoperability and stability
gates. Keep the optional handoff separate from routine progress reports.

There is no stable wire protocol or compatibility commitment yet. No release is
scheduled. Acceptance of an RFC does not make its feature implemented.

The [M0 recommendation](docs/research/feasibility-decision.md) is conditional go
for reuse-first design, with no demonstrated need yet for a new binary wire
protocol. Existing regional clients must be fair baselines. Choosing Rust does
not itself justify a transport change or establish an end-to-end speedup.

## Out of scope for the initial direction

Clinical decision-making, variant interpretation, replacing genomic formats,
hosting patient datasets, a new cryptographic primitive, and claims of regulatory
compliance. Existing transport, retrieval, encryption, and storage standards must
be evaluated before introducing new mechanisms.

Progress is tracked in [STATUS.md](docs/project/STATUS.md),
[TASKS.md](docs/project/TASKS.md), and GitHub milestones. Roadmap changes require
an explanation of new evidence and a decision record.

D025 authorized autonomous execution until replanning; D026 records the owner's
approval of the scoped M3–M6 cycle above. The [implemented-contract review](docs/project/CONTRACT-REVIEW.md)
identifies that boundary: D025 passed the final concrete RFC 0002 qualification.
The broader acknowledgement, storage and source identity contracts listed below
remain deferred. D026 defines executable acceptance criteria for this cycle's
M4–M6 workflow, artifacts and alpha preparation; it supersedes the earlier
planning stop without implying a new binary protocol or extra format.


## Preserved next-cycle scope

The original full recovery/format roadmap is deferred, not claimed complete.
D027 below implements a specific trusted-manifest and immutable-chunk subset;
it does not silently close the remaining generic requirements:
generic byte-offset and multi-object recovery, generic
acknowledgements, filesystem/device power-loss qualification, a production
consumer/completeness contract, CRAM/VCF/BCF/FASTA/FASTQ extensions and broader
platform/interpreter support. Each needs its own accepted contract and executable
oracle. No new binary protocol is justified by this alpha cycle.

## D026 observed cycle completion

[Run 46177630775](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46177630775)
qualified scoped M3–M6 at compiler-pinned 915237e. The [alpha ledger](docs/project/ALPHA-QUALIFICATION.md)
records tested source/artifacts, exact counts and limits. Further engineering
requires next-cycle contracts/oracles for the preserved scope above. Candidate
preparation does not include a registry/software release or deployment.

## D027 — Approved benchmark-first cycle through M10

| Milestone | Concrete scope | Exit gate |
| --- | --- | --- |
| M7 — Competitive evidence and alpha distribution | Four real BAM client baselines, predeclared controlled observations, qualified 0.1.0a1 GitHub/PyPI distribution | Correctness-gated randomized repeated results including losses/failures; exact published/installable bytes and provenance; no unsupported superiority claim |
| M8 — Bounded batch workflow | Independent recoverable jobs, private preflighted plan, bounded concurrency/cancellation and synthetic reference analysis | Failure isolation, collision rejection, ordered reports, accepted-job reuse and installed workflow checks |
| M9 — Trusted source manifests | Versioned external source identity, query/digest/length/chunk binding and strict local validation | Invalid/changed inputs fail before effects; trustworthy local producer and positive/negative controls |
| M10 — Validated partial recovery | Immutable-source opt-in HTTP ranges using native policy/limits, durable verified chunks and existing BAM output gates | Actual interruption/storage/corruption/validator/range/cancellation checks and measured retained-prefix reuse; terminal Linux/macOS CI |

The owner approved autonomous completion through M10. M11/CRAM and M12/beta
remain future proposals. Missing PyPI account/publisher authentication does not
mean publication occurred and does not stop independent engineering. See D027.

**M7 observed exit:** [Public alpha and comparison qualification](docs/project/M7-QUALIFICATION.md)
completed with exact artifact hashes and isolated PyPI installations on both
observed targets. M8–M10 remain open and use a separate candidate version.

**Observed M8/M9 exits:** [M8](docs/project/M8-QUALIFICATION.md) and
[M9](docs/project/M9-QUALIFICATION.md) passed their own complete Linux/macOS
artifact/comparative gates. [M10](docs/project/M10-QUALIFICATION.md) has local
native/cache/failure and installed-workflow evidence; final CI remains pending.
After M10, D028 authorizes a new efficiency-focused cycle with explicit measured
baselines, multiple benefit dimensions and honest tradeoffs before implementation.

**Final M10 engineering exit:** corrected 14971e8 passed
[46207567423](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46207567423)
on both observed targets with all ten gates. The [M10 ledger](docs/project/M10-QUALIFICATION.md)
retains exact counts, hashes and all comparative costs. M7–M10 engineering scope
is complete; unchanged public 0.2.0a1 publication/install checks remain separate.
Earlier pending statements above describe their historical snapshots.

## D029 — Measured efficiency cycle

The owner delegated definition and execution after M10. [M11–M14](docs/project/EFFICIENCY-CYCLE.md)
replace the earlier unaccepted M11/CRAM and M12/beta proposals for this next
cycle. M11 measures real costs and strengthens current tool baselines; M12
evaluates bounded transport reuse; M13 reduces demonstrated local data costs;
M14 qualifies and publishes the resulting efficiency envelope. Later features
remain hypotheses until their correctness and measured-effect/no-go gates pass.
Multiple competitive benefits are desired outcomes, not assumed acceptance facts.

**M11 observed exit:** 361afd5 passed the full source/artifact-bound measurement
gate on Linux/macOS in 46244318956. [Results and limits](docs/project/M11-QUALIFICATION.md#complete-m11-ci-qualification)
preserve standalone losses and reject the dispatcher speed route. M12 evaluates
bounded native transport under RFC 0004. M12 phase A was subsequently closed as
a no-go: its exact reconstructed candidate passed Linux/macOS CI in
[46270595522](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46270595522)
but no paired metric met the disclosed 20% rule. M13/M14 remain subsequent gates.

## D030 — Competitive performance and presentation cycle

D030 supersedes D029's M13/M14 definition after reviewing the M11/M12 evidence.

| Milestone | Concrete scope | Exit gate |
| --- | --- | --- |
| M13 — Native decode parity | Rust libdeflate-backed BAM filter replaces the supervised pysam child under [RFC 0006](docs/rfcs/0006-native-bam-filter.md) | Full truth and negative controls; paired matrix against pysam and samtools 1.25; integrated product suites and Linux/macOS CI |
| M14 — Speed envelope (D031) | Stage measurement and latency/loss/interruption proxy; BGZF block pass-through and direct native launch; connection reuse, bounded parallel ranges and fetch/decode overlap; interruption-to-completion study | Each change separately correct and failure-checked; 20% paired rule against frozen 0.2 and samtools/htsget baselines, with all cells retained |
| M15 — Real public data | Open-access GIAB/1000 Genomes regions fetched at benchmark time | Downstream variant calls identical to full-download baseline, including after interruption |
| M16 — CRAM read support | Explicit reference resolution, then CRAM decode | Same truth, failure and measurement gates; reference dependency bound in recovery identity |
| M17 — Presentation and 0.3 | README rewrite, technical report, RFC 0005 retention, CPython 3.12–3.14 | Qualified public 0.3 bytes and install evidence on observed targets |

The goal is measured parity with standalone samtools for local decode and
measured leads in disclosed remote scenarios, together with guarantees the other
tools lack. A lead "in every respect" is not claimed. See D030, and D031 for
the claim targets C1–C4 and the phased M14 plan.
