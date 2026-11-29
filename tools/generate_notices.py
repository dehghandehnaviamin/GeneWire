"""Retain actual license/notice texts for the two selected Rust target graphs."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import subprocess

from _evidence import source_hashes


TARGETS = ("aarch64-apple-darwin", "x86_64-unknown-linux-gnu")
# Packages published without their license file. The text is retained from the
# package's declared repository at the exact published commit and digest-pinned.
UPSTREAM_LICENSES = {
    ("noodles-bgzf", "0.53.0"): (
        "licenses/noodles-bgzf-0.53.0-LICENSE.txt",
        "https://github.com/zaeleus/noodles/blob/5c808a9a59971c74441d71b69e420c400aeadc53/LICENSE.txt",
        "fabb1552f03c2091f7eac99f3161a07698fd783b2b0ac1001431cd840f65a7a1"),
}


def generate(root):
    packages = {}
    for target in TARGETS:
        data = json.loads(subprocess.check_output(["cargo", "metadata", "--locked", "--offline",
                         "--format-version", "1", "--filter-platform", target], cwd=root))
        nodes = {node["id"]: node for node in data["resolve"]["nodes"]}
        pending = list(data["workspace_members"]); reached = set()
        while pending:
            node = pending.pop()
            if node in reached:
                continue
            reached.add(node)
            pending.extend(edge["pkg"] for edge in nodes[node]["deps"])
        for package in data["packages"]:
            if package["id"] in reached and package.get("source"):
                packages[package["id"]] = package
    groups = defaultdict(list); bodies = {}; inventory = []
    for package in sorted(packages.values(), key=lambda p:(p["name"], p["version"])):
        folder = Path(package["manifest_path"]).parent
        files = {p for p in folder.rglob("*") if p.is_file()
                 and p.name.upper().startswith(("LICENSE", "COPYING", "NOTICE", "COPYRIGHT"))}
        if package.get("license_file"):
            candidate = folder / package["license_file"]
            if candidate.is_file():
                files.add(candidate)
        upstream = UPSTREAM_LICENSES.get((package["name"], package["version"]))
        if not files and upstream:
            retained = root / upstream[0]
            if hashlib.sha256(retained.read_bytes()).hexdigest() != upstream[2]:
                raise RuntimeError("retained upstream license digest mismatch")
            files.add(retained); folder = root
        if not files or not package.get("license"):
            raise RuntimeError("target dependency lacks reviewable license material")
        item = dict(name=package["name"], version=package["version"], declared_license=package["license"],
                    source=f"https://crates.io/crates/{package['name']}/{package['version']}", files=[])
        for path in sorted(files):
            payload = path.read_bytes()
            if len(payload)>2*1024**2:
                raise RuntimeError("license text budget exceeded")
            digest = hashlib.sha256(payload).hexdigest()
            text = payload.decode("utf-8")
            label = f"{package['name']} {package['version']} / {path.relative_to(folder)}"
            groups[digest].append(label);bodies[digest]=text
            item["files"].append(dict(path=str(path.relative_to(folder)),sha256=digest))
        inventory.append(item)
    lines = ["GeneWire third-party Rust license and notice materials", "",
             "Generated from the locked dependency graphs for:", *TARGETS, "",
             "Texts below retain their original authors' terms. They are not relicensed",
             "under GeneWire's Apache-2.0 license. Identical texts are grouped with every",
             "source package/file named. This inventory is not a legal opinion or a",
             "claim that all listed target dependencies are linked into every artifact.", "",
             "Python build/analysis dependencies are installed separately from their",
             "own distributions: maturin 1.16.0 and pysam 0.24.1. Their distributions",
             "retain their own notices and bundled-library terms; they are not embedded",
             "inside GeneWire's wheel.", "", "PACKAGE INVENTORY", ""]
    for item in inventory:
        lines.extend((f"{item['name']} {item['version']} | {item['declared_license']}", item["source"]))
    for digest, labels in sorted(groups.items(),key=lambda value:sorted(value[1])[0]):
        lines.extend(("", "="*72, "Source files:", *sorted(labels), "SHA-256: "+digest, "", bodies[digest].rstrip(), ""))
    return "\n".join(lines)+"\n", inventory


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true")
    parser.add_argument("--inventory",type=Path,required=True)
    args=parser.parse_args();root=Path(__file__).resolve().parents[1]
    text,inventory=generate(root);path=root/"THIRD-PARTY-NOTICES.txt"
    if args.check:
        if path.read_text()!=text:raise SystemExit("Third-party notices differ from the selected locked target graphs")
    else:path.write_text(text)
    args.inventory.write_text(json.dumps(dict(targets=TARGETS,packages=inventory,packages_count=len(inventory),
                                             implementation_file_sha256=source_hashes()),indent=2)+"\n")
    print(f"Retained actual license material for {len(inventory)} target dependency packages")
