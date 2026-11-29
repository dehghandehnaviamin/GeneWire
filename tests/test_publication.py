"""An existing registry identity cannot be overwritten with different bytes."""
import json
import hashlib
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from prepare_publication import inspect_registry
import verify_publication


class Response:
    def __init__(self,value):self.value=value
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,*args):return json.dumps(self.value).encode()


class PublicationTests(unittest.TestCase):
    def test_same_published_bytes_are_idempotent(self):
        with patch('prepare_publication.urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=Response({'urls':[{'filename':'candidate.whl','digests':{'sha256':'a'*64}}]})
            self.assertTrue(inspect_registry('0.1.0a1',{'candidate.whl':'a'*64}))

    def test_existing_different_or_additional_files_are_rejected(self):
        with patch('prepare_publication.urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=Response({'urls':[{'filename':'candidate.whl','digests':{'sha256':'b'*64}}]})
            with self.assertRaisesRegex(ValueError,'different files/bytes'):
                inspect_registry('0.1.0a1',{'candidate.whl':'a'*64})

    def test_only_404_means_a_version_is_absent(self):
        with patch('prepare_publication.urllib.request.build_opener') as opener:
            missing=urllib.error.HTTPError('https://pypi.org/',404,'missing',{},None)
            opener.return_value.open.side_effect=missing
            self.assertFalse(inspect_registry('0.1.0a1',{}))
            self.assertTrue(missing.closed)
            denied=urllib.error.HTTPError('https://pypi.org/',403,'denied',{},None)
            opener.return_value.open.side_effect=denied
            with self.assertRaisesRegex(RuntimeError,'verification unavailable'):
                inspect_registry('0.1.0a1',{})
            self.assertTrue(denied.closed)

    def test_additional_workflows_preserve_public_file_provenance_and_refresh_index(self):
        # Exercise the report assembly with all features. Workflow JSON must not
        # replace the independently downloaded distribution/hash observations.
        with TemporaryDirectory() as directory:
            root=Path(directory);tool=root/'tools/verify_publication.py'
            tool.parent.mkdir();tool.write_text('synthetic verifier identity\n')
            reports=root/'docs/project/evidence/ci-123';reports.mkdir(parents=True)
            payloads={'linux.whl':b'synthetic linux','macos.whl':b'synthetic macos',
                      'source.tar.gz':b'synthetic source'}
            files=[dict(name=name,sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
                   for name,data in payloads.items()]
            package=dict(observations=dict(demo=dict(manifest_verified=True),
                batch_demo=dict(complete_analysis=True),resume_demo=dict(full_record_digest_matched=True)))
            package_path=reports/'ubuntu-package.json';package_path.write_text(json.dumps(package))
            summary=dict(jobs=[dict(runner='ubuntu',artifact_files=[files[0],files[2]],
                archived_report_sha256={'ubuntu-package.json':hashlib.sha256(package_path.read_bytes()).hexdigest()}),
                dict(runner='macos',artifact_files=[files[1]])])
            summary_path=reports/'summary.json';summary_path.write_text(json.dumps(summary))
            requirements=root/'analysis-requirements.txt';requirements.write_text('')
            provenance=dict(version='9.0.0a1',qualified_source_commit='a'*40,qualification_run=123,
                qualification_summary_sha256=hashlib.sha256(summary_path.read_bytes()).hexdigest(),
                analysis_requirements_sha256=hashlib.sha256(b'').hexdigest(),distributions=files,
                verified_features=['immutable_source_resume','independent_batch','trusted_source_manifest'])
            provenance_path=root/'provenance.json';provenance_path.write_text(json.dumps(provenance))
            registry=dict(urls=[dict(filename=item['name'],digests={'sha256':item['sha256']},
                url='https://files.pythonhosted.org/'+item['name']) for item in files])

            def response(request,**_):
                url=getattr(request,'full_url',request)
                return io.BytesIO(json.dumps(registry).encode() if '/json' in url
                                  else payloads[url.rsplit('/',1)[-1]])

            def execute(arguments,**_):
                operation=arguments[1] if len(arguments)>1 else ''
                if operation=='demo':
                    value=dict(ok=True,report=dict(records=['B','C','D'],new_requests_after_release=0,manifest_verified=True))
                elif operation=='batch-demo':
                    value=dict(ok=True,report=dict(complete_analysis=True,new_requests_on_retry=0))
                elif operation=='resume-demo':
                    value=dict(ok=True,report=dict(full_record_digest_matched=True,records=8000,
                        bytes_reused=65536,source_bytes=100000,new_network_bytes=34464,
                        new_requests_after_release=0,output_identity_preserved=True))
                else:value={}
                return subprocess.CompletedProcess(arguments,0,json.dumps(value).encode(),b'')

            with patch.object(verify_publication,'__file__',str(tool)), \
                    patch.object(verify_publication.urllib.request,'build_opener') as opener, \
                    patch.object(verify_publication.venv.EnvBuilder,'create'), \
                    patch.object(verify_publication.shutil,'which',return_value='synthetic-uv'), \
                    patch.object(verify_publication.platform,'platform',return_value='synthetic-platform'), \
                    patch.object(verify_publication.subprocess,'run',side_effect=execute) as run, \
                    patch.object(verify_publication.subprocess,'check_output',return_value='9.0.0a1\n'):
                opener.return_value.open.side_effect=response
                report=verify_publication.run(provenance_path,requirements)
            self.assertEqual(report['public_files'],files)
            self.assertEqual(report['verified_features'],provenance['verified_features'])
            install=run.call_args_list[0].args[0]
            self.assertIn('--refresh-package',install)
            self.assertEqual(install[install.index('--refresh-package')+1],'genewire')
            self.assertIn('--require-hashes',install)
            self.assertIn('--only-binary',install)


if __name__=='__main__':unittest.main()
