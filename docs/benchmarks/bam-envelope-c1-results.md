# M14 C-1 per-change envelope result

This is the measured result of C-1 ([RFC 0004 phase 2](../rfcs/0004-bounded-native-transport-reuse.md#phase-2-specification-m14-c-1)):
one idle HTTP/1.1 socket per cached origin. It is compared with the previous
candidate, d5a9605, which opens a fresh connection for every request. The run
uses the [envelope protocol](bam-envelope.md) under amendment A1, and both
candidates are built and qualified in the same job.

The run is workflow run
[50757716105](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50757716105)
on commit `efef10c`. Evidence is retained in
[ci-50757716105](../project/evidence/ci-50757716105/summary.json).

Scope: a controlled loopback link with RTT/bandwidth profiles and no emulated
loss. It is not a WAN model. Runners are reported separately and never pooled.

## Validity

- **Calibration:** all four links pass calibration on both runners. This is
  the first macOS run whose shaped links are valid; the Darwin shaper timer
  fix (6bec08d) measured 4–5 ms wait overshoot there, against 75–90 ms for a
  plain event wait.
- **Failed observations:** 10 on ubuntu and 7 on macOS. Every one is a
  samtools indexed remote cell at R20-100 that finished inside the
  interrupted attempt (`completed_in_interrupted_attempt`), the same
  mechanism as in the baseline run. No GeneWire observation failed.
- **Workflow conclusion:** because of those observations both jobs report
  `successful=false` and exit 1; the reports were still written and uploaded.

## Elapsed time per product job (10 paired measured repeats per cell)

The ratio column is C-1 over d5a9605. The two samtools columns give C-1 over
each samtools client, from the same paired comparisons.

**ubuntu-latest**

| Records | Link | C-1 median ms (conn.) | d5a9605 median ms (conn.) | Ratio [95% descriptive] | vs samtools htsget | vs samtools indexed remote |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 | L0 | 339 (2) | 169 (9) | 1.97 [1.53, 2.14] | 3.75 | 9.74 |
| 100,000 | R20-100 | 592 (2) | 652 (9) | 0.91 [0.88, 0.94] | 1.07 | 1.79 |
| 100,000 | R80-25 | 1582 (2) | 2168 (9) | 0.73 [0.73, 0.73] | 0.76 | 1.75 |
| 100,000 | R200-100 | 2470 (2) | 3894 (9) | 0.63 [0.63, 0.64] | 0.65 | 1.70 |
| 1,000,000 | L0 | 460 (2) | 331 (8) | 1.35 [1.30, 1.40] | 0.35 | 0.43 |
| 1,000,000 | R20-100 | 2249 (2) | 2240 (8) | 1.00 [0.99, 1.01] | 1.05 | 1.10 |
| 1,000,000 | R80-25 | 8033 (2) | 8532 (8) | 0.94 [0.94, 0.94] | 0.95 | 1.09 |
| 1,000,000 | R200-100 | 3901 (2) | 5119 (8) | 0.76 [0.76, 0.76] | 0.78 | 1.10 |

**macos-latest**

| Records | Link | C-1 median ms (conn.) | d5a9605 median ms (conn.) | Ratio [95% descriptive] | vs samtools htsget | vs samtools indexed remote |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 | L0 | 250 (2) | 324 (9) | 0.81 [0.72, 0.91] | 2.24 | 4.35 |
| 100,000 | R20-100 | 661 (2) | 795 (9) | 0.84 [0.80, 0.85] | 1.02 | 1.81 |
| 100,000 | R80-25 | 1727 (2) | 2280 (9) | 0.75 [0.74, 0.77] | 0.79 | 1.88 |
| 100,000 | R200-100 | 2677 (2) | 4073 (9) | 0.66 [0.65, 0.66] | 0.68 | 1.75 |
| 1,000,000 | L0 | 429 (2) | 475 (8) | 0.90 [0.77, 1.02] | 0.40 | 0.56 |
| 1,000,000 | R20-100 | 2264 (2) | 2406 (8) | 0.94 [0.92, 0.96] | 1.02 | 1.08 |
| 1,000,000 | R80-25 | 8171 (2) | 8638 (8) | 0.95 [0.94, 0.95] | 0.96 | 1.10 |
| 1,000,000 | R200-100 | 4044 (2) | 5269 (8) | 0.77 [0.76, 0.77] | 0.79 | 1.16 |

Peak client RSS ratios against d5a9605 are 0.99–1.06 in every cell.

## Reading under the 20% rule

- **Benefit (≤0.8, interval excludes 1), both runners:** R80-25 and R200-100
  at 100,000 records, and R200-100 at 1,000,000 records.
- **Faster but below the benefit threshold:** R20-100 and R80-25 cells, and
  L0 on macOS.
- **Cost (≥1.25), ubuntu only:** L0 at 100,000 records (1.97) and at
  1,000,000 records (1.35). The added time, about 170 ms and 130 ms, is
  highly variable and close to multiples of 40 ms. This matches the Linux
  delayed-ACK and Nagle interaction on a reused keep-alive connection, which
  a fresh connection avoids. The mechanism is a hypothesis under
  investigation; it has not been confirmed.
- **Decision:** C-1 is **not accepted** as measured. It stays a candidate
  until the ubuntu L0 cost is diagnosed and removed or justified, and then
  measured again in a per-change run.
- **C2:** C2 does not hold in any cell on either runner. Against samtools
  indexed remote, C-1 is 1.08–1.16 at 1,000,000 records and 1.70–1.88 at
  100,000 records.
- **C3:** C3 verdicts are unchanged from the baseline run: it holds against a
  full-copy rerun at I25/I50/I75, against a samtools htsget rerun only at
  I75, and never against a samtools indexed rerun.

## Limits

- One run per runner, with synthetic BAM and warm caches. The shaper and
  gateway run in the orchestrator, and only the client side of the gateway
  is shaped. Loss is not emulated.
- The macOS QoS clamp may also affect the measured clients. macOS results
  are labelled per runner and are not pooled with Linux.
- The bootstrap interval is descriptive, not population significance.
