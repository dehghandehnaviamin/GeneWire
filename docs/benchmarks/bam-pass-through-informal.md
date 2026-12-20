# M14 B1: informal RFC 0007 pass-through before/after run

**Informal local measurement, no claim.** This is not a protocol cell or a
predeclared study, and no benefit label follows from it. It was run once on one
machine, with a temporary harness kept outside the repository. Its purpose is
to show whether [RFC 0007](../rfcs/0007-bgzf-block-pass-through.md) behaves as
the [A2 diagnostic](bam-filter-stages.md) predicted, before the formal
component study. The formal gate is that predeclared study under the D031 20%
rule.

## Method

- **Machine:** Apple M1, 8 CPUs, 8 GiB; macOS 27.2.1; rustc 1.93.0, release
  profile; noodles-bgzf 0.53.0 with libdeflate 1.26.1; Apple clang 21.0.0 for
  the launcher. 2026-12-20.
- **Input:** the same seeded million-record synthetic BAM as A2, from
  `tools/_competitive_support.py` `fixture` with pysam 0.24.1. It is
  39,217,215 bytes, SHA-256
  `46c285191437cafcdfa741f14bde5f24116c5fe752616e18091fe5d60261a518`.
- **Queries:** `one-percent`, `half`, `remaining` and `full` on `chrSynthetic`,
  as in `tools/check_native_filter.py`.
- **Methods:** each runs at 1 and 4 threads (`REFERENCE START END THREADS`):
  - **before:** `genewire-bam-filter` built from 3af5a59, which runs the
    RFC 0006 library. B3 changed only that binary's argument parsing and panic
    hook.
  - **after:** `genewire-bam-filter` built from the RFC 0007 branch. It is
    byte-identical to the binary the backend packages.
  - **re-encode:** a temporary binary outside the repository. It calls the
    same RFC 0007 library with `Framing::Reencode`, so it shows how much of the
    change comes from the new I/O pipeline and how much from copying blocks.
- **Launcher:** `tools/rusage_launch.c`, built with `cc -O2`, as in protocol
  v2. It reports fork-to-reap elapsed time, child CPU and raw `ru_maxrss`
  (bytes on macOS). The `/usr/bin/true` floor through the same launcher was
  868,352 bytes (0.83 MiB) median and maximum over 10 runs.
- **Procedure:** warm page cache, output to a file in a temporary directory.
  Before timing, every method's output was checked for each query:
  - exit 0 and empty stderr;
  - exactly one BGZF EOF block, at the end;
  - an identical SHA-256 of the decompressed payload across all six method
    and thread combinations.

  Then one warm-up and seven measured rounds ran, with method order shuffled
  per round (seed 20261220). Every trial again required exit 0 and empty
  stderr. Values are medians of the seven rounds. Ratios pair each method with
  `before` at the same thread count within a round. The range is the minimum to
  maximum of the seven paired ratios.

## Results

| Query | Method | Threads | Elapsed s | CPU s | Peak RSS MiB | Output bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| one-percent | before | 1 | 0.198 | 0.197 | 2.58 | 357,236 |
| one-percent | after | 1 | 0.176 | 0.175 | 2.55 | 392,313 |
| one-percent | re-encode | 1 | 0.183 | 0.182 | 2.66 | 357,236 |
| one-percent | before | 4 | 0.070 | 0.303 | 7.95 | 357,236 |
| one-percent | after | 4 | 0.060 | 0.217 | 3.84 | 392,313 |
| one-percent | re-encode | 4 | 0.061 | 0.227 | 7.05 | 357,236 |
| half | before | 1 | 0.648 | 0.639 | 2.58 | 17,815,571 |
| half | after | 1 | 0.190 | 0.184 | 2.56 | 19,607,842 |
| half | re-encode | 1 | 0.591 | 0.584 | 2.69 | 17,815,571 |
| half | before | 4 | 0.202 | 1.042 | 10.64 | 17,815,571 |
| half | after | 4 | 0.070 | 0.229 | 3.75 | 19,607,842 |
| half | re-encode | 4 | 0.150 | 0.785 | 9.66 | 17,815,571 |
| remaining | before | 1 | 0.876 | 0.871 | 2.58 | 26,721,930 |
| remaining | after | 1 | 0.195 | 0.191 | 2.53 | 29,412,787 |
| remaining | re-encode | 1 | 0.799 | 0.791 | 2.72 | 26,721,930 |
| remaining | before | 4 | 0.260 | 1.438 | 11.53 | 26,721,930 |
| remaining | after | 4 | 0.071 | 0.236 | 3.70 | 29,412,787 |
| remaining | re-encode | 4 | 0.194 | 1.066 | 10.47 | 26,721,930 |
| full | before | 1 | 1.107 | 1.091 | 2.56 | 35,627,636 |
| full | after | 1 | 0.198 | 0.191 | 2.34 | 39,217,215 |
| full | re-encode | 1 | 1.000 | 0.993 | 2.67 | 35,627,636 |
| full | before | 4 | 0.335 | 1.689 | 10.41 | 35,627,636 |
| full | after | 4 | 0.075 | 0.245 | 3.67 | 39,217,215 |
| full | re-encode | 4 | 0.229 | 1.347 | 10.14 | 35,627,636 |

Paired elapsed ratios against `before` at the same thread count. Each cell is
the median, with the minimum to maximum of the seven paired ratios in
parentheses:

| Query | after / before, 1 thread | after / before, 4 threads | re-encode / before, 1 thread | re-encode / before, 4 threads |
| --- | --- | --- | --- | --- |
| one-percent | 0.886 (0.854–0.919) | 0.858 (0.833–0.869) | 0.924 (0.894–0.947) | 0.881 (0.846–0.905) |
| half | 0.291 (0.287–0.309) | 0.353 (0.317–0.412) | 0.915 (0.885–0.941) | 0.730 (0.708–0.805) |
| remaining | 0.223 (0.212–0.268) | 0.275 (0.265–0.317) | 0.920 (0.850–0.943) | 0.730 (0.690–0.791) |
| full | 0.179 (0.175–0.193) | 0.223 (0.215–0.258) | 0.908 (0.899–0.917) | 0.685 (0.648–0.725) |

### Copied blocks

`genewire-bam-stages` was run on the same input at 1 and 4 threads. It fails if
the blocks the filter copied differ from its independent eligibility count.
They matched in every run. The counts equal A2's eligible-block counts:

| Query | Copied blocks | Copied decompressed bytes |
| --- | ---: | ---: |
| one-percent | 31 | 2,021,355 |
| half | 1,586 | 103,415,130 |
| remaining | 2,381 | 155,212,740 |
| full | 3,174 | 206,888,890 |

### Re-check after the ISIZE correction

The tables above were measured with the first RFC 0007 binary. The 2026-12-20
review then found that it did not require ISIZE to equal the inflated length
(see RFC 0007, Review correction). The fixed binary inflates with libdeflate
directly. It was measured again with the same method, input and seed, against
the same `before` binary, and against a re-encode-only build of the fixed
library. Validation passed again: identical decoded payloads for every query
and method, and one EOF block each. Output sizes were unchanged, and the stages
cross-check again matched the copied-block counts above at 1 and 4 threads.

Paired elapsed medians against `before` (minimum to maximum of seven pairs in
parentheses):

| Query | after / before, 1 thread | after / before, 4 threads | re-encode / before, 1 thread | re-encode / before, 4 threads |
| --- | --- | --- | --- | --- |
| one-percent | 0.872 (0.843–1.201) | 0.862 (0.734–0.969) | 0.917 (0.912–0.943) | 0.893 (0.761–1.139) |
| half | 0.282 (0.280–0.287) | 0.348 (0.326–0.377) | 0.897 (0.894–0.909) | 0.757 (0.701–0.799) |
| remaining | 0.216 (0.210–0.230) | 0.275 (0.191–0.358) | 0.913 (0.891–0.935) | 0.731 (0.520–0.863) |
| full | 0.190 (0.170–0.217) | 0.260 (0.193–0.349) | 0.908 (0.904–0.953) | 0.724 (0.600–0.773) |

The medians are within a few hundredths of the first run. The ranges are
wider in this run (one `one-percent` and several four-thread pairs). The fix
shows no material timing change; it is not measured further here.

## Observations, including negative ones

- **Output is larger.** It grew by 9.8% (`one-percent`) to 10.1% (`half`,
  `remaining`, `full`) against level-6 re-encoding, close to the 10% that A2
  predicted. Decompressed payloads were identical in every case.
- **`full` copies the input.** The `full` output was byte-identical to the
  pysam-written input (checked with `cmp`). The re-encoded 90-byte header block
  happens to equal HTSlib's block for this input, and every record block was
  copied.
- **Copying is most of the gain.** One-thread elapsed time for
  `half`/`remaining`/`full` fell to 0.19–0.20 s. That is about the input
  inflation floor A2 reported (0.18 s), which G5 requires.
- **Part of the change is the new pipeline.** The re-encode column isolates the
  new frame reader and ordered output. It is 0.91–0.92 of `before` at one thread
  and 0.69–0.88 at four threads. The `one-percent` improvement (0.886 and
  0.858) is mostly this restructuring, because only 31 blocks are copied. It is
  not a pass-through effect.
- **Thread and RSS figures are informal.** At four threads, `after` uses less
  CPU and has a lower peak RSS (3.7–3.8 MiB) than `before` (8.0–11.5 MiB). Its
  worker pools are plain threads with per-job buffers instead of the
  noodles-bgzf rayon pools, and little is compressed. One-thread RSS values
  (2.3–2.7 MiB) are close together and above the 0.83 MiB launcher floor.
  These RSS figures come from one informal run.
- **Best case for the input writer.** pysam/HTSlib never split a record across
  blocks, so this fixture is the best case for edge loss. Files from writers
  that split records were not measured.
- **Scope.** This is one machine, seven rounds, warm caches, and the
  component-level filter only, not an end-to-end job. Linux was not measured.
