# M14 C-4: ticket range shape on the envelope workloads

> **Informal local diagnostic.** No protocol bound it before the run. It
> measures no time and pairs nothing, so it supports no claim. It only checks
> whether C-4, htsget range coalescing (recorded in D031 "Next phase C items"
> from the [C-2 result](bam-envelope-c2-results.md)), would reduce requests on
> the tickets the envelope actually receives.

## Method

- **Server:** the pinned htsget-rs `htsget-axum` at `2a91e661`, debug build
  without default features, as built in CI. It ran with the same configuration
  as `tools/_competitive_support.py` (`file://data`, separate ticket and data
  addresses on loopback).
- **Sources:** `fixture()` from `tools/_competitive_support.py`, with its seed,
  at 100,000 and 1,000,000 records.
- **Queries:** the envelope queries from `query()` in `tools/check_envelope.py`.
  These are `chrSynthetic:250000-260000` at 100,000 records and
  `chrSynthetic:2500000-7500000` at 1,000,000. The other inherited shapes
  (one-percent, half, remaining, full) were requested as context.
- **Capture:** each ticket was read directly from the ticket server, without
  the metered gateway. The gateway only rewrites the data host and port, so
  block order, paths, headers and ranges are those the envelope clients see.
- **Rule checked:** two consecutive HTTP blocks can merge only if they have the
  same URL and origin, the same headers apart from `Range`, and exactly
  adjacent byte ranges (a gap of zero).

The capture script was kept outside the repository.

## Result

Every HTTP block in every ticket is `GET /synthetic.bam` on the single data
origin, with only a `Range` header. The two envelope tickets have no inline
blocks. **No two
consecutive blocks are adjacent or overlapping** in any captured ticket, so
zero-gap coalescing would remove no request.

| Records | Query | HTTP blocks | Body bytes | Gaps between consecutive blocks (bytes) |
| --- | --- | --- | --- | --- |
| 100,000 | envelope (one-percent) | 8 | 1,821,954 | 511,176; 458,585; 260,274; 458,462; 260,292; 74,376; 77,365 |
| 100,000 | half | 4 | 3,259,567 | 511,176; 74,376; 77,365 |
| 100,000 | remaining | 2 | 3,411,308 | 511,176 |
| 100,000 | full | 1 | 3,922,484 | — |
| 1,000,000 | envelope (half) | 7 | 22,223,552 | 9,762,266; 259,423; 457,154; 321,146; 4,039,125; 2,154,549 |
| 1,000,000 | one-percent | 11 | 3,063,718 | 9,762,266; 444,624; 395,296; 3,668,839; 3,928,228; 3,866,503; 3,854,652; 4,039,415; 4,039,125; 2,154,549 |
| 1,000,000 | remaining | 2 | 29,454,949 | 9,762,266 |
| 1,000,000 | full | 1 | 39,217,215 | — |

The 100,000-record envelope ticket has the 8 data ranges that C-2 requested
in the C-2 result (9 requests including the ticket). Its first block is the
102-byte header (`class: header`) and its last is the 28-byte BGZF EOF block,
both separate ranges of the file.

**Why:** the server already merges ranges. Before it builds a ticket,
htsget-rs sorts the byte positions and merges every pair that overlaps or
touches (`BytesPosition::merge_all` and `overlaps` in
`htsget-storage/src/types.rs` at `2a91e661`; ends are exclusive, so touching
ranges merge). A client-side zero-gap rule can therefore never act on this
server's tickets.

## Gap-tolerant merging (model only)

Merging across a gap would fetch the gap bytes and discard them. The model
below uses only the captured ranges and each link's nominal bandwidth. It
counts the extra transfer and ignores any round trip saved.

| Records | Gap bound | Requests | Extra bytes | Extra transfer at R80-25 / R20-100 / R200-100 |
| --- | --- | --- | --- | --- |
| 100,000 | < 74,376 | 8 | 0 | 0 |
| 100,000 | ≥ 77,365 | 6 | 151,741 (8.3%) | 49 / 12 / 12 ms |
| 100,000 | ≥ 260,292 | 4 | 672,307 (36.9%) | 215 / 54 / 54 ms |
| 1,000,000 | < 259,423 | 7 | 0 | 0 |
| 1,000,000 | ≥ 321,146 | 5 | 580,569 (2.6%) | 186 / 46 / 46 ms |

- A gap bound below 74 KB changes no envelope ticket.
- At 1,000,000 records, nothing merges below 259 KB.
- The smallest bound that acts merges the last three blocks of the
  100,000-record ticket. Those blocks are already inside the RFC 0008
  prefetch window. On R80-25, the cell where C-2 still loses to samtools
  indexed remote (1.19 ubuntu, 1.28 macOS), about 0.58 s of C-2's 1,065 ms
  is body transfer at 25 Mbit/s, and the extra 49 ms of transfer is added
  to that. The round trips it removes are those of blocks 7 and 8. With the
  default window of three, block 7 is requested when block 5 becomes current
  and block 8 when block 6 does, so at least the 446 KB block 6 (about
  143 ms at 25 Mbit/s, against an 80 ms RTT) streams before either is
  needed. Their round trips therefore largely overlap already. A net gain there is not expected and was not measured. On R200-100 a saved round trip could
  outweigh 12 ms, but C-2 is already 0.95–0.98 against samtools indexed
  remote there.
- Any gap bound would also deliver bytes outside the ticket to the client for
  discarding, which no current path does. It would need its own validation
  and memory rules.

## Decision taken for C-4

C-4 is **not built**. The specified rule (same URL, origin and headers,
exactly adjacent ranges) removes no request on the envelope tickets of the
pinned server, and a gap-tolerant rule would add transfer on the losing cell
for an uncertain round-trip saving. No RFC 0009 or RFC 0008 amendment was
written. C-4 could be reconsidered for a server that emits adjacent ranges of
one object, or with a measured, link-aware gap rule under its own protocol.

## Limits

- One local macOS run against one server implementation and one synthetic
  fixture family. Other htsget servers may split ranges differently.
- The gap model is arithmetic over nominal link bandwidth, not a measurement.
