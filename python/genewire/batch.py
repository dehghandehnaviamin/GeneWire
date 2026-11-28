"""Bounded independent recoverable BAM jobs, with complete preflight."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
import json
from pathlib import Path
import threading

from . import Cancellation, GeneWireError
from . import recovery as store


@dataclass(frozen=True)
class BatchPlan:
    jobs: tuple
    max_parallel: int
    input_paths: tuple = ()


def _preflight(plan):
    from .cli import ConfigError, Job, _client_for
    if (not isinstance(plan, BatchPlan) or type(plan.jobs) is not tuple
            or not 1 <= len(plan.jobs) <= 64 or type(plan.max_parallel) is not int
            or not 1 <= plan.max_parallel <= 4):
        raise ConfigError('batch_plan')
    reserved = []
    for job in plan.jobs:
        if not isinstance(job, Job):
            raise ConfigError('batch_job')
        destination, workspace = store._job_paths(job.destination, job.workspace)
        reserved.extend((destination, workspace))
        if getattr(job, 'manifest', None) is not None:
            reserved.append(workspace.with_name(workspace.name + '.source'))
    def overlap(a, b):
        return a == b or a in b.parents or b in a.parents
    if any(overlap(a, b) for i, a in enumerate(reserved) for b in reserved[i+1:]):
        raise ConfigError('batch_path_collision')
    if any(overlap(a, b) for a in reserved for b in plan.input_paths):
        raise ConfigError('batch_input_collision')
    # Construction validates policy and credentials without fetching or making
    # workspaces. Close each client before admitting another, even in preflight.
    for job in plan.jobs:
        client = _client_for(job)
        try:
            store._request_token(client, job.object_id, job.reference, job.start,
                                 job.end, job.expected_sha256, job.max_source_bytes,
                                 job.max_output_bytes, None)
        finally:
            client.close()


def load_plan(path):
    from .cli import ConfigError, _read, _client_for, load_job
    try:
        plan_path=Path(path).absolute()
        parent=plan_path.parent.resolve(strict=True)
        data=json.loads(_read(plan_path,65536,private=True),object_pairs_hook=store._unique_pairs)
        if (type(data) is not dict or set(data)-{'version','jobs','max_parallel'}
                or not {'version','jobs'}<=data.keys() or type(data['version']) is not int
                or data['version']!=1 or type(data['jobs']) is not list or not 1<=len(data['jobs'])<=64):
            raise ConfigError('batch_plan')
        maximum=data.get('max_parallel',2)
        if type(maximum) is not int or not 1<=maximum<=4:raise ConfigError('batch_parallelism')
        files=[];jobs=[]
        for value in data['jobs']:
            if not store._valid_text(value):raise ConfigError('batch_jobs')
            config=Path(value)
            if not config.is_absolute():config=parent/config
            config=config.parent.resolve(strict=True)/config.name
            files.append(config)
            job=load_job(config,'recover');jobs.append(job)
            if getattr(job,'manifest',None) is not None:
                files.append(job.manifest_path)
        plan=BatchPlan(tuple(jobs),maximum,tuple([parent/plan_path.name,*files]))
        _preflight(plan)
        return plan
    except ConfigError:raise
    except (OSError,ValueError,TypeError,UnicodeError,RecursionError,GeneWireError):
        raise ConfigError('batch_plan') from None


def run_batch(plan, *, cancellation=None):
    from .cli import ConfigError, _category, execute
    token=cancellation if cancellation is not None else Cancellation()
    if not isinstance(plan,BatchPlan) or not isinstance(token,Cancellation):
        raise GeneWireError('InvalidQuery')
    _preflight(plan)
    results=[None]*len(plan.jobs);active=peak=started=0;mutex=threading.Lock()
    def perform(index):
        nonlocal active,peak,started
        with mutex:
            active+=1;peak=max(peak,active);started+=1
        try:
            try:
                result,_=execute('recover',plan.jobs[index],token)
            except ConfigError:
                result={'operation':'recover','ok':False,'error':'InvalidConfig'}
            except GeneWireError as failure:
                result={'operation':'recover','ok':False,'error':_category(failure)}
            except OSError:
                result={'operation':'recover','ok':False,'error':'StorageFailure'}
            except Exception:
                result={'operation':'recover','ok':False,'error':'InternalFailure'}
            return dict(index=index,**result)
        finally:
            with mutex:active-=1
    next_index=0;pending={}
    with ThreadPoolExecutor(max_workers=plan.max_parallel,thread_name_prefix='genewire-batch') as pool:
        while next_index<len(plan.jobs) or pending:
            while next_index<len(plan.jobs) and len(pending)<plan.max_parallel:
                index=next_index
                try:
                    future=token._commit(lambda:pool.submit(perform,index))
                except GeneWireError:break
                pending[future]=index;next_index+=1
            if not pending:break
            done,_=wait(pending,return_when=FIRST_COMPLETED)
            for future in done:
                index=pending.pop(future);results[index]=future.result()
    for index,result in enumerate(results):
        if result is None:
            results[index]=dict(index=index,operation='recover',ok=False,
                                report={'state':'NotStarted','error':'Cancelled','cleanup_complete':True})
    complete=all(result['ok'] for result in results)
    cleanup=all(result.get('report',{}).get('cleanup_complete',False)
                and not result.get('client_cleanup_error') for result in results)
    error=None if complete else 'Cancelled' if token.is_cancelled else 'BatchIncomplete'
    return dict(operation='batch',ok=complete,report=dict(state='BatchComplete' if complete else 'Cancelled' if token.is_cancelled else 'BatchIncomplete',
        error=error,jobs=results,started_jobs=started,peak_active_jobs=peak,
        cleanup_complete=cleanup)),0 if complete else 1
