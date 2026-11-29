# M11 component and immutable lifecycle observations

Local macOS observations, 2026-11-29; fixed qualified public 0.2 artifact.
The [predeclared protocol](bam-components.md) preceded both full studies.
These diagnose costs; they neither replace the product decoder nor rank durable
recovery against other tools. Both source snapshots and all raw rows are retained.

## Full sequential scan/filter/write

One million original seeded records; four selections; three fresh-process methods;
two warmups/ten measured paired rounds. All 144 trials and 43 semantic/admission
controls pass full-record/header truth. Warm local files and shared host; all
times include process startup/output close. No isolated compression CPU claim.

| Selection | Python loop median s | pysam C dispatch median s | Standalone samtools median s |
| --- | ---: | ---: | ---: |
| one-percent | 0.729 | 0.680 | 0.595 |
| half | 2.831 | 2.684 | 1.125 |
| remaining | 3.937 | 3.711 | 1.394 |
| full | 5.559 | 5.236 | 1.775 |

Pysam C dispatch yields paired elapsed ratios 0.936/0.949/0.943/0.935, about
5–7% lower, below the predeclared 20% effect rule. Reject it as the selected
speed optimization. Its similar RSS and internally captured stderr also do not
supply a qualified production resource improvement. Standalone samtools remains
faster/lower sampled RSS, retaining the broader [fetch losses](bam-efficiency-results.md).

The observed local pysam 0.24.1/HTSlib 1.24 configuration has no libdeflate; the
standalone 1.25 build enables libdeflate. This supports a compression-cost
hypothesis, not isolated causality. Versions/builds differ; do not attribute
the whole gap to the Python loop. [Exact component data/source](../project/evidence/2026-11-29-m11-components/summary.json).

## Immutable lifecycle

200,000 original records, 7,843,869 encoded bytes. Two chunk sizes; interrupted
and uninterrupted fresh jobs; two warmups/ten measured rounds. All 264 operations
pass output, header, prefix/suffix bytes and inode checks (220 measured/44 warmup).
Controlled forced-close loopback HTTP counts actual accepted TCP connections.
No pooling/WAN claim or durable-recovery competitor ranking.

| Chunk bytes | Path | Stage | Median s |
| ---: | --- | --- | ---: |
| 65536 | interrupted | interrupted | 0.102 |
| 65536 | interrupted | resumed | 1.404 |
| 65536 | interrupted | accepted-retry | 0.102 |
| 65536 | interrupted | inspect | 0.107 |
| 65536 | interrupted | clean | 0.123 |
| 65536 | interrupted | released-retry | 0.099 |
| 65536 | uninterrupted | fresh | 1.409 |
| 65536 | uninterrupted | accepted-retry | 0.104 |
| 65536 | uninterrupted | inspect | 0.106 |
| 65536 | uninterrupted | clean | 0.122 |
| 65536 | uninterrupted | released-retry | 0.103 |
| 4194304 | interrupted | interrupted | 0.121 |
| 4194304 | interrupted | resumed | 1.267 |
| 4194304 | interrupted | accepted-retry | 0.105 |
| 4194304 | interrupted | inspect | 0.099 |
| 4194304 | interrupted | clean | 0.105 |
| 4194304 | interrupted | released-retry | 0.098 |
| 4194304 | uninterrupted | fresh | 1.274 |
| 4194304 | uninterrupted | accepted-retry | 0.100 |
| 4194304 | uninterrupted | inspect | 0.100 |
| 4194304 | uninterrupted | clean | 0.101 |
| 4194304 | uninterrupted | released-retry | 0.101 |

64 KiB uninterrupted jobs make 120 range requests/connections; 4 MiB jobs make
two. Resumed jobs omit exactly the previously verified first chunk. Accepted
retry, inspect, clean and Released retry make zero requests. They preserve the
accepted output inode. The larger chunks do not establish a universal speed
advantage: durability/file work and decode remain in these operational timings.

Committed retains 7,843,869 bytes each in cache chunks, the full verified job
source and the accepted result: 23,531,607 unique payload bytes, plus disclosed
metadata. The public output and result alias are two names for one inode. Clean
releases both input copies and leaves the accepted result. Retained partial
spools during interruptions are accounted separately. Logical lengths/unique
file payload are not physical disk allocation or I/O; those counters remain
unavailable. [Exact lifecycle data/source](../project/evidence/2026-11-29-m11-lifecycle/summary.json).

## Next gates

Wider-target source-bound complete studies, every matrix cell and exact baseline
artifacts remain a CI gate. Current-tool smoke refinements do not relabel these
historical raw studies. M12 will examine transport setup/reuse; M13 may reduce
redundant retained inputs under a separate ownership and failure contract. No
optimization, multiple benefit or M11 exit is implied by these local reports.
