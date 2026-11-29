"""Original synthetic BAM and controlled immutable-object range HTTP service."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import random
import re
import threading

from genewire.manifests import SourceManifest
from test_bam_semantics import write_fixture
from test_manifests import manifest, private
from test_cli import config


def source_bam(path):
    rng=random.Random(20261129)
    write_fixture(path,[(f'original{i}',0,'chrSynthetic',i*10,'100M',
                        ''.join(rng.choices('ACGT',k=100))) for i in range(8000)])
    path.chmod(0o600)
    return path.read_bytes()


def job(root,origin,data,*,source_version='immutable-v1',etag='"synthetic-v1"',url=None,**changes):
    m=manifest(data,origin,profile='ImmutableBamObject',source_version=source_version,
        start=0,end=1000000,object_url=url or origin+'/object?access=synthetic',etag=etag)
    private(root/'manifest.json',m.as_dict())
    return config(root,origin,data,start=0,end=1000000,source_manifest='manifest.json',source_version=source_version,**changes)


@contextmanager
def range_service(data):
    state=dict(fault=None,fault_start=65536,etag='"synthetic-v1"',gate_start=None)
    seen=[];entered=threading.Event();release=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            match=re.fullmatch(r'bytes=([0-9]+)-([0-9]+)',self.headers.get('Range',''))
            if match is None:
                self.send_error(400);return
            start,end=map(int,match.groups())
            seen.append(dict(start=start,end=end,if_match=self.headers.get('If-Match'),
                             authorization=self.headers.get('Authorization'),path=self.path))
            if state['gate_start'] is not None and start>=state['gate_start']:
                entered.set()
                if not release.wait(15):return
            fault=state['fault'] if start>=state['fault_start'] else None
            status=206
            body=data[start:end+1]
            total=len(data);response_start,response_end=start,end
            tag=state['etag'];length=len(body);encoding=None
            if fault in ('401','403','412','416'):status=int(fault);body=b'';length=0
            elif self.headers.get('If-Match')!=state['etag']:status=412;body=b'';length=0
            elif fault=='200':status=200;body=data;length=len(body)
            elif fault=='etag':tag='"changed"'
            elif fault=='weak':tag='W/'+tag
            elif fault=='total':total+=1
            elif fault=='unknown_total':total='*'
            elif fault=='range':response_start+=1;response_end+=1
            elif fault=='length':length+=1
            elif fault=='encoding':encoding='gzip'
            elif fault=='corrupt':body=bytes([body[0]^1])+body[1:]
            elif fault=='truncated':body=body[:-7]
            self.send_response(status)
            if fault!='missing_length':self.send_header('Content-Length',str(length))
            self.send_header('Content-Range',f'bytes {response_start}-{response_end}/{total}')
            if fault!='missing_etag':self.send_header('ETag',tag)
            if encoding:self.send_header('Content-Encoding',encoding)
            self.send_header('Connection','close');self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01});thread.start()
    try:yield f'http://127.0.0.1:{server.server_port}',seen,state,entered,release
    finally:
        release.set();server.shutdown();server.server_close();thread.join()
