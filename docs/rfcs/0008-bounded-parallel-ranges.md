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
grows linearly with the setting (below). Each extra request also adds up to
two library read buffers that the logical window does not count (see the
memory bound), so the default stays below the maximum of 4.

## Design

- **Window.** The eligible blocks are the first `parallel_ranges` HTTP blocks
  in ticket order, counted from the current block. The reader fetches the
  current block itself. Each other eligible block gets one prefetch task when
  the reader reaches the front block (before the current block's own request
  or promotion). Inline blocks need no request and do not count. In-flight
  data requests per query therefore never exceed `parallel_ranges`.
- **Enablement.** Prefetch is enabled when a ticket is accepted and
  `parallel_ranges > 1`, the ticket has at least two HTTP blocks, and the
  credit below is at least 128 KiB (two allocation reservations).
  `open_range` (one immutable block) never prefetches, so RFC 0002/0003 range
  reads keep the sequential path.
- **Prefetch task.** It sends the request through the same `Transport::get`,
  validates the response head with the same function as the current block,
  and then copies body bytes into owned allocations under the query credit.
  It never retries (see failure semantics). It stops copying when the reader
  promotes it.
- **Promotion.** When the block becomes current, the reader signals the task,
  awaits it (bounded by the idle timeout, see below), and applies the
  query-state checks: remaining result budget and the per-block validator. It
  delivers the buffered chunks first and then reads the rest of the response
  itself, with the existing per-fragment checks and idle clock. A body that
  arrived completely during prefetch is checked against its declared length
  before the block advances.
- **Response-head clock.** A prefetch request runs no idle clock while it
  waits for its response head; only the query deadline and cancellation apply.
  The idle timeout for a head that has not arrived starts at promotion and
  covers the rest of the request, redirects included. The current block's own
  request keeps the existing per-hop head timeout. A server that queues
  concurrent requests therefore does not fail a query only because an earlier
  block is still streaming. One idle timeout for all remaining redirect hops is
  stricter than the per-hop timeout of the sequential path.
- **Ordering.** Only the reader hands bytes to the consumer, and only from the
  current block. A later block's bytes wait in its buffer until every earlier
  block has been delivered completely.

## Memory bound

The logical payload window stays **2 MiB per query**. Prefetch takes a credit
from it:

- credit = min(512 KiB, 2 MiB − 256 KiB (one public read copy) − remaining
  inline bytes − 1 MiB (current-block reserve)), taken once at ticket
  acceptance. If it is below 128 KiB, prefetch stays off for that query.
- **Owned copies.** A library body fragment is a view into the library's read
  buffer and keeps that whole allocation alive. A prefetch task therefore never
  stores library fragments. It copies their bytes into owned allocations of at
  most 64 KiB, sized to the declared remainder when it is smaller, and drops
  the library fragment once it is copied.
- **Credit charge.** Credit counts the capacity of every owned allocation, not
  only its filled bytes, plus open allocation reservations. A task reserves
  64 KiB before each new allocation and returns the unused part. With no credit
  left it stops copying (back-pressure). It does not poll the response again
  while it still holds an uncopied fragment, so the server is held back by TCP
  flow control. The idle clock does not run during this wait; the query
  deadline does.
- **Release order.** When the reader takes an owned chunk, or a buffer is
  dropped, its charge leaves the prefetch count before its credit returns. A
  task waiting for credit therefore charges a new allocation only after the
  old charge is gone, and the prefetch count never exceeds the credit, not even
  for an instant. The chunk itself now belongs to the reader and is counted in
  the reader's share once accepted, like any library fragment: between the
  two it is counted in neither, an undercount of at most 64 KiB. Owned
  prefetch allocations never exceed the credit: a chunk leaves its buffer
  before its credit returns. (Until the 2026-12-21 fix the credit returned
  first, so the count, and `peak_prefetch_bytes`, could briefly include both
  the handed-over chunk and the new charge; Linux CI observed 524,288 +
  10,000. Real allocations were not affected.)
- **Uncopied rest.** At promotion the task stops at once. A partly copied
  library fragment is handed to the reader after the owned chunks, uncharged
  to the credit, and passes the current-block fragment check like any other
  library fragment.
- **Current block.** While prefetch is on, the current block's largest
  accepted fragment is 2 MiB − 256 KiB − remaining inline bytes − credit, at
  least 1 MiB by construction. With prefetch off it is unchanged. There is no
  separate limit on prefetched fragment size.

So the reader's pending fragment, inline blocks, the read copy and all owned
prefetch allocations stay within 2 MiB: the reader's share stays within the
window minus the credit, and the prefetch count within the credit. Debug
builds, and therefore every test, assert both counts at every change. `MemoryReport` counts the credit
charge in `current_payload_bytes`/`peak_payload_bytes` and reports it as
`peak_prefetch_bytes`. That field exists in the Rust API only; the Python
binding does not expose it.

This is still a logical count, not process memory. Outside the window, each
in-flight response holds up to two library read buffers (the view its reader
or prefetch task holds, plus hyper's one-item body slot), as on the sequential
path, and, for HTTPS, TLS buffers: up to `parallel_ranges` responses per query
instead of one. A prefetch task holds at most one library fragment at a time
and does not poll for the next one until it has copied it, so it retains no
more library buffers per response than the sequential reader does. The
library's buffer size is a dependency property, not a GeneWire bound. The earlier statement that hyper fragments never exceed 417,792 bytes
was wrong: a fragment of 507,904 bytes was observed on loopback with the locked
dependencies, because a read fills the spare capacity of the buffer.

Evidence for real retention (not only the logical counters):

- A unit test builds one-byte fragments that each pin an 8 KiB owner, as hyper
  fragments do. After 100,000 of them every owner has been released, and the
  bytes sit in two owned allocations (64 KiB and the remainder).
- An informal probe outside the repository (release build, block 0 stalled,
  block 1 written one byte at a time, process RSS sampled) measured growth of
  about 143 MB for 20,000 prefetched bytes and about 697 MB for 100,000 before
  this change. With owned copies it measured about 1.4 MB and 1.5 MB, against
  1.3 MB for `parallel_ranges` = 1. With the credit full (524,288 bytes of a
  2 MB block buffered from one-byte writes) it measured about 2.0 MB. This is
  a local observation, not a test.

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
| Any other error: validation, `AccessDenied`, `NetworkPolicy` (including a refused connection, as on the sequential path), `ResourceLimit`, a body idle timeout, a declared-length body failure | Terminal. The task fails the whole query at once. |

- **Retry accounting.** The failed prefetch is the block's first counted
  attempt. When the block becomes current, the reader runs the normal retry
  wait (Retry-After if present, otherwise 1 s), increments `retries`, and
  continues with attempts 2 and 3 on the sequential path. Retry waits
  therefore happen in ticket order. The three-attempt budget per block is
  unchanged, and an attempt is never repeated after its block was exposed.
- **Differences from sequential fetching.** For failures of the request or
  response head, and for declared-length bodies, the retry count, waits and
  per-block request count equal sequential fetching. They differ in two
  cases. A transport error in a body without declared length is retried after
  prefetch, because nothing of it was delivered; sequentially its first bytes
  would usually have been exposed and the query would fail. And prefetch sends
  requests for later blocks that a sequential query failing at an earlier
  block would never have sent.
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
  trigger. A slot aborts its task when dropped. Every task is also registered
  in a per-query task tracker. `Stream::close` aborts the tasks still held by
  slots, then waits, within the cleanup budget, for those handles and for
  every tracked task to end. This includes a task whose slot was dropped
  because a promotion was interrupted by cancellation, the deadline or a
  sibling's failure. An ending task drops its request or response, which closes
  an unfinished socket, and drops its buffer, which returns its credit. If the
  wait times out, close reports `CleanupTimeout` and keeps the unconfirmed
  handles, so a retried close waits for them again rather than reporting
  completion. A panic in any prefetch task reports `InternalFailure`: a
  joined handle reports its own, and every task records a panic in a
  per-query flag that close checks after the tracker is empty, so a task whose
  slot was dropped is covered too. The query slot is held until cleanup completes. Dropping
  the client shuts down its runtime and with it any remaining task.
- **Client close race (pre-existing).** `Client::close` stops admission before
  it fails the queries. A request attempted in between is refused with
  `InvalidState`, which can then be recorded as the query error instead of
  `Cancelled`. The sequential reader has the same race. With several requests
  in flight per query it is more likely. It is not fixed here.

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

**Delayed-ACK flush (RFC 0004 amendment, Linux).** Prefetch requests go
through the same `Transport::get`, so a prefetched response on a reused pooled
socket gets the same `TCP_QUICKACK` flush as the current block's; a Nagle-held
prefetch head would otherwise stall in the same way. A connection's first
response and unpooled requests stay unflushed. The flush's descriptor cache
holds at most 32 connections: the pooled sockets that can serve a response at
the largest valid limits, idle 4·p plus busy `max_queries`·p with p = 4 and
`max_queries` = 4. A pending background connect has served no response and
has no entry. With the defaults (24) the cache keeps every live pooled socket
plus eight entries of closed connections before it evicts a live one, which
would then be unflushed for one response and rescanned on the next.

## Required tests

Rust (`crates/genewire-core/tests/parallel_ranges.rs` and `stream.rs` unit tests):

- Ordered bytes when completion order is reversed (`parallel_ranges` 1 and 3).
- The server observes exactly `parallel_ranges` data requests in flight for
  1–4.
- Credit enforcement: while the current block stalls, two 1.5 MB later blocks
  fill exactly the 512 KiB credit, the payload stays within 2 MiB, a block
  outside the window is not requested, and the bytes are correct after
  release.
- Real retention: one-byte segments are coalesced into allocations sized to
  the declared lengths (20,000 + 30,000 bytes charged while block 0 stalls;
  51,000 if block 3's 1,000-byte allocation is charged after release before
  block 1's chunk is taken). A unit test
  shows that 100,000 one-byte fragments, each pinning an 8 KiB owner, leave no
  owner alive once copied: the task's single held view (and hyper's body slot,
  outside this test) is the only library storage left, as on the sequential
  path. A credit unit test covers back-pressure, the charge of whole
  allocations and the return of every byte. A unit test forces the release
  interleaving with a test hook: right after a full credit's chunk is taken
  (and again after a full buffer is dropped), another task takes the returned
  credit and charges 10,000 bytes; the count stays within the credit.
- A later block fails validation (wrong `Content-Range`), or its body is
  truncated, while the current block is still streaming. The read is
  interrupted, only the delivered prefix counts, the failing block is not
  retried, and the stalled socket is closed.
- A full 200 answer to a prefetched range fails the query before any byte is
  delivered.
- A failure of the earliest block (403) cancels both prefetched siblings, and
  their sockets close.
- Cancellation with three requests in flight closes all three sockets. Close
  ends both prefetch tasks before it returns (the tracker is empty), and then
  every runtime task, hyper connections included, ends.
- Close waits for a task whose promotion was interrupted. A retried close
  after `CleanupTimeout` still waits for an unconfirmed task held only by the
  retained handle list (not by the tracker). A panic in a tracked task with no
  slot handle makes close report `InternalFailure`.
- A prefetched response head that arrives after more than the idle timeout,
  but before promotion, is accepted. A head that never arrives fails with
  `DeadlineExceeded` one idle timeout after promotion, after the whole earlier
  block was delivered.
- Retries: a prefetched 503 and a dropped connection each count one retry,
  with the same total and per-block requests as sequential fetching. A
  prefetched block that always fails keeps the three-attempt budget, and only
  the earlier block is delivered.
- Control and data never share a socket, and the control credential never
  reaches a data request. The data connections are reused by the next query:
  fewer distinct connections than data requests.
- Four concurrent parallel queries stay within the restated bound, and the
  idle sockets settle at or below 4·p.
- `parallel_ranges` 0 and 5 are rejected.
- ACK flush with p = 3: more flushes than the three responses that are not
  prefetched could produce, so prefetched responses are flushed, and never
  more than the responses on reused sockets; none off Linux. A split-write
  Nagle server with nine 100-byte ranges on reused sockets keeps the median
  query under 40 ms on Linux. The descriptor cache keeps every socket of the
  largest bound and evicts only the least recently used one beyond it.

The existing C-1 tests that count data sockets now pin `parallel_ranges = 1`.
The Python binding tests restate the idle bound, and the recovery harness
passes unchanged.

## Untested or not established

- No hosted Linux/macOS CI run and no envelope measurement yet; no speed or
  efficiency claim. The Linux ACK flush paths, including the flush-count and
  split-write timing assertions above, were compiled and run on macOS only,
  where they reduce to zero flushes; they are confirmed only by Linux CI.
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
- Process memory is measured only by the informal probe above, not by a
  test in the gate. The library read buffer per in-flight response is not
  bounded by GeneWire.
- A server that limits concurrent connections per client and refuses the
  extra ones fails the query with `NetworkPolicy`, where a sequential query
  would succeed. A server that delays the extra responses beyond the query
  deadline also fails it. Neither is tested against real servers.
- A ticket whose inline data leaves less than 128 KiB of credit falls back to
  sequential fetching. No test covers that case.

## Acceptance

The D031 per-change envelope run decides C-2 against the C-1 candidate as the
comparator, under the 20% rule. Every cell is retained. If C-2 loses, the
change is reverted or the default returns to 1. A loss is recorded either way.

This RFC does not specify a new wire protocol, HTTP/2, request coalescing,
fetch/decode overlap, CRAM, beta or production behavior.
