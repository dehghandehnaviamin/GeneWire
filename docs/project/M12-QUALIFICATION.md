# M12 bounded native transport evaluation

State: in progress, 2026-11-29. M11's complete measurement gate has passed.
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
