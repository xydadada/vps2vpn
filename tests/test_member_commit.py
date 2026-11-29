"""Registration/approval must commit from current authority and quota, using isolated SQLite only."""
import contextlib
import time
from unittest import mock

from tests import test_unit as tu
from vps2vpn import db, members, secure


class MemberCommit(tu.Base):
    def test_register_rechecks_invite_after_password_hash(self):
        for change in ('revoke', 'delete', 'expire'):
            with self.subTest(change=change):
                rec = members.create_invite('admin', 5, 7)
                def hash_and_change(password):
                    if change == 'delete':
                        with db.transaction() as c:
                            c.execute('DELETE FROM invites WHERE id=?', (rec['id'],))
                    else:
                        db.update_invite(rec['id'], **({'status': 'revoked'} if change == 'revoke'
                                                      else {'valid_until': int(time.time()) - 1}))
                    return 'synthetic-hash'
                with mock.patch.object(secure, 'hash_password', side_effect=hash_and_change):
                    with self.assertRaises(members.CodeRefused):
                        members.register(rec['code'], 'new-' + change, 'password123')
                self.assertIsNone(db.user_by_name('new-' + change))

    def test_register_uses_current_inviter_permissions_and_room(self):
        parent = db.add_user('parent', 20, reset_day=1)
        rec = members.create_invite('member', 5, 7, inviter=parent)
        def hash_and_tighten(password):
            db.update_user(parent, servers='main', speed_mbps=8, reset_day=12)
            return 'synthetic-hash'
        with mock.patch.object(secure, 'hash_password', side_effect=hash_and_tighten):
            child = db.user(members.register(rec['code'], 'child', 'password123'))
        self.assertEqual((child['servers'], child['speed_mbps'], child['reset_day']), ('main', 8, 12))
        for fields in ({'enabled': 0, 'disabled_reason': 'manual'}, {'quota_gb': 1}):
            db.update_user(parent, enabled=1, disabled_reason='', quota_gb=20)
            rec = members.create_invite('member', 2, 7, inviter=parent)
            def hash_and_change(password):
                db.update_user(parent, **fields)
                return 'synthetic-hash'
            with mock.patch.object(secure, 'hash_password', side_effect=hash_and_change):
                with self.assertRaises(members.Refused):
                    members.register(rec['code'], 'refused-child', 'password123')
            self.assertEqual(db.invite(rec['id'])['uses'], 0)

    def test_register_session_failure_rolls_back_account_and_invite(self):
        rec = members.create_invite('admin', 5, 7)
        with mock.patch.object(db, 'new_member_session', side_effect=RuntimeError('disk full')):
            with self.assertRaises(RuntimeError):
                members.register(rec['code'], 'new-account', 'password123', with_session=True)
        self.assertIsNone(db.user_by_name('new-account'))
        self.assertEqual(db.invite(rec['id'])['uses'], 0)
        uid, name, session = members.register(rec['code'], 'new-account', 'password123', with_session=True)
        self.assertEqual((name, db.member_session(session)), ('new-account', uid))

    def test_approval_reads_after_commit_boundary_and_respects_manual_disable(self):
        uid = db.add_user('quota-user', 10)
        db.update_user(uid, extra_gb=5, enabled=0, disabled_reason='quota')
        rid = db.add_request(uid, 3, 'synthetic request')
        real_transaction = db.transaction
        entered = [False]
        @contextlib.contextmanager
        def transaction():
            if not entered[0]:
                entered[0] = True
                # A completed admin reset/manual disable before the approval acquires its write lock.
                db.update_user(uid, extra_gb=0, enabled=0, disabled_reason='manual')
            with real_transaction() as c:
                yield c
        with mock.patch.object(db, 'transaction', transaction):
            members.decide(rid, True)
        u = db.user(uid)
        self.assertEqual((u['extra_gb'], u['enabled'], u['disabled_reason']), (3, 0, 'manual'))
        with self.assertRaises(members.Refused):
            members.decide(rid, True)
        self.assertEqual(db.user(uid)['extra_gb'], 3)

    def test_rejection_checks_current_pending_request_inside_transaction(self):
        uid = db.add_user('quota-user', 10)
        rid = db.add_request(uid, 3, 'synthetic request')
        real_transaction = db.transaction
        entered = [False]
        @contextlib.contextmanager
        def transaction():
            if not entered[0]:
                entered[0] = True
                db.decide_request(rid, 'approved', 'already completed', 3)
            with real_transaction() as c:
                yield c
        with mock.patch.object(db, 'transaction', transaction):
            with self.assertRaises(members.Refused):
                members.decide(rid, False)
        self.assertEqual(db.request_by_id(rid)['status'], 'approved')
