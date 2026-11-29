"""Operational immutable-cache costs from fresh exact-artifact CLI invocations."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import random
import re
import signal
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
import threading
import time

import psutil
import pysam

from _competitive_support import fixture, truth
from _evidence import source_hashes
from check_competitive import install_client, kernel_rss_bytes, metric_summary, poll_child_usage, sample_storage


@contextmanager
def service(data):
    condition=threading.Condition()
    state=dict(deny_after=None,active=0,connections=0,traces=[])
    class Server(ThreadingHTTPServer):
        def get_request(self):
            result=super().get_request()
            with condition:state['connections']+=1
            return result
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            with condition:state['active']+=1
            status=400;body=b'';start=end=None
            try:
                match=re.fullmatch(r'bytes=([0-9]+)-([0-9]+)',self.headers.get('Range',''))
                if self.path=='/object' and match:
                    start,end=map(int,match.groups())
                    if not 0<=start<=end<len(data):status=416
                    elif self.headers.get('If-Match')!='"cost-v1"':status=412
                    elif state['deny_after'] is not None and start>=state['deny_after']:status=403
                    else:status=206;body=data[start:end+1]
                self.send_response(status);self.send_header('Content-Length',str(len(body)))
                if status==206:
                    self.send_header('Content-Range',f'bytes {start}-{end}/{len(data)}')
                    self.send_header('ETag','"cost-v1"')
                self.send_header('Connection','close');self.end_headers();self.close_connection=True
                if body:self.wfile.write(body)
            finally:
                with condition:
                    state['traces'].append(dict(start=start,end=end,status=status,body_bytes=len(body)))
                    state['active']-=1;condition.notify_all()
    server=Server(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01});thread.start()
    def reset(deny_after=None):
        with condition:
            if not condition.wait_for(lambda:state['active']==0,timeout=10):raise RuntimeError('active range service')
            state.update(deny_after=deny_after,connections=0,traces=[])
    def snapshot():
        with condition:
            if not condition.wait_for(lambda:state['active']==0,timeout=10):raise RuntimeError('active range service')
            traces=list(state['traces'])
            return dict(connections=state['connections'],requests=len(traces),
                        response_body_bytes=sum(x['body_bytes'] for x in traces),ranges=traces)
    try:yield f'http://127.0.0.1:{server.server_port}',reset,snapshot
    finally:server.shutdown();server.server_close();thread.join(timeout=5)


def private(path,value):
    path.write_text(json.dumps(value));path.chmod(0o600)


def retained(root):
    chunks=sum(p.stat().st_size for p in (root/'job.source').glob('chunk-*') if p.is_file())
    source=root/'job/source.bam';partial=root/'job/source.partial'
    result=root/'job/result.bam';output=root/'output.bam'
    logical,unique=sample_storage(root)
    return dict(cache_chunk_bytes=chunks,job_source_bytes=source.stat().st_size if source.exists() else 0,
                job_partial_source_bytes=partial.stat().st_size if partial.exists() else 0,
                result_alias_bytes=result.stat().st_size if result.exists() else 0,
                public_output_bytes=output.stat().st_size if output.exists() else 0,
                all_file_logical_bytes=logical,all_unique_file_payload_bytes=unique)


def measure(executable,operation,root):
    with TemporaryFile() as stdout_file, TemporaryFile() as stderr_file:
        return _measure(executable,operation,root,stdout_file,stderr_file)


def _measure(executable,operation,root,stdout_file,stderr_file):
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONHOME','PYTHONPATH','VIRTUAL_ENV')
         and not k.upper().endswith('_PROXY')}
    env.update(PYTHONNOUSERSITE='1',NO_PROXY='127.0.0.1,localhost')
    before=retained(root);began=time.perf_counter_ns()
    # File-backed diagnostics cannot deadlock a polled child on a full pipe.
    # Read a bounded JSON report only after exit; never publish raw stderr.
    process=subprocess.Popen([str(executable),'-m','genewire',operation,'--config',str(root/'job.json')],
        cwd=root,env=env,stdout=stdout_file,stderr=stderr_file,start_new_session=True)
    view=psutil.Process(process.pid);peak=logical=unique=samples=denials=0;usage=None;timed_out=False
    try:
        while True:
            usage=poll_child_usage(process)
            if usage is not None:break
            try:
                rss=0
                for member in [view,*view.children(recursive=True)]:
                    try:rss+=member.memory_info().rss
                    except psutil.NoSuchProcess:pass
                    except psutil.AccessDenied:denials+=1
                peak=max(peak,rss);samples+=1
                names,payload=sample_storage(root);logical=max(logical,names);unique=max(unique,payload)
            except (psutil.NoSuchProcess,FileNotFoundError):pass
            if time.perf_counter_ns()-began>120*10**9:
                timed_out=True;os.killpg(process.pid,signal.SIGKILL)
            time.sleep(.002)
        process.wait(timeout=10)
    finally:
        if process.returncode is None:
            os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=10)
    elapsed=time.perf_counter_ns()-began
    stdout_file.seek(0);stdout=stdout_file.read(128*1024+1)
    if len(stdout)>128*1024:raise ValueError('lifecycle report budget')
    report=json.loads(stdout)
    complete=usage is not None and samples>0 and peak>0 and denials==0 and not timed_out
    return dict(operation=operation,exit_code=process.returncode,report=report,
        elapsed_ns=elapsed,client_tree_cpu_seconds=usage.ru_utime+usage.ru_stime if usage else None,
        sampled_client_tree_peak_rss_bytes=peak if complete else None,
        kernel_child_max_rss_bytes=kernel_rss_bytes(usage) if usage else None,
        sampled_peak_logical_storage_bytes=logical,sampled_peak_unique_file_payload_bytes=unique,
        rss_samples=samples,rss_access_denials=denials,measurement_complete=complete,
        retained_before=before,retained_after=retained(root))


def run(bundle,qualification,count,repetitions,warmups):
    hashes=source_hashes();protocol=Path(__file__).resolve().parents[1]/'docs/benchmarks/bam-components.md'
    protocol_hash=hashlib.sha256(protocol.read_bytes()).hexdigest();observations=[]
    rng=random.Random(20261129)
    with TemporaryDirectory(prefix='genewire-lifecycle-costs-') as directory:
        base=Path(directory);executable,client=install_client(base,bundle,qualification)
        source=base/'synthetic.bam';fixture(source,count);source.chmod(0o600)
        data=source.read_bytes();expected=truth(source)
        with pysam.AlignmentFile(source,'rb') as bam:header=bam.header.to_dict()
        if len(data)<=4*1024**2:raise ValueError('fixture must exceed largest chunk')
        with service(data) as (origin,reset,snapshot):
            cells=[(chunk,mode) for chunk in (65536,4*1024**2) for mode in ('interrupted','uninterrupted')]
            for repeat in range(-warmups,repetitions):
                order=list(cells);rng.shuffle(order)
                for chunk,mode in order:
                    root=base/'job-root';root.mkdir(mode=0o700)
                    manifest=dict(version=1,profile='ImmutableBamObject',source_version='cost-v1',
                        query=dict(service=origin+'/reads/',object_id='synthetic',reference='chrSynthetic',start=0,end=count*10),
                        source=dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),chunk_bytes=chunk,
                            chunk_sha256=[hashlib.sha256(data[i:i+chunk]).hexdigest() for i in range(0,len(data),chunk)],
                            object_url=origin+'/object',etag='"cost-v1"'))
                    private(root/'manifest.json',manifest)
                    private(root/'job.json',dict(version=1,**manifest['query'],
                        destinations={origin:{'addresses':['127.0.0.1']}},destination='output.bam',workspace='job',
                        expected_sha256=manifest['source']['sha256'],source_manifest='manifest.json',source_version='cost-v1',
                        loopback_http_for_tests=True))
                    steps=[];identity=None
                    operations=([('interrupted','recover',chunk),('resumed','recover',None)] if mode=='interrupted'
                                else [('fresh','recover',None)])
                    operations += [('accepted-retry','recover',None),('inspect','inspect',None),
                                   ('clean','clean',None),('released-retry','recover',None)]
                    for label,operation,deny in operations:
                        reset(deny);item=measure(executable,operation,root);network=snapshot()
                        report=item['report'];detail=report['report'];correct=item['measurement_complete']
                        if label=='interrupted':
                            correct=correct and item['exit_code']==1 and detail['error']=='AccessDenied'
                            correct=correct and not (root/'output.bam').exists() and detail['source_cache']['retained_source_bytes']==chunk
                            correct=correct and network['response_body_bytes']==chunk
                        else:
                            correct=correct and item['exit_code']==0 and report['ok'] is True
                            correct=correct and truth(root/'output.bam')==expected
                            with pysam.AlignmentFile(root/'output.bam','rb') as bam:
                                correct=correct and bam.header.to_dict()==header
                            info=(root/'output.bam').stat();now=(info.st_dev,info.st_ino)
                            if identity is None:identity=now
                            correct=correct and now==identity
                            if label=='resumed':
                                cache=detail['source_cache']
                                correct=correct and cache['bytes_reused']==chunk and cache['bytes_downloaded']==len(data)-chunk
                                correct=correct and network['response_body_bytes']==len(data)-chunk and network['ranges'][0]['start']==chunk
                            if label=='fresh':correct=correct and network['response_body_bytes']==len(data)
                            if label in ('accepted-retry','inspect','clean','released-retry'):
                                correct=correct and network['requests']==0
                            if label in ('clean','released-retry'):
                                correct=correct and item['retained_after']['cache_chunk_bytes']==0 and item['retained_after']['job_source_bytes']==0
                        steps.append(dict(label=label,chunk_bytes=chunk,mode=mode,repeat=repeat,warmup=repeat<0,
                            output_and_reuse_correct=bool(correct),**item,network=network))
                    observations.extend(steps)
                    import shutil
                    shutil.rmtree(root) # owned ephemeral experiment directory only
    metrics=('elapsed_ns','client_tree_cpu_seconds','sampled_client_tree_peak_rss_bytes')
    summaries=[]
    for chunk,mode in cells:
        rows=[x for x in observations if x['chunk_bytes']==chunk and x['mode']==mode and not x['warmup']]
        for label in dict.fromkeys(x['label'] for x in rows):
            cell=[x for x in rows if x['label']==label]
            summaries.append(dict(chunk_bytes=chunk,mode=mode,label=label,runs=len(cell),
                failures=sum(not x['output_and_reuse_correct'] for x in cell),
                metrics={m:metric_summary(cell,m) for m in metrics}))
    if hashes!=source_hashes() or hashlib.sha256(protocol.read_bytes()).hexdigest()!=protocol_hash:
        raise RuntimeError('lifecycle source/protocol changed')
    return dict(successful=all(x['output_and_reuse_correct'] for x in observations),
        qualifying_lifecycle_matrix=repetitions>=10 and warmups>=2,
        implementation_file_sha256=hashes,protocol_sha256=protocol_hash,qualified_client=client,
        fixture=dict(records=count,source_bytes=len(data),sha256=hashlib.sha256(data).hexdigest()),
        platform=platform.platform(),seed=20261129,repetitions=repetitions,warmups=warmups,
        observations=observations,summaries=summaries,
        scope='qualified artifact operational costs; no durable-recovery competitor ranking',
        limits='controlled loopback forced-close HTTP; 2ms sampling/shared host/warm files; physical I/O and allocation unavailable; kernel RSS diagnostic only; file payload deduplicates hardlinks, metadata counts disclosed separately')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('qualified-bundle','qualification-report','report'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--records',type=int,default=200000)
    parser.add_argument('--repetitions',type=int,default=10);parser.add_argument('--warmups',type=int,default=2)
    args=parser.parse_args()
    if not (150000<=args.records<=1000000 and 1<=args.repetitions<=30 and 0<=args.warmups<=5):
        parser.error('invalid bounded lifecycle matrix')
    report=run(args.qualified_bundle,args.qualification_report,args.records,args.repetitions,args.warmups)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print('Lifecycle observations:',len(report['observations']),'successful:',report['successful'])
    raise SystemExit(0 if report['successful'] else 1)
