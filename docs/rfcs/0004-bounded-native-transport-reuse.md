# RFC 0004: bounded native transport reuse

State: Adopted for M12 evaluation, 2026-11-29. M11 wider-target qualification
has passed; no transport implementation changed at this adoption snapshot.
[The efficiency cycle](../project/EFFICIENCY-CYCLE.md) governs acceptance.
Phase A closed as a no-go; D030 M14 evaluates phase 2 independently of it.
Phase 2 is specified below for M14 C-1 (2026-12-21) before its implementation;
it is accepted or rejected only by the D031 per-change envelope gate. Amended
2026-12-21 after the first C-1 envelope run: a delayed-ACK stall on reused
sockets, a Linux client fix and a harness ACK correction (see "Delayed-ACK stall
on reused sockets").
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
link: 339 against 169 ms at 100,000 records (ratio 1.98) and 460 against 331 ms
at 1,000,000 (1.35), with 2 instead of 9 connections. The extra time came in
multiples of about 40 ms and varied between rounds. The shaped links gained
(R80-25 and R200-100), R20-100 gained less than seven saved handshakes predict,
and the same run on macOS-latest showed no loss (L0 ratios 0.81 and 0.90).

**Mechanism.** A server that writes the response head and the body in separate
sends without `TCP_NODELAY` holds a body shorter than one MSS (about 64 KiB on
loopback, about 1.4 KB on a typical path) under Nagle's algorithm until the head
is acknowledged. A Linux socket that sends a request soon after receiving data
enters delayed-ACK ("pingpong") mode, so on a reused socket that ACK waits for
the delayed-ACK timer, about 40 ms. A fresh socket starts in quick-ACK mode and
does not wait, which is why the previous candidate never paid it. On a Linux 7.0
kernel (local container, `tools/diagnose_ack_stall.py`) each small response on
a reused socket took about 42 ms; with a fresh socket, a client that sets
`TCP_QUICKACK` after the head, or a server with `TCP_NODELAY` (mechanism check
only), it took 0.1 to 0.4 ms. macOS showed no such wait in any variant.

**Which hop.** In the envelope every link, L0 included, runs through
`tools/_link_shaper.py`. The client's socket ends at the shaper; the shaper's
upstream socket, reused one to one with the client's connection, receives from
the metering gateway in `tools/_competitive_support.py`. The gateway
(`BaseHTTPRequestHandler`, Nagle on) sends the head with `end_headers()` and
the body in 64 KiB writes; its own upstream to htsget-axum is a fresh
connection per request. The delayed ACK in the CI run was therefore the
shaper's, not the client's: through the unmodified shaper a client that sets
`TCP_QUICKACK` still waited about 43 ms per small response. The cost is still a
product cost. The pinned htsget-axum data server (`axum::serve`, no
`TCP_NODELAY`; `ServeDir` reads the file asynchronously) sent the head in a
segment of its own in every probe, for 28-byte to 250,000-byte ranges, so a
Linux client reusing a socket to it directly meets the same wait. Real servers
are not required to set `TCP_NODELAY`; the client does not depend on it.

**Product fix (Linux).** After the head of every admitted response arrives and
the peer check passes, the transport sets `TCP_QUICKACK` on that response's
socket. That sends the scheduled ACK at once, and the server releases the held
body. The option is not sticky (the next request re-enters pingpong mode), so it
is set per response. reqwest 0.13 exposes neither the socket nor a connector
stream hook: `connector_layer` must return reqwest's opaque `Conn`. The socket
is therefore found by the connection's local and peer addresses (hyper-util
`HttpInfo`) among this process's descriptors (`/proc/self/fd`), validated with
`getsockname` and `getpeername` before every use, and cached per owner (at most
16 entries, oldest evicted). Each response costs three system calls; a new
connection adds one descriptor scan. The descriptor is used only as an
integer: if its connection closes and the number is reused, validation or the
option fails, or at worst another TCP socket sends an ACK early. Nothing is
read, written or closed, and a response without connection information or an
undiscoverable socket is served unchanged. Validation, peer checks, the
credential separation and every bound above are unchanged. macOS has no
`TCP_QUICKACK` and showed no wait, so other platforms do nothing.
`TransportStats::ack_flushes` counts flushed responses. Replacing reqwest's
connector with an owned hyper-util connector would allow a stream wrapper
instead; that is a larger transport change and is not part of this fix.

**Harness correction (Linux shaper ACK relay).** Because the shaper terminates
TCP, the server's Nagle hold ended when the shaper's kernel ACKed: at once on a
fresh connection, after about 40 ms on a reused one, whatever the client did.
Where `TCP_QUICKACK` exists, the shaper now puts its upstream socket in
delayed-ACK mode after every forwarded client write and, once the
server-to-client queue has drained and the client has acknowledged every
forwarded byte (`SIOCOUTQ` zero), flushes its pending ACK to the server. The
server therefore waits on each client's own ACK timing, for every client and
connection alike; reports record it as `ack_relay` in the link profile and
`relayed_acks` in the link snapshot. In the container the relay reproduced the
direct-path behaviour on L0: about 41 ms per small response for a client with
default ACKs, 0.8 ms for a client that sets `TCP_QUICKACK`, 1.2 ms for fresh
connections. It also changes shaped links for fresh connections: a small split
response now waits for the client's ACK of its head after the forwarding half
RTT (R20-100: about 45 to 56 ms per 28-byte request). A real path charges a full
RTT for that wait, so the harness still undercharges it. Limits: the client's
ACK reaches the server without the return half RTT; the shaper's kernel still
ACKs on its own timer, so a client that delays longer is not charged the rest;
bulk data (more than one MSS) is ACKed by the kernel. macOS keeps kernel ACK
timing. The gateway's write pattern and the servers' Nagle setting are not
changed: adding `TCP_NODELAY` to a test server would hide a real cost.

**Evidence status.** The Linux mechanism, the relay and the client option were
reproduced with Python sockets on a local Linux 7.0 container. The native
client's flush was compiled and exercised on macOS only through a stand-in
option; its Linux behaviour is confirmed only by Linux CI: the regular checks
(`every_response_on_a_reused_socket_flushes_its_delayed_ack`, the
`ack_flushes` assertions in `tests/transport_reuse.rs`) and the manual
`.github/workflows/ack-diagnostic.yml`, which runs the paired native diagnostic
(`diagnostic_reused_socket_delayed_ack_stall`) and the socket-level variants
including the pinned server. Neither change is accepted until a new per-change
envelope run, under a protocol that declares the relay, is evaluated.

Additional tests: the descriptor lookup finds exactly one connection's socket
and rejects closed or unrelated descriptors; every response on a reused socket
is flushed (Linux); a stale cached descriptor is replaced, the cache stays
within its bound, and a response without connection information is served
unchanged; the relay flushes only after the client has acknowledged, never with
server bytes queued, stops on close, error or its one-second bound, and a
failed ACK hold never aborts a connection.

### Acceptance

Phase 2 is judged by the D031 per-change C2 envelope run, which adds the
previous accepted candidate as a sixth client, under the 20% rule. Retain every
cell; a loss is recorded and the change reverted.

This RFC does not specify a new wire protocol, CRAM, beta or production behavior.
