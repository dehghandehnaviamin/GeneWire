# Scoped BAM operational contract — alpha candidate 0.1.0a1

D026 adopts this contract as M3's exit for the current alpha cycle. It reuses
[RFC 0002](../rfcs/0002-recoverable-bam-jobs.md) and its source-bound fault evidence.
The original broad distributed-recovery roadmap remains in the next-cycle list.

The consumer is a Python/CLI user retrieving one BAM alignment region for a local
analysis pipeline. This is a supported workflow definition, not evidence of a
production adopter, server completeness or clinical correctness.

- Input is one named reference and zero-based half-open interval. The configured
  htsget reads service must return BAM. No format or whole-file fallback occurs.
- The operator supplies explicit service/data origins and IP pins. HTTPS verifies
  certificates/hostname. Plain HTTP is restricted to explicit loopback test mode.
- `fetch` streams through the supervised BAM filter to a new output. Completion
  requires transport EOF and decoder success; the destination is never overwritten.
- `recover` additionally requires an externally trusted SHA-256 of the exact
  encoded upstream response and a private sibling workspace on a stable local
  POSIX filesystem. It restarts incomplete input and reuses complete verified
  input; it never splices bytes across fresh tickets.
- A nonblocking advisory lock serializes cooperating owners. Version-1 receipts
  bind the request/destination/budgets. Files are private; unknown/unsafe artifacts
  and conflicts fail closed. The caller controls and trusts the parent directory.
- Output acceptance is atomic no-overwrite hard-link admission of the verified
  result. Successful required fsync calls are reported separately from visibility
  and cleanup. A post-link failure may leave an accepted visible output; retry
  reconciles the original inode and receipt. There is no external acknowledgement.
- Downloading restarts; Verified rehashes and decodes; Ready rehashes source/result
  and publishes/reconciles; Committed needs only accepted result/output content
  and safe redundant-file metadata. Releasing/Released verify the accepted result
  and finish source release without network/decode. `source_bytes` stays historical.
- `inspect` changes no job files and issues no requests; host read-access times
  may still change. `clean` preserves verified recovery input/result for incomplete
  jobs, and releases redundant source after acceptance through Releasing/Released.
  It keeps the lock, receipt and output alias. It is not recursive deletion or
  secure erasure and never deletes the public output.
- Cancellation is cooperative. Publication already admitted is preserved. CLI
  SIGINT/SIGTERM wake blocked native reads through a signal pipe and a separate
  dispatcher; Python signal handlers never acquire publication/native locks.
  Reports retain resource cleanup separately, including dispatcher completion.
- Initial limits remain finite: 1 GiB source and output defaults, 64 KiB file
  reads, 4 KiB receipts and bounded directory scanning. CLI config is at most
  64 KiB, owner-private, regular, single-link and not a symlink/FIFO. Decoder
  environment excludes caller credentials and Python injection variables.

Completion means this operation satisfied these gates on the observed host. It
does not establish physical power-loss durability, network-filesystem behavior,
arbitrary descendant reaping after supervisor SIGKILL, a sandbox against a parser
exploit, malicious same-user mutation protection, source completeness, generic
exactly-once side effects or byte-offset/multi-object recovery. Those are separate
contracts and evaluation targets, not silently completed alpha requirements.

## D027 compatibility extensions in the 0.2.0a1 line

The preceding contract describes the 0.1.0a1 htsget base and is unchanged for that
profile. [RFC 0004](../rfcs/0004-independent-bam-batches.md) adds bounded independent
jobs without merged-region semantics. [RFC 0003](../rfcs/0003-trusted-bam-source-manifests.md)
adds explicit externally trusted source versions/length/full and chunk digests.
The immutable-object profile reuses exact validated native HTTP ranges and a
private verified-chunk cache, then replays the complete source through the same
BAM decoder/admission gate. It does not splice fresh htsget responses or change
the version-1 M3 receipt schema. Source identity enters its existing request
fingerprint; changing version/query/encoded identity cannot reuse an old job.
The optional source_cache report distinguishes actual new network bytes, local
prefix reuse and logical retained input. Direct fetch of immutable sources is
Unsupported; use the recoverable workflow. See the [CLI guide](../cli.md) for
executed examples and the [current ledger](../project/STATUS.md) for exact gates.
