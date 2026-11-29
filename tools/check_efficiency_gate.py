"""Require complete frozen-baseline M11 studies, without inventing advantages."""
import argparse
import hashlib
import json
from pathlib import Path

from _evidence import source_hashes
from check_release import require


def matrix(rows, dimensions, repetitions, warmups):
    expected={(*cell,repeat) for cell in dimensions for repeat in range(-warmups,repetitions)}
    observed=[(*key,row['repeat']) for key,row in rows]
    require(len(observed)==len(expected) and set(observed)==expected,'M11 matrix cells/repetitions missing or duplicated')
    require(all(row['warmup']==(row['repeat']<0) for _,row in rows),'M11 warmup classification mismatch')


def check(directory,qualification):
    hashes=source_hashes();root=Path(__file__).resolve().parents[1]
    names=('reference-build','reference-truth','frozen-baseline','efficiency','components','lifecycle-costs')
    reports={name:json.loads((directory/(name+'.json')).read_text()) for name in names}
    package=json.loads(qualification.read_text())
    require(package['successful'] and package['version']=='0.2.0a1','wrong fixed baseline')
    for name,report in reports.items():require(report['successful'],'failed M11 report: '+name)
    require(reports['reference-build']['builder_sha256']==hashes['tools/build_samtools.py'],'builder drift')
    build=reports['reference-build']
    require(build['samtools']==build['htslib']=='1.25' and build['http_enabled'] and build['libdeflate_enabled'],
            'reference version/features mismatch')
    reference=reports['reference-truth']
    require(reference['implementation_file_sha256']==hashes and len(reference['observations'])==14,'reference truth missing/source mismatch')
    require(reference['binary_sha256']==reports['reference-build']['binary_sha256'],'reference binary drift')
    require(reports['frozen-baseline']['artifacts']==package['artifacts'],'public baseline drift')
    for name in ('efficiency','components','lifecycle-costs'):
        report=reports[name]
        require(report.get('measurement_file_sha256',report.get('implementation_file_sha256'))==hashes,'M11 source mismatch: '+name)
        client=report['qualified_client']
        require(client['installed']['version']=='0.2.0a1' and client['artifacts']==package['artifacts']
                and client['qualification_inputs']==package['implementation_file_sha256'],'installed baseline mismatch')
        require(report['repetitions']>=10 and report['warmups']>=2,'insufficient M11 repetitions')
    efficiency=reports['efficiency'];components=reports['components'];lifecycle=reports['lifecycle-costs']
    require(efficiency['qualifying_matrix'] and len(efficiency['observations'])>=288,'six-client matrix incomplete')
    require(components['qualifying_component_matrix'] and len(components['observations'])>=144
            and len(components['controls'])==43,'component matrix incomplete')
    require(lifecycle['qualifying_lifecycle_matrix'] and len(lifecycle['observations'])>=264,'lifecycle matrix incomplete')
    clients=('genewire','htslib_htsget','indexed_remote','full_copy','samtools_indexed_remote','samtools_htsget')
    matrix([((x['source_records'],x['profile'],x['kind']),x) for x in efficiency['observations']],
           [(n,p,k) for n in (100000,1000000) for p in ('fast','paced') for k in clients],
           efficiency['repetitions'],efficiency['warmups'])
    matrix([((x['query'],x['kind']),x) for x in components['observations']],
           [(q,k) for q in ('one-percent','half','remaining','full')
            for k in ('python_loop','pysam_dispatch','samtools_scan')],components['repetitions'],components['warmups'])
    life_cells=[]
    for chunk in (65536,4*1024**2):
        for mode in ('interrupted','uninterrupted'):
            labels=(('interrupted','resumed') if mode=='interrupted' else ('fresh',))
            for label in (*labels,'accepted-retry','inspect','clean','released-retry'):
                life_cells.append((chunk,mode,label))
    matrix([((x['chunk_bytes'],x['mode'],x['label']),x) for x in lifecycle['observations']],
           life_cells,lifecycle['repetitions'],lifecycle['warmups'])
    for name in ('efficiency','components'):
        report=reports[name]
        require(report['standalone_build']==reports['reference-build'],'standalone build identity drift')
        require(all(x['ok'] and x['output_correct'] and x['header_matched'] and x['measurement_complete']
                    and x['sampled_client_tree_peak_rss_bytes']>0
                    and x['expected_records']==x['observed_records']
                    and x['expected_record_sha256']==x['observed_record_sha256'] for x in report['observations']),
                'invalid output/measurement: '+name)
    require(all(x['output_and_reuse_correct'] and x['measurement_complete'] for x in lifecycle['observations']),
            'lifecycle output/reuse/measurement failure')
    for name,filename in (('efficiency','bam-efficiency-v2.md'),('components','bam-components.md'),
                          ('lifecycle-costs','bam-components.md')):
        require(reports[name]['protocol_sha256']==hashlib.sha256((root/'docs/benchmarks'/filename).read_bytes()).hexdigest(),
                'protocol drift: '+name)
    require(efficiency['base_protocol_sha256']==hashlib.sha256((root/'docs/benchmarks/bam-efficiency.md').read_bytes()).hexdigest(),
            'base protocol drift')
    return dict(successful=True,implementation_file_sha256=hashes,
        input_report_sha256={name+'.json':hashlib.sha256((directory/(name+'.json')).read_bytes()).hexdigest() for name in names},
        scope='M11 measurement gates only; no product optimization, benefit label or M12/M13 exit',
        observations={name:len(reports[name]['observations']) for name in ('reference-truth','efficiency','components','lifecycle-costs')})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('reports','qualification-report','report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();report=check(args.reports,args.qualification_report)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print('Complete source-bound M11 measurement gates passed')
