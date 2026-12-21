# M14 candidate baseline: efficiency matrix results

These are the first cells of the [M14 candidate baseline](bam-efficiency-candidate.md),
from checks run [50673212892](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50673212892)
at source commit d5a9605 on hosted ubuntu-latest and macos-latest runners. Both
reports are retained verbatim in the
[CI evidence](../project/evidence/ci-50673212892/summary.json). Each report
binds the candidate amendment, the [efficiency protocol](bam-efficiency.md) and
its [version 2 addendum](bam-efficiency-v2.md) by SHA-256; all three digests
equal the committed files.

The study informs D031 C1 end to end. It is a synthetic loopback study with
a `fast` profile and a `paced` gateway profile (25 ms per request and 16 MiB/s
per data response). Paced mode is not a WAN, and no WAN claim follows.

## Runs and truth

- **Client.** The candidate is the exact 0.3.0a1 wheel built from d5a9605 and
  qualified by the package gate in the same job (`2c836112…` on ubuntu,
  `170896de…` on macOS). It packages `genewire/genewire-bam-filter` from the
  same source as the filter in the
  [v3 component study](bam-native-filter-v3-results.md). The amendment text
  says the candidate carries the RFC 0006 decoder, which was true when it was
  declared; at d5a9605 the filter is the RFC 0007 pass-through filter.
- **References.** standalone samtools 1.25 with HTSlib 1.25, built and
  truth-checked on each runner (libdeflate 1.23 on ubuntu, 1.27 on macOS), and
  the pinned htsget-rs server behind the metered gateway.
- **Matrix.** Each runner has 288 observations (240 measured, 48 warmups): two
  sizes × two profiles × six clients × twelve rounds. All 288 passed
  full-record and header truth on both runners, and both reports say
  `successful` and `qualifying_matrix`.
- **Workload.** The 100,000-record source selects 1,009 records; the
  1,000,000-record source (39,217,215 bytes) selects 500,009.

## Method of comparison

For every runner, size, profile and comparator, the candidate's ten measured
observations are paired with the comparator's by repeat. Ratios are candidate
over comparator, computed with `comparison()` from
[`tools/check_competitive.py`](../../tools/check_competitive.py): the median of
the ten paired ratios and a descriptive 95% bootstrap interval (2,000
resamples, seed 20261128). The computation over the retained observations
reproduces the `paired_descriptive_comparisons` stored in both reports exactly.

Labels follow the inherited 20% rule. **Benefit** needs a ratio of at most 0.80
with the interval below 1; **cost** needs at least 1.25 with the interval above
1. Anything else has no label. The interval is descriptive, not population
significance. Sampled RSS is the 2 ms sampled client-tree peak, a lower bound.

## ubuntu-latest

Medians of ten measured rounds: elapsed seconds / client-tree CPU seconds /
sampled client-tree RSS in MiB.

| Records / profile | candidate | pysam htsget | pysam indexed remote | full copy | samtools indexed remote | samtools htsget |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 / fast | 0.123 / 0.114 / 31.0 | 0.136 / 0.118 / 34.1 | 0.129 / 0.080 / 34.4 | 0.165 / 0.158 / 31.1 | 0.020 / 0.010 / 13.7 | 0.057 / 0.040 / 13.5 |
| 100,000 / paced | 0.454 / 0.123 / 30.8 | 0.535 / 0.116 / 34.2 | 0.306 / 0.079 / 34.4 | 0.425 / 0.158 / 31.1 | 0.167 / 0.010 / 13.3 | 0.376 / 0.039 / 13.5 |
| 1,000,000 / fast | 0.251 / 0.296 / 31.8 | 2.750 / 2.660 / 34.3 | 2.759 / 2.641 / 34.4 | 3.099 / 3.009 / 31.2 | 0.812 / 0.740 / 13.7 | 1.047 / 0.969 / 13.5 |
| 1,000,000 / paced | 1.683 / 0.314 / 30.9 | 3.169 / 2.679 / 34.2 | 2.956 / 2.651 / 34.4 | 5.483 / 3.004 / 31.3 | 1.451 / 0.740 / 13.7 | 1.668 / 0.979 / 13.5 |

Paired median ratios, candidate over comparator, with the descriptive bootstrap
interval. Bold marks a label.

| Records / profile | Candidate vs | Elapsed | CPU | Sampled RSS |
| --- | --- | --- | --- | --- |
| 100,000 / fast | pysam htsget | 0.902 (0.881–0.938) | 0.962 (0.946–0.994) | 0.906 (0.903–0.909) |
| 100,000 / fast | pysam indexed remote | 0.950 (0.920–0.978) | 1.417 (1.392–1.447) **cost** | 0.902 (0.899–0.905) |
| 100,000 / fast | full copy | 0.744 (0.687–0.767) **benefit** | 0.712 (0.660–0.731) **benefit** | 0.994 (0.992–0.998) |
| 100,000 / fast | samtools indexed remote | 6.095 (5.980–7.377) **cost** | 11.873 (11.645–12.070) **cost** | 2.261 (2.256–2.301) **cost** |
| 100,000 / fast | samtools htsget | 2.173 (2.146–2.248) **cost** | 2.832 (2.732–2.930) **cost** | 2.297 (2.277–2.306) **cost** |
| 100,000 / paced | pysam htsget | 0.849 (0.844–0.851) | 1.055 (1.043–1.076) | 0.900 (0.898–0.901) |
| 100,000 / paced | pysam indexed remote | 1.488 (1.479–1.510) **cost** | 1.546 (1.522–1.576) **cost** | 0.895 (0.891–0.900) |
| 100,000 / paced | full copy | 1.070 (1.057–1.073) | 0.772 (0.757–0.782) **benefit** | 0.991 (0.985–0.994) |
| 100,000 / paced | samtools indexed remote | 2.717 (2.662–2.741) **cost** | 12.662 (12.198–13.033) **cost** | 2.321 (2.291–2.337) **cost** |
| 100,000 / paced | samtools htsget | 1.210 (1.205–1.214) | 3.127 (2.984–3.200) **cost** | 2.284 (2.277–2.303) **cost** |
| 1,000,000 / fast | pysam htsget | 0.091 (0.090–0.093) **benefit** | 0.111 (0.109–0.112) **benefit** | 0.927 (0.919–0.941) |
| 1,000,000 / fast | pysam indexed remote | 0.091 (0.090–0.093) **benefit** | 0.112 (0.110–0.113) **benefit** | 0.927 (0.917–0.941) |
| 1,000,000 / fast | full copy | 0.081 (0.080–0.083) **benefit** | 0.099 (0.097–0.099) **benefit** | 1.024 (1.010–1.039) |
| 1,000,000 / fast | samtools indexed remote | 0.311 (0.303–0.317) **benefit** | 0.398 (0.391–0.403) **benefit** | 2.320 (2.295–2.354) **cost** |
| 1,000,000 / fast | samtools htsget | 0.240 (0.237–0.242) **benefit** | 0.305 (0.299–0.306) **benefit** | 2.351 (2.335–2.388) **cost** |
| 1,000,000 / paced | pysam htsget | 0.531 (0.529–0.533) **benefit** | 0.117 (0.116–0.118) **benefit** | 0.904 (0.901–0.906) |
| 1,000,000 / paced | pysam indexed remote | 0.569 (0.564–0.574) **benefit** | 0.118 (0.118–0.119) **benefit** | 0.899 (0.896–0.905) |
| 1,000,000 / paced | full copy | 0.307 (0.307–0.308) **benefit** | 0.104 (0.104–0.105) **benefit** | 0.991 (0.989–0.995) |
| 1,000,000 / paced | samtools indexed remote | 1.160 (1.156–1.162) | 0.423 (0.410–0.429) **benefit** | 2.265 (2.252–2.273) **cost** |
| 1,000,000 / paced | samtools htsget | 1.009 (1.009–1.010) | 0.320 (0.311–0.326) **benefit** | 2.296 (2.284–2.303) **cost** |

## macos-latest

| Records / profile | candidate | pysam htsget | pysam indexed remote | full copy | samtools indexed remote | samtools htsget |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 / fast | 0.301 / 0.084 / 31.8 | 0.139 / 0.104 / 32.6 | 0.098 / 0.077 / 32.8 | 0.164 / 0.134 / 33.2 | 0.027 / 0.009 / 7.0 | 0.072 / 0.034 / 9.1 |
| 100,000 / paced | 1.705 / 0.125 / 31.4 | 2.062 / 0.153 / 32.7 | 0.930 / 0.099 / 32.8 | 1.625 / 0.181 / 33.2 | 0.810 / 0.013 / 8.9 | 1.900 / 0.076 / 9.2 |
| 1,000,000 / fast | 0.386 / 0.236 / 32.9 | 2.445 / 2.398 / 32.7 | 2.411 / 2.384 / 32.9 | 2.742 / 2.691 / 33.2 | 0.648 / 0.618 / 9.6 | 0.866 / 0.827 / 9.1 |
| 1,000,000 / paced | 7.892 / 0.455 / 31.7 | 8.356 / 2.603 / 32.6 | 7.446 / 2.565 / 32.9 | 15.557 / 2.755 / 33.1 | 7.347 / 1.062 / 9.6 | 7.950 / 1.274 / 9.1 |

| Records / profile | Candidate vs | Elapsed | CPU | Sampled RSS |
| --- | --- | --- | --- | --- |
| 100,000 / fast | pysam htsget | 2.118 (2.017–2.362) **cost** | 0.808 (0.775–0.846) | 0.973 (0.969–0.978) |
| 100,000 / fast | pysam indexed remote | 3.047 (2.786–3.224) **cost** | 1.083 (1.011–1.136) | 0.971 (0.969–0.994) |
| 100,000 / fast | full copy | 1.830 (1.688–1.982) **cost** | 0.623 (0.591–0.637) **benefit** | 0.960 (0.955–0.961) |
| 100,000 / fast | samtools indexed remote | 10.916 (9.964–12.520) **cost** | 9.320 (7.814–9.613) **cost** | 4.518 (4.164–4.619) **cost** |
| 100,000 / fast | samtools htsget | 4.156 (3.865–4.748) **cost** | 2.456 (2.434–2.557) **cost** | 3.482 (3.470–3.497) **cost** |
| 100,000 / paced | pysam htsget | 0.867 (0.784–0.930) | 0.821 (0.717–0.973) | 0.961 (0.958–0.965) |
| 100,000 / paced | pysam indexed remote | 1.833 (1.762–1.867) **cost** | 1.272 (1.066–1.472) **cost** | 0.959 (0.953–0.963) |
| 100,000 / paced | full copy | 1.043 (0.986–1.171) | 0.708 (0.641–0.752) **benefit** | 0.948 (0.943–0.950) |
| 100,000 / paced | samtools indexed remote | 2.232 (1.983–2.331) **cost** | 10.862 (7.878–12.869) **cost** | 3.526 (3.516–3.535) **cost** |
| 100,000 / paced | samtools htsget | 0.901 (0.839–1.061) | 1.689 (1.595–1.941) **cost** | 3.436 (3.415–3.446) **cost** |
| 1,000,000 / fast | pysam htsget | 0.158 (0.149–0.176) **benefit** | 0.098 (0.097–0.099) **benefit** | 1.006 (0.995–1.015) |
| 1,000,000 / fast | pysam indexed remote | 0.158 (0.152–0.176) **benefit** | 0.098 (0.097–0.100) **benefit** | 0.998 (0.990–1.009) |
| 1,000,000 / fast | full copy | 0.143 (0.134–0.156) **benefit** | 0.088 (0.085–0.089) **benefit** | 0.988 (0.980–0.997) |
| 1,000,000 / fast | samtools indexed remote | 0.590 (0.573–0.653) **benefit** | 0.381 (0.371–0.385) **benefit** | 3.413 (3.392–3.468) **cost** |
| 1,000,000 / fast | samtools htsget | 0.440 (0.421–0.500) **benefit** | 0.284 (0.274–0.288) **benefit** | 3.590 (3.552–3.633) **cost** |
| 1,000,000 / paced | pysam htsget | 0.972 (0.915–0.986) | 0.175 (0.170–0.181) **benefit** | 0.973 (0.969–0.975) |
| 1,000,000 / paced | pysam indexed remote | 1.069 (1.016–1.106) | 0.178 (0.173–0.185) **benefit** | 0.965 (0.962–0.967) |
| 1,000,000 / paced | full copy | 0.510 (0.480–0.531) **benefit** | 0.165 (0.160–0.170) **benefit** | 0.958 (0.955–0.960) |
| 1,000,000 / paced | samtools indexed remote | 1.093 (1.034–1.120) | 0.425 (0.414–0.444) **benefit** | 3.312 (3.287–3.321) **cost** |
| 1,000,000 / paced | samtools htsget | 1.005 (0.955–1.073) | 0.355 (0.344–0.406) **benefit** | 3.476 (3.425–3.499) **cost** |

## Against standalone samtools (C1)

| Runner | Cell | Elapsed vs indexed remote | Elapsed vs htsget | CPU vs both | RSS vs both |
| --- | --- | --- | --- | --- | --- |
| ubuntu | 1,000,000 / fast | 0.311 benefit | 0.240 benefit | 0.305–0.398 benefit | 2.320–2.351 cost |
| ubuntu | 1,000,000 / paced | 1.160 none | 1.009 none | 0.320–0.423 benefit | 2.265–2.296 cost |
| ubuntu | 100,000 / fast | 6.095 cost | 2.173 cost | 2.832–11.873 cost | 2.261–2.297 cost |
| ubuntu | 100,000 / paced | 2.717 cost | 1.210 none | 3.127–12.662 cost | 2.284–2.321 cost |
| macOS | 1,000,000 / fast | 0.590 benefit | 0.440 benefit | 0.284–0.381 benefit | 3.413–3.590 cost |
| macOS | 1,000,000 / paced | 1.093 none | 1.005 none | 0.355–0.425 benefit | 3.312–3.476 cost |
| macOS | 100,000 / fast | 10.916 cost | 4.156 cost | 2.456–9.320 cost | 3.482–4.518 cost |
| macOS | 100,000 / paced | 2.232 cost | 0.901 none | 1.689–10.862 cost | 3.436–3.526 cost |

- **Time.** The candidate carries an elapsed benefit label against both
  samtools paths only in the million-record `fast` cells, on both runners. In
  the million-record `paced` cells it is level with both (1.005–1.160, no
  label).
- **Small queries (loss).** At 100,000 records the candidate carries an elapsed
  cost label against samtools indexed remote in both profiles on both runners,
  and against samtools htsget in the `fast` profile. Against samtools htsget in
  the `paced` profile it has no label (1.210 on ubuntu, 0.901 on macOS). The
  candidate's median elapsed time at 100,000 records `fast` is 0.123 s on
  ubuntu and 0.301 s on macOS, against 0.020 s and 0.027 s for samtools
  indexed remote.
- **CPU.** Lower than both samtools paths (benefit) at a million records, and a
  cost label at 100,000 records in every cell.
- **Memory (loss).** Sampled client-tree RSS carries a cost label against both
  samtools paths in all 16 cells: 2.26–2.35× on ubuntu and 3.31–4.52× on macOS.
  The candidate's median is 30.8–32.9 MiB against 7.0–13.7 MiB for samtools.

So C1 holds end to end for elapsed time only in the million-record `fast`
cells, on both runners, with a CPU benefit and an RSS cost beside it. It does
not hold for the `paced` million-record cells, for 100,000-record queries or
for memory.

## Against the Python clients

- **Million records.** Benefit labels in elapsed time and CPU against pysam
  htsget, pysam indexed remote and full copy in every cell on both runners,
  except macOS `paced`, where elapsed is level with both pysam paths (0.972 and
  1.069, no label) and still a benefit against full copy (0.510). RSS has no
  label (0.899–1.024 on ubuntu, 0.958–1.006 on macOS).
- **100,000 records.** No elapsed benefit except against full copy on ubuntu
  `fast` (0.744). Elapsed cost labels: against pysam indexed remote on ubuntu
  `paced` (1.488), and against all three Python clients on macOS `fast`
  (1.830–3.047) plus pysam indexed remote on macOS `paced` (1.833). CPU is a
  benefit against full copy in all four cells (0.623–0.772) and carries cost
  labels against pysam indexed remote on ubuntu (1.417 and 1.546) and on macOS
  `paced` (1.272). RSS has no label (0.895–0.994 on ubuntu, 0.948–0.973 on
  macOS).

## Limits

- Synthetic BAM, warm local filesystem and a shared loopback host; one run per
  runner, reported separately.
- `paced` is a gateway delay model, not a WAN or global bandwidth cap.
- Sampled tree RSS is a lower bound; kernel and combined RSS statistics are
  diagnostics only and are not ranked here.
- The bootstrap interval is descriptive.
- This run is the baseline that later M14 changes are measured against. The
  frozen-wheel run in the same job is a separate study and is not paired with
  these cells.
