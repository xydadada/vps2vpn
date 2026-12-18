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

    def test_android_choices_stay_on_the_current_android_version_and_member_link(self):
        for arch in ('arm64', 'armv7', 'universal'):
            self.asset('vps2vpn-rs-2.1.0-android-%s.apk' % arch)
        self.asset('vps2vpn-rs-2.0.0-android-amd64.apk')
        self.asset('vps2vpn-rs-3.0.0-windows-amd64-setup.exe')
        self.asset('vps2vpn-dev-2.1.0-android-armv7.apk')
        self.asset('vps2vpn-rs-2.1.0-android-amd64.zip')
        link = 'https://example.com/s/REDACTED'
        info = web.client_info(self.settings, link)
        self.assertEqual(info['android_apks'], {
            arch: link + '/download/vps2vpn-rs-2.1.0-android-%s.apk' % arch
            for arch in ('arm64', 'armv7', 'universal')})
        self.assertEqual(info['files']['android'], info['android_apks']['arm64'])
        self.assertIn('vps2vpn-rs-2.1.0-android-universal.apk', web.client_files()['unsigned'])
        web.client_files()['android_apks'].clear()
        other = web.client_info(self.settings, link + '-other')
        self.assertEqual(other['android_apks']['universal'],
                         link + '-other/download/vps2vpn-rs-2.1.0-android-universal.apk')

    def test_legacy_android_choices_do_not_offer_an_older_universal(self):
        self.asset('vps2vpn-1.0.0-android-universal.apk')
        self.asset('vps2vpn-1.2.0-android-armv7.apk')
        self.asset('vps2vpn-1.2.0-android-arm64.apk')
        info = web.client_info(self.settings, 'https://example.com/s/REDACTED')
        self.assertEqual(set(info['android_apks']), {'armv7', 'arm64'})

    def test_manual_newer_release_clears_files_and_versions_together(self):
        self.asset('vps2vpn-1.0.0-windows-setup.exe')
        self.asset('vps2vpn-1.0.0-android-universal.apk')
        self.settings.update(client_version='3.0.0', client_url='https://example.com/download')
        info = web.client_info(self.settings, 'https://example.com/s/REDACTED')
        self.assertEqual(info['version'], '3.0.0')
        self.assertEqual((info['files'], info['versions']), ({}, {}))
        self.assertNotIn('android_apks', info)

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
