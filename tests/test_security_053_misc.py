"""0.2.53 security & reliability fixes, misc: python -m unittest tests.test_security_053_misc -v

- api/me (member page and the app, by link or by sign-in) never carries whole client addresses while admin
  api/state keeps full addresses
- #217: members.decide() reads request and account inside db.transaction()
- #219: members.register() re-reads invite/inviter inside db.transaction() and register mints session before notify
"""
import json
import threading
import time
import unittest
from unittest import mock

from tests import test_member_page as tm
from tests import test_unit as tu
from vps2vpn import cores, db, jobs, members, notify, secure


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


class DecideKeepsCurrentState(tu.Base):
    """#217: decide() reads request and account inside db.transaction()."""

    def _run_with_concurrent(self, fn, concurrent_fn):
        entered, resume = threading.Event(), threading.Event()
        real_tx = db.transaction
        err = []

        def paused_tx():
            if not entered.is_set():
                entered.set()
                if not resume.wait(5):
                    raise RuntimeError('timed out waiting for concurrent write')
            return real_tx()

        def worker():
            try:
                fn()
            except BaseException as e:
                err.append(e)

        t = threading.Thread(target=worker, daemon=True)
        with mock.patch.object(db, 'transaction', side_effect=paused_tx):
            t.start()
            self.assertTrue(entered.wait(5))
            concurrent_fn()
            resume.set()
            t.join(5)
        self.assertFalse(t.is_alive())
        if err:
            raise err[0]

    def test_manual_disable_is_not_overturned_by_approval(self):
        uid = db.add_user('ada', 10)
        db.update_user(uid, enabled=0, disabled_reason='quota', used_down=11 << 30)
        rid = members.request_more(uid, 5, 'more')
        self._run_with_concurrent(
            lambda: members.decide(rid, True),
            lambda: db.update_user(uid, enabled=0, disabled_reason='manual'),
        )
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'manual'))
        with mock.patch.object(jobs, 'log'):
            jobs.enforce()
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'manual'))

    def test_period_reset_extra_gb_is_not_resurrected(self):
        uid = db.add_user('bea', 10)
        db.update_user(uid, extra_gb=5, used_down=2 << 30)
        rid = members.request_more(uid, 3, 'more')
        self._run_with_concurrent(
            lambda: members.decide(rid, True),
            lambda: db.update_user(uid, used_up=0, used_down=0, extra_gb=0),
        )
        self.assertEqual(db.user(uid)['extra_gb'], 3)

    def test_deleted_user_raises_refused_not_typeerror(self):
        uid = db.add_user('cal', 10)
        db.update_user(uid, enabled=0, disabled_reason='quota', used_down=11 << 30)
        rid = members.request_more(uid, 5, 'more')
        with self.assertRaises(members.Refused):
            self._run_with_concurrent(lambda: members.decide(rid, True), lambda: db.delete_user(uid))
        self.assertIsNone(db.user(uid))

    def test_concurrent_unlimited_or_already_decided(self):
        uid = db.add_user('dan', 10)
        rid = members.request_more(uid, 5, 'more')
        with self.assertRaisesRegex(members.Refused, 'unlimited'):
            self._run_with_concurrent(
                lambda: members.decide(rid, True),
                lambda: db.update_user(uid, quota_gb=0),
            )
        self.assertEqual(db.user(uid)['extra_gb'], 0)
        self.assertEqual(db.request_by_id(rid)['status'], 'pending')
        rid2 = db.add_request(uid, 5, 'dup')
        with self.assertRaises(members.Refused):
            self._run_with_concurrent(
                lambda: members.decide(rid2, True),
                lambda: db.decide_request(rid2, 'rejected', 'no'),
            )
        self.assertEqual(db.request_by_id(rid2)['status'], 'rejected')
        rid3 = db.add_request(uid, 5, 'orphan')
        with self.assertRaises(members.Refused):
            self._run_with_concurrent(
                lambda: members.decide(rid3, True),
                lambda: db.x('DELETE FROM users WHERE id=?', (uid,)),
            )


class RegisterCommitBoundary(tu.Base):
    """#219: invite/inviter checks run inside the register transaction (PBKDF2 stays outside)."""

    def _run_during_hash(self, fn, during_hash_fn):
        real_hash = secure.hash_password
        entered, resume = threading.Event(), threading.Event()
        err = []
        tx_depths = []

        def slow_hash(pw):
            tx_depths.append(db._tx_depth)
            if not entered.is_set():
                entered.set()
                if not resume.wait(5):
                    raise RuntimeError('timed out waiting in hash_password')
            return real_hash(pw)

        out = []

        def worker():
            try:
                out.append(fn())
            except BaseException as e:
                err.append(e)

        t = threading.Thread(target=worker, daemon=True)
        with mock.patch.object(secure, 'hash_password', side_effect=slow_hash):
            t.start()
            self.assertTrue(entered.wait(5))
            during_hash_fn()
            resume.set()
            t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(tx_depths, [0])
        if err:
            raise err[0]
        return out[0]

    def test_revoked_code_or_deleted_inviter_cannot_be_redeemed(self):
        inviter = db.add_user('host', 20)
        rec = members.create_invite('member', 5, 7, inviter=inviter)
        with self.assertRaises(members.CodeRefused):
            self._run_during_hash(
                lambda: members.register(rec['code'], 'guest1', 'goodpassword'),
                lambda: members.revoke_invite(rec['id']),
            )
        self.assertIsNone(db.user_by_name('guest1'))
        self.assertEqual(db.invite(rec['id'])['status'], 'revoked')

        rec2 = members.create_invite('member', 5, 7, inviter=inviter)
        with self.assertRaises(members.CodeRefused):
            self._run_during_hash(
                lambda: members.register(rec2['code'], 'guest2', 'goodpassword'),
                lambda: db.delete_user(inviter),
            )
        self.assertIsNone(db.user_by_name('guest2'))
        self.assertEqual(db.invite(rec2['id'])['status'], 'revoked')

    def test_disabled_or_short_inviter_or_duplicate_name_refused(self):
        inviter = db.add_user('host2', 20)
        rec = members.create_invite('member', 5, 7, inviter=inviter)
        with self.assertRaises(members.Refused):
            self._run_during_hash(
                lambda: members.register(rec['code'], 'guest3', 'goodpassword'),
                lambda: db.update_user(inviter, enabled=0, disabled_reason='manual'),
            )
        self.assertIsNone(db.user_by_name('guest3'))
        self.assertEqual(db.invite(rec['id'])['uses'], 0)

        db.update_user(inviter, enabled=1, disabled_reason='')
        with self.assertRaises(members.Refused):
            self._run_during_hash(
                lambda: members.register(rec['code'], 'guest4', 'goodpassword'),
                lambda: db.update_user(inviter, quota_gb=2),
            )
        self.assertIsNone(db.user_by_name('guest4'))

        with self.assertRaises(members.Refused):
            self._run_during_hash(
                lambda: members.register(rec['code'], 'guest5', 'goodpassword'),
                lambda: db.add_user('guest5', 5),
            )
        self.assertEqual(db.invite(rec['id'])['uses'], 0)

    def test_updated_inviter_limits_and_schedule_apply_at_commit(self):
        inviter = db.add_user('host3', 50, expire_at=int(time.time()) + 86400, reset_day=10)
        rec = members.create_invite('member', 5, 7, inviter=inviter)
        new_exp = int(time.time()) + 5 * 86400
        uid = self._run_during_hash(
            lambda: members.register(rec['code'], 'guest6', 'goodpassword'),
            lambda: db.update_user(inviter, servers='main', speed_mbps=12, throttle_mbps=2,
                                   expire_at=new_exp, reset_day=22),
        )
        u = db.user(uid)
        self.assertEqual((u['servers'], u['speed_mbps'], u['throttle_mbps'], u['expire_at'], u['reset_day']),
                         ('main', 12.0, 2.0, new_exp, 22))


class RegisterSessionOrder(tm.Server):
    """#219: HTTP register mints its session before calling blocking notify.send()."""

    def test_session_exists_before_notify_and_delete_during_notify_revokes_it(self):
        rec = members.create_invite('admin', 10, 7)
        seen_sessions = []

        def check_session_during_notify(text, key=None, every=0, s=None):
            u = db.user_by_name('zack')
            self.assertIsNotNone(u)
            rows = db.q('SELECT token FROM member_sessions WHERE user_id=?', (u['id'],))
            seen_sessions.append(len(rows))
            # deleting the user during blocking notify must leave no active cookie for it (nor crash web.py)
            db.delete_user(u['id'])
            return True

        with mock.patch.object(notify, 'send', side_effect=check_session_during_notify):
            st, d = self.j('POST', '/mem/api/register',
                           {'code': rec['code'], 'name': 'zack', 'password': 'goodpassword1'})
        self.assertEqual(st, 200, d)
        self.assertEqual(seen_sessions, [1])
        st_me, _ = self.j('GET', '/mem/api/me')
        self.assertEqual(st_me, 401)

    def test_backup_restore_during_notify_cannot_bind_cookie_to_replaced_user(self):
        victim = db.add_user('victim', 20)
        backup = db.export_all()
        rec = members.create_invite('admin', 10, 7)

        def restore_during_notify(text, key=None, every=0, s=None):
            db.import_all(backup)
            return True

        with mock.patch.object(notify, 'send', side_effect=restore_during_notify):
            st, d = self.j('POST', '/mem/api/register',
                           {'code': rec['code'], 'name': 'alice-new', 'password': 'goodpassword1'})
        self.assertEqual(st, 200, d)
        st_me, me = self.j('GET', '/mem/api/me')
        self.assertEqual(st_me, 401, me)
        self.assertIsNotNone(db.user(victim))


if __name__ == '__main__':
    unittest.main()
