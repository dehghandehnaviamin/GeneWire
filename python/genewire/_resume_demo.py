"""Original synthetic installed example of validated missing-range recovery."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import threading

from ._demo import _write_config


def _truth(path):
    import pysam
    count=0;digest=hashlib.sha256()
    with pysam.AlignmentFile(path,'rb') as bam:
        header=bam.header.to_dict()
        for record in bam:
            digest.update((record.to_string()+'\n').encode());count+=1
    return count,digest.hexdigest(),header


def run_resume_demo(root):
    try:import pysam
    except ImportError:return {'operation':'resume-demo','ok':False,'error':'MissingAnalysisDependency'},3
    try:root.mkdir(mode=0o700)
    except FileExistsError:return {'operation':'resume-demo','ok':False,'error':'DestinationExists'},1
    source=root/'synthetic.bam';rng=random.Random(20261129)
    with pysam.AlignmentFile(source,'wb',header={'HD':{'VN':'1.6','SO':'coordinate'},'SQ':[{'SN':'chrSynthetic','LN':1000000}]}) as output:
        for index in range(8000):
            record=pysam.AlignedSegment()
            record.query_name=f'original{index}';record.query_sequence=''.join(rng.choices('ACGT',k=100))
            record.flag=0;record.reference_id=0;record.reference_start=index*10;record.mapping_quality=42;record.cigar=[(0,100)]
            output.write(record)
    source.chmod(0o600);data=source.read_bytes();expected=_truth(source)
    if len(data)<=65536:raise RuntimeError('synthetic fixture has no resumable suffix')
    seen=[];state={'allow_suffix':False}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            match=re.fullmatch(r'bytes=([0-9]+)-([0-9]+)',self.headers.get('Range',''))
            if match is None:self.send_error(400);return
            start,end=map(int,match.groups());seen.append(start)
            if not 0<=start<=end<len(data):self.send_error(416);return
            denied=start>=65536 and not state['allow_suffix']
            if self.headers.get('If-Match')!='"demo-v1"':self.send_error(412);return
            body=b'' if denied else data[start:end+1]
            self.send_response(403 if denied else 206);self.send_header('Content-Length',str(len(body)))
            if not denied:
                self.send_header('Content-Range',f'bytes {start}-{end}/{len(data)}');self.send_header('ETag','"demo-v1"')
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01});thread.start()
    steps=[]
    try:
        origin=f'http://127.0.0.1:{server.server_port}'
        base=dict(version=1,service=origin+'/reads/',destinations={origin:{'addresses':['127.0.0.1']}},
            object_id='synthetic',reference='chrSynthetic',start=0,end=1000000,destination='result.bam',workspace='job',
            expected_sha256=hashlib.sha256(data).hexdigest(),loopback_http_for_tests=True)
        _write_config(root/'base.json',base)
        _write_config(root/'descriptor.json',dict(version=1,profile='ImmutableBamObject',source_version='original-resume-v1',
            chunk_bytes=65536,object_url=origin+'/object',etag='"demo-v1"'))
        def command(operation,*,config='job.json',extra=(),expected_code=0):
            process=subprocess.run([sys.executable,'-m','genewire',operation,'--config',str(root/config),*extra],capture_output=True,timeout=30)
            report=json.loads(process.stdout)
            if process.returncode!=expected_code or report['ok']!=(expected_code==0):raise RuntimeError('synthetic resume command failed')
            steps.append(report);return report
        command('manifest',config='base.json',extra=('--source',str(source),'--descriptor',str(root/'descriptor.json'),'--output',str(root/'manifest.json')))
        if seen:raise RuntimeError('local manifest producer used network')
        _write_config(root/'job.json',dict(base,source_manifest='manifest.json',source_version='original-resume-v1'))
        interrupted=command('recover',expected_code=1)
        if interrupted['report']['error']!='AccessDenied' or (root/'result.bam').exists():raise RuntimeError('partial output accepted')
        if interrupted['report']['source_cache']['retained_source_bytes']!=65536:raise RuntimeError('verified prefix missing')
        count=len(seen);state['allow_suffix']=True
        recovered=command('recover');cache=recovered['report']['source_cache']
        if seen[count]!=65536 or cache['bytes_reused']!=65536 or cache['bytes_downloaded']!=len(data)-65536:
            raise RuntimeError('missing-range reuse mismatch')
        if _truth(root/'result.bam')!=expected:raise RuntimeError('full-record truth mismatch')
        inode=(root/'result.bam').stat().st_ino;count=len(seen)
        command('inspect');cleaned=command('clean')
        if cleaned['report']['source_cache']['retained_source_bytes']!=0:raise RuntimeError('cache source not released')
        final=command('recover')
        if len(seen)!=count or final['report']['transport'] is not None or (root/'result.bam').stat().st_ino!=inode:
            raise RuntimeError('accepted retry mismatch')
        return {'operation':'resume-demo','ok':True,'report':dict(
            fixture='original 8000-record synthetic BAM; loopback only',records=8000,source_bytes=len(data),
            bytes_reused=cache['bytes_reused'],new_network_bytes=cache['bytes_downloaded'],
            new_requests_after_release=0,output_identity_preserved=True,full_record_digest_matched=True,steps=steps)},0
    finally:
        server.shutdown();server.server_close();thread.join()
