"""Predeclared full-scan BAM component study against an exact qualified client."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

import pysam

from _competitive_support import fixture, truth
from _evidence import source_hashes
from check_competitive import comparison, install_client, metric_summary, trial

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tests'))
from test_bam_semantics import CASES, records, write_fixture

METHODS = ('python_loop', 'pysam_dispatch', 'samtools_scan')
WORKER = Path(__file__).with_name('_component_worker.py')


def command(kind, executable, samtools, source, stage, start, end, report, reference='chrSynthetic'):
    if kind != 'samtools_scan':
        return [str(executable), str(WORKER), kind, str(source), str(stage), reference,
                str(start), str(end), str(report)]
    return [str(samtools), 'view', '--no-PG', '-@', '0', '-b', '-F', '4', '-e',
            f'ncigar > 0 && refid == 0 && pos <= {end} && endpos > {start}',
            '-o', str(stage), str(source)]


def controls(base, executable, samtools):
    source = base/'edges.bam'; write_fixture(source)
    original = records(source)
    with pysam.AlignmentFile(source, 'rb') as bam: header = bam.header.to_dict()
    observations = []
    for kind in METHODS:
        for case, reference, start, end, expected in CASES:
            # B01-B12 all target the first reference. Numeric C predicates are
            # fixture-specific here; no general name-to-id API is implied.
            with pysam.AlignmentFile(source, 'rb') as bam:
                tid = bam.get_tid(reference)
            stage = base/'control.bam'; report = base/'phase.json'
            args = command(kind, executable, samtools, source, stage, start, end, report, reference)
            if kind == 'samtools_scan':
                args[args.index('-e')+1] = f'ncigar > 0 && refid == {tid} && pos <= {end} && endpos > {start}'
            result = subprocess.run(args, capture_output=True, timeout=30)
            if result.returncode: raise RuntimeError('component semantic worker failed')
            observed = records(stage)
            if (Counter(x.split('\t')[0] for x in observed) != Counter(expected)
                    or Counter(observed) != Counter(x for x in original if x.split('\t')[0] in expected)):
                raise RuntimeError('component full-field/multiplicity mismatch')
            with pysam.AlignmentFile(stage, 'rb') as bam:
                if bam.header.to_dict() != header: raise RuntimeError('component header mismatch')
            observations.append(dict(kind=kind, case=case, full_fields=True, header=True))
            stage.unlink(); report.unlink(missing_ok=True)
    # Explicitly reject auto-detected SAM/unknown references in Python paths.
    sam = base/'mislabeled.bam'
    sam.write_text('@HD\tVN:1.6\n@SQ\tSN:chrSynthetic\tLN:1000\n')
    for kind in METHODS[:2]:
        for case, path, reference in (('mislabeled-SAM', sam, 'chrSynthetic'),
                                      ('unknown-reference', source, 'absent')):
            stage = base/'denied.bam'; report = base/'phase.json'
            result = subprocess.run(command(kind, executable, samtools, path, stage, 0, 100,
                                            report, reference), capture_output=True, timeout=30)
            if result.returncode == 0 or stage.exists(): raise RuntimeError('component admission accepted')
            observations.append(dict(kind=kind, case=case, rejected_before_output=True))
    no_cigar = base/'no-cigar.bam'
    with pysam.AlignmentFile(source, 'rb') as bam:
        with pysam.AlignmentFile(no_cigar, 'wb', template=bam) as output:
            record = pysam.AlignedSegment(bam.header)
            record.query_name='mapped-no-cigar';record.flag=0;record.reference_id=0
            record.reference_start=10;record.query_sequence='ACGT';output.write(record)
    for kind in METHODS:
        stage=base/'empty.bam';report=base/'phase.json'
        result=subprocess.run(command(kind,executable,samtools,no_cigar,stage,0,100,report),
                              capture_output=True,timeout=30)
        if result.returncode or records(stage):raise RuntimeError('mapped-no-CIGAR control included')
        stage.unlink();report.unlink(missing_ok=True)
        observations.append(dict(kind=kind,case='mapped-no-CIGAR',excluded=True))
    return observations


class NoNetwork:
    data_path = '/unused'
    def reset(self): pass
    def snapshot(self): return dict(requests=0,gateway_response_body_bytes=0,http_observations=[])


def run(samtools, build_report, bundle, qualification, count, repetitions, warmups):
    hashes=source_hashes(); protocol=Path(__file__).resolve().parents[1]/'docs/benchmarks/bam-components.md'
    protocol_hash=hashlib.sha256(protocol.read_bytes()).hexdigest()
    build=json.loads(build_report.read_text())
    if (not build['successful'] or build['binary_sha256']!=hashlib.sha256(samtools.read_bytes()).hexdigest()
            or build['builder_sha256']!=hashes['tools/build_samtools.py']):
        raise ValueError('reference provenance mismatch')
    observations=[];rng=random.Random(20261129)
    with TemporaryDirectory(prefix='genewire-components-') as directory:
        base=Path(directory);executable,client=install_client(base,bundle,qualification)
        checked=controls(base,executable,samtools)
        source=base/'synthetic.bam';fixture(source,count)
        with pysam.AlignmentFile(source,'rb') as bam:header=bam.header.to_dict()
        span=count*10;start=span//4
        queries=[('one-percent',start,start+span//100),('half',start,start+span//2),
                 ('remaining',start,span),('full',0,span)]
        metadata=dict(source_records=count,source_bytes=source.stat().st_size,
                      bam_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
        for label,start,end in queries:
            expected=truth(source,start,end)
            for repeat in range(-warmups,repetitions):
                order=list(METHODS);rng.shuffle(order)
                for kind in order:
                    clientdir=base/'client';stage=clientdir/'candidate.bam';phase=base/'phase.json'
                    args=command(kind,executable,samtools,source,stage,start,end,phase)
                    item=trial(kind,clientdir,'http://127.0.0.1:1',start,end,expected,
                               NoNetwork(),type('Server',(),{'pid':os.getpid()})(),
                               command_override=args,staged_output=stage,expected_header=header,
                               sample_interval=.002)
                    timing=json.loads(phase.read_text()) if phase.exists() else None
                    phase.unlink(missing_ok=True)
                    observations.append(dict(query=label,interval=[start,end],repeat=repeat,
                                             warmup=repeat<0,order=order,internal_phases=timing,**item))
    summaries=[]
    metrics=('elapsed_ns','client_tree_cpu_seconds','sampled_client_tree_peak_rss_bytes')
    for label,_,_ in queries:
        rows=[x for x in observations if x['query']==label and not x['warmup']]
        for kind in METHODS:
            cell=sorted((x for x in rows if x['kind']==kind),key=lambda x:x['repeat'])
            summaries.append(dict(query=label,kind=kind,runs=len(cell),failures=sum(not x['ok'] for x in cell),
                                  metrics={m:metric_summary(cell,m) for m in metrics}))
        if all(x['ok'] for x in rows):
            baseline=sorted((x for x in rows if x['kind']=='python_loop'),key=lambda x:x['repeat'])
            for kind in METHODS[1:]:
                other=sorted((x for x in rows if x['kind']==kind),key=lambda x:x['repeat'])
                summaries.append(dict(query=label,candidate=kind,relative_to='python_loop',
                    candidate_over_python={m:comparison([x[m] for x in other],[x[m] for x in baseline]) for m in metrics}))
    if hashes!=source_hashes() or hashlib.sha256(protocol.read_bytes()).hexdigest()!=protocol_hash:
        raise RuntimeError('component source/protocol changed')
    return dict(successful=all(x['ok'] for x in observations),
        qualifying_component_matrix=count==1000000 and repetitions>=10 and warmups>=2,
        implementation_file_sha256=hashes,protocol_sha256=protocol_hash,qualified_client=client,
        standalone_build=build,platform=platform.platform(),python=platform.python_version(),
        fixture=metadata,seed=20261129,repetitions=repetitions,warmups=warmups,
        controls=checked,observations=observations,summaries=summaries,
        scope='local full-scan component diagnosis only; not product replacement or end-to-end advantage',
        limits='shared host/warm files; 2ms tree sampling; versions differ; C dispatch captures stderr internally; combined scan/filter/write cannot attribute isolated compression or physical I/O')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('samtools','build-report','qualified-bundle','qualification-report','report'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--records',type=int,default=1000000)
    parser.add_argument('--repetitions',type=int,default=10)
    parser.add_argument('--warmups',type=int,default=2)
    args=parser.parse_args()
    if not (1000<=args.records<=1000000 and 1<=args.repetitions<=30 and 0<=args.warmups<=5):
        parser.error('invalid bounded component matrix')
    report=run(args.samtools.resolve(),args.build_report,args.qualified_bundle,args.qualification_report,
               args.records,args.repetitions,args.warmups)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print('Component observations:',len(report['observations']),'successful:',report['successful'])
    raise SystemExit(0 if report['successful'] else 1)
