"""An upgrade snapshot also keeps the core programs the upgrade replaces and the core units, and restore.sh
puts them back and restarts those cores, so an automatic rollback undoes a new core that does not run.
    python -m unittest tests.test_rollback_cores -v"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class SnapshotKeepsCores(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fix = os.path.join(self.tmp, 'fix')
        self.root = os.path.join(self.tmp, 'root')
        self.stubs = os.path.join(self.tmp, 'stubs')
        self.lib = os.path.join(self.root, 'lib')
        self.units = os.path.join(self.root, 'units')
        self.var = os.path.join(self.root, 'var')
        self.app = os.path.join(self.lib, 'app', 'vps2vpn')
        for d in (self.fix, self.stubs, self.units, self.var, self.app):
            os.makedirs(d)
        for name, body in {
            'python3': 'exec "%s" "$@"\n' % _posix(sys.executable),
            'id': 'echo 0\n',
            'chown': 'exit 0\n',
            # xray and tuic are switched on, hysteria is not
            'systemctl': 'echo "$*" >> "$FIX/systemctl.log"\n'
                         'if [ "$1" = show ]; then echo inactive; fi\n'
                         'if [ "$1" = is-enabled ]; then case "$3" in vps2vpn-hysteria) exit 1 ;; esac; fi\n'
                         'exit 0\n',
        }.items():
            p = os.path.join(self.stubs, name)
            with open(p, 'w', encoding='utf-8', newline='\n') as f:
                f.write('#!/bin/sh\n' + body)
            os.chmod(p, 0o755)
        with open(os.path.join(self.app, '__init__.py'), 'w') as f:
            f.write("VERSION = '1.0.0'\n")
        c = sqlite3.connect(os.path.join(self.var, 'vps2vpn.db'))
        c.execute('CREATE TABLE t (v TEXT)')
        c.commit()
        c.close()
        self.pinned = {}
        with open(INSTALL_SH, encoding='utf-8') as f:
            for k in ('XRAY_VERSION', 'HYSTERIA_VERSION', 'SINGBOX_VERSION'):
                self.pinned[k] = re.search(r'^%s="([^"]+)"' % k, f.read(), re.M).group(1)
                f.seek(0)

    def write(self, path, text, mode=0o644):
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        os.chmod(path, mode)

    def read(self, path):
        with open(path, encoding='utf-8') as f:
            return f.read()

    def sh(self, body):
        script = ('export PATH="$STUBS:$PATH"\nsource "$INSTALL"\n'
                  'LIB="$ROOTDIR/lib"; VAR="$ROOTDIR/var"; SNAPS="$VAR/upgrade-snapshots"; UNITS="$ROOTDIR/units"\n'
                  + body)
        env = dict(os.environ, FIX=_posix(self.fix), STUBS=_posix(self.stubs),
                   INSTALL=_posix(INSTALL_SH), ROOTDIR=_posix(self.root))
        p = subprocess.run([TEST_BASH, '-c', script], env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=120)
        return p.returncode, p.stdout.decode('utf-8', 'replace')

    def snapshot(self):
        rc, out = self.sh('snapshot_before_upgrade; echo "SNAP=$SNAPSHOT"')
        self.assertEqual(rc, 0, out)
        return re.search(r'SNAP=(\S+)', out).group(1)

    def test_replaced_core_and_units_come_back_and_restart(self):
        # xray is older than the pinned one (this upgrade replaces it); hysteria is already the pinned one
        self.write(os.path.join(self.lib, 'xray'), 'old xray', 0o755)
        self.write(os.path.join(self.lib, '.xray-version'), 'v1.0.0\n')
        self.write(os.path.join(self.lib, 'geoip.dat'), 'old geoip')
        self.write(os.path.join(self.lib, 'geosite.dat'), 'old geosite')
        self.write(os.path.join(self.lib, 'hysteria'), 'same hysteria', 0o755)
        self.write(os.path.join(self.lib, '.hysteria-version'), self.pinned['HYSTERIA_VERSION'] + '\n')
        for c in ('xray', 'hysteria', 'tuic'):
            self.write(os.path.join(self.units, 'vps2vpn-%s.service' % c), 'old %s unit\n' % c)
        snap = self.snapshot()
        cores = sorted(os.listdir(os.path.join(snap, 'cores')))
        self.assertEqual(cores, ['.xray-version', 'geoip.dat', 'geosite.dat', 'vps2vpn-hysteria.service',
                                 'vps2vpn-tuic.service', 'vps2vpn-xray.service', 'xray'])
        if os.name != 'nt':      # the acceptance check wants nothing world-readable under the snapshots
            for f in cores:
                self.assertEqual(os.stat(os.path.join(snap, 'cores', f)).st_mode & 0o077, 0, f)

        # the upgrade installs a new xray and rewrites the xray unit
        self.write(os.path.join(self.lib, 'xray'), 'new xray', 0o755)
        self.write(os.path.join(self.lib, '.xray-version'), self.pinned['XRAY_VERSION'] + '\n')
        self.write(os.path.join(self.lib, 'geoip.dat'), 'new geoip')
        self.write(os.path.join(self.units, 'vps2vpn-xray.service'), 'new xray unit\n')
        rc, out = self.sh('bash "%s/restore.sh"' % snap)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read(os.path.join(self.lib, 'xray')), 'old xray')
        self.assertEqual(self.read(os.path.join(self.lib, '.xray-version')), 'v1.0.0\n')
        self.assertEqual(self.read(os.path.join(self.lib, 'geoip.dat')), 'old geoip')
        self.assertEqual(self.read(os.path.join(self.lib, 'hysteria')), 'same hysteria')
        self.assertEqual(self.read(os.path.join(self.units, 'vps2vpn-xray.service')), 'old xray unit\n')
        if os.name != 'nt':
            self.assertEqual(os.stat(os.path.join(self.lib, 'xray')).st_mode & 0o777, 0o755)
        log = self.read(os.path.join(self.fix, 'systemctl.log')).splitlines()
        self.assertIn('daemon-reload', log)
        # the old programs and units run again: switched-on cores restart, the switched-off one stays off,
        # and only after the old panel rewrote the configs; the panel starts last
        self.assertIn('restart vps2vpn-xray', log)
        self.assertIn('restart vps2vpn-tuic', log)
        self.assertNotIn('restart vps2vpn-hysteria', log)
        self.assertLess(log.index('daemon-reload'), log.index('restart vps2vpn-xray'))
        self.assertEqual(log[-1], 'start vps2vpn')

    def test_nothing_extra_when_no_core_changes_and_no_units(self):
        for f, k in (('xray', 'XRAY_VERSION'), ('hysteria', 'HYSTERIA_VERSION'), ('sing-box', 'SINGBOX_VERSION')):
            self.write(os.path.join(self.lib, f), f, 0o755)
            self.write(os.path.join(self.lib, '.%s-version' % f), self.pinned[k] + '\n')
        snap = self.snapshot()
        self.assertFalse(os.path.exists(os.path.join(snap, 'cores')))
        rc, out = self.sh('bash "%s/restore.sh"' % snap)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read(os.path.join(self.fix, 'systemctl.log')).split(),
                         ['stop', 'vps2vpn', 'show', '--property=ActiveState', '--value', 'vps2vpn',
                          'start', 'vps2vpn'])

    def test_damaged_core_copy_cancels_before_stopping(self):
        self.write(os.path.join(self.lib, 'xray'), 'old xray', 0o755)
        snap = self.snapshot()
        self.write(os.path.join(snap, 'cores', 'xray'), '')
        rc, out = self.sh('bash "%s/restore.sh"' % snap)
        self.assertNotEqual(rc, 0)
        self.assertIn('damaged', out)
        self.assertFalse(os.path.exists(os.path.join(self.fix, 'systemctl.log')))

    def test_snapshot_is_taken_before_the_cores_are_replaced(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            body = f.read()
        flow = re.search(r'^\s*need_root;.*install_cores.*$', body, re.M).group(0)
        self.assertLess(flow.index('snapshot_before_upgrade'), flow.index('install_cores'))


if __name__ == '__main__':
    unittest.main()
