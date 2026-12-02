"""#313: the cores' user may not open new connections to private / special addresses (DNS rebinding of the
REALITY target or the Hysteria masquerade). No real nft is run here."""
import os
import tempfile
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cores, db, doctor, paths, system


S = {'hy2_auth_port': 10088, 'traffic_api_port': 10085, 'hy2_stats_port': 10086, 'tuic_api_port': 10085}


class EgressRules(unittest.TestCase):
    def test_ruleset_text(self):
        r = system.egress_rules(S, 995, ['127.0.0.53', '169.254.169.254', 'fe80::1'])
        # atomic replace: make sure the table exists, delete it, define it again
        self.assertTrue(r.startswith('table inet vps2vpn_egress\ndelete table inet vps2vpn_egress\n'
                                     'table inet vps2vpn_egress {\n'))
        self.assertIn('type filter hook output priority 0; policy accept;', r)
        self.assertIn('meta skuid != 995 accept', r)
        self.assertIn('ct state != new accept', r)
        self.assertIn('ip daddr 127.0.0.1 tcp dport { 10085, 10086, 10088 } accept', r)   # deduplicated
        for line in ('ip daddr 127.0.0.53 udp dport 53 accept', 'ip daddr 169.254.169.254 udp dport 53 accept',
                     'ip daddr 169.254.169.254 tcp dport 53 accept', 'ip6 daddr fe80::1 udp dport 53 accept'):
            self.assertIn(line, r)
        for net in ('10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16', '172.16.0.0/12',
                    '192.168.0.0/16', 'fc00::/7', 'fe80::/10', '::/127'):
            self.assertIn(net, r)
        self.assertNotIn('64:ff9b', r)              # NAT64 is how IPv6-only hosts reach the IPv4 internet
        # every exception comes before the rejects
        self.assertLess(r.rindex(' accept'), r.index(' reject'))
        self.assertEqual(r.count('{'), r.count('}'))

    def test_no_resolver_and_default_auth_port(self):
        r = system.egress_rules({'traffic_api_port': 10085}, 990, [])
        self.assertIn('tcp dport { 10085, 10088 } accept', r)
        self.assertNotIn('dport 53', r)

    def test_resolvers_from_resolv_conf(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'resolv.conf')
            with open(p, 'w') as f:
                f.write('# comment\nnameserver 127.0.0.53\nsearch example\nnameserver fe80::1%eth0\n'
                        'nameserver bogus\nnameserver 127.0.0.53\nnameserver 192.0.2.1\nnameserver 192.0.2.2\n')
            self.assertEqual(system.system_resolvers(p), ['127.0.0.53', 'fe80::1', '192.0.2.1'])
            self.assertEqual(system.system_resolvers(os.path.join(d, 'missing')), [])


class EgressApply(tu.Base):
    def tearDown(self):
        system._egress_failed = False
        super().tearDown()

    def test_not_live_does_nothing(self):
        with mock.patch.object(system.subprocess, 'run') as run:
            self.assertIsNone(system.egress_filter(db.settings()))
            run.assert_not_called()

    def test_no_nft_degrades(self):
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(system.shutil, 'which', return_value=None), \
                mock.patch.object(system.subprocess, 'run') as run:
            self.assertEqual(system.egress_filter(db.settings()), 'failed: nft is not installed')
            run.assert_not_called()
        self.assertTrue(system._egress_failed)

    def test_no_core_user_degrades(self):
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(system.shutil, 'which', return_value='/usr/sbin/nft'), \
                mock.patch('pwd.getpwnam', side_effect=KeyError('vps2vpn')), \
                mock.patch.object(system.subprocess, 'run') as run:
            self.assertTrue(system.egress_filter(db.settings()).startswith('failed: no vps2vpn user'))
            run.assert_not_called()

    def test_applies_and_persists_for_boot(self):
        ok = mock.Mock(returncode=0, stderr='')
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(system.shutil, 'which', return_value='/usr/sbin/nft'), \
                mock.patch('pwd.getpwnam', return_value=mock.Mock(pw_uid=995)), \
                mock.patch.object(system, 'system_resolvers', return_value=['169.254.169.254']), \
                mock.patch.object(system.subprocess, 'run', return_value=ok) as run, \
                mock.patch.object(system, '_persist_hopping') as persist:
            self.assertEqual(system.egress_filter(db.settings()), 'ok')
            script = run.call_args.kwargs['input']
            self.assertIn('meta skuid != 995 accept', script)
            self.assertIn('ip daddr 169.254.169.254 udp dport 53 accept', script)
            args = persist.call_args.args
            self.assertEqual(args[:3], (script, paths.NFT_EGRESS_FILE, paths.NFT_EGRESS_UNIT))
            self.assertIn('ExecStart=/usr/sbin/nft -f %s' % paths.NFT_EGRESS_FILE, args[3])
            self.assertIn('Before=vps2vpn-xray.service', args[3])
        failed = mock.Mock(returncode=1, stderr='Error: syntax')
        with mock.patch.object(paths, 'LIVE', True), \
                mock.patch.object(system.shutil, 'which', return_value='/usr/sbin/nft'), \
                mock.patch('pwd.getpwnam', return_value=mock.Mock(pw_uid=995)), \
                mock.patch.object(system.subprocess, 'run', return_value=failed), \
                mock.patch.object(system, '_persist_hopping') as persist:
            self.assertEqual(system.egress_filter(db.settings()), 'failed: Error: syntax')
            persist.assert_not_called()

    def test_apply_sets_up_the_filter(self):
        from tests.test_053 import Patched, _quiet_apply
        with Patched(_quiet_apply()), mock.patch.object(system, 'egress_filter', return_value='ok') as eg:
            cores.apply(force=True)
            eg.assert_called_once()

    def test_doctor_reports_missing_nft(self):
        with mock.patch.object(paths, 'LIVE', True), mock.patch.object(doctor.shutil, 'which', return_value=None):
            c, = doctor.egress_filter(db.settings())
        self.assertIsNone(c['ok'])
        self.assertEqual(c['key'], 'egress_nonft')
        self.assertIn('egress_filter', doctor.ZH_NAMES)
        self.assertIn('egress_nonft', doctor.ZH_DETAIL)
        self.assertEqual(doctor.egress_filter(db.settings()), [])        # not a live server


if __name__ == '__main__':
    unittest.main()
