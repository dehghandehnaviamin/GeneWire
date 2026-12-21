"""RFC 0004 phase 2 and RFC 0008 through the binding: actual accepted and live
sockets, not cache counters."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from genewire import Client, Destination, GeneWireError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from _competitive_support import Meter, gateway
from _link_shaper import LinkProfile
from check_transport import certificate, service

ETAG = '"transport-v1"'
# RFC 0008 default (not configurable through the binding): data requests in
# flight per htsget query, and idle sockets kept per cached data entry.
PARALLEL_RANGES = 3


def consume(client, origin, data, start=0, end=None):
    end = len(data)-1 if end is None else end
    with client.open_range(origin+'/object', ETAG, len(data), start, end) as stream:
        result = b''.join(stream.iter_chunks(3)); report = stream.finish()
    assert stream.result().cleanup_complete
    return result, report.retries


@contextmanager
def upstreams(data, blocks):
    """Plain control and data origins behind the metered gateway (one request per connection)."""
    class Control(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            urls = [{'url': f'http://127.0.0.1:{ports["data"]}/block',
                     'headers': {'Range': f'bytes={a}-{b}'}} for a, b in blocks]
            body = json.dumps({'htsget': {'format': 'BAM', 'urls': urls}}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

    class Data(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            a, b = map(int, re.fullmatch(r'bytes=(\d+)-(\d+)', self.headers['Range']).groups())
            body = data[a:b+1]
            self.send_response(206); self.send_header('Content-Range', f'bytes {a}-{b}/{len(data)}')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

    servers = [ThreadingHTTPServer(('127.0.0.1', 0), handler) for handler in (Control, Data)]
    ports = dict(control=servers[0].server_port, data=servers[1].server_port)
    threads = [threading.Thread(target=s.serve_forever, kwargs={'poll_interval': .01}) for s in servers]
    for thread in threads: thread.start()
    try: yield ports
    finally:
        for s in servers: s.shutdown(); s.server_close()
        for thread in threads: thread.join(timeout=5)


class TransportReuseTests(unittest.TestCase):
    def test_sequential_ranges_reuse_one_socket_and_close_releases_it(self):
        data = b'ABCDEFGHIJKL'
        with service(data, 'http-keepalive') as (origin, reset, snapshot):
            reset()
            client = Client(origin+'/reads/', {origin: Destination(['127.0.0.1'])}, loopback_http_for_tests=True)
            try:
                for start in range(0, 12, 4):
                    self.assertEqual(consume(client, origin, data, start, start+3), (data[start:start+4], 0))
            finally:
                client.close()
            network = snapshot()
            self.assertEqual((network['requests'], network['accepted_tcp_connections']), (3, 1))
            self.assertEqual(network['server_connections_after_child_exit'], 0)
            with self.assertRaisesRegex(GeneWireError, 'InvalidState'):
                client.open_range(origin+'/object', ETAG, len(data), 0, 1)
            self.assertEqual(snapshot()['requests'], 3)

    def test_connection_close_service_keeps_one_connection_per_request(self):
        data = b'ABCDEF'
        with service(data, 'http-close') as (origin, reset, snapshot):
            reset()
            with Client(origin+'/reads/', {origin: Destination(['127.0.0.1'])}, loopback_http_for_tests=True) as client:
                for _ in range(3): self.assertEqual(consume(client, origin, data)[0], data)
            network = snapshot()
            self.assertEqual((network['requests'], network['accepted_tcp_connections']), (3, 3))

    def test_tls_ranges_reuse_one_verified_socket(self):
        data = b'ABCDEFGH'
        with TemporaryDirectory() as directory:
            context, ca, _ = certificate(Path(directory)/'tls')
            with service(data, 'http-keepalive', context) as (origin, reset, snapshot):
                reset()
                with Client(origin+'/reads/', {origin: Destination(['127.0.0.1'])},
                            additional_ca_pem=ca.read_bytes()) as client:
                    for start in (0, 4, 0):
                        self.assertEqual(consume(client, origin, data, start, start+3)[0], data[start:start+4])
                network = snapshot()
                self.assertEqual((network['requests'], network['accepted_tcp_connections']), (3, 1))
                self.assertEqual(network['server_connections_after_child_exit'], 0)
            # An untrusted server certificate still fails closed on a new connection.
            with service(data, 'http-keepalive', context) as (origin, reset, snapshot):
                reset()
                with Client(origin+'/reads/', {origin: Destination(['127.0.0.1'])}) as client:
                    with client.open_range(origin+'/object', ETAG, len(data), 0, 3) as stream:
                        with self.assertRaisesRegex(GeneWireError, 'NetworkPolicy'):
                            stream.read_chunk(8)
                self.assertEqual(snapshot()['requests'], 0)

    def test_simultaneous_queries_keep_at_most_the_data_entry_idle_bound(self):
        data = b'ABCDEFGHIJKL'; barrier = threading.Barrier(4)
        with service(data, 'http-keepalive') as (origin, reset, snapshot):
            reset()
            client = Client(origin+'/reads/', {origin: Destination(['127.0.0.1'])}, loopback_http_for_tests=True)
            try:
                def read(_):
                    with client.open_range(origin+'/object', ETAG, len(data), 0, len(data)-1) as stream:
                        barrier.wait(timeout=5)
                        result = b''.join(stream.iter_chunks(3)); stream.finish()
                    return result
                with ThreadPoolExecutor(max_workers=4) as executor:
                    self.assertEqual(list(executor.map(read, range(4))), [data]*4)
                # The snapshot waits up to 3 s for idle sockets to close; one may remain pooled.
                network = snapshot()
                self.assertEqual(network['requests'], 4)
                self.assertLessEqual(network['accepted_tcp_connections'], 4)
                self.assertLessEqual(network['peak_active_connections'], 4)
                # A data entry keeps up to PARALLEL_RANGES idle sockets (RFC 0008).
                self.assertGreaterEqual(network['server_connections_after_child_exit'], 1)
                self.assertLessEqual(network['server_connections_after_child_exit'], PARALLEL_RANGES)
                self.assertEqual(consume(client, origin, data)[0], data)
                self.assertEqual(snapshot()['accepted_tcp_connections'], network['accepted_tcp_connections'])
            finally:
                client.close()
            self.assertEqual(snapshot()['server_connections_after_child_exit'], 0)

    def test_htsget_query_through_the_shaped_gateway_uses_control_and_data_sockets(self):
        data = bytes(range(64)); blocks = [(0, 15), (16, 31), (32, 63)]
        with upstreams(data, blocks) as ports:
            meter = Meter()
            with gateway(ports['control'], ports['data'], 'fast', meter, link=LinkProfile('reuse-test')) as origin:
                meter.reset()
                with Client(origin+'/reads/', {origin: Destination(['127.0.0.1'])}, loopback_http_for_tests=True) as client:
                    for _ in range(2):
                        with client.open('synthetic', 'chrSynthetic', 0, 1) as stream:
                            self.assertEqual(b''.join(stream.iter_chunks(7)), data)
                            self.assertEqual(stream.finish().retries, 0)
                # The link snapshot waits until every client socket has closed.
                observed = meter.snapshot()
                self.assertEqual(observed['requests'], 8)
                # One control socket plus at most PARALLEL_RANGES data sockets,
                # all reused by the second query (RFC 0004 phase 2, RFC 0008).
                self.assertGreaterEqual(observed['link']['accepted_connections'], 2)
                self.assertLessEqual(observed['link']['accepted_connections'], 1+PARALLEL_RANGES)
                self.assertEqual(observed['link']['refused_connections'], 0)


if __name__ == '__main__':
    unittest.main()
