"""Mixed-platform releases remain discoverable without mislabelling installer versions."""
import os
import tempfile
import unittest
from unittest import mock

from tests import test_unit as tu  # noqa: F401  isolate package paths before importing web
from vps2vpn import paths, web


class PlatformMetadata(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.object(paths, 'CLIENT', self.tmp.name)
        patch.start()
        self.addCleanup(patch.stop)
        self.settings = {'client_version': '', 'client_url': '', 'client_notes': 'release notes'}

    def asset(self, name):
        with open(os.path.join(self.tmp.name, name), 'wb') as out:
            out.write(b'synthetic installer')

    def test_newer_windows_does_not_hide_android(self):
        win = 'vps2vpn-rs-2.0.0-windows-amd64-setup.exe'
        android = 'vps2vpn-rs-1.9.0-android-arm64.apk'
        self.asset(win)
        self.asset(android)
        self.asset('vps2vpn-rs-1.8.0-android-arm64.apk')
        found = web.client_files()
        self.assertEqual(found['version'], '2.0.0')
        self.assertEqual(found['files'], {'windows': win, 'android': android})
        self.assertEqual(found['versions'], {'windows': '2.0.0', 'android': '1.9.0'})
        info = web.client_info(self.settings, 'https://example.com/s/REDACTED')
        self.assertEqual(info['versions'], found['versions'])
        self.assertTrue(info['files']['android'].endswith('/' + android))

    def test_platform_version_precedes_architecture_preference(self):
        self.asset('vps2vpn-rs-2.0.0-windows-amd64-setup.exe')
        self.asset('vps2vpn-rs-2.1.0-windows-arm64-setup.exe')
        self.asset('vps2vpn-rs-2.1.0-android-armv7.apk')
        self.asset('vps2vpn-rs-2.1.0-android-arm64.apk')
        found = web.client_files()
        self.assertIn('2.1.0-windows-arm64', found['files']['windows'])
        self.assertIn('android-arm64', found['files']['android'])

    def test_manual_newer_release_clears_files_and_versions_together(self):
        self.asset('vps2vpn-1.0.0-windows-setup.exe')
        self.settings.update(client_version='3.0.0', client_url='https://example.com/download')
        info = web.client_info(self.settings, 'https://example.com/s/REDACTED')
        self.assertEqual(info['version'], '3.0.0')
        self.assertEqual((info['files'], info['versions']), ({}, {}))

    def test_stale_manual_release_does_not_relabel_platforms(self):
        self.asset('vps2vpn-2.0.0-windows-setup.exe')
        self.asset('vps2vpn-1.5.0-android.apk')
        self.settings.update(client_version='1.0.0', client_url='https://example.com/stale')
        info = web.client_info(self.settings, 'https://example.com/s/REDACTED')
        self.assertEqual(info['versions']['android'], '1.5.0')
        self.assertIn('/download/', info['url'])

    def test_numeric_prerelease_order_and_empty_directory(self):
        self.assertIsNone(web.client_files())
        for version in ('2.0.0-rs.2', '2.0.0-rs.10', '1.9.0'):
            self.asset('vps2vpn-rs-%s-windows-amd64-setup.exe' % version)
        self.assertEqual(web.client_files()['versions']['windows'], '2.0.0-rs.10')
