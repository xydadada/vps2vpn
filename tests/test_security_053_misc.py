"""0.2.53 security & reliability fixes, misc: python -m unittest tests.test_security_053_misc -v

- api/me (member page and the app, by link or by sign-in) never carries whole client addresses while admin
  api/state keeps full addresses
- #217: members.decide() reads request and account inside db.transaction()
"""
import json
import threading
import unittest
from unittest import mock

from tests import test_member_page as tm
from tests import test_unit as tu
from vps2vpn import cores, db, jobs, members, secure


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
        self._run_with_concurrent(
            lambda: members.decide(rid, True),
            lambda: db.update_user(uid, quota_gb=0),
        )
        self.assertEqual(db.user(uid)['extra_gb'], 0)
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


if __name__ == '__main__':
    unittest.main()
