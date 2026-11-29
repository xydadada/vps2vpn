"""0.2.53 security & reliability fixes, misc: python -m unittest tests.test_security_053_misc -v

- api/me (member page and the app, by link or by sign-in) never carries whole client addresses while admin
  api/state keeps full addresses
"""
import json
import unittest
from unittest import mock

from tests import test_member_page as tm
from vps2vpn import cores, db, secure


class OnlineAddressesMasked(tm.Server):
    def test_api_me_masks_online_ips_while_admin_keeps_them(self):
        uid = db.add_user('ivy', 20)
        db.update_user(uid, login_hash=secure.hash_password('ivypassword'))
        token = db.user(uid)['sub_token']
        detail = {uid: {'protocols': ['reality'], 'ips': ['203.0.113.77', '2001:db8:1:2::5'], 'conns': 2,
                        'devices': 2}}
        with mock.patch.object(cores, 'online_detail', return_value=detail):
            st, me = self.j('GET', '/s/%s/api/me' % token)
            self.assertEqual(st, 200, me)
            self.assertEqual(me['online']['ips'], ['203.0.x.x', '2001:db8:x:x:...'])
            self.assertEqual(me['online']['devices'], 2)
            self.assertNotIn('203.0.113.77', json.dumps(me))
            st, d = self.j('POST', '/mem/api/login', {'name': 'ivy', 'password': 'ivypassword'})
            self.assertEqual(st, 200, d)
            st, me = self.j('GET', '/mem/api/me')
            self.assertEqual(st, 200, me)
            self.assertEqual(me['online']['ips'], ['203.0.x.x', '2001:db8:x:x:...'])
            self.assertNotIn('203.0.113.77', json.dumps(me))
            self.assertNotIn('2001:db8:1:2::5', json.dumps(me))
            # admin panel still sees full online IPs
            self.cookie = ''
            st, d = self.j('POST', '/adm/api/login', {'username': 'admin', 'password': 'adminpassword'})
            self.assertEqual(st, 200, d)
            st, state = self.j('GET', '/adm/api/state')
            self.assertEqual(st, 200, state)
            row = next(u for u in state['users'] if u['id'] == uid)
            self.assertEqual(row['online']['ips'], ['203.0.113.77', '2001:db8:1:2::5'])

    def test_no_one_online(self):
        uid = db.add_user('quiet', 20)
        with mock.patch.object(cores, 'online_detail', return_value={}):
            st, me = self.j('GET', '/s/%s/api/me' % db.user(uid)['sub_token'])
        self.assertEqual(st, 200, me)
        self.assertIsNone(me['online'])


if __name__ == '__main__':
    unittest.main()
