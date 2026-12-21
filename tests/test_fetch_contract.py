"""RFC 0009 shared fetch contract corpus, run against one or two entry points.

Cases live in tests/fetch_contract/ (see its README). By default they run
against `python -m genewire fetch`. Setting GENEWIRE_FETCH_UNDER_TEST to an
executable (the future native `genewire-fetch`) runs every case against both
entry points, checks each against its expectations and compares exit code and
stdout bytes, except for the documented differences named in the cases.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

import genewire
import pysam

# Sibling test modules, also when run as `python -m unittest tests.<module>`.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_python_stream import service, write_bam

CORPUS = Path(__file__).parent / "fetch_contract"
UNDER_TEST = os.environ.get("GENEWIRE_FETCH_UNDER_TEST")
TOKEN_PREFIX = "GENEWIRE_CONTRACT_"
# Differences an entry point may declare. Anything else must match exactly.
DOCUMENTED_DIFFERENCES = frozenset((
    "J1-argument-grammar",  # each entry point documents its own argument grammar
    "J1-help-text",         # argparse help versus fixed native text
    "J7-manifest-keys",     # native phase 1 refuses any manifest key as Unsupported
))
# Report fields whose values depend on transport timing/segmentation, not on the
# contract. They are compared for presence and type only.
VOLATILE = (("report", "transport", "memory", "largest_http_fragment_bytes"),
            ("report", "transport", "memory", "peak_payload_bytes"))
P5 = ("report", "transport", "memory", "python_output_copy_bytes")
PACKAGE = Path(genewire.__file__).resolve().parent
DECODER = "genewire-bam-filter"
FETCH = "genewire-fetch"
BASE = {"version": 1, "service": "{origin}/reads/", "destinations": {"{origin}": {"addresses": ["127.0.0.1"]}},
        "object_id": "synthetic", "reference": "chrSynthetic", "start": 99, "end": 101,
        "destination": "output.bam", "loopback_http_for_tests": True}


def entry_points():
    entries = [("python", [sys.executable, "-m", "genewire", "fetch"])]
    if UNDER_TEST:
        entries.append(("native", [str(Path(UNDER_TEST).absolute())]))
    return entries


def load_cases():
    cases = []
    for path in sorted((CORPUS / "cases").glob("*.json")):
        family = json.loads(path.read_text(encoding="utf-8"))
        for case in family["cases"]:
            case.setdefault("rfc", family.get("rfc", []))
            cases.append(case)
    addresses = json.loads((CORPUS / "addresses.json").read_text(encoding="utf-8"))
    # Generated P3 cases: an accepted address passes every J3 check and stops
    # at the destination-exists gate; a rejected one is schema.
    for accepted, values in ((True, addresses["accept"]), (False, addresses["reject"])):
        for index, address in enumerate(values):
            case = {"id": f"address.{'accept' if accepted else 'reject'}.{index:02d}", "rfc": ["J3", "P3"],
                    "config": {"set": {"destinations": {"{origin}": {"addresses": ["127.0.0.1", address]}}}}}
            if accepted:
                case["setup"] = [{"path": "output.bam", "kind": "file", "content": "keep"}]
                case["expect"] = {"exit": 1, "stdout": {"error": "DestinationExists", "ok": False, "operation": "fetch",
                                                        "signal_cleanup_complete": True}}
            else:
                case["expect"] = {"exit": 2, "stdout": {"error": "InvalidConfig", "field": "schema", "ok": False,
                                                        "operation": "fetch"}}
            cases.append(case)
    return cases


def substitute(value, names):
    if isinstance(value, str):
        for key, replacement in names.items():
            value = value.replace("{" + key + "}", replacement)
        return value
    if isinstance(value, list):
        return [substitute(item, names) for item in value]
    if isinstance(value, dict):
        if "$gen" in value:
            return generate(value, names)
        return {substitute(k, names): substitute(v, names) for k, v in value.items()}
    return value


def generate(spec, names):
    kind = spec["$gen"]
    if kind == "repeat":
        return substitute(spec["text"], names) * spec["count"]
    if kind == "list":
        return [substitute(spec["item"], names) for _ in range(spec["count"])]
    if kind == "origins":
        return {names["origin"] if i == 0 else f"http://127.0.0.{i % 250 + 2}:{1000 + i}": {"addresses": ["127.0.0.1"]}
                for i in range(spec["count"])}
    if kind == "nested_arrays":
        return json.loads("[" * spec["depth"] + "1" + "]" * spec["depth"])
    raise ValueError(f"unknown generator {kind}")


def raw_member(spec):
    if isinstance(spec, str):
        return spec
    kind = spec["$gen"]
    if kind == "nested":
        opening, closing = ("[", "]") if spec["kind"] == "array" else ('{"a": ', "}")
        return f'"{spec["key"]}": ' + opening * spec["depth"] + "1" + closing * spec["depth"]
    if kind == "digits":
        return f'"{spec["key"]}": 1' + "0" * (spec["count"] - 1)
    raise ValueError(f"unknown raw generator {kind}")


def config_bytes(case, names):
    if "config_raw" in case:
        text = substitute(case["config_raw"], names) * case.get("config_raw_repeat", 1)
    else:
        value = substitute(copy.deepcopy(BASE), names)
        edits = case.get("config", {})
        for key in edits.get("unset", []):
            value.pop(key)
        value.update(substitute(edits.get("set", {}), names))
        text = json.dumps(value, sort_keys=True)
        members = [raw_member(m) for m in case.get("raw_members", [])]
        if members:
            text = text[:-1] + ", " + ", ".join(members) + "}"
    for old, new in case.get("text_replace", []):
        old, new = substitute(old, names), substitute(new, names)
        assert old in text, old
        text = text.replace(old, new, 1)
    encoding = case.get("encoding", "utf-8")
    data = {"utf-8": lambda t: t.encode("utf-8"), "utf-8-bom": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
            "utf-16": lambda t: t.encode("utf-16"), "utf-16-le": lambda t: t.encode("utf-16-le"),
            "utf-32": lambda t: t.encode("utf-32"), "utf-32-be": lambda t: t.encode("utf-32-be")}[encoding](text)
    for old, new_hex in case.get("byte_replace", []):
        assert old.encode() in data, old
        data = data.replace(old.encode(), bytes.fromhex(new_hex), 1)
    if "pad_to" in case:
        assert len(data) <= case["pad_to"]
        data += b" " * (case["pad_to"] - len(data))
    return data


def write_manifest(path, origin, spec):
    from genewire.manifests import SourceManifest
    data = b"ABCD"
    values = dict(profile=spec.get("profile", "HtsgetBamRegional"), source_version="synthetic-v1",
                  service=origin + "/reads/", object_id="synthetic", reference="chrSynthetic", start=99, end=101,
                  source_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), chunk_bytes=65536,
                  chunk_sha256=(hashlib.sha256(data).hexdigest(),))
    if values["profile"] == "ImmutableBamObject":
        values.update(object_url=origin + "/file", etag='"strong"')
    path.write_text(json.dumps(SourceManifest(**values).validate().as_dict()))
    path.chmod(0o600)


def prepare(case, root, origin):
    names = {"origin": origin, "root": str(root)}
    kind = case.get("config_file", "regular")
    config = root / ("absent/job.json" if kind == "missing_parent" else "job.json")
    if "config_dir" in case:
        # A private directory for the configuration (and so its parent).
        config = root / case["config_dir"] / "job.json"
        config.parent.mkdir(mode=0o700)
    names["config"] = str(config)
    for item in case.get("setup", []):
        target = root / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if item["kind"] == "file":
            target.write_bytes(substitute(item.get("content", ""), names).encode())
            target.chmod(int(item.get("mode", "0600"), 8))
        elif item["kind"] == "directory":
            target.mkdir()
        elif item["kind"] == "symlink":
            target.symlink_to(substitute(item["target"], names))
        elif item["kind"] == "manifest":
            write_manifest(target, origin, item)
        else:
            raise ValueError(item["kind"])
    if kind not in ("missing", "missing_parent", "dangling_symlink", "directory"):
        data = config_bytes(case, names)
        source = root / "keep.json" if kind == "symlink" else config
        source.write_bytes(data)
        source.chmod(int(case.get("config_mode", "0600"), 8))
        if kind == "symlink":
            config.symlink_to(source)
        elif kind == "hardlink":
            os.link(config, root / "alias.json")
        elif kind == "fifo":
            config.unlink()
            os.mkfifo(config, 0o600)
    elif kind == "dangling_symlink":
        config.symlink_to(root / "missing.json")
    elif kind == "directory":
        config.mkdir(mode=0o700)
    return names


def snapshot(root):
    result = {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            content = "link:" + os.readlink(path)
        elif stat.S_ISREG(info.st_mode):
            content = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            content = stat.filemode(info.st_mode)[0]
        result[str(path.relative_to(root))] = (content, stat.S_IMODE(info.st_mode), info.st_ino)
    return result


def merged_expectation(case, entry):
    expect = dict(case.get("expect", {}))
    expect.update(case.get("expect_by_entry", {}).get(entry, {}))
    return expect


def subset(expected, actual, path=()):
    problems = []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{'.'.join(path)}: expected object"]
        for key, value in expected.items():
            if key not in actual:
                problems.append(f"{'.'.join(path + (key,))}: missing")
            else:
                problems += subset(value, actual[key], path + (key,))
    elif expected != actual or type(expected) is not type(actual):
        problems.append(f"{'.'.join(path)}: expected {expected!r}, got {actual!r}")
    return problems


def dig(value, path):
    for key in path:
        value = value[key]
    return value


def normalized(stdout, volatile=()):
    """Stdout with P5, the volatile counters and a case's declared timing-dependent
    fields replaced, for cross-entry comparison."""
    try:
        value = json.loads(stdout)
    except ValueError:
        return stdout
    for path in (P5, *VOLATILE, *(tuple(item.split(".")) for item in volatile)):
        try:
            parent = dig(value, path[:-1])
        except (KeyError, TypeError):
            continue
        if path[-1] in parent:
            parent[path[-1]] = 0
    return (json.dumps(value, sort_keys=True) + "\n").encode()


def make_payloads(directory):
    """Synthetic service payloads: a valid BAM and the same records as SAM text and CRAM."""
    source = Path(directory) / "source.bam"
    write_bam(source)
    cram = Path(directory) / "source.cram"
    with pysam.AlignmentFile(str(source), "rb") as bam, \
            pysam.AlignmentFile(str(cram), "wc", header=bam.header, format_options=[b"no_ref=1"]) as out:
        for record in bam:
            out.write(record)
    return {"none": b"ABCD", "bam": source.read_bytes(), "invalid_bam": b"invalid BAM",
            "sam": pysam.view("-h", str(source)).encode(), "cram": cram.read_bytes()}


def make_package(directory, entry, prefix, spec):
    """A copied package directory whose decoder follows `spec` (RFC 0009 F24).

    Both entry points resolve the decoder only beside themselves: Python beside
    genewire/analysis.py, the native executable beside its own canonical path.
    A copy therefore runs the decoder under test without any seam.
    """
    package = Path(directory) / "genewire"
    package.mkdir()
    for item in PACKAGE.iterdir():
        if item.is_file() and item.name not in (DECODER, FETCH):
            shutil.copy2(item, package / item.name)
    decoder, real = package / DECODER, PACKAGE / DECODER
    kind = spec.get("kind", "script")
    if kind == "script":
        decoder.write_text("#!/bin/sh\n" + spec["script"])
        decoder.chmod(0o755)
    elif kind == "real":
        shutil.copy2(real, decoder)
    elif kind == "copy":
        shutil.copy2(spec["source"], decoder)
    elif kind == "not_executable":
        shutil.copy2(real, decoder)
        decoder.chmod(0o644)
    elif kind == "symlink":
        decoder.symlink_to(real)
    elif kind == "directory":
        decoder.mkdir()
    elif kind == "bad_interpreter":
        decoder.write_text("#!/nonexistent/genewire-interpreter\n")
        decoder.chmod(0o755)
    elif kind != "missing":
        raise ValueError(kind)
    if entry == "python":
        return [sys.executable, "-m", "genewire", "fetch"], {b"PYTHONPATH": str(directory).encode()}
    shutil.copy2(prefix[0], package / FETCH)
    return [str(package / FETCH)], {}


@contextmanager
def scripted_service(payload, spec):
    """A loopback htsget service whose ticket and data responses follow `spec`."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body, length=None, sent=None):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body) if length is None else length))
            self.end_headers()
            try:
                self.wfile.write(body[:sent] if sent is not None else body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            if sent is not None:
                self.close_connection = True

        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if self.path.startswith("/reads/"):
                if "ticket_raw" in spec:
                    return self.reply(spec.get("ticket_status", 200), spec["ticket_raw"].encode())
                block = {"url": origin + "/block"}
                if "block_headers" in spec:
                    block["headers"] = spec["block_headers"]
                ticket = {"htsget": {"format": "BAM", "urls": [
                    {"url": "data:;base64," + base64.b64encode(payload[:8]).decode()}, block]}}
                return self.reply(spec.get("ticket_status", 200), json.dumps(ticket).encode())
            time.sleep(spec.get("block_delay", 0))
            body = payload[8:]
            self.reply(spec.get("block_status", 200), body, sent=spec.get("block_sent"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen, None
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def run_case(case, entry, prefix, payloads):
    """Run one case in a fresh directory; return (problems, observation)."""
    problems = []
    payload = payloads[case.get("server", "none")]
    options = {key: case[key] for key in ("custom_ticket", "delay") if key in case}
    with ExitStack() as stack:
        directory = stack.enter_context(TemporaryDirectory(prefix="genewire-contract-"))
        if "service_script" in case:
            origin, seen, _ = stack.enter_context(scripted_service(payload, case["service_script"]))
        else:
            origin, seen, _ = stack.enter_context(service(payload, **options))
        extra_environment = {}
        if "package" in case:
            package_root = stack.enter_context(TemporaryDirectory(prefix="genewire-package-"))
            prefix, extra_environment = make_package(package_root, entry, prefix, case["package"])
        root = Path(directory).resolve()
        names = prepare(case, root, origin)
        before = snapshot(root)
        invocation = case.get("invocation", "fetch")
        if invocation == "version":
            argv = [sys.executable, "-m", "genewire", "--version"] if entry == "python" else prefix + ["--version"]
        else:
            argv = prefix + substitute(case.get("argv", ["--config", "{config}"]), names)
        environment = {k: v for k, v in os.environb.items() if not k.startswith(TOKEN_PREFIX.encode())}
        for key, value in case.get("env", {}).items():
            environment[key.encode()] = value.encode()
        for key, value in case.get("env_hex", {}).items():
            environment[key.encode()] = bytes.fromhex(value)
        for key, spec in case.get("env_gen", {}).items():
            environment[key.encode()] = spec["text"].encode() * spec["count"]
        environment.update(extra_environment)
        process = subprocess.run(argv, cwd=root, env=environment, capture_output=True, timeout=60)
        after = snapshot(root)
        expect = merged_expectation(case, entry)
        if process.returncode != expect["exit"]:
            problems.append(f"exit {process.returncode} != {expect['exit']}")
        if process.stderr != b"":
            problems.append("stderr not empty")
        stdout = process.stdout
        result = None
        if "stdout_text" in expect:
            if expect["stdout_text"] == "version":
                from importlib import metadata
                if stdout != (metadata.version("genewire") + "\n").encode():
                    problems.append("version text differs")
            elif not stdout.strip() or stdout.lstrip().startswith(b"{"):
                problems.append("expected plain text on stdout")
        else:
            try:
                result = json.loads(stdout)
            except ValueError:
                result = None
                problems.append("stdout is not one JSON document")
            if result is not None:
                # J12: exactly one line, sorted keys, default separators, ASCII.
                if stdout != (json.dumps(result, sort_keys=True) + "\n").encode():
                    problems.append("stdout is not the canonical one-line envelope")
                if "stdout" in expect:
                    if stdout != (json.dumps(expect["stdout"], sort_keys=True) + "\n").encode():
                        problems.append(f"stdout {stdout!r} != {expect['stdout']!r}")
                if "stdout_subset" in expect:
                    problems += subset(expect["stdout_subset"], result)
                if expect.get("p5"):
                    try:
                        copied, delivered = dig(result, P5), dig(result, ("report", "transport", "bytes_delivered"))
                        if copied != (delivered if entry == "python" else 0):
                            problems.append(f"P5 python_output_copy_bytes {copied} for {entry}")
                        for path in VOLATILE:
                            if type(dig(result, path)) is not int:
                                problems.append(f"{'.'.join(path)} not an int")
                    except (KeyError, TypeError):
                        problems.append("report lacks transport memory fields")
        secrets = [str(root).encode(), origin.encode(), b"chrSynthetic", b"synthetic-secret"]
        secrets += [s.encode() for s in case.get("no_echo", [])]
        for value in secrets:
            if value in stdout or value in process.stderr:
                problems.append(f"output echoes {value[:24]!r}")
        requests = expect.get("requests", 0)
        if isinstance(requests, int) and len(seen) != requests:
            problems.append(f"{len(seen)} requests != {requests}")
        if isinstance(requests, dict) and len(seen) < requests["min"]:
            problems.append(f"{len(seen)} requests < {requests['min']}")
        authorized = ["authorization" in {k.lower() for k in headers} for _, headers in seen]
        if expect.get("authorization") == "control_only" and seen:
            if seen[0][1].get("authorization") != "Bearer synthetic-secret-token":
                problems.append("ticket request lacks the configured token")
            if any(authorized[1:]):
                problems.append("data request carries authorization")
        if expect.get("authorization") == "none" and any(authorized):
            problems.append("request carries authorization without a token")
        if result is not None and isinstance(result.get("report"), dict) and result["report"].get("output_committed"):
            target = root / "output.bam"
            if not target.is_file() or target.stat().st_size != result["report"].get("output_bytes"):
                problems.append("published size differs from output_bytes")
        # Filesystem: only the declared outputs may appear; inputs are unchanged.
        created = {name: spec for name, spec in expect.get("files", {}).items() if spec != "absent"}
        for name in set(after) - set(before):
            if name not in created:
                problems.append(f"unexpected file {name}")
        for name, value in before.items():
            if after.get(name) != value:
                problems.append(f"input {name} changed")
        for name, spec in created.items():
            if name not in after:
                problems.append(f"missing output {name}")
            elif isinstance(spec, dict) and "mode" in spec and after[name][1] != int(spec["mode"], 8):
                problems.append(f"{name} mode {oct(after[name][1])}")
            elif isinstance(spec, dict) and "content" in spec and (root / name).read_bytes() != spec["content"].encode():
                problems.append(f"{name} content differs")
        published = after.get("output.bam") if "output.bam" not in before else None
        return problems, (process.returncode, stdout, published and published[:2])


@unittest.skipUnless(os.name == "posix", "CLI BAM jobs require POSIX")
class FetchContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()
        with TemporaryDirectory() as directory:
            cls.payloads = make_payloads(directory)

    def test_case_ids_are_unique_and_declare_known_differences(self):
        ids = [case["id"] for case in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        for case in self.cases:
            with self.subTest(case=case["id"]):
                self.assertLessEqual(set(case.get("differs", [])), DOCUMENTED_DIFFERENCES)
                self.assertIn("exit", case.get("expect", {}))
                if "expect_by_entry" in case:
                    self.assertTrue(case.get("differs"), "per-entry expectations need a documented difference")

    def test_corpus_against_every_entry_point(self):
        work = [(case, entry, prefix) for case in self.cases for entry, prefix in entry_points()]
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
            outcomes = list(pool.map(lambda item: run_case(*item, self.payloads), work))
        results = {}
        for (case, entry, _), (problems, observed) in zip(work, outcomes):
            results.setdefault(case["id"], {})[entry] = observed
            with self.subTest(case=case["id"], entry=entry):
                self.assertEqual(problems, [])
        if len(entry_points()) == 2:
            for case in self.cases:
                if case.get("differs"):
                    continue
                with self.subTest(case=case["id"], compare="python-native"):
                    python, native = results[case["id"]]["python"], results[case["id"]]["native"]
                    self.assertEqual(python[0], native[0])
                    volatile = case.get("volatile", ())
                    self.assertEqual(normalized(python[1], volatile), normalized(native[1], volatile))
                    # Same decoder, so a published destination has identical bytes and mode.
                    self.assertEqual(python[2], native[2])


if __name__ == "__main__":
    unittest.main()
