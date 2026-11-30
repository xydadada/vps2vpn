"""Deployer review: what the three deployers upload, run remotely, and say when something goes wrong.

- macOS tar packs "._name" metadata files (AppleDouble) next to files with extended attributes; skipped/excluded.
- install.sh with CRLF line ends (Git core.autocrlf) has CR stripped before running.
- Minimal RHEL images lacking tar install it via dnf/yum before unpacking.
- A failed install names the installer's own error, not only "see the log".
- No saved admin password: say how to set a new one.
- A bad V2V_INSTALL_DEADLINE falls back to the default in deploy.py.
    python -m unittest tests.test_deploy_review_dep -v"""
import base64
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

from tests.test_deploy import ROOT_DIR, TEST_BASH, _posix, deploy

APPLEDOUBLE = b'\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        ' + b'\x00' * 64     # what a Mac's tar writes as ._name


def _read(*parts, enc='utf-8'):
    with open(os.path.join(ROOT_DIR, *parts), encoding=enc) as f:
        return f.read()


def _mac_fn(name):
    return re.search(r'(?ms)^%s\(\) \{.*?^\}$' % name, _read('deploy-mac.command')).group(0)


FAILED_LOG = [
    '==> installing system packages / 正在安装系统软件包',
    '\x1b[31merror:\x1b[0m download failed: https://github.com/x',
    '  This server has no IPv4, and GitHub cannot be reached over IPv6 alone.',
    '  then run the installer again.',
    'Connection to 203.0.113.10 closed.',
]


class NoMacMetadataUploaded(unittest.TestCase):
    def test_python_deployer_skips_appledouble(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copy(os.path.join(ROOT_DIR, 'install.sh'), tmp)
        shutil.copytree(os.path.join(ROOT_DIR, 'vps2vpn'), os.path.join(tmp, 'vps2vpn'),
                        ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('._web.py', 'static/._app.js'):
            with open(os.path.join(tmp, 'vps2vpn', name), 'wb') as f:
                f.write(APPLEDOUBLE)
        # what the server does with such a file: the compile step fails, so the install stops
        bad = subprocess.run([sys.executable, '-m', 'compileall', '-q', os.path.join(tmp, 'vps2vpn')],
                             capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        old = deploy.REPO
        deploy.REPO = tmp
        try:
            data = deploy.package()
        finally:
            deploy.REPO = old
        names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
        self.assertIn('vps2vpn/web.py', names)
        self.assertIn('install.sh', names)
        self.assertFalse([n for n in names if os.path.basename(n).startswith('._')], names)
        self.assertFalse([n for n in names if n.endswith('.pyc')], names)

    def test_mac_and_windows_deployers_exclude_it(self):
        mac = _read('deploy-mac.command')
        self.assertRegex(mac, r"COPYFILE_DISABLE=1 tar -czf [^\n]*--exclude='\._\*'")
        self.assertIn("--exclude=._*", _read('deploy', 'deploy.ps1', enc='utf-8-sig'))

    @unittest.skipUnless(TEST_BASH and shutil.which('tar'), 'needs bash and tar')
    def test_mac_tar_line_drops_appledouble(self):
        line = re.search(r'(?m)^COPYFILE_DISABLE=1 tar -czf .*$', _read('deploy-mac.command')).group(0)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, 'vps2vpn'))
        for name, data in (('install.sh', b'#!/bin/bash\n'), ('vps2vpn/web.py', b'x = 1\n'), ('vps2vpn/._web.py', APPLEDOUBLE),
                           ('._install.sh', APPLEDOUBLE)):
            with open(os.path.join(tmp, name), 'wb') as f:
                f.write(data)
        os.makedirs(os.path.join(tmp, 'work'))
        p = subprocess.run([TEST_BASH, '-c', 'WORK=work; ' + line.replace(' || exit 1', '')], cwd=tmp,
                           capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        names = tarfile.open(os.path.join(tmp, 'work', 'v.tgz')).getnames()
        self.assertEqual(sorted(n.lstrip('./') for n in names if not n.endswith('vps2vpn')), ['install.sh', 'vps2vpn/web.py'])


class CrlfAndMissingTar(unittest.TestCase):
    def remotes(self):
        mac = _read('deploy-mac.command')
        ps = _read('deploy', 'deploy.ps1', enc='utf-8-sig')
        return deploy.remote_install_cmd('root'), deploy.remote_install_cmd('ubuntu'), mac, ps

    def test_all_three_strip_cr_and_install_missing_tar(self):
        py_root, py_user, mac, ps = self.remotes()
        self.assertIn('''tr -d '\\r' < "$T/install.sh" > "$T/i.sh"; V2V_AUTO=1 V2V_SRC="$T/v.tgz" bash "$T/i.sh" install''', py_root)
        self.assertIn('''tr -d '\\r' < "$T/install.sh" > "$T/i.sh"; sudo -n env V2V_AUTO=1 V2V_SRC="$T/v.tgz" bash "$T/i.sh" install''', py_user)
        self.assertIn('dnf install -y -q tar', py_root)
        self.assertIn('sudo -n dnf install -y -q tar', py_user)
        self.assertIn('yum install -y -q tar', py_root)
        self.assertIn('''tr -d '\\''\\r'\\'' < "$T/install.sh" > "$T/i.sh"; '"$RUNAS"'V2V_AUTO=1 V2V_SRC="$T/v.tgz" bash "$T/i.sh" install''', mac)
        self.assertIn('dnf install -y -q tar', mac)
        self.assertIn('yum install -y -q tar', mac)
        self.assertIn('''tr -d ''\\r'' < "$T/install.sh" > "$T/i.sh"; ' + $runAs + 'V2V_AUTO=1 V2V_SRC="$T/v.tgz" bash "$T/i.sh" install''', ps)
        self.assertIn('dnf install -y -q tar', ps)
        self.assertIn('yum install -y -q tar', ps)
        self.assertNotIn('bash "$T/install.sh"', py_root + py_user + mac + ps)

    @unittest.skipUnless(TEST_BASH and shutil.which('tar') and shutil.which('base64'),
                         'needs bash, tar and base64')
    def test_remote_command_runs_a_crlf_installer(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as tar:
            script = b'#!/usr/bin/env bash\r\nset -euo pipefail\r\necho "ran $1 with $V2V_AUTO"\r\n'
            info = tarfile.TarInfo('install.sh')
            info.size = len(script)
            tar.addfile(info, io.BytesIO(script))
        payload = base64.b64encode(buf.getvalue()) + b'\n'
        cmd = deploy.remote_install_cmd('root')
        env = dict(os.environ, TMPDIR=_posix(tmp))
        p = subprocess.run([TEST_BASH, '-c', cmd], input=payload, capture_output=True, timeout=60, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.decode().strip(), 'ran install with 1')
        # verify the copied script really has no CR left (Windows Git Bash ignores CR natively, Linux bash fails)
        check_cmd = cmd.replace('bash "$T/i.sh" install', 'grep -q $\'\\r\' "$T/i.sh" && exit 99 || exit 0')
        p = subprocess.run([TEST_BASH, '-c', check_cmd], input=payload, capture_output=True, timeout=60, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        if os.name != 'nt':
            old = cmd.replace('bash "$T/i.sh"', 'bash "$T/install.sh"')
            p = subprocess.run([TEST_BASH, '-c', old], input=payload, capture_output=True, timeout=60, env=env)
            self.assertNotEqual(p.returncode, 0)

    @unittest.skipUnless(TEST_BASH and shutil.which('base64'), 'needs bash and base64')
    def test_remote_command_installs_missing_tar_via_dnf(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        stubs = os.path.join(tmp, 'stubs')
        os.makedirs(stubs)
        log = _posix(os.path.join(tmp, 'calls'))
        has_tar = _posix(os.path.join(tmp, 'has-tar'))
        with open(os.path.join(stubs, 'dnf'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\necho "dnf $*" >> "%s"\n: > "%s"\n' % (log, has_tar))
        os.chmod(os.path.join(stubs, 'dnf'), 0o755)
        with open(os.path.join(stubs, 'tar'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\necho "tar $*" >> "%s"\nprintf "#!/bin/sh\\necho RAN\\n" > "$4/install.sh"\n' % log)
        os.chmod(os.path.join(stubs, 'tar'), 0o755)
        cmd = deploy.remote_install_cmd('root')
        prefix = ('export PATH="%s:$PATH"\n'
                  'command() { if [ "$1" = -v ] && [ "$2" = tar ]; then [ -f "%s" ]; return $?; fi; '
                  'builtin command "$@"; }\n') % (_posix(stubs), has_tar)
        p = subprocess.run([TEST_BASH, '-c', prefix + cmd], input=b'e30K\n', capture_output=True,
                           timeout=60, env=dict(os.environ, TMPDIR=_posix(tmp)))
        out = p.stdout.decode('utf-8', 'replace')
        err = p.stderr.decode('utf-8', 'replace')
        self.assertEqual(p.returncode, 0, out + err)
        self.assertIn('RAN', out)
        with open(os.path.join(tmp, 'calls')) as f:
            calls = f.read().splitlines()
        self.assertEqual(calls[0], 'dnf install -y -q tar')
        self.assertTrue(calls[1].startswith('tar -xzf '), calls)


class SaysWhatFailed(unittest.TestCase):
    def test_python_deployer(self):
        self.assertEqual(deploy.installer_error(FAILED_LOG),
                         'download failed: https://github.com/x\nThis server has no IPv4, and GitHub cannot be reached '
                         'over IPv6 alone.\nthen run the installer again.')
        self.assertEqual(deploy.installer_error(['==> ok', 'Connection closed']), '')
        # the last error wins
        self.assertEqual(deploy.installer_error(['error: one', '  more', 'x', 'error: two']), 'two')
        msg = deploy.install_failed_msg(FAILED_LOG)
        self.assertTrue(msg.startswith('安装没有完成：download failed'), msg)
        self.assertIn('详情见上面的日志', msg)
        self.assertIn('/var/log/vps2vpn-install.log', msg)
        self.assertNotIn('最新的部署工具', msg)
        newer = deploy.install_failed_msg(['error: the installed version 0.2.60 is newer than the uploaded code (0.2.53)'])
        self.assertIn('请下载最新的部署工具再运行', newer)
        self.assertTrue(deploy.install_failed_msg([]).startswith('安装过程出错了'))

    def test_failed_job_shows_it(self):
        """run_job end to end with a fake ssh: the error on the page names the installer's error."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        py_ssh = os.path.join(tmp, 'fake_ssh.py')
        with open(py_ssh, 'w', encoding='utf-8', newline='\n') as f:
            f.write('import sys\ncmd = " ".join(sys.argv[1:])\n'
                    'if "echo connected" in cmd:\n'
                    '    print("connected\\nLinux x86_64\\n0"); sys.exit(0)\n'
                    'sys.stdin.read()\nprint("==> installing", flush=True)\n'
                    'sys.stderr.write("\\033[31merror:\\033[0m could not install the system packages\\n'
                    '  E: dpkg was interrupted\\n")\n'
                    'sys.exit(1)\n')
        fake = os.path.join(tmp, 'ssh.cmd' if os.name == 'nt' else 'ssh')
        with open(fake, 'w', encoding='utf-8', newline='\r\n' if os.name == 'nt' else '\n') as f:
            if os.name == 'nt':
                f.write('@"%s" "%s" %%*\n' % (sys.executable, py_ssh))
            else:
                f.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, py_ssh))
        os.chmod(fake, 0o755)
        keyfile = os.path.join(tmp, 'k')
        job = {'state': 'running', 'log': [], 'host': '203.0.113.10', 'user': 'root', 'port': 22, 'main': '',
               'key': keyfile}
        open(keyfile, 'w').close()
        with mock.patch.object(deploy, 'ssh_program', return_value=fake), \
                mock.patch.object(deploy, 'restrict', lambda path: None), \
                mock.patch.object(deploy, 'RECORDS', os.path.join(tmp, 'rec')):
            deploy.run_job(job)
        self.assertEqual(job['state'], 'error')
        self.assertTrue(job['error'].startswith('安装没有完成：could not install the system packages\nE: dpkg was interrupted'),
                        job['error'])

    @unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
    def test_mac_deployer(self):
        p = subprocess.run([TEST_BASH, '-c', _mac_fn('installer_error') + '\ninstaller_error'],
                           input=('\n'.join(FAILED_LOG) + '\n').encode(), capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.decode().splitlines(), [
            'download failed: https://github.com/x', 'This server has no IPv4, and GitHub cannot be reached over IPv6 alone.',
            'then run the installer again.'])
        body = _read('deploy-mac.command')
        self.assertIn('WHY=$(installer_error < "$WORK/log")', body)
        self.assertLess(body.index('WHY=$(installer_error'), body.index('rm -f "$WORK/log"\nif [ "$rc" -ne 0 ]'))
        self.assertIn('*"newer than the"*', body)

    def test_windows_deployer(self):
        ps = _read('deploy', 'deploy.ps1', enc='utf-8-sig')
        self.assertIn('function Get-InstallerError', ps)
        self.assertIn('Finish $false (Get-InstallFailedMsg $j.Text)', ps)
        self.assertIn("'newer than the'", ps)
        self.assertNotIn("Finish $false '安装过程出错了", ps)
        with open(os.path.join(ROOT_DIR, 'deploy', 'deploy.ps1'), 'rb') as f:
            self.assertEqual(f.read(3), b'\xef\xbb\xbf')


class NoSavedPassword(unittest.TestCase):
    HINT = '这台电脑上没有保存这台服务器的面板密码。忘了的话，登录服务器运行  sudo vps2vpn reset-password  设一个新密码。'

    def test_all_three_say_how_to_reset_it(self):
        self.assertIn(self.HINT, deploy.PAGE)
        self.assertIn('if(!pw)box.append', deploy.PAGE)
        self.assertIn(self.HINT, _read('deploy', 'deploy.ps1', enc='utf-8-sig'))
        mac = _read('deploy-mac.command')
        self.assertIn(self.HINT, mac.split('用户名和密码：用你自己设置的那个。', 1)[1].split('fi', 1)[0])


class DeadlineSetting(unittest.TestCase):
    def test_bad_values_fall_back(self):
        for v in (None, '', 'abc', '0', '-5', '1.5', '9999999'):
            self.assertEqual(deploy._deadline(v), 1800, v)
        self.assertEqual(deploy._deadline(' 600 '), 600)

    def test_module_loads_with_a_bad_value(self):
        p = subprocess.run([sys.executable, '-c', 'import deploy; print(deploy.INSTALL_DEADLINE)'],
                           cwd=os.path.join(ROOT_DIR, 'deploy'), capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, V2V_INSTALL_DEADLINE='30m'))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), '1800')


if __name__ == '__main__':
    unittest.main()
