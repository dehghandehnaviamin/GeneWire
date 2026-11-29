# M11 observed CI cost envelope

State: complete M11 measurement gate, 2026-11-29. These are frozen public
0.2.0a1 observations on shared hosted runners, not candidate 0.3 benefits.
[Exact source/artifact/report identities](../project/evidence/ci-46244318956/summary.json)
bind 81 inputs at 361afd5. Every table cell has ten measured rounds plus two
warmups; all observations and variability remain in the raw reports.

The independent standalone baseline is samtools/HTSlib 1.25 with HTTP and
libdeflate, built and truth-checked on each runner. Python paths retain their
actual installed pysam/HTSlib configuration. Different builds are not an isolated
compression-cost experiment. Sampled RSS is a concurrent process-tree sample,
not a certified memory bound; kernel high-water values remain diagnostic only.

## ubuntu fetch

Full-record/header truth passes all 288 observations (240 measured/48 warmups).
Latency below is median seconds; sampled RSS follows in MiB.

| Records / profile | GeneWire | HTSlib htsget | Indexed HTSlib | Full copy | samtools indexed | samtools htsget |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 / fast | 0.248 / 54.3 | 0.168 / 34.4 | 0.148 / 34.5 | 0.211 / 31.2 | 0.026 / 13.8 | 0.072 / 13.6 |
| 100,000 / paced | 0.514 / 54.2 | 0.569 / 34.4 | 0.322 / 34.5 | 0.484 / 31.2 | 0.171 / 13.4 | 0.388 / 13.6 |
| 1,000,000 / fast | 3.435 / 55.6 | 3.298 / 34.5 | 3.281 / 34.5 | 3.765 / 31.2 | 0.947 / 13.8 | 1.263 / 13.6 |
| 1,000,000 / paced | 3.700 / 55.7 | 3.697 / 34.4 | 3.466 / 34.5 | 6.143 / 31.2 | 1.404 / 13.8 | 1.627 / 13.6 |

## ubuntu decode/filter/compress

144 trials (120 measured/24 warmups) and 43 semantic/admission controls pass.
Median seconds for the same original million-record source and output truth.

| Selection | Python loop | pysam C dispatch | Standalone scan | Dispatch / loop |
| --- | --- | --- | --- | --- |
| one-percent | 1.163 | 0.932 | 0.767 | 0.802 |
| half | 3.710 | 3.325 | 1.505 | 0.896 |
| remaining | 5.018 | 4.544 | 1.883 | 0.906 |
| full | 6.279 | 5.753 | 2.255 | 0.916 |

## macos fetch

Full-record/header truth passes all 288 observations (240 measured/48 warmups).
Latency below is median seconds; sampled RSS follows in MiB.

| Records / profile | GeneWire | HTSlib htsget | Indexed HTSlib | Full copy | samtools indexed | samtools htsget |
| --- | --- | --- | --- | --- | --- | --- |
| 100,000 / fast | 0.335 / 58.0 | 0.130 / 32.8 | 0.098 / 32.1 | 0.150 / 33.3 | 0.025 / 7.2 | 0.057 / 9.0 |
| 100,000 / paced | 1.628 / 57.5 | 1.802 / 32.8 | 1.005 / 33.0 | 1.451 / 33.3 | 0.737 / 8.8 | 1.474 / 9.0 |
| 1,000,000 / fast | 2.599 / 58.6 | 2.218 / 32.7 | 2.198 / 33.0 | 2.519 / 33.3 | 0.576 / 9.3 | 0.769 / 9.0 |
| 1,000,000 / paced | 6.712 / 57.6 | 7.653 / 32.7 | 7.365 / 33.0 | 14.313 / 33.4 | 7.491 / 9.3 | 7.414 / 8.9 |

## macos decode/filter/compress

144 trials (120 measured/24 warmups) and 43 semantic/admission controls pass.
Median seconds for the same original million-record source and output truth.

| Selection | Python loop | pysam C dispatch | Standalone scan | Dispatch / loop |
| --- | --- | --- | --- | --- |
| one-percent | 0.651 | 0.593 | 0.534 | 0.911 |
| half | 2.456 | 2.333 | 0.962 | 0.950 |
| remaining | 3.367 | 3.208 | 1.184 | 0.953 |
| full | 4.255 | 4.090 | 1.402 | 0.961 |

## Operational findings and decisions

Each runner also passes all 264 lifecycle operations (220 measured/44 warmups),
covering both 64 KiB/4 MiB chunks and interrupted/uninterrupted paths. Exact
prefix reuse, source/result truth, accepted inode and zero-network accepted/
Released retries are gates. Raw reports retain every operation and measured cost.

Committed keeps three unique full payloads (chunk cache, verified source and
result); the public hardlink adds a name, not another payload. Explicit cleanup
leaves the accepted result payload. Partial input spools are counted separately.
These are unique logical file bytes, not physical filesystem I/O or secure erase.

The component route fails the predeclared 20% elapsed threshold on both runners
and the independent local study. Keep the Python predicate and isolated decoder;
do not select the C dispatcher as the speed optimization. Standalone samtools
remains the stronger reference; no general competitive latency/RSS lead follows.

Select two bounded hypotheses under the existing cycle: native request setup
and connection ownership (M12), then redundant verified-input retention (M13).
The [predeclared transport method](native-transport.md) and proposed RFCs define
their separate correctness/effect gates. M11 completion does not implement them.
