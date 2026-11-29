<p align="center">
  <img src="assets/branding/banner.svg" alt="GeneWire — a geometric DNA helix connected by a network of data blocks" width="100%">
</p>

<h1 align="center">GeneWire</h1>

<p align="center">
  An open protocol for efficient, secure, and resumable genomic data exchange.
</p>

<p align="center"><strong>Genomics · Networking · Systems Engineering</strong></p>

<p align="center">
  <a href="docs/project/STATUS.md">Experimental · Scoped BAM alpha</a>
  &nbsp;|&nbsp; <a href="LICENSE">Apache-2.0</a>
  &nbsp;|&nbsp; <a href="CONTRIBUTING.md">Contributions welcome</a>
</p>

<p align="center">
  <a href="#proposed-architecture">Architecture</a> ·
  <a href="ROADMAP.md">Roadmap</a> ·
  <a href="CONTRIBUTING.md">Contribute</a> ·
  <a href="SECURITY.md">Security</a>
</p>

> **Current status:** experimental Rust core and synchronous Python binding, built
> and tested locally and in Linux/macOS CI. The narrow M2 reference path has
> passed its engineering gates. D026 adopts the verified BAM job subset as this
> cycle's M3 operational contract. Public experimental 0.2.0a1 adds the complete
> BAM CLI, bounded batches, trusted manifests and verified immutable-source retry.
> Exact source/artifact/public-install status is in the [M10 ledger](docs/project/M10-QUALIFICATION.md).
> Development 0.3.0a1 follows the [D030 performance cycle](docs/project/PERFORMANCE-CYCLE.md).
> No general conformance result or speedup claim is made.
> The tagline states the project's goal, not an achieved guarantee.

**Current focus:** regional retrieval and streaming for analysis tools, with an
owner-selected **Rust core** and a possible **Python high-level integration**.
The owner authorized advancing M0's direction into
[M1 design](docs/spec/README.md). [RFC 0001](docs/rfcs/0001-regional-streaming-profile.md)
proposes a narrow htsget-oriented BAM stream with explicit failure/completion
semantics. A first local implementation now exercises part of that design. See
[local development](docs/development.md) and [observed evidence/gaps](docs/project/M2-LOCAL.md).

## Overview

GeneWire is an open infrastructure project exploring reliable genomic access
between research systems and analysis tools. The current question is how to
deliver the intended regional result with explicit completion, bounded resource
use and recoverable progress.

Rust is the chosen core direction; Python can provide a convenient analysis and
workflow interface. The local prototype uses Tokio and a synchronous
PyO3/maturin integration. Observed Linux/macOS evidence is scoped to the recorded
targets and CPython 3.14; broader support remains unqualified.
The first proposed subset reuses existing HTTP/htsget behavior; no GeneWire binary
wire format, endpoint or port is assigned.

## Run the BAM workflow

Use the candidate wheel and hash-locked analysis requirements described in the
[installation and CLI guide](docs/cli.md). The installed command supports
`fetch`, `recover`, `inspect`, `clean` and a complete synthetic example:

```bash
genewire demo --directory ./synthetic-example
```

The example requires a new directory and creates only original synthetic BAM,
private configuration and loopback traffic. Real jobs use an explicit private
JSON configuration and operator-approved service/IP pins. Recovery requires an
externally trusted digest; the tool does not invent source authenticity.

The 0.2.0a1 line adds bounded independent `batch` jobs and a
`batch-demo` complete-analysis example; see the [CLI guide](docs/cli.md#independent-batches-020a1-development). These are absent from 0.1.0a1. Trusted source manifests and a local
producer bind query/version/length/full and chunk hashes. Opt-in immutable-object
recovery reuses verified chunks through native HTTP ranges; htsget partials still
restart. Run `genewire resume-demo --directory ./synthetic-resume-example` for a
complete synthetic example. Exact publication/qualification status remains in
the [project ledger](docs/project/STATUS.md).

The [controlled BAM comparison](docs/benchmarks/bam-alpha.md) retains complete
results, including higher GeneWire process-tree RSS and no general latency lead
over indexed HTSlib.

## The problem

A regional stream can produce decodable output before a later failure reveals
that the analysis result is incomplete. A downstream workflow also needs the
right source, reference context and query semantics. After interruption, systems
need a precise answer to a practical question: **which work can be safely reused,
and which result is actually complete?**

GeneWire proposes making query intent, dependencies, integrity, and recovery
explicit. The initial [standards review](docs/research/standards-comparison.md)
identifies htsget and direct HTSlib access as essential baselines.
The [feasibility recommendation](docs/research/feasibility-decision.md) favors
reuse-first design. No superiority over existing tools is claimed.

## Why genomic exchange is different

| Concern | Design question |
| --- | --- |
| Related objects | How should a dataset, its index, and required references remain consistent? |
| Format boundaries | When is an opaque byte range safe, and when is format-aware access necessary? |
| Scientific meaning | How are reference identity, coordinate conventions, and provenance preserved? |
| Sensitive metadata | What might filenames, manifests, and access patterns reveal? |
| Recoverable progress | How can a restart avoid accepting stale or corrupted checkpoint state? |

These are design questions. A general byte-transfer layer cannot establish
biological validity, consent, or permission to share a dataset.

## Proposed architecture

The scoped BAM workflow separates existing htsget or explicit immutable-object
sources, a bounded Rust HTTP reader, private Python job/cache management and a
supervised BAM consumer.
Transport completion, successful analysis and an independent oracle match are
different outcomes. Read the [draft contracts](docs/spec/README.md) for their limits.

<p align="center">
  <img src="assets/diagrams/architecture.svg" alt="Experimental BAM workflow: htsget or manifest-defined immutable sources use the pinned native reader, bounded Python batch jobs, verified private cache and supervised output admission; the evidence ledger defines qualification" width="100%">
</p>

| Proposed layer | Responsibility | Status |
| --- | --- | --- |
| Upstream adapter | Existing htsget tickets or explicit immutable-object ranges | Experimental scoped implementation |
| Rust stream engine | Bounded delivery, exposure-based retry, cancellation and terminal reports | Local prototype |
| Python integration | Owned chunks, trusted manifests, bounded batches and explicit close | Experimental scoped implementation |
| Analysis boundary | Full decode/filter and separate analysis-completion outcome | Local supervised BAM adapter with provisional staging |
| Network/security policy | Credential isolation, destination checks and finite budgets | Local controls; further review required |

<details>
<summary>View the conceptual protocol layers</summary>

<img src="assets/diagrams/protocol-overview.svg" alt="Proposed profile: one BAM region over htsget and HTTPS, a Rust core and Python interface; transport, analysis and oracle outcomes remain distinct" width="100%">

No GeneWire frame, message identifier, port or cryptographic scheme is assigned.
The client profile reuses upstream behavior and intentionally supports a subset;
these diagrams mix the design target with partial local components. The evidence
ledger defines what has actually been exercised.

</details>

## Planned capabilities

- **Local prototype:** pull-based byte reads, bounded chunks, cancellation and deadlines.
- **Local prototype:** bounded retries before ticket acceptance or current-block
  exposure; failure reports retain the phase and mark exposed partial output.
- **Local prototype:** supervised full BAM decode/overlap filtering and staged
  output; five synthetic queries matched an independent local htsget server and
  HTSlib clients. See the [evaluation ledger](docs/project/M2-LOCAL.md).
- **M3 job subset:** SHA-256-pinned complete BAM spools and locked job
  receipts recover processing/publication after a process crash. Partial input
  starts a fresh query; see [scope and evidence](docs/project/M3-LOCAL.md).
- **M3 job subset:** cooperative cancellation interrupts blocked input and
  supervised analysis; publication admission preserves accepted output and
  cleanup completion is reported separately. Verified on the observed CI runners.
- **M3 storage follow-up:** read-only job inspection and recoverable source
  cleanup preserve the accepted output, receipt and lock. The
  [storage ledger](docs/project/M3-LOCAL.md#workspace-and-storage-follow-up)
  records successful Linux/macOS CI and its exact fault-test scope.
- **Qualified BAM job scope:** expanded span/flag/multiplicity/field checks and
  accepted-output recovery passed CI. The concrete current backlog is complete;
  [further milestone scope needs replanning](docs/project/CONTRACT-REVIEW.md).
- **0.2.0a1 line:** private source manifests, independent batch jobs and validated
  immutable-object chunk reuse; [contracts and qualification](docs/project/STATUS.md).
- **Later / under research:** general multi-object recovery, more formats and
  broader storage/durability qualification.
- **Under research:** authenticated transport and authorization integration.
- **Under research:** format-aware extensions without changing scientific content.
- **Implemented:** source/artifact-bound interoperability, correctness, failure
  and repeated comparative tooling; stronger baselines and cost studies continue
  under the [M11–M14 contract](docs/project/EFFICIENCY-CYCLE.md).

## Genomic formats roadmap

Synthetic BAM byte streams have been exercised with an external HTSlib decoder.
There is no released format-support or real-server compatibility promise. Opaque transfer and semantic interpretation will be
specified separately.

| Format family | Intended exploration | Earliest target |
| --- | --- | --- |
| SAM / BAM | Synthetic indexed BAM is the current regional-evaluation fixture; SAM provides decoded context | Implemented for the scoped single-region subset; real public data at M15 |
| CRAM | Reference arrangements and index relationships need separate review | Planned for M16 · Under research |
| VCF / BCF | Variant overlap, indexes and coordinate semantics need explicit fixtures and baseline checks | P1 evaluation · Under research |
| FASTA / FASTQ | Reference lookup or secondary opaque-object exchange; no assumed reference-coordinate FASTQ API | Later / secondary · Under research |
| BED | Feature intervals and coordinate conventions | Later extension · Under research |

Existing standards such as htsget, refget, and Crypt4GH will inform the feasibility
review. GeneWire does not claim conformance to, endorsement by, or replacement of
those projects. See the [primary references](#references).

## Proposed protocol lifecycle

<img src="assets/diagrams/transfer-lifecycle.svg" alt="Proposed stream lifecycle: validate, get ticket, fetch ordered blocks, drain and report transport completion; retry only before current-block exposure and otherwise fail explicitly" width="100%">

1. Validate the supported interval, service configuration and finite budgets.
2. Obtain and validate an existing htsget ticket.
3. Apply destination and credential policy to every data request.
4. Deliver ordered encoded bytes while enforcing backpressure.
5. Retry only when current-block exposure and remaining budgets allow it.
6. Drain output before reporting transport completion.
7. Report analysis success only through the separate decoder/consumer gate.
8. Close and join owned work; report unfinished cleanup truthfully.

This is a draft local lifecycle, not a new wire protocol. P0 has no persistent
checkpoint, transparent cross-query resume or exactly-once analysis guarantee.
The optional [M3 job layer](docs/rfcs/0002-recoverable-bam-jobs.md) adds complete-
source reuse and publication receipts without changing that byte-stream contract.

## Design principles

**Correctness before throughput.** Transfer success must have explicit meaning.
**Recovery without ambiguity.** Persisted progress must be bound to the intended
objects and peer context. **Bounded resources.** Untrusted lengths and stalled
peers must not imply unlimited memory or work. **Scientific precision.** Preserve
format and reference semantics. **Interoperability.** Document wire behavior so
independent implementations can agree. **Evidence before claims.** Publish
reproducible methods before making performance claims.

## Development roadmap

| Milestone | Exit evidence |
| --- | --- |
| M0 · Research and Feasibility | Published; owner authorized the reuse-first direction for M1 |
| M1 · Protocol Specification | Design direction adopted locally; 30 candidate scenarios with partial executable evidence |
| M2 · Core Protocol | Narrow BAM reference path passed real-server/HTSlib, failure/resource and Linux/macOS CI checks |
| M3 · BAM Operational Contract | Verified RFC 0002 subset adopted for this cycle; broader recovery targets deferred explicitly |
| M4 · Complete BAM Workflow | CLI lifecycle, private configuration, signals and synthetic example |
| M5 · Installable Artifacts | Source-derived wheel, isolated installation and recorded platform/interpreter scope |
| M6 · Alpha Preparation | Focused security/dependency review, repeated measurements and qualified artifact evidence |
| M7–M10 · Alpha distribution and features | Public 0.1.0a1/0.2.0a1; batches, trusted manifests, verified immutable-source resume |
| M11–M12 · Cost measurement | Component/lifecycle costs measured; M12 configuration cache rejected as a no-go |
| M13–M17 · D030 performance cycle | Native decode parity, remote envelope, real public data, CRAM, presentation; [plan](docs/project/PERFORMANCE-CYCLE.md) |

M1 remains provisional beyond the implemented subset; M2's narrow engineering
gate is complete; D026 defines the scoped BAM alpha cycle. The
[alpha ledger](docs/project/ALPHA-QUALIFICATION.md) distinguishes actual local/CI
qualification from preparation. There are no delivery-date commitments. See the
[full roadmap](ROADMAP.md), [status](docs/project/STATUS.md), and
[task register](docs/project/TASKS.md).

## Contribute across disciplines

Software engineers, protocol engineers, bioinformaticians, geneticists,
computational biologists, security researchers, technical writers, and performance
engineers are welcome. Useful early work includes sharpening requirements,
reviewing terminology, identifying existing standards, and proposing reproducible
experiments with synthetic data.

Start with [CONTRIBUTING.md](CONTRIBUTING.md), follow our
[Code of Conduct](CODE_OF_CONDUCT.md), and use an appropriate
[issue form](https://github.com/dehghandehnaviamin/GeneWire/issues/new/choose).
Substantial protocol changes begin with a lightweight RFC. For questions, see
[SUPPORT.md](SUPPORT.md) and [GOVERNANCE.md](GOVERNANCE.md).

## Security and privacy

GeneWire is experimental and has not undergone a security audit. The public
0.1.0a1 and 0.2.0a1 packages are experimental alphas without production support. Do not use it for clinical decisions or real patient
data. Do not submit identifiable genomic data, credentials, or sensitive metadata
in issues, pull requests, logs, or fixtures.

The prototype requires verified HTTPS outside explicit loopback tests. Successful
transport does not establish genomic completeness or cryptographic source integrity.
Dataset access decisions, consent, retention policy, and authorization remain
deployment responsibilities to be addressed explicitly in future design work.
Report vulnerabilities privately using [SECURITY.md](SECURITY.md).

## License

GeneWire's original code, protocol specifications, documentation, and branding
assets use the [Apache License 2.0](LICENSE), SPDX `Apache-2.0`. Third-party
material retains its stated license; the Contributor Covenant is attributed
separately in [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). See
[licensing decisions](docs/project/DECISIONS.md#d002--one-license-for-original-project-material).

## References

Primary sources for future research; listing a source does not imply conformance:

- [GA4GH HTS specifications](https://samtools.github.io/hts-specs/) — format and related transfer specifications.
- [htsget](https://samtools.github.io/hts-specs/htsget.html) — existing genomic data retrieval protocol.
- [refget](https://samtools.github.io/hts-specs/refget.html) — reference sequence retrieval.
- [Crypt4GH specification](https://samtools.github.io/hts-specs/crypt4gh.pdf) — encryption container for genomic files.
- [IETF RFC 8446](https://www.rfc-editor.org/rfc/rfc8446) — TLS 1.3, a candidate security building block.
- [IETF RFC 9000](https://www.rfc-editor.org/rfc/rfc9000) — QUIC, a candidate transport for evaluation.

<p align="center"><sub>Open design. Explicit state. Verifiable progress.</sub></p>
