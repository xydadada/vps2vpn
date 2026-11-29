"""Shadowrocket's normalized names share one namespace across nodes and groups."""
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import db, subscription


class ShadowrocketNames(tu.Base):
    def render(self, pairs, language='en'):
        ns = [dict(type='reality', name=name, group=group, server='198.51.100.1',
                   port=443, uuid='00000000-0000-0000-0000-000000000001',
                   sni='example.com', pbk='REDACTED', sid='0000000000000001',
                   ai_score=index, rate=1)
              for index, (name, group) in enumerate(pairs)]
        settings = dict(db.settings(), language=language)
        with mock.patch.object(subscription, 'nodes', return_value=ns), \
                mock.patch.object(subscription.time, 'strftime', return_value='2000-01-01 00:00'):
            result = subscription.shadowrocket(settings, {'name': 'test', 'enabled': True}, 'https://example.com')
        self.assertEqual([(n['name'], n['group']) for n in ns], pairs)
        return result

    def sections(self, result):
        proxies = result.split('[Proxy]\n', 1)[1].split('\n\n', 1)[0].splitlines()
        groups = result.split('[Proxy Group]\n', 1)[1].split('\n\n', 1)[0].splitlines()
        definitions = [line.split(' = ', 1)[0] for line in proxies + groups]
        self.assertEqual(len(definitions), len(set(definitions)))
        self.assertTrue(all(definitions))
        for line in groups:
            for target in line.split(' = ', 1)[1].split(', ')[1:]:
                if '=' not in target and target not in subscription.CLIENT_RESERVED:
                    self.assertIn(target, definitions)
        return proxies, groups

    def test_normalization_collisions_rewrite_all_group_references(self):
        result = self.render([('A,B', 'Edge,A'), ('A B', 'Edge A'), ('Auto', 'Auto '),
                              ('DIRECT', 'A-B'), ('A=B', 'A=B')])
        proxies, groups = self.sections(result)
        self.assertEqual([line.split(' = ', 1)[0] for line in proxies],
                         ['A B', 'A B_', 'Auto_', 'DIRECT_', 'A-B'])
        self.assertIn('Edge A = fallback, A B, ', '\n'.join(groups))
        self.assertIn('Edge A_ = fallback, A B_, ', '\n'.join(groups))
        self.assertIn('AI = select, A-B__, A-B_, Auto__, Edge A_, Edge A, Proxy, ', '\n'.join(groups))

    def test_empty_normalized_names_and_unicode_keep_valid_references(self):
        self.sections(self.render([('\n', '\u2028'), ('\r', '\r'),
                                   ('上海, A=B', '上海, A=B'), ('上海  A-B', '上海  A-B')], 'zh'))

    def test_noncolliding_names_and_repeat_exports_are_stable(self):
        pairs = [('North Reality', 'North'), ('South Reality', 'South')]
        first = self.render(pairs)
        second = self.render(pairs)
        self.assertEqual(first, second)
        proxies, groups = self.sections(first)
        self.assertTrue(proxies[0].startswith('North Reality = '))
        self.assertIn('South = fallback, South Reality, ', '\n'.join(groups))


if __name__ == '__main__':
    unittest.main()
