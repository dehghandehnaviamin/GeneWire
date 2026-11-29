"""Predeclared M13 component study: native BAM filter vs pysam worker and samtools."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pysam

from _competitive_support import fixture, truth
from _evidence import source_hashes

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / 'docs/benchmarks/bam-native-filter.md'
METHODS = ('pysam_worker', 'native_1', 'native_4', 'samtools_1', 'samtools_4')
REFERENCE = 'chrSynthetic'


def command(kind, native, samtools, start, end):
    if kind == 'pysam_worker':
        return [sys.executable, '-m', 'genewire._bam_consumer', REFERENCE, str(start), str(end)]
    if kind.startswith('native_'):
        return [str(native), REFERENCE, str(start), str(end), kind.split('_')[1]]
    threads = '0' if kind == 'samtools_1' else '4'
    return [str(samtools), 'view', '--no-PG', '-@', threads, '-b', '-F', '4', '-e',
            f'ncigar > 0 && refid == 0 && pos <= {end} && endpos > {start}', '-']


def trial(args, source, target):
    """Run one fresh process; return wall seconds, child CPU seconds, peak RSS bytes."""
    with source.open('rb') as stdin, target.open('wb') as stdout:
        began = time.perf_counter()
        process = subprocess.Popen(args, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
                                   env={'PATH': os.defpath, 'LC_ALL': 'C', 'LANG': 'C',
                                        'PYTHONNOUSERSITE': '1'})
        stderr = process.stderr.read()
        _, status, usage = os.wait4(process.pid, 0)
        elapsed = time.perf_counter() - began
        process.returncode = os.waitstatus_to_exitcode(status)
        process.stderr.close()
    scale = 1 if platform.system() == 'Darwin' else 1024
    return dict(exit=process.returncode, stderr_bytes=len(stderr), elapsed_s=elapsed,
                cpu_s=usage.ru_utime + usage.ru_stime, max_rss_bytes=usage.ru_maxrss * scale)


def payload_digest(path):
    return hashlib.sha256(gzip.decompress(path.read_bytes())).hexdigest()


def ratios(rows, numerator, denominator, metric):
    paired = {}
    for row in rows:
        if row['warmup']:
            continue
        paired.setdefault(row['round'], {})[row['method']] = row[metric]
    values = sorted(p[numerator] / p[denominator] for p in paired.values()
                    if numerator in p and denominator in p)
    deciles = statistics.quantiles(values, n=10, method='inclusive')
    return dict(median=statistics.median(values), p10=deciles[0], p90=deciles[-1], n=len(values))


def run(native, samtools, build_report, count, repetitions, warmups):
    build = json.loads(build_report.read_text())
    if (not build['successful']
            or build['binary_sha256'] != hashlib.sha256(samtools.read_bytes()).hexdigest()):
        raise ValueError('reference provenance mismatch')
    hashes = source_hashes()
    rng = random.Random(20261129)
    rows, validation, summary = [], {}, {}
    with TemporaryDirectory(prefix='genewire-native-filter-') as directory:
        base = Path(directory)
        source = base / 'synthetic.bam'
        fixture(source, count)
        with pysam.AlignmentFile(str(source), 'rb') as bam:
            header = bam.header.to_dict()
        span = count * 10
        start = span // 4
        queries = [('one-percent', start, start + span // 100), ('half', start, start + span // 2),
                   ('remaining', start, span), ('full', 0, span)]
        for label, qstart, qend in queries:
            expected = truth(source, qstart, qend)
            digests = {}
            for kind in METHODS:
                target = base / f'validate-{kind}.bam'
                result = trial(command(kind, native, samtools, qstart, qend), source, target)
                if result['exit'] != 0 or result['stderr_bytes'] != 0:
                    raise RuntimeError(f'{kind} validation failed for {label}')
                with pysam.AlignmentFile(str(target), 'rb') as bam:
                    if bam.header.to_dict() != header:
                        raise RuntimeError(f'{kind} header mismatch for {label}')
                if truth(target) != expected:
                    raise RuntimeError(f'{kind} full-record truth mismatch for {label}')
                digests[kind] = payload_digest(target)
                target.unlink()
            validation[label] = dict(records=expected[0], sam_text_sha256=expected[1],
                                     payload_sha256=digests,
                                     payloads_identical=len(set(digests.values())) == 1)
            for repeat in range(-warmups, repetitions):
                order = list(METHODS)
                rng.shuffle(order)
                for kind in order:
                    target = base / 'trial.bam'
                    result = trial(command(kind, native, samtools, qstart, qend), source, target)
                    if (result['exit'] != 0 or result['stderr_bytes'] != 0
                            or payload_digest(target) != digests[kind]):
                        raise RuntimeError(f'{kind} trial truth failed for {label}')
                    target.unlink()
                    rows.append(dict(query=label, round=repeat, warmup=repeat < 0,
                                     method=kind, order=order.index(kind), **result))
            query_rows = [r for r in rows if r['query'] == label]
            measured = [r for r in query_rows if not r['warmup']]
            medians = {kind: {metric: statistics.median(r[metric] for r in measured if r['method'] == kind)
                              for metric in ('elapsed_s', 'cpu_s', 'max_rss_bytes')}
                       for kind in METHODS}
            comparisons = {}
            for numerator, denominator in (('native_1', 'pysam_worker'), ('native_4', 'pysam_worker'),
                                           ('native_1', 'samtools_1'), ('native_4', 'samtools_4')):
                comparisons[f'{numerator}/{denominator}'] = {
                    metric: ratios(query_rows, numerator, denominator, metric)
                    for metric in ('elapsed_s', 'cpu_s', 'max_rss_bytes')}
            summary[label] = dict(medians=medians, paired_ratios=comparisons)
        source_info = dict(records=count, bytes=source.stat().st_size,
                           sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    return dict(
        protocol='bam-native-filter v1', protocol_sha256=hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
        source_inputs=hashes, native_sha256=hashlib.sha256(native.read_bytes()).hexdigest(),
        samtools=dict(binary_sha256=build['binary_sha256'], version=build['samtools'],
                      htslib=build['htslib'], libdeflate=build['libdeflate']),
        pysam=pysam.__version__, htslib_pysam=pysam.version.__samtools_version__,
        platform=dict(system=platform.system(), machine=platform.machine(),
                      python=platform.python_version(), cpus=os.cpu_count()),
        fixture=source_info, repetitions=repetitions, warmups=warmups, seed=20261129,
        validation=validation, summary=summary, observations=rows,
        limits='single shared host, warm caches; child-only CPU/RSS; component study, not end-to-end')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--samtools', type=Path, required=True)
    parser.add_argument('--build-report', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--count', type=int, default=1000000)
    parser.add_argument('--repetitions', type=int, default=10)
    parser.add_argument('--warmups', type=int, default=2)
    args = parser.parse_args()
    report = run(args.native.resolve(), args.samtools.resolve(), args.build_report,
                 args.count, args.repetitions, args.warmups)
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    for label, item in report['summary'].items():
        print(label, {k: round(v['elapsed_s']['median'], 3) for k, v in item['paired_ratios'].items()})
