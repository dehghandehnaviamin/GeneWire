# M13–M14 execution plan

State: approved planning sequence after M12's verified no-go, 2026-11-29.
This is not an implementation or a performance claim.

## M13 — measured local data efficiency

1. Freeze the M12-reverted baseline and source hashes; preserve public 0.2 bytes.
2. Implement only RFC 0005's opt-in immutable-source `until_verified` retention
   choice. Keep `until_clean` as the default and do not alter destination or
   accepted-output ownership.
3. Qualify both choices with full BAM truth, fresh-process SIGKILL/EIO,
   cancellation, lock/type/layout/receipt conflicts, interrupted-prefix resume,
   zero-network verified reuse and unchanged accepted inode.
4. Build exact artifacts and measure paired default/opt-in storage, elapsed, CPU,
   RSS, network and retry work on Linux/macOS. A scoped benefit needs the
   predeclared 20% rule; otherwise revert and retain the no-go.

## M14 — qualified efficiency envelope

Start only after M13 has a qualified artifact or documented no-go.

1. Freeze the selected artifact, workload, source/tool hashes and randomized
   matrix before runs.
2. Re-run applicable standalone samtools, HTSlib/indexed, htsget and
   immutable-recovery controls with every cell, failure and regression retained.
3. Report latency, CPU, sampled RSS, requests/body bytes, unique payload,
   retained source bytes and retry work together; label unavailable physical-I/O
   metrics as unavailable.
4. Require exact artifact/download/public-install checks on Linux/macOS. Claim a
   competitive benefit only where the matching matrix supports it; claim multiple
   benefits only when two independent dimensions pass the 20% rule.

After M14, replan from observed results rather than assuming an M15 feature.
