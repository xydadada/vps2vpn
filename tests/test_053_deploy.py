"""0.2.53: deploy/firewall/restore/record fixes (#208, #220, #227).
    python -m unittest tests.test_053_deploy -v"""
import base64
import http.client
import http.server
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

from tests import test_features as tf
from tests.test_deploy import INSTALL_SH, ROOT_DIR, TEST_BASH, _posix, deploy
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


PS_RECORDS_HARNESS = r'''param([string]$Ps1, [string]$Dir)
$ErrorActionPreference = 'Stop'
$errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Ps1, [ref]$null, [ref]$errs)
if ($errs.Count) { throw "deploy.ps1 does not parse: $($errs[0].Message)" }
$want = 'Restrict-Path', 'Get-RecordKey', 'Get-RecordPath', 'Get-Record', 'Get-Records', 'Merge-Record', 'Save-Record'
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
  if ($want -contains $f.Name) { . ([scriptblock]::Create($f.Extent.Text)) }
}
$Records = $Dir
$Server = '203.0.113.10'; $User = 'root'; $Port = 22
$r22 = Merge-Record ([pscustomobject]@{ cloud = ''; cloud_firewall = ''; auto = [pscustomobject]@{ admin_user = 'admin'; admin_password = 'pw-22'; panel = 'https://203.0.113.10:40022/p/'; join_code = 'v2v1.22' } }) ''
$f22 = Save-Record $r22
$Port = 2222
$r2222a = Merge-Record ([pscustomobject]@{ cloud = ''; cloud_firewall = ''; auto = [pscustomobject]@{ admin_user = 'admin'; admin_password = 'pw-2222'; panel = 'https://203.0.113.10:42222/p/'; join_code = 'v2v1.2222a' } }) ''
$f2222 = Save-Record $r2222a
$r2222b = Merge-Record ([pscustomobject]@{ cloud = ''; cloud_firewall = ''; auto = [pscustomobject]@{ panel = 'https://203.0.113.10:42222/p/'; join_code = 'v2v1.2222b' } }) (Get-RecordKey '203.0.113.10' 22)
$null = Save-Record $r2222b
$out = [ordered]@{
  f22 = $f22; f2222 = $f2222; count = (Get-Records).Count
  pw22 = (Get-Record '203.0.113.10' 22).admin_password
  pw2222 = (Get-Record '203.0.113.10' 2222).admin_password
  jc2222 = (Get-Record '203.0.113.10' 2222).join_code
  main2222 = (Get-Record '203.0.113.10' 2222).main
  main_loaded = (Get-Record (Get-Record '203.0.113.10' 2222).main).admin_password
}
[Console]::Out.WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($out | ConvertTo-Json -Compress))))
'''


class RecordKeysByPort(unittest.TestCase):
    """#227: records on the same host with different SSH ports use <host>__<port>.json (port 22 keeps <host>.json),
    and deploy-mac.command writes records atomically without clobbering the old record on empty merge."""

    def test_python_deployer_separates_ports_and_supports_main_across_ports(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(deploy, 'RECORDS', d):
            self.assertTrue(deploy.record_path('203.0.113.10', 22).endswith('203.0.113.10.json'))
            self.assertTrue(deploy.record_path('203.0.113.10', 2222).endswith('203.0.113.10__2222.json'))
            self.assertTrue(deploy.record_path('2001:db8::1', 22).endswith('2001_db8__1.json'))
            self.assertTrue(deploy.record_path('2001:db8::1', 2222).endswith('2001_db8__1__2222.json'))

            j22 = {'host': '203.0.113.10', 'user': 'root', 'port': 22}
            j2222 = {'host': '203.0.113.10', 'user': 'root', 'port': 2222}
            p22 = deploy.save_record(j22['host'], deploy.merge_record(j22, {
                'auto': {'admin_user': 'admin', 'admin_password': 'pw-22', 'panel': 'https://203.0.113.10:40022/p/',
                         'join_code': 'v2v1.22'}}), j22['port'])
            p2222 = deploy.save_record(j2222['host'], deploy.merge_record(j2222, {
                'auto': {'admin_user': 'admin', 'admin_password': 'pw-2222', 'panel': 'https://203.0.113.10:42222/p/',
                         'join_code': 'v2v1.2222a'}}), j2222['port'])
            self.assertNotEqual(p22, p2222)
            # upgrading :2222 without a new password preserves pw-2222 and does not touch :22
            deploy.save_record(j2222['host'], deploy.merge_record(j2222, {
                'auto': {'panel': 'https://203.0.113.10:42222/p/', 'join_code': 'v2v1.2222b'}}), j2222['port'])
            self.assertEqual(deploy.load_record('203.0.113.10', 22)['admin_password'], 'pw-22')
            self.assertEqual(deploy.load_record('203.0.113.10', 2222)['admin_password'], 'pw-2222')
            self.assertEqual(deploy.load_record('203.0.113.10', 2222)['join_code'], 'v2v1.2222b')
            self.assertEqual(len(deploy.load_records()), 2)

            # self-join blocked on same host+port, allowed when ports differ
            self.assertIsNone(deploy.new_job('203.0.113.10', 'root', '2222', '203.0.113.10__2222')[0])
            job, err = deploy.new_job('203.0.113.10', 'root', '2222', '203.0.113.10')
            self.assertEqual(err, '')
            with mock.patch.object(deploy, 'detect_client', return_value=None), \
                    mock.patch.object(deploy, 'recheck'):
                deploy.finish(job, {'auto': {'panel': 'https://203.0.113.10:42222/p/', 'join_code': 'v2v1.2222c'}},
                              lambda *a: None)
            self.assertEqual(job['rec']['main'], '203.0.113.10')
            self.assertEqual(deploy.load_record('203.0.113.10__2222')['admin_password'], 'pw-2222')

            # /records surfaces port + key for main dropdown
            srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), deploy.H)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                c = http.client.HTTPConnection('127.0.0.1', srv.server_address[1], timeout=10)
                c.request('GET', '/records?t=' + deploy.TOKEN)
                items = json.loads(c.getresponse().read())
                c.close()
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertEqual(sorted((x['key'], x['port']) for x in items),
                             [('203.0.113.10', 22), ('203.0.113.10__2222', 2222)])

    @unittest.skipUnless(os.name == 'nt' and shutil.which('powershell'), 'needs Windows PowerShell')
    def test_windows_deployer_separates_ports_and_keeps_bom(self):
        ps1 = os.path.join(ROOT_DIR, 'deploy', 'deploy.ps1')
        with open(ps1, 'rb') as f:
            self.assertEqual(f.read(3), b'\xef\xbb\xbf')
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        harness = os.path.join(tmp, 'harness.ps1')
        rec_dir = os.path.join(tmp, 'rec')
        os.makedirs(rec_dir)
        with open(harness, 'w', encoding='utf-8-sig') as f:
            f.write(PS_RECORDS_HARNESS)
        p = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                            '-File', harness, '-Ps1', ps1, '-Dir', rec_dir],
                           capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout.decode('utf-8', 'replace') + p.stderr.decode('utf-8', 'replace'))
        got = json.loads(base64.b64decode(p.stdout.decode('ascii', 'replace').strip().splitlines()[-1]))
        self.assertTrue(got['f22'].endswith('203.0.113.10.json'))
        self.assertTrue(got['f2222'].endswith('203.0.113.10__2222.json'))
        self.assertEqual(got['count'], 2)
        self.assertEqual((got['pw22'], got['pw2222'], got['jc2222']), ('pw-22', 'pw-2222', 'v2v1.2222b'))
        self.assertEqual((got['main2222'], got['main_loaded']), ('203.0.113.10', 'pw-22'))

    @unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
    def test_mac_deployer_port_key_atomic_write_and_empty_merge_keeps_old(self):
        with open(os.path.join(ROOT_DIR, 'deploy-mac.command'), encoding='utf-8') as f:
            src = f.read()
        fn = re.search(r'(?ms)^write_atomic\(\) \{.*?^\}$', src).group(0)
        save_block = src[src.index('REC_KEY="$HOST"'):src.index('PANEL=$(read_json')]
        # 1) key derivation + atomic write_atomic failure leaves existing record intact
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        rec_dir = os.path.join(tmp, 'rec')
        os.makedirs(rec_dir)
        stubs = os.path.join(tmp, 'stubs')
        os.makedirs(stubs)
        existing = os.path.join(rec_dir, '203.0.113.10__2222.json')
        with open(existing, 'w', encoding='utf-8') as f:
            f.write('{"admin_password":"keep-me"}')
        with open(os.path.join(stubs, 'mv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\nexit 1\n')
        os.chmod(os.path.join(stubs, 'mv'), 0o755)
        script = (
            'set -u\n'
            'export PATH="%s:$PATH"\n'
            '%s\n'
            'HOST=203.0.113.10; PORT=22; REC_DIR="%s"\n'
            'REC_KEY="$HOST"; [ "$PORT" -eq 22 ] || REC_KEY="${HOST}__${PORT}"\n'
            'echo "K22=$REC_KEY"\n'
            'PORT=2222\n'
            'REC_KEY="$HOST"; [ "$PORT" -eq 22 ] || REC_KEY="${HOST}__${PORT}"\n'
            'echo "K2222=$REC_KEY"\n'
            'if write_atomic "%s" "{\\"admin_password\\":\\"broken\\"}"; then echo WRITTEN; else echo FAILED; fi\n'
        ) % (_posix(stubs), fn, _posix(rec_dir), _posix(existing))
        p = subprocess.run([TEST_BASH, '-c', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('K22=203.0.113.10\n', p.stdout)
        self.assertIn('K2222=203.0.113.10__2222\n', p.stdout)
        self.assertIn('FAILED\n', p.stdout)
        with open(existing, encoding='utf-8') as f:
            self.assertEqual(f.read(), '{"admin_password":"keep-me"}')
        self.assertEqual(os.listdir(rec_dir), ['203.0.113.10__2222.json'])

        # 2) empty MERGED (e.g. osascript fails) keeps existing record untouched
        os.unlink(os.path.join(stubs, 'mv'))
        with open(os.path.join(stubs, 'osascript'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\nexit 1\n')
        os.chmod(os.path.join(stubs, 'osascript'), 0o755)
        b64 = base64.b64encode(b'{"auto":{"panel":"https://203.0.113.10:42222/p/"}}').decode()
        script2 = (
            'set -u\n'
            'export PATH="%s:$PATH"\n'
            '%s\n'
            'HOST=203.0.113.10; LUSER=root; PORT=2222; REC_DIR="%s"; B64="%s"\n'
            '%s\n'
        ) % (_posix(stubs), fn, _posix(rec_dir), b64, save_block)
        p = subprocess.run([TEST_BASH, '-c', script2], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(existing, encoding='utf-8') as f:
            self.assertEqual(f.read(), '{"admin_password":"keep-me"}')

        # 3) non-empty MERGED writes atomically via write_atomic to <host>__<port>.json and preserves <host>.json
        p22 = os.path.join(rec_dir, '203.0.113.10.json')
        with open(p22, 'w', encoding='utf-8') as f:
            f.write('{"admin_password":"pw-22"}')
        with open(os.path.join(stubs, 'osascript'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\nprintf \'{"host":"203.0.113.10","ssh_port":2222,"admin_password":"pw-2222"}\\n\'\n')
        os.chmod(os.path.join(stubs, 'osascript'), 0o755)
        p = subprocess.run([TEST_BASH, '-c', script2], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(existing, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['admin_password'], 'pw-2222')
        with open(p22, encoding='utf-8') as f:
            self.assertEqual(f.read(), '{"admin_password":"pw-22"}')


if __name__ == '__main__':
    unittest.main()
