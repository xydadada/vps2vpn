"""Observation records are not successful Telegram delivery receipts; all I/O is synthetic."""
import threading
from unittest import mock

from tests import test_unit as tu
from vps2vpn import abuse, db, jobs, notify, paths


class AlertDelivery(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(tg_token='REDACTED', tg_chat='1', tg_verified=True, abuse_guard=True)
        self.a = db.add_user('synthetic-a')
        self.b = db.add_user('synthetic-b')
        self.cursor = mock.patch.object(abuse, '_notify_cursor', 0)
        self.cursor.start()
        self.addCleanup(self.cursor.stop)

    def test_line_continuation_retries_failed_delivery_and_success_deduplicates(self):
        with mock.patch.object(notify, '_call', side_effect=[{'ok': False}, {'ok': True}]) as call:
            jobs.report_line(self.a, 'hy2', False, 'example.com', now=1000)
            jobs.report_line(self.b, 'hy2', False, 'example.com', now=1000)
            self.assertEqual(call.call_count, 1)
            jobs.report_line(self.b, 'hy2', False, 'example.com', now=1060)
            self.assertEqual(call.call_count, 2)
            jobs.report_line(self.a, 'hy2', False, 'example.com', now=1120)
            self.assertEqual(call.call_count, 2)

    def test_line_retry_keeps_backoff_threshold_and_host_isolation(self):
        now = [1000.0]
        with mock.patch.object(notify.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(notify, '_call', side_effect=[OSError('synthetic outage'), {'ok': True}]) as call:
            jobs.report_line(self.a, 'hy2', False, 'example.com', now=1000)
            jobs.report_line(self.b, 'hy2', False, 'example.com', now=1000)
            now[0] = 1030
            jobs.report_line(self.b, 'hy2', False, 'example.com', now=1030)
            self.assertEqual(call.call_count, 1)
            # Recovery removes this account's vote; a continuation alone must not make two accounts.
            jobs.report_line(self.a, 'hy2', True, 'example.com', now=1031)
            now[0] = 1061
            jobs.report_line(self.b, 'hy2', False, 'example.com', now=1061)
            jobs.report_line(self.a, 'hy2', False, '198.51.100.1', now=1061)
            self.assertEqual(call.call_count, 1)
            jobs.report_line(self.a, 'hy2', False, 'example.com', now=1062)
            self.assertEqual(call.call_count, 2)

    @staticmethod
    def report(*uids):
        return {uid: {'flags': ['shared'], 'streams': 1, 'targets': 1, 'ports': 1,
                      'devices': 9, 'ips': 9, 'mail': 0} for uid in uids}

    def test_abuse_event_survives_failed_send_and_success_is_persistently_deduplicated(self):
        with mock.patch.object(abuse, 'scan', return_value=self.report(self.a)), \
                mock.patch.object(notify, '_call', side_effect=[{'ok': False}, {'ok': True}]) as call:
            abuse.check(log=lambda _: None)
            abuse.check(log=lambda _: None)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(len(db.events('abuse')), 1)
            notify._recent.clear()  # a new panel process still has persistent success receipts
            abuse.check(log=lambda _: None)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(len(db.events('abuse')), 1)

    def test_current_owner_can_receive_an_existing_observation_but_absent_flags_do_not_retry(self):
        with mock.patch.object(abuse, 'scan', return_value=self.report(self.a)) as scan, \
                mock.patch.object(notify, '_call', return_value={'ok': True}) as call:
            abuse.check(log=lambda _: None)
            db.set_settings(tg_chat='2')
            abuse.check(log=lambda _: None)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(call.call_args.args[2]['chat_id'], '2')
            self.assertEqual(len(db.events('abuse')), 1)
            db.set_settings(tg_verified=False)
            abuse.check(log=lambda _: None)
            self.assertEqual(call.call_count, 2)
            scan.return_value = {}
            db.set_settings(tg_verified=True, tg_chat='3')
            abuse.check(log=lambda _: None)
            self.assertEqual(call.call_count, 2)

    def test_abuse_delivery_budget_rotates_failed_candidates_without_duplicate_events(self):
        uids = [self.a, self.b] + [db.add_user('synthetic-%d' % i) for i in range(3)]
        with mock.patch.object(abuse, 'scan', return_value=self.report(*uids)), \
                mock.patch.object(abuse, 'NOTIFY_PER_ROUND', 2), \
                mock.patch.object(notify, 'send', return_value=False) as send:
            for expected in (2, 4, 6):
                abuse.check(log=lambda _: None)
                self.assertEqual(send.call_count, expected)
            keys = {call.kwargs['key'] for call in send.call_args_list}
            self.assertEqual(len(keys), len(uids))
            self.assertEqual(len(db.events('abuse')), len(uids))

    def test_abuse_network_holds_neither_observation_nor_database_lock(self):
        observed = []
        def send(*args, **kwargs):
            def inspect():
                with abuse._check_lock:
                    observed.append(db.user(self.a)['id'])
            worker = threading.Thread(target=inspect, daemon=True)
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive())
        with mock.patch.object(abuse, 'scan', return_value=self.report(self.a)), \
                mock.patch.object(notify, 'send', side_effect=send):
            abuse.check(log=lambda _: None)
        self.assertEqual(observed, [self.a])

    def test_slow_abuse_worker_is_single_flight_and_does_not_block_quota_ticks(self):
        db.set_settings(setup_done=True)
        scheduler = jobs.Scheduler()
        entered, release = threading.Event(), threading.Event()
        def blocked(*args):
            entered.set()
            release.wait(5)
        try:
            with mock.patch.object(paths, 'LIVE', True), \
                    mock.patch.object(scheduler, 'due', side_effect=lambda name, _: name in ('collect', 'abuse')), \
                    mock.patch.object(jobs, 'collect'), mock.patch.object(jobs, 'enforce', return_value=False) as enforce, \
                    mock.patch.object(jobs.cores, 'apply'), \
                    mock.patch.object(abuse, 'check', side_effect=blocked) as check:
                scheduler.tick()
                self.assertTrue(entered.wait(2))
                scheduler.tick()
                self.assertEqual(enforce.call_count, 2)
                self.assertEqual(check.call_count, 1)
        finally:
            release.set()
            worker = scheduler._slow.get('abuse-check')
            if worker:
                worker.join(2)
