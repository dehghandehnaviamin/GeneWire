"""Predeclared component study (protocol v3): RFC 0007 native filter vs pysam worker and samtools.

Runs protocol v3 only; v2 measured the RFC 0006 filter, which is no longer in
this source tree, and is reproduced from the commit its evidence is bound to.
"""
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

import pysam

from _competitive_support import fixture, truth
from _evidence import source_hashes

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / 'docs/benchmarks/bam-native-filter-v3.md'
# The documents v3 amends, bound by the digests declared in v3.
INHERITED = {
    'docs/benchmarks/bam-native-filter.md':
        'a422409fe8b92f618ae0b5710b7386ae0274295b3a321b34a297a9bee2307e30',
    'docs/benchmarks/bam-native-filter-v2.md':
        '3b31cd9c99b2a387714f253c3a3d442e59e596a398a410f675933720afc27561',
}
LAUNCHER = ROOT / 'tools/rusage_launch.c'
NO_OP = Path('/usr/bin/true')
METHODS = ('pysam_worker', 'native_1', 'native_4', 'samtools_1', 'samtools_4')
REFERENCE = 'chrSynthetic'
METRICS = ('elapsed_s', 'cpu_s', 'max_rss_bytes', 'output_bytes')
COMPARISONS = (('native_1', 'pysam_worker'), ('native_4', 'pysam_worker'),
               ('native_1', 'samtools_1'), ('native_4', 'samtools_4'))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_inherited(root=ROOT, declared=INHERITED):
    """Refuse to run unless the amended protocol documents are the declared ones."""
    found = {name: sha256(root / name) for name in declared}
    if found != dict(declared):
        raise ValueError('inherited protocol digest mismatch')
    return found


def packaged_native(source_build):
    """Return the decoder the product launches; it must equal the checkout's release build."""
    from genewire import analysis
    packaged = Path(analysis._decoder_path())
    digest = sha256(packaged)
    if digest != sha256(source_build):
        raise ValueError('packaged native filter differs from the source build')
    return packaged, digest


def bgzf_blocks(data):
    """Return the ISIZE of every BGZF block in data; reject malformed framing."""
    sizes, at = [], 0
    while at < len(data):
        if len(data) - at < 18 or data[at:at + 4] != b'\x1f\x8b\x08\x04':
            raise ValueError('malformed BGZF block')
        xlen = int.from_bytes(data[at + 10:at + 12], 'little')
        extra, bsize, offset = data[at + 12:at + 12 + xlen], None, 0
        while offset + 4 <= len(extra):
            length = int.from_bytes(extra[offset + 2:offset + 4], 'little')
            if extra[offset:offset + 2] == b'BC' and length == 2 and offset + 6 <= len(extra):
                bsize = int.from_bytes(extra[offset + 4:offset + 6], 'little')
            offset += 4 + length
        if bsize is None or len(extra) != xlen or bsize < 19 + xlen or at + bsize + 1 > len(data):
            raise ValueError('malformed BGZF block')
        at += bsize + 1
        sizes.append(int.from_bytes(data[at - 4:at], 'little'))
    return sizes


def diagnose(stages, source, start, end, threads, product_output):
    """Run the diagnostic outside timing; return its copied counts tied to the product output."""
    product = product_output.read_bytes()
    process = subprocess.run([str(stages), str(source), REFERENCE, str(start), str(end), str(threads)],
                             stdin=subprocess.DEVNULL, capture_output=True,
                             env={'PATH': os.defpath, 'LC_ALL': 'C', 'LANG': 'C'})
    if process.returncode != 0:
        raise RuntimeError('stage diagnostic failed')
    if process.stdout != product:
        raise RuntimeError('stage diagnostic output differs from the product output')
    stats = json.loads(process.stderr)
    blocks = bgzf_blocks(product)
    data_blocks = sum(1 for size in blocks if size)
    payload = sum(blocks)
    return dict(threads=threads, copied_blocks=stats['copied_blocks'], copied_bytes=stats['copied_bytes'],
                output_bytes=len(product), output_data_blocks=data_blocks,
                output_empty_blocks=len(blocks) - data_blocks, output_payload_bytes=payload,
                copied_block_share=stats['copied_blocks'] / data_blocks if data_blocks else None,
                copied_payload_share=stats['copied_bytes'] / payload if payload else None,
                input_blocks=stats['input_blocks'], input_empty_blocks=stats['input_empty_blocks'],
                eligible_blocks=stats['eligible_blocks'],
                lost=dict(header=stats['lost_to_header'], edges=stats['lost_to_edges'],
                          rejection=stats['lost_to_rejection'], bin=stats['lost_to_bin']))


def effect(comparison, ratio, rss_comparable):
    """Apply the v3 labels: the 20% rule, C1 samtools labels and per-metric losses."""
    elapsed = ratio['elapsed_s']['median']
    if comparison.endswith('/pysam_worker'):
        label = 'benefit' if elapsed <= 0.80 else 'none'
    else:
        label = 'benefit' if elapsed <= 0.80 else 'cost' if elapsed >= 1.25 else 'parity'
    losses = [metric for metric in METRICS if ratio[metric]['median'] > 1.0
              and (metric != 'max_rss_bytes' or rss_comparable)]
    return dict(elapsed_label=label, losses=losses,
                rss='comparable' if rss_comparable else 'floor-bound')


def command(kind, native, samtools, start, end):
    if kind == 'pysam_worker':
        return [sys.executable, '-m', 'genewire._bam_consumer', REFERENCE, str(start), str(end)]
    if kind.startswith('native_'):
        return [str(native), REFERENCE, str(start), str(end), kind.split('_')[1]]
    threads = '0' if kind == 'samtools_1' else '4'
    return [str(samtools), 'view', '--no-PG', '-@', threads, '-b', '-F', '4', '-e',
            f'ncigar > 0 && refid == 0 && pos <= {end} && endpos > {start}', '-']


def build_launcher(directory):
    """Compile the benchmark-only launcher; return its path and provenance."""
    binary = directory / 'rusage_launch'
    subprocess.run(['cc', '-O2', '-o', str(binary), str(LAUNCHER)], check=True)
    compiler = subprocess.run(['cc', '--version'], check=True, capture_output=True, text=True)
    return binary, dict(source_sha256=hashlib.sha256(LAUNCHER.read_bytes()).hexdigest(),
                        binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                        compiler=compiler.stdout.splitlines()[0])


def trial(launcher, args, source, target):
    """Run one fresh process through the launcher; return its wall, CPU and peak RSS."""
    measured = target.with_suffix('.rusage')
    with source.open('rb') as stdin, target.open('wb') as stdout:
        process = subprocess.run([str(launcher), str(measured), *args], stdin=stdin, stdout=stdout,
                                 stderr=subprocess.PIPE,
                                 env={'PATH': os.defpath, 'LC_ALL': 'C', 'LANG': 'C',
                                      'PYTHONNOUSERSITE': '1'})
    usage = json.loads(measured.read_text())
    measured.unlink()
    if process.returncode not in (0, 1) or (usage['exit'] == 0) != (process.returncode == 0):
        raise RuntimeError('launcher failure')
    scale = 1 if platform.system() == 'Darwin' else 1024
    return dict(exit=usage['exit'], stderr_bytes=len(process.stderr), elapsed_s=usage['elapsed_s'],
                cpu_s=usage['cpu_s'], max_rss_bytes=usage['max_rss_raw'] * scale,
                output_bytes=target.stat().st_size)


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


def run(source_build, stages, samtools, build_report, count, repetitions, warmups):
    build = json.loads(build_report.read_text())
    if (not build['successful']
            or build['binary_sha256'] != hashlib.sha256(samtools.read_bytes()).hexdigest()):
        raise ValueError('reference provenance mismatch')
    inherited = check_inherited()
    native, native_sha = packaged_native(source_build)
    hashes = source_hashes()
    rng = random.Random(20261129)
    rows, validation, summary, copied = [], {}, {}, {}
    with TemporaryDirectory(prefix='genewire-native-filter-') as directory:
        base = Path(directory)
        launcher, launcher_info = build_launcher(base)
        source = base / 'synthetic.bam'
        fixture(source, count)
        floor_rows = []
        for repeat in range(-warmups, repetitions):
            result = trial(launcher, [str(NO_OP)], source, base / 'floor.out')
            if result['exit'] != 0 or result['stderr_bytes'] != 0:
                raise RuntimeError('no-op floor trial failed')
            floor_rows.append(dict(round=repeat, warmup=repeat < 0, **result))
        floor_measured = [r['max_rss_bytes'] for r in floor_rows if not r['warmup']]
        floor = dict(program=str(NO_OP), median_max_rss_bytes=statistics.median(floor_measured),
                     max_max_rss_bytes=max(floor_measured), observations=floor_rows)
        with pysam.AlignmentFile(str(source), 'rb') as bam:
            header = bam.header.to_dict()
        span = count * 10
        start = span // 4
        queries = [('one-percent', start, start + span // 100), ('half', start, start + span // 2),
                   ('remaining', start, span), ('full', 0, span)]
        for label, qstart, qend in queries:
            expected = truth(source, qstart, qend)
            digests, outputs = {}, {}
            for kind in METHODS:
                target = base / f'validate-{kind}.bam'
                result = trial(launcher, command(kind, native, samtools, qstart, qend), source, target)
                if result['exit'] != 0 or result['stderr_bytes'] != 0:
                    raise RuntimeError(f'{kind} validation failed for {label}')
                with pysam.AlignmentFile(str(target), 'rb') as bam:
                    if bam.header.to_dict() != header:
                        raise RuntimeError(f'{kind} header mismatch for {label}')
                if truth(target) != expected:
                    raise RuntimeError(f'{kind} full-record truth mismatch for {label}')
                digests[kind] = payload_digest(target)
                outputs[kind] = dict(output_bytes=result['output_bytes'], output_sha256=sha256(target))
                if kind.startswith('native_'):
                    threads = int(kind.split('_')[1])
                    copied.setdefault(label, {})[kind] = diagnose(stages, source, qstart, qend,
                                                                  threads, target)
                target.unlink()
            validation[label] = dict(records=expected[0], sam_text_sha256=expected[1],
                                     payload_sha256=digests,
                                     payloads_identical=len(set(digests.values())) == 1,
                                     compressed=outputs)
            for repeat in range(-warmups, repetitions):
                order = list(METHODS)
                rng.shuffle(order)
                for kind in order:
                    target = base / 'trial.bam'
                    result = trial(launcher, command(kind, native, samtools, qstart, qend), source, target)
                    if (result['exit'] != 0 or result['stderr_bytes'] != 0
                            or payload_digest(target) != digests[kind]):
                        raise RuntimeError(f'{kind} trial truth failed for {label}')
                    target.unlink()
                    rows.append(dict(query=label, round=repeat, warmup=repeat < 0,
                                     method=kind, order=order.index(kind), **result))
            query_rows = [r for r in rows if r['query'] == label]
            measured = [r for r in query_rows if not r['warmup']]
            medians = {kind: {metric: statistics.median(r[metric] for r in measured if r['method'] == kind)
                              for metric in METRICS}
                       for kind in METHODS}
            constant = {kind: len({r['output_bytes'] for r in query_rows if r['method'] == kind}) == 1
                        for kind in METHODS}
            above_floor = {kind: medians[kind]['max_rss_bytes'] > floor['max_max_rss_bytes']
                           for kind in METHODS}
            comparisons, effects = {}, {}
            for numerator, denominator in COMPARISONS:
                name = f'{numerator}/{denominator}'
                comparisons[name] = {metric: ratios(query_rows, numerator, denominator, metric)
                                     for metric in METRICS}
                effects[name] = effect(name, comparisons[name],
                                       above_floor[numerator] and above_floor[denominator])
            summary[label] = dict(medians=medians, paired_ratios=comparisons, effects=effects,
                                  rss_above_floor=above_floor, output_bytes_constant=constant,
                                  copied=copied[label])
        source_info = dict(records=count, bytes=source.stat().st_size,
                           sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    return dict(
        protocol='bam-native-filter v3', protocol_sha256=sha256(PROTOCOL), inherited_protocols=inherited,
        source_inputs=hashes, native_sha256=native_sha,
        native=dict(packaged=f'genewire/{native.name}', equals_source_build=True),
        stages_sha256=sha256(stages),
        samtools=dict(binary_sha256=build['binary_sha256'], version=build['samtools'],
                      htslib=build['htslib'], libdeflate=build['libdeflate']),
        pysam=pysam.__version__, htslib_pysam=pysam.version.__samtools_version__,
        platform=dict(system=platform.system(), machine=platform.machine(),
                      python=platform.python_version(), cpus=os.cpu_count()),
        launcher=launcher_info, rss_floor=floor,
        fixture=source_info, repetitions=repetitions, warmups=warmups, seed=20261129,
        validation=validation, summary=summary, observations=rows,
        limits=('single shared host, warm caches; child-only CPU/RSS above the reported launcher floor; '
                'component study informing D031 C1 at component level only, not end-to-end; '
                'copied shares come from a diagnostic run outside timing'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True,
                        help='release build of genewire-bam-filter from this checkout; must equal the packaged one')
    parser.add_argument('--stages', type=Path, required=True,
                        help='diagnostic genewire-bam-stages built from this checkout')
    parser.add_argument('--samtools', type=Path, required=True)
    parser.add_argument('--build-report', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--count', type=int, default=1000000)
    parser.add_argument('--repetitions', type=int, default=10)
    parser.add_argument('--warmups', type=int, default=2)
    args = parser.parse_args()
    report = run(args.native.resolve(), args.stages.resolve(), args.samtools.resolve(), args.build_report,
                 args.count, args.repetitions, args.warmups)
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    for label, item in report['summary'].items():
        print(label, {k: round(v['elapsed_s']['median'], 3) for k, v in item['paired_ratios'].items()})
