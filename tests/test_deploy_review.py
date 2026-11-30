"""Install / deploy review: host iptables REJECT handling and uninstall cleanup.
    python -m unittest tests.test_deploy_review -v"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix
from vps2vpn import paths, system

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SETTINGS = {'panel_port': 47995, 'reality_enabled': True, 'reality_port': 443, 'hy2_enabled': True,
            'hy2_port': 443, 'hy2_hop': True, 'hy2_hop_range': '20000-40000', 'tuic_enabled': True, 'tuic_port': 8443}

# what Oracle Cloud's Ubuntu images load from /etc/iptables/rules.v4, plus one rule a previous run added
ORACLE = '''-P INPUT ACCEPT
-A INPUT -p tcp -m tcp --dport 8080 -m comment --comment vps2vpn -j ACCEPT
-A INPUT -m state --state RELATED,ESTABLISHED -j ACCEPT
-A INPUT -p icmp -j ACCEPT
-A INPUT -i lo -j ACCEPT
-A INPUT -p tcp -m state --state NEW -m tcp --dport 22 -j ACCEPT
-A INPUT -j REJECT --reject-with icmp-host-prohibited
'''
OPEN = '''-P INPUT ACCEPT
-A INPUT -p tcp -m tcp --dport 22 -j ACCEPT
'''


class FakeHost:
    """Stands in for system.run: records commands, answers `-S INPUT` per tool."""

    def __init__(self, listing, ufw='Status: inactive', firewalld='not running', fail=False):
        self.listing, self.ufw, self.firewalld, self.fail, self.calls = listing, ufw, firewalld, fail, []

    def __call__(self, cmd, check=False, timeout=60):
        self.calls.append(cmd)
        if self.fail:
            return subprocess.CompletedProcess(cmd, 1, '', 'iptables: not permitted')
        out = ''
        if cmd[:2] == ['ufw', 'status']:
            out = self.ufw
        elif cmd[:2] == ['firewall-cmd', '--state']:
            out = self.firewalld
        elif cmd[0] in self.listing and '-S' in cmd:
            out = self.listing[cmd[0]]
        return subprocess.CompletedProcess(cmd, 0, out, '')


class FirewallIptables(unittest.TestCase):
    """Oracle Cloud's Ubuntu images end INPUT with a REJECT and use neither ufw nor firewalld: our ports
    stayed closed even after the cloud security list was opened."""

    def go(self, host, which=lambda n: '/usr/sbin/' + n, startup=False):
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', host), \
                mock.patch.object(system.shutil, 'which', side_effect=which):
            return system.open_firewall(SETTINGS, startup=startup)

    def test_reject_gets_our_ports_in_front_and_old_rules_removed_first(self):
        host = FakeHost({'iptables': ORACLE, 'ip6tables': ORACLE})
        done = self.go(host)
        v4 = [c for c in host.calls if c[0] == 'iptables']
        self.assertEqual(v4[0], ['iptables', '-w', '5', '-S', 'INPUT'])
        self.assertEqual(v4[1], ['iptables', '-w', '5', '-D', 'INPUT', '-p', 'tcp', '-m', 'tcp', '--dport', '8080',
                                 '-m', 'comment', '--comment', 'vps2vpn', '-j', 'ACCEPT'])
        inserts = [c for c in v4 if '-I' in c]
        self.assertEqual(len(inserts), len(system.needed_ports(SETTINGS)))
        for c in inserts:
            self.assertEqual(c[3:5], ['-I', 'INPUT'])
            self.assertEqual(c[5], '1')                                   # in front of the REJECT
            self.assertEqual(c[-6:], ['-m', 'comment', '--comment', 'vps2vpn', '-j', 'ACCEPT'])
        self.assertIn(['iptables', '-w', '5', '-I', 'INPUT', '1', '-p', 'udp', '-m', 'udp', '--dport', '20000:40000',
                       '-m', 'comment', '--comment', 'vps2vpn', '-j', 'ACCEPT'], inserts)
        self.assertTrue(any(c[0] == 'ip6tables' and '-I' in c for c in host.calls))
        self.assertIn('iptables 47995/tcp', done)
        # nothing else of theirs is touched
        self.assertFalse([c for c in host.calls if c[0].endswith('tables') and ('-F' in c or '-P' in c or '-X' in c)])

    def test_policy_drop_counts_as_blocking(self):
        host = FakeHost({'iptables': '-P INPUT DROP\n-A INPUT -p tcp -m tcp --dport 22 -j ACCEPT\n'})
        self.go(host, which=lambda n: '/usr/sbin/iptables' if n == 'iptables' else None)
        self.assertTrue([c for c in host.calls if '-I' in c])

    def test_open_chain_is_left_alone(self):
        host = FakeHost({'iptables': OPEN, 'ip6tables': OPEN})
        self.assertEqual(self.go(host), [])
        self.assertFalse([c for c in host.calls if '-I' in c or '-D' in c])

    def test_only_our_old_rules_and_nothing_blocking_removes_ours(self):
        # the REJECT was taken away since: our leftovers go, nothing new is added
        host = FakeHost({'iptables': OPEN + ORACLE.splitlines()[1] + '\n'})
        self.go(host, which=lambda n: '/usr/sbin/iptables' if n == 'iptables' else None)
        self.assertEqual(len([c for c in host.calls if '-D' in c]), 1)
        self.assertFalse([c for c in host.calls if '-I' in c])

    def test_quoted_comment_is_still_ours(self):
        listing = ORACLE.replace('--comment vps2vpn', '--comment "vps2vpn"')
        self.assertEqual(len(system._iptables_ours(listing)), 1)

    def test_ufw_active_skips_iptables(self):
        host = FakeHost({'iptables': ORACLE}, ufw='Status: active')
        done = self.go(host)
        self.assertFalse([c for c in host.calls if c[0] in ('iptables', 'ip6tables')])
        self.assertTrue(done and all(d.startswith('ufw ') for d in done))

    def test_firewalld_running_skips_iptables(self):
        host = FakeHost({'iptables': ORACLE}, firewalld='running')
        self.go(host, which=lambda n: None if n == 'ufw' else '/usr/bin/' + n)
        self.assertFalse([c for c in host.calls if c[0] in ('iptables', 'ip6tables')])

    def test_startup_only_redoes_iptables(self):
        host = FakeHost({'iptables': ORACLE}, ufw='Status: active')
        self.assertEqual(self.go(host, startup=True), [])
        self.assertFalse([c for c in host.calls if c[:2] == ['ufw', 'allow']])
        host = FakeHost({'iptables': ORACLE}, firewalld='running')
        self.go(host, which=lambda n: None if n == 'ufw' else '/usr/bin/' + n, startup=True)
        self.assertFalse([c for c in host.calls if c[0] == 'firewall-cmd' and c[1] != '--state'])

    def test_failing_commands_never_raise(self):
        self.assertEqual(self.go(FakeHost({}, fail=True)), [])

        def boom(cmd, check=False, timeout=60):
            raise subprocess.TimeoutExpired(cmd, timeout)
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', boom), \
                mock.patch.object(system.shutil, 'which', return_value='/usr/sbin/x'):
            self.assertEqual(system.open_firewall(SETTINGS), [])

    def test_no_iptables_installed(self):
        host = FakeHost({})
        self.assertEqual(self.go(host, which=lambda n: None), [])

    def test_panel_puts_the_rules_back_at_start(self):
        with open(os.path.join(ROOT, 'vps2vpn', 'web.py'), encoding='utf-8') as f:
            body = f.read()
        serve = body[body.index('def serve('):]
        self.assertIn('system.open_firewall(s, startup=True)', serve[:serve.index('httpd = Server(')])


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class FirewallUninstall(unittest.TestCase):
    """uninstall takes our tagged iptables rules out and leaves every other rule; failures never stop it."""

    def run_fn(self, stub):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        stubs = os.path.join(tmp, 'stubs')
        os.makedirs(stubs)
        for name in ('iptables', 'ip6tables'):
            with open(os.path.join(stubs, name), 'w', encoding='utf-8', newline='\n') as f:
                f.write(stub)
            os.chmod(os.path.join(stubs, name), 0o755)
        env = dict(os.environ, FIX=_posix(tmp), STUBS=_posix(stubs), INSTALL=_posix(INSTALL_SH))
        script = ('export PATH="$STUBS:$PATH"\nsource "$INSTALL"\nset -euo pipefail\n: > "$FIX/calls"\n'
                  'clear_firewall_rules\necho after >> "$FIX/calls"\n')
        out = subprocess.run([TEST_BASH, '-c', script], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        with open(os.path.join(tmp, 'calls'), encoding='utf-8') as f:
            return f.read().splitlines()

    def test_removes_only_ours(self):
        listing = ORACLE + '-A INPUT -p udp -m udp --dport 20000:40000 -m comment --comment "vps2vpn" -j ACCEPT\n'
        stub = '#!/bin/sh\necho "$(basename "$0") $*" >> "$FIX/calls"\n' \
               'if [ "$3" = "-S" ]; then cat <<\'EOF\'\n' + listing + 'EOF\nfi\n'
        calls = self.run_fn(stub)
        deletes = [c for c in calls if ' -D ' in c]
        self.assertIn('iptables -w 5 -D INPUT -p tcp -m tcp --dport 8080 -m comment --comment vps2vpn -j ACCEPT', deletes)
        self.assertIn('iptables -w 5 -D INPUT -p udp -m udp --dport 20000:40000 -m comment --comment vps2vpn -j ACCEPT',
                      deletes)
        self.assertEqual(len(deletes), 4)                     # two of ours, for iptables and ip6tables
        self.assertFalse([c for c in deletes if 'REJECT' in c or 'dport 22 ' in c])
        self.assertEqual(calls[-1], 'after')

    def test_failing_iptables_does_not_stop_the_uninstall(self):
        calls = self.run_fn('#!/bin/sh\necho "$(basename "$0") $*" >> "$FIX/calls"\nexit 1\n')
        self.assertEqual(calls[-1], 'after')

    def test_uninstall_calls_it_after_stopping_the_panel(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            body = f.read()
        un = body[body.index('do_uninstall() {'):]
        self.assertTrue(un.index('systemctl disable --now vps2vpn') < un.index('clear_firewall_rules') < un.index('rm -rf "$LIB"'))


if __name__ == '__main__':
    unittest.main()
