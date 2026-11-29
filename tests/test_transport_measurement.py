"""Actual fixture connections and missing RSS cannot be fabricated as reuse."""
import hashlib
import http.client
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import psutil

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from check_transport import certificate,observe,service


class TransportMeasurementTests(unittest.TestCase):
    def requests(self,connection):
        for start,end,expected in ((0,2,b'ABC'),(3,5,b'DEF')):
            connection.request('GET','/object',headers={'Range':f'bytes={start}-{end}','If-Match':'"transport-v1"'})
            response=connection.getresponse()
            self.assertEqual(response.status,206)
            self.assertEqual(response.getheader('Content-Range'),f'bytes {start}-{end}/6')
            self.assertEqual(response.read(),expected)
        connection.close()

    def test_close_and_keepalive_count_connections_independently_from_requests(self):
        for profile,connections in (('http-close',2),('http-keepalive',1)):
            with self.subTest(profile=profile),service(b'ABCDEF',profile) as (origin,reset,snapshot):
                reset();self.requests(http.client.HTTPConnection(origin.removeprefix('http://'),timeout=3))
                result=snapshot()
                self.assertEqual(result['requests'],2)
                self.assertEqual(result['accepted_tcp_connections'],connections)
                self.assertEqual(result['response_body_bytes'],6)
                self.assertEqual(result['server_connections_after_child_exit'],0)

    def test_controlled_tls_fixture_verifies_ca_ip_and_keepalive(self):
        with TemporaryDirectory() as directory:
            context,ca,metadata=certificate(Path(directory)/'tls')
            client=ssl.create_default_context(cafile=str(ca))
            with service(b'ABCDEF','tls-keepalive',context) as (origin,reset,snapshot):
                reset();self.requests(http.client.HTTPSConnection(origin.removeprefix('https://'),context=client,timeout=3))
                result=snapshot()
                self.assertEqual(result['accepted_tcp_connections'],1)
                self.assertEqual(result['requests'],2)
                self.assertEqual(result['server_connections_after_child_exit'],0)
            self.assertEqual(metadata['resumption_tickets'],0)
            self.assertEqual(metadata['tls_version'],'TLSv1.3')

    def test_denied_sampling_keeps_correct_transport_unqualified(self):
        data=b'synthetic opaque bytes'
        with TemporaryDirectory() as directory,service(data,'http-close') as (origin,reset,snapshot):
            root=Path(directory);reset()
            config=dict(origin=origin,bytes=len(data),chunk_bytes=65536,sha256=hashlib.sha256(data).hexdigest(),ca=None)
            with patch('check_transport.psutil.Process.memory_info',side_effect=psutil.AccessDenied()):
                row=observe(Path(sys.executable),config,root)
            self.assertTrue(row['worker']['ok'])
            self.assertEqual(row['exit_code'],0)
            self.assertFalse(row['ok']);self.assertFalse(row['measurement_complete'])
            self.assertIsNone(row['sampled_client_tree_peak_rss_bytes'])
            self.assertGreater(row['rss_access_denials'],0)
            self.assertEqual(snapshot()['requests'],1)


if __name__=='__main__':unittest.main()
