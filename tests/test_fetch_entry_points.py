"""RFC 0009 phase 2 failure checks that need timing, signals or fault seams.

Each scenario runs against `python -m genewire fetch` and, when
GENEWIRE_FETCH_UNDER_TEST names the native executable, against
`genewire-fetch` as well, with the same expectations and a comparison of the
contract fields. Fault seams differ by entry point: Python checks patch the
standard library in-process (as the existing analysis/CLI checks do); native
checks use the separate `fault-injection` test build named by
GENEWIRE_FETCH_FAULT_UNDER_TEST. A misbehaving decoder is installed in a copied
package directory, which both entry points resolve beside themselves.

Declarative cases live in tests/fetch_contract/ (test_fetch_contract.py).
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

import pysam

# Sibling test modules, also when run as `python -m unittest tests.<module>`.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_fetch_contract import FETCH, make_package
from test_python_stream import service, write_bam

UNDER_TEST = os.environ.get("GENEWIRE_FETCH_UNDER_TEST")
FAULT_UNDER_TEST = os.environ.get("GENEWIRE_FETCH_FAULT_UNDER_TEST")
PROBE_SOURCE = Path(__file__).parent / "fetch_contract" / "probe_decoder.c"
NATIVE_FAULTS = {"signal_after_link": "GENEWIRE_FETCH_FAULT_SIGNAL_AFTER_LINK",
                 "deny_killpg": "GENEWIRE_FETCH_FAULT_DENY_KILLPG",
                 "output": "GENEWIRE_FETCH_FAULT_OUTPUT",
                 "signal_stall": "GENEWIRE_FETCH_FAULT_SIGNAL_STALL",
                 # Native only: a panic inside supervision or the input pump.
                 "panic_supervise": ("GENEWIRE_FETCH_FAULT_PANIC", "supervise"),
                 "panic_pump": ("GENEWIRE_FETCH_FAULT_PANIC", "pump")}
# The Python counterparts of the native seams, applied in-process.
PYTHON_FAULTS = r'''
import os, signal, sys, threading
from pathlib import Path
from unittest.mock import patch
mode, config = sys.argv[1:]
from genewire import cli
if mode == "signal_after_link":
    original = os.link
    def link(source, target, *args, **kwargs):
        result = original(source, target, *args, **kwargs)
        if Path(target).name == "output.bam":
            os.kill(os.getpid(), signal.SIGINT)
        return result
    patch("os.link", side_effect=link).start()
elif mode == "deny_killpg":
    patch("genewire.analysis.os.killpg", side_effect=PermissionError("synthetic signal denial")).start()
elif mode == "output":
    original_fdopen = os.fdopen
    class FailedOutput:
        def __init__(self, fd, mode):
            self.file = original_fdopen(fd, mode)
        def write(self, data):
            return self.file.write(data)
        def flush(self):
            raise OSError("synthetic flush failure")
        def close(self):
            self.file.close()
            raise OSError("synthetic close failure")
    def fdopen(fd, mode="r", *args, **kwargs):
        if mode == "wb":
            return FailedOutput(fd, mode)
        return original_fdopen(fd, mode, *args, **kwargs)
    patch("genewire.analysis.os.fdopen", side_effect=fdopen).start()
elif mode == "signal_stall":
    alive = threading.Thread.is_alive
    patch.object(threading.Thread, "is_alive",
                 lambda self: True if self.name == "genewire-signal" else alive(self)).start()
raise SystemExit(cli.main(["fetch", "--config", config]))
'''
REGIONS = [(0, 1, ["A"]), (99, 100, ["B", "D"]), (100, 101, ["C", "D"]), (499, 500, []), (99, 101, ["B", "C", "D"])]


def entries(*, fault=False):
    names = ["python"]
    if (FAULT_UNDER_TEST if fault else UNDER_TEST):
        names.append("native")
    return names


def write_config(root, origin, **changes):
    value = {"version": 1, "service": origin + "/reads/", "destinations": {origin: {"addresses": ["127.0.0.1"]}},
             "object_id": "synthetic", "reference": "chrSynthetic", "start": 99, "end": 101,
             "destination": "output.bam", "loopback_http_for_tests": True}
    value.update(changes)
    path = root / "job.json"
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path


@contextmanager
def gated_service(payload, gated_prefix):
    """Loopback htsget service whose requests under `gated_prefix` block until released."""
    seen, entered, release = [], threading.Event(), threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            seen.append(self.path)
            if self.path.startswith(gated_prefix):
                entered.set()
                if not release.wait(timeout=15):
                    return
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
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen, entered
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join()


class Invocation:
    """One entry point's argv and environment for a job, optionally with a copied
    package (decoder under test) and a fault seam."""

    def __init__(self, entry, config, scratch, *, package=None, fault=None, environment=None):
        self.environment = dict(os.environ if environment is None else environment)
        executable = FAULT_UNDER_TEST if fault else UNDER_TEST
        if entry == "native" and fault and package is None:
            # The test build has no decoder beside it; give it the real one.
            package = {"kind": "real"}
        if package is not None:
            prefix, extra = make_package(scratch, entry, [executable], package)
            self.environment.update({k.decode(): v.decode() for k, v in extra.items()})
        elif entry == "python":
            prefix = [sys.executable, "-m", "genewire", "fetch"]
        else:
            prefix = [str(Path(executable).absolute())]
        if entry == "python" and fault:
            self.argv = [sys.executable, "-c", PYTHON_FAULTS, fault, str(config)]
        else:
            self.argv = prefix + ["--config", str(config)]
        if entry == "native" and fault:
            variable = NATIVE_FAULTS[fault]
            name, value = variable if isinstance(variable, tuple) else (variable, "1")
            self.environment[name] = value


def leftovers(root):
    return sorted(p.name for p in root.iterdir() if p.name.startswith(".genewire-") or p.name.endswith(".job"))


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def kill_recorded(root):
    marker = root / "decoder.pid"
    if marker.exists():
        try:
            os.kill(int(marker.read_text()), signal.SIGKILL)
        except (ProcessLookupError, ValueError):
            pass


@unittest.skipUnless(os.name == "posix", "CLI BAM jobs require POSIX")
class FetchEntryPointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = TemporaryDirectory(prefix="genewire-entry-")
        source = Path(cls.scratch.name) / "source.bam"
        write_bam(source)
        cls.bam = source.read_bytes()
        cls.probe = None
        compiler = shutil.which("cc")
        if compiler:
            probe = Path(cls.scratch.name) / "probe"
            built = subprocess.run([compiler, "-O1", "-o", str(probe), str(PROBE_SOURCE)],
                                   capture_output=True, timeout=120)
            if built.returncode == 0:
                cls.probe = probe

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def run_job(self, invocation, root, *, timeout=60, **options):
        process = subprocess.run(invocation.argv, cwd=root, env=invocation.environment,
                                 capture_output=True, timeout=timeout, **options)
        self.assertEqual(process.stderr, b"", process.stderr[-2000:])
        return process.returncode, json.loads(process.stdout)

    def assert_canonical(self, stdout):
        self.assertEqual(stdout, (json.dumps(json.loads(stdout), sort_keys=True) + "\n").encode())

    def signal_while(self, invocation, root, ready, number, *, also=None, timeout=10):
        """Start the job, wait for `ready()`, send `number` (then `also`), and collect."""
        process = subprocess.Popen(invocation.argv, cwd=root, env=invocation.environment,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + timeout
            while not ready():
                self.assertIsNone(process.poll(), "the job ended before the signal point")
                self.assertLess(time.monotonic(), deadline, "the signal point was not reached")
                time.sleep(.005)
            process.send_signal(number)
            if also is not None:
                process.send_signal(also)
            out, err = process.communicate(timeout=20)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.assertEqual(err, b"", err[-2000:])
        self.assert_canonical(out)
        return process.returncode, json.loads(out)

    def compare(self, observed, *paths):
        """The contract fields agree across entry points."""
        if len(observed) < 2:
            return
        def pick(result):
            values = []
            for path in paths:
                value = result
                for key in path.split("."):
                    value = value[key]
                values.append(value)
            return values
        (_, python), (_, native) = observed["python"], observed["native"]
        self.assertEqual(observed["python"][0], observed["native"][0])
        self.assertEqual(pick(python), pick(native))

    # F06, F27: SIGINT/SIGTERM during a blocked data read, then a fresh run.
    def test_signal_during_a_blocked_read_cancels_and_a_fresh_run_succeeds(self):
        for gate in ("/block", "/reads/"):
            for number in (signal.SIGINT, signal.SIGTERM):
                observed = {}
                for entry in entries():
                    with self.subTest(gate=gate, signal=number, entry=entry), \
                            TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                        root = Path(directory).resolve()
                        with gated_service(self.bam, gate) as (origin, seen, entered):
                            config = write_config(root, origin)
                            invocation = Invocation(entry, config, scratch)
                            code, result = self.signal_while(invocation, root, entered.is_set, number)
                        self.assertEqual(code, 128 + number, result)
                        report = result["report"]
                        self.assertEqual((report["error"], report["state"]), ("Cancelled", "Failed"))
                        self.assertFalse(report["output_committed"])
                        self.assertTrue(report["cleanup_complete"])
                        self.assertTrue(result["signal_cleanup_complete"])
                        self.assertEqual(report["exit_code"], -signal.SIGTERM, "decoder reaped after TERM")
                        self.assertEqual(report["transport"]["state"], "Cancelled")
                        self.assertEqual(sorted(p.name for p in root.iterdir()), ["job.json"])
                        observed[entry] = (code, result)
                        with service(self.bam) as (origin, _, _):
                            code, result = self.run_job(Invocation(entry, write_config(root, origin), scratch), root)
                        self.assertEqual(code, 0, result)
                        self.assertTrue((root / "output.bam").exists())
                self.compare(observed, "report.error", "report.exit_code", "report.transport.state",
                             "report.transport.cleanup_complete", "ok")

    # F29: the first signal decides; a second one is ignored.
    def test_second_signal_is_ignored(self):
        observed = {}
        for entry in entries():
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                with gated_service(self.bam, "/block") as (origin, _, entered):
                    invocation = Invocation(entry, write_config(root, origin), scratch)
                    code, result = self.signal_while(invocation, root, entered.is_set, signal.SIGINT,
                                                     also=signal.SIGTERM)
                self.assertEqual(code, 128 + signal.SIGINT, result)
                self.assertEqual(result["report"]["error"], "Cancelled")
                self.assertTrue(result["signal_cleanup_complete"])
                observed[entry] = (code, result)
        self.compare(observed, "report.error", "report.exit_code", "ok")

    # F17, F25: a decoder blocked mid-stream, or lingering with its pipes closed,
    # is ended by a signal to the supervisor and reaped.
    def test_signal_ends_a_blocked_or_lingering_decoder(self):
        scripts = {"blocked": "echo $$ > decoder.pid\nexec sleep 30\n",
                   "lingering": "cat >/dev/null\nexec >&- 2>&-\necho $$ > decoder.pid\nexec sleep 30\n"}
        for label, script in scripts.items():
            observed = {}
            for entry in entries():
                with self.subTest(decoder=label, entry=entry), TemporaryDirectory() as directory, \
                        TemporaryDirectory() as scratch:
                    root = Path(directory).resolve()
                    try:
                        with service(self.bam) as (origin, _, _):
                            invocation = Invocation(entry, write_config(root, origin), scratch,
                                                    package={"script": script})
                            marker = root / "decoder.pid"
                            code, result = self.signal_while(
                                invocation, root, lambda: marker.exists() and marker.read_text().strip(),
                                signal.SIGTERM)
                        self.assertEqual(code, 128 + signal.SIGTERM, result)
                        report = result["report"]
                        self.assertEqual(report["error"], "Cancelled")
                        self.assertEqual(report["exit_code"], -signal.SIGTERM)
                        self.assertTrue(report["cleanup_complete"])
                        self.assertFalse(alive(int(marker.read_text())), "decoder left running")
                        self.assertEqual(leftovers(root), [])
                        self.assertFalse((root / "output.bam").exists())
                        observed[entry] = (code, result)
                    finally:
                        kill_recorded(root)
            self.compare(observed, "report.error", "report.exit_code", "report.cleanup_complete")

    # F07, F28: a signal right after the no-overwrite link keeps the output.
    def test_signal_after_publication_keeps_accepted_output(self):
        observed = {}
        for entry in entries(fault=True):
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                with service(self.bam) as (origin, _, _):
                    invocation = Invocation(entry, write_config(root, origin), scratch, fault="signal_after_link")
                    code, result = self.run_job(invocation, root)
                self.assertEqual(code, 0, result)
                self.assertTrue(result["ok"])
                self.assertTrue(result["report"]["output_committed"])
                self.assertIsNone(result["report"]["error"])
                self.assertTrue((root / "output.bam").exists())
                observed[entry] = (code, result)
        self.compare(observed, "ok", "report.state", "report.output_bytes")

    # F28: a cancelled job keeps an incomplete supervisor cleanup status.
    def test_cancelled_job_keeps_incomplete_cleanup_status(self):
        observed = {}
        script = "cat >/dev/null\necho $$ > decoder.pid\nexec sleep 30\n"
        for entry in entries(fault=True):
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                try:
                    with service(self.bam) as (origin, _, _):
                        config = write_config(root, origin, cleanup_timeout_s=0.4)
                        invocation = Invocation(entry, config, scratch, package={"script": script},
                                                fault="deny_killpg")
                        marker = root / "decoder.pid"
                        code, result = self.signal_while(
                            invocation, root, lambda: marker.exists() and marker.read_text().strip(),
                            signal.SIGTERM)
                    self.assertEqual(code, 128 + signal.SIGTERM, result)
                    report = result["report"]
                    self.assertEqual(report["error"], "Cancelled")
                    self.assertFalse(report["cleanup_complete"])
                    self.assertIsNone(report["exit_code"], "the denied decoder was not reaped")
                    self.assertEqual(leftovers(root), [])
                    observed[entry] = (code, result)
                finally:
                    kill_recorded(root)
        self.compare(observed, "report.error", "report.cleanup_complete", "report.exit_code")

    # F20: denied group signals report incomplete cleanup and remove staging.
    def test_denied_group_signals_report_incomplete_cleanup(self):
        cases = {"exits": ("cat >/dev/null\nprintf owned\n", {}, "CleanupTimeout"),
                 "stays": ("cat >/dev/null\nprintf owned\necho $$ > decoder.pid\nexec sleep 30\n",
                           {"timeout_s": 0.5, "cleanup_timeout_s": 0.2}, "DeadlineExceeded")}
        for label, (script, changes, error) in cases.items():
            observed = {}
            for entry in entries(fault=True):
                with self.subTest(decoder=label, entry=entry), TemporaryDirectory() as directory, \
                        TemporaryDirectory() as scratch:
                    root = Path(directory).resolve()
                    try:
                        with service(self.bam) as (origin, _, _):
                            invocation = Invocation(entry, write_config(root, origin, **changes), scratch,
                                                    package={"script": script}, fault="deny_killpg")
                            began = time.monotonic()
                            code, result = self.run_job(invocation, root)
                        self.assertLess(time.monotonic() - began, 10)
                        self.assertEqual(code, 1, result)
                        report = result["report"]
                        self.assertEqual((report["state"], report["error"]), ("Failed", error))
                        self.assertFalse(report["cleanup_complete"])
                        self.assertFalse(report["output_committed"])
                        self.assertTrue(report["transport"]["cleanup_complete"])
                        self.assertEqual(sorted(p.name for p in root.iterdir() if p.name != "decoder.pid"),
                                         ["job.json"])
                        observed[entry] = (code, result)
                    finally:
                        kill_recorded(root)
            self.compare(observed, "report.error", "report.cleanup_complete", "report.output_bytes")

    # F23: flush and close failures still remove the provisional output.
    def test_flush_and_close_failures_remove_staging(self):
        observed = {}
        for entry in entries(fault=True):
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                with service(self.bam) as (origin, _, _):
                    code, result = self.run_job(Invocation(entry, write_config(root, origin), scratch,
                                                           fault="output"), root)
                self.assertEqual(code, 1, result)
                report = result["report"]
                self.assertEqual(report["error"], "ConsumerFailed")
                self.assertFalse(report["output_committed"])
                self.assertFalse(report["cleanup_complete"])
                self.assertNotIn(b"synthetic", json.dumps(result).encode())
                self.assertEqual(sorted(p.name for p in root.iterdir()), ["job.json"])
                observed[entry] = (code, result)
        self.compare(observed, "report.error", "report.cleanup_complete", "report.exit_code")

    # F29: signal machinery that does not stop within its bound fails the job.
    def test_signal_machinery_that_does_not_stop_fails_the_job(self):
        observed = {}
        for entry in entries(fault=True):
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                with service(self.bam) as (origin, _, _):
                    code, result = self.run_job(Invocation(entry, write_config(root, origin), scratch,
                                                           fault="signal_stall"), root)
                self.assertEqual(code, 1, result)
                self.assertFalse(result["ok"])
                self.assertFalse(result["signal_cleanup_complete"])
                self.assertIsNone(result["report"]["error"])
                observed[entry] = (code, result)
        self.compare(observed, "ok", "signal_cleanup_complete", "report.output_committed")

    # A panic inside supervision (native only) still runs the J10 cleanup,
    # as Python's `finally` does for an unexpected exception: decoder group
    # signalled and reaped, staging removed, nothing published, then a bare
    # InternalFailure envelope. A panicked input pump ends the relay at once
    # instead of at the deadline.
    @unittest.skipUnless(FAULT_UNDER_TEST, "native fault-injection build not under test")
    def test_native_panic_in_supervision_still_cleans_up(self):
        script = "echo $$ > decoder.pid\nexec cat >/dev/null\n"
        for fault in ("panic_supervise", "panic_pump"):
            with self.subTest(fault=fault), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                try:
                    with service(self.bam) as (origin, _, _):
                        config = write_config(root, origin, timeout_s=30)
                        invocation = Invocation("native", config, scratch, package={"script": script}, fault=fault)
                        began = time.monotonic()
                        process = subprocess.run(invocation.argv, cwd=root, env=invocation.environment,
                                                 capture_output=True, timeout=60)
                    self.assertLess(time.monotonic() - began, 10, "ended at the deadline, not at once")
                    self.assertEqual(process.stderr, b"")
                    self.assertEqual(process.returncode, 1)
                    self.assertEqual(process.stdout,
                                     b'{"error": "InternalFailure", "ok": false, "operation": "fetch"}\n')
                    self.assertEqual(leftovers(root), [])
                    self.assertFalse((root / "output.bam").exists())
                    marker = root / "decoder.pid"
                    if marker.exists() and marker.read_text().strip():
                        self.assertFalse(alive(int(marker.read_text())), "decoder left running")
                finally:
                    kill_recorded(root)

    # F09, F11: the decoder's environment, signal state, session and descriptors.
    def test_decoder_inherits_only_its_pipes_a_clean_environment_and_default_signals(self):
        if self.probe is None:
            self.skipTest("a C compiler is required for the decoder probe")
        observed = {}
        for entry in entries():
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                environment = dict(os.environ, GENEWIRE_PRIVATE_TOKEN="secret", AWS_SECRET_ACCESS_KEY="secret",
                                   HTTPS_PROXY="http://secret.invalid", LD_PRELOAD="", DYLD_INSERT_LIBRARIES="")
                reader, writer = os.pipe()
                try:
                    with service(self.bam) as (origin, _, _):
                        invocation = Invocation(entry, write_config(root, origin), scratch,
                                                package={"kind": "copy", "source": str(self.probe)},
                                                environment=environment)
                        code, result = self.run_job(invocation, root, pass_fds=(writer,))
                finally:
                    os.close(reader)
                    os.close(writer)
                self.assertEqual(code, 0, result)
                probe = json.loads((root / "probe.json").read_text())
                # The order of the four variables is not part of the contract.
                probe["environ"] = sorted(probe["environ"])
                self.assertEqual(probe["environ"],
                                 ["LANG=C", "LC_ALL=C", "PATH=/bin:/usr/bin", "PYTHONNOUSERSITE=1"])
                self.assertEqual(probe["blocked"], 0, "the decoder starts with an empty signal mask")
                self.assertEqual(probe["default"], [1, 1, 1], "SIGPIPE, SIGTERM and SIGINT are default")
                self.assertEqual(probe["descriptors"], [], "only the three pipes are inherited")
                self.assertTrue(probe["session_leader"] and probe["group_leader"])
                self.assertTrue(probe["argv"][0].endswith("/genewire-bam-filter"))
                self.assertEqual(probe["argv"][1:], ["chrSynthetic", "99", "101", "1"])
                observed[entry] = {k: v for k, v in probe.items() if k != "argv"}
        if len(observed) == 2:
            self.assertEqual(observed["python"], observed["native"])

    # J8 (native): the inherited block never reaches the decoder, even when
    # the caller started the entry point with signals blocked.
    @unittest.skipUnless(UNDER_TEST, "native entry point not under test")
    def test_native_decoder_mask_is_empty_when_the_caller_blocks_signals(self):
        if self.probe is None:
            self.skipTest("a C compiler is required for the decoder probe")
        with TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
            root = Path(directory).resolve()
            with service(self.bam) as (origin, _, _):
                invocation = Invocation("native", write_config(root, origin), scratch,
                                        package={"kind": "copy", "source": str(self.probe)})
                code, result = self.run_job(invocation, root, preexec_fn=lambda: signal.pthread_sigmask(
                    signal.SIG_BLOCK, {signal.SIGUSR1, signal.SIGHUP}))
            self.assertEqual(code, 0, result)
            self.assertEqual(json.loads((root / "probe.json").read_text())["blocked"], 0)

    # F26, P4: a signal pending before the client exists is cancellation
    # before admission for the native entry point. Python cannot observe a
    # signal that stays blocked, so it completes the job: the documented
    # divergence, asserted on both sides.
    def test_signal_before_admission(self):
        def pending_sigterm():
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
            os.kill(os.getpid(), signal.SIGTERM)
        for entry in entries():
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                with service(self.bam) as (origin, seen, _):
                    invocation = Invocation(entry, write_config(root, origin), scratch)
                    process = subprocess.run(invocation.argv, cwd=root, env=invocation.environment,
                                             capture_output=True, timeout=60, preexec_fn=pending_sigterm)
                self.assertEqual(process.stderr, b"")
                if entry == "native":
                    self.assertEqual(process.returncode, 128 + signal.SIGTERM)
                    self.assertEqual(process.stdout,
                                     b'{"error": "Cancelled", "ok": false, "operation": "fetch"}\n')
                    self.assertEqual(seen, [])
                    self.assertEqual(sorted(p.name for p in root.iterdir()), ["job.json"])
                else:
                    self.assertEqual(process.returncode, 0, process.stdout)
                    self.assertTrue(json.loads(process.stdout)["ok"])

    # J12: a failed stdout write is exit 120 for both (CPython's status for a
    # failed flush at exit, RFC 0009 phase 2 deviation); the native entry
    # point stays silent.
    def test_stdout_write_failure(self):
        for entry in entries():
            with self.subTest(entry=entry), TemporaryDirectory() as directory, TemporaryDirectory() as scratch:
                root = Path(directory).resolve()
                invocation = Invocation(entry, root / "absent.json", scratch)
                reader, writer = os.pipe()
                os.close(reader)
                try:
                    process = subprocess.run(invocation.argv, cwd=root, env=invocation.environment,
                                             stdout=writer, stderr=subprocess.PIPE, timeout=60)
                finally:
                    os.close(writer)
                self.assertEqual(process.returncode, 120)
                if entry == "native":
                    self.assertEqual(process.stderr, b"")
                else:
                    self.assertIn(b"BrokenPipeError", process.stderr)

    # F24: no decoder from PATH or the working directory, and no Python
    # process in the native job tree.
    def test_no_decoder_from_path_or_cwd_and_no_python_in_the_native_tree(self):
        with TemporaryDirectory() as decoys_directory:
            decoys = Path(decoys_directory)
            marker = decoys / "decoy-ran"
            for name in ("genewire-bam-filter", "python", "python3", f"python3.{sys.version_info.minor}"):
                (decoys / name).write_text(f"#!/bin/sh\necho {name} >> '{marker}'\nexec cat\n")
                (decoys / name).chmod(0o755)
            for entry in entries():
                for package in ({"kind": "missing"}, None):
                    if package is None and entry == "python":
                        continue
                    with self.subTest(entry=entry, package=package), TemporaryDirectory() as directory, \
                            TemporaryDirectory() as scratch:
                        root = Path(directory).resolve()
                        shutil.copy2(decoys / "genewire-bam-filter", root / "genewire-bam-filter")
                        environment = dict(os.environ, PATH=f"{decoys}{os.pathsep}{os.environ['PATH']}")
                        with service(self.bam) as (origin, _, _):
                            invocation = Invocation(entry, write_config(root, origin), scratch, package=package,
                                                    environment=environment)
                            code, result = self.run_job(invocation, root)
                        if package is None:
                            self.assertEqual(code, 0, result)
                        else:
                            self.assertEqual((code, result["report"]["error"]), (1, "ConsumerFailed"))
                            self.assertIsNone(result["report"]["exit_code"])
                        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")

    # F12: Q1-Q5 published with bytes identical across entry points.
    def test_q1_to_q5_outputs_are_identical(self):
        for start, end, expected in REGIONS:
            outputs = {}
            for entry in entries():
                with self.subTest(region=(start, end), entry=entry), TemporaryDirectory() as directory, \
                        TemporaryDirectory() as scratch:
                    root = Path(directory).resolve()
                    with service(self.bam) as (origin, _, _):
                        code, result = self.run_job(
                            Invocation(entry, write_config(root, origin, start=start, end=end), scratch), root)
                    self.assertEqual(code, 0, result)
                    self.assertEqual(result["report"]["state"], "AnalysisComplete")
                    output = root / "output.bam"
                    self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                    with pysam.AlignmentFile(str(output), "rb", check_sq=False) as bam:
                        self.assertEqual(sorted(r.query_name for r in bam), expected)
                    outputs[entry] = hashlib.sha256(output.read_bytes()).hexdigest()
            if len(outputs) == 2:
                self.assertEqual(outputs["python"], outputs["native"])


if __name__ == "__main__":
    unittest.main()
