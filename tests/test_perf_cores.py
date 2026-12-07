"""Tests for zero-deepcopy core config diffs, lazy write_configs, and single-pass TuicMeter."""
import copy
import os
import tempfile
import unittest
from unittest import mock

from vps2vpn import cores, paths, shaper, system


def _sample_settings(**overrides):
    base = {
        'traffic_api_port': 10085,
        'reality_port': 443,
        'reality_target': 'www.example.com',
        'reality_private_key': 'priv',
        'reality_short_id': 'abcd',
        'block_bt': True,
        'hy2_port': 8443,
        'hy2_stats_port': 10086,
        'stats_secret': 'sec',
        'hy2_masquerade': 'https://example.com',
        'hy2_obfs': '',
        'hy2_auth_port': 10088,
        'tuic_port': 9443,
        'tuic_api_port': 10087,
        'domain': 'example.com',
        'public_host': '192.0.2.1',
        'reality_enabled': True,
        'hy2_enabled': True,
        'tuic_enabled': True,
    }
    base.update(overrides)
    return base


def _sample_users(n):
    return [{
        'id': i,
        'uuid': '00000000-0000-0000-0000-%012d' % i,
        'hy2_pass': 'pw%d' % i,
        'enabled': True,
        'remote_id': None,
        'throttled': False,
        'speed_mbps': 10 if i % 3 == 0 else 0,
        'throttled_mbps': 0,
    } for i in range(1, n + 1)]


class CoresPerfTest(unittest.TestCase):
    def test_stat_uid_fast_paths_and_edge_cases(self):
        self.assertEqual(cores._stat_uid('u1'), 1)
        self.assertEqual(cores._stat_uid('u42.deadbeef'), 42)
        self.assertIsNone(cores._stat_uid('u42.DEADBEEF'))
        self.assertIsNone(cores._stat_uid('u42.short'))
        self.assertIsNone(cores._stat_uid('u0'))
        self.assertIsNone(cores._stat_uid('u'))
        self.assertIsNone(cores._stat_uid('x1'))
        self.assertIsNone(cores._stat_uid(None))
        self.assertIsNone(cores._stat_uid('u' + '9' * 25))
        self.assertIsNone(cores._stat_uid('u\u0661'))

    def test_xray_diff_does_not_mutate_inputs_and_detects_client_and_limit_changes(self):
        s = _sample_settings()
        u1 = _sample_users(5)
        u2 = _sample_users(6)
        u2[0]['speed_mbps'] = 5  # adds lim1
        with mock.patch.object(system, 'doh_servers', return_value=[('1.1.1.1', 'cloudflare-dns.com')]), \
                mock.patch.object(shaper, 'active', return_value=True):
            c1 = cores.xray_config(s, u1)
            c2 = cores.xray_config(s, u2)
        snap1 = copy.deepcopy(c1)
        snap2 = copy.deepcopy(c2)

        diff = cores.xray_diff(c1, c2)
        self.assertIsNotNone(diff)
        added, removed, lim_added, lim_removed = diff
        self.assertEqual([c['email'] for c in added], ['u6'])
        self.assertEqual(removed, [])
        self.assertEqual(sorted(lim_added), ['lim1', 'lim6'])
        self.assertEqual(lim_removed, [])
        self.assertEqual(c1, snap1)
        self.assertEqual(c2, snap2)

    def test_tuic_user_diff_does_not_mutate_inputs_and_handles_add_remove(self):
        s = _sample_settings()
        u1 = _sample_users(4)
        u2 = _sample_users(5)
        u2[1]['hy2_pass'] = 'changed'
        with mock.patch.object(system, 'doh_servers', return_value=[('1.1.1.1', 'cloudflare-dns.com')]), \
                mock.patch.object(cores, 'quic_cert', return_value=('/tmp/c.pem', '/tmp/k.pem')), \
                mock.patch.object(shaper, 'active', return_value=True):
            c1 = cores.tuic_config(s, u1)
            c2 = cores.tuic_config(s, u2)
        snap1 = copy.deepcopy(c1)
        snap2 = copy.deepcopy(c2)

        diff = cores.tuic_user_diff(c1, c2)
        self.assertEqual(diff, (['u5'], ['u2']))
        self.assertEqual(c1, snap1)
        self.assertEqual(c2, snap2)

    def test_write_configs_skips_disabled_builders(self):
        s = _sample_settings(reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
        def _write(p, t, m, g=None):
            with open(p, 'w', encoding='utf-8') as f:
                f.write(t)

        with tempfile.TemporaryDirectory() as tmp:
            xray_path = os.path.join(tmp, 'xray.json')
            with mock.patch.object(paths, 'LIVE', False), \
                    mock.patch.object(paths, 'XRAY_CONFIG', xray_path), \
                    mock.patch.object(paths, 'write_atomic', side_effect=_write), \
                    mock.patch.object(cores, 'active_users', return_value=_sample_users(2)), \
                    mock.patch.object(system, 'doh_servers', return_value=[]), \
                    mock.patch.object(shaper, 'active', return_value=False), \
                    mock.patch.object(cores, 'hysteria_config', side_effect=AssertionError('should not run')), \
                    mock.patch.object(cores, 'tuic_config', side_effect=AssertionError('should not run')), \
                    mock.patch.object(cores, 'hysteria_accounts', side_effect=AssertionError('should not run')):
                changed = cores.write_configs(s)
            self.assertEqual(changed, [xray_path])

    def test_tuic_meter_single_pass_tracks_deltas_and_skips_malformed(self):
        s = _sample_settings()
        meter = cores.TuicMeter()
        base = {
            'uploadTotal': 100,
            'downloadTotal': 200,
            'connections': [
                {'id': 'c1', 'chains': ['u1'], 'upload': 40, 'download': 80},
                {'id': ['bad'], 'chains': ['u1'], 'upload': 999, 'download': 999},
                {'id': 'c2', 'chains': ['direct', 'u2'], 'upload': 60, 'download': 120},
            ],
        }
        self.assertTrue(meter.sample(s, data=base))
        self.assertIsNotNone(meter.last_busy)

        step = {
            'uploadTotal': 150,
            'downloadTotal': 300,
            'connections': [
                {'id': 'c1', 'chains': ['u1'], 'upload': 70, 'download': 130},
                {'id': 'c2', 'chains': ['direct', 'u2'], 'upload': 80, 'download': 170},
                {'id': 'c3', 'chains': ['direct'], 'upload': 5, 'download': 5},
            ],
        }
        self.assertTrue(meter.sample(s, data=step))
        self.assertEqual(meter.acc, {1: (30, 50), 2: (20, 50)})


if __name__ == '__main__':
    unittest.main()
