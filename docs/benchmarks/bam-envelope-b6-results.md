# M14 B6 per-change envelope result

**Outcome:** B6, import trimming on the `fetch` path (commits `0121ed5` and
`454ad76`), is **not accepted** under the 20% rule. It has no benefit cell and
no cost cell. Its code is reverted on main; this page and the evidence keep
the measured result.

The run is workflow run
[50841825517](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50841825517)
on commit `454ad76`. It uses the [envelope protocol](bam-envelope.md) under
amendments A1 and A2, with the previous candidate built and qualified in the
same jobs. The previous candidate is `15b5402`: C-2 with the credit-counter
fix, the newest product state before B6. Evidence is in
[ci-50841825517](../project/evidence/ci-50841825517/summary.json).

Scope: a controlled loopback link with RTT/bandwidth profiles and no emulated
loss. It is not a WAN model. Runners are reported separately and never pooled.

## Validity

- **Calibration:** all four links pass calibration on both runners.
- **Failed observations:** 10 on ubuntu and 14 on macOS. Every one is a
  samtools indexed remote cell that finished inside the interrupted attempt:
  C3 I25 on R20-100 (10 on ubuntu, 5 on macOS) and the S50 stall on R20-100
  (9 on macOS). No GeneWire observation failed.

## Elapsed time per product job (paired median ratio, B6 over C-2)

| Records | Link | ubuntu | macOS |
| --- | --- | --- | --- |
| 100,000 | L0 | 0.94 [0.92, 0.96] | 0.96 [0.81, 1.03] |
| 100,000 | R20-100 | 0.97 [0.94, 0.99] | 0.95 [0.91, 1.03] |
| 100,000 | R80-25 | 0.99 [0.99, 1.00] | 1.00 [0.98, 1.01] |
| 100,000 | R200-100 | 0.99 [0.99, 1.00] | 0.99 [0.96, 1.03] |
| 1,000,000 | L0 | 0.95 [0.91, 0.99] | 1.02 [0.90, 1.16] |
| 1,000,000 | R20-100 | 1.00 [1.00, 1.00] | 1.00 [0.99, 1.01] |
| 1,000,000 | R80-25 | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.01] |
| 1,000,000 | R200-100 | 1.00 [0.99, 1.00] | 1.00 [0.99, 1.01] |

Brackets are the 95% descriptive bootstrap interval. L0 cells are proxy
overhead only and never carry labels.

Median elapsed time fell by about 5–7 ms on ubuntu and 3–14 ms on macOS, for
example 96.9 → 90.4 ms at L0 with 100,000 records on ubuntu. That matches the
local estimate of about 11 ms, but it is a small share of every labelled cell.

**Secondary metrics, B6 over C-2.** Client-tree CPU is 0.91–1.00 on ubuntu
and 0.87–1.01 on macOS. Peak client-tree RSS is 0.80–0.81 on ubuntu and
0.88–0.89 on macOS in every cell. RSS is a secondary metric and cannot
qualify a change by itself. The one ubuntu cell below 0.80 (0.7993,
R20-100 at 100,000 records) is treated as being at the threshold, not as a
benefit.

## Reading under the 20% rule

- **Benefit (elapsed ≤0.8, interval excludes 1):** none on either runner.
- **Cost (≥1.25):** none.
- **Decision:** B6 is **not accepted** and its code is reverted. The private
  staging-file function that replaced `tempfile.mkstemp` duplicates
  standard-library code on the security path. It was reviewed, and its one
  defect (an unbounded retry count) was fixed, but a 5–7 ms gain does not
  meet the rule that justifies carrying it.
- **Previous candidate:** unchanged. C-2 (`8d44524`, with the counter fix
  `15b5402`) remains the accepted candidate.

## Comparators in this run (descriptive)

The claim evaluation reports C2 holding in one cell: ubuntu,
1,000,000 records, R200-100. There, the B6 candidate is 0.796 [0.795, 0.797]
against samtools indexed remote and 0.56 against samtools htsget. Three
caveats:

- The cell is at the threshold. The C-2 run gave 0.809 [0.808, 0.809] in the
  same cell, and B6 over C-2 is 1.00 there, so B6 does not explain the
  difference.
- macOS gives 0.84 in the same cell.
- The commit that was measured is reverted.

This single-run boundary result is therefore **not stated as a project
claim**. Only a later run of an accepted candidate that repeats it can
support one.

Against samtools indexed remote, the other cells are:

- ubuntu: 0.94–1.18 at 100,000 records and 0.94–1.02 at 1,000,000 records on
  R20-100 and R80-25;
- macOS: 0.97–1.25 at 100,000 records and 0.84–1.04 at 1,000,000 records.

## What this tells B7

B6 removed about 6.5 ms per job on ubuntu and lowered elapsed by at most 6%.
The native entry point proposed in [RFC 0009](../rfcs/0009-native-fetch-entry-point.md)
targets the whole interpreter cost instead. The medians in this run give its
thresholds on ubuntu at 100,000 records over R20-100, where the candidate
takes 304.5 ms:

- **Against samtools indexed remote (325.7 ms):** C2 would need at least
  44 ms removed.
- **Against the previous candidate:** a per-change benefit label would need
  at least 61 ms removed.

The ubuntu L0 gap to samtools indexed remote is 67.7 ms (90.4 against
22.7 ms), an upper bound on what any client-side fixed-cost change can
remove there. On macOS the same R20-100 cell needs at least 95 ms removed
against samtools, and the L0 gap is 106 ms. These are thresholds from
measured medians, not predictions of what B7 would achieve.
