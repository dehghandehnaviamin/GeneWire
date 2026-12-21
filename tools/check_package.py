"""Build an sdist-derived wheel and exercise its isolated installed interface."""
import argparse
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
import venv
import zipfile

from _evidence import source_hashes

BACKEND = "build_backend/genewire_build_backend.py"
DECODER = "genewire-bam-filter"
FETCH = "genewire-fetch"
# Strings only the fault-injection test build of genewire-fetch contains.
FAULT_MARKERS = (b"GENEWIRE_FETCH_FAULT_", b"genewire-fetch-fault-injection-build")
NATIVE_MAGIC = {b"\x7fELF": "ELF", b"\xcf\xfa\xed\xfe": "Mach-O 64-bit", b"\xca\xfe\xba\xbe": "Mach-O universal"}


def packaged_executable(archive, wheel_name, name=DECODER):
    """Check a wheel executable entry (the decoder or genewire-fetch): a regular
    0755 native file for the wheel's platform tag, free of fault-injection seams."""
    info = archive.getinfo("genewire/" + name)
    mode = info.external_attr >> 16
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o755:
        raise RuntimeError(f"wheel {name} is not a regular 0755 file")
    payload = archive.read(info)
    kind = NATIVE_MAGIC.get(payload[:4])
    tag = wheel_name.removesuffix(".whl").rsplit("-", 1)[-1]
    expected = "ELF" if tag.startswith(("manylinux", "linux")) else "Mach-O" if tag.startswith("macosx") else None
    if kind is None or expected is None or not kind.startswith(expected):
        raise RuntimeError(f"wheel {name} is not a native executable for the wheel platform")
    if any(marker in payload for marker in FAULT_MARKERS):
        raise RuntimeError(f"wheel {name} contains a fault-injection seam")
    observed = dict(wheel_entry=info.filename, mode=oct(stat.S_IMODE(mode)), format=kind, platform_tag=tag,
                    bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(), built_from_sdist=True,
                    fault_injection_marker_absent=True)
    if expected == "ELF":
        # maturin audits only the extension. The executables must not need a
        # newer glibc than the manylinux tag the wheel advertises.
        advertised = [int(m.group(1)) for t in tag.split(".") if (m := re.fullmatch(r"manylinux_2_(\d+)_\w+", t))]
        versions = [int(v) for v in re.findall(rb"GLIBC_2\.(\d+)", payload)]
        if not advertised:
            raise RuntimeError("Linux wheel lacks a manylinux_2_x platform tag")
        if not versions or max(versions) > min(advertised):
            raise RuntimeError(f"wheel {name} glibc requirement exceeds the wheel platform tag")
        observed["max_glibc_symbol_version"] = f"2.{max(versions)}"
    return observed


def packaged_decoder(archive, wheel_name):
    return packaged_executable(archive, wheel_name, DECODER)


def packaged_fetch(archive, wheel_name):
    return packaged_executable(archive, wheel_name, FETCH)


# Runs in the clean installation after the locked analysis extra: one loopback
# htsget fetch through the installed genewire-fetch and `genewire fetch`.
FETCH_CHECK = r'''
import base64, hashlib, json, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import genewire, pysam
fetch = Path(genewire.__file__).resolve().parent / "genewire-fetch"
console = Path(sys.executable).parent / "genewire"
with TemporaryDirectory() as directory:
    root = Path(directory)
    source = root / "source.bam"
    with pysam.AlignmentFile(str(source), "wb", header={"HD": {"VN": "1.6", "SO": "coordinate"},
                                                       "SQ": [{"SN": "chrSynthetic", "LN": 1000}]}) as bam:
        for name, start in (("A", 0), ("B", 99), ("C", 100)):
            record = pysam.AlignedSegment()
            record.query_name, record.query_sequence, record.flag = name, "A", 0
            record.reference_id, record.reference_start, record.mapping_quality = 0, start, 60
            record.cigar = [(0, 1)]
            bam.write(record)
    payload = source.read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if self.path.startswith("/reads/"):
                body = json.dumps({"htsget": {"format": "BAM", "urls": [
                    {"url": "data:;base64," + base64.b64encode(payload[:8]).decode()},
                    {"url": origin + "/block"}]}}).encode()
            else:
                body = payload[8:]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}"
    results = {}
    for label, argv in (("native", [str(fetch)]), ("python", [str(console), "fetch"])):
        job = root / label
        job.mkdir()
        config = job / "job.json"
        config.write_text(json.dumps({"version": 1, "service": origin + "/reads/",
                                      "destinations": {origin: {"addresses": ["127.0.0.1"]}},
                                      "object_id": "synthetic", "reference": "chrSynthetic", "start": 99,
                                      "end": 101, "destination": "output.bam", "loopback_http_for_tests": True}))
        config.chmod(0o600)
        process = subprocess.run(argv + ["--config", str(config)], cwd=job, capture_output=True, timeout=60)
        report = json.loads(process.stdout)
        assert process.stderr == b"" and process.returncode == 0 and report["ok"], (label, process.returncode)
        results[label] = hashlib.sha256((job / "output.bam").read_bytes()).hexdigest()
    server.shutdown()
    print(json.dumps({"native_ok": True, "identical_to_python": results["native"] == results["python"],
                      "output_sha256": results["native"]}))
'''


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
    # Sdists normalize file timestamps. Sharing an older target directory can
    # therefore reuse stale native objects even when extracted source bytes
    # changed. Qualify each archive in a fresh target without deleting user cache.
    # uv builds the sdist, then the wheel from that extracted sdist, through the
    # in-tree PEP 517 backend: maturin's extension plus the decoder executable.
    # A bare --compatibility keeps maturin's default platform tag selection.
    with TemporaryDirectory(prefix='genewire-artifact-build-') as build_directory:
        target = shlex.quote(str(Path(build_directory) / 'target'))
        build_environment = dict(environment, MATURIN_PEP517_ARGS=f"--locked --offline --target-dir {target} --compatibility",
                                 PATH=os.pathsep.join((str(maturin.parent), environment.get("PATH", os.defpath))))
        build = subprocess.run([uv, "build", "--no-build-isolation", "--offline", "--python", sys.executable,
                                "--out-dir", str(artifacts), str(root)],
                               cwd=root, env=build_environment, capture_output=True, timeout=1800)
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
                    "LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.txt", BACKEND,
                    "crates/genewire-bam/Cargo.toml", "crates/genewire-bam/src/bin/genewire-bam-filter.rs",
                    "crates/genewire-fetch/Cargo.toml", "crates/genewire-fetch/build.rs",
                    "crates/genewire-fetch/src/main.rs", "crates/genewire-fetch/src/lib.rs")
        if not all(any(n.endswith("/" + item) for n in names) for item in required):
            raise RuntimeError("incomplete source archive")
        # Both executables are compiled from source in every wheel build; never shipped prebuilt.
        if any(n.endswith((".bam", ".so", ".dylib", ".pem", ".key", "/" + DECODER)) for n in names) or any(
                m.isfile() and m.name.endswith("/" + FETCH) for m in members):
            raise RuntimeError("unexpected private/generated source archive content")
        sources=[* (root/'python/genewire').glob('*.py'),* (root/'crates').rglob('*.rs'), root/BACKEND]
        for path in sources:
            relative=str(path.relative_to(root))
            matches=[m for m in members if m.name.endswith('/'+relative)]
            if len(matches)!=1 or archive.extractfile(matches[0]).read()!=path.read_bytes():
                raise RuntimeError('source archive differs from qualified source bytes')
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
        if not all(name in names for name in ("genewire/cli.py", "genewire/_demo.py", "genewire/jobs.py", "genewire/batch.py", "genewire/manifests.py", "genewire/_manifest_client.py", "genewire/_source_cache.py", "genewire/_resume_demo.py")):
            raise RuntimeError("missing wheel modules")
        for path in (root/'python/genewire').glob('*.py'):
            if archive.read(str(path.relative_to(root/'python')))!=path.read_bytes():
                raise RuntimeError('wheel Python source differs from qualification inputs')
        decoder = packaged_decoder(archive, wheel.name)
        fetch = packaged_fetch(archive, wheel.name)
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
        check = '''import genewire,hashlib,importlib.metadata,json,os,stat,subprocess,sys
from pathlib import Path
assert Path(genewire.__file__).is_relative_to(Path(sys.prefix))
from genewire._native import NativeClient
assert hasattr(NativeClient,'open_range') and hasattr(NativeClient,'validate_range')
from genewire import analysis
decoder=Path(analysis._decoder_path())
assert decoder.parent==Path(genewire.__file__).resolve().parent and decoder.is_relative_to(Path(sys.prefix).resolve())
mode=os.lstat(decoder).st_mode
assert stat.S_ISREG(mode) and os.access(decoder,os.X_OK)
usage=subprocess.run([str(decoder)],capture_output=True,timeout=30,env={})
assert usage.returncode==1 and usage.stdout==usage.stderr==b''
fetch=decoder.parent/"genewire-fetch"
fetch_mode=os.lstat(fetch).st_mode
assert stat.S_ISREG(fetch_mode) and os.access(fetch,os.X_OK)
version=subprocess.run([str(fetch),"--version"],capture_output=True,timeout=30,env={})
assert version.returncode==0 and version.stderr==b''
print(json.dumps({"version":importlib.metadata.version("genewire"),"installed_outside_checkout":True,
                  "decoder":{"regular_executable":True,"inside_installed_package":True,"mode":oct(stat.S_IMODE(mode)),
                             "sha256":hashlib.sha256(decoder.read_bytes()).hexdigest(),"usage_error_silent":True},
                  "fetch":{"regular_executable":True,"inside_installed_package":True,"mode":oct(stat.S_IMODE(fetch_mode)),
                           "sha256":hashlib.sha256(fetch.read_bytes()).hexdigest(),
                           "version":version.stdout.decode().strip()}}))
'''
        installed = json.loads(execute([str(python), "-c", check]))
        if installed.pop("decoder")["sha256"] != decoder["sha256"]:
            raise RuntimeError("installed decoder differs from the wheel entry")
        decoder["installed_regular_executable_inside_package"] = True
        installed_fetch = installed.pop("fetch")
        if installed_fetch["sha256"] != fetch["sha256"]:
            raise RuntimeError("installed genewire-fetch differs from the wheel entry")
        fetch["installed_regular_executable_inside_package"] = True
        if (installed["version"] != expected or installed_fetch["version"] != expected
                or execute([str(command), "--version"]).decode().strip() != expected):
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
        # One loopback fetch through each installed entry point (RFC 0009 F31).
        fetch_check = json.loads(execute([str(python), "-c", FETCH_CHECK], timeout=120))
        if not fetch_check["native_ok"] or not fetch_check["identical_to_python"]:
            raise RuntimeError("installed genewire-fetch loopback fetch failed")
        fetch["installed_loopback_fetch"] = fetch_check
        batch_demo = json.loads(execute([str(command), "batch-demo", "--directory", str(clean / "batch-demo")], timeout=210))
        if not batch_demo['ok'] or not batch_demo['report']['complete_analysis'] or batch_demo['report']['new_requests_on_retry'] != 0:
            raise RuntimeError('installed batch analysis failed')
        resume_demo=json.loads(execute([str(command),'resume-demo','--directory',str(clean/'resume-demo')],timeout=240))
        resume=resume_demo['report']
        if (not resume_demo['ok'] or not resume['full_record_digest_matched'] or resume['records']!=8000
                or resume['bytes_reused']!=65536 or resume['new_network_bytes']!=resume['source_bytes']-65536
                or resume['new_requests_after_release']!=0 or not resume['output_identity_preserved']):
            raise RuntimeError('installed immutable resume workflow failed')
        observations = dict(installed=installed, console_version_matched=True,
                            fresh_isolated_build_target=True,archive_source_bytes_matched=True,
                            wheel_python_source_bytes_matched=True,installed_native_range_api=True,
                            packaged_native_decoder_qualified=True, packaged_native_decoder=decoder,
                            packaged_native_fetch_qualified=True, packaged_native_fetch=fetch,
                            core_does_not_require_pysam=bool(missing),
                            analysis_installed_with_locked_hashes=True,
                            batch_demo=batch_demo['report'],
                            resume_demo=resume,
                            demo=demo["report"])
    artifact_paths=(wheel,source,artifacts/"analysis-requirements.txt")
    (artifacts/"SHA256SUMS").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in artifact_paths))
    return dict(successful=True, version=expected, python=platform.python_version(), platform=platform.platform(), rustc=rustc,
                method="uv build (sdist, then wheel from the extracted sdist) through the in-tree maturin backend, --locked --offline with a fresh isolated target; decoder and genewire-fetch executables compiled from the sdist and checked in the wheel and installation, genewire-fetch with one loopback fetch byte-identical to the Python entry point; exact archive/wheel Python and archive Rust source bytes checked; wheel installed outside checkout with locked analysis extra",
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
