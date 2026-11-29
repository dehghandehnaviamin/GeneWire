"""Actual sockets and active readers under bounded configuration reuse."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import sys
from pathlib import Path
import threading
import unittest

from genewire import Client,Destination,GeneWireError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from check_transport import service


def consume(client,origin,data):
    with client.open_range(origin+'/object','"transport-v1"',len(data),0,len(data)-1) as stream:
        result=b''.join(stream.iter_chunks(3));stream.finish()
    assert stream.result().cleanup_complete
    return result


class TransportReuseTests(unittest.TestCase):
    def test_configuration_hits_keep_zero_idle_sockets_while_client_is_alive(self):
        data=b'ABCDEF'
        with service(data,'http-keepalive') as (origin,reset,snapshot):
            reset()
            client=Client(origin+'/reads/',{origin:Destination(['127.0.0.1'])},loopback_http_for_tests=True)
            try:
                for i in range(3):
                    self.assertEqual(consume(client,origin,data),data)
                    network=snapshot()
                    self.assertEqual(network['server_connections_after_child_exit'],0)
                    self.assertEqual(network['accepted_tcp_connections'],i+1)
                    self.assertEqual(network['requests'],i+1)
                    self.assertEqual(network['peak_active_connections'],1)
            finally:client.close()
            with self.assertRaisesRegex(GeneWireError,'InvalidState'):
                client.open_range(origin+'/object','"transport-v1"',len(data),0,5)
            self.assertEqual(snapshot()['requests'],3)

    def test_four_simultaneous_queries_share_configuration_without_sharing_results(self):
        data=b'ABCDEFGHIJKL';barrier=threading.Barrier(4)
        with service(data,'http-keepalive') as (origin,reset,snapshot):
            reset()
            with Client(origin+'/reads/',{origin:Destination(['127.0.0.1'])},loopback_http_for_tests=True) as client:
                def read(_):
                    with client.open_range(origin+'/object','"transport-v1"',len(data),0,len(data)-1) as stream:
                        barrier.wait(timeout=5)
                        result=b''.join(stream.iter_chunks(3));stream.finish()
                    return result
                with ThreadPoolExecutor(max_workers=4) as executor:
                    self.assertEqual(list(executor.map(read,range(4))),[data]*4)
                network=snapshot()
                self.assertEqual(network['requests'],4)
                self.assertEqual(network['accepted_tcp_connections'],4)
                self.assertEqual(network['server_connections_after_child_exit'],0)
                self.assertGreater(network['peak_active_connections'],0)
                self.assertLessEqual(network['peak_active_connections'],4)

    def test_active_response_survives_churn_beyond_four_origins(self):
        data=b'ABCDEF'
        with ExitStack() as stack:
            services=[stack.enter_context(service(data,'http-keepalive')) for _ in range(6)]
            origins=[s[0] for s in services]
            for _,reset,_ in services:reset()
            with Client(origins[0]+'/reads/',{o:Destination(['127.0.0.1']) for o in origins},loopback_http_for_tests=True) as client:
                with client.open_range(origins[0]+'/object','"transport-v1"',len(data),0,5) as active:
                    first=active.read_chunk(1)
                    for origin in origins[1:]:self.assertEqual(consume(client,origin,data),data)
                    self.assertEqual(first+b''.join(active.iter_chunks(2)),data);active.finish()
                self.assertEqual(consume(client,origins[0],data),data)
                for i,(_,_,snapshot) in enumerate(services):
                    network=snapshot()
                    self.assertEqual(network['requests'],2 if i==0 else 1)
                    self.assertEqual(network['server_connections_after_child_exit'],0)


if __name__=='__main__':unittest.main()
