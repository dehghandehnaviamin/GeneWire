# M11 frozen-baseline efficiency observations

State: local macOS observations, 2026-11-29; M11 remains in progress. The [predeclared
protocol](bam-efficiency.md) and [raw/source
evidence](../project/evidence/2026-11-29-m11-fetch/summary.json) retain all 288
observations: 240 measured, 48 warmups, all full-record and header gates passed.

No general latency or RSS lead is established. Standalone samtools/HTSlib 1.25 with
libdeflate has lower observed median elapsed time and sampled tree RSS in these cells.
The exact frozen client is public 0.2.0a1 from 14971e8/46207567423, not the current
development checkout. Locked pysam 0.24.1 paths remain separate from the newer
standalone reference.

For the million-record fast cell, GeneWire median elapsed time is 2.638 s versus 0.670 s
indexed samtools and 0.906 s samtools htsget. Paired descriptive ratios are 3.935 and
2.923. Both htsget paths offer about 21.19 MiB of body data. This motivates a component
study of decoding/filtering/startup; it does not isolate a sole cause or prove a
language effect.

| Source records | Profile | Client | Median seconds | Sampled tree RSS MiB | Gateway body MiB |
| --- | --- | --- | --- | --- | --- |
| 100000 | fast | genewire | 0.200 | 54.4 | 1.74 |
| 100000 | fast | htslib_htsget | 0.155 | 31.3 | 1.74 |
| 100000 | fast | indexed_remote | 0.111 | 31.4 | 4.38 |
| 100000 | fast | full_copy | 0.172 | 31.5 | 3.74 |
| 100000 | fast | samtools_indexed_remote | 0.029 | 8.8 | 3.81 |
| 100000 | fast | samtools_htsget | 0.064 | 9.4 | 1.74 |
| 100000 | paced | genewire | 0.535 | 53.9 | 1.74 |
| 100000 | paced | htslib_htsget | 0.642 | 31.3 | 1.74 |
| 100000 | paced | indexed_remote | 0.328 | 31.4 | 1.63 |
| 100000 | paced | full_copy | 0.515 | 31.7 | 3.74 |
| 100000 | paced | samtools_indexed_remote | 0.216 | 9.2 | 1.63 |
| 100000 | paced | samtools_htsget | 0.462 | 9.4 | 1.74 |
| 1000000 | fast | genewire | 2.638 | 55.5 | 21.19 |
| 1000000 | fast | htslib_htsget | 2.583 | 31.3 | 21.2 |
| 1000000 | fast | indexed_remote | 2.542 | 31.6 | 23.64 |
| 1000000 | fast | full_copy | 2.883 | 31.9 | 37.4 |
| 1000000 | fast | samtools_indexed_remote | 0.670 | 9.7 | 23.36 |
| 1000000 | fast | samtools_htsget | 0.906 | 9.6 | 21.19 |
| 1000000 | paced | genewire | 3.010 | 55.7 | 21.19 |
| 1000000 | paced | htslib_htsget | 3.148 | 31.5 | 21.2 |
| 1000000 | paced | indexed_remote | 2.780 | 31.6 | 21.57 |
| 1000000 | paced | full_copy | 6.397 | 31.8 | 37.4 |
| 1000000 | paced | samtools_indexed_remote | 2.015 | 9.6 | 20.14 |
| 1000000 | paced | samtools_htsget | 2.327 | 9.5 | 21.19 |

The million-record paced GeneWire/full-copy medians are 3.010/6.397 s, but avoiding a
full download is also a benefit of the existing regional tools. It is not a unique
GeneWire contribution or a general ranking over strong indexed clients.

CPU, requests, both storage counters, process samples, every paired comparison and every
warmup remain in the raw report. Unique file payload is deduplicated file length, not
physical allocation/I/O. Two-millisecond RSS sampling can miss peaks. Kernel max RSS is
kept separately and is not a concurrent process-tree sum; process-lifetime/kernel
statistics can also reflect launch/inherited mappings, particularly on [Linux
exec](https://github.com/torvalds/linux/blob/master/fs/exec.c). Treat kernel/combined
values as diagnostics, not a universal post-exec memory ranking.

The measurement snapshot contains all 73 original hashed inputs plus the exact protocol
and was re-extracted/hash-verified. The later standalone correctness tool has its own
74-input report and passes 12 original edge cases plus two actual HTTP paths on the
exact measured binary. These observations are not additional Python unit tests.

Next M11 gates: separate component and cache/retry costs, validate accounting on both
observed targets, and then select M12/M13 changes. No new product optimization, M11 exit
or public 0.3 release follows from this study.

The original archived engine also emitted kernel/combined descriptive ratios; all raw
values remain unchanged. Current tooling excludes those diagnostic fields from benefit
labels before wider-platform use. Primary sampled RSS disadvantages and all other losses
remain visible. This policy refinement does not rewrite the original source snapshot or
qualify a new product version.
