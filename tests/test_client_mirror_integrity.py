import os
import unittest
from unittest import mock

from tests import test_features as fixtures
from vps2vpn import clientsync


class CachedInstallers(unittest.TestCase):
    SEED = fixtures.ClientSync.SEED
    setUp = fixtures.ClientSync.setUp
    _open = fixtures.ClientSync._open
    _release = fixtures.ClientSync._release
    _sync = fixtures.ClientSync._sync

    def publish(self, version='1.0.9', arch='amd64', data=b'fixture installer'):
        name = 'vps2vpn-%s-windows-%s-setup.exe' % (version, arch)
        self._release(version, {name: data})
        self.assertEqual(self._sync(), version)
        return name

    def test_same_length_corruption_repairs_only_the_bad_slot(self):
        win = 'vps2vpn-1.0.9-windows-amd64-setup.exe'
        apk = 'vps2vpn-1.0.9-android-arm64.apk'
        self._release('1.0.9', {win: b'valid', apk: b'android'})
        self._sync()
        with open(os.path.join(self.dir, win), 'wb') as f:
            f.write(b'wrong')
        with mock.patch.object(clientsync, '_download', wraps=clientsync._download) as download:
            self.assertEqual(self._sync(), '1.0.9')
            self.assertEqual(download.call_count, 1)
        self.assertTrue(clientsync.cached_signature_ok(self.dir, win))
        self.assertTrue(clientsync.cached_signature_ok(self.dir, apk))

    def test_signature_corruption_and_missing_pair_members_are_repaired(self):
        name = self.publish()
        for suffix, action in (('.sig', 'corrupt'), ('.sig', 'delete'), ('', 'delete')):
            with self.subTest(suffix=suffix, action=action):
                path = os.path.join(self.dir, name + suffix)
                if action == 'delete':
                    os.unlink(path)
                else:
                    with open(path, 'wb') as f:
                        f.write(b'not a signature')
                self.assertEqual(self._sync(), '1.0.9')
                self.assertTrue(clientsync.cached_signature_ok(self.dir, name))

    def test_corrupt_newer_owned_version_does_not_authorize_a_downgrade(self):
        name = self.publish('2.0.0')
        os.unlink(os.path.join(self.dir, name))
        self._release('1.0.9', {'vps2vpn-1.0.9-windows-amd64-setup.exe': b'old'})
        self.assertIsNone(self._sync())
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'vps2vpn-1.0.9-windows-amd64-setup.exe')))

    def test_unmanaged_same_name_files_are_not_replaced(self):
        name = 'vps2vpn-1.0.9-windows-amd64-setup.exe'
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(b'manual')
        self._release('1.0.9', {name: b'release'})
        self.assertIsNone(self._sync())
        with open(os.path.join(self.dir, name), 'rb') as f:
            self.assertEqual(f.read(), b'manual')
        self.assertEqual(clientsync._manifest(self.dir), [])

    def test_a_new_architecture_does_not_delete_another_architectures_last_installer(self):
        old = self.publish('1.0.8', 'arm64')
        new = self.publish('1.0.9', 'amd64')
        self.assertEqual(set(clientsync._manifest(self.dir)), {old, new})
        self.assertTrue(clientsync.cached_signature_ok(self.dir, old))

    def test_mixed_version_release_publishes_each_slots_newest_asset(self):
        new_win = 'vps2vpn-1.0.10-windows-amd64-setup.exe'
        new_apk = 'vps2vpn-1.0.9-android-arm64.apk'
        self._release('1.0.10', {new_win: b'windows', new_apk: b'android'})
        self.assertIsNotNone(self._sync())
        self.assertTrue(clientsync.cached_signature_ok(self.dir, new_win))
        self.assertTrue(clientsync.cached_signature_ok(self.dir, new_apk))

    def test_failed_signature_publication_is_owned_and_retried(self):
        name = 'vps2vpn-1.0.9-windows-amd64-setup.exe'
        self._release('1.0.9', {name: b'new'})
        replace = clientsync.os.replace

        def fail_signature(src, dst):
            if dst == os.path.join(self.dir, name + '.sig'):
                raise OSError('synthetic full disk')
            return replace(src, dst)

        with mock.patch.object(clientsync.os, 'replace', side_effect=fail_signature):
            with self.assertRaises(OSError):
                self._sync()
        self.assertIn(name, clientsync._manifest(self.dir))
        self.assertFalse(clientsync.cached_signature_ok(self.dir, name))
        self.assertEqual(self._sync(), '1.0.9')
        self.assertTrue(clientsync.cached_signature_ok(self.dir, name))

    def test_reverification_rejects_symlink_nonregular_and_oversize_signature(self):
        name = self.publish()
        sig = os.path.join(self.dir, name + '.sig')
        with open(sig, 'ab') as f:
            f.write(b' ' * clientsync.MAX_SIG)
        self.assertFalse(clientsync.cached_signature_ok(self.dir, name))
        self._sync()
        os.unlink(os.path.join(self.dir, name))
        os.mkdir(os.path.join(self.dir, name))
        self.assertFalse(clientsync.cached_signature_ok(self.dir, name))
        os.rmdir(os.path.join(self.dir, name))
        if os.name == 'posix':
            os.symlink(sig, os.path.join(self.dir, name))
            self.assertFalse(clientsync.cached_signature_ok(self.dir, name))

    def test_failed_repair_retains_a_healthy_sibling(self):
        arm = self.publish('1.0.8', 'arm64')
        name = self.publish()
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(b'corrupt')
        del self.web['https://dl.example/' + name]
        with self.assertRaises(OSError):
            self._sync()
        self.assertTrue(clientsync.cached_signature_ok(self.dir, arm))
