"""Actual CLI subprocesses, private config, lifecycle, privacy and signals."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from genewire import Cancellation, cli
from test_python_stream import client, service, write_bam


# Not needed by a plain fetch job: staging creates its file without tempfile
# (and so without shutil and its compression modules), receipts import hashlib
# only where they hash, and inspect/clean load genewire.jobs on first use.
FETCH_DEFERRED = ("tempfile", "shutil", "bz2", "lzma", "hashlib", "genewire.jobs")


def config(root, origin, data, **changes):
    value = dict(version=1, service=origin + "/reads/", destinations={origin: {"addresses": ["127.0.0.1"]}},
                 object_id="synthetic", reference="chrSynthetic", start=99, end=101,
                 destination="output.bam", workspace="job", expected_sha256=hashlib.sha256(data).hexdigest(),
                 loopback_http_for_tests=True)
    value.update(changes)
    path = root / "job.json"
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path


def invoke(operation, path, *, environment=None, code=None):
    arguments = [sys.executable, "-m", "genewire", operation, "--config", str(path)]
    if code is not None:
        arguments = [sys.executable, "-c", code, operation, str(path)]
    result = subprocess.run(arguments, capture_output=True, timeout=20, env=environment)
    return result, json.loads(result.stdout)


@unittest.skipUnless(os.name == "posix", "CLI BAM jobs require POSIX")
class CliTests(unittest.TestCase):
    def test_version_is_lazy_and_still_reported(self):
        probe = "import sys, genewire.cli; print('importlib.metadata' in sys.modules)"
        imported = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=30)
        self.assertEqual((imported.returncode, imported.stdout.strip()), (0, "False"))
        from importlib import metadata
        shown = subprocess.run([sys.executable, "-I", "-m", "genewire", "--version"], capture_output=True, text=True, timeout=30)
        self.assertEqual((shown.returncode, shown.stdout, shown.stderr), (0, metadata.version("genewire") + "\n", ""))

    def test_cli_import_defers_modules_the_fetch_path_does_not_need(self):
        probe = ("import json, sys, genewire.cli; "
                 f"print(json.dumps([m for m in {list(FETCH_DEFERRED)!r} if m in sys.modules]))")
        imported = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=30)
        self.assertEqual((imported.returncode, imported.stderr), (0, ""))
        self.assertEqual(json.loads(imported.stdout), [])
        # Deferred names stay importable from their previous modules.
        import tempfile
        from genewire import analysis, jobs, recovery
        from genewire.cli import clean_bam_job, inspect_bam_job
        self.assertIs(inspect_bam_job, jobs.inspect_bam_job)
        self.assertIs(clean_bam_job, jobs.clean_bam_job)
        self.assertIs(analysis.tempfile, tempfile)
        self.assertIs(recovery.hashlib, hashlib)
        for module in (cli, analysis, recovery):
            with self.assertRaises(AttributeError):
                module.not_a_genewire_name

    def test_fetch_job_completes_without_loading_deferred_modules(self):
        code = ("import json, sys\nfrom genewire.cli import main\n"
                "code = main(['fetch', '--config', sys.argv[1]])\n"
                f"print(json.dumps([m for m in {list(FETCH_DEFERRED)!r} if m in sys.modules]), file=sys.stderr)\n"
                "raise SystemExit(code)\n")
        with TemporaryDirectory() as directory:
            root = Path(directory); fixture = root / "source.bam"; write_bam(fixture); data = fixture.read_bytes()
            with service(data) as (origin, _, _):
                path = config(root, origin, data)
                process = subprocess.run([sys.executable, "-I", "-c", code, str(path)],
                                         capture_output=True, text=True, timeout=30)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(json.loads(process.stdout)["report"]["state"], "AnalysisComplete")
                self.assertEqual(json.loads(process.stderr.splitlines()[-1]), [])
                self.assertTrue((root / "output.bam").exists())

    def test_help_width_and_text_match_the_stock_argparse_formatter(self):
        import argparse
        import fcntl
        import pty
        import struct
        import termios
        base = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}
        def layouts():
            ours, stock = cli._HelpFormatter("genewire"), argparse.HelpFormatter("genewire")
            return [(f._width, f._max_help_position) for f in (ours, stock)]
        def help_text(arguments):
            output = io.StringIO()
            with redirect_stdout(output), self.assertRaises(SystemExit):
                cli.main(arguments)
            return output.getvalue()
        for columns in (None, "40", "200", "0", "-3", "junk"):
            with patch.dict(os.environ, base if columns is None else dict(base, COLUMNS=columns), clear=True):
                ours, stock = layouts()
                self.assertEqual(ours, stock, columns)
                shown = [help_text(["--help"]), help_text(["fetch", "--help"])]
                with patch.object(cli, "_HelpFormatter", argparse.HelpFormatter):
                    self.assertEqual(shown, [help_text(["--help"]), help_text(["fetch", "--help"])])
        with patch.dict(os.environ, base, clear=True), patch.object(sys, "__stdout__", None):
            self.assertEqual(*layouts())
        leader, follower = pty.openpty()
        try:
            fcntl.ioctl(follower, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 133, 0, 0))
            with open(follower, "w", closefd=False) as terminal, patch.object(sys, "__stdout__", terminal):
                for environment in (base, dict(base, LINES="10"), dict(base, COLUMNS="90")):
                    with patch.dict(os.environ, environment, clear=True):
                        ours, stock = layouts()
                        self.assertEqual(ours, stock)
                        self.assertEqual(ours[0], 88 if "COLUMNS" in environment else 131)
        finally:
            os.close(leader)
            os.close(follower)

    def observe(self, **value):
        self.__dict__.setdefault("cli_observations", []).append(value)

    def test_signal_context_restores_handlers_and_closes_fds_on_exception(self):
        before={number:signal.getsignal(number) for number in (signal.SIGINT,signal.SIGTERM)}
        count=len(list(Path("/dev/fd").iterdir()))
        for _ in range(25):
            with self.assertRaisesRegex(ValueError,"synthetic"):
                with cli._signals(Cancellation()) as state:
                    raise ValueError("synthetic")
            self.assertTrue(state["cleanup_complete"])
        self.assertEqual({n:signal.getsignal(n) for n in before},before)
        self.assertEqual(len(list(Path("/dev/fd").iterdir())),count)

    def test_real_subprocess_lifecycle_relative_paths_and_no_network_after_release(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "source.bam"
            write_bam(fixture)
            data = fixture.read_bytes()
            with service(data) as (origin, seen, _):
                path = config(root, origin, data)
                process, result = invoke("recover", path)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertTrue(result["ok"])
                self.assertEqual(result["report"]["phase"], "Committed")
                inode = (root / "output.bam").stat().st_ino
                before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ino) for p in (root / "job").iterdir()}
                count = len(seen)
                process, result = invoke("inspect", path)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(result["report"]["state"], "Inspected")
                after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ino) for p in (root / "job").iterdir()}
                self.assertEqual(before, after)
                process, result = invoke("clean", path)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(result["report"]["phase"], "Released")
                self.assertEqual(result["report"]["retained_source_bytes"], 0)
                process, result = invoke("recover", path)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertIsNone(result["report"]["transport"])
                self.assertEqual(len(seen), count)
                self.assertEqual((root / "output.bam").stat().st_ino, inode)
                self.observe(point="InstalledStyleLifecycle", released=True, requests_after_commit=0)

    def test_fetch_uses_environment_credentials_and_sanitizes_report(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); fixture = root / "source.bam"; write_bam(fixture)
            data = fixture.read_bytes()
            with service(data) as (origin, seen, _):
                path = config(root, origin, data, control_token_env="GENEWIRE_SYNTHETIC_TOKEN")
                env = dict(os.environ, GENEWIRE_SYNTHETIC_TOKEN="synthetic-secret-never-log")
                process, result = invoke("fetch", path, environment=env)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(result["report"]["state"], "AnalysisComplete")
                self.assertEqual(seen[0][1].get("authorization"), "Bearer synthetic-secret-never-log")
                self.assertNotIn("authorization", {k.lower(): v for k,v in seen[-1][1].items()})
                text = process.stdout + process.stderr
                for value in (b"synthetic-secret-never-log", origin.encode(), b"chrSynthetic", str(root).encode()):
                    self.assertNotIn(value, text)
                self.assertFalse((root / "job").exists())
                self.observe(point="CredentialAndReportPrivacy", secret_echoed=False)

    def test_bad_configurations_fail_without_network_or_workspace(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with service() as (origin, seen, _):
                variants = [dict(version=True), dict(start=True), dict(start=-1), dict(end=99),
                            dict(object_id=".."), dict(reference="*"), dict(unknown_secret="do-not-echo"),
                            dict(timeout_s=float("nan")), dict(timeout_ms=0), dict(max_source_bytes=0),
                            dict(expected_sha256="bad"), dict(control_token_env="bad-name"),
                            dict(destinations={origin: {"addresses": ["not-an-ip"]}})]
                for change in variants:
                    with self.subTest(change=change):
                        path = config(root, origin, b"ABCD", **change)
                        process, result = invoke("recover", path)
                        self.assertEqual(process.returncode, 2, process.stderr)
                        self.assertEqual(result["error"], "InvalidConfig")
                        self.assertNotIn(b"do-not-echo", process.stdout + process.stderr)
                self.assertEqual(seen, [])
                self.assertFalse((root / "job").exists())

    def test_config_file_limits_duplicates_permissions_links_and_fifo_fail_closed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with service() as (origin, seen, _):
                for fault in ("large", "duplicate", "mode", "symlink", "hardlink", "fifo"):
                    with self.subTest(fault=fault):
                        path = config(root, origin, b"ABCD")
                        if fault == "large":path.write_text(" " * 65537)
                        elif fault == "duplicate":path.write_text('{"version":1,"version":1}')
                        elif fault == "mode":path.chmod(0o644)
                        elif fault == "symlink":
                            target = root / "keep.json"; path.rename(target); path.symlink_to(target)
                        elif fault == "hardlink":os.link(path, root / "alias.json")
                        else:path.unlink();os.mkfifo(path,0o600)
                        process, result = invoke("inspect", path)
                        self.assertEqual(process.returncode, 2, process.stderr)
                        self.assertEqual(result["error"], "InvalidConfig")
                        path.unlink()
                        for extra in (root / "keep.json",root / "alias.json"):
                            if extra.exists():extra.unlink()
                self.assertEqual(seen, [])

    def test_missing_digest_is_allowed_only_for_fetch_and_existing_destination_is_preserved(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with service() as (origin, seen, _):
                path = config(root, origin, b"ABCD")
                value = json.loads(path.read_text());value.pop("expected_sha256");path.write_text(json.dumps(value))
                for operation in ("recover", "inspect", "clean"):
                    process, result = invoke(operation,path)
                    self.assertEqual(process.returncode,2,process.stderr)
                    self.assertEqual(result["field"],"expected_sha256")
                target=root/"output.bam";target.symlink_to(root/"missing")
                process,result=invoke("fetch",path)
                self.assertEqual(result["error"],"DestinationExists")
                self.assertTrue(target.is_symlink());self.assertEqual(seen,[])

    def test_missing_analysis_dependency_is_explicit_and_management_stays_available(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            with service() as (origin,seen,_):
                path=config(root,origin,b"ABCD")
                output=io.StringIO()
                with patch.object(cli.util,"find_spec",return_value=None),redirect_stdout(output):
                    code=cli.main(["fetch","--config",str(path)])
                self.assertEqual(code,3);self.assertEqual(json.loads(output.getvalue())["error"],"MissingAnalysisDependency")
                output=io.StringIO()
                with patch.object(cli.util,"find_spec",return_value=None),redirect_stdout(output):
                    code=cli.main(["inspect","--config",str(path)])
                self.assertEqual(code,1);self.assertEqual(json.loads(output.getvalue())["report"]["error"],"CheckpointMissing")
                self.assertEqual(seen,[])

    def test_decoder_failure_and_missing_token_do_not_publish_or_leak(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            with service(b"invalid BAM") as (origin,seen,_):
                path=config(root,origin,b"invalid BAM")
                process,result=invoke("fetch",path)
                self.assertEqual(process.returncode,1,process.stderr)
                self.assertEqual(result["report"]["error"],"ConsumerFailed")
                self.assertFalse((root/"output.bam").exists())
                before=len(seen)
                path=config(root,origin,b"ABCD",control_token_env="GENEWIRE_ABSENT_TOKEN")
                env=dict(os.environ);env.pop("GENEWIRE_ABSENT_TOKEN",None)
                process,result=invoke("recover",path,environment=env)
                self.assertEqual(process.returncode,2,process.stderr)
                self.assertEqual(len(seen),before)

    def test_sigint_and_sigterm_interrupt_native_wait_and_allow_fresh_recovery(self):
        for number in (signal.SIGINT,signal.SIGTERM):
            with self.subTest(signal=number),TemporaryDirectory() as directory:
                root=Path(directory);fixture=root/"source.bam";write_bam(fixture);data=fixture.read_bytes()
                entered,release=threading.Event(),threading.Event()
                with service(data,block_gate=(entered,release)) as (origin,seen,_):
                    path=config(root,origin,data)
                    process=subprocess.Popen([sys.executable,"-m","genewire","recover","--config",str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                    try:
                        self.assertTrue(entered.wait(10));process.send_signal(number)
                        out,err=process.communicate(timeout=5)
                    finally:
                        release.set()
                        if process.poll() is None:process.kill();process.communicate()
                    self.assertEqual(process.returncode,128+number,err)
                    self.assertEqual(json.loads(out)["report"]["error"],"Cancelled")
                    self.assertFalse((root/"output.bam").exists())
                    retry,result=invoke("recover",path)
                    self.assertEqual(retry.returncode,0,retry.stderr)
                    self.observe(point="SignalDuringNativeRead", signal=number, recovered=True)

    def test_signal_inside_publication_does_not_deadlock_or_retract_accepted_output(self):
        code='''
import os,signal,sys
from pathlib import Path
from unittest.mock import patch
from genewire.cli import main
original=os.link
def link(source,target,*args,**kwargs):
    result=original(source,target,*args,**kwargs)
    if Path(target).name=='output.bam':
        os.kill(os.getpid(),signal.SIGINT)
    return result
with patch('os.link',side_effect=link):
    raise SystemExit(main([sys.argv[1],'--config',sys.argv[2]]))
'''
        with TemporaryDirectory() as directory:
            root=Path(directory);fixture=root/"source.bam";write_bam(fixture);data=fixture.read_bytes()
            with service(data) as (origin,_,_):
                process,result=invoke("recover",config(root,origin,data),code=code)
                self.assertEqual(process.returncode,0,process.stderr)
                self.assertTrue(result["report"]["output_committed"])
                self.assertEqual(result["report"]["phase"],"Committed")
                self.assertTrue((root/"output.bam").exists())
                self.observe(point="SignalDuringPublication", accepted_output_preserved=True)

    def test_invalid_arguments_are_sanitized_and_demo_is_reproducible(self):
        process=subprocess.run([sys.executable,"-m","genewire","private-secret-argument"],capture_output=True,timeout=5)
        self.assertEqual(process.returncode,2)
        self.assertNotIn(b"private-secret-argument",process.stdout+process.stderr)
        with TemporaryDirectory() as directory:
            path=Path(directory)/"demo"
            # Seven independently bounded 30-second commands run sequentially.
            # The outer watchdog must permit their aggregate bound plus startup.
            process=subprocess.run([sys.executable,"-m","genewire","demo","--directory",str(path)],capture_output=True,timeout=260)
            self.assertEqual(process.returncode,0,process.stdout+process.stderr)
            report=json.loads(process.stdout)["report"]
            self.assertEqual(report["records"],["B","C","D"])
            self.assertEqual(report["new_requests_after_release"],0)
            self.assertEqual((path/"job.json").stat().st_mode&0o777,0o600)
            self.assertEqual((path.stat().st_mode&0o777),0o700)
            self.observe(point="SyntheticDemo", records=report["records"], fresh_process_steps=len(report["steps"]))


if __name__ == "__main__":
    unittest.main()
