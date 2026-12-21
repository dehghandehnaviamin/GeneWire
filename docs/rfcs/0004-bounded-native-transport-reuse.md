# RFC 0004: bounded native transport reuse

State: Adopted for M12 evaluation, 2026-11-29. M11 wider-target qualification
has passed; no transport implementation changed at this adoption snapshot.
[The efficiency cycle](../project/EFFICIENCY-CYCLE.md) governs acceptance.
Phase A closed as a no-go; D030 M14 evaluates phase 2 independently of it.
Phase 2 is specified below for M14 C-1 (2026-12-21) before its implementation;
it is accepted or rejected only by the D031 per-change envelope gate. Amended
2026-12-21 after the first C-1 envelope run: a delayed-ACK stall on reused
sockets, a Linux client fix and a harness upstream-ACK rule, declared as
benchmark protocol amendment A2 (see "Delayed-ACK stall on reused sockets").
[RFC 0008](0008-bounded-parallel-ranges.md) (M14 C-2) restates the phase 2
socket bound for several data requests in flight per query.
Amended again 2026-12-21 with phase 3 (M14 C-5, data pre-connect), a
candidate decided by its own envelope gate (see "Phase 3 specification").
Numbering note: this RFC shares 0004 with the batch RFC; both keep their paths
so existing links and archived evidence stay valid.

## Problem and sequence

`network::get` currently builds a new reqwest client for each admitted HTTP hop.
It disables idle pooling, proxy/DNS fallback, redirects/retries/content decoding
and key logging, and verifies the connected peer. M11 records 120 requests and
120 accepted connections for a 7,843,869-byte/64 KiB immutable source, versus
two for 4 MiB chunks. Decode and storage remain substantial separate costs.
These counts do not prove transport setup is the dominant elapsed cost.

Evaluate two changes separately after the M11 gate:

1. Reuse bounded per-origin client configuration with idle pooling still zero.
2. If useful and qualified, evaluate at most one idle HTTP/1.1 connection per
   cached origin, finite idle timeout and explicit close/resource observations.

Either step can end in a no-go/revert. A small component improvement does not
justify an end-to-end superiority label. Do not change response/payload limits,
request retry budgets or admission rules to improve a measurement.

## Ownership and admission

The native Client owner has immutable Configuration and owns the transport cache.
Use a maximum of four cached origin entries, independent of configured allowlist
length; no cache grows with arbitrary request URLs or query count. Scheme, host
and effective port form the origin identity. Lazy construction avoids requests
or connector setup during static admission. Existing policy validation still
runs before every request, redirect and retry, including cache hits.

Use only operator IP pins and the same selected destination from immutable
configuration; no ambient DNS, proxies, credentials, automatic redirects,
referer, key logging or content decoding. Additional CA trust is owner-specific.
Request-scoped control/ticket authorization remains in the request, never cached
as default headers. Exact range, strong validator, total/length/encoding and
full/chunk integrity checks remain authoritative after a reused connection.
Verify actual peer address for every response, including reused peers.

A cache miss may build configuration under a bounded short critical section;
no mutex is held across network await. Cloned handles used by active queries
survive eviction. Existing maximum four active queries bounds live consumers;
state accounting must distinguish cached entries, active cloned owners and idle
sockets rather than equating four entries with four total connections.

Client close is final: stop new transport/cache admission, cancel and complete
the existing bounded query cleanup, then clear cached handles. Concurrent close
and cache construction must not leave a new cached client after final close.
Do not report successful cleanup if a reader/connector remains unconfirmed.
Normal drop still releases all handles under the runtime lifetime contract.
Phase one retains zero idle sockets. Phase two must prove bounded live/idle
connections and observed EOF after successful explicit close; a payload-window
counter alone cannot certify transport resources.

## Required behavior and failure evidence

Retain all existing native/Python policy, TLS, immutable-range, cancellation,
backpressure and process/storage checks. Add actual instrumented HTTP controls:

- Sequential requests on HTTP/1.1 keepalive and explicit HTTP/1.0/close services;
  count accepted TCP connections and requests separately, including cache hits.
- Simultaneous queries, origin-cache eviction/churn beyond four origins and
  per-origin/whole-client bounds; no credential or peer-policy leakage.
- Same-origin/cross-origin redirect rules, denied origin and denied IP pins,
  credential scope, custom CA, rejected TLS peer and IPv4/IPv6 behavior.
- Cancellation/close while waiting for headers/body, stale idle sockets and
  server close between requests; preserve existing explicit attempt budgets
  and never replay an exposed prefix.
- Repeated client creation/drop/close and long-lived idle observation; record
  file descriptors/accepted sockets where observable, classify unavailable
  counters honestly. Explicit close must prevent later cache/request admission.

Fresh clients/processes own Rust runtimes; do not fork an initialized runtime.
Do not treat asserted cache counts as actual socket lifetime evidence.

## Measurement before acceptance

Declare a transport-only protocol before the full paired matrix. Consume the
same original encoded source using public open_range, verify complete bytes/SHA,
and exclude decode, cache filesystem and fixture/server setup. Include 64 KiB,
4 MiB and one-whole-object request sizes; keepalive versus forced-close and a
separately disclosed controlled TLS profile. Count requests/connections/body
bytes and complete elapsed/CPU/RSS, including native client creation/close.
Python hashing/iteration remains a disclosed component cost, not pure Rust CPU.

Compare exact frozen 0.2 bytes and exact new candidate artifacts in randomized
paired rounds, two warmups/ten measured rounds, source/binary/protocol hashes.
Retain every cell/failure and apply the predeclared 20% descriptive effect rule
before a scoped benefit label. Re-run the applicable full six-client and
immutable lifecycle studies to expose regressions. A win only for small chunks
must remain explicitly scoped; no general language/format/WAN claim follows.

## Phase 2 specification (M14 C-1)

Phase 2 keeps at most one idle HTTP/1.1 connection per cached origin entry. It
does not depend on the phase-A result: the M14 envelope shows the candidate
opening a new connection for each of its 8–9 htsget requests and paying the
handshake round trip each time. Everything not stated here is unchanged.

### Cache entries and key

The native Client owner holds the cache. It has at most four entries, evicts
the least recently used one, and builds an entry lazily on the first admitted
request; static admission (`validate_range`, `open_range` admission) builds
nothing. Construction holds a short mutex without any network await. The key is:

- scheme, host and effective port (the origin);
- the socket-address set that `admit` returned for this hop (the validated peer
  policy: operator IP pins, or the admitted IP literal);
- the credential class: `Control` (the configured service origin, with the
  operator control token added per request) or `Data` (a ticket or immutable
  range URL whose headers are only `Range`, `If-Match` and GeneWire's own
  `Accept-Encoding: identity`).

TLS settings (TLS 1.2 minimum, HTTP/1.1 only, platform roots plus the owner's
optional additional CA) and the loopback test mode are immutable owner
configuration. They are therefore part of every key implicitly. No cache or
socket is shared between Client owners, so different configurations, admission
contexts or CA sets never share a connection.

Two contexts are never cached:

- A data request carrying any ticket-supplied header outside that allowlist
  (`Authorization`, which also needs `allow_ticket_authorization`, or any other
  header such as `X-Api-Key` or `X-Amz-Security-Token`) uses a fresh client with
  zero idle sockets, as before. A socket is never shared between distinct
  ticket header credentials. Credentials carried in a URL query (for example a
  signed URL) are not detected: requests to the same origin with different
  query credentials can share a pooled socket. HTTP/1.1 keeps no request state
  on the socket, so nothing from one request reaches another; the separation is
  by connection only.
- Control and data requests to the same origin use separate entries, so the
  control credential context never shares a socket with ticket-directed data
  requests (threat T02). An htsget query whose ticket and data share one origin
  therefore opens two connections, not one. This costs one handshake round trip
  per query; it is accepted for credential separation.

### Pool bounds and lifetime

The bounds below describe C-1 alone, which is `Limits::parallel_ranges = 1`.
With more than one data request in flight per query, a data entry keeps up to
`parallel_ranges` idle sockets and the bound is restated in
[RFC 0008](0008-bounded-parallel-ranges.md#socket-bound-restates-rfc-0004-phase-2).

- Each cached client reaches one origin only: redirects are followed manually
  and only within the original origin. With `pool_max_idle_per_host(1)` an entry
  holds at most one idle socket, so a Client holds at most four.
- Each active query has at most one request in flight, so at most
  `max_queries` (four) sockets are busy.
- **Background connects.** When a request starts a connect and an idle socket
  of the same entry becomes free first, hyper-util uses the idle socket and
  moves the unfinished connect into a background task that holds a strong
  reference to that entry's pool. Each request attempt can leave at most one
  such connect. It ends when the TCP+TLS handshake completes or fails, bounded
  by `connect_timeout` (default 10 s, configurable up to 86,400 s). It can
  outlive eviction or `Client::close`, and can finish its handshake after
  close; no request is ever sent on it then. When it completes, the socket
  joins that pool under the one-idle bound or is closed when the pool has no
  other owner.
- **Actual bound.** Live sockets per Client are at most four idle, plus four
  busy, plus the pending background connects. The last term has no constant
  bound independent of connect latency: at most one per same-entry request
  attempt that lost the race within the last `connect_timeout`. On loopback,
  where connects finish at once, the four-query test observes at most twelve.
- A busy socket whose entry was evicted or cleared is closed, not pooled, when
  its response ends, unless a background connect still holds that pool; then
  it joins that pool under the same bound and closes when the connect ends.
- `Limits::pool_idle_timeout` bounds idle time: default 4 s, valid in
  (0, 60 s]. It is shorter than common 5 s server keep-alive timeouts. Checkout
  never returns an expired socket; the pool's reaper closes one within about
  two timeout intervals of its last use, without further requests.
- HTTP/2 stays disabled (`http1_only`). TLS session resumption is a separate
  phase-C item and is not changed here.

Unchanged: reqwest retries stay disabled (`retry::never`) and GeneWire's
explicit three-attempt budgets apply; redirects stay manual, same-origin, at
most three hops; content decoding, proxies, referer and key logging stay off;
size and payload budgets, admission rules, timeouts, peer verification, and
range, `If-Match`, ETag and Content-Range validation are unchanged.

### Peer verification on reused sockets

- `admit` still runs before every request, redirect and retry, cache hits
  included. Because the key contains the admitted address set and credential
  class, a cache hit requires the identical admission result.
- A socket can only be created by its entry's connector: pinned to the
  admitted addresses and TLS-validated against the owner's roots.
- hyper returns a socket to the pool when its HTTP message completes, not after
  GeneWire's peer check. A socket whose response failed the peer check can
  therefore be pooled. This still fails closed: every response, including one
  on a reused socket, carries the socket's connected peer address, and `get`
  rejects it unless that address is in the current admitted set.
- A socket never moves between entries, and an entry never moves between
  owners. A reused socket therefore cannot serve a different admission
  decision: a different origin, address set, credential class or owner.

### Failure semantics

All requests are GETs without a body; a data block repeats the same `Range`
and `If-Match`.

- **Idle socket closed by the server, FIN seen before checkout.** hyper marks
  it closed and checkout opens a new connection. No GeneWire retry is consumed.
- **FIN arriving after checkout, before the request is written.** Depending on
  where hyper's dispatcher is, the result is either the unsent-request resend
  below or `TransportFailed`: a counted GeneWire retry with its backoff of at
  least 1 s. This race has no deterministic test.
- **Closed before the request was written.** hyper-util re-dispatches the
  unsent request once on a new connection; this applies only to a reused socket
  whose request bytes were never written. reqwest does not expose hyper-util's
  `retry_canceled_requests` switch, so it cannot be disabled. It is not a
  GeneWire retry and is not counted; the request and idle deadlines still bound
  it.
- **Closed after the request was written, before a complete response.** This
  is `TransportFailed`. The existing attempt budget applies: a counted retry,
  at most three attempts, and never after bytes were exposed. This is the
  existing replay rule for an unexposed GET.
- **Incomplete bodies.** hyper reinserts a socket only after a complete
  keep-alive message. A response dropped before hyper has read its whole
  message, on cancellation, deadline, budget or validation failure, is not
  pooled. A complete message that GeneWire rejects (for example an empty or
  already buffered body that fails range validation) can be pooled; the next
  response on that socket is validated independently. Bytes past the declared
  `Content-Length` make hyper discard the socket. A `Connection: close` or
  HTTP/1.0 response is never pooled.
- **Cancellation or deadline** while waiting for headers or body drops the
  request or response, which closes its socket.

### Close and accounting

`Client::close` stops cache admission first, so a later request fails with
`InvalidState`. It then cancels and cleans up queries under the existing budget
and finally drops every cached handle, also when query cleanup fails. Dropping
an entry's last handle drops its pool, and its idle socket closes on the owner
runtime without further requests. A pending background connect keeps its pool
until the connect ends (see the bound above). Dropping the Client shuts the runtime down
and closes all of its sockets. The return value of close is not socket-lifetime
evidence.

`Client::transport_stats()` reports cached entries (at most four), hits,
misses, evictions, uncached data requests (a header outside the allowlist) and
ACK flushes (Linux; see below). It does not count sockets. Tests observe sockets outside the client: accepted TCP connections and
requests at the server, live server-side connections, and the client's EOF
after close, idle timeout or eviction.

### Required phase-2 tests

- Sequential same-origin data requests use one connection instead of N; an
  htsget query uses one control and one data connection; a `Connection: close`
  server still gets one connection per request.
- No sharing across origins (including two origins naming the same socket),
  across owners, between control and data, or for data requests with a header
  outside the allowlist; the cache stays within four entries and an evicted
  entry's idle socket closes. Four concurrent queries over six origins stay
  within the live-socket bound at the server.
- The idle timeout closes the socket, and the next request reconnects.
- A server-closed idle socket and a socket closed after the request was written
  yield correct bytes, without a duplicated prefix or an uncounted GeneWire
  retry.
- Cancellation and deadlines while waiting for headers or body close the
  socket; the next query uses a new connection and returns correct bytes.
- Close releases idle sockets (EOF observed), and later admission fails.
- Bytes past `Content-Length` never reach the next response; a complete
  rejected response may be reused and the next response is validated.
- Cross-origin redirects stay refused; admission and peer checks still apply
  with a warm cache, and a peer-check failure on a reused socket is rejected
  (through a test-only override of the admitted set); range, `If-Match` and
  Content-Range strictness is unchanged on a reused socket; the recovery fault
  harness passes.

### Delayed-ACK stall on reused sockets

**Finding.** The first C-1 envelope run (ubuntu-latest, C-1 against the
previous candidate d5a9605, ten paired rounds) was slower on the unshaped L0
link: 339 against 169 ms at 100,000 records (ratio 1.97) and 460 against 331 ms
at 1,000,000 (1.35), with 2 instead of 9 connections. The extra time came in
multiples of about 40 ms and varied between rounds. The shaped links gained
(R80-25 and R200-100), R20-100 gained less than seven saved handshakes predict,
and the same run on macOS-latest showed no loss (L0 ratios 0.81 and 0.90); see
[the C-1 result](../benchmarks/bam-envelope-c1-results.md).

**Mechanism.** A server that writes the response head and the body in separate
sends without `TCP_NODELAY` holds a body shorter than one MSS (about 64 KiB on
loopback, about 1.4 KB on a typical path) under Nagle's algorithm until the head
is acknowledged. A Linux socket that sends a request soon after receiving data
enters delayed-ACK ("pingpong") mode, so on a reused socket that ACK waits for
the delayed-ACK timer, about 40 ms. A fresh socket starts in quick-ACK mode and
does not wait, which is why the previous candidate never paid it. Informal
observations on a local Linux 7.0 container, with no retained report, agree:
with `tools/diagnose_ack_stall.py` each small response on a reused socket took
about 42 ms, and with a fresh socket, a client that sets `TCP_QUICKACK` after
the head, or a server with `TCP_NODELAY` (mechanism check only) it took well
under 1 ms. A local macOS host showed no such wait in any variant. Neither is
CI evidence.

**Which hop.** In the envelope every link, L0 included, runs through
`tools/_link_shaper.py`. The client's socket ends at the shaper; the shaper's
upstream socket, reused one to one with the client's connection, receives from
the metering gateway in `tools/_competitive_support.py`. The gateway
(`BaseHTTPRequestHandler`, Nagle on) sends the head with `end_headers()` and
the body in 64 KiB writes; its own upstream to htsget-axum is a fresh
connection per request. The delayed ACK in the CI run was therefore the
shaper's, not the client's: in the same informal container observation, a
client that set `TCP_QUICKACK` through the unmodified shaper still waited about
43 ms per small response. The cost is still a product cost. The pinned
htsget-axum data server (`axum::serve`, no `TCP_NODELAY`; `ServeDir` reads the
file asynchronously) sent the head in a segment of its own in every local
probe, for 28-byte to 250,000-byte ranges, so a Linux client reusing a socket
to it directly meets the same wait. Real servers are not required to set
`TCP_NODELAY`; the client does not depend on it.

**Product fix (Linux).** After the head of a response on a reused pooled socket
arrives and the peer check passes, the transport sets `TCP_QUICKACK` on that
socket. That sends the scheduled ACK at once, and the server releases the held
body. The option is not sticky (the next request re-enters pingpong mode), so it
is set per response. reqwest 0.13 exposes neither the socket nor a connector
stream hook: `connector_layer` must return reqwest's opaque `Conn`. The socket
is therefore found by the connection's local and peer addresses (hyper-util
`HttpInfo`) among this process's descriptors (`/proc/self/fd`).

- **Which responses.** A connection's first response is recorded and never
  looked up: that socket is fresh and in quick-ACK mode. A data request with a
  header outside the pooling allowlist uses a fresh unpooled client and is
  skipped entirely. Only later responses on a pooled connection are flushed.
- **Scan cost, off the request path.** The descriptor scan costs one
  `getsockname` per open descriptor (about 0.7 µs each), so it grows with the
  host process's descriptor count; a host process with many open files or
  sockets pays proportionally more. It therefore runs once per reused
  connection, on the Tokio blocking pool, triggered by that connection's second
  response, which it flushes when it finds the socket. The request never waits
  for it, and no lock is held while it runs. A response that arrives during
  the scan is not flushed. A socket the scan does not find is not scanned
  again.
- **Cached descriptor.** Later responses validate the cached descriptor with
  `getsockname` and `getpeername` and then set the option: three system calls
  inline, with the cache lock released first. A descriptor that no longer
  names the connection starts one new background scan. The owner-local cache
  holds at most 32 connections and evicts the least recently used; a hit
  refreshes an entry. 32 is the RFC 0008 bound on pooled sockets that can
  serve a response at the largest valid limits
  ([RFC 0008](0008-bounded-parallel-ranges.md#socket-bound-restates-rfc-0004-phase-2));
  this fix first used 16, the C-1 bound with room for background connects.
- **Safety.** These are the project's first `unsafe` blocks (the two address
  calls and `setsockopt`), recorded under T10 of the
  [security model](../spec/security-model.md). The descriptor is used only as
  an integer: if its connection closes and the number is reused, validation or
  the option fails, or at worst another TCP socket sends an ACK early. Nothing
  is read, written or closed, and a response without connection information
  or an undiscoverable socket is served unchanged. Validation, peer checks,
  the credential separation and every bound above are unchanged.

macOS has no `TCP_QUICKACK` and showed no wait, so other platforms do nothing.
`TransportStats::ack_flushes` counts flushed responses. Replacing reqwest's
connector with an owned hyper-util connector would allow a stream wrapper
instead, with no descriptor scan; that is a larger transport change and is not
part of this fix.

**Harness correction (upstream-ACK rule, protocol amendment A2).** Because the
shaper terminates TCP, the server's Nagle hold ended when the shaper's kernel
ACKed: at once on a fresh connection, after about 40 ms on a reused one,
whatever the client did. Where `TCP_QUICKACK` exists (Linux), the shaper now
sets it on its upstream socket after every receive, so it ACKs the server
immediately on every connection, fresh or reused, for every client alike. The
rule keeps no state and does not depend on the client, so it cannot favour
one. Reports record it as `upstream_ack` (`immediate` on Linux, `kernel
default` on macOS) in the link profile and the link snapshot. The declared
calibration bounds are unchanged; all four links passed them locally on macOS
and in the Linux container. Limit: on a real path a split response would pay
about one RTT for the head's ACK, plus the client's own delayed ACK on a
reused socket. The harness charges neither, so envelope cells cannot show
either cost or the product fix's effect on it. The manual
`.github/workflows/ack-diagnostic.yml` measures them separately, directly
against the split writer and the pinned htsget-axum data server, with no
shaper. The gateway's write pattern and the servers' Nagle setting are not
changed: adding `TCP_NODELAY` to a test server would hide a real cost. An
earlier draft relayed the client's ACK through the shaper instead; it was
replaced before any run because it polled, slowed fresh connections and did
not hold on the longer links.

**Evidence status.** The Linux mechanism, the client option and the upstream
rule were reproduced with Python sockets on a local Linux 7.0 container only;
there, the regular Linux shaper timing test failed without the rule (42 ms
median) and passed with it. The native client's flush was compiled and
exercised on macOS only, with a stand-in option; its Linux behaviour is
confirmed only by Linux CI: the regular checks (the ACK tests in
`network.rs`, including a reused-socket timing bound of 20 ms, and the
`ack_flushes` assertions in `tests/transport_reuse.rs`) and the manual
`.github/workflows/ack-diagnostic.yml`, which runs the paired native diagnostic
(`diagnostic_reused_socket_delayed_ack_stall`) and the direct client variants,
including the pinned server. Neither change is accepted until a new
per-change envelope run under amendment A2 is evaluated.

Additional tests: the descriptor lookup finds exactly one connection's socket
and rejects closed or unrelated descriptors; a connection's first response is
never looked up, the second starts exactly one background scan, later ones use
the validated cached descriptor, and a stale one is rescanned; scans and
flushes never hold the cache lock; the cache is bounded and evicts the least
recently used entry; unpooled requests are never flushed; a response without
connection information is served unchanged (Linux for the transport-level
cases); the shaper ACKs every upstream receive on fresh and reused
connections alike, leaves the client-facing socket alone, loses no bytes when
the option fails, and is a no-op without `TCP_QUICKACK`.

### Acceptance

Phase 2 is judged by the D031 per-change C2 envelope run, which adds the
previous accepted candidate as a sixth client, under the 20% rule. Retain every
cell; a loss is recorded and the change reverted.

## Phase 3 specification (M14 C-5): data pre-connect

Specified and implemented locally on 2026-12-21, on top of the accepted C-2
candidate (88d612b). It is a candidate, not an accepted change: the D031
per-change envelope gate decides it. No performance claim is made here.

**Why an amendment, not a new RFC.** C-5 changes only when a socket of the
existing phase-2 data entry is connected. The cache, key, admission, pinning,
peer check, credential classes and pooling rules stay exactly as specified
above, and the new socket is counted against the same bound. RFC 0008's data
plane (window, credit, ordered delivery, retry accounting) is unchanged. The
stream only starts the pre-connect, names which block's request may take it,
and drops it; those three hooks are listed under "Lifetime" below.

### Problem and evidence

In C-2, the first data request of an htsget query opens a new data-class
connection after the ticket response arrives. Even when ticket and data share
the service origin, the control entry's socket cannot serve it (credential
separation, threat T02). A shaper-instrumented diagnostic probe (100,000
records, four repeats per link, scratch tooling outside the repository, not
an envelope cell) measured the first data request waiting for its handshake
for 19.5, 79.6 and 199.4 ms on R20-100, R80-25 and R200-100: one emulated
round trip on the critical path. The pinned htsget-axum gateway rewrites data
URLs to the service origin, so in the envelope a data socket to the service
origin is the one the data requests use.

### Mechanism

reqwest 0.13 has no pre-connect call, and hyper-util 0.1 does not let a caller
insert a connection into a client's pool. A pre-connect must not send any
request, cheap or speculative. GeneWire therefore uses two connector layers
(`connector_layer`, a tower layer over reqwest's own connector service):

- **Capture client.** A second client built by the same `build_client` from
  the same configuration and the same admitted address set as the data entry,
  with zero idle sockets. Its `Capture` layer lets the pinned connector finish
  TCP (and TLS) and stores the finished connection in the entry's pre-connect
  set. It then fails the capture request with a connect error, so hyper never
  receives the connection and never writes a byte on it. The capture client
  only connects inside a pre-connect task (identified by a task-local); any
  other call fails at once without connecting.
- **Serve layer.** The data entry's connector, used whenever hyper needs a new
  connection for a real data request. It takes an eligible ready socket after
  a liveness check, or reserves one eligible pending pre-connect and waits for
  it, or connects as before. hyper then writes the real request on the socket,
  and the socket belongs to the entry's pool from then on.

The capture request is a request object inside the client, never a request on
the wire. It is the only way to drive the pinned connector through reqwest's
public API.

### Admission, pinning and credential separation

- The pre-connect target is the service origin with path `/` and no query. It
  passes the same `admit` call a data request to that origin with no ticket
  headers would pass (data class), so it can only reach an address a real data
  request may reach. Plain HTTP is refused outside the loopback test mode, as
  for data.
- The capture client uses the same pinned resolver, TLS roots, TLS minimum and
  HTTP/1.1-only settings as the data entry. A socket is stored in the set of
  exactly one data entry key, and only that entry's Serve layer can hand it
  out, so a socket never serves a different origin, address set, credential
  class or owner.
- The control token is never added: the pre-connect is not a control request,
  and the capture client never sends a request. The data header allowlist is
  unchanged. A data request with a header outside the allowlist uses an
  unpooled client without a Serve layer and cannot take a pre-connected socket;
  a ticket whose first-window blocks all carry such headers drops the
  pre-connect before any data request.
- Every response on a pre-connected socket goes through the connected-peer
  check like any other response.
- Pre-connect needs `Limits::data_preconnect` (default on) and
  `parallel_ranges` ≥ 2, so a query's share of the socket bound has room for
  the ticket socket and one data socket. A closed transport refuses it.

### Which request takes the socket

At ticket acceptance the reader designates one block: the largest HTTP block
of the first RFC 0008 window whose request would use this entry (an unknown
length counts as largest; ties go to the earlier block). Only that block's
request, run inside a task-local naming the pre-connect, may take the socket;
any other request that needs a connection connects at once. Before
designation (while the ticket is in flight) any data request of the same entry
may take or reserve the socket first-come first-served; that request is a real
admitted data request of the same entry.

Why the largest block: with up to p requests in flight and ordered delivery,
the elapsed time follows the longest transfers of the first window. A first
local variant that gave the socket to the current block made the first byte
one round trip earlier but did not change elapsed time, because the current
block of the envelope query is the 102-byte BAM header (see "Evidence"). A
single pre-connect cannot remove the data handshake from all p first-window
requests; that would need p sockets and is not part of C-5.

### Liveness check

Before handing out a ready socket, the Serve layer polls it once for reading.
A pending read means it is usable. An EOF, an error or any byte (an HTTP/1.1
server never speaks first) closes it, and the request tries another eligible
socket or connects itself. Without this check, a server that closes an idle
connection that never carried a request would fail the first request as a
counted `TransportFailed`, because hyper treats the socket as new and
re-dispatches only on reused ones. The race where the FIN arrives after the
check and before the request is written remains (as for idle pooled sockets,
see "Failure semantics" above); it has no deterministic test.

### Lifetime and bounds

- **At most one pre-connect per htsget query**, started when the query enters
  the ticket phase, beside the ticket request. Its pending entry is
  registered before the ticket request is sent.
- **Skipped** when the entry received a data response within
  `pool_idle_timeout`: its pool probably still holds an idle socket.
- **Connect bound.** The handshake is bounded by `connect_timeout`. A failed or
  timed-out pre-connect stores nothing and ends.
- **Ready lifetime.** A ready, unclaimed socket is closed at the earliest of:
  `pool_idle_timeout` after it became ready; the accepted ticket having no
  first-window block that could use it (data on another origin, another
  address set, or credential headers); the first data block's response head
  being accepted; query end, cancellation or failure; `Client::close`.
  Dropping the pre-connect closes the socket without sending anything.
- **Live sockets per client ≤ 4·p + `max_queries`·p + pending background
  connects + `max_queries` pre-connects** (RFC 0008's bound plus one per
  query). A claimed pre-connected socket is one of the query's ≤ p busy data
  sockets and is pooled or closed under the existing idle bound afterwards.
  The capture client keeps no idle socket. With the defaults (p = 3,
  `max_queries` = 4): 28 plus background connects.
- **ACK flush cache (Linux).** Unchanged: an unclaimed pre-connected socket
  has served no response and has no descriptor entry; a claimed one is an
  ordinary busy or idle socket within the 32-entry bound.
- `Client::transport_stats()` adds `preconnects` (started),
  `preconnects_used` (taken by a data request) and `preconnects_closed`
  (rejected by the liveness check). Wasted pre-connects are
  `preconnects − preconnects_used − preconnects_closed`.

### Failure semantics

- A pre-connect never fails the query and never consumes a GeneWire retry.
  Its connect errors are dropped; the capture request's error is never
  reported.
- A data request that reserved a pending pre-connect waits at most until that
  pre-connect ends, which is bounded by the remaining `connect_timeout`. If it
  ends without a socket, the request connects itself under its own full
  `connect_timeout`, applied by the Serve layer (reqwest's connect timeout is
  not set on a Serve entry, so the wait does not shorten it). The worst case
  for that one request, with an address that accepts no connection at all, is
  therefore below twice `connect_timeout` before the same `DeadlineExceeded`
  it would get without C-5. Only the designated request (or, before
  designation, the first request) can wait.
- A socket closed by the server before it is claimed is skipped by the
  liveness check; the request connects as without C-5.

### Required phase-3 tests

Rust (`crates/genewire-core/tests/data_preconnect.rs`, `network.rs` unit tests,
`tests/transport_reuse.rs`):

- The data connection is accepted before the ticket is answered, receives its
  first byte after it, and its first request is the real data request; the
  query uses two connections; the control token appears only on the control
  socket.
- The largest block of the first window takes the pre-connected socket.
- No byte reaches the pre-connected socket before a data request; the capture
  connector never connects outside a pre-connect and never hands hyper a
  connection; the peer check applies to a pre-connected socket.
- A ticket pointing to another origin wastes the pre-connect, which closes
  without bytes; credentialed or non-allowlisted data blocks drop it.
- A refused pre-connect ends without a socket and does not affect the query;
  a pre-connected socket closed by the server is skipped without a retry.
- Disabled, sequential (p = 1), a failed admission and a closed transport
  start no connect; a warm data pool skips the pre-connect.
- Four concurrent queries over three rounds pre-connect at most once each,
  stay within the live-socket bound at the server, send only real requests
  and keep the control token on ticket requests; unused pre-connects close
  without bytes.
- Closing the client during a ticket ends the pre-connect; dropping the
  handle or cancelling the query closes an unclaimed socket; one waiter
  reserves a pending pre-connect while others connect at once; a dropped
  waiter releases its reservation; a designated pre-connect serves only its
  claimant.

### Evidence

Informal and diagnostic only, not an envelope cell, comparison or claim: one
macOS host, the debug pinned htsget-axum server behind the harness shaper,
100,000 records, each extension as built by `uv sync`, C-2 (88d612b) and C-5 alternated
over three rounds of four repeats per link (n = 12 each). Medians, with the
range:

| Link | C-2 elapsed | C-5 elapsed | C-2 first byte | C-5 first byte |
| --- | --- | --- | --- | --- |
| R20-100 | 257.5 ms (237.6–259.9) | 222.4 ms (220.9–228.0) | 104.8 ms | 118.1 ms |
| R80-25 | 1002.8 ms (997.3–1047.5) | 869.3 ms (852.2–882.2) | 347.5 ms | 392.5 ms |
| R200-100 | 1326.2 ms (1287.1–1337.9) | 1254.2 ms (1247.9–1305.4) | 814.3 ms | 814.7 ms |

The pre-connected socket's first request starts without a handshake wait on
every trial; the other first-window requests still wait one round trip. The
same probe with the socket given to whichever request asked first, which in
practice is the current (header) block, made the first byte 27–236 ms earlier
but elapsed 9–26 ms slower than C-2 (n = 12, same alternation); that variant
was not kept. These numbers do not reach the 20% rule and are not a result;
only the envelope run decides.

### Untested or not established

- No envelope run and no hosted CI run; no speed or efficiency claim.
- No TLS pre-connect test: the capture client shares the data entry's TLS
  configuration, but only plain-HTTP loopback is exercised.
- The Serve layer's own connect timeout after waiting for a pre-connect that
  never completes (a blackholed address) has no test.
- The FIN-after-liveness-check race has no deterministic test.
- The Linux ACK flush paths were not compiled on this macOS host; their call
  sites are unchanged.
- Ticket shapes other than the envelope's (data on another origin, many small
  blocks) are covered only by the loopback tests above.

### Acceptance

The D031 per-change envelope run decides C-5 against C-2 as the comparator,
under the 20% rule. Every cell is retained. If C-5 loses, the change is
reverted or `data_preconnect` defaults to off; a loss is recorded either way.

This RFC does not specify a new wire protocol, CRAM, beta or production behavior.
