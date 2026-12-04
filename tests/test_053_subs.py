"""Tests for subscription, clientsync, rule mirror, monitor, aicheck, doctor, abuse, and traffic window fixes."""
import base64
import hashlib
import http.client
import io
import json
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests import test_features as tf
from tests import test_unit as tu
from vps2vpn import __main__ as cli
from vps2vpn import abuse, aicheck, certs, clientsync, cluster, cores, db, doctor, jobs, monitor, paths, rules, secure, subscription, system, web


def _mk(name, quota=0, **kv):
    uid = db.add_user(name, quota)
    if kv:
        db.update_user(uid, **kv)
    return db.user(uid)


class _SubBase(tu.Base):
    def _two_servers(self, main, remote='Example-B', language='en', uid=None):
        u = db.user(uid) if uid else _mk('ann', 10)
        info = cluster.public_info(dict(db.settings(), public_host='198.51.100.5', node_name=remote))
        node = {'id': 'abcd1234', 'name': remote, 'url': 'https://198.51.100.5:1/x', 'key': 'k', 'pin': '',
                'enabled': True, 'info': info, 'idmap': {str(u['id']): 42}}
        db.set_settings(node_name=main, language=language, servers=[node])
        return db.settings(), db.user(u['id'])

    def _assert_unique(self, s, u):
        clash = subscription.clash(s, u, 'https://example.com')
        names = [g['name'] for g in clash['proxy-groups']] + [p['name'] for p in clash['proxies']]
        self.assertEqual(len(names), len(set(names)), names)
        for g in clash['proxy-groups']:
            for ref in g['proxies']:
                self.assertTrue(ref in names or ref in ('DIRECT', 'REJECT'), ref)
        sb = subscription.singbox(s, u, 'https://example.com')
        tags = [o['tag'] for o in sb['outbounds']]
        self.assertEqual(len(tags), len(set(tags)), tags)
        sr = subscription.shadowrocket(s, u, 'https://example.com')
        proxy_part = sr.split('[Proxy]\n')[1].split('\n[Proxy Group]')[0]
        proxies = [line.split(' = ', 1)[0] for line in proxy_part.splitlines() if ' = ' in line]
        self.assertEqual(len(proxies), len(set(proxies)), proxies)
        group_part = sr.split('[Proxy Group]\n')[1].split('\n[')[0]
        heads = [line.split(' = ', 1)[0] for line in group_part.splitlines() if ' = ' in line]
        self.assertEqual(len(heads), len(set(heads)), heads)
        self.assertFalse(set(heads) & set(proxies), (heads, proxies))
        self.assertFalse(set(heads) & {'DIRECT', 'REJECT'}, heads)
        for line in group_part.splitlines():
            if ' = ' not in line:
                continue
            rhs = line.split(' = ', 1)[1]
            members = [p.strip() for p in rhs.split(',')[1:] if '=' not in p]
            for m in members:
                self.assertTrue(m in proxies or m in heads or m in ('DIRECT', 'REJECT'), (line, m))
        return clash


class PassRuleReservedName(_SubBase):
    """#180: PASS-RULE is pre-registered in mihomo, so server groups must avoid it."""

    def test_pass_rule_on_main_or_remote_is_renamed_in_groups(self):
        self.assertIn('PASS-RULE', subscription.CLIENT_RESERVED)
        for lang in ('en', 'zh'):
            for main, remote in (('PASS-RULE', 'Example-B'), ('Example-A', 'PASS-RULE')):
                with self.subTest(lang=lang, main=main, remote=remote):
                    s, u = self._two_servers(main, remote, lang)
                    clash = self._assert_unique(s, u)
                    gnames = [g['name'] for g in clash['proxy-groups']]
                    self.assertNotIn('PASS-RULE', gnames)
                    self.assertIn('PASS-RULE_', gnames)
                    self.assertIn('PASS-RULE Hysteria2', [p['name'] for p in clash['proxies']])
                    db.delete_user(u['id'])

    def test_pass_rule_suffix_collision_and_single_server(self):
        for main, remote in (('PASS-RULE', 'PASS-RULE_'), ('PASS-RULE_', 'PASS-RULE')):
            with self.subTest(main=main):
                s, u = self._two_servers(main, remote)
                self._assert_unique(s, u)
                groups = dict(subscription.server_groups(subscription.nodes(s, u)))
                self.assertEqual(list(groups), ['PASS-RULE_', 'PASS-RULE__'])
                db.delete_user(u['id'])
        db.set_settings(node_name='PASS-RULE', language='en', servers=[])
        u = _mk('solo', 10)
        ns = subscription.nodes(db.settings(), u)
        self.assertTrue(all(n['name'].startswith('PASS-RULE ') for n in ns))
        self._assert_unique(db.settings(), u)


class ShadowrocketNormalizedUniqueness(_SubBase):
    """#182: _sr_label maps ',' -> ' ' and '=' -> '-'; uniqueness checks must compare normalized forms."""

    def test_normalized_server_collisions_stay_unique(self):
        for main, remote in (
            ('East,Edge', 'East Edge'),
            ('East Edge', 'East,Edge'),
            ('East=Edge', 'East-Edge'),
            ('East-Edge', 'East=Edge'),
        ):
            with self.subTest(main=main, remote=remote):
                s, u = self._two_servers(main, remote)
                self._assert_unique(s, u)
                db.delete_user(u['id'])

    def test_normalized_group_collisions_with_entries_and_reserved(self):
        for main, remote in (
            ('Tokyo', 'Tokyo,Reality'),
            ('Proxy,', 'Example-B'),
            ('Example-A', 'DIRECT,'),
            ('Auto,', 'Example-B'),
        ):
            with self.subTest(main=main, remote=remote):
                s, u = self._two_servers(main, remote)
                self._assert_unique(s, u)
                db.delete_user(u['id'])

    def test_non_colliding_server_keeps_normalized_name(self):
        s, u = self._two_servers('East,Edge', 'West,Edge')
        self._assert_unique(s, u)
        sr = subscription.shadowrocket(s, u, 'https://example.com')
        self.assertIn('East Edge = fallback,', sr)
        self.assertIn('West Edge = fallback,', sr)


class _SyncBase(unittest.TestCase):
    SEED = b'\x11' * 32

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.pub = tf._ed25519_sign(self.SEED, b'')[0]
        p = mock.patch.object(clientsync, 'PUBLIC_KEY', self.pub)
        p.start()
        self.addCleanup(p.stop)
        self.web = {}
        o = mock.patch.object(clientsync.netio, '_open', self._open)
        o.start()
        self.addCleanup(o.stop)

    def _open(self, req, timeout=None):
        url = req.full_url if hasattr(req, 'full_url') else req
        if url not in self.web:
            raise OSError('404 ' + url)
        return io.BytesIO(self.web[url])

    def _release(self, version, files):
        assets = []
        for name, data in files.items():
            self.web['https://dl.example/' + name] = data
            assets.append({'name': name, 'browser_download_url': 'https://dl.example/' + name})
            st = clientsync.statement(name, hashlib.sha256(data).hexdigest(), len(data))
            sig = base64.b64encode(tf._ed25519_sign(self.SEED, st)[1]) + b'\n'
            self.web['https://dl.example/' + name + '.sig'] = sig
            assets.append({'name': name + '.sig', 'browser_download_url': 'https://dl.example/' + name + '.sig'})
        self.web[clientsync.RELEASE_API] = json.dumps(
            {'tag_name': 'v' + version, 'prerelease': False, 'assets': assets}).encode()

    def _sync(self, **s):
        return clientsync.sync(dict({'client_auto_update': True}, **s), log=lambda _: None, folder=self.dir)


class ClientSyncIntegrity(_SyncBase):
    """#177/#178: damaged manifest-managed installers must be re-downloaded instead of treated as present."""

    def test_damaged_installer_or_sig_is_repaired_on_next_sync(self):
        win = 'vps2vpn-1.2.3-windows-amd64-setup.exe'
        apk = 'vps2vpn-1.2.3-android-arm64.apk'
        good_win, good_apk = b'good-win-bin', b'good-apk-bin'
        self._release('1.2.3', {win: good_win, apk: good_apk})
        self.assertEqual(self._sync(), '1.2.3')
        self.assertIsNone(self._sync())

        for mutate in (
            lambda p: pathlib.Path(p).write_bytes(b''),
            lambda p: pathlib.Path(p).write_bytes(b'bad!' + b'x' * (len(good_win) - 4)),
            lambda p: os.unlink(p),
            lambda p: pathlib.Path(p + '.sig').write_bytes(b'not-base64!!!\n'),
            lambda p: pathlib.Path(p + '.sig').write_bytes(b'A' * (clientsync.MAX_SIG + 10)),
        ):
            mutate(os.path.join(self.dir, win))
            with mock.patch.object(clientsync, '_download', wraps=clientsync._download) as dl:
                self.assertEqual(self._sync(), '1.2.3')
                self.assertEqual(dl.call_count, 1)
            with open(os.path.join(self.dir, win), 'rb') as f:
                self.assertEqual(f.read(), good_win)
            self.assertTrue(clientsync._cached_ok(self.dir, win))
            self.assertIsNone(self._sync())

        # If repair download fails, sync raises OSError instead of reporting up to date.
        pathlib.Path(os.path.join(self.dir, win)).write_bytes(b'corrupted')
        saved = self.web.pop('https://dl.example/' + win)
        with self.assertRaises(OSError):
            self._sync()
        self.web['https://dl.example/' + win] = saved
        self.assertEqual(self._sync(), '1.2.3')

    def test_held_version_still_respects_manual_newer_installer(self):
        with open(os.path.join(self.dir, 'vps2vpn-9.0.0-windows-amd64-setup.exe'), 'wb') as f:
            f.write(b'manual')
        with open(os.path.join(self.dir, 'vps2vpn-9.0.0-windows-amd64-setup.exe.sig'), 'wb') as f:
            f.write(b'manual-sig\n')
        self._release('1.2.3', {'vps2vpn-1.2.3-windows-amd64-setup.exe': b'older'})
        self.assertIsNone(self._sync())
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'vps2vpn-1.2.3-windows-amd64-setup.exe')))

    def test_manual_newer_build_of_one_platform_does_not_hold_back_another(self):
        with open(os.path.join(self.dir, 'vps2vpn-9.0.0-windows-amd64-setup.exe'), 'wb') as f:
            f.write(b'manual')
        with open(os.path.join(self.dir, 'vps2vpn-9.0.0-windows-amd64-setup.exe.sig'), 'wb') as f:
            f.write(b'manual-sig\n')
        self._release('1.2.3', {'vps2vpn-1.2.3-windows-amd64-setup.exe': b'older',
                                'vps2vpn-1.2.3-android-arm64.apk': b'apk'})
        self.assertEqual(self._sync(), '1.2.3')
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'vps2vpn-1.2.3-android-arm64.apk')))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'vps2vpn-1.2.3-windows-amd64-setup.exe')))


class ClientSyncArchSlots(_SyncBase):
    """#179: cleanup must group by platform/arch slot, not OS alone."""

    def test_updating_one_windows_arch_keeps_older_sibling_arch(self):
        amd9 = 'vps2vpn-1.0.9-windows-amd64-setup.exe'
        arm9 = 'vps2vpn-1.0.9-windows-arm64-setup.exe'
        self._release('1.0.9', {amd9: b'amd9', arm9: b'arm9'})
        self.assertEqual(self._sync(), '1.0.9')

        amd10 = 'vps2vpn-1.0.10-windows-amd64-setup.exe'
        arm10 = 'vps2vpn-1.0.10-windows-arm64-setup.exe'
        self._release('1.0.10', {amd10: b'amd10', arm10: b'arm10'})
        saved_arm = self.web.pop('https://dl.example/' + arm10)
        self.assertEqual(self._sync(), '1.0.10')
        files = sorted(n for n in os.listdir(self.dir) if not n.startswith('.'))
        self.assertEqual(files, sorted([arm9, arm9 + '.sig', amd10, amd10 + '.sig']))
        self.assertEqual(set(clientsync._manifest(self.dir)), {arm9, amd10})

        # Once arm64 succeeds in the next round, only the older arm64 build is removed.
        self.web['https://dl.example/' + arm10] = saved_arm
        self.assertEqual(self._sync(), '1.0.10')
        files = sorted(n for n in os.listdir(self.dir) if not n.startswith('.'))
        self.assertEqual(files, [amd10, amd10 + '.sig', arm10, arm10 + '.sig'])
        self.assertEqual(set(clientsync._manifest(self.dir)), {amd10, arm10})


def _serve_raw(responses):
    """One-shot loopback HTTP server returning raw byte payloads from a list or callable(path)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(('127.0.0.1', 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def run():
        idx = 0
        while not stop.is_set():
            srv.settimeout(0.2)
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2)
                try:
                    req = conn.recv(4096).decode('latin-1', 'replace')
                except OSError:
                    continue
                path = req.split(' ', 2)[1] if ' ' in req else '/'
                if callable(responses):
                    payload = responses(path, idx)
                else:
                    payload = responses[min(idx, len(responses) - 1)]
                idx += 1
                try:
                    conn.sendall(payload)
                except OSError:
                    pass

    th = threading.Thread(target=run, daemon=True)
    th.start()

    def close():
        stop.set()
        try:
            srv.close()
        except OSError:
            pass
        th.join(timeout=2)

    return 'http://127.0.0.1:%d' % port, close


class RuleFetchIntegrity(tu.Base):
    """#196: short non-chunked reads, oversized Content-Length, and HTTPException must trigger fallback."""

    def test_short_read_oversized_and_truncated_chunked_fall_back_to_cdn(self):
        good_body = b'+.alpha.example\n+.beta.example\n+.gamma.example\n'
        short_body = b'+.alpha.example\n+.beta.example\n'
        good_resp = (b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s'
                     % (len(good_body), good_body))
        bad_responses = [
            # Short non-chunked response with valid Shadowrocket domain prefix
            b'HTTP/1.1 200 OK\r\nContent-Length: 99\r\nConnection: close\r\n\r\n' + short_body,
            # Truncated chunked response (missing 0\r\n\r\n terminator)
            b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n%x\r\n%s\r\n'
            % (len(short_body), short_body),
            # Malformed HTTP status line -> HTTPException wrapped as OSError
            b'GARBAGE\r\n\r\n',
            # Conflicting Content-Length headers
            b'HTTP/1.1 200 OK\r\nContent-Length: 10\r\nContent-Length: 20\r\nConnection: close\r\n\r\n0123456789',
        ]
        for bad in bad_responses:
            with self.subTest(bad=bad[:32]):
                base, close = _serve_raw(lambda p, i, b=bad: b if '/main' in p else good_resp)
                try:
                    with mock.patch.object(rules, 'upstream_url',
                                           side_effect=lambda name, fmt, cdn=False:
                                           '%s/%s' % (base, 'cdn' if cdn else 'main')):
                        out = rules.fetch_converted('private', 'shadowrocket')
                finally:
                    close()
                self.assertEqual(out, b'DOMAIN-SUFFIX,alpha.example\nDOMAIN-SUFFIX,beta.example\nDOMAIN-SUFFIX,gamma.example\n')

    def test_valid_chunked_and_close_delimited_responses_still_succeed(self):
        body = b'+.valid.example\n'
        chunked = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
                   b'%x\r\n%s\r\n0\r\n\r\n' % (len(body), body))
        close_delim = b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n' + body
        for resp in (chunked, close_delim):
            base, close = _serve_raw([resp])
            try:
                self.assertEqual(rules._fetch(base + '/ok'), body)
            finally:
                close()

    def test_oversized_content_length_rejected_before_reading_full_body(self):
        # Declared Content-Length above MAX_RULE_DOWNLOAD_BYTES fails immediately even if body is small.
        resp = b'HTTP/1.1 200 OK\r\nContent-Length: 999999\r\nConnection: close\r\n\r\nsmall'
        base, close = _serve_raw([resp])
        try:
            with mock.patch.object(rules, 'MAX_RULE_DOWNLOAD_BYTES', 128):
                with self.assertRaises(OSError):
                    rules._fetch(base + '/big')
        finally:
            close()

    def test_both_mirrors_short_read_preserves_existing_rule_file(self):
        paths.ensure_dirs()
        dst = rules.local_file('private', 'shadowrocket')
        old = b'DOMAIN-SUFFIX,kept.example\n'
        paths.write_atomic(dst, old, 0o644)
        short = b'HTTP/1.1 200 OK\r\nContent-Length: 99\r\nConnection: close\r\n\r\n+.partial.example\n+.second.example\n'
        base, close = _serve_raw([short])
        try:
            with mock.patch.object(rules, 'SETS', {'private': ('geosite', 'private')}), \
                 mock.patch.object(rules, 'FORMATS', ('shadowrocket',)), \
                 mock.patch.object(rules, 'upstream_url', side_effect=lambda name, fmt, cdn=False: base + '/r'):
                self.assertEqual(rules.refresh(log=lambda _: None), 0)
        finally:
            close()
        self.assertEqual(pathlib.Path(dst).read_bytes(), old)


class RuleMirrorHealth(tu.Base):
    """#197: doctor.rule_mirror must check all SETS x FORMATS files, not just any present file."""

    def test_missing_empty_or_partial_rule_files_fail_health_check(self):
        paths.ensure_dirs()
        # Unrelated file alone must not fake a valid mirror age.
        pathlib.Path(os.path.join(paths.RULES, 'unrelated.txt')).write_bytes(b'hello')
        self.assertIsNone(rules.mirror_age())
        self.assertTrue(rules.incomplete())
        res = doctor.rule_mirror()[0]
        self.assertFalse(res['ok'])
        self.assertEqual(res['key'], 'rules_never')

        # Only some expected files exist (fresh mtime) -> partial failure.
        first = rules.local_file('private', 'clash')
        pathlib.Path(first).write_bytes(b'data')
        res = doctor.rule_mirror()[0]
        self.assertFalse(res['ok'])
        self.assertEqual(res['key'], 'rules_partial')
        zh = doctor.localized([res], 'zh')[0]
        self.assertIn('1/', zh['detail'])

        # Populate all expected files except leave one 0-byte empty -> still partial failure.
        for name in rules.SETS:
            for fmt in rules.FORMATS:
                pathlib.Path(rules.local_file(name, fmt)).write_bytes(b'valid')
        last = rules.local_file('cn-ip', 'shadowrocket')
        pathlib.Path(last).write_bytes(b'')
        self.assertTrue(rules.incomplete())
        res = doctor.rule_mirror()[0]
        self.assertFalse(res['ok'])
        self.assertEqual(res['key'], 'rules_partial')

        # Populate the last file -> passes.
        pathlib.Path(last).write_bytes(b'DOMAIN-SUFFIX,cn\n')
        self.assertFalse(rules.incomplete())
        res = doctor.rule_mirror()[0]
        self.assertTrue(res['ok'])
        self.assertEqual(res['key'], 'rules_age')

        # One stale file older than 3 days -> fails age check.
        stale = time.time() - 4 * 86400
        os.utime(first, (stale, stale))
        res = doctor.rule_mirror()[0]
        self.assertFalse(res['ok'])
        self.assertEqual(res['key'], 'rules_age')


class _FakeTls:
    def __init__(self, chunks):
        self._chunks = iter(chunks)

    def sendall(self, data):
        pass

    def recv(self, n):
        return next(self._chunks, b'')

    def settimeout(self, value):
        self.timeouts = getattr(self, 'timeouts', []) + [value]

    def close(self):
        pass


class MonitorProbeFraming(unittest.TestCase):
    """#193: probe must read complete headers across recv splits and skip interim 1xx responses."""

    def _run_probe(self, chunks, path='/'):
        tls = _FakeTls(chunks)
        sock = mock.MagicMock()
        ctx = mock.MagicMock()
        ctx.wrap_socket.return_value = tls
        with mock.patch.object(monitor.socket, 'getaddrinfo',
                               return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, '', ('198.51.100.1', 443))]), \
             mock.patch.object(monitor.socket, 'create_connection', return_value=sock), \
             mock.patch.object(monitor.ssl, 'create_default_context', return_value=ctx):
            return monitor.probe('example.com', path, socket.AF_INET)

    def test_every_read_gets_only_what_is_left_of_one_budget(self):
        """#190: a trickle of small reads cannot stretch a probe past its timeout."""
        clock = [100.0]

        class Slow(_FakeTls):
            def recv(self, n):
                clock[0] += 3                       # every read takes 3 s
                return b'X-Pad: 1\r\n'          # and never finishes the headers

        tls = Slow([])
        ctx = mock.MagicMock()
        ctx.wrap_socket.return_value = tls
        with mock.patch.object(monitor.socket, 'getaddrinfo',
                               return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, '', ('198.51.100.1', 443))]), \
             mock.patch.object(monitor.socket, 'create_connection', return_value=mock.MagicMock()), \
             mock.patch.object(monitor.ssl, 'create_default_context', return_value=ctx), \
             mock.patch.object(monitor.time, 'monotonic', side_effect=lambda: clock[0]):
            r = monitor.probe('example.com', '/', socket.AF_INET, timeout=8)
        self.assertFalse(r['ok'])
        self.assertIn('deadline', r['error'])
        self.assertTrue(all(0 < t <= 8 for t in tls.timeouts))
        self.assertLess(tls.timeouts[-1], tls.timeouts[0])   # the later reads got less
        self.assertLessEqual(clock[0] - 100.0, 9)

    def test_split_status_line_across_every_boundary(self):
        resp = b'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n'
        for i in range(1, len(resp)):
            with self.subTest(split=i):
                r = self._run_probe([resp[:i], resp[i:]])
                self.assertEqual((r['ok'], r['status']), (True, 204))

    def test_interim_1xx_responses_are_skipped_for_final_status(self):
        r = self._run_probe([b'HTTP/1.1 100 Continue\r\n\r\n', b'HTTP/1.1 103 Early Hints\r\nLink: <a>\r\n\r\n',
                             b'HTTP/1.1 200 OK\r\n\r\n'])
        self.assertEqual((r['ok'], r['status']), (True, 200))

        # 100 Continue followed by 503 must report failure, not 100 success.
        r = self._run_probe([b'HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 503 Service Unavailable\r\n\r\n'])
        self.assertEqual((r['ok'], r['status']), (False, 503))

        # 100 Continue followed by EOF with no final response fails cleanly.
        r = self._run_probe([b'HTTP/1.1 100 Continue\r\n\r\n'])
        self.assertFalse(r['ok'])
        self.assertIn('error', r)

    def test_trace_body_after_interim_headers_extracts_loc(self):
        r = self._run_probe([
            b'HTTP/1.1 103 Early Hints\r\n\r\nHTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nfl=1\n',
            b'loc=JP\n',
        ], path='/cdn-cgi/trace')
        self.assertEqual((r['ok'], r['status'], r.get('loc')), (True, 200, 'JP'))

    def test_oversized_headers_and_bad_status_fail_bounded(self):
        r = self._run_probe([b'HTTP/1.1 200 OK\r\nX-Pad: ' + b'a' * 20000 + b'\r\n\r\n'])
        self.assertFalse(r['ok'])
        r = self._run_probe([b'NOT_HTTP 200 OK\r\n\r\n'])
        self.assertFalse(r['ok'])
        r = self._run_probe([b'HTTP/1.1 403 Forbidden\r\n\r\n'])
        self.assertEqual((r['ok'], r['status']), (False, 403))


class AicheckLiveSchema(tu.Base):
    """#191: ip_info and consumers must coerce external JSON fields instead of storing raw values."""

    def test_ip_info_coerces_string_booleans_and_non_str_fields(self):
        answers = {
            'ipinfo.io': (200, {}, json.dumps({'country': ['ZZ'], 'city': None, 'org': 42, 'region': ['R']}).encode(), ''),
            'ip-api.com': (200, {}, json.dumps({
                'status': 'success', 'countryCode': 'JP', 'isp': 99,
                'hosting': 'false', 'proxy': 'false', 'mobile': ['no'],
            }).encode(), ''),
        }

        def req(url, *a, **kw):
            for k, v in answers.items():
                if k in url:
                    return v
            return 0, {}, b'', url

        with mock.patch.object(aicheck, '_req', side_effect=req):
            info = aicheck.ip_info()
        self.assertEqual(info['country'], 'JP')
        self.assertEqual((info['city'], info['org'], info['isp']), ('', '', ''))
        self.assertIs(info['hosting'], False)
        self.assertIs(info['proxy'], False)
        self.assertNotIn('mobile', info)
        self.assertEqual(info['kind'], 'residential')

        # Non-bool non-true/false hosting value must not become True or fabricate 'residential'.
        answers['ip-api.com'] = (200, {}, json.dumps({'status': 'success', 'hosting': ['weird']}).encode(), '')
        with mock.patch.object(aicheck, '_req', side_effect=req):
            info2 = aicheck.ip_info()
        self.assertNotIn('hosting', info2)
        self.assertNotIn('kind', info2)

    def test_run_quick_setup_place_name_and_ai_text_survive_malformed_ip_info(self):
        bad_ip = {'country': ['ZZ'], 'city': {'name': 'Example'}, 'org': ['AS1'], 'kind': ['hosting']}
        with mock.patch.object(aicheck, 'ip_info', return_value=bad_ip), \
             mock.patch.object(aicheck, 'trace', return_value={}), \
             mock.patch.object(aicheck, '_req', return_value=(200, {}, b'{}', 'https://example.com/')):
            res = aicheck.run()
        self.assertIsNotNone(aicheck.latest())
        self.assertEqual(aicheck.place_name(res), '')
        self.assertEqual(aicheck.place_name({'country': 'US', 'ip': {'city': ['Bad'], 'country': ['US']}}), '美国')
        cli.quick_setup(res)
        self.assertEqual(db.settings()['node_name'], 'vps2vpn')
        brief = cli.ai_brief(res)
        self.assertEqual(brief['org'], '')
        text = jobs.ai_text({'country': ['ZZ'], 'ip': {'city': {'x': 1}, 'org': 99, 'kind': ['bad']},
                             'sites': res['sites'], 'advice': [None, 'tip']})
        self.assertIn('tip', text)


class DoctorUnknownSummary(tu.Base):
    """#225: non-intentional ok=None checks must not be summarized as All good."""

    def test_report_text_telegram_and_cli_exit_code(self):
        neutral = [
            doctor._check('disk', True, '10 GB free', key='disk', mb=10240),
            doctor._check('reality_camouflage', None, 'skipped', key='skip_xray'),
            doctor._check('hysteria_api', None, 'skipped', key='skip_hy2'),
            doctor._check('certificate', None, 'self-signed', key='self_chosen'),
            doctor._check('speed_limits', None, 'unsupported', key='limits_unsupported', n=1),
        ]
        self.assertTrue(doctor.report_text(neutral).endswith('\nAll good.'))

        # Empty results must not say All good.
        self.assertIn('No checks ran.', doctor.report_text([]))

        # Non-intentional ok=None states count as unknown.
        for unk in (
            doctor._check('outbound', None, 'check failed: boom', key='check_failed'),
            doctor._check('address', None, 'ip unknown', key='ip_unknown'),
            doctor._check('certificate', None, 'self-signed; LE failed', key='self_failed'),
        ):
            with self.subTest(key=unk['key']):
                rows = [neutral[0], unk]
                txt = doctor.report_text(rows)
                self.assertNotIn('All good.', txt)
                self.assertIn('1 check(s) unknown', txt)

                for lang in ('zh', 'en'):
                    db.set_settings(language=lang)
                    with mock.patch.object(doctor, 'run_all', return_value=rows):
                        tg = jobs.tg_command('/doctor')
                    self.assertNotIn('✅', tg)
                    self.assertIn('⚠️', tg)

        # Problem + unknown together.
        both = [doctor._check('disk', False, '10 MB free', 'free it', 'disk', mb=10),
                doctor._check('outbound', None, 'check failed: x', key='check_failed')]
        self.assertIn('1 problem(s) found, 1 unknown.', doctor.report_text(both))
        db.set_settings(language='en')
        with mock.patch.object(doctor, 'run_all', return_value=both):
            tg = jobs.tg_command('/doctor')
        self.assertIn('❌', tg)
        self.assertIn('⚠️', tg)

        # CLI exit code remains unchanged (0 unless ok is False).
        with mock.patch('sys.stdout', new_callable=io.StringIO):
            with mock.patch.object(doctor, 'run_all', return_value=[neutral[0], both[1]]):
                with self.assertRaises(SystemExit) as cm:
                    cli.main(['doctor'])
                self.assertEqual(cm.exception.code, 0)
            with mock.patch.object(doctor, 'run_all', return_value=both):
                with self.assertRaises(SystemExit) as cm:
                    cli.main(['doctor'])
                self.assertEqual(cm.exception.code, 1)

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_frontend_run_doctor_renders_unknown_and_neutral_states(self):
        app_path = os.path.join(os.path.dirname(doctor.__file__), 'static', 'app.js')
        with open(app_path, encoding='utf-8') as f:
            src = f.read()
        start = src.index('const DOCTOR_SKIP_KEYS')
        end = src.index('const AI_KIND')
        fn_src = src[start:end]
        zh_block = src[src.index('doctor:'):src.index("fix: '怎么修'")]
        en_block = src[src.index('doctor:', src.index('\n  en: {')):src.index("fix: 'Fix'")]
        script = f'''
const T = {{
  zh: {{{zh_block} doctor_bad_1: '个问题', doctor_unknown_1: '项无法判断', fix: '怎么修'}},
  en: {{{en_block} fix: 'Fix'}}
}};
let L = 'en';
const t = k => (T[L] && T[L][k]) || T.en[k] || k;
const tn = (k, n) => (n === 1 && T[L] && T[L][k + '_1']) || t(k);
function h(tag, attrs, ...kids) {{
  return {{tag, attrs: attrs || {{}}, kids: kids.flat(Infinity).filter(x => x != null && x !== false)}};
}}
const chip = (kind, text) => h('span', {{class: 'chip ' + kind}}, text);
const xdetail = text => h('div', {{class: 'xdetail'}}, text);
const retryBox = m => h('div', null, m);
let payload = [];
const api = async () => ({{results: payload}});
{fn_src}
(async () => {{
  const box = {{replaceChildren(...c) {{ this.children = c; }}}};
  const btn = {{disabled: false}};
  // Case 1: crashed check -> warn chip + dot warn, not All good
  L = 'en';
  payload = [{{id: 'disk', ok: true, name: 'disk'}}, {{id: 'outbound', ok: null, key: 'check_failed', name: 'outbound', state: 'unknown'}}];
  await runDoctor(btn, box);
  const chip1 = box.children[0].kids[0];
  if (!chip1.attrs.class.includes('warn') || !chip1.kids[0].includes('1 check unknown')) throw Error('bad en unknown: ' + JSON.stringify(chip1));
  if (!box.children[2].kids[0].attrs.class.includes('warn')) throw Error('missing warn dot');

  // Case 2: Chinese unknown
  L = 'zh';
  await runDoctor(btn, box);
  const chip2 = box.children[0].kids[0];
  if (!chip2.attrs.class.includes('warn') || !chip2.kids[0].includes('1 项无法判断')) throw Error('bad zh unknown: ' + JSON.stringify(chip2));

  // Case 3: intentional skip stays All good
  L = 'en';
  payload = [{{id: 'disk', ok: true, name: 'disk'}}, {{id: 'certificate', ok: null, key: 'self_chosen', state: 'skipped'}}];
  await runDoctor(btn, box);
  if (!box.children[0].kids[0].attrs.class.includes('ok')) throw Error('skip should stay ok');

  // Case 4: empty results -> warn
  payload = [];
  await runDoctor(btn, box);
  if (!box.children[0].kids[0].attrs.class.includes('warn')) throw Error('empty should warn');
}})().catch(e => {{ console.error(e); process.exit(1); }});
'''
        p = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)


class AbuseRealityCoverage(tu.Base):
    """#223: failed Xray queries must not claim reality-ips coverage in abuse.scan."""

    def test_xray_api_returns_none_on_nonzero_exit(self):
        s = db.settings()
        with mock.patch.object(cores.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 1, '', 'err')):
            self.assertIsNone(cores._xray_api(s, 'statsgetallonlineusers'))
        with mock.patch.object(cores.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 0, '', '')):
            self.assertEqual(cores._xray_api(s, 'statsgetallonlineusers'), '')

    def test_scan_omits_reality_ips_when_xray_fails_alone_or_with_hy2(self):
        s = dict(db.settings(), reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
        for exc_or_ret in (None, OSError('missing'), subprocess.TimeoutExpired(['xray'], 4)):
            with self.subTest(xray=exc_or_ret):
                kw = {'side_effect': exc_or_ret} if isinstance(exc_or_ret, BaseException) else {'return_value': exc_or_ret}
                with mock.patch.object(cores.os.path, 'exists', return_value=True), \
                     mock.patch.object(cores, '_xray_api', **kw):
                    abuse.scan(s)
                self.assertEqual(abuse.latest()['coverage'], [])

        # Even if Hysteria succeeds, a failed Xray query must not claim reality-ips.
        s2 = dict(db.settings(), reality_enabled=True, hy2_enabled=True, tuic_enabled=False)
        with mock.patch.object(abuse, '_hy2_streams', return_value=[]), \
             mock.patch.object(cores.os.path, 'exists', return_value=True), \
             mock.patch.object(cores, '_xray_api', return_value=None), \
             mock.patch.object(cores.urllib.request, 'urlopen', return_value=io.BytesIO(b'{}')):
            abuse.scan(s2)
        self.assertEqual(abuse.latest()['coverage'], ['hy2'])

    def test_scan_omits_reality_ips_on_partial_user_ip_failure_and_keeps_on_empty_success(self):
        s = dict(db.settings(), reality_enabled=True, hy2_enabled=False, tuic_enabled=False)

        def partial(_s, cmd, *args, timeout=4):
            if cmd == 'statsgetallonlineusers':
                return 'u7 u8'
            return '"198.51.100.1": 1' if args[-1] == 'u7' else None

        with mock.patch.object(cores.os.path, 'exists', return_value=True), \
             mock.patch.object(cores, '_xray_api', side_effect=partial):
            rep = abuse.scan(s)
        self.assertEqual(rep[7]['ips'], 1)
        self.assertIn(8, rep)
        self.assertEqual(abuse.latest()['coverage'], [])

        # Successful Xray query with 0 users online DOES claim reality-ips coverage.
        with mock.patch.object(cores.os.path, 'exists', return_value=True), \
             mock.patch.object(cores, '_xray_api', return_value=''):
            rep = abuse.scan(s)
        self.assertEqual(rep, {})
        self.assertEqual(abuse.latest()['coverage'], ['reality-ips'])

    def test_app_js_does_not_say_no_online_connections_when_coverage_is_empty(self):
        app_path = os.path.join(os.path.dirname(doctor.__file__), 'static', 'app.js')
        with open(app_path, encoding='utf-8') as f:
            src = f.read()
        self.assertIn('abuse_unavail:', src)
        self.assertIn("ab.coverage.length ? 'abuse_none'", src)


class TcpFirstWording(unittest.TestCase):
    """#184: tcp_first text must clarify Clash/vps2vpn app vs sing-box list-order-only behavior."""

    def test_zh_and_en_tcp_first_mention_clash_our_app_and_singbox(self):
        app_path = os.path.join(os.path.dirname(doctor.__file__), 'static', 'app.js')
        with open(app_path, encoding='utf-8') as f:
            src = f.read()
        zh, en = src[:src.index('\n  en: {')], src[src.index('\n  en: {'):]
        zh_line = next(l for l in zh.splitlines() if 'tcp_first:' in l)
        en_line = next(l for l in en.splitlines() if 'tcp_first:' in l)
        for token in ('vps2vpn', 'Clash', 'sing-box', 'Reality'):
            self.assertIn(token, zh_line)
            self.assertIn(token, en_line)
        self.assertIn('只把 Reality 排在前面', zh_line)
        self.assertIn('only list Reality first', en_line)


class TrafficCalendarServerToday(tu.Base):
    """#205: traffic endpoints return server host-local today and kit.js builds the 30-day window from it."""

    req = tu.Web.req

    def setUp(self):
        super().setUp()
        db.set_settings(public_host='127.0.0.1', setup_done=True, member_path='mem', panel_path='adm',
                        admin_hash=secure.hash_password('rightpassword'))
        certs.ensure_self_signed('127.0.0.1')
        self.httpd = web.Server(('127.0.0.1', 0), web.Handler, web.TLSContext())
        self.port = self.httpd.server_address[1]
        db.set_settings(panel_port=self.port)
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        self.cookie = ''
        web._fails.clear()
        self._apply = web.apply_async
        web.apply_async = lambda force=False: None

    def tearDown(self):
        web.apply_async = self._apply
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(5)
        super().tearDown()

    def j(self, *a):
        st, body, _ = self.req(*a)
        return st, json.loads(body or b'{}')

    def test_endpoints_return_host_local_today_matching_add_traffic(self):
        u = _mk('bob', 10)
        fixed = time.struct_time((2026, 11, 28, 17, 0, 0, 5, 332, 0))
        with mock.patch.object(db.time, 'localtime', return_value=fixed):
            db.add_traffic(u['id'], 123, 456, now=1795885200)
            today = db.local_day()
            self.assertEqual(today, '2026-11-28')

            st, _ = self.j('POST', '/adm/api/login', {'username': 'admin', 'password': 'rightpassword'})
            self.assertEqual(st, 200)
            st, tr = self.j('GET', '/adm/api/traffic?days=30')
            self.assertEqual(st, 200)
            self.assertEqual(tr['today'], '2026-11-28')
            self.assertEqual(tr['days'][-1]['day'], '2026-11-28')

            st, hist = self.j('GET', '/adm/api/users/%d/history?days=30' % u['id'])
            self.assertEqual(st, 200)
            self.assertEqual(hist['today'], '2026-11-28')
            self.assertEqual(hist['days'][-1]['day'], '2026-11-28')

            st, me = self.j('GET', '/s/%s/api/me' % u['sub_token'])
            self.assertEqual(st, 200)
            self.assertEqual(me['today'], '2026-11-28')
            self.assertEqual(me['history'][-1]['day'], '2026-11-28')

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_kit_day_window_and_consumers_across_timezones_and_dst(self):
        static_dir = os.path.join(os.path.dirname(doctor.__file__), 'static')
        kit_src = pathlib.Path(os.path.join(static_dir, 'kit.js')).read_text(encoding='utf-8')
        app_src = pathlib.Path(os.path.join(static_dir, 'app.js')).read_text(encoding='utf-8')
        mem_src = pathlib.Path(os.path.join(static_dir, 'member.js')).read_text(encoding='utf-8')
        self.assertIn('last30(r.today)', app_src)
        self.assertIn('dayWindow(me.today, 30)', mem_src)

        fn_start = kit_src.index('function dayWindow(')
        fn_end = kit_src.index('/* Day-by-day stacked bars')
        day_window_src = kit_src[fn_start:fn_end]
        home_start = app_src.index('function updateHome()')
        home_end = app_src.index('function drawUsers()')
        update_home_src = app_src[home_start:home_end]

        script = day_window_src + r'''
const assert = require('node:assert');
// Server says 2026-11-28 while browser clock is ahead (Asia/Singapore) or across DST boundaries.
for (const [today, first, last] of [
  ['2026-11-28', '2026-10-30', '2026-11-28'],
  ['2026-11-01', '2026-10-03', '2026-11-01'],
  ['2026-03-09', '2026-02-08', '2026-03-09'],
  ['2024-03-01', '2024-02-01', '2024-03-01'],
  ['2027-01-05', '2026-12-07', '2027-01-05'],
]) {
  const w = dayWindow(today, 30);
  assert.strictEqual(w.length, 30);
  assert.strictEqual(new Set(w).size, 30);
  assert.strictEqual(w[0], first);
  assert.strictEqual(w[29], last);
}

// Fallback when `today` is absent or invalid uses browser local day without DST duplicates/skips.
const RealDate = Date;
function testFallbackAt(iso) {
  const fixed = new RealDate(iso);
  global.Date = class extends RealDate {
    constructor(...args) { return args.length ? new RealDate(...args) : new RealDate(fixed.getTime()); }
    static now() { return fixed.getTime(); }
    static UTC(...args) { return RealDate.UTC(...args); }
  };
  try {
    const w = dayWindow(null, 30);
    assert.strictEqual(w.length, 30);
    assert.strictEqual(new Set(w).size, 30);
    const bad = dayWindow('2026-02-30', 30);
    assert.deepStrictEqual(bad, w);
    return w;
  } finally {
    global.Date = RealDate;
  }
}
const wFall = testFallbackAt('2026-11-01T23:30:00-05:00');
const expFall = new RealDate('2026-11-01T23:30:00-05:00');
const fmtLocal = d => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
assert.strictEqual(wFall[29], fmtLocal(expFall));
if (process.env.TZ === 'America/New_York') {
  assert.strictEqual(wFall[29], '2026-11-01');
  assert.strictEqual(wFall[28], '2026-10-31');
}
const wSpring = testFallbackAt('2026-03-09T00:30:00-04:00');
const expSpring = new RealDate('2026-03-09T00:30:00-04:00');
assert.strictEqual(wSpring[29], fmtLocal(expSpring));
if (process.env.TZ === 'America/New_York') {
  assert.strictEqual(wSpring[29], '2026-03-09');
  assert.strictEqual(wSpring[28], '2026-03-08');
}
''' + r'''
// Verify updateHome picks today KPI from S.daysToday and refreshes c.daysKey on midnight rollover.
let chartCalls = [], monthShown = null, todayHtml = '';
const elMap = new Proxy({}, {
  get(_, k) {
    return {
      textContent: '',
      replaceChildren(...kids) { if (k === 'kMonthS') todayHtml = JSON.stringify(kids); },
    };
  }
});
const $ = k => elMap[k];
const h = (tag, attrs, ...kids) => ({tag, attrs, kids});
const chip = (k, t) => ({chip: k, t});
const icon = n => n;
const go = () => {};
const t = k => k;
const tn = k => k;
const dur = s => String(s);
const GB = 1073741824;
const loadSys = () => {};
const fmt = {mbps: v => String(v), bytes: v => String(v)};
const Clock = {now: () => 1000};
const last30 = today => dayWindow(today, 30);
const S = {
  data: {settings: {reality_enabled: false, hy2_enabled: false, tuic_enabled: false, public_host: '198.51.100.1', server_cap_gb: 0},
         health: {}, users: [], services: {}, cert: {trusted: false, names: []}},
  days: [{day: '2026-11-28', up: 100, down: 900}],
  daysToday: '2026-11-28',
  charts: {
    live: {push() {}},
    tw: {down: {set() {}}, online: {set() {}}, month: {set(v) { monthShown = v; }}, mem: {set() {}}},
    days: {set(rows, days) { chartCalls.push({rows, days}); }},
    daysKey: '',
  },
};
''' + update_home_src + r'''
updateHome();
assert.strictEqual(monthShown, 1000);
assert.ok(todayHtml.includes('"1000"'), todayHtml);
assert.strictEqual(chartCalls.length, 1);
assert.strictEqual(chartCalls[0].days[29], '2026-11-28');
// Same rows, same today -> no redundant redraw.
updateHome();
assert.strictEqual(chartCalls.length, 1);
// Midnight rollover: same rows, new S.daysToday -> axis updates and today KPI becomes 0.
S.daysToday = '2026-11-29';
updateHome();
assert.strictEqual(chartCalls.length, 2);
assert.strictEqual(chartCalls[1].days[29], '2026-11-29');
assert.ok(todayHtml.includes('"0"'), todayHtml);
'''
        for tz in ('Asia/Singapore', 'America/New_York', 'UTC'):
            env = dict(os.environ, TZ=tz)
            p = subprocess.run(['node', '-e', script], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(p.returncode, 0, f'TZ={tz}: {p.stderr}')

        # Verify kit.js + app.js and kit.js + member.js parse cleanly together without identifier collisions.
        for other in (app_src, mem_src):
            combined = kit_src.replace("'use strict';", '') + '\n' + other.replace("'use strict';", '')
            p = subprocess.run(['node', '-e', "const vm = require('node:vm'); new vm.Script(require('node:fs').readFileSync(0, 'utf8'));"],
                               input=combined, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 0, p.stderr)











