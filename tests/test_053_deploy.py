"""0.2.53: deploy/firewall/restore/record fixes (#208, #220, #227).
    python -m unittest tests.test_053_deploy -v"""
import json
import os
import subprocess
import unittest
from unittest import mock

from tests import test_features as tf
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


if __name__ == '__main__':
    unittest.main()
