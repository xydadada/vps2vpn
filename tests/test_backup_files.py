"""Backups: a panel restart does not overwrite (or re-send) the day's backup; `vps2vpn backup` keeps its own file;
`vps2vpn disable-2fa` for a lost authenticator."""
import os
import types
from unittest import mock

from tests import test_unit as tu
from vps2vpn import __main__ as cli, db, jobs, secure


class BackupFiles(tu.Base):
    def setUp(self):
        super().setUp()
        os.makedirs(jobs.paths.BACKUPS, exist_ok=True)
        for f in os.listdir(jobs.paths.BACKUPS):
            os.unlink(os.path.join(jobs.paths.BACKUPS, f))

    def test_daily_backup_is_written_once_a_day(self):
        first = jobs.backup(daily=True)
        with open(first, encoding='utf-8') as f:
            before = f.read()
        db.set_settings(node_name='changed-after-the-first-backup')
        self.assertIsNone(jobs.backup(daily=True))         # a restart later the same day
        with open(first, encoding='utf-8') as f:
            self.assertEqual(f.read(), before)

    def test_manual_backup_has_its_own_file_and_survives_daily_ones(self):
        with mock.patch.object(jobs.time, 'strftime', side_effect=lambda fmt, *a: fmt.replace('%Y%m%d', '20261203')
                               .replace('%H%M%S', '101500')):
            manual = jobs.backup()
            daily = jobs.backup(daily=True)
        self.assertEqual(os.path.basename(manual), 'vps2vpn-20261203-101500.json')
        self.assertEqual(os.path.basename(daily), 'vps2vpn-20261203.json')
        for i in range(20):                                # many later days: the manual one is kept
            with open(os.path.join(jobs.paths.BACKUPS, 'vps2vpn-202701%02d.json' % (i + 1)), 'w'):
                pass
        jobs.backup(keep=14, daily=False)
        files = os.listdir(jobs.paths.BACKUPS)
        self.assertIn('vps2vpn-20261203-101500.json', files)
        self.assertEqual(sum(1 for f in files if jobs._DAILY_BACKUP.fullmatch(f)), 14)

    def test_restart_does_not_send_telegram_another_copy(self):
        db.set_settings(setup_done=True, tg_backup=True, tg_token='1:x', tg_chat='5', tg_verified=True)
        for made, pending in ((None, None), ('day.json', 'day.json')):
            sched = jobs.Scheduler()
            orig_due = sched.due
            with mock.patch.object(sched, 'due', side_effect=lambda n, e: orig_due(n, e) if n == 'backup' else False), \
                    mock.patch.object(sched, '_send_backup'), \
                    mock.patch.object(sched, 'in_background'), \
                    mock.patch.object(jobs, 'backup', return_value=made):
                sched.tick()
            self.assertEqual(sched.tg_backup_pending, pending)


class Disable2fa(tu.Base):
    def test_turns_off_and_signs_everyone_out(self):
        db.set_settings(admin_totp=secure.totp_secret(), admin_totp_step=123)
        tok = db.new_session()
        cli.cmd_disable_2fa(types.SimpleNamespace())
        s = db.settings()
        self.assertEqual((s['admin_totp'], s['admin_totp_step']), ('', 0))
        self.assertFalse(db.session_ok(tok))

    def test_already_off_changes_nothing(self):
        tok = db.new_session()
        cli.cmd_disable_2fa(types.SimpleNamespace())
        self.assertTrue(db.session_ok(tok))
