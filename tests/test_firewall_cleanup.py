"""Firewall rules that outlive their port (second logic hunt of 2026-12-03):
python -m unittest tests.test_firewall_cleanup -v

H3-06 (#364)  ufw and firewalld kept every port the panel ever opened: a line moved to a new port ("change port") left
       the old one open for good, and uninstalling left all of them. Ours are tagged now (ufw comment, a
       firewalld service of our own) and removed when no longer used and on uninstall. The owner's own rules
       are never touched.
H3-07 (#364)  restoring a backup (how an owner moves to a new server) opens the backup's ports on this server's firewall
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests import test_features as tf
from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix
from tests.test_deploy_review import SETTINGS
from vps2vpn import db, paths, system

PW = {'X-V2V-Password': 'adminpassword'}     # a restore asks for the admin password again


class FakeUfw:
    def __init__(self, rules=None, can_list=True):
        self.rules = dict(rules or {})        # spec -> comment
        self.can_list, self.calls = can_list, []

    def __call__(self, cmd, check=False, timeout=60):
        self.calls.append(cmd)
        out, rc = '', 0
        if cmd[:2] == ['ufw', 'status']:
            out = 'Status: active\n'
        elif cmd[:3] == ['ufw', 'show', 'added']:
            if not self.can_list:
                rc = 1
            else:
                out = 'Added user rules (see \'ufw status\' for running firewall):\n' + ''.join(
                    'ufw allow %s%s\n' % (k, " comment '%s'" % v if v else '') for k, v in self.rules.items())
        elif cmd[:2] == ['ufw', 'allow']:
            self.rules[cmd[2]] = cmd[4] if len(cmd) > 4 else ''
        elif cmd[:3] == ['ufw', 'delete', 'allow']:
            self.rules.pop(cmd[3], None)
        return subprocess.CompletedProcess(cmd, rc, out, '')


def run_with(fake, s, which):
    with mock.patch.object(paths, 'LIVE', True), mock.patch.object(system, 'run', fake), \
            mock.patch.object(system.shutil, 'which', side_effect=which):
        failed = []
        return system.open_firewall(s, failed=failed), failed


UFW = lambda n: '/usr/sbin/ufw' if n == 'ufw' else None


class Ufw(unittest.TestCase):
    def test_tags_ours_and_removes_a_moved_port(self):
        ufw = FakeUfw({'22/tcp': '', '8443/udp': ''})            # the owner's ssh, and a port allowed before us
        done, failed = run_with(ufw, SETTINGS, UFW)
        self.assertFalse(failed)
        self.assertEqual(ufw.rules['443/tcp'], 'vps2vpn')
        self.assertEqual(ufw.rules['20000:40000/udp'], 'vps2vpn')
        self.assertEqual(ufw.rules['8443/udp'], '')               # already allowed: left as the owner's
        self.assertIn('ufw 8443/udp', done)
        moved = dict(SETTINGS, tuic_port=31999, reality_port=52011)
        run_with(ufw, moved, UFW)
        self.assertNotIn('443/tcp', ufw.rules)                    # ours, no longer used: gone
        self.assertIn('8443/udp', ufw.rules)                      # the owner's: kept
        self.assertIn('22/tcp', ufw.rules)
        self.assertEqual(ufw.rules['52011/tcp'], 'vps2vpn')

    def test_a_ufw_that_cannot_list_rules_works_as_before(self):
        ufw = FakeUfw({'22/tcp': ''}, can_list=False)
        done, failed = run_with(ufw, SETTINGS, UFW)
        self.assertFalse(failed)
        self.assertIn(['ufw', 'allow', '443/tcp'], ufw.calls)
        self.assertFalse([c for c in ufw.calls if c[:2] == ['ufw', 'delete']])


class FakeFirewalld:
    def __init__(self, service=True):
        self.service, self.ports, self.zone, self.in_zone, self.calls = service, [], [], False, []
        self.exists = False

    def __call__(self, cmd, check=False, timeout=60):
        self.calls.append(cmd)
        a = cmd[1:]
        rc, out = 0, ''
        if a == ['--state']:
            out = 'running\n'
        elif a[0] == '--permanent':
            op = a[-1]
            if op == '--info-service=vps2vpn':
                rc = 0 if self.exists else 101
            elif op == '--new-service=vps2vpn':
                rc = 0 if self.service else 2
                self.exists = self.service
            elif op == '--get-ports':
                out = ' '.join(self.ports)
            elif op.startswith('--add-port='):
                (self.ports if '--service=vps2vpn' in a else self.zone).append(op.split('=', 1)[1])
            elif op.startswith('--remove-port='):
                self.ports.remove(op.split('=', 1)[1])
            elif op == '--query-service=vps2vpn':
                rc = 0 if self.in_zone else 1
            elif op == '--add-service=vps2vpn':
                self.in_zone = True
        return subprocess.CompletedProcess(cmd, rc, out, '')


FWD = lambda n: '/usr/bin/firewall-cmd' if n == 'firewall-cmd' else None


class Firewalld(unittest.TestCase):
    def test_ports_live_in_our_service_and_follow_moves(self):
        fw = FakeFirewalld()
        done, failed = run_with(fw, SETTINGS, FWD)
        self.assertFalse(failed)
        self.assertTrue(fw.in_zone)
        self.assertIn('8443/udp', fw.ports)
        self.assertIn('firewalld 8443/udp', done)
        self.assertEqual(fw.zone, [])
        run_with(fw, dict(SETTINGS, tuic_port=31999), FWD)
        self.assertNotIn('8443/udp', fw.ports)
        self.assertIn('31999/udp', fw.ports)

    def test_old_firewalld_without_services_adds_ports_to_the_zone(self):
        fw = FakeFirewalld(service=False)
        done, failed = run_with(fw, SETTINGS, FWD)
        self.assertFalse(failed)
        self.assertIn('8443/udp', fw.zone)


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class Uninstall(unittest.TestCase):
    def run_fn(self, ufw_stub, fwd_stub):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        stubs = os.path.join(tmp, 'stubs')
        os.makedirs(stubs)
        for name, body in (('ufw', ufw_stub), ('firewall-cmd', fwd_stub), ('iptables', '#!/bin/sh\nexit 1\n'),
                           ('ip6tables', '#!/bin/sh\nexit 1\n'), ('nft', '#!/bin/sh\nexit 1\n')):
            with open(os.path.join(stubs, name), 'w', encoding='utf-8', newline='\n') as f:
                f.write(body)
            os.chmod(os.path.join(stubs, name), 0o755)
        env = dict(os.environ, FIX=_posix(tmp), STUBS=_posix(stubs), INSTALL=_posix(INSTALL_SH))
        script = ('export PATH="$STUBS:$PATH"\nsource "$INSTALL"\nset -euo pipefail\n: > "$FIX/calls"\n'
                  'clear_firewall_rules\necho after >> "$FIX/calls"\n')
        out = subprocess.run([TEST_BASH, '-c', script], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        with open(os.path.join(tmp, 'calls'), encoding='utf-8') as f:
            return f.read().splitlines()

    def test_removes_only_tagged_ufw_rules_and_our_service(self):
        ufw = ('#!/bin/sh\necho "ufw $*" >> "$FIX/calls"\nif [ "$1" = show ]; then cat <<\'EOF\'\n'
               "Added user rules (see 'ufw status' for running firewall):\nufw allow 22/tcp\n"
               "ufw allow 443/tcp comment 'vps2vpn'\nufw allow 20000:40000/udp comment 'vps2vpn'\n"
               "ufw allow 80/tcp comment 'web'\nEOF\nfi\n")
        fwd = '#!/bin/sh\necho "firewall-cmd $*" >> "$FIX/calls"\n'
        calls = self.run_fn(ufw, fwd)
        self.assertEqual([c for c in calls if 'delete' in c and c.startswith('ufw')],
                         ['ufw delete allow 443/tcp', 'ufw delete allow 20000:40000/udp'])
        self.assertIn('firewall-cmd --permanent --remove-service=vps2vpn', calls)
        self.assertIn('firewall-cmd --permanent --delete-service=vps2vpn', calls)
        self.assertEqual(calls[-1], 'after')

    def test_everything_failing_does_not_stop_the_uninstall(self):
        fail = '#!/bin/sh\necho "$(basename "$0") $*" >> "$FIX/calls"\nexit 1\n'
        calls = self.run_fn(fail, fail)
        self.assertEqual(calls[-1], 'after')
        self.assertFalse([c for c in calls if 'delete-service' in c])    # no service of ours: nothing to remove


class RestoreOpensPorts(tf.MemberWeb):
    def test_restore_opens_the_backup_ports(self):
        self.req('POST', '/adm/api/login', {'username': 'admin', 'password': 'adminpassword'})
        data = db.export_all()
        data['settings']['tuic_port'] = 31999
        seen = []
        with mock.patch.object(system, 'open_firewall', side_effect=lambda s, **kw: seen.append(s['tuic_port']) or []):
            st, body, _ = self.req('POST', '/adm/api/restore', data, headers=PW)
        self.assertEqual(st, 200, body)
        self.assertIn(31999, seen)


for _name in [n for n in dir(tf.MemberWeb) if n.startswith('test') and n not in vars(RestoreOpensPorts)]:
    setattr(RestoreOpensPorts, _name, None)


if __name__ == '__main__':
    unittest.main()
