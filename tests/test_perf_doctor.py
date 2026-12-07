"""Tests for parallel doctor.run_all(), batched services(), and fq/wmem_max kernel checks."""
import io
import time
import unittest
from unittest import mock

from vps2vpn import cores, db, doctor, system


class DoctorPerfAndNetworkChecksTest(unittest.TestCase):
    def test_services_batches_unit_queries(self):
        s = {'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': True}
        seen = []

        def fake_units_active(units, max_age=2.0):
            seen.append((list(units), max_age))
            return {u: True for u in units}

        with mock.patch.object(system, 'units_active', side_effect=fake_units_active):
            res = doctor.services(s)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], ['vps2vpn', cores.XRAY_UNIT, cores.HY2_UNIT, cores.TUIC_UNIT])
        self.assertEqual(seen[0][1], 0)
        self.assertEqual([r['id'] for r in res], ['service_panel', 'service_xray', 'service_hysteria', 'service_tuic'])
        self.assertTrue(all(r['ok'] is True for r in res))

    def test_run_all_executes_checks_in_parallel_preserving_order_and_isolation(self):
        def slow(cid):
            def _fn(*_args):
                time.sleep(0.06)
                return [doctor._check(cid, True, 'ok')]
            return _fn

        def boom(*_args):
            time.sleep(0.06)
            raise RuntimeError('probe crashed')

        s = {'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': False}
        with mock.patch.object(db, 'settings', return_value=s), \
                mock.patch.object(doctor, 'services', side_effect=slow('svc')), \
                mock.patch.object(doctor, 'reality_handshake', side_effect=slow('reality')), \
                mock.patch.object(doctor, 'hysteria_api', side_effect=boom), \
                mock.patch.object(doctor, 'udp_listening', side_effect=slow('udp')), \
                mock.patch.object(doctor, 'port_hopping', side_effect=slow('hop')), \
                mock.patch.object(doctor, 'egress_filter', side_effect=slow('egress')), \
                mock.patch.object(doctor, 'certificate', side_effect=slow('cert')), \
                mock.patch.object(doctor, 'kernel', side_effect=slow('kern')), \
                mock.patch.object(doctor, 'core_processes', side_effect=slow('proc')), \
                mock.patch.object(doctor, 'clock', side_effect=slow('clk')), \
                mock.patch.object(doctor, 'outbound', side_effect=slow('out')), \
                mock.patch.object(doctor, 'resources', side_effect=slow('res')), \
                mock.patch.object(doctor, 'versions', side_effect=slow('ver')), \
                mock.patch.object(doctor, 'rule_mirror', side_effect=slow('rules')), \
                mock.patch.object(doctor, 'speed_limits', side_effect=slow('lim')), \
                mock.patch.object(doctor, 'forwards', side_effect=slow('fwd')), \
                mock.patch.object(doctor, 'legacy_compat', side_effect=slow('leg')), \
                mock.patch.object(doctor, 'public_address', side_effect=slow('addr')):
            t0 = time.perf_counter()
            res = doctor.run_all()
            elapsed = time.perf_counter() - t0

        # 18 checks x 60 ms = 1.08 s sequentially; 8 workers finish in ~0.18-0.35 s
        self.assertLess(elapsed, 0.55)
        self.assertEqual(
            [r['id'] for r in res],
            ['svc', 'reality', 'hysteria_api', 'udp', 'hop', 'egress', 'cert', 'kern', 'proc',
             'clk', 'out', 'res', 'ver', 'rules', 'lim', 'fwd', 'leg', 'addr'],
        )
        self.assertIsNone(res[2]['ok'])
        self.assertEqual(res[2]['key'], 'check_failed')

    def test_kernel_checks_fq_qdisc_and_wmem_max_with_repairs_and_zh(self):
        files = {
            '/proc/sys/net/core/default_qdisc': 'pfifo_fast\n',
            '/proc/sys/net/core/rmem_max': str(16 << 20),
            '/proc/sys/net/core/wmem_max': str(212992),
        }

        def fake_open(path, *args, **kwargs):
            if path in files:
                return io.StringIO(files[path])
            raise OSError('missing')

        with mock.patch.object(system, 'bbr_active', return_value=True), \
                mock.patch('builtins.open', side_effect=fake_open):
            res = doctor.kernel({})
        by_id = {r['id']: r for r in res}
        self.assertTrue(by_id['bbr']['ok'])
        self.assertFalse(by_id['fq']['ok'])
        self.assertEqual(doctor.repair_for(by_id['fq']), 'tune')
        self.assertFalse(by_id['udp_buffers']['ok'])
        self.assertEqual(by_id['udp_buffers']['key'], 'rmem_wmem')
        self.assertEqual(doctor.repair_for(by_id['udp_buffers']), 'tune')

        zh = {r['id']: r for r in doctor.localized(res, 'zh')}
        self.assertIn('pfifo_fast', zh['fq']['detail'])
        self.assertIn('发送缓冲区', zh['udp_buffers']['detail'])

        files['/proc/sys/net/core/default_qdisc'] = 'fq\n'
        files['/proc/sys/net/core/wmem_max'] = str(16 << 20)
        with mock.patch.object(system, 'bbr_active', return_value=True), \
                mock.patch('builtins.open', side_effect=fake_open):
            res_ok = {r['id']: r for r in doctor.kernel({})}
        self.assertTrue(res_ok['fq']['ok'])
        self.assertTrue(res_ok['udp_buffers']['ok'])


if __name__ == '__main__':
    unittest.main()
