"""Failure injection must not claim rollback success or run unactivated new code."""
import os
import unittest

from tests import test_052 as legacy


class UpgradeRecovery(legacy.FailedActivationRollsBack):
    def test_failed_rollback_restart_is_not_reported_as_restored(self):
        out, live = self.run_install('case "$1" in restart) exit 1 ;; esac\nexit 0\n')
        self.assertNotEqual(out.returncode, 0)
        self.assertEqual(live, 'old')
        self.assertIn('rollback did not complete', out.stdout + out.stderr)
        self.assertNotIn('previous version was restored', out.stdout + out.stderr)

    def test_inactive_old_panel_is_not_reported_as_restored(self):
        out, live = self.run_install('case "$1" in enable) exit 1 ;; is-active) exit 3 ;; esac\nexit 0\n')
        self.assertEqual(live, 'old')
        self.assertIn('rollback did not complete', out.stdout + out.stderr)
        self.assertNotIn('previous version was restored', out.stdout + out.stderr)

    def test_stop_failure_keeps_both_packages(self):
        out, live = self.run_install('case "$1" in enable|stop) exit 1 ;; esac\nexit 0\n')
        self.assertEqual(live, 'new')
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, 'lib', 'app', 'vps2vpn.old')))
        self.assertIn('rollback did not complete', out.stdout + out.stderr)

    @unittest.skipIf(os.name == 'nt', 'uses the isolated POSIX mv stub')
    def test_restore_move_failure_preserves_previous_package(self):
        self.stub('mv', 'case "$1" in */vps2vpn.old) exit 1 ;; esac\nexec /usr/bin/mv "$@"\n')
        out, live = self.run_install('case "$1" in enable) exit 1 ;; esac\nexit 0\n')
        self.assertEqual(live, 'new')
        with open(os.path.join(self.tmp, 'lib', 'app', 'vps2vpn.old', 'which')) as src:
            self.assertEqual(src.read(), 'old')
        self.assertIn('rollback did not complete', out.stdout + out.stderr)

    def test_failed_activation_never_applies_new_configuration(self):
        self.stub('fakepy', 'case "$*" in *apply*) : > "$STUBS/applied" ;; esac\n' + self.INIT)
        out, live = self.run_install('case "$1" in enable) exit 1 ;; esac\nexit 0\n')
        self.assertEqual(live, 'old')
        self.assertNotEqual(out.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.stubs, 'applied')))


# Keep the existing tests in their own class/module, instead of running them twice.
for _name in dir(legacy.FailedActivationRollsBack):
    if _name.startswith('test') and _name not in UpgradeRecovery.__dict__:
        setattr(UpgradeRecovery, _name, None)
