"""An incomplete advisory response must never become a clean release check."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
import subprocess
import shutil
import tomllib
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import check_advisories
import check_package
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


class PackagedDecoderQualificationTests(unittest.TestCase):
    """The artifact check rejects a wheel without a usable native decoder entry."""

    ELF = b"\x7fELF" + b"\0" * 60 + b"GLIBC_2.17\0GLIBC_2.34\0"
    MACHO = b"\xcf\xfa\xed\xfe" + b"\0" * 60

    def check(self, entries, name):
        with TemporaryDirectory() as directory:
            path = Path(directory) / name
            with zipfile.ZipFile(path, "w") as archive:
                for entry, payload, mode in entries:
                    info = zipfile.ZipInfo(entry)
                    info.external_attr = mode << 16
                    archive.writestr(info, payload)
            with zipfile.ZipFile(path) as archive:
                return check_package.packaged_decoder(archive, name)

    def test_valid_entries_are_described(self):
        mac = self.check([("genewire/genewire-bam-filter", self.MACHO, 0o100755)],
                         "genewire-0-cp310-abi3-macosx_11_0_arm64.whl")
        self.assertEqual((mac["format"], mac["mode"]), ("Mach-O 64-bit", "0o755"))
        linux = self.check([("genewire/genewire-bam-filter", self.ELF, 0o100755)],
                           "genewire-0-cp310-abi3-manylinux_2_38_x86_64.whl")
        self.assertEqual(linux["max_glibc_symbol_version"], "2.34")

    def test_missing_non_executable_foreign_or_too_new_decoder_fails(self):
        mac = "genewire-0-cp310-abi3-macosx_11_0_arm64.whl"
        linux = "genewire-0-cp310-abi3-manylinux_2_28_x86_64.whl"
        cases = {
            "missing": ([("genewire/cli.py", b"", 0o100644)], mac, KeyError),
            "not-executable": ([("genewire/genewire-bam-filter", self.MACHO, 0o100644)], mac, RuntimeError),
            "symlink": ([("genewire/genewire-bam-filter", self.MACHO, 0o120755)], mac, RuntimeError),
            "script": ([("genewire/genewire-bam-filter", b"#!/bin/sh\n", 0o100755)], mac, RuntimeError),
            "wrong-platform": ([("genewire/genewire-bam-filter", self.ELF, 0o100755)], mac, RuntimeError),
            "glibc-newer-than-tag": ([("genewire/genewire-bam-filter", self.ELF, 0o100755)], linux, RuntimeError),
            "plain-linux-tag": ([("genewire/genewire-bam-filter", self.ELF, 0o100755)],
                                "genewire-0-cp310-abi3-linux_x86_64.whl", RuntimeError),
        }
        for label, (entries, name, error) in cases.items():
            with self.subTest(case=label), self.assertRaises(error):
                self.check(entries, name)


class PackagedFetchQualificationTests(unittest.TestCase):
    """The artifact check requires a seam-free native genewire-fetch entry (RFC 0009 F31)."""

    MAC = "genewire-0-cp310-abi3-macosx_11_0_arm64.whl"
    LINUX = "genewire-0-cp310-abi3-manylinux_2_28_x86_64.whl"

    def check(self, entries, name):
        with TemporaryDirectory() as directory:
            path = Path(directory) / name
            with zipfile.ZipFile(path, "w") as archive:
                for entry, payload, mode in entries:
                    info = zipfile.ZipInfo(entry)
                    info.external_attr = mode << 16
                    archive.writestr(info, payload)
            with zipfile.ZipFile(path) as archive:
                return check_package.packaged_fetch(archive, name)

    def test_valid_entry_is_described(self):
        entry = "genewire/genewire-fetch"
        mac = self.check([(entry, PackagedDecoderQualificationTests.MACHO, 0o100755)], self.MAC)
        self.assertEqual((mac["wheel_entry"], mac["format"], mac["mode"]), (entry, "Mach-O 64-bit", "0o755"))
        self.assertTrue(mac["fault_injection_marker_absent"])
        linux = self.check([(entry, PackagedDecoderQualificationTests.ELF, 0o100755)],
                           self.LINUX.replace("2_28", "2_38"))
        self.assertEqual(linux["max_glibc_symbol_version"], "2.34")

    def test_missing_unusable_or_fault_injection_builds_fail(self):
        entry, macho, elf = ("genewire/genewire-fetch", PackagedDecoderQualificationTests.MACHO,
                             PackagedDecoderQualificationTests.ELF)
        cases = {
            "missing": ([("genewire/genewire-bam-filter", macho, 0o100755)], self.MAC, KeyError),
            "not-executable": ([(entry, macho, 0o100644)], self.MAC, RuntimeError),
            "symlink": ([(entry, macho, 0o120755)], self.MAC, RuntimeError),
            "script": ([(entry, b"#!/bin/sh\n", 0o100755)], self.MAC, RuntimeError),
            "wrong-platform": ([(entry, elf, 0o100755)], self.MAC, RuntimeError),
            "glibc-newer-than-tag": ([(entry, elf, 0o100755)], self.LINUX, RuntimeError),
            "fault-variable": ([(entry, macho + b"GENEWIRE_FETCH_FAULT_OUTPUT\0", 0o100755)], self.MAC, RuntimeError),
            "fault-marker": ([(entry, macho + b"genewire-fetch-fault-injection-build\0", 0o100755)], self.MAC,
                             RuntimeError),
        }
        for label, (entries, name, error) in cases.items():
            with self.subTest(case=label), self.assertRaises(error):
                self.check(entries, name)

    def test_fault_injection_build_is_rejected_and_product_build_accepted(self):
        """The real binaries, when built: the product passes, the test build does not."""
        root = Path(__file__).resolve().parents[1]
        product = root / "python/genewire/genewire-fetch"
        fault = os.environ.get("GENEWIRE_FETCH_FAULT_UNDER_TEST")
        if not product.is_file() or not fault:
            self.skipTest("built product and fault-injection binaries are required")
        # The glibc bound of a local Linux build is not under test here.
        name = self.MAC if sys.platform == "darwin" else "genewire-0-cp310-abi3-manylinux_2_99_x86_64.whl"
        self.assertTrue(self.check([("genewire/genewire-fetch", product.read_bytes(), 0o100755)], name)
                        ["fault_injection_marker_absent"])
        with self.assertRaises(RuntimeError):
            self.check([("genewire/genewire-fetch", Path(fault).read_bytes(), 0o100755)], name)


if __name__=="__main__":unittest.main()
