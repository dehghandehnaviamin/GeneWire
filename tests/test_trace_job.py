"""The informal A3 stage-trace tool must attribute time without changing the product job."""
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from _trace_job_worker import CHILD_CODE, rewrite_decoder_command
from trace_job import (JOB_SEGMENTS, TRANSPORT_SEGMENTS, TimedMeter, direct_imports, gateway_phases,
                       parse_importtime, segments, streaming_detail)

MS = 1_000_000


class SegmentTests(unittest.TestCase):
    def test_job_segments_are_consecutive_and_sum_to_elapsed(self):
        events = {event: (index+1)*MS*(index+1) for index, (_, event) in enumerate(JOB_SEGMENTS)}
        result = segments(JOB_SEGMENTS, events, 0)
        self.assertEqual(list(result), [name for name, _ in JOB_SEGMENTS])
        self.assertAlmostEqual(sum(result.values()), events['exit_ns']/MS)
        self.assertEqual(result['interpreter_start'], 1)
        self.assertEqual(result['import_genewire'], 3)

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
            self.assertLessEqual(record['arrival_ns'], record['headers_ns'])
            self.assertLessEqual(record['headers_ns'], record['first_body_ns'])
            self.assertLessEqual(record['first_body_ns'], record['last_body_ns'])
        meter.reset()
        self.assertEqual((meter.requests, meter.body_bytes, meter.timeline, list(meter.traces)), (0, 0, [], []))

    def test_phases_treat_the_first_request_as_the_ticket(self):
        def record(arrival, first, last, size):
            return dict(arrival_ns=arrival*MS, headers_ns=arrival*MS, first_body_ns=first*MS,
                        last_body_ns=last*MS, body_bytes=size)
        timeline = [record(10, 12, 12, 100), record(15, 20, 30, 1000), record(32, 33, 40, 500)]
        result = gateway_phases(timeline, 8*MS)
        self.assertEqual((result['requests'], result['data_requests']), (3, 2))
        self.assertEqual((result['ticket_body_bytes'], result['data_body_bytes']), (100, 1500))
        self.assertEqual(result['request_body_bytes'], [100, 1000, 500])
        self.assertEqual(result['ticket_issue_ms'], 2)
        self.assertEqual(result['ticket_service_ms'], 2)
        self.assertEqual(result['ticket_to_data_request_ms'], 3)
        self.assertEqual(result['data_ttfb_ms'], 5)
        self.assertEqual(result['data_transfer_ms'], 20)
        self.assertEqual(result['inter_request_gap_ms'], 2)
        self.assertIsNone(gateway_phases([], None))

    def test_streaming_detail_is_relative_to_decoder_spawn(self):
        events = dict(popen_end_ns=100*MS, first_read_call_ns=101*MS, first_chunk_ns=110*MS,
                      child_start_ns=130*MS, child_import_done_ns=150*MS, child_filter_end_ns=190*MS)
        result = streaming_detail(events, {'read_blocked_ns': 4*MS, 'read_calls': 3}, None)
        self.assertEqual((result['first_read_call_ms'], result['first_chunk_ms']), (1, 10))
        self.assertEqual((result['child_python_start_ms'], result['child_import_ms']), (30, 20))
        self.assertEqual((result['child_ready_ms'], result['child_filter_wall_ms']), (50, 40))
        self.assertEqual((result['read_blocked_ms'], result['read_calls']), (4, 3))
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
        with self.assertRaisesRegex(ValueError, 'not found'):
            direct_imports(rows, 'missing')


class WorkerTests(unittest.TestCase):
    def test_only_the_known_python_decoder_launch_is_rewritten(self):
        command = ['/venv/bin/python', '-m', 'genewire._bam_native_consumer', 'chrS', '10', '20']
        traced = rewrite_decoder_command(command, '/tmp/side.child')
        self.assertEqual(traced, ['/venv/bin/python', '-c', CHILD_CODE, '/tmp/side.child', 'chrS', '10', '20'])
        self.assertIsNone(rewrite_decoder_command(['/venv/bin/genewire-bam-filter', 'chrS', '10', '20'], 'x'))
        self.assertIsNone(rewrite_decoder_command(['/venv/bin/python', '-m', 'other', 'a', 'b', 'c'], 'x'))

    def test_child_wrapper_records_only_timings_and_counts(self):
        # The side file must never carry argv values (reference names) or data.
        self.assertNotIn('argv[', CHILD_CODE.replace('sys.argv.pop(1)', ''))
        compile(CHILD_CODE, 'child', 'exec')
        for field in ('child_start_ns', 'child_import_done_ns', 'child_filter_end_ns', 'child_user_s'):
            self.assertIn(field, CHILD_CODE)


if __name__ == '__main__':
    unittest.main()
