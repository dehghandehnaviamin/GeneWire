# M14 remote envelope protocol

State: declared on 2026-12-20, before any run of this study, as D031 phases
A4 (network-condition tool) and A5 (measurement protocol). The matrix runs only
in a manual workflow; the harness is
[`tools/check_envelope.py`](../../tools/check_envelope.py).
[Amendment A1](#amendment-a1-accepted) fixes the matrix. Two matrices have run
under A1: the baseline run 50673221414 ([results](bam-envelope-results.md)) and
the C-1 per-change run 50757716105 ([results](bam-envelope-c1-results.md)).
[Amendment A2](#amendment-a2-declared-not-yet-run) adds the shaper's
upstream-ACK rule; no run has used it yet. A harness that has to differ needs
an amendment, declared before its first run.

The study inherits the [original efficiency protocol](bam-efficiency.md) and
its [version 2 accounting addendum](bam-efficiency-v2.md) unless this document
says otherwise. It serves claims C2 and C3 of the
[D031 amendment](../project/PERFORMANCE-CYCLE.md). The
[candidate baseline](bam-efficiency-candidate.md) remains the loopback reference
for phase B and C changes.

## Binding

Reports bind this document, `bam-efficiency.md` and `bam-efficiency-v2.md` by
SHA-256, plus the measurement source through `tools/_evidence.py`. That source
hash covers `tools/_link_shaper.py` and `tools/_competitive_support.py`. As in
the existing harnesses, the run re-hashes everything at the end, and a change
during a run invalidates the run.

## Network-condition tool (A4)

Path: client → shaped link → metered gateway → server. The shaped link is
[`tools/_link_shaper.py`](../../tools/_link_shaper.py), a userspace TCP proxy.
The gateway is the existing one in
[`tools/_competitive_support.py`](../../tools/_competitive_support.py), and the
server is the pinned htsget-rs or a static immutable-object origin. Only the
client side of the gateway is shaped; gateway-to-server loopback is not. The
gateway rewrites ticket data URLs to the shaped origin, so all client traffic
crosses the link. Without a link or an armed interruption, the existing
`fast`/`paced` gateway behaves exactly as before.

| Control | What the tool does |
| --- | --- |
| Added RTT | Every byte waits RTT/2 in each direction. A new connection's first client bytes wait one more RTT, standing in for the TCP handshake. A fresh request therefore costs 2 RTT, and a request on a reused connection costs 1 RTT. |
| Bandwidth cap | One FIFO serialization point per direction, shared by all connections. Parallel connections share the cap; they do not multiply it. |
| Window | At most `window_bytes` unacknowledged bytes per connection and direction. Credit returns one RTT after departure, so each connection is limited to window/RTT, like a TCP receive window. |
| Bottleneck queue | A reader pauses while the shared link has more than 50 ms of backlog. This applies backpressure instead of growing memory without bound. |
| Reset after N body bytes | At the gateway, before body byte N (counted from 0) of the armed trial. The client receives exactly N body bytes and never byte N. The RST is sent only after the prefix has left the gateway's send buffer (Darwin `SO_NWRITE`, Linux `SIOCOUTQ`). The link delivers the prefix, then forwards the RST, again after draining. |
| Close after N body bytes | The same offset rule, ending with a FIN, so the client sees a truncated body. |
| Stall | The same offset rule, then a pause of a fixed duration before the rest is delivered. |
| Upstream ACK (A2) | Where `TCP_QUICKACK` exists (Linux), the link's server-facing socket ACKs every receive at once, on fresh and reused connections alike. Elsewhere (macOS) ACK timing is the kernel default. Reports record the rule as `upstream_ack`. |

Offsets count response-body bytes across all non-ticket responses since the
interruption was armed. Ticket JSON and response heads are excluded. An armed
interruption fires at most once per trial. An offset equal to the total body
length never fires, and that observation is invalid.

Not emulated: packet loss, reordering, jitter, duplication, TCP slow start,
congestion control, retransmission timers and TLS. The full window is open
immediately. That understates real bulk-transfer cost on new connections at
high RTT, so this model probably understates what connection reuse saves. These
are controlled loopback conditions for paired comparisons. **They are not a WAN
model, and no WAN claim follows.**

### Packet loss: declared out of scope

A userspace TCP proxy sees a reliable byte stream. If it dropped bytes, it
would corrupt the stream instead of creating loss that TCP recovers from.
Faithful loss needs kernel emulation: Linux `tc netem` on the loopback device,
or macOS dummynet through `dnctl`/`pfctl`. Both need root. The existing Linux
workflow already uses `sudo`. However, netem module availability on
`ubuntu-latest` and dummynet on hosted `macos-latest` arm64 runners are
**unverified on hosted runners**. Kernel shaping on loopback would also hit the
unshaped gateway-to-server hop unless it is filtered by port.

This protocol therefore declares **no loss profile**. C2 results from it are
labelled "RTT/bandwidth profiles, loss not emulated". The D031 phrase "RTT/loss
profiles" is met only for RTT. Adding loss needs a later amendment, declared
before its run. That amendment must follow a probe job that verifies kernel
emulation on both runners, and it must re-declare the topology. Stalls are not
presented as loss.

### Calibration on each runner

Before the first measured trial, each job runs `calibrate()` once for every
link profile, with a 4 MiB transfer in each direction and five pings, and
records the full result. A profile is usable on that runner only if all of
these hold:

- Bytes are identical in both directions.
- The first exchange on a fresh connection is within [2·RTT − 3 ms,
  2·RTT + 40 ms].
- The median exchange on a reused connection is within [RTT − 3 ms,
  RTT + 20 ms].
- The effective download rate, 4 MiB ÷ (download time − RTT), is within
  [0.85, 1.02] of the declared cap.

A failing profile keeps its cells in the report, marked unavailable and without
labels. The tests in `tests/test_link_shaper.py` check the same properties with
wider CI tolerances. They are tool correctness checks, not this calibration.

## Profiles (declared)

Link profiles all use a 4 MiB window, 16 KiB chunks, a 50 ms bottleneck queue
and the handshake RTT. With a 4 MiB window, the per-connection ceiling at
200 ms is 4,194,304 B ÷ 0.2 s ≈ 21.0 MB/s. That is above every cap, so the cap
is the binding limit in all shaped profiles. Rates are decimal Mbit/s, per
direction.

| ID | RTT | Cap | Role |
| --- | --- | --- | --- |
| L0 | 0 | none | Proxy-overhead control |
| R20-100 | 20 ms | 100 Mbit/s (12,500,000 B/s) | C2 |
| R20-25 | 20 ms | 25 Mbit/s (3,125,000 B/s) | C2 |
| R80-100 | 80 ms | 100 Mbit/s | C2 |
| R80-25 | 80 ms | 25 Mbit/s | C2 |
| R200-100 | 200 ms | 100 Mbit/s | C2 |
| R200-25 | 200 ms | 25 Mbit/s | C2 |

The gateway runs in `fast` mode under every link profile. `paced` is never
combined with a link.

| Interruption ID | Action | Offset | Links |
| --- | --- | --- | --- |
| I25, I50, I75 | reset | ⌊f · B_ref⌋ for f = 0.25, 0.50, 0.75 | R20-100, R80-25 |
| S50 | 5 s stall | ⌊0.50 · B_ref⌋ | R20-100 (descriptive only) |

B_ref is a client's non-ticket response-body bytes in its uninterrupted warmup
trials in the same cell. The two warmups must agree exactly. If they do not,
that client's interrupted cells are unavailable. Each client is cut at a
fraction of its own transfer, so absolute offsets differ between clients, and
reports disclose both N and B_ref.

## Workloads and clients

Sources, queries, truth, the server revision and the standalone samtools build
are those of the efficiency protocol: seeded 100,000- and 1,000,000-record
synthetic BAM/BAI, with the same query rule.

**C2 clients**, all as fresh processes in randomized order:

1. Frozen 0.2.0a1 wheel, `genewire fetch`, with exact bytes per the efficiency
   protocol.
2. Candidate wheel, `genewire fetch`. This is the exact source-derived wheel,
   qualified in the same job.
3. Standalone samtools 1.25, indexed remote (`view -X data index region`).
4. Standalone samtools 1.25, htsget (`view -e expression ticket-url`).
5. Full copy, then filter: the existing worker.

Both GeneWire wheels run in the same rounds, so candidate-vs-frozen is paired
here, unlike the A1 baseline. In the per-change acceptance runs of phase C, a
sixth client, the previous accepted candidate wheel, is added. Each change is
then judged against it. The pysam paths stay in the efficiency study and are
not C2 comparators.

**C3 clients** fetch the same fixture from a static immutable origin behind the
shaped gateway. The origin serves a strong ETag, `If-Match` and exact 206
Content-Range, as in the RFC 0003 qualification server. Htsget clients use
htsget-rs.

1. Candidate `genewire recover`, ImmutableBamObject manifest, 4 MiB chunks. It
   resumes from verified chunks ([RFC 0003](../rfcs/0003-trusted-bam-source-manifests.md))
   in the same job root.
2. Candidate `genewire fetch`, htsget profile. It restarts from zero by design
   ([RFC 0002](../rfcs/0002-recoverable-bam-jobs.md)) and is reported
   descriptively.
3. samtools 1.25 indexed remote on the static object and index, rerun.
4. samtools 1.25 htsget, rerun.
5. Full copy, then filter, on the static object, rerun.

Restarting clients get a fresh private working directory. The frozen wheel
joins C3 only through paths its qualified artifact supports, as recorded from
its package report. Otherwise its C3 cells are reported as unsupported.

The immutable profile downloads the whole object and then filters it. Against a
samtools rerun that fetches only the region, its interruption-to-completion
bytes are therefore structurally unfavourable for small queries. All cells are
reported anyway.

## Trials, timing and randomization

- Each cell has two warmups and ten measured rounds. Clients are shuffled every
  round.
- Link-profile order is shuffled per source size. C3 cells (link × fraction)
  are shuffled per source size.
- The seed is 20261220. Bootstrap uses 2,000 resamples with the inherited seed
  20261128.
- Runners are `ubuntu-latest` x86_64 and `macos-latest` arm64. They are
  reported separately and never pooled.

Declared trial count per runner:

| Matrix | Count |
| --- | --- |
| C2 | 2 sizes × 7 links × 5 clients × 12 rounds = 840 trials |
| C2 per-change run | 2 × 7 × 6 × 12 = 1,008 trials |
| C3 resets | 2 sizes × 2 links × 3 fractions × 5 clients × 12 rounds = 720 interrupted + completion pairs |
| C3 stalls | 2 × 1 × 5 × 12 = 120 trials |

Elapsed duration of this matrix on hosted runners is unmeasured.

**Interruption trials.** For reset trials:

1. The orchestrator arms the gateway with `Meter.reset(Interruption(...))` and
   runs the interrupted attempt.
2. When that attempt exits, the orchestrator disarms the gateway, resets the
   meter and immediately starts one completion attempt with the same command.

The fire instant, t_fire, is the gateway's `perf_counter_ns` in the orchestrator
process.

- **Interruption-to-completion time:** T_ic = (completion attempt exit) −
  t_fire.
- **Interruption-to-completion bytes:** B_ic = the completion attempt's gateway
  response-body bytes, tickets included. A reset sends no body bytes after the
  fire.

If the interrupted attempt itself completes correctly, for example through an
internal retry, then T_ic = (its exit) − t_fire, B_ic = the bytes it received
after the fire, and attempts = 1. Either way the report also records attempts,
the total wall time and bytes from the first start, both attempts' CPU and RSS,
requests and accepted connections. A failed completion attempt is a failed
observation; there is no second retry.

A stall trial is one attempt. If the client times out, it gets one completion
attempt as above. The report records which path occurred.

**Observation validity**, in addition to the inherited rules:

- The link calibration passed.
- In an interrupted attempt, the interruption fired exactly once at N, with
  `prefix_drained_before_reset` true.
- `reset_drain_failures` is 0, and no connections were refused.
- The output and header truth match, checked outside timing.
- For a resume client, its reported reused and downloaded byte counters agree
  with B_ic and the chunk boundary.

A zero exit with wrong output is a failed observation. Every failure is
retained.

## Metrics and claims

Accounting is inherited unchanged from version 2. That covers elapsed time,
wait4 CPU, 2 ms sampled client-tree RSS, logical and unique storage, requests
and gateway body bytes. Kernel and combined RSS are diagnostics only. The shaper
runs as threads in the orchestrator, like the gateway. Its CPU and RSS are
excluded from client figures, and it shares the host with every client equally.

| Metric | Source | Claim use |
| --- | --- | --- |
| Elapsed per trial | Orchestrator | **C2 primary**: candidate vs samtools indexed remote and vs samtools htsget, per size × link × runner |
| Client-tree CPU | wait4 | C2 secondary; cost labels must be shown beside any C2 benefit |
| Sampled tree RSS | 2 ms samples | C2 secondary, with the same rule |
| Requests, accepted connections | Gateway, link | C2 explanation, for example connection reuse; no label by itself |
| Body bytes | Gateway | C2 secondary; C3 input |
| T_ic | Gateway and orchestrator | **C3 primary**: resume vs each restarting baseline, per size × link × fraction × runner |
| B_ic | Gateway | **C3 primary**, same cells |
| Total wall time and bytes, attempts | Orchestrator | C3 descriptive |
| Stall outcomes | Orchestrator | Robustness only; never C2 or C3 labels |
| L0 cells | All | Proxy overhead only; never labels |

**Labels**, inherited:

- **Benefit:** a paired median ratio of at most 0.8, with the descriptive
  bootstrap interval excluding 1.
- **Cost:** a ratio of at least 1.25, with the interval excluding 1.

Every cell is reported, including losses, unavailable cells and failures.

**C2** holds only in a cell where elapsed carries a benefit label against both
samtools paths. A C2 statement names that cell's size, link profile and runner,
and says "loss not emulated".

**C3** is labelled separately against each restarting comparator, and a claim
names its comparator. It holds for a comparator only in cells where both T_ic
and B_ic carry benefit labels.

Not claimed: WAN speed, packet-loss behavior, TLS cost, tail latency, cold
caches, other sizes or real cohorts (M15). The bootstrap interval is
descriptive, not population significance.

## Amendment A1 (accepted)

**Accepted 2026-12-20 by the coordinator, declared before any reported run.**
Where this amendment differs from the sections above, it governs. No envelope
cell has been reported. Rounds (two warmups and ten measured), randomization,
accounting, validity rules and the label thresholds are otherwise unchanged.

### Pilot basis (diagnostic only)

`check_envelope.py --pilot` ran once on a local macOS arm64 host (not a hosted
runner) at commit 3a57884, under the original matrix. That commit predates the
rebase onto `main` 994f244. The envelope harness, support and protocol files
are byte-identical in the rebased commit fac6f7e, but the report's source
hashes bind the pre-rebase tree.

The pilot ran:
- the seven calibrations;
- one C2 round per size × link × client, without warmups;
- for C3, two warmups plus one I50 pair per size × reset link × client;
- the same for S50.

The retained report is
[`macos-pilot.json`](../project/evidence/2026-12-20-m14-envelope-pilot/macos-pilot.json).
It is diagnostic: no cell from it is reported, compared or labelled.

- All seven profiles passed the declared calibration bounds on that host.
- The pilot took 14.0 minutes of wall time with no failed observation.
- The fixtures are 3,922,484 bytes (100,000 records, one 4 MiB chunk) and
  39,217,215 bytes (1,000,000 records, ten chunks).

The pilot multiplies each cell's per-trial harness wall time, truth checks
included, by 12 rounds. The I50 pair stands in for each of the three
fractions. On that host it estimated the original matrix at 157.4 minutes per
runner from measured cells, or 170.4 minutes with proxies for six unavailable
cells. That fits neither the 120-minute CI job nor a dedicated 120-minute job.

### Adopted matrix

| Matrix | Cells | Trials per runner |
| --- | --- | --- |
| C2 | 2 sizes × {L0, R20-100, R80-25, R200-100} × 5 clients × 12 rounds | 480 |
| C2 per-change run | 2 × 4 × 6 × 12 | 576 |
| C3 resets | 1,000,000 records × R20-100 × {I25, I50, I75} × 6 C3 clients × 12 rounds | 216 interrupted + completion pairs |
| C3 stalls | 100,000 records × R20-100 × S50 × 6 C3 clients × 12 rounds | 72 |

Only L0, R20-100, R80-25 and R200-100 are calibrated. Dropped cells:

- **C2:** R20-25, R80-100 and R200-25, at both sizes.
- **C3 resets:** R80-25 at both sizes, and every cell at 100,000 records.
- **C3 stalls:** the 1,000,000-record cell.

**Rationale.** The 100,000-record source is a single 4 MiB chunk. By
construction, `genewire recover` cannot reuse anything there at any fraction,
so C3 resets at that size would only measure a full re-download. Most of
C3's cost came from the 1,000,000-record R80-25 cells. Stalls are descriptive
only, so one size suffices. C2 keeps the RTT axis at 0, 20, 80 and 200 ms, plus
one 25 Mbit/s cell.

C2 and C3 statements name only these cells.

### Clients and per-comparator rules

1. **Frozen wheel.** The frozen 0.2.0a1 wheel joins C3 as `frozen_recover`,
   descriptive only, with no label. Its package report records a verified
   ImmutableBamObject resume, and the harness keeps that evidence check: if
   the check fails, its cells are reported as unsupported. The six C3 clients
   are:
   - candidate recover;
   - candidate fetch, descriptive;
   - samtools indexed remote;
   - samtools htsget;
   - full copy;
   - frozen recover, descriptive.
2. **samtools indexed remote B_ref.** htslib abandons open-ended range
   responses part-way through. Gateway body bytes count what the gateway had
   offered before it noticed, so the two warmups do not agree. In the pilot
   they disagreed by 0.5–8.5% in all six C3 and stall cells.

   For this client, B_ref is the smaller of its two successful warmups, and the
   report records both warmup values. Its B_ic is descriptive only, with no
   label. Its T_ic keeps the normal label rule. A C3 statement against this
   comparator therefore rests on T_ic alone and says so.

   Every other client still needs two warmups that agree exactly.
3. **T_ic origin.** In the pilot the gateway ran ahead of delivery. For
   example, a 100,000-record R80-25 recover fired 0.215 s after start, although
   its 1,961,242-byte prefix needs at least 0.63 s at 25 Mbit/s, plus the
   0.16 s handshake.

   T_ic is therefore measured from the client-visible instant: when the
   shaped link forwards the RST or FIN to the client after delivering the
   prefix, or, for a stall, when it delivers the last byte before the pause.
   [`tools/_link_shaper.py`](../../tools/_link_shaper.py) records this on the
   same `perf_counter_ns` clock as the gateway. The gateway fire instant and
   its byte count stay in the report as diagnostics. An interrupted
   observation without a client-visible instant is invalid. B_ic still counts
   the completion attempt's gateway body bytes. When the interrupted attempt
   itself completes, B_ic counts the bytes after the gateway fire.

### Execution and estimate

The A1 matrix runs only in the manual
[`envelope.yml`](../../.github/workflows/envelope.yml) workflow, with one job
per runner and a 180-minute timeout. It has not run. The 100,000-record
diagnostic pilot stays in `checks.yml`.

From the pilot above, the A1 matrix is estimated at 50.6 minutes per runner
over measured cells, or 53.9 minutes on this host:

| Part | Measured / with proxies |
| --- | --- |
| C2 | 26.9 / 26.9 min |
| C3 resets | 18.4 / 20.8 min |
| Stalls | 4.7 / 5.6 min |
| Fixed costs | 0.5 / 0.5 min |

The two proxies cover samtools indexed-remote cells that were unavailable
under the old exact rule: 1.5 × warmup + 1 s for the pair, and warmup + 5 s
for the stall. They are assumptions, not measurements. The per-change C2 run
adds about 5.1 minutes.

Each job also repeats about 12–14 minutes of builds, a figure from earlier CI
runs that was not re-measured. Hosted-runner durations are unmeasured.

A short local smoke run of the A1 C3 and stall cells confirmed the
client-visible T_ic path. Its numbers are not recorded here.

## Amendment A2 (declared, not yet run)

**Declared 2026-12-21, after runs 50673221414 and 50757716105 and before any
run under it.** Where this amendment differs from the sections above or from
A1, it governs. The A1 matrix, rounds, randomization, accounting, validity
rules, calibration bounds and label thresholds are unchanged.

### Finding

In the C-1 per-change run 50757716105
([result](bam-envelope-c1-results.md)), C-1 was slower than d5a9605 on L0 on
ubuntu-latest only (ratios 1.97 and 1.35), in multiples of about 40 ms. The
cause is in the harness path, as
[RFC 0004](../rfcs/0004-bounded-native-transport-reuse.md#delayed-ack-stall-on-reused-sockets)
records. The gateway writes each response head and body in separate sends with
Nagle on, so it holds a small body until the head is acknowledged. The link
terminates TCP, so that ACK comes from the shaper's server-facing socket, not
from the client. Left to the Linux kernel, that socket ACKs at once on a fresh
connection and about 40 ms late on a reused one. The harness therefore
charged a reusing client a delay that no client behaviour could avoid, and
never charged a client that opens a fresh connection per request. macOS does
not delay these ACKs.

### Upstream-ACK rule

Where `TCP_QUICKACK` exists (Linux), the shaper sets it on its server-facing
socket after every receive, so it ACKs the server at once. The rule applies to
every connection, fresh or reused, and to every client. It keeps no state and
reads nothing from the client, so it cannot favour one client. Elsewhere ACK
timing stays the kernel default. The link profile and the link snapshot record
the rule as `upstream_ack`: `immediate` on Linux, `kernel default` on macOS.
The calibration bounds are unchanged. The gateway's write pattern and the
servers' Nagle settings are unchanged; adding `TCP_NODELAY` to a test server
would hide a real cost.

### Comparability

Linux cells from runs before A2 (50673221414 and 50757716105) are not
comparable with A2 cells in absolute times: the rule removes the shaper's
delayed ACK from every reused connection. Paired ratios within one run remain
valid comparisons under that run's harness. The macOS rule is the kernel
default before and after A2.

### Limit

On a real path, a server that splits a small response would make the client
wait about one RTT for the head's ACK, plus the client's own delayed ACK on a
reused Linux socket. The harness charges neither, so A2 cells cannot show
either cost or the effect of a client-side fix for it. The manual
[`ack-diagnostic.yml`](../../.github/workflows/ack-diagnostic.yml) workflow
measures those separately, directly against a split-writing server and the
pinned htsget-axum data server, with no shaper. Its output is diagnostic,
not an envelope cell.

### Next run

The next per-change run measures C-1 with the Linux ACK flush (efef10c plus
the RFC 0004 fix; the report names the exact commit) against d5a9605, both
built and qualified in the same job, under A1 and A2.

## References

- [tc-netem(8)](https://man7.org/linux/man-pages/man8/tc-netem.8.html), the
  kernel emulator that this protocol does not use.
- [RFC 0004](../rfcs/0004-bounded-native-transport-reuse.md), connection reuse.
- [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html), ranges and
  validators.
