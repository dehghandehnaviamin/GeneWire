"""Timestamp one product job from inside its own interpreter (informal A3 diagnostic).

tools/trace_job.py passes this file's source with ``-c`` so that, as with
``python -m genewire``, sys.path[0] is the job's cwd. It imports the same
package modules, wraps public/internal call boundaries from outside and then
runs the unchanged CLI. Records hold monotonic timestamps, byte counts and call
counts only: never URLs, configuration values, record names or sequences.
"""
import time

WORKER_START_NS = time.monotonic_ns()

import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402

DECODER_MODULE = 'genewire._bam_native_consumer'

# The decoder child keeps the product's module, argv and minimal environment;
# only a side-file path is prepended so the child can report its own clock.
CHILD_CODE = r'''
import time
_t0 = time.monotonic_ns()
import sys
_side = sys.argv.pop(1)
import genewire._bam_native_consumer as _consumer
_t1 = time.monotonic_ns()
try:
    _code = _consumer.main()
except Exception:
    _code = 1
_t2 = time.monotonic_ns()
import json, resource
_u = resource.getrusage(resource.RUSAGE_SELF)
with open(_side, 'x') as _f:
    json.dump({'child_start_ns': _t0, 'child_import_done_ns': _t1, 'child_filter_end_ns': _t2,
               'child_exit_code': _code, 'child_user_s': _u.ru_utime, 'child_system_s': _u.ru_stime,
               'child_max_rss_raw': _u.ru_maxrss}, _f)
raise SystemExit(_code)
'''


def rewrite_decoder_command(command, side):
    """Return the traced child command, or None when the launch is not recognised.

    Only ``<python> -m genewire._bam_native_consumer <ref> <start> <end>`` is
    rewritten. Any other launch (for example a future direct native binary) runs
    unchanged and its child-side timings are reported as unavailable.
    """
    command = list(command)
    if len(command) == 6 and command[1:3] == ['-m', DECODER_MODULE]:
        return [command[0], '-c', CHILD_CODE, str(side), *command[3:]]
    return None


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = {'worker_start_ns': WORKER_START_NS}
        self.counts = {}

    def first(self, name, value=None):
        with self.lock:
            self.events.setdefault(name, time.monotonic_ns() if value is None else value)

    def last(self, name, value=None):
        with self.lock:
            self.events[name] = time.monotonic_ns() if value is None else value

    def add(self, name, amount):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + amount


class _Proxy:
    """Module stand-in: overridden attributes first, then the real module."""
    def __init__(self, base, **overrides):
        self._base = base
        self.__dict__.update(overrides)

    def __getattr__(self, name):
        return getattr(self._base, name)


def _bracket(recorder, owner, name, label):
    original = getattr(owner, name)

    def wrapper(*args, **kwargs):
        recorder.first(label + '_start_ns')
        try:
            return original(*args, **kwargs)
        finally:
            recorder.first(label + '_end_ns')
    setattr(owner, name, wrapper)


def install(recorder, child_side):
    import subprocess

    import genewire
    from genewire import analysis, cli

    metadata = _Proxy(cli.metadata)
    _bracket(recorder, metadata, 'version', 'version_lookup')
    cli.metadata = metadata
    _bracket(recorder, cli.Parser, 'parse_args', 'parse_args')
    _bracket(recorder, cli, 'load_job', 'load_job')
    _bracket(recorder, cli, '_client_for', 'client_for')
    _bracket(recorder, cli, 'execute', 'execute')
    _bracket(recorder, analysis, '_supervise', 'supervise')
    _bracket(recorder, genewire.Client, 'open', 'open')
    _bracket(recorder, genewire.Client, 'close', 'client_close')

    read_chunk = genewire.Stream.read_chunk

    def traced_read(self, max_bytes=genewire.MAX_CHUNK):
        began = time.monotonic_ns()
        recorder.first('first_read_call_ns', began)
        data = read_chunk(self, max_bytes)
        ended = time.monotonic_ns()
        recorder.add('read_calls', 1)
        recorder.add('read_blocked_ns', ended - began)
        if data:
            recorder.first('first_chunk_ns', ended)
            recorder.last('last_chunk_ns', ended)
            recorder.add('stream_bytes', len(data))
        else:
            recorder.first('transport_complete_ns', ended)
        return data
    genewire.Stream.read_chunk = traced_read

    pipes = {}

    class TracedPopen(subprocess.Popen):
        def poll(self):
            code = super().poll()
            if code is not None:
                recorder.first('child_reaped_ns')
            return code

        def wait(self, timeout=None):
            code = super().wait(timeout)
            recorder.first('child_reaped_ns')
            return code

    def popen(command, *args, **kwargs):
        traced = rewrite_decoder_command(command, child_side)
        recorder.counts['decoder_launch_traced'] = int(traced is not None)
        recorder.first('popen_start_ns')
        process = TracedPopen(traced or list(command), *args, **kwargs)
        recorder.first('popen_end_ns')
        pipes['input'] = process.stdin.fileno()
        pipes['output'] = process.stdout.fileno()
        close = process.stdin.close

        def close_input():
            recorder.first('input_closed_ns')
            close()
        try:
            process.stdin.close = close_input
        except AttributeError:
            pass
        return process

    def write(fd, data):
        count = os.write(fd, data)
        if fd == pipes.get('input'):
            now = time.monotonic_ns()
            recorder.first('first_input_write_ns', now)
            recorder.last('last_input_write_ns', now)
            recorder.add('decoder_input_bytes', count)
        return count

    def read(fd, size):
        data = os.read(fd, size)
        if fd == pipes.get('output'):
            now = time.monotonic_ns()
            if data:
                recorder.first('first_output_read_ns', now)
                recorder.last('last_output_read_ns', now)
                recorder.add('decoder_output_bytes', len(data))
            else:
                # The child's fd 1 closes at process exit, so EOF marks its teardown end.
                recorder.first('output_eof_ns', now)
        return data

    def link(*args, **kwargs):
        recorder.first('link_start_ns')
        try:
            return os.link(*args, **kwargs)
        finally:
            recorder.first('link_end_ns')

    analysis.subprocess = _Proxy(subprocess, Popen=popen)
    analysis.os = _Proxy(os, write=write, read=read, link=link)
    return cli


def run(mode, side, config, save=None):
    recorder = Recorder()
    import genewire.cli  # noqa: F401  # the modules ``python -m genewire`` loads
    recorder.first('import_done_ns')
    cli = install(recorder, side + '.child')
    if mode == 'job':
        code = cli.main(['fetch', '--config', config])
    elif mode == 'transport':
        # Same configuration, client and 64 KiB reads as the product pump; no decoder.
        job = cli.load_job(config, 'fetch')
        client = cli._client_for(job)
        output = open(save, 'xb') if save else None
        try:
            stream = client.open(job.object_id, job.reference, job.start, job.end)
            while data := stream.read_chunk(65536):
                if output is not None:
                    output.write(data)
            report = stream.finish()
            stream.close()
        finally:
            client.close()
            if output is not None:
                output.close()
        code = 0 if report.error is None else 1
        print(json.dumps({'ok': code == 0}))
    else:
        raise ValueError('unknown mode')
    recorder.first('main_end_ns')
    with open(side, 'x') as file:
        json.dump({'mode': mode, 'events': recorder.events, 'counts': recorder.counts}, file)
    return code


if __name__ == '__main__':
    raise SystemExit(run(*sys.argv[1:]))
