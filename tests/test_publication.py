"""An existing registry identity cannot be overwritten with different bytes."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from prepare_publication import inspect_registry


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
            opener.return_value.open.side_effect=urllib.error.HTTPError('https://pypi.org/',404,'missing',{},None)
            self.assertFalse(inspect_registry('0.1.0a1',{}))
            opener.return_value.open.side_effect=urllib.error.HTTPError('https://pypi.org/',403,'denied',{},None)
            with self.assertRaisesRegex(RuntimeError,'verification unavailable'):
                inspect_registry('0.1.0a1',{})


if __name__=='__main__':unittest.main()
