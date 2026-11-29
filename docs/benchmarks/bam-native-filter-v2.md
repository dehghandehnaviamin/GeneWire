# M13 native BAM filter component protocol, version 2

Declared on 2026-11-29, before any version 2 trial. This amends
[version 1](bam-native-filter.md), which stays unchanged because its
retained evidence is bound to its digest. Everything not named here is
inherited from version 1: workload, methods, truth, warmups, rounds, seed and
the effect rule.

## Why version 1 is amended

The first Linux run of version 1 (CI run 46286821703, ubuntu-latest) reported
the same peak RSS for all five methods within each query, rising from 39.6 to
469.7 MiB across queries. Linux keeps `ru_maxrss` across `fork` and `execve`,
so each child inherited the high-water mark of the large Python parent that had
just run the truth scans. Version 1's Linux RSS figures are therefore invalid
and are not reported as results. Its Linux elapsed and CPU figures are not
affected by this, because a child's CPU time starts from zero. The macOS
figures showed method-specific values and are retained as version 1 results.

## Changes

1. **Launcher.** Every trial, including validation, runs through
   `tools/rusage_launch.c`, a small benchmark-only C program built with the
   host `cc -O2`. It forks, execs the method with the inherited stdio and
   environment, and reaps it with `wait4`. It records the child's user+system
   CPU, raw `ru_maxrss` and exit status. Its source and binary digests and the
   compiler identity are part of the report.
2. **Elapsed time.** This is the launcher's monotonic time from just before
   `fork` to the reap. Python process start-up for the launcher itself is
   excluded for every method alike.
3. **RSS floor.** Before the queries, two warmups and ten measured trials of
   `/usr/bin/true` run through the same launcher. Their median and maximum peak
   RSS are reported as the floor. A method's RSS figure means "at most the
   larger of the floor and its own peak". An RSS comparison is reported only
   when both methods' medians are above the floor maximum. Otherwise, the
   report says the floor bounds the figure.

## Limits

Version 1's limits apply. In addition, the launcher floor depends on the host
C library and kernel. Version 1 and version 2 elapsed figures are not paired
with each other.
