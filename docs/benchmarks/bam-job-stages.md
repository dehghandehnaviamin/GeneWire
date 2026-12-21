# M14 stage traces of one product fetch job

> **Informal local diagnostic.** This is not a protocol cell, not a qualifying
> measurement and not a claim. No protocol bound it before the run, it ran on
> one shared laptop and it pairs nothing. Its only purpose is to show where the
> time in one end-to-end job goes, so that phases B and C of the
> [D031 amendment](../project/PERFORMANCE-CYCLE.md#d031-amendment--claim-targets-and-m14-execution)
> can be reordered from evidence.

This page holds two traces. The [current-main trace](#current-main-trace-2026-12-21)
was taken on 2026-12-21. The [A3 trace](#a3-trace-2026-12-20-predates-b1-b3-c-1-c-2-and-b6)
is the original one. It predates B1, B3, C-1, C-2 and the B6 lazy version
lookup, and it is kept unchanged below.

## Current-main trace (2026-12-21)

Source commit `d11ff3d`. Since A3, main has gained these changes:

- B1: verbatim copy of eligible BGZF blocks ([RFC 0007](../rfcs/0007-bgzf-block-pass-through.md)).
- B3: the supervisor launches the packaged `genewire-bam-filter` executable
  directly. No Python decoder child runs, and `genewire._bam_native_consumer`
  no longer exists.
- C-1: one idle keep-alive socket per cached origin.
- C-2: up to three parallel data ranges per query
  ([RFC 0008](../rfcs/0008-bounded-parallel-ranges.md)).
- B6, first step: `--version` metadata is resolved only when it is asked for.

### Method changes from A3

The fixtures, queries, pinned server, `fast` gateway profile, clock and
correctness checks are the same as in A3 (see [Method](#method) below).
`tools/trace_job.py` and `tools/_trace_job_worker.py` changed as follows:

- **Decoder child.** The native executable runs unmodified, with its product
  argv and minimal environment. It is timed only from the supervisor's side:
  - `Popen` start and return;
  - the first and last byte written to its stdin, and when stdin is closed;
  - the first and last byte read from its stdout, and stdout and stderr EOF;
  - the reap, with `wait4` rusage. A `Popen` subclass reaps with `os.wait4`
    in place of `os.waitpid` and keeps the product's `poll`/`wait` semantics.

  Without child-internal stamps, decoder start-up and filtering cannot be
  separated. Output EOF stands in for the child's exit.
- **Segments.** `cli_parser_version` is gone, because nothing looks up
  metadata on the fetch path. `cli_parser_build` now ends at `parse_args`.
  `trace_install` is the tool's own wrapping (about 0.1 ms). `decode_tail`
  and `child_teardown` are replaced by two segments:
  - `decode_drain`: input closed → output EOF;
  - `child_reap`: from output EOF until stderr EOF and the reap have both
    been observed.
- **Relay counters.** The supervisor's queue, event, selector and pipe calls
  are wrapped from outside to count:
  - time the input pump spends blocked in `read_chunk`, which is network-side;
  - time the pump spends handing chunks to the one-slot queue;
  - the supervisor's 1 ms idle sleeps;
  - time in `select`;
  - writes, partial writes and would-block writes to the decoder stdin.
- **Gateway.** Each request is tagged as ticket or data from its path. It also
  carries the number of the accepted connection that served it. Reported per
  job: connections accepted, requests per connection, peak concurrent data
  requests, time with two or more data requests active, and idle gaps with
  none active. For sequential requests, the idle-gap figure equals A3's
  inter-request gaps.
- **Comparison processes:**
  - transport-only (unchanged);
  - decode-only: the packaged native decoder on a saved copy of the regional
    stream;
  - the native decoder on empty input, which fails closed and so bounds exec,
    start-up and exit;
  - `python -c "import genewire.cli"`;
  - `python -c pass`.
- **Imports.** `-X importtime` breaks down `import genewire.cli` only; the
  decoder module is gone.

### Machine and identities

The machine is the same as in A3: Apple M1 with 8 logical CPUs and 8 GiB of
memory, running macOS 27.2.1 on arm64 with CPython 3.14.6 (Homebrew). The
client is a release-profile `genewire` 0.3.0a1 wheel, built from this worktree
at `d11ff3d`. It was installed with pysam 0.24.1 in a fresh virtual
environment outside the checkout. The decoder SHA-256 is `995b4a97…bf82`. The
server is the same pinned htsget-rs debug build (`2a91e661`). The one-minute
load average was 2.5 at the start and 3.6 at the end. A3 ran at 9.7 and 7.0.

The reported run had 9 measured rounds after 2 warmups per size, and 9
`-X importtime` runs. An earlier run the same hour used a draft of the tool
that could miss the child reap. Its job medians were 98.7 ms at 100,000
records and 208.5 ms at 1,000,000. Every job's output matched the expected
records and digest, and every decode-only output was byte-identical to the
job's. No job wrote to stderr. The raw JSON reports stay outside the
repository.

### Critical-path segments

The segments are consecutive, so they sum to elapsed time. Each value is the
median of nine runs.

| Segment | What it spans | 100k ms | 100k share | 1M ms | 1M share |
| --- | --- | ---: | ---: | ---: | ---: |
| interpreter_start | spawn → first wrapper statement | 23.0 | 22.8% | 22.6 | 10.9% |
| import_genewire | `import genewire.cli` | 44.3 | 43.9% | 43.7 | 21.1% |
| trace_install | tool wrapping (overhead) | 0.1 | 0.1% | 0.1 | 0.0% |
| cli_parser_build | parser and subparsers | 4.9 | 4.9% | 4.9 | 2.4% |
| cli_parse_args | argparse | 0.1 | 0.1% | 0.1 | 0.0% |
| config_load | private config read/validate | 0.3 | 0.3% | 0.2 | 0.1% |
| client_setup | signals, pysam check, native client | 0.3 | 0.3% | 0.3 | 0.2% |
| stream_open | `Client.open` (no network) | 0.0 | 0.0% | 0.0 | 0.0% |
| stage_spawn | stage file, decoder `Popen` | 2.2 | 2.2% | 2.1 | 1.0% |
| streaming | `Popen` returned → decoder input closed | 17.5 | 17.4% | 121.6 | 58.6% |
| decode_drain | input closed → output EOF | 0.5 | 0.4% | 0.6 | 0.3% |
| child_reap | output EOF → stderr EOF and reap seen | 0.0 | 0.0% | 0.0 | 0.0% |
| commit_link | pump join, stream close, flush, atomic link | 0.7 | 0.7% | 1.2 | 0.6% |
| client_close | native client close | 0.1 | 0.1% | 0.1 | 0.1% |
| cli_exit | signal teardown, JSON report | 0.1 | 0.1% | 0.2 | 0.1% |
| interpreter_exit | CLI returned → process exit | 7.4 | 7.3% | 8.1 | 3.9% |
| **elapsed** | | **100.9** | | **207.4** | |

The client-tree CPU was 0.098 s at 100k and 0.242 s at 1M. The decoder child
alone used 0.011 s and 0.108 s, with a peak RSS of about 2.4 and 2.5 MiB.

### Inside the streaming segment

The ticket request reaches the gateway after the pump's first read call, so
the fetch starts after the decoder is spawned. Times are medians in ms after the decoder `Popen` returns, which took
1.8 ms at 100k and 1.7 ms at 1M.

| Event | 100k | 1M |
| --- | ---: | ---: |
| ticket request reaches gateway | 1.0 | 1.0 |
| first data request reaches gateway | 3.7 | 4.6 |
| first data byte leaves gateway | 4.8 | 5.7 |
| first chunk returned to the Python pump | 4.9 | 5.9 |
| first byte written to decoder stdin | 5.2 | 6.5 |
| first decoded output read | 10.2 | 8.3 |
| last data byte leaves gateway | 13.1 | 113.2 |
| transport complete (empty read) | 16.0 | 121.2 |
| decoder input closed | 17.5 | 121.6 |
| decoder output EOF and reap | 18.0 | 122.5 |

The supervisor-side relay counters are medians per job:

| Counter | 100k | 1M |
| --- | ---: | ---: |
| pump blocked in `read_chunk` (reads) | 5.3 ms (34) | 9.4 ms (376) |
| pump blocked handing chunks to the one-slot queue | 10.7 ms | 110.4 ms |
| supervisor 1 ms idle sleeps (queue empty, pipe writable) | 6, 7.6 ms | 8, 10.1 ms |
| supervisor time in `select` (calls) | 7.4 ms (171) | 78.6 ms (2,082) |
| writes to decoder stdin: total / partial / would-block | 163 / 131 / 0 | 1,974 / 1,598 / 0 |

Fetch and decode overlap. Decoded output appears before the last data byte
leaves the gateway at both sizes.

### Comparison processes

| Process (median of 9) | 100k ms | 1M ms | CPU s 100k / 1M |
| --- | ---: | ---: | ---: |
| full product job | 100.9 | 207.4 | 0.098 / 0.242 |
| transport-only job (no decoder) | 82.3 | 94.3 | 0.075 / 0.087 |
| of which fetch, open → transport complete | 7.9 | 20.2 | |
| decode-only native decoder on the saved regional stream | 12.3 | 145.4 | 0.011 / 0.129 |
| native decoder on empty input (fails closed) | 3.8 | 4.0 | 0.002 / 0.002 |
| `python -c "import genewire.cli"` | 72.9 | 73.7 | 0.069 / 0.069 |
| `python -c pass` | 23.6 | 24.1 | 0.021 / 0.021 |

Arithmetic on medians from separate runs, not paired:

- Native decode: decode-only minus the empty-input floor is about 8.5 ms at
  100k. At 1M it is about 141 ms, which is more than the job's whole
  streaming segment of 121.6 ms. There, decode-only reads a regular file
  instead of a pipe, and it used more CPU than the in-job child (0.129 s
  against 0.108 s). So it is not a clean decode estimate at 1M, and the cause
  was not isolated.
- `import genewire.cli` over the bare interpreter: about 49 ms at both sizes.
- Job minus transport-only: about 19 ms at 100k and about 113 ms at 1M.

samtools was not run in this trace. No pinned samtools binary was available
on this machine, and the trace tool has never run one. For context only, from
a different setup: in the C-2 envelope run
([result](bam-envelope-c2-results.md), hosted runners, L0 loopback link), the
product job's median was 1.79× samtools htsget at 100,000 records on macOS
and 1.61× on ubuntu. At 1,000,000 records it was 0.34× and 0.25×.

### Requests, connections and bytes

| | 100k | 1M |
| --- | ---: | ---: |
| requests (1 ticket + data) | 9 (1 + 8) | 8 (1 + 7) |
| TCP connections accepted per job | 4 | 4 |
| connections carrying data | 3, each reused 1–4 times | 3, each reused 1–4 times |
| peak concurrent data requests | 3 | 3 |
| ticket body bytes | 934 | 833 |
| data body bytes | 1,821,954 | 22,223,552 |
| largest single data body | 570,152 | 20,296,298 (91%) |
| data bodies under 110 bytes | 2 | 2 |
| ticket service (arrival → last ticket byte) | 2.1 ms | 2.9 ms |
| data time to first byte at gateway | 1.0 ms | 1.0 ms |
| time with ≥2 data requests active, product job | 2.5 ms | 4.1 ms |
| idle gaps with no data request active, transport-only | 0.0 ms | 0.3 ms |
| idle gaps with no data request active, product job | 4.1 ms | 15.6 ms |

In every measured job and transport-only run, the ticket's connection carried
only the ticket. Data used three further connections. The counts were the same
in all nine jobs at each size. The gateway still opens a fresh upstream
connection to htsget-rs for every request, as in the M11 harness, so these
counts describe the client side only.

### Import cost (`-X importtime`, median of 9)

`import genewire.cli` takes 44.0 ms cumulative (3.5 ms self). Its direct
imports:

| Module | Cumulative ms |
| --- | ---: |
| `genewire.analysis`: `tempfile` 5.8, `subprocess` 1.7, `queue` 1.0, `selectors` 0.9 | 12.2 |
| `genewire`: `dataclasses` (with `inspect`) 4.5, `_native` 1.5, `typing` 1.4, `_cancellation` 0.9 | 12.1 |
| `genewire.jobs`, including `genewire.recovery` 7.6 | 9.2 |
| `pathlib` | 2.4 |
| `json` | 1.4 |
| `argparse`, `ipaddress`, `contextlib`, `signal` | 0.8 / 0.7 / 0.4 / 0.3 |

By self time, the largest modules are `genewire.recovery` (3.7 ms),
`genewire` (3.6), `genewire.cli` (3.5), `_hashlib` (3.1),
`genewire.analysis` (2.3) and `genewire.jobs` (1.6).

Single-sample trees give more detail. Most of `tempfile` is `shutil` with its
`bz2`, `lzma` and `zstd` modules, about 4.4 ms. Most of `genewire.recovery`'s
imports are `hashlib`, about 4.2 ms. DECISIONS records that `recovery` is still
needed on the fetch path for configuration validation. The interpreter floor
includes Homebrew CPython's `sitecustomize`, about 4.5 ms under
`-X importtime`. The tool adds its own overhead to all of these values, so
read them as relative weights.

### Where the time goes

- **100,000 records: client start-up, import and exit.** In the job process,
  interpreter start, `import genewire.cli`, parser build and interpreter exit
  take 79.6 ms, or 79% of elapsed. The bare interpreter (`-c pass`) accounts
  for 23.6 ms of that. `import genewire.cli` adds about 49 ms over that floor
  as a separate process. The parser build adds 4.9 ms, and exit is about 7 ms
  above the floor's exit.

  Everything from config load to decoder reap takes about 21 ms. The native
  decoder is no longer a start-up cost on the critical path: its `Popen`
  takes 1.8 ms, and the drain and reap 0.5 ms. In A3 the Python child took
  about 32 ms to become ready and 7.5 ms to tear down.
- **The 100k relay residual is now small.** Streaming takes 17.5 ms. The
  fetch alone takes 7.9 ms in transport-only runs, and native decode is about
  8.5 ms. In the job, the pump's fetch window (first read → transport
  complete) is about 15.8 ms, roughly 8 ms longer than transport-only. Idle
  gaps between data requests are 4.1 ms, against 0.0 ms without a decoder.
  The ceiling for removing relay and backpressure cost at 100k is therefore
  about 9 ms: streaming minus the larger of fetch and decode. In A3 the
  unexplained residual was about 30 ms.

  The counters show six 1 ms supervisor idle sleeps per job, totalling
  7.6 ms, and 10.7 ms of pump time spent handing chunks to the one-slot
  queue. Which of these, if any, lies on the critical path was not isolated.
- **1,000,000 records: the decoder.** Streaming is 58.6% of elapsed. The
  decoder child used 0.108 s of CPU in a 121.6 ms segment. The pump spent
  110 ms blocked handing chunks to the queue, and the loopback fetch alone
  takes about 20 ms. The job is decoder-bound, and backpressure stretches the
  fetch (15.6 ms idle gaps). Streaming minus child CPU, about 14 ms, is a
  rough upper bound on relay overhead at this size. Start-up, import,
  parser build and exit take 79.3 ms, or 38%.

Compared with A3, the job medians are 100.9 ms against 167.4 ms at 100k, and
207.4 ms against 668.8 ms at 1M. The two runs differ in host load and in five
product changes. They are not paired, and this trace does not divide the
difference among those changes.

**Input for choosing the next M14 speed item (not a decision).** At
100,000 records the start-up, import and exit cost above the interpreter
floor that B6 targets is about 49–56 ms. That is roughly five to six times the
remaining C-3 ceiling of about 9 ms. How much of the import cost can be
removed without changing behavior was not measured. At 1,000,000 records
neither item is the largest cost. Decoding is (B2, deferred).

### Limits of this trace

- One laptop, informal and not paired, with no CI and no Linux observation.
  The host was shared, though less loaded than for A3.
- The debug-build server and the Python gateway are inside the transfer
  times, as in the M11 harness. Gateway timestamps are taken at the proxy,
  not at the client socket.
- Loopback HTTP has no TLS and no added RTT. C-1 and C-2 matter under RTT,
  and this trace does not measure that. The envelope runs do.
- The decoder child is not instrumented. Exec, start-up and decode inside it
  cannot be separated, and output EOF stands in for its exit.
- The tool adds a small cost: the `-c` worker compile in `interpreter_start`,
  `trace_install`, and counters around every queue `put`, `select` and pipe
  write. There are about 2,000 such calls per job at 1M, all inside
  `streaming`.
- `-X importtime` inflates import costs. The `import_genewire` segment, about
  44 ms, is the direct measurement.
- At 1M the decode-only comparison process is inconsistent with the in-job
  decoder, as noted above.
- samtools was not measured here.
- The causes of the remaining relay time and of the process-exit time were
  not isolated.

### Reproduce

Build htsget-axum as in the CI step "Build pinned independent local server",
but under `$TMPDIR`. Build the wheel from the checkout with the in-tree
backend, then install it with pysam in a separate environment:

```bash
MATURIN_PEP517_ARGS="--locked --offline --target-dir $TMPDIR/.../target --compatibility" \
  PATH="$PWD/.venv/bin:$PATH" uv build --wheel --no-build-isolation --offline \
  --python .venv/bin/python --out-dir "$TMPDIR/.../dist" .
uv venv --python .venv/bin/python "$TMPDIR/.../env"
uv pip install --python "$TMPDIR/.../env/bin/python" "$TMPDIR"/.../dist/genewire-*.whl pysam==0.24.1
.venv/bin/python tools/trace_job.py --server "$TMPDIR/.../htsget-build/debug/htsget-axum" \
  --client-python "$TMPDIR/.../env/bin/python" --report "$TMPDIR/trace.json" \
  --repetitions 9 --warmups 2 --importtime-runs 9
```

## A3 trace (2026-12-20; predates B1, B3, C-1, C-2 and B6)

This is the original A3 report, unchanged except for heading levels. It used
the tool as of `b013b50` with a wheel built at `5d8a9f7`. At that point the
decoder child was the Python module `genewire._bam_native_consumer`, every
request opened a new connection, data ranges were fetched one after another,
and `--version` metadata was looked up eagerly. The current tool cannot
reproduce this run: check out `b013b50` to do so.

### Method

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

### Machine and identities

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

### Critical-path segments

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

### Inside the streaming segment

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

### Comparison processes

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

### Requests, connections and bytes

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

### Import cost (`-X importtime`, median of 9)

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

### Which stages dominate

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

### Implications for ordering B and C (input, not a decision)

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

### Attribution limits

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

### Reproduce

This command ran for this report. Build htsget-axum as in the CI step
"Build pinned independent local server", but under `$TMPDIR`, and install the
wheel in a separate environment:

```bash
.venv/bin/python tools/trace_job.py --server "$TMPDIR/.../htsget-build/debug/htsget-axum" \
  --client-python "$TMPDIR/.../env/bin/python" --report "$TMPDIR/trace.json" \
  --repetitions 9 --warmups 2 --importtime-runs 9
```
