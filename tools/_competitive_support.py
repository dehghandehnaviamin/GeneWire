"""Metered loopback gateway to the pinned real htsget-rs, not a mock server."""
from contextlib import contextmanager
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import random
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request

import pysam


def fixture(path, count):
    rng = random.Random(20261128)
    with pysam.AlignmentFile(str(path), 'wb', header={'HD': {'VN': '1.6', 'SO': 'coordinate'},
            'SQ': [{'SN': 'chrSynthetic', 'LN': count*10+1000}]}, threads=1) as output:
        for i in range(count):
            record = pysam.AlignedSegment()
            record.query_name = 'synthetic_'+str(i)
            record.query_sequence = ''.join(rng.choices('ACGT', k=100))
            record.query_qualities = [40]*100
            record.flag, record.reference_id, record.reference_start = 0, 0, i*10
            record.mapping_quality, record.cigarstring = 60, '100M'
            output.write(record)
    pysam.index(str(path))
    if path.stat().st_size > 128*1024**2:
        raise RuntimeError('fixture storage budget exceeded')


def truth(path, start=None, end=None):
    count = 0; digest = hashlib.sha256()
    with pysam.AlignmentFile(str(path), 'rb') as source:
        for record in source:
            if start is not None and not (record.reference_start < end and record.reference_end > start):
                continue
            count += 1; digest.update((record.to_string()+'\n').encode())
    return count, digest.hexdigest()


class Meter:
    def __init__(self):
        self.lock = threading.Condition(); self.active = 0
        self.requests = self.body_bytes = 0
        self.traces = []
    def reset(self):
        with self.lock:
            if not self.lock.wait_for(lambda: self.active == 0, timeout=10):
                raise RuntimeError('gateway did not become idle')
            self.requests = self.body_bytes = 0
            self.traces = []
    def snapshot(self):
        with self.lock:
            if not self.lock.wait_for(lambda: self.active == 0, timeout=10):
                raise RuntimeError('gateway did not finish')
            return dict(requests=self.requests, gateway_response_body_bytes=self.body_bytes, http_observations=list(self.traces))


@contextmanager
def server(binary, root, profile):
    ports = []
    for _ in range(2):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); ports.append(sock.getsockname()[1])
    control, data = ports
    config = root/'server.toml'
    config.write_text('locations = "file://data"\n'
        f'ticket_server.addr = "127.0.0.1:{control}"\n'
        f'data_server.addr = "127.0.0.1:{data}"\n'
        'data_server.local_path = "data"\n')
    import os
    env = {k:v for k,v in os.environ.items() if not k.startswith('HTSGET_')}
    env['RUST_LOG'] = 'error'
    process = subprocess.Popen([str(binary), '--config', str(config)], cwd=root,
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    meter = Meter(); gateway = None; thread = None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic()+15
        while True:
            try:
                with opener.open(f'http://127.0.0.1:{control}/reads/service-info', timeout=.2):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('pinned independent server startup failed')
                time.sleep(.02)
        with opener.open(f'http://127.0.0.1:{control}/reads/synthetic?format=BAM&referenceName=chrSynthetic&start=0&end=1', timeout=10) as response:
            ticket=json.load(response)
        urls=[urllib.parse.urlsplit(entry['url']) for entry in ticket['htsget']['urls']]
        source_url=next(url for url in urls if url.scheme in ('http','https'))
        if source_url.hostname!='127.0.0.1' or source_url.port!=data or source_url.query:
            raise RuntimeError('unexpected independent static source locator')
        meter.data_path=source_url.path
        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            def log_message(self, *_): pass
            def handle(self):
                try: super().handle()
                except (BrokenPipeError, ConnectionResetError): pass
            def do_HEAD(self): self.serve(True)
            def do_GET(self): self.serve(False)
            def serve(self, head):
                with meter.lock:
                    meter.active += 1; meter.requests += 1
                connection = http.client.HTTPConnection('127.0.0.1',
                    control if self.path.startswith('/reads/') else data, timeout=60)
                try:
                    if profile == 'paced': time.sleep(.025)
                    headers = {k:v for k,v in self.headers.items() if k.lower() in
                               ('range', 'if-match', 'if-range', 'accept', 'accept-encoding')}
                    connection.request('HEAD' if head else 'GET', self.path, headers=headers)
                    response = connection.getresponse()
                    with meter.lock:
                        meter.traces.append(dict(method='HEAD' if head else 'GET',
                            index=self.path.endswith('.bai'),request_range=self.headers.get('Range'),
                            status=response.status,content_range=response.getheader('Content-Range'),
                            content_length=response.getheader('Content-Length')))
                    ticket = self.path.startswith('/reads/') and not head and response.status == 200
                    body = None
                    if ticket:
                        body = response.read(1024**2+1)
                        if len(body) > 1024**2: raise RuntimeError('ticket budget')
                        document = json.loads(body)
                        for entry in document.get('htsget', {}).get('urls', []):
                            url = urllib.parse.urlsplit(entry['url'])
                            if url.scheme != 'data':
                                if url.hostname != '127.0.0.1' or url.port != data:
                                    raise RuntimeError('unexpected independent data origin')
                                entry['url'] = f'http://127.0.0.1:{self.server.server_port}'+url.path+('?' + url.query if url.query else '')
                        body = json.dumps(document).encode()
                    self.send_response(response.status)
                    length = str(len(body)) if body is not None else response.getheader('Content-Length')
                    for key in ('Content-Type', 'Content-Range', 'ETag', 'Last-Modified', 'Accept-Ranges'):
                        value = response.getheader(key)
                        if value is not None: self.send_header(key, value)
                    if length is not None: self.send_header('Content-Length', length)
                    else:
                        self.send_header('Connection', 'close'); self.close_connection = True
                    self.end_headers()
                    if not head:
                        while True:
                            chunk = body if body is not None else response.read(65536)
                            if not chunk: break
                            if profile == 'paced' and not ticket: time.sleep(len(chunk)/(16*1024**2))
                            self.wfile.write(chunk)
                            with meter.lock: meter.body_bytes += len(chunk)
                            if body is not None: break
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    connection.close()
                    with meter.lock:
                        meter.active -= 1; meter.lock.notify_all()
        gateway = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=gateway.serve_forever, kwargs={'poll_interval':.01}); thread.start()
        yield f'http://127.0.0.1:{gateway.server_port}', meter, process
    finally:
        if gateway is not None:
            gateway.shutdown(); gateway.server_close(); thread.join(timeout=5)
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
