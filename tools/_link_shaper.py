"""Userspace TCP link shaper and deterministic HTTP interruption for loopback benchmarks.

The shaper is a byte-transparent TCP proxy. Per connection and direction it adds
half of the configured round-trip time to every byte, charges one extra RTT
before a new connection's first client bytes reach the upstream (the TCP
handshake), serializes bytes through a bandwidth cap shared by all connections
in that direction, and bounds unacknowledged bytes by a TCP-like window whose
credit returns one RTT after departure.

It does not emulate packet loss, reordering, jitter, duplication, slow start,
congestion control, retransmission or kernel buffer behavior. It is a controlled
loopback condition for paired comparisons, not a WAN model.

ACK relay (harness correction, RFC 0004 phase 2). The shaper terminates TCP, so
a server's Nagle algorithm waits for the shaper's ACKs, not the client's. A
server that writes a response head and body in separate sends holds a body
shorter than one MSS until the head is acknowledged. Left to the kernel, the
shaper's upstream socket ACKs at once on a fresh connection (quick-ACK mode) and
about 40 ms late on a reused one (delayed-ACK mode), whatever the client does.
Where TCP_QUICKACK exists (Linux), the upstream socket is put in delayed-ACK
mode after every forwarded client write, and once the server-to-client queue
has drained and the client has acknowledged every forwarded byte, the shaper
flushes its pending ACK to the server. The server therefore waits on the
client's own ACK timing, fresh or reused, for every client alike. Limits: the
client's ACK reaches the server without the return half RTT; the kernel still
ACKs on its own timer (about 40 ms), so a client that delays longer is not
charged the rest; and the kernel ACKs bulk data (more than one MSS) itself.
Elsewhere ACK timing stays the kernel default; macOS did not delay these ACKs.
"""
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import random
import select
import socket
import statistics
import struct
import sys
import threading
import time

_EOF = object()
_RESET = object()
_SO_NWRITE = 0x1024  # Darwin: bytes still held in the send buffer.
_SIOCOUTQ = 0x5411   # Linux (x86_64 and arm64): unacknowledged send-queue bytes.
_TCP_QUICKACK = getattr(socket, 'TCP_QUICKACK', None)
_ACK_RELAY = _TCP_QUICKACK is not None
_ACK_RELAY_SECONDS = 1.0  # longest wait for the client's ACK; Linux delays an ACK by at most 200 ms
_ACK_RELAY_POLL_SECONDS = .0002

# Darwin coalesces ordinary timed waits (Event.wait, time.sleep, select, mach_wait_until).
# Under a utility or background QoS clamp, or the Darwin background policy, it defers a
# 10 ms wait by tens of ms (up to about 100 ms), the pattern hosted macOS runners showed.
# A kqueue timer with NOTE_CRITICAL is exempt from coalescing, so Darwin waits use it,
# in slices that bound how long a closed pair can go unnoticed. Elsewhere Event.wait is
# precise enough.
_PRECISE_TIMER = sys.platform == 'darwin'
_NOTE_NSECONDS, _NOTE_CRITICAL = 0x4, 0x20
_SLICE_SECONDS = .02
_timers = threading.local()


def precise_sleep(seconds):
    """Sleep `seconds` without Darwin timer coalescing (elsewhere: time.sleep)."""
    if seconds <= 0:
        return
    if not _PRECISE_TIMER:
        time.sleep(seconds); return
    kq = getattr(_timers, 'kqueue', None)
    if kq is None:
        kq = _timers.kqueue = select.kqueue()
    timer = select.kevent(0, select.KQ_FILTER_TIMER, select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                          _NOTE_NSECONDS | _NOTE_CRITICAL, max(1, int(seconds*1e9)))
    kq.control([timer], 1, None)


def wait_until(deadline, event):
    """Block until time.monotonic() reaches the absolute `deadline` or `event` is set.

    Returns whether the event is set. It never returns before the deadline, and a
    late wake-up does not shift later deadlines, so oversleep cannot accumulate.
    """
    while not event.is_set():
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            return False
        if _PRECISE_TIMER:
            precise_sleep(min(remaining, _SLICE_SECONDS))
        else:
            event.wait(remaining)
    return True


@dataclass(frozen=True)
class LinkProfile:
    """One shaped loopback condition. Rates are bytes per second, times seconds."""
    name: str
    rtt_seconds: float = 0.0
    rate_bytes_per_second: float | None = None
    window_bytes: int = 4*1024**2
    queue_seconds: float = 0.05
    chunk_bytes: int = 16384
    handshake_rtt: bool = True

    def __post_init__(self):
        if not self.name or not 0 <= self.rtt_seconds <= 2:
            raise ValueError('invalid link name or RTT')
        if self.rate_bytes_per_second is not None and not 1e4 <= self.rate_bytes_per_second <= 1e10:
            raise ValueError('invalid link rate')
        if not 1024 <= self.chunk_bytes <= 1024**2 or not self.chunk_bytes <= self.window_bytes <= 256*1024**2:
            raise ValueError('invalid chunk or window size')
        if not 0 < self.queue_seconds <= 5:
            raise ValueError('invalid bottleneck queue bound')

    def describe(self):
        return dict(name=self.name, rtt_seconds=self.rtt_seconds,
                    rate_bytes_per_second=self.rate_bytes_per_second, window_bytes=self.window_bytes,
                    queue_seconds=self.queue_seconds, chunk_bytes=self.chunk_bytes,
                    handshake_rtt=self.handshake_rtt, packet_loss='not emulated',
                    ack_relay='client-paced (TCP_QUICKACK)' if _ACK_RELAY else 'kernel default')


@dataclass(frozen=True)
class Interruption:
    """Interrupt before body byte `after_body_bytes` (0-based) of the armed trial.

    Offsets count response-body bytes across all non-ticket responses since the
    interruption was armed. `reset` sends a TCP RST after the prefix has left
    the gateway's send buffer, `close` sends a FIN, and `stall` pauses for
    `stall_seconds` before continuing. Each armed plan fires at most once.
    """
    action: str
    after_body_bytes: int
    stall_seconds: float = 0.0

    def __post_init__(self):
        if self.action not in ('reset', 'close', 'stall') or self.after_body_bytes < 0:
            raise ValueError('invalid interruption')
        if (self.action == 'stall') != (self.stall_seconds > 0) or not 0 <= self.stall_seconds <= 60:
            raise ValueError('a stall, and only a stall, needs a bounded positive duration')


class InterruptionState:
    """Thread-safe one-shot byte counter for an armed Interruption."""
    def __init__(self, plan):
        self.plan = plan; self.lock = threading.Lock()
        self.counted = 0; self.fired_ns = None; self.drained = None

    def take(self, size):
        """Return (bytes allowed before the interruption, whether it fires now)."""
        with self.lock:
            if self.fired_ns is not None:
                return size, False
            remaining = self.plan.after_body_bytes-self.counted
            if size <= remaining:
                self.counted += size
                return size, False
            self.counted = self.plan.after_body_bytes; self.fired_ns = time.perf_counter_ns()
            return remaining, True

    def report(self):
        with self.lock:
            return dict(action=self.plan.action, after_body_bytes=self.plan.after_body_bytes,
                        stall_seconds=self.plan.stall_seconds, fired=self.fired_ns is not None,
                        fired_perf_counter_ns=self.fired_ns, prefix_drained_before_reset=self.drained)


def unsent_bytes(sock):
    """Bytes the kernel has not yet handed to (or had acknowledged by) the peer."""
    if sys.platform == 'darwin':
        return sock.getsockopt(socket.SOL_SOCKET, _SO_NWRITE)
    if sys.platform.startswith('linux'):
        import fcntl
        return struct.unpack('i', fcntl.ioctl(sock.fileno(), _SIOCOUTQ, struct.pack('i', 0)))[0]
    raise RuntimeError('send-queue observation is unsupported on this platform')


def abortive_close(sock, drain_timeout=10.0):
    """Wait until sent bytes reached the peer, then close with RST. Returns drained."""
    deadline = time.monotonic()+drain_timeout; drained = False
    try:
        while True:
            if unsent_bytes(sock) == 0:
                drained = True; break
            if time.monotonic() > deadline:
                break
            precise_sleep(.0005)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        try: sock.shutdown(socket.SHUT_RD)  # wake a blocked reader without sending FIN
        except OSError: pass
    except OSError:
        pass
    sock.close()
    return drained


class _Link:
    """A shared serialization point for one direction (a bottleneck FIFO)."""
    def __init__(self, rate):
        self.rate = rate; self.lock = threading.Lock(); self.free = 0.0

    def backlog(self, now):
        with self.lock:
            return max(0.0, self.free-now)

    def depart(self, now, size, earliest):
        start = max(now, earliest)
        with self.lock:
            if self.rate is None:
                return start
            self.free = max(start, self.free)+size/self.rate
            return self.free


class _Pipe:
    def __init__(self, pair, source, dest, link, upstream):
        self.pair = pair; self.source = source; self.dest = dest; self.link = link
        self.earliest = pair.accepted+pair.profile.rtt_seconds if upstream and pair.profile.handshake_rtt else 0.0
        self.cond = threading.Condition(); self.queue = deque(); self.queued = 0
        self.credits = deque(); self.inflight = 0; self.delivered = 0
        # Server-to-client delivery log: (cumulative bytes handed to the client, perf_counter_ns).
        self.log = None if upstream else []; self.fin_ns = None
        # ACK relay: the upstream pipe holds the server-facing socket in delayed-ACK
        # mode; the downstream pipe flushes its ACK once the client has acknowledged.
        self.hold_acks = _ACK_RELAY and upstream
        self.relay_acks = _ACK_RELAY and not upstream; self.relayed_acks = 0

    def _admit(self):
        profile = self.pair.profile
        while not self.pair.closed.is_set():
            now = time.monotonic()
            while self.credits and self.credits[0][0] <= now:
                self.inflight -= self.credits.popleft()[1]
            wait = 0.0
            if self.inflight+profile.chunk_bytes > profile.window_bytes and self.credits:
                wait = self.credits[0][0]-now
            wait = max(wait, self.link.backlog(now)-profile.queue_seconds)
            with self.cond:
                if self.queued+profile.chunk_bytes > profile.window_bytes:
                    self.cond.wait(.05); continue
            if wait <= 0:
                return True
            wait_until(now+wait, self.pair.closed)
        return False

    def _enqueue(self, item, size):
        profile = self.pair.profile; now = time.monotonic()
        departure = self.link.depart(now, size, self.earliest)
        if size:
            self.credits.append((departure+profile.rtt_seconds, size)); self.inflight += size
        with self.cond:
            self.queue.append((departure+profile.rtt_seconds/2, item)); self.queued += size
            self.cond.notify_all()

    def read(self):
        while self._admit():
            try:
                data = self.source.recv(self.pair.profile.chunk_bytes)
            except ConnectionResetError:
                data = _RESET
            except OSError:
                data = _RESET if not self.pair.closed.is_set() else None
            if self.pair.closed.is_set() or data is None:
                return
            if data is _RESET or not data:
                self._enqueue(_RESET if data is _RESET else _EOF, 0); return
            self._enqueue(data, len(data))

    def write(self):
        while True:
            with self.cond:
                while not self.queue and not self.pair.closed.is_set():
                    self.cond.wait(.05)
                if self.pair.closed.is_set():
                    return
                arrival, item = self.queue[0]
            if wait_until(arrival, self.pair.closed):
                return
            if item is _RESET:
                self.pair.abort(self.dest); return
            try:
                if item is _EOF:
                    self.dest.shutdown(socket.SHUT_WR); self.fin_ns = time.perf_counter_ns()
                else:
                    self.dest.sendall(item)
                    if self.hold_acks:  # a failure here only loses the ACK hold
                        try: self.dest.setsockopt(socket.IPPROTO_TCP, _TCP_QUICKACK, 0)
                        except OSError: pass
            except OSError:
                self.pair.abort(None); return
            with self.cond:
                self.queue.popleft()
                if item is not _EOF:
                    self.queued -= len(item); self.delivered += len(item)
                    if self.log is not None: self.log.append((self.delivered, time.perf_counter_ns()))
                self.cond.notify_all()
                drained = not self.queue
            if item is _EOF:
                self.pair.half_closed(); return
            if drained and self.relay_acks:
                self._relay_ack()

    def _relay_ack(self):
        """Flush the shaper's pending ACK to the server once the client acknowledged all forwarded bytes.

        Returns early when more server bytes are queued (they arrived, so nothing is held)
        or the pair closes. Setting TCP_QUICKACK sends a scheduled ACK now and leaves the
        kernel's delayed-ACK mode until the shaper next sends on that socket.
        """
        deadline = time.monotonic()+_ACK_RELAY_SECONDS
        while not self.pair.closed.is_set() and time.monotonic() < deadline:
            with self.cond:
                if self.queue: return
            try:
                if unsent_bytes(self.dest) == 0:
                    self.source.setsockopt(socket.IPPROTO_TCP, _TCP_QUICKACK, 1)
                    self.relayed_acks += 1; return
            except OSError:
                return
            time.sleep(_ACK_RELAY_POLL_SECONDS)


class _Pair:
    def __init__(self, proxy, client, upstream):
        self.proxy = proxy; self.profile = proxy.profile; self.accepted = time.monotonic()
        self.client = client; self.upstream = upstream; self.upstream_port = upstream.getsockname()[1]
        self.closed = threading.Event(); self.lock = threading.Lock(); self.finished = 0
        self.watch = None; self.reset_forwarded_ns = None
        self.up = _Pipe(self, client, upstream, proxy.links[0], True)
        self.down = _Pipe(self, upstream, client, proxy.links[1], False)
        self.threads = [threading.Thread(target=f, daemon=True) for f in
                        (self.up.read, self.up.write, self.down.read, self.down.write)]

    def start(self):
        for thread in self.threads: thread.start()

    def half_closed(self):
        with self.lock:
            self.finished += 1; done = self.finished == 2
        if done: self._close(None)

    def abort(self, reset_target):
        self._close(reset_target)

    def _close(self, reset_target):
        with self.lock:
            if self.closed.is_set(): return
            self.closed.set()
        drained = None
        for sock in (self.client, self.upstream):
            if sock is reset_target:
                drained = abortive_close(sock, self.proxy.drain_timeout)
                if sock is self.client: self.reset_forwarded_ns = time.perf_counter_ns()
            else:
                try: sock.shutdown(socket.SHUT_RD)
                except OSError: pass
                sock.close()
        with self.up.cond: self.up.cond.notify_all()
        with self.down.cond: self.down.cond.notify_all()
        self.proxy._finished(self, reset_target is not None, drained)

    def forwarding(self):
        """Client-visible instant of a watched interruption, on the perf_counter_ns clock.

        `prefix_delivered` is when the last byte before the cut was handed to the
        client socket. A reset or close is forwarded when the shaper sends the RST
        or FIN to the client after that prefix; a stall becomes visible once the
        prefix is delivered and no further byte follows.
        """
        if self.watch is None: return None
        position, action = self.watch
        delivered = next((t for n, t in self.down.log if n >= position), None) if position else None
        forwarded = dict(reset=self.reset_forwarded_ns, close=self.down.fin_ns, stall=delivered)[action]
        return dict(action=action, stream_position=position, prefix_delivered_perf_counter_ns=delivered,
                    forwarded_perf_counter_ns=forwarded,
                    forwarded_after_prefix=forwarded is not None and delivered is not None and forwarded >= delivered)


class ShapingProxy:
    """Listen on 127.0.0.1 and forward each connection to an upstream loopback port."""
    def __init__(self, upstream_port, profile, max_connections=64, drain_timeout=10.0):
        self.upstream_port = upstream_port; self.max_connections = max_connections
        self.drain_timeout = drain_timeout; self.cond = threading.Condition()
        self.listener = None; self.thread = None; self.stopping = threading.Event()
        self.pairs = set(); self.configure(profile); self._zero()

    def _zero(self):
        self.accepted = self.refused = self.resets = self.drain_failures = 0
        self.delivered_up = self.delivered_down = 0
        self.relayed_acks = 0; self.forwarded = None

    def configure(self, profile):
        """Replace the profile; links are rebuilt and apply to new connections only."""
        with self.cond:
            if self.pairs: raise RuntimeError('cannot reconfigure a busy link')
            self.profile = profile
            self.links = (_Link(profile.rate_bytes_per_second), _Link(profile.rate_bytes_per_second))

    @property
    def port(self):
        return self.listener.getsockname()[1]

    def start(self):
        self.listener = socket.socket(); self.listener.bind(('127.0.0.1', 0)); self.listener.listen(64)
        self.listener.settimeout(.05)
        self.thread = threading.Thread(target=self._accept, daemon=True); self.thread.start()
        return self

    def _accept(self):
        while not self.stopping.is_set():
            try:
                client, _ = self.listener.accept()
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                return
            client.settimeout(None)
            with self.cond:
                busy = len(self.pairs) >= self.max_connections
                if busy: self.refused += 1
            if busy:
                abortive_close(client, 0); continue
            try:
                upstream = socket.create_connection(('127.0.0.1', self.upstream_port), timeout=5)
                upstream.settimeout(None)
            except OSError:
                abortive_close(client, 0); continue
            for sock in (client, upstream):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            pair = _Pair(self, client, upstream)
            with self.cond:
                self.pairs.add(pair); self.accepted += 1
            pair.start()

    def _finished(self, pair, reset, drained):
        with self.cond:
            self.pairs.discard(pair)
            self.delivered_up += pair.up.delivered; self.delivered_down += pair.down.delivered
            self.relayed_acks += pair.down.relayed_acks
            if reset: self.resets += 1
            if drained is False: self.drain_failures += 1
            if pair.watch is not None: self.forwarded = pair.forwarding()
            self.cond.notify_all()

    def watch(self, upstream_port, stream_position, action):
        """Record when the cut at this server-to-client stream position reaches the client.

        `upstream_port` is the local port of the shaper's upstream socket, which is
        the peer port the server sees. Returns False if no live connection matches.
        """
        with self.cond:
            for pair in self.pairs:
                if pair.upstream_port == upstream_port:
                    pair.watch = (stream_position, action); return True
        return False

    def wait_idle(self, timeout=10):
        with self.cond:
            if not self.cond.wait_for(lambda: not self.pairs, timeout=timeout):
                raise RuntimeError('shaped link did not become idle')

    def reset(self):
        self.wait_idle()
        with self.cond: self._zero()

    def snapshot(self):
        self.wait_idle()
        with self.cond:
            return dict(profile=self.profile.describe(), accepted_connections=self.accepted,
                        refused_connections=self.refused, delivered_client_to_server_bytes=self.delivered_up,
                        delivered_server_to_client_bytes=self.delivered_down, propagated_resets=self.resets,
                        reset_drain_failures=self.drain_failures, relayed_acks=self.relayed_acks,
                        interruption_forwarding=self.forwarded)

    def stop(self):
        self.stopping.set()
        if self.thread is not None: self.thread.join(timeout=5)
        if self.listener is not None: self.listener.close()
        with self.cond: pairs = list(self.pairs)
        for pair in pairs: pair.abort(None)
        for pair in pairs:
            for thread in pair.threads: thread.join(timeout=5)


@contextmanager
def shaped(upstream_port, profile, **options):
    proxy = ShapingProxy(upstream_port, profile, **options).start()
    try: yield proxy
    finally: proxy.stop()


# Calibration: a tiny binary probe service, used by tests and by harnesses to
# record the conditions each runner actually applied before any measured trial.

@lru_cache(maxsize=4)
def _probe_payload(size):
    # Cached: generating 4 MiB takes 10-60 ms, which must not fall inside a timed transfer.
    return random.Random(size).randbytes(size)


@contextmanager
def probe_service():
    listener = socket.socket(); listener.bind(('127.0.0.1', 0)); listener.listen(16); listener.settimeout(.05)
    stopping = threading.Event(); workers = []

    def recv_exact(conn, size):
        data = bytearray()
        while len(data) < size:
            chunk = conn.recv(min(1024**2, size-len(data)))
            if not chunk: raise EOFError
            data += chunk
        return bytes(data)

    def serve(conn):
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            while True:
                header = recv_exact(conn, 9); op, size = header[:1], int.from_bytes(header[1:], 'big')
                if op == b'P': conn.sendall(b'p')
                elif op == b'D': conn.sendall(_probe_payload(size))
                elif op == b'U': conn.sendall(hashlib.sha256(recv_exact(conn, size)).digest())
                else: return
        except (EOFError, OSError):
            pass
        finally:
            conn.close()

    def accept():
        while not stopping.is_set():
            try: conn, _ = listener.accept()
            except (TimeoutError, socket.timeout): continue
            except OSError: return
            conn.settimeout(None)
            worker = threading.Thread(target=serve, args=(conn,), daemon=True); worker.start(); workers.append(worker)

    thread = threading.Thread(target=accept, daemon=True); thread.start()
    try: yield listener.getsockname()[1]
    finally:
        stopping.set(); thread.join(timeout=5); listener.close()
        for worker in workers: worker.join(timeout=5)


class ProbeClient:
    def __init__(self, port):
        began = time.perf_counter()
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=30)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); self.connected = began

    def _recv_exact(self, size):
        data = bytearray()
        while len(data) < size:
            chunk = self.sock.recv(min(1024**2, size-len(data)))
            if not chunk: raise EOFError('probe connection closed')
            data += chunk
        return bytes(data)

    def ping(self):
        began = time.perf_counter(); self.sock.sendall(b'P'+(0).to_bytes(8, 'big')); self._recv_exact(1)
        return time.perf_counter()-began

    def download(self, size):
        began = time.perf_counter(); self.sock.sendall(b'D'+size.to_bytes(8, 'big'))
        data = self._recv_exact(size)
        return time.perf_counter()-began, data == _probe_payload(size)

    def upload(self, data):
        began = time.perf_counter(); self.sock.sendall(b'U'+len(data).to_bytes(8, 'big')+data)
        digest = self._recv_exact(32)
        return time.perf_counter()-began, digest == hashlib.sha256(data).digest()

    def close(self):
        self.sock.close()


def expected_throughput(profile):
    window = profile.window_bytes/profile.rtt_seconds if profile.rtt_seconds else None
    candidates = [x for x in (profile.rate_bytes_per_second, window) if x is not None]
    return min(candidates) if candidates else None


def timer_overshoot(seconds=.01, samples=5):
    """Diagnostic: how late the shaper's timed wait and a plain Event.wait wake on this host."""
    event = threading.Event(); shaper = []; plain = []
    for _ in range(samples):
        began = time.monotonic(); wait_until(began+seconds, event); shaper.append(time.monotonic()-began-seconds)
        began = time.monotonic(); event.wait(seconds); plain.append(time.monotonic()-began-seconds)
    background = None
    if sys.platform == 'darwin':  # getpriority(PRIO_DARWIN_PROCESS): 1 under the Darwin background policy
        import ctypes
        background = ctypes.CDLL(None).getpriority(4, 0) == 1
    return dict(requested_seconds=seconds,
                shaper_mechanism='kqueue NOTE_CRITICAL timer' if _PRECISE_TIMER else 'threading.Event.wait',
                shaper_wait_overshoot_seconds=shaper, plain_event_wait_overshoot_seconds=plain,
                darwin_background_process=background)


def calibrate(profile, transfer_bytes=4*1024**2, pings=5):
    """Measure the conditions this host actually applies through a fresh proxy."""
    host_timer = timer_overshoot(); payload = _probe_payload(transfer_bytes)
    with probe_service() as port, shaped(port, profile) as proxy:
        client = ProbeClient(proxy.port)
        try:
            client.ping()  # connect plus first exchange on a fresh connection
            first_exchange = time.perf_counter()-client.connected
            reuse = [client.ping() for _ in range(pings)]
            down_seconds, down_ok = client.download(transfer_bytes)
            up_seconds, up_ok = client.upload(payload)
        finally:
            client.close()
        stats = proxy.snapshot()
    expected = expected_throughput(profile)
    rtt = profile.rtt_seconds
    return dict(profile=profile.describe(), transfer_bytes=transfer_bytes,
                expected_first_exchange_seconds=rtt*(2 if profile.handshake_rtt else 1),
                first_exchange_seconds=first_exchange, expected_reuse_exchange_seconds=rtt,
                reuse_exchange_seconds=reuse, reuse_exchange_median_seconds=statistics.median(reuse),
                expected_steady_throughput_bytes_per_second=expected,
                download_seconds=down_seconds, upload_seconds=up_seconds,
                download_bytes_identical=down_ok, upload_bytes_identical=up_ok,
                accepted_connections=stats['accepted_connections'], host_timer=host_timer)
