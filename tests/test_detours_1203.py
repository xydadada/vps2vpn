"""Detour review of 2026-12-03 (server): traffic that went the long way round.
python -m unittest tests.test_detours_1203 -v

D-01  (#353) a Chinese site missing from every domain list goes direct in Clash: the last IP list may look the
      name up (through the proxy, remote resolver); the other IP lists still never do
D-02  (HISTORY R-1) a server that offers IPv4 and IPv6 copies of its lines lets the member's app measure which
      family is faster (url-test) instead of always taking IPv4 first; without IPv6 copies: fallback as before
D-03  Microsoft 365 (Office, Outlook, Teams) and iCloud go direct and are looked up by the Chinese resolver;
      personal OneDrive stays on the proxy; the owner's own proxy list still wins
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


class LinesMeasured(tu.Base):
    """D-02"""

    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, reality_enabled=True, hy2_enabled=True, tuic_enabled=False,
                        public_host='192.0.2.1', public_ipv6='2001:db8::1', node_name='SG', hy2_obfs='')
        self.u = db.user(db.add_user('a'))

    def groups(self):
        conf = subscription.clash(db.settings(), self.u, 'https://192.0.2.1:8443')
        return {g['name']: g for g in conf['proxy-groups']}

    def test_single_server(self):
        auto = subscription.names(db.settings())['auto']
        g = self.groups()[auto]
        self.assertEqual((g['type'], 'tolerance' in g), ('fallback', False))       # IPv4 only: protocol order
        db.set_settings(ipv6_nodes=True)
        g = self.groups()[auto]
        self.assertEqual((g['type'], g['tolerance']), ('url-test', subscription.LINE_TOLERANCE))
        self.assertEqual(g['proxies'], ['SG Hysteria2', 'SG Reality', 'SG Hysteria2 IPv6', 'SG Reality IPv6'])
        sr = subscription.shadowrocket(db.settings(), self.u, 'https://192.0.2.1:8443')
        self.assertIn('%s = url-test, SG Hysteria2, SG Reality, SG Hysteria2 IPv6, SG Reality IPv6, ' % auto, sr)

    def test_each_server_by_its_own_lines(self):
        from vps2vpn import cluster
        db.set_settings(ipv6_nodes=True)
        info = cluster.public_info(dict(db.settings(), ipv6_nodes=False, node_name='JP'))
        db.set_settings(servers=[{'id': 'ab12cd34', 'name': 'JP', 'enabled': True, 'info': info,
                                  'idmap': {str(self.u['id']): 7}}])
        g = self.groups()
        self.assertEqual(g['SG']['type'], 'url-test')
        self.assertEqual(g['JP']['type'], 'fallback')
        sr = subscription.shadowrocket(db.settings(), self.u, 'https://192.0.2.1:8443')
        self.assertIn('SG = url-test, ', sr)
        self.assertIn('JP = fallback, ', sr)


class ResolverFollows(tu.Base):
    """D-03 (#357): Hysteria and TUIC get another resolver when theirs stops answering."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from vps2vpn import cores, paths, system
        self.cores, self.system = cores, system
        db.set_settings(setup_done=True, reality_enabled=False, hy2_enabled=True, tuic_enabled=True)
        self.ok = [('1.1.1.1', 'cloudflare-dns.com'), ('8.8.8.8', 'dns.google')]
        self.alive = {'1.1.1.1', '8.8.8.8'}
        self.forgot = []

        def doh_servers(max_age=86400):
            return [x for x in self.ok if x[0] in self.alive]
        for p in (mock.patch.object(system, 'doh_servers', doh_servers),
                  mock.patch.object(system, 'doh_answers', lambda ip, name: ip in self.alive),
                  mock.patch.object(system, 'forget_doh', lambda: self.forgot.append(1))):
            p.start()
            self.addCleanup(p.stop)
        paths.ensure_dirs()
        self.write()

    def write(self):
        import json
        from vps2vpn import paths
        s = db.settings()
        for path, conf in ((paths.HY2_CONFIG, self.cores.hysteria_config(s, [])),
                           (paths.TUIC_CONFIG, self.cores.tuic_config(s, []))):
            with open(path, 'w') as f:
                json.dump(conf, f)

    def test_working_resolver_is_kept(self):
        self.assertEqual(self.cores._resolver_in_use(db.settings()), {'1.1.1.1'})
        self.assertFalse(self.cores.dns_drift())
        self.assertFalse(self.forgot)

    def test_dead_resolver_is_replaced(self):
        self.alive.discard('1.1.1.1')
        self.assertTrue(self.cores.dns_drift())
        self.write()                                    # what apply() then writes
        self.assertEqual(self.cores._resolver_in_use(db.settings()), {'8.8.8.8'})
        self.assertFalse(self.cores.dns_drift())

    def test_system_resolver_until_doh_answers_again(self):
        self.alive.clear()
        self.assertTrue(self.cores.dns_drift())
        self.write()
        self.assertEqual(self.cores._resolver_in_use(db.settings()), {''})
        self.assertFalse(self.cores.dns_drift())
        self.alive.add('8.8.8.8')
        self.assertTrue(self.cores.dns_drift())

    def test_no_quic_core_no_check(self):
        db.set_settings(hy2_enabled=False, tuic_enabled=False)
        self.alive.clear()
        self.assertFalse(self.cores.dns_drift())


class OfficeCloudDirect(tu.Base):
    """D-03"""

    def test_direct_before_the_foreign_list(self):
        from vps2vpn import rules
        plan = rules.route_plan(db.settings())
        foreign = plan.index(('set', 'proxy', 'proxy'))
        for d in ('outlook.com', 'office.com', 'teams.microsoft.com', 'login.live.com', 'icloud.com'):
            self.assertLess(plan.index(('suffix', d, 'cn')), foreign, d)
        for d in ('live.com', 'onedrive.com', 'skype.com'):
            self.assertNotIn(('suffix', d, 'cn'), plan)
        self.assertIn(('outlook.com', 'local'), rules.dns_plan(db.settings()))
        db.set_settings(setup_done=True, reality_enabled=True, public_host='192.0.2.1')
        u = db.user(db.add_user('a'))
        s = db.settings()
        cn = subscription.names(s)['cn']
        self.assertIn('DOMAIN-SUFFIX,icloud.com,%s' % cn, subscription.clash(s, u, 'https://192.0.2.1:8443')['rules'])

    def test_owner_proxy_list_wins(self):
        from vps2vpn import rules
        plan = rules.route_plan(dict(db.settings(), custom_proxy=['icloud.com']))
        self.assertIn(('suffix', 'icloud.com', 'proxy'), plan)
        self.assertNotIn(('suffix', 'icloud.com', 'cn'), plan)
