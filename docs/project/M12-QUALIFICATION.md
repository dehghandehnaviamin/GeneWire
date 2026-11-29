# M12 bounded native transport evaluation

State: closed as a phase-A no-go, 2026-11-29; see the final section. D030 reopens
RFC 0004 phase 2 on its own merits under M14.
[RFC 0004](../rfcs/0004-bounded-native-transport-reuse.md) defines separate
client-configuration and socket-reuse evaluations. Public 0.2 bytes stay frozen.
No product optimization, paired benefit, or M12 exit is established yet.

## Frozen public native-range baseline

[Complete local evidence](evidence/2026-11-29-native-transport-baseline/summary.json)
passes all 108 opaque-byte trials: 90 measured/18 warmups, nine profile/range
cells. The exact protocol and complete 84-input measurement source are archived
and re-extracted/hash-verified. A fresh 170-test Python/native suite passes with
zero skips/ResourceWarnings and unchanged source across execution.

The exact qualified public macOS 0.2 wheel consumes the same seeded
7,843,869-byte original source. Complete SHA, exact response/byte/request counts,
cleanup, native payload and both output-copy counters pass every trial. The
server supports real HTTP/1.1 keepalive, verified independently by HTTP and strict
CA/IP-validated TLS controls. Public 0.2 creates a fresh connection per range.

| Profile | Range size | Median seconds | Median client CPU seconds | Median sampled tree MiB | Requests / TCP connections |
| --- | --- | --- | --- | --- | --- |
| HTTP close | 64 KiB | 0.1735 | 0.0693 | 23.81 | 120 / 120 |
| HTTP close | 4 MiB | 0.0645 | 0.0507 | 25.13 | 2 / 2 |
| HTTP close | whole | 0.0587 | 0.0474 | 24.71 | 1 / 1 |
| HTTP keepalive | 64 KiB | 0.1707 | 0.0695 | 23.75 | 120 / 120 |
| HTTP keepalive | 4 MiB | 0.0575 | 0.0475 | 24.66 | 2 / 2 |
| HTTP keepalive | whole | 0.0535 | 0.0467 | 25.44 | 1 / 1 |
| TLS 1.3 keepalive | 64 KiB | 0.5903 | 0.1426 | 31.63 | 120 / 120 |
| TLS 1.3 keepalive | 4 MiB | 0.0954 | 0.0797 | 33.27 | 2 / 2 |
| TLS 1.3 keepalive | whole | 0.0877 | 0.0786 | 33.26 | 1 / 1 |

This is baseline attribution on a shared local host, including process/import,
Python SHA/iteration and Client construction/close. It excludes BAM decode,
source cache and output files. Controlled loopback uses TCP_NODELAY and TLS 1.3
without resumption tickets. Kernel RSS is diagnostic only. Child exit closing
sockets does not prove explicit Client.close releases a future connection pool.
No paired candidate or end-to-end/WAN benefit follows from these observations.

## Next gate

Evaluate a four-origin owner-local client-configuration cache with idle pooling
still zero. Keep every-hop admission, IP/peer/TLS/credential policy and exact
range truth. Test owner close, cache churn and active-query ownership; then build
fresh exact artifacts and run the complete paired component matrix. Socket reuse
is a later, separately measured change after configuration reuse qualification.

## Phase-A configuration-cache no-go

An owner-local four-origin LRU configuration cache, with idle pooling still zero,
was implemented and subjected to cache-churn, concurrent admission, final-close,
actual socket, full Python/native and recovery failure checks. Its source-derived
candidate wheel passed all three installed workflows. The source-bound package,
checks and complete paired observations are retained in
[the no-go archive](evidence/2026-11-29-m12-config-no-go/summary.json).

The paired exact-artifact matrix has 216 successful trials: nine profile/range
cells, ten measured rounds and two warmups for each public 0.2/candidate order.
No elapsed, CPU or sampled-RSS cell meets the predeclared 20% paired effect rule.
The strongest elapsed indication, TLS/64 KiB, is 0.879 with a 0.849–0.935
descriptive interval, so it is still insufficient. HTTP/64 KiB is 0.960 and
the remaining elapsed ratios span 0.983–1.032. The cache implementation and its
tests are therefore reverted; do not advance to socket reuse from this result.

The exact reconstructed candidate source (all 85 protected inputs matched its
archive) passed [run 46270595522](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46270595522)
on Linux and macOS. Both jobs passed; the four downloaded artifact ZIP SHA-256
values matched GitHub's published digests. The macOS capacity notice is a queue
annotation, not a test failure. This completes the phase-A no-go qualification:
leave the implementation reverted and do not evaluate socket pooling from it.

The retained measurement tool records simultaneous active fixture sockets as
well as accepted connections, requests and post-child socket state. It does not
turn child exit into Client.close proof. M12 is closed as a no-go; M13 remains
unstarted.
