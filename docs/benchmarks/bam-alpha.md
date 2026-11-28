# Initial controlled BAM comparison

State: local and Linux/macOS CI observations verified, 2026-11-29.
Method source df6ffa5, immutable installed client 0.1.0a1 from qualified 915237e.
[Raw evidence/provenance](../project/evidence/2026-11-28-m7/summary.json).

This first study does not show a general latency or memory advantage over indexed
HTSlib. GeneWire has a supervised decoder/process-policy cost: sampled client-tree
RSS is about 54–55 MiB versus 31–32 MiB for these Python/HTSlib baselines. In the
million-record paced case, its median was 2.909 s versus 6.131 s for full-copy then
filter (paired median ratio 0.472; descriptive bootstrap interval 0.464–0.488).
Indexed retrieval was 2.728 s in that cell. Full-copy is a coarse alternative,
not the strongest existing regional client. These observations do not justify
claiming general superiority, language speedup, or superiority over standalone
samtools; the measured baseline decoder is pysam 0.24.1/HTSlib 1.24.

All 192 trials passed full decoded-record count/digest truth: 160 measured and
32 disclosed warmups. Two sizes/queries, two profiles, ten measured randomized
rounds and two warmup rounds per cell. Every client has a fresh process, private
cwd and local index cache; operating-system filesystem caches are warm. Default
BAM compression and one decoder thread are common; outputs require atomic
no-overwrite admission. Existing recovery/hash/fsync behavior is qualified
separately and is not presented as an equivalent fast-fetch timing.

| Source records | Profile | Client path | Median elapsed seconds | Sampled tree RSS MiB | Gateway body MiB |
| --- | --- | --- | --- | --- | --- |
| 100,000 | fast | genewire | 0.220 | 54.4 | 1.74 |
| 100,000 | fast | htslib_htsget | 0.169 | 31.3 | 1.74 |
| 100,000 | fast | indexed_remote | 0.119 | 31.4 | 4.06 |
| 100,000 | fast | full_copy | 0.190 | 31.7 | 3.74 |
| 100,000 | paced | genewire | 0.541 | 54.0 | 1.74 |
| 100,000 | paced | htslib_htsget | 0.665 | 31.3 | 1.74 |
| 100,000 | paced | indexed_remote | 0.347 | 31.5 | 1.63 |
| 100,000 | paced | full_copy | 0.547 | 31.7 | 3.74 |
| 1,000,000 | fast | genewire | 2.611 | 55.4 | 21.19 |
| 1,000,000 | fast | htslib_htsget | 2.554 | 31.4 | 21.20 |
| 1,000,000 | fast | indexed_remote | 2.481 | 31.7 | 23.64 |
| 1,000,000 | fast | full_copy | 2.885 | 31.8 | 37.40 |
| 1,000,000 | paced | genewire | 2.909 | 55.0 | 21.19 |
| 1,000,000 | paced | htslib_htsget | 3.021 | 31.3 | 21.20 |
| 1,000,000 | paced | indexed_remote | 2.728 | 31.6 | 21.54 |
| 1,000,000 | paced | full_copy | 6.131 | 31.8 | 37.40 |

`fast` adds no intentional delay. `paced` adds 25 ms per request and paces each
data response at 16 MiB/s through a gateway to real pinned htsget-rs. It is not
a measured WAN RTT or a global bandwidth cap. Gateway offered response-body
bytes exclude HTTP/TLS/TCP headers and may include kernel write-ahead after a
client stops reading; they are not exact physical wire counters. Process-tree
RSS is sampled every 10 ms and can miss short peaks. Client CPU includes reaped
decoder children; server CPU is separate. Logical temporary storage is distinct
from physical I/O/allocation. First-record latency is not a public observation
of this atomic-file output interface.

All cells, failures and raw measurements are retained. A 20% paired median effect
and descriptive bootstrap interval excluding equality were declared before the
study; ten rounds do not establish population significance or tail latency.
Synthetic alignment distributions, a shared local host, warm caches and the
specific server/tool versions limit applicability. A discarded prototype used a
shared cwd and accidentally reused an index from its first tiny fixture; those
invalid indexed outputs are harness configuration failures, not competitor
failures. The corrected final matrix has no output mismatch.

Future candidate changes must receive their own source/artifact-bound evidence.
Public release notes should link the complete matrix and disclose costs rather
than selecting only the full-download comparison. References:
[HTSlib/samtools options](https://www.htslib.org/doc/samtools-view.html),
[htsget](https://samtools.github.io/hts-specs/htsget.html),
[psutil sampling interfaces](https://psutil.readthedocs.io/stable/).

## Qualified M7 CI observations

Source 7d82d534fd8f757999b9a29db6fd561f6665cfe9 passed
[run 46187225194](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46187225194).
Each runner measured its own exact source-derived installed wheel: 192 valid
observations (160 measured, 32 warmups), with no timeout or record mismatch.
[Raw reports and artifact hashes](../project/evidence/ci-46187225194/summary.json)
retain every trial, paired comparison and machine/dependency observation.
These are separate runner observations, not interchangeable replications of the
local host. They confirm correctness and the absence of a general latency/RSS
lead over indexed HTSlib; runtime variability remains visible.

| Runner | Source records | Profile | Client | Median seconds | Sampled tree RSS MiB | Gateway body MiB |
| --- | --- | --- | --- | --- | --- | --- |
| ubuntu | 100,000 | fast | genewire | 0.227 | 54.0 | 1.74 |
| ubuntu | 100,000 | fast | htslib_htsget | 0.160 | 34.4 | 1.74 |
| ubuntu | 100,000 | fast | indexed_remote | 0.143 | 34.4 | 5.25 |
| ubuntu | 100,000 | fast | full_copy | 0.202 | 31.2 | 3.74 |
| ubuntu | 100,000 | paced | genewire | 0.492 | 53.7 | 1.74 |
| ubuntu | 100,000 | paced | htslib_htsget | 0.566 | 34.3 | 1.74 |
| ubuntu | 100,000 | paced | indexed_remote | 0.319 | 34.4 | 1.66 |
| ubuntu | 100,000 | paced | full_copy | 0.471 | 31.2 | 3.74 |
| ubuntu | 1,000,000 | fast | genewire | 3.416 | 55.3 | 21.19 |
| ubuntu | 1,000,000 | fast | htslib_htsget | 3.315 | 34.4 | 21.20 |
| ubuntu | 1,000,000 | fast | indexed_remote | 3.244 | 34.4 | 25.04 |
| ubuntu | 1,000,000 | fast | full_copy | 3.733 | 31.2 | 37.40 |
| ubuntu | 1,000,000 | paced | genewire | 3.630 | 55.4 | 21.19 |
| ubuntu | 1,000,000 | paced | htslib_htsget | 3.729 | 34.4 | 21.20 |
| ubuntu | 1,000,000 | paced | indexed_remote | 3.488 | 34.5 | 22.89 |
| ubuntu | 1,000,000 | paced | full_copy | 6.135 | 31.2 | 37.40 |
| macos | 100,000 | fast | genewire | 0.366 | 58.1 | 1.74 |
| macos | 100,000 | fast | htslib_htsget | 0.170 | 32.6 | 1.74 |
| macos | 100,000 | fast | indexed_remote | 0.147 | 31.9 | 2.44 |
| macos | 100,000 | fast | full_copy | 0.220 | 33.4 | 3.74 |
| macos | 100,000 | paced | genewire | 1.647 | 57.7 | 1.74 |
| macos | 100,000 | paced | htslib_htsget | 2.064 | 32.9 | 1.74 |
| macos | 100,000 | paced | indexed_remote | 0.982 | 32.9 | 1.72 |
| macos | 100,000 | paced | full_copy | 1.402 | 33.4 | 3.74 |
| macos | 1,000,000 | fast | genewire | 3.205 | 58.7 | 21.19 |
| macos | 1,000,000 | fast | htslib_htsget | 3.129 | 32.9 | 21.20 |
| macos | 1,000,000 | fast | indexed_remote | 2.964 | 33.2 | 22.26 |
| macos | 1,000,000 | fast | full_copy | 3.316 | 33.4 | 37.40 |
| macos | 1,000,000 | paced | genewire | 7.042 | 57.8 | 21.19 |
| macos | 1,000,000 | paced | htslib_htsget | 8.290 | 32.9 | 21.20 |
| macos | 1,000,000 | paced | indexed_remote | 7.502 | 33.2 | 20.17 |
| macos | 1,000,000 | paced | full_copy | 14.241 | 33.3 | 37.40 |
