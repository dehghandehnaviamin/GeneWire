"""Independent-job batch preflight, real recovery, failure and cancellation."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import pysam
from genewire import Cancellation, cli
from genewire.batch import BatchPlan, load_plan, run_batch
from test_cli import config
from test_python_stream import service, write_bam


def plan(root, origin, data, count=3, parallel=2, changes=None):
    files=[]
    for index in range(count):
        extra=(changes or {}).get(index,{})
        file=config(root,origin,data,destination=f'out-{index}.bam',workspace=f'job-{index}',**extra)
        target=root/f'config-{index}.json';file.rename(target);files.append(target.name)
    path=root/'plan.json';path.write_text(json.dumps(dict(version=1,jobs=files,max_parallel=parallel)));path.chmod(0o600)
    return path


def invoke(path):
    result=subprocess.run([sys.executable,'-m','genewire','batch','--plan',str(path)],capture_output=True,timeout=40)
    return result,json.loads(result.stdout)


class BatchTests(unittest.TestCase):
    def observe(self, **value):
        self.__dict__.setdefault('batch_observations', []).append(value)

    def test_synthetic_complete_analysis_and_partial_batch_refusal(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            process=subprocess.run([sys.executable,'-m','genewire','batch-demo','--directory',str(root/'demo')],capture_output=True,timeout=170)
            self.assertEqual(process.returncode,0,process.stdout+process.stderr)
            report=json.loads(process.stdout)['report'];self.assertTrue(report['complete_analysis'])
            self.assertEqual([r['records'] for r in report['jobs']],[3,1])
            analysis=json.loads((root/'demo/analysis.json').read_text());self.assertTrue(analysis['complete'])
            self.assertEqual((root/'demo/analysis.json').stat().st_mode&0o777,0o600)
            from genewire._demo import _batch_example
            failed=root/'failed';failed.mkdir(mode=0o700)
            with patch('genewire._demo.subprocess.run',return_value=subprocess.CompletedProcess([],1,b'{"ok":false}',b'')):
                with self.assertRaises(RuntimeError):_batch_example(failed,{},[])
            self.assertFalse((failed/'analysis.json').exists())
            self.observe(point='CompleteAnalysis', intended_counts=[3,1], incomplete_refused=True)

    def test_real_batch_order_truth_and_network_free_retry(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';write_bam(source);data=source.read_bytes()
            with service(data) as (origin,seen,_):
                path=plan(root,origin,data)
                process,result=invoke(path)
                self.assertEqual(process.returncode,0,process.stderr);self.assertTrue(result['ok'])
                self.assertEqual([r['index'] for r in result['report']['jobs']],[0,1,2])
                self.assertLessEqual(result['report']['peak_active_jobs'],2)
                self.assertTrue(result['report']['cleanup_complete'])
                inodes=[]
                for i in range(3):
                    output=root/f'out-{i}.bam';inodes.append(output.stat().st_ino)
                    with pysam.AlignmentFile(output,'rb') as bam:self.assertEqual(sorted(r.query_name for r in bam),['B','C','D'])
                count=len(seen);process,result=invoke(path)
                self.assertEqual(process.returncode,0,process.stderr);self.assertEqual(len(seen),count)
                self.assertEqual([p.stat().st_ino for p in (root/f'out-{i}.bam' for i in range(3))],inodes)
                for text in (origin,str(root),'chrSynthetic'):self.assertNotIn(text,process.stdout.decode())
                self.observe(point='IndependentRecovery', jobs=3, requests_on_retry=0, output_inodes_preserved=True)

    def test_bad_later_config_or_credentials_prevent_all_effects(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory)
            for change in (dict(end=99),dict(control_token_env='GENEWIRE_BATCH_MISSING'),dict(service='bad')):
                with self.subTest(change=change):
                    path=plan(root,origin,b'ABCD',changes={2:change})
                    with patch.dict(os.environ,{},clear=True):
                        process,result=invoke(path)
                    self.assertEqual(process.returncode,2,process.stderr);self.assertEqual(result['error'],'InvalidConfig')
                    self.assertEqual(seen,[]);self.assertFalse(any(root.glob('job-[0-9]')))
            self.observe(point='AllConfigPreflight', bad_later_configs=3, network_requests=0)

    def test_collisions_aliases_ancestors_and_input_files_fail_preflight(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory);alias=root/'alias';alias.symlink_to(root,target_is_directory=True)
            variants=[dict(destination='out-0.bam'),dict(workspace='job-0'),
                      dict(destination='alias/out-0.bam'),dict(destination='config-0.json'),
                      dict(workspace='plan.json')]
            for change in variants:
                path=plan(root,origin,b'ABCD')
                file=root/'config-2.json';value=json.loads(file.read_text());value.update(change);file.write_text(json.dumps(value))
                with self.subTest(change=change),self.assertRaises(cli.ConfigError):load_plan(path)
            # Existing nested parent makes an ancestor collision valid to resolve.
            (root/'job-0').mkdir(mode=0o700)
            path=plan(root,origin,b'ABCD');file=root/'config-2.json';value=json.loads(file.read_text())
            value.update(destination='job-0/nested.bam',workspace='job-0/nested.job');file.write_text(json.dumps(value))
            with self.assertRaises(cli.ConfigError):load_plan(path)
            self.assertEqual(seen,[]);self.assertEqual(list((root/'job-0').iterdir()),[])
            self.observe(point='PathPreflight', collision_cases=6, network_requests=0)

    def test_plan_schema_private_bounds_and_duplicates(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory)
            for value in ({'version':True,'jobs':[]},{'version':1,'jobs':[]},
                          {'version':1,'jobs':['config-0.json']*65},
                          {'version':1,'jobs':['config-0.json'],'max_parallel':True},
                          {'version':1,'jobs':['config-0.json'],'max_parallel':5},
                          {'version':1,'jobs':['config-0.json'],'unknown':'private'},):
                path=plan(root,origin,b'ABCD');path.write_text(json.dumps(value))
                with self.assertRaises(cli.ConfigError):load_plan(path)
            for fault in ('duplicate','large','mode','symlink','hardlink','fifo'):
                path=plan(root,origin,b'ABCD')
                if fault=='duplicate':path.write_text('{"version":1,"version":1,"jobs":[]}')
                elif fault=='large':path.write_text(' '*65537)
                elif fault=='mode':path.chmod(0o644)
                elif fault=='symlink':path.rename(root/'keep');path.symlink_to(root/'keep')
                elif fault=='hardlink':os.link(path,root/'keep')
                else:path.unlink();os.mkfifo(path,0o600)
                with self.subTest(fault=fault),self.assertRaises(cli.ConfigError):load_plan(path)
                path.unlink()
                if (root/'keep').exists():(root/'keep').unlink()
            self.assertEqual(seen,[])

    def test_one_failure_preserves_independent_success_and_retry(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';write_bam(source);data=source.read_bytes()
            with service(data) as (origin,seen,_):
                path=plan(root,origin,data,changes={1:dict(expected_sha256='0'*64)})
                process,result=invoke(path);self.assertEqual(process.returncode,1,process.stderr)
                self.assertEqual([r['ok'] for r in result['report']['jobs']],[True,False,True])
                self.assertEqual(result['report']['jobs'][1]['report']['error'],'IntegrityFailed')
                self.assertFalse((root/'out-1.bam').exists())
                before={p.name:p.stat().st_ino for p in root.glob('out-*.bam')}
                process,result=invoke(path);self.assertEqual(process.returncode,1,process.stderr)
                self.assertEqual({p.name:p.stat().st_ino for p in root.glob('out-*.bam')},before)
                self.observe(point='FailureIsolation', successful_jobs_preserved=2, failing_jobs=1)

    def test_pre_cancelled_and_manual_invalid_plan_do_not_start(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory);parsed=load_plan(plan(root,origin,b'ABCD'))
            token=Cancellation();token.cancel();result,code=run_batch(parsed,cancellation=token)
            self.assertEqual(code,1);self.assertEqual(result['report']['started_jobs'],0)
            self.assertTrue(all(r['report']['state']=='NotStarted' for r in result['report']['jobs']))
            self.assertTrue(result['report']['cleanup_complete']);self.assertEqual(seen,[])
            with self.assertRaises(cli.ConfigError):run_batch(replace(parsed,max_parallel=True))
            with self.assertRaises(cli.ConfigError):run_batch(BatchPlan((object(),),1))

    def test_concurrency_bound_and_no_new_admission_after_cancel(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory);parsed=load_plan(plan(root,origin,b'ABCD',count=6))
            entered=threading.Barrier(3);release=threading.Event();token=Cancellation();results=[]
            def execute(*args):
                entered.wait(timeout=5);release.wait(5)
                return {'ok':False,'report':{'error':'Cancelled','cleanup_complete':True}},1
            with patch.object(cli,'execute',side_effect=execute):
                worker=threading.Thread(target=lambda:results.append(run_batch(parsed,cancellation=token)));worker.start()
                try:entered.wait(timeout=5);token.cancel()
                finally:release.set();worker.join(timeout=10)
            self.assertFalse(worker.is_alive());report=results[0][0]['report']
            self.assertEqual(report['peak_active_jobs'],2);self.assertEqual(report['started_jobs'],2)
            self.assertEqual(sum(j['report'].get('state')=='NotStarted' for j in report['jobs']),4)
            self.assertEqual(seen,[])
            self.observe(point='ConcurrentCancellation', peak_active=2, not_started=4)

    def test_real_sigint_sigterm_cancel_active_jobs_and_stop_admission(self):
        for number in (signal.SIGINT,signal.SIGTERM):
            with self.subTest(signal=number),TemporaryDirectory() as directory:
                root=Path(directory);source=root/'source.bam';write_bam(source);data=source.read_bytes()
                entered,release=threading.Event(),threading.Event()
                with service(data,block_gate=(entered,release)) as (origin,seen,_):
                    path=plan(root,origin,data,count=5)
                    process=subprocess.Popen([sys.executable,'-m','genewire','batch','--plan',str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                    try:
                        self.assertTrue(entered.wait(10));process.send_signal(number);out,err=process.communicate(timeout=7)
                    finally:
                        release.set()
                        if process.poll() is None:process.kill();process.communicate()
                    self.assertEqual(process.returncode,128+number,err)
                    report=json.loads(out)['report'];self.assertEqual(report['error'],'Cancelled')
                    self.assertLessEqual(report['started_jobs'],2);self.assertTrue(report['cleanup_complete'])
                    self.assertFalse(any(root.glob('out-*.bam')))
                    retry,result=invoke(path);self.assertEqual(retry.returncode,0,retry.stderr)
                    self.observe(point='SignalCancellation', signal=number, recovered=True, maximum_started=2)


if __name__=='__main__':unittest.main()
