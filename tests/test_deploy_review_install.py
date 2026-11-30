"""Install-script review: problems a beginner hits when the first deploy or a later upgrade does not go
the happy way. Each test runs the real install.sh functions in bash with stub commands."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class InstallReviewBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stubs = os.path.join(self.tmp, 'stubs')
        os.makedirs(self.stubs)
        self.stub('python3', 'exec "%s" "$@"\n' % _posix(sys.executable))

    def stub(self, name, body):
        p = os.path.join(self.stubs, name)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\n' + body)
        os.chmod(p, 0o755)

    def bash(self, script, timeout=60, **env):
        full = 'source "$INSTALL"\nset -euo pipefail\nexport PATH="$STUBS:$PATH"\n' + script
        e = dict(os.environ, STUBS=_posix(self.stubs), INSTALL=_posix(INSTALL_SH), TMPD=_posix(self.tmp), **env)
        return subprocess.run([TEST_BASH, '-c', full], env=e, capture_output=True, text=True, timeout=timeout)

    def write(self, rel, text):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        return p


class TooOldSystem(InstallReviewBase):
    """CentOS 7 / Ubuntu 18.04 / Debian 10: stop at once with what to do, not later with a package or Python error."""

    def check(self, os_release):
        self.write('os-release', os_release)
        return self.bash('OS_RELEASE="$TMPD/os-release"\nos_supported\necho FINE\n')

    def test_old_releases_stop_with_advice(self):
        for text in ('ID=centos\nVERSION_ID="7"\n', 'ID=ubuntu\nVERSION_ID="18.04"\n', 'ID=debian\nVERSION_ID="10"\n',
                     'ID="rhel"\nVERSION_ID="7.9"\n'):
            with self.subTest(text):
                r = self.check(text)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn('太旧', r.stderr)
                self.assertIn('Debian 12', r.stderr)
                self.assertNotIn('FINE', r.stdout)

    def test_supported_and_unknown_releases_go_on(self):
        for text in ('ID=debian\nVERSION_ID="12"\n', 'ID=debian\nVERSION_ID="11"\n', 'ID=ubuntu\nVERSION_ID="20.04"\n',
                     'ID=ubuntu\nVERSION_ID="24.04"\n', 'ID="rocky"\nVERSION_ID="9.4"\n', 'ID=almalinux\nVERSION_ID="8.10"\n',
                     'ID=arch\n', 'ID=fedora\nVERSION_ID=41\n', 'ID=opensuse-leap\nVERSION_ID="15.6"\n'):
            with self.subTest(text):
                r = self.check(text)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('FINE', r.stdout)

    def test_no_os_release(self):
        r = self.bash('OS_RELEASE="$TMPD/missing"\nos_supported\necho FINE\n')
        self.assertIn('FINE', r.stdout)


class InterruptedPackageInstall(InstallReviewBase):
    """A deploy cut off during apt leaves dpkg 'interrupted'; the next run must finish it before installing."""

    def test_dpkg_configure_runs_before_apt_install(self):
        log = _posix(os.path.join(self.tmp, 'calls'))
        self.stub('apt-get', 'echo "apt-get $*" >> "%s"\nexit 0\n' % log)
        self.stub('dpkg', 'echo "dpkg $*" >> "%s"\nexit 0\n' % log)
        r = self.bash('command() { if [ "$1" = -v ] && [ "$2" = dnf -o "$2" = yum -o "$2" = zypper -o "$2" = pacman ]; '
                      'then return 1; fi; builtin command "$@"; }\npick_python() { PY=python3; }\ninstall_packages\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.tmp, 'calls')) as f:
            calls = f.read().splitlines()
        self.assertTrue(calls[0].startswith('dpkg ') and '--configure -a' in calls[0], calls)
        self.assertTrue(any(c.startswith('apt-get') and ' install ' in c for c in calls[1:]), calls)

    def test_a_failing_dpkg_does_not_stop_the_install(self):
        self.stub('apt-get', 'exit 0\n')
        self.stub('dpkg', 'exit 2\n')
        r = self.bash('command() { if [ "$1" = -v ] && [ "$2" = dnf -o "$2" = yum -o "$2" = zypper -o "$2" = pacman ]; '
                      'then return 1; fi; builtin command "$@"; }\npick_python() { PY=python3; }\ninstall_packages\necho DONE\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('DONE', r.stdout)


class NoQuietDowngrade(InstallReviewBase):
    """An old copy of a deploy tool uploads old code: it must not replace a newer install (cores included,
    so the check runs before anything is downloaded or changed)."""

    def setUp(self):
        super().setUp()
        self.write('lib/app/vps2vpn/__init__.py', "VERSION = '0.2.53'\n")

    def tarball(self, version, extra=None):
        src = os.path.join(self.tmp, 'src-' + version)
        self.write('src-%s/vps2vpn/__init__.py' % version, "VERSION = '%s'\n" % version)
        for name, data in (extra or {}).items():
            with open(os.path.join(src, 'vps2vpn', name), 'wb') as f:
                f.write(data)
        out = os.path.join(self.tmp, 'v-%s.tgz' % version)
        subprocess.run(['tar', '-czf', out, '-C', src, 'vps2vpn'], check=True)
        return out

    def stage(self, version, extra=None, **env):
        tgz = self.tarball(version, extra)
        return self.bash('LIB="$TMPD/lib"\nPY=python3\nstage_app\necho "STAGED=$STAGED"\n', V2V_SRC=_posix(tgz), **env)

    def test_older_upload_is_refused_before_any_change(self):
        r = self.stage('0.2.40')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('newer than the 0.2.40', r.stderr)
        self.assertIn('最新的部署工具', r.stderr)
        with open(os.path.join(self.tmp, 'lib/app/vps2vpn/__init__.py')) as f:
            self.assertIn('0.2.53', f.read())

    def test_same_or_newer_upload_goes_on(self):
        for v in ('0.2.53', '0.2.54', '0.3.0'):
            with self.subTest(v):
                r = self.stage(v)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('STAGED=', r.stdout)

    def test_downgrade_on_purpose(self):
        r = self.stage('0.2.40', V2V_ALLOW_DOWNGRADE='1')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fresh_server(self):
        shutil.rmtree(os.path.join(self.tmp, 'lib'))
        r = self.stage('0.2.40')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_mac_appledouble_files_do_not_break_the_compile(self):
        # what macOS tar adds for a file with Finder metadata (quarantine flag after unzipping a download)
        apple = b'\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        ' + b'\x00' * 64
        r = self.stage('0.2.53', {'._web.py': apple, '._ok.py': apple})
        self.assertEqual(r.returncode, 0, r.stderr)
        staged = r.stdout.split('STAGED=')[1].strip()
        self.assertFalse(os.path.exists(os.path.join(staged, 'vps2vpn', '._web.py')))

    def test_order_in_do_install(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            sh = f.read()
        line = next(x for x in sh.splitlines() if 'install_packages; prepare_system' in x)
        self.assertLess(line.index('stage_app'), line.index('install_cores'))
        self.assertLess(line.index('install_cores'), line.index('install_app'))


class PanelReallyUp(InstallReviewBase):
    """After an upgrade the panel must stay up and answer on its port, not merely be running one second later."""

    def listener(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(('127.0.0.1', 0))
        s.listen(5)
        self.addCleanup(s.close)
        stop = threading.Event()

        def accept():
            s.settimeout(0.2)
            while not stop.is_set():
                try:
                    c, _ = s.accept()
                    c.close()
                except OSError:
                    pass
        t = threading.Thread(target=accept, daemon=True)
        t.start()
        self.addCleanup(stop.set)
        return s.getsockname()[1]

    def up(self, systemctl, port, extra=''):
        self.stub('systemctl', systemctl)
        json = '{"url": "https://203.0.113.10:%d/p/"}' % port
        return self.bash("%ssleep() { :; }\nPY=python3\nif panel_up '%s'; then echo UP; else echo DOWN; fi\n"
                         % (extra, json))

    def test_running_and_listening(self):
        r = self.up('exit 0\n', self.listener())
        self.assertIn('UP', r.stdout, r.stderr)

    def test_crashes_after_a_few_seconds(self):
        count = _posix(os.path.join(self.tmp, 'n'))
        # active the first two times it is asked, then the service is in its restart loop
        r = self.up('n=$(cat "%s" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "%s"; [ $n -le 2 ]\n' % (count, count), 1)
        self.assertIn('DOWN', r.stdout, r.stderr)

    def test_running_but_never_listening(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()                      # a port nothing listens on
        # Windows TCP stack takes ~2 s per refused localhost connect, so cap retries on Windows
        extra = 'PANEL_UP_TRIES=2\n' if os.name == 'nt' else ''
        r = self.up('exit 0\n', port, extra=extra)
        self.assertIn('DOWN', r.stdout, r.stderr)

    def test_no_port_in_the_result_falls_back_to_running(self):
        self.stub('systemctl', 'exit 0\n')
        r = self.bash("sleep() { :; }\nPY=python3\nif panel_up '{}'; then echo UP; else echo DOWN; fi\n")
        self.assertIn('UP', r.stdout, r.stderr)


class SurvivesDroppedConnection(InstallReviewBase):
    """One-click deploy: when the ssh connection drops half way, the install carries on (into the log) instead of
    dying at its next line of output; the result line with the password never goes into the log."""

    SCRIPT = ('id() { echo 0; }\nINSTALL_LOG="$TMPD/install.log"\nkeep_going_if_cut_off\n'
              'for i in 1 2 3 4 5 6; do say "step $i"; /bin/sleep 0.2; done\n'
              'to_connection\nprintf "V2V_RESULT:c2VjcmV0\\n" || true\n: > "$TMPD/finished"\n')

    def test_carries_on_after_the_reader_is_gone(self):
        if subprocess.run(['tee', '--help'], capture_output=True, text=True).stdout.find('--output-error') < 0:
            self.skipTest('this tee has no --output-error (not GNU coreutils)')
        e = dict(os.environ, STUBS=_posix(self.stubs), INSTALL=_posix(INSTALL_SH), TMPD=_posix(self.tmp), V2V_AUTO='1')
        full = 'source "$INSTALL"\nset -euo pipefail\n' + self.SCRIPT
        # the reader (ssh) takes the first line, then goes away
        p = subprocess.Popen([TEST_BASH, '-c', full], env=e, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        first = p.stdout.readline()
        p.stdout.close()
        p.wait(timeout=60)
        self.assertIn(b'step 1', first)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'finished')), 'the install was killed half way')
        with open(os.path.join(self.tmp, 'install.log')) as f:
            log = f.read()
        self.assertIn('step 6', log)
        self.assertNotIn('V2V_RESULT', log)
        if os.name != 'nt':
            self.assertEqual(os.stat(os.path.join(self.tmp, 'install.log')).st_mode & 0o077, 0)

    def test_connected_reader_gets_everything(self):
        if subprocess.run(['tee', '--help'], capture_output=True, text=True).stdout.find('--output-error') < 0:
            self.skipTest('this tee has no --output-error (not GNU coreutils)')
        r = self.bash(self.SCRIPT, V2V_AUTO='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('step 6', r.stdout)
        self.assertIn('V2V_RESULT:c2VjcmV0', r.stdout)
        self.assertLess(r.stdout.index('step 6'), r.stdout.index('V2V_RESULT'))

    def test_not_in_manual_installs(self):
        r = self.bash(self.SCRIPT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'install.log')))


if __name__ == '__main__':
    unittest.main()
