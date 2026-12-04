"""0.2.53 security review: a new link asked for through the link also ends a member-centre password set through it.
python -m unittest tests.test_security_053_login -v

Anyone who holds a subscription link may set (or replace) the account's member-centre password without the old
one. Before 0.2.53 a new link kept that password, so whoever had the old link signed in by name and read the new
link: the hard kick ("kick other devices", "change my link") did not cut them off.
"""
import json
import threading
import time
import unittest
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import certs, db, devices, members, secure, web

DEV1 = '3f2c9a1e-7b1d-4c3e-9a55-0d1e2f3a4b5c'
RID1 = 'kick-replay-0123456789abcdef'
RID2 = 'kick-replay-fedcba9876543210'


class LinkSetPassword(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(public_host='127.0.0.1', setup_done=True, member_path='mem', panel_path='adm',
                        admin_hash=secure.hash_password('adminpassword'), client_devices=True)
        certs.ensure_self_signed('127.0.0.1')
        self.httpd = web.Server(('127.0.0.1', 0), web.Handler, web.TLSContext())
        self.port = self.httpd.server_address[1]
        db.set_settings(panel_port=self.port)
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        self.cookie = ''
        web._fails.clear()
        devices._kicks.clear()
        devices._replays.clear()
        self._apply = web.apply_async
        web.apply_async = lambda force=False: None
        self.uid = db.add_user('tia', 20)

    def tearDown(self):
        web.apply_async = self._apply
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(5)
        super().tearDown()

    req = tu.Web.req

    def j(self, *a, cookie=''):
        self.cookie = cookie
        st, body, _ = self.req(*a)
        return st, json.loads(body or b'{}'), self.cookie

    def link(self):
        return '/s/%s/api/' % db.user(self.uid)['sub_token']

    def sign_in(self, password):
        """Member-centre sign-in by name; returns (status, cookie)."""
        web._fails.clear()
        st, _, cookie = self.j('POST', '/mem/api/login', {'name': 'tia', 'password': password})
        return st, cookie

    def set_by_link(self, password):
        st, d, _ = self.j('POST', self.link() + 'password', {'new': password})
        self.assertEqual(st, 200, d)

    def test_kick_others_from_the_app_ends_a_password_the_link_set(self):
        self.set_by_link('borrowed-pass')                 # the friend who had the link
        self.assertEqual(db.user(self.uid)['login_by_link'], 1)
        self.assertEqual(self.sign_in('borrowed-pass')[0], 200)
        old_api = self.link()
        st, d, _ = self.j('POST', old_api + 'devices/kick-others', {'device_id': DEV1, 'request_id': RID1})
        self.assertEqual(st, 200, d)
        self.assertIs(d.get('login_cleared'), True)
        u = db.user(self.uid)
        self.assertEqual((u['login_hash'], u['login_by_link']), ('', 0))
        self.assertEqual(self.sign_in('borrowed-pass')[0], 403)     # the new link stays with whoever asked for it
        # retrying with the same request_id keeps login_cleared consistent
        st2, d2, _ = self.j('POST', old_api + 'devices/kick-others', {'device_id': DEV1, 'request_id': RID1})
        self.assertEqual(st2, 200, d2)
        self.assertTrue(d2.get('replayed'))
        self.assertEqual(d2['sub_url'], d['sub_url'])
        self.assertIs(d2.get('login_cleared'), True)

    def test_racing_kick_replay_keeps_login_cleared(self):
        self.set_by_link('borrowed-pass')
        old_api = self.link()
        rotate = db.rotate_user
        results = []

        def slow_rotate(uid, **kw):
            time.sleep(0.4)
            return rotate(uid, **kw)

        def call():
            h = type(self)
            c = h.__new__(h)
            c.port = self.port
            c.cookie = ''
            st, body, _ = tu.Web.req(c, 'POST', old_api + 'devices/kick-others',
                                     {'device_id': DEV1, 'request_id': RID2})
            results.append((st, json.loads(body or b'{}')))

        with mock.patch.object(db, 'rotate_user', slow_rotate):
            threads = [threading.Thread(target=call) for _ in range(2)]
            for t in threads:
                t.start()
                time.sleep(0.1)
            for t in threads:
                t.join(10)
        self.assertEqual(sorted(st for st, _ in results), [200, 200])
        self.assertTrue(all(d.get('login_cleared') is True for _, d in results), results)
        self.assertEqual(len({d['sub_url'] for _, d in results}), 1)

    def test_rotate_from_the_link_page_ends_a_replaced_password(self):
        db.update_user(self.uid, login_hash=secure.hash_password('owner-pass'))     # e.g. from registration
        self.set_by_link('taken-over')                     # replaced through the link, no old password needed
        st, d, _ = self.j('POST', self.link() + 'rotate', {})
        self.assertEqual(st, 200, d)
        self.assertIs(d.get('login_cleared'), True)
        self.assertEqual(self.sign_in('taken-over')[0], 403)
        # the new link page sets a password again
        st, d, _ = self.j('GET', self.link() + 'me')
        self.assertIs(d['has_login'], False)
        self.set_by_link('fresh-pass1')
        self.assertEqual(self.sign_in('fresh-pass1')[0], 200)

    def test_changing_it_with_the_old_password_keeps_the_mark(self):
        self.set_by_link('link-pass1')
        st, cookie = self.sign_in('link-pass1')
        self.assertEqual(st, 200)
        st, d, _ = self.j('POST', '/mem/api/password', {'old': 'link-pass1', 'new': 'link-pass2'}, cookie=cookie)
        self.assertEqual(st, 200, d)
        self.assertEqual(db.user(self.uid)['login_by_link'], 1)     # knowing it proves no more than the link did
        st, d, _ = self.j('POST', self.link() + 'rotate', {})
        self.assertIs(d.get('login_cleared'), True)
        self.assertEqual(self.sign_in('link-pass2')[0], 403)

    def test_registration_and_admin_passwords_stay(self):
        code = members.create_invite('admin', 10, 7)['code']
        uid = members.register(code, 'reg-user', 'reg-password')
        self.assertEqual(db.user(uid)['login_by_link'], 0)
        tok = db.user(uid)['sub_token']
        st, d, _ = self.j('POST', '/s/%s/api/rotate' % tok, {})
        self.assertEqual(st, 200, d)
        self.assertNotIn('login_cleared', d)
        self.assertNotEqual(db.user(uid)['login_hash'], '')
        # the admin sets a password: it is not one a link holder chose, even over an old link-set one
        self.set_by_link('link-pass1')
        self.cookie = ''
        st, _, admin = self.j('POST', '/adm/api/login', {'username': 'admin', 'password': 'adminpassword'})
        self.assertEqual(st, 200)
        st, d, _ = self.j('POST', '/adm/api/users/%d/login' % self.uid, {'password': 'admin-set-1'}, cookie=admin)
        self.assertEqual(st, 200, d)
        self.assertEqual(db.user(self.uid)['login_by_link'], 0)
        old_api = self.link()
        st, d, _ = self.j('POST', old_api + 'devices/kick-others', {'device_id': DEV1, 'request_id': RID1})
        self.assertEqual(st, 200, d)
        self.assertNotIn('login_cleared', d)
        self.assertEqual(self.sign_in('admin-set-1')[0], 200)
        # replay of a kick that did not clear the password also omits login_cleared
        st2, d2, _ = self.j('POST', old_api + 'devices/kick-others', {'device_id': DEV1, 'request_id': RID1})
        self.assertEqual(st2, 200, d2)
        self.assertTrue(d2.get('replayed'))
        self.assertNotIn('login_cleared', d2)

    def test_member_centre_rotation_keeps_it_admin_rotation_ends_it(self):
        self.set_by_link('link-pass1')
        st, cookie = self.sign_in('link-pass1')
        st, d, _ = self.j('POST', '/mem/api/rotate', {}, cookie=cookie)
        self.assertEqual(st, 200, d)
        self.assertNotIn('login_cleared', d)                  # this one proved the password itself
        self.assertEqual(self.sign_in('link-pass1')[0], 200)
        st, _, admin = self.j('POST', '/adm/api/login', {'username': 'admin', 'password': 'adminpassword'})
        st, d, _ = self.j('POST', '/adm/api/users/%d/rotate' % self.uid, {}, cookie=admin)
        self.assertEqual(st, 200, d)
        # 2026-12-04: the admin's new link (given because the old one leaked) ends a password set through the
        # old link too: whoever held it could have set it and would read the new link by signing in
        self.assertNotEqual(self.sign_in('link-pass1')[0], 200)
        self.assertEqual(db.user(self.uid)['login_hash'], '')


class Backup(tu.Base):
    def test_the_mark_survives_a_restore(self):
        uid = db.add_user('tia', 20)
        db.update_user(uid, login_hash=secure.hash_password('link-pass1'), login_by_link=1)
        data = json.loads(json.dumps(db.export_all()))
        self.assertEqual(data['users'][0]['login_by_link'], 1)
        db.import_all(data)
        self.assertEqual(db.user(uid)['login_by_link'], 1)
        old = json.loads(json.dumps(data))
        del old['users'][0]['login_by_link']                     # a backup from before 0.2.53
        db.import_all(old)
        self.assertEqual(db.user(uid)['login_by_link'], 0)
        for bad in (2, -1, 'yes', 1.5):
            broken = json.loads(json.dumps(data))
            broken['users'][0]['login_by_link'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                db.import_all(broken)
        self.assertEqual(db.user(uid)['login_by_link'], 0)       # a refused backup changes nothing


if __name__ == '__main__':
    unittest.main()
