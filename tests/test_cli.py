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

    def test_config_json_grammar_is_strict_and_reported_as_schema(self):
        # RFC 0009 P2. Each variant replaces one JSON fragment of a valid config;
        # the expected field shows the grammar runs before any field check.
        with TemporaryDirectory() as directory:
            root=Path(directory)
            with service() as (origin,seen,_):
                text=config(root,origin,b"ABCD").read_text()
                self.assertIn('"start": 99',text);self.assertIn('"object_id": "synthetic"',text)
                def check(data,field):
                    path=root/"job.json";path.write_bytes(data);path.chmod(0o600)
                    if field is None:
                        return cli.load_job(path,"fetch")
                    with self.assertRaises(cli.ConfigError) as caught:
                        cli.load_job(path,"fetch")
                    self.assertEqual(caught.exception.field,field)
                def swap(old,new,field):
                    self.assertIn(old,text)
                    check(text.replace(old,new,1).encode(),field)
                nest=lambda n:"["*n+"1"+"]"*n
                check(text.encode(),None)
                for data in (b"\xef\xbb\xbf"+text.encode(),text.encode("utf-16"),text.encode("utf-16-le"),
                             text.encode("utf-32"),text.encode("utf-32-be")):
                    check(data,"schema")
                for old,new,field in [
                        ('"start": 99','"start": 99, "timeout_s": NaN',"schema"),
                        ('"start": 99','"start": 99, "timeout_s": Infinity',"schema"),
                        ('"start": 99','"start": 99, "timeout_s": -Infinity',"schema"),
                        ('"start": 99','"start": 99, "timeout_s": 1e400',"schema"),
                        ('"start": 99','"start": 99, "timeout_s": -1E400',"schema"),
                        ('"start": 99','"start": 1'+"0"*400,"schema"),
                        ('"object_id": "synthetic"','"object_id": "\\ud800"',"schema"),
                        ('"object_id": "synthetic"','"object_id": "\\udc00x"',"schema"),
                        ('"object_id": "synthetic"','"object_id": "\\ud800\\u0041"',"schema"),
                        ('"start": 99','"start": 99, "\\ud800": 1',"schema"),
                        ('"start": 99','"start": 99, "control_token_env": "\\udfff"',"schema"),
                        ('"start": 99','"start": 99, "timeout_s": '+nest(32),"schema"),
                        ('"start": 99','"start": 99, "timeout_s": '+'{"a": '*32+"1"+"}"*32,"schema"),
                        ('"start": 99','"start": 9٩',"schema"),
                        ('"start": 99','"start": 099',"schema"),
                        ('"start": 99','"start": 99,',"schema"),
                        ('"start": 99',"\"start\": 99, 'x': 1","schema"),
                        ('"addresses": ["127.0.0.1"]','"addresses": ["127.0.0.1"], "addresses": ["127.0.0.1"]',"schema"),
                        # Within the grammar: the field check reports as before.
                        ('"start": 99','"start": 99, "timeout_s": '+nest(31),"timeout_s"),
                        ('"start": 99','"start": 99, "timeout_s": '+'{"a": '*31+"1"+"}"*31,"timeout_s"),
                        ('"start": 99','"start": 99, "timeout_s": 1e-400',"timeout_s"),
                        ('"start": 99','"start": 99, "timeout_s": 1e308',"timeout_s"),
                        ('"start": 99','"start": 99, "max_source_bytes": '+str(2**64),"max_source_bytes"),
                        ('"start": 99','"start": 99, "timeout_s": 1.5',None),
                        ('"object_id": "synthetic"','"object_id": "\\ud83d\\ude00"',None),
                        ('"object_id": "synthetic"','"object_id": "\\u00e9t\\u00e9"',None)]:
                    with self.subTest(new=new[:60]):
                        swap(old,new,field)
                # Invalid and surrogate-encoding UTF-8 bytes inside a string.
                for raw in (b"\xff",b"\xed\xa0\x80",b"\xc0\xaf",b"\xf4\x90\x80\x80"):
                    with self.subTest(raw=raw):
                        check(text.encode().replace(b'"synthetic"',b'"syn'+raw+b'"',1),"schema")
                path=root/"job.json";path.write_text(text.replace('"start": 99','"start": 99, "timeout_s": NaN',1))
                process,result=invoke("fetch",path)
                self.assertEqual((process.returncode,process.stderr),(2,b""))
                self.assertEqual(result,{"operation":"fetch","ok":False,"error":"InvalidConfig","field":"schema"})
                self.assertEqual(seen,[]);self.assertFalse((root/"job").exists())

    def test_config_addresses_follow_the_core_ip_grammar_exactly(self):
        # RFC 0009 P3: the pinned corpus is checked against core_address and,
        # live, against the native client's own parse (InvalidQuery on reject).
        from genewire import Client, Destination, GeneWireError
        corpus=json.loads((Path(__file__).parent/"fetch_contract"/"addresses.json").read_text())
        self.assertIn("fe80::1%en0",corpus["reject"]);self.assertIn("::1",corpus["accept"])
        for expected,values in ((True,corpus["accept"]),(False,corpus["reject"])):
            for address in values:
                with self.subTest(address=address):
                    self.assertIs(cli.core_address(address),expected)
                    try:
                        Client("https://service.invalid/reads/",{"https://service.invalid":Destination([address])}).close()
                        native=True
                    except GeneWireError as failure:
                        self.assertEqual(str(failure),"InvalidQuery");native=False
                    self.assertIs(native,expected)
        for value in (1,None,b"127.0.0.1",["127.0.0.1"]):
            self.assertFalse(cli.core_address(value))
        with TemporaryDirectory() as directory:
            root=Path(directory)
            with service() as (origin,seen,_):
                for address in ("fe80::1%en0","::1%lo0","127.0.0.01","[::1]"," 127.0.0.1"):
                    with self.subTest(config=address):
                        path=config(root,origin,b"ABCD",destinations={origin:{"addresses":["127.0.0.1",address]}})
                        process,result=invoke("fetch",path)
                        self.assertEqual((process.returncode,process.stderr),(2,b""))
                        self.assertEqual(result,{"operation":"fetch","ok":False,"error":"InvalidConfig","field":"schema"})
                self.assertEqual(seen,[])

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
                    code=cli.main(["recover","--config",str(path)])
                result=json.loads(output.getvalue())
                self.assertEqual(code,3);self.assertEqual(result["error"],"MissingAnalysisDependency")
                self.assertIn("hint",result);self.assertFalse((root/"job").exists())
                # RFC 0009 P1: fetch has no pysam gate; it reaches its next gate.
                (root/"output.bam").write_bytes(b"keep")
                output=io.StringIO()
                with patch.object(cli.util,"find_spec",return_value=None),redirect_stdout(output):
                    code=cli.main(["fetch","--config",str(path)])
                self.assertEqual(code,1);self.assertEqual(json.loads(output.getvalue())["error"],"DestinationExists")
                self.assertEqual((root/"output.bam").read_bytes(),b"keep");(root/"output.bam").unlink()
                output=io.StringIO()
                with patch.object(cli.util,"find_spec",return_value=None),redirect_stdout(output):
                    code=cli.main(["inspect","--config",str(path)])
                self.assertEqual(code,1);self.assertEqual(json.loads(output.getvalue())["report"]["error"],"CheckpointMissing")
                self.assertEqual(seen,[])

    def test_fetch_succeeds_without_pysam_while_recover_stays_gated(self):
        # sys.modules["pysam"] = None makes both `import pysam` and
        # importlib.util.find_spec("pysam") fail as if the extra were absent.
        code='''
import sys
sys.modules["pysam"]=None
from genewire.cli import main
status=main([sys.argv[1],"--config",sys.argv[2]])
assert sys.modules["pysam"] is None
raise SystemExit(status)
'''
        with TemporaryDirectory() as directory:
            root=Path(directory);fixture=root/"source.bam";write_bam(fixture);data=fixture.read_bytes()
            with service(data) as (origin,seen,_):
                path=config(root,origin,data)
                process,result=invoke("recover",path,code=code)
                self.assertEqual((process.returncode,result["error"],process.stderr),(3,"MissingAnalysisDependency",b""))
                self.assertEqual(seen,[]);self.assertFalse((root/"job").exists())
                process,result=invoke("fetch",path,code=code)
                self.assertEqual((process.returncode,process.stderr),(0,b""))
                self.assertTrue(result["ok"]);self.assertEqual(result["report"]["state"],"AnalysisComplete")
                self.assertTrue(result["report"]["output_committed"]);self.assertTrue((root/"output.bam").stat().st_size>0)
                self.assertFalse((root/"job").exists())
                self.observe(point="FetchWithoutAnalysisExtra", exit_code=0, recover_exit_code=3)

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

    def test_non_utf8_empty_and_oversized_tokens_are_invalid_config(self):
        # RFC 0009 P6: the raw environment bytes must be non-empty, at most
        # 65,536 bytes and valid UTF-8; otherwise exit 2 before any request.
        name=b"GENEWIRE_SYNTHETIC_TOKEN"
        fallback='''
import os,sys
os.supports_bytes_environ=False  # exercise the str-environment branch too
from genewire.cli import main
raise SystemExit(main([sys.argv[1],"--config",sys.argv[2]]))
'''
        with TemporaryDirectory() as directory:
            root=Path(directory)
            with service() as (origin,seen,_):
                path=config(root,origin,b"ABCD",control_token_env=name.decode())
                for value in (b"secret-\xff-never-log",b"\xed\xa0\x80secret",b"\xc0\xafsecret",b"",b"x"*65537):
                    for code in (None,fallback):
                        with self.subTest(value=value[:16],fallback=code is not None):
                            env=dict(os.environb);env[name]=value
                            process,result=invoke("fetch",path,environment=env,code=code)
                            self.assertEqual((process.returncode,process.stderr),(2,b""))
                            self.assertEqual(result,{"operation":"fetch","ok":False,"error":"InvalidConfig",
                                                     "field":"control_token_env"})
                            self.assertNotIn(b"secret",process.stdout)
                self.assertEqual(seen,[]);self.assertFalse((root/"output.bam").exists())
            fixture=root/"source.bam";write_bam(fixture);data=fixture.read_bytes()
            with service(data) as (origin,seen,_):
                # A valid token read as bytes is still sent unchanged.
                token=b"synthetic-"+b"t"*4086
                path=config(root,origin,data,control_token_env=name.decode())
                env=dict(os.environb);env[name]=token
                process,result=invoke("fetch",path,environment=env)
                self.assertEqual(process.returncode,0,process.stderr)
                self.assertEqual(seen[0][1].get("authorization"),"Bearer "+token.decode())
                self.assertNotIn(token[:64],process.stdout+process.stderr)
                # Valid non-ASCII UTF-8 passes too and is sent as its UTF-8 bytes
                # (http.server decodes header bytes as Latin-1).
                (root/"output.bam").unlink();before=len(seen)
                token="synthetic-é中".encode()
                env[name]=token
                process,result=invoke("fetch",path,environment=env)
                self.assertEqual(process.returncode,0,process.stderr)
                self.assertEqual(seen[before][1].get("authorization"),"Bearer "+token.decode("latin-1"))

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
