"""Timestamp one product job from inside its own interpreter (informal stage-trace diagnostic).

tools/trace_job.py passes this file's source with ``-c`` so that, as with
``python -m genewire``, sys.path[0] is the job's cwd. It imports the same
package modules, wraps public/internal call boundaries from outside and then
runs the unchanged CLI. The decoder child is the packaged native executable
and runs unchanged; it is timed only from this side of its pipes: ``Popen``
start/return, first byte written, first/last byte read, input close, output
EOF and its ``wait4`` resource usage at reap. Records hold monotonic
timestamps, byte counts and call counts only: never URLs, configuration
values, arguments, record names or sequences.
"""
import time

WORKER_START_NS = time.monotonic_ns()

import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402

DECODER_NAME = 'genewire-bam-filter'


def is_native_decoder(command):
    """True when the supervisor launches the packaged native decoder directly."""
    command = list(command)
    return bool(command) and os.path.basename(str(command[0])) == DECODER_NAME


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = {'worker_start_ns': WORKER_START_NS}
        self.counts = {}
        self.child = {}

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


def traced_popen_class(subprocess, recorder):
    """Popen that reaps with ``wait4`` so the child's rusage is observed from outside."""
    class TracedPopen(subprocess.Popen):
        def _reap(self, flags):
            try:
                pid, status, usage = os.wait4(self.pid, flags)
            except ChildProcessError:
                return self.pid, 0
            if pid == self.pid:
                recorder.first('child_reaped_ns')
                with recorder.lock:
                    recorder.child.update(user_s=usage.ru_utime, system_s=usage.ru_stime,
                                          max_rss_raw=usage.ru_maxrss, exit_status=status)
            return pid, status

        def _try_wait(self, wait_flags):
            # Same contract as CPython's POSIX _try_wait (caller holds _waitpid_lock).
            return self._reap(wait_flags)

        def _internal_poll(self, _deadstate=None, **kwargs):
            if _deadstate is not None:
                # Only Popen.__del__ passes a dead state; keep CPython's path there.
                return super()._internal_poll(_deadstate, **kwargs)
            # Mirrors CPython's POSIX poll; super() must not reap first, or rusage is lost.
            if self.returncode is None:
                if not self._waitpid_lock.acquire(False):
                    return None
                try:
                    if self.returncode is None:
                        pid, status = self._reap(os.WNOHANG)
                        if pid == self.pid:
                            self._handle_exitstatus(status)
                finally:
                    self._waitpid_lock.release()
            return self.returncode
    return TracedPopen


def install(recorder):
    import queue
    import selectors
    import subprocess

    import genewire
    from genewire import analysis, cli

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
    traced_popen = traced_popen_class(subprocess, recorder)

    def popen(command, *args, **kwargs):
        recorder.counts['decoder_native_launch'] = int(is_native_decoder(command))
        recorder.add('decoder_launches', 1)
        recorder.first('popen_start_ns')
        process = traced_popen(list(command), *args, **kwargs)
        recorder.first('popen_end_ns')
        pipes['input'] = process.stdin.fileno()
        pipes['output'] = process.stdout.fileno()
        pipes['diagnostics'] = process.stderr.fileno()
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
        try:
            count = os.write(fd, data)
        except BlockingIOError:
            if fd == pipes.get('input'):
                recorder.add('input_write_would_block', 1)
            raise
        if fd == pipes.get('input'):
            now = time.monotonic_ns()
            recorder.first('first_input_write_ns', now)
            recorder.last('last_input_write_ns', now)
            recorder.add('input_writes', 1)
            recorder.add('input_partial_writes', int(count < len(data)))
            recorder.add('decoder_input_bytes', count)
        return count

    def read(fd, size):
        data = os.read(fd, size)
        now = time.monotonic_ns()
        if fd == pipes.get('output'):
            if data:
                recorder.first('first_output_read_ns', now)
                recorder.last('last_output_read_ns', now)
                recorder.add('decoder_output_bytes', len(data))
            else:
                # The child's fd 1 closes at the latest when it exits.
                recorder.first('output_eof_ns', now)
        elif fd == pipes.get('diagnostics') and not data:
            recorder.first('diagnostics_eof_ns', now)
        return data

    def link(*args, **kwargs):
        recorder.first('link_start_ns')
        try:
            return os.link(*args, **kwargs)
        finally:
            recorder.first('link_end_ns')

    class TracedEvent(threading.Event):
        # The supervisor's only Event.wait is its 1 ms sleep on a writable pipe with no queued chunk.
        def wait(self, timeout=None):
            began = time.monotonic_ns()
            try:
                return super().wait(timeout)
            finally:
                recorder.add('supervisor_idle_waits', 1)
                recorder.add('supervisor_idle_wait_ns', time.monotonic_ns() - began)

    class TracedQueue(queue.Queue):
        def put(self, item, block=True, timeout=None):
            began = time.monotonic_ns()
            try:
                return super().put(item, block, timeout)
            except queue.Full:
                recorder.add('pump_put_full_timeouts', 1)
                raise
            finally:
                recorder.add('pump_put_ns', time.monotonic_ns() - began)

        def get(self, block=True, timeout=None):
            try:
                return super().get(block, timeout)
            except queue.Empty:
                recorder.add('supervisor_queue_empty', 1)
                raise

    class TracedSelector(selectors.DefaultSelector):
        def select(self, timeout=None):
            began = time.monotonic_ns()
            try:
                return super().select(timeout)
            finally:
                recorder.add('supervisor_select_calls', 1)
                recorder.add('supervisor_select_ns', time.monotonic_ns() - began)

    analysis.subprocess = _Proxy(subprocess, Popen=popen)
    analysis.os = _Proxy(os, write=write, read=read, link=link)
    analysis.threading = _Proxy(threading, Event=TracedEvent)
    analysis.queue = _Proxy(queue, Queue=TracedQueue)
    analysis.selectors = _Proxy(selectors, DefaultSelector=TracedSelector)
    return cli


def run(mode, side, config, save=None):
    recorder = Recorder()
    import genewire.cli  # noqa: F401  # the modules ``python -m genewire`` loads
    recorder.first('import_done_ns')
    cli = install(recorder)
    recorder.first('install_done_ns')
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
        json.dump({'mode': mode, 'events': recorder.events, 'counts': recorder.counts,
                   'child': recorder.child}, file)
    return code


if __name__ == '__main__':
    raise SystemExit(run(*sys.argv[1:]))
