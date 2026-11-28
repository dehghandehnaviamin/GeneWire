"""Build an sdist-derived wheel and exercise its isolated installed interface."""
import argparse
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
import venv
import zipfile

from _evidence import source_hashes


def run(artifacts):
    root = Path(__file__).resolve().parents[1]
    artifacts.mkdir(mode=0o700, parents=False, exist_ok=False)
    maturin = Path(sys.executable).parent / "maturin"
    uv = shutil.which("uv")
    if not maturin.is_file() or uv is None:
        raise RuntimeError("locked build tools are required")
    environment = {k:v for k,v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    environment["PYTHONNOUSERSITE"] = "1"
    rustc = dict(line.split(": ", 1) for line in subprocess.check_output(
        ["rustc", "-Vv"], cwd=root, env=environment, text=True, timeout=30).splitlines()[1:] if ": " in line)
    build = subprocess.run([str(maturin), "build", "--sdist", "--release", "--locked", "--offline",
                            "--interpreter", sys.executable, "--target-dir", str(root / "target"),
                            "--out", str(artifacts)], cwd=root, env=environment, capture_output=True, timeout=1200)
    if build.returncode:
        (artifacts / "build.log").write_bytes(build.stdout + build.stderr)
        raise RuntimeError("sdist-derived wheel build failed; local build.log retained")
    wheels = list(artifacts.glob("*.whl")); sources = list(artifacts.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sources) != 1:
        raise RuntimeError("expected one wheel and one source archive")
    wheel, source = wheels[0], sources[0]
    expected = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    with tarfile.open(source) as archive:
        members = archive.getmembers()
        names = [m.name for m in members]
        if any(Path(n).is_absolute() or ".." in Path(n).parts for n in names):
            raise RuntimeError("unsafe source archive path")
        if any(m.issym() or m.islnk() for m in members):
            raise RuntimeError("unexpected source archive link")
        required = ("pyproject.toml", "Cargo.lock", "python/genewire/cli.py", "python/genewire/_demo.py",
                    "LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.txt")
        if not all(any(n.endswith("/" + item) for n in names) for item in required):
            raise RuntimeError("incomplete source archive")
        if any(n.endswith((".bam", ".so", ".dylib", ".pem", ".key")) for n in names):
            raise RuntimeError("unexpected private/generated source archive content")
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        metadata_file = next(n for n in names if n.endswith(".dist-info/METADATA"))
        package_metadata = BytesParser().parsebytes(archive.read(metadata_file))
        if package_metadata["Version"] != expected or package_metadata["License-Expression"] != "Apache-2.0":
            raise RuntimeError("wheel metadata mismatch")
        if "3.14" not in package_metadata["Requires-Python"] or "3.15" not in package_metadata["Requires-Python"]:
            raise RuntimeError("support metadata mismatch")
        for name in ("LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.txt"):
            entry = next((n for n in names if n.endswith(".dist-info/licenses/" + name)), None)
            if entry is None or archive.read(entry) != (root / name).read_bytes():
                raise RuntimeError("missing/changed wheel license material")
        if not all(name in names for name in ("genewire/cli.py", "genewire/_demo.py", "genewire/jobs.py", "genewire/batch.py", "genewire/manifests.py", "genewire/_manifest_client.py")):
            raise RuntimeError("missing wheel modules")
    with TemporaryDirectory(prefix="genewire-clean-install-") as directory:
        clean = Path(directory); venv_path = clean / "environment"
        venv.EnvBuilder(with_pip=False).create(venv_path)
        python = venv_path / "bin/python"; command = venv_path / "bin/genewire"
        def execute(arguments, *, expected_code=0, timeout=180):
            result = subprocess.run(arguments, cwd=clean, env=environment, capture_output=True, timeout=timeout)
            if result.returncode != expected_code:
                raise RuntimeError("isolated installation/interface check failed")
            return result.stdout
        execute([uv, "pip", "install", "--python", str(python), "--no-index", "--no-deps", str(wheel)])
        check = '''import genewire,importlib.metadata,json,sys
from pathlib import Path
assert Path(genewire.__file__).is_relative_to(Path(sys.prefix))
print(json.dumps({"version":importlib.metadata.version("genewire"),"installed_outside_checkout":True}))
'''
        installed = json.loads(execute([str(python), "-c", check]))
        if installed["version"] != expected or execute([str(command), "--version"]).decode().strip() != expected:
            raise RuntimeError("installed version mismatch")
        execute([str(command), "--help"])
        # Installing the core must not silently install the optional decoder.
        missing = execute([str(python), "-c", "import importlib.util; assert importlib.util.find_spec('pysam') is None; print('optional analysis absent')"])
        requirements = clean / "analysis-requirements.txt"
        export = subprocess.run([uv, "export", "--locked", "--no-dev", "--extra", "analysis", "--no-emit-project", "--no-header", "--no-annotate",
                                 "--output-file", str(requirements)], cwd=root, env=environment, capture_output=True, timeout=60)
        if export.returncode:
            raise RuntimeError("locked analysis requirement export failed")
        execute([uv, "pip", "install", "--python", str(python), "--require-hashes", "-r", str(requirements)])
        shutil.copyfile(requirements, artifacts / "analysis-requirements.txt")
        demo = json.loads(execute([str(command), "demo", "--directory", str(clean / "demo")], timeout=260))
        if not demo["ok"] or demo["report"]["records"] != ["B", "C", "D"] or not demo['report']['manifest_verified']:
            raise RuntimeError("installed console lifecycle failed")
        batch_demo = json.loads(execute([str(command), "batch-demo", "--directory", str(clean / "batch-demo")], timeout=210))
        if not batch_demo['ok'] or not batch_demo['report']['complete_analysis'] or batch_demo['report']['new_requests_on_retry'] != 0:
            raise RuntimeError('installed batch analysis failed')
        observations = dict(installed=installed, console_version_matched=True,
                            core_does_not_require_pysam=bool(missing),
                            analysis_installed_with_locked_hashes=True,
                            batch_demo=batch_demo['report'],
                            demo=demo["report"])
    artifact_paths=(wheel,source,artifacts/"analysis-requirements.txt")
    (artifacts/"SHA256SUMS").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in artifact_paths))
    return dict(successful=True, version=expected, python=platform.python_version(), platform=platform.platform(), rustc=rustc,
                method="maturin --sdist --release --locked --offline; wheel installed in isolated venv outside checkout; locked analysis extra",
                limits="observed runner/interpreter only; wheel tags are not broad platform qualification; no registry upload",
                implementation_file_sha256=source_hashes(), observations=observations,
                artifacts=[dict(name=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest(), bytes=p.stat().st_size)
                           for p in (*artifact_paths, artifacts/"SHA256SUMS")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True, help="New artifact directory")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.artifacts.resolve())
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print("Source-derived wheel, isolated installation and installed CLI lifecycle passed")
