"""Regression tests for Track 1 caching, SQL query scoping, and HTTP gzip compression."""
import gzip
import http.client
import json
import os
import sqlite3
import ssl
import tempfile
import unittest
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import aicheck, certs, db, paths, qr, rules, secure, shaper, subscription, web


class _Web(tu.Web):
    """tu.Web server helpers without re-running tu.Web's own tests."""


for _name in [n for n in dir(tu.Web) if n.startswith('test')]:
    setattr(_Web, _name, None)


class PerfCachingTests(_Web):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, admin_hash=secure.hash_password('rightpassword'))

    def test_db_settings_cache_isolation_and_invalidation(self):
        db.set_settings(node_name='alpha', custom_direct=['example.invalid'])
        s1 = db.settings()
        self.assertEqual(s1['node_name'], 'alpha')
        # Mutating returned lists/dicts must not leak into cached settings.
        s1['custom_direct'].append('mutated.invalid')
        s1['servers'].append({'id': 'fake'})
        s2 = db.settings()
        self.assertEqual(s2['custom_direct'], ['example.invalid'])
        self.assertEqual(s2['servers'], [])

        # Transaction rollback invalidates cached settings seen inside the rolled-back tx.
        with self.assertRaises(RuntimeError):
            with db.transaction():
                db.set_settings(node_name='rolled-back')
                self.assertEqual(db.settings()['node_name'], 'rolled-back')
                raise RuntimeError('abort')
        self.assertEqual(db.settings()['node_name'], 'alpha')

        # External SQLite connection write invalidates via PRAGMA data_version.
        ext = sqlite3.connect(paths.DB)
        try:
            ext.execute("INSERT INTO settings(key, value) VALUES('node_name', '\"external\"') "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
            ext.commit()
        finally:
            ext.close()
        self.assertEqual(db.settings()['node_name'], 'external')

    def test_db_user_names_for_targeted_lookup(self):
        u1 = db.add_user('alice', 5)
        u2 = db.add_user('bob', 5)
        db.add_user('charlie', 5)
        self.assertEqual(db.user_names_for([]), {})
        self.assertEqual(db.user_names_for([0, None, u2, u1, u1]), {u1: 'alice', u2: 'bob'})

    def test_rules_custom_split_cached_and_same_as_before(self):
        def old_custom_lists(s, kind='domain'):          # main's version before the cache, as the reference
            seen, out = set(), {}
            for key, _ in rules.CUSTOM_TARGET:
                out[key] = []
                for d in s.get(key) or []:
                    if isinstance(d, str) and d not in seen:
                        seen.add(d)
                        if rules.entry_kind(d) == kind:
                            out[key].append(d[len(rules.KEYWORD):] if kind == 'keyword' else d)
            return out

        s = db.settings()
        s['custom_direct'] = ['a.example.invalid', 'overlap.invalid', '192.0.2.0/24', 'keyword:bank'] * 10
        s['custom_proxy'] = ['overlap.invalid', 'b.example.invalid', '203.0.113.0/24', 'keyword:bank']
        s['custom_block'] = ['b.example.invalid', 'ads.invalid']
        rules._split_custom.cache_clear()
        for kind in ('domain', 'keyword', 'ip'):
            self.assertEqual(rules.custom_lists(s, kind), old_custom_lists(s, kind))
        hits = rules._split_custom.cache_info().hits
        plan = rules.route_plan(s)
        self.assertGreater(rules._split_custom.cache_info().hits, hits)
        # a returned list is the caller's own: changing it changes nothing for the next caller
        rules.custom_lists(s)['custom_direct'].append('mutated.invalid')
        self.assertEqual(rules.custom_lists(s), old_custom_lists(s))
        self.assertEqual(rules.route_plan(s), plan)
        # a changed list is split again, not served from the cache
        s['custom_direct'] = s['custom_direct'] + ['new.example.invalid']
        self.assertIn(('suffix', 'new.example.invalid', 'direct'), rules.route_plan(s))

        s_bad = db.settings()
        s_bad['custom_direct'] = [123, None, {'bad': 1}, ['nested'], 'ok.example.invalid']
        self.assertIn(('suffix', 'ok.example.invalid', 'direct'), rules.route_plan(s_bad))
        self.assertEqual(rules.custom_lists(s_bad, 'domain')['custom_direct'], ['ok.example.invalid'])

    def test_broadly_covered_index_same_as_scanning_every_entry(self):
        def old_broadly_covered(d, own, words):          # #435's version, which scanned every entry per name
            entries = {e for key, _ in rules.CUSTOM_TARGET for e in own[key]}
            if d in entries or any(e.endswith('.' + d) for e in entries):
                return False
            parts = d.split('.')
            return (any('.'.join(parts[i:]) in entries for i in range(1, len(parts)))
                    or any(w in d for key, _ in rules.CUSTOM_TARGET for w in words[key]))

        s = db.settings()
        s['custom_direct'] = ['cn', 'googleapis.cn', 'x.y.icbc.com.cn', 'a..b', '.lead.example', 'keyword:stripe']
        s['custom_proxy'] = ['com', 'google.cn', 'cdn.cloudflare.net']
        s['custom_block'] = ['getui.com', 'deep.sub.umeng.com', 'b']
        own, words = rules.custom_lists(s), rules.custom_lists(s, 'keyword')
        names = [d for d, _ in rules.safety_exceptions(s)] + ['b', 'lead.example', 'y.icbc.com.cn', 'cn', 'com']
        for d in names:
            self.assertEqual(rules.broadly_covered(d, own, words), old_broadly_covered(d, own, words), d)

    def test_config_version_cache_follows_every_account_column(self):
        u = db.user(db.add_user('carol', 5))
        s = db.settings()
        base = 'https://panel.example.invalid'
        v1 = subscription.config_version(s, u, base)
        # counters move all the time and are not in the subscription: same version, served from the cache
        with mock.patch.object(subscription, 'clash', side_effect=AssertionError('rebuilt')):
            self.assertEqual(subscription.config_version(s, dict(u, used_down=u['used_down'] + 10 ** 9,
                                                                 last_seen=12345, sub_fetched_at=6789), base), v1)
        # a key change is a new version
        self.assertNotEqual(subscription.config_version(s, dict(u, uuid='11111111-2222-3333-4444-555555555555'),
                                                        base), v1)
        # a column the key does not know about still keys the cache: clash() runs again
        calls = []
        real = subscription.clash
        with mock.patch.object(subscription, 'clash', side_effect=lambda *a, **k: calls.append(1) or real(*a, **k)):
            subscription.config_version(s, dict(u, some_future_column='x'), base)
        self.assertEqual(calls, [1])
        # so does any setting, and a node's maintenance mark ending by its time
        self.assertNotEqual(subscription.config_version(dict(s, node_name='renamed'), u, base), v1)

    def test_member_page_names_everyone_who_used_a_code(self):
        a = db.user(db.add_user('dave', 50))
        b, c = db.add_user('erin', 5), db.add_user('frank', 5)
        names = db.user_names_for([a['id'], '%d,%d' % (b, c), str(b), str(c), 'x', None])
        self.assertEqual(names, {a['id']: 'dave', b: 'erin', c: 'frank'})

    def test_certs_aicheck_and_client_files_stat_caches(self):
        fp1 = certs.fingerprint(paths.SELF_CRT)
        with mock.patch.object(certs.ssl, 'PEM_cert_to_DER_cert', side_effect=AssertionError('re-parsed')):
            self.assertEqual(certs.fingerprint(paths.SELF_CRT), fp1)

        with tempfile.TemporaryDirectory() as td:
            crt = os.path.join(td, 'c.crt')
            key = os.path.join(td, 'c.key')
            with open(crt, 'w') as f:
                f.write('x')
            with open(key, 'w') as f:
                f.write('k')
            with mock.patch.object(certs.paths, 'ACME_CRT', crt), \
                    mock.patch.object(certs.paths, 'ACME_KEY', key), \
                    mock.patch.object(certs, '_openssl', return_value=b'will not expire') as m_ossl:
                self.assertTrue(certs.acme_valid(24))
                self.assertTrue(certs.acme_valid(24))
                self.assertEqual(m_ossl.call_count, 1)
                with open(crt, 'w') as f:
                    f.write('updated-cert-content')
                self.assertTrue(certs.acme_valid(24))
                self.assertEqual(m_ossl.call_count, 2)

            with mock.patch.object(certs, '_openssl', return_value=b'notAfter=Jan  1 00:00:00 2030 GMT') as m_na:
                self.assertEqual(certs.not_after(crt), '2030-01-01')
                self.assertEqual(certs.not_after(crt), '2030-01-01')
                self.assertEqual(m_na.call_count, 1)

            ai_file = os.path.join(td, 'ai.json')
            sites_ok = {name: {'status': 'ok'} for name in aicheck.SITES}
            with open(ai_file, 'w') as f:
                json.dump({'country': 'JP', 'ip': {'country': 'JP', 'city': 'Tokyo'}, 'sites': sites_ok}, f)
            with mock.patch.object(aicheck, 'FILE', ai_file):
                d1 = aicheck.latest()
                d1['country'] = 'MUTATED'
                d2 = aicheck.latest()
                self.assertEqual(d2['country'], 'JP')
                with open(ai_file, 'w') as f:
                    json.dump({'country': 'SG', 'ip': {'country': 'SG'}, 'sites': sites_ok, 'extra': 1}, f)
                self.assertEqual(aicheck.latest()['country'], 'SG')

            with mock.patch.object(web.paths, 'CLIENT', td):
                with web._client_files_lock:
                    web._client_files_cache.clear()
                self.assertIsNone(web.client_files())
                win = 'vps2vpn-1.0.0-windows-x64-setup.exe'
                win_path = os.path.join(td, win)
                sig_path = win_path + '.sig'
                # Rapid same-tick create, .sig add/remove, and delete must all invalidate immediately.
                for i in range(15):
                    with open(win_path, 'w') as f:
                        f.write('bin-%d' % i)
                    cf1 = web.client_files()
                    self.assertIsNotNone(cf1)
                    self.assertEqual(cf1['version'], '1.0.0')
                    self.assertEqual(cf1['unsigned'], [win])
                    cf1['files']['windows'] = 'mutated'
                    with mock.patch.object(web, '_client_asset', side_effect=AssertionError('re-parsed')):
                        cf2 = web.client_files()
                    self.assertEqual(cf2['files']['windows'], win)
                    with open(sig_path, 'w') as f:
                        f.write('sig-%d' % i)
                    self.assertEqual(web.client_files()['unsigned'], [])
                    os.remove(sig_path)
                    self.assertEqual(web.client_files()['unsigned'], [win])
                    os.remove(win_path)
                    self.assertIsNone(web.client_files())

    def test_qr_svg_cache(self):
        qr.svg.cache_clear()
        orig_matrix = qr.matrix
        with mock.patch.object(qr, 'matrix', side_effect=orig_matrix) as m_mat:
            s1 = qr.svg('https://192.0.2.1/s/tok')
            s2 = qr.svg('https://192.0.2.1/s/tok')
            self.assertEqual(s1, s2)
            self.assertEqual(m_mat.call_count, 1)

    def test_config_version_cache_and_invalidations(self):
        uid = db.add_user('cacheuser', 10)
        u = db.user(uid)
        s = db.settings()
        base = 'https://192.0.2.1:%d' % s['panel_port']
        with subscription._cfg_ver_lock:
            subscription._cfg_ver_cache.clear()
        orig_clash = subscription.clash
        with mock.patch.object(subscription, 'clash', side_effect=orig_clash) as m_clash:
            v1 = subscription.config_version(s, u, base)
            self.assertEqual(subscription.config_version(s, u, base), v1)
            # Volatile traffic counters / line_reports must keep hitting cache.
            u_traffic = dict(u, used_up=123456, used_down=654321)
            s_reports = dict(s, line_reports={'hy2': {'1@main': 1}})
            self.assertEqual(subscription.config_version(s_reports, u_traffic, base), v1)
            self.assertEqual(m_clash.call_count, 1)

            # Dependency changes produce fresh versions immediately.
            self.assertNotEqual(subscription.config_version(dict(s, hy2_port=8444), u, base), v1)
            self.assertNotEqual(subscription.config_version(s, dict(u, enabled=0, disabled_reason='quota'), base), v1)
            with mock.patch.object(shaper, 'active', return_value=True):
                u_slow = dict(u, throttled=1, throttle_mbps=2)
                self.assertNotEqual(subscription.config_version(s, u_slow, base), v1)

            with mock.patch.object(subscription, 'own_country', return_value='SG'):
                v_sg = subscription.config_version(s, u, base)
            with mock.patch.object(subscription, 'own_country', return_value='JP'):
                v_jp = subscription.config_version(s, u, base)
            self.assertNotEqual(v_sg, v_jp)

            # Malformed unhashable items inside custom lists never raise TypeError.
            v_bad = subscription.config_version(dict(s, custom_direct=[{'bad': 1}, 'ok.invalid']), u, base)
            self.assertIsInstance(v_bad, str)

            joined = {
                'id': 'srv2', 'name': 'Tokyo', 'enabled': True,
                'info': {'public_host': '198.51.100.2', 'reality_enabled': True, 'reality_port': 443,
                         'reality_target': 'example.com', 'reality_public_key': 'k', 'reality_short_id': '12',
                         'hy2_enabled': False, 'tuic_enabled': False},
                'idmap': {str(uid): 9},
                'status': {'state': 'maintenance', 'note': 'win', 'until': 2000000000},
            }
            s_ns = dict(s, client_node_status=True, servers=[joined])
            with mock.patch('vps2vpn.nodestatus.time.time', return_value=1999999990):
                v_maint = subscription.config_version(s_ns, u, base)
            with mock.patch('vps2vpn.nodestatus.time.time', return_value=2000000010):
                v_done = subscription.config_version(s_ns, u, base)
            self.assertNotEqual(v_maint, v_done)

    def test_http_send_gzip_compression_and_negotiation(self):
        self.assertFalse(web._accepts_gzip('gzip; q = 0'))
        self.assertTrue(web._accepts_gzip('gzip; q = 0.8'))
        self.assertFalse(web._accepts_gzip('gzip; q = invalid'))

        uid = db.add_user('gzuser', 10)
        tok = db.user(uid)['sub_token']

        def raw_req(path, headers=None, method='GET'):
            c = http.client.HTTPSConnection('127.0.0.1', self.port,
                                            context=ssl._create_unverified_context(), timeout=5)
            c.request(method, path, headers=headers or {})
            r = c.getresponse()
            data = r.read()
            hdrs = dict(r.getheaders())
            st = r.status
            c.close()
            return st, hdrs, data

        # /s/<token>/api/me (>1KB because import links + history) with gzip accepted -> compressed.
        st, hdrs, gz_body = raw_req('/s/%s/api/me' % tok, {'Accept-Encoding': 'gzip, deflate'})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get('Content-Encoding'), 'gzip')
        self.assertIn('Accept-Encoding', hdrs.get('Vary', ''))
        parsed = json.loads(gzip.decompress(gz_body).decode('utf-8'))
        self.assertEqual(parsed['name'], 'gzuser')

        # Explicitly rejected gzip;q=0 -> uncompressed.
        st, hdrs, plain_body = raw_req('/s/%s/api/me' % tok, {'Accept-Encoding': 'gzip;q=0'})
        self.assertEqual(st, 200)
        self.assertIsNone(hdrs.get('Content-Encoding'))
        self.assertEqual(json.loads(plain_body.decode('utf-8'))['name'], 'gzuser')

        # HEAD on a compressible endpoint keeps Content-Encoding/Content-Length parity with GET.
        st, get_hdrs, sub_body = raw_req('/s/%s?format=clash' % tok, {'Accept-Encoding': 'gzip'})
        self.assertEqual(st, 200)
        st_h, head_hdrs, head_body = raw_req('/s/%s?format=clash' % tok, {'Accept-Encoding': 'gzip'}, method='HEAD')
        self.assertEqual(st_h, 200)
        self.assertEqual(head_body, b'')
        self.assertEqual(head_hdrs.get('Content-Encoding'), get_hdrs.get('Content-Encoding'))
        self.assertEqual(head_hdrs.get('Content-Length'), str(len(sub_body)))

        # Unauthenticated small 404 body (<1KB) -> never compressed.
        st, hdrs, small_body = raw_req('/no-such-path', {'Accept-Encoding': 'gzip'})
        self.assertEqual(st, 404)
        self.assertIsNone(hdrs.get('Content-Encoding'))
        self.assertTrue(len(small_body) < 1024)


if __name__ == '__main__':
    unittest.main()
