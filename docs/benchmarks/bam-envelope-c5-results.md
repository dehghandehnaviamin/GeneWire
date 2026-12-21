# M14 C-5 per-change envelope result

**Outcome:** C-5, data pre-connect (RFC 0004 phase 3 on branch
`m14-c5-candidate`, commit `936c7b1`), is **rejected**. It is not merged into
main.

The run is workflow run
[50818078604](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50818078604)
under amendments A1 and A2, with the accepted C-2 (`8d44524`) built and
qualified in the same jobs. Evidence is in
[ci-50818078604](../project/evidence/ci-50818078604/summary.json). All four
links pass calibration on both runners. The failed observations, 10 on
ubuntu and 13 on macOS, are all samtools indexed remote cells that completed
inside the interrupted attempt.

## Elapsed time per product job

**ubuntu-latest** (C-5 over C-2, paired median ratio [95% descriptive])

| Link | 100,000 records | 1,000,000 records |
| --- | --- | --- |
| L0 | 0.95 [0.93, 0.98] | 1.00 [0.98, 1.03] |
| R20-100 | 0.90 [0.89, 0.94] | 0.99 [0.99, 0.99] |
| R80-25 | 0.89 [0.87, 0.90] | 0.99 [0.99, 0.99] |
| R200-100 | 0.95 [0.95, 0.96] | 0.93 [0.93, 0.93] |

**macos-latest** (C-5 over C-2, paired median ratio [95% descriptive])

| Link | 100,000 records | 1,000,000 records |
| --- | --- | --- |
| L0 | 0.88 [0.84, 0.94] | 1.03 [0.85, 1.20] |
| R20-100 | 0.94 [0.90, 1.08] | 0.98 [0.97, 1.00] |
| R80-25 | 0.88 [0.87, 0.90] | 0.99 [0.98, 0.99] |
| R200-100 | 0.97 [0.95, 0.98] | 0.93 [0.92, 0.94] |

## Reading and decision

- **No benefit cell** (≤0.8 with the interval excluding 1) on either runner,
  and no cost cell. The largest gains are 0.88–0.89 on R80-25 at 100,000
  records. Pre-connect removes one handshake from one request of the first
  window only.
- **Independent review:** no security defect. It found one confirmed
  availability regression:
  - when the service origin has several addresses and one does not answer,
    queries fail that C-2 completes, because the Serve layer dropped the
    per-address connect timeout;
  - it also found smaller inefficiencies and RFC bound inaccuracies.
- **Decision:** rejected. A gain below the threshold does not justify about
  650 lines of transport code that depend on reqwest and hyper-util
  internals, plus a known regression. The branch remains on the remote as a
  reference for this evidence.
- **What could reopen it:** a pre-connect API in reqwest or hyper-util, or a
  design that pre-connects all first-window sockets without the capture
  client. Either would need a new review and measurement.
