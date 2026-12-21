"""Bind local evaluation reports to implementation inputs without a commit cycle."""
import hashlib
from pathlib import Path, PurePosixPath
import subprocess

ROOT_FILES = ("Cargo.toml", "Cargo.lock", "pyproject.toml", "uv.lock",
              "docs/spec/vectors/cases.json", "docs/spec/vectors/coverage-map.json",
              "LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.txt", "README.md",
              "docs/project/SECURITY-REVIEW-ALPHA.md", "docs/spec/bam-operational-contract.md")
SOURCE_FOLDERS = ("build_backend", "crates", "python", "tests", "tools")
SOURCE_SUFFIXES = {".c", ".rs", ".py", ".toml"}


def source_hashes() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    paths = [root / name for name in ROOT_FILES]
    for folder in SOURCE_FOLDERS:
        paths.extend(path for path in (root / folder).rglob("*")
                     if path.suffix in SOURCE_SUFFIXES)
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(paths)}


def selected(relative: str) -> bool:
    """Whether source_hashes() binds this repository-relative POSIX path."""
    path = PurePosixPath(relative)
    return relative in ROOT_FILES or (len(path.parts) > 1 and path.parts[0] in SOURCE_FOLDERS
                                      and path.suffix in SOURCE_SUFFIXES)


def tree_source_hashes(repository: Path, commit: str) -> dict[str, str]:
    """source_hashes() as a clean checkout of `commit` would compute it, read from Git objects."""
    def git(*args, data=None):
        return subprocess.run(["git", "-C", str(repository), *args], input=data, check=True,
                              capture_output=True, timeout=60).stdout
    entries = []
    for record in git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        mode, kind, digest = meta.decode().split()
        name = name.decode()
        if kind == "blob" and selected(name):
            entries.append((name, digest))
    output = git("cat-file", "--batch", data="".join(d + "\n" for _, d in entries).encode())
    hashes, offset = {}, 0
    for name, digest in entries:
        end = output.index(b"\n", offset)
        reported, kind, size = output[offset:end].decode().split()
        if reported != digest or kind != "blob":
            raise RuntimeError("unexpected Git object for " + name)
        start = end + 1; offset = start + int(size) + 1
        hashes[name] = hashlib.sha256(output[start:start + int(size)]).hexdigest()
    return dict(sorted(hashes.items()))
