"""Exact original BAM edge cases and real HTTP paths for the standalone reference."""
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import pysam

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from test_bam_semantics import write_fixture,CASES,records
from _competitive_support import fixture,server,truth
from _evidence import source_hashes


def run(binary,build_report,external):
    hashes=source_hashes();build=json.loads(build_report.read_text())
    if (not build['successful'] or build['samtools']!='1.25' or build['htslib']!='1.25'
            or build['binary_sha256']!=hashlib.sha256(binary.read_bytes()).hexdigest()
            or build['builder_sha256']!=hashes['tools/build_samtools.py']):
        raise ValueError('standalone reference provenance mismatch')
    observations=[]
    with TemporaryDirectory(prefix='genewire-samtools-truth-') as directory:
        base=Path(directory);source=base/'edge.bam';write_fixture(source);pysam.index(str(source))
        original=records(source)
        with pysam.AlignmentFile(source,'rb') as bam:header=bam.header.to_dict()
        for case,reference,start,end,expected in CASES:
            target=base/'output.bam'
            result=subprocess.run([str(binary),'view','--no-PG','-@','0','-b','-F','4','-o',str(target),
                str(source),f'{reference}:{start+1}-{end}'],capture_output=True,timeout=30)
            if result.returncode:raise ValueError('standalone semantic control failed')
            observed=records(target)
            if (Counter(x.split('\t')[0] for x in observed)!=Counter(expected)
                    or Counter(observed)!=Counter(x for x in original if x.split('\t')[0] in expected)):
                raise ValueError('standalone full-field/multiplicity mismatch')
            with pysam.AlignmentFile(target,'rb') as bam:
                if bam.header.to_dict()!=header:raise ValueError('standalone header mismatch')
            observations.append(dict(case=case,path='standalone_indexed_local',
                full_fields_and_multiplicity=True,header_matched=True));target.unlink()
        service_root=base/'service';(service_root/'data').mkdir(parents=True)
        source=service_root/'data/synthetic.bam';fixture(source,100000)
        start,end=250000,260000;expected=truth(source,start,end)
        with pysam.AlignmentFile(source,'rb') as bam:header=bam.header.to_dict()
        with server(external,service_root,'fast') as (origin,meter,process):
            for kind in ('indexed_remote','htsget'):
                meter.reset();target=base/'remote.bam'
                command=[str(binary),'view','--no-PG','-@','0','-b','-F','4','-o',str(target)]
                if kind=='indexed_remote':
                    command+=['-X',origin+meter.data_path,origin+meter.data_path+'.bai',f'chrSynthetic:{start+1}-{end}']
                else:
                    expression=f'ncigar > 0 && refid == 0 && pos <= {end} && endpos > {start}'
                    command+=['-e',expression,origin+f'/reads/synthetic?format=BAM&referenceName=chrSynthetic&start={start}&end={end}']
                result=subprocess.run(command,capture_output=True,timeout=60)
                if result.returncode or truth(target)!=expected:raise ValueError('standalone HTTP record truth mismatch')
                with pysam.AlignmentFile(target,'rb') as bam:
                    if bam.header.to_dict()!=header:raise ValueError('standalone HTTP header mismatch')
                observations.append(dict(case='remote-'+kind,path='standalone_'+kind,
                    full_record_count_and_digest_matched=True,header_matched=True,**meter.snapshot()));target.unlink()
    if source_hashes()!=hashes:raise RuntimeError('reference truth source changed')
    return dict(successful=True,scope='standalone baseline correctness; no comparative timings or M11 exit',
        binary_sha256=build['binary_sha256'],source_archive_sha256=build['source_archive_sha256'],
        build_report_sha256=hashlib.sha256(build_report.read_bytes()).hexdigest(),
        implementation_file_sha256=hashes,observations=observations)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('binary','build-report','server','report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();report=run(args.binary.resolve(),args.build_report,args.server.resolve())
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(f"Standalone reference truth: {len(report['observations'])} original semantic/HTTP observations passed")
