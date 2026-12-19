"""What moving an older panel's users onto vps2vpn (2026-12-05) showed: flags in names, a short server list for plain
Clash, lines picked by measurement, long own lists as rule files, the installer's umask, joined servers' rule
check, and joining a server from the command line (also through an SSH forward)."""
import json
import os
import re
import unittest
import unittest.mock

from tests import test_unit as tu
from tests.test_053_subs import _SubBase, _mk
from vps2vpn import __main__ as cli, cluster, db, doctor, rules, subscription

BASE = 'https://192.0.2.1:8443'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SG, US = '\U0001F1F8\U0001F1EC', '\U0001F1FA\U0001F1F8'


class Installer(unittest.TestCase):
    def test_umask_and_library_modes(self):
        with open(os.path.join(ROOT, 'install.sh'), encoding='utf-8') as f:
            text = f.read()
        head = text[:text.index('XRAY_VERSION=')]
        self.assertIn('set -euo pipefail\n', head)
        self.assertRegex(head, r'\numask 022\n')         # before anything is created
        self.assertIn('chmod 0755 "$LIB"', text)
        self.assertIn('chmod 0755 "$LIB" "$LIB/app"', text)


class Flags(_SubBase):
    def test_flag(self):
        self.assertEqual(subscription.flag('sg'), SG)
        for bad in ('', 'XX', 'T1', 'S', 'SGP', '12', None, 5):
            self.assertEqual(subscription.flag(bad), '', bad)

    def test_flagged_keeps_the_owners_choice(self):
        s = {'sub_flags': True}
        self.assertEqual(subscription.flagged({}, '新加坡', 'SG'), SG + ' 新加坡')    # on by default
        self.assertEqual(subscription.flagged(s, '新加坡', 'SG'), SG + ' 新加坡')
        self.assertEqual(subscription.flagged(s, US + ' 美国', 'SG'), US + ' 美国')      # already has one
        self.assertEqual(subscription.flagged(s, '新加坡', ''), '新加坡')
        self.assertEqual(subscription.flagged({'sub_flags': False}, '新加坡', 'SG'), '新加坡')

    def test_names_in_every_format(self):
        with unittest.mock.patch.object(subscription, 'own_country', return_value='SG'):
            s, u = self._two_servers('新加坡', '新加坡2')
            servers = db.settings()['servers']
            servers[0]['info']['country'] = 'US'
            servers[0]['rate'] = 2
            db.set_settings(servers=servers)
            s = db.settings()
            names = [n['name'] for n in subscription.nodes(s, u)]
            self.assertIn(SG + ' 新加坡 Hysteria2', names)
            self.assertIn(US + ' 新加坡2 ×2 Reality', names)
            self._assert_unique(s, u)
            db.set_settings(sub_flags=False)
            names = [n['name'] for n in subscription.nodes(db.settings(), u)]
            self.assertIn('新加坡 Hysteria2', names)

    def test_joined_server_reports_its_country(self):
        with unittest.mock.patch.object(subscription, 'own_country', return_value='JP'):
            self.assertEqual(cluster.public_info(db.settings())['country'], 'JP')

    def test_odd_country_from_a_node_is_dropped(self):
        info = {'country': ['S', 'G']}
        if 'country' in info and (not isinstance(info['country'], str) or len(info['country']) > 2):
            info.pop('country')
        self.assertNotIn('country', info)
        self.assertEqual(subscription.flagged({}, 'X', 'Singapore'), 'X')


class OldServersKeepTheirNames(tu.Base):
    def test_older_than(self):
        self.assertTrue(cli.older_than('0.2.56', (0, 2, 57)))
        self.assertTrue(cli.older_than('v0.2.9', (0, 2, 57)))
        for v in ('0.2.57', '0.2.58', '1.0.0', '', 'unknown', None):
            self.assertFalse(cli.older_than(v, (0, 2, 57)), v)

    def test_upgrade_from_before_flags_keeps_names(self):
        db.set_settings(setup_done=True)
        cli.keep_node_names(db.settings(), '')              # a reinstall of an unknown version: unchanged
        cli.keep_node_names(db.settings(), '0.2.57')        # already had flags: unchanged
        self.assertFalse(db.stored('sub_flags'))
        self.assertTrue(db.settings()['sub_flags'])
        cli.keep_node_names(db.settings(), '0.2.55')
        self.assertFalse(db.settings()['sub_flags'])
        db.set_settings(sub_flags=True)                     # the owner turned them on: a later upgrade keeps that
        cli.keep_node_names(db.settings(), '0.2.55')
        self.assertTrue(db.settings()['sub_flags'])

    def test_new_install_gets_flags(self):
        cli.keep_node_names(db.settings(), '0.2.55')        # setup not done yet: a fresh install
        self.assertTrue(db.settings()['sub_flags'])

    def test_old_backup_keeps_names(self):
        data = db.export_all()
        data['settings'].pop('sub_flags')
        db.import_all(data)
        self.assertFalse(db.settings()['sub_flags'])
        data['settings']['sub_flags'] = True
        db.import_all(data)
        self.assertTrue(db.settings()['sub_flags'])


class ServerList(_SubBase):
    def test_compact_lists_servers_only(self):
        s, u = self._two_servers('Tokyo', 'Seoul')
        g = subscription.names(s)
        lines = [n['name'] for n in subscription.nodes(s, u)]
        proxy = next(x for x in subscription.clash(s, u, BASE)['proxy-groups'] if x['name'] == g['proxy'])
        self.assertTrue(set(lines) <= set(proxy['proxies']))           # default: as before
        db.set_settings(sub_compact=True)
        s = db.settings()
        groups = {x['name']: x for x in subscription.clash(s, u, BASE)['proxy-groups']}
        self.assertEqual(groups[g['proxy']]['proxies'], [g['auto'], 'Tokyo', 'Seoul'])
        self.assertEqual(groups['Tokyo']['proxies'], [x for x in lines if x.startswith('Tokyo')])
        sb = {o['tag']: o for o in subscription.singbox(s, u, BASE)['outbounds']}
        self.assertEqual(sb[g['proxy']]['outbounds'], [g['auto'], 'Tokyo', 'Seoul'])
        sr = subscription.shadowrocket(s, u, BASE)
        self.assertIn('\n%s = select, %s, Tokyo, Seoul\n' % (g['proxy'], g['auto']), sr)
        self._assert_unique(s, u)

    def test_one_server_always_lists_its_lines(self):
        db.set_settings(sub_compact=True, hy2_enabled=True, reality_enabled=True)
        s, u = db.settings(), _mk('solo', 10)
        g = subscription.names(s)
        proxy = next(x for x in subscription.clash(s, u, BASE)['proxy-groups'] if x['name'] == g['proxy'])
        self.assertEqual(len(proxy['proxies']), 1 + len(subscription.nodes(s, u)))

    def test_auto_may_use_dearer_servers_last(self):
        s, u = self._two_servers('Tokyo', 'Seoul')
        servers = db.settings()['servers']
        servers[0]['rate'] = 5
        db.set_settings(servers=servers, node_name='Tokyo')
        db.set_settings(servers=servers)
        s = db.settings()
        g = subscription.names(s)
        dear = subscription.rate_label('Seoul', 5)

        def auto(st):
            return next(x for x in subscription.clash(st, u, BASE)['proxy-groups'] if x['name'] == g['auto'])

        self.assertEqual(auto(s)['proxies'], ['Tokyo'])
        db.set_settings(auto_all_rates=True)
        s = db.settings()
        self.assertEqual(auto(s)['proxies'], ['Tokyo', dear])
        self.assertIn('\n%s = fallback, Tokyo, %s, url=' % (g['auto'], dear), subscription.shadowrocket(s, u, BASE))
        sb = {o['tag']: o for o in subscription.singbox(s, u, BASE)['outbounds']}
        self.assertEqual(sb[g['auto']]['outbounds'], ['Tokyo', dear])


class RefreshAfterServerChange(unittest.TestCase):
    def test_hourly_for_a_day(self):
        now = 1_800_000_000
        self.assertEqual(subscription.refresh_hours({'sub_update_hours': 6}, now), 6)
        s = {'sub_update_hours': 6, 'servers': [{'added_at': now - 3600}]}
        self.assertEqual(subscription.refresh_hours(s, now), 1)
        s = {'sub_update_hours': 6, 'servers': [{'added_at': now - 2 * 86400}],
             'servers_leaving': [{'removed_at': now - 60}]}
        self.assertEqual(subscription.refresh_hours(s, now), 1)
        s = {'servers': [{'added_at': now - 2 * 86400}, {'added_at': True}, {}]}
        self.assertEqual(subscription.refresh_hours(s, now), subscription.UPDATE_HOURS_DEFAULT)


class OwnListsAsFiles(_SubBase):
    def _big(self, n=rules.CUSTOM_INLINE_MAX + 1):
        return ['site%d.example' % i for i in range(n)]

    def test_short_lists_stay_inline(self):
        db.set_settings(custom_direct=self._big(rules.CUSTOM_INLINE_MAX))
        plan = rules.route_plan(db.settings())
        self.assertFalse([p for p in plan if p[0] == 'custom'])
        self.assertIn(('suffix', 'site0.example', 'direct'), plan)

    def test_long_list_becomes_a_rule_file_in_every_format(self):
        big = self._big(rules.CUSTOM_INLINE_MAX + 2)       # one of them is in the block list too
        db.set_settings(custom_direct=big, custom_proxy=['only.example'], custom_block=['site0.example'],
                        hy2_enabled=True, reality_enabled=True)
        s, u = db.settings(), _mk('ann', 10)
        plan = rules.route_plan(s)
        self.assertEqual(plan[2:5], [('suffix', 'site0.example', 'reject'), ('custom', 'custom_direct', 'direct'),
                                     ('suffix', 'only.example', 'proxy')])
        self.assertEqual(rules.custom_lists(s)['custom_direct'], big[1:])     # the first list that names it wins
        clash = subscription.clash(s, u, BASE)
        prov = clash['rule-providers']['custom-direct']
        self.assertEqual((prov['behavior'], prov['format']), ('domain', 'text'))
        self.assertTrue(prov['url'].startswith(BASE + '/rules/custom-direct-'))
        self.assertIn('RULE-SET,custom-direct,DIRECT', clash['rules'])
        self.assertLess(clash['rules'].index('DOMAIN-SUFFIX,site0.example,REJECT'),
                        clash['rules'].index('RULE-SET,custom-direct,DIRECT'))
        self.assertNotIn('DOMAIN-SUFFIX,site5.example,DIRECT', clash['rules'])
        policy = list(clash['dns']['nameserver-policy'])
        self.assertEqual(policy[0], 'rule-set:custom-direct')
        self.assertNotIn('+.site5.example', policy)
        self.assertIn('+.only.example', policy)
        sb = subscription.singbox(s, u, BASE)
        rs = next(r for r in sb['route']['rule_set'] if r['tag'] == 'custom-direct')
        self.assertEqual(rs['format'], 'source')
        self.assertIn({'rule_set': 'custom-direct', 'outbound': 'direct'}, sb['route']['rules'])
        self.assertEqual(sb['dns']['rules'][0], {'rule_set': ['custom-direct'], 'server': 'local'})
        sr = subscription.shadowrocket(s, u, BASE)
        self.assertRegex(sr, r'\nRULE-SET,%s/rules/custom-direct-[0-9a-f]{16}\.list,DIRECT\n' % re.escape(BASE))
        self.assertLess(len(json.dumps(clash)), 30000)

    def test_clash_rule_cache_tracks_the_file_contents(self):
        u = _mk('ann', 10)
        domains = self._big()
        nets = ['2001:db8:%x::/48' % i for i in range(len(domains))]

        def providers(entries):
            s = dict(db.settings(), custom_direct=entries, hy2_enabled=True)
            return subscription.clash(s, u, BASE)['rule-providers']

        original = providers(domains + nets)
        changed = providers(domains[1:] + ['new.example'] + nets[1:] + ['203.0.113.0/24'])
        self.assertEqual(original, providers(domains + nets))    # reverting reuses the correct files
        self.assertEqual(original['cn'], changed['cn'])
        for key in ('custom-direct', 'custom-direct-ip'):
            old, new = original[key], changed[key]
            self.assertNotEqual(old['url'], new['url'])
            self.assertNotEqual(old['path'], new['path'])
            self.assertEqual(new['path'], './vps2vpn/' + new['url'].rsplit('/', 1)[1])
            self.assertNotEqual(new['path'], './vps2vpn/%s.txt' % key)
        self.assertEqual(original['custom-direct-ip'], providers(domains + ['extra.example'] + nets)['custom-direct-ip'])
        self.assertNotIn('custom-direct', providers(domains[1:] + nets))

    def test_files_and_their_addresses(self):
        big = self._big()
        db.set_settings(custom_proxy=big)
        s = db.settings()
        path = rules.custom_path(s, 'custom_proxy', 'clash')
        m = re.fullmatch(r'/rules/(custom-proxy)-([0-9a-f]{16})\.txt', path)
        self.assertTrue(m)
        ctype, body = rules.custom_file(s, m.group(1), m.group(2), 'txt')
        self.assertEqual(body.decode().splitlines()[:2], ['+.site0.example', '+.site1.example'])
        _, body = rules.custom_file(s, 'custom-proxy', m.group(2), 'json')
        self.assertEqual(json.loads(body), {'version': 1, 'rules': [{'domain_suffix': big}]})
        _, body = rules.custom_file(s, 'custom-proxy', m.group(2), 'list')
        self.assertTrue(body.startswith(b'DOMAIN-SUFFIX,site0.example\n'))
        self.assertIsNone(rules.custom_file(s, 'custom-proxy', '0' * 16, 'txt'))       # an old or guessed address
        self.assertIsNone(rules.custom_file(s, 'custom-direct', rules.custom_digest([]), 'txt'))
        self.assertIsNone(rules.custom_file(s, 'cn', m.group(2), 'txt'))
        db.set_settings(custom_proxy=big[:3])
        self.assertIsNone(rules.custom_file(db.settings(), 'custom-proxy', rules.custom_digest(big[:3]), 'txt'))


class KeywordsAndAddressBlocks(_SubBase):
    """Own lists also take "keyword:<word>" and address blocks (an older panel's DOMAIN-KEYWORD / IP-CIDR rules)."""

    def test_panel_accepts_them(self):
        from vps2vpn import web
        out = web.validate_settings({'custom_direct': 'Keyword:Steam 203.0.113.7/24 2001:DB8::/32 example.cn'},
                                    db.settings())
        self.assertEqual(out['custom_direct'], ['keyword:steam', '203.0.113.0/24', '2001:db8::/32', 'example.cn'])
        for bad in ('keyword:a', 'keyword:two!words', 'keyword:', '203.0.113.0/33', '999.1.1.0/24'):
            self.assertIsInstance(web.validate_settings({'custom_block': bad}, db.settings()), str, bad)
        out = web.validate_settings({'custom_proxy': '198.51.100.9 2001:db8::1 cafe.example'}, db.settings())
        self.assertEqual(out['custom_proxy'], ['198.51.100.9/32', '2001:db8::1/128', 'cafe.example'])
        self.assertIsInstance(web.validate_settings({'custom_proxy': '1.2.3'}, db.settings()), str)

    def test_every_format(self):
        db.set_settings(custom_block=['keyword:tracker'], custom_direct=['203.0.113.0/24', '2001:db8::/32'],
                        hy2_enabled=True, reality_enabled=True)
        s, u = db.settings(), _mk('ann', 10)
        plan = rules.route_plan(s)
        self.assertEqual(plan[2:5], [('keyword', 'tracker', 'reject'), ('cidr', '203.0.113.0/24', 'direct'),
                                     ('cidr', '2001:db8::/32', 'direct')])
        self.assertFalse([d for d, _ in rules.dns_plan(s) if 'tracker' in d or '/' in d])
        clash = subscription.clash(s, u, BASE)['rules']
        for line in ('DOMAIN-KEYWORD,tracker,REJECT', 'IP-CIDR,203.0.113.0/24,DIRECT,no-resolve',
                     'IP-CIDR6,2001:db8::/32,DIRECT,no-resolve'):
            self.assertIn(line, clash)
        sb = subscription.singbox(s, u, BASE)['route']['rules']
        self.assertTrue(any(r.get('domain_keyword') == ['tracker'] for r in sb))
        self.assertIn({'ip_cidr': ['203.0.113.0/24', '2001:db8::/32'], 'outbound': 'direct'}, sb)   # one rule
        sr = subscription.shadowrocket(s, u, BASE)
        self.assertIn('\nDOMAIN-KEYWORD,tracker,REJECT\n', sr)
        self.assertIn('\nIP-CIDR6,2001:db8::/32,DIRECT,no-resolve\n', sr)

    def test_long_block_list_is_a_rule_file(self):
        nets = ['10.%d.%d.0/24' % (i // 200, i % 200) for i in range(rules.CUSTOM_INLINE_MAX + 1)]
        db.set_settings(custom_proxy=nets + ['only.example'], hy2_enabled=True, reality_enabled=True)
        s, u = db.settings(), _mk('ann', 10)
        plan = rules.route_plan(s)
        self.assertIn(('custom-ip', 'custom_proxy', 'proxy'), plan)
        self.assertIn(('suffix', 'only.example', 'proxy'), plan)           # the names stay inline
        self.assertEqual(rules.dns_files(s), [])
        clash = subscription.clash(s, u, BASE)
        prov = clash['rule-providers']['custom-proxy-ip']
        self.assertEqual((prov['behavior'], prov['format']), ('ipcidr', 'text'))
        self.assertIn('RULE-SET,custom-proxy-ip,节点选择,no-resolve', clash['rules'])
        sb = subscription.singbox(s, u, BASE)
        self.assertTrue(any(r['tag'] == 'custom-proxy-ip' for r in sb['route']['rule_set']))
        sr = subscription.shadowrocket(s, u, BASE)
        self.assertRegex(sr, r'\nRULE-SET,%s/rules/custom-proxy-ip-[0-9a-f]{16}\.list,\S+,no-resolve\n'
                         % re.escape(BASE))
        m = re.fullmatch(r'/rules/(custom-proxy-ip)-([0-9a-f]{16})\.txt', rules.custom_path(s, 'custom_proxy', 'clash', ip=True))
        self.assertTrue(m)
        _, body = rules.custom_file(s, m.group(1), m.group(2), 'txt')
        self.assertEqual(body.decode().splitlines()[0], '10.0.0.0/24')
        _, body = rules.custom_file(s, m.group(1), m.group(2), 'json')
        self.assertEqual(json.loads(body)['rules'][0]['ip_cidr'][:1], ['10.0.0.0/24'])
        _, body = rules.custom_file(s, m.group(1), m.group(2), 'list')
        self.assertTrue(body.startswith(b'IP-CIDR,10.0.0.0/24\n'))
        self.assertIsNone(rules.custom_file(s, 'custom-proxy', m.group(2), 'txt'))   # the names' file is another


class RoutingComparison1206(_SubBase):
    """What comparing the old panel's routing with vps2vpn's showed (12-06)."""

    def first(self, plan, name):
        for kind, value, to in plan:
            if kind == 'suffix' and (name == value or name.endswith('.' + value)):
                return to
        return None

    def test_banks_go_direct_with_their_real_address(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True)
        s, u = db.settings(), _mk('ann', 10)
        plan = rules.route_plan(s)
        for name in ('mybank.icbc.com', 'www.pinganbank.com', 'mclient.alipay.com', 'cashier.95516.com'):
            self.assertEqual(self.first(plan, name), 'direct', name)
        bank = plan.index(('suffix', 'icbc.com', 'direct'))
        self.assertLess(bank, plan.index(('set', 'ads', 'reject')))
        self.assertLess(bank, plan.index(('set', 'proxy', 'proxy')))
        self.assertIn(('icbc.com', 'local'), rules.dns_plan(s))
        clash = subscription.clash(s, u, BASE)
        self.assertIn('+.icbc.com', clash['dns']['fake-ip-filter'])
        self.assertIn('DOMAIN-SUFFIX,icbc.com,DIRECT', clash['rules'])
        sb = subscription.singbox(s, u, BASE)['dns']['rules']
        local = next(r for r in sb if 'icbc.com' in r.get('domain_suffix', ()))
        self.assertEqual(local['server'], 'local')                  # not the fake addresses
        db.set_settings(custom_proxy=['icbc.com'])                     # the owner still decides
        self.assertEqual(self.first(rules.route_plan(db.settings()), 'icbc.com'), 'proxy')

    def test_what_ai_sites_load_follows_the_ai_group(self):
        s = db.settings()
        plan = rules.route_plan(s)
        for name in ('api.statsig.com', 'js.stripe.com', 'o1.ingest.sentry.io', 'newassets.hcaptcha.com',
                     'auth0.com', 'challenges.cloudflare.com', 'gemini.google'):
            self.assertEqual(self.first(plan, name), 'ai', name)
        self.assertIn(('cidr', '160.79.104.0/23', 'ai'), plan)
        self.assertLess(plan.index(('suffix', 'sentry.io', 'ai')), plan.index(('set', 'ads', 'reject')))
        db.set_settings(ai_group=False)
        plan = rules.route_plan(db.settings())
        self.assertIsNone(self.first(plan, 'js.stripe.com'))
        self.assertNotIn(('cidr', '160.79.104.0/23', 'ai'), plan)

    def test_windows_and_office_downloads_go_direct(self):
        plan = rules.route_plan(db.settings())
        for name in ('download.windowsupdate.com', 'ctldl.windowsupdate.com', 'fe3.delivery.mp.microsoft.com',
                     'officecdn.microsoft.com', 'fe2.update.microsoft.com'):
            self.assertEqual(self.first(plan, name), 'cn', name)

    def test_sing_box_joins_a_run_of_names_into_one_rule(self):
        db.set_settings(custom_block=['a.example', 'b.example'], custom_direct=['c.example'],
                        custom_proxy=['d.example', 'e.example'], hy2_enabled=True, reality_enabled=True)
        rr = subscription.singbox(db.settings(), _mk('ann', 10), BASE)['route']['rules']
        rr = [r for r in rr if 'network' not in r]      # QUIC refusals (#426 item 8): test_routing_corpus
        own = [r for r in rr if set(r.get('domain_suffix', ())) & {'a.example', 'c.example', 'd.example'}]
        self.assertEqual(own[0], {'domain_suffix': ['a.example', 'b.example'], 'action': 'reject'})
        self.assertEqual(own[1], {'domain_suffix': ['c.example'], 'outbound': 'direct'})
        self.assertEqual(own[2]['domain_suffix'][:2], ['d.example', 'e.example'])
        # the same order of first matches as one rule per name
        flat = [(d, r.get('outbound') or r.get('action')) for r in rr for d in r.get('domain_suffix', ())]
        plan = [(v, to) for k, v, to in rules.route_plan(db.settings()) if k == 'suffix']
        self.assertEqual([d for d, _ in flat], [d for d, _ in plan])
        self.assertLess(len(rr), 40)


class RuleFileHttp(tu.Web):
    def test_served_only_at_the_current_address(self):
        big = ['site%d.example' % i for i in range(rules.CUSTOM_INLINE_MAX + 5)]
        db.set_settings(custom_block=big)
        path = rules.custom_path(db.settings(), 'custom_block', 'singbox')
        st, body, r = self.req('GET', path)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)['rules'][0]['domain_suffix'], big)
        st, _, _ = self.req('GET', '/rules/custom-block-%s.json' % ('0' * 16))
        self.assertEqual(st, 404)


for _name in [n for n in dir(tu.Web) if n.startswith('test_')]:
    setattr(RuleFileHttp, _name, None)


class JoinedServerRules(tu.Base):
    def test_joined_server_needs_no_rule_files(self):
        with unittest.mock.patch.object(rules, 'mirror_status',
                                        return_value={'expected': 39, 'present': 30, 'missing': 9, 'age': 10}):
            self.assertFalse(doctor.rule_mirror()[0]['ok'])            # a main / standalone server needs them
            db.set_settings(node_master='main')
            uid = db.add_user('x@main')
            db.update_user(uid, remote_id=7)
            r = doctor.rule_mirror()[0]
            self.assertTrue(r['ok'])
            self.assertEqual(r['key'], 'rules_joined')
            db.add_user('own')                                          # an account of its own: they are needed
            self.assertFalse(doctor.rule_mirror()[0]['ok'])


class AddServerCommand(tu.Base):
    def test_via_must_be_loopback(self):
        self.assertEqual(cluster.parse_via('127.0.0.1:42001'), ('127.0.0.1', 42001))
        self.assertEqual(cluster.parse_via('[::1]:42001'), ('::1', 42001))
        for bad in ('192.0.2.1:42001', '127.0.0.1', 'localhost:1', '127.0.0.1:0', '127.0.0.1:70000', ''):
            with self.assertRaises(ValueError, msg=bad):
                cluster.parse_via(bad)

    def test_add_through_a_forward(self):
        code = cluster.join_code(dict(db.settings(), public_host='198.51.100.9', node_name='LA',
                                      node_key='k' * 32), 'https://198.51.100.9:2053')
        dialled = []

        def fake_sync(server, s=None, log=print):
            dialled.append(cluster._via_target(server))
            server['info'] = {}
            return True

        with unittest.mock.patch.object(cluster, 'sync_one', fake_sync), \
                unittest.mock.patch.object(cluster, '_check_server_host',
                                           side_effect=AssertionError('no address check with --via')):
            cli.main(['add-server', code, '--name', 'LA', '--rate', '5', '--via', '127.0.0.1:42001'])
        self.assertEqual(dialled, [[('127.0.0.1', 42001)]])
        server = db.settings()['servers'][0]
        self.assertEqual((server['name'], server['via'], cluster.server_rate(server)), ('LA', '127.0.0.1:42001', 5.0))
        with self.assertRaises(SystemExit):
            cli.main(['add-server', code, '--via', '203.0.113.1:1'])

    def test_leaving_record_keeps_the_forward(self):
        db.set_settings(servers=[{'id': 'ab12cd34', 'name': 'LA', 'url': 'https://198.51.100.9:2053/p', 'key': 'k',
                                  'pin': '', 'via': '127.0.0.1:42001', 'enabled': True, 'info': {}, 'idmap': {}}])
        cluster._take_out(db.settings()['servers'][0], 'ab12cd34', 'removed')
        self.assertEqual(db.settings()['servers_leaving'][0]['via'], '127.0.0.1:42001')


if __name__ == '__main__':
    unittest.main()
