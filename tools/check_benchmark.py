"""Repeated correctness-gated synthetic workflow measurements; no speed ranking."""
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pysam
from _evidence import source_hashes
from check_resources import run as opaque_run

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_bam_semantics import write_fixture
from test_python_stream import service
from test_cli import config


def record_digest(path):
    digest=hashlib.sha256();count=0
    with pysam.AlignmentFile(str(path),"rb") as source:
        for record in source:
            count+=1;digest.update((record.to_string()+"\n").encode())
    return count,digest.hexdigest()


def run(repetitions):
    opaque=[]
    for size in (1024**2,16*1024**2,64*1024**2):
        for repeat in range(repetitions):
            measured=opaque_run(size)
            opaque.append(dict(bytes=size,repeat=repeat,results=measured["results"]))
    bam=[]
    with TemporaryDirectory(prefix="genewire-benchmark-") as directory:
        parent=Path(directory);source=parent/"source.bam";rng=random.Random(20261128)
        alignments=[(f"record{i}",0,"chrSynthetic",i*10,"100M","".join(rng.choices("ACGT",k=100))) for i in range(60000)]
        write_fixture(source,alignments);pysam.index(str(source));data=source.read_bytes()
        truth=record_digest(source)
        if truth[0]!=60000:raise RuntimeError("generated fixture count mismatch")
        for repeat in range(repetitions):
            root=parent/f"run{repeat}";root.mkdir(mode=0o700)
            baseline=root/"indexed.bam"
            started=time.perf_counter_ns()
            child=subprocess.run([sys.executable,"-c",
                "import pysam,sys; pysam.view('-b','-o',sys.argv[2],sys.argv[1],'chrSynthetic:1-1000000',catch_stdout=False)",
                str(source),str(baseline)],capture_output=True,timeout=30)
            baseline_ns=time.perf_counter_ns()-started
            if child.returncode or record_digest(baseline)!=truth:raise RuntimeError("indexed baseline mismatch")
            with service(data) as (origin,seen,_):
                job=config(root,origin,data,start=0,end=1000000)
                samples=[]
                for phase,operation in (("fresh","recover"),("accepted_retry","recover"),("release","clean"),("released_retry","recover")):
                    before=len(seen);started=time.perf_counter_ns()
                    process=subprocess.run([sys.executable,"-m","genewire",operation,"--config",str(job)],capture_output=True,timeout=60)
                    elapsed=time.perf_counter_ns()-started
                    report=json.loads(process.stdout)
                    if process.returncode or not report["ok"]:raise RuntimeError("BAM workflow failed")
                    if phase!="fresh" and len(seen)!=before:raise RuntimeError("retained result unexpectedly fetched input")
                    samples.append(dict(phase=phase,elapsed_ns=elapsed,new_requests=len(seen)-before,
                                        output_bytes=(root/"output.bam").stat().st_size,
                                        report=report))
                if record_digest(root/"output.bam")!=truth:raise RuntimeError("BAM oracle mismatch")
                bam.append(dict(repeat=repeat,source_bytes=len(data),records=truth[0],record_sha256=truth[1],
                                indexed_local_baseline_elapsed_ns=baseline_ns,samples=samples))
    summaries=[]
    for size in (1024**2,16*1024**2,64*1024**2):
        for retained in (False,True):
            values=[r["elapsed_ns"] for item in opaque if item["bytes"]==size for r in item["results"] if r["retained_by_caller"]==retained]
            summaries.append(dict(workflow="opaque_transport",bytes=size,retained_by_caller=retained,
                                  repetitions=len(values),minimum_ns=min(values),median_ns=statistics.median(values),maximum_ns=max(values)))
    for phase in ("fresh","accepted_retry","release","released_retry"):
        values=[sample["elapsed_ns"] for item in bam for sample in item["samples"] if sample["phase"]==phase]
        summaries.append(dict(workflow="bam_job",phase=phase,repetitions=len(values),
                              minimum_ns=min(values),median_ns=statistics.median(values),maximum_ns=max(values)))
    return dict(successful=True,platform=platform.platform(),python=platform.python_version(),machine=platform.machine(),
                logical_cpus=os.cpu_count(),pysam=pysam.__version__,htslib_samtools=pysam.__samtools_version__,
                implementation_file_sha256=source_hashes(),repetitions=repetitions,opaque=opaque,bam=bam,summaries=summaries,
                method="fresh client subprocesses; original deterministic synthetic data; three sizes and two caller-retention modes; 60000-record BAM jobs; every run gated by count/digest/report checks",
                limits="loopback, warm filesystem/cache and observed hardware/load; server RSS excluded; local indexed baseline has different I/O/policy and is not a like-for-like transfer comparator; no ranking, clinical or production performance claim")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--repetitions",type=int,default=3);args=parser.parse_args()
    if not 3<=args.repetitions<=10:parser.error("repetitions must be 3 through 10")
    report=run(args.repetitions);args.report.write_text(json.dumps(report,indent=2)+"\n")
    print("Repeated synthetic transport and BAM workflow measurements passed all correctness gates")
