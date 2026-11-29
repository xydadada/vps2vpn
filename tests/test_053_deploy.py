"""0.2.53: deploy/firewall/restore/record fixes (#208, #220, #227).
    python -m unittest tests.test_053_deploy -v"""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

from tests import test_features as tf
from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix
from vps2vpn import db, jobs, paths, system

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = {'panel_port': 47995, 'reality_enabled': True, 'reality_port': 443, 'hy2_enabled': True,
            'hy2_port': 443, 'hy2_hop': False, 'hy2_hop_range': '20000-40000', 'tuic_enabled': True, 'tuic_port': 8443}


class _Web(tf.MemberWeb):
    """tf.MemberWeb server + helpers without running its own test methods again."""


for _name in [n for n in dir(tf.MemberWeb) if n.startswith('test')]:
    setattr(_Web, _name, None)


class FirewallFailures(_Web):
    """#208 (partial): system.open_firewall records ufw/firewalld/reload/iptables failures separately
    instead of claiming success, and jobs.change_port / api_change_port surface firewall_failed."""

    def test_ufw_failure_recorded_not_done(self):
        def fake_run(cmd, check=False, timeout=60):
            if cmd[:2] == ['ufw', 'status']:
                return subprocess.CompletedProcess(cmd, 0, 'Status: active\n', '')
            if cmd[:2] == ['ufw', 'allow'] and '8443/udp' in cmd[2]:
                return subprocess.CompletedProcess(cmd, 1, '', 'ERROR: bad rule')
            return subprocess.CompletedProcess(cmd, 0, '', '')

        failed = []
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', fake_run), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/sbin/ufw' if n == 'ufw' else None):
            done = system.open_firewall(SETTINGS, failed=failed)
        self.assertNotIn('ufw 8443/udp', done)
        self.assertIn('ufw 443/tcp', done)
        self.assertEqual(failed, ['ufw 8443/udp'])

    def test_firewalld_add_and_reload_failures_recorded(self):
        def fake_run(cmd, check=False, timeout=60):
            if cmd[:2] == ['firewall-cmd', '--state']:
                return subprocess.CompletedProcess(cmd, 0, 'running\n', '')
            if '--add-port=8443/udp' in cmd:
                return subprocess.CompletedProcess(cmd, 13, '', 'COMMAND_FAILED')
            if cmd == ['firewall-cmd', '--reload']:
                return subprocess.CompletedProcess(cmd, 1, '', 'reload failed')
            return subprocess.CompletedProcess(cmd, 0, '', '')

        failed = []
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', fake_run), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/bin/' + n if n == 'firewall-cmd' else None):
            done = system.open_firewall(SETTINGS, failed=failed)
        self.assertNotIn('firewalld 8443/udp', done)
        self.assertIn('firewalld 443/tcp', done)
        self.assertEqual(failed, ['firewalld 8443/udp', 'firewalld reload'])

    def test_iptables_insert_failure_recorded(self):
        listing = '-P INPUT DROP\n'

        def fake_run(cmd, check=False, timeout=60):
            if '-S' in cmd:
                return subprocess.CompletedProcess(cmd, 0, listing, '')
            if '-I' in cmd and '8443' in cmd:
                return subprocess.CompletedProcess(cmd, 1, '', 'iptables failed')
            return subprocess.CompletedProcess(cmd, 0, '', '')

        failed = []
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', fake_run), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/sbin/iptables' if n == 'iptables' else None):
            done = system.open_firewall(SETTINGS, failed=failed)
        self.assertNotIn('iptables 8443/udp', done)
        self.assertEqual(failed, ['iptables 8443/udp'])

    def test_change_port_and_api_surface_firewall_failed(self):
        self.req('POST', '/adm/api/login', {'username': 'admin', 'password': 'adminpassword'})
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/sbin/ufw' if n == 'ufw' else None), \
                mock.patch.object(system, 'run', side_effect=lambda cmd, **kw: subprocess.CompletedProcess(
                    cmd, 0 if cmd[:2] == ['ufw', 'status'] else 1, 'Status: active\n' if cmd[:2] == ['ufw', 'status'] else '', 'fail')):
            st, body, _ = self.req('POST', '/adm/api/change-port', {'line': 'tuic'})
        self.assertEqual(st, 200, body)
        data = json.loads(body)
        self.assertTrue(data['ok'])
        self.assertEqual(data['port'], db.settings()['tuic_port'])
        self.assertIsInstance(data['firewall_failed'], list)
        self.assertIn('ufw %d/udp' % data['port'], data['firewall_failed'])

        # when firewall succeeds (or not live), firewall_failed is an empty list
        st, body, _ = self.req('POST', '/adm/api/change-port', {'line': 'hy2'})
        self.assertEqual(st, 200, body)
        self.assertEqual(json.loads(body)['firewall_failed'], [])

    def test_admin_ui_displays_firewall_failed(self):
        with open(os.path.join(ROOT, 'vps2vpn', 'static', 'app.js'), encoding='utf-8') as f:
            app = f.read()
        self.assertIn('r.firewall_failed', app)
        self.assertIn('port_changed_fw', app)


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class SnapshotRestoreSafety(unittest.TestCase):
    """#220 (P1): restore.sh validates the snapshot DB and stages + compiles app.tar.gz before stopping
    the panel or touching live files, and restores vps2vpn.old if the final mv fails."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fix = os.path.join(self.tmp, 'fix')
        self.root = os.path.join(self.tmp, 'root')
        self.stubs = os.path.join(self.tmp, 'stubs')
        for d in (self.fix, self.root, self.stubs):
            os.makedirs(d)
        for name, body in {
            'python3': '#!/bin/sh\nexec "%s" "$@"\n' % _posix(sys.executable),
            'id': '#!/bin/sh\necho 0\n',
            'chown': '#!/bin/sh\nexit 0\n',
            'systemctl': '#!/bin/sh\necho "$*" >> "$FIX/systemctl.log"\n'
                         'if [ "$1" = show ]; then echo inactive; fi\n',
        }.items():
            self.stub(name, body)
        self.app = os.path.join(self.root, 'lib', 'app', 'vps2vpn')
        self.var = os.path.join(self.root, 'var')
        self.snaps = os.path.join(self.var, 'upgrade-snapshots')
        os.makedirs(self.app)
        os.makedirs(self.var)
        self.code = os.path.join(self.app, '__init__.py')
        with open(self.code, 'w', encoding='utf-8') as f:
            f.write("VERSION = '1.0.0'\n")
        self.dbf = os.path.join(self.var, 'vps2vpn.db')
        live = sqlite3.connect(self.dbf, isolation_level=None)
        live.execute('PRAGMA journal_mode=WAL')
        live.execute('PRAGMA wal_autocheckpoint=0')
        live.execute('CREATE TABLE t (v TEXT)')
        live.execute("INSERT INTO t VALUES ('before')")
        rc, out = self.sh('snapshot_before_upgrade')
        self.assertEqual(rc, 0, out)
        # advance live DB and code to v2
        live.execute("UPDATE t SET v = 'after'")
        live.close()
        with open(self.code, 'w', encoding='utf-8') as f:
            f.write("VERSION = '2.0.0'\n")
        self.snap = os.path.join(self.snaps, os.listdir(self.snaps)[0])

    def stub(self, name, body):
        p = os.path.join(self.stubs, name)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\n' + body)
        os.chmod(p, 0o755)

    def sh(self, body):
        script = ('export PATH="$STUBS:$PATH"\nsource "$INSTALL"\n'
                  'LIB="$ROOTDIR/lib"; VAR="$ROOTDIR/var"; SNAPS="$VAR/upgrade-snapshots"\n' + body)
        env = dict(os.environ, FIX=_posix(self.fix), STUBS=_posix(self.stubs),
                   INSTALL=_posix(INSTALL_SH), ROOTDIR=_posix(self.root))
        p = subprocess.run([TEST_BASH, '-c', script], env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=120)
        return p.returncode, p.stdout.decode('utf-8', 'replace')

    def _assert_live_untouched(self):
        with open(self.code, encoding='utf-8') as f:
            self.assertEqual(f.read(), "VERSION = '2.0.0'\n")
        c = sqlite3.connect(self.dbf)
        try:
            self.assertEqual(c.execute('SELECT v FROM t').fetchall(), [('after',)])
        finally:
            c.close()

    def test_corrupt_tarball_aborts_before_stopping_or_touching_db(self):
        with open(os.path.join(self.snap, 'app.tar.gz'), 'wb') as f:
            f.write(b'not a valid gzip tarball')
        rc, out = self.sh('bash "%s/restore.sh"' % _posix(self.snap))
        self.assertNotEqual(rc, 0)
        self.assertIn('damaged', out)
        self._assert_live_untouched()
        self.assertFalse(os.path.exists(os.path.join(self.fix, 'systemctl.log')))

    def test_uncompilable_snapshot_code_aborts_before_stopping_or_touching_db(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as tar:
            bad = b'def broken(:\n'
            info = tarfile.TarInfo('vps2vpn/__init__.py')
            info.size = len(bad)
            tar.addfile(info, io.BytesIO(bad))
        with open(os.path.join(self.snap, 'app.tar.gz'), 'wb') as f:
            f.write(buf.getvalue())
        rc, out = self.sh('bash "%s/restore.sh"' % _posix(self.snap))
        self.assertNotEqual(rc, 0)
        self.assertIn('does not compile', out)
        self._assert_live_untouched()
        self.assertFalse(os.path.exists(os.path.join(self.fix, 'systemctl.log')))

    def test_corrupt_or_empty_snapshot_db_aborts_before_stopping(self):
        for payload in (b'corrupt bytes not sqlite', b''):
            with self.subTest(size=len(payload)):
                with open(os.path.join(self.snap, 'vps2vpn.db'), 'wb') as f:
                    f.write(payload)
                rc, out = self.sh('bash "%s/restore.sh"' % _posix(self.snap))
                self.assertNotEqual(rc, 0)
                self.assertIn('database is damaged', out)
                self._assert_live_untouched()
                self.assertFalse(os.path.exists(os.path.join(self.fix, 'systemctl.log')))

    def test_final_mv_failure_restores_old_code_and_keeps_live_db(self):
        real_mv = _posix(shutil.which('mv'))
        # fail only the final swap (vps2vpn.new -> vps2vpn); allow moving vps2vpn -> vps2vpn.old and rollback
        self.stub('mv', 'case "$1" in */vps2vpn.new) exit 1 ;; esac\nexec "%s" "$@"\n' % real_mv)
        rc, out = self.sh('bash "%s/restore.sh"' % _posix(self.snap))
        self.assertNotEqual(rc, 0)
        self.assertIn('previous version stays', out)
        self._assert_live_untouched()
        self.assertFalse(os.path.exists(os.path.join(self.root, 'lib', 'app', 'vps2vpn.old')))
        self.assertFalse(os.path.exists(os.path.join(self.root, 'lib', 'app', 'vps2vpn.new')))
        self.assertFalse(os.path.exists(os.path.join(self.var, 'vps2vpn.db.restore')))


if __name__ == '__main__':
    unittest.main()
