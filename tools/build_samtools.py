"""Build the pinned standalone BAM benchmark reference outside the checkout."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

SOURCE_URL='https://github.com/samtools/samtools/releases/download/1.25/samtools-1.25.tar.bz2'
SOURCE_SHA256='8bbd2b3cb447953149a74ab0b00e3ec4e88a789a27b8373a31fa6b5b2dee02b1'
SOURCE_BYTES=9521878
DIRECTORY='samtools-1.25'


def extract_source(data,output):
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        members=archive.getmembers()
        if len(members)>20000 or sum(m.size for m in members)>256*1024**2:
            raise ValueError('source extraction budget exceeded')
        for member in members:
            path=Path(member.name)
            if (path.is_absolute() or '..' in path.parts or not path.parts
                    or path.parts[0]!=DIRECTORY or not (member.isfile() or member.isdir())):
                raise ValueError('unsafe source archive entry')
        output.mkdir(mode=0o700,exist_ok=False)
        archive.extractall(output,filter='data')
        return len(members)


def run(source,output):
    if source.stat().st_size!=SOURCE_BYTES:
        raise ValueError('source digest mismatch')
    with source.open('rb') as archive:data=archive.read(SOURCE_BYTES+1)
    if len(data)!=SOURCE_BYTES or hashlib.sha256(data).hexdigest()!=SOURCE_SHA256:
        raise ValueError('source digest mismatch')
    repository=Path(__file__).resolve().parents[1]
    output=output.resolve()
    if output==repository or output.is_relative_to(repository):
        raise ValueError('external reference build must be outside checkout')
    compiler=shutil.which('cc')
    if compiler is None:raise ValueError('C compiler unavailable')
    def pkg(*arguments):
        return subprocess.check_output(['pkg-config',*arguments,'libdeflate'],text=True,timeout=30).strip()
    libdeflate=pkg('--modversion')
    cppflags=pkg('--cflags');ldflags=pkg('--libs-only-L')
    compiler_version=subprocess.check_output([compiler,'--version'],text=True,timeout=30).splitlines()[0]
    members=extract_source(data,output)
    root=output/DIRECTORY
    environment={'PATH':os.environ['PATH'],'LC_ALL':'C','LANG':'C','CC':compiler}
    configure=['./configure','--without-curses','--with-libdeflate',
               'CPPFLAGS='+cppflags,'LDFLAGS='+ldflags]
    for name,arguments,timeout in [('configure',configure,180),('build',['make','-j2','samtools'],900)]:
        with (output/(name+'.log')).open('wb') as log:
            subprocess.run(arguments,cwd=root,env=environment,stdout=log,
                           stderr=subprocess.STDOUT,check=True,timeout=timeout)
    binary=root/'samtools'
    version=subprocess.check_output([str(binary),'--version'],text=True,timeout=30)
    if (not version.startswith('samtools 1.25\nUsing htslib 1.25\n')
            or 'libdeflate=yes' not in version or 'libcurl=yes' not in version):
        raise ValueError('standalone reference version/features mismatch')
    # Preserve exact local diagnostics privately. Reports identify the portable
    # flag derivation and digest, not machine-specific include/library paths.
    (output/'version.txt').write_text(version)
    return dict(successful=True,source_url=SOURCE_URL,source_archive_sha256=SOURCE_SHA256,
        source_archive_bytes=len(data),source_members=members,
        binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        samtools='1.25',htslib='1.25',libdeflate=libdeflate,
        compiler=compiler_version,configure_options=['--without-curses','--with-libdeflate'],
        cppflags_method='pkg-config --cflags libdeflate',ldflags_method='pkg-config --libs-only-L libdeflate',
        resolved_configure_arguments_sha256=hashlib.sha256(json.dumps(configure).encode()).hexdigest(),
        build=['make','-j2','samtools'],http_enabled=True,libdeflate_enabled=True,
        raw_version_sha256=hashlib.sha256(version.encode()).hexdigest(),
        builder_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        scope='external standalone benchmark reference; no product distribution or comparative result',
        limits='observed system compiler/libcurl/libdeflate; source pin and exact binary hash, not bit-reproducible or general platform qualification; machine-specific flag values stay in private build logs')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True,help='Original pinned release archive')
    parser.add_argument('--output',type=Path,required=True,help='New directory outside checkout')
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();report=run(args.source,args.output)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print('Pinned standalone samtools/HTSlib 1.25 built with HTTP and libdeflate')
