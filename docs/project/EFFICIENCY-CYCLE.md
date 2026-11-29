# D029 — Measured efficiency cycle, M11–M14

State: approved under D028 autonomous replanning, 2026-11-29. M10 engineering
qualification is complete at 14971e8 / run 46207567423. M11 is complete in scope;
M12–M14 are planned hypotheses, not implemented capabilities.
Keep public 0.1.0a1 and qualified 0.2.0a1 distribution bytes immutable.
Current engineering candidate is 0.3.0a1; publish only qualified bytes.
Exact public 0.2 installation verification passed both targets in 46236899215.

| Milestone | Work | Evidence gate |
| --- | --- | --- |
| M11 — Explain measured costs | Freeze the M10 artifact baseline; separate fixture/server time from client startup, native requests, decode/filter/compress, cache replay and accepted retry. Retain the existing four-client 192-trial matrix. Predeclare additional equivalent immutable-object restart/resume controls and process-tree/unique-inode storage accounting. | Original synthetic full-record/header truth; raw source/artifact/tool hashes; bounded independent fresh processes; repetitions/randomization and all failures; classify unobservable native CPU/I/O rather than invent attribution. Select optimization targets only after observations. |
| M12 — Bound transport setup/reuse | Evaluate per-origin native HTTP-client reuse, then bounded connection reuse as a separate change. Preserve every-hop origin/IP/peer/TLS/credential/redirect policy, response identity, resource and cancellation gates. | Actual connection counts with HTTP/1.1 keepalive and HTTP/1.0/close controls; simultaneous queries, cancellation, stale connection, deny/redirect/auth/TLS tests; fresh artifact-based before/after measurements; accept a measured useful effect or record no-go/revert. No request/byte-policy relaxation to gain speed. |
| M13 — Reduce demonstrated local data costs | Use M11 measurements to select redundant source I/O/storage or decoder filtering overhead. Write the chosen recovery/ownership contract before changing it. Keep the isolated decoder and output-admission truth unless a separately qualified replacement proves equivalence. | Exact BAM edge-case truth, accepted inode, cancellation and source-bound process/storage matrix for changed boundaries. Distinguish logical names, unique file payload and physical I/O; report unsupported filesystem counters as unavailable. Accept a scoped useful effect or preserve a documented no-go. |
| M14 — Publish the efficiency envelope | Re-run strong applicable HTSlib/indexed/htsget and immutable-recovery controls, with exact new candidate artifacts; report latency, RSS, CPU, request/body bytes, retained source payload and retry work together. | All cells/failures retained; predeclared 20% paired descriptive effect before calling a benefit; disclose regressions and workload/profile differences. Public qualified artifact/hash/install gates on both observed targets. Claim multiple competitive benefits only if at least two dimensions actually support them; otherwise publish the negative result without a superiority label. |

No stable/beta/production, broader interpreter/format or new wire-protocol claim follows. CRAM remains preserved scope, not an automatic next task. No patient data or secrets. Keep repository and GitHub milestones aligned with observed results; do not turn hypotheses into verified features.

Preparatory diagnostic (not production): installed pysam 0.24.1/HTSlib 1.24
add_hts_options input filtering matched the 12 original B01-B12 name/multiplicity
cases. A new mapped-without-CIGAR case exposed a difference: plain endpos logic
included a record excluded by the current Python predicate; ncigar > 0 restored
the observed match. Preserve this negative control and test complete fields,
invalid references, all existing malformed input, unknown references and pipeline
failure behavior before selecting this path. Primary sources are linked below.
The small resume-demo cProfile is dominated by fixture/server/subprocess costs
and is not a product speed measurement or competitor comparison.

The preparatory million-record component diagnostic (five measured randomized
repetitions plus one warmup per method/selectivity) found the tested HTSlib
expression prototype 4–7% slower than current Python filtering at 1%, 50% and
100% selection, with full-record count/digest parity in all 36 observations.
Reject this prototype as a speed optimization; preserve raw data and script hashes.
This is neither an end-to-end competitor ranking nor M11 completion.

M11 must strengthen the competitor set with a pinned real standalone samtools
CLI where it supports the same input/query/output contract. Existing benchmark
paths are pysam/HTSlib 1.24 with Python loops and explicitly do not establish a
standalone-samtools ranking. No standalone samtools executable was available in
the observed local PATH; build/install separately and record exact versions and
hashes before documenting a command or claiming its behavior.

## Current gates

- M11: strengthen the baseline with pinned standalone samtools 1.25 (latest
  upstream release checked 2026-11-29) and separately retain the matched 1.24
  Python/HTSlib paths. Build outside the checkout; record source/binary hashes,
  configuration and exact truth before documenting commands.
- Prepare source-bound component/lifecycle measurements, validated metric
  accounting and a reproducible comparison contract before M12/M13 code.
- Preserve preparatory component losses; the tested HTSlib expression prototype
  is rejected as a speed optimization, not silently installed.
- M12/M13 acceptance: no correctness/policy regression; a disclosed useful
  measured effect or an explicit no-go/revert. M14 must retain all cells,
  including regressions, and apply its predeclared comparison policy.

Primary baseline sources: [samtools 1.25](https://github.com/samtools/samtools/releases/tag/1.25),
[matched samtools 1.24](https://github.com/samtools/samtools/releases/tag/1.24),
[HTSlib 1.24 read/filter implementation](https://github.com/samtools/htslib/blob/1.24/sam.c),
and [pysam 0.24.1 interfaces](https://pysam.readthedocs.io/en/stable/usage.html).

[Preparatory raw observations](evidence/2026-11-29-efficiency-prep/summary.json)
retain the rejected component prototype and scoped upstream patch inspection.
They are not a self-contained reproduction bundle or an M11 exit. Current
package advisory queries do not independently audit all bundled C libraries.


The [complete local component/lifecycle findings](../benchmarks/bam-component-results.md)
retain 144 component trials/43 controls and 264 operational steps. Reject the
pysam C-dispatch route as the selected speed optimization (only 5–7% elapsed
effect). Independent input retention is a demonstrated storage cost; a possible
M13 target still needs its ownership/failure contract and useful-effect gate.
No M12/M13 production code has changed.

**M11 observed exit:** 361afd5/46244318956 passes complete Linux/macOS studies
and all existing candidate gates. [Qualification](M11-QUALIFICATION.md#complete-m11-ci-qualification)
binds 34 raw reports/four ZIPs/eight files to 81 inputs. The dispatcher fails the
20% rule on both targets and remains rejected; retain stronger standalone losses.
Proceed to bounded native transport evaluation, then verified-input ownership;
neither is a measured product benefit yet.
