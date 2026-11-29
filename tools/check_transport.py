"""Opaque native-range attribution, with actual accepted TCP connection counts."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import random
import re
import signal
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory,TemporaryFile
import threading
import time

import psutil

from _competitive_support import fixture
from _evidence import source_hashes
from check_competitive import comparison,install_client,kernel_rss_bytes,metric_summary,poll_child_usage


def certificate(root):
    root.mkdir(mode=0o700)
    ca,key,leaf,leafkey,csr,ext=[root/name for name in ('ca.pem','ca-key.pem','leaf.pem','leaf-key.pem','leaf.csr','ext.cnf')]
    ext.write_text('subjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
    commands=[['req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(ca),
               '-days','1','-subj','/CN=transport-local-root','-addext','basicConstraints=critical,CA:TRUE',
               '-addext','keyUsage=critical,keyCertSign,cRLSign','-addext','subjectKeyIdentifier=hash',
               '-addext','authorityKeyIdentifier=keyid:always'],
              ['req','-new','-newkey','rsa:2048','-nodes','-keyout',str(leafkey),'-out',str(csr),'-subj','/CN=transport-local'],
              ['x509','-req','-in',str(csr),'-CA',str(ca),'-CAkey',str(key),'-set_serial','1',
               '-days','1','-extfile',str(ext),'-out',str(leaf)]]
    for args in commands:subprocess.run(['openssl',*args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    for p in (key,leafkey):p.chmod(0o600)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version=context.maximum_version=ssl.TLSVersion.TLSv1_3
    context.num_tickets=0;context.options|=ssl.OP_NO_TICKET;context.load_cert_chain(leaf,leafkey)
    return context,ca,dict(tls_version='TLSv1.3',resumption_tickets=0,
        ca_sha256=hashlib.sha256(ca.read_bytes()).hexdigest(),leaf_sha256=hashlib.sha256(leaf.read_bytes()).hexdigest(),
        openssl=ssl.OPENSSL_VERSION)


@contextmanager
def service(data,profile,context=None):
    condition=threading.Condition();state=dict(connections=0,active=0,peak_active=0,inflight=0,ranges=[])
    class Server(ThreadingHTTPServer):
        def get_request(self):
            connection,address=super().get_request()
            connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1);connection.settimeout(30)
            with condition:state['connections']+=1
            if context is not None:
                try:connection=context.wrap_socket(connection,server_side=True)
                except Exception:connection.close();raise
            return connection,address
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.1'
        def log_message(self,*_):pass
        def setup(self):
            super().setup()
            with condition:
                state['active']+=1;state['peak_active']=max(state['peak_active'],state['active'])
        def finish(self):
            try:super().finish()
            finally:
                with condition:state['active']-=1;condition.notify_all()
        def do_GET(self):
            with condition:state['inflight']+=1
            start=end=None;status=400;body=b''
            try:
                match=re.fullmatch(r'bytes=([0-9]+)-([0-9]+)',self.headers.get('Range',''))
                if self.path=='/object' and match:
                    start,end=map(int,match.groups())
                    if not 0<=start<=end<len(data):status=416
                    elif self.headers.get('If-Match')!='"transport-v1"':status=412
                    else:status=206;body=data[start:end+1]
                self.send_response(status);self.send_header('Content-Length',str(len(body)))
                if status==206:
                    self.send_header('Content-Range',f'bytes {start}-{end}/{len(data)}')
                    self.send_header('ETag','"transport-v1"')
                if profile=='http-close':self.send_header('Connection','close');self.close_connection=True
                self.end_headers()
                if body:self.wfile.write(body)
            finally:
                with condition:
                    state['ranges'].append(dict(start=start,end=end,status=status,body_bytes=len(body)))
                    state['inflight']-=1;condition.notify_all()
    server=Server(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01});thread.start()
    def reset():
        with condition:
            if not condition.wait_for(lambda:state['active']==state['inflight']==0,timeout=3):raise RuntimeError('prior transport connections alive')
            state.update(connections=0,peak_active=0,ranges=[])
    def snapshot():
        with condition:
            condition.wait_for(lambda:state['active']==state['inflight']==0,timeout=3)
            return dict(accepted_tcp_connections=state['connections'],requests=len(state['ranges']),
                peak_active_connections=state['peak_active'],
                response_body_bytes=sum(x['body_bytes'] for x in state['ranges']),ranges=list(state['ranges']),
                server_connections_after_child_exit=state['active'])
    try:yield f"{'https' if context else 'http'}://127.0.0.1:{server.server_port}",reset,snapshot
    finally:server.shutdown();server.server_close();thread.join(timeout=5)


def observe(executable,config,root):
    path=root/'request.json';path.write_text(json.dumps(config));path.chmod(0o600)
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV') and not k.upper().endswith('_PROXY')}
    env.update(PYTHONNOUSERSITE='1',NO_PROXY='127.0.0.1,localhost')
    with TemporaryFile() as stdout,TemporaryFile() as stderr:
        began=time.perf_counter_ns()
        process=subprocess.Popen([str(executable),str(Path(__file__).with_name('_transport_worker.py')),str(path)],
            cwd=root,env=env,stdout=stdout,stderr=stderr,start_new_session=True)
        view=psutil.Process(process.pid);peak=samples=denials=0;usage=None;timed_out=False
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
                except psutil.NoSuchProcess:pass
                if time.perf_counter_ns()-began>120*10**9:
                    timed_out=True;os.killpg(process.pid,signal.SIGKILL)
                time.sleep(.002)
            elapsed=time.perf_counter_ns()-began
        finally:
            if process.returncode is None:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=10)
        stdout.seek(0);payload=stdout.read(128*1024+1)
        if len(payload)>128*1024:raise ValueError('transport report budget')
        try:report=json.loads(payload)
        except (ValueError,UnicodeError):report=dict(ok=False,error='MissingWorkerReport')
    complete=usage is not None and samples>0 and peak>0 and denials==0
    return dict(ok=process.returncode==0 and report['ok'] and complete and not timed_out,
        worker=report,exit_code=process.returncode,timed_out=timed_out,measurement_complete=complete,
        elapsed_ns=elapsed,client_tree_cpu_seconds=usage.ru_utime+usage.ru_stime if usage else None,
        sampled_client_tree_peak_rss_bytes=peak if complete else None,
        kernel_child_max_rss_bytes=kernel_rss_bytes(usage) if usage else None,rss_samples=samples,rss_access_denials=denials)


def run(bundle,qualification,candidate_bundle,candidate_qualification,repetitions,warmups,profiles):
    hashes=source_hashes();protocol=Path(__file__).resolve().parents[1]/'docs/benchmarks/native-transport.md'
    protocol_hash=hashlib.sha256(protocol.read_bytes()).hexdigest();observations=[];rng=random.Random(20261129)
    with TemporaryDirectory(prefix='genewire-transport-') as directory:
        base=Path(directory);clients={};metadata={}
        for label,b,q in [('frozen_0_2',bundle,qualification)]+(
                [('candidate',candidate_bundle,candidate_qualification)] if candidate_bundle else []):
            path=base/label;path.mkdir();clients[label],metadata[label]=install_client(path,b,q)
        if metadata['frozen_0_2']['installed']['version']!='0.2.0a1':raise ValueError('wrong frozen baseline')
        source=base/'synthetic.bam';fixture(source,200000);data=source.read_bytes();sha=hashlib.sha256(data).hexdigest()
        context,ca,tls=certificate(base/'tls')
        chunks=(65536,4*1024**2,len(data))
        for profile in profiles:
            with service(data,profile,context if profile=='tls-keepalive' else None) as (origin,reset,snapshot):
                for chunk in chunks:
                    for repeat in range(-warmups,repetitions):
                        order=list(clients);rng.shuffle(order)
                        for label in order:
                            root=base/'client';root.mkdir(mode=0o700);reset()
                            config=dict(origin=origin,bytes=len(data),chunk_bytes=chunk,sha256=sha,
                                        ca=str(ca) if profile=='tls-keepalive' else None)
                            row=observe(clients[label],config,root);network=snapshot()
                            n=(len(data)+chunk-1)//chunk
                            valid=(network['requests']==n and network['response_body_bytes']==len(data)
                                   and network['server_connections_after_child_exit']==0
                                   and all(x['status']==206 for x in network['ranges']))
                            row['ok']=row['ok'] and valid
                            observations.append(dict(client=label,profile=profile,chunk_bytes=chunk,repeat=repeat,
                                warmup=repeat<0,order=order,network=network,**row))
                            (root/'request.json').unlink();root.rmdir()
    metrics=('elapsed_ns','client_tree_cpu_seconds','sampled_client_tree_peak_rss_bytes')
    summaries=[]
    for profile in profiles:
        for chunk in chunks:
            rows=[x for x in observations if x['profile']==profile and x['chunk_bytes']==chunk and not x['warmup']]
            for label in clients:
                cell=[x for x in rows if x['client']==label]
                summaries.append(dict(client=label,profile=profile,chunk_bytes=chunk,runs=len(cell),
                    failures=sum(not x['ok'] for x in cell),metrics={m:metric_summary(cell,m) for m in metrics}))
            if len(clients)==2 and all(x['ok'] for x in rows):
                a=sorted((x for x in rows if x['client']=='candidate'),key=lambda x:x['repeat'])
                b=sorted((x for x in rows if x['client']=='frozen_0_2'),key=lambda x:x['repeat'])
                summaries.append(dict(profile=profile,chunk_bytes=chunk,candidate_over_frozen={
                    m:comparison([x[m] for x in a],[x[m] for x in b]) for m in metrics}))
    if source_hashes()!=hashes or hashlib.sha256(protocol.read_bytes()).hexdigest()!=protocol_hash:
        raise RuntimeError('transport measurement source/protocol changed')
    return dict(successful=all(x['ok'] for x in observations),
        qualifying_component_matrix=repetitions>=10 and warmups>=2 and profiles==['http-close','http-keepalive','tls-keepalive'],
        paired_candidate=len(clients)==2,implementation_file_sha256=hashes,protocol_sha256=protocol_hash,
        clients=metadata,source=dict(records=200000,bytes=len(data),sha256=sha),tls=tls,
        platform=platform.platform(),python=platform.python_version(),seed=20261129,repetitions=repetitions,warmups=warmups,
        profiles=profiles,observations=observations,summaries=summaries,
        scope='opaque native ranges plus Python SHA/iteration/startup; no decode/cache/filesystem payload work',
        limits='synthetic TCP_NODELAY loopback, controlled TLS1.3 no tickets, shared host/2ms sampled tree RSS; kernel RSS diagnostic only; child-exit socket closure is not explicit Client.close lifetime proof; no end-to-end or WAN advantage')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('qualified-bundle','qualification-report','report'):parser.add_argument('--'+name,type=Path,required=True)
    for name in ('candidate-bundle','candidate-qualification'):parser.add_argument('--'+name,type=Path)
    parser.add_argument('--repetitions',type=int,default=10);parser.add_argument('--warmups',type=int,default=2)
    parser.add_argument('--profiles',nargs='+',choices=['http-close','http-keepalive','tls-keepalive'],default=['http-close','http-keepalive','tls-keepalive'])
    args=parser.parse_args()
    if not (1<=args.repetitions<=30 and 0<=args.warmups<=5 and len(set(args.profiles))==len(args.profiles)):
        parser.error('invalid bounded transport matrix')
    if bool(args.candidate_bundle)!=bool(args.candidate_qualification):parser.error('candidate bundle/report must be supplied together')
    report=run(args.qualified_bundle,args.qualification_report,args.candidate_bundle,args.candidate_qualification,
               args.repetitions,args.warmups,args.profiles)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print('Opaque transport observations:',len(report['observations']),'successful:',report['successful'])
    raise SystemExit(0 if report['successful'] else 1)
