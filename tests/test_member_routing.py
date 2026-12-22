"""#468: members set their own routing. The admin's settings stay everyone's default; a member overrides six
switches (follow the admin / on / off) and keeps three short lists of their own. The admin's BitTorrent block and
block list stay hard rules; the admin can close the whole feature."""
import hashlib
import json
import unittest

from tests import test_member_page as tm
from tests import test_unit as tu
from vps2vpn import cluster, db, prefs, rules, subscription, web

BASE = 'https://example.com'


def _user(name='ann', **kv):
    uid = db.add_user(name, 10)
    if kv:
        db.update_user(uid, **kv)
    return db.user(uid)


def _set(u, switches=None, lists=None):
    db.update_user(u['id'], prefs=prefs.dump(prefs.merged(u, switches, lists)))
    return db.user(u['id'])


def _clash_rules(s, u):
    return subscription.clash(subscription.for_account(s, u), u, BASE)['rules']


def _full_lists():
    # Three lists of 100 distinct valid 253-character names. Older panels already wrote
    # these rows even when they could not read them back or restore their own export.
    return {key: [('%s%02d' % (key, i)).ljust(63, 'x') + ('.' + 'a' * 63) * 2 + '.' + 'b' * 61
                  for i in range(prefs.LIST_MAX)] for key in prefs.LISTS}


class Stored(tu.Base):
    def test_nothing_chosen_is_an_empty_column_and_the_admins_settings_as_they_are(self):
        u = _user()
        self.assertEqual(u['prefs'], '')
        s = db.settings()
        self.assertIs(prefs.apply(s, u), s)
        p = prefs.merged(u, {'tcp_first': True}, None)
        p = prefs.merged(dict(u, prefs=prefs.dump(p)), {'tcp_first': None}, None)    # back to the admin's
        self.assertEqual(prefs.dump(p), '')

    def test_damaged_column_is_ignored_never_an_error(self):
        s = db.settings()
        for raw in ('{', '[]', '{"switches": {"tcp_first": 1, "block_bt": false}, "lists": {"direct": ["a,b", 5,'
                    ' "ok.example", "ok.example", "x\\ny"]}}', 'x' * (prefs.STORED_MAX + 1)):
            u = _user('u%d' % len(raw), prefs=raw)
            p = prefs.load(u)
            self.assertEqual(p['switches'], {}, raw)                # 1 is not a switch value; block_bt is not one
            self.assertIn(p['lists']['direct'], ([], ['ok.example']), raw)
            subscription.render('clash', subscription.for_account(s, u), u, BASE)       # still renders

    def test_switches_and_lists_reach_the_settings(self):
        u = _set(_user(), {'tcp_first': True, 'block_ads': False}, {'direct': ['mine.example']})
        s = db.settings()
        sa = subscription.for_account(s, u)
        self.assertTrue(sa['tcp_first'])
        self.assertFalse(sa['block_ads'])
        self.assertEqual(sa['member_rules'], ((), ('mine.example',), ()))
        self.assertNotIn('member_rules', s)                         # the admin's own settings are not touched

    def test_admin_switch_off_keeps_the_choices_unused(self):
        u = _set(_user(), {'block_ads': False}, {'direct': ['mine.example']})
        db.set_settings(member_routing=False)
        s = db.settings()
        self.assertIs(subscription.for_account(s, u), s)
        self.assertIsNone(prefs.view(s, u))
        db.set_settings(member_routing=True)
        self.assertFalse(subscription.for_account(db.settings(), u)['block_ads'])

    def test_bittorrent_is_not_a_member_switch(self):
        self.assertNotIn('block_bt', prefs.SWITCHES)
        with self.assertRaises(ValueError):
            prefs.merged(_user(), {'block_bt': False}, None)

    def test_list_limit(self):
        with self.assertRaises(ValueError):
            prefs.merged(_user(), None, {'direct': ['d%d.example' % i for i in range(prefs.LIST_MAX + 1)]})

    def test_paused_account_still_has_no_proxies(self):
        u = _set(_user(), {'tcp_first': True})
        db.update_user(u['id'], enabled=0, disabled_reason='manual')
        u = db.user(u['id'])
        sa = subscription.for_account(db.settings(), u)
        self.assertEqual(sa['servers'], [])
        self.assertFalse(sa['reality_enabled'])
        self.assertTrue(sa['tcp_first'])


class Order(tu.Base):
    """Admin block list > member block > member direct > member proxy > admin direct / proxy > built-in."""

    def test_rule_order(self):
        db.set_settings(custom_block=['bad.example'], custom_direct=['both.example', 'adm-direct.example'],
                        custom_proxy=['adm-proxy.example'])
        u = _set(_user(), None, {'block': ['mine-block.example'], 'direct': ['bad.example', 'mine-direct.example'],
                                 'proxy': ['both.example', 'keyword:mineword', '203.0.113.0/24']})
        lines = _clash_rules(db.settings(), u)
        pos = {x: next(i for i, line in enumerate(lines) if (',%s,' % x) in line)
               for x in ('bad.example', 'mine-block.example', 'mine-direct.example', 'both.example', 'mineword',
                         '203.0.113.0/24', 'adm-direct.example', 'adm-proxy.example')}
        self.assertLess(pos['bad.example'], pos['mine-block.example'])
        self.assertLess(pos['mine-block.example'], pos['mine-direct.example'])
        self.assertLess(pos['mine-direct.example'], pos['both.example'])
        self.assertLess(pos['both.example'], pos['adm-direct.example'])
        self.assertLess(pos['adm-direct.example'], pos['adm-proxy.example'])
        self.assertIn('DOMAIN-SUFFIX,bad.example,REJECT', lines)
        self.assertNotIn('DOMAIN-SUFFIX,bad.example,DIRECT', lines)       # the admin's block wins: a hard rule
        g = subscription.names(db.settings())
        self.assertIn('DOMAIN-SUFFIX,both.example,%s' % g['proxy'], lines)   # the member's own beats the admin's
        self.assertIn('DOMAIN-KEYWORD,mineword,%s' % g['proxy'], lines)
        self.assertIn('IP-CIDR,203.0.113.0/24,%s,no-resolve' % g['proxy'], lines)
        self.assertIn('DOMAIN-SUFFIX,mine-block.example,REJECT', lines)

    def test_no_member_rules_same_plan_as_before(self):
        db.set_settings(custom_direct=['adm.example'])
        s = db.settings()
        u = _user()
        self.assertEqual(rules.route_plan(subscription.for_account(s, u)), rules.route_plan(s))

    def test_admin_rule_files_keep_their_address(self):
        big = ['d%d.example' % i for i in range(rules.CUSTOM_INLINE_MAX + 5)]
        db.set_settings(custom_direct=big, custom_block=big[:3])
        s = db.settings()
        u = _set(_user(), None, {'direct': [big[10]], 'proxy': [big[11]]})
        sa = subscription.for_account(s, u)
        self.assertEqual(rules.custom_path(sa, 'custom_direct', 'clash'), rules.custom_path(s, 'custom_direct', 'clash'))
        name = rules.custom_name('custom_direct')
        digest = rules.custom_path(s, 'custom_direct', 'clash').rsplit('-', 1)[1].split('.')[0]
        self.assertIsNotNone(rules.custom_file(s, name, digest, 'txt'))   # the file the member's subscription names
        self.assertIn(name, subscription.clash(sa, u, BASE)['rule-providers'])

    def test_member_direct_names_use_the_chinese_resolver(self):
        u = _set(_user(), None, {'direct': ['mine-direct.example'], 'proxy': ['mine-proxy.example']})
        dns = dict(rules.dns_plan(subscription.for_account(db.settings(), u)))
        self.assertEqual(dns['mine-direct.example'], 'local')
        self.assertEqual(dns['mine-proxy.example'], 'remote')

    def test_dns_follows_member_priority_and_returns_to_inherited_rules(self):
        db.set_settings(custom_direct=['same.example', 'sub.parent.example', 'child.example'],
                        custom_proxy=['other.example'])
        s, u = db.settings(), _user()

        def policy(user):
            return subscription.clash(subscription.for_account(s, user), user, BASE)['dns']['nameserver-policy']

        inherited = policy(u)
        local, remote = inherited['+.same.example'], inherited['+.other.example']
        self.assertNotEqual(local, remote)
        u = _set(u, lists={'direct': ['other.example'],
                           'proxy': ['same.example', 'parent.example', 'sub.child.example']})
        p = policy(u)
        self.assertEqual(p['+.same.example'], remote)
        self.assertEqual(p['+.other.example'], local)
        # Mihomo prefers a more specific suffix within one trie. A later child cannot override an earlier parent.
        self.assertEqual(p['+.parent.example'], remote)
        self.assertNotIn('+.sub.parent.example', p)
        self.assertEqual(p['+.sub.child.example'], remote)
        self.assertEqual(p['+.child.example'], local)
        self.assertEqual(policy(_user('bob')), inherited)
        self.assertEqual(policy(_set(u, lists={'direct': [], 'proxy': []})), inherited)

    def test_dns_keeps_member_names_before_long_lists_in_both_formats(self):
        big = ['d%d.example' % i for i in range(rules.CUSTOM_INLINE_MAX + 1)]
        db.set_settings(custom_direct=big, custom_proxy=['proxy.' + d for d in big])
        u = _set(_user(), lists={'direct': ['proxy.' + big[0]], 'proxy': [big[1]]})
        s = subscription.for_account(db.settings(), u)
        policy = list(subscription.clash(s, u, BASE)['dns']['nameserver-policy'])
        self.assertEqual(policy[:4], ['+.proxy.d0.example', '+.d1.example',
                                     'rule-set:custom-direct', 'rule-set:custom-proxy'])
        dns = subscription.singbox(s, u, BASE)['dns']['rules']
        self.assertEqual(dns[:4], [
            {'domain_suffix': ['proxy.d0.example'], 'server': 'local'},
            {'domain_suffix': ['d1.example'], 'server': 'fakeip', 'query_type': ['A', 'AAAA']},
            {'domain_suffix': ['d1.example'], 'server': 'remote'},
            {'rule_set': ['custom-direct'], 'server': 'local'},
        ])
        self.assertEqual(dns[4]['rule_set'], ['custom-proxy'])

    def test_dns_keeps_an_inline_admin_rule_before_the_next_file(self):
        big = ['d%d.example' % i for i in range(rules.CUSTOM_INLINE_MAX + 1)]
        db.set_settings(custom_direct=['sub.d0.example'], custom_proxy=big)
        s, u = db.settings(), _user()
        policy = list(subscription.clash(s, u, BASE)['dns']['nameserver-policy'])
        self.assertEqual(policy[:2], ['+.sub.d0.example', 'rule-set:custom-proxy'])
        dns = subscription.singbox(s, u, BASE)['dns']['rules']
        self.assertEqual(dns[0], {'domain_suffix': ['sub.d0.example'], 'server': 'local'})
        self.assertEqual(dns[1]['rule_set'], ['custom-proxy'])

    def test_switches_change_the_subscription(self):
        s = db.settings()
        u = _user()
        g = subscription.names(s)
        self.assertTrue(any(x['name'] == g['ai'] for x in subscription.clash(s, u, BASE)['proxy-groups']))
        u = _set(u, {'ai_group': False, 'block_ads': False})
        clash = subscription.clash(subscription.for_account(s, u), u, BASE)
        self.assertFalse(any(x['name'] == g['ai'] for x in clash['proxy-groups']))
        self.assertNotIn('ads', clash['rule-providers'])
        u2 = _user('bob')
        self.assertIn('ads', subscription.clash(subscription.for_account(s, u2), u2, BASE)['rule-providers'])

    def test_tcp_first_orders_this_members_lines(self):
        s = db.settings()
        u = _set(_user(), {'tcp_first': True})
        first = subscription.nodes(subscription.for_account(s, u), u)[0]['type']
        self.assertEqual(first, 'reality')
        self.assertNotEqual(subscription.nodes(s, u)[0]['type'], 'reality')

    def test_all_three_formats(self):
        u = _set(_user(), None, {'block': ['mine-block.example'], 'direct': ['mine-direct.example']})
        s = db.settings()
        sa = subscription.for_account(s, u)
        for fmt in ('clash', 'singbox', 'shadowrocket'):
            body = subscription.render(fmt, sa, u, BASE)[1]
            self.assertIn('mine-direct.example', body, fmt)
            self.assertIn('mine-block.example', body, fmt)
            other = _user('o' + fmt)
            self.assertNotIn('mine-direct.example', subscription.render(fmt, subscription.for_account(s, other),
                                                                         other, BASE)[1], fmt)


class Version(tu.Base):
    def test_dns_file_order_reaches_the_app_version(self):
        big = ['d%d.example' % i for i in range(rules.CUSTOM_INLINE_MAX + 1)]
        u = _set(_user(), lists={'proxy': [big[0]]})
        s = dict(db.settings(), custom_direct=big)
        config = subscription.clash(subscription.for_account(s, u), u, BASE)
        policy = config['dns']['nameserver-policy']
        # The previous version moved all files first and sorted away this ordering in its hash.
        config['dns']['nameserver-policy'] = {'rule-set:custom-direct': policy['rule-set:custom-direct'], **policy}
        previous = json.dumps(config, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        self.assertNotEqual(subscription.config_version(s, u, BASE), hashlib.sha256(previous.encode()).hexdigest()[:16])

    def test_only_this_accounts_version_changes(self):
        a, b = _user('ann'), _user('bob')
        s = db.settings()
        va, vb = subscription.config_version(s, a, BASE), subscription.config_version(s, b, BASE)
        a = _set(a, {'tcp_first': True})
        self.assertNotEqual(subscription.config_version(s, a, BASE), va)
        self.assertEqual(subscription.config_version(s, b, BASE), vb)
        a2 = _set(a, None, {'direct': ['mine.example']})
        self.assertNotEqual(subscription.config_version(s, a2, BASE), subscription.config_version(s, a, BASE))
        db.set_settings(member_routing=False)                       # the admin closes it: back to the default
        s = db.settings()
        self.assertEqual(subscription.config_version(s, a2, BASE),
                         subscription.config_version(s, dict(a2, prefs=''), BASE))


class Backup(tu.Base):
    def test_round_trip(self):
        u = _set(_user(), {'sub_flags': False}, {'proxy': ['mine.example']})
        data = db.export_all()
        db.import_all(json.loads(json.dumps(data)))
        self.assertEqual(db.user(u['id'])['prefs'], u['prefs'])

    def test_existing_large_routing_row_is_readable_and_restorable(self):
        choices = {'switches': {'tcp_first': True}, 'lists': _full_lists()}
        raw = json.dumps(choices, sort_keys=True, separators=(',', ':'))
        self.assertGreater(len(raw), 32 << 10)
        u = _user(prefs=raw)
        self.assertEqual(prefs.load(u), choices)
        data = json.loads(json.dumps(db.export_all()))
        db.import_all(data)
        self.assertEqual(db.user(u['id'])['prefs'], raw)
        self.assertEqual(prefs.load(db.user(u['id'])), choices)

    def test_old_backup_without_the_column(self):
        _user()
        data = db.export_all()
        for x in data['users']:
            x.pop('prefs')
        db.import_all(data)
        self.assertEqual(db.users()[0]['prefs'], '')

    def test_refused_when_not_text_or_too_long(self):
        _user()
        for bad in (5, 'x' * (db.PREFS_MAX + 1)):
            data = db.export_all()
            data['users'][0]['prefs'] = bad
            with self.assertRaises(ValueError):
                db.import_all(data)


class JoinedServers(tu.Base):
    """With several servers the member's switches apply to every server in their subscription."""

    def test_compact_and_flags_for_one_member(self):
        u = _user()
        info = cluster.public_info(dict(db.settings(), public_host='198.51.100.5', node_name='Remote'))
        node = {'id': 'abcd1234', 'name': 'Remote', 'url': 'https://198.51.100.5:1/x', 'key': 'k', 'pin': '',
                'enabled': True, 'info': info, 'idmap': {str(u['id']): 42}}
        db.set_settings(node_name='Main', servers=[node])
        s = db.settings()
        g = subscription.names(s)
        full = subscription.clash(s, u, BASE)['proxy-groups'][0]['proxies']
        u = _set(u, {'sub_compact': True})
        short = subscription.clash(subscription.for_account(s, u), u, BASE)['proxy-groups'][0]['proxies']
        self.assertLess(len(short), len(full))
        self.assertEqual(short[0], g['auto'])


class Api(tm.Server):
    def setUp(self):
        super().setUp()
        uid = db.add_user('zoe', 20)
        self.u = db.user(uid)
        self.base = '/s/%s/' % self.u['sub_token']

    def post(self, body):
        return self.j('POST', self.base + 'api/routing', body)

    def test_me_shows_the_switches_and_the_admins_values(self):
        db.set_settings(block_ads=False)
        st, me = self.j('GET', self.base + 'api/me')
        self.assertEqual(st, 200, me)
        self.assertEqual(me['routing']['switches']['block_ads'], {'mine': None, 'admin': False})
        self.assertEqual(me['routing']['max'], prefs.LIST_MAX)
        self.assertEqual(set(me['routing']['switches']), set(prefs.SWITCHES))

    def test_save_switch_and_lists(self):
        _, me = self.j('GET', self.base + 'api/me')
        st, d = self.post({'switches': {'tcp_first': True}})
        self.assertEqual(st, 200, d)
        self.assertIs(d['routing']['switches']['tcp_first']['mine'], True)
        st, d = self.post({'lists': {'direct': 'Mine.example\n*.two.example, https://three.example/path\nmine.example',
                                     'block': ['keyword:spam']}})
        self.assertEqual(st, 200, d)
        self.assertEqual(d['routing']['lists']['direct'], ['mine.example', 'two.example', 'three.example'])
        self.assertEqual(d['routing']['lists']['block'], ['keyword:spam'])
        self.assertIs(d['routing']['switches']['tcp_first']['mine'], True)      # lists alone leave the switches
        _, me2 = self.j('GET', self.base + 'api/me')
        self.assertNotEqual(me2['config_version'], me['config_version'])
        st, d = self.post({'switches': {'tcp_first': None}, 'lists': {'direct': '', 'block': []}})
        self.assertEqual(st, 200, d)
        self.assertEqual(db.user(self.u['id'])['prefs'], '')
        _, me3 = self.j('GET', self.base + 'api/me')
        self.assertEqual(me3['config_version'], me['config_version'])

    def test_full_lists_keep_the_switches_and_reach_the_subscription(self):
        lists = _full_lists()
        self.assertEqual(len(lists['proxy'][0]), 253)
        switches = dict.fromkeys(prefs.SWITCHES, False)
        self.assertEqual(self.post({'switches': switches})[0], 200)
        _, before = self.j('GET', self.base + 'api/me')
        st, saved = self.post({'lists': lists})
        self.assertEqual(st, 200)
        self.assertEqual(saved['routing']['lists'], lists)
        _, after = self.j('GET', self.base + 'api/me')
        self.assertEqual(after['routing'], saved['routing'])
        self.assertTrue(all(v['mine'] is False for v in after['routing']['switches'].values()))
        self.assertNotEqual(before['config_version'], after['config_version'])
        rules = _clash_rules(db.settings(), db.user(self.u['id']))
        self.assertIn('DOMAIN-SUFFIX,%s,DIRECT' % lists['direct'][-1], rules)

    def test_refusals(self):
        for body in ({'switches': {'block_bt': False}}, {'switches': {'tcp_first': 1}}, {'switches': []},
                     {'lists': {'admin': ['a.example']}}, {'lists': {'direct': 'not a domain!'}},
                     {'lists': {'direct': ['d%d.example' % i for i in range(prefs.LIST_MAX + 1)]}},
                     {'lists': {'direct': 5}}):
            st, d = self.post(body)
            self.assertEqual(st, 400, (body, d))
        self.assertEqual(db.user(self.u['id'])['prefs'], '')
        st, _, _ = self.req('POST', self.base + 'api/routing', {'switches': {'tcp_first': True}}, headers={'X-V2V': ''})
        self.assertEqual(st, 403)

    def test_admin_closed_it(self):
        db.set_settings(member_routing=False)
        st, me = self.j('GET', self.base + 'api/me')
        self.assertIsNone(me['routing'])
        st, d = self.post({'switches': {'tcp_first': True}})
        self.assertEqual(st, 403, d)
        self.assertEqual(d['code'], 'feature_off')

    def test_admin_setting(self):
        self.assertEqual(web.validate_settings({'member_routing': False}, db.settings())['member_routing'], False)
        self.assertIsInstance(web.validate_settings({'member_routing': 'maybe'}, db.settings()), str)


class Pages(unittest.TestCase):
    def test_member_page_has_the_panel_and_the_admin_the_switch(self):
        js = tm.member_js()
        self.assertIn("api('routing'", js)
        self.assertIn('if (me.routing) blocks.push([routingPanel(), ', js)
        with open(tm.os.path.join(tm.ROOT, 'vps2vpn', 'static', 'app.js'), encoding='utf-8') as f:
            app = f.read()
        self.assertEqual(app.count("member_routing: '"), 2)
        self.assertIn("cb('member_routing')", app)


if __name__ == '__main__':
    unittest.main()
