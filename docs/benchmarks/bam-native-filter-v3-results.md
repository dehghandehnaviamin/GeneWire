# M14 native BAM filter component results, protocol v3

These are the first [protocol v3](bam-native-filter-v3.md) cells, from checks
run [50673212892](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50673212892)
at source commit d5a9605 on hosted ubuntu-latest and macos-latest runners. Both
reports are retained verbatim in the
[CI evidence](../project/evidence/ci-50673212892/summary.json). Each report
binds protocol v3 by SHA-256 (`d2f27754…`, the committed file) and the v1 and
v2 documents it inherits.

The study informs D031 C1 at component level only. It times the child filter
on a local file with warm caches. It does not include the client, transport,
staging or Python start-up; end-to-end figures are in the
[candidate efficiency results](bam-efficiency-candidate-results.md).

## Runs and truth

| Runner | Platform | CPUs | samtools / HTSlib / libdeflate | Launcher floor (`/usr/bin/true`) |
| --- | --- | ---: | --- | ---: |
| ubuntu-latest | Linux x86_64 | 4 | 1.25 / 1.25 / 1.23 | 1,466,368 B (1.4 MiB) |
| macos-latest | Darwin arm64 | 3 | 1.25 / 1.25 / 1.27 | 1,294,336 B (1.2 MiB) |

pysam is 0.24.1 with HTSlib 1.24, and Python is 3.14.11 on both runners. The
fixture is the seeded million-record BAM (39,217,215 bytes). The queries select
10,009 (one-percent), 500,009 (half), 750,009 (remaining) and 1,000,000 (full)
records.

- **Provenance.** On each runner the packaged `genewire-bam-filter` equals a
  `cargo build --release --locked` of the checkout (`equals_source_build`).
  Its digest is `4666ac9e…` on ubuntu and `47671678…` on macOS.
- **Truth.** All four queries pass validation on both runners. The decoded
  outputs of all five methods are byte-identical, and each matches the
  independent pysam scan in record count, SAM-text digest and header.
- **Trials.** Each runner retains 240 trials (200 measured, 40 warmups) and 12
  floor trials. Every trial exited 0 with empty stderr.
- **Diagnostics.** The protocol stops a run on any failed `genewire-bam-stages`
  check. Both runs completed and report copied counts for every query.

## ubuntu-latest

Median of ten measured rounds. Peak RSS is the child's, measured through the
launcher.

| Query | Method | Elapsed s | CPU s | Peak RSS MiB | Output bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| one-percent | native_1 | 0.187 | 0.187 | 2.8 | 392,313 |
| one-percent | native_4 | 0.090 | 0.280 | 3.9 | 392,313 |
| one-percent | samtools_1 | 0.600 | 0.599 | 10.3 | 354,049 |
| one-percent | samtools_4 | 0.476 | 0.700 | 12.7 | 354,049 |
| one-percent | pysam_worker | 0.856 | 0.855 | 23.8 | 392,640 |
| half | native_1 | 0.201 | 0.201 | 2.9 | 19,607,842 |
| half | native_4 | 0.100 | 0.301 | 4.0 | 19,607,842 |
| half | samtools_1 | 1.252 | 1.189 | 10.3 | 17,673,077 |
| half | samtools_4 | 0.680 | 1.728 | 13.5 | 17,673,077 |
| half | pysam_worker | 3.055 | 2.987 | 23.7 | 19,609,971 |
| remaining | native_1 | 0.207 | 0.207 | 2.7 | 29,412,787 |
| remaining | native_4 | 0.103 | 0.312 | 3.5 | 29,412,787 |
| remaining | samtools_1 | 1.578 | 1.487 | 10.3 | 26,507,248 |
| remaining | samtools_4 | 0.772 | 2.242 | 13.5 | 26,507,248 |
| remaining | pysam_worker | 4.197 | 4.086 | 23.7 | 29,414,415 |
| full | native_1 | 0.214 | 0.214 | 2.5 | 39,217,215 |
| full | native_4 | 0.105 | 0.321 | 3.5 | 39,217,215 |
| full | samtools_1 | 1.897 | 1.775 | 10.3 | 35,339,630 |
| full | samtools_4 | 0.867 | 2.694 | 13.5 | 35,339,630 |
| full | pysam_worker | 5.245 | 5.106 | 23.7 | 39,217,215 |

Paired per-round ratios: median and 10th–90th percentile (n = 10). Output size
is constant within each method, so its ratio has no spread.

| Query | Pair | Elapsed (p10–p90) | CPU (p10–p90) | Peak RSS (p10–p90) | Output bytes | Elapsed label | Losses |
| --- | --- | --- | --- | --- | ---: | --- | --- |
| one-percent | native_1/samtools_1 | 0.312 (0.308–0.315) | 0.313 (0.308–0.315) | 0.273 (0.268–0.276) | 1.108 | benefit | output size |
| one-percent | native_4/samtools_4 | 0.189 (0.182–0.195) | 0.400 (0.386–0.406) | 0.303 (0.295–0.317) | 1.108 | benefit | output size |
| one-percent | native_1/pysam | 0.218 (0.214–0.220) | 0.218 (0.214–0.220) | 0.118 (0.116–0.119) | 0.999 | benefit | none |
| one-percent | native_4/pysam | 0.105 (0.102–0.105) | 0.328 (0.319–0.331) | 0.163 (0.160–0.169) | 0.999 | benefit | none |
| half | native_1/samtools_1 | 0.160 (0.157–0.163) | 0.169 (0.166–0.171) | 0.279 (0.274–0.287) | 1.109 | benefit | output size |
| half | native_4/samtools_4 | 0.147 (0.134–0.157) | 0.175 (0.170–0.176) | 0.299 (0.285–0.311) | 1.109 | benefit | output size |
| half | native_1/pysam | 0.066 (0.065–0.067) | 0.067 (0.066–0.068) | 0.122 (0.118–0.124) | 1.000 | benefit | none |
| half | native_4/pysam | 0.033 (0.032–0.034) | 0.101 (0.100–0.102) | 0.169 (0.163–0.176) | 1.000 | benefit | none |
| remaining | native_1/samtools_1 | 0.131 (0.130–0.132) | 0.139 (0.137–0.140) | 0.260 (0.255–0.266) | 1.110 | benefit | output size |
| remaining | native_4/samtools_4 | 0.132 (0.131–0.135) | 0.139 (0.139–0.140) | 0.260 (0.253–0.276) | 1.110 | benefit | output size |
| remaining | native_1/pysam | 0.049 (0.049–0.050) | 0.051 (0.050–0.051) | 0.114 (0.111–0.115) | 1.000 | benefit | none |
| remaining | native_4/pysam | 0.024 (0.024–0.025) | 0.077 (0.076–0.077) | 0.148 (0.145–0.159) | 1.000 | benefit | none |
| full | native_1/samtools_1 | 0.113 (0.112–0.113) | 0.120 (0.119–0.121) | 0.247 (0.241–0.255) | 1.110 | benefit | output size |
| full | native_4/samtools_4 | 0.121 (0.118–0.122) | 0.119 (0.118–0.120) | 0.258 (0.247–0.266) | 1.110 | benefit | output size |
| full | native_1/pysam | 0.041 (0.040–0.041) | 0.042 (0.042–0.042) | 0.107 (0.106–0.110) | 1.000 | benefit | none |
| full | native_4/pysam | 0.020 (0.019–0.020) | 0.063 (0.062–0.063) | 0.147 (0.141–0.152) | 1.000 | benefit | none |

## macos-latest

| Query | Method | Elapsed s | CPU s | Peak RSS MiB | Output bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| one-percent | native_1 | 0.170 | 0.170 | 2.2 | 392,313 |
| one-percent | native_4 | 0.081 | 0.226 | 3.2 | 392,313 |
| one-percent | samtools_1 | 0.519 | 0.517 | 6.8 | 354,049 |
| one-percent | samtools_4 | 0.486 | 0.647 | 10.2 | 354,049 |
| one-percent | pysam_worker | 0.645 | 0.642 | 26.2 | 392,640 |
| half | native_1 | 0.184 | 0.183 | 2.2 | 19,607,842 |
| half | native_4 | 0.090 | 0.245 | 3.2 | 19,607,842 |
| half | samtools_1 | 1.054 | 1.048 | 6.8 | 17,673,077 |
| half | samtools_4 | 0.568 | 1.194 | 11.7 | 17,673,077 |
| half | pysam_worker | 2.697 | 2.685 | 26.2 | 19,609,971 |
| remaining | native_1 | 0.196 | 0.195 | 2.1 | 29,412,787 |
| remaining | native_4 | 0.096 | 0.253 | 3.2 | 29,412,787 |
| remaining | samtools_1 | 1.321 | 1.311 | 6.8 | 26,507,248 |
| remaining | samtools_4 | 0.638 | 1.485 | 11.8 | 26,507,248 |
| remaining | pysam_worker | 3.878 | 3.861 | 26.2 | 29,414,415 |
| full | native_1 | 0.192 | 0.192 | 2.0 | 39,217,215 |
| full | native_4 | 0.098 | 0.257 | 2.9 | 39,217,215 |
| full | samtools_1 | 1.537 | 1.535 | 6.8 | 35,339,630 |
| full | samtools_4 | 0.699 | 1.745 | 11.8 | 35,339,630 |
| full | pysam_worker | 4.631 | 4.624 | 26.2 | 39,217,215 |

| Query | Pair | Elapsed (p10–p90) | CPU (p10–p90) | Peak RSS (p10–p90) | Output bytes | Elapsed label | Losses |
| --- | --- | --- | --- | --- | ---: | --- | --- |
| one-percent | native_1/samtools_1 | 0.328 (0.326–0.336) | 0.328 (0.326–0.336) | 0.319 (0.318–0.319) | 1.108 | benefit | output size |
| one-percent | native_4/samtools_4 | 0.169 (0.160–0.183) | 0.350 (0.343–0.356) | 0.312 (0.301–0.319) | 1.108 | benefit | output size |
| one-percent | native_1/pysam | 0.265 (0.258–0.271) | 0.265 (0.259–0.271) | 0.082 (0.082–0.082) | 0.999 | benefit | none |
| one-percent | native_4/pysam | 0.127 (0.122–0.137) | 0.355 (0.345–0.361) | 0.122 (0.120–0.123) | 0.999 | benefit | none |
| half | native_1/samtools_1 | 0.175 (0.164–0.178) | 0.176 (0.170–0.178) | 0.321 (0.320–0.322) | 1.109 | benefit | output size |
| half | native_4/samtools_4 | 0.160 (0.148–0.164) | 0.206 (0.200–0.210) | 0.276 (0.269–0.285) | 1.109 | benefit | output size |
| half | native_1/pysam | 0.068 (0.066–0.070) | 0.069 (0.067–0.070) | 0.083 (0.083–0.083) | 1.000 | benefit | none |
| half | native_4/pysam | 0.034 (0.032–0.035) | 0.092 (0.087–0.092) | 0.123 (0.122–0.125) | 1.000 | benefit | none |
| remaining | native_1/samtools_1 | 0.144 (0.139–0.156) | 0.142 (0.141–0.147) | 0.316 (0.316–0.316) | 1.110 | benefit | output size |
| remaining | native_4/samtools_4 | 0.148 (0.126–0.161) | 0.171 (0.168–0.175) | 0.273 (0.268–0.276) | 1.110 | benefit | output size |
| remaining | native_1/pysam | 0.050 (0.049–0.055) | 0.050 (0.049–0.052) | 0.082 (0.081–0.082) | 1.000 | benefit | none |
| remaining | native_4/pysam | 0.025 (0.024–0.025) | 0.067 (0.065–0.068) | 0.123 (0.121–0.124) | 1.000 | benefit | none |
| full | native_1/samtools_1 | 0.124 (0.122–0.126) | 0.123 (0.122–0.126) | 0.291 (0.290–0.291) | 1.110 | benefit | output size |
| full | native_4/samtools_4 | 0.143 (0.130–0.169) | 0.148 (0.144–0.151) | 0.247 (0.243–0.254) | 1.110 | benefit | output size |
| full | native_1/pysam | 0.041 (0.041–0.042) | 0.041 (0.041–0.042) | 0.075 (0.075–0.076) | 1.000 | benefit | none |
| full | native_4/pysam | 0.021 (0.021–0.028) | 0.055 (0.054–0.057) | 0.111 (0.108–0.114) | 1.000 | benefit | none |

## Copied-block shares

The diagnostic counts are identical for one and four threads and on both
runners. In every query the copied blocks equal the diagnostic's eligible
blocks. No block was lost to block edges or to bin checks.

| Query | Copied / eligible blocks | Output data blocks | Copied-block share | Copied / output payload bytes | Copied-payload share | Input blocks | Lost to header / rejection |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| one-percent | 31 / 31 | 33 | 0.9394 | 2,021,355 / 2,071,953 | 0.9756 | 3,176 | 1 / 3,143 |
| half | 1,586 / 1,586 | 1,588 | 0.9987 | 103,415,130 / 103,501,953 | 0.9992 | 3,176 | 1 / 1,588 |
| remaining | 2,381 / 2,381 | 2,382 | 0.9996 | 155,212,740 / 155,251,953 | 0.9997 | 3,176 | 1 / 793 |
| full | 3,174 / 3,174 | 3,175 | 0.9997 | 206,888,890 / 206,888,980 | 1.0000 | 3,176 | 1 / 0 |

Each output also has one empty BGZF block. The input has 3,176 blocks, one of
them empty. In the full query, 90 decompressed bytes
are not copied: the rounded share is 1.0000, but it is not exactly 1.

## RSS floor

Every method's median peak RSS is above the launcher floor in every query on
both runners (`rss_above_floor` is true for all 40 method and query pairs), so
all RSS ratios compare the methods' own memory (`rss: comparable`). The native
filter's medians (2.0–4.0 MiB) are only 0.8–2.5 MiB above the floor.

## Labels and losses

- **C1, component level.** All eight native-vs-samtools cells (four queries ×
  one and four threads) carry the **benefit** label on both runners. The median
  elapsed ratios are 0.113–0.312 on ubuntu and 0.124–0.328 on macOS. No cell
  carries a cost label, so there is no component C1 miss on either runner.
- **Against pysam_worker.** Every cell keeps the benefit label: 0.020–0.218 on
  ubuntu and 0.021–0.265 on macOS. There is no regression of that label.
- **Output size (loss).** The output is 10.8–11.0% larger than samtools' in
  every cell on both runners (ratio 1.108–1.110). This is the expected cost of
  copied blocks keeping the source's compression, and it is reported as a loss.
  Against pysam_worker the output ratio is 0.999–1.000, so no loss.
- **Other metrics.** No elapsed, CPU or peak-RSS loss: every median paired
  ratio in those metrics is below 1.00.
- **Version 2 comparison.** No version 2 run exists on these runners; the only
  version 2 run was local. The protocol's descriptive regression check against
  version 2 on the same host therefore cannot be applied. Version 3 cells are
  not paired with any earlier version.

## Limits

- One run per runner, on a shared hosted machine with warm caches. The runners
  are reported separately.
- CPU and RSS are the child's only, above the launcher floor.
- The fixture's writer never splits a record across blocks. That is the best
  case for pass-through, so copied shares on other writers' files may be much
  lower.
- Output size depends on the input writer's compression.
- Copied shares come from a diagnostic run outside timing. They describe the
  output, not where the time went.
- The four-thread pair is approximate. RFC 0007 uses two fixed pools of four
  workers; samtools uses `-@ 4`.
- The samtools builds link different libdeflate versions on the two runners.
- This is a component result. It is not an end-to-end, remote or recovery
  result, and it is not a general claim against samtools or HTSlib.
