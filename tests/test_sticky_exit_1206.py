"""HISTORY R-13: between servers "Auto" and the AI group only fail over, so the exit address does not hop."""
import unittest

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
        self.assertEqual(groups[g['ai']]['proxies'][:3], ['Tokyo', 'Seoul', g['proxy']])
        self.assertTrue(groups[g['ai']]['url'].startswith('https://'))
        self.assertEqual(groups['Tokyo']['type'], 'fallback')            # inside one server: unchanged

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
        self.assertIn('%s = fallback, Tokyo, Seoul, %s, ' % (g['ai'], g['proxy']), sr)
        self._assert_unique(s, u)

    def test_one_server_keeps_its_groups(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True, tuic_enabled=True)
        s, u = db.settings(), _mk('solo', 10)
        g = subscription.names(s)
        clash, sb, sr = self._formats(s, u)
        groups = {x['name']: x for x in clash['proxy-groups']}
        self.assertEqual(groups[g['auto']]['type'], 'fallback')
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
