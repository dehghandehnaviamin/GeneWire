"""M14 remote envelope: C2 link-profile cells and C3 interruption cells.

Runs the matrix declared in docs/benchmarks/bam-envelope.md through the shaped
link (tools/_link_shaper.py) in front of the metered gateway. `--pilot` runs the
per-runner calibration and a few trials per cell type, records per-trial wall
durations and estimates the wall time of the declared matrix on this runner.
Pilot output is diagnostic only: it is never a reported cell, and it carries no
comparison, label or claim.
"""
import argparse
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import statistics
import subprocess
import time
from tempfile import TemporaryDirectory

import psutil
import pysam

from _competitive_support import fixture, immutable_origin, server, truth
from _evidence import source_hashes, tree_source_hashes
from _link_shaper import Interruption, LinkProfile, calibrate
from check_competitive import ClientRun, comparison, install_client, metric_summary, output_truth, trial
from check_efficiency import standalone_command, verify_standalone_build

SEED = 20261220
SIZES = (100000, 1000000)
LINKS = (LinkProfile('L0'),
         LinkProfile('R20-100', .02, 12_500_000), LinkProfile('R20-25', .02, 3_125_000),
         LinkProfile('R80-100', .08, 12_500_000), LinkProfile('R80-25', .08, 3_125_000),
         LinkProfile('R200-100', .2, 12_500_000), LinkProfile('R200-25', .2, 3_125_000))
LINK_BY_NAME = {link.name: link for link in LINKS}
CONTROL_LINKS = ('L0',)
C2_CLIENTS = ('frozen', 'candidate', 'samtools_indexed_remote', 'samtools_htsget', 'full_copy')
PREVIOUS = 'previous_candidate'
RESUME_CLIENTS = ('candidate_recover', 'frozen_recover')
RESTARTING = ('candidate_fetch', 'samtools_indexed_remote', 'samtools_htsget', 'full_copy')
C3_DECLARED = ('candidate_recover', *RESTARTING)
# Amendment A1 (accepted 2026-12-20): the frozen wheel joins C3 through its
# verified immutable-object recover path, descriptive only.
C3_A1 = (*C3_DECLARED, 'frozen_recover')
# Label metrics per C3 comparator. samtools indexed remote's B_ic is descriptive:
# the gateway counts bytes htslib abandoned in open-ended range responses.
C3_LABEL_METRICS = {'samtools_indexed_remote': ('t_ic_ns',), 'samtools_htsget': ('t_ic_ns', 'b_ic_bytes'),
                    'full_copy': ('t_ic_ns', 'b_ic_bytes')}
C3_LABELLED = tuple(C3_LABEL_METRICS)
# B_ref is the smaller of two successful warmups for this client (A1); every
# other client needs two warmups that agree exactly.
MIN_B_REF_CLIENTS = ('samtools_indexed_remote',)
# A1 cells: C2 at both sizes over four links; C3 resets at 1,000,000 records on
# R20-100 (the 100,000-record source is one 4 MiB chunk, so recover cannot reuse
# anything there); stalls at 100,000 records only.
C2_LINKS = ('L0', 'R20-100', 'R80-25', 'R200-100')
RESET_LINKS = ('R20-100',)
C3_SIZES = (1000000,)
STALL_SIZES = (100000,)
FRACTIONS = (('I25', Fraction(1, 4)), ('I50', Fraction(1, 2)), ('I75', Fraction(3, 4)))
STALL = dict(id='S50', link='R20-100', fraction=Fraction(1, 2), seconds=5.0)
A1_DROPPED = dict(c2_links=['R20-25', 'R80-100', 'R200-25'], c3_reset_cells=['R80-25 at both sizes', 'R20-100 at 100,000 records'],
                  c3_stall_cells=['R20-100 at 1,000,000 records'])
PHASES = ('c2', 'c3', 'stall')
CHUNK_BYTES = 4*1024**2
ETAG = '"envelope-v1"'
SOURCE_VERSION = 'envelope-v1'
OBJECT_PATH = '/immutable/synthetic.bam'
PROTOCOLS = ('bam-envelope.md', 'bam-efficiency.md', 'bam-efficiency-v2.md')
ORIGINAL_DECLARED_COUNTS = dict(c2=840, c2_per_change=1008, c3_resets=720, c3_stalls=120)
DECLARED_COUNTS = dict(c2=480, c2_per_change=576, c3_resets=216, c3_stalls=72)  # amendment A1
C2_METRICS = ('elapsed_ns', 'client_tree_cpu_seconds', 'sampled_client_tree_peak_rss_bytes',
              'sampled_peak_logical_storage_bytes', 'sampled_peak_unique_file_payload_bytes',
              'gateway_response_body_bytes', 'requests', 'accepted_connections')
C3_METRICS = ('t_ic_ns', 'b_ic_bytes', 'total_wall_ns', 'total_body_bytes', 'attempts')
CI_JOB_TIMEOUT_MINUTES = 120
ROOT = Path(__file__).resolve().parents[1]
PILOT_LABEL = 'diagnostic pilot: calibration and durations only; not a reported cell, comparison, label or claim'


def query(count):
    """The inherited efficiency query: 1% at 100,000 records, else 50%, from 25% of the span."""
    start = count*10//4
    return start, start+(count*10//100 if count <= 100000 else count*10//2)


def declared_counts(sizes=SIZES, links=len(C2_LINKS), c2_clients=len(C2_CLIENTS), c3_clients=len(C3_A1),
                    warmups=2, repetitions=10, c3_sizes=C3_SIZES, reset_links=RESET_LINKS, stall_sizes=STALL_SIZES):
    rounds = warmups+repetitions
    return dict(c2=len(sizes)*links*c2_clients*rounds, c2_per_change=len(sizes)*links*(c2_clients+1)*rounds,
                c3_resets=len(c3_sizes)*len(reset_links)*len(FRACTIONS)*c3_clients*rounds,
                c3_stalls=len(stall_sizes)*c3_clients*rounds)


def used_links():
    """Link profiles the A1 matrix uses; only these are calibrated."""
    names = dict.fromkeys((*C2_LINKS, *RESET_LINKS, STALL['link']))
    return tuple(LINK_BY_NAME[name] for name in names)


def calibration_verdict(result):
    """Apply the declared per-runner calibration bounds to one calibrate() result."""
    profile = result['profile']; rtt = profile['rtt_seconds']; cap = profile['rate_bytes_per_second']
    first = (2 if profile['handshake_rtt'] else 1)*rtt
    checks = dict(bytes_identical=bool(result['download_bytes_identical'] and result['upload_bytes_identical']),
                  first_exchange=first-.003 <= result['first_exchange_seconds'] <= first+.040,
                  reuse_exchange=rtt-.003 <= result['reuse_exchange_median_seconds'] <= rtt+.020)
    rate = None
    if cap is not None:
        net = result['download_seconds']-rtt
        rate = result['transfer_bytes']/net if net > 0 else None
        checks['download_rate'] = rate is not None and .85*cap <= rate <= 1.02*cap
    return dict(usable=all(checks.values()), checks=checks, effective_download_rate_bytes_per_second=rate,
                download_rate_rule='declared [0.85, 1.02] of cap' if cap is not None else 'not applicable: no cap')


def build_plan(rng, sizes, phases, c2_clients, c3_clients, c2_rounds, c3_rounds, fractions, links=C2_LINKS,
               c3_sizes=C3_SIZES, stall_sizes=STALL_SIZES):
    """Blocks in execution order; every random draw comes from `rng` in a fixed sequence.

    Per size: link order shuffled for C2, then the C3 reset cells (link x fraction)
    shuffled where that size has C3 cells, then the stall cell where that size has
    one. Clients are shuffled in every round.
    """
    def rounds(clients, warmups, repetitions):
        result = []
        for repeat in range(-warmups, repetitions):
            order = list(clients); rng.shuffle(order)
            result.append(dict(repeat=repeat, warmup=repeat < 0, order=order))
        return result
    blocks = []
    for count in sizes:
        if 'c2' in phases:
            order = list(links); rng.shuffle(order)
            for name in order:
                blocks.append(dict(phase='c2', source_records=count, link=name, rounds=rounds(c2_clients, *c2_rounds)))
        if 'c3' in phases and count in c3_sizes:
            cells = [(name, label, fraction) for name in RESET_LINKS for label, fraction in fractions]
            rng.shuffle(cells)
            for name, label, fraction in cells:
                blocks.append(dict(phase='c3', source_records=count, link=name, interruption_id=label,
                                   action='reset', fraction=fraction, rounds=rounds(c3_clients, *c3_rounds)))
        if 'stall' in phases and count in stall_sizes:
            blocks.append(dict(phase='stall', source_records=count, link=STALL['link'], interruption_id=STALL['id'],
                               action='stall', fraction=STALL['fraction'], rounds=rounds(c3_clients, *c3_rounds)))
    return blocks


def b_ref_rule(kind):
    return 'smaller_warmup' if kind in MIN_B_REF_CLIENTS else 'exact_agreement'


def interruption_offset(fraction, warmups, required=2, rule='exact_agreement'):
    """(N, None, B_ref) with N = floor(f * B_ref), or (None, reason, None).

    Under `exact_agreement` the uninterrupted warmups must agree exactly. Under
    `smaller_warmup` (A1, samtools indexed remote) B_ref is the smallest warmup.
    """
    if len(warmups) < required:
        return None, 'warmups_missing', None
    if any(not item['ok'] for item in warmups):
        return None, 'warmup_failed', None
    observed = [item.get('gateway_non_ticket_body_bytes') for item in warmups]
    if any(value is None for value in observed):
        return None, 'warmups_missing', None
    if rule == 'exact_agreement' and len(set(observed)) != 1:
        return None, 'warmups_disagree', None
    total = min(observed)
    if total <= 0:
        return None, 'no_body_bytes', None
    offset = total*fraction.numerator//fraction.denominator
    return (offset, None, total) if offset < total else (None, 'offset_not_below_total', None)


def link_clean(attempt):
    link = attempt.get('link') or {}
    return link.get('reset_drain_failures') == 0 and link.get('refused_connections') == 0


def ic_metrics(interrupted, completion):
    """Interruption-to-completion time and bytes, attempts and totals from the first start.

    T_ic starts at the client-visible instant (A1): when the shaped link forwarded
    the RST/FIN to the client, or delivered the last byte before a stall. The
    gateway fire instant is kept as a diagnostic only.
    """
    state = interrupted.get('interruption') or {}
    fire = state.get('fired_perf_counter_ns'); origin = state.get('link_forwarded_perf_counter_ns')
    lead = origin-fire if origin is not None and fire is not None else None
    diagnostics = dict(t_ic_origin='link_forwarded', gateway_fire_perf_counter_ns=fire,
                       link_forwarded_perf_counter_ns=origin, gateway_fire_to_client_visible_ns=lead)
    if completion is None:
        end = interrupted['started_perf_counter_ns']+interrupted['elapsed_ns']
        at_fire = state.get('gateway_body_bytes_at_fire')
        after = interrupted['gateway_response_body_bytes']-at_fire if at_fire is not None else None
        return dict(path='completed_in_interrupted_attempt', attempts=1,
                    t_ic_ns=end-origin if origin is not None else None, b_ic_bytes=after,
                    total_wall_ns=interrupted['elapsed_ns'], total_body_bytes=interrupted['gateway_response_body_bytes'],
                    completion_gap_ns=None, **diagnostics)
    end = completion['started_perf_counter_ns']+completion['elapsed_ns']
    return dict(path='completion_attempt', attempts=2, t_ic_ns=end-origin if origin is not None else None,
                b_ic_bytes=completion['gateway_response_body_bytes'],
                total_wall_ns=end-interrupted['started_perf_counter_ns'],
                total_body_bytes=interrupted['gateway_response_body_bytes']+completion['gateway_response_body_bytes'],
                completion_gap_ns=completion['started_perf_counter_ns']-(interrupted['started_perf_counter_ns']+interrupted['elapsed_ns']),
                **diagnostics)


def resume_consistent(offset, chunk_bytes, source_bytes, completion):
    """A resume client's reused/downloaded counters must match the chunk boundary and B_ic."""
    cache = completion.get('source_cache') or {}
    reused = offset//chunk_bytes*chunk_bytes
    return (cache.get('bytes_reused') == reused and cache.get('bytes_downloaded') == source_bytes-reused
            and completion.get('gateway_non_ticket_body_bytes') == source_bytes-reused)


def validity_failures(action, offset, calibrated, interrupted, completion, resume=None):
    """Declared validity rules an interrupted observation fails; an empty list means valid."""
    failures = [] if calibrated else ['link_calibration_failed']
    state = interrupted.get('interruption') or {}
    if not state.get('fired'):
        failures.append('interruption_not_fired')
    elif state.get('after_body_bytes') != offset or (interrupted.get('gateway_non_ticket_body_bytes') or 0) < offset:
        failures.append('interruption_offset_mismatch')
    if action == 'reset' and state.get('fired') and state.get('prefix_drained_before_reset') is not True:
        failures.append('prefix_not_drained')
    if state.get('fired') and state.get('link_forwarded_perf_counter_ns') is None:
        failures.append('client_visible_instant_missing')
    if not all(link_clean(item) for item in (interrupted, completion) if item is not None):
        failures.append('link_drain_failure_or_refused_connection')
    final = completion if completion is not None else interrupted
    if not final['output_correct']:
        failures.append('output_or_header_mismatch')
    elif not final['measurement_complete']:
        failures.append('measurement_unavailable')
    if resume is False:
        failures.append('resume_counters_inconsistent')
    return failures


def frozen_c3_support(qualification):
    """Whether the frozen artifact's own package report records a verified immutable-object resume."""
    observations = json.loads(Path(qualification).read_text()).get('observations')
    demo = observations.get('resume_demo') if isinstance(observations, dict) else None
    steps = demo.get('steps', []) if isinstance(demo, dict) else []
    resumed = [step for step in steps if step.get('operation') == 'recover' and step.get('ok') is True
               and ((step.get('report') or {}).get('transport') or {}).get('upstream_profile') == 'ImmutableBamObject'
               and ((step.get('report') or {}).get('source_cache') or {}).get('bytes_reused', 0) > 0]
    supported = bool(resumed) and demo.get('full_record_digest_matched') is True and demo.get('output_identity_preserved') is True
    return dict(immutable_object_recover=supported,
                evidence='package report observations.resume_demo: verified ImmutableBamObject recover with reused chunks and matched record digest' if supported
                else 'no verified ImmutableBamObject resume in the package report; frozen C3 cells are unsupported')


def protocol_hashes():
    folder = Path(__file__).resolve().parents[1]/'docs/benchmarks'
    return {name: hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in PROTOCOLS}


# ---------------------------------------------------------------- summaries

def c2_summaries(observations, sizes, links, clients, calibration, pilot):
    measured = [x for x in observations if x['phase'] == 'c2' and not x['warmup']]
    summaries = []; comparisons = []; claims = []
    for count in sizes:
        for name in links:
            cell = [x for x in measured if x['source_records'] == count and x['link'] == name]
            if not cell:
                continue
            usable = calibration[name]['verdict']['usable']
            for kind in clients:
                rows = sorted((x for x in cell if x['kind'] == kind), key=lambda x: x['repeat'])
                summaries.append(dict(source_records=count, link=name, kind=kind, runs=len(rows),
                    failures=sum(not x['ok'] for x in rows), calibration_usable=usable,
                    metrics={m: metric_summary(rows, m) for m in C2_METRICS}))
            if pilot or not usable or not all(x['ok'] for x in cell):
                continue
            gene = sorted((x for x in cell if x['kind'] == 'candidate'), key=lambda x: x['repeat'])
            elapsed = {}
            for kind in [k for k in clients if k != 'candidate']:
                other = sorted((x for x in cell if x['kind'] == kind), key=lambda x: x['repeat'])
                result = {m: comparison([x[m] for x in gene], [x[m] for x in other]) for m in C2_METRICS}
                eligible = name not in CONTROL_LINKS and kind in ('samtools_indexed_remote', 'samtools_htsget')
                comparisons.append(dict(source_records=count, link=name, kind='candidate', relative_to=kind,
                                        label_eligible=eligible, paired_descriptive_comparisons=result))
                elapsed[kind] = result['elapsed_ns']
            if name not in CONTROL_LINKS:
                held = all((elapsed.get(k) or {}).get('observation') == 'lower'
                           for k in ('samtools_indexed_remote', 'samtools_htsget'))
                claims.append(dict(claim='C2', source_records=count, link=name, holds=held,
                                   scope='RTT/bandwidth profile, loss not emulated'))
    return summaries, comparisons, claims


def c3_summaries(observations, pilot):
    measured = [x for x in observations if x['phase'] in ('c3', 'stall') and not x['warmup']]
    keys = list(dict.fromkeys((x['phase'], x['source_records'], x['link'], x['interruption_id']) for x in measured))
    summaries = []; comparisons = []; claims = []
    for phase, count, name, label in keys:
        cell = [x for x in measured if (x['phase'], x['source_records'], x['link'], x['interruption_id']) == (phase, count, name, label)]
        kinds = list(dict.fromkeys(x['kind'] for x in cell))
        for kind in kinds:
            rows = sorted((x for x in cell if x['kind'] == kind), key=lambda x: x['repeat'])
            summaries.append(dict(phase=phase, source_records=count, link=name, interruption_id=label, kind=kind,
                runs=len(rows), unavailable=sum(x['status'] == 'unavailable' for x in rows),
                unsupported=sum(x['status'] == 'unsupported' for x in rows),
                failures=sum(x['status'] == 'measured' and not x['ok'] for x in rows),
                paths={path: sum(x.get('path') == path for x in rows) for path in ('completed_in_interrupted_attempt', 'completion_attempt')},
                metrics={m: metric_summary([x for x in rows if x['status'] == 'measured'], m) for m in C3_METRICS}))
        if pilot or phase != 'c3':
            continue
        resume = sorted((x for x in cell if x['kind'] == 'candidate_recover'), key=lambda x: x['repeat'])
        if not resume or not all(x['ok'] for x in resume):
            continue
        for kind in [k for k in kinds if k != 'candidate_recover']:
            other = sorted((x for x in cell if x['kind'] == kind), key=lambda x: x['repeat'])
            if not other or not all(x['ok'] for x in other):
                continue
            result = {m: comparison([x[m] for x in resume], [x[m] for x in other]) for m in ('t_ic_ns', 'b_ic_bytes')}
            metrics = C3_LABEL_METRICS.get(kind, ())
            comparisons.append(dict(source_records=count, link=name, interruption_id=label, kind='candidate_recover',
                                    relative_to=kind, label_eligible=bool(metrics), label_metrics=list(metrics),
                                    paired_descriptive_comparisons=result))
            if metrics:
                held = all((result[m] or {}).get('observation') == 'lower' for m in metrics)
                scope = 'loss not emulated'
                if metrics == ('t_ic_ns',):
                    scope += '; T_ic only, B_ic descriptive (the gateway counts bytes htslib abandoned)'
                claims.append(dict(claim='C3', comparator=kind, source_records=count, link=name,
                                   interruption_id=label, label_metrics=list(metrics), holds=held, scope=scope))
    return summaries, comparisons, claims


# ------------------------------------------------------------------ pilot

def timing_key(role, count, link, kind, label=None):
    return '|'.join(str(x) for x in (role, count, link, label or '-', kind))


def pilot_timings(observations):
    """Per-cell wall durations (seconds, harness wall including truth checks) and client elapsed."""
    table = {}
    for item in observations:
        if item['status'] in ('unsupported', 'unavailable'):
            continue
        role = ('c2' if item['phase'] == 'c2' else 'c3_warmup' if item['warmup']
                else 'c3_pair' if item['phase'] == 'c3' else 'stall')
        label = None if role in ('c2', 'c3_warmup') else item['interruption_id']
        key = timing_key(role, item['source_records'], item['link'], item['kind'], label)
        entry = table.setdefault(key, dict(wall_seconds=[], client_elapsed_seconds=[], ok=[]))
        entry['wall_seconds'].append(item['trial_wall_ns']/1e9)
        elapsed = item.get('elapsed_ns') if role in ('c2', 'c3_warmup') else item.get('total_wall_ns')
        entry['client_elapsed_seconds'].append(elapsed/1e9 if elapsed is not None else None)
        entry['ok'].append(item['ok'])
    return table


def estimate_matrix(timings, sizes, links, c2_clients, c3_clients, reset_links, fractions, warmups, repetitions,
                    fixed_seconds, stall=True, pair_label='I50', c3_sizes=None, stall_sizes=None):
    """Wall-time estimate from pilot medians. The pair measured at the mid fraction stands in
    for each fraction: costs that are linear in the fraction sum to three times the mid value.
    `c3_sizes` and `stall_sizes` default to `sizes`."""
    c3_sizes = sizes if c3_sizes is None else c3_sizes
    stall_sizes = sizes if stall_sizes is None else stall_sizes
    missing = []
    def median(role, count, link, kind, label=None):
        entry = timings.get(timing_key(role, count, link, kind, label))
        if not entry:
            missing.append(timing_key(role, count, link, kind, label)); return 0.0
        return statistics.median(entry['wall_seconds'])
    rounds = warmups+repetitions
    c2 = sum(rounds*median('c2', c, l, k) for c in sizes for l in links for k in c2_clients)
    c3 = sum(len(fractions)*(warmups*median('c3_warmup', c, l, k)+repetitions*median('c3_pair', c, l, k, pair_label))
             for c in c3_sizes for l in reset_links for k in c3_clients)
    stall_seconds = (sum(warmups*median('c3_warmup', c, STALL['link'], k)+repetitions*median('stall', c, STALL['link'], k, STALL['id'])
                         for c in stall_sizes for k in c3_clients) if stall else 0.0)
    total = c2+c3+stall_seconds+fixed_seconds
    complete = not missing
    return dict(c2_seconds=c2, c3_reset_seconds=c3, c3_stall_seconds=stall_seconds, fixed_seconds=fixed_seconds,
                total_seconds=total, total_minutes=total/60, missing_timings=sorted(set(missing)), complete=complete,
                exceeds_ci_job_timeout=total > CI_JOB_TIMEOUT_MINUTES*60 if complete else None)


# ------------------------------------------------- previous accepted candidate

def verify_previous_candidate(previous, candidate, commit, repository=ROOT):
    """Bind the per-change sixth client to an exact earlier commit, qualified the same way.

    `previous` and `candidate` are package qualification reports. The previous
    report's implementation inputs must equal that commit's Git objects, the
    commit must be a strict ancestor of the measured HEAD, and both artifacts
    must come from the same successful build/qualification method and toolchain.
    """
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('previous candidate commit must be a full 40-hex SHA')
    if not previous.get('successful') or not candidate.get('successful'):
        raise ValueError('previous and candidate artifacts must both be qualified')
    for key in ('method', 'rustc', 'python'):
        if previous.get(key) != candidate.get(key):
            raise ValueError(f'previous candidate was not qualified the same way ({key} differs)')
    def vcs(*args):
        return subprocess.run(['git', '-C', str(repository), *args], capture_output=True, text=True, timeout=60)
    head = vcs('rev-parse', '--verify', 'HEAD^{commit}').stdout.strip()
    if vcs('cat-file', '-e', commit+'^{commit}').returncode:
        raise ValueError('previous candidate commit is not available in this repository')
    if commit == head or vcs('merge-base', '--is-ancestor', commit, head).returncode:
        raise ValueError('previous candidate commit must be a strict ancestor of the measured HEAD')
    expected = tree_source_hashes(repository, commit)
    if previous.get('implementation_file_sha256') != expected:
        raise ValueError('previous candidate qualification inputs differ from the named commit')
    return dict(commit=commit, measured_head=head, implementation_files=len(expected),
                qualification_method=previous['method'], rustc=previous['rustc'].get('release'),
                rule='qualification inputs equal the commit objects; strict ancestor of HEAD; same method, rustc and Python')


# --------------------------------------------------------------- execution

class Context:
    pass


def attempt_standard(ctx, kind, origin, meter, process, data_url, interruption=None):
    """One fresh-process client through the inherited trial(); restarting clients use a new cwd."""
    directory = ctx.root/'client'; start, end = ctx.query
    ticket_url = origin+f'/reads/synthetic?format=BAM&referenceName=chrSynthetic&start={start}&end={end}'
    options = dict(expected_header=ctx.header, sample_interval=.002, interruption=interruption, record_start=True)
    if kind.startswith('samtools_'):
        stage = directory/'standalone.partial'
        item = trial(kind, directory, origin, start, end, ctx.expected, meter, process,
                     command_override=standalone_command(kind, ctx.samtools, data_url, ticket_url, start, end, stage),
                     staged_output=stage, **options)
    elif kind == 'full_copy':
        item = trial('full_copy', directory, origin, start, end, ctx.expected, meter, process,
                     client_python=ctx.pythons['candidate'], **options)
    else:
        python = ctx.pythons['candidate' if kind == 'candidate_fetch' else kind]
        item = trial('genewire', directory, origin, start, end, ctx.expected, meter, process,
                     client_python=python, **options)
    item['kind'] = kind
    return item


def prepare_job(ctx, job, origin):
    job.mkdir(mode=0o700)
    start, end = ctx.query
    manifest = dict(version=1, profile='ImmutableBamObject', source_version=SOURCE_VERSION,
        query=dict(service=origin+'/reads/', object_id='synthetic', reference='chrSynthetic', start=start, end=end),
        source=dict(bytes=len(ctx.data), sha256=ctx.data_sha256, chunk_bytes=CHUNK_BYTES, chunk_sha256=ctx.chunks,
                    object_url=origin+OBJECT_PATH, etag=ETAG))
    config = dict(version=1, **manifest['query'], destinations={origin: {'addresses': ['127.0.0.1']}},
                  destination='output.bam', workspace='job', expected_sha256=ctx.data_sha256,
                  source_manifest='manifest.json', source_version=SOURCE_VERSION, loopback_http_for_tests=True)
    for name, value in (('manifest.json', manifest), ('job.json', config)):
        (job/name).write_text(json.dumps(value)); (job/name).chmod(0o600)


def attempt_recover(ctx, kind, job, meter, process, interruption=None, timeout=120):
    """One fresh `genewire recover` process in a persistent job root (resume client)."""
    python = ctx.pythons['candidate' if kind == 'candidate_recover' else 'frozen']
    run = ClientRun([str(python), '-m', 'genewire', 'recover', '--config', str(job/'job.json')],
                    job, meter, process, timeout, .002, interruption)
    try: report = json.loads(run.stdout)
    except (ValueError, UnicodeError): report = {'ok': False, 'error': 'InvalidWorkerReport'}
    if not isinstance(report, dict): report = {'ok': False, 'error': 'InvalidWorkerReport'}
    elapsed = time.perf_counter_ns()-run.began
    observed, header_matched = output_truth(job/'output.bam', ctx.header)
    output_correct = (run.process.returncode == 0 and report.get('ok') is True and observed == ctx.expected
                      and header_matched is True and not run.timed_out)
    detail = report.get('report') if isinstance(report.get('report'), dict) else {}
    cache = detail.get('source_cache') if isinstance(detail.get('source_cache'), dict) else {}
    valid = output_correct and run.measurement_complete
    result = dict(kind=kind, ok=valid, output_correct=output_correct, measurement_complete=run.measurement_complete,
                  **run.primary(elapsed), header_matched=header_matched, **run.sampling(),
                  expected_records=ctx.expected[0], observed_records=observed[0] if observed else None,
                  expected_record_sha256=ctx.expected[1], observed_record_sha256=observed[1] if observed else None,
                  **meter.snapshot(), started_perf_counter_ns=run.began,
                  source_cache={k: cache.get(k) for k in ('state', 'error', 'bytes_reused', 'bytes_downloaded',
                                                          'verified_prefix_bytes', 'retained_source_bytes')})
    if not valid:
        error = detail.get('error') or report.get('error')
        result['error'] = 'MeasurementUnavailable' if output_correct else (error if isinstance(error, str) else 'OutputMismatch')
    return result


def flatten(item):
    """Copy an attempt, rename its link snapshot and expose accepted connections as a metric."""
    row = dict(item); row['link_snapshot'] = row.pop('link', None)
    row['accepted_connections'] = (row['link_snapshot'] or {}).get('accepted_connections')
    return row


def run_c2_block(ctx, block, origin, meter, process, data_url, observations):
    for plan in block['rounds']:
        for kind in plan['order']:
            began = time.perf_counter_ns()
            item = attempt_standard(ctx, kind, origin, meter, process, data_url)
            observations.append(dict(phase='c2', source_records=block['source_records'], link=block['link'],
                repeat=plan['repeat'], warmup=plan['warmup'], order=plan['order'], status='measured',
                trial_wall_ns=time.perf_counter_ns()-began, **flatten(item)))


def run_c3_block(ctx, block, origin, meter, process, observations):
    base = dict(phase=block['phase'], source_records=block['source_records'], link=block['link'],
                interruption_id=block['interruption_id'], action=block['action'], fraction=str(block['fraction']))
    data_url = origin+OBJECT_PATH; warm = {}; offsets = {}
    calibrated = ctx.calibration[block['link']]['verdict']['usable']
    def run(kind, interruption=None, job=None):
        if kind in RESUME_CLIENTS:
            return attempt_recover(ctx, kind, job, meter, process, interruption)
        return attempt_standard(ctx, kind, origin, meter, process, data_url, interruption)
    for plan in block['rounds']:
        row = dict(base, repeat=plan['repeat'], warmup=plan['warmup'], order=plan['order'])
        for kind in plan['order']:
            if kind == 'frozen_recover' and not ctx.frozen_support['immutable_object_recover']:
                observations.append(dict(row, kind=kind, status='unsupported', ok=False, trial_wall_ns=0)); continue
            began = time.perf_counter_ns(); job = ctx.root/'job'
            if plan['warmup']:
                if kind in RESUME_CLIENTS: prepare_job(ctx, job, origin)
                item = run(kind, job=job)
                if kind in RESUME_CLIENTS: shutil.rmtree(job)
                warm.setdefault(kind, []).append(item)
                observations.append(dict(row, status='warmup', trial_wall_ns=time.perf_counter_ns()-began, **flatten(item)))
                continue
            rule = b_ref_rule(kind)
            if kind not in offsets:
                offsets[kind] = interruption_offset(block['fraction'], warm.get(kind, []), ctx.required_warmups, rule)
            offset, reason, b_ref_bytes = offsets[kind]
            warmup_bytes = [x.get('gateway_non_ticket_body_bytes') for x in warm.get(kind, [])]
            if offset is None:
                observations.append(dict(row, kind=kind, status='unavailable', unavailable_reason=reason, ok=False,
                                         b_ref_rule=rule, warmup_body_bytes=warmup_bytes, trial_wall_ns=0)); continue
            plan_interruption = (Interruption('reset', offset) if block['action'] == 'reset'
                                 else Interruption('stall', offset, STALL['seconds']))
            if kind in RESUME_CLIENTS: prepare_job(ctx, job, origin)
            first = run(kind, plan_interruption, job)
            second = None if first['output_correct'] else run(kind, None, job)
            resume = None
            if kind in RESUME_CLIENTS:
                if second is not None:
                    resume = resume_consistent(offset, CHUNK_BYTES, len(ctx.data), second)
                shutil.rmtree(job)
            metrics = ic_metrics(first, second)
            failures = validity_failures(block['action'], offset, calibrated, first, second, resume)
            observations.append(dict(row, kind=kind, status='measured', ok=not failures, validity_failures=failures,
                b_ref_rule=rule, b_ref_bytes=b_ref_bytes, warmup_body_bytes=warmup_bytes, offset_bytes=offset,
                resume_counters_consistent=resume, **metrics,
                interrupted=flatten(first), completion=flatten(second) if second is not None else None,
                trial_wall_ns=time.perf_counter_ns()-began))


def run_size(ctx, count, blocks, observations, sources):
    ctx.root = root = ctx.base/str(count); (root/'data').mkdir(parents=True); (root/'immutable').mkdir()
    began = time.perf_counter_ns()
    source = root/'data/synthetic.bam'; fixture(source, count)
    for suffix in ('', '.bai'):
        os.link(str(source)+suffix, root/('immutable/synthetic.bam'+suffix))
    ctx.query = start, end = query(count); ctx.expected = truth(source, start, end)
    with pysam.AlignmentFile(source, 'rb') as original: ctx.header = original.header.to_dict()
    ctx.data = source.read_bytes(); ctx.data_sha256 = hashlib.sha256(ctx.data).hexdigest()
    ctx.chunks = [hashlib.sha256(ctx.data[i:i+CHUNK_BYTES]).hexdigest() for i in range(0, len(ctx.data), CHUNK_BYTES)]
    sources.append(dict(records=count, source_bytes=len(ctx.data), bam_sha256=ctx.data_sha256,
        bai_sha256=hashlib.sha256(Path(str(source)+'.bai').read_bytes()).hexdigest(),
        interval=[start, end], expected_records=ctx.expected[0], record_sha256=ctx.expected[1],
        chunk_bytes=CHUNK_BYTES, chunks=len(ctx.chunks)))
    with immutable_origin(root/'immutable', ETAG) as objects, \
            server(ctx.binary, root, 'fast', link=LINKS[0], objects=objects) as (origin, meter, process):
        ctx.setup_seconds[str(count)] = (time.perf_counter_ns()-began)/1e9
        htsget_path = meter.data_path
        for block in (b for b in blocks if b['source_records'] == count):
            meter.proxy.wait_idle(); meter.proxy.configure(LINK_BY_NAME[block['link']])
            if block['phase'] == 'c2':
                meter.data_path = htsget_path
                run_c2_block(ctx, block, origin, meter, process, origin+htsget_path, observations)
            else:
                meter.data_path = OBJECT_PATH  # the full-copy worker reads the static immutable object
                run_c3_block(ctx, block, origin, meter, process, observations)
            meter.data_path = htsget_path


def run(binary, samtools, build_report, frozen, candidate, sizes, phases, warmups, repetitions,
        pilot=False, previous=None, pilot_c3_warmups=2, pilot_rounds=1, previous_commit=None):
    """Run the declared matrix (or the diagnostic pilot) and return the report."""
    wall = time.perf_counter_ns(); hashes = source_hashes(); protocols = protocol_hashes()
    previous_binding = None
    if previous is not None:
        previous_binding = verify_previous_candidate(json.loads(previous[1].read_text()),
                                                     json.loads(candidate[1].read_text()), previous_commit)
    build = verify_standalone_build(samtools, build_report, hashes)
    support = frozen_c3_support(frozen[1])
    c2_clients = C2_CLIENTS+((PREVIOUS,) if previous is not None else ())
    c3_clients = C3_A1  # frozen_recover rows are marked unsupported if its evidence check fails
    if pilot:
        c2_rounds = (0, pilot_rounds); c3_rounds = (pilot_c3_warmups, pilot_rounds)
        fractions = tuple(x for x in FRACTIONS if x[0] == 'I50')
    else:
        c2_rounds = c3_rounds = (warmups, repetitions); fractions = FRACTIONS
    blocks = build_plan(random.Random(SEED), sizes, phases, c2_clients, c3_clients, c2_rounds, c3_rounds, fractions)
    ctx = Context(); ctx.binary = binary; ctx.samtools = samtools; ctx.frozen_support = support
    ctx.required_warmups = c3_rounds[0] if pilot else 2; ctx.setup_seconds = {}
    observations = []; sources = []; clients = {}; ctx.pythons = {}
    with TemporaryDirectory(prefix='genewire-envelope-') as temporary:
        ctx.base = base = Path(temporary)
        began = time.perf_counter_ns()
        for role, bundle in (('frozen', frozen), ('candidate', candidate), (PREVIOUS, previous)):
            if bundle is None: continue
            (base/role).mkdir()
            ctx.pythons[role], clients[role] = install_client(base/role, *bundle)
        install_seconds = (time.perf_counter_ns()-began)/1e9
        began = time.perf_counter_ns(); calibration = {}
        for link in used_links():
            result = calibrate(link)
            calibration[link.name] = dict(result=result, verdict=calibration_verdict(result))
        calibration_seconds = (time.perf_counter_ns()-began)/1e9; ctx.calibration = calibration
        for count in sizes:
            run_size(ctx, count, blocks, observations, sources)
    c2 = c2_summaries(observations, sizes, C2_LINKS, c2_clients, calibration, pilot)
    c3 = c3_summaries(observations, pilot)
    if source_hashes() != hashes or protocol_hashes() != protocols:
        raise RuntimeError('measurement source/protocol changed')
    measured = [x for x in observations if x['status'] == 'measured']
    report = dict(mode='pilot' if pilot else 'full', diagnostic_only=pilot,
        label=PILOT_LABEL if pilot else 'M14 envelope matrix (protocol docs/benchmarks/bam-envelope.md, amendments A1 and A2)',
        amendment='A1, accepted 2026-12-20 by the coordinator, declared before any reported run; '
                  'A2 (shaper upstream-ACK rule), declared 2026-12-21 before its first run',
        cells_reported=not pilot,
        successful=all(x['ok'] for x in measured),
        qualifying_matrix=(not pilot and tuple(sizes) == SIZES and tuple(phases) == PHASES
                           and warmups >= 2 and repetitions >= 10),
        failed_observations=sum(not x['ok'] for x in measured),
        unavailable_observations=sum(x['status'] == 'unavailable' for x in observations),
        unsupported_observations=sum(x['status'] == 'unsupported' for x in observations),
        protocol_sha256=protocols, measurement_file_sha256=hashes,
        qualified_clients=clients, frozen_c3_support=support, previous_candidate=previous_binding,
        standalone_build=build, standalone_build_report_sha256=hashlib.sha256(build_report.read_bytes()).hexdigest(),
        server_binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        server_source_revision='2a91e661e6a287e3adf30e65c26a8f47697f3548',
        platform=platform.platform(), machine=platform.machine(), python=platform.python_version(),
        logical_cpus=os.cpu_count(), pysam=pysam.__version__, psutil=psutil.__version__,
        seed=SEED, bootstrap_seed=20261128, bootstrap_resamples=2000,
        matrix=dict(sizes=list(sizes), phases=list(phases), links=[link.describe() for link in used_links()],
            c2_links=list(C2_LINKS), c3_sizes=list(C3_SIZES), stall_sizes=list(STALL_SIZES), a1_dropped=A1_DROPPED,
            b_ref_rules={kind: b_ref_rule(kind) for kind in c3_clients},
            c3_label_metrics={kind: list(C3_LABEL_METRICS.get(kind, ())) for kind in c3_clients if kind != 'candidate_recover'},
            c2_clients=list(c2_clients), c3_clients=list(c3_clients), reset_links=list(RESET_LINKS),
            fractions={label: str(f) for label, f in fractions}, stall=dict(STALL, fraction=str(STALL['fraction'])),
            c2_rounds=dict(warmups=c2_rounds[0], measured=c2_rounds[1]),
            c3_rounds=dict(warmups=c3_rounds[0], measured=c3_rounds[1]),
            chunk_bytes=CHUNK_BYTES, declared_trial_counts=DECLARED_COUNTS,
            planned_trial_counts=dict(c2=sum(len(r['order']) for b in blocks if b['phase'] == 'c2' for r in b['rounds']),
                c3=sum(len(r['order']) for b in blocks if b['phase'] == 'c3' for r in b['rounds']),
                stall=sum(len(r['order']) for b in blocks if b['phase'] == 'stall' for r in b['rounds']))),
        calibration=calibration, sources=sources, observations=observations,
        summaries=dict(c2=c2[0], c3=c3[0]), comparisons=c2[1]+c3[1], claims=c2[2]+c3[2],
        durations=dict(install_seconds=install_seconds, calibration_seconds=calibration_seconds,
                       size_setup_seconds=ctx.setup_seconds, wall_seconds=(time.perf_counter_ns()-wall)/1e9),
        method='fresh-process clients through the shaped link and the metered fast gateway to pinned htsget-rs or a static immutable origin; randomized order; truth outside timing',
        accounting='inherited version-2 accounting; shaper and gateway threads run in the orchestrator and are excluded from client figures; T_ic from the client-visible instant (the shaped link forwarding the RST/FIN, or delivering the last byte before a stall) to completion exit, with the gateway fire instant and byte count kept as diagnostics; B_ic gateway response-body bytes of the completion attempt including tickets',
        limits='controlled loopback link: RTT/bandwidth profiles, loss not emulated, no TCP slow start/congestion control/TLS; not a WAN model; synthetic BAM, warm caches, shared host; descriptive bootstrap only')
    if pilot:
        timings = pilot_timings(observations)
        fixed = install_seconds+calibration_seconds+sum(ctx.setup_seconds.values())
        report['pilot'] = dict(note=PILOT_LABEL, timings=timings,
            estimate_method='per-trial harness wall medians (including truth checks) x declared rounds; the I50 pair stands in for each of I25/I50/I75; the per-change C2 run approximates the previous candidate by the candidate; fixed costs measured once',
            estimates=dict(
                a1=estimate_matrix(timings, list(SIZES), C2_LINKS, C2_CLIENTS, C3_A1, RESET_LINKS, FRACTIONS, 2, 10, fixed,
                                   c3_sizes=C3_SIZES, stall_sizes=STALL_SIZES),
                a1_c2_per_change_extra_seconds=sum(12*statistics.median(timings[k]['wall_seconds'])
                    for k in timings if k.startswith('c2|') and k.endswith('|candidate'))),
            ci_job_timeout_minutes=CI_JOB_TIMEOUT_MINUTES)
    check_report_schema(report)
    return report


REQUIRED_KEYS = ('mode', 'diagnostic_only', 'label', 'cells_reported', 'successful', 'qualifying_matrix',
                 'protocol_sha256', 'measurement_file_sha256', 'qualified_clients', 'frozen_c3_support',
                 'standalone_build', 'server_binary_sha256', 'platform', 'seed', 'matrix', 'calibration',
                 'sources', 'observations', 'summaries', 'comparisons', 'claims', 'durations')


def check_report_schema(report):
    """Reject a report that could present diagnostic pilot output as a reported cell."""
    missing = [key for key in REQUIRED_KEYS if key not in report]
    if missing:
        raise ValueError('report misses '+', '.join(missing))
    if set(report['protocol_sha256']) != set(PROTOCOLS):
        raise ValueError('report must bind every protocol document')
    if report['mode'] not in ('full', 'pilot'):
        raise ValueError('unknown report mode')
    pilot = report['mode'] == 'pilot'
    if report['diagnostic_only'] != pilot or report['cells_reported'] == pilot:
        raise ValueError('pilot marking is inconsistent')
    if pilot and (report['comparisons'] or report['claims'] or report['qualifying_matrix']
                  or report['label'] != PILOT_LABEL or 'pilot' not in report):
        raise ValueError('a pilot report cannot carry comparisons, labels, claims or qualification')
    if not pilot and 'pilot' in report:
        raise ValueError('a full report cannot embed pilot estimates')
    if (PREVIOUS in (report['matrix'] or {}).get('c2_clients', ())) != bool((report.get('previous_candidate') or {}).get('commit')):
        raise ValueError('a previous candidate client needs an exact commit binding, and only then')
    for item in report['observations']:
        if item['status'] not in ('measured', 'warmup', 'unavailable', 'unsupported'):
            raise ValueError('unknown observation status')
        if item['status'] == 'measured' and item['phase'] != 'c2' and 'validity_failures' not in item:
            raise ValueError('interrupted observation without validity rules')


def print_pilot(report):
    pilot = report['pilot']
    print(PILOT_LABEL)
    for name, item in report['calibration'].items():
        print(f"calibration {name}: usable={item['verdict']['usable']} {item['verdict']['checks']}")
    print('cell (role|records|link|interruption|client): median wall s, median client s, ok')
    for key, entry in sorted(pilot['timings'].items()):
        client = [x for x in entry['client_elapsed_seconds'] if x is not None]
        print(f"  {key}: {statistics.median(entry['wall_seconds']):.2f} "
              f"{statistics.median(client) if client else float('nan'):.2f} {entry['ok']}")
    for name, value in pilot['estimates'].items():
        if isinstance(value, dict):
            print(f"estimate {name}: {value['total_minutes']:.1f} min (C2 {value['c2_seconds']/60:.1f}, "
                  f"C3 resets {value['c3_reset_seconds']/60:.1f}, stalls {value['c3_stall_seconds']/60:.1f}, "
                  f"fixed {value['fixed_seconds']/60:.1f}); exceeds {CI_JOB_TIMEOUT_MINUTES}-minute job: "
                  f"{value['exceeds_ci_job_timeout']}; missing timings: {len(value['missing_timings'])}"
                  +('' if value['complete'] else ' (INCOMPLETE: lower bound over the measured cells only)'))
        else:
            print(f"estimate {name}: {value/60:.1f} min")
    print(f"pilot wall: {report['durations']['wall_seconds']/60:.1f} min; failed observations: "
          f"{report['failed_observations']}; unavailable: {report['unavailable_observations']}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('server', 'samtools', 'build-report', 'frozen-bundle', 'frozen-qualification',
                 'candidate-bundle', 'candidate-qualification', 'report'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--previous-bundle', type=Path); parser.add_argument('--previous-qualification', type=Path)
    parser.add_argument('--previous-commit', help='exact 40-hex commit the previous bundle was built from')
    parser.add_argument('--records', type=int, nargs='+', default=list(SIZES))
    parser.add_argument('--phases', nargs='+', choices=PHASES, default=list(PHASES))
    parser.add_argument('--repetitions', type=int, default=10); parser.add_argument('--warmups', type=int, default=2)
    parser.add_argument('--pilot', action='store_true', help='calibration plus a few trials per cell type; diagnostic only')
    parser.add_argument('--pilot-c3-warmups', type=int, default=2)
    args = parser.parse_args()
    if not (args.previous_bundle is None) == (args.previous_qualification is None) == (args.previous_commit is None):
        parser.error('previous bundle, qualification and commit are required together')
    if (not 1 <= args.repetitions <= 30 or not 0 <= args.warmups <= 5 or not 1 <= args.pilot_c3_warmups <= 2
            or any(n not in SIZES for n in args.records) or len(set(args.records)) != len(args.records)
            or len(set(args.phases)) != len(args.phases)):
        parser.error('invalid bounded matrix')
    phases = [p for p in PHASES if p in args.phases]; sizes = [n for n in SIZES if n in args.records]
    report = run(args.server.resolve(), args.samtools.resolve(), args.build_report,
                 (args.frozen_bundle.resolve(), args.frozen_qualification.resolve()),
                 (args.candidate_bundle.resolve(), args.candidate_qualification.resolve()),
                 sizes, phases, args.warmups, args.repetitions, pilot=args.pilot,
                 previous=(args.previous_bundle.resolve(), args.previous_qualification.resolve()) if args.previous_bundle else None,
                 pilot_c3_warmups=args.pilot_c3_warmups, previous_commit=args.previous_commit)
    args.report.write_text(json.dumps(report, indent=2)+'\n')
    if args.pilot:
        print_pilot(report)
        raise SystemExit(0)
    print(f"Envelope matrix: {len(report['observations'])} observations; successful={report['successful']}; "
          f"qualifying={report['qualifying_matrix']}; failed={report['failed_observations']}; "
          f"unavailable={report['unavailable_observations']}")
    raise SystemExit(0 if report['successful'] else 1)
