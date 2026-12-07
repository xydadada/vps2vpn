"""Detour review of 2026-12-03 (server): traffic that went the long way round.
python -m unittest tests.test_detours_1203 -v

D-01  (#353) a Chinese site missing from every domain list goes direct in Clash: the last IP list may look the
      name up (through the proxy, remote resolver); the other IP lists still never do
D-02  (HISTORY R-1) a server that offers IPv4 and IPv6 copies of its lines lets the member's app measure which
      family is faster (url-test) instead of always taking IPv4 first; without IPv6 copies: fallback as before
D-03  Microsoft 365 (Office, Outlook, Teams) and iCloud go direct and are looked up by the Chinese resolver;
      personal OneDrive stays on the proxy; the owner's own proxy list still wins
D-04  (#355) putting an account on a speed limit or taking it off changes the running Xray through its API
      (outbound + tagged rule), resets only that account's connections, and restarts nobody; anything Xray
      does not confirm restarts it as before
D-05  (#355) TUIC: a limit change leaves its config alone (every account is marked where limits work); new or
      restored accounts wait for a restart until nobody is on TUIC, at most TUIC_ADD_WAIT; a removal
      restarts at once and takes the waiting accounts with it
D-06  (#356) sing-box: names outside the Chinese lists get a fake address (no lookup through the tunnel before
      connecting); a name in no list is looked up (remote, through the proxy) only right before cn-ip, so an
      unknown Chinese site still goes direct (#353); local-network names and Windows' check get real ones
(the live removal of an Xray account is in test_features.FewerRestarts, and end to end in e2e_local)
"""
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
import json
import os
import time
from unittest import mock

from vps2vpn import cores, db, paths, subscription, system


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
        # last resort: right before MATCH (and the QUIC refusal for what MATCH sends through the proxy, #426)
        self.assertEqual(rules.index(cn_ip[0]), len(rules) - 3)
        self.assertEqual(rules[-2], 'AND,((NETWORK,UDP),(DST-PORT,443)),REJECT')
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
        # IPv4 only: measured too (2026-12-05), within the tolerance in protocol order; "TCP first" keeps a fallback
        self.assertEqual((g['type'], g['tolerance']), ('url-test', subscription.LINE_TOLERANCE))
        db.set_settings(tcp_first=True)
        g = self.groups()[auto]
        self.assertEqual((g['type'], 'tolerance' in g), ('fallback', False))
        self.assertEqual(g['proxies'], ['SG Reality', 'SG Hysteria2'])
        db.set_settings(tcp_first=False, ipv6_nodes=True)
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
        self.assertEqual(g['JP']['type'], 'url-test')
        sr = subscription.shadowrocket(db.settings(), self.u, 'https://192.0.2.1:8443')
        self.assertIn('SG = url-test, ', sr)
        self.assertIn('JP = url-test, ', sr)
        db.set_settings(tcp_first=True)         # the owner's order: JP (IPv4 only) in order, SG still measured
        g = self.groups()
        self.assertEqual((g['SG']['type'], g['JP']['type']), ('url-test', 'fallback'))
        self.assertEqual(g['JP']['proxies'], ['JP Reality', 'JP Hysteria2'])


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

    def test_first_resolver_back_does_not_switch_a_working_one(self):
        """2026-12-04: 1.1.1.1 missed one check, 8.8.8.8 took over; 1.1.1.1 answering again the next day must not
        rewrite both configs (and restart Hysteria and TUIC) while 8.8.8.8 still works."""
        self.alive.discard('1.1.1.1')
        self.assertTrue(self.cores.dns_drift())
        self.write()
        self.alive.add('1.1.1.1')
        self.assertFalse(self.cores.dns_drift())
        self.write()                                    # an unrelated apply writes the same resolver
        self.assertEqual(self.cores._resolver_in_use(db.settings()), {'8.8.8.8'})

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


def mk(name, **kv):
    uid = db.add_user(name, 0)
    if kv:
        db.update_user(uid, **kv)
    return db.user(uid)


class LiveCores(tu.Base):
    """A fake systemd and a fake `xray api` that keeps the limit tags it was given."""

    def setUp(self):
        super().setUp()
        self.calls, self.runs, self.ss_kills = [], [], []
        self.running = {cores.XRAY_UNIT, cores.TUIC_UNIT}
        self.xray_lims = set()                 # limit tags the fake Xray holds (rules and outbounds alike)
        self.online = {}
        self.tuic_online = set()
        self.refuse = set()                    # api commands that fail

        def systemctl(*a):
            self.calls.append(a)
            return mock.Mock(returncode=0, stdout='', stderr='')

        def run(cmd, **kw):
            self.runs.append(cmd)
            ok = mock.Mock(returncode=0, stdout='{}', stderr='')
            if cmd[0] == 'ss':
                self.ss_kills.append(cmd)
                return ok
            sub = cmd[2] if len(cmd) > 2 else ''
            if sub in self.refuse:
                return mock.Mock(returncode=1, stdout='', stderr='refused')
            args = [a for a in cmd[3:] if not a.startswith('-')]
            if sub in ('rmrules', 'rmo'):
                self.xray_lims.difference_update(args)
            elif sub == 'ado':
                with open(cmd[-1], encoding='utf-8') as f:
                    self.xray_lims.update(o['tag'] for o in json.load(f)['outbounds'])
            elif sub == 'lsrules':
                ok.stdout = json.dumps({'rules': [{'tag': 'block'}] + [{'ruleTag': t, 'tag': t} for t in self.xray_lims]})
            elif sub == 'lso':
                ok.stdout = json.dumps({'outbounds': [{'tag': 'direct'}] + [{'tag': t} for t in self.xray_lims]})
            elif sub == 'statsgetallonlineusers':
                ok.stdout = json.dumps({'users': ['user>>>%s>>>online' % e for e in self.online]})
            elif sub == 'statsonlineiplist':
                e = cmd[cmd.index('-email') + 1]
                ok.stdout = json.dumps({'ips': {ip: 1 for ip in self.online.get(e, [])}})
            elif sub == 'adu':
                ok.stdout = 'Added 1 user(s) in total.'
            return ok
        for patch in (mock.patch.object(system, 'systemctl', systemctl),
                      mock.patch.object(system, 'unit_active', lambda unit: unit in self.running),
                      mock.patch.object(system, 'port_hopping', lambda s: None),
                      mock.patch.object(system, 'doh_servers', lambda max_age=86400: []),
                      mock.patch.object(cores.subprocess, 'run', run),
                      mock.patch.object(cores.shutil, 'which', lambda name: '/usr/bin/' + name),
                      mock.patch.object(cores.shaper, 'active', lambda: True),
                      mock.patch.object(cores.shaper, 'apply', lambda limits, *a, **k: True),
                      mock.patch.object(cores._tuic, 'online', lambda s: set(self.tuic_online)),
                      mock.patch.object(cores._tuic, 'last_busy', None),     # the sampler's last sighting (#384)
                      mock.patch.object(cores.paths, 'XRAY_BIN', os.path.abspath(__file__))):
            patch.start()
            self.addCleanup(patch.stop)
        cores._tuic_wait['since'] = None
        self.addCleanup(lambda: cores._tuic_wait.update(since=None))

    def write_old(self, s=None):
        """The configs as the running cores loaded them, for the accounts as they are now."""
        s = s or db.settings()
        paths.ensure_dirs()
        users = cores.active_users()
        for path, conf in ((paths.XRAY_CONFIG, cores.xray_config(s, users)), (paths.TUIC_CONFIG, cores.tuic_config(s, users))):
            with open(path, 'w', encoding='utf-8') as f:
                f.write(json.dumps(conf, indent=2, ensure_ascii=False) + '\n')
        self.xray_lims = {'lim%d' % uid for uid in cores.limits(users)}

    def restarted(self):
        return [a[1] for a in self.calls if a[0] == 'restart']

    def api(self, sub):
        return [c for c in self.runs if len(c) > 2 and c[2] == sub]


class LimitsLive(LiveCores):
    """D-04"""

    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, reality_enabled=True, hy2_enabled=False, tuic_enabled=True)

    def test_limit_on_and_off_without_a_restart(self):
        a, b = mk('a'), mk('b')
        self.write_old()
        db.update_user(b['id'], speed_mbps=5)
        eb = 'u%d' % b['id']
        self.online = {'u%d' % a['id']: ['198.51.100.7'], eb: ['203.0.113.5']}
        cores.apply()
        self.assertEqual(self.restarted(), [])                    # neither Xray nor TUIC
        self.assertEqual(self.xray_lims, {'lim%d' % b['id']})
        adrules = self.api('adrules')
        self.assertEqual(len(adrules), 1)
        self.assertIn('-append', adrules[0])                       # never replace the other rules
        port = db.settings()['reality_port']
        self.assertEqual(self.ss_kills, [['ss', '-K', '-tn', 'sport = :%d and ( dst 203.0.113.5 )' % port]])
        # and off again
        self.runs[:], self.ss_kills[:] = [], []
        db.update_user(b['id'], speed_mbps=0)
        cores.apply()
        self.assertEqual(self.restarted(), [])
        self.assertEqual(self.xray_lims, set())
        rm = [c[2] for c in self.runs if len(c) > 2 and c[2] in ('rmrules', 'rmo')]
        self.assertEqual(rm, ['rmrules', 'rmo'])                   # the rule before its outbound
        self.assertEqual(len(self.ss_kills), 1)

    def test_unconfirmed_change_restarts(self):
        for why in ('ado', 'adrules', 'lsrules'):
            for u in db.users():
                db.delete_user(u['id'])
            self.calls[:] = []
            mk('a'), mk('b')
            b = db.users()[-1]
            self.write_old()
            self.refuse = {why}
            db.update_user(b['id'], speed_mbps=5)
            cores.apply()
            self.assertIn(cores.XRAY_UNIT, self.restarted(), why)
            self.assertNotIn(cores.TUIC_UNIT, self.restarted(), why)

    def test_old_rules_without_a_tag_restart_once(self):
        b = mk('b', speed_mbps=5)
        self.write_old()
        with open(paths.XRAY_CONFIG, encoding='utf-8') as f:
            old = json.load(f)
        for r in old['routing']['rules']:
            r.pop('ruleTag', None)
        self.assertIsNone(cores.xray_diff(old, cores.xray_config(db.settings(), cores.active_users())))
        self.assertTrue(b)


class TuicWaits(LiveCores):
    """D-05"""

    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, reality_enabled=False, hy2_enabled=False, tuic_enabled=True)
        self.a = mk('a')
        self.write_old()

    def test_added_account_waits_while_someone_is_on_tuic(self):
        self.tuic_online = {'u%d' % self.a['id']}
        mk('new')
        cores.apply()
        self.assertEqual(self.restarted(), [])
        self.assertIsNotNone(cores._tuic_wait['since'])
        self.assertFalse(cores.tuic_wait_over())
        self.assertFalse(cores.restart_pending())                # the scheduler does not apply at once
        cores.apply()                                              # nothing changed: still waiting
        self.assertEqual(self.restarted(), [])
        # nobody on TUIC any more: due now, and the restart clears the wait
        self.tuic_online = set()
        self.assertTrue(cores.tuic_wait_over())
        cores.apply()
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])
        self.assertIsNone(cores._tuic_wait['since'])
        self.assertFalse(os.path.exists(cores._tuic_wait_file()))

    def test_longest_wait(self):
        self.tuic_online = {'u%d' % self.a['id']}
        mk('new')
        cores.apply()
        self.assertFalse(cores.tuic_wait_over())
        cores._tuic_wait['since'] = time.time() - cores.TUIC_ADD_WAIT - 1
        self.assertTrue(cores.tuic_wait_over())
        cores.apply()
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])

    def test_nobody_on_tuic_restarts_at_once(self):
        mk('new')
        cores.apply()
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])
        self.assertIsNone(cores._tuic_wait['since'])

    def test_removal_restarts_at_once_with_the_waiting_ones(self):
        self.tuic_online = {'u%d' % self.a['id']}
        mk('new')
        cores.apply()
        self.assertEqual(self.restarted(), [])
        b = db.users()[-1]
        db.update_user(self.a['id'], enabled=0)
        cores.apply()
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])
        self.assertIsNone(cores._tuic_wait['since'])
        with open(paths.TUIC_CONFIG, encoding='utf-8') as f:
            self.assertEqual([u['name'] for u in json.load(f)['inbounds'][0]['users']], ['u%d' % b['id']])

    def test_a_connection_the_sampler_saw_moments_ago_still_counts(self):
        # #384: one reading can miss a tunnel that is being opened; the 2-second sampler saw it
        mk('new')
        cores._tuic.last_busy = time.monotonic()
        cores.apply()
        self.assertEqual(self.restarted(), [])
        self.assertFalse(cores.tuic_wait_over())
        cores._tuic.last_busy = time.monotonic() - cores.TUIC_QUIET - 1     # quiet long enough
        self.assertTrue(cores.tuic_wait_over())
        cores.apply()
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])
        self.assertIsNone(cores._tuic.last_busy)       # the old sing-box's sightings say nothing about the new one

    def test_sampler_and_online_reading_record_who_was_on_tuic(self):
        meter, s = cores.TuicMeter(), db.settings()
        self.assertFalse(meter.busy_within(60))
        meter.sample(s, data={'uploadTotal': 0, 'downloadTotal': 0, 'connections': [{'id': 'x', 'chains': ['direct']}]})
        self.assertFalse(meter.busy_within(60))                    # nobody's connection: not busy
        meter.sample(s, data={'uploadTotal': 5, 'downloadTotal': 5,
                              'connections': [{'id': 'y', 'chains': ['u%d' % self.a['id']], 'upload': 5}]})
        self.assertTrue(meter.busy_within(60))
        self.assertFalse(meter.busy_within(60, now=time.monotonic() + 61))
        meter.forget_accounts()                                    # a restore keeps the sighting
        self.assertTrue(meter.busy_within(60))
        other = cores.TuicMeter()
        with mock.patch.object(cores.TuicMeter, 'poll', return_value={'connections': [{'chains': ['u3']}]}):
            self.assertEqual(other.online(s), {'u3'})
        self.assertTrue(other.busy_within(60))

    def test_wait_survives_a_panel_restart(self):
        self.tuic_online = {'u%d' % self.a['id']}
        mk('new')
        cores.apply()
        since = cores._tuic_wait['since']
        cores._tuic_wait['since'] = None                          # a new panel process
        self.assertEqual(cores._tuic_wait_on_disk(), since)

    def test_limit_change_leaves_tuic_alone(self):
        self.tuic_online = {'u%d' % self.a['id']}
        db.update_user(self.a['id'], speed_mbps=3)
        self.assertEqual(cores.apply(), [])                       # no config changed at all
        self.assertEqual(self.restarted(), [])


class SingboxFakeIp(tu.Base):
    """D-06 (checked by hand with sing-box 1.14.4: fake address -> domain restored -> proxy; unknown name ->
    resolve(remote) -> cn-ip -> direct)"""

    def conf(self, **kv):
        db.set_settings(setup_done=True, reality_enabled=True, public_host='192.0.2.1', **kv)
        return subscription.singbox(db.settings(), db.user(db.add_user('f%d' % len(db.users()))), 'https://192.0.2.1:8443')

    def test_fake_addresses(self):
        c = self.conf()
        fake = [x for x in c['dns']['servers'] if x['type'] == 'fakeip']
        self.assertEqual(fake, [{'type': 'fakeip', 'tag': 'fakeip', 'inet4_range': '198.18.0.0/15',
                                 'inet6_range': 'fc00::/18'}])
        self.assertTrue(c['experimental']['cache_file']['store_fakeip'])
        rules_ = c['dns']['rules']
        self.assertEqual(rules_[-1], {'query_type': ['A', 'AAAA'], 'server': 'fakeip'})
        self.assertEqual(rules_[-2]['server'], 'local')
        self.assertIn('msftconnecttest.com', rules_[-2]['domain_suffix'])
        self.assertEqual(rules_[-3], {'rule_set': ['private', 'cn', 'cn-download', 'steam-cn', 'apple-cn', 'microsoft-cn'],
                                      'server': 'local'})
        self.assertEqual(c['dns']['final'], 'remote')
        # a named foreign domain: fake address for A/AAAA, other record types through the proxy
        i = next(i for i, r in enumerate(rules_) if 'googleapis.cn' in r.get('domain_suffix', []))
        self.assertEqual((rules_[i]['server'], rules_[i]['query_type']), ('fakeip', ['A', 'AAAA']))
        self.assertEqual(rules_[i + 1]['server'], 'remote')
        self.assertIn('googleapis.cn', rules_[i + 1]['domain_suffix'])
        # Chinese names named in the plan keep the Chinese resolver
        self.assertTrue(any(r['server'] == 'local' and 'outlook.com' in r.get('domain_suffix', []) for r in rules_))

    def test_unknown_names_resolved_right_before_cn_ip(self):
        route = self.conf()['route']['rules']
        i = next(i for i, r in enumerate(route) if r.get('rule_set') == 'cn-ip')
        self.assertEqual(route[i - 1], {'action': 'resolve', 'server': 'remote'})
        self.assertEqual(sum(1 for r in route if r.get('action') == 'resolve'), 1)
