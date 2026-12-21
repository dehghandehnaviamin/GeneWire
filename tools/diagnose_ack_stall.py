"""Diagnostic for the RFC 0004 phase 2 keep-alive delayed-ACK stall. Not a benchmark.

A server that writes a response head and body in separate sends without
TCP_NODELAY holds a body shorter than one MSS (Nagle) until its head is
acknowledged. On Linux a reused socket delays that ACK (about 40 ms); a fresh
socket does not. This prints per-request medians for Range GETs, directly
between client and server with no link shaper (whose upstream socket ACKs at
once, benchmark protocol amendment A2, and so hides this cost):

- against a split-writing Python server (like tools/_competitive_support.py):
  a reused connection without the flush (the C-1 behaviour), a reused
  connection that sets TCP_QUICKACK once the head is in (the socket effect of
  the native client's Linux flush), a fresh connection per request, and the
  server with TCP_NODELAY (mechanism check only, not a fix);
- optionally the same client variants against the pinned htsget-axum data
  server (--server).

The native client's own paired check is the ignored Rust test
`diagnostic_reused_socket_delayed_ack_stall`. Standard library only.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIZES = (28, 102, 61917, 250000)
PAYLOAD = os.urandom(1 << 20)
QUICKACK = getattr(socket, 'TCP_QUICKACK', None)


def split_server(nodelay=False):
    """Keep-alive range server: the head in one send, then the body in 64 KiB sends."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        disable_nagle_algorithm = nodelay
        def log_message(self, *_): pass
        def do_GET(self):
            start, end = map(int, self.headers['Range'].split('=')[1].split('-'))
            body = PAYLOAD[start:end+1]
            self.send_response(206); self.send_header('Content-Length', str(len(body))); self.end_headers()
            for i in range(0, len(body), 65536): self.wfile.write(body[i:i+65536])
    service = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=service.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
    return service


def exchange(sock, path, start, size, quickack):
    sock.sendall(f'GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nRange: bytes={start}-{start+size-1}\r\n\r\n'.encode())
    data = b''
    while b'\r\n\r\n' not in data:
        chunk = sock.recv(1 << 20)
        if not chunk: raise EOFError('server closed the connection')
        data += chunk
    if quickack: sock.setsockopt(socket.IPPROTO_TCP, QUICKACK, 1)
    head, _, body = data.partition(b'\r\n\r\n')
    length = int(head.lower().split(b'content-length:')[1].split(b'\r\n')[0])
    while len(body) < length:
        chunk = sock.recv(1 << 20)
        if not chunk: raise EOFError('server closed the connection')
        body += chunk
    if len(body) != length or not head.startswith(b'HTTP/1.1 206'):
        raise RuntimeError('unexpected response')


def run(port, rounds, path='/object', quickack=False, fresh=False):
    """Median and maximum per-request milliseconds by body size; round 0 is a warm-up."""
    if quickack and QUICKACK is None: return None
    times = {size: [] for size in SIZES}; sock = None
    try:
        for r in range(rounds+1):
            for size in SIZES:
                if sock is None or fresh:
                    if sock is not None: sock.close()
                    sock = socket.create_connection(('127.0.0.1', port), timeout=30)
                began = time.perf_counter()
                exchange(sock, path, (r*7919) % (len(PAYLOAD)-size), size, quickack)
                if r: times[size].append((time.perf_counter()-began)*1e3)
    finally:
        if sock is not None: sock.close()
    return {str(size): dict(median_ms=round(statistics.median(v), 2), max_ms=round(max(v), 2))
            for size, v in times.items()}


def clients(port, rounds, path='/object'):
    """Client variants; `reused_with_flush` is None where TCP_QUICKACK does not exist."""
    return dict(reused_no_flush=run(port, rounds, path), reused_with_flush=run(port, rounds, path, quickack=True),
                fresh_per_request=run(port, rounds, path, fresh=True))


def htsget_axum(binary, rounds):
    """Probe the pinned htsget-axum data server (ServeDir) directly."""
    with tempfile.TemporaryDirectory() as root:
        root = Path(root); (root/'data').mkdir(); (root/'data'/'object').write_bytes(PAYLOAD)
        ports = []
        for _ in range(2):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0)); ports.append(sock.getsockname()[1])
        (root/'server.toml').write_text('locations = "file://data"\n'
            f'ticket_server.addr = "127.0.0.1:{ports[0]}"\n'
            f'data_server.addr = "127.0.0.1:{ports[1]}"\n' 'data_server.local_path = "data"\n')
        env = {k: v for k, v in os.environ.items() if not k.startswith('HTSGET_')}; env['RUST_LOG'] = 'error'
        process = subprocess.Popen([str(binary), '--config', str(root/'server.toml')], cwd=root, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic()+15
            while True:
                try:
                    socket.create_connection(('127.0.0.1', ports[1]), timeout=.2).close(); break
                except OSError:
                    if process.poll() is not None or time.monotonic() > deadline: raise
                    time.sleep(.05)
            return clients(ports[1], rounds)
        finally:
            process.terminate(); process.wait(timeout=5)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--rounds', type=int, default=15)
    parser.add_argument('--server', type=Path, help='pinned htsget-axum binary (optional)')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args(argv)
    if args.rounds < 1: parser.error('--rounds must be positive')
    plain, nodelay = split_server(), split_server(nodelay=True)
    try:
        report = dict(diagnostic_only=True, platform=sys.platform, kernel=os.uname().release, rounds=args.rounds,
                      tcp_quickack_available=QUICKACK is not None, sizes=list(SIZES))
        report['direct_split_writer'] = clients(plain.server_port, args.rounds)
        report['direct_split_writer']['server_nodelay_mechanism_check'] = run(nodelay.server_port, args.rounds)
        if args.server is not None:
            report['htsget_axum_data'] = htsget_axum(args.server, args.rounds)
    finally:
        for service in (plain, nodelay): service.shutdown(); service.server_close()
    text = json.dumps(report, indent=1)
    if args.report is not None: args.report.write_text(text+'\n')
    print(text)
    return report


if __name__ == '__main__':
    main()
