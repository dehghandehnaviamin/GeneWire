"""Harness logic of the M14 envelope study: matrix, offsets, validity, estimates and report schema."""
from fractions import Fraction
import hashlib
import http.client
import json
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from _competitive_support import Meter, gateway, immutable_origin
from _link_shaper import Interruption, LinkProfile
import check_envelope as envelope

ROOT = Path(__file__).resolve().parents[1]


def attempt(ok=True, non_ticket=100, total=None, started=1_000, elapsed=500, fired=None, offset=None,
            drained=True, at_fire=None, link=None, action='reset', forwarded='same', **extra):
    item = dict(ok=ok, output_correct=ok, measurement_complete=True, gateway_non_ticket_body_bytes=non_ticket,
                gateway_response_body_bytes=non_ticket if total is None else total,
                started_perf_counter_ns=started, elapsed_ns=elapsed,
                link=link or dict(reset_drain_failures=0, refused_connections=0, accepted_connections=1))
    if offset is not None:
        item['interruption'] = dict(action=action, after_body_bytes=offset, fired=fired is not None,
                                    fired_perf_counter_ns=fired, prefix_drained_before_reset=drained,
                                    gateway_body_bytes_at_fire=at_fire,
                                    link_forwarded_perf_counter_ns=fired if forwarded == 'same' else forwarded)
    item.update(extra)
    return item


class MatrixTests(unittest.TestCase):
    def test_declared_profiles_match_the_protocol_table(self):
        expected = {'L0': (0, None), 'R20-100': (.02, 12_500_000), 'R20-25': (.02, 3_125_000),
                    'R80-100': (.08, 12_500_000), 'R80-25': (.08, 3_125_000),
                    'R200-100': (.2, 12_500_000), 'R200-25': (.2, 3_125_000)}
        self.assertEqual({l.name: (l.rtt_seconds, l.rate_bytes_per_second) for l in envelope.LINKS}, expected)
        for link in envelope.LINKS:
            self.assertEqual((link.window_bytes, link.chunk_bytes, link.queue_seconds, link.handshake_rtt),
                             (4*1024**2, 16384, .05, True))

    def test_a1_trial_counts_follow_from_the_matrix(self):
        self.assertEqual(envelope.declared_counts(), envelope.DECLARED_COUNTS)
        self.assertEqual(envelope.DECLARED_COUNTS, dict(c2=480, c2_per_change=576, c3_resets=216, c3_stalls=72))
        original = envelope.declared_counts(links=7, c3_clients=5, c3_sizes=envelope.SIZES,
                                            reset_links=('R20-100', 'R80-25'), stall_sizes=envelope.SIZES)
        self.assertEqual(original, envelope.ORIGINAL_DECLARED_COUNTS)

    def test_a1_cells_and_calibrated_links(self):
        self.assertEqual(envelope.C2_LINKS, ('L0', 'R20-100', 'R80-25', 'R200-100'))
        self.assertEqual((envelope.RESET_LINKS, envelope.C3_SIZES, envelope.STALL_SIZES), (('R20-100',), (1000000,), (100000,)))
        self.assertEqual([l.name for l in envelope.used_links()], ['L0', 'R20-100', 'R80-25', 'R200-100'])
        self.assertEqual(envelope.C3_A1[-1], 'frozen_recover')

    def test_full_plan_has_the_declared_counts_and_permuted_orders(self):
        clients = envelope.C3_A1
        blocks = envelope.build_plan(random.Random(envelope.SEED), envelope.SIZES, envelope.PHASES,
                                     envelope.C2_CLIENTS, clients, (2, 10), (2, 10), envelope.FRACTIONS)
        def count(phase): return sum(len(r['order']) for b in blocks if b['phase'] == phase for r in b['rounds'])
        self.assertEqual((count('c2'), count('c3'), count('stall')), (480, 216, 72))
        for size in envelope.SIZES:
            c2 = [b['link'] for b in blocks if b['phase'] == 'c2' and b['source_records'] == size]
            self.assertEqual(sorted(c2), sorted(envelope.C2_LINKS))
            c3 = [(b['link'], b['interruption_id']) for b in blocks if b['phase'] == 'c3' and b['source_records'] == size]
            expected = [('R20-100', f) for f in ('I25', 'I50', 'I75')] if size == 1000000 else []
            self.assertEqual(sorted(c3), expected)
            stall = [b for b in blocks if b['phase'] == 'stall' and b['source_records'] == size]
            expected = [('R20-100', 'stall', Fraction(1, 2))] if size == 100000 else []
            self.assertEqual([(b['link'], b['action'], b['fraction']) for b in stall], expected)
        for block in blocks:
            self.assertEqual([r['repeat'] for r in block['rounds']], list(range(-2, 10)))
            self.assertEqual([r['warmup'] for r in block['rounds']], [True]*2+[False]*10)
            for plan in block['rounds']:
                expected = envelope.C2_CLIENTS if block['phase'] == 'c2' else clients
                self.assertEqual(sorted(plan['order']), sorted(expected))

    def test_plan_is_reproducible_and_actually_randomized(self):
        def make(): return envelope.build_plan(random.Random(envelope.SEED), envelope.SIZES, envelope.PHASES,
                                               envelope.C2_CLIENTS, envelope.C3_A1, (2, 10), (2, 10), envelope.FRACTIONS)
        first, second = make(), make()
        self.assertEqual(first, second)
        orders = {tuple(r['order']) for b in first for r in b['rounds']}
        self.assertGreater(len(orders), 10)
        links = [tuple(b['link'] for b in first if b['phase'] == 'c2' and b['source_records'] == s) for s in envelope.SIZES]
        self.assertNotEqual(links, [envelope.C2_LINKS]*2)
        cells = [b['interruption_id'] for b in first if b['phase'] == 'c3']
        self.assertEqual(sorted(cells), ['I25', 'I50', 'I75'])

    def test_phase_selection_and_pilot_shape(self):
        pilot = tuple(x for x in envelope.FRACTIONS if x[0] == 'I50')
        blocks = envelope.build_plan(random.Random(1), [1000000], ['c3'], envelope.C2_CLIENTS, envelope.C3_A1,
                                     (0, 1), (2, 1), pilot)
        self.assertEqual({b['phase'] for b in blocks}, {'c3'})
        self.assertEqual(sorted(b['link'] for b in blocks), sorted(envelope.RESET_LINKS))
        self.assertTrue(all(len(b['rounds']) == 3 for b in blocks))
        small = envelope.build_plan(random.Random(1), [100000], envelope.PHASES, envelope.C2_CLIENTS, envelope.C3_A1,
                                    (0, 1), (2, 1), pilot)
        self.assertEqual([b['phase'] for b in small].count('c3'), 0)
        self.assertEqual([b['phase'] for b in small].count('stall'), 1)

    def test_query_is_the_inherited_rule(self):
        self.assertEqual(envelope.query(100000), (250000, 260000))
        self.assertEqual(envelope.query(1000000), (2500000, 7500000))


class OffsetTests(unittest.TestCase):
    def test_offset_is_the_exact_floor_of_the_agreeing_warmups(self):
        warm = [attempt(non_ticket=1001), attempt(non_ticket=1001)]
        self.assertEqual(envelope.interruption_offset(Fraction(1, 4), warm), (250, None, 1001))
        self.assertEqual(envelope.interruption_offset(Fraction(1, 2), warm), (500, None, 1001))
        self.assertEqual(envelope.interruption_offset(Fraction(3, 4), warm), (750, None, 1001))
        big = [attempt(non_ticket=10**15+3)]*2
        self.assertEqual(envelope.interruption_offset(Fraction(3, 4), big)[0], (10**15+3)*3//4)

    def test_disagreeing_missing_failed_or_empty_warmups_make_the_cell_unavailable(self):
        f = Fraction(1, 2)
        self.assertEqual(envelope.interruption_offset(f, [attempt(non_ticket=10), attempt(non_ticket=11)]), (None, 'warmups_disagree', None))
        self.assertEqual(envelope.interruption_offset(f, [attempt(non_ticket=10)]), (None, 'warmups_missing', None))
        self.assertEqual(envelope.interruption_offset(f, [attempt(non_ticket=10), attempt(ok=False, non_ticket=10)]), (None, 'warmup_failed', None))
        self.assertEqual(envelope.interruption_offset(f, [attempt(non_ticket=0)]*2), (None, 'no_body_bytes', None))
        self.assertEqual(envelope.interruption_offset(f, [attempt(non_ticket=1)]*2), (0, None, 1))
        self.assertEqual(envelope.interruption_offset(f, [attempt(non_ticket=10)], required=1), (5, None, 10))

    def test_samtools_indexed_remote_uses_the_smaller_of_two_successful_warmups(self):
        self.assertEqual(envelope.b_ref_rule('samtools_indexed_remote'), 'smaller_warmup')
        for kind in ('candidate_recover', 'frozen_recover', 'candidate_fetch', 'samtools_htsget', 'full_copy'):
            self.assertEqual(envelope.b_ref_rule(kind), 'exact_agreement')
        warm = [attempt(non_ticket=31_862_380), attempt(non_ticket=30_748_268)]
        self.assertEqual(envelope.interruption_offset(Fraction(1, 2), warm, rule='smaller_warmup'),
                         (15_374_134, None, 30_748_268))
        self.assertEqual(envelope.interruption_offset(Fraction(1, 2), warm)[1], 'warmups_disagree')
        # The relaxed rule still needs two successful warmups.
        self.assertEqual(envelope.interruption_offset(Fraction(1, 2), warm[:1], rule='smaller_warmup')[1], 'warmups_missing')
        failed = [warm[0], attempt(ok=False, non_ticket=1)]
        self.assertEqual(envelope.interruption_offset(Fraction(1, 2), failed, rule='smaller_warmup')[1], 'warmup_failed')


class CalibrationTests(unittest.TestCase):
    def result(self, rtt, cap, first, reuse, download, identical=True):
        return dict(profile=dict(rtt_seconds=rtt, rate_bytes_per_second=cap, handshake_rtt=True),
                    transfer_bytes=4*1024**2, first_exchange_seconds=first, reuse_exchange_median_seconds=reuse,
                    download_seconds=download, download_bytes_identical=identical, upload_bytes_identical=True)

    def test_declared_bounds_accept_a_conforming_link(self):
        verdict = envelope.calibration_verdict(self.result(.08, 3_125_000, .17, .082, .08+4*1024**2/3_100_000))
        self.assertTrue(verdict['usable'], verdict)

    def test_each_declared_bound_rejects(self):
        rate = 3_125_000; good = .08+4*1024**2/rate
        cases = dict(first_exchange=self.result(.08, rate, .25, .08, good),
                     reuse_exchange=self.result(.08, rate, .17, .101, good),
                     download_rate=self.result(.08, rate, .17, .08, .08+4*1024**2/(.8*rate)),
                     bytes_identical=self.result(.08, rate, .17, .08, good, identical=False))
        for check, result in cases.items():
            with self.subTest(check=check):
                verdict = envelope.calibration_verdict(result)
                self.assertFalse(verdict['usable']); self.assertFalse(verdict['checks'][check])
        fast = envelope.calibration_verdict(self.result(.08, rate, .17, .08, .08+4*1024**2/(1.05*rate)))
        self.assertFalse(fast['checks']['download_rate'])

    def test_an_uncapped_control_has_no_rate_rule(self):
        verdict = envelope.calibration_verdict(self.result(0, None, .002, .0005, .01))
        self.assertTrue(verdict['usable']); self.assertNotIn('download_rate', verdict['checks'])


class InterruptionTests(unittest.TestCase):
    def test_completion_attempt_metrics_start_at_the_client_visible_instant(self):
        first = attempt(ok=False, non_ticket=40, total=45, started=1_000, elapsed=300, fired=1_100, forwarded=1_200, offset=40)
        second = attempt(non_ticket=100, total=104, started=1_400, elapsed=600)
        metrics = envelope.ic_metrics(first, second)
        self.assertEqual(metrics, dict(path='completion_attempt', attempts=2, t_ic_ns=800, b_ic_bytes=104,
                                       total_wall_ns=1_000, total_body_bytes=149, completion_gap_ns=100,
                                       t_ic_origin='link_forwarded', gateway_fire_perf_counter_ns=1_100,
                                       link_forwarded_perf_counter_ns=1_200, gateway_fire_to_client_visible_ns=100))

    def test_an_internally_retried_attempt_counts_bytes_after_the_gateway_fire(self):
        first = attempt(non_ticket=150, total=160, started=1_000, elapsed=900, fired=1_250, forwarded=1_300,
                        offset=40, at_fire=45)
        metrics = envelope.ic_metrics(first, None)
        self.assertEqual((metrics['path'], metrics['attempts'], metrics['t_ic_ns'], metrics['b_ic_bytes']),
                         ('completed_in_interrupted_attempt', 1, 600, 115))

    def test_missing_client_visible_instant_leaves_t_ic_unknown_and_invalid(self):
        first = attempt(ok=False, non_ticket=40, fired=1_100, forwarded=None, offset=40)
        self.assertIsNone(envelope.ic_metrics(first, attempt())['t_ic_ns'])
        self.assertIn('client_visible_instant_missing', envelope.validity_failures('reset', 40, True, first, attempt()))

    def test_valid_reset_pair_has_no_failures(self):
        first = attempt(ok=False, non_ticket=40, fired=1, offset=40)
        self.assertEqual(envelope.validity_failures('reset', 40, True, first, attempt()), [])

    def test_each_validity_rule_is_enforced(self):
        good = attempt()
        cases = {
            'link_calibration_failed': ('reset', False, attempt(ok=False, non_ticket=40, fired=1, offset=40), good, None),
            'interruption_not_fired': ('reset', True, attempt(ok=False, non_ticket=40, offset=40), good, None),
            'interruption_offset_mismatch': ('reset', True, attempt(ok=False, non_ticket=39, fired=1, offset=39), good, None),
            'prefix_not_drained': ('reset', True, attempt(ok=False, non_ticket=40, fired=1, offset=40, drained=False), good, None),
            'link_drain_failure_or_refused_connection': ('reset', True, attempt(ok=False, non_ticket=40, fired=1, offset=40,
                link=dict(reset_drain_failures=1, refused_connections=0)), good, None),
            'output_or_header_mismatch': ('reset', True, attempt(ok=False, non_ticket=40, fired=1, offset=40), attempt(ok=False), None),
            'resume_counters_inconsistent': ('reset', True, attempt(ok=False, non_ticket=40, fired=1, offset=40), good, False),
        }
        for rule, (action, calibrated, first, second, resume) in cases.items():
            with self.subTest(rule=rule):
                self.assertIn(rule, envelope.validity_failures(action, 40, calibrated, first, second, resume))
        incomplete = dict(good, measurement_complete=False)
        self.assertEqual(envelope.validity_failures('reset', 40, True, attempt(ok=False, non_ticket=40, fired=1, offset=40), incomplete),
                         ['measurement_unavailable'])

    def test_a_stall_needs_no_drain_and_may_complete_in_one_attempt(self):
        first = attempt(non_ticket=100, fired=1, offset=50, drained=None, action='stall')
        self.assertEqual(envelope.validity_failures('stall', 50, True, first, None), [])

    def test_resume_counters_must_match_the_chunk_boundary_and_b_ic(self):
        chunk = 4*1024**2; size = 10*1024**2+17; offset = 5*1024**2+3
        completion = attempt(non_ticket=size-chunk, source_cache=dict(bytes_reused=chunk, bytes_downloaded=size-chunk))
        self.assertTrue(envelope.resume_consistent(offset, chunk, size, completion))
        self.assertFalse(envelope.resume_consistent(offset, chunk, size, dict(completion, gateway_non_ticket_body_bytes=size)))
        early = attempt(non_ticket=size, source_cache=dict(bytes_reused=0, bytes_downloaded=size))
        self.assertTrue(envelope.resume_consistent(chunk-1, chunk, size, early))
        self.assertTrue(envelope.resume_consistent(chunk, chunk, size, completion))


class FrozenSupportTests(unittest.TestCase):
    def test_frozen_package_report_records_the_immutable_resume(self):
        for runner in ('macos', 'ubuntu'):
            report = ROOT/f'docs/project/evidence/ci-46207567423/{runner}-package.json'
            self.assertTrue(envelope.frozen_c3_support(report)['immutable_object_recover'])

    def test_a_report_without_a_verified_resume_is_unsupported(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/'package.json'
            path.write_text(json.dumps(dict(observations=dict(resume_demo=dict(full_record_digest_matched=True,
                output_identity_preserved=True, steps=[dict(operation='recover', ok=True,
                report=dict(transport=dict(upstream_profile='HtsgetBamRegional'), source_cache=dict(bytes_reused=1)))])))))
            self.assertFalse(envelope.frozen_c3_support(path)['immutable_object_recover'])
            path.write_text(json.dumps(dict(observations=dict())))
            self.assertFalse(envelope.frozen_c3_support(path)['immutable_object_recover'])


class PreviousCandidateTests(unittest.TestCase):
    """The per-change sixth client must be an exact earlier commit, qualified the same way."""

    def setUp(self):
        self.directory = TemporaryDirectory(); self.repo = Path(self.directory.name)/'repo'
        self.repo.mkdir()
        self.vcs('init', '-q', '-b', 'main')
        self.files = {'Cargo.toml': b'[workspace]\n', 'crates/core/src/lib.rs': b'pub fn a() {}\n',
                      'tools/helper.py': b'X = 1\n', 'docs/notes.md': b'not an implementation input\n'}
        self.previous_commit = self.commit('previous')
        self.files['crates/core/src/lib.rs'] = b'pub fn a() {}\npub fn b() {}\n'
        self.head = self.commit('candidate')

    def tearDown(self):
        self.directory.cleanup()

    def vcs(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                               '-c', 'commit.gpgsign=false', *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        for name, data in self.files.items():
            (self.repo/name).parent.mkdir(parents=True, exist_ok=True); (self.repo/name).write_bytes(data)
        self.vcs('add', '-A'); self.vcs('commit', '-q', '-m', message)
        return self.vcs('rev-parse', 'HEAD')

    def qualification(self, files=None, **change):
        files = self.files if files is None else files
        inputs = {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if not name.startswith('docs/')}
        return dict(dict(successful=True, method='same backend', rustc={'release': '1.93.0'}, python='3.14.0',
                         implementation_file_sha256=inputs), **change)

    def previous_files(self):
        return dict(self.files, **{'crates/core/src/lib.rs': b'pub fn a() {}\n'})

    def test_an_exact_ancestor_commit_qualified_the_same_way_is_bound(self):
        binding = envelope.verify_previous_candidate(self.qualification(self.previous_files()), self.qualification(),
                                                     self.previous_commit, self.repo)
        self.assertEqual((binding['commit'], binding['measured_head'], binding['implementation_files']),
                         (self.previous_commit, self.head, 3))

    def test_mismatched_inputs_names_and_qualification_methods_are_rejected(self):
        previous = self.qualification(self.previous_files())
        cases = [(self.qualification(), self.previous_commit),  # inputs are the candidate's, not the commit's
                 (self.qualification(dict(self.previous_files(), **{'tools/extra.py': b''})), self.previous_commit),
                 (previous, self.previous_commit[:12]), (previous, 'main'), (previous, 'f'*40),
                 (previous, self.head),
                 (dict(previous, method='other backend'), self.previous_commit),
                 (dict(previous, rustc={'release': '1.94.0'}), self.previous_commit),
                 (dict(previous, successful=False), self.previous_commit)]
        for qualification, commit in cases:
            with self.subTest(commit=commit, method=qualification['method']):
                with self.assertRaises(ValueError):
                    envelope.verify_previous_candidate(qualification, self.qualification(), commit, self.repo)

    def test_a_commit_that_is_not_an_ancestor_is_rejected(self):
        self.vcs('checkout', '-q', '-b', 'side', self.previous_commit)
        self.files['tools/helper.py'] = b'X = 2\n'
        side = self.commit('side')
        self.vcs('checkout', '-q', 'main')
        side_files = dict(self.previous_files(), **{'tools/helper.py': b'X = 2\n'})
        with self.assertRaisesRegex(ValueError, 'ancestor'):
            envelope.verify_previous_candidate(self.qualification(side_files), self.qualification(), side, self.repo)

    def test_the_cli_requires_bundle_qualification_and_commit_together(self):
        base = [sys.executable, str(ROOT/'tools/check_envelope.py')]
        for name in ('server', 'samtools', 'build-report', 'frozen-bundle', 'frozen-qualification',
                     'candidate-bundle', 'candidate-qualification', 'report'):
            base += ['--'+name, str(Path(self.directory.name)/'unused')]
        for extra in (['--previous-bundle', 'b', '--previous-qualification', 'q'], ['--previous-commit', 'f'*40]):
            with self.subTest(extra=extra):
                result = subprocess.run(base+extra, capture_output=True, text=True, timeout=60, cwd=ROOT/'tools')
                self.assertEqual(result.returncode, 2)
                self.assertIn('previous bundle, qualification and commit are required together', result.stderr)

    def test_the_report_schema_binds_a_previous_client_to_a_commit(self):
        report = ReportTests.report(None, 'full')
        report['matrix'] = dict(c2_clients=[*envelope.C2_CLIENTS, envelope.PREVIOUS])
        with self.assertRaises(ValueError): envelope.check_report_schema(report)
        report['previous_candidate'] = dict(commit=self.previous_commit)
        envelope.check_report_schema(report)
        report['matrix'] = dict(c2_clients=list(envelope.C2_CLIENTS))
        with self.assertRaises(ValueError): envelope.check_report_schema(report)


def c3_row(kind, repeat, t, b, ok=True, link='R20-100', label='I50'):
    return dict(phase='c3', source_records=100000, link=link, interruption_id=label, kind=kind, repeat=repeat,
                warmup=False, status='measured', ok=ok, t_ic_ns=t, b_ic_bytes=b, total_wall_ns=t, total_body_bytes=b,
                attempts=2, path='completion_attempt', trial_wall_ns=t)


class ReportTests(unittest.TestCase):
    def rows(self):
        rows = []
        for repeat in range(10):
            rows += [c3_row('candidate_recover', repeat, 50, 50), c3_row('full_copy', repeat, 100, 100),
                     c3_row('samtools_htsget', repeat, 100, 45), c3_row('candidate_fetch', repeat, 100, 100)]
        return rows

    def test_c3_labels_are_per_comparator_and_need_time_and_bytes(self):
        _, comparisons, claims = envelope.c3_summaries(self.rows(), pilot=False)
        held = {c['comparator']: c['holds'] for c in claims}
        self.assertEqual(held, {'full_copy': True, 'samtools_htsget': False})
        fetch = [c for c in comparisons if c['relative_to'] == 'candidate_fetch']
        self.assertEqual(len(fetch), 1); self.assertFalse(fetch[0]['label_eligible'])

    def test_samtools_indexed_remote_c3_label_rests_on_t_ic_only(self):
        rows = []
        for repeat in range(10):
            rows += [c3_row('candidate_recover', repeat, 50, 50), c3_row('samtools_indexed_remote', repeat, 100, 30),
                     c3_row('frozen_recover', repeat, 60, 50)]
        _, comparisons, claims = envelope.c3_summaries(rows, pilot=False)
        self.assertEqual(len(claims), 1)
        claim = claims[0]
        self.assertEqual((claim['comparator'], claim['label_metrics'], claim['holds']), ('samtools_indexed_remote', ['t_ic_ns'], True))
        self.assertIn('B_ic descriptive', claim['scope'])
        indexed = [c for c in comparisons if c['relative_to'] == 'samtools_indexed_remote'][0]
        self.assertEqual(indexed['paired_descriptive_comparisons']['b_ic_bytes']['observation'], 'higher')
        frozen = [c for c in comparisons if c['relative_to'] == 'frozen_recover'][0]
        self.assertFalse(frozen['label_eligible'])

    def test_a_failed_observation_blocks_comparisons_but_is_summarized(self):
        rows = self.rows(); rows[0] = dict(rows[0], ok=False)
        summaries, comparisons, claims = envelope.c3_summaries(rows, pilot=False)
        self.assertEqual((comparisons, claims), ([], []))
        recover = [s for s in summaries if s['kind'] == 'candidate_recover'][0]
        self.assertEqual((recover['runs'], recover['failures']), (10, 1))

    def test_pilot_summaries_never_compare_or_label(self):
        _, comparisons, claims = envelope.c3_summaries(self.rows(), pilot=True)
        self.assertEqual((comparisons, claims), ([], []))
        rows = [dict(phase='c2', source_records=100000, link='R20-100', kind=k, repeat=r, warmup=False, status='measured',
                     ok=True, **{m: (5 if k == 'candidate' else 10) for m in envelope.C2_METRICS})
                for r in range(10) for k in envelope.C2_CLIENTS]
        calibration = {'R20-100': dict(verdict=dict(usable=True))}
        for pilot, expected in ((True, 0), (False, 1)):
            _, comparisons, claims = envelope.c2_summaries(rows, [100000], ['R20-100'], envelope.C2_CLIENTS, calibration, pilot)
            self.assertEqual(len(claims), expected)
        self.assertTrue(claims[0]['holds']); self.assertIn('loss not emulated', claims[0]['scope'])

    def test_control_link_and_failed_calibration_carry_no_labels(self):
        rows = [dict(phase='c2', source_records=100000, link=link, kind=k, repeat=r, warmup=False, status='measured',
                     ok=True, **{m: (5 if k == 'candidate' else 10) for m in envelope.C2_METRICS})
                for link in ('L0', 'R80-25') for r in range(10) for k in envelope.C2_CLIENTS]
        calibration = {'L0': dict(verdict=dict(usable=True)), 'R80-25': dict(verdict=dict(usable=False))}
        _, comparisons, claims = envelope.c2_summaries(rows, [100000], ['L0', 'R80-25'], envelope.C2_CLIENTS, calibration, False)
        self.assertEqual(claims, [])
        self.assertTrue(comparisons and not any(c['label_eligible'] for c in comparisons))

    def report(self, mode='pilot'):
        pilot = mode == 'pilot'
        value = {key: None for key in envelope.REQUIRED_KEYS}
        value.update(mode=mode, diagnostic_only=pilot, cells_reported=not pilot, qualifying_matrix=False,
                     label=envelope.PILOT_LABEL if pilot else 'full', comparisons=[], claims=[],
                     protocol_sha256={name: '0'*64 for name in envelope.PROTOCOLS},
                     observations=[dict(phase='c3', status='measured', validity_failures=[])])
        if pilot: value['pilot'] = {}
        return value

    def test_schema_accepts_marked_reports(self):
        envelope.check_report_schema(self.report('pilot'))
        envelope.check_report_schema(self.report('full'))

    def test_schema_rejects_pilot_output_presented_as_a_reported_cell(self):
        for change in (dict(comparisons=[{}]), dict(claims=[{}]), dict(qualifying_matrix=True),
                       dict(cells_reported=True), dict(diagnostic_only=False), dict(label='M14 envelope')):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    envelope.check_report_schema(dict(self.report('pilot'), **change))
        missing = self.report('pilot'); del missing['pilot']
        with self.assertRaises(ValueError): envelope.check_report_schema(missing)
        with self.assertRaises(ValueError): envelope.check_report_schema(dict(self.report('full'), pilot={}))
        unbound = dict(self.report('full'), protocol_sha256={'bam-envelope.md': '0'*64})
        with self.assertRaises(ValueError): envelope.check_report_schema(unbound)
        unruled = dict(self.report('full'), observations=[dict(phase='c3', status='measured')])
        with self.assertRaises(ValueError): envelope.check_report_schema(unruled)
        partial = dict(self.report('full')); del partial['calibration']
        with self.assertRaises(ValueError): envelope.check_report_schema(partial)

    def test_protocol_hashes_bind_the_three_documents(self):
        self.assertEqual(set(envelope.protocol_hashes()), set(envelope.PROTOCOLS))

    def test_estimate_scales_pilot_medians_by_the_declared_rounds(self):
        k = envelope.timing_key
        timings = {k('c2', 1, 'A', 'x'): dict(wall_seconds=[1.0, 3.0, 2.0]),
                   k('c3_warmup', 1, 'R', 'y'): dict(wall_seconds=[4.0]),
                   k('c3_pair', 1, 'R', 'y', 'I50'): dict(wall_seconds=[6.0]),
                   k('c3_warmup', 1, 'R20-100', 'y'): dict(wall_seconds=[1.0]),
                   k('stall', 1, 'R20-100', 'y', 'S50'): dict(wall_seconds=[7.0])}
        value = envelope.estimate_matrix(timings, [1], ['A'], ['x'], ['y'], ['R'], envelope.FRACTIONS, 2, 10, 30.0)
        self.assertEqual(value['c2_seconds'], 12*2.0)
        self.assertEqual(value['c3_reset_seconds'], 3*(2*4.0+10*6.0))
        self.assertEqual(value['c3_stall_seconds'], 2*1.0+10*7.0)
        self.assertEqual(value['total_seconds'], 24+204+72+30)
        self.assertEqual((value['missing_timings'], value['complete'], value['exceeds_ci_job_timeout']), ([], True, False))
        sized = envelope.estimate_matrix(timings, [1, 2], ['A'], ['x'], ['y'], ['R'], envelope.FRACTIONS, 2, 10, 0,
                                         c3_sizes=[1], stall_sizes=[1])
        self.assertEqual(sized['c3_reset_seconds']+sized['c3_stall_seconds'], 204+72)
        self.assertEqual(sized['missing_timings'], [k('c2', 2, 'A', 'x')])
        incomplete = envelope.estimate_matrix(timings, [1], ['A', 'B'], ['x'], ['y'], ['R'], envelope.FRACTIONS, 2, 10, 0)
        self.assertEqual(incomplete['missing_timings'], [k('c2', 1, 'B', 'x')])
        self.assertEqual((incomplete['complete'], incomplete['exceeds_ci_job_timeout']), (False, None))


class ImmutableOriginTests(unittest.TestCase):
    def request(self, port, method='GET', path='/immutable/object', **headers):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        try:
            connection.request(method, path, headers=headers); response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_strong_validators_and_exact_ranges(self):
        payload = bytes(range(256))*40
        with TemporaryDirectory() as directory:
            (Path(directory)/'object').write_bytes(payload)
            with immutable_origin(directory, '"v1"') as port:
                status, headers, body = self.request(port, Range='bytes=10-19', **{'If-Match': '"v1"'})
                self.assertEqual((status, headers['Content-Range'], headers['ETag'], body), (206, f'bytes 10-19/{len(payload)}', '"v1"', payload[10:20]))
                self.assertEqual(self.request(port, Range='bytes=10-19', **{'If-Match': '"v2"'})[0], 412)
                self.assertEqual(self.request(port, Range=f'bytes={len(payload)}-')[0], 416)
                self.assertEqual(self.request(port, Range='bytes=-5')[2], payload[-5:])
                self.assertEqual(self.request(port, Range=f'bytes={len(payload)-3}-')[2], payload[-3:])
                status, _, body = self.request(port)
                self.assertEqual((status, body), (200, payload))
                status, headers, body = self.request(port, 'HEAD')
                self.assertEqual((status, headers['Content-Length'], body), (200, str(len(payload)), b''))
                self.assertEqual(self.request(port, Range='bytes=0-1', **{'If-Range': '"v2"'})[0], 200)
                self.assertEqual(self.request(port, path='/immutable/missing')[0], 404)
            with self.assertRaises(ValueError):
                with immutable_origin(directory, 'W/"weak"'): pass

    def test_gateway_routes_immutable_paths_and_counts_non_ticket_bytes(self):
        payload = b'synthetic'*1000
        with TemporaryDirectory() as directory:
            (Path(directory)/'object').write_bytes(payload)
            with immutable_origin(directory, '"v1"') as port:
                meter = Meter(); meter.data_path = '/object'
                with gateway(1, 1, 'fast', meter, LinkProfile('route', rtt_seconds=.002), objects=port) as origin:
                    meter.reset(Interruption('reset', 100))
                    connection = http.client.HTTPConnection('127.0.0.1', int(origin.rsplit(':', 1)[1]), timeout=10)
                    connection.request('GET', '/immutable/object', headers={'Range': 'bytes=0-999', 'If-Match': '"v1"'})
                    response = connection.getresponse()
                    self.assertEqual((response.status, response.getheader('ETag')), (206, '"v1"'))
                    with self.assertRaises((http.client.IncompleteRead, ConnectionError)):
                        response.read()
                    connection.close()
                    observed = meter.snapshot()
        self.assertEqual(observed['gateway_non_ticket_body_bytes'], 100)
        self.assertEqual(observed['interruption']['gateway_body_bytes_at_fire'], 100)
        self.assertTrue(observed['interruption']['fired'])
        forwarded = observed['interruption']['link_forwarded_perf_counter_ns']
        self.assertIsNotNone(forwarded); self.assertGreaterEqual(forwarded, observed['interruption']['fired_perf_counter_ns'])


if __name__ == '__main__':
    unittest.main()
