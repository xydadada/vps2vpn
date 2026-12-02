"""#341: an existing V2V_RECORDS folder keeps its own permissions; only the record files become private."""
import os
import tempfile
import unittest
from unittest import mock

from tests.test_deploy import deploy


class RecordsFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        p = mock.patch.object(deploy, 'restrict', side_effect=self.calls.append)
        p.start()
        self.addCleanup(p.stop)

    def test_existing_folder_is_not_restricted(self):
        shared = os.path.join(self.tmp.name, 'shared')
        os.mkdir(shared)
        with mock.patch.object(deploy, 'RECORDS', shared):
            path = deploy.save_record('203.0.113.10', {'host': '203.0.113.10'})
        self.assertNotIn(shared, self.calls)
        self.assertEqual(self.calls, [path])

    def test_existing_folder_keeps_its_mode(self):
        if os.name != 'posix':
            self.skipTest('POSIX modes')
        shared = os.path.join(self.tmp.name, 'shared')
        os.mkdir(shared)
        os.chmod(shared, 0o755)
        with mock.patch.object(deploy, 'RECORDS', shared), \
                mock.patch.object(deploy, 'restrict', deploy.restrict_key_file):  # the real one
            path = deploy.save_record('203.0.113.10', {'host': '203.0.113.10'})
        self.assertEqual(os.stat(shared).st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_created_folder_is_restricted(self):
        fresh = os.path.join(self.tmp.name, 'fresh')
        with mock.patch.object(deploy, 'RECORDS', fresh):
            deploy.records_dir()
        self.assertTrue(os.path.isdir(fresh))
        self.assertEqual(self.calls, [fresh])

    def test_default_folder_is_restricted_even_if_it_exists(self):
        home = os.path.join(self.tmp.name, 'vps2vpn')
        os.mkdir(home)
        with mock.patch.object(deploy, 'RECORDS', home), mock.patch.object(deploy, 'DEFAULT_RECORDS', home):
            deploy.records_dir()
        self.assertEqual(self.calls, [home])


if __name__ == '__main__':
    unittest.main()
