"""Native immutable ranges, verified prefix reuse and safe cache management."""
from collections import Counter
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import threading
from unittest.mock import patch

from genewire import Cancellation, Client, Destination, GeneWireError, cli
from genewire import recovery as store
from test_bam_semantics import records
from test_cli import invoke
from test_manifests import private
from _range_support import source_bam, range_service, job


class ResumeTests(unittest.TestCase):
    def observe(self,**value):
        self.__dict__.setdefault('resume_observations',[]).append(value)

    def truth(self,root,source):
        self.assertEqual(Counter(records(root/'output.bam')),Counter(records(source)))

    def test_actual_synthetic_resume_example_and_existing_directory_refusal(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/'example'
            process=subprocess.run([sys.executable,'-m','genewire','resume-demo','--directory',str(root)],capture_output=True,timeout=240)
            self.assertEqual(process.returncode,0,process.stdout+process.stderr)
            report=json.loads(process.stdout)['report']
            self.assertTrue(report['full_record_digest_matched']);self.assertEqual(report['records'],8000)
            self.assertEqual(report['bytes_reused'],65536)
            self.assertEqual(report['new_network_bytes'],report['source_bytes']-65536)
            self.assertEqual(report['new_requests_after_release'],0)
            process=subprocess.run([sys.executable,'-m','genewire','resume-demo','--directory',str(root)],capture_output=True,timeout=10)
            self.assertEqual(json.loads(process.stdout)['error'],'DestinationExists')
            self.observe(point='InstalledStyleResumeExample',records=8000,reused=65536,new_network_bytes=report['new_network_bytes'])

    def test_static_policy_query_binding_and_cache_destination_collision_are_effect_free(self):
        with TemporaryDirectory() as directory:
            parent=Path(directory);source=parent/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,_,_,_):
                for fault in ('origin','http','collision'):
                    root=parent/fault;root.mkdir()
                    path=job(root,origin,data,**({'loopback_http_for_tests':False} if fault=='http' else {'destination':'job.source'} if fault=='collision' else {}))
                    if fault=='origin':
                        m=json.loads((root/'manifest.json').read_text());m['source']['object_url']='https://unlisted.invalid/object';private(root/'manifest.json',m)
                    process,result=invoke('recover',path);self.assertEqual(process.returncode,1,process.stdout+process.stderr)
                    self.assertFalse((root/'job').exists());self.assertFalse((root/'job.source').exists())
                root=parent/'direct';root.mkdir();path=job(root,origin,data)
                parsed=cli.load_job(path,'recover')
                with cli._client_for(parsed) as client:
                    with self.assertRaisesRegex(GeneWireError,'InvalidQuery'):
                        store.recover_bam(client,'synthetic','chrSynthetic',1,1000000,root/'output.bam',root/'job',expected_sha256=parsed.expected_sha256)
                with Client(origin+'/reads/',{origin:Destination(['127.0.0.1'])},loopback_http_for_tests=True) as client:
                    with self.assertRaisesRegex(GeneWireError,'InvalidQuery'):client.open_range(origin+'/object','"synthetic-v1"',len(data),False,5)
                self.assertEqual(seen,[]);self.assertFalse((root/'job').exists())

    def test_missing_management_and_cache_lock_contention_preserve_receipt_and_sources(self):
        import fcntl
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,state,_,_):
                path=job(root,origin,data)
                for operation in ('inspect','clean'):
                    process,result=invoke(operation,path);self.assertEqual(process.returncode,1)
                    self.assertFalse((root/'job').exists());self.assertFalse((root/'job.source').exists())
                state['fault']='403';invoke('recover',path);count=len(seen)
                receipt=(root/'job/state.json').read_bytes();source_chunk=(root/'job.source/chunk-000000').read_bytes()
                with (root/'job.source/lock').open('r+b') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    for operation in ('inspect','clean'):
                        process,result=invoke(operation,path)
                        self.assertEqual(result['report']['error'],'RecoveryBusy',process.stdout+process.stderr)
                    self.assertEqual((root/'job/state.json').read_bytes(),receipt)
                    self.assertEqual((root/'job.source/chunk-000000').read_bytes(),source_chunk)
                self.assertEqual(len(seen),count)
                self.observe(point='CacheLockContention',network_requests=0,receipt_preserved=True)

    def test_client_close_interrupts_range_wait_and_releases_timer_and_original_cache_lock(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,_,state,entered,release):
                path=job(root,origin,data);state['gate_start']=65536;parsed=cli.load_job(path,'recover');client=cli._client_for(parsed)
                results=[]
                worker=threading.Thread(target=lambda:results.append(store.recover_bam(client,'synthetic','chrSynthetic',0,1000000,root/'output.bam',root/'job',expected_sha256=parsed.expected_sha256)))
                worker.start()
                try:
                    self.assertTrue(entered.wait(5));inners=tuple(client._streams)
                    client.close();worker.join(timeout=5)
                    self.assertFalse(worker.is_alive());self.assertEqual(results[0].error,'Cancelled')
                    self.assertTrue(results[0].cleanup_complete)
                    self.assertTrue(all(not s._timer.is_alive() for s in inners))
                    with store._open_job_lock(root/'job.source',create=False):pass
                finally:
                    release.set();client.close();worker.join(timeout=5)
                self.assertFalse((root/'output.bam').exists())
                self.observe(point='ClientClose',native_interrupted=True,timer_joined=True,cache_lock_released=True)

    def test_complete_cache_replays_without_network_after_main_source_spool_fault(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,_,_,_):
                path=job(root,origin,data);parsed=cli.load_job(path,'recover');original=store._advance
                def failed(workspace,state,**changes):
                    if changes.get('phase')=='Verified':raise OSError('synthetic source receipt failure')
                    return original(workspace,state,**changes)
                with cli._client_for(parsed) as client,patch.object(store,'_advance',side_effect=failed):
                    report=store.recover_bam(client,'synthetic','chrSynthetic',0,1000000,root/'output.bam',root/'job',expected_sha256=parsed.expected_sha256)
                self.assertEqual(report.error,'StorageFailure');self.assertFalse((root/'output.bam').exists());count=len(seen)
                process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertIsNone(result['report']['transport']);self.assertEqual(len(seen),count)
                self.assertEqual(result['report']['source_cache']['bytes_reused'],len(data));self.truth(root,source)
                self.observe(point='FullCacheReplay',bytes_reused=len(data),new_network_bytes=0)

    def test_chunk_truth_without_matching_full_manifest_hash_cannot_accept_output(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,_,_,_):
                path=job(root,origin,data)
                m=json.loads((root/'manifest.json').read_text());m['source']['sha256']='0'*64;private(root/'manifest.json',m)
                value=json.loads(path.read_text());value['expected_sha256']='0'*64;private(path,value)
                process,result=invoke('recover',path);self.assertEqual(result['report']['error'],'IntegrityFailed')
                self.assertFalse((root/'output.bam').exists());count=len(seen)
                process,result=invoke('recover',path);self.assertEqual(result['report']['error'],'IntegrityFailed')
                self.assertEqual(len(seen),count);self.assertFalse((root/'output.bam').exists())

    def test_interrupted_prefix_requests_only_missing_chunks_and_released_retry_uses_no_network(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,state,_,_):
                path=job(root,origin,data);state['fault']='403'
                process,result=invoke('recover',path)
                self.assertEqual(result['report']['error'],'AccessDenied',process.stderr)
                self.assertFalse((root/'output.bam').exists())
                self.assertEqual(result['report']['source_cache']['retained_source_bytes'],65536)
                state['fault']=None;count=len(seen)
                process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(seen[count]['start'],65536)
                cache=result['report']['source_cache'];self.assertEqual(cache['bytes_reused'],65536)
                self.assertEqual(cache['bytes_downloaded'],len(data)-65536)
                self.assertTrue(cache['cleanup_complete']);self.truth(root,source)
                self.assertTrue(all(r['authorization'] is None for r in seen))
                inode=(root/'output.bam').stat().st_ino;count=len(seen)
                before={p.name:(p.read_bytes(),p.stat().st_mtime_ns,p.stat().st_ino) for p in (root/'job.source').iterdir()}
                process,result=invoke('inspect',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertFalse(result['report']['source_cache']['sync_confirmed'])
                self.assertEqual(before,{p.name:(p.read_bytes(),p.stat().st_mtime_ns,p.stat().st_ino) for p in (root/'job.source').iterdir()})
                process,result=invoke('clean',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(result['report']['source_cache']['retained_source_bytes'],0)
                self.assertEqual(set(p.name for p in (root/'job.source').iterdir()),{'lock','state.json'})
                process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertIsNone(result['report']['transport']);self.assertEqual(len(seen),count)
                self.assertEqual((root/'output.bam').stat().st_ino,inode)
                self.observe(point='RetainedPrefix',source_bytes=len(data),reused=65536,downloaded=len(data)-65536,requests_after_acceptance=0)

    def test_invalid_http_never_appends_to_prefix_and_fresh_retry_remains_correct(self):
        with TemporaryDirectory() as directory:
            parent=Path(directory);source=parent/'source.bam';data=source_bam(source)
            for fault in ('200','etag','weak','missing_etag','total','unknown_total','range','length',
                          'missing_length','encoding','corrupt','truncated','401','403','412','416'):
                with self.subTest(fault=fault),range_service(data) as (origin,seen,state,_,_):
                    root=parent/fault;root.mkdir();path=job(root,origin,data);state['fault']=fault
                    process,result=invoke('recover',path);self.assertEqual(process.returncode,1,process.stdout+process.stderr)
                    self.assertFalse((root/'output.bam').exists())
                    chunk=root/'job.source/chunk-000000';self.assertEqual(chunk.read_bytes(),data[:65536])
                    self.assertFalse((root/'job.source/chunk-000001').exists())
                    count=len(seen);state['fault']=None
                    process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                    self.assertEqual(seen[count]['start'],65536);self.truth(root,source)
                    self.observe(point='InvalidHTTP',fault=fault,prefix_preserved=True,partial_accepted=False,recovered=True)

    def test_corrupt_prefix_fails_without_network_and_explicit_clean_repairs_owned_suffix(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,state,_,_):
                path=job(root,origin,data);state.update(fault='403',fault_start=131072)
                process,result=invoke('recover',path);self.assertEqual(process.returncode,1)
                chunk=root/'job.source/chunk-000001';chunk.write_bytes(b'corrupt')
                count=len(seen);state['fault']=None
                process,result=invoke('recover',path);self.assertEqual(result['report']['error'],'IntegrityFailed')
                self.assertEqual(len(seen),count)
                process,result=invoke('inspect',path);self.assertEqual(result['report']['error'],'IntegrityFailed')
                process,result=invoke('clean',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(result['report']['source_cache']['retained_source_bytes'],65536)
                process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(seen[count]['start'],65536);self.truth(root,source)
                self.observe(point='CorruptPrefix',no_network_on_failure=True,verified_prefix_retained=65536,explicit_repair=True)

    def test_trusted_locator_and_etag_refresh_reuses_only_same_source_identity(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,state,_,_):
                path=job(root,origin,data);state['fault']='403';invoke('recover',path)
                receipt=(root/'job.source/state.json').read_bytes()
                state.update(fault=None,etag='"refreshed"');count=len(seen)
                job(root,origin,data,etag='"refreshed"',url=origin+'/object?access=refreshed')
                process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(receipt,(root/'job.source/state.json').read_bytes())
                self.assertEqual(seen[count]['start'],65536);self.assertEqual(seen[count]['if_match'],'"refreshed"')
                self.truth(root,source)
                self.observe(point='TrustedLocatorRefresh',reused=65536,identity_unchanged=True)

    def test_missing_initialized_lock_foreign_links_fifo_and_modes_fail_before_deletion_or_request(self):
        with TemporaryDirectory() as directory:
            parent=Path(directory);source=parent/'source.bam';data=source_bam(source)
            for fault in ('lock','foreign','symlink','hardlink','fifo','mode','identity','gap'):
                with self.subTest(fault=fault),range_service(data) as (origin,seen,state,_,_):
                    root=parent/fault;root.mkdir();path=job(root,origin,data);state['fault']='403';invoke('recover',path)
                    cache=root/'job.source';chunk=cache/'chunk-000000';original=chunk.read_bytes();count=len(seen)
                    if fault=='lock':(cache/'lock').unlink()
                    elif fault=='foreign':(cache/'foreign').write_text('preserve')
                    elif fault=='symlink':chunk.unlink();chunk.symlink_to(source)
                    elif fault=='hardlink':chunk.unlink();os.link(source,chunk)
                    elif fault=='fifo':chunk.unlink();os.mkfifo(chunk,0o600)
                    elif fault=='mode':chunk.chmod(0o644)
                    elif fault=='identity':private(cache/'state.json',dict(version=1,manifest='0'*64))
                    else:chunk.rename(cache/'chunk-000001')
                    state['fault']=None;process,result=invoke('recover',path)
                    self.assertEqual(process.returncode,1,process.stdout+process.stderr);self.assertEqual(len(seen),count)
                    process,result=invoke('inspect',path);self.assertEqual(process.returncode,1)
                    if fault!='gap':
                        process,result=invoke('clean',path);self.assertEqual(process.returncode,1)
                    self.assertEqual(len(seen),count);self.assertFalse((root/'output.bam').exists())
                    if fault in ('foreign','identity','lock'):self.assertEqual(chunk.read_bytes(),original)
                    if fault=='symlink':self.assertTrue(chunk.is_symlink())
                    if fault=='foreign':self.assertEqual((cache/'foreign').read_text(),'preserve')
                    self.observe(point='CachePreflight',fault=fault,network_requests_after_fault=0)

    def test_actual_signals_and_overall_deadline_interrupt_native_range_wait(self):
        with TemporaryDirectory() as directory:
            parent=Path(directory);source=parent/'source.bam';data=source_bam(source)
            for number in (signal.SIGINT,signal.SIGTERM,None):
                with self.subTest(signal=number),range_service(data) as (origin,seen,state,entered,release):
                    root=parent/str(number);root.mkdir();path=job(root,origin,data,timeout_ms=2000 if number is None else 10000)
                    state['gate_start']=65536
                    process=subprocess.Popen([sys.executable,'-m','genewire','recover','--config',str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                    try:
                        self.assertTrue(entered.wait(5))
                        if number is not None:process.send_signal(number)
                        out,err=process.communicate(timeout=5)
                    finally:
                        release.set()
                        if process.poll() is None:process.kill();process.communicate()
                    result=json.loads(out);self.assertEqual(result['report']['error'],'DeadlineExceeded' if number is None else 'Cancelled',err)
                    self.assertEqual(process.returncode,1 if number is None else 128+number)
                    self.assertTrue(result['report']['cleanup_complete']);self.assertFalse((root/'output.bam').exists())
                    count=len(seen);state['gate_start']=None
                    value=json.loads(path.read_text());value['timeout_ms']=10000;private(path,value)
                    process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                    self.assertEqual(seen[count]['start'],65536);self.truth(root,source)
                    self.observe(point='RangeCancellation',signal=number,deadline=number is None,recovered=True)

    def test_accepted_result_ignores_redundant_cache_corruption_but_clean_refuses_unsafe_metadata(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';data=source_bam(source)
            with range_service(data) as (origin,seen,state,_,_):
                path=job(root,origin,data);process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                count=len(seen);inode=(root/'output.bam').stat().st_ino
                chunk=root/'job.source/chunk-000000';chunk.write_bytes(b'redundant corrupt bytes')
                with chunk.open('r+b') as file:file.truncate(65537)
                process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertIsNone(result['report']['transport']);self.assertEqual(len(seen),count)
                self.assertEqual(result['report']['source_cache']['state'],'NotUsed')
                self.assertIsNone(result['report']['source_cache']['retained_source_bytes'])
                chunk.chmod(0o644)
                receipt=(root/'job/state.json').read_bytes()
                process,result=invoke('clean',path);self.assertEqual(process.returncode,1)
                self.assertEqual(receipt,(root/'job/state.json').read_bytes())
                chunk.chmod(0o600)
                process,result=invoke('clean',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual((root/'output.bam').stat().st_ino,inode);self.assertEqual(len(seen),count)
                cache=root/'job.source'
                (cache/'state.json').unlink();(cache/'lock').unlink();cache.rmdir()
                process,result=invoke('inspect',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(result['report']['source_cache']['state'],'Absent')
                self.assertEqual(result['report']['source_cache']['retained_source_bytes'],0)
                self.assertFalse(cache.exists());self.assertEqual(len(seen),count)


if __name__=='__main__':unittest.main()
