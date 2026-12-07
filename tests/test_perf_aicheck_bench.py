"""Tests for parallel aicheck.ip_info(), fast _clone_result() isolation, and lock-batched bench.download()."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from vps2vpn import aicheck, bench


class AicheckAndBenchPerfTest(unittest.TestCase):
    def test_ip_info_fetches_both_sources_in_parallel(self):
        def fake_req(url, **kwargs):
            time.sleep(0.08)
            if 'ipinfo.io' in url:
                return 200, {}, json.dumps({'country': 'SG', 'city': 'Singapore'}).encode(), url
            return 200, {}, json.dumps({'status': 'success', 'countryCode': 'SG', 'hosting': True}).encode(), url

        with mock.patch.object(aicheck, '_req', side_effect=fake_req):
            t0 = time.perf_counter()
            info = aicheck.ip_info()
            elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.14)
        self.assertEqual(info['country'], 'SG')
        self.assertEqual(info['city'], 'Singapore')
        self.assertEqual(info['kind'], 'hosting')

    def test_latest_clone_isolates_caller_mutations(self):
        sample = {
            'at': 1700000000,
            'country': 'JP',
            'ip': {'country': 'JP', 'city': 'Tokyo'},
            'sites': {k: {'status': 'ok', 'note': ''} for k in aicheck.SITES},
            'advice': ['ok'],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'aicheck.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(sample, f)
            with mock.patch.object(aicheck, 'FILE', path):
                with aicheck._latest_lock:
                    aicheck._latest_cache.clear()
                first = aicheck.latest()
                first['ip']['city'] = 'MUTATED'
                first['sites']['claude']['status'] = 'blocked'
                first['advice'].append('mutated')
                second = aicheck.latest()
        self.assertEqual(second['ip']['city'], 'Tokyo')
        self.assertEqual(second['sites']['claude']['status'], 'ok')
        self.assertEqual(second['advice'], ['ok'])

    def test_bench_download_multi_stream_counts_bytes_accurately(self):
        class FakeResp:
            def __init__(self):
                self.n = 0

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read1(self, size):
                self.n += 1
                if self.n <= 4:
                    return b'a' * 131072
                return b''

        # Deterministic clock: warm-up ends at 1.0, stop at 2.0, reads happen at 1.5
        calls = [0]

        def fake_clock():
            calls[0] += 1
            if calls[0] <= 1:
                return 0.0
            if calls[0] <= 20:
                return 1.5
            return 2.5

        diag = {}
        with mock.patch.object(bench, '_opener') as opener, \
                mock.patch.object(bench.time, 'perf_counter', side_effect=fake_clock):
            opener.return_value.open.side_effect = lambda *a, **k: FakeResp()
            rate = bench.download(streams=2, seconds=1, timeout=1, diagnostics=diag, url='https://example.com/dl')
        self.assertGreater(rate, 0)
        self.assertEqual(diag['measured_bytes'], diag['bytes'])
        self.assertTrue(diag['sample_valid'])


if __name__ == '__main__':
    unittest.main()
