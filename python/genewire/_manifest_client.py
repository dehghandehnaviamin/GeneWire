"""Manifest integrity gates around the existing native htsget stream."""
from dataclasses import replace
import hashlib
import threading
import weakref

from . import Client, GeneWireError, Stream
from .manifests import SourceManifest


class ManifestClient(Client):
    def __init__(self, manifest, destinations, *, cleanup_timeout_s=5, **options):
        if not isinstance(manifest, SourceManifest):
            raise GeneWireError('InvalidQuery')
        manifest.validate()
        super().__init__(manifest.service, destinations, **options)
        self.manifest = manifest
        self._service = manifest.service + '#manifest:' + manifest.identity
        self._timeout_ms=options.get('timeout_ms',600000)
        self._cleanup_timeout=cleanup_timeout_s
        self._cache_path=None
        self._streams=weakref.WeakSet()
        self._admission=threading.Lock()
        self._closed=False
        self._cache_report=None
        if manifest.profile=='ImmutableBamObject':
            from ._source_cache import empty_report
            self._cache_report=empty_report()
            try:self._native.validate_range(manifest.object_url,manifest.etag,manifest.source_bytes,0,manifest.source_bytes-1)
            except BaseException:
                super().close();raise

    @property
    def source_cache_report(self):
        if self._cache_report is None:return None
        return dict(self._cache_report,removed_files=list(self._cache_report['removed_files']))

    def _validate_bam_request(self,object_id,reference,start,end,digest,budget):
        if (self.manifest.query!=(self.manifest.service,object_id,reference,start,end)
                or digest!=self.manifest.sha256 or budget<self.manifest.source_bytes):
            raise GeneWireError('InvalidQuery')

    def _bind_bam_workspace(self,target,workspace):
        if self.manifest.profile!='ImmutableBamObject':return
        cache=workspace.with_name(workspace.name+'.source')
        if cache==target or (self._cache_path is not None and self._cache_path!=cache):
            raise GeneWireError('InvalidQuery')
        self._cache_path=cache

    def _manage_source_cache(self,token,*,accepted,clean):
        if self.manifest.profile!='ImmutableBamObject':return None
        from ._source_cache import SourceCache, empty_report
        self._cache_report=empty_report()
        cache=SourceCache(self._cache_path,self.manifest,token,self._cache_report)
        try:
            cache.open(create=False,accepted=accepted,repair=clean and not accepted)
            return cache
        except BaseException as failure:
            cache.failed(str(failure) if isinstance(failure,GeneWireError) else 'StorageFailure')
            cache.close()
            raise

    def open(self, object_id, reference, start, end):
        if (any(type(n) is not int for n in (start,end))
                or (self.manifest.service, object_id, reference, start, end) != self.manifest.query):
            raise GeneWireError('InvalidQuery')
        with self._admission:
            if self._closed:raise GeneWireError('InvalidState')
            if self.manifest.profile=='ImmutableBamObject':
                if self._cache_path is None or any(not stream._closed for stream in self._streams):
                    raise GeneWireError('InvalidState')
                from ._source_cache import ImmutableStream, empty_report
                self._cache_report=empty_report()
                inner=ImmutableStream(self,self._cache_path,self.manifest,self._timeout_ms,self._cleanup_timeout,self._cache_report)
            else:inner=super().open(object_id, reference, start, end)
            stream=ManifestStream(inner,self.manifest)
            # Track the resource owner itself: the timer keeps an abandoned
            # immutable inner alive even if its integrity wrapper is dropped.
            self._streams.add(inner)
            return stream

    def close(self):
        error=None
        with self._admission:
            self._closed=True
            streams=tuple(self._streams)
        for stream in streams:
            try:stream.close()
            except GeneWireError as failure:error=error or failure
        try:super().close()
        except GeneWireError as failure:error=error or failure
        if error is not None:raise error


class ManifestStream(Stream):
    def __init__(self, inner, manifest):
        self._inner, self._manifest = inner, manifest
        self._region = (manifest.reference, manifest.start, manifest.end)
        self._full, self._chunk = hashlib.sha256(), hashlib.sha256()
        self._total = self._used = self._index = 0
        self._verified = False
        self._failure = None
        self._reader = threading.Lock()

    @property
    def network_attempted(self):
        return getattr(self._inner,'network_attempted',True)

    def _fail(self):
        self._failure = 'IntegrityFailed'
        self._inner.cancel()
        raise GeneWireError(self._failure)

    def read_chunk(self, max_bytes=256*1024):
        if not self._reader.acquire(blocking=False):
            raise GeneWireError('InvalidState')
        try:
            if self._failure:
                raise GeneWireError(self._failure)
            data = self._inner.read_chunk(max_bytes)
            manifest = self._manifest
            if not data:
                if self._total != manifest.source_bytes or self._full.hexdigest() != manifest.sha256:
                    self._fail()
                if self._used:
                    if self._index >= len(manifest.chunk_sha256) or self._chunk.hexdigest() != manifest.chunk_sha256[self._index]:
                        self._fail()
                    self._index += 1
                    self._used = 0
                if self._index != len(manifest.chunk_sha256):
                    self._fail()
                self._verified = True
                return data
            self._total += len(data)
            if self._total > manifest.source_bytes:
                self._fail()
            self._full.update(data)
            offset = 0
            while offset < len(data):
                count = min(len(data)-offset, manifest.chunk_bytes-self._used)
                self._chunk.update(data[offset:offset+count])
                offset += count
                self._used += count
                if self._used == manifest.chunk_bytes:
                    if self._index >= len(manifest.chunk_sha256) or self._chunk.hexdigest() != manifest.chunk_sha256[self._index]:
                        self._fail()
                    self._index += 1
                    self._chunk, self._used = hashlib.sha256(), 0
            return data
        finally:
            self._reader.release()

    def result(self):
        report = self._inner.result()
        if self._failure:
            report = replace(report, state='Failed', error=self._failure,
                             may_have_partial_output=report.bytes_delivered > 0)
        if self._verified:
            report = replace(report, source_consistency='TrustedManifest', integrity='Sha256AndChunksVerified')
        return report

    def finish(self):
        if self._failure:
            raise GeneWireError(self._failure)
        if not self._verified:
            raise GeneWireError('InvalidState')
        self._inner.finish()
        return self.result()

    def cancel(self):
        self._inner.cancel()

    def close(self):
        self._inner.close()
