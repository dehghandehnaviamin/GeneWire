"""Opaque immutable bytes only; diagnostic worker outside installed package."""
import hashlib
import json
from pathlib import Path
import sys


def run(config):
    from genewire import Client,Destination,GeneWireError
    origin=config['origin'];total=config['bytes'];chunk=config['chunk_bytes']
    options=dict(loopback_http_for_tests=origin.startswith('http:'))
    if config['ca']:options['additional_ca_pem']=Path(config['ca']).read_bytes()
    digest=hashlib.sha256();delivered=rust_copies=python_copies=peak=retries=requests=0
    with Client(origin+'/reads/',{origin:Destination(['127.0.0.1'])},**options) as client:
        for start in range(0,total,chunk):
            end=min(start+chunk,total)-1;requests+=1
            with client.open_range(origin+'/object','"transport-v1"',total,start,end) as stream:
                while data:=stream.read_chunk(256*1024):digest.update(data);delivered+=len(data)
                stream.finish()
            report=stream.result();memory=report.memory
            if not report.cleanup_complete or memory.current_payload_bytes!=0:
                raise RuntimeError('unconfirmed range cleanup')
            rust_copies+=memory.rust_output_copy_bytes;python_copies+=memory.python_output_copy_bytes
            peak=max(peak,memory.peak_payload_bytes);retries+=report.retries
    try:client.open_range(origin+'/object','"transport-v1"',total,0,total-1)
    except GeneWireError as failure:
        if str(failure)!='InvalidState':raise
    else:raise RuntimeError('request admission after client close')
    return dict(ok=delivered==total and digest.hexdigest()==config['sha256']
                and rust_copies==python_copies==total and retries==0 and peak<=2*1024**2,
        bytes=delivered,sha256=digest.hexdigest(),requests=requests,retries=retries,
        rust_output_copy_bytes=rust_copies,python_output_copy_bytes=python_copies,
        peak_native_payload_bytes=peak,closed_client_rejects_admission=True)


if __name__=='__main__':
    try:result=run(json.loads(Path(sys.argv[1]).read_text()))
    except Exception as failure:result=dict(ok=False,error=type(failure).__name__)
    print(json.dumps(result));raise SystemExit(0 if result['ok'] else 1)
