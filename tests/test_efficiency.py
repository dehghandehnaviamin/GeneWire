"""Benchmark reference admission must never execute an unverified source tree."""
import io
import os
from pathlib import Path
import sys
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
import time
from unittest.mock import patch
import psutil

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from build_samtools import extract_source,run
from check_competitive import comparison,kernel_rss_bytes,metric_summary,poll_child_usage,sample_storage,trial


class ReferenceBuildTests(unittest.TestCase):
    def test_wrong_source_is_rejected_before_creation_or_execution(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'untrusted.tar.bz2';source.write_bytes(b'synthetic wrong source')
            with patch('build_samtools.subprocess.run') as execute:
                with self.assertRaisesRegex(ValueError,'source digest mismatch'):
                    run(source,root/'output')
            self.assertFalse((root/'output').exists());execute.assert_not_called()

    def test_unsafe_paths_and_links_are_rejected_before_extraction(self):
        for name,link in (('../escape',False),('samtools-1.25/../../escape',False),
                          ('other/source',False),('samtools-1.25/link',True)):
            with self.subTest(name=name),TemporaryDirectory() as directory:
                data=io.BytesIO()
                with tarfile.open(fileobj=data,mode='w') as archive:
                    entry=tarfile.TarInfo(name)
                    if link:entry.type=tarfile.SYMTYPE;entry.linkname='../../escape'
                    archive.addfile(entry)
                output=Path(directory)/'output'
                with self.assertRaisesRegex(ValueError,'unsafe source archive entry'):
                    extract_source(data.getvalue(),output)
                self.assertFalse(output.exists())


class AccountingTests(unittest.TestCase):
    def test_denied_rss_sampling_is_unknown_and_cannot_qualify_correct_output(self):
        from _competitive_support import fixture,truth
        class Meter:
            data_path='/synthetic.bam'
            def reset(self):pass
            def snapshot(self):return dict(requests=0,gateway_response_body_bytes=0,http_observations=[])
        class Server:pid=os.getpid()
        with TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.bam';fixture(source,1000)
            client=root/'client';stage=client/'candidate.bam'
            command=[sys.executable,'-c','import shutil,sys,time; shutil.copyfile(sys.argv[1],sys.argv[2]); time.sleep(.05)',str(source),str(stage)]
            memory_info=psutil.Process.memory_info;calls=[]
            def partially_denied(process):
                calls.append(process.pid)
                if len(calls)==1:return memory_info(process)
                raise psutil.AccessDenied()
            with patch('check_competitive.psutil.Process.memory_info',autospec=True,side_effect=partially_denied):
                observation=trial('standalone-test',client,'http://127.0.0.1:1',0,1,truth(source),
                    Meter(),Server(),command_override=command,staged_output=stage,sample_interval=.002)
            self.assertTrue(observation['output_correct'])
            self.assertFalse(observation['ok'])
            self.assertFalse(observation['measurement_complete'])
            self.assertIsNone(observation['sampled_client_tree_peak_rss_bytes'])
            self.assertGreater(observation['rss_memory_observations'],0)
            self.assertGreater(observation['rss_access_denials'],0)
            self.assertEqual(observation['error'],'MeasurementUnavailable')

    def test_missing_measurements_remain_unknown_and_cannot_form_a_ratio(self):
        self.assertEqual(metric_summary([{'rss':None},{'rss':None}],'rss'),
            dict(minimum=None,median=None,maximum=None,unavailable=2))
        self.assertIsNone(comparison([1,None],[1,1]))
        self.assertIsNone(comparison([1,1],[1,0]))

    def test_hardlinks_count_as_two_names_and_one_file_payload(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);(root/'nested').mkdir()
            (root/'original').write_bytes(b'synthetic')
            os.link(root/'original',root/'nested/alias')
            (root/'nested/other').write_bytes(b'abc')
            self.assertEqual(sample_storage(root),(21,12))

    def test_child_specific_wait_preserves_exit_status_and_memory_units(self):
        code="a=bytearray(32*1024**2); a[::4096]=b'x'*8192; raise SystemExit(7)"
        process=subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        usage=None;deadline=time.monotonic()+5
        try:
            while usage is None and time.monotonic()<deadline:
                usage=poll_child_usage(process)
                if usage is None:time.sleep(.002)
            self.assertIsNotNone(usage)
            self.assertEqual(process.returncode,7)
            self.assertGreaterEqual(kernel_rss_bytes(usage),32*1024**2)
            self.assertGreaterEqual(usage.ru_utime+usage.ru_stime,0)
            process.communicate(timeout=2)
            self.assertEqual(process.wait(timeout=2),7)
        finally:
            if process.returncode is None:process.kill()
            process.communicate(timeout=2)

    def test_successful_exit_with_invalid_bam_is_retained_as_failed_observation(self):
        class Meter:
            data_path='/synthetic.bam'
            def reset(self):pass
            def snapshot(self):return dict(requests=0,gateway_response_body_bytes=0,http_observations=[])
        with TemporaryDirectory() as directory:
            root=Path(directory);client=root/'client';stage=client/'candidate.bam'
            code="from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b'synthetic invalid BAM')"
            class Server:pid=os.getpid()
            observation=trial('standalone-test',client,'http://127.0.0.1:1',0,1,(1,'a'*64),
                Meter(),Server(),command_override=[sys.executable,'-c',code,str(stage)],
                staged_output=stage,expected_header={},sample_interval=.002)
            self.assertEqual(observation['exit_code'],0)
            self.assertFalse(observation['ok'])
            self.assertEqual(observation['error'],'OutputMismatch')
            self.assertFalse(observation['header_matched'])
            self.assertFalse(client.exists())


if __name__=='__main__':unittest.main()
