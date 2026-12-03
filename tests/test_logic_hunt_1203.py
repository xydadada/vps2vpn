"""Second business-logic hunt of 2026-12-03 (server):
python -m unittest tests.test_logic_hunt_1203 -v

H3-01  the owner tightens (or changes) an inviter's servers, speed or device limit: accounts carved from its quota
       that still had the inherited value follow, as they would at sign-up; one set apart by hand keeps its own
H3-02  the owner lowers an invitee's quota (or makes it unlimited): the inviter is no longer charged the old share
H3-03  accounts carved from another one end with it: one Telegram reminder names them, not one message each
H3-08  (#366) a paused account's apps refresh its subscription hourly, not every 12 hours; a device pause says it ends
       by itself
H3-04  more quota (an approved request, a raised quota): running out of it again is reported again, even the
       same day (the "paused: quota" alert was muted for 24 hours whatever happened in between)
"""
import json
import time

from tests import test_admin as ta
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db, jobs, members, notify

GB = 1 << 30


def tree():
    """host -> guest -> grand (each carved from the one above), and a stranger."""
    host = db.add_user('host', 100)
    db.update_user(host, max_ips=3, speed_mbps=50)
    guest = members.register(members.create_invite('member', 20, 7, inviter=host)['code'], 'guest', 'password123')
    grand = members.register(members.create_invite('member', 5, 7, inviter=guest)['code'], 'grand', 'password123')
    return host, guest, grand


class LimitsFollowTheInviter(ta.AdminWeb):
    """H3-01, H3-02 over the admin API"""

    def save(self, uid, body):
        st, out, _ = self.req('POST', '/adm/api/users/%d/save' % uid, body)
        self.assertEqual(st, 200, out)
        return json.loads(out)

    def test_tightened_inviter_reaches_its_invitees(self):
        self.login()
        host, guest, grand = tree()
        self.assertEqual((db.user(grand)['max_ips'], db.user(grand)['speed_mbps']), (3, 50))
        self.assertEqual(self.save(host, {'max_ips': 1, 'speed_mbps': 10, 'servers': ['main']})['limits_passed_on'], 2)
        self.assertEqual(self.save(host, {'max_ips': 1})['limits_passed_on'], 0)   # nothing new: nothing passed on
        for uid in (guest, grand):
            u = db.user(uid)
            self.assertEqual((u['max_ips'], u['speed_mbps'], u['servers']), (1, 10, 'main'), u['name'])

    def test_a_value_set_by_hand_is_kept(self):
        self.login()
        host, guest, grand = tree()
        self.save(guest, {'speed_mbps': 5})                 # the owner holds this one to 5 Mbps on purpose
        self.save(host, {'speed_mbps': 20, 'max_ips': 2})
        self.assertEqual(db.user(guest)['speed_mbps'], 5)
        self.assertEqual(db.user(grand)['speed_mbps'], 5)   # grand took guest's 5 from guest's save
        self.assertEqual((db.user(guest)['max_ips'], db.user(grand)['max_ips']), (2, 2))
        other = db.add_user('stranger', 10)
        self.assertEqual(db.user(other)['max_ips'], 0)      # not carved from host: untouched

    def test_an_admin_code_account_is_not_carved(self):
        self.login()
        host = db.add_user('boss', 100)
        uid = members.register(members.create_invite('admin', 10, 7)['code'], 'own', 'password123')
        db.update_user(uid, invited_by=0)
        self.save(host, {'max_ips': 1})
        self.assertEqual(db.user(uid)['max_ips'], 0)

    def test_lower_invitee_quota_gives_the_rest_back(self):
        self.login()
        host, guest, _ = tree()
        self.assertAlmostEqual(members.effective_quota(db.user(host)), 80)
        self.save(guest, {'quota_gb': 8})
        self.assertEqual(db.user(guest)['invite_deduct'], 8)
        self.assertAlmostEqual(members.effective_quota(db.user(host)), 92)
        self.save(guest, {'quota_gb': 50})                  # raised: the owner gives the extra
        self.assertEqual(db.user(guest)['invite_deduct'], 8)
        self.assertAlmostEqual(members.effective_quota(db.user(host)), 92)
        self.save(guest, {'quota_gb': 0})                   # unlimited: no longer a share of host's quota
        self.assertEqual(db.user(guest)['invite_deduct'], 0)
        self.assertAlmostEqual(members.effective_quota(db.user(host)), 100)

    def test_paused_again_after_a_top_up_is_reported_again(self):
        self.login()
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True)
        sent = []
        real = notify._call
        notify._call = lambda token, method, params=None, timeout=10: sent.append(params['text']) or {'ok': True}
        try:
            uid = db.add_user('heavy', 10)
            db.update_user(uid, used_down=11 * GB)
            jobs.enforce()
            paused = lambda: len([t for t in sent if 'heavy paused' in t])
            self.assertEqual(paused(), 1)
            rid = members.request_more(uid, 5, 'exams')
            st, body, _ = self.req('POST', '/adm/api/requests/%d/approve' % rid, {})
            self.assertEqual(st, 200, body)
            self.assertEqual(db.user(uid)['enabled'], 1)
            db.update_user(uid, used_down=16 * GB)            # the top-up is used up too, the same afternoon
            jobs.enforce()
            self.assertEqual(paused(), 2)
            self.save(uid, {'quota_gb': 20})                  # a raised plan: the same
            db.update_user(uid, used_down=26 * GB)
            jobs.enforce()
            self.assertEqual(paused(), 3)
            jobs.enforce()                                    # still one per pause, not one per pass
            self.assertEqual(paused(), 3)
        finally:
            notify._call = real

    def test_bulk_set_quota_too(self):
        self.login()
        host, guest, _ = tree()
        st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': [guest], 'action': 'set_quota', 'value': 4})
        self.assertEqual(st, 200, body)
        self.assertEqual(db.user(guest)['invite_deduct'], 4)
        self.assertAlmostEqual(members.effective_quota(db.user(host)), 96)


for _name in dir(ta.AdminWeb):          # run only the tests above, not test_admin's a second time
    if _name.startswith('test') and _name not in vars(LimitsFollowTheInviter):
        setattr(LimitsFollowTheInviter, _name, None)


class DeductAfterQuota(tu.Base):
    """H3-02"""

    def test_rules(self):
        carved = {'invited_by': 1, 'invite_deduct': 10}
        self.assertIsNone(members.deduct_after_quota(carved, 10))
        self.assertIsNone(members.deduct_after_quota(carved, 30))
        self.assertEqual(members.deduct_after_quota(carved, 4), 4)
        self.assertEqual(members.deduct_after_quota(carved, 0), 0)
        self.assertIsNone(members.deduct_after_quota({'invited_by': 0, 'invite_deduct': 0}, 4))
        self.assertIsNone(members.deduct_after_quota({'invited_by': 1, 'invite_deduct': 0}, 4))


class OneReminderPerInviteChain(tu.Base):
    """H3-03"""

    def setUp(self):
        super().setUp()
        self.sent = []
        self._send = notify.send
        notify.send = lambda text, key=None, every=0, **kw: self.sent.append((key, text))

    def tearDown(self):
        notify.send = self._send
        super().tearDown()

    def test_invitees_are_named_in_the_inviter_reminder(self):
        now = time.time()
        host, guest, grand = tree()
        exp = int(now + 2 * 86400)
        members.propagate_lifetime(host, exp)
        db.update_user(host, expire_at=exp)
        alone = db.add_user('alone', 10, exp)
        got = jobs.expiry_reminders(now)
        self.assertEqual(sorted(n for n, _ in got), ['alone', 'host'])
        text = [t for k, t in self.sent if k.startswith('uexp3-%d-' % host)][0]
        self.assertIn('with the accounts it invited (2): guest, grand', text)
        self.assertIn('连同它邀请的 2 个账号', text)
        self.assertNotIn('invited', [t for k, t in self.sent if k.startswith('uexp3-%d-' % alone)][0])

    def test_own_date_or_paused_inviter_is_reminded_alone(self):
        now = time.time()
        host, guest, grand = tree()
        exp = int(now + 2 * 86400)
        members.propagate_lifetime(host, exp)
        db.update_user(host, expire_at=exp, enabled=0, disabled_reason='manual')   # host itself is not reminded
        db.update_user(grand, expire_at=exp + 3600)                                 # set apart by hand
        got = sorted(n for n, _ in jobs.expiry_reminders(now))
        self.assertEqual(got, ['grand', 'guest'])


if __name__ == '__main__':
    import unittest
    unittest.main()


class PausedAccountsAskAgainSoon(tu.Base):
    """H3-08: a paused account's apps refresh hourly, so they get their lines back soon after it is switched on;
    a device pause says it ends by itself instead of "contact the admin" """

    def render(self, **kw):
        from vps2vpn import subscription
        self.n = getattr(self, 'n', 0) + 1
        uid = db.add_user('p-%d' % self.n, 10)
        db.update_user(uid, **kw)
        return subscription.render('clash', db.settings(), db.user(uid), 'https://x')[2]

    def test_intervals(self):
        import base64
        self.assertEqual(self.render()['Profile-Update-Interval'], '12')
        for reason in ('quota', 'expired', 'manual', 'devices'):
            h = self.render(enabled=0, disabled_reason=reason)
            self.assertEqual(h['Profile-Update-Interval'], '1', reason)
        text = lambda h: base64.b64decode(h['Announce'].split(':', 1)[1]).decode()
        self.assertIn('自动恢复', text(self.render(enabled=0, disabled_reason='devices')))
        self.assertIn('请联系管理员', text(self.render(enabled=0, disabled_reason='quota')))
