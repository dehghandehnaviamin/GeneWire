# M13 native BAM filter component results

The current local result uses [protocol v2](bam-native-filter-v2.md), which
amends [v1](bam-native-filter.md) by measuring each trial through a small
launcher. The amendment was needed because v1's peak-RSS figure is invalid on
Linux (see [below](#linux-ci-observation-protocol-v1)). The v1 macOS run is
retained in [its own evidence](../project/evidence/2026-11-29-m13-native-filter/summary.json),
and its medians agree with v2.

## Truth

For every query, each of the five methods produced output whose full-record
SAM-text count and digest, and whose header, matched an independent pysam
scan. Every timed trial matched its method's validated payload digest. The
decompressed outputs were byte-identical across pysam, the native filter and
samtools in all four queries. This holds for the local v1 and v2 runs and for
both v1 CI runners.

## Local macOS result, protocol v2

macOS arm64 with 8 CPUs, 2026-11-29. The
[source-bound evidence](../project/evidence/2026-11-29-m13-native-filter-v2/summary.json)
retains all 240 trials (200 measured, 40 warmups) and the 12 floor trials. The
launcher's no-op floor is 1.1 MiB, and every method's median peak RSS is
above it, so all RSS figures below are the methods' own.

Million-record seeded BAM (39,217,215 bytes); median seconds, median child CPU
seconds and median peak child RSS.

| Query | Method | Elapsed s | CPU s | Peak RSS MiB |
| --- | --- | ---: | ---: | ---: |
| one-percent | pysam_worker | 0.732 | 0.710 | 24.4 |
| one-percent | native_1 | 0.213 | 0.208 | 2.5 |
| one-percent | samtools_1 | 0.589 | 0.576 | 6.6 |
| one-percent | native_4 | 0.084 | 0.322 | 7.5 |
| one-percent | samtools_4 | 0.432 | 0.628 | 10.6 |
| half | pysam_worker | 2.732 | 2.682 | 24.4 |
| half | native_1 | 0.694 | 0.680 | 2.5 |
| half | samtools_1 | 1.072 | 1.056 | 6.6 |
| half | native_4 | 0.214 | 1.054 | 10.8 |
| half | samtools_4 | 0.449 | 1.201 | 11.9 |
| remaining | pysam_worker | 3.695 | 3.663 | 24.4 |
| remaining | native_1 | 0.916 | 0.909 | 2.5 |
| remaining | samtools_1 | 1.317 | 1.307 | 6.6 |
| remaining | native_4 | 0.286 | 1.413 | 11.1 |
| remaining | samtools_4 | 0.462 | 1.499 | 11.9 |
| full | pysam_worker | 4.725 | 4.675 | 24.4 |
| full | native_1 | 1.196 | 1.176 | 2.4 |
| full | samtools_1 | 1.592 | 1.566 | 6.6 |
| full | native_4 | 0.372 | 1.668 | 10.3 |
| full | samtools_4 | 0.478 | 1.929 | 12.3 |

Paired ratios: median elapsed (10th–90th percentile), then median CPU and
median peak RSS.

| Query | native_1 / pysam | native_1 / samtools_1 | native_4 / samtools_4 |
| --- | --- | --- | --- |
| one-percent | 0.288 (0.273–0.302); CPU 0.293; RSS 0.101 | 0.359 (0.319–0.381); CPU 0.359; RSS 0.370 | 0.193 (0.190–0.219); CPU 0.512; RSS 0.718 |
| half | 0.253 (0.243–0.282); CPU 0.252; RSS 0.100 | 0.645 (0.631–0.712); CPU 0.640; RSS 0.370 | 0.478 (0.457–0.507); CPU 0.884; RSS 0.926 |
| remaining | 0.248 (0.246–0.256); CPU 0.249; RSS 0.101 | 0.697 (0.666–0.723); CPU 0.696; RSS 0.369 | 0.614 (0.585–0.703); CPU 0.934; RSS 0.925 |
| full | 0.253 (0.248–0.256); CPU 0.250; RSS 0.100 | 0.748 (0.718–0.772); CPU 0.752; RSS 0.368 | 0.779 (0.749–0.906); CPU 0.867; RSS 0.838 |

## Linux CI observation, protocol v1

CI run [46286821703](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46286821703)
ran v1 on ubuntu-latest (x86_64, 4 CPUs) and macos-latest (arm64, 3 CPUs). Both
reports are archived in [the CI evidence](../project/evidence/ci-46286821703/summary.json).

On Linux, all five methods showed the same peak RSS within each query, and that
value rose with the parent's memory across queries (39.6 to 469.7 MiB). Linux
keeps `ru_maxrss` across `fork` and `execve`, so these values are the parent's
high-water mark, not child measurements. They are retained but are not results.
Elapsed and CPU do not inherit and are reported. Median paired elapsed ratios:

| Runner | native_1 / pysam | native_4 / pysam | native_1 / samtools_1 | native_4 / samtools_4 |
| --- | --- | --- | --- | --- |
| ubuntu-latest | 0.226–0.232 | 0.108–0.110 | 0.336–0.643 | 0.181–0.632 |
| macos-latest | 0.219–0.306 | 0.089–0.128 | 0.367–0.725 | 0.169–0.576 |

Each range runs across the four queries. On Linux, the largest per-query 90th
percentile for native_1/samtools_1 is 0.650 (full span). The samtools build
links libdeflate 1.23 on Linux and 1.26 on macOS. A v2 run in CI is pending.

## Reading the results

- **Against the current product child:** the native filter takes about a
  quarter of the pysam worker's elapsed time and CPU at one thread, at a tenth
  of its peak RSS, in every query. The Linux CI shows the same elapsed and CPU
  pattern. This meets the 20% rule, so the component benefit label applies.
- **Against standalone samtools 1.25:** the native filter has the lower median
  elapsed time in every cell of every run so far. At one thread its CPU is also
  lower, and its peak RSS is about 0.37× samtools'. At four threads its RSS is
  0.72–0.93× samtools'. The protocol did not predeclare a benefit label
  against samtools, so this is descriptive, not a ranking. The full-span
  four-thread interval (0.749–0.906) crosses 0.80.
- **Why the difference is plausible:** the native filter validates and copies
  each record's bytes. samtools fully decodes and re-encodes records and
  evaluates a generic `-e` filter expression. The two use different libdeflate
  integrations and different thread-pool structures.

## Integrated product child (informal)

After integration, a short local check outside the protocol ran the actual
product child, `python -m genewire._bam_native_consumer`, on the full-span
query. It used five measured runs after one warmup, with the same fixture.

| Child | Elapsed s | CPU s | Peak RSS MiB |
| --- | ---: | ---: | ---: |
| native filter inside Python (product) | 1.245 | 1.206 | 18.4 |
| pysam worker (previous product) | 4.686 | 4.666 | 24.4 |
| `python -c "import genewire"` only | 0.035 | 0.031 | 17.9 |

The Python host adds about 35 ms and sets an RSS floor of about 18 MiB, which
is above standalone samtools' 6.6 MiB. Later informal launcher runs put bare
`python -I -S` at 11.5 MiB and the native executable on empty input at
1.8 MiB, so only direct native launch removes the floor. That launch is
planned as an M17 packaging change and is not claimed here. These rows are a
descriptive integration check, not protocol cells.

## Limits

- Each run is on one shared host with warm caches. The protocol v2 run is
  local macOS only so far.
- CPU and RSS are the child process only.
- The product child runs this filter inside Python, so it adds interpreter
  startup that this component study does not measure.
- This is not an end-to-end, remote or recovery result, and it is not a
  general claim against samtools or HTSlib.
