# M11 accounting addendum, version 2

State: declared before a full version-2 matrix, 2026-11-29. This addendum uses
the unchanged workloads, six clients, randomization, repetitions, output truth
and 20% descriptive comparison rule in the [original protocol](bam-efficiency.md).
Reports bind both documents by SHA-256.

Override the original interpretation of the kernel/combined RSS fields:

- Kernel max RSS is a child process-lifetime statistic. On kernels such as Linux
  it can retain the previous address-space high-water mark across exec; it is
  neither a concurrent process-tree sum nor a post-exec memory estimate.
- Keep raw kernel max and its maximum with sampled tree RSS as diagnostics only.
  The combined field is named `rss_diagnostic_max_bytes`, with no bound claim.
  Neither diagnostic may create benefit/cost ranking labels.
- Keep the common two-millisecond simultaneous tree samples as observations,
  with their sampling/short-peak limitations. Do not present them as exact
  physical allocation or a universal peak bound across invocation strategies.

The complete earlier macOS study and its original source/protocol snapshot remain
unchanged, including its original diagnostic ratios. Interpretation notes retain
all primary RSS losses; this addendum does not erase adverse results or qualify
a new product version. The [Linux exec implementation](https://github.com/torvalds/linux/blob/master/fs/exec.c)
and [resource-accounting documentation](https://man7.org/linux/man-pages/man2/getrusage.2.html)
explain why a single kernel high-water statistic is insufficient for tree claims.
