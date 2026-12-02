"""#343: write_atomic closes its temporary descriptor whichever step fails."""
import os
import tempfile
import unittest
from unittest import mock

from vps2vpn import paths


class WriteAtomicDescriptor(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.target = os.path.join(self.dir.name, 'settings.json')
        with open(self.target, 'wb') as f:
            f.write(b'old')
        self.opened = []
        real = tempfile.mkstemp

        def spy(*a, **kw):
            fd, tmp = real(*a, **kw)
            self.opened.append(fd)
            return fd, tmp
        p = mock.patch.object(paths.tempfile, 'mkstemp', side_effect=spy)
        p.start()
        self.addCleanup(p.stop)

    def assert_clean(self):
        with open(self.target, 'rb') as f:
            self.assertEqual(f.read(), b'old')
        self.assertEqual(os.listdir(self.dir.name), ['settings.json'])
        self.assertEqual(len(self.opened), 1)
        with self.assertRaises(OSError):
            os.fstat(self.opened[0])

    def test_fchmod_failure_closes_descriptor(self):
        with mock.patch.object(paths.os, 'fchmod', side_effect=OSError(5, 'EIO'), create=True):
            with self.assertRaises(OSError):
                paths.write_atomic(self.target, b'new')
        self.assert_clean()

    def test_chmod_fallback_failure_closes_descriptor(self):
        with mock.patch.object(paths.os, 'fchmod', side_effect=AttributeError, create=True), \
                mock.patch.object(paths.os, 'chmod', side_effect=OSError(1, 'EPERM')):
            with self.assertRaises(OSError):
                paths.write_atomic(self.target, b'new')
        self.assert_clean()

    def test_fdopen_failure_closes_descriptor(self):
        with mock.patch.object(paths.os, 'fdopen', side_effect=OSError(24, 'EMFILE')):
            with self.assertRaises(OSError):
                paths.write_atomic(self.target, b'new')
        self.assert_clean()

    def test_fsync_and_replace_failures_leave_old_file(self):
        for name in ('fsync', 'replace'):
            with self.subTest(step=name):
                self.opened.clear()
                with mock.patch.object(paths.os, name, side_effect=OSError(5, 'EIO')):
                    with self.assertRaises(OSError):
                        paths.write_atomic(self.target, b'new')
                self.assert_clean()

    def test_normal_write_keeps_bytes_and_mode(self):
        paths.write_atomic(self.target, 'new', 0o640)
        with open(self.target, 'rb') as f:
            self.assertEqual(f.read(), b'new')
        if os.name == 'posix':
            self.assertEqual(os.stat(self.target).st_mode & 0o777, 0o640)
        with self.assertRaises(OSError):
            os.fstat(self.opened[0])


if __name__ == '__main__':
    unittest.main()
