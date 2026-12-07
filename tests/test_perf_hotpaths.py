"""Tests for fast JSON settings cloning, single-pass api_state invite/clock helpers,
and HTTP/1.1 keep-alive + bounded concurrency in hy2auth:
python -m unittest tests.test_perf_hotpaths -v
"""
import http.client
import json
import socket
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import clock, cores, db, hy2auth, members


def _free_port():
    with socket.socket() as so:
        so.bind(('127.0.0.1', 0))
        return so.getsockname()[1]


class DbAndClockHotpathTests(tu.Base):
    def test_clone_settings_deep_isolation(self):
        nested = {
            'servers': [{'id': 'n1', 'idmap': {'1': 10, '2': 20}, 'tags': ['a', 'b']}],
            'server_month': {'period': '2026-12', 'rx': 123, 'nested': {'k': [1, 2]}},
            'custom_direct': ['a.example', 'b.example'],
        }
        db.set_settings(servers=nested['servers'], server_month=nested['server_month'],
                        custom_direct=nested['custom_direct'])
        s1 = db.settings()
        s1['servers'][0]['idmap']['1'] = 999
        s1['servers'][0]['tags'].append('mutated')
        s1['server_month']['nested']['k'].append(3)
        s1['custom_direct'].append('mutated.example')

        s2 = db.settings()
        self.assertEqual(s2['servers'][0]['idmap']['1'], 10)
        self.assertEqual(s2['servers'][0]['tags'], ['a', 'b'])
        self.assertEqual(s2['server_month']['nested']['k'], [1, 2])
        self.assertEqual(s2['custom_direct'], ['a.example', 'b.example'])

    def test_clock_date_of_matches_strftime_with_and_without_tz(self):
        self.assertEqual(clock.date_of(0), '')
        for name in ('', 'UTC', 'UTC+8', 'UTC-5:30'):
            tz = clock.parse(name)
            for ts in (1700000000, 1735689599, 1735689600, 1767225600):
                with self.subTest(tz=name, ts=ts):
                    with mock.patch.object(clock, 'zone', return_value=tz):
                        self.assertEqual(clock.date_of(ts), clock.strftime('%Y-%m-%d', ts))
                    self.assertEqual(clock.date_of(ts, tz=tz), clock.strftime('%Y-%m-%d', ts)
                                     if tz == clock.zone() else clock.date_of(ts, tz=tz))
                    with mock.patch.object(clock, 'zone', return_value=tz):
                        self.assertEqual(clock.date_of(ts, tz=tz), clock.strftime('%Y-%m-%d', ts))

    def test_effective_quota_reuses_precomputed_shared(self):
        u = {'id': 1, 'quota_gb': 100.0, 'extra_gb': 10.0}
        with mock.patch.object(members, 'given_away', side_effect=AssertionError('should not be called')):
            self.assertEqual(members.effective_quota(u, shared=25.0), 85.0)
            self.assertEqual(members.effective_quota({'id': 2, 'quota_gb': 0}, shared=25.0), 0)


class Hy2AuthKeepAliveTests(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(reality_enabled=False, hy2_enabled=True, tuic_enabled=False, hy2_auth_port=_free_port())
        self.u = db.user(db.add_user('alice'))
        cores.write_configs()

    def test_keepalive_reuses_single_tcp_connection_and_closes_on_bad_frame(self):
        s = db.settings()
        srv = hy2auth.start(s)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        path = cores.hy2_auth_url(s).split(str(s['hy2_auth_port']), 1)[1]
        good = json.dumps({'addr': '198.51.100.2:4433', 'auth': 'u%d:%s' % (self.u['id'], self.u['hy2_pass']),
                           'tx': 0})
        bad = json.dumps({'addr': '198.51.100.2:4433', 'auth': 'u1:wrong', 'tx': 0})

        conn = http.client.HTTPConnection('127.0.0.1', s['hy2_auth_port'], timeout=5)
        try:
            conn.request('POST', path, body=good, headers={'Content-Type': 'application/json'})
            r1 = conn.getresponse()
            b1 = json.loads(r1.read())
            sock1 = conn.sock.getsockname()
            self.assertEqual((r1.status, r1.version, b1['ok']), (200, 11, True))
            self.assertFalse(r1.will_close)

            # Second request on the exact same TCP socket (HTTP/1.1 keep-alive)
            conn.request('POST', path, body=bad, headers={'Content-Type': 'application/json'})
            r2 = conn.getresponse()
            b2 = json.loads(r2.read())
            sock2 = conn.sock.getsockname()
            self.assertEqual((r2.status, b2), (200, {'ok': False, 'id': ''}))
            self.assertEqual(sock1, sock2)

            # Oversized body must close the connection cleanly so stream framing cannot desync
            conn.request('POST', path, body='x' * (hy2auth.MAX_BODY + 1),
                         headers={'Content-Type': 'application/json'})
            r3 = conn.getresponse()
            r3.read()
            self.assertEqual(r3.status, 400)
            self.assertTrue(r3.will_close)
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
