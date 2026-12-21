"""The M14 network-condition tools apply what they claim: RTT, rate cap, window,
exact interruption offsets and unmodified bytes. Loopback only; no packet loss."""
from collections import deque
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import random
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import _link_shaper
from _link_shaper import (Interruption, LinkProfile, ProbeClient, calibrate, probe_service,
                          shaped, wait_until)
from _competitive_support import Meter, gateway

# Lower bounds are enforced by the shaper and are tight; upper bounds allow
# scheduler noise on shared CI hosts.
EARLY = .003
# Lower bounds are the shaper's guarantee and stay tight. Upper bounds only
# reject gross over-delay: hosted macOS runners overran 80 ms by up to 0.3 s.
LATE = .4
PAYLOAD = random.Random(20261220).randbytes(3*1024**2+12345)


@contextmanager
def upstream(payload=PAYLOAD):
    """Static keep-alive HTTP/1.1 range origin and a minimal htsget-like ticket."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *_): pass
        def handle(self):
            try: super().handle()
            except (BrokenPipeError, ConnectionResetError): pass  # gateway cut the response
        def do_GET(self):
            if self.path.startswith('/reads/'):
                body = json.dumps({'htsget': {'format': 'BAM', 'urls': [
                    {'url': f'http://127.0.0.1:{self.server.server_port}/object'},
                    {'url': 'data:application/vnd.ga4gh.bam;base64,AAAA'}]}}).encode()
                self.send_response(200); self.send_header('Content-Type', 'application/json')
            else:
                match = re.fullmatch(r'bytes=([0-9]+)-([0-9]+)', self.headers.get('Range', ''))
                start, end = (int(match[1]), int(match[2])) if match else (0, len(payload)-1)
                body = payload[start:end+1]
                self.send_response(206 if match else 200); self.send_header('ETag', '"shaper-v1"')
                if match: self.send_header('Content-Range', f'bytes {start}-{end}/{len(payload)}')
            self.send_header('Content-Length', str(len(body))); self.end_headers()
            self.wfile.write(body)
    service = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=service.serve_forever, kwargs={'poll_interval': .01}); thread.start()
    try: yield service.server_port
    finally:
        service.shutdown(); service.server_close(); thread.join(timeout=5)


def raw_get(origin, path, ranges=None, timeout=30):
    """Return (status, headers, body, terminal event, body arrival times) from one GET."""
    port = int(origin.rsplit(':', 1)[1])
    sock = socket.create_connection(('127.0.0.1', port), timeout=timeout)
    request = f'GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n'
    if ranges: request += f'Range: bytes={ranges[0]}-{ranges[1]}\r\n'
    sock.sendall((request+'\r\n').encode())
    data = bytearray(); event = 'eof'; marks = []
    try:
        while True:
            chunk = sock.recv(65536)
            if not chunk: break
            data += chunk; marks.append((time.perf_counter(), len(data)))
    except ConnectionResetError:
        event = 'reset'
    finally:
        sock.close()
    head, _, body = bytes(data).partition(b'\r\n\r\n')
    lines = head.decode().split('\r\n')
    headers = {k.lower(): v.strip() for k, v in (line.split(':', 1) for line in lines[1:])}
    offset = len(head)+4
    headers[':raw-bytes'] = len(data)  # head plus body as received
    return int(lines[0].split()[1]), headers, body, event, [(t, n-offset) for t, n in marks]


def scheduling_latency(samples=5):
    """Lateness of an uncoalesced 2 ms Darwin kqueue timer, kept independent of the shaper.

    It measures CPU starvation of this process, not timer coalescing.
    """
    if sys.platform != 'darwin': return []
    import select
    kq = select.kqueue(); late = []
    try:
        for _ in range(samples):
            began = time.monotonic()
            kq.control([select.kevent(0, select.KQ_FILTER_TIMER, select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                      0x4 | 0x20, 2_000_000)], 1, None)  # NOTE_NSECONDS | NOTE_CRITICAL
            late.append(time.monotonic()-began-.002)
    finally: kq.close()
    return late


def timing_probe():
    """Timed waits and a many-small-chunk transfer; run in-process or under a Darwin QoS clamp.

    Each 4 KiB chunk waits about 4 ms for the 1 MB/s cap behind a 5 ms bottleneck
    queue. A timer that wakes later than the queue lets the link idle on every
    wake-up, so the transfer time grows with the number of waits, not the bytes.
    """
    event = threading.Event(); waits = []
    for _ in range(10):
        began = time.monotonic(); wait_until(began+.01, event); waits.append(time.monotonic()-began-.01)
    rtt, rate, size = .01, 1e6, 400_000
    profile = LinkProfile('small-chunks', rtt_seconds=rtt, rate_bytes_per_second=rate, chunk_bytes=4096,
                          queue_seconds=.005)
    _link_shaper._probe_payload(size); scheduling = scheduling_latency()
    with probe_service() as port, shaped(port, profile) as proxy:
        client = ProbeClient(proxy.port)
        try:
            client.ping(); exchanges = [client.ping() for _ in range(5)]
            elapsed, identical = client.download(size)
        finally: client.close()
    return dict(wait_overshoot=waits, exchanges=exchanges, download_seconds=elapsed, identical=identical,
                rtt=rtt, rate=rate, size=size, scheduling_latency=scheduling+scheduling_latency())


class LinkShaperTests(unittest.TestCase):
    def check_timing(self, probe):
        rtt, rate, size = probe['rtt'], probe['rate'], probe['size']
        self.assertGreaterEqual(min(probe['wait_overshoot']), 0)  # absolute deadline: never early
        self.assertLess(statistics.median(probe['wait_overshoot']), .005)
        for value in probe['exchanges']: self.assertGreaterEqual(value, rtt-EARLY)
        self.assertLess(statistics.median(probe['exchanges']), rtt+.03)
        self.assertTrue(probe['identical'])
        ideal = rtt+size/rate
        self.assertGreaterEqual(probe['download_seconds'], ideal-EARLY)
        self.assertLess(probe['download_seconds'], ideal*1.1+.06)

    def test_many_small_chunks_do_not_accumulate_timer_delay(self):
        self.check_timing(timing_probe())

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('taskpolicy'), 'Darwin QoS clamp only')
    def test_timed_waits_stay_precise_under_a_darwin_utility_qos_clamp(self):
        # Hosted macOS runners coalesced timers: 10 ms waits ran 20-110 ms late.
        # A utility QoS clamp reproduces that locally (a 10 ms Event.wait about
        # 40 ms late). Coalescing is systematic and fails every attempt. A clamped
        # process starved of CPU by a busy host fails transiently and shows late
        # uncoalesced timers too; such attempts are inconclusive, not verdicts.
        code = ('import json, sys; sys.path.insert(0, sys.argv[1]); import test_link_shaper as t; '
                'print(json.dumps(t.timing_probe()))')
        failures = []; conclusive = 0
        for _ in range(3):
            try:
                result = subprocess.run(['taskpolicy', '-c', 'utility', sys.executable, '-c', code,
                                         str(Path(__file__).parent)], capture_output=True, text=True, timeout=60,
                                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
            except subprocess.TimeoutExpired:
                failures.append('starved: timed out'); continue
            self.assertEqual(result.returncode, 0, result.stderr)
            probe = json.loads(result.stdout.strip().splitlines()[-1])
            starved = max(probe['scheduling_latency']) > .005
            try:
                self.check_timing(probe); return
            except AssertionError as error:
                failures.append(f"{'starved: ' if starved else ''}{error}"); conclusive += not starved
        if conclusive == 3:
            self.fail(f'every attempt failed on an unstarved host: {failures}')
        self.skipTest(f'inconclusive, the clamped probe was starved of CPU: {failures}')

    def test_wait_until_returns_promptly_when_the_pair_closes(self):
        event = threading.Event(); threading.Timer(.05, event.set).start()
        began = time.monotonic()
        self.assertTrue(wait_until(began+5, event))
        self.assertLess(time.monotonic()-began, .05+_link_shaper._SLICE_SECONDS+LATE/4)
        self.assertFalse(wait_until(time.monotonic()-1, threading.Event()))

    def test_profile_rejects_out_of_range_conditions(self):
        for options in (dict(rtt_seconds=-1), dict(rtt_seconds=3), dict(rate_bytes_per_second=10),
                        dict(chunk_bytes=8*1024**2), dict(window_bytes=1024, chunk_bytes=4096)):
            with self.assertRaises(ValueError): LinkProfile('bad', **options)
        for options in (dict(action='drop', after_body_bytes=1), dict(action='reset', after_body_bytes=-1),
                        dict(action='stall', after_body_bytes=1), dict(action='reset', after_body_bytes=1, stall_seconds=1)):
            with self.assertRaises(ValueError): Interruption(**options)
        self.assertEqual(LinkProfile('ok').describe()['packet_loss'], 'not emulated')

    def test_bytes_pass_unmodified_in_both_directions(self):
        profile = LinkProfile('integrity', rtt_seconds=.01, rate_bytes_per_second=20e6, chunk_bytes=4096)
        result = calibrate(profile, transfer_bytes=2*1024**2+7, pings=2)
        self.assertTrue(result['download_bytes_identical'])
        self.assertTrue(result['upload_bytes_identical'])
        self.assertEqual(result['accepted_connections'], 1)
        timer = result['host_timer']
        self.assertEqual(len(timer['shaper_wait_overshoot_seconds']), 5)
        self.assertGreaterEqual(min(timer['shaper_wait_overshoot_seconds']), 0)

    def test_added_rtt_charges_handshake_once_and_each_exchange(self):
        # rtt > LATE keeps a fresh (2 RTT) and a reused (1 RTT) exchange disjoint.
        rtt = .5
        result = calibrate(LinkProfile('rtt', rtt_seconds=rtt), transfer_bytes=65536, pings=4)
        self.assertGreaterEqual(result['first_exchange_seconds'], 2*rtt-EARLY)
        self.assertLess(result['first_exchange_seconds'], 2*rtt+LATE)
        for value in result['reuse_exchange_seconds']:
            self.assertGreaterEqual(value, rtt-EARLY); self.assertLess(value, rtt+LATE)
        # The handshake charge is explicit and can be disabled.
        result = calibrate(LinkProfile('rtt', rtt_seconds=rtt, handshake_rtt=False), transfer_bytes=65536, pings=1)
        self.assertLess(result['first_exchange_seconds'], rtt+LATE)

    def test_unshaped_profile_adds_no_material_delay(self):
        result = calibrate(LinkProfile('loopback'), transfer_bytes=1024**2, pings=5)
        self.assertLess(result['reuse_exchange_median_seconds'], .01)
        self.assertTrue(result['download_bytes_identical'])

    def test_bandwidth_cap_bounds_one_connection(self):
        rate, size = 4e6, 2_000_000
        with probe_service() as port, shaped(port, LinkProfile('cap', rate_bytes_per_second=rate)) as proxy:
            client = ProbeClient(proxy.port)
            try:
                client.ping(); elapsed, identical = client.download(size)
            finally: client.close()
        self.assertTrue(identical)
        self.assertGreaterEqual(elapsed, size/rate-EARLY)
        self.assertLess(elapsed, size/rate*1.15+LATE)

    def test_bandwidth_cap_is_shared_by_concurrent_connections(self):
        rate, size = 4e6, 1_000_000; results = []
        with probe_service() as port, shaped(port, LinkProfile('shared', rate_bytes_per_second=rate)) as proxy:
            clients = [ProbeClient(proxy.port) for _ in range(2)]
            for client in clients: client.ping()
            began = time.perf_counter()
            threads = [threading.Thread(target=lambda c=c: results.append(c.download(size))) for c in clients]
            for thread in threads: thread.start()
            for thread in threads: thread.join(timeout=30)
            elapsed = time.perf_counter()-began
            for client in clients: client.close()
            self.assertEqual(proxy.snapshot()['accepted_connections'], 2)
        self.assertEqual([identical for _, identical in results], [True, True])
        self.assertGreaterEqual(elapsed, 2*size/rate-EARLY)
        self.assertLess(elapsed, 2*size/rate*1.15+LATE)

    def test_window_bounds_per_connection_throughput_per_rtt(self):
        rtt, window, size = .1, 256*1024, 1024**2
        with probe_service() as port, shaped(port, LinkProfile('window', rtt_seconds=rtt, window_bytes=window)) as proxy:
            client = ProbeClient(proxy.port)
            try:
                client.ping(); elapsed, identical = client.download(size)
            finally: client.close()
        self.assertTrue(identical)
        # Four windows: each waits one RTT for returning credit.
        self.assertGreaterEqual(elapsed, size//window*rtt-EARLY)
        self.assertLess(elapsed, size//window*rtt+2*LATE)


class GatewayInterruptionTests(unittest.TestCase):
    def fetch(self, interruption, link=None, ranges=(0, len(PAYLOAD)-1)):
        with upstream() as port:
            meter = Meter(); meter.data_path = '/object'
            with gateway(port, port, 'fast', meter, link) as origin:
                meter.reset(interruption)
                result = raw_get(origin, '/object', ranges)
                return result, meter.snapshot()

    def test_reset_delivers_exactly_the_declared_prefix_through_a_capped_link(self):
        offset = len(PAYLOAD)//2+3
        link = LinkProfile('reset', rtt_seconds=.02, rate_bytes_per_second=8e6)
        (status, headers, body, event, _), observed = self.fetch(Interruption('reset', offset), link)
        self.assertEqual(status, 206); self.assertEqual(int(headers['content-length']), len(PAYLOAD))
        self.assertEqual(event, 'reset')
        self.assertEqual(len(body), offset); self.assertEqual(body, PAYLOAD[:offset])
        self.assertEqual(observed['gateway_response_body_bytes'], offset)
        report = observed['interruption']
        self.assertTrue(report['fired']); self.assertTrue(report['prefix_drained_before_reset'])
        self.assertEqual(observed['link']['propagated_resets'], 1)
        self.assertEqual(observed['link']['reset_drain_failures'], 0)
        self.assertEqual(observed['link']['delivered_server_to_client_bytes'], headers[':raw-bytes'])

    def test_reset_offset_is_exact_without_a_link(self):
        for offset in (0, 1, 65535, 65536, 65537, len(PAYLOAD)-1):
            with self.subTest(offset=offset):
                (_, _, body, event, _), observed = self.fetch(Interruption('reset', offset))
                self.assertEqual(event, 'reset'); self.assertEqual(body, PAYLOAD[:offset])
                self.assertEqual(observed['gateway_response_body_bytes'], offset)

    def test_offset_at_the_last_byte_boundary_never_fires(self):
        (_, _, body, event, _), observed = self.fetch(Interruption('reset', len(PAYLOAD)))
        self.assertEqual(event, 'eof'); self.assertEqual(body, PAYLOAD)
        self.assertFalse(observed['interruption']['fired'])

    def test_close_truncates_with_fin_at_the_exact_offset(self):
        offset = 1_000_001
        (_, headers, body, event, _), observed = self.fetch(Interruption('close', offset), LinkProfile('close', rtt_seconds=.01))
        self.assertEqual(event, 'eof'); self.assertEqual(body, PAYLOAD[:offset])
        self.assertEqual(int(headers['content-length']), len(PAYLOAD))
        self.assertEqual(observed['link']['propagated_resets'], 0)

    def test_stall_pauses_at_the_offset_then_delivers_every_byte(self):
        offset, stall = 777_777, .5
        (_, _, body, event, marks), observed = self.fetch(Interruption('stall', offset, stall), LinkProfile('stall', rtt_seconds=.01))
        self.assertEqual(event, 'eof'); self.assertEqual(body, PAYLOAD)
        before = max(t for t, n in marks if n <= offset); after = min(t for t, n in marks if n > offset)
        self.assertGreaterEqual(after-before, stall-EARLY); self.assertLess(after-before, stall+LATE)
        self.assertTrue(observed['interruption']['fired'])
        self.assertEqual(observed['gateway_response_body_bytes'], len(PAYLOAD))

    def test_offset_counts_across_responses_and_fires_once(self):
        with upstream() as port:
            meter = Meter(); meter.data_path = '/object'
            with gateway(port, port, 'fast', meter, LinkProfile('multi', rtt_seconds=.005)) as origin:
                meter.reset(Interruption('reset', 1500))
                first = raw_get(origin, '/object', (0, 999))
                second = raw_get(origin, '/object', (1000, 2999))
                third = raw_get(origin, '/object', (3000, 3999))
                observed = meter.snapshot()
        self.assertEqual((first[2], first[3]), (PAYLOAD[:1000], 'eof'))
        self.assertEqual((second[2], second[3]), (PAYLOAD[1000:1500], 'reset'))
        self.assertEqual((third[2], third[3]), (PAYLOAD[3000:4000], 'eof'))
        self.assertEqual(observed['gateway_response_body_bytes'], 2500)
        self.assertEqual(observed['link']['accepted_connections'], 3)

    def test_ticket_bytes_are_not_counted_and_urls_point_to_the_shaped_origin(self):
        with upstream() as port:
            meter = Meter(); meter.data_path = '/object'
            with gateway(port, port, 'fast', meter, LinkProfile('ticket', rtt_seconds=.005)) as origin:
                meter.reset(Interruption('reset', 10))
                status, _, body, event, _ = raw_get(origin, '/reads/synthetic')
                observed = meter.snapshot()
        self.assertEqual((status, event), (200, 'eof'))
        urls = [entry['url'] for entry in json.loads(body)['htsget']['urls']]
        self.assertEqual(urls[0], origin+'/object'); self.assertTrue(urls[1].startswith('data:'))
        self.assertFalse(observed['interruption']['fired'])

    def test_unshaped_uninterrupted_gateway_keeps_its_report_shape(self):
        (status, _, body, event, _), observed = self.fetch(None, ranges=(10, 1009))
        self.assertEqual((status, event, body), (206, 'eof', PAYLOAD[10:1010]))
        self.assertEqual(set(observed), {'requests', 'gateway_response_body_bytes', 'http_observations'})
        self.assertEqual(observed['gateway_response_body_bytes'], 1000)

    def test_forwarded_instant_follows_the_prefix_delivery_under_a_cap(self):
        # The cut becomes client-visible only after the capped link has carried
        # the prefix: at least handshake RTT + RTT + prefix/rate after the request.
        rtt, rate, offset = .02, 8e6, 1_600_003
        for action, options in (('reset', {}), ('close', {}), ('stall', dict(stall_seconds=.3))):
            with self.subTest(action=action), upstream() as port:
                meter = Meter(); meter.data_path = '/object'
                link = LinkProfile('forward-'+action, rtt_seconds=rtt, rate_bytes_per_second=rate)
                with gateway(port, port, 'fast', meter, link) as origin:
                    meter.reset(Interruption(action, offset, **options))
                    began = time.perf_counter_ns()
                    _, _, body, event, marks = raw_get(origin, '/object', (0, len(PAYLOAD)-1))
                    observed = meter.snapshot()
                report = observed['interruption']; forwarding = observed['link']['interruption_forwarding']
                forwarded = report['link_forwarded_perf_counter_ns']
                self.assertEqual(forwarding['action'], action); self.assertTrue(forwarding['forwarded_after_prefix'])
                self.assertEqual(forwarded, forwarding['forwarded_perf_counter_ns'])
                self.assertGreaterEqual(forwarded, forwarding['prefix_delivered_perf_counter_ns'])
                lower = began+int((2*rtt+offset/rate-EARLY)*1e9)
                self.assertGreaterEqual(forwarding['prefix_delivered_perf_counter_ns'], lower)
                self.assertGreaterEqual(forwarded, lower)
                self.assertLess(forwarded, began+int((2*rtt+len(PAYLOAD)/rate+(.3 if action == 'stall' else 0)+LATE)*1e9))
                # The gateway fires when it writes byte N, before the link delivers it.
                self.assertGreaterEqual(forwarded, report['fired_perf_counter_ns'])
                if action == 'stall':
                    self.assertEqual((event, body), ('eof', PAYLOAD))
                    resumed = min(t for t, n in marks if n > offset)
                    self.assertGreater(resumed, forwarded/1e9)
                else:
                    self.assertEqual(body, PAYLOAD[:offset])
                    self.assertEqual(event, 'reset' if action == 'reset' else 'eof')

    def test_unwatched_connections_report_no_forwarding(self):
        (_, _, body, event, _), observed = self.fetch(None, LinkProfile('plain', rtt_seconds=.005), ranges=(0, 999))
        self.assertEqual((event, body), ('eof', PAYLOAD[:1000]))
        self.assertIsNone(observed['link']['interruption_forwarding'])

    def test_latency_is_applied_to_gateway_requests(self):
        link = LinkProfile('gateway-rtt', rtt_seconds=.1)
        with upstream() as port:
            meter = Meter(); meter.data_path = '/object'
            with gateway(port, port, 'fast', meter, link) as origin:
                meter.reset(); began = time.perf_counter()
                status, _, body, _, _ = raw_get(origin, '/object', (0, 99))
                elapsed = time.perf_counter()-began
        self.assertEqual((status, body), (206, PAYLOAD[:100]))
        # New connection: handshake RTT plus one request/response RTT.
        self.assertGreaterEqual(elapsed, .2-EARLY); self.assertLess(elapsed, .2+LATE)



class _RecordingSocket:
    def __init__(self, fail=False): self.options = []; self.sent = []; self.fail = fail
    def setsockopt(self, *option):
        self.options.append(option)
        if self.fail: raise OSError('closed')
    def sendall(self, data): self.sent.append(data)


class AckRelayTests(unittest.TestCase):
    """The shaper flushes its ACK to the server only after the client acknowledged every forwarded byte."""
    def pipe(self, unsent, queued=False):
        pair = type('Pair', (), {})(); pair.closed = threading.Event()
        pipe = _link_shaper._Pipe.__new__(_link_shaper._Pipe)
        pipe.pair = pair; pipe.cond = threading.Condition(); pipe.queue = deque([(0, b'x')] if queued else [])
        pipe.dest = object(); pipe.source = _RecordingSocket(); pipe.relayed_acks = 0
        calls = []
        def observed(sock):
            self.assertIs(sock, pipe.dest); calls.append(sock)
            value = unsent(len(calls))
            if isinstance(value, Exception): raise value
            return value
        patches = dict(unsent_bytes=observed, _TCP_QUICKACK=12)
        saved = {name: getattr(_link_shaper, name) for name in patches}
        for name, value in patches.items(): setattr(_link_shaper, name, value)
        self.addCleanup(lambda: [setattr(_link_shaper, n, v) for n, v in saved.items()])
        return pipe, calls

    def test_flushes_once_the_client_has_acknowledged_everything(self):
        pipe, calls = self.pipe(lambda n: 0 if n == 3 else 512)
        pipe._relay_ack()
        self.assertEqual(len(calls), 3)
        self.assertEqual(pipe.source.options, [(socket.IPPROTO_TCP, 12, 1)])
        self.assertEqual(pipe.relayed_acks, 1)

    def test_queued_server_bytes_mean_nothing_is_held(self):
        pipe, calls = self.pipe(lambda n: 0, queued=True)
        pipe._relay_ack()
        self.assertEqual((calls, pipe.source.options, pipe.relayed_acks), ([], [], 0))

    def test_a_closing_pair_or_a_socket_error_ends_the_wait_without_a_flush(self):
        pipe, _ = self.pipe(lambda n: 512)
        threading.Timer(.05, pipe.pair.closed.set).start(); began = time.monotonic()
        pipe._relay_ack()
        self.assertLess(time.monotonic()-began, .05+LATE)
        self.assertEqual((pipe.source.options, pipe.relayed_acks), ([], 0))
        pipe, calls = self.pipe(lambda n: OSError('closed'))
        pipe._relay_ack()
        self.assertEqual((len(calls), pipe.source.options, pipe.relayed_acks), (1, [], 0))

    def test_an_unacknowledging_client_bounds_the_wait(self):
        pipe, _ = self.pipe(lambda n: 512)
        saved = _link_shaper._ACK_RELAY_SECONDS; _link_shaper._ACK_RELAY_SECONDS = .05
        self.addCleanup(setattr, _link_shaper, '_ACK_RELAY_SECONDS', saved)
        began = time.monotonic(); pipe._relay_ack()
        self.assertLess(time.monotonic()-began, .05+LATE)
        self.assertEqual(pipe.source.options, [])

    def test_the_upstream_socket_is_held_in_delayed_ack_mode_after_each_forwarded_write(self):
        for fail in (False, True):
            pipe, _ = self.pipe(lambda n: 0, queued=True)
            pipe.dest = _RecordingSocket(fail); pipe.hold_acks = True; pipe.relay_acks = False
            pipe.log = None; pipe.queued = 1; pipe.delivered = 0
            pipe.pair.abort = lambda target: self.fail('an ACK-hold failure must not abort the pair')
            worker = threading.Thread(target=pipe.write); worker.start()
            with pipe.cond: self.assertTrue(pipe.cond.wait_for(lambda: pipe.delivered == 1, timeout=5))
            pipe.pair.closed.set(); worker.join(timeout=5)
            self.assertEqual(pipe.dest.sent, [b'x'])
            self.assertEqual(pipe.dest.options, [(socket.IPPROTO_TCP, 12, 0)])

    def test_the_profile_reports_whether_the_relay_applies(self):
        expected = 'client-paced (TCP_QUICKACK)' if hasattr(socket, 'TCP_QUICKACK') else 'kernel default'
        self.assertEqual(LinkProfile('ok').describe()['ack_relay'], expected)

    @unittest.skipUnless(hasattr(socket, 'TCP_QUICKACK'), 'TCP_QUICKACK is Linux-only')
    def test_a_promptly_acknowledging_client_is_not_held_by_the_shapers_delayed_ack(self):
        # The upstream writes each head and body separately with Nagle on. Without
        # the relay the shaper's own delayed ACK held every small body about 40 ms
        # on a reused connection, whatever the client did.
        with upstream() as port, shaped(port, LinkProfile('L0')) as proxy:
            sock = socket.create_connection(('127.0.0.1', proxy.port)); elapsed = []
            try:
                for i in range(8):
                    began = time.perf_counter()
                    sock.sendall(f'GET /object HTTP/1.1\r\nHost: h\r\nRange: bytes={i}-{i+99}\r\n\r\n'.encode())
                    data = b''
                    while b'\r\n\r\n' not in data: data += sock.recv(65536)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_QUICKACK, 1)  # client: ACK the head now
                    head, _, body = data.partition(b'\r\n\r\n')
                    while len(body) < 100: body += sock.recv(65536)
                    elapsed.append(time.perf_counter()-began)
                    self.assertEqual(body, PAYLOAD[i:i+100])
            finally:
                sock.close()
            stats = proxy.snapshot()
        self.assertEqual(stats['accepted_connections'], 1)
        self.assertGreaterEqual(stats['relayed_acks'], 7)
        self.assertLess(statistics.median(elapsed[1:]), .02)


if __name__ == '__main__':
    unittest.main()
