"""Install and runtime compatibility across VPS environments (2026-12-06 review):
python -m unittest tests.test_install_compat -v

C1  Unprivileged LXC without nesting (Proxmox), OpenVZ and other containers refuse the mount namespace systemd's
    sandboxing needs: every vps2vpn unit failed with 226/NAMESPACE and the install ended in "panel failed to
    start". The installer now tries a sandboxed throwaway service first and drops only those lines when the
    sandbox is what fails.
C2  systemctl present but systemd not running (a container or WSL started without it): the installer went on
    and failed half way at daemon-reload. It now stops first, in plain words.
C3  A firewall written for nftables itself (policy drop, or a final catch-all reject) kept every vps2vpn port
    closed: only ufw, firewalld and iptables were handled. Our tagged accept rules now go after the owner's own
    rules (banned addresses still win), are put back at every panel start, and the uninstaller removes them.
C4  Arch: "pacman -Sy <pkgs>" is a partial upgrade, which Arch does not support; -Syu.
"""
import json
import os
import subprocess
import unittest
from unittest import mock

from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix
from tests.test_deploy_review import SETTINGS
from tests.test_deploy_review_install import InstallReviewBase
from vps2vpn import paths, system


def _chain(fam, table, name, hook='input', policy='accept', typ='filter'):
    return {'chain': {'family': fam, 'table': table, 'name': name, 'handle': 1, 'type': typ, 'hook': hook,
                      'prio': 0, 'policy': policy}}


def _rule(fam, table, chain, handle, expr, comment=None):
    r = {'family': fam, 'table': table, 'chain': chain, 'handle': handle, 'expr': expr}
    if comment:
        r['comment'] = comment
    return {'rule': r}


BAN = [{'match': {'op': '==', 'left': {'payload': {'protocol': 'ip', 'field': 'saddr'}}, 'right': '192.0.2.9'}},
       {'drop': None}]
SSH = [{'match': {'op': '==', 'left': {'payload': {'protocol': 'tcp', 'field': 'dport'}}, 'right': 22}},
       {'accept': None}]
OURS = [{'match': {'op': '==', 'left': {'payload': {'protocol': 'tcp', 'field': 'dport'}}, 'right': 8080}},
        {'accept': None}]
CATCH_ALL = [{'counter': {'packets': 0, 'bytes': 0}}, {'reject': {'type': 'icmpx', 'expr': 'port-unreachable'}}]


class FakeNft:
    def __init__(self, items, json_ok=True, fail_add=False):
        self.ruleset = {'nftables': [{'metainfo': {'version': '1.0.9'}}] + items}
        self.json_ok, self.fail_add, self.calls = json_ok, fail_add, []

    def __call__(self, cmd, check=False, timeout=60):
        self.calls.append(cmd)
        if cmd[0] != 'nft':
            return subprocess.CompletedProcess(cmd, 1, '', 'not here')
        if cmd[1:] == ['-j', '-t', 'list', 'ruleset']:
            if not self.json_ok:
                return subprocess.CompletedProcess(cmd, 0, 'table inet filter {\n}\n', '')
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.ruleset), '')
        if cmd[1] in ('add', 'insert') and self.fail_add:
            return subprocess.CompletedProcess(cmd, 1, '', 'Operation not permitted')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    def changes(self):
        return [c[1:] for c in self.calls if c[0] == 'nft' and c[1] in ('add', 'insert', 'delete')]


def run_nft(fake, s=SETTINGS, startup=False):
    which = lambda n: '/usr/sbin/nft' if n == 'nft' else None          # no ufw, firewalld or iptables (as iptables-nft)
    with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', fake), \
            mock.patch.object(system.shutil, 'which', side_effect=which):
        failed = []
        return system.open_firewall(s, startup=startup, failed=failed), failed


class NftablesFirewall(unittest.TestCase):
    def test_policy_drop_chain_gets_our_ports_appended_after_the_owners_rules(self):
        fake = FakeNft([_chain('inet', 'filter', 'input', policy='drop'),
                        _rule('inet', 'filter', 'input', 2, BAN), _rule('inet', 'filter', 'input', 3, SSH)])
        done, failed = run_nft(fake)
        self.assertFalse(failed)
        want = system.needed_ports(SETTINGS)
        self.assertEqual(len(done), len(want))
        self.assertEqual(fake.changes(), [['add', 'rule', 'inet', 'filter', 'input', proto, 'dport', port, 'accept',
                                           'comment', '"vps2vpn"'] for proto, port in want])

    def test_catch_all_reject_gets_our_ports_in_front_of_it(self):
        fake = FakeNft([_chain('inet', 'filter', 'input'), _rule('inet', 'filter', 'input', 2, BAN),
                        _rule('inet', 'filter', 'input', 7, CATCH_ALL), _rule('inet', 'filter', 'input', 8, SSH)])
        run_nft(fake)
        adds = fake.changes()
        self.assertTrue(adds)
        for c in adds:
            self.assertEqual(c[:6], ['insert', 'rule', 'inet', 'filter', 'input', 'position'])
            self.assertEqual(c[6], '7')

    def test_old_rules_of_ours_are_removed_first(self):
        fake = FakeNft([_chain('ip', 'fw', 'in', policy='drop'), _rule('ip', 'fw', 'in', 5, OURS, comment='vps2vpn'),
                        _rule('ip', 'fw', 'in', 6, SSH, comment='owner')])
        run_nft(fake)
        ch = fake.changes()
        self.assertEqual(ch[0], ['delete', 'rule', 'ip', 'fw', 'in', 'handle', '5'])
        self.assertNotIn(['delete', 'rule', 'ip', 'fw', 'in', 'handle', '6'], ch)
        self.assertTrue(all(c[0] == 'add' for c in ch[1:]))

    def test_open_chains_and_ban_lists_are_left_alone(self):
        # fail2ban / CrowdSec: a chain of matched drops is not a firewall that closes our ports. Accepting in
        # front of it would let a banned address through.
        fake = FakeNft([_chain('inet', 'f2b-table', 'f2b-chain'), _rule('inet', 'f2b-table', 'f2b-chain', 2, BAN),
                        _chain('inet', 'filter', 'input'), _rule('inet', 'filter', 'input', 3, SSH)])
        done, failed = run_nft(fake)
        self.assertEqual((done, failed), ([], []))
        self.assertEqual(fake.changes(), [])

    def test_open_chain_still_loses_our_stale_rules(self):
        fake = FakeNft([_chain('inet', 'filter', 'input'), _rule('inet', 'filter', 'input', 4, OURS, comment='vps2vpn')])
        run_nft(fake)
        self.assertEqual(fake.changes(), [['delete', 'rule', 'inet', 'filter', 'input', 'handle', '4']])

    def test_tables_other_tools_manage_are_skipped(self):
        fake = FakeNft([_chain('ip', 'filter', 'INPUT', policy='drop'),               # iptables-nft
                        _chain('ip6', 'filter', 'INPUT', policy='drop'),
                        _chain('inet', 'firewalld', 'filter_INPUT', policy='drop'),
                        _chain('inet', 'vps2vpn_egress', 'output', hook='output', policy='drop'),
                        _chain('inet', 'vps2vpn', 'prerouting', hook='prerouting', typ='nat'),
                        _chain('inet', 'filter', 'forward', hook='forward', policy='drop'),
                        _chain('netdev', 'edge', 'ingress', hook='ingress', policy='drop'),
                        _chain('inet', 'odd name', 'input', policy='drop')])            # not a plain name: never passed on
        self.assertEqual(run_nft(fake), ([], []))
        self.assertEqual(fake.changes(), [])

    def test_failures_are_reported_and_never_raise(self):
        fake = FakeNft([_chain('inet', 'filter', 'input', policy='drop')], fail_add=True)
        done, failed = run_nft(fake)
        self.assertEqual(done, [])
        self.assertEqual(len(failed), len(system.needed_ports(SETTINGS)))
        self.assertTrue(all(f.startswith('nft inet filter ') for f in failed))

    def test_nft_without_json_output_changes_nothing(self):
        fake = FakeNft([_chain('inet', 'filter', 'input', policy='drop')], json_ok=False)
        self.assertEqual(run_nft(fake), ([], []))
        self.assertEqual(fake.changes(), [])

    def test_panel_start_puts_them_back(self):
        fake = FakeNft([_chain('inet', 'filter', 'input', policy='drop')])
        done, _ = run_nft(fake, startup=True)
        self.assertEqual(len(done), len(system.needed_ports(SETTINGS)))

    def test_ufw_or_firewalld_hosts_do_not_touch_nft(self):
        calls = []

        def host(cmd, check=False, timeout=60):
            calls.append(cmd)
            out = 'Status: active\n' if cmd[:2] == ['ufw', 'status'] else ''
            return subprocess.CompletedProcess(cmd, 0, out, '')
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', host), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/sbin/' + n):
            system.open_firewall(SETTINGS)
        self.assertFalse([c for c in calls if c[0] == 'nft' and c[1] in ('add', 'insert')])

    def test_switching_to_ufw_removes_our_old_nft_rules_and_adds_none(self):
        fake = FakeNft([_chain('inet', 'filter', 'input', policy='drop'),
                        _rule('inet', 'filter', 'input', 4, OURS, comment='vps2vpn')])
        ufw_fake = lambda cmd, check=False, timeout=60: (
            subprocess.CompletedProcess(cmd, 0, 'Status: active\n', '') if cmd[:2] == ['ufw', 'status'] else fake(cmd))
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', ufw_fake), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/sbin/' + n if n in ('ufw', 'nft') else None):
            system.open_firewall(SETTINGS)
        self.assertEqual(fake.changes(), [['delete', 'rule', 'inet', 'filter', 'input', 'handle', '4']])

    def test_protocol_wide_rejects_count_as_the_end_of_the_chain(self):
        # the Arch wiki's stateful firewall ends with these: accepts after them are never reached
        tcp_reset = [{'match': {'op': '==', 'left': {'payload': {'protocol': 'ip', 'field': 'protocol'}}, 'right': 'tcp'}},
                     {'reject': {'type': 'tcp reset'}}]
        udp = [{'match': {'op': '==', 'left': {'meta': {'key': 'l4proto'}}, 'right': 'udp'}}, {'counter': None},
               {'reject': None}]
        fake = FakeNft([_chain('inet', 'filter', 'input', policy='drop'), _rule('inet', 'filter', 'input', 2, BAN),
                        _rule('inet', 'filter', 'input', 5, udp), _rule('inet', 'filter', 'input', 6, tcp_reset)])
        run_nft(fake)
        adds = fake.changes()
        self.assertTrue(adds)
        self.assertTrue(all(c[:7] == ['insert', 'rule', 'inet', 'filter', 'input', 'position', '5'] for c in adds))

    def test_translated_iptables_firewall_is_handled_when_iptables_is_legacy(self):
        fake = FakeNft([_chain('ip', 'filter', 'INPUT', policy='drop')])

        def host(cmd, check=False, timeout=60):
            if cmd[0] == 'iptables' and cmd[1] == '-V':
                return subprocess.CompletedProcess(cmd, 0, 'iptables v1.8.9 (legacy)\n', '')
            if cmd[0] in ('iptables', 'ip6tables'):
                return subprocess.CompletedProcess(cmd, 0, '-P INPUT ACCEPT\n', '')
            return fake(cmd)
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', host), \
                mock.patch.object(system.shutil, 'which', side_effect=lambda n: '/usr/sbin/' + n if n in ('nft', 'iptables') else None):
            done = system.open_firewall(SETTINGS)
        self.assertEqual(len(done), len(system.needed_ports(SETTINGS)))
        self.assertTrue(all(c[:5] == ['add', 'rule', 'ip', 'filter', 'INPUT'] for c in fake.changes()))

    def test_odd_json_never_raises(self):
        for payload in ('[]', '"x"', '{"nftables": 3}', '{"nftables": [1, null, {"chain": 5}, {"rule": []}]}'):
            with self.subTest(payload):
                fake = FakeNft([])
                fake.ruleset = json.loads(payload)
                self.assertEqual(run_nft(fake), ([], []))


NFT_LISTING = '''table inet filter { # handle 1
\tchain input { # handle 1
\t\ttype filter hook input priority filter; policy drop;
\t\tip saddr 192.0.2.9 drop # handle 2
\t\ttcp dport 22 accept comment "vps2vpn-like but not ours" # handle 3
\t\ttcp dport 443 accept comment "vps2vpn" # handle 9
\t\tudp dport 20000-40000 accept comment "vps2vpn" # handle 10
\t}
}
table ip other { # handle 4
\tchain in4 { # handle 1
\t\ttype filter hook input priority filter + 10; policy accept;
\t\tudp dport 8443 accept comment "vps2vpn" # handle 3
\t}
}
'''


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class NftablesUninstall(InstallReviewBase):
    def setUp(self):
        super().setUp()
        for tool in ('ufw', 'firewall-cmd', 'iptables', 'ip6tables'):
            self.stub(tool, 'exit 1\n')

    def test_removes_only_our_tagged_rules(self):
        self.write('listing', NFT_LISTING)
        self.stub('nft', 'echo "nft $*" >> "$TMPD/calls"\n'
                         'if [ "$1" = -a ]; then cat "$TMPD/listing"; fi\n')
        r = self.bash('clear_firewall_rules\necho after >> "$TMPD/calls"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.tmp, 'calls'), encoding='utf-8') as f:
            calls = f.read().splitlines()
        self.assertEqual([c for c in calls if 'delete' in c],
                         ['nft delete rule inet filter input handle 9', 'nft delete rule inet filter input handle 10',
                          'nft delete rule ip other in4 handle 3'])
        self.assertEqual(calls[-1], 'after')

    def test_failing_nft_does_not_stop_the_uninstall(self):
        self.write('listing', NFT_LISTING)
        self.stub('nft', 'if [ "$1" = -a ]; then cat "$TMPD/listing"; fi\nexit 1\n')
        r = self.bash('clear_firewall_rules\necho DONE\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('DONE', r.stdout)


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class ContainerSandbox(InstallReviewBase):
    UNIT = ('[Service]\nUser=vps2vpn\nNoNewPrivileges=yes\nPrivateTmp=yes\nProtectSystem=strict\nProtectHome=yes\n'
            'PrivateDevices=yes\nProtectClock=yes\nProtectKernelLogs=yes\nProtectKernelTunables=yes\n'
            'ProtectKernelModules=yes\nProtectControlGroups=yes\nRestrictNamespaces=yes\nLockPersonality=yes\n'
            'SystemCallArchitectures=native\nRestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK\n')

    def probe(self, systemd_run):
        if systemd_run is not None:
            self.stub('systemd-run', 'echo "$*" >> "$TMPD/runs"\n' + systemd_run)
        return self.bash('if sandbox_refused; then echo REFUSED; else echo KEPT; fi\n',
                         PATH=_posix(self.stubs) + ':/usr/bin:/bin')

    def test_sandbox_works(self):
        r = self.probe('exit 0\n')
        self.assertEqual(r.stdout.strip(), 'KEPT', r.stderr)

    def test_namespace_refused_but_plain_service_runs(self):
        r = self.probe('case "$*" in *PrivateTmp=yes*) exit 226 ;; esac\nexit 0\n')
        self.assertEqual(r.stdout.strip(), 'REFUSED', r.stderr)
        with open(os.path.join(self.tmp, 'runs'), encoding='utf-8') as f:
            runs = f.read().splitlines()
        for prop in ('ProtectSystem=strict', 'ProtectKernelTunables=yes', 'ProtectControlGroups=yes'):
            self.assertIn(prop, runs[0])
        self.assertNotIn('-p', runs[1].split())

    def test_new_hardening_lines_are_probed_too(self):
        self.stub('systemd-run', 'echo "$*" >> "$TMPD/runs"\nexit 0\n')
        r = self.bash('sandbox_refused "ProtectClock=yes ProtectKernelLogs=yes" || echo KEPT\n')
        self.assertIn('KEPT', r.stdout, r.stderr)
        with open(os.path.join(self.tmp, 'runs'), encoding='utf-8') as f:
            first = f.read().splitlines()[0]
        self.assertIn('-p ProtectClock=yes -p ProtectKernelLogs=yes', first)

    def test_other_failures_of_the_sandboxed_probe_keep_the_sandbox(self):
        for code in (1, 124, 4):          # failed for another reason, timed out, unknown property
            with self.subTest(code):
                r = self.probe('case "$*" in *PrivateTmp=yes*) exit %d ;; esac\nexit 0\n' % code)
                self.assertEqual(r.stdout.strip(), 'KEPT', r.stderr)

    def test_probe_that_cannot_run_at_all_keeps_the_sandbox(self):
        r = self.probe('exit 226\n')                  # not even a plain service runs: not the sandbox's fault
        self.assertEqual(r.stdout.strip(), 'KEPT', r.stderr)

    def test_no_systemd_run_keeps_the_sandbox(self):
        r = self.bash('command() { [ "$2" != systemd-run ] && builtin command "$@"; }\n'
                      'if sandbox_refused; then echo REFUSED; else echo KEPT; fi\n')
        self.assertEqual(r.stdout.strip(), 'KEPT', r.stderr)

    def test_unsandbox_drops_only_the_namespace_lines(self):
        unit = self.write('u.service', self.UNIT)
        r = self.bash('unsandbox_units "%s"\n' % _posix(unit))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(unit, encoding='utf-8') as f:
            left = f.read()
        for key in ('PrivateTmp', 'ProtectSystem', 'ProtectHome', 'PrivateDevices', 'ProtectClock', 'ProtectKernelLogs',
                    'ProtectKernelTunables', 'ProtectKernelModules', 'ProtectControlGroups'):
            self.assertNotIn(key + '=', left)
        for key in ('User=vps2vpn', 'NoNewPrivileges=yes', 'RestrictNamespaces=yes', 'LockPersonality=yes',
                    'SystemCallArchitectures=native', 'RestrictAddressFamilies='):
            self.assertIn(key, left)

    def test_every_namespace_line_the_units_use_is_covered(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            src = f.read()
        units = src[src.index('install_units() {'):src.index('show_result() {')]
        keys = set(src[src.index("SANDBOX_KEYS='") + 14:].split("'", 1)[0].split('|'))
        # a new Private*/Protect* line in a unit must be added to SANDBOX_KEYS (or be known to need no namespace)
        used = {line.split('=', 1)[0] for line in units.splitlines() if line.startswith(('Private', 'Protect'))}
        used |= {'ProtectClock', 'ProtectKernelLogs'}           # written through $NEW_HARDENING
        self.assertEqual(used - keys, set())
        self.assertLess(units.index('sandbox_refused "$(echo $NEW_HARDENING)"'), units.rindex('systemctl daemon-reload'))
        probed = src[src.index('sandbox_refused() {'):src.index('unsandbox_units() {')]
        for key in keys - {'ProtectClock', 'ProtectKernelLogs'}:
            self.assertIn(key + '=', probed)


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class SystemdNotRunning(InstallReviewBase):
    def go(self, run_dir):
        self.stub('id', 'echo 0\n')
        self.stub('uname', 'echo Linux\n')
        self.stub('systemctl', 'exit 0\n')
        return self.bash('SYSTEMD_RUN_DIR="%s"\nOS_RELEASE="$TMPD/missing"\nneed_root\nneed_running_systemd\necho FINE\n' % run_dir)

    def test_stops_with_advice(self):
        r = self.go(_posix(os.path.join(self.tmp, 'no-such-dir')))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn('FINE', r.stdout)
        self.assertIn('not running', r.stderr)
        self.assertIn('systemd 没有在运行', r.stderr)

    def test_running_systemd_goes_on(self):
        os.makedirs(os.path.join(self.tmp, 'systemd'))
        r = self.go(_posix(os.path.join(self.tmp, 'systemd')))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('FINE', r.stdout)


class UninstallWithoutRunningSystemd(unittest.TestCase):
    def test_only_the_install_path_requires_it(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            src = f.read()
        self.assertIn('need_root; need_running_systemd;', src[src.index('do_install() {'):])
        un = src[src.index('do_uninstall() {'):src.index('one_at_a_time() {')]
        self.assertNotIn('need_running_systemd', un)
        need_root = src[src.index('need_root() {'):src.index('need_running_systemd() {')]
        self.assertNotIn('SYSTEMD_RUN_DIR', need_root)


class ArchFullUpgrade(unittest.TestCase):
    def test_pacman_never_syncs_without_upgrading(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            src = f.read()
        self.assertIn('pacman -Syu --noconfirm --needed', src)
        self.assertNotIn('pacman -Sy ', src)


if __name__ == '__main__':
    unittest.main()
