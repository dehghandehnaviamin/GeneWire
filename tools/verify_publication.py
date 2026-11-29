"""Verify public PyPI bytes and an independently installed console lifecycle."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import urllib.error
import urllib.parse
import urllib.request
import venv

from prepare_publication import require, publication_features


def run(provenance_path,requirements):
    root=Path(__file__).resolve().parents[1]
    provenance=json.loads(provenance_path.read_text());version=provenance['version']
    summary_path=root/'docs/project/evidence'/('ci-'+str(provenance['qualification_run']))/'summary.json'
    require(hashlib.sha256(summary_path.read_bytes()).hexdigest()==provenance['qualification_summary_sha256'],'qualification summary changed')
    summary=json.loads(summary_path.read_text())
    job=summary['jobs'][0]
    package_name=job['runner']+'-package.json'
    package_path=summary_path.parent/package_name
    require(hashlib.sha256(package_path.read_bytes()).hexdigest()==job['archived_report_sha256'][package_name],'qualified feature evidence changed')
    features=publication_features(json.loads(package_path.read_text()))
    require(provenance.get('verified_features',[])==features,'publication feature provenance changed')
    expected={}
    for job in summary['jobs']:
        for item in job['artifact_files']:
            if item['name'].endswith('.whl') or (job['runner']=='ubuntu' and item['name'].endswith('.tar.gz')):
                expected[item['name']]=item['sha256']
    require(expected=={item['name']:item['sha256'] for item in provenance['distributions']},'publication provenance changed')
    require(hashlib.sha256(requirements.read_bytes()).hexdigest()==provenance['analysis_requirements_sha256'],'analysis lock changed')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));deadline=time.monotonic()+120
    while True:
        try:
            request=urllib.request.Request('https://pypi.org/pypi/genewire/'+version+'/json',headers={'Cache-Control':'no-cache'})
            with opener.open(request,timeout=30) as response:data=json.load(response)
            break
        except urllib.error.HTTPError as failure:
            if failure.code!=404 or time.monotonic()>=deadline:raise RuntimeError('published registry version unavailable') from None
            time.sleep(5)
    require({entry['filename']:entry['digests']['sha256'] for entry in data['urls']}==expected,'public registry files/bytes mismatch')
    public_files=[]
    for item in data['urls']:
        require(urllib.parse.urlsplit(item['url']).hostname=='files.pythonhosted.org','unexpected distribution host')
        sha=hashlib.sha256();size=0
        with opener.open(item['url'],timeout=60) as response:
            while chunk:=response.read(65536):
                size+=len(chunk);require(size<=64*1024**2,'public distribution budget exceeded');sha.update(chunk)
        require(sha.hexdigest()==expected[item['filename']],'downloaded public bytes mismatch')
        public_files.append(dict(name=item['filename'],sha256=sha.hexdigest(),bytes=size))
    with TemporaryDirectory(prefix='genewire-public-install-') as directory:
        base=Path(directory);environment=base/'environment';venv.EnvBuilder(with_pip=False).create(environment)
        python=environment/'bin/python';command=environment/'bin/genewire'
        lock=base/'requirements.txt'
        lock.write_text('genewire[analysis]=='+version+' '+' '.join('--hash=sha256:'+value for value in expected.values())+'\n'+requirements.read_text())
        clean={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV') and not k.startswith('UV_')}
        clean['PYTHONNOUSERSITE']='1'
        result=subprocess.run([shutil.which('uv'),'--no-config','pip','install','--python',str(python),
            '--refresh-package','genewire',
            '--default-index','https://pypi.org/simple/','--only-binary',':all:','--require-hashes','-r',str(lock)],
            cwd=base,env=clean,capture_output=True,timeout=180)
        require(result.returncode==0,'isolated public installation failed')
        code="import genewire,sys;from pathlib import Path;assert Path(genewire.__file__).is_relative_to(Path(sys.prefix))"
        subprocess.run([str(python),'-c',code],cwd=base,env=clean,check=True,capture_output=True,timeout=15)
        displayed=subprocess.check_output([str(command),'--version'],cwd=base,env=clean,text=True,timeout=15).strip()
        require(displayed==version,'public installed version mismatch')
        result=subprocess.run([str(command),'demo','--directory',str(base/'synthetic')],cwd=base,env=clean,capture_output=True,timeout=300)
        require(result.returncode==0,'public installed lifecycle failed')
        demo=json.loads(result.stdout)
        require(demo['ok'] and demo['report']['records']==['B','C','D'] and demo['report']['new_requests_after_release']==0,'public installed truth/recovery mismatch')
        if 'trusted_source_manifest' in features:require(demo['report']['manifest_verified'],'public manifest workflow failed')
        for feature,operation in [('independent_batch','batch-demo'),('immutable_source_resume','resume-demo')]:
            if feature not in features:continue
            result=subprocess.run([str(command),operation,'--directory',str(base/operation)],cwd=base,env=clean,capture_output=True,timeout=300)
            require(result.returncode==0,'public installed additional workflow failed')
            workflow=json.loads(result.stdout);require(workflow['ok'],'public installed additional workflow incomplete')
            value=workflow['report']
            if feature=='independent_batch':require(value['complete_analysis'] and value['new_requests_on_retry']==0,'public batch truth mismatch')
            else:require(value['full_record_digest_matched'] and value['records']==8000 and value['bytes_reused']==65536
                         and value['new_network_bytes']==value['source_bytes']-65536 and value['new_requests_after_release']==0
                         and value['output_identity_preserved'],'public immutable resume truth mismatch')
    return dict(successful=True,version=version,qualified_source_commit=provenance['qualified_source_commit'],
        qualification_run=provenance['qualification_run'],public_files=public_files,
        platform=platform.platform(),python=platform.python_version(),installed_outside_checkout=True,
        installed_with_locked_hashes=True,synthetic_records=['B','C','D'],new_requests_after_release=0,
        verified_features=features,
        verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--provenance',type=Path,required=True)
    parser.add_argument('--requirements',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();report=run(args.provenance,args.requirements)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print('Public PyPI files, isolated installation and installed synthetic lifecycle verified')
