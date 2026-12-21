# RFC 0008: bounded parallel ranges with ordered delivery

State: Specified and implemented locally for D031 M14 C-2, 2026-12-21, on top
of the C-1 candidate ([RFC 0004 phase 2](0004-bounded-native-transport-reuse.md#phase-2-specification-m14-c-1)).
It is a candidate, not an accepted change: the D031 per-change envelope gate
decides it. No performance claim is made here.

## Why a separate RFC

RFC 0004 is about reusing connections. C-2 changes the stream's data plane:
how many block requests a query has in flight, where undelivered bytes wait,
how retries are counted when a request runs ahead of the current block, and
how the payload window is shared. It amends the
[regional profile](../spec/regional-streaming.md) limit "one active block
request per query, no speculative prefetch". It also has its own envelope
gate and can be reverted without reverting C-1. It therefore gets its own RFC.
RFC 0008 restates the RFC 0004 phase 2 socket bound, which assumed one request
in flight per query; RFC 0004 points here.

## Problem

On the shaped envelope (ubuntu) the candidate is level with samtools htsget at
a million records and slower than samtools indexed remote. It fetches its 8–9
htsget URLs one after another, so each URL pays at least one round trip before
its first byte. C-1 removes the handshake per URL, not that round trip. C-2
overlaps those round trips by keeping a few requests of one query in flight.
Bytes still reach the consumer strictly in ticket order.

## Configuration

`Limits::parallel_ranges` is the number of data requests in flight per query,
the current block included. The default is 3 and valid values are 1–4;
`Client::new` rejects others with `InvalidQuery`. With 1 the reader runs the
sequential code path: it spawns no task, and each data entry keeps one idle
socket, exactly as in C-1. The Python binding does not expose the setting. The
envelope compares built artifacts (C-1 against C-2), so it needs no runtime
switch.

Why 3: a ticket has 8–9 URLs, so three in flight already cut the chain of
round trips about threefold in the ideal case. The busy-socket bound per client
grows linearly with the setting (below). Three is also the most requests for
which the two prefetching requests can both hold a fragment reservation inside
the 1 MiB credit at once (2 × 512 KiB). A fourth request would wait for credit
whenever two others are polling.

## Design

- **Window.** The eligible blocks are the first `parallel_ranges` HTTP blocks
  in ticket order, counted from the current block. The reader fetches the
  current block itself. Each other eligible block gets one prefetch task when
  the reader reaches the front block (before the current block's own request
  or promotion). Inline blocks need no request and do not count. In-flight
  data requests per query therefore never exceed `parallel_ranges`.
- **Enablement.** Prefetch is enabled when a ticket is accepted and
  `parallel_ranges > 1`, the ticket has at least two HTTP blocks, and the
  credit below is at least 512 KiB. `open_range` (one immutable block) never
  prefetches, so RFC 0002/0003 range reads keep the sequential path.
- **Prefetch task.** It sends the request through the same `Transport::get`,
  validates the response head with the same function as the current block,
  and then buffers body fragments under the query credit. It never retries
  (see failure semantics). It stops buffering when the reader promotes it.
- **Promotion.** When the block becomes current, the reader signals the task,
  awaits it, and applies the query-state checks: remaining result budget and
  the per-block validator. It delivers the buffered fragments first and then
  reads the rest of the response itself, with the existing per-fragment checks
  and idle clock. A body that arrived completely during prefetch is checked
  against its declared length before the block advances.
- **Ordering.** Only the reader hands bytes to the consumer, and only from the
  current block. A later block's bytes wait in its buffer until every earlier
  block has been delivered completely.

## Memory bound

The logical payload window stays **2 MiB per query**. Prefetch takes a credit
from it:

- credit = min(1 MiB, 2 MiB − 256 KiB (one public read copy) − remaining
  inline bytes − 512 KiB (current-block reserve)), taken once at ticket
  acceptance. If it is below 512 KiB, prefetch stays off for that query.
- Credit counts buffered prefetched bytes plus open poll reservations. A
  prefetch task reserves 512 KiB before each poll for a fragment and returns
  the unused part once the fragment arrives. With no credit left it stops
  polling (back-pressure). The response is then not read, and the server is
  held back by TCP flow control. The idle clock does not run during this
  wait; the query deadline does.
- A prefetched fragment larger than its 512 KiB reservation fails the query
  closed with `ResourceLimit`. hyper 1.x's HTTP/1.1 read buffer, and hence its
  largest body fragment, is at most 417,792 bytes, so this is not expected with
  the locked dependencies. It is a dependency assumption, not a GeneWire bound.
- While prefetch is on, the current block's largest accepted fragment is
  2 MiB − 256 KiB − remaining inline bytes − credit (at least 512 KiB by
  construction). With prefetch off it is unchanged.

So the reader's pending fragment, inline blocks, the read copy and all
prefetch buffers stay within 2 MiB. `MemoryReport` counts prefetched bytes in
`current_payload_bytes`/`peak_payload_bytes` and reports
`peak_prefetch_bytes` separately. As before, this is a logical payload count,
not process memory. Each in-flight response also has hyper and TLS buffers
outside the window: up to `parallel_ranges` read buffers per query instead of
one.

## Validation (unchanged)

Every prefetched request passes through `Transport::get`. Admission runs
before every request, redirect and retry, peers are pinned and verified for
every response, redirects stay manual and same-origin (at most three hops),
and the `Authorization` and other header credential rules apply. The response
head check is one shared function (`check_head`): transient status, 401/403,
`Content-Encoding`, `Content-Length` syntax, 206 for range blocks, exact
`Content-Range`, and for immutable sources `If-Match`/ETag/total identity.
Declared length is enforced during prefetch and again when fragments are
delivered. Diagnostics stay category-only.

Credential classes are unchanged. Data requests use data entries, so the
control token never shares a socket with a prefetched request. A data request
with a header outside the RFC 0004 allowlist still gets a fresh unpooled
client, even when it is prefetched.

## Failure semantics

| Event on a prefetched (not yet current) block | Outcome |
| --- | --- |
| `TransportFailed` while sending, 429/500/502/503/504, or a transport error in a body without declared length | Retry-eligible. The buffer is discarded and the task ends. Nothing is retried until the block becomes current. |
| Any other error: validation, `AccessDenied`, `NetworkPolicy`, `ResourceLimit`, idle timeout, a declared-length body failure | Terminal. The task fails the whole query at once. |

- **Retry accounting.** The failed prefetch is the block's first counted
  attempt. When the block becomes current, the reader runs the normal retry
  wait (Retry-After if present, otherwise 1 s), increments `retries`, and
  continues with attempts 2 and 3 on the sequential path. Retry waits
  therefore happen in ticket order. For a given server behavior the retry
  count, waits and per-block request count equal sequential fetching. The
  three-attempt budget per block is unchanged, and an attempt is never
  repeated after its block was exposed.
- **Terminal failure (fail fast).** The query fails as soon as any in-flight
  request fails terminally. This cancels every sibling and the current block.
  No byte of the failed block or any later block is delivered, and no further
  byte at all: the existing handoff checks the recorded error under the report
  lock. Bytes of earlier blocks already delivered stay delivered, and
  `may_have_partial_output` reports them. The reported error is the first
  terminal failure observed in time. It can belong to a later block than the
  one a sequential fetch would have reported, but a sequential fetch of the
  same server behavior would also have failed.
- **Current block.** Failures of the current block, including a promoted one,
  follow the existing rules unchanged: retry only if no byte of the block was
  exposed; a declared-length failure is `ResponseInvalid`.
- **Cancellation, deadline and close.** Every task watches the query's
  cancellation token, which `cancel`, the query deadline, close and any failure
  trigger. A slot aborts its task when dropped. `Stream::close` aborts every
  task and waits for each to end within the cleanup budget. An ending task
  drops its request or response, which closes an unfinished socket, and drops
  its buffer, which returns its credit. A task that does not end in time
  reports `CleanupTimeout`, and a task that panicked reports
  `InternalFailure`. The query slot is held until cleanup completes. Dropping
  the client shuts down its runtime and with it any remaining task.

## Socket bound (restates RFC 0004 phase 2)

- A control entry keeps at most one idle socket. A data entry keeps at most
  `parallel_ranges` idle sockets (`pool_max_idle_per_host`); this is one when
  parallel ranges are off. A query needs `parallel_ranges` data sockets, so
  keeping fewer would force new connections inside a single query, which is
  the cost C-1 removes.
- At most four cached entries: **idle ≤ 4 × `parallel_ranges`**.
- Per query, either one ticket request or up to `parallel_ranges` data
  requests are in flight: **busy ≤ `max_queries` × `parallel_ranges`**. This
  includes unpooled requests that carry a credential header.
- **Background connects**, as in RFC 0004: at most one per request attempt
  that lost the race to an idle socket, each limited by `connect_timeout`.
  There is no constant bound independent of connect latency. Parallel requests
  make such races more likely.
- **Live sockets per client ≤ 4·p + `max_queries`·p + pending background
  connects** (p = `parallel_ranges`). With the defaults (p = 3,
  `max_queries` = 4) that is 24 plus background connects. On loopback the test
  allows one background connect per busy request (36 in total).

Unchanged: four entries, LRU eviction, idle timeout (default 4 s), HTTP/1.1
only, reqwest retries disabled, close/clear behavior.

## Required tests

Rust (`crates/genewire-core/tests/parallel_ranges.rs` and `stream.rs` unit tests):

- Ordered bytes when completion order is reversed (`parallel_ranges` 1 and 3).
- The server observes exactly `parallel_ranges` data requests in flight for
  1–4.
- Credit enforcement: while the current block stalls, two 1.5 MB later blocks
  buffer more than 512 KiB and at most 1 MiB in total, the payload stays within
  2 MiB, a block outside the window is not requested, and the bytes are correct
  after release. A credit unit test covers back-pressure and the return of
  every byte.
- A later block fails validation (wrong `Content-Range`), or its body is
  truncated, while the current block is still streaming. The read is
  interrupted, only the delivered prefix counts, the failing block is not
  retried, and the stalled socket is closed.
- A full 200 answer to a prefetched range fails the query before any byte is
  delivered.
- A failure of the earliest block (403) cancels both prefetched siblings, and
  their sockets close.
- Cancellation with three requests in flight closes all three sockets. After
  close, every runtime task (prefetch, watchdog, hyper connection) has ended.
- Retries: a prefetched 503 and a dropped connection each count one retry,
  with the same total and per-block requests as sequential fetching. A
  prefetched block that always fails keeps the three-attempt budget, and only
  the earlier block is delivered.
- Control and data never share a socket, the control credential never reaches
  a data request, and the data connections number at most three and are reused
  by the next query.
- Four concurrent parallel queries stay within the restated bound, and the
  idle sockets settle at or below 4·p.
- `parallel_ranges` 0 and 5 are rejected.

The existing C-1 tests that count data sockets now pin `parallel_ranges = 1`.
The Python binding tests restate the idle bound, and the recovery harness
passes unchanged.

## Untested or not established

- No hosted Linux/macOS CI run and no envelope measurement yet; no speed or
  efficiency claim.
- The stale-socket race of RFC 0004 (FIN after checkout) is unchanged and
  still has no deterministic test. It may now occur on several sockets of one
  query.
- A prefetched connection held back by the credit can stay paused while
  earlier blocks are delivered. A server with a short send timeout could close
  it. For a range block that fails the query as `ResponseInvalid` (declared
  length), as a long consumer pause already can in sequential mode. This is not
  tested against real servers.
- The current block's request and its prefetch requests race for idle
  sockets. A prefetch can take the only idle socket while the current block
  opens a new connection. This affects timing only and is not measured.
- Whether hyper's fragment size stays below 512 KiB is checked by reading the
  locked hyper source, not by a test that forces large fragments.
- A ticket whose inline data leaves less than 512 KiB of credit falls back to
  sequential fetching. No test covers that case.

## Acceptance

The D031 per-change envelope run decides C-2 against the C-1 candidate as the
comparator, under the 20% rule. Every cell is retained. If C-2 loses, the
change is reverted or the default returns to 1. A loss is recorded either way.

This RFC does not specify a new wire protocol, HTTP/2, request coalescing,
fetch/decode overlap, CRAM, beta or production behavior.
