"""Trusted local manifests, pre-effect binding and streamed integrity failures."""
from dataclasses import replace
import errno
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from genewire import Cancellation, Destination, GeneWireError, cli
from genewire import recovery as store
from genewire._manifest_client import ManifestClient
from genewire.batch import load_plan
from genewire.manifests import SourceManifest, load_manifest, produce_manifest
from test_cli import config, invoke
from test_python_stream import service, write_bam


def private(path, value):
    path.write_text(json.dumps(value));path.chmod(0o600);return path


def manifest(data, origin, **changes):
    values=dict(profile='HtsgetBamRegional',source_version='synthetic-v1',service=origin+'/reads/',
        object_id='synthetic',reference='chrSynthetic',start=99,end=101,source_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),chunk_bytes=65536,
        chunk_sha256=tuple(hashlib.sha256(data[i:i+65536]).hexdigest() for i in range(0,len(data),65536)))
    values.update(changes);return SourceManifest(**values).validate()


def produce(source, output, origin, **options):
    return produce_manifest(source,output,service=origin+'/reads/',object_id='synthetic',
        reference='chrSynthetic',start=99,end=101,
        descriptor=dict(version=1,profile='HtsgetBamRegional',source_version='synthetic-v1',chunk_bytes=65536),**options)


def job_with_manifest(root, origin, data, value=None, **changes):
    m=value or manifest(data,origin)
    private(root/'manifest.json',m.as_dict())
    return config(root,origin,data,source_manifest='manifest.json',source_version=m.source_version,**changes)


class ManifestTests(unittest.TestCase):
    def observe(self, **value):
        self.__dict__.setdefault('manifest_observations',[]).append(value)

    def test_local_producer_exact_full_and_chunk_identity_private_output(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);data=bytes(range(251))*900;source=root/'trusted';source.write_bytes(data);source.chmod(0o600)
            result=produce(source,root/'manifest.json','https://example.test')
            self.assertIsNone(result['error']);self.assertTrue(result['sync_confirmed']);self.assertTrue(result['cleanup_complete'])
            loaded=load_manifest(root/'manifest.json',expected_version='synthetic-v1')
            self.assertEqual(loaded,manifest(data,'https://example.test'))
            self.assertEqual(result['identity'],loaded.identity);self.assertEqual(result['chunks'],4)
            self.assertEqual((root/'manifest.json').stat().st_mode&0o777,0o600)
            self.assertEqual((root/'manifest.json').stat().st_nlink,1)
            self.assertEqual(list(root.glob('*.partial')),[])
            self.observe(point='ProducerRoundTrip', source_bytes=len(data),chunks=4)

    def test_immutable_locator_refresh_preserves_only_exact_source_identity(self):
        m=manifest(b'ABCD','https://example.test',profile='ImmutableBamObject',object_url='https://data.test/one?token=private',etag='"first"')
        rotated=replace(m,object_url='https://other.test/two?token=new',etag='"new"').validate()
        self.assertEqual(m.identity,rotated.identity)
        for changed in (replace(m,source_version='synthetic-v2'),replace(m,end=102),replace(m,sha256='0'*64),replace(m,chunk_sha256=('0'*64,))):
            self.assertNotEqual(m.identity,changed.validate().identity)
        self.observe(point='TrustedLocatorRefresh', identity_preserved=True,changed_source_rejected=True)

    def test_invalid_manifest_scalars_queries_validators_urls_and_counts(self):
        m=manifest(b'ABCD','https://example.test')
        changes=[dict(source_bytes=True),dict(source_bytes=0),dict(start=True),dict(end=99),dict(object_id='..'),
                 dict(reference='*'),dict(chunk_bytes=65537),dict(chunk_bytes=True),dict(chunk_sha256=()),
                 dict(chunk_sha256=('0'*64,)*1025),dict(source_bytes=65537),dict(sha256='A'*64),
                 dict(service='https://user:password@example.test/reads/'),dict(service='https://example.test:bad/reads/'),
                 dict(service='https://example.test/reads/?token=private'),dict(service='https://[broken/'),
                 dict(source_version='\ud800'),dict(profile='unknown'),dict(object_url='https://unused.test/file')]
        for change in changes:
            with self.subTest(change=change),self.assertRaisesRegex(GeneWireError,'InvalidQuery'):replace(m,**change).validate()
        m=replace(m,profile='ImmutableBamObject',object_url='https://data.test/file',etag='"ok"')
        for etag in ('W/"weak"','unquoted','"embedded"quote"','"line\nbreak"','"'+'a'*511+'"'):
            with self.subTest(etag=etag),self.assertRaises(GeneWireError):replace(m,etag=etag).validate()
        for url in ('file:///tmp/private','https://user:secret@data.test/file','https://data.test/file#fragment','https://data.test:bad/file'):
            with self.subTest(url=url),self.assertRaises(GeneWireError):replace(m,object_url=url).validate()

    def test_manifest_schema_duplicates_unknown_version_and_private_metadata(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);base=manifest(b'ABCD','https://example.test').as_dict();path=root/'m.json'
            variants=[dict(base,version=True),dict(base,version=2),dict(base,unknown='private'),
                      dict(base,query=dict(base['query'],unknown=True)),dict(base,source=dict(base['source'],unknown=True))]
            for value in variants:
                private(path,value)
                with self.assertRaisesRegex(GeneWireError,'InvalidQuery'):load_manifest(path)
            for fault in ('duplicate','large','mode','symlink','hardlink','fifo'):
                private(path,base)
                if fault=='duplicate':path.write_text('{"version":1,"version":1}')
                elif fault=='large':path.write_text(' '*131073)
                elif fault=='mode':path.chmod(0o644)
                elif fault=='symlink':path.rename(root/'keep');path.symlink_to(root/'keep')
                elif fault=='hardlink':os.link(path,root/'keep')
                else:path.unlink();os.mkfifo(path,0o600)
                with self.subTest(fault=fault),self.assertRaisesRegex(GeneWireError,'InvalidQuery'):load_manifest(path)
                path.unlink()
                if (root/'keep').exists():(root/'keep').unlink()

    def test_source_budget_empty_unsafe_metadata_and_wrong_expected_hash(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source';source.touch(mode=0o600)
            result=produce(source,root/'m','https://example.test');self.assertEqual(result['error'],'ResourceLimit')
            source.write_bytes(b'ABCD')
            result=produce(source,root/'m','https://example.test',max_source_bytes=3);self.assertEqual(result['error'],'ResourceLimit')
            result=produce(source,root/'m','https://example.test',expected_sha256='0'*64);self.assertEqual(result['error'],'IntegrityFailed')
            with source.open('r+b') as file:file.truncate(65536*1024+1)
            result=produce(source,root/'m','https://example.test');self.assertEqual(result['error'],'ResourceLimit')
            source.chmod(0o644)
            result=produce(source,root/'m','https://example.test');self.assertEqual(result['error'],'CheckpointInvalid')
            self.assertFalse((root/'m').exists())

    def test_changed_local_source_during_hash_is_not_authenticated_by_producer(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source';source.write_bytes(b'A'*150000);source.chmod(0o600)
            original=store._private_open
            class Mutating:
                def __init__(self,file):self.file=file;self.changed=False
                def __enter__(self):return self
                def __exit__(self,*args):return self.file.__exit__(*args)
                def fileno(self):return self.file.fileno()
                def read(self,*args):
                    data=self.file.read(*args)
                    if not self.changed:
                        self.changed=True
                        with source.open('ab') as output:output.write(b'changed')
                    return data
            with patch.object(store,'_private_open',side_effect=lambda p:Mutating(original(p))):
                result=produce(source,root/'manifest','https://example.test')
            self.assertEqual(result['error'],'IntegrityFailed');self.assertFalse((root/'manifest').exists())

    def test_cancel_before_hash_during_hash_and_after_admission(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source';source.write_bytes(b'A'*150000);source.chmod(0o600)
            token=Cancellation();token.cancel()
            self.assertEqual(produce(source,root/'m','https://example.test',cancellation=token)['error'],'Cancelled')
            token=Cancellation();original=store._private_open
            class Cancelling:
                def __init__(self,file):self.file=file
                def __enter__(self):return self
                def __exit__(self,*args):return self.file.__exit__(*args)
                def fileno(self):return self.file.fileno()
                def read(self,*args):
                    data=self.file.read(*args);token.cancel();return data
            with patch.object(store,'_private_open',side_effect=lambda p: Cancelling(original(p))):
                result=produce(source,root/'m','https://example.test',cancellation=token)
            self.assertEqual(result['error'],'Cancelled');self.assertFalse((root/'m').exists())
            token=Cancellation();sync=store._sync_dir
            def late_cancel(parent):token.cancel();sync(parent)
            with patch.object(store,'_sync_dir',side_effect=late_cancel):result=produce(source,root/'m','https://example.test',cancellation=token)
            self.assertIsNone(result['error']);self.assertTrue(result['output_committed']);self.assertTrue(token.is_cancelled)
            self.observe(point='ProducerCancellation', early_prevented=True,accepted_preserved=True)

    def test_short_write_enospc_flush_close_and_sync_failures_do_not_publish_partial_manifest(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source';source.write_bytes(b'ABCD');source.chmod(0o600)
            original=os.fdopen
            for fault in ('short','enospc','flush','close','fsync'):
                class Faulty:
                    def __init__(self,file):self.file=file
                    def __enter__(self):return self
                    def __exit__(self,*args):
                        result=self.file.__exit__(*args)
                        if fault=='close':raise OSError(errno.EIO,'synthetic')
                        return result
                    def write(self,data):
                        if fault=='enospc':raise OSError(errno.ENOSPC,'synthetic')
                        return self.file.write(data[:-1] if fault=='short' else data)
                    def flush(self):
                        if fault=='flush':raise OSError(errno.EIO,'synthetic')
                        return self.file.flush()
                    def fileno(self):return self.file.fileno()
                def opened(fd,mode,*args,**kwargs):
                    file=original(fd,mode,*args,**kwargs)
                    return Faulty(file) if mode=='wb' else file
                with patch('os.fdopen',side_effect=opened),patch('os.fsync',side_effect=OSError(errno.EIO,'synthetic') if fault=='fsync' else os.fsync):
                    result=produce(source,root/'m','https://example.test')
                self.assertEqual(result['error'],'StorageFailure',fault);self.assertFalse((root/'m').exists())
                self.assertEqual(list(root.glob('.genewire-manifest-*')),[])
                self.observe(point='ProducerIOFault',fault=fault,partial_published=False)
            with patch.object(store,'_sync_dir',side_effect=OSError(errno.EIO,'synthetic')):
                result=produce(source,root/'m','https://example.test')
            self.assertEqual(result['error'],'StorageFailure');self.assertTrue(result['output_committed']);self.assertFalse(result['sync_confirmed'])
            inode=(root/'m').stat().st_ino
            result=produce(source,root/'m','https://example.test');self.assertEqual(result['error'],'DestinationExists')
            self.assertEqual((root/'m').stat().st_ino,inode)

    def test_cli_producer_and_bound_recovery_no_secret_echo(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';write_bam(source);source.chmod(0o600);data=source.read_bytes()
            with service(data) as (origin,seen,_):
                job=config(root,origin,data)
                descriptor=private(root/'descriptor.json',dict(version=1,profile='HtsgetBamRegional',source_version='synthetic-v1',chunk_bytes=65536))
                process=subprocess.run([sys.executable,'-m','genewire','manifest','--config',str(job),'--source',str(source),'--descriptor',str(descriptor),'--output',str(root/'manifest.json')],capture_output=True,timeout=10)
                self.assertEqual(process.returncode,0,process.stdout+process.stderr);self.assertEqual(seen,[])
                value=json.loads(job.read_text());value.pop('expected_sha256');value.update(source_manifest='manifest.json',source_version='synthetic-v1');private(job,value)
                process,result=invoke('recover',job);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                self.assertEqual(result['report']['transport']['integrity'],'Sha256AndChunksVerified')
                for secret in (origin,str(root),'synthetic-v1','chrSynthetic'):self.assertNotIn(secret,process.stdout.decode())
                count=len(seen);process,result=invoke('recover',job);self.assertEqual(process.returncode,0,process.stderr);self.assertEqual(len(seen),count)
                self.observe(point='BoundRecovery',requests_on_retry=0,manifest_integrity=True)

    def test_manifest_query_version_digest_budget_mismatch_prevents_effects(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory)
            for change in (dict(source_version='stale'),dict(start=98),dict(expected_sha256='0'*64),dict(max_source_bytes=3)):
                path=job_with_manifest(root,origin,b'ABCD');value=json.loads(path.read_text());value.update(change);private(path,value)
                process,result=invoke('recover',path);self.assertEqual(process.returncode,2,process.stderr)
                self.assertEqual(seen,[]);self.assertFalse((root/'job').exists())
            self.observe(point='ManifestAdmission',mismatches=4,network_requests=0)

    def test_streamed_exact_chunks_and_full_digest_across_small_native_reads(self):
        data=bytes(range(251))*900
        with service(data) as (origin,seen,_):
            m=manifest(data,origin)
            with ManifestClient(m,{origin:Destination(['127.0.0.1'])},loopback_http_for_tests=True) as client:
                with client.open('synthetic','chrSynthetic',99,101) as stream:
                    self.assertEqual(b''.join(stream.iter_chunks(997)),data)
                    self.assertEqual(stream.finish().integrity,'Sha256AndChunksVerified')
                    self.assertEqual(stream.read_chunk(),b'')
            self.assertEqual(len(seen),2)
            self.observe(point='ChunkedStreamTruth',source_bytes=len(data),chunks=4)

    def test_wrong_length_full_or_chunk_digest_never_publishes_bam(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';write_bam(source);data=source.read_bytes()
            with service(data) as (origin,_,_):
                original=manifest(data,origin)
                for change in (dict(source_bytes=len(data)+1),dict(sha256='0'*64),dict(chunk_sha256=('0'*64,))):
                    m=replace(original,**change).validate();directory=root/str(len(list(root.iterdir())));directory.mkdir()
                    path=job_with_manifest(directory,origin,data,m);value=json.loads(path.read_text());value.pop('expected_sha256');private(path,value)
                    process,result=invoke('recover',path)
                    self.assertEqual(process.returncode,1,process.stderr);self.assertEqual(result['report']['error'],'IntegrityFailed')
                    self.assertFalse((directory/'output.bam').exists())
                self.observe(point='ManifestIntegrityFailures',wrong_length=True,wrong_full=True,wrong_chunk=True,partial_accepted=False)

    def test_changed_source_version_cannot_reuse_existing_receipt(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';write_bam(source);data=source.read_bytes()
            with service(data) as (origin,seen,_):
                path=job_with_manifest(root,origin,data);process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stderr)
                inode=(root/'output.bam').stat().st_ino;count=len(seen)
                m=replace(manifest(data,origin),source_version='synthetic-v2');job_with_manifest(root,origin,data,m)
                process,result=invoke('recover',path);self.assertEqual(result['report']['error'],'CheckpointMismatch')
                self.assertEqual(len(seen),count);self.assertEqual((root/'output.bam').stat().st_ino,inode)

    def test_batch_output_cannot_overlap_manifest_and_immutable_profile_is_not_silently_reinterpreted(self):
        with TemporaryDirectory() as directory,service() as (origin,seen,_):
            root=Path(directory);path=job_with_manifest(root,origin,b'ABCD',destination='manifest.json')
            batch=private(root/'plan.json',dict(version=1,jobs=[path.name]))
            with self.assertRaises(cli.ConfigError):load_plan(batch)
            m=manifest(b'ABCD',origin,profile='ImmutableBamObject',object_url=origin+'/file',etag='"strong"')
            path=job_with_manifest(root,origin,b'ABCD',m)
            process,result=invoke('recover',path);self.assertEqual(result['error'],'Unsupported')
            self.assertEqual(seen,[]);self.assertFalse((root/'job').exists())


if __name__=='__main__':unittest.main()
