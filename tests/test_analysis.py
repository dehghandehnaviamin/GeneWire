"""Supervised analysis gates, provisional staging and bounded failure cleanup."""
import gzip
import os
import json
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import pysam

from genewire import Cancellation, GeneWireError, analysis
from genewire.analysis import filter_bam, _supervise
from test_python_stream import client, service, write_bam


@unittest.skipUnless(os.name == "posix", "The analysis supervisor currently requires POSIX")
class AnalysisTests(unittest.TestCase):
    def test_decoder_does_not_inherit_caller_credentials_or_python_injection(self):
        values = {"GENEWIRE_PRIVATE_TOKEN": "secret", "AWS_SECRET_ACCESS_KEY": "secret",
                  "HTTPS_PROXY": "http://secret.invalid", "PYTHONPATH": "/private/sensitive"}
        code = "import os,sys; sys.stdin.buffer.read(); assert not any(k in os.environ for k in ('GENEWIRE_PRIVATE_TOKEN','AWS_SECRET_ACCESS_KEY','HTTPS_PROXY','PYTHONPATH')); sys.stdout.buffer.write(b'owned')"
        with TemporaryDirectory() as directory, service() as (origin, _, _), client(origin) as c:
            with patch.dict(os.environ, values):
                report = _supervise(c.open("s", "chr", 0, 1), [sys.executable, "-c", code], Path(directory) / "out")
            self.assertEqual(report.state, "AnalysisComplete", report)
            self.assertEqual((Path(directory) / "out").read_bytes(), b"owned")

    def test_mislabeled_sam_and_cram_do_not_expand_the_bam_adapter(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/"source.bam";write_bam(source)
            sam=pysam.view("-h",str(source)).encode()
            cram=root/"source.cram"
            with pysam.AlignmentFile(str(source),"rb") as bam, pysam.AlignmentFile(str(cram),"wc",header=bam.header,format_options=[b"no_ref=1"]) as out:
                for record in bam:out.write(record)
            for index,payload in enumerate((sam,cram.read_bytes())):
                with self.subTest(format=index), service(payload) as (origin,_,_), client(origin) as c:
                    target=root/f"out{index}.bam"
                    report=filter_bam(c.open("s","chrSynthetic",99,101),target,"chrSynthetic",99,101)
                    self.assertEqual(report.error,"ConsumerFailed",report)
                    self.assertFalse(target.exists())

    def test_full_decode_overlap_filter_and_staged_commit_for_q1_to_q5(self):
        cases = [(0, 1, ["A"]), (99, 100, ["B", "D"]), (100, 101, ["C", "D"]),
                 (499, 500, []), (99, 101, ["B", "C", "D"])]
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_bam(source)
            with service(source.read_bytes()) as (origin, _, _), client(origin) as c:
                for i, (start, end, expected) in enumerate(cases):
                    stream = c.open("s", "chrSynthetic", start, end)
                    destination = Path(directory) / f"result-{i}.bam"
                    report = filter_bam(stream, destination, "chrSynthetic", start, end)
                    self.assertEqual(report.state, "AnalysisComplete", report)
                    self.assertEqual(report.transport.state, "TransportComplete")
                    self.assertTrue(report.output_committed)
                    self.assertTrue(report.cleanup_complete)
                    self.assertEqual(report.transport.cleanup, "Complete")
                    with pysam.AlignmentFile(str(destination), "rb") as bam:
                        self.assertEqual(sorted(r.query_name for r in bam), expected)
                self.assertEqual(list(Path(directory).glob("*.partial")), [])

    def test_decoder_failure_does_not_promote_invalid_bam(self):
        with TemporaryDirectory() as directory, service(b"invalid BAM") as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            target = Path(directory) / "out.bam"
            report = filter_bam(stream, target, "chr", 0, 1)
            self.assertEqual(report.state, "Failed")
            self.assertEqual(report.error, "ConsumerFailed")
            self.assertFalse(report.output_committed)
            self.assertTrue(report.cleanup_complete)
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_child_success_cannot_hide_late_transport_failure(self):
        ticket = {"htsget": {"format": "BAM", "urls": [
            {"url": "data:;base64,QUI="}, {"url": "https://unapproved.invalid/private"},
        ]}}
        with TemporaryDirectory() as directory, service(custom_ticket=ticket) as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            report = _supervise(stream, [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"], Path(directory) / "out")
            self.assertEqual(report.error, "NetworkPolicy")
            self.assertEqual(report.transport.state, "Failed")
            self.assertTrue(report.transport.may_have_partial_output)
            self.assertFalse(report.output_committed)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_early_exit_nonzero_and_broken_input_do_not_promote_output(self):
        for code in ["pass", "raise SystemExit(7)"]:
            with self.subTest(code=code), TemporaryDirectory() as directory, service(delay=.1) as (origin, _, _), client(origin) as c:
                stream = c.open("s", "chr", 0, 1)
                report = _supervise(stream, [sys.executable, "-c", code], Path(directory) / "out")
                self.assertEqual(report.error, "ConsumerFailed")
                self.assertFalse(report.output_committed)
                self.assertTrue(report.cleanup_complete)
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_abrupt_decoder_kill_cancels_transport_and_removes_staging(self):
        with TemporaryDirectory() as directory, service(delay=.3) as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            code = "import os,signal; os.kill(os.getpid(), signal.SIGKILL)"
            report = _supervise(stream, [sys.executable, "-c", code], Path(directory) / "out")
            self.assertEqual(report.exit_code, -signal.SIGKILL)
            self.assertEqual(report.error, "ConsumerFailed")
            self.assertEqual(report.transport.state, "Cancelled")
            self.assertTrue(report.cleanup_complete)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_interrupting_the_supervisor_reaps_child_and_closes_the_native_stream(self):
        code = r'''
import json,os,sys
from dataclasses import asdict
from pathlib import Path
from genewire import Client,Destination
from genewire.analysis import _supervise
origin, directory = sys.argv[1:]
root=Path(directory)
client=Client(origin+'/reads/', {origin:Destination(['127.0.0.1'])},loopback_http_for_tests=True)
stream=client.open('s','chr',0,1)
read=stream.read_chunk
def announced_read(size):
    (root/'ready').touch()
    return read(size)
stream.read_chunk=announced_read
try:
    _supervise(stream,[sys.executable,'-c','import time; time.sleep(30)'],root/'out')
except KeyboardInterrupt:
    reaped=False
    try:
        os.waitpid(-1,os.WNOHANG)
    except ChildProcessError:
        reaped=True
    (root/'result.json').write_text(json.dumps({'transport':asdict(stream.result()),'child_reaped':reaped}))
    client.close()
    raise SystemExit(130)
raise SystemExit(99)
'''
        with TemporaryDirectory() as directory, service(delay=.5) as (origin, _, _):
            root = Path(directory)
            process = subprocess.Popen([sys.executable, "-c", code, origin, directory],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 5
                while not (root / "ready").exists():
                    self.assertIsNone(process.poll(), "supervisor exited before input started")
                    self.assertLess(time.monotonic(), deadline, "input did not start")
                    time.sleep(.01)
                process.send_signal(signal.SIGINT)
                _, errors = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 130, errors.decode(errors="replace"))
                result = json.loads((root / "result.json").read_text())
                self.assertTrue(result["child_reaped"])
                self.assertEqual(result["transport"]["state"], "Cancelled")
                self.assertTrue(result["transport"]["cleanup_complete"])
                self.assertFalse((root / "out").exists())
                self.assertEqual(list(root.glob("*.partial")), [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)

    def test_stalled_process_is_killed_and_a_blocked_native_read_is_cancelled(self):
        with TemporaryDirectory() as directory, service(delay=.5) as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            started = time.monotonic()
            report = _supervise(stream, [sys.executable, "-c", "import time; time.sleep(30)"],
                                 Path(directory) / "out", timeout_s=.1, cleanup_timeout_s=1)
            self.assertEqual(report.error, "DeadlineExceeded")
            self.assertLess(time.monotonic() - started, 3)
            self.assertTrue(report.cleanup_complete)
            self.assertFalse(report.output_committed)
            self.assertEqual(report.transport.state, "Cancelled")

    def test_stdout_and_stderr_have_finite_budgets(self):
        for descriptor in [1, 2]:
            with self.subTest(descriptor=descriptor), TemporaryDirectory() as directory, service() as (origin, _, _), client(origin) as c:
                stream = c.open("s", "chr", 0, 1)
                command = [sys.executable, "-c", f"import os,sys; sys.stdin.buffer.read(); os.write({descriptor}, b'x'*131072)"]
                report = _supervise(stream, command, Path(directory) / "out", max_output_bytes=16)
                self.assertEqual(report.error, "ResourceLimit")
                self.assertFalse(report.output_committed)
                self.assertTrue(report.cleanup_complete)
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_denied_group_signals_report_incomplete_cleanup_and_remove_staging(self):
        original_popen=subprocess.Popen
        for stays_alive in (False,True):
            with self.subTest(stays_alive=stays_alive), TemporaryDirectory() as directory, \
                    service() as (origin, _, _), client(origin) as c:
                children=[]
                def start(*args,**kwargs):
                    child=original_popen(*args,**kwargs);children.append(child);return child
                code="import sys,time; sys.stdin.buffer.read(); sys.stdout.buffer.write(b'owned'); sys.stdout.buffer.flush()"
                if stays_alive:code+="; time.sleep(30)"
                try:
                    began=time.monotonic()
                    with patch('genewire.analysis.subprocess.Popen',side_effect=start), \
                            patch('genewire.analysis.os.killpg',side_effect=PermissionError('synthetic signal denial')):
                        report=_supervise(c.open('s','chr',0,1),[sys.executable,'-c',code],
                            Path(directory)/'out',timeout_s=.2 if stays_alive else 5,cleanup_timeout_s=.2)
                    self.assertLess(time.monotonic()-began,2 if stays_alive else 6)
                    self.assertFalse(report.cleanup_complete)
                    self.assertFalse(report.output_committed)
                    self.assertEqual(report.state,'Failed')
                    self.assertEqual(report.error,'DeadlineExceeded' if stays_alive else 'CleanupTimeout')
                    self.assertTrue(report.transport.cleanup_complete)
                    self.assertEqual(list(Path(directory).iterdir()),[])
                finally:
                    # Signal permission is restored here; never leave the
                    # intentionally unkillable-within-the-test child running.
                    for child in children:
                        if child.poll() is None:child.kill()
                        child.wait(timeout=2)

    def test_decoder_failure_preserves_an_already_complete_transport(self):
        with TemporaryDirectory() as directory, service() as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            report = _supervise(stream, [sys.executable, "-c", "import sys; sys.stdin.buffer.read(); raise SystemExit(7)"], Path(directory) / "out")
            self.assertEqual(report.error, "ConsumerFailed")
            self.assertEqual(report.exit_code, 7)
            self.assertEqual(report.transport.state, "TransportComplete")
            self.assertIsNone(report.transport.error)
            self.assertFalse(report.output_committed)

    def test_process_ignoring_termination_is_killed_under_the_cleanup_budget(self):
        with TemporaryDirectory() as directory, service() as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            code = "import signal,sys,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); sys.stdin.buffer.read(); time.sleep(30)"
            report = _supervise(stream, [sys.executable, "-c", code], Path(directory) / "out", timeout_s=.2, cleanup_timeout_s=.2)
            self.assertEqual(report.error, "DeadlineExceeded")
            self.assertEqual(report.exit_code, -9)
            self.assertTrue(report.cleanup_complete)
            self.assertFalse(report.output_committed)

    def test_existing_destination_and_start_failure_preserve_files(self):
        with TemporaryDirectory() as directory, service() as (origin, _, _), client(origin) as c:
            target = Path(directory) / "existing"
            target.write_bytes(b"keep")
            for destination in [target, Path(directory) / "new"]:
                stream = c.open("s", "chr", 0, 1)
                report = _supervise(stream, [str(Path(directory) / "missing-executable")], destination)
                self.assertEqual(report.error, "ConsumerFailed")
                self.assertTrue(report.cleanup_complete)
                self.assertFalse(report.output_committed)
            self.assertEqual(target.read_bytes(), b"keep")
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_invalid_limits_do_not_start_or_cancel_the_stream(self):
        with service() as (origin, seen, _), client(origin) as c, c.open("s", "chr", 0, 1) as stream:
            for kwargs in [{"timeout_s": float("nan")}, {"timeout_s": 2**4096}, {"timeout_s": True}, {"max_output_bytes": 0}, {"cleanup_timeout_s": -1}]:
                with self.assertRaisesRegex(GeneWireError, "InvalidQuery"):
                    filter_bam(stream, "unused.bam", "chr", 0, 1, **kwargs)
            self.assertEqual(stream.result().state, "New")
            self.assertEqual(seen, [])

    def test_flush_and_close_errors_still_remove_provisional_output(self):
        original_fdopen = os.fdopen

        class FailedOutput:
            def __init__(self, fd, mode):
                self.file = original_fdopen(fd, mode)

            def write(self, data):
                return self.file.write(data)

            def flush(self):
                raise OSError("sensitive filesystem diagnostic")

            def close(self):
                self.file.close()
                raise OSError("sensitive close diagnostic")

        with TemporaryDirectory() as directory, service() as (origin, _, _), client(origin) as c:
            stream = c.open("s", "chr", 0, 1)
            with patch("genewire.analysis.os.fdopen", side_effect=FailedOutput):
                report = _supervise(stream, [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"], Path(directory) / "out")
            self.assertEqual(report.error, "ConsumerFailed")
            self.assertFalse(report.output_committed)
            self.assertFalse(report.cleanup_complete)
            self.assertNotIn("sensitive", repr(report))
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_filter_region_must_match_the_original_stream_query(self):
        with service() as (origin, seen, _), client(origin) as c, c.open("s", "chr", 0, 1) as stream:
            with self.assertRaisesRegex(GeneWireError, "InvalidQuery"):
                filter_bam(stream, "unused.bam", "chr", 1, 2)
            self.assertEqual(stream.result().state, "New")
            self.assertEqual(seen, [])


@unittest.skipUnless(os.name == "posix", "The analysis supervisor currently requires POSIX")
class PackagedDecoderTests(unittest.TestCase):
    """filter_bam executes only the native decoder inside the installed package."""

    def setUp(self):
        self.packaged = Path(analysis.__file__).resolve().parent / analysis.DECODER_NAME
        self.assertTrue(self.packaged.is_file(), "the build must install the packaged decoder")
        original_popen = subprocess.Popen
        self.children = []

        def start(*args, **kwargs):
            child = original_popen(*args, **kwargs)
            self.children.append(child)
            return child

        patcher = patch("genewire.analysis.subprocess.Popen", side_effect=start)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_filter(self, payload, directory, *, reference="chrSynthetic", start=0, end=1000,
                   delay=0, package=None, **kwargs):
        target = Path(directory) / "out.bam"
        with service(payload, delay=delay) as (origin, _, _), client(origin) as c:
            stream = c.open("s", reference, start, end)
            if package is None:
                report = filter_bam(stream, target, reference, start, end, **kwargs)
            else:
                # Relocate the package directory the decoder is resolved from.
                with patch.object(analysis, "__file__", str(Path(package) / "analysis.py")):
                    report = filter_bam(stream, target, reference, start, end, **kwargs)
        return report, target

    def assert_failed_closed(self, report, target, error="ConsumerFailed"):
        self.assertEqual((report.state, report.error), ("Failed", error), report)
        self.assertFalse(report.output_committed)
        self.assertTrue(report.cleanup_complete, report)
        self.assertFalse(target.exists())
        self.assertEqual(list(target.parent.glob("*.partial")), [])
        for child in self.children:
            self.assertIsNotNone(child.poll(), "decoder left running")

    def bam(self, directory):
        source = Path(directory) / "source.bam"
        write_bam(source)
        return source.read_bytes()

    def test_product_execs_the_packaged_decoder_without_python(self):
        with TemporaryDirectory() as directory, TemporaryDirectory() as output:
            report, target = self.run_filter(self.bam(directory), output, start=99, end=101)
            self.assertEqual(report.state, "AnalysisComplete", report)
            self.assertEqual([c.args for c in self.children],
                             [[str(self.packaged), "chrSynthetic", "99", "101", "1"]])
            with pysam.AlignmentFile(str(target), "rb") as bam:
                self.assertEqual(sorted(r.query_name for r in bam), ["B", "C", "D"])

    def test_missing_or_unusable_decoder_fails_closed_without_fallback(self):
        with TemporaryDirectory() as directory:
            payload = self.bam(directory)
            decoys = Path(directory) / "decoys"
            decoys.mkdir()
            marker = Path(directory) / "decoy-ran"
            decoy = decoys / analysis.DECODER_NAME
            decoy.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
            decoy.chmod(0o755)

            def missing(package):
                pass

            def not_executable(package):
                shutil.copyfile(self.packaged, package / analysis.DECODER_NAME)
                (package / analysis.DECODER_NAME).chmod(0o644)

            def symlink(package):
                (package / analysis.DECODER_NAME).symlink_to(self.packaged)

            def directory_entry(package):
                (package / analysis.DECODER_NAME).mkdir()

            for case in (missing, not_executable, symlink, directory_entry):
                with self.subTest(case=case.__name__), TemporaryDirectory() as package, \
                        TemporaryDirectory() as output:
                    case(Path(package))
                    self.children.clear()
                    # A decoder on PATH or in the working directory is never used.
                    previous = os.getcwd()
                    os.chdir(decoys)
                    try:
                        with patch.dict(os.environ, {"PATH": f"{decoys}{os.pathsep}{os.environ['PATH']}"}):
                            report, target = self.run_filter(payload, output, package=package)
                    finally:
                        os.chdir(previous)
                    self.assert_failed_closed(report, target)
                    self.assertEqual(self.children, [], "no child may start without the decoder")
                    self.assertIsNone(report.exit_code)
                    self.assertNotEqual(report.transport.state, "TransportComplete")
                    self.assertFalse(marker.exists())

    def test_copied_package_directory_decoder_is_used(self):
        with TemporaryDirectory() as directory, TemporaryDirectory() as package, \
                TemporaryDirectory() as output:
            shutil.copy2(self.packaged, Path(package) / analysis.DECODER_NAME)
            report, _ = self.run_filter(self.bam(directory), output, start=99, end=101, package=package)
            self.assertEqual(report.state, "AnalysisComplete", report)
            self.assertEqual(self.children[0].args[0],
                             str(Path(package).resolve() / analysis.DECODER_NAME))

    def test_decoder_nonzero_exit_and_malformed_input_fail_closed(self):
        with TemporaryDirectory() as directory:
            payload = self.bam(directory)
            for name, data, reference in (("unknown-reference", payload, "absent"),
                                          ("truncated", payload[:-40], "chrSynthetic"),
                                          ("not-bam", b"invalid BAM input", "chrSynthetic"),
                                          ("uncompressed", gzip.decompress(payload), "chrSynthetic")):
                with self.subTest(case=name), TemporaryDirectory() as output:
                    self.children.clear()
                    report, target = self.run_filter(data, output, reference=reference)
                    self.assert_failed_closed(report, target)
                    self.assertEqual(report.exit_code, 1)

    def test_deadline_terminates_a_blocked_native_decoder(self):
        with TemporaryDirectory() as directory, TemporaryDirectory() as output:
            began = time.monotonic()
            report, target = self.run_filter(self.bam(directory), output, delay=2,
                                             timeout_s=.3, cleanup_timeout_s=1)
            self.assertLess(time.monotonic() - began, 2)
            self.assert_failed_closed(report, target, "DeadlineExceeded")
            self.assertEqual(report.exit_code, -signal.SIGTERM)
            self.assertEqual(report.transport.state, "Cancelled")

    def test_cancellation_terminates_a_blocked_native_decoder(self):
        token = Cancellation()
        with TemporaryDirectory() as directory, TemporaryDirectory() as output:
            timer = threading.Timer(.3, token.cancel)
            timer.start()
            try:
                report, target = self.run_filter(self.bam(directory), output, delay=2,
                                                 cancellation=token, cleanup_timeout_s=1)
            finally:
                timer.cancel()
            self.assert_failed_closed(report, target, "Cancelled")
            self.assertEqual(report.exit_code, -signal.SIGTERM)
            self.assertEqual(len(self.children), 1)


@unittest.skipUnless(os.name == "posix", "The analysis supervisor currently requires POSIX")
class StagingFileTests(unittest.TestCase):
    """analysis._mkstemp keeps tempfile.mkstemp's file contract without importing tempfile."""

    def test_stage_file_matches_tempfile_mkstemp_contract(self):
        import fcntl
        import stat
        import tempfile
        with TemporaryDirectory() as directory:
            created = [analysis._mkstemp(".genewire-", ".partial", Path(directory)),
                       tempfile.mkstemp(prefix=".genewire-", suffix=".partial", dir=Path(directory))]
            try:
                observed = []
                for fd, name in created:
                    self.assertIsInstance(name, str)
                    self.assertEqual(os.path.dirname(name), os.path.abspath(directory))
                    # The recovery workspace scan accepts exactly this name shape.
                    self.assertRegex(os.path.basename(name), r"\A\.genewire-[a-z0-9_]{8}\.partial\Z")
                    info = os.fstat(fd)
                    self.assertEqual(os.stat(name).st_ino, info.st_ino)
                    observed.append((stat.S_IMODE(info.st_mode), info.st_size,
                                     fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE, os.get_inheritable(fd)))
                self.assertEqual(observed[0], observed[1])
                self.assertEqual(observed[0], (0o600, 0, os.O_RDWR, False))
            finally:
                for fd, name in created:
                    os.close(fd)
                    os.unlink(name)

    def test_stage_name_uses_the_tempfile_alphabet_without_modulo_bias(self):
        alphabet = set("abcdefghijklmnopqrstuvwxyz0123456789_")
        names = [analysis._stage_name() for _ in range(2000)]
        self.assertTrue(all(len(name) == 8 for name in names))
        self.assertEqual(set("".join(names)), alphabet)
        # Bytes at or above 222 (6 * 37) are rejected rather than folded.
        with patch.object(analysis.os, "urandom", side_effect=[b"\xff" * 7 + b"\x00", bytes([221, 1, 2, 3, 4, 5, 6, 7])]):
            self.assertEqual(analysis._stage_name(), "a" + "_" + "bcdefg")

    def test_stage_file_retries_collisions_and_never_follows_or_replaces(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".genewire-aaaaaaaa.partial").write_bytes(b"keep")
            through_link = root / "created-through-link"
            os.symlink(through_link, root / ".genewire-bbbbbbbb.partial")
            names = iter(["aaaaaaaa", "bbbbbbbb", "cccccccc"])
            with patch.object(analysis, "_stage_name", side_effect=lambda: next(names)):
                fd, name = analysis._mkstemp(".genewire-", ".partial", root)
            os.close(fd)
            self.assertEqual(name, os.path.join(os.path.abspath(root), ".genewire-cccccccc.partial"))
            self.assertEqual((root / ".genewire-aaaaaaaa.partial").read_bytes(), b"keep")
            self.assertTrue((root / ".genewire-bbbbbbbb.partial").is_symlink())
            self.assertFalse(through_link.exists())
            attempts = []
            def colliding():
                attempts.append(1)
                return "aaaaaaaa"
            with patch.object(analysis, "_stage_name", side_effect=colliding):
                with self.assertRaises(FileExistsError):
                    analysis._mkstemp(".genewire-", ".partial", root)
            # Bounded like CPython 3.14's tempfile.mkstemp, never by os.TMP_MAX.
            import tempfile
            self.assertEqual(len(attempts), tempfile.TMP_MAX)
            self.assertEqual(len(attempts), 20)
            self.assertEqual(sorted(p.name for p in root.iterdir()),
                             [".genewire-aaaaaaaa.partial", ".genewire-bbbbbbbb.partial",
                              ".genewire-cccccccc.partial"])
            with self.assertRaises(FileNotFoundError):
                analysis._mkstemp(".genewire-", ".partial", root / "missing")


if __name__ == "__main__":
    unittest.main()
