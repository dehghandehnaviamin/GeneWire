"""Original synthetic end-to-end example; no public data or external service."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading


def _write_config(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(value, file, indent=2)
        file.write("\n")


def _batch_example(root, config, seen):
    import pysam
    from . import recovery as store
    _write_config(root / 'first.json', dict(config, destination='first.bam', workspace='first.job'))
    _write_config(root / 'second.json', dict(config, start=0, end=1,
                                            destination='second.bam', workspace='second.job'))
    _write_config(root / 'plan.json', dict(version=1, jobs=['first.json', 'second.json'], max_parallel=2))
    def execute():
        process = subprocess.run([sys.executable, '-m', 'genewire', 'batch', '--plan',
                                  str(root / 'plan.json')], capture_output=True, timeout=75)
        report = json.loads(process.stdout)
        if process.returncode or not report['ok']:
            raise RuntimeError('synthetic batch incomplete')
        return report
    first = execute()
    identities = [(root / name).stat().st_ino for name in ('first.bam', 'second.bam')]
    count = len(seen)
    retry = execute()
    if len(seen) != count or identities != [(root / name).stat().st_ino for name in ('first.bam', 'second.bam')]:
        raise RuntimeError('synthetic batch recovery mismatch')
    rows = []
    for name, expected in [('first.bam', ['B', 'C', 'D']), ('second.bam', ['A'])]:
        with pysam.AlignmentFile(root / name, 'rb') as bam:
            names = sorted(record.query_name for record in bam)
        if names != expected:
            raise RuntimeError('synthetic batch truth mismatch')
        rows.append(dict(output=name, records=len(names)))
    # All intended independent results passed truth before aggregate admission.
    # This example counts independent queries; it does not deduplicate regions.
    payload = (json.dumps(dict(version=1, complete=True, jobs=rows), sort_keys=True) + '\n').encode()
    temporary, target = root / 'analysis.partial', root / 'analysis.json'
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as output:
            if output.write(payload) != len(payload):
                raise OSError('short write')
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, target)
        temporary.unlink()
        store._sync_dir(root)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {'operation': 'batch-demo', 'ok': True, 'report': {
        'fixture': 'original synthetic independent queries; loopback only',
        'jobs': rows, 'complete_analysis': True, 'new_requests_on_retry': 0,
        'output_identity_preserved': True, 'steps': [first, retry]}}, 0


def run_demo(root, *, batch=False):
    try:
        import pysam
    except ImportError:
        return {"operation": "demo", "ok": False, "error": "MissingAnalysisDependency",
                "hint": "Install the analysis extra from the same GeneWire wheel."}, 3
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        return {"operation": "demo", "ok": False, "error": "DestinationExists"}, 1
    source = root / "synthetic.bam"
    with pysam.AlignmentFile(str(source), "wb", header={"HD": {"VN": "1.6"},
            "SQ": [{"SN": "chrSynthetic", "LN": 1000}]}) as output:
        for name, position, length in (("A", 0, 1), ("B", 99, 1), ("C", 100, 1), ("D", 98, 5)):
            record = pysam.AlignedSegment()
            record.query_name, record.query_sequence = name, "A" * length
            record.flag, record.reference_id, record.reference_start = 0, 0, position
            record.mapping_quality, record.cigar = 60, [(0, length)]
            output.write(record)
    source.chmod(0o600)
    data = source.read_bytes()
    seen = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            seen.append(self.path)
            if self.path.startswith("/reads/"):
                body = json.dumps({"htsget": {"format": "BAM", "urls": [
                    {"url": f"http://127.0.0.1:{self.server.server_port}/block"}]}}).encode()
            else:
                body = data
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
    steps = []
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        config = dict(version=1, service=origin + "/reads/",
                      destinations={origin: {"addresses": ["127.0.0.1"]}},
                      object_id="synthetic", reference="chrSynthetic", start=99, end=101,
                      destination="result.bam", workspace="job",
                      expected_sha256=hashlib.sha256(data).hexdigest(), loopback_http_for_tests=True)
        if batch:
            return _batch_example(root, config, seen)
        _write_config(root / "fetch.json", dict(config, destination="stream.bam", workspace="stream.job"))
        def command(operation, path="job.json", extra=()):
            completed = subprocess.run([sys.executable, "-m", "genewire", operation,
                                        "--config", str(root / path), *extra], capture_output=True, timeout=30)
            result = json.loads(completed.stdout)
            if completed.returncode or not result["ok"]:
                raise RuntimeError("synthetic command failed")
            steps.append(result)
            return result
        _write_config(root / 'base.json', config)
        _write_config(root / 'descriptor.json', dict(version=1,profile='HtsgetBamRegional',
                                                   source_version='original-synthetic-v1',chunk_bytes=65536))
        command('manifest', 'base.json', ('--source', str(source), '--descriptor', str(root/'descriptor.json'),
                                        '--output', str(root/'manifest.json')))
        if seen:
            raise RuntimeError('local producer unexpectedly requested network')
        _write_config(root / 'job.json', dict(config,source_manifest='manifest.json',source_version='original-synthetic-v1'))
        command("fetch", "fetch.json")
        first_recovery=command("recover")
        if first_recovery['report']['transport']['integrity'] != 'Sha256AndChunksVerified':
            raise RuntimeError('installed manifest integrity missing')
        inode = (root / "result.bam").stat().st_ino
        command("inspect")
        command("clean")
        requests = len(seen)
        command("recover")
        command("inspect")
        for name in ("result.bam", "stream.bam"):
            with pysam.AlignmentFile(str(root / name), "rb") as result:
                if sorted(record.query_name for record in result) != ["B", "C", "D"]:
                    raise RuntimeError("synthetic truth mismatch")
        if len(seen) != requests or (root / "result.bam").stat().st_ino != inode:
            raise RuntimeError("synthetic recovery mismatch")
        return {"operation": "demo", "ok": True, "report": {
            "fixture": "original synthetic A/B/C/D; loopback test mode only",
            "records": ["B", "C", "D"], "source_bytes": len(data),
            "new_requests_after_release": 0, "output_identity_preserved": True,
            "manifest_verified": True,
            "steps": steps, "files": ["job.json", "fetch.json", "base.json", "descriptor.json", "manifest.json", "result.bam", "stream.bam", "synthetic.bam"],
        }}, 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
