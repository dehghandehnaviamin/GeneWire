# M13 native BAM filter component results

Local macOS arm64 run on 2026-11-29 under the predeclared
[protocol v1](bam-native-filter.md). The
[source-bound evidence](../project/evidence/2026-11-29-m13-native-filter/summary.json)
retains all 240 trials (200 measured, 40 warmups), the exact native and samtools
binary hashes and a re-verified archive of the 90 measured source inputs.

## Truth

For every query, each of the five methods produced output whose full-record
SAM-text count and digest, and whose header, matched an independent pysam
scan. Every timed trial matched its method's validated payload digest. The
decompressed outputs were byte-identical across pysam, the native filter and
samtools in all four queries.

## Results

Million-record seeded BAM (39,217,215 bytes); median seconds, median child CPU
seconds and median peak child RSS.

| Query | Method | Elapsed s | CPU s | Peak RSS MiB |
| --- | --- | ---: | ---: | ---: |
| one-percent | pysam_worker | 0.697 | 0.687 | 24.3 |
| one-percent | native_1 | 0.203 | 0.200 | 2.5 |
| one-percent | samtools_1 | 0.565 | 0.561 | 6.6 |
| one-percent | native_4 | 0.072 | 0.297 | 7.7 |
| one-percent | samtools_4 | 0.423 | 0.608 | 9.9 |
| half | pysam_worker | 2.719 | 2.683 | 24.3 |
| half | native_1 | 0.735 | 0.689 | 2.5 |
| half | samtools_1 | 1.074 | 1.055 | 6.6 |
| half | native_4 | 0.244 | 1.050 | 10.1 |
| half | samtools_4 | 0.454 | 1.204 | 12.0 |
| remaining | pysam_worker | 3.731 | 3.679 | 24.3 |
| remaining | native_1 | 0.946 | 0.921 | 2.5 |
| remaining | samtools_1 | 1.319 | 1.300 | 6.6 |
| remaining | native_4 | 0.307 | 1.427 | 11.3 |
| remaining | samtools_4 | 0.480 | 1.505 | 11.9 |
| full | pysam_worker | 4.760 | 4.697 | 24.3 |
| full | native_1 | 1.189 | 1.158 | 2.4 |
| full | samtools_1 | 1.589 | 1.557 | 6.6 |
| full | native_4 | 0.383 | 1.830 | 11.4 |
| full | samtools_4 | 0.492 | 1.909 | 12.0 |

Paired elapsed ratios (median, with the 10th–90th percentile range):

| Query | native_1 / pysam | native_1 / samtools_1 | native_4 / samtools_4 |
| --- | --- | --- | --- |
| one-percent | 0.291 (0.283–0.315) | 0.359 (0.346–0.382) | 0.169 (0.164–0.185) |
| half | 0.265 (0.253–0.280) | 0.677 (0.648–0.705) | 0.539 (0.493–0.611) |
| remaining | 0.252 (0.246–0.259) | 0.714 (0.700–0.741) | 0.638 (0.617–0.714) |
| full | 0.248 (0.244–0.262) | 0.749 (0.735–0.788) | 0.787 (0.741–0.882) |

## Reading the results

- **Against the current product child:** the native filter takes about a
  quarter of the pysam worker's elapsed time and CPU, at a tenth of its peak
  RSS, in every query. This meets the 20% rule, so the component benefit label
  applies.
- **Against standalone samtools 1.25:** the native filter has the lower median
  elapsed time in all eight cells, and lower CPU and RSS at one thread. The
  protocol did not predeclare a benefit label against samtools, so this result
  is descriptive, not a ranking. The full-span four-thread interval
  (0.741–0.882) crosses 0.80.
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
is above standalone samtools' 6.6 MiB. Launching the native executable
directly would remove that floor. This is an M13 follow-up and is not claimed
here. These rows are a descriptive integration check, not protocol cells.

## Limits

- One shared host with warm caches; Linux is not yet observed.
- CPU and RSS are the child process only.
- The product child runs this filter inside Python, so it adds interpreter
  startup that this component study does not measure.
- This is not an end-to-end, remote or recovery result, and it is not a
  general claim against samtools or HTSlib.
- Integrated product measurements and Linux/macOS CI come next under M13.
