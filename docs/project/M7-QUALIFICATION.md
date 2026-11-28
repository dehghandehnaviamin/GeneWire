# M7 comparative qualification and public alpha

Snapshot: 2026-11-29. D027 publication is authorized. Public upload and independent
registry installation are verified below; publisher registration alone was not publication.

Source `7d82d534fd8f757999b9a29db6fd561f6665cfe9` passed
[workflow 46187225194](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46187225194)
on the observed Ubuntu x86_64 and macOS arm64 runners. Each passed 47 Rust and
113 Python/native tests without skips; the 65-case job harness repeats a subset.
All ten JSON gates passed, including 192 actual installed-wheel comparative
observations per runner. Twenty raw reports, four GitHub ZIP digests and eight
candidate files match 58 frozen source inputs. Embedded Rust standard-library
revision matches pinned 1.93.0. No warnings; macOS has only its capacity notice.
[Immutable raw evidence](evidence/ci-46187225194/summary.json) and the
[complete comparison](../benchmarks/bam-alpha.md) preserve costs and negative
results. No general speed or memory advantage over indexed HTSlib is established.

The earlier df6ffa5 workflow 46186079118 also completed successfully; the final
qualification above supersedes it for publication and includes the comparative
CI gate and actual publication tooling. Historical 915237e measurements are
retained with their own method/artifact identity.

The owner authenticated PyPI and approved the specific pending publisher:
project `genewire`, repository `dehghandehnaviamin/GeneWire`, workflow `publish.yml`,
environment `pypi`. Its pending registration was visibly verified. The GitHub
environment restricts deployment branches to main. No API token was collected.
The pending entry does not reserve the name. The workflow selects exact qualified
bytes, refuses differing existing registry files, and verifies an isolated public
installation and synthetic lifecycle on both observed targets after upload.

Publish two original wheels and the Ubuntu source archive as 0.1.0a1, retaining
checksums, locked analysis requirements and provenance. Do not rebuild or reuse
that version for M8–M10 changes. Registry truth and post-upload results will be
recorded after they are observed. No beta, CRAM or production deployment claim.

## Observed public distribution

[Publication run 46199737027](https://github.com/dehghandehnaviamin/GeneWire/actions/runs/46199737027)
completed successfully: OIDC upload and both independent public-install jobs.
The [GitHub prerelease](https://github.com/dehghandehnaviamin/GeneWire/releases/tag/v0.1.0a1)
and [PyPI 0.1.0a1](https://pypi.org/project/genewire/0.1.0a1/) expose exactly the
three qualified distributions. Public download hashes match qualification.
CPython 3.14 on both observed targets installed from PyPI with locked hashes,
proved imports outside the checkout, ran the installed synthetic lifecycle with
B/C/D truth, and made zero requests after source release. The publication source
is de56dfa; software bytes remain those of qualified 7d82d53. All three ZIP
hashes and four raw provenance/install files are
[archived](evidence/pypi-0.1.0a1/summary.json). M7's scoped exit is complete.
No other interpreter/platform, stable support or general performance lead follows.
