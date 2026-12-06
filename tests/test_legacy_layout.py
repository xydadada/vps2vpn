"""A panel moved over: its subscription layout (legacycompat.old_nodes and the Clash / Shadowrocket groups)."""
import json
import os
import tempfile
import unittest

from vps2vpn import legacycompat


def _entries():
    out = []
    for sid, host in (('main', '192.0.2.1'), ('x1', '198.51.100.2')):
        out += [{'type': 'hy2', 'name': 'A Hysteria2', 'server': host, 'port': 443, 'hop': '20000-25999', 'server_id': sid},
                {'type': 'reality', 'name': 'A Reality', 'server': host, 'port': 443, 'server_id': sid},
                {'type': 'tuic', 'name': 'A TUIC', 'server': host, 'port': 8443, 'server_id': sid}]
    return out


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = legacycompat.FILE, legacycompat.OLD_FILE
        legacycompat.OLD_FILE = os.path.join(self.d, 'legend-compat.json')
        legacycompat._cache['key'] = None

    def tearDown(self):
        legacycompat.FILE, legacycompat.OLD_FILE = self.old
        legacycompat._cache['key'] = None

    def test_old_names_addresses_and_relay(self):
        f = os.path.join(self.d, 'c.json')
        open(f, 'w', encoding='utf-8').write(json.dumps({'layout': {'servers': [
            {'server': 'B', 'label': '\U0001f1fa\U0001f1f8 B · 1.0x', 'v4': '198.51.100.2', 'v6': '2001:db8::2'},
            {'server': 'main', 'label': '\U0001f1f8\U0001f1ec A · 2.0x', 'v4': '192.0.2.1', 'v6': '2001:db8::1', 'v6_first': True},
            {'server': 'main', 'label': 'R · 2.0x', 'relay': {'via': '203.0.113.9', 'ports': {'443': 10443, '8443': 18443}}},
            {'server': 'bad', 'label': 'x,y', 'v4': '192.0.2.9'}, {'server': 'bad2', 'label': 'z', 'v4': 'nope'}]}}))
        legacycompat.FILE = f
        assert [x['label'] for x in legacycompat.layout()] == ['\U0001f1fa\U0001f1f8 B · 1.0x', '\U0001f1f8\U0001f1ec A · 2.0x', 'R · 2.0x']
        out = legacycompat.old_nodes(_entries(), {'servers': [{'id': 'x1', 'name': 'B'}]})
        names = [n['name'] for n in out]
        assert names[:6] == ['\U0001f1fa\U0001f1f8 B · 1.0x · ' + x for x in
                             ('Reality', 'Hysteria2', 'TUIC-v5-IPv4', 'Reality-IPv6', 'HY2-IPv6', 'TUIC-v5-IPv6')]
        assert names[6:12] == ['\U0001f1f8\U0001f1ec A · 2.0x · ' + x for x in
                               ('Reality-IPv6', 'HY2-IPv6', 'TUIC-v5-IPv6', 'Reality', 'Hysteria2', 'TUIC-v5-IPv4')]
        relay = out[12:]
        assert [(n['name'], n['server'], n['port'], 'hop' in n) for n in relay] == [
            ('R · 2.0x · Reality', '203.0.113.9', 10443, False), ('R · 2.0x · Hysteria2', '203.0.113.9', 10443, False),
            ('R · 2.0x · TUIC-v5-IPv4', '203.0.113.9', 18443, False)]
        assert out[3]['server'] == '2001:db8::2' and out[0]['server'] == '198.51.100.2'
        assert {n['group'] for n in out} == {'\U0001f1fa\U0001f1f8 B · 1.0x', '\U0001f1f8\U0001f1ec A · 2.0x', 'R · 2.0x'}


    def test_no_layout_changes_nothing(self):
        legacycompat.FILE = os.path.join(self.d, 'missing.json')
        e = _entries()
        assert legacycompat.old_nodes(e, {}) is e and legacycompat.layout() == []


if __name__ == '__main__':
    unittest.main()
