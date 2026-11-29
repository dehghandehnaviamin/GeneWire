"""Fresh-client SIGKILL/EIO boundaries; no inherited Rust runtime or real data."""
import errno
import os
from pathlib import Path
import signal
import sys
from unittest.mock import patch

from genewire import recovery as store
from genewire._source_cache import SourceCache
from genewire.cli import main


config,point,mode,operation=sys.argv[1:]
hit=False;writing_identity=False;renamed=False;removed=False
fds={}
original_open=os.open;original_sync=os.fsync;original_replace=os.replace
original_unlink=os.unlink;original_dirsync=store._sync_dir
original_write=store._write_state;original_close=SourceCache.close


def trip(event):
    global hit
    if event==point and not hit:
        hit=True
        if mode=='kill':os.kill(os.getpid(),signal.SIGKILL)
        raise OSError(errno.EIO,'synthetic storage boundary')


def owned(path):return path.parent.name.endswith('.source')


def opened(path,*args,**kwargs):
    fd=original_open(path,*args,**kwargs);fds[fd]=Path(path);return fd


def synced(fd):
    path=fds.get(fd)
    name=None
    if path is not None and owned(path):
        if path.name=='state.tmp':name='CacheReceiptFileSync'
        elif path.name=='chunk.partial':name='ChunkFileSync'
    if name:trip(name+'Before')
    result=original_sync(fd)
    if name:trip(name+'After')
    return result


def replaced(source,target,*args,**kwargs):
    global renamed
    source,target=Path(source),Path(target);name=None
    if owned(target):
        if source.name=='state.tmp' and target.name=='state.json':name='CacheReceiptReplace'
        elif source.name=='chunk.partial' and target.name=='chunk-000000':name='ChunkRename'
    if name:trip(name+'Before')
    result=original_replace(source,target,*args,**kwargs)
    if name=='ChunkRename':renamed=True
    if name:trip(name+'After')
    return result


def unlinked(path,*args,**kwargs):
    global removed
    path=Path(path);match=owned(path) and path.name=='chunk-000000'
    if match:trip('CacheChunkUnlinkBefore')
    result=original_unlink(path,*args,**kwargs)
    if match:removed=True;trip('CacheChunkUnlinkAfter')
    return result


def dirsynced(path):
    path=Path(path);name=None
    if path.name.endswith('.source'):
        if writing_identity:name='CacheReceiptDirSync'
        elif operation=='recover' and renamed:name='ChunkDirSync'
        elif operation=='clean' and not list(path.glob('chunk-*')):name='CacheReleaseDirSync'
    elif (operation=='recover' and path==Path(config).parent.resolve()
          and (path/'job.source/state.json').exists() and not renamed):
        name='CacheParentDirSync'
    if name:trip(name+'Before')
    result=original_dirsync(path)
    if name:trip(name+'After')
    return result


def written(path,state):
    global writing_identity
    previous=writing_identity;writing_identity=Path(path).name.endswith('.source')
    try:return original_write(path,state)
    finally:writing_identity=previous


def closed(cache):
    if cache.lock is not None:trip('CacheLockCloseBefore')
    result=original_close(cache)
    trip('CacheLockCloseAfter')
    return result


with patch('os.open',side_effect=opened),patch('os.fsync',side_effect=synced),\
        patch('os.replace',side_effect=replaced),patch('os.unlink',side_effect=unlinked),\
        patch.object(store,'_sync_dir',side_effect=dirsynced),patch.object(store,'_write_state',side_effect=written),\
        patch.object(SourceCache,'close',closed):
    code=main([operation,'--config',config])
if not hit:raise RuntimeError('declared synthetic boundary was not reached')
raise SystemExit(code)
