# M14 A3: stage trace of one product fetch job

> **Informal local diagnostic.** This is not a protocol cell, not a qualifying
> measurement and not a claim. No protocol bound it before the run, it ran on
> one shared laptop and it pairs nothing. Its only purpose is to show where the
> time in one end-to-end job goes, so that phases B and C of the
> [D031 amendment](../project/PERFORMANCE-CYCLE.md#d031-amendment--claim-targets-and-m14-execution)
> can be reordered from evidence.

## Method

`tools/trace_job.py` reuses the M11 harness. It uses the same seeded synthetic
fixtures and the same queries: 1% of a 100,000-record source, and 50% of a
1,000,000-record source. It also uses the same pinned htsget-rs server
(`2a91e661`, debug build as in CI) behind the existing metered loopback gateway
in the `fast` profile. The transport is plain HTTP on loopback, so no TLS is
involved. The product code is unchanged. All timing comes from outside the
product:

- **Job process.** The real CLI, `genewire fetch --config`, runs inside a
  wrapper, `tools/_trace_job_worker.py`, passed with `-c`. With `-c`, as with
  `python -m genewire`, `sys.path[0]` is the job's cwd. The wrapper records a
  timestamp as its first statement, then imports `genewire.cli`. It wraps call
  boundaries from outside: `load_job`, `_client_for`, `Client.open`/`close`,
  `Stream.read_chunk`, `analysis._supervise`, the decoder `Popen`, pipe
  reads and writes, and `os.link`.
- **Decoder child.** Only the launch command is rewritten, from
  `-m genewire._bam_native_consumer` to an equivalent `-c` wrapper. The wrapper
  imports the same module and calls its `main()` with the same argv and the
  same minimal environment. It then reports its own timestamps and
  `getrusage(RUSAGE_SELF)`.
- **Gateway.** A subclass of the harness `Meter` stamps each request's arrival,
  its upstream response headers and its first and last body bytes. A subclass
  of `ThreadingHTTPServer` counts accepted TCP connections.
- **Clock.** Every process reads `time.monotonic_ns()`. On macOS and Linux
  this clock is system-wide, so timestamps from different processes share one
  timeline. Elapsed time runs from just before the orchestrator's `Popen` to
  the `wait4` return.
- **Comparison processes.** These run in the same randomized rounds as the
  job:
  - *transport-only:* the same configuration, client and 64 KiB reads, with
    no decoder;
  - *decode-only:* the product decoder child on a saved copy of the same
    regional stream;
  - `python -c "import genewire._bam_native_consumer"`;
  - `python -c pass`.
- **Imports.** `-X importtime` attributes import cost.
- **Correctness.** Every job's output matched the expected full-record count
  and digest, checked outside the timed interval. Every decode-only output was
  byte-identical to the job's output.

Records contain only timestamps, byte counts and call counts. They contain no
URLs, configuration values, record names or sequences.

## Machine and identities

Apple M1 with 8 logical CPUs and 8 GiB of memory, running macOS 27.2.1 on
arm64 with CPython 3.14.6. The client is a release-profile `genewire` 0.3.0a1
wheel, built from source at `5d8a9f7`. It was installed in a fresh virtual
environment outside the checkout, together with pysam 0.24.1, which the CLI
only checks for. The host was shared with other running work. The one-minute
load average was 9.7 at the start of the reported run and 7.0 at its end.

The reported run had 9 measured rounds after 2 warmups per size, and 9
`-X importtime` runs. An earlier run with 7 rounds gave the same segment
shares, within about 1 percentage point. Its 1,000,000-record job median was
838 ms against 669 ms here. Treat absolute values as load-sensitive. The raw
JSON reports stay outside the repository.

## Critical-path segments

The segments are consecutive, so they sum to elapsed time. Each value is the
median of nine runs. The shares divide those medians by the median elapsed
time, so they need not sum to exactly 100%.

| Segment | What it spans | 100k ms | 100k share | 1M ms | 1M share |
| --- | --- | ---: | ---: | ---: | ---: |
| interpreter_start | spawn → first wrapper statement | 21.1 | 12.6% | 21.4 | 3.2% |
| import_genewire | `import genewire.cli` | 46.4 | 27.7% | 47.3 | 7.1% |
| cli_parser_version | parser build incl. eager `metadata.version()` | 7.8 | 4.7% | 7.9 | 1.2% |
| cli_parse_args | argparse | 0.6 | 0.3% | 0.6 | 0.1% |
| config_load | private config read/validate | 0.2 | 0.1% | 0.2 | 0.0% |
| client_setup | signals, pysam check, native client + runtime | 0.3 | 0.2% | 0.3 | 0.0% |
| open_stage_spawn | open, stage file, decoder `Popen` | 1.8 | 1.1% | 1.9 | 0.3% |
| streaming | decoder spawned → decoder input closed | 72.4 | 43.2% | 572.0 | 85.5% |
| decode_tail | input closed → native filter returned | 0.1 | 0.1% | 0.2 | 0.0% |
| child_teardown | filter returned → child stdout EOF | 7.5 | 4.5% | 7.4 | 1.1% |
| reap_wait | EOF → parent observes exit | 0.0 | 0.0% | 0.0 | 0.0% |
| commit_link | pump join, stream close, flush, atomic link | 0.7 | 0.4% | 0.9 | 0.1% |
| client_close | native client close | 0.1 | 0.1% | 0.1 | 0.0% |
| cli_exit | signal teardown, JSON report | 0.1 | 0.1% | 0.1 | 0.0% |
| interpreter_exit | CLI returned → process exit | 8.6 | 5.1% | 8.4 | 1.3% |
| **elapsed** | | **167.4** | | **668.8** | |

The client-tree CPU was 0.139 s at 100k and 0.676 s at 1M. The decoder child
alone used 0.043 s and 0.546 s.

## Inside the streaming segment

Fetch, decoder start-up and decode overlap here. The decoder is spawned before
the ticket request. Times are medians in ms after the decoder `Popen` returns.

| Event | 100k | 1M |
| --- | ---: | ---: |
| ticket request reaches gateway | 1.0 | 1.0 |
| first data byte leaves gateway | 4.0 | 5.1 |
| first chunk returned to the Python pump | 4.1 | 5.2 |
| decoder child interpreter running | 21.4 | 22.2 |
| decoder child imported, filter starts | 31.8 | 32.7 |
| first decoded output read | 34.5 | 33.4 |
| last data byte leaves gateway | 69.5 | 569.9 |
| decoder input closed | 72.4 | 572.0 |
| native filter wall (filter start → return) | 40.7 | 536.0 |

The first chunk arrives within about 5 ms, but the decoder cannot consume it
until about 32 ms. Until then the pipe and the one-slot queue apply
backpressure to the transfer. Decoder Python start-up therefore lies on the
critical path at both sizes.

## Comparison processes

| Process (median of 9) | 100k ms | 1M ms | CPU s 100k / 1M |
| --- | ---: | ---: | ---: |
| full product job | 167.4 | 668.8 | 0.139 / 0.676 |
| transport-only job (no decoder) | 84.7 | 99.0 | 0.075 / 0.090 |
| of which fetch, first read → transport complete | 10.4 | 22.9 | |
| decode-only child on the saved regional stream | 46.8 | 598.8 | 0.042 / 0.590 |
| `python -c "import genewire._bam_native_consumer"` | 37.4 | 37.6 | 0.033 / 0.033 |
| `python -c pass` | 24.3 | 24.7 | 0.020 / 0.020 |

Arithmetic on medians from separate runs, not paired:

- Native filter: decode-only minus the child import floor is about 9 ms at
  100k and about 561 ms at 1M.
- Job minus transport-only: about 83 ms at 100k and about 570 ms at 1M.

## Requests, connections and bytes

| | 100k | 1M |
| --- | ---: | ---: |
| requests (1 ticket + data) | 9 (1 + 8) | 8 (1 + 7) |
| TCP connections accepted | 9 | 8 |
| ticket body bytes | 934 | 833 |
| data body bytes | 1,821,954 | 22,223,552 |
| largest single data body | 570,152 | 20,296,298 (91%) |
| data bodies under 110 bytes | 2 | 2 |
| ticket service (arrival → last ticket byte) | 2.1 ms | 3.0 ms |
| data time to first byte at gateway | 0.6 ms | 0.7 ms |
| inter-request gaps, transport-only | 2.1 ms | 2.2 ms |
| inter-request gaps, product job | 59.8 ms | 119.1 ms |

Each request opens a new connection, because the client disables pooling. On
loopback without TLS, the total of all gaps between data requests is about
2 ms when nothing applies backpressure. In the product job, the requests are
issued only as the decoder drains the previous body, so the gaps stretch.

## Import cost (`-X importtime`, median of 9)

`import genewire.cli` takes 46.1 ms cumulative (3.4 ms self). Its direct
imports:

| Module | Cumulative ms |
| --- | ---: |
| `importlib.metadata`, used only to build `--version` | 11.4 |
| `genewire`: `dataclasses`/`inspect`, `_native`, `_cancellation` | 10.3 |
| `genewire.analysis`: `subprocess`, `selectors`, `tempfile`, `queue` | 9.4 |
| `genewire.jobs`, including `genewire.recovery` and `hashlib` | 9.1 |
| `ipaddress`, `argparse`, `contextlib`, `signal` | 0.8 / 0.8 / 0.4 / 0.3 |

The decoder child's `import genewire._bam_native_consumer` takes 11.4 ms,
almost all in the `genewire` package import. The tool adds its own overhead
to these values, so read them as relative weights.

## Which stages dominate

- **100,000 records: start-up and exit.** In the job process, interpreter
  start, import, the eager version lookup and interpreter exit take about
  84 ms, or 50% of elapsed. The decoder child takes about 32 ms to become ready
  and about 7.5 ms to tear down, and that time lies on the critical path.
  Native decode, about 9 ms, and the whole loopback fetch, about 10 ms, are
  small. About 30 ms of the streaming segment after the decoder is ready is
  explained neither by decode nor by fetch. In the gateway this shows up as
  inter-request gaps of 60 ms instead of 2 ms. It is a residual relay and
  backpressure cost, and its cause is not yet established.
- **1,000,000 records: the native filter.** The streaming segment is 85.5% of
  elapsed and tracks the native filter wall almost exactly, 536–561 ms. The
  loopback transfer alone takes about 23 ms. The job is decoder-bound: the
  fetch is stretched by backpressure, and fetch and decode already overlap.
  All segments outside streaming together take about 97 ms, or 14%.

D031 says to replan if A3 shows a dominant cost outside the B/C list, and names
Python client start-up in 100,000-record cells as an example. That condition
holds for the 100,000-record cells: the job process's own start-up, import and
exit come to about half of elapsed. B3, direct native launch, addresses only
the decoder child.

## Implications for ordering B and C (input, not a decision)

Ranked by locally observed headroom. The savings are upper bounds read from
this trace, not predictions:

1. **BGZF block pass-through (B1), then bounded parallel compression (B2).**
   At 1M the native filter is about 84% of elapsed. Pass-through can only
   remove the re-compression part, and A2's stage counters must give that
   share before B1 is sized.
2. **Direct native decoder launch (B3).** It removes the child's Python start,
   import and teardown, about 32 + 7.5 ms. This time is on the critical path,
   because data waits for the child. It is up to about 24% at 100k and about
   6% at 1M.
3. **Python client start-up reduction.** This is outside the current B/C list.
   Candidates:
   - Import `importlib.metadata` lazily and compute `--version` only when it
     is asked for: about 11 + 8 ms.
   - Avoid importing `jobs`/`recovery` for `fetch`: about 9 ms.

   The interpreter floor, about 24 ms with `-c pass`, cannot be removed in a
   Python CLI. Achievable savings are perhaps 20–30 ms, or 12–18% at 100k.
4. **Fetch/decode relay (overlap).** Overlap already exists. The open item is
   the roughly 30 ms residual at 100k after the decoder is ready. Candidates
   are the Python pump with its one-slot queue, the 1 ms idle sleep in
   `_supervise`, and fresh connections opened behind backpressure. Each needs
   its own check. At 1M the residual is within noise.
5. **Connection reuse (C, RFC 0004 phase 2).** There are 8–9 connections per
   job, but without TLS on loopback all setup gaps total about 2–3 ms (under
   2%). Under real RTT and TLS, the cost scales with connections × handshake
   round trips. Only the A4 proxy can size it.
6. **Bounded parallel ranges.** On loopback the fetch is 10–23 ms and the 1M
   job is decoder-bound. One data body carries 91% of the 1M bytes, so
   parallelism across URLs alone gains little. Revisit under A4
   bandwidth-delay profiles.
7. **Request coalescing.** There are few requests and two tiny bodies, and
   per-request cost on loopback is under 1 ms. D031 keeps coalescing only if
   A3 shows request cost, and it does not show one locally. Under RTT, two
   fewer round trips may matter; A4 decides.

## Attribution limits

- One shared host, informal, not paired. No population inference, no CI and no
  Linux observation.
- The wrappers add a small cost. The worker source is compiled from `-c`, and
  the child writes a side file before it exits; both fall into
  `interpreter_start` and `child_teardown`. Wrapped calls add microseconds each.
- `-X importtime` inflates import costs. The import segment in the job trace,
  about 46 ms, is the direct measurement.
- Gateway timestamps are taken at the Python proxy, not at htsget-rs or the
  client socket. The client's connect, TCP setup and request send are merged
  into the ticket-issue and inter-request gaps. The debug-build server and the
  Python gateway are inside the transfer times, as in the M11 harness.
- Loopback HTTP has no TLS, so this trace says nothing about TLS setup cost.
- One decoder thread only, as in the efficiency protocol. The native filter's
  multi-thread mode is not exercised here.
- The causes of the 100k relay residual and of process-exit time were not
  isolated.

## Reproduce

This command ran for this report. Build htsget-axum as in the CI step
"Build pinned independent local server", but under `$TMPDIR`, and install the
wheel in a separate environment:

```bash
.venv/bin/python tools/trace_job.py --server "$TMPDIR/.../htsget-build/debug/htsget-axum" \
  --client-python "$TMPDIR/.../env/bin/python" --report "$TMPDIR/trace.json" \
  --repetitions 9 --warmups 2 --importtime-runs 9
```
