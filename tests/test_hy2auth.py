"""#222: Hysteria asks the panel who may log in, so an account change does not restart it."""
import http.client
import http.server
import json
import os
import socket
import stat
import threading
from unittest import mock

from tests import test_unit as tu
from tests.test_053 import OK, Patched, _quiet_apply
from vps2vpn import cores, db, hy2auth, paths, system


def free_port():
    with socket.socket() as so:
        so.bind(('127.0.0.1', 0))
        return so.getsockname()[1]


class Hy2Accounts(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(reality_enabled=False, hy2_enabled=True, tuic_enabled=False, hy2_auth_port=free_port())
        self.a = db.user(db.add_user('alice'))

    def test_account_changes_leave_the_hysteria_config_alone(self):
        changed = cores.write_configs()
        self.assertIn(paths.HY2_CONFIG, changed)
        self.assertIn(paths.HY2_ACCOUNTS, changed)
        with open(paths.HY2_CONFIG, encoding='utf-8') as f:
            self.assertNotIn(self.a['hy2_pass'], f.read())      # no password in the core's config any more
        self.assertEqual(stat.S_IMODE(os.stat(paths.HY2_ACCOUNTS).st_mode), 0o600)
        b = db.add_user('bob')
        changed = cores.write_configs()
        self.assertNotIn(paths.HY2_CONFIG, changed)              # a new account: no Hysteria restart
        self.assertIn(paths.HY2_ACCOUNTS, changed)
        self.assertEqual(hy2auth.check('u%d:%s' % (b, db.user(b)['hy2_pass'])), cores.hy2_stat_id(db.user(b)))
        db.update_user(b, enabled=0, disabled_reason='quota')
        changed = cores.write_configs()
        self.assertEqual(changed, [paths.HY2_ACCOUNTS])
        self.assertIsNone(hy2auth.check('u%d:%s' % (b, db.user(b)['hy2_pass'])))

    def test_apply_kicks_instead_of_restarting_when_only_accounts_changed(self):
        cores.write_configs()
        db.add_user('bob')
        with mock.patch.object(cores, '_restart_owed', set()), Patched(_quiet_apply(
                ctl=(system, 'systemctl', {'return_value': OK}),
                kick=(cores, 'hy2_kick_strays', {'return_value': []}))) as m:
            changed = cores.apply()
            self.assertEqual(changed, [paths.HY2_ACCOUNTS])
            self.assertFalse([c for c in m[-2].call_args_list if c.args[0] == 'restart'])
            m[-1].assert_called_once()

    def test_a_missing_or_broken_list_lets_nobody_in(self):
        auth = 'u%d:%s' % (self.a['id'], self.a['hy2_pass'])
        self.assertIsNone(hy2auth.check(auth))
        cores.write_configs()
        self.assertEqual(hy2auth.check(auth), cores.hy2_stat_id(db.user(self.a['id'])))
        paths.write_atomic(paths.HY2_ACCOUNTS, '{"accounts": [1, 2]}')
        self.assertIsNone(hy2auth.check(auth))
        self.assertIsNone(hy2auth.check(''))
        self.assertIsNone(hy2auth.check(None))

    def test_the_listener_answers_hysteria(self):
        cores.write_configs()
        s = db.settings()
        srv = hy2auth.start(s)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        path = cores.hy2_auth_url(s).split(str(s['hy2_auth_port']), 1)[1]

        def post(p, body):
            c = http.client.HTTPConnection('127.0.0.1', s['hy2_auth_port'], timeout=5)
            try:
                c.request('POST', p, body=body, headers={'Content-Type': 'application/json'})
                r = c.getresponse()
                return r.status, r.read()
            finally:
                c.close()

        good = json.dumps({'addr': '198.51.100.9:4433', 'auth': 'u%d:%s' % (self.a['id'], self.a['hy2_pass']),
                           'tx': 0})
        code, body = post(path, good)
        self.assertEqual((code, json.loads(body)), (200, {'ok': True, 'id': cores.hy2_stat_id(db.user(self.a['id']))}))
        code, body = post(path, json.dumps({'addr': '198.51.100.9:4433', 'auth': 'u1:wrong', 'tx': 0}))
        self.assertEqual((code, json.loads(body)), (200, {'ok': False, 'id': ''}))
        self.assertEqual(post('/auth/not-the-secret', good)[0], 404)
        self.assertEqual(post(path, 'not json')[0], 400)
        self.assertEqual(post(path, 'x' * (hy2auth.MAX_BODY + 1))[0], 400)
        # a port already in use: no crash, the caller learns it
        logged = []
        self.assertIsNone(hy2auth.start(s, logged.append))
        self.assertTrue(logged)


class KickStrays(tu.Base):
    def test_online_ids_off_the_list_are_kicked(self):
        db.set_settings(reality_enabled=True, hy2_enabled=True, tuic_enabled=False)
        keep = db.add_user('keep')
        cores.write_configs()
        seen = []

        class Stats(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append(('GET', self.path, self.headers.get('Authorization')))
                body = json.dumps({cores.hy2_stat_id(db.user(keep)): 1, 'u999': 2}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers['Content-Length'])
                seen.append(('POST', self.path, json.loads(self.rfile.read(n))))
                self.send_response(200)
                self.send_header('Content-Length', '0')
                self.end_headers()

        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stats)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        s = dict(db.settings(), hy2_stats_port=srv.server_address[1])
        self.assertEqual(cores.hy2_kick_strays(s), ['u999'])
        self.assertEqual(seen, [('GET', '/online', s['stats_secret']), ('POST', '/kick', ['u999'])])
        # Hysteria not answering: nothing kicked, no exception
        self.assertEqual(cores.hy2_kick_strays(dict(s, hy2_stats_port=free_port()), timeout=0.5), [])
