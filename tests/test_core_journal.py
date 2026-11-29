"""No real services: hard-exit recovery and serialization use fake systemctl and temporary roots."""
import json
import os
import subprocess
import sys
import tempfile
from unittest import mock

from tests import test_unit as tu
from tests.test_053 import Patched, _quiet_apply, OK
from vps2vpn import certs, cores, db, jobs, paths, system


class CoreJournal(tu.Base):
    def test_failed_intent_write_does_not_publish_configuration(self):
        db.set_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
        real_write = paths.write_atomic
        def write(path, *args, **kwargs):
            if path == cores._owed_file():
                raise OSError('synthetic journal failure')
            return real_write(path, *args, **kwargs)
        with mock.patch.object(cores, '_restart_owed', set()), Patched(_quiet_apply(
                write=(paths, 'write_atomic', {'side_effect': write}),
                ctl=(system, 'systemctl', {'return_value': OK}))) as patched:
            with self.assertRaises(OSError):
                cores.apply()
            patched[-1].assert_not_called()
        self.assertFalse(os.path.exists(paths.XRAY_CONFIG))

    def test_failed_stop_is_persisted_before_returning(self):
        db.set_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=True)
        with mock.patch.object(cores, '_restart_owed', set()), Patched(_quiet_apply(
                write=(cores, 'write_configs', {'return_value': []}),
                ctl=(system, 'systemctl', {'return_value': subprocess.CompletedProcess([], 1, '', 'failure')}))):
            with self.assertRaisesRegex(RuntimeError, 'did not stop'):
                cores.apply()
            self.assertIn(cores.HY2_UNIT, cores._owed_on_disk())

    def test_successful_restart_does_not_clear_failed_enable(self):
        db.set_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
        def ctl(*args):
            return subprocess.CompletedProcess([], 1 if args[0] == 'enable' else 0, '', 'failure')
        with mock.patch.object(cores, '_restart_owed', set()), Patched(_quiet_apply(
                write=(cores, 'write_configs', {'return_value': [paths.XRAY_CONFIG]}),
                ctl=(system, 'systemctl', {'side_effect': ctl}))):
            with self.assertRaisesRegex(RuntimeError, 'could not be enabled'):
                cores.apply()
            self.assertIn(cores.XRAY_UNIT, cores._owed_on_disk())

    def test_stale_watchdog_snapshot_cannot_restart_a_disabled_protocol(self):
        db.set_settings(reality_enabled=True, hy2_enabled=True, tuic_enabled=True)
        stale = db.settings()
        db.set_settings(hy2_enabled=False)
        with mock.patch.object(cores, '_restart_owed', set()), Patched(_quiet_apply(
                write=(cores, 'write_configs', {'return_value': []}),
                ctl=(system, 'systemctl', {'return_value': OK}))) as patched:
            self.assertTrue(jobs.watchdog(stale))
            calls = patched[-1].call_args_list
            self.assertIn(mock.call('disable', '--now', cores.HY2_UNIT), calls)
            self.assertNotIn(mock.call('restart', cores.HY2_UNIT), calls)

    def test_already_expired_certificate_still_reconciles_when_renewal_fails(self):
        with mock.patch.object(certs, 'current', return_value=(paths.SELF_CRT, paths.SELF_KEY)), \
                mock.patch.object(certs, 'renew_if_needed', return_value='synthetic outage'), \
                mock.patch.object(certs, 'trusted', return_value=False), mock.patch.object(cores, 'apply') as apply:
            jobs.Scheduler().renew_cert(db.settings())
        apply.assert_called_once_with()

    def test_hard_exit_after_publish_is_replayed_in_a_fresh_process(self):
        if cores.fcntl is None:
            self.skipTest('Linux process lock fixture')
        with tempfile.TemporaryDirectory() as root:
            env = dict(os.environ, VPS2VPN_ROOT=root, VPS2VPN_DEV='1')
            crash = '''
import os
from vps2vpn import cores, db, paths
paths.ensure_dirs()
db.ensure_secrets()
db.set_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
original = paths.write_atomic
def write(path, *args, **kwargs):
    original(path, *args, **kwargs)
    if path == paths.XRAY_CONFIG:
        os._exit(23)  # no finally blocks run
paths.write_atomic = write
cores.apply()
'''
            result = subprocess.run([sys.executable, '-c', crash], env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 23, result.stderr)
            recover = '''
import json, subprocess
from vps2vpn import cores, shaper, system
calls = []
system.unit_active = lambda unit: True
system.systemctl = lambda *args: calls.append(args) or subprocess.CompletedProcess(args, 0, '', '')
system.port_hopping = lambda s: None
shaper.apply = lambda *args, **kwargs: True
cores._save_before_restart = lambda *args: None
cores._xray_live_update = lambda *args: False
cores.apply()
print(json.dumps([args[1] for args in calls if args[0] == 'restart']))
'''
            result = subprocess.run([sys.executable, '-c', recover], env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [cores.XRAY_UNIT])
