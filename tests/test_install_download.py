"""install.sh downloads survive a reset connection (CI flake, 2026-12-07).

An install-distros run failed because GitHub's CDN reset one core download ("curl: (56) Recv failure:
Connection reset by peer"). curl --retry does not retry that, so the installer gave up and told the user
GitHub could not be reached. download() now tries twice more after a pause; an HTTP error such as a
missing release asset (curl exit 22) is an answer and returns at once.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class Download(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stubs = os.path.join(self.tmp, 'stubs')
        os.makedirs(self.stubs)

    def curl(self, *codes):
        """A curl that exits with codes[n] on its n-th call (0 writes the file), and logs each call."""
        body = ('n=$(( $(cat "$T/calls" 2>/dev/null || echo 0) + 1 )); echo $n > "$T/calls"\n'
                'out=""; while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
                'case $n in\n%s\nesac\n' % '\n'.join(
                    '  %d) %s ;;' % (i + 1, 'echo data > "$out"; exit 0' if c == 0 else 'exit %d' % c)
                    for i, c in enumerate(codes)))
        with open(os.path.join(self.stubs, 'curl'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/bash\n' + body + 'exit 99\n')
        os.chmod(os.path.join(self.stubs, 'curl'), 0o755)

    def run_bash(self, script, ipv4=True):
        route = os.path.join(self.tmp, 'route')
        with open(route, 'w') as f:
            f.write('Iface\tDestination\tGateway\n' + ('eth0\t00000000\t0101A8C0\n' if ipv4 else ''))
        env = dict(os.environ, STUBS=_posix(self.stubs), INSTALL=_posix(INSTALL_SH), T=_posix(self.tmp))
        p = subprocess.run([TEST_BASH, '-c', 'export PATH="$STUBS:$PATH"\nsource "$INSTALL"\nset -euo pipefail\n'
                            'ROUTE4="$T/route"; sleep() { echo "slept $1" >> "$T/slept"; }\n' + script],
                           env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
        calls = 0
        if os.path.exists(os.path.join(self.tmp, 'calls')):
            with open(os.path.join(self.tmp, 'calls')) as f:
                calls = int(f.read())
        return p.returncode, calls, p.stdout + p.stderr

    def test_a_reset_connection_is_tried_again(self):
        self.curl(56, 0)
        rc, calls, out = self.run_bash('fetch https://github.com/x/y "$T/got"; cat "$T/got"; cat "$T/slept"')
        self.assertEqual((rc, calls), (0, 2), out)
        self.assertIn('data', out)
        self.assertIn('slept 5', out)

    def test_three_failures_still_say_github_is_unreachable(self):
        self.curl(56, 7, 56)
        rc, calls, out = self.run_bash('fetch https://github.com/x/y "$T/got"')
        self.assertEqual((rc != 0, calls), (True, 3), out)
        self.assertIn('download failed', out)

    def test_a_missing_file_is_not_asked_for_again(self):
        self.curl(22)
        rc, calls, out = self.run_bash('if try_fetch https://github.com/x/y "$T/got"; then echo GOT; else echo NONE; fi')
        self.assertEqual((rc, calls), (0, 1), out)
        self.assertIn('NONE', out)

    def test_an_ipv6_only_server_gets_its_advice_at_once(self):
        self.curl(7, 0)
        rc, calls, out = self.run_bash('fetch https://github.com/x/y "$T/got"', ipv4=False)
        self.assertEqual((rc != 0, calls), (True, 1), out)
        self.assertIn('no IPv4', out)


if __name__ == '__main__':
    unittest.main()
