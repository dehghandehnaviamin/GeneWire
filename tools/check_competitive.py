"""Predeclared four-client BAM measurements with full output and process-tree gates."""
import argparse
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
import shutil
import stat
import venv
import zipfile

import psutil
import pysam
from _competitive_support import fixture, server, truth
from _evidence import source_hashes

KINDS = ('genewire', 'htslib_htsget', 'indexed_remote', 'full_copy')


def sample_storage(directory):
    logical=unique=0;seen=set()
    for path in directory.rglob('*'):
        try:info=path.lstat()
        except FileNotFoundError:continue
        if not stat.S_ISREG(info.st_mode):continue
        logical+=info.st_size
        identity=(info.st_dev,info.st_ino)
        if identity not in seen:unique+=info.st_size;seen.add(identity)
    return logical,unique


def poll_child_usage(process):
    pid,status,usage=os.wait4(process.pid,os.WNOHANG)
    if pid:
        process.returncode=os.waitstatus_to_exitcode(status)
        return usage
    return None


def kernel_rss_bytes(usage):
    # Linux reports KiB; Darwin reports bytes. This is a single-process
    # high-water statistic (including reaped-child accounting), not a tree sum.
    return int(usage.ru_maxrss)*(1 if sys.platform=='darwin' else 1024)


def metric_summary(rows,metric):
    values=[row[metric] for row in rows if row[metric] is not None]
    return dict(minimum=min(values) if values else None,
        median=statistics.median(values) if values else None,
        maximum=max(values) if values else None,unavailable=len(rows)-len(values))


class ClientRun:
    """One fresh client process run under the gateway meter, with tree sampling."""
    def __init__(self,command,directory,meter,server_process,timeout=120,sample_interval=.01,interruption=None):
        self.sample_interval=sample_interval
        if interruption is None: meter.reset()
        else: meter.reset(interruption)
        self.server_view=server_view=psutil.Process(server_process.pid)
        self.before_server=sum(server_view.cpu_times()[:2]);self.began=began=time.perf_counter_ns()
        environment={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV') and not k.upper().endswith('_PROXY')}
        environment.update(PYTHONNOUSERSITE='1',NO_PROXY='127.0.0.1,localhost')
        process=subprocess.Popen(command,cwd=directory,env=environment,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
        view=psutil.Process(process.pid);rss=storage=unique_storage=samples=0
        memory_observations=file_observations=memory_denials=0;timed_out=False;known={}
        usage=None
        while True:
            usage=poll_child_usage(process)
            if usage is not None:break
            try:
                members=[view,*view.children(recursive=True)]
                resident=0
                for member in members:
                    try:
                        resident+=member.memory_info().rss;memory_observations+=1
                        known[member.pid]=(member,member.create_time())
                    except psutil.NoSuchProcess:pass
                    except psutil.AccessDenied:memory_denials+=1
                rss=max(rss,resident);samples+=1
                logical,unique=sample_storage(directory)
                file_observations+=1
                storage=max(storage,logical);unique_storage=max(unique_storage,unique)
            except (psutil.NoSuchProcess,FileNotFoundError):pass
            if (time.perf_counter_ns()-began)/1e9>timeout:
                timed_out=True
                for member,created in list(known.values())[::-1]:
                    try:
                        if member.create_time()==created: member.kill()
                    except (psutil.NoSuchProcess,psutil.AccessDenied):pass
                process.kill();break
            time.sleep(sample_interval)
        self.stdout,self.stderr=process.communicate(timeout=10)
        self.process=process;self.usage=usage;self.rss=rss;self.storage=storage;self.unique_storage=unique_storage
        self.samples=samples;self.memory_observations=memory_observations;self.file_observations=file_observations
        self.memory_denials=memory_denials;self.timed_out=timed_out

    @property
    def measured_rss(self):
        return self.rss if self.memory_observations and self.rss>0 and self.memory_denials==0 else None

    @property
    def measurement_complete(self):
        return self.usage is not None and self.measured_rss is not None and self.file_observations>0

    def primary(self,elapsed):
        usage=self.usage;kernel_peak=kernel_rss_bytes(usage) if usage is not None else None
        return dict(exit_code=self.process.returncode,timed_out=self.timed_out,
                elapsed_ns=elapsed,client_tree_cpu_seconds=usage.ru_utime+usage.ru_stime if usage is not None else None,
                sampled_client_tree_peak_rss_bytes=self.measured_rss,
                sampled_peak_logical_storage_bytes=self.storage if self.file_observations else None,
                sampled_peak_unique_file_payload_bytes=self.unique_storage if self.file_observations else None,
                kernel_child_max_rss_bytes=kernel_peak,
                rss_diagnostic_max_bytes=max(self.rss,kernel_peak or 0))

    def sampling(self):
        return dict(sample_interval_seconds=self.sample_interval,
                rss_samples=self.samples,rss_memory_observations=self.memory_observations,file_observations=self.file_observations,
                rss_access_denials=self.memory_denials,
                server_cpu_seconds=max(0,sum(self.server_view.cpu_times()[:2])-self.before_server))


def trial(kind, directory, origin, start, end, expected, meter, server_process, timeout=120, client_python=None,
          command_override=None,staged_output=None,expected_header=None,sample_interval=.01,interruption=None,
          record_start=False):
    directory.mkdir(mode=0o700); target=directory/'output.bam'
    args=dict(destination=str(target),reference='chrSynthetic',start=start,end=end,
              data_url=origin+meter.data_path,
              ticket_url=origin+f'/reads/synthetic?format=BAM&referenceName=chrSynthetic&start={start}&end={end}')
    path=directory/'config.json'
    if kind=='genewire':
        args=dict(version=1,service=origin+'/reads/',destinations={origin:{'addresses':['127.0.0.1']}},
                  object_id='synthetic',reference='chrSynthetic',start=start,end=end,
                  destination=str(target),loopback_http_for_tests=True,timeout_s=60)
    path.write_text(json.dumps(args));path.chmod(0o600)
    executable=str(client_python or sys.executable)
    command=command_override or ([executable,'-m','genewire','fetch','--config',str(path)] if kind=='genewire' else
             [executable,str(Path(__file__).with_name('_competitive_worker.py')),kind,str(path)])
    run=ClientRun(command,directory,meter,server_process,timeout,sample_interval,interruption)
    process=run.process;stdout=run.stdout
    if command_override is not None:
        report={'ok':False,'error':'StandaloneFailed'}
        if process.returncode==0 and staged_output is not None:
            try:
                os.link(staged_output,target,follow_symlinks=False)
                staged_output.unlink()
                report={'ok':True}
            except OSError:pass
    else:
        try: report=json.loads(stdout)
        except (ValueError,UnicodeError):report={'ok':False,'error':'InvalidWorkerReport'}
    elapsed=time.perf_counter_ns()-run.began
    observed,header_matched=output_truth(target,expected_header)
    output_correct=(process.returncode==0 and report.get('ok') is True and observed==expected
                    and (expected_header is None or header_matched is True) and not run.timed_out)
    valid=output_correct and run.measurement_complete
    result=dict(kind=kind,ok=valid,output_correct=output_correct,measurement_complete=run.measurement_complete,
                **run.primary(elapsed),header_matched=header_matched,**run.sampling(),
                expected_records=expected[0],observed_records=observed[0] if observed else None,
                expected_record_sha256=expected[1],observed_record_sha256=observed[1] if observed else None,
                **meter.snapshot())
    if record_start:result['started_perf_counter_ns']=run.began
    # Preserve every error, but never dump raw URLs/config/worker diagnostics.
    if not valid:result['error']='MeasurementUnavailable' if output_correct else report.get('error','OutputMismatch')
    for p in directory.iterdir():p.unlink()
    directory.rmdir()
    return result


def output_truth(target,expected_header=None):
    """Full-record truth and header equality of an output, outside any timed interval."""
    observed=None;header_matched=None
    try:
        if target.exists():
            observed=truth(target)
            if expected_header is not None:
                with pysam.AlignmentFile(target,'rb') as decoded:
                    header_matched=decoded.header.to_dict()==expected_header
    except (OSError,ValueError,EOFError):header_matched=False
    return observed,header_matched


def comparison(gene, baseline, seed=20261128):
    if len(gene)!=len(baseline) or any(a is None or b is None or b<=0 for a,b in zip(gene,baseline)):
        return None
    ratios=[a/b for a,b in zip(gene,baseline) if b>0]
    if len(ratios)!=len(gene) or not ratios:return None
    rng=random.Random(seed)
    draws=sorted(statistics.median(rng.choices(ratios,k=len(ratios))) for _ in range(2000))
    ratio=statistics.median(ratios);low,high=draws[49],draws[1949]
    return dict(paired_median_ratio=ratio,descriptive_bootstrap_95_interval=[low,high],
                observation=('lower' if ratio<=.8 and high<1 else 'higher' if ratio>=1.25 and low>1 else 'no_clear_difference'))


def install_client(base,bundle,qualification):
    report=json.loads(qualification.read_text())
    for item in report['artifacts']:
        if Path(item['name']).name!=item['name'] or hashlib.sha256((bundle/item['name']).read_bytes()).hexdigest()!=item['sha256']:
            raise RuntimeError('qualified artifact hash mismatch')
    if not report['successful']:raise RuntimeError('unqualified package')
    wheel=next(bundle.glob('*.whl'));environment=base/'environment'
    venv.EnvBuilder(with_pip=False).create(environment);python=environment/'bin/python'
    clean={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV')}
    clean['PYTHONNOUSERSITE']='1'
    for args in (['--no-index','--no-deps',str(wheel)],['--require-hashes','-r',str(bundle/'analysis-requirements.txt')]):
        subprocess.run([shutil.which('uv'),'pip','install','--python',str(python),*args],env=clean,
                       check=True,capture_output=True,timeout=180)
    code="""import genewire,genewire._native,importlib.metadata,json,hashlib,sys,pysam,pysam.config
from pathlib import Path
root=Path(genewire.__file__).parent
assert root.is_relative_to(Path(sys.prefix))
print(json.dumps({'version':importlib.metadata.version('genewire'),'files':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.suffix in ('.py','.so')},'analysis_build':{'pysam':pysam.__version__,'htslib':pysam.__samtools_version__,'features':{k:v for k,v in vars(pysam.config).items() if k.isupper()}}}))
"""
    installed=json.loads(subprocess.check_output([str(python),'-c',code],cwd=base,env=clean))
    with zipfile.ZipFile(wheel) as archive:
        for name,digest in installed['files'].items():
            if hashlib.sha256(archive.read('genewire/'+name)).hexdigest()!=digest:
                raise RuntimeError('installed artifact differs from qualified wheel')
    return python,dict(installed=installed,package_qualification_sha256=hashlib.sha256(qualification.read_bytes()).hexdigest(),
                       qualification_inputs=report['implementation_file_sha256'],artifacts=report['artifacts'])


def run(binary,counts,repetitions,warmups,profiles,bundle=None,qualification=None):
    hashes=source_hashes();observations=[];sources=[];rng=random.Random(20261128)
    with TemporaryDirectory(prefix='genewire-competitive-') as temporary:
        base=Path(temporary)
        executable,client=(install_client(base,bundle,qualification) if bundle is not None else (Path(sys.executable),{'kind':'development environment; not a qualified-artifact comparison'}))
        for count in counts:
            root=base/str(count);(root/'data').mkdir(parents=True)
            bam=root/'data/synthetic.bam';fixture(bam,count)
            start=count*10//4;end=start+(count*10//100 if count<=100000 else count*10//2)
            expected=truth(bam,start,end)
            sources.append(dict(records=count,source_bytes=bam.stat().st_size,
                                bam_sha256=hashlib.sha256(bam.read_bytes()).hexdigest(),
                                bai_sha256=hashlib.sha256(Path(str(bam)+'.bai').read_bytes()).hexdigest(),
                                interval=[start,end],expected_records=expected[0],record_sha256=expected[1]))
            for profile in profiles:
                with server(binary,root,profile) as (origin,meter,process):
                    for repeat in range(-warmups,repetitions):
                        order=list(KINDS);rng.shuffle(order)
                        for kind in order:
                            item=trial(kind,root/'client',origin,start,end,expected,meter,process,client_python=executable)
                            observations.append(dict(source_records=count,profile=profile,repeat=repeat,
                                                     warmup=repeat<0,order=order,**item))
    measured=[x for x in observations if not x['warmup']];summaries=[]
    metrics=('elapsed_ns','client_tree_cpu_seconds','sampled_client_tree_peak_rss_bytes',
             'sampled_peak_logical_storage_bytes','gateway_response_body_bytes','requests')
    for count in counts:
        for profile in profiles:
            cell=[x for x in measured if x['source_records']==count and x['profile']==profile]
            for kind in KINDS:
                rows=sorted((x for x in cell if x['kind']==kind),key=lambda x:x['repeat'])
                summaries.append(dict(source_records=count,profile=profile,kind=kind,runs=len(rows),
                    failures=sum(not x['ok'] for x in rows),metrics={m:metric_summary(rows,m) for m in metrics}))
            if all(x['ok'] for x in cell):
                gene=sorted((x for x in cell if x['kind']=='genewire'),key=lambda x:x['repeat'])
                for kind in KINDS[1:]:
                    other=sorted((x for x in cell if x['kind']==kind),key=lambda x:x['repeat'])
                    summaries.append(dict(source_records=count,profile=profile,relative_to=kind,
                        paired_descriptive_comparisons={m:comparison([x[m] for x in gene],[x[m] for x in other]) for m in metrics}))
    if source_hashes()!=hashes:raise RuntimeError('source changed during measurement')
    return dict(successful=all(x['ok'] for x in observations),
        qualifying_matrix=bundle is not None and counts==[100000,1000000] and repetitions>=10 and warmups>=2 and profiles==['fast','paced'],
        qualified_client=client,
        implementation_file_sha256=hashes,platform=platform.platform(),python=platform.python_version(),
        logical_cpus=os.cpu_count(),pysam=pysam.__version__,htslib=pysam.__samtools_version__,psutil=psutil.__version__,
        server_source_revision='2a91e661e6a287e3adf30e65c26a8f47697f3548',
        server_version=subprocess.check_output([str(binary),'--version'],text=True).strip(),
        server_binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        repetitions=repetitions,warmups=warmups,seed=20261128,sources=sources,observations=observations,summaries=summaries,
        method='four real client paths; real pinned htsget-rs behind a metered loopback gateway; one decoder thread/default BAM compression/atomic no-overwrite output; fresh client process/private cwd/local index cache and randomized order each trial; warm filesystem caches only',
        profiles={'fast':'no intentional delay','paced':'25ms application delay per request; 16MiB/s pacing per data response, not a measured WAN link or global bandwidth cap'},
        accounting='10ms sampled simultaneous RSS sum for client and descendants; child CPU from reaped-process rusage; server CPU separate; gateway offered response-body bytes exclude HTTP/TLS/TCP headers; sampled logical storage is not physical I/O',
        comparison_policy='predeclared 20% paired median effect and descriptive bootstrap interval excluding 1; all cells and failures retained; no inferential population significance or tail-latency claim',
        limits='original synthetic BAM and loopback/warm-cache shared host only; no real-cohort, cold-cache, WAN, generic language superiority or durable-recovery speed ranking; sampled RSS may miss short peaks; first-record latency is not exposed by the atomic-file product')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--records',type=int,nargs='+',default=[100000,1000000])
    parser.add_argument('--repetitions',type=int,default=10);parser.add_argument('--warmups',type=int,default=2)
    parser.add_argument('--profiles',nargs='+',choices=['fast','paced'],default=['fast','paced'])
    parser.add_argument('--qualified-bundle',type=Path);parser.add_argument('--qualification-report',type=Path)
    args=parser.parse_args()
    if (args.qualified_bundle is None)!=(args.qualification_report is None):parser.error('bundle and qualification report are required together')
    if not 1<=args.repetitions<=30 or not 0<=args.warmups<=5 or any(not 1000<=n<=1000000 for n in args.records):parser.error('invalid bounded matrix')
    report=run(args.server.resolve(),args.records,args.repetitions,args.warmups,args.profiles,
               args.qualified_bundle.resolve() if args.qualified_bundle else None,
               args.qualification_report.resolve() if args.qualification_report else None)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(f"Comparative BAM matrix: {len(report['observations'])} observations; successful={report['successful']}; qualifying={report['qualifying_matrix']}")
    raise SystemExit(0 if report['successful'] else 1)
