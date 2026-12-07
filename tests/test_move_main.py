"""Moving the main server in one step (#462): python -m unittest tests.test_move_main -v"""
import json
import time
from unittest import mock

from tests import test_admin as ta
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import cluster, db, moving, notify, secure

quiet = lambda *_: None


def _ticket():
    s = db.settings()
    return moving.make_ticket(s, 'http://203.0.113.7:%d' % s['panel_port'])


class OldServer(tu.Base):
    def test_ticket(self):
        code, cmd, exp = _ticket()
        t = moving.parse(code)
        self.assertEqual(t['port'], 54321)
        self.assertTrue(t['url'].startswith('https://203.0.113.7:54321/'))
        self.assertIn('V2V_PANEL_PORT=54321 ', cmd)                         # the links keep their port
        self.assertIn("V2V_MOVE='%s'" % code, cmd)
        self.assertNotIn(t['token'], json.dumps(moving._load()))

    def test_damaged(self):
        for bad in ('', 'v2vi1.' + 'A' * 30, 'v2vm1.' + 'A' * 40, "v2vm1.x'; reboot"):
            with self.assertRaises(ValueError):
                moving.parse(bad)

    def test_export_once_then_moved(self):
        db.add_user('alice')
        code, _, _ = _ticket()
        token = moving.parse(code)['token']
        with self.assertRaises(PermissionError):
            moving.export('x' * 32, '198.51.100.20', '198.51.100.20')
        with self.assertRaises(PermissionError):
            moving.finish(token)                                             # nothing exported yet
        data = moving.export(token, '10.0.0.5', '198.51.100.20')             # a private "host": its address instead
        self.assertEqual([u['name'] for u in data['users']], ['alice'])
        with self.assertRaises(PermissionError):
            moving.export(token, '198.51.100.20', '198.51.100.20')           # once
        self.assertIsNone(moving.moved())
        self.assertEqual(moving.finish(token), '198.51.100.20')
        self.assertEqual(moving.moved()['to'], '198.51.100.20')

    def test_expired(self):
        code, _, _ = _ticket()
        token = moving.parse(code)['token']
        with mock.patch.object(moving.time, 'time', return_value=time.time() + moving.LIFE + 5):
            with self.assertRaises(PermissionError):
                moving.export(token, '', '198.51.100.20')

    def test_moved_server_is_quiet(self):
        moving._save(moved={'to': '198.51.100.20', 'at': 1})
        db.set_settings(tg_token='1:x', tg_chat='5', tg_verified=True)
        with mock.patch.object(notify, '_call') as call:
            self.assertFalse(notify.send('hi'))
        call.assert_not_called()
        loc = moving.redirect(db.settings(), '/s/' + 'a' * 20, 'flag=clash', False)
        self.assertEqual(loc, 'http://198.51.100.20:54321/s/' + 'a' * 20 + '?flag=clash')
        self.assertEqual(moving.still_coming(), 1)
        db.set_settings(domain='vpn.example.com')
        self.assertIsNone(moving.redirect(db.settings(), '/s/' + 'a' * 20, '', True))    # DNS moves it
        moving.undo()
        self.assertIsNone(moving.moved())

    def test_ipv6_redirect(self):
        moving._save(moved={'to': '2001:db8::5', 'at': 1})
        self.assertEqual(moving.redirect(db.settings(), '/mem/', '', True), 'https://[2001:db8::5]:54321/mem/')


class NewServer(tu.Base):
    def setUp(self):
        super().setUp()
        code, _, _ = _ticket()
        self.t = moving.start(code)
        self.backup = db.export_all()

    def post(self, export=(200, None), done=(200, {'ok': True})):
        calls = []

        def post(url, pin, body, timeout=40, api='', limit=0):
            calls.append((api, body))
            if api == 'move-export':
                return export[0], export[1] if export[1] is not None else self.backup
            return done
        return post, calls

    def test_done(self):
        restored = []
        post, calls = self.post()
        self.assertEqual(moving.step(quiet, post, restored.append), 'done')
        self.assertEqual(restored, [self.backup])
        self.assertEqual([c[0] for c in calls], ['move-export', 'move-done'])
        self.assertEqual(calls[0][1]['t'], self.t['token'])
        self.assertIsNone(moving.pending())
        self.assertTrue(moving.status()['done']['ok'])

    def test_old_server_down_waits(self):
        post, _ = self.post(export=(502, {'error': 'busy'}))
        self.assertEqual(moving.step(quiet, post, lambda d: None), 'waiting')
        self.assertTrue(moving.pending())

    def test_refused_stops(self):
        post, _ = self.post(export=(403, {'error': 'used'}))
        self.assertEqual(moving.step(quiet, post, lambda d: None), 'failed')
        self.assertIsNone(moving.pending())

    def test_restore_refused(self):
        post, calls = self.post()
        self.assertEqual(moving.step(quiet, post, mock.Mock(side_effect=ValueError('bad'))), 'failed')
        self.assertEqual([c[0] for c in calls], ['move-export'])           # the old one is not told "done"
        self.assertIn('restore failed', moving.status()['done']['error'])


class OverHttps(ta.AdminWeb):
    def test_ticket_needs_the_password(self):
        self.login()
        st, body, _ = self.req('POST', '/adm/api/move', {'action': 'ticket', 'password': 'wrong'})
        self.assertEqual(st, 403)
        st, body, _ = self.req('POST', '/adm/api/move', {'action': 'ticket', 'password': 'adminpassword'})
        self.assertEqual(st, 200)
        self.assertIn("V2V_MOVE='v2vm1.", json.loads(body)['command'])

    def test_whole_move_over_https(self):
        db.add_user('alice')
        code, _, _ = moving.make_ticket(db.settings(), 'https://127.0.0.1:%d' % self.port)
        t = moving.parse(code)
        from vps2vpn import joining
        p = mock.patch.object(moving, '_public_address', return_value=True)
        p.start()
        self.addCleanup(p.stop)
        st, data = joining._post(t['url'], t['pin'], {'t': t['token'], 'host': '198.51.100.20'},
                                 api='move-export', limit=db.BACKUP_MAX)
        self.assertEqual(st, 200)
        self.assertEqual([u['name'] for u in data['users']], ['alice'])
        st, _ = joining._post(t['url'], t['pin'], {'t': t['token']}, api='move-done')
        self.assertEqual(st, 200)
        self.assertEqual(moving.moved()['to'], '198.51.100.20')
        # now the subscription links go on to the new address, the admin panel stays
        uid = db.users()[0]['id']
        tok = db.user(uid)['sub_token']
        st, _, r = self.req('GET', '/s/' + tok)
        self.assertEqual(st, 302)
        self.assertEqual(r.getheader('Location'), 'https://198.51.100.20:%d/s/%s' % (self.port, tok))
        self.login()
        st, body, _ = self.req('GET', '/adm/api/move')
        self.assertEqual(json.loads(body)['moved']['still'], 1)

    def test_bad_ticket(self):
        st, _, _ = self.req('POST', '/adm/api/move-export', {'t': 'q' * 32})
        self.assertEqual(st, 403)


class SyncStops(tu.Base):
    def test_loop_skips_when_moved(self):
        moving._save(moved={'to': '198.51.100.20', 'at': 1})
        stop = mock.Mock()
        stop.is_set.side_effect = [False, False, True]
        with mock.patch.object(cluster._wake, 'wait'), mock.patch.object(cluster.time, 'sleep'), \
                mock.patch.object(cluster, 'sync_all') as sync:
            cluster.loop(stop, quiet)
        sync.assert_not_called()


for _name in [n for n in vars(ta.AdminWeb) if n.startswith('test_')]:
    setattr(OverHttps, _name, None)       # AdminWeb's own tests run once, in AdminWeb
_ = secure
