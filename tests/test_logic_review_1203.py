"""Business-logic review of 2026-12-03 (server):
python -m unittest tests.test_logic_review_1203 -v

B3-01  an account still paused by the quota pass shows why it is paused now, not why it was paused first
B3-02  the "expires on" heads-up in the apps names the day in the panel's time zone
B3-03  VPS renewal reminders count calendar days in the panel's time zone
B3-04  a negative quota is refused, not stored as 0 (= unlimited)
B3-05  an account registered with a member's code takes the member's device limit
"""
import json
import time

from tests import test_admin as ta
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import clock, db, jobs, members, subscription, web

GB = 1 << 30


class PausedReasonFollows(tu.Base):
    """B3-01"""

    def test_expired_account_given_a_new_date_but_out_of_quota_is_paused_for_quota(self):
        now = time.time()
        uid = db.add_user('late', 10, int(now - 10))
        jobs.enforce()
        self.assertEqual(db.user(uid)['disabled_reason'], 'expired')
        db.update_user(uid, used_down=20 * GB, expire_at=int(now + 30 * 86400))
        jobs.enforce()
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'quota'))
        db.update_user(uid, used_down=0)          # more quota (or a reset): it runs again
        jobs.enforce()
        self.assertEqual((db.user(uid)['enabled'], db.user(uid)['disabled_reason']), (1, ''))

    def test_quota_paused_account_that_expires_is_paused_as_expired(self):
        now = time.time()
        uid = db.add_user('heavy', 10, int(now + 1000))
        db.update_user(uid, used_down=20 * GB)
        jobs.enforce()
        self.assertEqual(db.user(uid)['disabled_reason'], 'quota')
        db.update_user(uid, expire_at=int(now - 5))
        jobs.enforce()
        self.assertEqual(db.user(uid)['disabled_reason'], 'expired')
        # the monthly reset clears the usage: still expired, and it says so (not "quota used up")
        db.update_user(uid, used_down=0)
        jobs.enforce()
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'expired'))
        self.assertEqual(subscription.status_text(u), subscription.STATUS_TEXT['expired'])

    def test_a_manual_or_device_pause_is_left_alone(self):
        now = time.time()
        for reason in ('manual', 'devices'):
            uid = db.add_user('held-' + reason, 10, int(now - 10))
            db.update_user(uid, enabled=0, disabled_reason=reason, paused_until=int(now + 600))
            jobs.enforce()
            self.assertEqual(db.user(uid)['disabled_reason'], reason)


class PausedReasonOverHttps(ta.AdminWeb):
    """B3-01: the panel's hint after moving the date of an account that is also out of quota"""
    # the admin API over real HTTPS from test_admin.AdminWeb (its own tests are switched off below)

    def test_new_date_on_an_account_out_of_quota_says_quota(self):
        self.login()
        uid = db.add_user('both', 10, int(time.time()) - 60)
        db.update_user(uid, used_down=20 * GB, enabled=0, disabled_reason='expired')
        # the edit form sends the new day only (no "enabled"): the account list must now say "quota used up"
        st, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, {'expire_date': '2099-12-31'})
        self.assertEqual(st, 200, body)
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'quota'))
        st, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, {'enabled': True})
        self.assertEqual((st, json.loads(body).get('still_paused')), (200, 'quota'))

    def test_negative_quota_is_refused(self):
        """B3-04"""
        self.login()
        uid = db.add_user('capped', 10)
        st, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, {'quota_gb': -5})
        self.assertEqual(st, 400, body)
        st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': [uid], 'action': 'set_quota', 'value': -5})
        self.assertEqual(st, 400, body)
        self.assertEqual(db.user(uid)['quota_gb'], 10)
        st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': [uid], 'action': 'set_quota', 'value': 0})
        self.assertEqual(st, 200, body)
        self.assertEqual(db.user(uid)['quota_gb'], 0)            # 0 is still how "unlimited" is chosen


for _name in dir(ta.AdminWeb):          # run only the tests above, not test_admin's a second time
    if _name.startswith('test') and _name not in vars(PausedReasonOverHttps):
        setattr(PausedReasonOverHttps, _name, None)


class NegativeQuota(tu.Base):
    """B3-04"""

    def test_user_fields(self):
        self.assertEqual(web.user_fields({'quota_gb': -1}), 'quota must be 0 (unlimited) or more')
        self.assertEqual(web.user_fields({'quota_gb': 0}), {'quota_gb': 0.0})
        self.assertEqual(web.user_fields({'quota_gb': 2.5}), {'quota_gb': 2.5})


class PanelTimeZoneDates(tu.Base):
    """B3-02, B3-03"""

    def tearDown(self):
        db.set_settings(time_zone='')
        clock.forget()
        super().tearDown()

    def test_expiry_heads_up_names_the_panel_day(self):
        db.set_settings(time_zone='UTC-8')
        clock.forget()
        exp = clock.day_end('2026-12-10')                  # 23:59:59 there = 07:59:59 on the 11th in UTC
        u = {'enabled': 1, 'expire_at': exp, 'quota_gb': 0, 'used_up': 0, 'used_down': 0}
        zh, en = subscription.warning_text(u, now=exp - 2 * 86400)
        self.assertIn('2026-12-10', zh)
        self.assertIn('2026-12-10', en)

    def test_renewal_days_left_in_the_panel_time_zone(self):
        db.set_settings(time_zone='UTC+8', vps_renew_at='2026-12-10')
        clock.forget()
        # 2026-12-09 17:00 UTC is already the 10th, 01:00, in UTC+8: renewal is due today
        now = 1796835600
        self.assertEqual(time.strftime('%Y-%m-%d %H:%M', time.gmtime(now)), '2026-12-09 17:00')
        self.assertEqual(jobs.renew_days_left(db.settings(), now), 0)
        self.assertIsNone(jobs.renew_days_left(dict(db.settings(), vps_renew_at='2026-1-1x'), now))


class InviteeDeviceLimit(tu.Base):
    """B3-05"""

    def test_member_code_passes_on_the_device_limit(self):
        inviter = db.add_user('host', 50)
        db.update_user(inviter, max_ips=2)
        code = members.create_invite('member', 5, 7, inviter=inviter)['code']
        uid = members.register(code, 'guest', 'password123')
        self.assertEqual(db.user(uid)['max_ips'], 2)

    def test_no_limit_stays_no_limit(self):
        inviter = db.add_user('open', 50)
        code = members.create_invite('member', 5, 7, inviter=inviter)['code']
        uid = members.register(code, 'friend', 'password123')
        self.assertEqual(db.user(uid)['max_ips'], 0)
        code = members.create_invite('admin', 5, 7)['code']           # an admin code sets its own limits
        self.assertEqual(db.user(members.register(code, 'other', 'password123'))['max_ips'], 0)


if __name__ == '__main__':
    import unittest
    unittest.main()
