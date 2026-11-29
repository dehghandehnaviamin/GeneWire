"""Public baselines must remain original bytes before any installed comparison."""
import hashlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from fetch_frozen_baseline import fetch


class FrozenBaselineTests(unittest.TestCase):
    def inputs(self,root):
        bodies={'genewire-0.2.0a1-test.whl':b'synthetic wheel',
                'genewire-0.2.0a1.tar.gz':b'synthetic archive',
                'analysis-requirements.txt':b'synthetic dependency hashes'}
        items=[dict(name=name,bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
               for name,data in bodies.items()]
        checksums=''.join(x['sha256']+'  '+x['name']+'\n' for x in items).encode()
        items.append(dict(name='SHA256SUMS',bytes=len(checksums),sha256=hashlib.sha256(checksums).hexdigest()))
        path=root/'package.json';path.write_text(json.dumps(dict(successful=True,version='0.2.0a1',artifacts=items)))
        metadata=dict(urls=[dict(filename=x['name'],size=x['bytes'],digests=dict(sha256=x['sha256']),
                               url='https://files.pythonhosted.org/'+x['name']) for x in items[:2]])
        return path,bodies,checksums,metadata

    def test_exact_public_files_reconstruct_original_platform_manifest(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);path,bodies,checksums,metadata=self.inputs(root)
            def open_url(url,timeout):
                return io.BytesIO(json.dumps(metadata).encode() if url.endswith('/json') else bodies[url.rsplit('/',1)[1]])
            with patch('fetch_frozen_baseline.urllib.request.urlopen',side_effect=open_url):
                result=fetch(path,root/'output')
            self.assertTrue(result['successful'])
            self.assertEqual((root/'output/SHA256SUMS').read_bytes(),checksums)
            self.assertEqual(set(p.name for p in (root/'output').iterdir()),set(bodies)|{'SHA256SUMS'})

    def test_wrong_body_or_registry_identity_cannot_create_bundle(self):
        for error in ('body','metadata'):
            with self.subTest(error=error),TemporaryDirectory() as directory:
                root=Path(directory);path,bodies,checksums,metadata=self.inputs(root)
                if error=='body':bodies[next(iter(bodies))]=b'corrupt'
                else:metadata['urls'][0]['digests']['sha256']='0'*64
                def open_url(url,timeout):
                    return io.BytesIO(json.dumps(metadata).encode() if url.endswith('/json') else bodies[url.rsplit('/',1)[1]])
                with patch('fetch_frozen_baseline.urllib.request.urlopen',side_effect=open_url):
                    with self.assertRaises(ValueError):fetch(path,root/'output')
                self.assertFalse((root/'output').exists())

    def test_other_version_cannot_be_silently_used_as_baseline(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);path,*_=self.inputs(root)
            data=json.loads(path.read_text());data['version']='0.3.0a1';path.write_text(json.dumps(data))
            with patch('fetch_frozen_baseline.urllib.request.urlopen') as request:
                with self.assertRaisesRegex(ValueError,'original qualified M10'):fetch(path,root/'output')
            request.assert_not_called();self.assertFalse((root/'output').exists())


if __name__=='__main__':unittest.main()
