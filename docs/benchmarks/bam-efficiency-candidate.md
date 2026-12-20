# M14 baseline: post-M13 candidate under the efficiency matrix

Declared on 2026-11-29, before any run of this study. It reuses the
[original efficiency protocol](bam-efficiency.md) and its
[version 2 accounting addendum](bam-efficiency-v2.md) unchanged, with one
substitution. Reports bind all three documents by SHA-256.

## Substitution

The GeneWire client is the exact source-derived candidate wheel. It is built
and qualified by the package gate in the same CI job, and it carries the
RFC 0006 native decoder. It replaces the frozen 0.2.0a1 wheel. The other five
clients, the workloads, the server, the profiles, randomization, repetitions,
truth, accounting and failure policy all stay the same. The frozen-wheel run
continues separately and unchanged. Candidate and frozen figures come from
different runs and are not paired; any comparison between them is descriptive.

## Purpose and labels

This study records where the product stands end to end against standalone
samtools 1.25 after M13 and before any M14 transport change. It is the
baseline that M14's changes are measured against.

The inherited rule applies. A benefit label needs a paired median ratio of at
most 0.8 with the descriptive bootstrap interval excluding 1. A cost label
needs at least 1.25 with the interval excluding 1. Every cell is reported,
including losses, and each runner is reported separately. This is a synthetic
loopback study and makes no WAN claim. Paced mode is not a WAN.
