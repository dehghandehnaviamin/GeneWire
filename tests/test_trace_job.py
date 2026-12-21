"""The informal stage-trace tool must attribute time without changing the product job."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import _trace_job_worker as worker
from trace_job import (JOB_SEGMENTS, TRANSPORT_SEGMENTS, TimedMeter, decoder_done, direct_imports,
                       gateway_phases, import_subtree, interval_stats, parse_importtime, segments,
                       streaming_detail)

MS = 1_000_000


class SegmentTests(unittest.TestCase):
    def test_job_segments_are_consecutive_and_sum_to_elapsed(self):
        events = {event: (index+1)*MS*(index+1) for index, (_, event) in enumerate(JOB_SEGMENTS)}
        result = segments(JOB_SEGMENTS, events, 0)
        self.assertEqual(list(result), [name for name, _ in JOB_SEGMENTS])
        self.assertAlmostEqual(sum(result.values()), events['exit_ns']/MS)
        self.assertEqual(result['interpreter_start'], 1)
        self.assertEqual(result['import_genewire'], 3)
        # The eager version lookup is gone; the decoder tail is seen from its pipes.
        self.assertNotIn('cli_parser_version', result)
        self.assertIn('decode_drain', result)

    def test_missing_milestone_is_unavailable_and_the_next_segment_absorbs_it(self):
        events = {event: (index+1)*MS for index, (_, event) in enumerate(TRANSPORT_SEGMENTS)}
        del events['open_end_ns']
        result = segments(TRANSPORT_SEGMENTS, events, 0)
        self.assertIsNone(result['open'])
        self.assertEqual(result['fetch'], 2)
        self.assertAlmostEqual(sum(v for v in result.values() if v is not None), events['exit_ns']/MS)

    def test_out_of_order_milestones_are_rejected(self):
        events = {event: (index+1)*MS for index, (_, event) in enumerate(TRANSPORT_SEGMENTS)}
        events['import_done_ns'] = 0
        with self.assertRaisesRegex(ValueError, 'non-monotonic'):
            segments(TRANSPORT_SEGMENTS, events, 0)

    def test_decoder_done_waits_for_both_pipes_and_the_reap_in_any_order(self):
        self.assertEqual(decoder_done(dict(output_eof_ns=5, diagnostics_eof_ns=7, child_reaped_ns=6)), 7)
        self.assertEqual(decoder_done(dict(output_eof_ns=5, child_reaped_ns=4)), 5)
        self.assertIsNone(decoder_done({}))


class GatewayTests(unittest.TestCase):
    def test_meter_keeps_harness_counters_and_adds_per_request_times(self):
        meter = TimedMeter()

        def serve(size):
            with meter.lock:
                meter.active += 1
                meter.requests += 1
            with meter.lock:
                meter.traces.append(dict(method='GET', index=False, request_range='bytes=0-9', status=206))
            for _ in range(2):
                with meter.lock:
                    meter.body_bytes += size
            with meter.lock:
                meter.active -= 1
                meter.lock.notify_all()
        for size in (5, 7):
            thread = threading.Thread(target=serve, args=(size,))
            thread.start()
            thread.join()
        snapshot = meter.snapshot()
        self.assertEqual((snapshot['requests'], snapshot['gateway_response_body_bytes']), (2, 24))
        self.assertEqual(len(snapshot['http_observations']), 2)
        self.assertEqual([r['body_bytes'] for r in meter.timeline], [10, 14])
        for record in meter.timeline:
            self.assertTrue(record['ranged'])
            self.assertIsNone(record['kind'])
            self.assertLessEqual(record['arrival_ns'], record['headers_ns'])
            self.assertLessEqual(record['headers_ns'], record['first_body_ns'])
            self.assertLessEqual(record['first_body_ns'], record['last_body_ns'])
        meter.reset()
        self.assertEqual((meter.requests, meter.body_bytes, meter.timeline, list(meter.traces)), (0, 0, [], []))

    @staticmethod
    def record(arrival, first, last, size, kind='data', connection=None):
        return dict(arrival_ns=arrival*MS, headers_ns=arrival*MS, first_body_ns=first*MS,
                    last_body_ns=last*MS, body_bytes=size, kind=kind, connection=connection)

    def test_sequential_phases_without_tags_treat_the_first_request_as_the_ticket(self):
        record = self.record
        timeline = [record(10, 12, 12, 100, None), record(15, 20, 30, 1000, None), record(32, 33, 40, 500, None)]
        result = gateway_phases(timeline, 8*MS)
        self.assertEqual((result['requests'], result['data_requests']), (3, 2))
        self.assertEqual((result['ticket_body_bytes'], result['data_body_bytes']), (100, 1500))
        self.assertEqual(result['request_body_bytes'], [1000, 500])
        self.assertEqual(result['largest_data_body_bytes'], 1000)
        self.assertEqual(result['ticket_issue_ms'], 2)
        self.assertEqual(result['ticket_service_ms'], 2)
        self.assertEqual(result['ticket_to_data_request_ms'], 3)
        self.assertEqual(result['data_ttfb_ms'], 5)
        self.assertEqual(result['data_transfer_ms'], 20)
        self.assertEqual(result['inter_request_gap_ms'], 2)
        self.assertEqual((result['data_overlap_ms'], result['max_concurrent_data_requests']), (0, 1))
        self.assertIsNone(result['connections_used'])
        self.assertIsNone(gateway_phases([], None))

    def test_parallel_data_requests_over_pooled_connections(self):
        record = self.record
        # Ticket on connection 7; three overlapping data ranges, one connection reused later.
        timeline = [record(20, 22, 30, 300, connection=8), record(10, 11, 12, 100, 'ticket', 7),
                    record(21, 23, 26, 200, connection=9), record(32, 33, 40, 50, connection=9),
                    record(24, 25, 28, 10, connection=10)]
        result = gateway_phases(timeline, None)
        self.assertEqual(result['ticket_body_bytes'], 100)
        self.assertEqual(result['request_body_bytes'], [300, 200, 10, 50])
        self.assertIsNone(result['ticket_issue_ms'])
        self.assertEqual((result['connections_used'], result['max_requests_per_connection']), (4, 2))
        self.assertEqual(result['max_concurrent_data_requests'], 3)
        # At least two requests active from 21 to 28 ms; no request active from 30 to 32 ms.
        self.assertEqual((result['data_overlap_ms'], result['inter_request_gap_ms']), (7, 2))
        self.assertEqual([x['connection'] for x in result['data_request_detail']], [1, 2, 3, 2])
        self.assertEqual(result['data_request_detail'][0]['arrival_ms'], 10)
        self.assertEqual(result['data_transfer_ms'], 18)

    def test_interval_stats_do_not_count_touching_intervals_as_overlap(self):
        self.assertEqual(interval_stats([(0, 5), (5, 9), (12, 13)]), dict(idle_ns=3, overlap_ns=0, peak=1))

    def test_streaming_detail_is_relative_to_decoder_spawn(self):
        events = dict(popen_start_ns=98*MS, popen_end_ns=100*MS, first_read_call_ns=101*MS,
                      first_chunk_ns=110*MS, first_input_write_ns=111*MS, first_output_read_ns=115*MS,
                      output_eof_ns=190*MS)
        counts = {'read_blocked_ns': 4*MS, 'read_calls': 3, 'supervisor_idle_wait_ns': 2*MS,
                  'supervisor_idle_waits': 2, 'pump_put_ns': 5*MS}
        gateway = dict(ticket_arrival_ns=99*MS, first_data_request_ns=104*MS, first_data_byte_ns=105*MS,
                       last_data_byte_ns=150*MS)
        result = streaming_detail(events, counts, gateway)
        self.assertEqual(result['popen_ms'], 2)
        self.assertEqual((result['first_read_call_ms'], result['first_chunk_ms']), (1, 10))
        self.assertEqual((result['chunk_to_first_input_write_ms'],
                          result['decoder_first_output_after_first_input_ms']), (1, 4))
        self.assertEqual(result['output_eof_ms'], 90)
        self.assertEqual((result['read_blocked_ms'], result['read_calls']), (4, 3))
        self.assertEqual((result['supervisor_idle_wait_ms'], result['supervisor_idle_waits'],
                          result['pump_put_ms']), (2, 2, 5))
        self.assertEqual((result['gateway_ticket_arrival_ms'], result['gateway_first_data_byte_ms']), (-1, 5))
        self.assertIsNone(result['input_closed_ms'])


class ImportTimeTests(unittest.TestCase):
    SAMPLE = '\n'.join((
        'import time: self [us] | cumulative | imported package',
        'import time:        50 |         50 | site',
        'import time:        10 |         10 |     json.decoder',
        'import time:        20 |         30 |   json',
        'import time:         5 |          5 |   genewire._native',
        'import time:       100 |        135 | genewire',
        'import time:         7 |          7 |   argparse',
        'import time:         3 |        145 | genewire.cli'))

    def test_levels_and_direct_children_are_recovered(self):
        rows = parse_importtime(self.SAMPLE)
        self.assertEqual(rows[1], ('json.decoder', 10, 10, 2))
        self.assertEqual(rows[4], ('genewire', 100, 135, 0))
        self.assertEqual(direct_imports(rows, 'genewire'),
                         dict(self_us=100, cumulative_us=135, children_us={'json': 30, 'genewire._native': 5}))
        self.assertEqual(direct_imports(rows, 'genewire.cli')['children_us'], {'argparse': 7})
        self.assertEqual([r[0] for r in import_subtree(rows, 'genewire.cli')], ['argparse', 'genewire.cli'])
        with self.assertRaisesRegex(ValueError, 'not found'):
            direct_imports(rows, 'missing')


class WorkerTests(unittest.TestCase):
    def test_native_decoder_launch_is_recognised_without_rewriting(self):
        self.assertTrue(worker.is_native_decoder(['/venv/lib/genewire/genewire-bam-filter', 'chrS', '10', '20', '1']))
        self.assertFalse(worker.is_native_decoder(['/venv/bin/python', '-m', 'genewire._bam_native_consumer']))
        self.assertFalse(worker.is_native_decoder([]))
        self.assertFalse(hasattr(worker, 'rewrite_decoder_command'))

    def test_traced_popen_reaps_with_wait4_and_keeps_the_exit_status(self):
        recorder = worker.Recorder()
        popen = worker.traced_popen_class(subprocess, recorder)
        for script, code in (('raise SystemExit(3)', 3), ('pass', 0)):
            recorder.events.pop('child_reaped_ns', None)
            process = popen([sys.executable, '-c', script], stdin=subprocess.DEVNULL)
            while process.poll() is None:
                pass
            self.assertEqual(process.returncode, code)
            self.assertIn('child_reaped_ns', recorder.events)
            self.assertEqual(os.waitstatus_to_exitcode(recorder.child['exit_status']), code)
            self.assertGreater(recorder.child['user_s'] + recorder.child['system_s'], 0)
        process = popen([sys.executable, '-c', 'raise SystemExit(4)'], stdin=subprocess.DEVNULL)
        self.assertEqual(process.wait(timeout=30), 4)
        self.assertEqual(os.waitstatus_to_exitcode(recorder.child['exit_status']), 4)

    def test_side_file_fields_are_timings_and_counts_only(self):
        # No argv values, configuration or data may reach the side file.
        source = Path(worker.__file__).read_text()
        self.assertNotIn('sys.argv[', source.replace('run(*sys.argv[1:])', ''))
        for name in ('child_reaped_ns', 'first_input_write_ns', 'output_eof_ns', 'input_closed_ns'):
            self.assertIn(name, source)


if __name__ == '__main__':
    unittest.main()
