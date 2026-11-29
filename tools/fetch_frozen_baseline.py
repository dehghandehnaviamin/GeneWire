"""Recreate the exact platform-specific M10 bundle from immutable public bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request


def verified_read(url,item):
    with urllib.request.urlopen(url,timeout=120) as response:
        payload=response.read(item['bytes']+1)
    if len(payload)!=item['bytes'] or hashlib.sha256(payload).hexdigest()!=item['sha256']:
        raise ValueError('public baseline byte/hash mismatch')
    return payload


def fetch(qualification,output):
    package=json.loads(qualification.read_text())
    if not package['successful'] or package['version']!='0.2.0a1':
        raise ValueError('expected original qualified M10 package')
    items=package['artifacts']
    if (len(items)!=4 or any(Path(x['name']).name!=x['name'] for x in items)
            or items[-1]['name']!='SHA256SUMS'):
        raise ValueError('unexpected baseline manifest')
    repository=Path(__file__).resolve().parents[1];output=output.resolve()
    if output==repository or output.is_relative_to(repository) or output.exists():
        raise ValueError('baseline output must be new and outside checkout')
    with urllib.request.urlopen('https://pypi.org/pypi/genewire/0.2.0a1/json',timeout=30) as response:
        metadata=response.read(128*1024+1)
    if len(metadata)>128*1024:raise ValueError('registry metadata budget')
    metadata=json.loads(metadata)
    files={}
    for item in items[:-1]:
        if item['name']=='analysis-requirements.txt':
            url='https://github.com/dehghandehnaviamin/GeneWire/releases/download/v0.2.0a1/'+item['name']
        else:
            candidates=[x for x in metadata['urls'] if x['filename']==item['name']
                        and x['digests']['sha256']==item['sha256'] and x['size']==item['bytes']
                        and x['url'].startswith('https://files.pythonhosted.org/')]
            if len(candidates)!=1:raise ValueError('public registry identity mismatch')
            url=candidates[0]['url']
        files[item['name']]=verified_read(url,item)
    checksums=''.join(x['sha256']+'  '+x['name']+'\n' for x in items[:-1]).encode()
    if len(checksums)!=items[-1]['bytes'] or hashlib.sha256(checksums).hexdigest()!=items[-1]['sha256']:
        raise ValueError('original platform checksum manifest mismatch')
    files['SHA256SUMS']=checksums
    output.mkdir(mode=0o700)
    for name,payload in files.items():(output/name).write_bytes(payload)
    return dict(successful=True,version=package['version'],artifacts=items,
                package_qualification_sha256=hashlib.sha256(qualification.read_bytes()).hexdigest(),
                scope='exact original platform bundle; checksum manifest reconstructed byte-identically from original qualification; no new product qualification')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('qualification-report','output','report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();report=fetch(args.qualification_report,args.output)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print('Exact public M10 baseline bundle verified:',len(report['artifacts']),'files')
