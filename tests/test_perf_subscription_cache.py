"""Tests for subscription.config_version idmap isolation and sqlite3.Row safety."""
import sqlite3
import unittest
from unittest import mock

from vps2vpn import aicheck, cores, shaper, subscription, system


def _settings_with_servers(idmap):
    return {
        'language': 'zh',
        'node_name': 'Tokyo',
        'public_host': '192.0.2.1',
        'domain': 'example.com',
        'reality_enabled': True,
        'reality_port': 443,
        'reality_target': 'www.example.com',
        'reality_public_key': 'pub',
        'reality_short_id': 'abcd',
        'hy2_enabled': True,
        'hy2_port': 8443,
        'hy2_obfs': '',
        'hy2_hop': False,
        'hy2_hop_range': '',
        'tuic_enabled': True,
        'tuic_port': 9443,
        'traffic_rate': 1,
        'ai_group': True,
        'routing_mode': 'smart',
        'block_ads': True,
        'block_bt': True,
        'sub_flags': True,
        'custom_direct': '',
        'custom_proxy': '',
        'custom_reject': '',
        'servers': [{
            'id': 's1',
            'name': 'SG',
            'enabled': True,
            'idmap': dict(idmap),
            'info': {
                'public_host': '192.0.2.10',
                'reality_enabled': True,
                'reality_port': 443,
                'reality_target': 'www.example.com',
                'reality_public_key': 'pub',
                'reality_short_id': 'abcd',
                'hy2_enabled': True,
                'hy2_port': 8443,
                'hy2_obfs': '',
                'hy2_hop': False,
                'hy2_hop_range': '',
                'tuic_enabled': True,
                'tuic_port': 9443,
                'country': 'SG',
                'ai_score': 80,
            },
        }],
    }


def _user_dict(uid=1):
    return {
        'id': uid,
        'name': 'alice',
        'uuid': '00000000-0000-0000-0000-000000000001',
        'hy2_pass': 'pass1234',
        'enabled': 1,
        'remote_id': None,
        'throttled': 0,
        'speed_mbps': 0,
        'throttled_mbps': 0,
        'quota_gb': 100,
        'used_up': 10,
        'used_down': 20,
        'expire_at': 0,
    }


class SubscriptionCachePerfTest(unittest.TestCase):
    def setUp(self):
        with subscription._cfg_ver_lock:
            subscription._cfg_ver_cache.clear()
            subscription._last_settings[0] = None

    def test_sync_telemetry_does_not_rebuild_or_retain_account_snapshots(self):
        s = _settings_with_servers({'1': 11, '2': 22})
        u = _user_dict(1)
        server = s['servers'][0]
        base = 'https://example.com'
        s['client_node_status'] = True
        with mock.patch.object(subscription, 'clash', wraps=subscription.clash) as build, \
                mock.patch.object(subscription, 'tls_info', return_value={'sni': 'example.com', 'pin': '', 'pem': ''}), \
                mock.patch.object(shaper, 'active', return_value=False), \
                mock.patch.object(cores, 'can_slow_here', return_value=False), \
                mock.patch.object(aicheck, 'latest', return_value=None):
            first = subscription.config_version(s, u, base)
            for i in range(1, 6):
                server.update(last_ok=i, health={'cpu': i}, seen={'1': [i, i], '2': [0, i]},
                              settled=[str(i)], billed={str(i): i}, error='', fail_count=0)
                s['servers_leaving'] = [{'id': 'old', 'seen': {'1': [0, i]}}]
                self.assertEqual(subscription.config_version(s, u, base), first)
            server.update(error='timeout', fail_count=1)
            self.assertEqual(subscription.config_version(s, u, base), first)
            self.assertEqual((build.call_count, len(subscription._cfg_ver_cache)), (1, 1))
            for field, value in [('rate', 2), ('name', 'Renamed'), ('status', {'state': 'maintenance'}),
                                 ('info', dict(server['info'], hy2_port=9444)), ('enabled', False)]:
                with self.subTest(field=field):
                    previous = subscription.config_version(s, u, base)
                    server[field] = value
                    self.assertNotEqual(subscription.config_version(s, u, base), previous)

    def test_other_users_idmap_churn_does_not_bust_cache(self):
        s1 = _settings_with_servers({'1': 11, '2': 22})
        s2 = _settings_with_servers({'1': 11, '2': 22, '3': 33})
        s3 = _settings_with_servers({'1': 99, '2': 22, '3': 33})
        u = _user_dict(1)
        ai = {
            'country': 'JP',
            'sites': {
                'claude': {'status': 'ok'},
                'claude_api': {'status': 'ok'},
                'chatgpt': {'status': 'ok'},
                'gemini': {'status': 'ok'},
            },
        }
        orig_clash = subscription.clash
        calls = [0]

        def counting_clash(*args, **kwargs):
            calls[0] += 1
            return orig_clash(*args, **kwargs)

        with mock.patch.object(subscription, 'clash', side_effect=counting_clash), \
                mock.patch.object(subscription, 'tls_info', return_value={'sni': 'example.com', 'pin': '', 'pem': ''}), \
                mock.patch.object(system, 'hopping_listed', return_value=False), \
                mock.patch.object(shaper, 'active', return_value=False), \
                mock.patch.object(cores, 'can_slow_here', return_value=False), \
                mock.patch.object(aicheck, 'latest', return_value=ai):
            v1 = subscription.config_version(s1, u, 'https://example.com')
            v2 = subscription.config_version(s2, u, 'https://example.com')
            self.assertEqual(v1, v2)
            self.assertEqual(calls[0], 1)

            v3 = subscription.config_version(s3, u, 'https://example.com')
            self.assertNotEqual(v1, v3)
            self.assertEqual(calls[0], 2)

    def test_config_version_works_with_sqlite_row_user(self):
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        u_dict = _user_dict(1)
        cols = list(u_dict.keys())
        conn.execute('CREATE TABLE u (%s)' % ', '.join(cols))
        conn.execute('INSERT INTO u VALUES (%s)' % ', '.join('?' for _ in cols), [u_dict[k] for k in cols])
        row = conn.execute('SELECT * FROM u').fetchone()
        conn.close()

        s1 = _settings_with_servers({'1': 11})
        s2 = _settings_with_servers({'1': 22})
        ai = {
            'country': 'JP',
            'sites': {
                'claude': {'status': 'ok'},
                'claude_api': {'status': 'ok'},
                'chatgpt': {'status': 'ok'},
                'gemini': {'status': 'ok'},
            },
        }
        with mock.patch.object(subscription, 'tls_info', return_value={'sni': 'example.com', 'pin': '', 'pem': ''}), \
                mock.patch.object(system, 'hopping_listed', return_value=False), \
                mock.patch.object(shaper, 'active', return_value=False), \
                mock.patch.object(cores, 'can_slow_here', return_value=False), \
                mock.patch.object(aicheck, 'latest', return_value=ai):
            k1 = subscription._cfg_version_key(s1, row, 'https://example.com', {'sni': 'example.com', 'pin': '', 'pem': ''})
            k2 = subscription._cfg_version_key(s2, row, 'https://example.com', {'sni': 'example.com', 'pin': '', 'pem': ''})
            self.assertNotEqual(k1, k2)
            v1 = subscription.config_version(s1, dict(row), 'https://example.com')
            v2 = subscription.config_version(s2, dict(row), 'https://example.com')
            self.assertNotEqual(v1, v2)


if __name__ == '__main__':
    unittest.main()
