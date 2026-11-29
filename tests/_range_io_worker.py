"""Inject one chunk-file write/flush/close failure in a fresh client process."""
import errno
import os
from pathlib import Path
import sys
from unittest.mock import patch
from genewire.cli import main

config,fault=sys.argv[1:];fds={};hit=False
original_open,original_fdopen=os.open,os.fdopen


def opened(path,*args,**kwargs):
    fd=original_open(path,*args,**kwargs);fds[fd]=Path(path);return fd


class Faulty:
    def __init__(self,file):self.file=file
    def __enter__(self):return self
    def __exit__(self,*args):
        global hit
        result=self.file.__exit__(*args)
        if fault=='close' and not hit:
            hit=True;raise OSError(errno.EIO,'synthetic close failure')
        return result
    def fileno(self):return self.file.fileno()
    def write(self,data):
        global hit
        if not hit and fault in ('short','enospc'):
            hit=True
            if fault=='enospc':raise OSError(errno.ENOSPC,'synthetic no space')
            return self.file.write(data[:-1])
        return self.file.write(data)
    def flush(self):
        global hit
        if not hit and fault=='flush':
            hit=True;raise OSError(errno.EIO,'synthetic flush failure')
        return self.file.flush()


def fdopened(fd,mode,*args,**kwargs):
    file=original_fdopen(fd,mode,*args,**kwargs);path=fds.get(fd)
    return Faulty(file) if mode=='wb' and path is not None and path.name=='chunk.partial' and path.parent.name.endswith('.source') else file


with patch('os.open',side_effect=opened),patch('os.fdopen',side_effect=fdopened):
    code=main(['recover','--config',config])
if not hit:raise RuntimeError('declared synthetic I/O failure was not reached')
raise SystemExit(code)
