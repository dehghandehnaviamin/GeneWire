"""Informal stage trace of real product fetch jobs (M14 diagnostic).

Not a protocol cell, qualifying measurement or claim. It reuses the existing
synthetic fixtures, pinned htsget-rs server and metered loopback gateway, and
times the unchanged product from outside: a wrapper in the job interpreter
(tools/_trace_job_worker.py), gateway timestamps and connection numbers, the
native decoder child's pipe events and ``wait4`` rusage, and
``-X importtime``. Records contain timestamps, byte and call counts only.
"""
import argparse
from collections import Counter
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import random
import re
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

import _competitive_support as support

WORKER = Path(__file__).with_name('_trace_job_worker.py')
DECODER_ENV = {'PATH': os.defpath, 'PYTHONNOUSERSITE': '1', 'LC_ALL': 'C', 'LANG': 'C'}
DECODER_THREADS = '1'
JOB_SEGMENTS = (
    ('interpreter_start', 'worker_start_ns'), ('import_genewire', 'import_done_ns'),
    ('trace_install', 'install_done_ns'), ('cli_parser_build', 'parse_args_start_ns'),
    ('cli_parse_args', 'parse_args_end_ns'), ('config_load', 'load_job_end_ns'),
    ('client_setup', 'client_for_end_ns'), ('stream_open', 'open_end_ns'),
    ('stage_spawn', 'popen_end_ns'), ('streaming', 'input_closed_ns'),
    ('decode_drain', 'output_eof_ns'), ('child_reap', 'decoder_done_ns'),
    ('commit_link', 'supervise_end_ns'), ('client_close', 'execute_end_ns'),
    ('cli_exit', 'main_end_ns'), ('interpreter_exit', 'exit_ns'))
TRANSPORT_SEGMENTS = (
    ('interpreter_start', 'worker_start_ns'), ('import_genewire', 'import_done_ns'),
    ('trace_install', 'install_done_ns'), ('config_load', 'load_job_end_ns'),
    ('client_setup', 'client_for_end_ns'), ('open', 'open_end_ns'),
    ('fetch', 'transport_complete_ns'), ('close', 'main_end_ns'), ('interpreter_exit', 'exit_ns'))
MODES = ('job', 'transport', 'decode_only', 'decoder_empty_input', 'client_import_floor', 'python_floor')
ACCEPTS = []
ACCEPT_LOCK = threading.Lock()
CONNECTION_IDS = itertools.count()
LOCAL = threading.local()


def now():
    return time.monotonic_ns()


class _TimedTraces(list):
    def __init__(self, meter):
        super().__init__()
        self.meter = meter

    def append(self, item):
        record = self.meter._open.get(threading.get_ident())
        if record is not None:
            record['headers_ns'] = now()
            record.update(method=item.get('method'), status=item.get('status'),
                          index=item.get('index'), ranged=item.get('request_range') is not None)
        super().append(item)


class TimedMeter(support.Meter):
    """The harness Meter plus per-request gateway timestamps (same lock, same counters).

    Each record also carries the request kind (ticket or data, from the request
    path) and the gateway connection number of the handler thread that served it.
    """
    def __init__(self):
        self.timeline = []
        self._open = {}
        self._requests = self._body = 0
        super().__init__()

    @property
    def requests(self):
        return self._requests

    @requests.setter
    def requests(self, value):
        if value == 0:
            self.timeline = []
            self._open = {}
        elif value > self._requests:
            record = dict(arrival_ns=now(), headers_ns=None, first_body_ns=None,
                          last_body_ns=None, body_bytes=0, kind=getattr(LOCAL, 'kind', None),
                          connection=getattr(LOCAL, 'connection', None))
            self.timeline.append(record)
            self._open[threading.get_ident()] = record
        self._requests = value

    @property
    def body_bytes(self):
        return self._body

    @body_bytes.setter
    def body_bytes(self, value):
        delta = value - self._body
        record = self._open.get(threading.get_ident())
        if delta > 0 and record is not None:
            stamp = now()
            if record['first_body_ns'] is None:
                record['first_body_ns'] = stamp
            record['last_body_ns'] = stamp
            record['body_bytes'] += delta
        self._body = value

    @property
    def traces(self):
        return self._traces

    @traces.setter
    def traces(self, value):
        self._traces = _TimedTraces(self)
        self._traces.extend(value)


class TimedServer(support.ThreadingHTTPServer):
    """Counts accepted TCP connections and numbers each connection's handler thread."""
    def get_request(self):
        accepted = super().get_request()
        with ACCEPT_LOCK:
            ACCEPTS.append(now())
        return accepted

    def process_request_thread(self, request, client_address):
        LOCAL.connection = next(CONNECTION_IDS)
        return super().process_request_thread(request, client_address)


def classify_requests(handler_class):
    """Tag each gateway request as ticket (``/reads/``) or data before it is metered."""
    original = handler_class.parse_request

    def parse_request(self):
        accepted = original(self)
        LOCAL.kind = 'ticket' if accepted and self.path.startswith('/reads/') else 'data'
        return accepted
    handler_class.parse_request = parse_request


def segments(table, events, spawn_ns):
    """Split spawn..exit into consecutive critical-path segments (ms).

    A missing milestone yields None and the next available segment spans from
    the last available milestone, so available segments always sum to elapsed.
    """
    previous = spawn_ns
    result = {}
    for name, event in table:
        stamp = events.get(event)
        if stamp is None:
            result[name] = None
            continue
        if stamp < previous:
            raise ValueError('non-monotonic milestone '+event)
        result[name] = (stamp - previous) / 1e6
        previous = stamp
    return result


def decoder_done(events):
    """When the supervisor has seen output EOF, diagnostics EOF and the reap (any order)."""
    stamps = [events[k] for k in ('output_eof_ns', 'diagnostics_eof_ns', 'child_reaped_ns') if events.get(k)]
    return max(stamps) if stamps else None


def interval_stats(intervals):
    """Idle gaps, multi-request overlap and peak concurrency across [start, end] intervals (ns)."""
    points = sorted([(a, 1) for a, _ in intervals] + [(b, -1) for _, b in intervals])
    active = peak = idle = overlap = 0
    previous = None
    for stamp, delta in points:
        if previous is not None:
            if active == 0:
                idle += stamp - previous
            elif active >= 2:
                overlap += stamp - previous
        active += delta
        peak = max(peak, active)
        previous = stamp
    return dict(idle_ns=idle, overlap_ns=overlap, peak=peak)


def gateway_phases(timeline, reference_ns=None):
    """Gateway-side ticket/data timing and the request chain over connections."""
    if not timeline:
        return None
    def end(record):
        return record['last_body_ns'] or record['headers_ns'] or record['arrival_ns']
    def begin(record):
        return record['first_body_ns'] or record['headers_ns'] or record['arrival_ns']
    tickets = [r for r in timeline if r.get('kind') == 'ticket']
    ticket = tickets[0] if tickets else timeline[0]
    data = sorted((r for r in timeline if r is not ticket), key=lambda r: r['arrival_ns'])
    numbers = {}
    for record in sorted(timeline, key=lambda r: r['arrival_ns']):
        if record.get('connection') is not None:
            numbers.setdefault(record['connection'], len(numbers))
    per_connection = Counter(numbers[r['connection']] for r in timeline if r.get('connection') is not None)
    result = dict(requests=len(timeline), data_requests=len(data), ticket_body_bytes=ticket['body_bytes'],
                  data_body_bytes=sum(x['body_bytes'] for x in data),
                  request_body_bytes=[x['body_bytes'] for x in data],
                  largest_data_body_bytes=max((x['body_bytes'] for x in data), default=0),
                  connections_used=len(numbers) or None,
                  max_requests_per_connection=max(per_connection.values(), default=None),
                  ticket_issue_ms=(ticket['arrival_ns'] - reference_ns) / 1e6 if reference_ns else None,
                  ticket_service_ms=(end(ticket) - ticket['arrival_ns']) / 1e6,
                  ticket_arrival_ns=ticket['arrival_ns'])
    if data:
        stats = interval_stats([(x['arrival_ns'], end(x)) for x in data])
        last = max(end(x) for x in data)
        result.update(ticket_to_data_request_ms=(data[0]['arrival_ns'] - end(ticket)) / 1e6,
                      data_ttfb_ms=(begin(data[0]) - data[0]['arrival_ns']) / 1e6,
                      data_transfer_ms=(last - begin(data[0])) / 1e6,
                      inter_request_gap_ms=stats['idle_ns'] / 1e6,
                      data_overlap_ms=stats['overlap_ns'] / 1e6,
                      max_concurrent_data_requests=stats['peak'],
                      data_request_detail=[dict(
                          arrival_ms=(x['arrival_ns'] - ticket['arrival_ns']) / 1e6,
                          ttfb_ms=(begin(x) - x['arrival_ns']) / 1e6,
                          duration_ms=(end(x) - x['arrival_ns']) / 1e6, body_bytes=x['body_bytes'],
                          connection=numbers.get(x.get('connection'))) for x in data],
                      first_data_request_ns=data[0]['arrival_ns'], last_data_byte_ns=last,
                      first_data_byte_ns=begin(data[0]))
    return result


def streaming_detail(events, counts, gateway):
    """Concurrent facts inside the streaming segment, relative to decoder ``Popen`` return (ms)."""
    base = events.get('popen_end_ns')
    def rel(name):
        stamp = events.get(name)
        return None if stamp is None or base is None else (stamp - base) / 1e6
    def gap(a, b):
        return None if events.get(a) is None or events.get(b) is None else (events[b] - events[a]) / 1e6
    def total(name):
        return counts.get(name, 0) / 1e6
    result = dict(popen_ms=gap('popen_start_ns', 'popen_end_ns'),
                  first_read_call_ms=rel('first_read_call_ns'), first_chunk_ms=rel('first_chunk_ns'),
                  first_input_write_ms=rel('first_input_write_ns'), first_output_read_ms=rel('first_output_read_ns'),
                  last_chunk_ms=rel('last_chunk_ns'), transport_complete_ms=rel('transport_complete_ns'),
                  last_input_write_ms=rel('last_input_write_ns'), input_closed_ms=rel('input_closed_ns'),
                  last_output_read_ms=rel('last_output_read_ns'), output_eof_ms=rel('output_eof_ns'),
                  child_reaped_ms=rel('child_reaped_ns'), decoder_done_ms=rel('decoder_done_ns'),
                  decoder_first_output_after_first_input_ms=gap('first_input_write_ns', 'first_output_read_ns'),
                  chunk_to_first_input_write_ms=gap('first_chunk_ns', 'first_input_write_ns'),
                  read_blocked_ms=total('read_blocked_ns'), read_calls=counts.get('read_calls'),
                  pump_put_ms=total('pump_put_ns'), pump_put_full_timeouts=counts.get('pump_put_full_timeouts', 0),
                  supervisor_idle_waits=counts.get('supervisor_idle_waits', 0),
                  supervisor_idle_wait_ms=total('supervisor_idle_wait_ns'),
                  supervisor_queue_empty=counts.get('supervisor_queue_empty', 0),
                  supervisor_select_calls=counts.get('supervisor_select_calls', 0),
                  supervisor_select_ms=total('supervisor_select_ns'),
                  input_writes=counts.get('input_writes', 0),
                  input_write_would_block=counts.get('input_write_would_block', 0),
                  input_partial_writes=counts.get('input_partial_writes', 0))
    if gateway and base is not None:
        result['gateway_ticket_arrival_ms'] = (gateway['ticket_arrival_ns'] - base) / 1e6
        if gateway.get('first_data_byte_ns'):
            result['gateway_first_data_request_ms'] = (gateway['first_data_request_ns'] - base) / 1e6
            result['gateway_first_data_byte_ms'] = (gateway['first_data_byte_ns'] - base) / 1e6
            result['gateway_last_data_byte_ms'] = (gateway['last_data_byte_ns'] - base) / 1e6
    return result


def parse_importtime(text):
    """Parse ``-X importtime`` stderr into ordered (module, self_us, cumulative_us, level) rows."""
    rows = []
    for line in text.splitlines():
        match = re.match(r'import time:\s+(\d+)\s+\|\s+(\d+)\s+\| ( *)(\S.*)$', line)
        if match:
            rows.append((match.group(4).strip(), int(match.group(1)), int(match.group(2)), len(match.group(3)) // 2))
    return rows


def import_subtree(rows, target):
    """Rows of the top-level import of ``target`` and everything it imported (target last)."""
    for index, (name, _, _, level) in enumerate(rows):
        if name == target and level == 0:
            begin = index
            while begin > 0 and rows[begin - 1][3] > 0:
                begin -= 1
            return rows[begin:index + 1]
    raise ValueError('target import not found')


def direct_imports(rows, target):
    """Self time of ``target`` and cumulative time of each module it imported directly."""
    tree = import_subtree(rows, target)
    _, own, cumulative, _ = tree[-1]
    children = {row[0]: row[2] for row in tree[:-1] if row[3] == 1}
    return dict(self_us=own, cumulative_us=cumulative, children_us=children)


def median_or_none(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def summarize(rows, key):
    names = [name for name, value in rows[0][key].items() if not isinstance(value, list)] if rows else []
    return {name: median_or_none([row[key].get(name) for row in rows]) for name in names}


def job_environment():
    environment = {k: v for k, v in os.environ.items()
                   if k not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV') and not k.upper().endswith('_PROXY')}
    environment.update(PYTHONNOUSERSITE='1', NO_PROXY='127.0.0.1,localhost')
    return environment


def timed_process(command, *, cwd, env, stdin=None, stdout=None, stderr=None):
    stdin = open(stdin, 'rb') if stdin else subprocess.DEVNULL
    stdout = open(stdout, 'xb') if stdout else subprocess.DEVNULL
    stderr = open(stderr, 'xb') if stderr else subprocess.DEVNULL
    try:
        began = now()
        process = subprocess.Popen(command, cwd=cwd, env=env, stdin=stdin, stdout=stdout,
                                   stderr=stderr, start_new_session=True)
        _, status, usage = os.wait4(process.pid, 0)
        ended = now()
        process.returncode = os.waitstatus_to_exitcode(status)
    finally:
        for handle in (stdin, stdout, stderr):
            if hasattr(handle, 'close'):
                handle.close()
    return dict(spawn_ns=began, exit_ns=ended, elapsed_ms=(ended - began) / 1e6,
                cpu_s=usage.ru_utime + usage.ru_stime, user_s=usage.ru_utime,
                system_s=usage.ru_stime, exit_code=process.returncode)


def worker_trial(mode, python, root, origin, start, end, meter, number, save=None):
    directory = root / f'client-{number}'
    directory.mkdir(mode=0o700)
    target = directory / 'output.bam'
    config = directory / 'config.json'
    config.write_text(json.dumps(dict(
        version=1, service=origin+'/reads/', destinations={origin: {'addresses': ['127.0.0.1']}},
        object_id='synthetic', reference='chrSynthetic', start=start, end=end,
        destination=str(target), loopback_http_for_tests=True, timeout_s=60)))
    config.chmod(0o600)
    side = root / f'side-{number}.json'
    meter.reset()
    with ACCEPT_LOCK:
        ACCEPTS.clear()
    command = [str(python), '-c', WORKER.read_text(), mode, str(side), str(config)] + ([str(save)] if save else [])
    log = root / f'stdout-{number}.json'
    errors = root / f'stderr-{number}.txt'
    measured = timed_process(command, cwd=directory, env=job_environment(), stdout=log, stderr=errors)
    stderr_bytes = errors.stat().st_size
    snapshot = meter.snapshot()
    with ACCEPT_LOCK:
        connections = len(ACCEPTS)
    try:
        report = json.loads(log.read_text())
    except ValueError:
        report = {'ok': False}
    side_data = json.loads(side.read_text()) if side.exists() else {'events': {}, 'counts': {}, 'child': {}}
    events = dict(side_data['events'])
    events['decoder_done_ns'] = decoder_done(events)
    events['exit_ns'] = measured['exit_ns']
    output = target.read_bytes() if target.exists() else None
    for path in (side, log, errors):
        path.unlink(missing_ok=True)
    gateway = gateway_phases(meter.timeline, events.get('open_start_ns'))
    child = side_data.get('child') or {}
    table = JOB_SEGMENTS if mode == 'job' else TRANSPORT_SEGMENTS
    result = dict(mode=mode, ok=measured['exit_code'] == 0 and report.get('ok') is True,
                  elapsed_ms=measured['elapsed_ms'], client_tree_cpu_s=measured['cpu_s'],
                  segments=segments(table, events, measured['spawn_ns']),
                  gateway=None, connections_accepted=connections,
                  stderr_bytes=stderr_bytes, requests=snapshot['requests'],
                  gateway_response_body_bytes=snapshot['gateway_response_body_bytes'],
                  counts=side_data['counts'],
                  child=dict(cpu_s=child['user_s'] + child['system_s'], user_s=child['user_s'],
                             system_s=child['system_s'], max_rss_raw=child['max_rss_raw'],
                             exit_code=os.waitstatus_to_exitcode(child['exit_status'])) if child else None,
                  streaming=streaming_detail(events, side_data['counts'], gateway) if mode == 'job' else None)
    if gateway:
        result['gateway'] = {k: v for k, v in gateway.items() if not k.endswith('_ns')}
    return result, output, directory


def importtime(python, module, runs, cwd, top=15):
    samples = []
    for _ in range(runs):
        completed = subprocess.run([str(python), '-X', 'importtime', '-c', 'import '+module], cwd=cwd,
                                   env=job_environment(), capture_output=True, text=True, check=True, timeout=60)
        rows = parse_importtime(completed.stderr)
        tree = import_subtree(rows, module)
        samples.append(dict(direct_imports(rows, module), self_tree={r[0]: r[1] for r in tree},
                            nested={r[0]: r[2] for r in tree if 1 <= r[3] <= 2}))
    def merged(key):
        names = set().union(*(s[key] for s in samples))
        values = {name: median_or_none([s[key].get(name) for s in samples]) for name in names}
        return dict(sorted(values.items(), key=lambda item: -item[1]))
    return dict(module=module, runs=runs, note='-X importtime adds its own overhead; values are diagnostic',
                cumulative_us=median_or_none([s['cumulative_us'] for s in samples]),
                self_us=median_or_none([s['self_us'] for s in samples]),
                direct_imports_us=merged('children_us'),
                nested_cumulative_us=dict(itertools.islice(merged('nested').items(), 2 * top)),
                top_self_us=dict(itertools.islice(merged('self_tree').items(), top)))


def run(binary, python, counts, repetitions, warmups, importtime_runs, seed=20261221):
    rng = random.Random(seed)
    decoder = Path(subprocess.check_output(
        [str(python), '-c', 'from genewire import analysis; print(analysis._decoder_path())'],
        env=job_environment(), text=True).strip())
    result = dict(label='informal local diagnostic; not a protocol cell, qualifying measurement or claim',
                  platform=platform.platform(), machine=platform.machine(), logical_cpus=os.cpu_count(),
                  orchestrator_python=platform.python_version(),
                  client_python=subprocess.check_output([str(python), '-c', 'import platform;print(platform.python_version())'], text=True).strip(),
                  client_genewire=subprocess.check_output([str(python), '-c', 'import importlib.metadata as m;print(m.version("genewire"))'], text=True).strip(),
                  decoder_sha256=hashlib.sha256(decoder.read_bytes()).hexdigest(),
                  server_binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                  server_source_revision='2a91e661e6a287e3adf30e65c26a8f47697f3548', profile='fast',
                  repetitions=repetitions, warmups=warmups, seed=seed, sizes=[],
                  load_average_start=os.getloadavg())
    support.Meter, support.ThreadingHTTPServer = TimedMeter, TimedServer
    classify_requests(support.BaseHTTPRequestHandler)
    with TemporaryDirectory(prefix='genewire-trace-') as temporary:
        base = Path(temporary)
        result['importtime'] = [importtime(python, 'genewire.cli', importtime_runs, base)]
        for count in counts:
            root = base / str(count)
            (root / 'data').mkdir(parents=True)
            source = root / 'data/synthetic.bam'
            support.fixture(source, count)
            start = count*10//4
            end = start + (count*10//100 if count <= 100000 else count*10//2)
            expected = support.truth(source, start, end)
            rows = []
            number = 0
            reference_output = None
            with support.server(binary, root, 'fast') as (origin, meter, _process):
                stream_copy = root / 'regional-stream.bin'
                saved, _, directory = worker_trial('transport', python, root, origin, start, end, meter, number, save=stream_copy)
                for path in directory.iterdir():
                    path.unlink()
                directory.rmdir()
                if not saved['ok']:
                    raise RuntimeError('stream capture failed')
                for repeat in range(-warmups, repetitions):
                    order = list(MODES)
                    rng.shuffle(order)
                    for variant in order:
                        number += 1
                        if variant in ('job', 'transport'):
                            row, output, directory = worker_trial(variant, python, root, origin, start, end, meter, number)
                            if variant == 'job':
                                truth = None
                                if output is not None:
                                    check = directory / 'check.bam'
                                    check.write_bytes(output)
                                    truth = support.truth(check)
                                row['output_correct'] = truth == expected
                                row['decoder_native_launch'] = row['counts'].get('decoder_native_launch') == 1
                                row['ok'] = row['ok'] and row['output_correct'] and row['decoder_native_launch']
                                digest = hashlib.sha256(output).hexdigest() if output else None
                                reference_output = reference_output or digest
                                row['output_sha256_matches_first_job'] = digest == reference_output
                            for path in directory.iterdir():
                                path.unlink()
                            directory.rmdir()
                        else:
                            command = {'python_floor': [str(python), '-c', 'pass'],
                                       'client_import_floor': [str(python), '-c', 'import genewire.cli'],
                                       'decoder_empty_input': [str(decoder), 'chrSynthetic', str(start), str(end), DECODER_THREADS],
                                       'decode_only': [str(decoder), 'chrSynthetic', str(start), str(end), DECODER_THREADS]}[variant]
                            output_path = root / f'decode-{number}.bam'
                            row = timed_process(command, cwd=root,
                                                env=job_environment() if variant.endswith('floor') else DECODER_ENV,
                                                stdin=stream_copy if variant == 'decode_only' else None,
                                                stdout=output_path)
                            row['mode'] = variant
                            # Empty input must fail closed; it only bounds exec, start-up and exit.
                            row['ok'] = row['exit_code'] != 0 if variant == 'decoder_empty_input' else row['exit_code'] == 0
                            if variant == 'decode_only':
                                row['output_sha256'] = hashlib.sha256(output_path.read_bytes()).hexdigest()
                            output_path.unlink()
                            for key in ('spawn_ns', 'exit_ns'):
                                row.pop(key)
                        row.update(repeat=repeat, warmup=repeat < 0)
                        rows.append(row)
                stream_bytes = stream_copy.stat().st_size
                stream_copy.unlink()
            for row in rows:
                if row['mode'] == 'decode_only':
                    row['output_matches_job'] = row.pop('output_sha256') == reference_output
                    row['ok'] = row['ok'] and row['output_matches_job']
            measured = [r for r in rows if not r['warmup']]
            by_mode = {m: [r for r in measured if r['mode'] == m] for m in MODES}
            summary = {}
            for mode, items in by_mode.items():
                entry = dict(runs=len(items), failures=sum(not r['ok'] for r in items),
                             elapsed_ms=median_or_none([r['elapsed_ms'] for r in items]))
                if mode in ('job', 'transport'):
                    entry.update(segments_ms=summarize(items, 'segments'),
                                 gateway=summarize([r for r in items if r['gateway']], 'gateway'),
                                 client_tree_cpu_s=median_or_none([r['client_tree_cpu_s'] for r in items]),
                                 connections_accepted=median_or_none([r['connections_accepted'] for r in items]),
                                 requests=median_or_none([r['requests'] for r in items]),
                                 gateway_response_body_bytes=median_or_none([r['gateway_response_body_bytes'] for r in items]))
                if mode == 'job':
                    entry.update(streaming_ms=summarize(items, 'streaming'),
                                 child_cpu_s=median_or_none([r['child']['cpu_s'] for r in items if r['child']]),
                                 child_max_rss_raw=median_or_none([r['child']['max_rss_raw'] for r in items if r['child']]),
                                 decoder_native_launch=all(r['decoder_native_launch'] for r in items))
                elif mode != 'transport':
                    entry['cpu_s'] = median_or_none([r['cpu_s'] for r in items])
                summary[mode] = entry
            def difference(a, b):
                x, y = summary[a]['elapsed_ms'], summary[b]['elapsed_ms']
                return None if x is None or y is None else x - y
            derived = dict(
                note='arithmetic on medians of separate runs; not a paired measurement',
                native_decode_estimate_ms=difference('decode_only', 'decoder_empty_input'),
                client_import_over_python_floor_ms=difference('client_import_floor', 'python_floor'),
                job_minus_transport_only_ms=difference('job', 'transport'),
                request_body_bytes=next((r['gateway']['request_body_bytes'] for r in measured
                                         if r['mode'] == 'job' and r['gateway']), None))
            result['sizes'].append(dict(derived=derived, records=count, source_bytes=source.stat().st_size, interval=[start, end],
                                        expected_records=expected[0], regional_stream_bytes=stream_bytes,
                                        summary=summary, observations=rows))
    result['load_average_end'] = os.getloadavg()
    result['successful'] = all(r['ok'] for size in result['sizes'] for r in size['observations'])
    return result


def markdown(report):
    lines = []
    for size in report['sizes']:
        job = size['summary']['job']
        total = job['elapsed_ms']
        lines += [f"### {size['records']:,} records (median of {job['runs']} job runs, {total:.1f} ms)", '',
                  '| Segment | Median ms | Share of median elapsed |', '| --- | ---: | ---: |']
        for name, value in job['segments_ms'].items():
            lines.append(f'| {name} | {value:.1f} | {100*value/total:.1f}% |' if value is not None else f'| {name} | n/a | n/a |')
        lines += ['', '| Process | Median ms |', '| --- | ---: |']
        lines += [f"| {mode} | {size['summary'][mode]['elapsed_ms']:.1f} |" for mode in MODES]
        lines += ['', '| Streaming detail / gateway | Median |', '| --- | ---: |']
        for name, value in list(job['streaming_ms'].items()) + list(job['gateway'].items()):
            if value is not None:
                lines.append(f'| {name} | {value:.1f} |')
        lines.append('')
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', type=Path, required=True)
    parser.add_argument('--client-python', type=Path, default=Path(sys.executable))
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--records', type=int, nargs='+', default=[100000, 1000000])
    parser.add_argument('--repetitions', type=int, default=5)
    parser.add_argument('--warmups', type=int, default=1)
    parser.add_argument('--importtime-runs', type=int, default=5)
    args = parser.parse_args()
    if (not 1 <= args.repetitions <= 30 or not 0 <= args.warmups <= 5 or not 1 <= args.importtime_runs <= 30
            or any(not 1000 <= n <= 1000000 for n in args.records) or len(set(args.records)) != len(args.records)):
        parser.error('invalid bounded trace')
    report = run(args.server.resolve(), args.client_python.absolute(), args.records, args.repetitions,
                 args.warmups, args.importtime_runs)
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(markdown(report))
    print(f"Stage trace: successful={report['successful']} ({report['label']})")
    raise SystemExit(0 if report['successful'] else 1)
