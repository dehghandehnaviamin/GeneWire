# Working on GeneWire

## Phase boundaries

This repository begins with documentation and assets only. Do not begin research,
protocol specification, or application development until the owner approves the
verified bootstrap. Then follow the approved milestone sequence in `ROADMAP.md`.
An initial push alone is not permission to start the next phase.

The owner approved M0 on 2026-11-26 and selected regional retrieval/streaming,
a Rust core and possible Python high-level integration. After M0 publication,
the owner instructed continuation into reuse-first M1 design. RFC 0001 and the
M1 contracts are the design basis for a local M2 prototype. The owner then
instructed local continuation and delegated product/business decisions. Proceed
with local implementation and checks; do not push, publish or deploy until later
authorization. Record choices and evidence in the decision register and M2 ledger.

On 2026-11-27 the owner explicitly authorized merging all prepared branches into
main and pushing main. That authorization covers the existing research, design,
prototype and accompanying publication-status updates; later unrelated pushes,
releases and deployments still require authorization.

The owner subsequently instructed continuing development and will arrange the
final university review. Continue local M2 engineering and prepare reproducible
evidence; do not treat the deferred review as scientific sign-off or a release
approval. Remote publication remains outside this later development instruction.

After the M2 follow-up plan, the owner explicitly approved completing resource
and process-failure checks, committing/pushing the prepared M2 changes, and
running CI on 2026-11-27. This authorization includes necessary CI fixes and
evidence/status updates on main. It does not authorize a release or deployment.

After the narrow M2 exit and Node.js 24 CI migration, the owner explicitly
instructed starting M3 recovery work. Continue local design, implementation and
failure checks for the verified BAM job subset in RFC 0002. Record evidence and
limits in the M3 ledger; do not infer M3 remote publication or release approval
from the earlier M2 push authorization.

The owner then explicitly approved pushing the prepared M3 increment and running
Linux/macOS CI. This includes necessary CI fixes and accompanying evidence/status
updates. Follow the runs to completion; no release or deployment is authorized.

The owner subsequently clarified that university/scientific review is an optional
side task after a complete stable version, not a development, milestone or
release prerequisite. Do not repeat it in routine progress/final messages.
Continue engineering with explicit automated correctness evidence and honest
scope; this instruction does not turn untested behavior into verified behavior.

The owner then authorized autonomous continuation without repeated confirmation,
through the remaining defined engineering work until further progress requires
milestone replanning. Make routine product/implementation decisions, commit/push
checked increments and follow CI to completion under this instruction. Preserve
phase sequence and evidence gates; do not invent missing acceptance criteria or
claim production/release readiness from unfinished qualification.

On 2026-11-28 the owner approved the proposed milestone redefinition and all
implementation decisions without further confirmation: M3 fixes the existing
single-region BAM operational contract; M4 delivers the complete CLI/example;
M5 qualifies real wheel/source artifacts on the observed Linux/macOS targets;
M6 prepares the alpha with measured workloads, dependency/security review and
release documentation. Commit/push checked work, fix CI and retain evidence.
This is alpha preparation, not production deployment or publication to a package
registry. Broader formats and generic/offset recovery remain a later cycle.

On 2026-11-28 the owner instructed completing the next cycle through M10,
including the benchmark-first correction. D027 defines M7 competitive BAM
measurements and public alpha distribution, M8 bounded independent-job batch
execution, M9 externally trusted source manifests, and M10 validated partial
HTTP-range recovery for immutable manifest sources. The owner authorizes the
necessary implementation/product decisions, commits/pushes, CI, GitHub releases
and PyPI publication of qualified artifacts. Preserve exact published version
bytes; do not assume absent registry/account authentication. Continue independent
engineering if an external account connection is missing. M11/CRAM and M12/beta
are outside this instruction. No production deployment or private genomic data.

On 2026-11-29 the owner additionally instructed autonomous milestone replanning
and continued implementation after M10, focused on measurable efficiency and
multiple competitive benefits. Keep GitHub current where needed. Finish the
current gates first, then record the next concrete evidence-based cycle before
implementation; retain negative results and tradeoffs rather than assuming wins.

Later on 2026-11-29 the owner set the goals of measured competitive speed and
efficiency plus academic presentability, and approved D030's M13–M17 cycle with
implementation decisions at the maintainer's discretion. Commit/push checked
increments and follow CI under the earlier instructions. Scoped claims only:
the evidence gates and the retention of losses do not change.

Read `docs/project/STATUS.md`, `docs/project/TASKS.md`,
`docs/project/DECISIONS.md`, `CONTRIBUTING.md`, and `SECURITY.md` before work.
Keep status, roadmap, architecture diagrams, and contributor instructions aligned
with observed behavior. Label concepts and proposed interfaces explicitly.

## Work safely and honestly

- Inspect Git state and preserve existing work, history, and remotes.
- Never force-push or rewrite public history without explicit permission.
- Obtain owner approval for later remote pushes unless already authorized.
- Never add secrets, credentials, private genomic data, or machine-specific files.
- Prefer synthetic examples and retain source attribution and license notices.
- Do not invent benchmarks, tests, CI status, releases, contributors, or endorsements.
- Do not document install or development commands before they work.
- Keep changes small; use Conventional Commits and inspect the staged diff.
- Validate Markdown links, SVG structure, and rendered assets for documentation work.
- Future implementation changes require relevant behavior and failure-path checks.

## Tools and assets

Use `rg` for searches. Prefix shell commands with `rtk` where available; use
`rtk proxy` for commands without a specialized wrapper. Follow applicable local
environment instructions without committing machine-specific absolute paths.

SVG is the editable source of truth for visual assets. Retain accessible titles
and descriptions, fixed theme-safe surfaces, and readable labels. Regenerate
corresponding PNGs after visual changes and inspect actual renders. Keep temporary
rendering and validation scripts outside the repository during bootstrap.
