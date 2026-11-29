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
import unittest
from unittest import mock

from tests import test_features as tf
from tests import test_unit as tu
from vps2vpn import abuse, aicheck, clientsync, cluster, cores, db, doctor, jobs, monitor, paths, rules, subscription, system, web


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
        o = mock.patch.object(clientsync.urllib.request, 'urlopen', self._open)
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



