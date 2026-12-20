# M14 remote envelope protocol

State: declared on 2026-12-20, before any run of this study, as D031 phases
A4 (network-condition tool) and A5 (measurement protocol). No envelope matrix
has run, and the study is not wired into CI. The orchestrating harness is not
written yet; this document fixes what it must do. A harness that has to differ
needs an amendment, declared before its first run.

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

## References

- [tc-netem(8)](https://man7.org/linux/man-pages/man8/tc-netem.8.html), the
  kernel emulator that this protocol does not use.
- [RFC 0004](../rfcs/0004-bounded-native-transport-reuse.md), connection reuse.
- [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html), ranges and
  validators.
