"""Performance and correctness tests for cached route_plan/custom_file, parallel rules.refresh,
fast to_shadowrocket, stat-validated subscription.tls_info, and reusable monitor SSLContext:
python -m unittest tests.test_perf_rules_sub_monitor -v
"""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests import test_unit as tu  # noqa: F401 - initializes dev root
from vps2vpn import certs, db, monitor, paths, rules, subscription


class RulesPerformanceTests(unittest.TestCase):
    def test_route_plan_cache_is_mutation_safe_and_invalidates(self):
        rules._route_plan_cached.cache_clear()
        s = {'block_ads': True, 'ai_group': True, 'custom_direct': ['site%d.example' % i for i in range(200)]}
        p1 = rules.route_plan(s)
        self.assertEqual(rules._route_plan_cached.cache_info().misses, 1)
        p1.append(('sentinel', 'x', 'proxy'))  # caller mutation must never poison cache
        p2 = rules.route_plan(s)
        self.assertEqual(rules._route_plan_cached.cache_info().hits, 1)
        self.assertNotIn(('sentinel', 'x', 'proxy'), p2)
        p3 = rules.route_plan(dict(s, block_ads=False))
        self.assertEqual(rules._route_plan_cached.cache_info().misses, 2)
        self.assertNotEqual(p2, p3)

    def test_custom_file_cache_returns_identical_bytes_and_updates(self):
        rules._render_custom_file.cache_clear()
        entries = ['site%d.example' % i for i in range(rules.CUSTOM_INLINE_MAX + 5)]
        s = {'custom_direct': entries}
        digest = rules.custom_digest(entries)
        ct1, b1 = rules.custom_file(s, 'custom-direct', digest, 'txt')
        self.assertEqual(rules._render_custom_file.cache_info().misses, 1)
        ct2, b2 = rules.custom_file(s, 'custom-direct', digest, 'txt')
        self.assertEqual(rules._render_custom_file.cache_info().hits, 1)
        self.assertEqual((ct1, b1), (ct2, b2))
        self.assertIs(b1, b2)

        entries2 = entries + ['extra.example']
        s2 = {'custom_direct': entries2}
        digest2 = rules.custom_digest(entries2)
        _, b3 = rules.custom_file(s2, 'custom-direct', digest2, 'txt')
        self.assertIn(b'+.extra.example\n', b3)
        self.assertIsNone(rules.custom_file(s2, 'custom-direct', digest, 'txt'))

    def test_plain_domain_matches_reference_predicate(self):
        def ref(v):
            return bool(v) and not v.startswith('.') and all(c.isalnum() or c in '.-_' for c in v)

        samples = [
            '', '.', '.example.com', 'example.com', 'a_b-1.example.org',
            'example.com\n', 'bad,comma.com', 'bad space.com', '例子.中国',
            '.例子.中国', 'foo/bar', 'a\t.com',
        ]
        for s in samples:
            with self.subTest(s=s):
                self.assertEqual(rules._plain_domain(s), ref(s))

    def test_parallel_refresh_runs_concurrently_and_validates_payloads(self):
        active = [0]
        peak = [0]
        lock = threading.Lock()

        def fake_fetch(name, fmt):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            if name == 'ads' and fmt == 'clash':
                raise OSError('simulated mirror error')
            if name == 'cn' and fmt == 'singbox':
                return b'short'  # rejected (< 16 bytes)
            return b'valid-rule-payload-' + name.encode() + b'-' + fmt.encode()

        logs = []
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, 'RULES', tmp), \
                    mock.patch.object(rules, 'fetch_converted', side_effect=fake_fetch):
                ok = rules.refresh(log=logs.append)
            expected_total = len(rules.SETS) * len(rules.FORMATS)
            self.assertEqual(ok, expected_total - 2)
            self.assertGreaterEqual(peak[0], 2, 'rules.refresh must download concurrently')
            self.assertEqual(len(logs), 2)
            self.assertTrue(os.path.exists(os.path.join(tmp, 'private.mrs')))


class SubscriptionAndMonitorCacheTests(unittest.TestCase):
    def test_tls_info_stat_cache_hits_and_invalidates_on_change(self):
        subscription._CERT_INFO_CACHE.clear()
        with tempfile.TemporaryDirectory() as tmp:
            crt = os.path.join(tmp, 'cert.pem')
            with open(crt, 'w', encoding='utf-8') as f:
                f.write('PEM-V1')
            s = dict(db.settings(), domain='', public_host='198.51.100.1')
            with mock.patch.object(certs, 'trusted', return_value=False), \
                    mock.patch.object(certs, 'current', return_value=(crt, crt + '.key')), \
                    mock.patch.object(certs, 'fingerprint', side_effect=['aa' * 32, 'bb' * 32]) as fp:
                first = subscription.tls_info(s)
                second = subscription.tls_info(s)
                self.assertEqual(fp.call_count, 1)
                self.assertEqual(first, second)
                self.assertEqual(first['pem'], 'PEM-V1')
                # Mutating returned dict must not corrupt cached dict
                first['pem'] = 'MUTATED'
                self.assertEqual(subscription.tls_info(s)['pem'], 'PEM-V1')
                # Replacing cert file invalidates stat cache immediately
                with open(crt, 'w', encoding='utf-8') as f:
                    f.write('PEM-V2-LONGER')
                third = subscription.tls_info(s)
                self.assertEqual(fp.call_count, 2)
                self.assertEqual(third['pem'], 'PEM-V2-LONGER')
                self.assertEqual(third['pin'], 'bb' * 32)

    def test_monitor_ssl_context_reuses_default_and_honors_mock(self):
        c1 = monitor._ssl_context()
        c2 = monitor._ssl_context()
        self.assertIs(c1, c2)
        sentinel = object()
        with mock.patch.object(monitor.ssl, 'create_default_context', return_value=sentinel):
            self.assertIs(monitor._ssl_context(), sentinel)


if __name__ == '__main__':
    unittest.main()
