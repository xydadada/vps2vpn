"""One command adds a new server (#461): python -m unittest tests.test_join_one_command -v"""
import json
import time
from unittest import mock

from tests import test_admin as ta
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import __main__ as cli
from vps2vpn import cluster, db, joining

quiet = lambda *_: None


def _invite(name=''):
    s = db.settings()
    return joining.make_invite(s, 'http://203.0.113.7:%d' % s['panel_port'], name)


class Invitation(tu.Base):
    def test_round_trip(self):
        code, cmd, exp = _invite('Tokyo\n')
        inv = joining.parse(code)
        self.assertEqual(inv['url'], 'https://203.0.113.7:54321/' + db.settings()['panel_path'])   # always HTTPS
        self.assertEqual(inv['name'], 'Tokyo')
        self.assertEqual(len(inv['pin']), 64)
        self.assertEqual(inv['exp'], exp)
        self.assertIn("V2V_JOIN='%s'" % code, cmd)
        self.assertTrue(cmd.startswith('sudo '))
        self.assertIn(joining.INSTALL_URL, cmd)
        self.assertEqual(len(joining.invites()), 1)
        self.assertNotIn(inv['token'], json.dumps(joining._load()))          # only its hash is kept

    def test_damaged(self):
        for bad in ('', 'v2v1.abc', 'v2vi1.!!', 'v2vi1.' + 'A' * 40, "v2vi1.abc'; rm -rf /"):
            with self.assertRaises(ValueError):
                joining.parse(bad)

    def test_old_ones_are_dropped(self):
        for _ in range(joining.MAX_INVITES + 3):
            _invite()
        self.assertEqual(len(joining.invites()), joining.MAX_INVITES)
        self.assertEqual(joining.invites(now=time.time() + joining.LIFE + 1), [])

    def test_accept_once(self):
        code, _, _ = _invite('Tokyo')
        token = joining.parse(code)['token']
        added = {'id': 'aaaaaaa1', 'name': 'Tokyo', 'url': 'https://203.0.113.9:1/p', 'key': 'k'}
        with mock.patch.object(cluster, 'parse_join_code', return_value={'key': 'k', 'url': added['url']}), \
                mock.patch.object(cluster, 'add_server', return_value=added) as add:
            self.assertEqual(joining.accept(token, 'v2v1.x', 'ignored', quiet)['name'], 'Tokyo')
            add.assert_called_once_with('v2v1.x', 'Tokyo')                 # the owner's name wins
            with self.assertRaises(joining.Refused):
                joining.accept(token, 'v2v1.x', '', quiet)                  # used
        with self.assertRaises(joining.Refused):
            joining.accept('x' * 32, 'v2v1.x', '', quiet)

    def test_unreachable_keeps_the_invitation(self):
        code, _, _ = _invite()
        token = joining.parse(code)['token']
        with mock.patch.object(cluster, 'parse_join_code', return_value={'key': 'k', 'url': 'https://203.0.113.9:1/p'}), \
                mock.patch.object(cluster, 'add_server', side_effect=ValueError('cannot reach that server: timed out')):
            with self.assertRaises(ValueError):
                joining.accept(token, 'v2v1.x', '', quiet)
        self.assertEqual(len(joining.invites()), 1)

    def test_already_joined_is_fine(self):
        db.set_settings(servers=[{'id': 'aaaaaaa1', 'name': 'Tokyo', 'url': 'https://203.0.113.9:1/p', 'key': 'k'}])
        code, _, _ = _invite()
        with mock.patch.object(cluster, 'parse_join_code', return_value={'key': 'k', 'url': 'https://203.0.113.9:1/p'}), \
                mock.patch.object(cluster, 'add_server') as add:
            self.assertEqual(joining.accept(joining.parse(code)['token'], 'v2v1.x', '', quiet)['id'], 'aaaaaaa1')
        add.assert_not_called()


class NewServer(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True)
        code, _, _ = _invite()
        self.inv = joining.start(code)

    def post(self, status, ans):
        calls = []

        def post(url, pin, body, timeout=40):
            calls.append((url, pin, body))
            return status, ans
        return post, calls

    def test_joined(self):
        post, calls = self.post(200, {'ok': True, 'name': 'Tokyo'})
        self.assertEqual(joining.step(quiet, post), 'joined')
        url, pin, body = calls[0]
        self.assertEqual((url, pin), (self.inv['url'], self.inv['pin']))
        self.assertEqual(cluster.parse_join_code(body['code'])['key'], db.settings()['node_key'])
        self.assertIsNone(joining.pending())
        self.assertEqual(joining.status()['joined']['name'], 'Tokyo')

    def test_waits_for_the_firewall(self):
        post, _ = self.post(502, {'error': 'cannot reach that server: timed out'})
        self.assertEqual(joining.step(quiet, post), 'waiting')
        self.assertEqual(joining.pending()['tries'], 1)
        self.assertIn('cannot reach', joining.status()['pending']['error'])

    def test_refused_stops(self):
        post, _ = self.post(403, {'error': 'unknown, used or expired', 'final': True})
        self.assertEqual(joining.step(quiet, post), 'failed')
        self.assertIsNone(joining.pending())
        self.assertEqual(joining.step(quiet, post), None)

    def test_expired_stops(self):
        joining._save(pending=dict(joining.pending(), exp=int(time.time()) - 1))
        post, calls = self.post(200, {'ok': True})
        self.assertEqual(joining.step(quiet, post), 'failed')
        self.assertEqual(calls, [])

    def test_quick_setup_without_an_account(self):
        db.set_settings(setup_done=False)
        cli.quick_setup(None, first_user=False)
        self.assertTrue(db.settings()['setup_done'])
        self.assertEqual(db.users(), [])


class OverHttps(ta.AdminWeb):
    def test_node_join_endpoint(self):
        code, _, _ = joining.make_invite(db.settings(), 'https://127.0.0.1:%d' % self.port, 'Tokyo')
        token = joining.parse(code)['token']
        st, body, _ = self.req('POST', '/adm/api/node-join', {'t': 'y' * 32, 'code': 'v2v1.x'})
        self.assertEqual(st, 403)
        self.assertTrue(json.loads(body)['final'])
        with mock.patch.object(cluster, 'parse_join_code', return_value={'key': 'k', 'url': 'https://203.0.113.9:1/p'}), \
                mock.patch.object(cluster, 'add_server', side_effect=ValueError('cannot reach that server: x')):
            st, body, _ = self.req('POST', '/adm/api/node-join', {'t': token, 'code': 'v2v1.x'})
        self.assertEqual((st, json.loads(body)['final']), (502, False))
        with mock.patch.object(cluster, 'parse_join_code', return_value={'key': 'k', 'url': 'https://203.0.113.9:1/p'}), \
                mock.patch.object(cluster, 'add_server', return_value={'id': 'aaaaaaa1', 'name': 'Tokyo'}):
            st, body, _ = self.req('POST', '/adm/api/node-join', {'t': token, 'code': 'v2v1.x'})
        self.assertEqual((st, json.loads(body)), (200, {'ok': True, 'name': 'Tokyo'}))

    def test_a_joined_server_takes_no_new_ones(self):
        db.set_settings(node_master='main-sg')
        st, body, _ = self.req('POST', '/adm/api/node-join', {'t': 'y' * 32, 'code': 'v2v1.x'})
        self.assertEqual(st, 403)

    def test_invite_needs_login(self):
        st, _, _ = self.req('POST', '/adm/api/server-invite', {})
        self.assertEqual(st, 401)
        self.login()
        st, body, _ = self.req('POST', '/adm/api/server-invite', {'name': 'Seoul'})
        self.assertEqual(st, 200)
        self.assertIn("V2V_JOIN='v2vi1.", json.loads(body)['command'])

    def test_pinned_post_reaches_the_endpoint(self):
        # the real client against the real panel, pinned to its certificate
        code, _, _ = joining.make_invite(db.settings(), 'https://127.0.0.1:%d' % self.port)
        inv = joining.parse(code)
        st, ans = joining._post(inv['url'], inv['pin'], {'t': 'z' * 32, 'code': 'v2v1.x'})
        self.assertEqual(st, 403)
        with self.assertRaisesRegex(ValueError, 'another certificate'):
            joining._post(inv['url'], 'ab' * 32, {'t': 'z' * 32})


for _name in [n for n in vars(ta.AdminWeb) if n.startswith('test_')]:
    setattr(OverHttps, _name, None)       # AdminWeb's own tests run once, in AdminWeb
