# M14 C-2 per-change envelope result

**Outcome:** C-2, bounded parallel ranges
([RFC 0008](../rfcs/0008-bounded-parallel-ranges.md)), is **accepted** against
the accepted C-1.

The run is workflow run
[50796966408](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50796966408)
on commit `8d44524`. It uses the [envelope protocol](bam-envelope.md) under
amendments A1 and A2, with the previous candidate, C-1 at `58178e7`, built
and qualified in the same jobs. Evidence is in
[ci-50796966408](../project/evidence/ci-50796966408/summary.json).

Scope: a controlled loopback link with RTT/bandwidth profiles and no emulated
loss. It is not a WAN model. Runners are reported separately and never pooled.

## Validity

- **Calibration:** all four links pass calibration on both runners.
- **Failed observations:** 10 on ubuntu and 11 on macOS. Every one is a
  samtools indexed remote C3 or stall cell that finished inside the
  interrupted attempt. No GeneWire observation failed.

## Elapsed time per product job (10 paired measured repeats per cell)

The ratio column is C-2 over C-1.

**ubuntu-latest**

| Records | Link | C-2 median ms (conn.) | C-1 median ms (conn.) | Ratio [95% descriptive] | vs samtools htsget | vs samtools indexed remote |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 | L0 | 91 (4) | 96 (2) | 0.94 [0.90, 0.98] | 1.61 | 4.64 |
| 100,000 | R20-100 | 320 (4) | 458 (2) | 0.70 [0.69, 0.70] | 0.59 | 0.98 |
| 100,000 | R80-25 | 1065 (4) | 1551 (2) | 0.69 [0.68, 0.69] | 0.52 | 1.19 |
| 100,000 | R200-100 | 1367 (4) | 2438 (2) | 0.56 [0.56, 0.56] | 0.36 | 0.95 |
| 1,000,000 | L0 | 221 (4) | 223 (2) | 0.98 [0.97, 1.01] | 0.25 | 0.33 |
| 1,000,000 | R20-100 | 1954 (4) | 2062 (2) | 0.95 [0.95, 0.95] | 0.92 | 0.96 |
| 1,000,000 | R80-25 | 7594 (6) | 8001 (2) | 0.95 [0.95, 0.95] | 0.90 | 1.03 |
| 1,000,000 | R200-100 | 2858 (4) | 3866 (2) | 0.74 [0.74, 0.74] | 0.57 | 0.81 |

**macos-latest**

| Records | Link | C-2 median ms (conn.) | C-1 median ms (conn.) | Ratio [95% descriptive] | vs samtools htsget | vs samtools indexed remote |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 | L0 | 180 (4) | 231 (2) | 0.78 [0.68, 0.91] | 1.79 | 3.69 |
| 100,000 | R20-100 | 403 (4) | 657 (2) | 0.60 [0.59, 0.66] | 0.63 | 1.13 |
| 100,000 | R80-25 | 1160 (4) | 1723 (2) | 0.68 [0.66, 0.68] | 0.53 | 1.28 |
| 100,000 | R200-100 | 1482 (4) | 2641 (2) | 0.57 [0.56, 0.58] | 0.38 | 0.98 |
| 1,000,000 | L0 | 344 (4) | 405 (2) | 0.87 [0.76, 0.90] | 0.34 | 0.44 |
| 1,000,000 | R20-100 | 2010 (4) | 2210 (2) | 0.91 [0.90, 0.92] | 0.92 | 0.98 |
| 1,000,000 | R80-25 | 7709 (6) | 8169 (2) | 0.94 [0.94, 0.95] | 0.90 | 1.04 |
| 1,000,000 | R200-100 | 2944 (4) | 4045 (2) | 0.73 [0.72, 0.73] | 0.57 | 0.84 |

Peak client RSS ratios against C-1 are 1.00–1.02 in every cell. Client CPU
ratios are 0.89–1.07.

## Reading under the 20% rule

- **Benefit (≤0.8, interval excludes 1):**
  - both runners: R20-100, R80-25 and R200-100 at 100,000 records
    (0.56–0.70), and R200-100 at 1,000,000 records (0.73–0.74);
  - macOS also: L0 at 100,000 records (0.78).
- **No cost cell on either runner.**
- **Decision:** C-2 is **accepted**. Commit 8d44524 becomes the previous
  candidate for later phase C changes.
- **C2 does not hold.** Against samtools indexed remote:
  - ubuntu: 0.95–0.98 at 100,000 records on R20-100 and R200-100, 1.19 on
    R80-25; at 1,000,000 records 0.96 (R20-100), 1.03 (R80-25) and 0.81
    (R200-100);
  - macOS: 0.98–1.28 at 100,000 records and 0.84–1.04 at 1,000,000.
  Against samtools htsget, every shaped cell is at most 0.92, and at most
  0.63 at 100,000 records.
- **C3** verdicts are unchanged from the earlier runs.

## Where the remaining time goes (descriptive)

R80-25 at 100,000 records on ubuntu, medians:

| Client | Requests | Connections | Elapsed |
| --- | --- | --- | --- |
| C-2 | 9 | 4 | 1,065 ms |
| samtools indexed remote | 4 | 3 | 897 ms |

At 25 Mbit/s, C-2's 1.82 MB of response bodies take about 0.58 s. The rest
is a chain of round trips:

- the connection and ticket on the control socket;
- a separate data handshake;
- eight data ranges, at most three in flight.

The gateway counts more response bytes for samtools (7.47 MB), but those
include bytes that htslib abandoned, so byte counts are not compared here.

## Limits

- One run per runner, with synthetic BAM and warm caches. Loss is not
  emulated. Under A2 the shaper charges no Nagle wait to any client.
- The macOS QoS clamp may also affect the measured clients. macOS results
  are labelled per runner and never pooled.
- The bootstrap interval is descriptive, not population significance.
