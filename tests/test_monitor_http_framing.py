"""TLS record boundaries and informational responses are not HTTP response boundaries."""
import socket
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import monitor


class MonitorHTTPFraming(unittest.TestCase):
    def probe(self, chunks, path='/'):
        tls = mock.Mock()
        tls.recv.side_effect = list(chunks) + [b'']
        plain = mock.Mock()
        context = mock.Mock()
        context.wrap_socket.return_value = tls
        with mock.patch.object(monitor.socket, 'getaddrinfo', return_value=[(0, 0, 0, '', ('198.51.100.1', 443))]), \
             mock.patch.object(monitor.socket, 'create_connection', return_value=plain), \
             mock.patch.object(monitor.ssl, 'create_default_context', return_value=context):
            result = monitor.probe('example.com', path, socket.AF_INET)
        tls.close.assert_called_once()
        return result

    def test_fragmented_status_and_headers(self):
        result = self.probe([b'HT', b'TP/1.', b'1 2', b'04 No Content\r', b'\nX: value\r\n', b'\r\n'])
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['status'], 204)
        self.assertIn('ttfb', result)

    def test_informational_reply_must_reach_final_status(self):
        result = self.probe([b'HTTP/1.1 103 Early Hints\r\n\r\nHTTP/1.1 403 Forbidden\r\n\r\n'])
        self.assertFalse(result['ok'])
        self.assertEqual(result['status'], 403)

    def test_fragmented_multiple_interim_responses_and_trace(self):
        result = self.probe([b'HTTP/1.1 100 Continue\r\n\r\nHT',
                             b'TP/1.1 103 Early Hints\r\n\r\nHTTP/1.1 200 OK\r\nX: y\r\n\r\n',
                             b'ip=198.51.100.1\nlo', b'c=US\n'], '/cdn-cgi/trace')
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['loc'], 'US')

    def test_interim_only_or_incomplete_is_failure(self):
        for data in (b'', b'HTTP/1.1 200 OK\r\n', b'HTTP/1.1 100 Continue\r\n\r\n'):
            with self.subTest(data=data):
                self.assertFalse(self.probe([data])['ok'])

    def test_unbounded_headers_and_interim_count_are_rejected(self):
        self.assertFalse(self.probe([b'HTTP/1.1 200 OK\r\nX: ' + b'a' * 4096] + [b'a' * 4096] * 16)['ok'])
        self.assertFalse(self.probe([b'HTTP/1.1 103 Early Hints\r\n\r\n' * 9])['ok'])

    def test_invalid_status_and_protocol_switch_are_failure(self):
        for line in (b'garbage 200 OK', b'HTTP/1.1 999 Nope', b'HTTP/1.1 101 Switching Protocols'):
            with self.subTest(line=line):
                self.assertFalse(self.probe([line + b'\r\n\r\n'])['ok'])

    def test_header_bytes_cannot_forge_trace_region(self):
        result = self.probe([b'HTTP/1.1 200 OK\r\nloc=CN\r\n\r\nloc=US\n'], '/cdn-cgi/trace')
        self.assertEqual(result['loc'], 'US')

    def test_dns_exhausting_budget_prevents_connect(self):
        now = [0.0]
        def dns(*args):
            now[0] = 9.0
            return [(0, 0, 0, '', ('198.51.100.1', 443))]
        with mock.patch.object(monitor.time, 'perf_counter', side_effect=lambda: now[0]), \
             mock.patch.object(monitor.socket, 'getaddrinfo', side_effect=dns), \
             mock.patch.object(monitor.socket, 'create_connection') as connect:
            result = monitor.probe('example.com', '/', socket.AF_INET, timeout=8)
        self.assertFalse(result['ok'])
        connect.assert_not_called()
