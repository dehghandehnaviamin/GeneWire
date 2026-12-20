"""Metered loopback gateway to the pinned real htsget-rs, not a mock server.

An optional shaped link (tools/_link_shaper.py) can sit in front of the gateway
and an armed one-shot interruption can cut a response at an exact body offset.
An optional static immutable-object origin can be routed under /immutable/.
Without a link or an armed interruption, the fast/paced gateway behaves exactly
as before and reports the same fields.
"""
from contextlib import contextmanager
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import random
import re
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request

import pysam

from _link_shaper import InterruptionState, ShapingProxy, abortive_close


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
        self.requests = self.body_bytes = self.non_ticket_body_bytes = 0
        self.body_bytes_at_fire = None
        self.traces = []
        self.proxy = None; self.interruption = None
    def reset(self, interruption=None):
        """Start a trial; optionally arm one Interruption for its responses."""
        with self.lock:
            if not self.lock.wait_for(lambda: self.active == 0, timeout=10):
                raise RuntimeError('gateway did not become idle')
            self.requests = self.body_bytes = self.non_ticket_body_bytes = 0
            self.body_bytes_at_fire = None
            self.traces = []
            self.interruption = InterruptionState(interruption) if interruption is not None else None
        if self.proxy is not None: self.proxy.reset()
    def snapshot(self):
        with self.lock:
            if not self.lock.wait_for(lambda: self.active == 0, timeout=10):
                raise RuntimeError('gateway did not finish')
            result = dict(requests=self.requests, gateway_response_body_bytes=self.body_bytes, http_observations=list(self.traces))
            if self.proxy is not None or self.interruption is not None:
                result['gateway_non_ticket_body_bytes'] = self.non_ticket_body_bytes
            if self.interruption is not None:
                result['interruption'] = dict(self.interruption.report(), gateway_body_bytes_at_fire=self.body_bytes_at_fire)
        if self.proxy is not None:
            result['link'] = self.proxy.snapshot()
            if 'interruption' in result:
                # The client-visible instant: when the shaper forwarded the RST/FIN, or
                # delivered the last byte before a stall. The gateway fire stays a diagnostic.
                forwarding = result['link'].get('interruption_forwarding') or {}
                result['interruption']['link_forwarded_perf_counter_ns'] = forwarding.get('forwarded_perf_counter_ns')
        return result


@contextmanager
def server(binary, root, profile, link=None, objects=None):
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
    meter = Meter()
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
        with gateway(control, data, profile, meter, link, objects) as origin:
            yield origin, meter, process
    finally:
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)


class _CountingWriter:
    """Pass-through socket writer that counts the connection's server-to-client stream bytes."""
    def __init__(self, inner):
        self.inner = inner; self.written = 0
    def write(self, data):
        result = self.inner.write(data); self.written += len(data)
        return result
    def flush(self):
        return self.inner.flush()
    def close(self):
        return self.inner.close()
    @property
    def closed(self):
        return self.inner.closed


@contextmanager
def gateway(control, data, profile, meter, link=None, objects=None):
    """Serve the metered gateway; with `link`, clients reach it through a shaped proxy.

    With `objects`, paths under /immutable/ go to that static origin port.
    """
    public = {}
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *_): pass
        def setup(self):
            super().setup(); self.wfile = _CountingWriter(self.wfile)
        def handle(self):
            try: super().handle()
            except (BrokenPipeError, ConnectionResetError): pass
        def do_HEAD(self): self.serve(True)
        def do_GET(self): self.serve(False)
        def serve(self, head):
            with meter.lock:
                meter.active += 1; meter.requests += 1
            upstream = (control if self.path.startswith('/reads/') else
                        objects if objects is not None and self.path.startswith('/immutable/') else data)
            connection = http.client.HTTPConnection('127.0.0.1', upstream, timeout=60)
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
                            entry['url'] = f'http://127.0.0.1:{public["port"]}'+url.path+('?' + url.query if url.query else '')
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
                plan = None if ticket else meter.interruption
                if not head:
                    while True:
                        chunk = body if body is not None else response.read(65536)
                        if not chunk: break
                        if profile == 'paced' and not ticket: time.sleep(len(chunk)/(16*1024**2))
                        allowed, fire = plan.take(len(chunk)) if plan is not None else (len(chunk), False)
                        if allowed:
                            self.wfile.write(chunk[:allowed])
                            with meter.lock:
                                meter.body_bytes += allowed
                                if not ticket: meter.non_ticket_body_bytes += allowed
                        if fire:
                            with meter.lock: meter.body_bytes_at_fire = meter.body_bytes
                            if meter.proxy is not None:
                                # Watch this connection's stream position so the shaper
                                # stamps when the cut becomes visible to the client.
                                meter.proxy.watch(self.client_address[1], self.wfile.written, plan.plan.action)
                            action = plan.plan.action
                            if action == 'stall':
                                time.sleep(plan.plan.stall_seconds)
                                self.wfile.write(chunk[allowed:])
                                with meter.lock:
                                    meter.body_bytes += len(chunk)-allowed
                                    meter.non_ticket_body_bytes += len(chunk)-allowed
                            else:
                                self.close_connection = True
                                if action == 'close':
                                    self.connection.shutdown(socket.SHUT_WR)
                                else:
                                    # Detach the descriptor so socketserver's later
                                    # shutdown cannot send a FIN before the RST.
                                    drained = abortive_close(socket.socket(fileno=self.connection.detach()))
                                    with plan.lock: plan.drained = drained
                                break
                        if body is not None: break
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                connection.close()
                with meter.lock:
                    meter.active -= 1; meter.lock.notify_all()
    service = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=service.serve_forever, kwargs={'poll_interval':.01}); thread.start()
    proxy = None
    try:
        if link is not None:
            proxy = ShapingProxy(service.server_port, link).start(); meter.proxy = proxy
        public['port'] = proxy.port if proxy is not None else service.server_port
        yield f'http://127.0.0.1:{public["port"]}'
    finally:
        if proxy is not None:
            proxy.stop(); meter.proxy = None
        service.shutdown(); service.server_close(); thread.join(timeout=5)


@contextmanager
def immutable_origin(directory, etag):
    """Static immutable-object origin for files in `directory`, served as /immutable/<name>.

    It sends a strong ETag on every response, honors If-Match (412) and If-Range,
    answers one satisfiable byte range with an exact 206 Content-Range including
    the total, an unsatisfiable one with 416, and keeps HTTP/1.1 connections.
    A Range it cannot parse as one byte range is ignored (200), as RFC 9110 allows.
    """
    if not re.fullmatch(r'"[!#-~]+"', etag):
        raise ValueError('a strong quoted ASCII ETag is required')
    names = {path.name: path for path in Path(directory).iterdir() if path.is_file()}
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *_): pass
        def handle(self):
            try: super().handle()
            except (BrokenPipeError, ConnectionResetError): pass
        def do_HEAD(self): self.serve(True)
        def do_GET(self): self.serve(False)
        def serve(self, head):
            name = self.path[len('/immutable/'):] if self.path.startswith('/immutable/') else None
            path = names.get(name)
            if path is None:
                self.send_response(404); self.send_header('Content-Length', '0'); self.end_headers(); return
            size = path.stat().st_size
            match = self.headers.get('If-Match')
            if match is not None and match.strip() != '*' and etag not in [x.strip() for x in match.split(',')]:
                self.send_response(412); self.send_header('ETag', etag)
                self.send_header('Content-Length', '0'); self.end_headers(); return
            selected = None
            header = self.headers.get('Range')
            if header is not None and self.headers.get('If-Range', etag) == etag:
                single = re.fullmatch(r'bytes=([0-9]*)-([0-9]*)', header.strip())
                if single and single.group(1):
                    start = int(single.group(1)); end = int(single.group(2)) if single.group(2) else size-1
                    selected = (start, min(end, size-1)) if start <= end else None
                    if start >= size: selected = 'unsatisfiable'
                elif single and single.group(2):
                    length = int(single.group(2))
                    selected = (max(0, size-length), size-1) if length else 'unsatisfiable'
            if selected == 'unsatisfiable':
                self.send_response(416); self.send_header('Content-Range', f'bytes */{size}')
                self.send_header('ETag', etag); self.send_header('Content-Length', '0'); self.end_headers(); return
            start, end = selected if selected is not None else (0, size-1)
            self.send_response(206 if selected is not None else 200)
            self.send_header('Content-Type', 'application/octet-stream'); self.send_header('Accept-Ranges', 'bytes')
            self.send_header('ETag', etag); self.send_header('Content-Length', str(end-start+1))
            if selected is not None: self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.end_headers()
            if head: return
            with path.open('rb') as source:
                source.seek(start); remaining = end-start+1
                while remaining:
                    chunk = source.read(min(65536, remaining))
                    if not chunk: raise RuntimeError('immutable object changed')
                    self.wfile.write(chunk); remaining -= len(chunk)
    service = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=service.serve_forever, kwargs={'poll_interval': .01}); thread.start()
    try: yield service.server_port
    finally:
        service.shutdown(); service.server_close(); thread.join(timeout=5)
