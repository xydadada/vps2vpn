"""Benchmark input, port and status checks (#334, #336, #342)."""
import contextlib
import http.server
import importlib.util
import io
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from vps2vpn import bench

SPEC = importlib.util.spec_from_file_location(
    'vps2vpn_bench_tool_inputs', os.path.join(os.path.dirname(__file__), '..', 'tools', 'bench.py'))
bench_tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench_tool)


class ConfigInput(unittest.TestCase):
    """#342: --config reads the JSON form only and says so instead of raising JSONDecodeError."""
    def test_json_form_with_comments_still_parses(self):
        raw = b'# comment\n{"proxies": [{"name": "a", "type": "socks5"}, {"name": "b", "type": "http"}]}'
        self.assertEqual([p['name'] for p in bench_tool.parse_proxies(raw)], ['a', 'b'])

    def test_block_yaml_gets_a_readable_error(self):
        raw = b'proxies:\n  - name: test\n    type: socks5\n    server: 192.0.2.10\n    port: 1080\n'
        with self.assertRaises(ValueError) as caught:
            bench_tool.parse_proxies(raw)
        self.assertNotIsInstance(caught.exception, json.JSONDecodeError)
        self.assertIn('JSON-form', str(caught.exception))
        with self.assertRaises(ValueError):
            bench_tool.parse_proxies(b'\xff\xfe')

    def test_cli_exits_nonzero_without_traceback_or_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            config = os.path.join(directory, 'config.yaml')
            core = os.path.join(directory, 'core')
            with open(config, 'w', encoding='utf-8') as f:
                f.write('proxies:\n  - name: test\n    type: socks5\n')
            open(core, 'w').close()
            with mock.patch.object(bench_tool.sys, 'argv', ['bench.py', '--config', config, '--mihomo', core]), \
                    mock.patch.object(bench_tool.subprocess, 'Popen') as launch, \
                    self.assertRaises(SystemExit) as caught:
                bench_tool.main()
            self.assertIsInstance(caught.exception.code, str)
            self.assertIn('JSON-form', caught.exception.code)
            launch.assert_not_called()


class Ports(unittest.TestCase):
    """#334: one distinct port per proxy, and a dead core never counts as ready."""
    def test_free_ports_are_distinct(self):
        ports = bench_tool.free_ports(6)
        self.assertEqual(len(set(ports)), 6)

    def test_repeated_port_is_refused(self):
        class Sock:
            def bind(self, addr):
                pass

            def getsockname(self):
                return ('127.0.0.1', 18080)

            def close(self):
                pass
        with mock.patch.object(bench_tool.socket, 'socket', side_effect=lambda: Sock()):
            with self.assertRaises(RuntimeError):
                bench_tool.free_ports(2)

    def test_exited_core_is_not_ready_even_if_port_answers(self):
        proc = mock.Mock()
        proc.poll.return_value = 1
        with mock.patch.object(bench_tool.socket, 'create_connection') as connect:
            self.assertFalse(bench_tool.wait_port(18080, timeout=1, proc=proc))
        connect.assert_not_called()

    def test_core_exiting_during_connect_is_not_ready(self):
        proc = mock.Mock()
        proc.poll.side_effect = [None, 1]
        with mock.patch.object(bench_tool.socket, 'create_connection'):
            self.assertFalse(bench_tool.wait_port(18080, timeout=1, proc=proc))

    def test_two_proxies_get_two_listener_ports(self):
        with tempfile.TemporaryDirectory() as directory:
            config = os.path.join(directory, 'input.json')
            core = os.path.join(directory, 'core')
            work = os.path.join(directory, 'work')
            os.mkdir(work)
            with open(config, 'w', encoding='utf-8') as f:
                json.dump({'proxies': [{'name': 'a', 'type': 'vless'}, {'name': 'b', 'type': 'tuic'}]}, f)
            open(core, 'w').close()
            seen = {}

            def launch(*args, **kwargs):
                with open(os.path.join(work, 'config.yaml'), encoding='utf-8') as f:
                    seen['conf'] = json.load(f)
                raise PermissionError('stop here')
            with mock.patch.object(bench_tool.sys, 'argv', ['bench.py', '--config', config, '--mihomo', core]), \
                    mock.patch.object(bench_tool.tempfile, 'mkdtemp', return_value=work), \
                    mock.patch.object(bench_tool.subprocess, 'Popen', side_effect=launch):
                with self.assertRaises(PermissionError):
                    bench_tool.main()
            listeners = [l['port'] for l in seen['conf']['listeners']]
            self.assertEqual(len(set(listeners)), 2)


class LatencyStatus(unittest.TestCase):
    """#336: a controlled /generate_204 that answers anything but 204 is a failed sample."""
    def setUp(self):
        self.status = 200

        owner = self

        class Fixture(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'' if owner.status == 204 else b'<html>maintenance page</html>'
                self.send_response(owner.status)
                if owner.status != 204:
                    self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%d/generate_204' % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def test_200_page_is_a_failure_when_204_is_expected(self):
        errors = []
        result = bench.latency(n=2, url=self.url, errors=errors, allow_redirects=False, expect_status=204)
        self.assertEqual(result['fails'], 2)
        self.assertIsNone(result['median'])
        self.assertEqual(errors, ['latency: unexpected HTTP 200'])

    def test_204_is_a_sample(self):
        self.status = 204
        result = bench.latency(n=2, url=self.url, allow_redirects=False, expect_status=204)
        self.assertEqual(result['fails'], 0)
        self.assertIsNotNone(result['median'])

    def test_run_with_origin_expects_204(self):
        calls = []
        with mock.patch.object(bench, 'latency', side_effect=lambda *a, **kw: calls.append(kw) or
                               {'median': None, 'p90': None, 'min': None, 'fails': 1}), \
                mock.patch.object(bench, 'download', return_value=0.0), \
                mock.patch.object(bench, 'upload', return_value=0.0), \
                contextlib.redirect_stdout(io.StringIO()):
            bench.run(origin='http://127.0.0.1:9', log=lambda _: None)
        self.assertEqual(calls[0]['expect_status'], 204)


if __name__ == '__main__':
    unittest.main()
