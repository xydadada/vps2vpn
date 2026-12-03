"""Regression tests for cores, jobs, cluster, aicheck, abuse, and system fixes."""
import argparse
import copy
import datetime
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import __main__ as cli, abuse, aicheck, certs, clock, cluster, cores, db, jobs, notify, paths, secure, system, web

OK = subprocess.CompletedProcess([], 0, '', '')
FAIL = subprocess.CompletedProcess([], 1, '', 'failed')


class TuicMeterAccounting(tu.Base):
    """#203 and #204: strict total validation and signed non-atomic skew handling."""

    @staticmethod
    def _conn(cid, uid, up, down):
        return {'id': cid, 'chains': ['u%d' % uid], 'upload': up, 'download': down}

    def test_tuic_meter_rejects_invalid_totals_without_mutating_state(self):
        s = db.settings()
        bad_meter = cores.TuicMeter()
        for bad in (
            {'downloadTotal': 0, 'connections': []},
            {'uploadTotal': 0, 'connections': []},
            {'uploadTotal': None, 'downloadTotal': 0, 'connections': []},
            {'uploadTotal': 0, 'downloadTotal': True, 'connections': []},
            {'uploadTotal': -1, 'downloadTotal': 0, 'connections': []},
            {'uploadTotal': 1.5, 'downloadTotal': 0, 'connections': []},
            {'uploadTotal': '10', 'downloadTotal': 0, 'connections': []},
            {'uploadTotal': 1 << 60, 'downloadTotal': 0, 'connections': []},
        ):
            with self.subTest(initial_bad=bad):
                self.assertFalse(bad_meter.sample(s, bad, users={7}))
                self.assertIsNone(bad_meter.total)
                self.assertEqual(bad_meter.conns, {})

        meter = cores.TuicMeter()
        self.assertTrue(meter.sample(s, {'uploadTotal': 0, 'downloadTotal': 0, 'connections': []}, users={7}))
        self.assertTrue(meter.sample(s, {'uploadTotal': 100, 'downloadTotal': 80,
                                         'connections': [self._conn('c1', 7, 40, 30)]}, users={7}))
        snap = (meter.total, dict(meter.conns), dict(meter.acc), list(meter.pending), dict(meter.share))

        for bad in (
            {'connections': [self._conn('c1', 7, 50, 40)]},
            {'uploadTotal': 110, 'connections': [self._conn('c1', 7, 50, 40)]},
            {'uploadTotal': None, 'downloadTotal': 90, 'connections': [self._conn('c1', 7, 50, 40)]},
            {'uploadTotal': 110, 'downloadTotal': False, 'connections': []},
            {'uploadTotal': '110', 'downloadTotal': 90, 'connections': []},
            {'uploadTotal': -5, 'downloadTotal': 90, 'connections': []},
            {'uploadTotal': 110.0, 'downloadTotal': 90, 'connections': []},
            {'uploadTotal': 1 << 60, 'downloadTotal': 90, 'connections': []},
        ):
            with self.subTest(bad=bad):
                self.assertFalse(meter.sample(s, bad, users={7}))
                self.assertEqual((meter.total, meter.conns, meter.acc, meter.pending, meter.share), snap)

        # Next valid snapshot bills only the real delta from (100, 80), never from a fake 0 baseline.
        self.assertTrue(meter.sample(s, {'uploadTotal': 120, 'downloadTotal': 100,
                                         'connections': [self._conn('c1', 7, 60, 50)]}, users={7}))
        self.assertEqual(meter.collect(dict(s, tuic_api_port=1), users={7}), {7: (120, 100)})

    def test_tuic_meter_non_atomic_skew_and_restart_reset(self):
        s = db.settings()
        meter = cores.TuicMeter()
        # Non-atomic snapshot: uploadTotal lags behind active connection upload (100,100) -> (110,120) -> (130,130).
        self.assertTrue(meter.sample(s, {'uploadTotal': 100, 'downloadTotal': 0,
                                         'connections': [self._conn('c1', 1, 100, 0)]}, users={1}))
        self.assertTrue(meter.sample(s, {'uploadTotal': 110, 'downloadTotal': 0,
                                         'connections': [self._conn('c1', 1, 120, 0)]}, users={1}))
        self.assertEqual(meter.pending, [-10, 0])
        self.assertEqual(meter.acc, {1: (20, 0)})
        self.assertTrue(meter.sample(s, {'uploadTotal': 130, 'downloadTotal': 0,
                                         'connections': [self._conn('c1', 1, 130, 0)]}, users={1}))
        self.assertEqual(meter.pending, [0, 0])
        self.assertEqual(meter.collect(dict(s, tuic_api_port=1), users={1}), {1: (30, 0)})

        # Negative pending in upload does not block distributing positive pending in download.
        m2 = cores.TuicMeter()
        self.assertTrue(m2.sample(s, {'uploadTotal': 100, 'downloadTotal': 100,
                                      'connections': [self._conn('c1', 1, 100, 100)]}, users={1}))
        self.assertTrue(m2.sample(s, {'uploadTotal': 110, 'downloadTotal': 125,
                                      'connections': [self._conn('c1', 1, 120, 100)]}, users={1}))
        self.assertEqual(m2.pending, [-10, 0])
        self.assertEqual(m2.acc, {1: (20, 25)})

        # Core restart (total < self.total) drops negative pending so new core traffic is not swallowed,
        # while preserving any positive unassigned remainder.
        m2.pending = [-10, 15]
        self.assertTrue(m2.sample(s, {'uploadTotal': 5, 'downloadTotal': 5,
                                      'connections': [self._conn('c2', 1, 5, 5)]}, users={1}))
        self.assertEqual(m2.pending, [0, 0])
        self.assertEqual(m2.acc, {1: (25, 45)})


class CertDriftAndWatchdog(tu.Base):
    """#215/#216 cert_drift, #214 watchdog lock/re-read, #181 port hopping retry."""

    def test_cert_drift_detects_lapsed_acme_and_triggers_apply(self):
        # Modeled on FewerRestarts.test_certificate_renewal_does_not_restart_the_quic_cores.
        db.set_settings(setup_done=True, reality_enabled=False, hy2_enabled=True, tuic_enabled=True,
                        domain='vpn.example.com')
        with mock.patch.object(certs, 'current', return_value=(paths.ACME_CRT, paths.ACME_KEY)), \
                mock.patch.object(system, 'doh_servers', return_value=[]):
            cores.write_configs()
            self.assertFalse(cores.cert_drift(db.settings()))

        # ACME trust lapses; current() flips to self-signed while configs still name ACME_CRT.
        with mock.patch.object(certs, 'current', return_value=(paths.SELF_CRT, paths.SELF_KEY)):
            self.assertTrue(cores.cert_drift(db.settings()))
            self.assertFalse(cores.cert_drift(dict(db.settings(), hy2_enabled=False, tuic_enabled=False)))

            sched = jobs.Scheduler()
            # in_background: the watchdog's DNS check (#357) runs beside the tick and may owe an apply of its own
            with mock.patch.object(paths, 'LIVE', True), \
                    mock.patch.object(jobs, 'watchdog'), \
                    mock.patch.object(jobs.shaper, 'apply'), \
                    mock.patch.object(cores, 'apply') as apply_mock, \
                    mock.patch.object(jobs.cluster, 'sync_soon'), \
                    mock.patch.object(sched, 'in_background'), \
                    mock.patch.object(sched, 'due', side_effect=lambda name, every: name == 'watchdog'):
                # in_background: the watchdog's DNS check (#357) would probe the real DoH resolvers in a thread
                # and, where they answer (CI has a network), mark an apply owed while the second tick runs
                sched.tick()
                self.assertTrue(sched.apply_owed)
                apply_mock.assert_not_called()
            with mock.patch.object(paths, 'LIVE', True), \
                    mock.patch.object(cores, 'apply') as apply_mock, \
                    mock.patch.object(jobs.cluster, 'sync_soon'), \
                    mock.patch.object(sched, 'due', return_value=False):
                sched.tick()
                apply_mock.assert_called_once_with()
                self.assertFalse(sched.apply_owed)

    def test_watchdog_does_not_restart_unit_disabled_after_tick_snapshot(self):
        db.set_settings(reality_enabled=True, hy2_enabled=True, tuic_enabled=True)
        stale = db.settings()
        db.set_settings(hy2_enabled=False)
        with mock.patch.object(system, 'unit_active', side_effect=lambda u: u != cores.HY2_UNIT), \
                mock.patch.object(system, 'systemctl') as ctl, \
                mock.patch.object(notify, 'send') as send, \
                mock.patch.object(jobs.shutil, 'which', return_value=None):
            jobs.watchdog(stale)
        ctl.assert_not_called()
        send.assert_not_called()

    def test_watchdog_holds_apply_lock_for_restart_and_notifies_outside(self):
        db.set_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
        lock_states = {}
        active_seq = iter([False, True])

        def fake_ctl(*args):
            lock_states['ctl'] = cores._apply_lock.locked()
            return OK

        def fake_send(*args, **kwargs):
            lock_states['notify'] = cores._apply_lock.locked()
            return True

        with mock.patch.object(system, 'unit_active', side_effect=lambda u: next(active_seq)), \
                mock.patch.object(system, 'systemctl', side_effect=fake_ctl), \
                mock.patch.object(notify, 'send', side_effect=fake_send), \
                mock.patch.object(jobs.time, 'sleep'), \
                mock.patch.object(jobs.shutil, 'which', return_value=None):
            jobs.watchdog(db.settings())
        self.assertEqual(lock_states, {'ctl': True, 'notify': False})

    def test_watchdog_waits_for_apply_disabling_core_and_skips_restart(self):
        db.set_settings(reality_enabled=False, hy2_enabled=True, tuic_enabled=False)
        stale = db.settings()
        entered, release = threading.Event(), threading.Event()
        restarts = []

        def fake_ctl(*args):
            restarts.append(args)
            return OK

        def apply_disabling():
            with cores._apply_lock:
                entered.set()
                release.wait(5)
                db.set_settings(hy2_enabled=False)

        t = threading.Thread(target=apply_disabling, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5))
        wt = threading.Thread(target=lambda: jobs.watchdog(stale), daemon=True)
        with mock.patch.object(system, 'unit_active', return_value=False), \
                mock.patch.object(system, 'systemctl', side_effect=fake_ctl), \
                mock.patch.object(notify, 'send'), \
                mock.patch.object(jobs.shutil, 'which', return_value=None):
            wt.start()
            time.sleep(0.05)
            self.assertEqual(restarts, [])
            release.set()
            wt.join(5)
            t.join(5)
        self.assertEqual(restarts, [])

    def test_watchdog_retries_port_hopping_when_failed_or_rule_missing(self):
        db.set_settings(reality_enabled=False, tuic_enabled=False,
                        hy2_enabled=True, hy2_hop=True, hy2_hop_range='20000-40000', hy2_port=8444)
        s = db.settings()
        try:
            with mock.patch.object(paths, 'LIVE', True), \
                    mock.patch.object(jobs.shutil, 'which', return_value='/usr/sbin/nft'), \
                    mock.patch.object(system, 'unit_active', return_value=True), \
                    mock.patch.object(jobs, 'log'):
                # Table exists, but carries stale rule for another port/range.
                stale_out = 'table inet vps2vpn {\n chain prerouting {\n  udp dport 20000-30000 redirect to :443\n }\n}\n'
                with mock.patch.object(system, 'run', return_value=subprocess.CompletedProcess([], 0, stale_out, '')), \
                        mock.patch.object(system, 'port_hopping', return_value='ok') as hop:
                    system._hopping_failed = False
                    jobs.watchdog(s)
                    hop.assert_called_once()

                # Rule matches, but _hopping_failed was True from an earlier failed update.
                good_out = 'table inet vps2vpn {\n chain prerouting {\n  udp dport 20000-40000 redirect to :8444\n }\n}\n'
                with mock.patch.object(system, 'run', return_value=subprocess.CompletedProcess([], 0, good_out, '')), \
                        mock.patch.object(system, 'port_hopping', return_value='ok') as hop:
                    system._hopping_failed = True
                    jobs.watchdog(s)
                    hop.assert_called_once()

                # Rule matches and _hopping_failed is False: no retry needed.
                with mock.patch.object(system, 'run', return_value=subprocess.CompletedProcess([], 0, good_out, '')), \
                        mock.patch.object(system, 'port_hopping', return_value='ok') as hop:
                    system._hopping_failed = False
                    jobs.watchdog(s)
                    hop.assert_not_called()
        finally:
            system._hopping_failed = False


class NotificationReliability(tu.Base):
    """#209 line reports retry, #192 abuse alert retry, #199 timezone expiry, #201 backup delivery retry."""

    def test_report_line_retries_when_first_telegram_send_fails(self):
        db.set_settings(tg_token='123:abc', tg_chat='42', tg_verified=True)
        a = db.add_user('line-a')
        b = db.add_user('line-b')
        replies = iter([{'ok': False}, {'ok': True}, {'ok': True}])
        calls = []

        def fake_call(token, method, params=None, timeout=10):
            calls.append(params['text'])
            return next(replies)

        now = 1_700_000_000
        with mock.patch.object(notify, '_call', side_effect=fake_call):
            jobs.report_line(a, 'hy2', False, '198.51.100.10', now)
            jobs.report_line(b, 'hy2', False, '198.51.100.10', now + 10)
            self.assertEqual(len(calls), 1)       # attempted once and failed
            # Same user re-reports (first=False): retried and now delivered.
            jobs.report_line(b, 'hy2', False, '198.51.100.10', now + 20)
            self.assertEqual(len(calls), 2)
            # Subsequent re-report within 6h is deduplicated by notify.send.
            jobs.report_line(b, 'hy2', False, '198.51.100.10', now + 30)
            self.assertEqual(len(calls), 2)
            # Once one recovers (distinct count drops below 2), another report does not alert.
            notify.forget('line-')
            jobs.report_line(a, 'hy2', True, '198.51.100.10', now + 40)
            jobs.report_line(b, 'hy2', False, '198.51.100.10', now + 50)
            self.assertEqual(len(calls), 2)

    def test_abuse_check_retries_failed_notify_without_duplicate_event(self):
        db.set_settings(tg_token='123:abc', tg_chat='42', tg_verified=True, abuse_guard=True)
        uid = db.add_user('abuser')
        report = {uid: {'streams': 10, 'targets': 2, 'ports': 1, 'mail': 0, 'ips': 9, 'devices': 9, 'flags': ['shared']}}
        replies = iter([{'ok': False}, {'ok': True}, {'ok': True}, {'ok': True}])
        sent = []

        def fake_call(token, method, params=None, timeout=10):
            sent.append(params['text'])
            return next(replies)

        with mock.patch.object(abuse, 'scan', return_value=report), \
                mock.patch.object(notify, '_call', side_effect=fake_call), \
                mock.patch.object(abuse.time, 'strftime', return_value='2026-11-29'):
            abuse.check(db.settings(), log=lambda _: None)
            self.assertEqual(len(db.events('abuse', 10)), 1)
            self.assertEqual(len(sent), 1)
            # Second round: event is already recorded, but failed Telegram send is retried.
            abuse.check(db.settings(), log=lambda _: None)
            self.assertEqual(len(db.events('abuse', 10)), 1)
            self.assertEqual(len(sent), 2)
            # Third round: already delivered to this chat, deduplicated.
            abuse.check(db.settings(), log=lambda _: None)
            self.assertEqual(len(sent), 2)
            # Rebinding to a new verified chat notifies the new recipient even on the same day.
            db.set_settings(tg_chat='99')
            abuse.check(db.settings(), log=lambda _: None)
            self.assertEqual(len(sent), 3)

    def test_expiry_reminders_use_panel_timezone(self):
        db.set_settings(time_zone='UTC+8')
        clock.forget()
        self.addCleanup(clock.forget)
        exp = clock.day_end('2026-12-01')         # 2026-12-01 23:59:59 UTC+8 == 2026-12-01 15:59:59 UTC
        db.add_user('tz-plus', expire_at=exp)
        # 2026-11-30 16:30 UTC == 2026-12-01 00:30 UTC+8 (already Dec 1 in panel timezone).
        now_plus = int(datetime.datetime(2026, 11, 30, 16, 30, tzinfo=datetime.timezone.utc).timestamp())
        self.assertEqual(jobs._days_until(exp, now_plus), 0)
        sent = []
        with mock.patch.object(notify, 'send', side_effect=lambda text, **kw: sent.append(text) or True):
            got = jobs.expiry_reminders(now_plus)
        self.assertEqual(got, [('tz-plus', 1)])
        self.assertIn('tz-plus expires today (2026-12-01 23:59)', sent[0])
        self.assertIn('今天到期（2026-12-01 23:59）', sent[0])

        # Reverse offset: UTC-8. At 2026-12-01 02:00 UTC it is still 2026-11-30 18:00 UTC-8 ("tomorrow").
        db.set_settings(time_zone='UTC-8')
        clock.forget()
        exp_minus = clock.day_end('2026-12-01')   # 2026-12-01 23:59:59 UTC-8 == 2026-12-02 07:59:59 UTC
        db.update_user(db.user_by_name('tz-plus')['id'], expire_at=exp_minus)
        now_minus = int(datetime.datetime(2026, 12, 1, 2, 0, tzinfo=datetime.timezone.utc).timestamp())
        self.assertEqual(jobs._days_until(exp_minus, now_minus), 1)
        sent.clear()
        with mock.patch.object(notify, 'send', side_effect=lambda text, **kw: sent.append(text) or True):
            got = jobs.expiry_reminders(now_minus)
        self.assertEqual(got, [('tz-plus', 1)])
        self.assertIn('tz-plus expires tomorrow (2026-12-01 23:59)', sent[0])

    def test_send_backup_returns_result_and_scheduler_retries_when_verified(self):
        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(b'{}')
            bpath = tf.name
        self.addCleanup(lambda: os.path.exists(bpath) and os.unlink(bpath))
        with mock.patch.object(notify, 'send_file', side_effect=[False, True]):
            self.assertFalse(jobs.send_backup(bpath, db.settings()))
            self.assertTrue(jobs.send_backup(bpath, db.settings()))

        # Unverified Telegram must not trigger or retry Telegram backup uploads.
        db.set_settings(setup_done=True, tg_backup=True, tg_token='123:abc', tg_chat='42', tg_verified=False)
        sched = jobs.Scheduler()
        orig_due = sched.due
        now = [1000.0]
        with mock.patch.object(jobs.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(sched, 'due', side_effect=lambda n, e: orig_due(n, e) if n == 'backup' else False), \
                mock.patch.object(jobs, 'backup', return_value=bpath), \
                mock.patch.object(jobs, 'send_backup') as sb:
            sched.tick()
            self.assertIsNone(sched.tg_backup_pending)
            sb.assert_not_called()

        # Verified Telegram: failed upload retries with backoff 60s -> 120s -> succeeds, local backup runs once.
        db.set_settings(tg_verified=True)
        sched = jobs.Scheduler()
        orig_due = sched.due
        now = [1000.0]
        results = iter([False, False, True])

        def sync_bg(name, fn, *args):
            fn(*args)
            return True

        with mock.patch.object(jobs.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(sched, 'due', side_effect=lambda n, e: orig_due(n, e) if n == 'backup' else False), \
                mock.patch.object(jobs, 'backup', side_effect=['day1.json', 'day2.json']) as bkp, \
                mock.patch.object(sched, 'in_background', side_effect=sync_bg), \
                mock.patch.object(jobs, 'send_backup', side_effect=lambda *a: next(results)) as sb, \
                mock.patch.object(jobs, 'log'):
            sched.tick()
            self.assertEqual(sb.call_count, 1)
            self.assertEqual(sched.tg_backup_wait, 60)
            now[0] += 59
            sched.tick()
            self.assertEqual(sb.call_count, 1)
            now[0] += 1
            sched.tick()
            self.assertEqual(sb.call_count, 2)
            self.assertEqual(sched.tg_backup_wait, 120)
            now[0] += 119
            sched.tick()
            self.assertEqual(sb.call_count, 2)
            now[0] += 1
            sched.tick()
            self.assertEqual(sb.call_count, 3)
            self.assertIsNone(sched.tg_backup_pending)
            now[0] += 1000
            sched.tick()
            self.assertEqual(sb.call_count, 3)
            self.assertEqual(bkp.call_count, 1)

        # Next day's backup supersedes an unresolved previous-day upload.
        sched = jobs.Scheduler()
        orig_due = sched.due
        now = [1000.0]
        uploaded = []
        with mock.patch.object(jobs.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(sched, 'due', side_effect=lambda n, e: orig_due(n, e) if n == 'backup' else False), \
                mock.patch.object(jobs, 'backup', side_effect=['day1.json', 'day2.json']), \
                mock.patch.object(sched, 'in_background', side_effect=sync_bg), \
                mock.patch.object(jobs, 'send_backup', side_effect=lambda name, s: uploaded.append(name) or (name == 'day2.json')), \
                mock.patch.object(jobs, 'log'):
            sched.tick()
            self.assertEqual(uploaded, ['day1.json'])
            now[0] += 86400
            sched.tick()
            self.assertEqual(uploaded, ['day1.json', 'day2.json'])
            self.assertIsNone(sched.tg_backup_pending)


class RestoreAndClusterIsolation(tu.Base):
    """#224 pre-restore counters, #228 cluster generation checks, #218 owed-restart pre-write persistence."""

    def test_pre_restore_core_counters_discarded_until_each_unit_restarts(self):
        # Modeled on test_features.test_unsaved_traffic_is_not_billed_to_whoever_a_restore_gives_the_id.
        db.set_settings(setup_done=True, reality_enabled=True, hy2_enabled=True, tuic_enabled=True,
                        admin_hash=secure.hash_password('adminpassword'))
        alice_id = db.add_user('alice')
        backup = db.export_all()
        for u in backup['users']:
            if u['id'] == alice_id:
                u.update(name='bob', uuid='22222222-3333-4444-5555-666666666666',
                         hy2_pass='bobpass123', sub_token='bobtoken' * 4, used_up=0, used_down=0)

        # Failed restore does not mark units pre-restore.
        with mock.patch.object(cores, 'collect_traffic', return_value={}):
            with self.assertRaises(ValueError):
                with cores.replacing_accounts(db.settings()):
                    db.import_all({'format': 'bad'})
        self.assertEqual(cores._pre_restore, set())

        # Successful restore marks all units as pre-restore.
        with mock.patch.object(cores, 'collect_traffic', return_value={}):
            with cores.replacing_accounts(db.settings()):
                db.import_all(backup)
        self.assertEqual(cores._pre_restore, {cores.XRAY_UNIT, cores.HY2_UNIT, cores.TUIC_UNIT})

        s = db.settings()
        xray_resp = {'stat': [{'name': 'user>>>u%d>>>traffic>>>uplink' % alice_id, 'value': 111}]}
        hy2_resp = {'u%d' % alice_id: {'tx': 222, 'rx': 333}}
        tuic_meter = cores.TuicMeter()
        tuic_meter.sample(s, {'uploadTotal': 0, 'downloadTotal': 0, 'connections': []}, users={alice_id})
        tuic_meter.sample(s, {'uploadTotal': 444, 'downloadTotal': 555,
                              'connections': [{'id': 'old', 'chains': ['u%d' % alice_id], 'upload': 444, 'download': 555}]},
                          users={alice_id})

        with mock.patch.object(cores, '_tuic', tuic_meter), \
                mock.patch.object(cores.os.path, 'exists', return_value=True), \
                mock.patch.object(cores.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=json.dumps(xray_resp))), \
                mock.patch.object(cores.urllib.request, 'urlopen',
                                   side_effect=lambda *a, **k: io.BytesIO(json.dumps(hy2_resp).encode())):
            self.assertEqual(cores.save_traffic(s), [])
            bob = db.user(alice_id)
            self.assertEqual((bob['used_up'], bob['used_down']), (0, 0))
            self.assertEqual(tuic_meter.acc, {})

            # Apply restarts Xray and TUIC cleanly, but HY2 fails to restart:
            # _save_before_restart must still discard pre-restore counters, and HY2 stays discarded afterwards.
            def fake_ctl(*args):
                if args == ('restart', cores.HY2_UNIT):
                    return FAIL
                return OK

            with mock.patch.object(system, 'unit_active', return_value=True), \
                    mock.patch.object(system, 'systemctl', side_effect=fake_ctl), \
                    mock.patch.object(system, 'port_hopping', return_value=None), \
                    mock.patch.object(system, 'doh_servers', return_value=[]), \
                    mock.patch.object(cores.shaper, 'apply', return_value=True), \
                    mock.patch.object(cores, '_xray_live_update', return_value=False):
                with self.assertRaisesRegex(RuntimeError, cores.HY2_UNIT):
                    cores.apply(force=True)

            bob = db.user(alice_id)
            self.assertEqual((bob['used_up'], bob['used_down']), (0, 0))
            self.assertEqual(cores._pre_restore, {cores.HY2_UNIT})
            self.assertFalse(cores.is_pre_restore(cores.TUIC_UNIT))

            # Post-restore Xray & TUIC bill Bob, while un-restarted HY2 continues to be discarded.
            tuic_meter.sample(s, {'uploadTotal': 0, 'downloadTotal': 0, 'connections': []}, users={alice_id})
            tuic_meter.sample(s, {'uploadTotal': 50, 'downloadTotal': 60,
                                  'connections': [{'id': 'new', 'chains': ['u%d' % alice_id], 'upload': 50, 'download': 60}]},
                              users={alice_id})
            xray_new = {'stat': [{'name': 'user>>>u%d>>>traffic>>>uplink' % alice_id, 'value': 100}]}
            with mock.patch.object(cores.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=json.dumps(xray_new))):
                cores.save_traffic(s)
            bob = db.user(alice_id)
            self.assertEqual((bob['used_up'], bob['used_down']), (150, 60))

            # Second apply restarts HY2 cleanly -> pre-restore cleared, HY2 now bills Bob.
            with mock.patch.object(system, 'unit_active', return_value=True), \
                    mock.patch.object(system, 'systemctl', return_value=OK), \
                    mock.patch.object(system, 'port_hopping', return_value=None), \
                    mock.patch.object(system, 'doh_servers', return_value=[]), \
                    mock.patch.object(cores.shaper, 'apply', return_value=True), \
                    mock.patch.object(cores, '_xray_live_update', return_value=False):
                cores.apply()
            self.assertEqual(cores._pre_restore, set())
            bob = db.user(alice_id)
            self.assertEqual((bob['used_up'], bob['used_down']), (150, 60))
            with mock.patch.object(cores.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout='{}')):
                cores.save_traffic(s)
            bob = db.user(alice_id)
            self.assertEqual((bob['used_up'], bob['used_down']), (150 + 222, 60 + 333))

    def test_remove_server_drops_stale_release_answer_across_restore(self):
        server = {'id': 'n1', 'name': 'node-a', 'url': 'https://203.0.113.5:8443',
                  'key': 'k', 'pin': '', 'enabled': True, 'info': {}, 'idmap': {}, 'seen': {}}
        db.set_settings(servers=[server])
        uid = db.add_user('alice', servers='n1')
        backup = db.export_all()
        for u in backup['users']:
            if u['id'] == uid:
                u.update(name='bob', uuid='33333333-4444-5555-6666-777777777777',
                         sub_token='bob2tokn' * 4, used_up=0, used_down=0, servers='n1')

        def fake_request(srv, body, timeout=15):
            with cluster.restoring():
                db.import_all(backup)
            return {'ok': True, 'info': {}, 'idmap': {}, 'traffic': {str(uid): [900, 800]}}, ''

        with mock.patch.object(cluster, '_request', side_effect=fake_request):
            self.assertFalse(cluster.remove_server('n1', log=lambda _: None))
        bob = db.user(uid)
        self.assertEqual((bob['name'], bob['used_up'], bob['used_down'], bob['servers']), ('bob', 0, 0, 'n1'))
        self.assertEqual([x['id'] for x in db.settings()['servers']], ['n1'])
        self.assertEqual(db.settings()['servers_leaving'], [])

        # Timeout across a restore also leaves restored servers / servers_leaving intact.
        def timeout_across_restore(srv, body, timeout=15):
            with cluster.restoring():
                db.import_all(backup)
            raise cluster.SyncError('timed out')

        with mock.patch.object(cluster, '_request', side_effect=timeout_across_restore):
            self.assertFalse(cluster.remove_server('n1', log=lambda _: None))
        self.assertEqual([x['id'] for x in db.settings()['servers']], ['n1'])
        self.assertEqual(db.settings()['servers_leaving'], [])

    def test_sync_one_and_add_server_drop_stale_answer_across_restore(self):
        server = {'id': 'n1', 'name': 'node-a', 'url': 'https://203.0.113.5:8443',
                  'key': 'k', 'pin': '', 'enabled': True, 'info': {}, 'idmap': {}, 'seen': {}}
        uid = db.add_user('alice')

        def stale_sync(srv, body, timeout=15):
            with cluster.restoring():
                pass
            return {'ok': True, 'info': {}, 'idmap': {str(uid): 1}, 'traffic': {str(uid): [500, 500]}}, ''

        with mock.patch.object(cluster, '_request', side_effect=stale_sync):
            self.assertFalse(cluster.sync_one(server, log=lambda _: None))
        self.assertEqual(db.user(uid)['used_up'], 0)

        code_raw = json.dumps({'u': 'https://203.0.113.6:8443/p', 'k': 'secret', 'p': '', 'n': 'node-b'})
        import base64
        join_code = 'v2v1.' + base64.urlsafe_b64encode(code_raw.encode()).decode().rstrip('=')

        with mock.patch.object(cluster, '_check_server_host'), \
                mock.patch.object(cluster, '_request', side_effect=stale_sync):
            with self.assertRaisesRegex(ValueError, 'cannot reach'):
                cluster.add_server(join_code)
        self.assertEqual(db.settings()['servers'], [])

        # Even if restore hits after sync_one returned True, add_server checks generation under _lock.
        def sync_then_restore(srv, s=None, log=print):
            with cluster.restoring():
                pass
            return True

        with mock.patch.object(cluster, '_check_server_host'), \
                mock.patch.object(cluster, 'sync_one', side_effect=sync_then_restore):
            with self.assertRaisesRegex(ValueError, 'restored'):
                cluster.add_server(join_code)
        self.assertEqual(db.settings()['servers'], [])

    def test_owed_restart_persisted_before_config_write_survives_hard_kill(self):
        # #218: restart-owed.json is written before write_atomic replaces the config on disk.
        db.set_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
        real_write = paths.write_atomic
        real_sync = cores._sync_owed
        writes = []
        seen_on_disk = []

        class SimulatedHardKill(BaseException):
            pass

        def spy_write(path, text, *a, **kw):
            writes.append(path)
            if path == paths.XRAY_CONFIG:
                # Disk record already owes XRAY_UNIT *before* XRAY_CONFIG itself is replaced.
                seen_on_disk.append(cores._owed_on_disk())
            return real_write(path, text, *a, **kw)

        def kill_before_finally(*a, **kw):
            raise SimulatedHardKill()

        # Suppress the final _sync_owed in apply()'s finally block to simulate SIGKILL before finally runs.
        sync_calls = [0]

        def sync_only_pre_write():
            sync_calls[0] += 1
            if sync_calls[0] == 1:
                real_sync()

        with mock.patch.object(cores, '_restart_owed', set()), \
                mock.patch.object(cores, '_owed_loaded', [True]), \
                mock.patch.object(cores, '_sync_owed', side_effect=sync_only_pre_write), \
                mock.patch.object(cores, '_xray_live_update', side_effect=kill_before_finally), \
                mock.patch.object(system, 'doh_servers', return_value=[]), \
                mock.patch.object(paths, 'write_atomic', side_effect=spy_write):
            with self.assertRaises(SimulatedHardKill):
                cores.apply()
        self.assertEqual(writes, [cores._owed_file(), paths.XRAY_CONFIG])
        self.assertEqual(seen_on_disk, [{cores.XRAY_UNIT}])
        # Fresh process without in-memory _restart_owed still sees XRAY_UNIT pending on disk.
        with mock.patch.object(cores, '_restart_owed', set()), mock.patch.object(cores, '_owed_loaded', [False]):
            self.assertTrue(cores.restart_pending())

        # If write_atomic itself fails on XRAY_CONFIG, it is rolled back cleanly.
        def fail_write(path, text, *a, **kw):
            if path == paths.XRAY_CONFIG:
                raise OSError('disk full')
            return real_write(path, text, *a, **kw)

        if os.path.exists(cores._owed_file()):
            os.remove(cores._owed_file())
        if os.path.exists(paths.XRAY_CONFIG):
            os.remove(paths.XRAY_CONFIG)
        with mock.patch.object(cores, '_restart_owed', set()), \
                mock.patch.object(cores, '_owed_loaded', [True]), \
                mock.patch.object(system, 'doh_servers', return_value=[]), \
                mock.patch.object(paths, 'write_atomic', side_effect=fail_write):
            with self.assertRaises(OSError):
                cores.apply()
        self.assertEqual(cores._owed_on_disk(), set())


class ConcurrencyAndSystemTuning(tu.Base):
    """#226 aicheck single-flight and #186 tune_network partial logging + safe unlink."""

    def test_aicheck_run_single_flight_shares_one_probe_round(self):
        entered, release = threading.Event(), threading.Event()
        runs = [0]

        def fake_once():
            runs[0] += 1
            entered.set()
            release.wait(5)
            return {'at': 1234, 'country': 'US', 'ip': {'city': 'Seattle'},
                    'sites': {k: {'status': 'ok', 'note': ''} for k in aicheck.SITES}, 'advice': []}

        results = []

        def worker():
            results.append(aicheck.run())

        with mock.patch.object(aicheck, '_run_once', side_effect=fake_once):
            t1 = threading.Thread(target=worker, daemon=True)
            t1.start()
            self.assertTrue(entered.wait(5))
            t2 = threading.Thread(target=worker, daemon=True)
            t2.start()
            time.sleep(0.05)
            release.set()
            t1.join(5)
            t2.join(5)
            self.assertEqual(runs[0], 1)
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0], results[1])
            results[1]['country'] = 'JP'
            self.assertEqual(results[0]['country'], 'US')
            # After the first flight completes, a later call runs a fresh check.
            aicheck.run()
            self.assertEqual(runs[0], 2)

    def test_tune_network_off_ignores_unlink_oserror_and_callers_log_partial(self):
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(system.os, 'unlink', side_effect=PermissionError('rofs')):
            self.assertEqual(system.tune_network(False), 'off')

        logged = []
        with mock.patch.object(system, 'tune_network', return_value='partial: sysctl missing'), \
                mock.patch.object(system, 'open_firewall'), \
                mock.patch.object(system, 'public_ip', return_value='192.0.2.10'), \
                mock.patch.object(system, 'best_target', return_value=('www.amd.com', 10)), \
                mock.patch.object(system, 'port_free', return_value=True), \
                mock.patch.object(certs, 'ensure_self_signed_saved', side_effect=db.settings), \
                mock.patch.object(jobs, 'log', side_effect=logged.append), \
                mock.patch.object(cli, 'result_info', return_value={}):
            args = argparse.Namespace(port=54321, acme=False, auto=False)
            buf = io.StringIO()
            with mock.patch('sys.stdout', buf):
                cli.cmd_init(args)
        self.assertTrue(any('partial: sysctl missing' in m for m in logged), logged)

        # Initial web setup logs partial tune_network result too.
        setup_httpd = web.Server(('127.0.0.1', 0), web.Handler, web.TLSContext())
        setup_port = setup_httpd.server_address[1]
        db.set_settings(public_host='127.0.0.1', panel_port=setup_port, panel_path='adm', setup_done=False)
        certs.ensure_self_signed('127.0.0.1')
        paths.write_atomic(web.SETUP_TOKEN_FILE, 'test-setup-token', 0o600)
        st_thread = threading.Thread(target=setup_httpd.serve_forever, daemon=True)
        st_thread.start()
        self.addCleanup(lambda: (setup_httpd.shutdown(), setup_httpd.server_close(), st_thread.join(5)))
        self.port = setup_port
        self.cookie = ''
        logged.clear()
        with mock.patch.object(web, 'apply_async'), \
                mock.patch.object(system, 'tune_network', return_value='partial: sysctl missing'), \
                mock.patch.object(system, 'open_firewall'), \
                mock.patch.object(jobs, 'log', side_effect=logged.append):
            st, body, _ = tu.Web.req(self, 'POST', '/adm/api/setup',
                                     {'token': 'test-setup-token', 'password': 'adminpassword',
                                      'settings': {'tune_network': True}})
            self.assertEqual(st, 200, body)
        self.assertTrue(any('partial: sysctl missing' in m for m in logged), logged)

        # Panel settings save logs partial tune_network result too.
        db.set_settings(public_host='127.0.0.1', setup_done=True, panel_path='adm',
                        admin_hash=secure.hash_password('adminpassword'), tune_network=False)
        certs.ensure_self_signed('127.0.0.1')
        httpd = web.Server(('127.0.0.1', 0), web.Handler, web.TLSContext())
        port = httpd.server_address[1]
        db.set_settings(panel_port=port)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close(), t.join(5)))
        self.port = port
        self.cookie = ''
        logged.clear()
        with mock.patch.object(web, 'apply_async'), \
                mock.patch.object(system, 'tune_network', return_value='partial: permission denied'), \
                mock.patch.object(jobs, 'log', side_effect=logged.append):
            st, _, _ = tu.Web.req(self, 'POST', '/adm/api/login',
                                  {'username': 'admin', 'password': 'adminpassword'})
            self.assertEqual(st, 200)
            st, body, _ = tu.Web.req(self, 'POST', '/adm/api/settings', {'tune_network': True})
            self.assertEqual(st, 200, body)
        self.assertTrue(any('partial: permission denied' in m for m in logged), logged)


if __name__ == '__main__':
    unittest.main()
