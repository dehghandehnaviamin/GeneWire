"""Externally trusted, query-bound encoded BAM source manifests."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from . import Cancellation, GeneWireError
from . import recovery as store

MAX_MANIFEST_BYTES=128*1024


@dataclass(frozen=True)
class SourceManifest:
    profile: str
    source_version: str
    service: str
    object_id: str
    reference: str
    start: int
    end: int
    source_bytes: int
    sha256: str
    chunk_bytes: int
    chunk_sha256: tuple[str,...]
    object_url: str | None = None
    etag: str | None = None

    def validate(self,expected_version=None):
        if (self.profile not in ('HtsgetBamRegional','ImmutableBamObject')
                or not all(store._valid_text(v) for v in (self.source_version,self.service,self.object_id,self.reference))
                or self.object_id in ('.','..') or self.reference=='*'
                or any(type(n) is not int or not 0<=n<=2**32-1 for n in (self.start,self.end))
                or self.start>=self.end or type(self.source_bytes) is not int or not 0<self.source_bytes<=2**63-1
                or type(self.chunk_bytes) is not int or not 65536<=self.chunk_bytes<=16*1024**2
                or self.chunk_bytes%65536 or not store._digest(self.sha256)
                or type(self.chunk_sha256) is not tuple or not 1<=len(self.chunk_sha256)<=1024
                or len(self.chunk_sha256)!=(self.source_bytes+self.chunk_bytes-1)//self.chunk_bytes
                or not all(store._digest(v) for v in self.chunk_sha256)
                or (expected_version is not None and expected_version!=self.source_version)):
            raise GeneWireError('InvalidQuery')
        try:
            service=urlsplit(self.service)
            service.port
        except ValueError:raise GeneWireError('InvalidQuery') from None
        if (service.scheme not in ('http','https') or not service.hostname or service.username is not None
                or service.password is not None or service.query or service.fragment or not service.path.endswith('/')):
            raise GeneWireError('InvalidQuery')
        if self.profile=='HtsgetBamRegional':
            if self.object_url is not None or self.etag is not None:raise GeneWireError('InvalidQuery')
        else:
            if not store._valid_text(self.object_url) or type(self.etag) is not str or not 2<=len(self.etag)<=512:
                raise GeneWireError('InvalidQuery')
            if (not self.etag.startswith('"') or not self.etag.endswith('"')
                    or any(c=='"' or not 33<=ord(c)<=126 for c in self.etag[1:-1])):
                raise GeneWireError('InvalidQuery')
            try:locator=urlsplit(self.object_url)
            except ValueError:raise GeneWireError('InvalidQuery') from None
            if (locator.scheme not in ('http','https') or not locator.hostname or locator.username is not None
                    or locator.password is not None or locator.fragment):raise GeneWireError('InvalidQuery')
            try:locator.port
            except ValueError:raise GeneWireError('InvalidQuery') from None
        return self

    @property
    def identity(self):
        # Locators/ETags may be refreshed only through a newly trusted manifest;
        # chunk/full digests remain authoritative across locator rotation.
        return hashlib.sha256(json.dumps([1,self.profile,self.source_version,self.service,self.object_id,
            self.reference,self.start,self.end,self.source_bytes,self.sha256,self.chunk_bytes,self.chunk_sha256],
            ensure_ascii=True,separators=(',',':')).encode()).hexdigest()

    @property
    def query(self):return self.service,self.object_id,self.reference,self.start,self.end

    def as_dict(self):
        source=dict(bytes=self.source_bytes,sha256=self.sha256,chunk_bytes=self.chunk_bytes,chunk_sha256=list(self.chunk_sha256))
        if self.profile=='ImmutableBamObject':source.update(object_url=self.object_url,etag=self.etag)
        return dict(version=1,profile=self.profile,source_version=self.source_version,
            query=dict(service=self.service,object_id=self.object_id,reference=self.reference,start=self.start,end=self.end),source=source)


def private_json(path,limit=MAX_MANIFEST_BYTES):
    try:
        with store._private_open(Path(path)) as file:
            if os.fstat(file.fileno()).st_size>limit:raise ValueError('budget')
            data=file.read(limit+1)
        if len(data)>limit:raise ValueError('budget')
        return json.loads(data,object_pairs_hook=store._unique_pairs)
    except (OSError,ValueError,TypeError,UnicodeError,RecursionError,GeneWireError):
        raise GeneWireError('InvalidQuery') from None


def load_manifest(path,*,expected_version=None):
    try:
        data=private_json(path)
        if (type(data) is not dict or set(data)!={'version','profile','source_version','query','source'}
                or type(data['version']) is not int or data['version']!=1):raise ValueError('schema')
        query,source=data['query'],data['source']
        if type(query) is not dict or set(query)!={'service','object_id','reference','start','end'}:raise ValueError('query')
        expected={'bytes','sha256','chunk_bytes','chunk_sha256'}
        if data['profile']=='ImmutableBamObject':expected|={'object_url','etag'}
        if type(source) is not dict or set(source)!=expected or type(source['chunk_sha256']) is not list:raise ValueError('source')
        return SourceManifest(data['profile'],data['source_version'],**query,source_bytes=source['bytes'],sha256=source['sha256'],
            chunk_bytes=source['chunk_bytes'],chunk_sha256=tuple(source['chunk_sha256']),
            object_url=source.get('object_url'),etag=source.get('etag')).validate(expected_version)
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        raise GeneWireError('InvalidQuery') from None


def produce_manifest(source,output,*,service,object_id,reference,start,end,descriptor,
                     max_source_bytes=1024**3,expected_sha256=None,cancellation=None):
    token=cancellation if cancellation is not None else Cancellation()
    if not isinstance(token,Cancellation) or type(max_source_bytes) is not int or not 0<max_source_bytes<=2**63-1:
        raise GeneWireError('InvalidQuery')
    if expected_sha256 is not None and not store._digest(expected_sha256):
        raise GeneWireError('InvalidQuery')
    if (type(descriptor) is not dict or set(descriptor)-{'version','profile','source_version','chunk_bytes','object_url','etag'}
            or not {'version','profile','source_version'}<=descriptor.keys()
            or type(descriptor['version']) is not int or descriptor['version']!=1):raise GeneWireError('InvalidQuery')
    chunk_bytes=descriptor.get('chunk_bytes',4*1024**2)
    parameters=dict(profile=descriptor['profile'],source_version=descriptor['source_version'],service=service,
                    object_id=object_id,reference=reference,start=start,end=end,chunk_bytes=chunk_bytes,
                    object_url=descriptor.get('object_url'),etag=descriptor.get('etag'))
    SourceManifest(**parameters,source_bytes=1,sha256='0'*64,chunk_sha256=('0'*64,)).validate()
    result=dict(state='Failed',error=None,output_committed=False,sync_confirmed=False,cleanup_complete=True,
                source_bytes=0,chunks=0,identity=None)
    staging=None
    try:
        token._check();total=0;full=hashlib.sha256();chunk=hashlib.sha256();used=0;digests=[]
        with store._private_open(Path(source)) as file:
            before=os.fstat(file.fileno())
            if not 0<before.st_size<=max_source_bytes or (before.st_size+chunk_bytes-1)//chunk_bytes>1024:
                raise GeneWireError('ResourceLimit')
            while data:=file.read(min(65536,chunk_bytes-used)):
                token._check();total+=len(data)
                if total>max_source_bytes:raise GeneWireError('ResourceLimit')
                full.update(data);chunk.update(data);used+=len(data)
                if used==chunk_bytes:
                    digests.append(chunk.hexdigest());chunk=hashlib.sha256();used=0
            after=os.fstat(file.fileno())
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or total!=after.st_size:
                raise GeneWireError('IntegrityFailed')
        if used:digests.append(chunk.hexdigest())
        manifest=SourceManifest(**parameters,source_bytes=total,sha256=full.hexdigest(),chunk_sha256=tuple(digests)).validate()
        if expected_sha256 is not None and manifest.sha256 != expected_sha256:
            raise GeneWireError('IntegrityFailed')
        payload=(json.dumps(manifest.as_dict(),sort_keys=True)+'\n').encode()
        if len(payload)>MAX_MANIFEST_BYTES:raise GeneWireError('ResourceLimit')
        target=Path(output).absolute();parent=target.parent.resolve(strict=True);target=parent/target.name
        fd,name=tempfile.mkstemp(prefix='.genewire-manifest-',suffix='.partial',dir=parent);staging=Path(name)
        with os.fdopen(fd,'wb') as file:
            if file.write(payload)!=len(payload):raise OSError('short manifest write')
            file.flush();os.fsync(file.fileno())
        result.update(source_bytes=total,chunks=len(digests),identity=manifest.identity)
        token._commit(lambda:os.link(staging,target,follow_symlinks=False));result['output_committed']=True
        staging.unlink();staging=None
        store._sync_dir(parent)
        result.update(state='ManifestCreated',sync_confirmed=True,source_bytes=total,chunks=len(digests),identity=manifest.identity)
    except FileExistsError:result['error']='DestinationExists'
    except GeneWireError as failure:result['error']=str(failure)
    except (OSError,ValueError):result.update(error='StorageFailure',cleanup_complete=False)
    finally:
        if staging is not None:
            try:staging.unlink(missing_ok=True)
            except OSError:result['cleanup_complete']=False
    return result
