# RFC 0004: bounded native transport reuse

State: Adopted for M12 evaluation, 2026-11-29. M11 wider-target qualification
has passed; no transport implementation changed at this adoption snapshot.
[The efficiency cycle](../project/EFFICIENCY-CYCLE.md) governs acceptance.
Phase A closed as a no-go; D030 M14 evaluates phase 2 independently of it.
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

This RFC does not specify a new wire protocol, CRAM, beta or production behavior.
