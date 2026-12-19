"""HISTORY R-13: between servers "Auto" and the AI group only fail over, so the exit address does not hop."""
import copy
import unittest
import unittest.mock

from tests.test_053_subs import _SubBase, _mk
from vps2vpn import db, subscription

BASE = 'https://192.0.2.1:1'


class StickyExit(_SubBase):
    def _formats(self, s, u):
        return (subscription.clash(s, u, BASE), subscription.singbox(s, u, BASE),
                subscription.shadowrocket(s, u, BASE))

    def test_several_servers_fail_over_in_every_format(self):
        s, u = self._two_servers('Tokyo', 'Seoul', 'en')
        g = subscription.names(s)
        clash, sb, sr = self._formats(s, u)
        groups = {x['name']: x for x in clash['proxy-groups']}
        self.assertEqual(groups[g['auto']]['type'], 'fallback')
        self.assertNotIn('tolerance', groups[g['auto']])
        self.assertEqual(groups[g['auto']]['proxies'], ['Tokyo', 'Seoul'])
        self.assertEqual(groups[g['ai']]['type'], 'fallback')
        self.assertEqual(groups[g['ai']]['proxies'], ['Tokyo', 'Seoul', g['proxy']])    # no single lines to probe
        self.assertTrue(groups[g['ai']]['url'].startswith('https://'))
        self.assertEqual(groups['Tokyo']['type'], 'url-test')            # inside one server: by measurement

        outs = {o['tag']: o for o in sb['outbounds']}
        self.assertEqual(outs[g['auto']]['type'], 'urltest')
        self.assertEqual(outs[g['auto']]['outbounds'], ['Tokyo', 'Seoul'])
        self.assertEqual(outs[g['auto']]['tolerance'], subscription.STICKY_TOLERANCE)
        self.assertEqual(outs[g['ai']]['type'], 'urltest')
        self.assertEqual(outs[g['ai']]['outbounds'], ['Tokyo', 'Seoul', g['proxy']])
        self.assertEqual(outs[g['ai']]['tolerance'], subscription.STICKY_TOLERANCE)
        self.assertLess(subscription.STICKY_TOLERANCE, 1 << 16)           # sing-box reads it as uint16
        self.assertEqual(outs['Tokyo']['tolerance'], 150)                  # inside one server: unchanged

        self.assertIn('%s = fallback, Tokyo, Seoul, url=' % g['auto'], sr)
        self.assertIn('%s = fallback, Tokyo, Seoul, %s, url=' % (g['ai'], g['proxy']), sr)
        self._assert_unique(s, u)

    def test_ai_never_moves_by_itself_to_a_costly_server(self):
        s, u = self._two_servers('Tokyo', 'Seoul', 'en')
        servers = s['servers']
        servers[0]['rate'] = 5
        db.set_settings(servers=servers)
        s = db.settings()
        g = subscription.names(s)
        ns = subscription.nodes(s, u)
        per = subscription.server_groups(ns)
        with unittest.mock.patch.object(subscription, 'ai_servers', return_value=['Seoul \u00d75', 'Tokyo']):
            self.assertEqual(subscription.ai_failover(ns, per), (['Seoul \u00d75', 'Tokyo'], []))
        # the best server for AI costs more: it stays the first choice, as before; failover only to cheap ones
        with unittest.mock.patch.object(subscription, 'ai_servers', return_value=['Tokyo', 'Seoul \u00d75']):
            self.assertEqual(subscription.ai_failover(ns, per), (['Tokyo'], ['Seoul \u00d75']))
            clash, sb, sr = self._formats(s, u)
        groups = {x['name']: x for x in clash['proxy-groups']}
        ai = groups[g['ai']]
        # A fallback tries every member in order, including those after Proxy (#544).
        self.assertEqual(ai['type'], 'select')
        self.assertEqual(ai['proxies'], ['Tokyo', g['proxy'], 'Seoul ×5'])
        self.assertNotIn('AI Auto', groups)  # one allowed server needs no extra group
        ai_sb = next(o for o in sb['outbounds'] if o['tag'] == g['ai'])
        self.assertEqual(ai_sb['outbounds'], ['Tokyo', g['proxy']])
        self.assertIn('AI = select, Tokyo, Proxy, Seoul ×5\n', sr)
        self._assert_unique(s, u)

    def test_manual_ai_choice_does_not_rename_a_server_or_break_import(self):
        s, u = self._two_servers('AI,Auto', 'Seoul', 'en')
        s['servers'][0]['rate'] = 5
        extra = copy.deepcopy(s['servers'][0])
        extra.update(name='Osaka', id='cdef5678', rate=1)
        extra['info']['public_host'] = '198.51.100.6'
        s['servers'].append(extra)
        clash = self._assert_unique(s, u)
        groups = {x['name']: x for x in clash['proxy-groups']}
        self.assertEqual(groups['AI']['proxies'][0], 'AI Auto_')
        self.assertEqual(groups['AI Auto_']['type'], 'fallback')
        # The app can add a smart line to Proxy that includes the costly server as a standby.
        # AI must reach Proxy only when explicitly selected.
        self.assertEqual(groups['AI Auto_']['proxies'], ['AI,Auto', 'Osaka'])
        self.assertEqual(groups['AI']['proxies'][1:], ['AI,Auto', 'Osaka', 'Proxy', 'Seoul ×5'])
        self.assertIn('AI Auto_ = fallback, AI Auto, Osaka, url=', subscription.shadowrocket(s, u, BASE))
        # An explicit opt-in keeps the original automatic group, with the costly backup.
        clash, sb, sr = self._formats(dict(s, auto_all_rates=True), u)
        ai = next(x for x in clash['proxy-groups'] if x['name'] == 'AI')
        self.assertEqual(ai['type'], 'fallback')
        self.assertEqual(ai['proxies'], ['AI,Auto', 'Seoul ×5', 'Osaka', 'Proxy'])
        self.assertIn('AI = fallback, AI Auto, Seoul ×5, Osaka, Proxy, url=', sr)
        self.assertEqual(next(o for o in sb['outbounds'] if o['tag'] == 'AI')['outbounds'], ai['proxies'])

    def test_one_server_keeps_its_groups(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True, tuic_enabled=True)
        s, u = db.settings(), _mk('solo', 10)
        g = subscription.names(s)
        clash, sb, sr = self._formats(s, u)
        groups = {x['name']: x for x in clash['proxy-groups']}
        self.assertEqual(groups[g['auto']]['type'], 'url-test')       # its lines by measurement (one exit address)
        self.assertEqual(groups[g['ai']]['type'], 'select')
        self.assertEqual(groups[g['ai']]['proxies'][0], g['proxy'])
        outs = {o['tag']: o for o in sb['outbounds']}
        self.assertEqual(outs[g['auto']]['tolerance'], 150)
        self.assertEqual(outs[g['ai']]['type'], 'selector')
        self.assertEqual(outs[g['ai']]['default'], g['proxy'])
        self.assertIn('%s = select, %s, ' % (g['ai'], g['proxy']), sr)

    def test_one_server_with_ipv6_copies_still_measures_its_lines(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True, ipv6_nodes=True, public_ipv6='2001:db8::7')
        s, u = db.settings(), _mk('six', 10)
        g = subscription.names(s)
        auto = next(x for x in subscription.clash(s, u, BASE)['proxy-groups'] if x['name'] == g['auto'])
        self.assertEqual(auto['type'], 'url-test')
        self.assertEqual(auto['tolerance'], subscription.LINE_TOLERANCE)


if __name__ == '__main__':
    unittest.main()
