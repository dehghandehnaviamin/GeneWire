"""Assemble unchanged qualified distributions; never rebuild a published identity."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import zipfile
from tempfile import TemporaryDirectory

REPOSITORY='dehghandehnaviamin/GeneWire'


def require(value,message):
    if not value:raise ValueError(message)


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def publication_features(package):
    observations=package['observations'];features=[]
    if observations.get('batch_demo',{}).get('complete_analysis'):features.append('independent_batch')
    if observations.get('demo',{}).get('manifest_verified'):features.append('trusted_source_manifest')
    if observations.get('resume_demo',{}).get('full_record_digest_matched'):features.append('immutable_source_resume')
    return sorted(features)


def gh(path):
    result=subprocess.run(['gh','api','repos/'+REPOSITORY+'/'+path],capture_output=True,timeout=120)
    require(result.returncode==0,'GitHub artifact/metadata request failed')
    return result.stdout


def inspect_registry(version,expected):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open('https://pypi.org/pypi/genewire/'+version+'/json',timeout=30) as response:
            data=json.load(response)
    except urllib.error.HTTPError as failure:
        status=failure.code
        failure.close()
        if status==404:return False
        raise RuntimeError('registry verification unavailable') from None
    actual={entry['filename']:entry['digests']['sha256'] for entry in data['urls']}
    require(actual==expected,'existing registry version has different files/bytes')
    return True


def prepare(run_id,output,*,bundle_root=None,registry=True):
    root=Path(__file__).resolve().parents[1]
    summary_path=root/'docs/project/evidence'/('ci-'+str(run_id))/'summary.json'
    summary=json.loads(summary_path.read_text());revision=summary['source_commit']
    require(re.fullmatch('[0-9a-f]{40}',revision) is not None,'invalid qualification revision')
    require(summary['workflow_conclusion']=='success' and summary['workflow_run_id']==run_id,'qualification is not successful')
    run=json.loads(gh('actions/runs/'+str(run_id)))
    require(run['conclusion']=='success' and run['head_sha']==revision,'workflow source/conclusion changed')
    for name,expected in summary['implementation_file_sha256'].items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts,'unsafe source path')
        actual=subprocess.check_output(['git','show',revision+':'+name],cwd=root)
        require(hashlib.sha256(actual).hexdigest()==expected,'qualified source differs from Git history')
    output.mkdir(mode=0o700,exist_ok=False);distributions=output/'distributions';distributions.mkdir()
    versions=set();selected=[];platforms=[];features=None
    with TemporaryDirectory(prefix='genewire-publication-') as directory:
        temporary=Path(directory)
        for job in summary['jobs']:
            runner=job['runner'];reports=root/'docs/project/evidence'/('ci-'+str(run_id))
            require(job['conclusion']=='success','runner did not pass')
            for name,expected in job['archived_report_sha256'].items():require(digest(reports/name)==expected,'archived report changed')
            release=json.loads((reports/(runner+'-release.json')).read_text())
            require(release['successful'] and release['implementation_file_sha256']==summary['implementation_file_sha256'],'release/source gate mismatch')
            for name,expected in release['input_report_sha256'].items():require(digest(reports/(runner+'-'+name))==expected,'raw composite report hash mismatch')
            advisory=json.loads((reports/(runner+'-advisories.json')).read_text())
            age=(datetime.now(timezone.utc)-datetime.fromisoformat(advisory['checked_at_utc'])).total_seconds()
            require(advisory['successful'] and not advisory['findings'] and -300<=age<=86400,'advisory evidence is not current/clean')
            package=json.loads((reports/(runner+'-package.json')).read_text());versions.add(package['version'])
            observed_features=publication_features(package)
            if features is None:features=observed_features
            else:require(features==observed_features,'installed features differ across runners')
            require(package['successful'] and package['rustc']['release']=='1.93.0','package/compiler qualification failed')
            if bundle_root is None:
                artifact=next(a for a in job['artifacts'] if a['name'].startswith('alpha-candidate-'))
                metadata=json.loads(gh('actions/artifacts/'+str(artifact['id'])))
                require(not metadata['expired'] and metadata['workflow_run']['head_sha']==revision,'artifact expired/source changed')
                payload=gh('actions/artifacts/'+str(artifact['id'])+'/zip')
                require(hashlib.sha256(payload).hexdigest()==artifact['github_archive_sha256'],'artifact ZIP digest mismatch')
                archive=temporary/(runner+'.zip');archive.write_bytes(payload)
                folder=temporary/runner;folder.mkdir()
                with zipfile.ZipFile(archive) as zip:
                    require(all(Path(n).name==n for n in zip.namelist()),'unsafe artifact path')
                    zip.extractall(folder)
            else:folder=bundle_root/runner
            for item in package['artifacts']:
                require(Path(item['name']).name==item['name'],'unsafe artifact filename')
                source=folder/item['name'];require(digest(source)==item['sha256'],'qualified distribution bytes changed')
                if source.suffix=='.whl' or (source.name.endswith('.tar.gz') and runner=='ubuntu'):
                    shutil.copyfile(source,distributions/source.name);selected.append(item)
                elif source.name=='analysis-requirements.txt':
                    requirements=output/source.name
                    if requirements.exists():require(digest(requirements)==item['sha256'],'analysis lock differs across runners')
                    else:shutil.copyfile(source,requirements)
            platforms.append(dict(runner=runner,python=package['python'],platform=package['platform'],rustc=package['rustc']))
    require(len(versions)==1 and len(selected)==3,'expected two wheels and one qualified source archive')
    version=versions.pop();require(re.fullmatch(r'\d+\.\d+\.\d+a\d+',version) is not None,'not an alpha candidate')
    expected={item['name']:item['sha256'] for item in selected}
    existing=inspect_registry(version,expected) if registry else None
    provenance=dict(version=version,qualified_source_commit=revision,qualification_run=run_id,
                    qualification_summary_sha256=digest(summary_path),distributions=selected,platforms=platforms,
                    analysis_requirements_sha256=digest(output/'analysis-requirements.txt'),
                    registry_already_published=existing,method='unchanged qualified artifact selection; Ubuntu source archive; no build or version rewrite')
    if features:provenance['verified_features']=features
    (output/'release-provenance.json').write_text(json.dumps(provenance,indent=2)+'\n')
    files=[*sorted(distributions.iterdir()),output/'analysis-requirements.txt',output/'release-provenance.json']
    (output/'SHA256SUMS').write_text(''.join(digest(p)+'  '+('distributions/' if p.parent==distributions else '')+p.name+'\n' for p in files))
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as result:
            result.write('version='+version+'\nalready_published='+str(existing is True).lower()+'\n')
    return provenance


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run-id',type=int,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--local-bundles',type=Path)
    args=parser.parse_args();report=prepare(args.run_id,args.output.resolve(),bundle_root=args.local_bundles.resolve() if args.local_bundles else None)
    print('Qualified unchanged alpha distributions ready: '+report['version'])
