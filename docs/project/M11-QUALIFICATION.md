# M11 cost profiling and stronger baselines

State: scoped measurement gate complete, 2026-11-29. [D029](EFFICIENCY-CYCLE.md) defines the cycle;
no M12/M13 transport/data optimization or new competitive benefit is claimed.
Public 0.2.0a1 retains exact 14971e8/46207567423 bytes. Development is 0.3.0a1.

## Publication verification correction

The initial public workflow uploaded exact 0.2 bytes but failed macOS install;
its cached package index did not expose the new version. Local reproduction
failed the same exact hash lock and passed after refreshing genewire metadata.
The verifier now refreshes that package index while retaining exact version,
binary-only and required-hash constraints. Additional workflow JSON no longer
replaces downloaded-file provenance. An all-feature regression rejects the
original tool and passes the correction. Corrected local public installation
checks all three distribution hashes, B/C/D, trusted manifests, complete batch
analysis and 8,000-record immutable resume. Corrected remote proof subsequently passed as recorded below;
[initial negative evidence](evidence/pypi-0.2.0a1-initial/summary.json) is retained.

## Supervisor cleanup failure found during regression

The first fresh 153-case run failed one stderr-budget subcase: process-group
signalling raised real EPERM and escaped the finally block. A fresh isolated
16-case analysis run passed; the underlying OS refusal was not reproduced, so
its environmental cause is unconfirmed. The unhandled code path was real.

Non-absent signal OSErrors now preserve incomplete cleanup while bounded child
waits, pipe/stream closure and staging deletion continue. Unconfirmed cleanup
prevents output admission and retains any primary failure. Injected denial
covers an exited child and a live child; the test explicitly kills/reaps its
live child after restoring permission. All 17 analysis tests passed. This is a
conservative report, not a guarantee that OS-denied signalling terminates a child.
Public 0.2 bytes are unchanged; the correction is in the new candidate.

## Measurement preparation

The [preparatory component prototype](evidence/2026-11-29-efficiency-prep/summary.json)
was slower and is rejected. It is not an M11 exit or competitor ranking.
Standalone samtools 1.25 / HTSlib 1.25 builds from the original 9,521,878-byte
release asset, SHA-256 8bbd2b3cb447953149a74ab0b00e3ec4e88a789a27b8373a31fa6b5b2dee02b1.
The first external build omitted libdeflate; it is not used as a performance
baseline. A fresh build enables installed libdeflate and HTTP. Exact binary,
compiler/configuration and source hashes remain required with observations.
This preparation snapshot preceded the stronger local fetch study below; M11
completion is not established.

## Corrected local increment

[Two raw reports and check summary](evidence/2026-11-29-m11-corrections/summary.json)
match 70 frozen inputs. Fresh 154 Python/native tests, repeated 104 job cases,
51 Rust tests and fmt/clippy passed without skips; fresh isolated source-derived
0.3 artifacts pass all three installed demos. The original 153-case EPERM
failure is retained separately. No new advisory/comparative success or M11 exit
is claimed. Corrected remote public verification and early-correction CI subsequently passed
as recorded below.

Corrected public 0.2 verification subsequently passed both targets in 46236899215;
[exact evidence](evidence/pypi-0.2.0a1/summary.json) retains all three public files
and features. Candidate 0.3 remains a separate development/CI result.
The libdeflate-enabled standalone baseline passed B01–B12 indexed full-field/
multiplicity/header controls and actual remote indexed/htsget paths on the
pinned server. These are baseline truth checks, not comparative observations.

## Early correction CI verified

Source ee194d73004d3e8624889dff139b5bdc8788a89a passed
[46236876110](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46236876110)
on both observed targets: 51 Rust, 154 Python/native and repeated 104 job cases
each, no skips, plus all ten gates/192 comparative observations each.
[Twenty raw reports](evidence/ci-46236876110/summary.json), four ZIP digests,
eight files and 70 frozen inputs match that exact historical source, actual
compiler and embedded Rust 1.93.0. No warning/failure annotations; macOS capacity
notice only. This qualifies early 0.3 corrections, not the later measurement
tools or completion of M11. The automatic v0.2.0a1 tag run 46235498500 also
finished successfully; original public qualification remains 46207567423.

## Stronger local fetch baseline

The [full six-client observations](../benchmarks/bam-efficiency-results.md) pass
all 288 full-record/header trials (240 measured/48 warmups) under the protocol
committed before the full matrix. Raw data, build metadata and the complete
73-input measurement source plus exact protocol are archived and re-extracted/
hash-verified. The exact standalone binary also passes 14 semantic/HTTP controls.
These are observations, not additional Python unit tests or M11 exit evidence.

The strongest baseline exposes a large cost: million-record fast GeneWire median
2.638 s, standalone indexed samtools 0.670 s and samtools htsget 0.906 s, with
higher GeneWire sampled tree RSS. Keep those losses. Component/startup/decode
and operational cache/retry accounting remain before selecting M12/M13 changes.
Kernel/combined RSS statistics are diagnostic, not concurrent tree sums or
universal post-exec memory rankings; their inherited-launch ambiguity is retained
in the interpretation notes, and current tooling omits benefit labels for them.

## Current measurement-tool controls

[Current tool evidence](evidence/2026-11-29-m11-tools/summary.json) binds the
standalone reference truth, six-client diagnostic-policy smoke, four-client
regression smoke and complete 161-case Python/native suite to the same 74 inputs.
All passed without skips; source hashes were unchanged across the full suite.
Seven new tool tests cover reference admission, hardlink accounting, child usage,
missing/denied measurements and invalid output. Missing or partially denied RSS
cannot qualify an otherwise correct output or become a zero-cost ratio.

Kernel/combined values remain raw diagnostics with no benefit labels. The earlier
complete 288-trial report and its source snapshot remain exact. The 14 reference,
six-client and four-client controls verify tool behavior; their overlapping smoke
timings are not a qualifying performance matrix. Fresh CI of these measurement
changes remains pending; earlier ee194d7 CI does not qualify them.


## Component and operational accounting preparation

The [component/lifecycle protocol](../benchmarks/bam-components.md) was committed
at f754af8 before its full matrix. Its 43 BAM/header/admission controls and a
12-trial local smoke pass; the [complete 144-trial component study](evidence/2026-11-29-m11-components/summary.json)
passed from a frozen 76-input snapshot (120 measured/24 warmups). Separately, a 22-operation immutable lifecycle smoke
passes prefix reuse, byte/request truth, accepted inode and zero-network retries.
This smoke is not a performance qualification. Current tooling also distinguishes
retained partial job spools from verified source files. The [complete 264-operation lifecycle study](evidence/2026-11-29-m11-lifecycle/summary.json)
subsequently passed at its frozen 77-input source; 220 measured/44 warmup steps.

The exact public platform-specific 0.2 baseline was retrieved with its original
wheel/sdist/dependency hashes and byte-identical reconstructed checksum manifest.
Three baseline-admission tests pass, including corrupted bytes, wrong registry
identity and version substitution. Three matrix-admission tests reject duplicate
round replacement and warmup relabeling. A prepared CI extension retains the
standalone build, complete six-client/component/lifecycle reports and a separate
M11 gate; execution and qualification remain pending. Existing run 46242504852
qualifies only the earlier 64a6881 measurement increment when it completes.


The full component study retains all four selection cells. Paired elapsed ratios
for C dispatch versus the Python loop are 0.936, 0.949, 0.943 and 0.935, below
the predeclared 20% effect threshold; reject this route as the selected speed
optimization. Standalone full-scan samtools remains faster, especially with large
output. A separate local installed configuration inspection reports pysam 0.24.1
`HAVE_LIBDEFLATE=0`, while standalone 1.25 has libdeflate enabled. This is a
configuration difference and a compression-cost hypothesis, not an isolated
causal experiment. No diagnostic dispatcher replaces the supervised product.


[Component and lifecycle findings](../benchmarks/bam-component-results.md) retain
all selection/chunk/path cells. Committed keeps three independent payload copies;
accepted/Released retries preserve inode and use no network. M13 may select
redundant input retention as a target only under a new ownership/failure contract.
Wider-target full measurements and new-tool CI remain open; M11 is not complete.


The [current tool increment](evidence/2026-11-29-m11-cost-tools/summary.json)
passes a fresh complete 167-case Python/native suite without skips and with
unchanged source across execution, plus 22 current lifecycle smoke operations.
Current install provenance records actual pysam/HTSlib build features before
timing. CLI diagnostics use file-backed bounded reads to avoid full-pipe stalls
for large cleanup reports. Historical complete performance studies retain their
own exact source archives. New Linux/macOS CI studies remain pending.


## Explicit registry-error response ownership

The successful Ubuntu job in 46242504852 emitted two runtime ResourceWarnings:
synthetic HTTPError 404/403 responses were implicitly closed during later GC.
The registry inspector owned real error responses too, so it now closes them
before handling absence/denial. The existing regression asserts both responses
are closed; all four publication tests pass with ResourceWarning promoted to
error. The preliminary d3812c9 CI 46243896868 was deliberately cancelled during
native build to include this correction; it is not a successful qualification.
The next complete workflow must qualify the corrected source. Earlier 167-case
and local matrix observations retain their exact historical identities.


The expanded workflow adds 288 fetch, 144 component and 264 lifecycle operations
per target to the existing qualification workload. Its job budget is therefore
120 minutes. The original 60-minute scheduling budget was not adjusted in the
first expansion. Run 46244024049 is superseded during early checks by the same
81-input source with the corrected workflow budget; no performance/test failure
or completed M11 gate is inferred from that cancelled run.

## Complete M11 CI qualification

Source 361afd59b0060dd17b41be17fe307d2642ee3723 passed
[46244318956](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46244318956)
on both observed targets. Each passed 51 Rust and 167 Python/native tests,
the repeated 104-case job harness, all existing candidate gates/192 comparative
observations, and the frozen public-baseline studies: 288 fetch trials, 144
component trials plus 43 controls, and 264 lifecycle operations. No skips or
runtime ResourceWarnings were observed; only the macOS capacity notice remains.

[All 34 raw reports](evidence/ci-46244318956/summary.json) match 81 exact source
inputs. Four ZIPs match GitHub SHA-256 metadata; eight candidate files match
their package reports. Source archive and wheel Python bytes, actual compiler
metadata and independently inspected native Rust std revision match. Both release
and M11 gates were reproduced from that frozen source and returned the original
reports exactly. These candidate 0.3 artifacts have not been publicly released.

The earlier 64a6881 run 46242504852 also completed successfully on both targets:
51 Rust/161 Python tests, repeated 104 and 192 comparative observations each.
[Twenty raw reports](evidence/ci-46242504852/summary.json), four ZIP digests and
eight files match 74 inputs. Both runners emitted two historical registry-mock
ResourceWarnings; retain them rather than labeling that run warning-free.

[Complete CI tables](../benchmarks/bam-efficiency-ci-results.md) retain all fetch
and component cells. The dispatcher fails the predeclared 20% elapsed rule on
both runners; it remains rejected. Standalone samtools is the stronger reference,
with no general GeneWire latency/RSS lead. Three retained payload copies and
repeated native connection setup justify evaluating the already proposed M12/M13
contracts. Scoped M11 is complete; those optimizations and M14 remain separate.
