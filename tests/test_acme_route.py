"""Reaching Let's Encrypt when the way out is filtered: a local WARP proxy or a configured HTTP proxy (#403)."""
import http.server
import json
import os
import threading
import unittest
from unittest import mock

from tests import test_unit as tu          # noqa: F401  sets VPS2VPN_ROOT / dev mode first
from vps2vpn import certs, netio

DIRECTORY = {'newNonce': 'x', 'newAccount': 'x', 'newOrder': 'x', 'meta': {'profiles': {'shortlived': ''}}}
NOWHERE = 'http://acme.invalid/directory'       # .invalid never resolves: the direct way always fails


class _Proxy(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        _Proxy.seen.append(self.path)
        body = json.dumps(DIRECTORY).encode() if self.path.startswith('http://') else b'{}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class AcmeRoute(unittest.TestCase):
    def setUp(self):
        env = {k: v for k, v in os.environ.items() if 'proxy' not in k.lower()}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Proxy)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = 'http://127.0.0.1:%d' % self.srv.server_address[1]
        _Proxy.seen = []
        self.logged = []

    def test_setting_values(self):
        for ok in ('auto', 'direct', 'http://127.0.0.1:40000', 'http://proxy.example.com:3128/', 'http://[::1]:8080'):
            self.assertIsNone(certs.proxy_setting_error(ok), ok)
        for bad in ('', 'socks5://127.0.0.1:40000', 'http://127.0.0.1', 'http://h:0', 'http://h:70000',
                    'http://u:p@h:1', 'https://h:1'):
            self.assertTrue(certs.proxy_setting_error(bad), bad)

    def test_auto_uses_local_warp_when_direct_fails(self):
        with mock.patch.object(certs, 'WARP_PROXY', self.url):
            via, found = certs.acme_route(NOWHERE, 'auto', self.logged.append)
        self.assertEqual(via, self.url)
        self.assertEqual(found['newOrder'], 'x')
        self.assertEqual(_Proxy.seen, [NOWHERE])            # the proxy got the full address (proxy request)
        self.assertIn('WARP', self.logged[0])

    def test_auto_without_a_local_proxy_reports_the_direct_failure(self):
        self.srv.shutdown()
        self.srv.server_close()
        with mock.patch.object(certs, 'WARP_PROXY', self.url):
            with self.assertRaises(OSError):
                certs.acme_route(NOWHERE, 'auto', self.logged.append)
        self.assertEqual(self.logged, [])

    def test_direct_never_tries_the_proxy(self):
        with mock.patch.object(certs, 'WARP_PROXY', self.url):
            with self.assertRaises(OSError):
                certs.acme_route(NOWHERE, 'direct', self.logged.append)
        self.assertEqual(_Proxy.seen, [])

    def test_configured_proxy_is_used_straight_away(self):
        via, found = certs.acme_route(NOWHERE, self.url, self.logged.append)
        self.assertEqual(via, self.url)
        self.assertEqual(_Proxy.seen, [NOWHERE])

    def test_a_proxy_that_does_not_give_a_directory_is_an_error(self):
        with mock.patch.object(certs, 'WARP_PROXY', self.url), \
                mock.patch.object(certs._Acme, 'fetch', side_effect=[OSError('timed out'), ValueError('not an ACME directory')]):
            with self.assertRaises(certs.AcmeError) as e:
                certs.acme_route(NOWHERE, 'auto', self.logged.append)
        self.assertIn('timed out', str(e.exception))
        self.assertIn('WARP', str(e.exception))

    def test_requests_after_the_directory_keep_the_proxy(self):
        ac = certs._Acme.__new__(certs._Acme)
        ac.proxy, ac._nonce, ac.dir = self.url, None, {'newNonce': NOWHERE}
        seen = []
        real = netio.urlopen

        def spy(req, deadline, timeout=None, context=None, proxy=None):
            seen.append(proxy)
            return real(req, deadline, timeout=timeout, context=context, proxy=proxy)
        with mock.patch.object(netio, 'urlopen', spy):
            try:
                ac._nonce_get()
            except Exception:
                pass                     # the fake proxy has no HEAD; only the route matters here
        self.assertEqual(seen, [self.url])


if __name__ == '__main__':
    unittest.main()
