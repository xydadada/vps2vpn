"""legacycompat: apps of a panel moved over keep logging in the old way until they fetch a vps2vpn subscription."""
import json
import os
import shutil
import unittest
import unittest.mock
import uuid

from tests import test_unit as tu
from vps2vpn import certs, cluster, cores, db, legacycompat, nodestatus, paths, subscription


class LegacyCompat(tu.Base):
    def setUp(self):
        super().setUp()
        legacycompat._cache['key'] = None
        legacycompat._last_old.clear()
        os.makedirs(paths.ETC, exist_ok=True)

    def write(self, data):
        with open(legacycompat.FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        legacycompat._cache['key'] = None

    def test_without_file_nothing_changes(self):
        uid = db.add_user('alice')
        s, u = db.settings(), db.user(uid)
        self.assertEqual(cores.hysteria_accounts(s, [u]), {'u%d:%s' % (uid, u['hy2_pass']): cores.hy2_stat_id(u)})
        self.assertEqual(len(cores.tuic_config(s, [u])['inbounds'][0]['users']), 1)
        self.assertEqual(cores.quic_cert(s), certs.current('203.0.113.7'))

    def test_bare_password_and_old_tuic_login(self):
        uid = db.add_user('bob')
        s, u = db.settings(), db.user(uid)
        old_uuid = str(uuid.uuid4())
        self.write({'hy2_bare': True, 'tuic': {u['uuid'].upper(): {'uuid': old_uuid, 'password': 'oldTuicPass1'}}})
        acc = cores.hysteria_accounts(s, [u])
        self.assertEqual(acc[u['hy2_pass']], cores.hy2_stat_id(u))
        self.assertEqual(acc['u%d:%s' % (uid, u['hy2_pass'])], cores.hy2_stat_id(u))
        users = cores.tuic_config(s, [u])['inbounds'][0]['users']
        self.assertEqual(users[1], {'name': 'u%d' % uid, 'uuid': old_uuid, 'password': 'oldTuicPass1'})
        self.assertEqual(users[0]['name'], users[1]['name'])          # counted as the same account

    def test_stopped_account_gets_no_old_login(self):
        uid = db.add_user('carol')
        db.update_user(uid, enabled=0)
        self.write({'hy2_bare': True})
        s = db.settings()
        self.assertEqual(cores.hysteria_accounts(s, cores.active_users()), {})

    def test_damaged_file_means_no_compat(self):
        with open(legacycompat.FILE, 'w') as f:
            f.write('{not json')
        self.assertEqual(legacycompat.load(), {'hy2_bare': False, 'tuic': {}, 'cert': None, 'tunnels': {}, 'layout': []})
        self.write({'hy2_bare': 'yes', 'tuic': {'x': {'uuid': 'y', 'password': 'z'}}})
        self.assertEqual(legacycompat.load(), {'hy2_bare': False, 'tuic': {}, 'cert': None, 'tunnels': {}, 'layout': []})

    def test_old_certificate_is_served_and_pinned(self):
        crt, key = paths.SELF_CRT, paths.SELF_KEY
        old_crt, old_key = os.path.join(paths.CERT_DIR, 'legacy.crt'), os.path.join(paths.CERT_DIR, 'legacy.key')
        certs.ensure_self_signed('198.51.100.9')            # another certificate than the panel's
        shutil.copy(crt, old_crt)
        shutil.copy(key, old_key)
        certs.ensure_self_signed('203.0.113.7')
        self.write({'cert': {'crt': old_crt, 'key': old_key, 'sni': 'old-panel.internal'}})
        s = db.settings()
        self.assertEqual(cores.hysteria_config(s, [])['tls'], {'cert': old_crt, 'key': old_key})
        self.assertEqual(cores.tuic_config(s, [])['inbounds'][0]['tls']['certificate_path'], old_crt)
        info = subscription.tls_info(s)
        self.assertEqual((info['sni'], info['pin']), ('old-panel.internal', certs.fingerprint(old_crt)))
        uid = db.add_user('dave')
        c = subscription.clash(db.settings(), db.user(uid), 'https://203.0.113.7:54321')
        hy = [p for p in c['proxies'] if p['type'] == 'hysteria2'][0]
        self.assertEqual((hy['sni'], hy['fingerprint']), ('old-panel.internal', certs.fingerprint(old_crt)))



    def test_older_file_name_is_read_when_the_new_one_is_missing(self):
        uid = db.add_user('erin')
        u = db.user(uid)
        with open(legacycompat.OLD_FILE, 'w', encoding='utf-8') as f:
            json.dump({'hy2_bare': True}, f)
        legacycompat._cache['key'] = None
        self.assertEqual(legacycompat.in_use(), legacycompat.OLD_FILE)
        self.assertIn(u['hy2_pass'], cores.hysteria_accounts(db.settings(), [u]))
        self.write({})                                   # the new name wins once it is there
        self.assertEqual(legacycompat.in_use(), legacycompat.FILE)
        self.assertNotIn(u['hy2_pass'], cores.hysteria_accounts(db.settings(), [u]))

    def test_doctor_shows_it_only_while_the_file_is_there(self):
        from vps2vpn import doctor
        self.assertEqual(doctor.legacy_compat(), [])
        self.write({'hy2_bare': True, 'tuic': {str(uuid.uuid4()): {'uuid': str(uuid.uuid4()), 'password': 'p4ssw0rd'}}})
        r, = doctor.legacy_compat()
        self.assertIs(r['ok'], True)
        self.assertIn('1 old TUIC logins', r['detail'])
        self.assertIn('none since the panel started', r['detail'])
        zh, = doctor.localized([r], 'zh')
        self.assertIn('1 个旧 TUIC 账号', zh['detail'])

    def test_doctor_warns_when_the_old_certificate_runs_out_soon(self):
        from vps2vpn import doctor
        old_crt, old_key = os.path.join(paths.CERT_DIR, 'legacy.crt'), os.path.join(paths.CERT_DIR, 'legacy.key')
        certs.ensure_self_signed('198.51.100.9')
        shutil.copy(paths.SELF_CRT, old_crt)
        shutil.copy(paths.SELF_KEY, old_key)
        self.write({'cert': {'crt': old_crt, 'key': old_key, 'sni': 'old-panel.internal'}})
        with unittest.mock.patch('vps2vpn.certs.not_after', return_value='2000-01-01'):
            r, = doctor.legacy_compat()
        self.assertIs(r['ok'], False)
        self.assertIn('2000-01-01', r['detail'])

    def test_an_old_style_hy2_login_is_noted(self):
        from vps2vpn import hy2auth
        uid = db.add_user('fay')
        u = db.user(uid)
        self.write({'hy2_bare': True})
        legacycompat._last_old.clear()
        with unittest.mock.patch('vps2vpn.hy2auth.accounts', return_value=cores.hysteria_accounts(db.settings(), [u])):
            self.assertIsNotNone(hy2auth.check('u%d:%s' % (uid, u['hy2_pass'])))
            self.assertIsNone(legacycompat.last_old_login('hy2'))     # vps2vpn's own login is not counted
            self.assertIsNotNone(hy2auth.check(u['hy2_pass']))
            self.assertIsNotNone(legacycompat.last_old_login('hy2'))

    def test_tunnel_entries_are_checked(self):
        self.write({'tunnels': {'203.0.113.5:2053': 42001, '[2001:DB8::1]:2053': 42002, 'evil.example:1': 42003,
                                '198.51.100.1:2053': 80, '198.51.100.2:2053': '42004'}})
        self.assertEqual(legacycompat.tunnel('203.0.113.5', 2053), 42001)
        self.assertEqual(legacycompat.tunnel('2001:db8::1', 2053), 42002)
        self.assertIsNone(legacycompat.tunnel('203.0.113.5', 2054))
        self.assertIsNone(legacycompat.tunnel('198.51.100.1', 2053))      # privileged local port refused
        self.assertIsNone(legacycompat.tunnel('198.51.100.2', 2053))      # not a number

    def test_main_reaches_a_joined_server_through_its_tunnel(self):
        """The sync goes to 127.0.0.1:<forward> while the URL keeps the server's public address and its pin."""
        import http.server
        import ssl
        import threading
        from vps2vpn import cluster
        certs.ensure_self_signed('203.0.113.5')
        seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen['path'] = self.path
                seen['auth'] = self.headers.get('Authorization')
                self.rfile.read(int(self.headers['Content-Length']))
                body = b'{"ok": true, "info": {}, "idmap": {}, "traffic": {}}'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(('127.0.0.1', 0), H)
        srv.handle_error = lambda *a: None             # the refused-pin attempt hangs up mid-handshake
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(paths.SELF_CRT, paths.SELF_KEY)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.write({'tunnels': {'203.0.113.5:2053': srv.server_address[1]}})
            ans, pin = cluster._request({'url': 'https://203.0.113.5:2053/adm', 'key': 'k1',
                                         'pin': certs.fingerprint(paths.SELF_CRT)}, {'users': []}, timeout=5)
            self.assertIs(ans['ok'], True)
            self.assertEqual(pin, certs.fingerprint(paths.SELF_CRT))
            self.assertEqual((seen['path'], seen['auth']), ('/adm/api/node/sync', 'Bearer k1'))
            self.write({'tunnels': {'203.0.113.5:2053': srv.server_address[1]}, 'hy2_bare': True})
            with self.assertRaises(cluster.SyncError):         # a wrong pin is still refused through the tunnel
                cluster._request({'url': 'https://203.0.113.5:2053/adm', 'key': 'k1', 'pin': 'ab' * 32},
                                 {'users': []}, timeout=5)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_server_via_command_and_older_tunnels_entry(self):
        from vps2vpn import __main__ as cli, cluster, doctor
        db.set_settings(servers=[{'id': 'ab12cd34', 'name': 'LA', 'url': 'https://203.0.113.5:2053/p', 'key': 'k',
                                  'pin': '', 'enabled': True, 'info': {}, 'idmap': {}}])
        self.assertEqual(cluster.via_of(db.settings()['servers'][0]), '')
        self.assertEqual(doctor.forwards(), [])
        self.write({'tunnels': {'203.0.113.5:2053': 42001}})         # the older form still works after an upgrade
        self.assertEqual(cluster._via_target(db.settings()['servers'][0]), [('127.0.0.1', 42001)])
        cli.main(['server-via', 'LA', '[::1]:42005'])                 # its own setting wins over the file
        self.assertEqual(db.settings()['servers'][0]['via'], '[::1]:42005')
        self.assertEqual(cluster._via_target(db.settings()['servers'][0]), [('::1', 42005)])
        with self.assertRaises(SystemExit):
            cli.main(['server-via', 'LA', '198.51.100.1:42001'])     # only this machine's loopback
        with self.assertRaises(SystemExit):
            cli.main(['server-via', 'nobody', 'off'])
        cli.main(['server-via', 'ab12cd34', 'off'])
        self.assertNotIn('via', db.settings()['servers'][0])
        self.assertEqual(cluster.via_of(db.settings()['servers'][0]), '127.0.0.1:42001')

    def test_doctor_checks_each_forward(self):
        import socket
        from vps2vpn import doctor
        lst = socket.socket()
        lst.bind(('127.0.0.1', 0))
        lst.listen(1)
        free = socket.socket()
        free.bind(('127.0.0.1', 0))
        closed = free.getsockname()[1]
        free.close()
        try:
            db.set_settings(servers=[
                {'id': 'a1', 'name': 'LA', 'url': 'https://203.0.113.5:2053/p', 'key': 'k', 'pin': '', 'enabled': True,
                 'info': {}, 'idmap': {}, 'via': '127.0.0.1:%d' % lst.getsockname()[1]},
                {'id': 'b2', 'name': 'TW', 'url': 'https://203.0.113.6:2053/p', 'key': 'k', 'pin': '', 'enabled': True,
                 'info': {}, 'idmap': {}, 'via': '127.0.0.1:%d' % closed}])
            r, = doctor.forwards()
            self.assertIs(r['ok'], False)
            self.assertIn('TW', r['detail'])
            self.assertNotIn('LA', r['detail'])
            zh, = doctor.localized([r], 'zh')
            self.assertIn('不通：TW', zh['detail'])
        finally:
            lst.close()

    def layout_sub(self):
        self.write({'layout': {'servers': [
            {'server': 'main', 'label': '\U0001f1f8\U0001f1ec Main · 2.0x', 'v4': '203.0.113.7', 'v6': '2001:db8::7',
             'v6_first': True},
            {'server': 'main', 'label': '\U0001f1f8\U0001f1ec Main(mobile) · 2.0x',
             'relay': {'via': '198.51.100.7', 'ports': {'443': 10443, '8443': 18443}}}]}})
        uid = db.add_user('gail')
        return db.settings(), db.user(uid)

    def test_layout_clash_groups_hold_only_existing_lines(self):
        s, u = self.layout_sub()
        c = subscription.clash(s, u, 'https://203.0.113.7:54321')
        names = [p['name'] for p in c['proxies']]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(names, 'no lines')
        groups = {g['name']: g for g in c['proxy-groups']}
        labels = ['\U0001f1f8\U0001f1ec Main · 2.0x', '\U0001f1f8\U0001f1ec Main(mobile) · 2.0x']
        g = subscription.names(s)
        self.assertEqual(groups[g['proxy']]['proxies'], labels)        # Proxy lists the servers only
        for label in labels:
            grp = groups[label]
            self.assertEqual((grp['type'], grp['hidden']), ('fallback', True))
            self.assertTrue(all(m.startswith(label + ' · ') for m in grp['proxies']))
        self.assertTrue(groups[labels[0]]['proxies'][0].endswith('-IPv6'))     # IPv6 first on that server
        known = set(names) | set(groups) | {'DIRECT', 'REJECT'}
        for grp in c['proxy-groups']:
            self.assertTrue(set(grp['proxies']) <= known, grp['name'])
        relay = [p for p in c['proxies'] if p['name'].startswith(labels[1])]
        self.assertTrue(relay and all(p['server'] == '198.51.100.7' and 'ports' not in p for p in relay))

    def _joined_layout(self, layout, name='Osaka'):
        self.write({'layout': {'servers': layout}})
        uid = db.add_user('member')
        info = cluster.public_info(dict(db.settings(), public_host='198.51.100.5', node_name=name))
        db.set_settings(node_name='Tokyo', sub_flags=False, client_node_status=True, servers=[
            {'id': 'abcd', 'name': name, 'info': info, 'idmap': {str(uid): 42}, 'status': {'state': 'maintenance'}}])
        return db.settings(), db.user(uid)

    def test_duplicate_layout_labels_keep_their_own_lines_in_every_format(self):
        import base64
        import urllib.parse
        s, u = self._joined_layout([
            {'server': 'main', 'label': '東京', 'v4': '192.0.2.1'},
            {'server': 'Osaka', 'label': '東京', 'v4': '198.51.100.5'},
            {'server': 'main', 'label': '東京 2', 'relay': {'via': '203.0.113.9', 'ports': {'443': 10443}}}])
        base = 'https://192.0.2.1'
        c = subscription.clash(s, u, base)
        names = [p['name'] for p in c['proxies']]
        self.assertEqual(len(names), len(set(names)))
        groups = {g['name']: g['proxies'] for g in c['proxy-groups']}
        labels = ['東京', '東京 3', '東京 2']
        self.assertEqual(groups[subscription.names(s)['proxy']], labels)
        self.assertEqual([name for label in labels for name in groups[label]], names)
        sb = subscription.singbox(s, u, base)
        tags = [o['tag'] for o in sb['outbounds']]
        self.assertEqual(len(tags), len(set(tags)))
        self.assertTrue(set(names + labels) <= set(tags))
        links = base64.b64decode(subscription.links_base64(s, u)).decode().splitlines()
        linked = [urllib.parse.unquote(urllib.parse.urlsplit(link).fragment) for link in links]
        sr = subscription.shadowrocket(s, u, base)
        reality = [label + ' · Reality' for label in labels]
        self.assertEqual([x.split(' = ')[0] for x in sr.splitlines() if ' = vless,' in x], reality)
        self.assertEqual([name for name in linked if name.endswith(' · Reality')], reality)
        self.assertEqual([n['group'] for n in nodestatus.for_member(s, dict(u, servers='abcd'))], ['東京 3'])

    def test_new_server_keeps_its_status_when_it_matches_a_migrated_label(self):
        s, u = self._joined_layout([{'server': 'main', 'label': 'Osaka', 'v4': '192.0.2.1'}])
        nodes = nodestatus.for_member(s, u)
        self.assertEqual([(n['id'], n['state']) for n in nodes], [('main', 'ok'), ('abcd', 'maintenance')])
        self.assertEqual([n['group'] for n in nodes], ['Osaka', 'Osaka 2'])
        self.assertEqual(nodestatus.for_member(s, dict(u, servers='abcd')), nodes[1:])
        entries = subscription.nodes(s, u)
        self.assertEqual(subscription.auto_servers(entries, subscription.server_groups(entries), s), ['Osaka'])
        self.assertEqual([name for n in nodes for name in n['names']], [n['name'] for n in entries])

    def test_migrated_and_new_lines_cannot_share_a_shadowrocket_name(self):
        s, u = self._joined_layout([{'server': 'main', 'label': 'East West', 'v4': '192.0.2.1'}], 'East,West ·')
        ns = subscription.nodes(s, u)
        self.assertEqual(len(ns), len({subscription._sr_name(n) for n in ns}))
        self.assertEqual(ns[0]['name'], 'East West · Reality')
        filtered = subscription.nodes(s, dict(u, servers='abcd'))
        self.assertEqual([n['name'] for n in filtered], [n['name'] for n in ns if n['server_id'] == 'abcd'])

    def test_layout_sing_box_links_and_shadowrocket(self):
        import base64
        import urllib.parse
        s, u = self.layout_sub()
        sb = subscription.singbox(s, u, 'https://203.0.113.7:54321')
        tags = [o['tag'] for o in sb['outbounds']]
        self.assertEqual(len(tags), len(set(tags)))
        for o in sb['outbounds']:
            self.assertTrue(set(o.get('outbounds') or []) <= set(tags), o['tag'])
        self.assertTrue(any(t.endswith('· Reality-IPv6') for t in tags))
        links = base64.b64decode(subscription.links_base64(s, u)).decode().split('\n')
        names = [urllib.parse.unquote(x.rsplit('#', 1)[1]) for x in links if '#' in x]
        self.assertIn('\U0001f1f8\U0001f1ec Main · 2.0x · Reality', names)
        sr = subscription.shadowrocket(s, u, 'https://203.0.113.7:54321')
        proxy_lines = [x for x in sr.split('\n') if ' = vless,' in x or '= hysteria2' in x or '= tuic' in x]
        self.assertTrue(proxy_lines)
        self.assertTrue(all('vless' in x and '2001:db8' not in x for x in proxy_lines))


class CertificateRenewalInDoctor(tu.Base):
    """#403: a renewal that keeps failing showed green until the certificate's last day."""

    def run_check(self, valid_hours, status):
        from vps2vpn import doctor
        db.set_settings(cert_status=status)
        s = dict(db.settings(), domain='', public_host='203.0.113.7')
        with unittest.mock.patch('vps2vpn.certs.trusted', return_value=True), \
                unittest.mock.patch('vps2vpn.certs.acme_valid', side_effect=lambda h=24: h <= valid_hours), \
                unittest.mock.patch('vps2vpn.certs.not_after', return_value='2026-12-10'):
            r, = doctor.certificate(s)
        return r

    def test_failed_renewal_in_the_window_is_red(self):
        r = self.run_check(60, 'failed: <urlopen error timed out>')     # 60 h left: renewal is due
        self.assertIs(r['ok'], False)
        self.assertEqual(r['key'], 'le_failing')
        self.assertIn('2026-12-10', r['detail'])
        self.assertIn('timed out', r['detail'])
        from vps2vpn import doctor
        zh, = doctor.localized([r], 'zh')
        self.assertIn('续期失败', zh['detail'])
        self.assertEqual(doctor.repair_for(r), 'cert')               # its Fix button tries again

    def test_failed_try_before_the_window_or_success_stays_green(self):
        self.assertIs(self.run_check(100, 'failed: <urlopen error timed out>')['ok'], True)
        self.assertIs(self.run_check(60, 'ok')['ok'], True)

    def test_last_day_is_red_whatever_the_status(self):
        self.assertIs(self.run_check(10, 'ok')['ok'], False)


if __name__ == '__main__':
    unittest.main()
