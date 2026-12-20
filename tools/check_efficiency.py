"""Six real client paths against a frozen qualified BAM artifact and current samtools."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import random
from tempfile import TemporaryDirectory

import pysam

from _competitive_support import fixture,server,truth
from _evidence import source_hashes
from check_competitive import KINDS,comparison,install_client,metric_summary,trial

CLIENTS=(*KINDS,'samtools_indexed_remote','samtools_htsget')


def verify_standalone_build(samtools,build_report,hashes):
    """Admit only the pinned standalone samtools 1.25 built by tools/build_samtools.py."""
    build=json.loads(build_report.read_text())
    if (not build['successful'] or build['samtools']!='1.25' or build['htslib']!='1.25'
            or not build['http_enabled'] or not build['libdeflate_enabled']
            or hashlib.sha256(samtools.read_bytes()).hexdigest()!=build['binary_sha256']
            or build['builder_sha256']!=hashes['tools/build_samtools.py']):
        raise ValueError('standalone build provenance mismatch')
    return build


def standalone_command(kind,samtools,data_url,ticket_url,start,end,stage):
    """Standalone samtools indexed-remote or htsget command writing a private stage."""
    command=[str(samtools),'view','--no-PG','-@','0','-b','-F','4','-o',str(stage)]
    if kind=='samtools_indexed_remote':
        return command+['-X',data_url,data_url+'.bai',f'chrSynthetic:{start+1}-{end}']
    if kind=='samtools_htsget':
        expression=f'ncigar > 0 && refid == 0 && pos <= {end} && endpos > {start}'
        return command+['-e',expression,ticket_url]
    raise ValueError('unknown standalone client')


def run(binary,samtools,build_report,bundle,qualification,counts,repetitions,warmups,profiles,role='frozen'):
    hashes=source_hashes()
    documentation=Path(__file__).resolve().parents[1]/'docs/benchmarks'
    protocol=documentation/'bam-efficiency-v2.md';base_protocol=documentation/'bam-efficiency.md'
    amendment=documentation/'bam-efficiency-candidate.md' if role=='candidate' else None
    amendment_sha256=hashlib.sha256(amendment.read_bytes()).hexdigest() if amendment else None
    protocol_sha256=hashlib.sha256(protocol.read_bytes()).hexdigest()
    base_protocol_sha256=hashlib.sha256(base_protocol.read_bytes()).hexdigest()
    build=verify_standalone_build(samtools,build_report,hashes)
    observations=[];sources=[];rng=random.Random(20261129)
    with TemporaryDirectory(prefix='genewire-efficiency-') as temporary:
        base=Path(temporary);executable,client=install_client(base,bundle,qualification)
        for count in counts:
            root=base/str(count);(root/'data').mkdir(parents=True)
            source=root/'data/synthetic.bam';fixture(source,count)
            start=count*10//4;end=start+(count*10//100 if count<=100000 else count*10//2)
            expected=truth(source,start,end)
            with pysam.AlignmentFile(source,'rb') as original:header=original.header.to_dict()
            sources.append(dict(records=count,source_bytes=source.stat().st_size,
                bam_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                bai_sha256=hashlib.sha256(Path(str(source)+'.bai').read_bytes()).hexdigest(),
                interval=[start,end],expected_records=expected[0],record_sha256=expected[1]))
            for profile in profiles:
                with server(binary,root,profile) as (origin,meter,process):
                    for repeat in range(-warmups,repetitions):
                        order=list(CLIENTS);rng.shuffle(order)
                        for kind in order:
                            directory=root/'client';command=stage=None
                            if kind.startswith('samtools_'):
                                stage=directory/'standalone.partial'
                                command=standalone_command(kind,samtools,origin+meter.data_path,
                                    origin+f'/reads/synthetic?format=BAM&referenceName=chrSynthetic&start={start}&end={end}',
                                    start,end,stage)
                            item=trial(kind,directory,origin,start,end,expected,meter,process,
                                client_python=executable,command_override=command,staged_output=stage,
                                expected_header=header,sample_interval=.002)
                            observations.append(dict(source_records=count,profile=profile,repeat=repeat,
                                warmup=repeat<0,order=order,**item))
    measured=[x for x in observations if not x['warmup']];summaries=[]
    metrics=('elapsed_ns','client_tree_cpu_seconds','sampled_client_tree_peak_rss_bytes',
             'kernel_child_max_rss_bytes','rss_diagnostic_max_bytes',
             'sampled_peak_logical_storage_bytes','sampled_peak_unique_file_payload_bytes',
             'gateway_response_body_bytes','requests')
    for count in counts:
        for profile in profiles:
            cell=[x for x in measured if x['source_records']==count and x['profile']==profile]
            for kind in CLIENTS:
                rows=sorted((x for x in cell if x['kind']==kind),key=lambda x:x['repeat'])
                summaries.append(dict(source_records=count,profile=profile,kind=kind,runs=len(rows),
                    failures=sum(not x['ok'] for x in rows),metrics={m:metric_summary(rows,m) for m in metrics}))
            if all(x['ok'] for x in cell):
                gene=sorted((x for x in cell if x['kind']=='genewire'),key=lambda x:x['repeat'])
                for kind in CLIENTS[1:]:
                    other=sorted((x for x in cell if x['kind']==kind),key=lambda x:x['repeat'])
                    summaries.append(dict(source_records=count,profile=profile,relative_to=kind,
                        paired_descriptive_comparisons={m:comparison([x[m] for x in gene],[x[m] for x in other])
                            for m in metrics if m not in ('kernel_child_max_rss_bytes','rss_diagnostic_max_bytes')}))
    if (source_hashes()!=hashes or hashlib.sha256(protocol.read_bytes()).hexdigest()!=protocol_sha256
            or hashlib.sha256(base_protocol.read_bytes()).hexdigest()!=base_protocol_sha256
            or (amendment and hashlib.sha256(amendment.read_bytes()).hexdigest()!=amendment_sha256)):
        raise RuntimeError('measurement source/protocol changed')
    return dict(successful=all(x['ok'] for x in observations),
        qualifying_matrix=counts==[100000,1000000] and repetitions>=10 and warmups>=2 and profiles==['fast','paced'],
        measurement_file_sha256=hashes,protocol_sha256=protocol_sha256,base_protocol_sha256=base_protocol_sha256,
        client_role=role,candidate_amendment_sha256=amendment_sha256,
        qualified_client=client,standalone_build=build,
        standalone_build_report_sha256=hashlib.sha256(build_report.read_bytes()).hexdigest(),
        server_binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        server_source_revision='2a91e661e6a287e3adf30e65c26a8f47697f3548',
        platform=platform.platform(),python=platform.python_version(),pysam=pysam.__version__,
        counts=counts,profiles=profiles,repetitions=repetitions,warmups=warmups,seed=20261129,
        sources=sources,observations=observations,summaries=summaries,
        method='six actual fresh-process clients, interleaved randomized order; '+('exact source-derived candidate wheel qualified in the same job' if role=='candidate' else 'frozen exact qualified wheel')+'; real pinned htsget-rs via existing fast/paced gateway; standalone samtools/HTSlib 1.25 with HTTP and libdeflate',
        atomic_output='standalone writes a fresh private stage; common orchestrator links without overwrite and unlinks stage after successful exit, within elapsed timing; orchestrator CPU/RSS excluded; no recovery/fsync equivalence claim',
        accounting='2ms sampled simultaneous client-tree RSS; child-specific wait4 CPU and kernel max RSS separately; kernel max and diagnostic maximum are not post-exec/concurrent tree totals or bounds; unique file payload deduplicates device/inode, not physical allocation/I/O; server/gateway excluded; fixtures outside client cwd; full-record/header truth outside timing',
        comparison_policy='predeclared 20% paired median descriptive effect and bootstrap interval excluding 1; all cells/failures retained; no population significance, tail-latency or general superiority claim',
        limits='synthetic BAM, warm local filesystem and shared loopback host; sampled tree RSS remains a lower bound; kernel/combined statistics are diagnostics only, not ranked, can reflect inherited launch mappings and are not post-exec/tree totals; gateway paced mode is 25ms per request and 16MiB/s per response, not WAN/global rate cap; no durable-recovery ranking; first-record latency unexposed')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('server','samtools','build-report','qualified-bundle','qualification-report','report'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--records',type=int,nargs='+',default=[100000,1000000])
    parser.add_argument('--repetitions',type=int,default=10);parser.add_argument('--warmups',type=int,default=2)
    parser.add_argument('--profiles',nargs='+',choices=['fast','paced'],default=['fast','paced'])
    parser.add_argument('--role',choices=['frozen','candidate'],default='frozen')
    args=parser.parse_args()
    if (not 1<=args.repetitions<=30 or not 0<=args.warmups<=5
            or any(not 1000<=n<=1000000 for n in args.records) or len(set(args.records))!=len(args.records)
            or len(set(args.profiles))!=len(args.profiles)):
        parser.error('invalid bounded matrix')
    report=run(args.server.resolve(),args.samtools.resolve(),args.build_report,args.qualified_bundle,
        args.qualification_report,args.records,args.repetitions,args.warmups,args.profiles,args.role)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(f"Six-client efficiency matrix: {len(report['observations'])} observations; successful={report['successful']}; qualifying={report['qualifying_matrix']}")
    raise SystemExit(0 if report['successful'] else 1)
