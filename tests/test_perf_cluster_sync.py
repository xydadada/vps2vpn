"""Tests for in-memory handle_sync name indexing and cached SSLContexts in cluster.py:
python -m unittest tests.test_perf_cluster_sync -v
"""
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cluster, db


class ClusterSyncHotpathTests(tu.Base):
    def test_handle_sync_uses_in_memory_name_index_without_db_queries(self):
        # Local user whose name collides case-insensitively with a remote user
        db.add_user('Alice@main')
        body = {
            'master': 'main',
            'master_id': 'master-1',
            'users': [
                {'id': 1, 'name': 'alice', 'uuid': '11111111-1111-1111-1111-111111111111',
                 'hy2_pass': 'secretpass123456', 'enabled': 1},
                {'id': 2, 'name': 'bob', 'uuid': '22222222-2222-2222-2222-222222222222',
                 'hy2_pass': 'secretpass654321', 'enabled': 1},
                {'id': 3, 'name': 'alice', 'uuid': '33333333-3333-3333-3333-333333333333',
                 'hy2_pass': 'secretpassabcdef', 'enabled': 1},
            ],
        }
        s = db.settings()
        with mock.patch.object(db, 'user_by_name', side_effect=AssertionError('must use in-memory by_name index')), \
                mock.patch('vps2vpn.cores.apply', return_value=[]):
            ans = cluster.handle_sync(s, body)
        self.assertEqual(set(ans['idmap'].keys()), {'1', '2', '3'})
        by_rid = {u['remote_id']: u['name'] for u in db.users() if u['remote_id']}
        self.assertEqual(by_rid[1], 'alice@main#1')
        self.assertEqual(by_rid[2], 'bob@main')
        self.assertEqual(by_rid[3], 'alice@main#3')

        # Steady-state resync + rename also runs zero db.user_by_name queries
        body['users'][1]['name'] = 'charlie'
        with mock.patch.object(db, 'user_by_name', side_effect=AssertionError('must use in-memory by_name index')), \
                mock.patch('vps2vpn.cores.apply', return_value=[]):
            cluster.handle_sync(db.settings(), body)
        by_rid2 = {u['remote_id']: u['name'] for u in db.users() if u['remote_id']}
        self.assertEqual(by_rid2[2], 'charlie@main')

    def test_ssl_context_caches_pin_and_public_and_honors_mock(self):
        p1 = cluster._ssl_context(True)
        p2 = cluster._ssl_context(True)
        self.assertIs(p1, p2)
        self.assertFalse(p1.check_hostname)
        self.assertEqual(p1.verify_mode, cluster.ssl.CERT_NONE)

        pub1 = cluster._ssl_context(False)
        pub2 = cluster._ssl_context(False)
        self.assertIs(pub1, pub2)
        self.assertIsNot(p1, pub1)

        fake = mock.MagicMock()
        with mock.patch.object(cluster.ssl, 'create_default_context', return_value=fake) as factory:
            got = cluster._ssl_context(True)
            self.assertIs(got, fake)
            self.assertEqual(factory.call_count, 1)


if __name__ == '__main__':
    unittest.main()
