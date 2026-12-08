"""Tests for UDP/QUIC sysctls, live fq switching, shaper egress qdisc, doctor live-qdisc check, Xray sockopt, and member routing UI polish."""
import io
import os
import subprocess
import unittest
from unittest import mock

from vps2vpn import cores, doctor, paths, shaper, system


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


class NetworkTuningAndFixesTest(unittest.TestCase):
    def test_sysctl_text_includes_quic_udp_and_tcp_tuning(self):
        text = system.sysctl_text(mem_mb=2048)
        for line in (
            'net.core.default_qdisc = fq',
            'net.ipv4.tcp_congestion_control = bbr',
            'net.core.optmem_max = 65536',
            'net.ipv4.udp_rmem_min = 16384',
            'net.ipv4.udp_wmem_min = 16384',
            'net.ipv4.tcp_window_scaling = 1',
            'net.ipv4.tcp_sack = 1',
        ):
            self.assertIn(line, text)

    def test_parse_live_qdisc_single_and_multiqueue_and_shaper(self):
        single = system.parse_live_qdisc('qdisc fq_codel 0: root refcnt 2 limit 10240p\n')
        self.assertEqual(single, {'root': 'fq_codel', 'handle': '0:', 'shaper': False, 'leaves': []})

        mq = system.parse_live_qdisc(
            'qdisc mq 8001: root\n'
            'qdisc fq_codel 8002: parent 8001:1 limit 10240p\n'
            'qdisc fq 8003: parent 8001:2 limit 10000p\n'
            'qdisc clsact ffff: parent ffff:fff1\n'
            'qdisc ingress ffff: parent ffff:fff1\n'
        )
        self.assertEqual(
            mq,
            {'root': 'mq', 'handle': '8001:', 'shaper': False, 'leaves': [('8001:1', 'fq_codel'), ('8001:2', 'fq')]},
        )

        shp = system.parse_live_qdisc(
            'qdisc htb 1a5: root refcnt 2 r2q 10 default 0x1\n'
            'qdisc fq 8004: parent 1a5:1 limit 10000p\n'
        )
        self.assertTrue(shp['shaper'])

    def test_apply_live_fq_replaces_stock_and_mq_leaves_only(self):
        cases = [
            ('pfifo_fast', ['qdisc pfifo_fast 0: root refcnt 2\n'], {},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'fq']], 'ok'),
            ('fq_codel', ['qdisc fq_codel 0: root refcnt 2\n'], {},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'fq']], 'ok'),
            ('already_fq', ['qdisc fq 0: root refcnt 2\n'], {}, [], 'ok'),
            ('mq_implicit_with_clsact_rebuilds_to_fq',
             ['qdisc mq 0: root\nqdisc fq_codel 0: parent :1\nqdisc fq 0: parent :2\nqdisc clsact ffff: parent ffff:fff1\n',
              'qdisc mq 8001: root\nqdisc fq 8002: parent 8001:1\nqdisc fq 8003: parent 8001:2\nqdisc clsact ffff: parent ffff:fff1\n'],
             {},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'mq']],
             'ok'),
            ('mq_implicit_noop_swaps_fq_then_mq',
             ['qdisc mq 0: root\nqdisc fq_codel 0: parent :1\n',
              'qdisc mq 8001: root\nqdisc fq_codel 8002: parent 8001:1\n',
              'qdisc mq 8003: root\nqdisc fq 8004: parent 8003:1\n'],
             {},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'mq'],
              ['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'fq'],
              ['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'mq']],
             'ok'),
            ('mq_implicit_root_mq_fail_falls_back_to_root_fq',
             ['qdisc mq 0: root\nqdisc fq_codel 0: parent :1\n',
              'qdisc fq 0: root\n'],
             {('root', 'mq'): 2},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'mq'],
              ['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'fq'],
              ['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'mq']],
             'ok'),
            ('mq_implicit_with_custom_leaf_kept',
             ['qdisc mq 0: root\nqdisc fq_codel 0: parent :1\nqdisc cake 0: parent :2\n'],
             {},
             [],
             'kept'),
            ('mq_nonzero_stock_only_swaps_fq_then_mq',
             ['qdisc mq 8001: root\nqdisc fq_codel 8002: parent 8001:1\nqdisc fq 8003: parent 8001:2\n',
              'qdisc mq 8004: root\nqdisc fq 8005: parent 8004:1\nqdisc fq 8006: parent 8004:2\n'],
             {},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'fq'],
              ['tc', 'qdisc', 'replace', 'dev', 'eth0', 'root', 'mq']],
             'ok'),
            ('mq_explicit_with_custom_leaf_preserves_custom',
             ['qdisc mq 8001: root\n'
              'qdisc fq_codel 8002: parent 8001:1\n'
              'qdisc cake 8003: parent 8001:2\n'
              'qdisc sfq 8004: parent 8001:3\n'],
             {},
             [['tc', 'qdisc', 'replace', 'dev', 'eth0', 'parent', '8001:1', 'fq'],
              ['tc', 'qdisc', 'replace', 'dev', 'eth0', 'parent', '8001:3', 'fq']],
             'ok'),
            ('shaper_htb', ['qdisc htb 1a5: root refcnt 2\nqdisc fq 10: parent 1a5:1\n'], {}, [], 'shaper'),
            ('custom_cake', ['qdisc cake 8001: root refcnt 2\n'], {}, [], 'kept'),
            ('noqueue', ['qdisc noqueue 0: root refcnt 2\n'], {}, [], 'kept'),
        ]
        for label, show_outputs, fail_map, want_cmds, want_res in cases:
            with self.subTest(label=label):
                cmds = []
                shows = iter(show_outputs)

                def fake_run(cmd, **_kwargs):
                    if cmd[:3] == ['tc', 'qdisc', 'show']:
                        out = next(shows)
                        return subprocess.CompletedProcess(cmd, 0, out, '')
                    if cmd[:3] == ['tc', 'qdisc', 'replace']:
                        cmds.append(cmd)
                        rc = fail_map.get(tuple(cmd[5:7]), 0)
                        return subprocess.CompletedProcess(cmd, rc, '', 'error' if rc else '')
                    return subprocess.CompletedProcess(cmd, 0, '', '')

                with mock.patch.object(paths, 'LIVE', True), \
                        mock.patch.object(system.shutil, 'which', return_value='/usr/sbin/tc'), \
                        mock.patch.object(system, 'default_dev', return_value='eth0'), \
                        mock.patch.object(system, 'run', side_effect=fake_run):
                    res = system.apply_live_fq()
                self.assertEqual(res, want_res)
                self.assertEqual(cmds, want_cmds)

    def test_tune_network_calls_apply_live_fq(self):
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(paths, 'write_atomic'), \
                mock.patch.object(system, 'sysctl_text', return_value='net.core.default_qdisc = fq\n'), \
                mock.patch.object(system, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as m_run, \
                mock.patch.object(system, 'apply_live_fq', return_value='ok') as m_fq:
            res = system.tune_network(True)
        self.assertEqual(res, 'ok')
        self.assertTrue(any(c.args[0] == ['sysctl', '-p', paths.SYSCTL_FILE] for c in m_run.call_args_list))
        m_fq.assert_called_once_with()

    def test_shaper_uses_fq_for_default_egress_and_fq_codel_elsewhere(self):
        text = shaper.script('eth0', {5: 20})
        self.assertIn('qdisc add dev eth0 parent 1a5:1 fq\n', text)
        self.assertIn('qdisc add dev v2vifb0 parent 1a5:1 fq_codel\n', text)
        self.assertIn('qdisc add dev eth0 parent 1a5:10 fq_codel\n', text)

    def test_doctor_kernel_detects_live_qdisc_mismatch_and_localized_zh(self):
        files = {
            '/proc/sys/net/core/default_qdisc': 'fq\n',
            '/proc/sys/net/core/rmem_max': str(16 << 20),
            '/proc/sys/net/core/wmem_max': str(16 << 20),
        }

        def fake_open(path, *args, **kwargs):
            if path in files:
                return io.StringIO(files[path])
            raise OSError('missing')

        bad_live = {'dev': 'eth0', 'root': 'mq', 'handle': '0:', 'shaper': False,
                    'leaves': [(':1', 'fq_codel'), (':2', 'fq')]}
        with mock.patch.object(system, 'bbr_active', return_value=True), \
                mock.patch.object(system, 'live_qdisc', return_value=bad_live), \
                mock.patch('builtins.open', side_effect=fake_open):
            res = doctor.kernel({})
        by_id = {r['id']: r for r in res}
        self.assertFalse(by_id['fq']['ok'])
        self.assertEqual(by_id['fq']['key'], 'fq_live_off')
        self.assertEqual(doctor.repair_for(by_id['fq']), 'tune')
        zh = {r['id']: r for r in doctor.localized(res, 'zh')}
        self.assertIn('eth0', zh['fq']['detail'])
        self.assertIn('fq_codel', zh['fq']['detail'])

        for live_ok in (
            {'dev': 'eth0', 'root': 'fq', 'handle': '0:', 'shaper': False, 'leaves': []},
            {'dev': 'eth0', 'root': 'htb', 'handle': '1a5:', 'shaper': True, 'leaves': []},
            {'dev': 'eth0', 'root': 'cake', 'handle': '8001:', 'shaper': False, 'leaves': []},
        ):
            with mock.patch.object(system, 'bbr_active', return_value=True), \
                    mock.patch.object(system, 'live_qdisc', return_value=live_ok), \
                    mock.patch('builtins.open', side_effect=fake_open):
                res_ok = {r['id']: r for r in doctor.kernel({})}
            self.assertTrue(res_ok['fq']['ok'])

    def test_xray_sockopt_and_hot_diff_compatibility(self):
        s = _sample_settings()
        u1 = [{'id': 1, 'uuid': '00000000-0000-0000-0000-000000000001', 'hy2_pass': 'pw1',
               'enabled': True, 'remote_id': None, 'throttled': False, 'speed_mbps': 10, 'throttled_mbps': 0}]
        u2 = u1 + [{'id': 2, 'uuid': '00000000-0000-0000-0000-000000000002', 'hy2_pass': 'pw2',
                    'enabled': True, 'remote_id': None, 'throttled': False, 'speed_mbps': 0, 'throttled_mbps': 0}]
        with mock.patch.object(system, 'doh_servers', return_value=[('1.1.1.1', 'cloudflare-dns.com')]), \
                mock.patch.object(shaper, 'active', return_value=True):
            c1 = cores.xray_config(s, u1)
            c2 = cores.xray_config(s, u2)
        in_opt = c1['inbounds'][0]['streamSettings']['sockopt']
        self.assertEqual(
            in_opt,
            {'tcpFastOpen': True, 'tcpKeepAliveIdle': 60, 'tcpKeepAliveInterval': 15, 'tcpUserTimeout': 30000},
        )
        direct_opt = c1['outbounds'][0]['streamSettings']['sockopt']
        self.assertNotIn('tcpFastOpen', direct_opt)
        self.assertEqual(direct_opt['tcpKeepAliveIdle'], 60)
        self.assertEqual(direct_opt['tcpKeepAliveInterval'], 15)
        self.assertEqual(direct_opt['tcpUserTimeout'], 30000)
        lim_opt = next(o for o in c1['outbounds'] if o['tag'] == 'lim1')['streamSettings']['sockopt']
        self.assertEqual(lim_opt['mark'], shaper.mark(1))
        self.assertEqual(lim_opt['tcpUserTimeout'], 30000)

        diff = cores.xray_diff(c1, c2)
        self.assertIsNotNone(diff)
        added, removed, lim_added, lim_removed = diff
        self.assertEqual([c['email'] for c in added], ['u2'])
        self.assertEqual((removed, lim_added, lim_removed), ([], {}, []))

    def test_member_routing_refreshes_follow_label_and_syncs_liquid_pill(self):
        js_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'vps2vpn', 'static', 'member.js')
        with open(js_path, encoding='utf-8') as f:
            js = f.read()
        self.assertIn('btns[0].textContent = followLabel();', js)
        self.assertIn("LiquidPill.mount(seg, 'button[aria-pressed=true]')", js)
        self.assertIn('LiquidPill.syncAll();', js)


if __name__ == '__main__':
    unittest.main()
