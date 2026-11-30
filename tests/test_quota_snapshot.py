"""Quota decisions use committed account state and publish only committed transitions."""
import datetime
import threading
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cores, db, jobs, notify


class CurrentQuotaSnapshot(tu.Base):
    NOW = int(datetime.datetime(2026, 11, 30, 12, tzinfo=datetime.timezone.utc).timestamp())

    def setUp(self):
        super().setUp()
        db.set_settings(time_zone='UTC')

    def enforce_after_commit(self, commit):
        completed, errors, workers = [], [], []

        def probe(_settings):
            done = threading.Event()

            def admin_commit():
                try:
                    commit()
                except BaseException as error:
                    errors.append(error)
                finally:
                    done.set()

            worker = threading.Thread(target=admin_commit, daemon=True)
            workers.append(worker)
            worker.start()
            completed.append(done.wait(2))
            return False

        try:
            with mock.patch.object(cores, 'can_slow_here', side_effect=probe), \
                    mock.patch.object(jobs, 'log'), mock.patch.object(notify, 'send'):
                changed = jobs.enforce(self.NOW)
        finally:
            for worker in workers:
                worker.join(timeout=2)
        self.assertEqual(completed, [True], 'capability probe held the database write lock')
        self.assertEqual(errors, [])
        return changed

    def test_expiry_extended_during_capability_probe_stays_enabled(self):
        uid = db.add_user('expiry', expire_at=self.NOW - 1)
        self.enforce_after_commit(lambda: db.update_user(uid, expire_at=self.NOW + 86400))
        self.assertEqual((db.user(uid)['enabled'], db.user(uid)['disabled_reason']), (1, ''))

    def test_device_pause_extended_during_probe_is_not_released(self):
        uid = db.add_user('devices')
        db.update_user(uid, enabled=0, disabled_reason='devices', paused_until=self.NOW - 1)
        self.enforce_after_commit(lambda: db.update_user(uid, paused_until=self.NOW + 3600))
        row = db.user(uid)
        self.assertEqual((row['enabled'], row['disabled_reason'], row['paused_until']),
                         (0, 'devices', self.NOW + 3600))

    def test_new_reset_schedule_keeps_committed_usage_and_topup(self):
        uid = db.add_user('reset', quota_gb=10, reset_day=1)
        db.update_user(uid, last_reset='2026-10', used_down=4 << 30, extra_gb=2)
        self.enforce_after_commit(lambda: db.update_user(uid, reset_day=15, last_reset='2026-11'))
        row = db.user(uid)
        self.assertEqual((row['used_down'], row['extra_gb'], row['last_reset']), (4 << 30, 2, '2026-11'))

    def test_fixed_expiry_is_not_overwritten_by_stale_first_use(self):
        uid = db.add_user('first-use', expire_after_days=30)
        db.update_user(uid, last_seen=self.NOW - 5)
        expiry = self.NOW + 2 * 86400
        self.enforce_after_commit(lambda: db.update_user(uid, expire_at=expiry, expire_after_days=0))
        self.assertEqual(db.user(uid)['expire_at'], expiry)

    def test_invite_deduction_uses_the_same_committed_snapshot(self):
        parent = db.add_user('parent', quota_gb=10)
        child = db.add_user('child', quota_gb=4, invited_by=parent, invite_deduct=4)
        db.update_user(parent, used_down=8 << 30)
        self.enforce_after_commit(lambda: db.update_user(child, invite_deduct=1))
        self.assertEqual(db.user(parent)['enabled'], 1)

    def test_removed_slowing_capability_is_rechecked_after_probe(self):
        uid = db.add_user('remote-only', quota_gb=1, throttle_mbps=1, servers='nodea')
        db.update_user(uid, used_down=2 << 30)
        node = {'id': 'nodea', 'enabled': True, 'info': {'shaping': True, 'reality_enabled': True}}
        db.set_settings(servers=[node])
        self.enforce_after_commit(lambda: db.set_settings(servers=[dict(node, enabled=False)]))
        row = db.user(uid)
        self.assertEqual((row['enabled'], row['disabled_reason'], row['throttled']), (0, 'quota', 0))

    def test_failed_pass_rolls_back_accounts_and_publishes_nothing(self):
        first = db.add_user('first', quota_gb=1)
        second = db.add_user('second', quota_gb=1)
        for uid in (first, second):
            db.update_user(uid, used_down=2 << 30)
        original = db.switch_user

        def fail_second(uid, *args, **kwargs):
            if uid == second:
                raise RuntimeError('injected decision failure')
            return original(uid, *args, **kwargs)

        with mock.patch.object(cores, 'can_slow_here', return_value=False), \
                mock.patch.object(db, 'switch_user', side_effect=fail_second), \
                mock.patch.object(jobs, 'log') as log, mock.patch.object(notify, 'send') as send:
            with self.assertRaisesRegex(RuntimeError, 'injected decision failure'):
                jobs.enforce(self.NOW)
            self.assertEqual((db.user(first)['enabled'], db.user(second)['enabled']), (1, 1))
            log.assert_not_called()
            send.assert_not_called()

    def test_notification_observes_committed_state_without_holding_business_locks(self):
        uid = db.add_user('notify', quota_gb=1)
        db.update_user(uid, used_down=2 << 30)
        observed, readable, unlocked = [], [], []

        def send(*args, **kwargs):
            done = threading.Event()

            def read():
                observed.append(db.user(uid)['disabled_reason'])
                done.set()

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            readable.append(done.wait(2))
            available = jobs._enforce_lock.acquire(blocking=False)
            unlocked.append(available)
            if available:
                jobs._enforce_lock.release()
            reader.join(timeout=2)

        with mock.patch.object(cores, 'can_slow_here', return_value=False), \
                mock.patch.object(jobs, 'log'), mock.patch.object(notify, 'send', side_effect=send):
            self.assertTrue(jobs.enforce(self.NOW))
        self.assertEqual(observed, ['quota'])
        self.assertEqual(readable, [True], 'notification held the database write lock')
        self.assertEqual(unlocked, [True], 'notification held the enforcement lock')

    def reconcile_with_event_failure(self, fail_log):
        db.set_settings(setup_done=True)
        uid = db.add_user('event-failure', expire_at=1)
        scheduler = jobs.Scheduler()
        log_error = BrokenPipeError('injected log failure') if fail_log else None
        target_error = None if fail_log else OSError('injected notification target failure')
        with mock.patch.object(scheduler, 'due', side_effect=lambda name, _: name == 'collect'), \
                mock.patch.object(jobs, 'collect'), \
                mock.patch.object(cores, 'can_slow_here', return_value=False), \
                mock.patch.object(jobs, 'log', side_effect=log_error), \
                mock.patch.object(notify, '_target', side_effect=target_error, return_value={}), \
                mock.patch.object(jobs.cluster, 'sync_soon') as sync, \
                mock.patch.object(cores, 'apply') as apply:
            scheduler.tick()
            self.assertEqual(db.user(uid)['disabled_reason'], 'expired')
            sync.assert_called_once_with()
            apply.assert_called_once_with()
            scheduler.tick()
            apply.assert_called_once_with()

    def test_notification_setup_failure_cannot_lose_core_reconcile(self):
        self.reconcile_with_event_failure(fail_log=False)

    def test_log_failure_cannot_lose_core_reconcile(self):
        self.reconcile_with_event_failure(fail_log=True)
