"""#337: a superseded installer that could not be removed stays in the manifest and is removed by a later sync."""
import os
import unittest
from unittest import mock

from tests import test_features as tf
from vps2vpn import clientsync

OLD = 'vps2vpn-1.0.8-windows-amd64-setup.exe'
NEW = 'vps2vpn-1.0.9-windows-amd64-setup.exe'
APK = 'vps2vpn-1.0.8-android-arm64.apk'


class CleanupRetry(unittest.TestCase):
    SEED = tf.ClientSync.SEED
    setUp = tf.ClientSync.setUp
    _open = tf.ClientSync._open
    _release = tf.ClientSync._release
    _sync = tf.ClientSync._sync

    def files(self):
        return sorted(n for n in os.listdir(self.dir) if not n.startswith('.'))

    def fail_unlink_of(self, *names):
        real = os.unlink

        def unlink(path, *a, **kw):
            if os.path.basename(path) in names:
                raise PermissionError(13, 'synthetic failure')
            return real(path, *a, **kw)
        return mock.patch.object(clientsync.os, 'unlink', side_effect=unlink)

    def test_failed_removal_is_retried_without_a_new_release(self):
        self._release('1.0.8', {OLD: b'w8', APK: b'a8'})
        self.assertEqual(self._sync(), '1.0.8')
        self._release('1.0.9', {NEW: b'w9'})
        with self.fail_unlink_of(OLD):
            self.assertEqual(self._sync(), '1.0.9')
        self.assertIn(OLD, self.files())
        self.assertNotIn(OLD + '.sig', self.files())          # the half that could go, went
        self.assertIn(OLD, clientsync._manifest(self.dir))    # still ours, so still cleaned up later
        with mock.patch.object(clientsync, '_download', side_effect=AssertionError('nothing to download')):
            self.assertIsNone(self._sync())
        self.assertEqual(self.files(), [APK, APK + '.sig', NEW, NEW + '.sig'])
        self.assertEqual(set(clientsync._manifest(self.dir)), {APK, NEW})

    def test_both_halves_failing_keep_the_name(self):
        self._release('1.0.8', {OLD: b'w8'})
        self._sync()
        self._release('1.0.9', {NEW: b'w9'})
        with self.fail_unlink_of(OLD, OLD + '.sig'):
            self._sync()
        self.assertEqual(self.files(), [OLD, OLD + '.sig', NEW, NEW + '.sig'])
        self.assertEqual(set(clientsync._manifest(self.dir)), {OLD, NEW})
        self._sync()
        self.assertEqual(self.files(), [NEW, NEW + '.sig'])

    def test_already_missing_files_count_as_removed(self):
        self._release('1.0.8', {OLD: b'w8'})
        self._sync()
        os.unlink(os.path.join(self.dir, OLD + '.sig'))
        self._release('1.0.9', {NEW: b'w9'})
        self._sync()
        self.assertEqual(self.files(), [NEW, NEW + '.sig'])
        self.assertEqual(clientsync._manifest(self.dir), [NEW])

    def test_no_removal_without_a_healthy_newer_managed_build(self):
        self._release('1.0.8', {OLD: b'w8'})
        self._sync()
        # A newer build put there by hand (not in the manifest) does not make the panel delete its own.
        for name, data in ((NEW, b'owner'), (NEW + '.sig', b'sig\n')):
            with open(os.path.join(self.dir, name), 'wb') as f:
                f.write(data)
        self._sync()
        self.assertIn(OLD, self.files())
        self.assertEqual(clientsync._manifest(self.dir), [OLD])


if __name__ == '__main__':
    unittest.main()
