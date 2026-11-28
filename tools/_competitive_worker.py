"""One independent HTSlib baseline process; original synthetic loopback inputs."""
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.request

import pysam


def run(kind, config):
    target = Path(config['destination'])
    if os.path.lexists(target):
        raise RuntimeError('destination exists')
    fd, staging = tempfile.mkstemp(prefix='.baseline-', suffix='.partial', dir=target.parent)
    os.close(fd)
    downloaded = target.parent / 'download.bam'
    try:
        if kind == 'full_copy':
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(config['data_url'], timeout=60) as response, downloaded.open('xb') as output:
                while data := response.read(65536):
                    output.write(data)
            source = pysam.AlignmentFile(str(downloaded), 'rb', threads=1)
        elif kind == 'indexed_remote':
            source = pysam.AlignmentFile(config['data_url'], 'rb',
                                         index_filename=config['data_url']+'.bai', threads=1)
        elif kind == 'htslib_htsget':
            source = pysam.AlignmentFile(config['ticket_url'], 'rb', threads=1)
        else:
            raise ValueError('unknown baseline')
        reference, start, end = config['reference'], config['start'], config['end']
        with source:
            records = source.fetch(reference, start, end) if kind == 'indexed_remote' else source
            with pysam.AlignmentFile(staging, 'wb', template=source, threads=1) as output:
                for record in records:
                    if (not record.is_unmapped and record.reference_name == reference
                            and record.reference_start < end and record.reference_end > start):
                        output.write(record)
        # Match fetch's no-overwrite acceptance. No durable-recovery/fsync claim.
        os.link(staging, target, follow_symlinks=False)
        return {'ok': True}
    finally:
        Path(staging).unlink(missing_ok=True)
        downloaded.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        result = run(sys.argv[1], json.loads(Path(sys.argv[2]).read_text()))
    except Exception:
        result = {'ok': False, 'error': 'BaselineFailed'}
    print(json.dumps(result))
    raise SystemExit(0 if result['ok'] else 1)
