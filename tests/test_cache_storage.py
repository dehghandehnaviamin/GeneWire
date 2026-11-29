"""Real process death and file-I/O failures at verified-cache boundaries."""
import json
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from _range_support import source_bam, range_service, job
from test_cli import invoke
from test_bam_semantics import records
from collections import Counter


POINTS=[(name+side,'recover') for name in ('CacheReceiptFileSync','CacheReceiptReplace','CacheReceiptDirSync',
        'CacheParentDirSync','ChunkFileSync','ChunkRename','ChunkDirSync','CacheLockClose') for side in ('Before','After')]
POINTS += [(name+side,'clean') for name in ('CacheChunkUnlink','CacheReleaseDirSync') for side in ('Before','After')]


class CacheStorageTests(unittest.TestCase):
    def observe(self,**value):
        self.__dict__.setdefault('cache_storage_observations',[]).append(value)

    def matrix(self,mode):
        with TemporaryDirectory() as directory:
            parent=Path(directory);source=parent/'source.bam';data=source_bam(source);expected=Counter(records(source))
            for point,operation in POINTS:
                with self.subTest(point=point,mode=mode),range_service(data) as (origin,seen,state,_,_):
                    root=parent/point;root.mkdir();path=job(root,origin,data)
                    inode=None
                    if operation=='clean':
                        process,result=invoke('recover',path);self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                        inode=(root/'output.bam').stat().st_ino
                    process=subprocess.run([sys.executable,str(Path(__file__).with_name('_range_worker.py')),
                                            str(path),point,mode,operation],capture_output=True,timeout=20)
                    self.assertEqual(process.returncode,-signal.SIGKILL if mode=='kill' else 1,process.stdout+process.stderr)
                    if mode=='eio':self.assertEqual(json.loads(process.stdout)['report']['error'],'StorageFailure')
                    if operation=='recover':self.assertFalse((root/'output.bam').exists())
                    count=len(seen)
                    retry,result=invoke(operation,path);self.assertEqual(retry.returncode,0,retry.stdout+retry.stderr)
                    if operation=='recover':
                        retained=(len(data) if point.startswith('CacheLockClose') else 65536 if point in ('ChunkRenameAfter','ChunkDirSyncBefore','ChunkDirSyncAfter') else 0)
                        self.assertEqual(result['report']['source_cache']['bytes_reused'],retained)
                        if retained==len(data):
                            self.assertEqual(len(seen),count);self.assertIsNone(result['report']['transport'])
                        else:self.assertEqual(seen[count]['start'],retained)
                    else:
                        retained=0;self.assertEqual(len(seen),count)
                        self.assertEqual((root/'output.bam').stat().st_ino,inode)
                        self.assertEqual(set(p.name for p in (root/'job.source').iterdir()),{'lock','state.json'})
                    self.assertEqual(Counter(records(root/'output.bam')),expected)
                    accepted=(root/'output.bam').stat().st_ino;count=len(seen)
                    retry,result=invoke('recover',path);self.assertEqual(retry.returncode,0,retry.stdout+retry.stderr)
                    self.assertEqual(len(seen),count);self.assertEqual((root/'output.bam').stat().st_ino,accepted)
                    self.observe(point=point,mode=mode,operation=operation,reused_verified_bytes=retained,
                                 fresh_retry_correct=True,accepted_inode_preserved=True)

    def test_actual_sigkill_cache_boundaries_recover_in_new_invocations(self):self.matrix('kill')

    def test_eio_cache_boundaries_recover_in_new_invocations(self):self.matrix('eio')

    def test_short_write_enospc_flush_close_never_commit_an_incomplete_chunk(self):
        with TemporaryDirectory() as directory:
            parent=Path(directory);source=parent/'source.bam';data=source_bam(source)
            for fault in ('short','enospc','flush','close'):
                with self.subTest(fault=fault),range_service(data) as (origin,seen,_,_,_):
                    root=parent/fault;root.mkdir();path=job(root,origin,data)
                    process=subprocess.run([sys.executable,str(Path(__file__).with_name('_range_io_worker.py')),str(path),fault],capture_output=True,timeout=20)
                    self.assertEqual(process.returncode,1,process.stdout+process.stderr)
                    self.assertEqual(json.loads(process.stdout)['report']['error'],'StorageFailure')
                    self.assertFalse((root/'output.bam').exists());self.assertFalse((root/'job.source/chunk-000000').exists())
                    count=len(seen);retry,result=invoke('recover',path)
                    self.assertEqual(retry.returncode,0,retry.stdout+retry.stderr);self.assertEqual(seen[count]['start'],0)
                    self.assertEqual(Counter(records(root/'output.bam')),Counter(records(source)))
                    self.observe(point='ChunkFileIO',fault=fault,incomplete_chunk_committed=False,fresh_retry_correct=True)


if __name__=='__main__':unittest.main()
