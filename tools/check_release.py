"""Require the complete source-bound alpha evidence bundle and actual artifacts."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import tomllib
from pathlib import Path

from _evidence import source_hashes


def require(condition,message):
    if not condition:raise ValueError(message)


def check(directory,artifacts):
    root=Path(__file__).resolve().parents[1]
    names=("recovery","interop","resources","contract-index","package","benchmark","advisories","licenses")
    reports={name:json.loads((directory/(name+".json")).read_text()) for name in names}
    hashes=source_hashes()
    for name,report in reports.items():
        require(report["implementation_file_sha256"]==hashes,"evidence source mismatch: "+name)
    recovery=reports["recovery"]
    require(recovery["successful"] and recovery["tests_run"]>0 and recovery["failures"]==recovery["errors"]==recovery["skips"]==0,"job harness failed/skipped")
    require(reports["contract-index"]["candidate_cases"]==30 and reports["contract-index"]["behavior_tests_executed"]==0,"contract index mislabeled")
    for result in reports["interop"]["results"]:
        require(result["expected"]==result["observed"]==result["indexed_baseline"]==result["htslib_htsget_baseline"],"independent oracle mismatch")
    require(len(reports["interop"]["results"])==5,"missing independent cases")
    for result in reports["resources"]["results"]:
        memory=result["transport"]["memory"]
        require(result["bytes"]==67108864 and result["transport"]["cleanup_complete"],"resource payload/cleanup mismatch")
        require(memory["current_payload_bytes"]==0 and memory["peak_payload_bytes"]<=2*1024**2,"payload window mismatch")
        require(memory["rust_output_copy_bytes"]==memory["python_output_copy_bytes"]==67108864,"copy accounting mismatch")
    require(len(reports["resources"]["results"])==2,"missing resource modes")
    version=tomllib.loads((root/"pyproject.toml").read_text())["project"]["version"]
    package=reports["package"]
    require(package["successful"] and package["version"]==version,"artifact qualification failed")
    compiler=package.get("rustc",{})
    require(compiler.get("release")=="1.93.0" and compiler.get("commit-hash")=="254b59607d4417e9dffbc307138ae5c86280fe4c","artifact Rust compiler is not the evaluated pinned toolchain")
    cache_storage=[row for observation in recovery['observations'] for row in observation.get('cache_storage',[])]
    require(len(cache_storage)==44 and all(row['fresh_retry_correct'] for row in cache_storage), 'verified-cache failure matrix missing/failed')
    require(sum(len(o.get('resume',[])) for o in recovery['observations'])>=34, 'range/cache behavioral observations missing')
    require((directory/'competitive.json').is_file(), 'competitive qualification report missing')
    names+=('competitive',)
    reports['competitive']=json.loads((directory/'competitive.json').read_text())
    require(reports['competitive']['implementation_file_sha256']==hashes, 'evidence source mismatch: competitive')
    require(package["observations"]["installed"]["installed_outside_checkout"] and package["observations"]["analysis_installed_with_locked_hashes"],"isolated install missing")
    require(all(package['observations'].get(name) is True for name in ('fresh_isolated_build_target','archive_source_bytes_matched',
            'wheel_python_source_bytes_matched','installed_native_range_api','packaged_native_decoder_qualified')), 'fresh source-derived native artifact qualification missing')
    require(package["observations"]["demo"]["new_requests_after_release"]==0,"installed released job refetched input")
    require(package['observations']['demo']['manifest_verified'], 'installed manifest integrity missing')
    resume=package['observations']['resume_demo']
    require(resume['full_record_digest_matched'] and resume['records']==8000 and resume['bytes_reused']==65536
            and resume['new_network_bytes']==resume['source_bytes']-65536 and resume['new_requests_after_release']==0
            and resume['output_identity_preserved'], 'installed immutable resume evidence missing/incorrect')
    require(package['observations']['batch_demo']['complete_analysis']
            and package['observations']['batch_demo']['new_requests_on_retry']==0,
            'installed batch workflow missing/incorrect')
    for artifact in package["artifacts"]:
        name=artifact["name"]
        require(Path(name).name==name,"unsafe artifact filename")
        require(hashlib.sha256((artifacts/name).read_bytes()).hexdigest()==artifact["sha256"],"artifact hash mismatch")
    require(len(package["artifacts"])==4,"incomplete artifact bundle")
    if 'competitive' in reports:
        competitive=reports['competitive']
        require(competitive['successful'] and competitive['qualifying_matrix'],'competitive matrix incomplete/incorrect')
        require(competitive['qualified_client']['installed']['version']==package['version'],'competitive artifact version mismatch')
        require(competitive['qualified_client']['qualification_inputs']==hashes,'competitive client source mismatch')
        require(competitive['repetitions']>=10 and competitive['warmups']>=2 and len(competitive['observations'])>=192,'competitive repetitions missing')
        require(all(row['ok'] and row['rss_samples']>0 and row['sampled_client_tree_peak_rss_bytes']>0 for row in competitive['observations']),'competitive failure or missing measurement')
    benchmark=reports["benchmark"]
    require(benchmark["successful"] and benchmark["repetitions"]>=3,"repeated measurement failed")
    require(len(benchmark["opaque"])==3*benchmark["repetitions"] and len(benchmark["bam"])==benchmark["repetitions"],"measurement repetitions missing")
    for item in benchmark["bam"]:
        require(item["records"]==60000 and len(item["samples"])==4,"BAM measurement oracle missing")
        require(all(sample["report"]["ok"] and (sample["phase"]=="fresh" or sample["new_requests"]==0) for sample in item["samples"]),"BAM retry measurement failed")
    audit=reports["advisories"]
    require(audit["successful"] and not audit["findings"] and len(audit["observations"])==audit["packages_queried"],"advisory findings/incomplete query")
    age=(datetime.now(timezone.utc)-datetime.fromisoformat(audit["checked_at_utc"])).total_seconds()
    require(-300<=age<=86400,"advisory observation is not current for this qualification")
    require(reports["licenses"]["packages_count"]>0 and all(p["files"] and p["declared_license"] for p in reports["licenses"]["packages"]),"license inventory incomplete")
    review=root/"docs/project/SECURITY-REVIEW-ALPHA.md"
    require("Open blocking findings: 0" in review.read_text(),"focused security review has unresolved gates")
    return dict(successful=True,version=version,implementation_file_sha256=hashes,
                input_report_sha256={name+".json":hashlib.sha256((directory/(name+".json")).read_bytes()).hexdigest() for name in names},
                security_review_sha256=hashlib.sha256(review.read_bytes()).hexdigest(),
                scope="scoped M8-M10 BAM candidate on this observed runner; no registry publication/deployment or general production support",
                gates=["source_bound_reports","job_failures_and_correctness","independent_server","resource_copies",
                       "contract_reference_index","sdist_wheel_isolated_install","installed_batch_analysis","installed_manifest_integrity","immutable_resume_fault_matrix","installed_immutable_resume","competitive_matrix","repeated_measurements","current_known_advisories","license_materials","focused_security_review"],
                limits="advisory absence is time-bound and not proof of security; review is not an independent audit; repeated timings are observations, not a cross-platform or language speed ranking")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports",type=Path,required=True);parser.add_argument("--artifacts",type=Path,required=True)
    parser.add_argument("--report",type=Path,required=True);args=parser.parse_args()
    report=check(args.reports,args.artifacts);args.report.write_text(json.dumps(report,indent=2)+"\n")
    print("Scoped BAM alpha preparation gates passed for the observed runner and artifact bundle")
