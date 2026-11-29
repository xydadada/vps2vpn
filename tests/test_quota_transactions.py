"""Quota decisions use current committed rows and publish notifications after SQLite commit."""
import contextlib
import threading
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cores, db, jobs, members, notify


class QuotaTransactions(tu.Base):
    def run_after_admin_change(self, uid, **fields):
        def probe(_settings):
            db.update_user(uid, **fields)
            return False
        with mock.patch.object(cores, 'can_slow_here', side_effect=probe), mock.patch.object(notify, 'send'):
            jobs.enforce(now=200)
        return db.user(uid)

    def test_expiry_extension_before_decision_prevents_stale_pause(self):
        uid = db.add_user('synthetic-member', 10, expire_at=100)
        row = self.run_after_admin_change(uid, expire_at=300)
        self.assertEqual((row['enabled'], row['expire_at'], row['disabled_reason']), (1, 300, ''))

    def test_extended_device_pause_is_not_resumed_from_old_deadline(self):
        uid = db.add_user('synthetic-member', 10)
        db.update_user(uid, enabled=0, disabled_reason='devices', paused_until=100)
        row = self.run_after_admin_change(uid, paused_until=300)
        self.assertEqual((row['enabled'], row['paused_until'], row['disabled_reason']), (0, 300, 'devices'))

    def test_quota_and_invitation_changes_are_read_after_the_probe(self):
        parent = db.add_user('parent', 10)
        child = db.add_user('child', 5, invited_by=parent, invite_deduct=5)
        db.update_user(parent, used_down=6 << 30)
        def probe(_settings):
            db.update_user(child, enabled=0, disabled_reason='manual', invite_deduct=0)
            return False
        with mock.patch.object(cores, 'can_slow_here', side_effect=probe):
            jobs.enforce(now=200)
        self.assertEqual(db.user(parent)['enabled'], 1)

    def test_notifications_run_without_database_lock_and_observe_committed_state(self):
        uid = db.add_user('synthetic-member', 1)
        db.update_user(uid, used_down=2 << 30)
        completed = []
        def send(*args, **kwargs):
            worker = threading.Thread(target=lambda: completed.append(db.user(uid)['disabled_reason']), daemon=True)
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive(), 'notification retained the SQLite write lock')
        with mock.patch.object(cores, 'can_slow_here', return_value=False), mock.patch.object(notify, 'send', side_effect=send):
            jobs.enforce(now=200)
        self.assertEqual(completed, ['quota'])

    def test_failed_database_commit_emits_no_notifications(self):
        uid = db.add_user('synthetic-member', 1)
        db.update_user(uid, used_down=2 << 30)
        real = db.transaction
        @contextlib.contextmanager
        def fail_commit():
            with real() as c:
                yield c
                raise RuntimeError('synthetic commit failure')
        with mock.patch.object(db, 'transaction', fail_commit), \
                mock.patch.object(cores, 'can_slow_here', return_value=False), mock.patch.object(notify, 'send') as send:
            with self.assertRaises(RuntimeError):
                jobs.enforce(now=200)
        send.assert_not_called()
        self.assertEqual(db.user(uid)['enabled'], 1)
