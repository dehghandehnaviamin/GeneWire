# M14 remote envelope results, amendment A1

These are the first cells of the [envelope protocol](bam-envelope.md) under
[amendment A1](bam-envelope.md#amendment-a1-accepted), from the manually
dispatched envelope run
[50673221414](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/50673221414)
at source commit d5a9605. The
[CI evidence](../project/evidence/ci-50673221414/summary.json) binds both raw
reports by SHA-256 and retains, per runner, the report without its
`observations` array. The observation counts below come from the raw reports in
the run artifacts.

Every statement here is about a controlled loopback link: RTT/bandwidth
profiles, **loss not emulated**, no TCP slow start, congestion control or TLS.
It is not a WAN model, and no WAN claim follows.

## Run

| Runner | Platform | CPUs | samtools libdeflate | Observations | Failed | Matrix wall time |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| ubuntu-latest | Linux x86_64 | 4 | 1.23 | 768 | 10 | 59.0 min |
| macos-latest | Darwin arm64 | 3 | 1.27 | 768 | 240 | 67.1 min |

- **Matrix.** Each runner ran the full A1 matrix (`qualifying_matrix` true):
  C2 2 sizes × 4 links × 5 clients × 12 rounds (480), C3 resets 3 fractions × 6
  clients × 12 rounds (216 pairs) and stalls 6 clients × 12 rounds (72).
- **Workflow conclusion: failure.** On both runners the matrix step exited 1
  because the report has `successful` false: some observations failed (10 on
  ubuntu, 240 on macOS). The reports were still written with
  `cells_reported` true and uploaded.
- **Binding.** The reports bind `bam-envelope.md` (`05fbc3c9…`), the
  efficiency protocol and its version 2 addendum; all three digests equal the
  committed files.
- **Clients.** The envelope job builds and qualifies its own candidate 0.3.0a1
  wheel (`1ca57b76…` on ubuntu, `b71d3b39…` on macOS). It is not the wheel from
  the checks run. The frozen 0.2.0a1 wheel joins C3 as `frozen_recover`
  because its package report records a verified ImmutableBamObject resume.
- **Duration.** The matrix took longer than A1's 50.6-minute estimate, which
  came from a local pilot host.

## Calibration

Declared bounds: fresh exchange within [2·RTT − 3 ms, 2·RTT + 40 ms], reused
exchange median within [RTT − 3 ms, RTT + 20 ms], effective download rate
within [0.85, 1.02] of the cap, and identical bytes in both directions.

**ubuntu-latest:** all four profiles are usable.

| Profile | Fresh exchange: expected / measured ms | Reused exchange: expected / median ms | Download rate (share of cap) | Bytes identical | Failed checks | Usable |
| --- | ---: | ---: | ---: | --- | --- | --- |
| L0 | 0 / 2.64 | 0 / 0.13 | no cap | yes | none | yes |
| R20-100 | 40 / 40.76 | 20 / 20.35 | 12,128,808 B/s (0.970) | yes | none | yes |
| R80-25 | 160 / 161.04 | 80 / 80.78 | 3,100,106 B/s (0.992) | yes | none | yes |
| R200-100 | 400 / 400.98 | 200 / 200.75 | 12,105,403 B/s (0.968) | yes | none | yes |

**macos-latest:** L0 is usable. All three shaped profiles **failed**, so every
shaped macOS cell is unavailable and carries no label.

| Profile | Fresh exchange: expected / measured ms | Reused exchange: expected / median ms | Download rate (share of cap) | Bytes identical | Failed checks | Usable |
| --- | ---: | ---: | ---: | --- | --- | --- |
| L0 | 0 / 5.45 | 0 / 0.23 | no cap | yes | none | yes |
| R20-100 | 40 / 114.79 | 20 / 109.67 | 11,344,056 B/s (0.908) | yes | first exchange, reuse exchange | no |
| R80-25 | 160 / 315.61 | 80 / 217.21 | 3,036,031 B/s (0.972) | yes | first exchange, reuse exchange | no |
| R200-100 | 400 / 551.47 | 200 / 421.64 | 8,145,175 B/s (0.652) | yes | first exchange, reuse exchange, download rate | no |

On macOS the shaped link added far more delay than declared. The 20 ms profile
measured 114.79 ms on a fresh connection and 109.67 ms on a reused one, against
40 ms and 20 ms expected. The R200-100 profile also missed the rate bound
(0.652 of the cap).

## Observation validity

A measured observation is valid when it passes truth and the A1 validity
rules. C2 cells without a usable calibration keep their observations but get
no comparison or label; C3 and stall observations on a failed link are failed
observations (`link_calibration_failed`).

**ubuntu-latest**

| Phase | Records | Link | Interruption | Warmups ok | Measured ok | Labels allowed | Validity failures (measured) |
| --- | ---: | --- | --- | ---: | ---: | --- | --- |
| C2 | 100,000 | L0 | — | 10/10 | 50/50 | no (L0 control) | none |
| C2 | 100,000 | R20-100 | — | 10/10 | 50/50 | yes | none |
| C2 | 100,000 | R80-25 | — | 10/10 | 50/50 | yes | none |
| C2 | 100,000 | R200-100 | — | 10/10 | 50/50 | yes | none |
| C2 | 1,000,000 | L0 | — | 10/10 | 50/50 | no (L0 control) | none |
| C2 | 1,000,000 | R20-100 | — | 10/10 | 50/50 | yes | none |
| C2 | 1,000,000 | R80-25 | — | 10/10 | 50/50 | yes | none |
| C2 | 1,000,000 | R200-100 | — | 10/10 | 50/50 | yes | none |
| C3 | 1,000,000 | R20-100 | I25 | 12/12 | 50/60 | yes | `prefix_not_drained`: samtools indexed remote 10; `client_visible_instant_missing`: samtools indexed remote 10 |
| C3 | 1,000,000 | R20-100 | I50 | 12/12 | 60/60 | yes | none |
| C3 | 1,000,000 | R20-100 | I75 | 12/12 | 60/60 | yes | none |
| stall | 100,000 | R20-100 | S50 | 12/12 | 60/60 | no (descriptive) | none |

The ten invalid observations are the samtools indexed-remote client at I25.
In each, the reset fired at the gateway with `prefix_drained_before_reset`
false, and the shaped link recorded no client-visible instant. The client
then completed correctly inside the interrupted attempt. That cell has no
T_ic and no comparison.

**macos-latest**

| Phase | Records | Link | Interruption | Warmups ok | Measured ok | Labels allowed | Validity failures (measured) |
| --- | ---: | --- | --- | ---: | ---: | --- | --- |
| C2 | 100,000 | L0 | — | 10/10 | 50/50 | no (L0 control) | none |
| C2 | 100,000 | R20-100 | — | 10/10 | 50/50 | no (calibration failed) | none |
| C2 | 100,000 | R80-25 | — | 10/10 | 50/50 | no (calibration failed) | none |
| C2 | 100,000 | R200-100 | — | 10/10 | 50/50 | no (calibration failed) | none |
| C2 | 1,000,000 | L0 | — | 10/10 | 50/50 | no (L0 control) | none |
| C2 | 1,000,000 | R20-100 | — | 10/10 | 50/50 | no (calibration failed) | none |
| C2 | 1,000,000 | R80-25 | — | 10/10 | 50/50 | no (calibration failed) | none |
| C2 | 1,000,000 | R200-100 | — | 10/10 | 50/50 | no (calibration failed) | none |
| C3 | 1,000,000 | R20-100 | I25 | 12/12 | 0/60 | no (calibration failed) | `link_calibration_failed`: all six clients, 10 each; `client_visible_instant_missing`: samtools indexed remote 10 |
| C3 | 1,000,000 | R20-100 | I50 | 12/12 | 0/60 | no (calibration failed) | `link_calibration_failed`: all six clients, 10 each |
| C3 | 1,000,000 | R20-100 | I75 | 12/12 | 0/60 | no (calibration failed) | `link_calibration_failed`: all six clients, 10 each |
| stall | 100,000 | R20-100 | S50 | 12/12 | 0/60 | no (descriptive) | `link_calibration_failed`: all six clients, 10 each |

On macOS the samtools indexed-remote I25 observations also lack a
client-visible instant; there the prefix was drained before the reset.

## C2: candidate vs samtools (ubuntu-latest)

Medians of ten measured rounds. Requests and accepted connections are counted
at the gateway and link; body bytes are gateway response-body bytes.

**100,000 records**

| Link | Client | Elapsed s | CPU s | Sampled RSS MiB | Requests | Connections | Body bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| L0 | frozen 0.2.0a1 | 0.250 | 0.274 | 54.0 | 9 | 9 | 1,822,888 |
| L0 | candidate | 0.153 | 0.129 | 31.0 | 9 | 9 | 1,822,888 |
| L0 | samtools indexed remote | 0.031 | 0.011 | 12.9 | 4 | 3 | 4,719,820 |
| L0 | samtools htsget | 0.085 | 0.050 | 13.6 | 9 | 9 | 1,822,888 |
| L0 | full copy | 0.214 | 0.199 | 31.2 | 1 | 1 | 3,922,484 |
| R20-100 | frozen 0.2.0a1 | 0.670 | 0.288 | 53.4 | 9 | 9 | 1,822,888 |
| R20-100 | candidate | 0.638 | 0.145 | 30.5 | 9 | 9 | 1,822,888 |
| R20-100 | samtools indexed remote | 0.328 | 0.010 | 13.6 | 4 | 3 | 7,846,196 |
| R20-100 | samtools htsget | 0.554 | 0.049 | 13.6 | 9 | 9 | 1,822,888 |
| R20-100 | full copy | 0.556 | 0.205 | 31.2 | 1 | 1 | 3,922,484 |
| R80-25 | frozen 0.2.0a1 | 2.190 | 0.332 | 53.3 | 9 | 9 | 1,822,888 |
| R80-25 | candidate | 2.158 | 0.191 | 30.5 | 9 | 9 | 1,822,888 |
| R80-25 | samtools indexed remote | 0.901 | 0.012 | 13.8 | 4 | 3 | 7,406,796 |
| R80-25 | samtools htsget | 2.075 | 0.052 | 13.6 | 9 | 9 | 1,822,888 |
| R80-25 | full copy | 1.623 | 0.213 | 31.3 | 1 | 1 | 3,922,484 |
| R200-100 | frozen 0.2.0a1 | 3.911 | 0.365 | 53.5 | 9 | 9 | 1,822,888 |
| R200-100 | candidate | 3.881 | 0.227 | 30.4 | 9 | 9 | 1,822,888 |
| R200-100 | samtools indexed remote | 1.447 | 0.011 | 13.7 | 4 | 3 | 7,846,196 |
| R200-100 | samtools htsget | 3.796 | 0.050 | 13.6 | 9 | 9 | 1,822,888 |
| R200-100 | full copy | 0.915 | 0.202 | 31.2 | 1 | 1 | 3,922,484 |

Paired median ratios, candidate over comparator, with the descriptive bootstrap
interval. Only candidate-vs-samtools rows on shaped links are labelled; bold
marks a label. Other rows are descriptive: "lower" or "higher" marks a ratio
that would meet the same thresholds, but it is not a label.

| Link | Candidate vs | Elapsed | CPU | Sampled RSS | Labelled |
| --- | --- | --- | --- | --- | --- |
| L0 | frozen 0.2.0a1 | 0.615 (0.601–0.624) lower | 0.469 (0.465–0.475) lower | 0.576 (0.573–0.576) lower | no |
| L0 | samtools indexed remote | 5.039 (4.833–5.129) higher | 11.734 (11.550–11.963) higher | 2.400 (2.382–2.418) higher | no |
| L0 | samtools htsget | 1.834 (1.806–1.852) higher | 2.561 (2.475–2.677) higher | 2.281 (2.274–2.290) higher | no |
| L0 | full copy | 0.709 (0.690–0.722) lower | 0.643 (0.629–0.656) lower | 0.996 (0.991–1.000) | no |
| R20-100 | frozen 0.2.0a1 | 0.952 (0.949–0.955) | 0.505 (0.499–0.512) lower | 0.571 (0.568–0.572) lower | no |
| R20-100 | samtools indexed remote | 1.942 (1.934–1.960) **cost** | 13.886 (13.610–14.221) **cost** | 2.230 (2.211–2.288) **cost** | yes |
| R20-100 | samtools htsget | 1.151 (1.149–1.154) | 2.934 (2.884–3.004) **cost** | 2.248 (2.233–2.249) **cost** | yes |
| R20-100 | full copy | 1.148 (1.131–1.156) | 0.710 (0.683–0.727) lower | 0.975 (0.973–0.985) | no |
| R80-25 | frozen 0.2.0a1 | 0.985 (0.984–0.988) | 0.569 (0.562–0.583) lower | 0.571 (0.570–0.573) lower | no |
| R80-25 | samtools indexed remote | 2.394 (2.381–2.402) **cost** | 15.772 (15.553–16.591) **cost** | 2.220 (2.196–2.228) **cost** | yes |
| R80-25 | samtools htsget | 1.040 (1.039–1.042) | 3.736 (3.555–3.807) **cost** | 2.237 (2.231–2.243) **cost** | yes |
| R80-25 | full copy | 1.330 (1.328–1.334) higher | 0.903 (0.859–0.933) | 0.975 (0.972–0.979) | no |
| R200-100 | frozen 0.2.0a1 | 0.992 (0.992–0.993) | 0.613 (0.601–0.623) lower | 0.570 (0.568–0.571) lower | no |
| R200-100 | samtools indexed remote | 2.679 (2.677–2.683) **cost** | 20.762 (20.246–21.244) **cost** | 2.224 (2.211–2.251) **cost** | yes |
| R200-100 | samtools htsget | 1.022 (1.021–1.023) | 4.556 (4.280–4.678) **cost** | 2.241 (2.224–2.246) **cost** | yes |
| R200-100 | full copy | 4.241 (4.229–4.250) higher | 1.095 (1.074–1.130) | 0.974 (0.972–0.981) | no |

**1,000,000 records**

| Link | Client | Elapsed s | CPU s | Sampled RSS MiB | Requests | Connections | Body bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| L0 | frozen 0.2.0a1 | 3.431 | 3.531 | 55.3 | 8 | 8 | 22,224,385 |
| L0 | candidate | 0.313 | 0.347 | 32.4 | 8 | 8 | 22,224,385 |
| L0 | samtools indexed remote | 1.041 | 0.858 | 13.8 | 5 | 4 | 34,152,555 |
| L0 | samtools htsget | 1.247 | 1.146 | 13.6 | 8 | 8 | 22,224,385 |
| L0 | full copy | 3.975 | 3.671 | 31.2 | 1 | 1 | 39,217,215 |
| R20-100 | frozen 0.2.0a1 | 3.852 | 3.585 | 55.3 | 8 | 8 | 22,224,385 |
| R20-100 | candidate | 2.226 | 0.483 | 30.7 | 8 | 8 | 22,224,385 |
| R20-100 | samtools indexed remote | 2.110 | 0.888 | 13.8 | 5 | 4 | 31,665,772 |
| R20-100 | samtools htsget | 2.228 | 1.211 | 13.6 | 8 | 8 | 22,224,385 |
| R20-100 | full copy | 6.930 | 3.673 | 31.2 | 1 | 1 | 39,217,215 |
| R80-25 | frozen 0.2.0a1 | 8.550 | 4.061 | 53.6 | 8 | 8 | 22,224,385 |
| R80-25 | candidate | 8.523 | 0.664 | 30.8 | 8 | 8 | 22,224,385 |
| R80-25 | samtools indexed remote | 7.505 | 0.895 | 13.8 | 5 | 4 | 30,027,372 |
| R80-25 | samtools htsget | 8.541 | 1.261 | 13.6 | 8 | 8 | 22,224,385 |
| R80-25 | full copy | 16.504 | 3.709 | 31.2 | 1 | 1 | 39,217,215 |
| R200-100 | frozen 0.2.0a1 | 6.730 | 3.649 | 55.4 | 8 | 8 | 22,224,385 |
| R200-100 | candidate | 5.108 | 0.552 | 30.7 | 8 | 8 | 22,224,385 |
| R200-100 | samtools indexed remote | 3.615 | 0.902 | 13.8 | 5 | 4 | 44,707,436 |
| R200-100 | samtools htsget | 5.128 | 1.213 | 13.6 | 8 | 8 | 22,224,385 |
| R200-100 | full copy | 7.261 | 3.684 | 31.2 | 1 | 1 | 39,217,215 |

| Link | Candidate vs | Elapsed | CPU | Sampled RSS | Labelled |
| --- | --- | --- | --- | --- | --- |
| L0 | frozen 0.2.0a1 | 0.092 (0.089–0.093) lower | 0.098 (0.096–0.100) lower | 0.586 (0.585–0.587) lower | no |
| L0 | samtools indexed remote | 0.298 (0.291–0.325) lower | 0.406 (0.395–0.411) lower | 2.350 (2.344–2.359) higher | no |
| L0 | samtools htsget | 0.248 (0.246–0.258) lower | 0.300 (0.298–0.308) lower | 2.390 (2.381–2.394) higher | no |
| L0 | full copy | 0.079 (0.077–0.081) lower | 0.095 (0.093–0.095) lower | 1.042 (1.038–1.047) | no |
| R20-100 | frozen 0.2.0a1 | 0.578 (0.572–0.583) lower | 0.135 (0.132–0.136) lower | 0.555 (0.554–0.558) lower | no |
| R20-100 | samtools indexed remote | 1.054 (1.017–1.058) | 0.541 (0.527–0.553) **benefit** | 2.231 (2.222–2.246) **cost** | yes |
| R20-100 | samtools htsget | 0.999 (0.983–1.007) | 0.397 (0.393–0.409) **benefit** | 2.261 (2.257–2.276) **cost** | yes |
| R20-100 | full copy | 0.321 (0.320–0.323) lower | 0.132 (0.130–0.133) lower | 0.990 (0.984–0.993) | no |
| R80-25 | frozen 0.2.0a1 | 0.997 (0.996–0.997) | 0.164 (0.161–0.167) lower | 0.573 (0.572–0.575) lower | no |
| R80-25 | samtools indexed remote | 1.135 (1.125–1.139) | 0.740 (0.724–0.760) **benefit** | 2.239 (2.228–2.244) **cost** | yes |
| R80-25 | samtools htsget | 0.998 (0.992–1.001) | 0.528 (0.512–0.555) **benefit** | 2.260 (2.255–2.270) **cost** | yes |
| R80-25 | full copy | 0.516 (0.515–0.518) lower | 0.180 (0.177–0.181) lower | 0.984 (0.982–0.990) | no |
| R200-100 | frozen 0.2.0a1 | 0.759 (0.757–0.762) lower | 0.152 (0.148–0.155) lower | 0.555 (0.554–0.561) lower | no |
| R200-100 | samtools indexed remote | 1.413 (1.371–1.417) **cost** | 0.614 (0.605–0.619) **benefit** | 2.236 (2.216–2.249) **cost** | yes |
| R200-100 | samtools htsget | 0.996 (0.982–1.002) | 0.455 (0.454–0.466) **benefit** | 2.260 (2.254–2.279) **cost** | yes |
| R200-100 | full copy | 0.703 (0.698–0.706) lower | 0.150 (0.148–0.153) lower | 0.988 (0.980–0.995) | no |

**C2 does not hold in any cell on ubuntu.** C2 needs an elapsed benefit label
against both samtools paths.

- At 1,000,000 records the candidate is level with samtools htsget (0.996–0.999,
  no label). Against samtools indexed remote it is 1.054 at R20-100 and 1.135
  at R80-25 (no label) and 1.413 at R200-100 (**cost**).
- At 100,000 records it carries an elapsed cost label against samtools
  indexed remote on every shaped link (1.942–2.679). Against samtools htsget it
  is 1.022–1.151 with no label.
- CPU is lower than both samtools paths at 1,000,000 records (benefit,
  0.397–0.740) and higher at 100,000 records (cost, 2.934–20.762).
- Sampled RSS carries a cost label against both samtools paths in every
  shaped cell (2.220–2.261).
- The candidate, the frozen wheel and samtools htsget each make 9 requests at
  100,000 records and 8 at 1,000,000, each on its own accepted connection.
  samtools indexed remote uses 4–5 requests on 3–4 connections. The gateway
  counts more body bytes for samtools indexed remote than for the htsget
  clients; as A1 notes, that count includes bytes htslib abandoned part-way
  through open-ended range responses.
- **L0 (proxy-overhead control, no labels).** With no added RTT, the
  candidate's 1,000,000-record elapsed ratio is 0.298 against samtools indexed
  remote and 0.248 against samtools htsget. At 100,000 records it is 5.039 and
  1.834.
- **Candidate vs frozen (paired here, descriptive).** At 1,000,000 records the
  elapsed ratio is 0.092 on L0, 0.578 at R20-100, 0.997 at R80-25 and 0.759 at
  R200-100. CPU is 0.098–0.164 and sampled RSS 0.555–0.586.

## C2 on macos-latest

Only L0 is calibrated, and L0 never carries labels, so macOS has no C2 result.
The L0 comparisons are proxy-overhead descriptions.

**100,000 records, L0**

| Link | Client | Elapsed s | CPU s | Sampled RSS MiB | Requests | Connections | Body bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| L0 | frozen 0.2.0a1 | 0.394 | 0.251 | 58.0 | 9 | 9 | 1,822,888 |
| L0 | candidate | 0.293 | 0.122 | 32.1 | 9 | 9 | 1,822,888 |
| L0 | samtools indexed remote | 0.052 | 0.015 | 8.4 | 4 | 3 | 6,446,848 |
| L0 | samtools htsget | 0.119 | 0.045 | 9.2 | 9 | 9 | 1,822,888 |
| L0 | full copy | 0.213 | 0.189 | 33.2 | 1 | 1 | 3,922,484 |

| Link | Candidate vs | Elapsed | CPU | Sampled RSS | Labelled |
| --- | --- | --- | --- | --- | --- |
| L0 | frozen 0.2.0a1 | 0.767 (0.689–0.897) lower | 0.487 (0.449–0.512) lower | 0.552 (0.550–0.554) lower | no |
| L0 | samtools indexed remote | 5.594 (4.380–6.907) higher | 8.089 (7.487–8.854) higher | 3.824 (3.734–3.929) higher | no |
| L0 | samtools htsget | 2.605 (2.322–3.158) higher | 2.655 (2.451–2.896) higher | 3.504 (3.489–3.512) higher | no |
| L0 | full copy | 1.359 (1.204–1.603) higher | 0.642 (0.589–0.665) lower | 0.965 (0.963–0.967) | no |

**1,000,000 records, L0**

| Link | Client | Elapsed s | CPU s | Sampled RSS MiB | Requests | Connections | Body bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| L0 | frozen 0.2.0a1 | 3.534 | 3.430 | 58.5 | 8 | 8 | 22,224,385 |
| L0 | candidate | 0.535 | 0.360 | 32.7 | 8 | 8 | 22,224,385 |
| L0 | samtools indexed remote | 0.854 | 0.796 | 9.6 | 5 | 4 | 35,335,788 |
| L0 | samtools htsget | 1.138 | 1.069 | 9.1 | 8 | 8 | 22,224,385 |
| L0 | full copy | 3.527 | 3.394 | 33.2 | 1 | 1 | 39,217,215 |

| Link | Candidate vs | Elapsed | CPU | Sampled RSS | Labelled |
| --- | --- | --- | --- | --- | --- |
| L0 | frozen 0.2.0a1 | 0.147 (0.129–0.159) lower | 0.105 (0.097–0.107) lower | 0.559 (0.558–0.564) lower | no |
| L0 | samtools indexed remote | 0.601 (0.558–0.658) lower | 0.448 (0.424–0.466) lower | 3.427 (3.422–3.482) higher | no |
| L0 | samtools htsget | 0.454 (0.423–0.479) lower | 0.338 (0.317–0.347) lower | 3.596 (3.588–3.668) higher | no |
| L0 | full copy | 0.153 (0.142–0.157) lower | 0.106 (0.103–0.108) lower | 0.985 (0.982–1.002) | no |

The shaped macOS cells are unavailable. Their observations passed truth, and
their median elapsed seconds are retained here only for completeness. They are
not comparable to the declared profiles and are not compared.

| Records | Link | frozen 0.2.0a1 | candidate | samtools indexed remote | samtools htsget | full copy |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 100,000 | R20-100 | 1.909 | 1.823 | 0.873 | 1.748 | 0.704 |
| 100,000 | R80-25 | 3.558 | 3.597 | 1.421 | 3.400 | 1.762 |
| 100,000 | R200-100 | 5.637 | 5.520 | 2.154 | 5.386 | 1.056 |
| 1,000,000 | R20-100 | 4.823 | 3.318 | 2.561 | 3.150 | 6.717 |
| 1,000,000 | R80-25 | 9.979 | 9.891 | 8.119 | 9.695 | 16.317 |
| 1,000,000 | R200-100 | 8.082 | 6.499 | 4.147 | 6.370 | 7.044 |

## C3: resume vs restarting clients (ubuntu-latest)

1,000,000 records over R20-100 with a reset at ⌊f · B_ref⌋. T_ic runs from the
client-visible instant to completion; B_ic is the completion attempt's gateway
body bytes, or the bytes after the gateway fire when the client completes
inside the interrupted attempt. Medians of ten measured pairs.

C3 holds for a comparator only where every label metric carries a benefit
label. For samtools indexed remote, A1 makes B_ic descriptive, so that
comparator rests on T_ic alone. Candidate fetch and frozen recover are
descriptive comparators. Bold marks a label; "lower" or "higher" in a
descriptive column is not a label.

**I25** (N = ¼ of each client's B_ref)

| Client | B_ref bytes (warmups) | N | Path | Valid | T_ic s | B_ic bytes | Total wall s | Total bytes |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| candidate recover | 39,217,215 (both) | 9,804,303 | completion attempt | 10/10 | 3.754 | 30,828,607 | 4.805 | 40,632,910 |
| candidate fetch | 22,223,552 (both) | 5,555,888 | completion attempt | 10/10 | 2.244 | 22,224,385 | 2.895 | 27,781,106 |
| samtools indexed remote | 32,517,740 (smaller of 32,517,740 / 32,779,884) | 8,129,435 | within interrupted attempt | 0/10 | invalid | invalid | invalid | invalid |
| samtools htsget | 22,223,552 (both) | 5,555,888 | completion attempt | 10/10 | 5.914 | 22,224,385 | 6.498 | 37,840,882 |
| full copy | 39,217,215 (both) | 9,804,303 | completion attempt | 10/10 | 6.915 | 39,217,215 | 7.816 | 49,021,518 |
| frozen recover | 39,217,215 (both) | 9,804,303 | completion attempt | 10/10 | 7.205 | 30,828,607 | 8.275 | 40,632,910 |

| Candidate recover vs | T_ic | B_ic | Label metrics | C3 holds |
| --- | --- | --- | --- | --- |
| candidate fetch | 1.670 (1.669–1.675) higher | 1.387 (1.387–1.387) higher | none (descriptive) | descriptive |
| samtools indexed remote | no comparison: cell invalid | — | T_ic | no claim |
| samtools htsget | 0.635 (0.632–0.637) **benefit** | 1.387 (1.387–1.387) **cost** | T_ic, B_ic | no |
| full copy | 0.543 (0.539–0.545) **benefit** | 0.786 (0.786–0.786) **benefit** | T_ic, B_ic | **yes** |
| frozen recover | 0.522 (0.517–0.523) lower | 1.000 (1.000–1.000) | none (descriptive) | descriptive |

**I50**

| Client | B_ref bytes (warmups) | N | Path | Valid | T_ic s | B_ic bytes | Total wall s | Total bytes |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| candidate recover | 39,217,215 (both) | 19,608,607 | completion attempt | 10/10 | 2.965 | 22,439,999 | 4.945 | 42,048,606 |
| candidate fetch | 22,223,552 (both) | 11,111,776 | completion attempt | 10/10 | 2.245 | 22,224,385 | 3.338 | 33,336,994 |
| samtools indexed remote | 32,583,276 (smaller of 33,435,244 / 32,583,276) | 16,291,638 | within interrupted attempt | 10/10 | 1.689 | 16,285,696 | 2.657 | 32,446,262 |
| samtools htsget | 22,223,552 (both) | 11,111,776 | completion attempt | 10/10 | 5.978 | 22,224,385 | 7.009 | 43,331,234 |
| full copy | 39,217,215 (both) | 19,608,607 | completion attempt | 10/10 | 6.953 | 39,217,215 | 8.637 | 58,825,822 |
| frozen recover | 39,217,215 (both) | 19,608,607 | completion attempt | 10/10 | 6.545 | 22,439,999 | 8.535 | 42,048,606 |

| Candidate recover vs | T_ic | B_ic | Label metrics | C3 holds |
| --- | --- | --- | --- | --- |
| candidate fetch | 1.322 (1.319–1.327) higher | 1.010 (1.010–1.010) | none (descriptive) | descriptive |
| samtools indexed remote | 1.765 (1.720–1.805) **cost** | 1.378 (1.332–1.421) higher | T_ic | no |
| samtools htsget | 0.497 (0.496–0.499) **benefit** | 1.010 (1.010–1.010) | T_ic, B_ic | no |
| full copy | 0.426 (0.424–0.431) **benefit** | 0.572 (0.572–0.572) **benefit** | T_ic, B_ic | **yes** |
| frozen recover | 0.454 (0.452–0.461) lower | 1.000 (1.000–1.000) | none (descriptive) | descriptive |

**I75**

| Client | B_ref bytes (warmups) | N | Path | Valid | T_ic s | B_ic bytes | Total wall s | Total bytes |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| candidate recover | 39,217,215 (both) | 29,412,911 | completion attempt | 10/10 | 1.797 | 9,857,087 | 4.783 | 39,269,998 |
| candidate fetch | 22,223,552 (both) | 16,667,664 | completion attempt | 10/10 | 2.248 | 22,224,385 | 3.789 | 38,892,882 |
| samtools indexed remote | 31,665,772 (smaller of 31,796,844 / 31,665,772) | 23,749,329 | within interrupted attempt | 10/10 | 1.102 | 8,192,000 | 2.653 | 31,810,257 |
| samtools htsget | 22,223,552 (both) | 16,667,664 | completion attempt | 10/10 | 5.959 | 22,224,385 | 7.433 | 48,887,122 |
| full copy | 39,217,215 (both) | 29,412,911 | completion attempt | 10/10 | 7.032 | 39,217,215 | 9.500 | 68,630,126 |
| frozen recover | 39,217,215 (both) | 29,412,911 | completion attempt | 10/10 | 5.333 | 9,857,087 | 8.328 | 39,269,998 |

| Candidate recover vs | T_ic | B_ic | Label metrics | C3 holds |
| --- | --- | --- | --- | --- |
| candidate fetch | 0.798 (0.794–0.803) lower | 0.444 (0.444–0.444) lower | none (descriptive) | descriptive |
| samtools indexed remote | 1.633 (1.576–1.727) **cost** | 1.203 (1.147–1.223) | T_ic | no |
| samtools htsget | 0.301 (0.297–0.304) **benefit** | 0.444 (0.444–0.444) **benefit** | T_ic, B_ic | **yes** |
| full copy | 0.256 (0.254–0.258) **benefit** | 0.251 (0.251–0.251) **benefit** | T_ic, B_ic | **yes** |
| frozen recover | 0.335 (0.332–0.343) lower | 1.000 (1.000–1.000) | none (descriptive) | descriptive |

- **Against a full-copy rerun:** C3 holds at I25, I50 and I75 (T_ic
  0.543/0.426/0.256, B_ic 0.786/0.572/0.251).
- **Against a samtools htsget rerun:** T_ic carries a benefit label at every
  fraction (0.635/0.497/0.301). B_ic is a cost at I25 (1.387), level at I50
  (1.010) and a benefit at I75 (0.444), so C3 holds only at I75.
- **Against a samtools indexed-remote rerun:** C3 does not hold. T_ic carries
  a cost label at I50 (1.765) and I75 (1.633); I25 is invalid. This client
  completed inside the interrupted attempt in every observation and needed no
  second attempt. Its T_ic is the rest of that same process, and its B_ic
  counts the bytes after the gateway fire.
- **Resume accounting.** Candidate recover's B_ic equals the source minus the
  whole 4 MiB chunks before N: 30,828,607, 22,439,999 and 9,857,087 bytes. Its
  reused and downloaded counters agree with B_ic in every valid observation.
  Frozen recover downloads the same bytes (B_ic ratio 1.000), and candidate
  recover's T_ic is 0.335–0.522 of the frozen wheel's.
- **Diagnostic.** Per cell, the median lead of the gateway fire over the
  client-visible instant is 14.5–258.0 ms. That lead is what A1 removed from
  T_ic.

## Stalls (ubuntu-latest, descriptive)

100,000 records over R20-100 with a 5 s stall at half of each client's B_ref.
Every client completed inside the stalled attempt. Stalls are robustness
observations only and carry no C2 or C3 label.

| Client | B_ref bytes | N | Path | Valid | T_ic s | Total wall s |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| candidate recover | 3,922,484 | 1,961,242 | within the stalled attempt | 10/10 | 5.122 | 5.412 |
| candidate fetch | 1,821,954 | 910,977 | within the stalled attempt | 10/10 | 5.224 | 5.636 |
| samtools indexed remote | 7,846,196 | 3,923,098 | within the stalled attempt | 10/10 | 5.075 | 5.289 |
| samtools htsget | 1,821,954 | 910,977 | within the stalled attempt | 10/10 | 5.209 | 5.553 |
| full copy | 3,922,484 | 1,961,242 | within the stalled attempt | 10/10 | 5.128 | 5.401 |
| frozen recover | 3,922,484 | 1,961,242 | within the stalled attempt | 10/10 | 5.289 | 5.578 |

## Claims as reported

The `claims` array of each report, verbatim.

**ubuntu-latest**

```json
[
  {
    "claim": "C2",
    "source_records": 100000,
    "link": "R20-100",
    "holds": false,
    "scope": "RTT/bandwidth profile, loss not emulated"
  },
  {
    "claim": "C2",
    "source_records": 100000,
    "link": "R80-25",
    "holds": false,
    "scope": "RTT/bandwidth profile, loss not emulated"
  },
  {
    "claim": "C2",
    "source_records": 100000,
    "link": "R200-100",
    "holds": false,
    "scope": "RTT/bandwidth profile, loss not emulated"
  },
  {
    "claim": "C2",
    "source_records": 1000000,
    "link": "R20-100",
    "holds": false,
    "scope": "RTT/bandwidth profile, loss not emulated"
  },
  {
    "claim": "C2",
    "source_records": 1000000,
    "link": "R80-25",
    "holds": false,
    "scope": "RTT/bandwidth profile, loss not emulated"
  },
  {
    "claim": "C2",
    "source_records": 1000000,
    "link": "R200-100",
    "holds": false,
    "scope": "RTT/bandwidth profile, loss not emulated"
  },
  {
    "claim": "C3",
    "comparator": "full_copy",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I25",
    "label_metrics": [
      "t_ic_ns",
      "b_ic_bytes"
    ],
    "holds": true,
    "scope": "loss not emulated"
  },
  {
    "claim": "C3",
    "comparator": "samtools_htsget",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I25",
    "label_metrics": [
      "t_ic_ns",
      "b_ic_bytes"
    ],
    "holds": false,
    "scope": "loss not emulated"
  },
  {
    "claim": "C3",
    "comparator": "samtools_htsget",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I50",
    "label_metrics": [
      "t_ic_ns",
      "b_ic_bytes"
    ],
    "holds": false,
    "scope": "loss not emulated"
  },
  {
    "claim": "C3",
    "comparator": "samtools_indexed_remote",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I50",
    "label_metrics": [
      "t_ic_ns"
    ],
    "holds": false,
    "scope": "loss not emulated; T_ic only, B_ic descriptive (the gateway counts bytes htslib abandoned)"
  },
  {
    "claim": "C3",
    "comparator": "full_copy",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I50",
    "label_metrics": [
      "t_ic_ns",
      "b_ic_bytes"
    ],
    "holds": true,
    "scope": "loss not emulated"
  },
  {
    "claim": "C3",
    "comparator": "samtools_indexed_remote",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I75",
    "label_metrics": [
      "t_ic_ns"
    ],
    "holds": false,
    "scope": "loss not emulated; T_ic only, B_ic descriptive (the gateway counts bytes htslib abandoned)"
  },
  {
    "claim": "C3",
    "comparator": "samtools_htsget",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I75",
    "label_metrics": [
      "t_ic_ns",
      "b_ic_bytes"
    ],
    "holds": true,
    "scope": "loss not emulated"
  },
  {
    "claim": "C3",
    "comparator": "full_copy",
    "source_records": 1000000,
    "link": "R20-100",
    "interruption_id": "I75",
    "label_metrics": [
      "t_ic_ns",
      "b_ic_bytes"
    ],
    "holds": true,
    "scope": "loss not emulated"
  }
]
```

**macos-latest**

```json
[]
```

## Limits

- **Loss not emulated.** The profiles are RTT and bandwidth only. There is no
  packet loss, reordering, jitter, TCP slow start, congestion control or TLS.
- **Synthetic loopback.** Synthetic BAM, warm caches and one shared host per
  runner. The shaper and gateway run as threads in the orchestrator, and only
  the client side of the gateway is shaped.
- **Single runners.** One run per runner. Runners are reported separately and
  never pooled.
- **macOS invalid.** The macOS shaped links failed calibration, so macOS
  contributes no C2 or C3 cell. Only its L0 proxy-overhead comparisons exist.
- **Partial matrix.** A1 dropped R20-25, R80-100 and R200-25 from C2, every
  100,000-record C3 reset cell, all R80-25 C3 cells and the 1,000,000-record
  stall cell. C2 and C3 statements name only the cells above.
- The bootstrap interval is descriptive, not population significance.
