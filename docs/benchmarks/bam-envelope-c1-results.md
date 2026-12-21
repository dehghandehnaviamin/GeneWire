# M14 C-1 per-change envelope result

**Outcome:** C-1 with the Linux delayed-ACK flush (58178e7) is **accepted**
under amendment A2. See [Run 2](#run-2-amendment-a2-c-1-with-the-delayed-ack-flush) below. Run 1 is the
original measurement, which found the ubuntu loopback cost.

## Run 1: amendment A1, C-1 as first merged

This is the measured result of C-1 ([RFC 0004 phase 2](../rfcs/0004-bounded-native-transport-reuse.md#phase-2-specification-m14-c-1)):
one idle HTTP/1.1 socket per cached origin. It is compared with the previous
candidate, d5a9605, which opens a fresh connection for every request. The run
uses the [envelope protocol](bam-envelope.md) under amendment A1, and both
candidates are built and qualified in the same job.

The run is workflow run
[50757716105](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50757716105)
on commit `efef10c`. Run 1 evidence is retained in
[ci-50757716105](../project/evidence/ci-50757716105/summary.json).

Scope: a controlled loopback link with RTT/bandwidth profiles and no emulated
loss. It is not a WAN model. Runners are reported separately and never pooled.

### Validity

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

### Elapsed time per product job (10 paired measured repeats per cell)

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

### Reading under the 20% rule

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
- **Decision (run 1):** C-1 was **not accepted** as measured, pending
  diagnosis of the ubuntu L0 cost. Diagnosis: Nagle on the server plus
  delayed ACK on the shaper's reused upstream socket; see
  [RFC 0004](../rfcs/0004-bounded-native-transport-reuse.md) and
  [A2](bam-envelope.md).
- **C2:** C2 does not hold in any cell on either runner. Against samtools
  indexed remote, C-1 is 1.08–1.16 at 1,000,000 records and 1.70–1.88 at
  100,000 records.
- **C3:** C3 verdicts are unchanged from the baseline run: it holds against a
  full-copy rerun at I25/I50/I75, against a samtools htsget rerun only at
  I75, and never against a samtools indexed rerun.

## Run 2: amendment A2, C-1 with the delayed-ACK flush

Run 2 is workflow run
[50782748165](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50782748165)
on commit `58178e7`, against d5a9605 in the same jobs. Evidence is in
[ci-50782748165](../project/evidence/ci-50782748165/summary.json). Under A2
the shaper's upstream socket ACKs every receive at once (`immediate`) on
ubuntu, kernel default on macOS. Absolute Linux times are therefore not
comparable with run 1; paired ratios within each run are.

The cause and the client fix were confirmed directly, without the shaper, by
diagnostic run
[50782742242](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50782742242)
([evidence](../project/evidence/ci-50782742242/summary.json)). That run is
diagnostic only, not a claim. On ubuntu, small split responses on a reused
socket:

| Client and server | No flush | With flush | Fresh socket |
| --- | --- | --- | --- |
| Python client, test server | 40.4–41.1 ms | 0.13–0.16 ms | 0.28–0.33 ms |
| Python client, pinned htsget-axum | 40.9–41.0 ms | 0.58–0.66 ms | 0.61–0.75 ms |
| Native Rust client, test server | 41.0 ms | 0.25 ms | — |

### Validity

- **Calibration:** all four links pass on both runners.
- **Failed observations:** 10 on ubuntu and 18 on macOS. All are samtools
  indexed remote C3 or stall cells that completed inside the interrupted
  attempt. No GeneWire observation failed.

### Elapsed time per product job (10 paired measured repeats per cell)

**ubuntu-latest**

| Records | Link | C-1 median ms (conn.) | d5a9605 median ms (conn.) | Ratio [95% descriptive] | vs samtools htsget | vs samtools indexed remote |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 | L0 | 115 (2) | 136 (9) | 0.84 [0.82, 0.87] | 1.70 | 4.27 |
| 100,000 | R20-100 | 466 (2) | 625 (9) | 0.74 [0.74, 0.75] | 0.85 | 1.43 |
| 100,000 | R80-25 | 1566 (2) | 2145 (9) | 0.73 [0.73, 0.73] | 0.76 | 1.74 |
| 100,000 | R200-100 | 2449 (2) | 3868 (9) | 0.63 [0.63, 0.63] | 0.65 | 1.69 |
| 1,000,000 | L0 | 246 (2) | 266 (8) | 0.93 [0.91, 0.94] | 0.22 | 0.29 |
| 1,000,000 | R20-100 | 2076 (2) | 2215 (8) | 0.94 [0.94, 0.94] | 0.94 | 0.98 |
| 1,000,000 | R80-25 | 8011 (2) | 8509 (8) | 0.94 [0.94, 0.94] | 0.94 | 1.07 |
| 1,000,000 | R200-100 | 3879 (2) | 5096 (8) | 0.76 [0.76, 0.76] | 0.76 | 1.06 |

**macos-latest**

| Records | Link | C-1 median ms (conn.) | d5a9605 median ms (conn.) | Ratio [95% descriptive] | vs samtools htsget | vs samtools indexed remote |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 | L0 | 267 (2) | 300 (9) | 0.86 [0.81, 0.99] | 2.53 | 5.11 |
| 100,000 | R20-100 | 631 (2) | 789 (9) | 0.81 [0.77, 0.83] | 0.98 | 1.80 |
| 100,000 | R80-25 | 1748 (2) | 2293 (9) | 0.76 [0.75, 0.77] | 0.80 | 1.90 |
| 100,000 | R200-100 | 2660 (2) | 4085 (9) | 0.65 [0.64, 0.66] | 0.68 | 1.75 |
| 1,000,000 | L0 | 432 (2) | 473 (8) | 0.89 [0.84, 0.96] | 0.42 | 0.55 |
| 1,000,000 | R20-100 | 2211 (2) | 2367 (8) | 0.93 [0.92, 0.94] | 1.00 | 1.06 |
| 1,000,000 | R80-25 | 8158 (2) | 8651 (8) | 0.94 [0.94, 0.95] | 0.96 | 1.10 |
| 1,000,000 | R200-100 | 4067 (2) | 5265 (8) | 0.77 [0.76, 0.78] | 0.79 | 1.17 |

Peak client RSS ratios against d5a9605 are 1.00–1.02 in every cell.

### Reading under the 20% rule

- **Benefit (≤0.8, interval excludes 1):**
  - ubuntu: R20-100, R80-25 and R200-100 at 100,000 records (0.63–0.75),
    and R200-100 at 1,000,000 records (0.76);
  - macOS: R80-25 and R200-100 at 100,000 records (0.65–0.76), and
    R200-100 at 1,000,000 records (0.77).
- **No cost cell on either runner.** Every other cell, L0 included, is
  faster but below the benefit threshold.
- **Decision:** C-1 is **accepted** as the new previous candidate for the
  following phase C changes, measured at commit 58178e7. Later commits up to
  30b53cf change only tests.
- **C2** still does not hold. Against samtools indexed remote at 1,000,000
  records:
  - ubuntu: 0.98 at R20-100 (interval 0.94–0.99, a gain below the benefit
    threshold), 1.07 at R80-25 and 1.06 at R200-100;
  - macOS: 1.07–1.17.
  Against samtools htsget, the R80-25 and R200-100 cells at 100,000 records
  and the R200-100 cell at 1,000,000 records are at or below 0.8.
- **C3** verdicts are unchanged.

## Limits

- One run per runner, with synthetic BAM and warm caches. The shaper and
  gateway run in the orchestrator, and only the client side of the gateway
  is shaped. Loss is not emulated.
- The macOS QoS clamp may also affect the measured clients. macOS results
  are labelled per runner and are not pooled with Linux.
- The bootstrap interval is descriptive, not population significance.
