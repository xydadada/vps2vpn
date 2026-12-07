"""Tests for parallel hy2/tuic polling in abuse.scan and zero-churn aggregation in abuse.aggregate."""
import time
import unittest
from unittest import mock

from vps2vpn import abuse, cores


class AbusePerfTest(unittest.TestCase):
    def test_aggregate_flags_fanout_sweep_mail_and_shared(self):
        flows = []
        # User 1: SSH port sweep across SCAN_TARGETS distinct hosts
        for i in range(abuse.SCAN_TARGETS):
            flows.append((1, 'HOST-%d.EXAMPLE' % i, 22))
        # User 2: mail spam threshold
        for i in range(20):
            flows.append((2, 'mail.example', 587))
        # User 3: normal browsing, shared via online devices
        flows.append((3, None, 443))

        online = {
            3: {'ips': ['192.0.2.%d' % i for i in range(abuse.SHARED_IPS)], 'devices': abuse.SHARED_IPS},
            4: {'ips': ['198.51.100.1'], 'devices': 1},
        }
        rep = abuse.aggregate(flows, online)
        self.assertEqual(rep[1]['flags'], ['fanout'])
        self.assertEqual(rep[1]['targets'], abuse.SCAN_TARGETS)
        self.assertEqual(rep[2]['flags'], ['mail'])
        self.assertEqual(rep[2]['mail'], 20)
        self.assertEqual(rep[3]['flags'], ['shared'])
        self.assertEqual(rep[4]['streams'], 0)
        self.assertEqual(rep[4]['flags'], [])

    def test_scan_polls_hy2_and_tuic_in_parallel_preserving_coverage_order(self):
        settings = {'hy2_enabled': True, 'tuic_enabled': True, 'reality_enabled': False}

        def fake_hy2(s):
            time.sleep(0.08)
            return [{'auth': 'u1', 'req_addr': '192.0.2.10:443'}]

        def fake_tuic(s, timeout=3):
            time.sleep(0.08)
            return {'connections': [{'metadata': {'destinationPort': '443', 'host': 'example.test'}, 'uid': 2}]}

        with mock.patch.object(abuse, '_hy2_streams', side_effect=fake_hy2), \
                mock.patch.object(cores.TuicMeter, 'poll', side_effect=fake_tuic), \
                mock.patch.object(cores.TuicMeter, 'owner', side_effect=lambda c: c.get('uid')), \
                mock.patch.object(cores, 'online_detail', return_value={}):
            t0 = time.perf_counter()
            rep = abuse.scan(settings)
            elapsed = time.perf_counter() - t0

        self.assertLess(elapsed, 0.14)
        self.assertEqual(rep[1]['streams'], 1)
        self.assertEqual(rep[2]['streams'], 1)
        with abuse._last_lock:
            self.assertEqual(abuse._last['coverage'], ['hy2', 'tuic'])


if __name__ == '__main__':
    unittest.main()
