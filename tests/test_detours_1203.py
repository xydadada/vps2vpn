"""Detour review of 2026-12-03 (server): traffic that went the long way round.
python -m unittest tests.test_detours_1203 -v

D-01  (#353) a Chinese site missing from every domain list goes direct in Clash: the last IP list may look the
      name up (through the proxy, remote resolver); the other IP lists still never do
D-02  (HISTORY R-1) "IPv6 first", a server's own setting, puts its IPv6 entries ahead of IPv4 in every
      fallback group: some carriers send IPv4 the long way round; names stay as they were
(the live removal of an Xray account is in test_features.FewerRestarts, and end to end in e2e_local)
"""
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db, subscription


class LastIpListResolves(tu.Base):
    """D-01"""

    def test_clash_cn_ip_resolves_other_ip_lists_do_not(self):
        db.set_settings(setup_done=True, reality_enabled=True, public_host='192.0.2.1')
        u = db.user(db.add_user('a'))
        conf = subscription.clash(db.settings(), u, 'https://192.0.2.1:8443')
        rules = conf['rules']
        cn_ip = [r for r in rules if r.startswith('RULE-SET,cn-ip,')]
        self.assertEqual(len(cn_ip), 1)
        self.assertFalse(cn_ip[0].endswith(',no-resolve'))
        self.assertEqual(rules.index(cn_ip[0]), len(rules) - 2)          # right before MATCH: last resort
        for name in ('private-ip', 'telegram-ip'):
            line = next(r for r in rules if r.startswith('RULE-SET,%s,' % name))
            self.assertTrue(line.endswith(',no-resolve'), line)
        # the lookup it may cause goes to the remote resolver through the proxy, never a Chinese one
        dns = conf['dns']
        self.assertTrue(dns['respect-rules'])
        self.assertTrue(all('223.5.5.5' not in x and '1.12.12.12' not in x for x in dns['nameserver']))


class Ipv6First(tu.Base):
    """D-02"""

    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, reality_enabled=True, hy2_enabled=True, tuic_enabled=False,
                        public_host='192.0.2.1', public_ipv6='2001:db8::1', ipv6_nodes=True, node_name='SG')
        self.u = db.user(db.add_user('a'))

    def names(self, **kv):
        db.set_settings(**kv)
        return [n['name'] for n in subscription.nodes(db.settings(), self.u)]

    def test_default_keeps_ipv4_first(self):
        self.assertEqual(self.names(), ['SG Hysteria2', 'SG Reality', 'SG Hysteria2 IPv6', 'SG Reality IPv6'])

    def test_ipv6_first_moves_ipv6_ahead_and_keeps_names(self):
        self.assertEqual(self.names(ipv6_first=True),
                         ['SG Hysteria2 IPv6', 'SG Reality IPv6', 'SG Hysteria2', 'SG Reality'])
        self.assertEqual(self.names(ipv6_first=True, tcp_first=True),
                         ['SG Reality IPv6', 'SG Hysteria2 IPv6', 'SG Reality', 'SG Hysteria2'])
        conf = subscription.clash(db.settings(), self.u, 'https://192.0.2.1:8443')
        auto = next(g for g in conf['proxy-groups'] if g['name'] == subscription.names(db.settings())['auto'])
        self.assertEqual(auto['type'], 'fallback')
        self.assertEqual(auto['proxies'][0], 'SG Reality IPv6')

    def test_joined_server_follows_its_own_setting(self):
        from vps2vpn import cluster
        info = cluster.public_info(dict(db.settings(), ipv6_first=True))
        self.assertIs(info['ipv6_first'], True)
        db.set_settings(servers=[{'id': 'ab12cd34', 'name': 'JP', 'enabled': True, 'info': dict(info, node_name='JP'),
                                  'idmap': {str(self.u['id']): 7}}])
        names = self.names()
        self.assertEqual(names[:4], ['SG Hysteria2', 'SG Reality', 'SG Hysteria2 IPv6', 'SG Reality IPv6'])
        self.assertEqual(names[4:], ['JP Hysteria2 IPv6', 'JP Reality IPv6', 'JP Hysteria2', 'JP Reality'])

    def test_settings_accept_the_switch(self):
        from vps2vpn import web
        self.assertEqual(web.validate_settings({'ipv6_first': True}, db.settings()), {'ipv6_first': True})
