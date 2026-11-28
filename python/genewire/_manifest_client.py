"""Manifest integrity gates around the existing native htsget stream."""
from dataclasses import replace
import hashlib
import threading

from . import Client, GeneWireError, Stream
from .manifests import SourceManifest


class ManifestClient(Client):
    def __init__(self, manifest, destinations, **options):
        if not isinstance(manifest, SourceManifest):
            raise GeneWireError('InvalidQuery')
        manifest.validate()
        if manifest.profile != 'HtsgetBamRegional':
            # M10 supplies native immutable-object ranges; never silently treat
            # that object as an htsget server or replace its declared semantics.
            raise GeneWireError('Unsupported')
        super().__init__(manifest.service, destinations, **options)
        self.manifest = manifest
        self._service = manifest.service + '#manifest:' + manifest.identity

    def open(self, object_id, reference, start, end):
        if (self.manifest.service, object_id, reference, start, end) != self.manifest.query:
            raise GeneWireError('InvalidQuery')
        return ManifestStream(super().open(object_id, reference, start, end), self.manifest)


class ManifestStream(Stream):
    def __init__(self, inner, manifest):
        self._inner, self._manifest = inner, manifest
        self._region = (manifest.reference, manifest.start, manifest.end)
        self._full, self._chunk = hashlib.sha256(), hashlib.sha256()
        self._total = self._used = self._index = 0
        self._verified = False
        self._failure = None
        self._reader = threading.Lock()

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
