"""Negative controls for comparative measurements and installed-artifact identity."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from check_competitive import comparison,install_client,trial
from _competitive_support import Meter
from test_python_stream import service,write_bam


class CompetitiveTests(unittest.TestCase):
    def test_only_predeclared_consistent_effects_are_highlighted(self):
        self.assertEqual(comparison([10]*10,[10]*10)['observation'],'no_clear_difference')
        self.assertEqual(comparison([5]*10,[10]*10)['observation'],'lower')
        self.assertEqual(comparison([20]*10,[10]*10)['observation'],'higher')
        self.assertIsNone(comparison([1],[0]))

    def test_changed_candidate_bytes_are_rejected_before_installation(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);bundle=root/'bundle';bundle.mkdir()
            (bundle/'candidate.whl').write_bytes(b'changed synthetic bytes')
            report=root/'package.json'
            report.write_text(json.dumps({'successful':True,'artifacts':[
                {'name':'candidate.whl','sha256':hashlib.sha256(b'expected synthetic bytes').hexdigest()}]}))
            with self.assertRaisesRegex(RuntimeError,'artifact hash mismatch'):
                install_client(root,bundle,report)
            self.assertFalse((root/'environment').exists())

    def test_successful_worker_with_wrong_output_is_not_a_successful_measurement(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);bam=root/'fixture.bam';write_bam(bam)
            # This existing fixture serves payload[8:] at /block.
            with service(b'padding!'+bam.read_bytes()) as (origin,_,_):
                meter=Meter();meter.data_path='/block'
                result=trial('full_copy',root/'client',origin,99,101,(999,'0'*64),meter,
                             SimpleNamespace(pid=os.getpid()),timeout=10)
            self.assertEqual(result['exit_code'],0)
            self.assertFalse(result['ok'])
            self.assertEqual(result['observed_records'],3)
            self.assertEqual(result['error'],'OutputMismatch')
            self.assertFalse((root/'client').exists())


if __name__=='__main__':unittest.main()
