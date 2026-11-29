"""Private identity-bound verified chunks; the native client owns every request."""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import threading

from . import Cancellation, GeneWireError, MemoryReport, Report, Stream
from . import recovery as store


def empty_report():
    return dict(state='NotUsed', error=None, bytes_reused=0, bytes_downloaded=0,
                retained_source_bytes=None, verified_prefix_bytes=0,
                sync_confirmed=False, cleanup_complete=True, removed_files=[])


class SourceCache:
    def __init__(self, path, manifest, token, report):
        self.path, self.manifest, self.token, self.report = Path(path), manifest, token, report
        self.lock = None
        self.prefix = 0
        self.repair_from = None

    def scan(self, *, accepted=False):
        names=[]
        with os.scandir(self.path) as iterator:
            for entry in iterator:
                match=re.fullmatch(r'chunk-([0-9]{6})',entry.name)
                if (len(names)>=len(self.manifest.chunk_sha256)+4
                        or (entry.name not in ('lock','state.json','state.tmp','chunk.partial')
                            and (match is None or int(match[1])>=len(self.manifest.chunk_sha256)))):
                    raise GeneWireError('CheckpointInvalid')
                try:
                    with store._private_open(self.path/entry.name) as file:
                        size=os.fstat(file.fileno()).st_size
                except OSError as failure:
                    if failure.errno==errno.ELOOP:raise GeneWireError('CheckpointInvalid') from None
                    raise
                limit=4096 if entry.name in ('lock','state.json','state.tmp') else self.manifest.chunk_bytes
                if size>limit and not (accepted and entry.name.startswith('chunk-')):
                    raise GeneWireError('ResourceLimit')
                names.append(entry.name)
        return names

    def open(self, *, create, accepted=False, sync=False, repair=False):
        self.token._check()
        if not create and not os.path.lexists(self.path):
            self.report.update(state='Absent',retained_source_bytes=0)
            return False
        self.lock=store._open_job_lock(self.path,create=create)
        self.report.update(state='Inspecting',cleanup_complete=False)
        names=self.scan(accepted=accepted)
        expected=dict(version=1,manifest=self.manifest.identity)
        try:
            with store._private_open(self.path/'state.json') as file:
                payload=file.read(4097)
            if len(payload)>4096:raise GeneWireError('CheckpointInvalid')
            identity=json.loads(payload,object_pairs_hook=store._unique_pairs)
            if (type(identity) is not dict or set(identity)!=set(expected)
                    or type(identity['version']) is not int or identity['version']!=1
                    or not store._digest(identity['manifest'])):
                raise GeneWireError('CheckpointInvalid')
            if identity!=expected:raise GeneWireError('CheckpointMismatch')
        except FileNotFoundError:
            if not create or set(names)-{'lock','state.tmp'}:
                raise GeneWireError('CheckpointInvalid') from None
            store._write_state(self.path,expected)
        except (ValueError,UnicodeError,RecursionError):
            raise GeneWireError('CheckpointInvalid') from None
        indices=sorted(int(name[6:]) for name in names if name.startswith('chunk-'))
        retained=sum((self.path/self.name(index)).stat().st_size for index in indices)
        self.report['retained_source_bytes']=retained
        if not accepted:
            verified=0
            for expected_index,index in enumerate(indices):
                self.token._check()
                if index!=expected_index:
                    if not repair:raise GeneWireError('CheckpointInvalid')
                    self.repair_from=expected_index;break
                try:
                    size,digest=store._hash_file(self.path/self.name(index),self.length(index),sync=sync,cancellation=self.token)
                    if size!=self.length(index) or digest!=self.manifest.chunk_sha256[index]:
                        raise GeneWireError('IntegrityFailed')
                except GeneWireError as failure:
                    if not repair or str(failure) not in ('IntegrityFailed','ResourceLimit'):raise
                    self.repair_from=index;break
                verified+=size
                self.prefix+=1
            self.report['verified_prefix_bytes']=verified
        if sync:
            store._sync_dir(self.path)
            store._sync_dir(self.path.parent)
            self.report['sync_confirmed']=True
        self.report['state']='Inspected'
        return True

    @staticmethod
    def name(index):return f'chunk-{index:06d}'

    def length(self,index):
        return min(self.manifest.chunk_bytes,self.manifest.source_bytes-index*self.manifest.chunk_bytes)

    def discard_partial(self):
        self.token._check()
        removed=False
        for name in ('state.tmp','chunk.partial'):
            if store._discard(self.path/name):
                self.report['removed_files'].append(name);removed=True
        if removed:store._sync_dir(self.path)

    def clean(self, *, accepted):
        if self.lock is None:return
        names=self.scan(accepted=accepted)
        candidates=sorted(name for name in names if name in ('state.tmp','chunk.partial') or (name.startswith('chunk-')
                          and (accepted or (self.repair_from is not None and int(name[6:])>=self.repair_from))))
        store._preflight_removals(self.path,candidates)
        for name in candidates:
            self.token._check()
            if store._discard(self.path/name):self.report['removed_files'].append(name)
        store._sync_dir(self.path)
        self.report.update(state='Released' if accepted else 'Cleaned',sync_confirmed=True,
                           retained_source_bytes=sum((self.path/n).stat().st_size for n in self.scan(accepted=accepted) if n.startswith('chunk-')))
        if accepted:self.report['verified_prefix_bytes']=0

    def failed(self, error):
        self.report.update(state='Failed',error=error,sync_confirmed=False)
        if error=='StorageFailure':self.report.update(cleanup_complete=False,retained_source_bytes=None,verified_prefix_bytes=None)

    def close(self):
        if self.lock is not None:
            lock=self.lock
            try:lock.close()
            except OSError:
                if lock.closed:self.lock=None
                self.report.update(cleanup_complete=False,error=self.report['error'] or 'StorageFailure')
                raise
            self.lock=None
        if self.report['error']!='StorageFailure':self.report['cleanup_complete']=True


class ImmutableStream(Stream):
    def __init__(self, client, path, manifest, timeout_ms, cleanup_timeout_s, cache_report):
        self.client,self.path,self.manifest=client,Path(path),manifest
        self._region=(manifest.reference,manifest.start,manifest.end)
        self._token=Cancellation()
        self._reader=threading.Lock()
        self._cache=SourceCache(path,manifest,self._token,cache_report)
        self._cache_report=cache_report
        self._opened=self._closed=self._complete=self._expired=False
        self._index=self._initial_prefix=self._delivered=0
        self._file=None
        self._error=None
        self._native_reports=[]
        self._active_native=None
        self._reports_lock=threading.Lock()
        self._cleanup_timeout=cleanup_timeout_s
        self._timer=threading.Timer(timeout_ms/1000,self._expire)
        self._timer.daemon=True
        self._timer.start()

    def _expire(self):
        if not self._complete:
            self._expired=True
            self.cancel()

    def _check(self):
        if self._expired:raise GeneWireError('DeadlineExceeded')
        self._token._check()

    def _download(self,index):
        manifest=self.manifest
        start=index*manifest.chunk_bytes
        native=self.client.open_range(manifest.object_url,manifest.etag,manifest.source_bytes,start,start+self._cache.length(index)-1)
        with self._reports_lock:self._active_native=native
        unsubscribe=self._token._subscribe(native.cancel)
        partial=self.path/'chunk.partial'
        total=0;digest=hashlib.sha256()
        try:
            fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as output:
                while data:=native.read_chunk(65536):
                    self._cache_report['bytes_downloaded']+=len(data)
                    self._check()
                    total+=len(data)
                    if total>self._cache.length(index):raise GeneWireError('ResponseInvalid')
                    if output.write(data)!=len(data):raise OSError('short chunk write')
                    digest.update(data)
                native.finish()
                self._check()
                if total!=self._cache.length(index) or digest.hexdigest()!=manifest.chunk_sha256[index]:
                    raise GeneWireError('IntegrityFailed')
                output.flush();os.fsync(output.fileno())
        finally:
            try:
                try:native.close()
                finally:
                    with self._reports_lock:
                        self._native_reports.append(native.result());self._active_native=None
            finally:unsubscribe()
        if not self._native_reports[-1].cleanup_complete:raise GeneWireError('CleanupTimeout')
        self._token._commit(lambda:os.replace(partial,self.path/self._cache.name(index)))
        store._sync_dir(self.path)
        self._cache.prefix=index+1
        self._cache_report.update(retained_source_bytes=start+total,verified_prefix_bytes=start+total,sync_confirmed=True)

    def read_chunk(self,max_bytes=256*1024):
        if type(max_bytes) is not int or not 0<max_bytes<=256*1024:raise GeneWireError('InvalidQuery')
        if not self._reader.acquire(blocking=False):raise GeneWireError('InvalidState')
        try:
            if self._closed:raise GeneWireError('InvalidState')
            if self._error:raise GeneWireError(self._error)
            if self._complete:return b''
            self._check()
            if not self._opened:
                self._cache.open(create=True,sync=True)
                self._cache.discard_partial()
                self._initial_prefix=self._cache.prefix
                self._opened=True
                self._cache_report['state']='Active'
            while self._index<len(self.manifest.chunk_sha256):
                self._check()
                if self._file is None:
                    if self._index>=self._cache.prefix:self._download(self._index)
                    self._file=store._private_open(self.path/self._cache.name(self._index))
                data=self._file.read(min(65536,max_bytes))
                if data:
                    self._delivered+=len(data)
                    if self._index<self._initial_prefix:self._cache_report['bytes_reused']+=len(data)
                    return data
                self._file.close();self._file=None;self._index+=1
            self._complete=True
            self._timer.cancel()
            self._cache_report['state']='Complete'
            return b''
        except GeneWireError as failure:
            self._error='DeadlineExceeded' if self._expired else str(failure)
            self._cache.failed(self._error)
            raise GeneWireError(self._error) from None
        except (OSError,ValueError):
            self._error='StorageFailure';self._cache.failed(self._error)
            raise GeneWireError(self._error) from None
        finally:self._reader.release()

    def result(self):
        with self._reports_lock:
            reports=list(self._native_reports)
            active=self._active_native
        if active is not None:reports.append(active.result())
        memory=MemoryReport(0,max((r.memory.peak_payload_bytes for r in reports),default=0),
            max((r.memory.largest_http_fragment_bytes for r in reports),default=0),
            sum(r.memory.rust_output_copy_bytes for r in reports),sum(r.memory.python_output_copy_bytes for r in reports))
        state='Cancelled' if self._error=='Cancelled' else 'Failed' if self._error else 'TransportComplete' if self._complete else 'Fetching' if self._opened else 'New'
        cleanup=self._closed and self._cache_report['cleanup_complete']
        return Report(state,self._delivered,sum(r.retries for r in reports),cleanup,self._error,
            'Draining' if self._complete else 'Fetching' if self._opened else 'Admission',
            bool(self._error and self._delivered),'Complete' if cleanup else 'Failed' if self._closed else 'InProgress',
            None if cleanup or not self._closed else self._cache_report['error'] or 'CleanupTimeout','ImmutableBamObject','Configured',memory,
            output_kind='ImmutableBamObject',source_consistency='ExternallyPinned',integrity='ChunkVerified')

    @property
    def network_attempted(self):
        with self._reports_lock:return bool(self._native_reports or self._active_native is not None)

    def finish(self):
        if self._error:raise GeneWireError(self._error)
        if not self._complete:raise GeneWireError('InvalidState')
        return self.result()

    def cancel(self):
        if not self._complete and self._error is None:
            self._error='DeadlineExceeded' if self._expired else 'Cancelled'
        self._token.cancel()

    def close(self):
        if self._closed:return
        if not self._complete:self.cancel()
        self._timer.cancel()
        if not self._reader.acquire(timeout=self._cleanup_timeout):
            self._cache_report.update(cleanup_complete=False,error='CleanupTimeout')
            raise GeneWireError('CleanupTimeout')
        error=None
        try:
            try:
                if self._file is not None:
                    file,self._file=self._file,None
                    file.close()
            except OSError:error='StorageFailure'
            try:self._cache.close()
            except OSError:error='StorageFailure'
            self._timer.join(timeout=self._cleanup_timeout)
            if self._timer.is_alive():
                error=error or 'CleanupTimeout'
            self._closed=self._cache.lock is None and self._file is None and not self._timer.is_alive()
            if error:
                self._cache_report.update(cleanup_complete=False,error=error)
                raise GeneWireError(error)
        finally:self._reader.release()
