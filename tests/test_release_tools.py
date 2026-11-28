"""An incomplete advisory response must never become a clean release check."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
import subprocess
import shutil
import tomllib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import check_advisories
import check_release


class Response:
    def __init__(self,value):self.value=value
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,*args):return json.dumps(self.value).encode()


class AdvisoryTests(unittest.TestCase):
    def test_artifact_compiler_drift_cannot_pass_release_gate(self):
        # Reuse an otherwise real historical synthetic evidence bundle. This
        # guard must fail before artifact access even when all source maps agree.
        original=Path(__file__).resolve().parents[1]/"docs/project/evidence/2026-11-28-alpha"
        with TemporaryDirectory() as directory:
            root=Path(directory)
            for source in original.glob("*.json"):
                shutil.copyfile(source,root/source.name)
            package=json.loads((root/"package.json").read_text())
            # Adapt only the version gate to the current development candidate;
            # historical report files remain immutable and compiler drift is
            # still the first failing condition in this negative control.
            package['version']=tomllib.loads((Path(check_release.__file__).resolve().parents[1]/'pyproject.toml').read_text())['project']['version']
            hashes=package["implementation_file_sha256"]
            for compiler in ({},{"release":"0.0.0","commit-hash":"0"*40}):
                package["rustc"]=compiler
                (root/"package.json").write_text(json.dumps(package))
                with patch.object(check_release,"source_hashes",return_value=hashes):
                    with self.assertRaisesRegex(ValueError,"artifact Rust compiler"):
                        check_release.check(root,root)

    def test_source_mismatch_cannot_pass_release_gate(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            for name in ("recovery","interop","resources","contract-index","package","benchmark","advisories","licenses"):
                (root/(name+".json")).write_text(json.dumps({"implementation_file_sha256":{}}))
            with self.assertRaisesRegex(ValueError,"source mismatch"):
                check_release.check(root,root)

    def test_release_conditions_remain_active_under_python_optimization(self):
        code="import sys;sys.path.insert(0,sys.argv[1]);from check_release import require;require(False,'synthetic gate')"
        process=subprocess.run([sys.executable,"-O","-c",code,str(Path(check_release.__file__).parent)],capture_output=True,timeout=5)
        self.assertNotEqual(process.returncode,0)
        self.assertIn(b"synthetic gate",process.stderr)

    def test_paginated_findings_are_retained_for_one_package(self):
        calls=[]
        def open_request(request,**options):
            queries=json.loads(request.data)["queries"];calls.append(queries)
            if len(calls)==1:
                values=[{} for _ in queries]
                values[0]={"vulns":[{"id":"SYNTHETIC-1"}],"next_page_token":"next"}
                return Response({"results":values})
            self.assertEqual(len(queries),1)
            self.assertEqual(queries[0]["page_token"],"next")
            return Response({"results":[{"vulns":[{"id":"SYNTHETIC-2"}]}]})
        with patch.object(check_advisories.urllib.request,"build_opener") as opener:
            opener.return_value.open.side_effect=open_request
            result=check_advisories.run()
        self.assertFalse(result["successful"])
        self.assertEqual(len(result["findings"]),1)
        self.assertEqual([v["id"] for v in result["findings"][0]["advisories"]],["SYNTHETIC-1","SYNTHETIC-2"])
        self.assertEqual(len(result["observations"]),result["packages_queried"])

    def test_missing_results_fail_instead_of_claiming_no_vulnerabilities(self):
        with patch.object(check_advisories.urllib.request,"build_opener") as opener:
            opener.return_value.open.return_value=Response({"results":[]})
            with self.assertRaisesRegex(RuntimeError,"incomplete"):
                check_advisories.run()

    def test_invalid_finding_type_fails_closed(self):
        def response(request,**options):
            values=[{} for _ in json.loads(request.data)["queries"]];values[0]={"vulns":"invalid"}
            return Response({"results":values})
        with patch.object(check_advisories.urllib.request,"build_opener") as opener:
            opener.return_value.open.side_effect=response
            with self.assertRaisesRegex(RuntimeError,"invalid advisory"):
                check_advisories.run()


if __name__=="__main__":unittest.main()
