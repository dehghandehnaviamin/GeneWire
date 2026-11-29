"""Diagnostic only: complete local BAM scan, never an installed product worker."""
import json
from pathlib import Path
import sys
import time


def run(kind, source, target, reference, start, end):
    began = time.perf_counter_ns()
    import pysam
    imported = time.perf_counter_ns()
    # Match the product's admission before invoking an alternative dispatcher.
    with pysam.AlignmentFile(source, 'rb', threads=1) as bam:
        if not bam.is_bam or reference not in bam.references:
            raise ValueError('BAM/reference admission failed')
        tid = bam.get_tid(reference)
        admitted = time.perf_counter_ns()
        if kind == 'python_loop':
            with pysam.AlignmentFile(target, 'wb', template=bam, threads=1) as output:
                for record in bam:
                    if (not record.is_unmapped and record.reference_name == reference
                            and record.reference_start < end and record.reference_end is not None
                            and record.reference_end > start):
                        output.write(record)
        elif kind == 'pysam_dispatch':
            expression = f'ncigar > 0 && refid == {tid} && pos <= {end} && endpos > {start}'
            pysam.view('--no-PG', '-@', '0', '-b', '-F', '4', '-e', expression,
                       '-o', str(target), str(source), catch_stdout=False)
        else:
            raise ValueError('unknown component method')
    return dict(import_ns=imported-began, admission_ns=admitted-imported,
                combined_scan_filter_write_close_ns=time.perf_counter_ns()-admitted,
                ok=True)


if __name__ == '__main__':
    try:
        kind, source, target, reference, start, end, report = sys.argv[1:]
        result = run(kind, source, target, reference, int(start), int(end))
        Path(report).write_text(json.dumps(result)+'\n')
    except Exception:
        # No record/URL diagnostics; internal dispatch remains diagnostic only.
        raise SystemExit(1)
