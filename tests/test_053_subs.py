"""Tests for subscription, clientsync, rule mirror, monitor, aicheck, doctor, abuse, and traffic window fixes."""
import base64
import hashlib
import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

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

