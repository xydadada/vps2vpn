"""Routing compared with the old panel's files (2026-12-06): python -m unittest tests.test_routing_1206 -v

R-08  Clash sniffs connections made to bare addresses (parse-pure-ip, force-dns-mapping), so an app that
      resolved a name itself still meets the name rules
R-03  Shadowrocket gives banks and payment names their real address (always-real-ip), like Clash's
      fake-ip-filter
R-09  Clash DNS gives no IPv6 answers (slow Chinese sites on poor home IPv6); IPv6 lines still work because
      they are written as addresses and IPv6 stays allowed
"""
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db, rules, subscription


class ClashDnsAndSniffer(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, reality_enabled=True, hy2_enabled=False, tuic_enabled=False,
                        public_host='192.0.2.1', public_ipv6='2001:db8::1', ipv6_nodes=True)
        self.conf = subscription.clash(db.settings(), db.user(db.add_user('a')), 'https://192.0.2.1:8443')

    def test_sniffer_reads_names_of_bare_addresses(self):
        sn = self.conf['sniffer']
        self.assertTrue(sn['enable'])
        self.assertTrue(sn['parse-pure-ip'])
        self.assertTrue(sn['force-dns-mapping'])

    def test_no_ipv6_answers_but_ipv6_lines_stay(self):
        self.assertFalse(self.conf['dns']['ipv6'])
        self.assertTrue(self.conf['ipv6'])
        v6 = [p for p in self.conf['proxies'] if ':' in str(p.get('server', ''))]
        self.assertTrue(v6)
        self.assertTrue(all(p['server'] == '2001:db8::1' for p in v6))


class ShadowrocketBanksRealAddress(tu.Base):
    def test_always_real_ip_lists_the_banks(self):
        db.set_settings(setup_done=True, reality_enabled=True, public_host='192.0.2.1')
        text = subscription.shadowrocket(db.settings(), db.user(db.add_user('a')), 'https://192.0.2.1:8443')
        line = next(x for x in text.splitlines() if x.startswith('always-real-ip = '))
        names = line.split(' = ', 1)[1].split(', ')
        for d in rules.BANK_DIRECT:
            self.assertIn(d, names)
            self.assertIn('*.' + d, names)
        head = text.split('[Proxy]')[0]
        self.assertIn(line, head)                       # in [General]


if __name__ == '__main__':
    import unittest
    unittest.main()
