"""The delayed-ACK diagnostic exchanges real keep-alive requests and reports every variant."""
import contextlib
import io
from pathlib import Path
import socket
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import diagnose_ack_stall as diagnostic


class AckDiagnosticTests(unittest.TestCase):
    def test_each_client_variant_completes_exact_ranges_on_the_split_writer(self):
        server = diagnostic.split_server()
        try:
            result = diagnostic.clients(server.server_port, rounds=1)
        finally:
            server.shutdown(); server.server_close()
        self.assertEqual(set(result), {'reused_no_flush', 'reused_with_flush', 'fresh_per_request'})
        for name, sizes in result.items():
            if name == 'reused_with_flush' and not hasattr(socket, 'TCP_QUICKACK'):
                self.assertIsNone(sizes); continue
            self.assertEqual(set(sizes), {str(size) for size in diagnostic.SIZES})
            for cell in sizes.values():
                self.assertGreater(cell['median_ms'], 0); self.assertGreaterEqual(cell['max_ms'], cell['median_ms'])

    def test_a_truncated_response_is_an_error_not_a_measurement(self):
        listener = socket.socket(); listener.bind(('127.0.0.1', 0)); listener.listen(1)
        client = socket.create_connection(listener.getsockname()); server, _ = listener.accept()

        def truncate():
            # Read the whole request first: closing with it unread makes the kernel
            # send a reset (macOS), which would hide the truncation being tested.
            request = b''
            while b'\r\n\r\n' not in request:
                chunk = server.recv(4096)
                if not chunk: break
                request += chunk
            server.sendall(b'HTTP/1.1 206 Partial Content\r\nContent-Length: 10\r\n\r\nabc'); server.close()

        responder = threading.Thread(target=truncate, daemon=True); responder.start()
        try:
            with self.assertRaises(EOFError):
                diagnostic.exchange(client, '/object', 0, 10, False)
        finally:
            responder.join(5); client.close(); listener.close()
        self.assertFalse(responder.is_alive())


    def test_the_report_holds_only_direct_variants(self):
        with contextlib.redirect_stdout(io.StringIO()):
            report = diagnostic.main(['--rounds', '1'])
        self.assertEqual(set(report['direct_split_writer']),
                         {'reused_no_flush', 'reused_with_flush', 'fresh_per_request',
                          'server_nodelay_mechanism_check'})
        self.assertNotIn('htsget_axum_data', report)
        self.assertTrue(report['diagnostic_only'])


if __name__ == '__main__':
    unittest.main()
