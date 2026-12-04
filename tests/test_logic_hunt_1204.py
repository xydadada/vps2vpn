"""Business-logic hunt of 2026-12-04 (server): invite codes, ports.
python -m unittest tests.test_logic_hunt_1204 -v

H4-01  (#373) a member with two codes who used a little more than the kept 1 GB: the first friend to sign up is honoured
       while the quota still holds that share; only the code left over is void (both used to be)
H4-02  (#374) an inviter paused for a few minutes for too many devices: the friend's code still works (it was "void")
H4-03  (#375) Reality cannot be saved on a port the panel's own helpers listen on, nor on TCP 80 while certificates
       come from Let's Encrypt (renewals need it)
"""
import json
import time

from tests import test_admin as ta
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db, members, web

GB = 1 << 30


class FirstComeFirstServed(tu.Base):
    """H4-01"""

    def setUp(self):
        super().setUp()
        self.uid = db.add_user('amy', 10)
        self.a = members.create_invite('member', 4, 7, inviter=self.uid, by_member=True)
        self.b = members.create_invite('member', 4, 7, inviter=self.uid, by_member=True)

    def test_within_the_promise_both_codes_work(self):
        db.update_user(self.uid, used_down=int(1.5 * GB))       # 1.5 + 4 + 4 <= 10
        for code in (self.a, self.b):
            self.assertFalse(members.void_code(db.invite_by_code(code['code'])))
        members.register(self.a['code'], 'friend-a', 'password123')
        members.register(self.b['code'], 'friend-b', 'password123')
        self.assertEqual(members.given_away(self.uid), 8)

    def test_past_the_promise_the_first_one_is_still_honoured(self):
        db.update_user(self.uid, used_down=int(2.5 * GB))       # 2.5 + 4 + 4 > 10, but 2.5 + 4 still fits
        self.assertFalse(members.void_code(db.invite_by_code(self.a['code'])))
        self.assertFalse(members.void_code(db.invite_by_code(self.b['code'])))
        members.register(self.a['code'], 'friend-a', 'password123')
        # now 2.5 used + 4 shared: 3.5 GB left, not enough for the second 4 GB
        self.assertTrue(members.void_code(db.invite_by_code(self.b['code'])))
        with self.assertRaises(members.Refused):
            members.register(self.b['code'], 'friend-b', 'password123')
        self.assertEqual(members.given_away(self.uid), 4)

    def test_a_quota_lowered_below_one_share_voids_it(self):
        db.update_user(self.uid, quota_gb=3)
        for code in (self.a, self.b):
            self.assertTrue(members.void_code(db.invite_by_code(code['code'])))
            with self.assertRaises(members.Refused):
                members.register(code['code'], 'friend-%s' % code['id'], 'password123')


class DevicePauseKeepsCodes(tu.Base):
    """H4-02"""

    def test_a_device_pause_does_not_void_the_code(self):
        uid = db.add_user('bob', 10)
        code = members.create_invite('member', 2, 7, inviter=uid, by_member=True)
        self.assertTrue(db.pause_for_devices(uid, time.time() + 600))
        self.assertFalse(members.void_code(db.invite_by_code(code['code'])))
        new = members.register(code['code'], 'bob-friend', 'password123')
        self.assertEqual(db.user(new)['invited_by'], uid)

    def test_switched_off_or_expired_still_voids_it(self):
        for name, kv in (('off', {'enabled': 0, 'disabled_reason': 'manual'}),
                         ('late', {'expire_at': int(time.time()) - 60})):
            uid = db.add_user(name, 10)
            code = members.create_invite('member', 2, 7, inviter=uid, by_member=True)
            db.update_user(uid, **kv)
            self.assertTrue(members.void_code(db.invite_by_code(code['code'])), name)
            with self.assertRaises(members.Refused):
                members.register(code['code'], name + '-friend', 'password123')


class RealityPort(ta.AdminWeb):
    """H4-03"""

    def save(self, body):
        st, out, _ = self.req('POST', '/adm/api/settings', body)
        return st, json.loads(out)

    def test_helper_ports_are_refused(self):
        self.login()
        for port in (10085, 10086, 10087, 10088):
            st, out = self.save({'reality_port': port})
            self.assertEqual(st, 400, port)
            self.assertIn('used inside the server', out['error'])
        db.set_settings(traffic_api_port=12000)                  # a moved helper is what counts
        self.assertEqual(self.save({'reality_port': 12000})[0], 400)
        self.assertEqual(self.save({'reality_port': 10085})[0], 200)

    def test_port_80_only_with_self_signed_certificates(self):
        self.login()
        st, out = self.save({'reality_port': 80})
        self.assertEqual(st, 400)
        self.assertIn("Let's Encrypt", out['error'])
        self.assertEqual(self.save({'reality_port': 80, 'cert_mode': 'self'})[0], 200)
        self.assertEqual(self.save({'cert_mode': 'auto'})[0], 400)       # back to Let's Encrypt on 80: no
        self.assertEqual(db.settings()['cert_mode'], 'self')

    def test_an_install_already_on_such_a_port_saves_other_settings(self):
        self.login()
        db.set_settings(reality_port=80)
        self.assertEqual(self.save({'node_name': 'tokyo'})[0], 200)
        self.assertEqual(self.save({'reality_enabled': False, 'hy2_enabled': True})[0], 200)

    def test_messages_are_translated(self):
        with open(web.os.path.join(web.paths.STATIC, 'kit.js'), encoding='utf-8') as f:
            kit = f.read()
        self.assertIn('/^TCP (\\d+) is used inside the server/', kit)
        self.assertIn("/^TCP 80 is needed for free Let's Encrypt/", kit)


for _name in dir(ta.AdminWeb):          # run only the tests above, not the base class's a second time
    if _name.startswith('test') and _name not in vars(RealityPort):
        setattr(RealityPort, _name, None)
