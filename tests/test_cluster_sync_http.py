"""Regression tests for timeouts and malformed HTTP responses from synchronized VPN nodes.

The main sync loop catches SyncError to keep unrelated nodes running.
"""
import http.client
import socket
import threading
import time
import unittest
from unittest import mock

from tests import test_unit as tu  # sets the isolated test root before imports
from vps2vpn import cluster, db, subscription


def _by_server(replies):
    """A fake _request answering each server by its id: a round asks its servers at the same time."""
    def reply(server, body, timeout=15):
        r = replies[server['id']]
        if isinstance(r, Exception):
            raise r
        return r
    return reply


class NodeSyncBudget(unittest.TestCase):
    server = {'url': 'https://node.example/admin', 'key': 'fixture'}
    targets = [('192.0.2.%d' % i, 443) for i in range(1, 4)]

    def test_lookup_cannot_hold_the_round_open(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def slow_lookup(*args, **kwargs):
            release.wait(3)
            return []

        with mock.patch.object(cluster.paths, 'LIVE', True), \
                mock.patch.object(socket, 'getaddrinfo', side_effect=slow_lookup), \
                mock.patch.object(cluster.http.client, 'HTTPSConnection') as connection:
            started = time.monotonic()
            with self.assertRaisesRegex(cluster.SyncError, 'cannot resolve node'):
                cluster._request(self.server, {}, timeout=0.2)
            self.assertLess(time.monotonic() - started, 2)
            connection.assert_not_called()

    def setUp(self):
        self.now = 0
        self.waits = []

    def request(self, dial, *, lookup_time=0, pin='', read_time=0, tls_time=0):
        def lookup(*args):
            self.now += lookup_time
            return self.targets

        def read(size):
            self.now += read_time
            return b'{"ok":true,"info":{},"idmap":{},"traffic":{}}'

        def connection(host, port, context, timeout):
            def connect():
                conn.sock = conn._create_connection((host, port), timeout)
                conn.sock.getpeercert.return_value = b'fixture cert'
                self.now += tls_time

            conn = mock.Mock()
            conn.connect.side_effect = connect
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.side_effect = read
            return conn

        with mock.patch.object(time, 'monotonic', side_effect=lambda: self.now), \
                mock.patch.object(cluster.paths, 'LIVE', True), \
                mock.patch.object(cluster, '_resolve_public_node_targets', side_effect=lookup), \
                mock.patch.object(cluster.http.client, 'HTTPSConnection', side_effect=connection), \
                mock.patch.object(socket, 'create_connection', side_effect=dial):
            return cluster._request(dict(self.server, pin=pin), {}, timeout=15)

    def test_three_unreachable_addresses_share_one_timeout(self):
        def dial(endpoint, timeout, source):
            self.waits.append(timeout)
            self.now += timeout
            raise socket.timeout()

        with self.assertRaises(cluster.SyncError):
            self.request(dial)
        self.assertEqual(self.now, 15)
        self.assertEqual(self.waits, [5, 5, 5])

    def test_fast_failure_returns_unused_time_to_later_addresses_and_tls(self):
        sock = mock.Mock()

        def dial(endpoint, timeout, source):
            self.waits.append(timeout)
            self.now += 1
            if endpoint == self.targets[0]:
                raise ConnectionRefusedError()
            return sock

        self.assertTrue(self.request(dial)[0]['ok'])
        self.assertEqual(self.waits, [5, 7])
        sock.settimeout.assert_called_once_with(13)

    def test_socket_returned_after_deadline_is_closed_before_tls(self):
        sock = mock.Mock()

        def dial(endpoint, timeout, source):
            self.now = 16
            return sock

        with self.assertRaises(cluster.SyncError):
            self.request(dial)
        sock.close.assert_called_once_with()

    def test_lookup_and_certificate_retry_share_the_same_budget(self):
        def dial(endpoint, timeout, source):
            self.waits.append(timeout)
            self.now += 3
            return mock.Mock()

        self.assertTrue(self.request(dial, lookup_time=3, pin='00' * 32)[0]['ok'])
        self.assertEqual(self.waits, [4, 3])
        self.assertEqual(self.now, 9)

    def test_late_complete_answer_is_rejected_even_before_timer_runs(self):
        with self.assertRaisesRegex(cluster.SyncError, 'longer than'):
            self.request(mock.Mock(), read_time=16)

    def test_late_tls_handshake_stops_the_request(self):
        sock = mock.Mock()
        with self.assertRaisesRegex(cluster.SyncError, 'longer than'):
            self.request(mock.Mock(return_value=sock), tls_time=16)
        sock.getpeercert.assert_not_called()

    def test_response_owned_socket_is_cut_off_at_the_deadline(self):
        """Connection: close hands the socket to HTTPResponse before the body is read."""
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        stop = threading.Event()
        self.addCleanup(stop.set)
        detached = []

        class Connection(http.client.HTTPConnection):
            def __init__(self, host, port, context, timeout):
                super().__init__(host, port, timeout=timeout)

            def connect(self):
                self.sock = ours
                ours.settimeout(1)

            def getresponse(self):
                response = super().getresponse()
                detached.append(self.sock is None)
                return response

        def drip():
            try:
                theirs.recv(4096)
                theirs.sendall(b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n'
                               b'{"ok":true,"info":{},"idmap":{},"traffic":{}}')
                # The prefix is valid JSON even if the response is cut short.
                for _ in range(120):
                    if stop.wait(0.02):
                        return
                    theirs.sendall(b' ')
                theirs.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        threading.Thread(target=drip, daemon=True).start()
        with mock.patch.object(cluster.paths, 'LIVE', False), \
                mock.patch.object(cluster, '_ssl_context', return_value=None), \
                mock.patch.object(socket.socket, 'getpeercert', create=True, return_value=b'fixture cert'), \
                mock.patch.object(http.client, 'HTTPSConnection', Connection):
            started = time.monotonic()
            with self.assertRaisesRegex(cluster.SyncError, 'longer than'):
                cluster._request(self.server, {}, timeout=0.2)
            self.assertEqual(detached, [True])
            self.assertLess(time.monotonic() - started, 2)


class NodeSyncHttpErrors(tu.Base):
    def test_nonobject_http_error_bodies_always_raise_sync_error(self):
        conn = mock.Mock()
        conn.sock.getpeercert.return_value = b'fixture cert'
        conn.getresponse.return_value.status = 503
        for body in (b'[]', b'null', b'7', b'"offline"', b'{"error":[]}',
                     b'{"error":{"details":"offline"}}', b'{"error":"offline"}',
                     b'<html>backend unavailable</html>'):
            with self.subTest(body=body):
                conn.getresponse.return_value.read.return_value = body
                with mock.patch.object(cluster.http.client, 'HTTPSConnection', return_value=conn):
                    with self.assertRaisesRegex(cluster.SyncError, 'node answered 503'):
                        cluster._request({'url': 'https://node.example/admin', 'key': 'secret'},
                                         {'users': []})
                    conn.close.assert_called()

    def test_a_node_that_drips_its_answer_is_cut_off_at_the_time_limit(self):
        """#282: a byte now and then keeps each read under the socket timeout; the whole request still ends."""
        ours, theirs = socket.socketpair()
        stop = threading.Event()

        def drip():
            while not stop.wait(0.02):
                try:
                    theirs.send(b' ')
                except OSError:
                    return
        threading.Thread(target=drip, daemon=True).start()

        class Answer:
            status = 200

            def read(self, n):              # like a body read: keeps reading until n bytes or the end
                out = b''
                ours.settimeout(1)
                while len(out) < n:
                    chunk = ours.recv(4096)
                    if not chunk:
                        break
                    out += chunk
                return out
        conn = mock.Mock()
        conn.sock = ours
        conn.getresponse.return_value = Answer()
        with mock.patch.object(socket.socket, 'getpeercert', create=True, return_value=b'fixture cert'), \
                mock.patch.object(cluster.http.client, 'HTTPSConnection', return_value=conn):
            started = time.monotonic()
            with self.assertRaisesRegex(cluster.SyncError, 'longer than'):
                cluster._request({'url': 'https://node.example/admin', 'key': 'secret'}, {'users': []}, timeout=0.2)
        self.assertLess(time.monotonic() - started, 2)
        stop.set()
        ours.close()
        theirs.close()

    def test_failing_node_does_not_block_healthy_node_sync(self):
        servers = [
            {'id': '11111111', 'name': 'Offline', 'url': 'https://offline.example/panel',
             'key': 'k1', 'pin': '', 'enabled': True},
            {'id': '22222222', 'name': 'Healthy', 'url': 'https://healthy.example/panel',
             'key': 'k2', 'pin': '', 'enabled': True},
        ]
        db.set_settings(servers=servers)
        answer = {'ok': True, 'info': {'node_name': 'healthy'},
                  'idmap': {}, 'traffic': {}}
        with mock.patch.object(cluster, '_request', side_effect=_by_server({
            '11111111': cluster.SyncError('node answered 503: []'), '22222222': (answer, 'ab' * 32),
        })) as send:
            cluster.sync_all(log=lambda _: None)
        self.assertEqual(send.call_count, 2)
        final = db.settings()['servers']
        self.assertEqual(final[0]['fail_count'], 1)
        self.assertEqual(final[1]['info']['node_name'], 'healthy')
        self.assertEqual(final[1]['error'], '')


    def test_servers_of_a_round_are_asked_at_the_same_time(self):
        servers = [{'id': '%08d' % i, 'name': 'n%d' % i, 'url': 'https://n%d.example/panel' % i,
                    'key': 'k%d' % i, 'pin': '', 'enabled': True} for i in range(3)]
        db.set_settings(servers=servers)
        together = threading.Barrier(3, timeout=5)     # broken (an error) unless all three wait here at once

        def reply(server, body, timeout=15):
            together.wait()
            return {'ok': True, 'info': {'node_name': server['name']}, 'idmap': {}, 'traffic': {}}, 'ab' * 32
        with mock.patch.object(cluster, '_request', side_effect=reply):
            cluster.sync_all(log=lambda _: None)
        final = db.settings()['servers']
        self.assertEqual([x['info']['node_name'] for x in final], ['n0', 'n1', 'n2'])      # applied in list order
        self.assertEqual([x.get('error') for x in final], ['', '', ''])

    def test_malformed_mapped_metadata_and_ids_preserve_previous_snapshot(self):
        uid = db.add_user('mapped-user')
        rid = str(uid)
        info = cluster.public_info(dict(db.settings(), public_host='198.51.100.42'))
        legacy_tls = {'ok': True, 'info': dict(info, tls={}),
                      'idmap': {rid: 42}, 'traffic': {}}
        self.assertIs(cluster._validate_sync_answer(legacy_tls), legacy_tls)
        minimal_tls = {'ok': True, 'info': dict(info, tls={'sni': 'node.example'}),
                       'idmap': {rid: 42}, 'traffic': {}}
        self.assertIs(cluster._validate_sync_answer(minimal_tls), minimal_tls)
        old = {'id': '11111111', 'name': 'old-good', 'url': 'https://node.example/panel',
               'key': 'key', 'pin': 'aa' * 32, 'info': info, 'idmap': {rid: 42},
               'seen': {rid: [9, 10]}, 'fail_count': 0}
        bad_info = (
            dict(info, public_host=[]),
            dict(info, public_host='node example'),
            dict(info, public_host='node.example\n[Proxy]'),
            dict(info, reality_target='bad.example,unexpected'),
            dict(info, tls=dict(info['tls'], sni='bad\rserver')),
            dict(info, hy2_enabled=True, hy2_port='443'),
            dict(info, hy2_hop_range=[]),
            dict(info, reality_enabled=True, reality_public_key=None),
            dict(info, tls=['invalid']),
            dict(info, tls={'pin': 'ab' * 32}),
            dict(info, tls=dict(info['tls'], password='changed')),
            dict(info, tls=dict(info['tls'], server='other.example')),
            dict(info, ai_score='invalid'),
            dict(info, ipv6_nodes=True, public_ipv6=[]),
        )
        answers = [
            {'ok': True, 'info': broken, 'idmap': {rid: 42}, 'traffic': {}}
            for broken in bad_info
        ] + [
            {'ok': True, 'info': info, 'idmap': ids, 'traffic': {}}
            for ids in ({rid: '42'}, {rid: True}, {'0' + rid: 42}, {rid: 0})
        ]
        for answer in answers:
            with self.subTest(answer=answer):
                node = dict(old)
                with mock.patch.object(cluster, '_request', return_value=(answer, 'bb' * 32)):
                    self.assertFalse(cluster.sync_one(node, log=lambda _: None))
                self.assertEqual(node['info'], info)
                self.assertEqual(node['idmap'], {rid: 42})
                self.assertEqual(node['seen'], {rid: [9, 10]})
                self.assertEqual(node['pin'], 'aa' * 32)
                self.assertEqual(node['fail_count'], 1)

    def test_invalid_node_does_not_block_healthy_sibling_or_subscription(self):
        uid = db.add_user('subscriber')
        rid = str(uid)
        good = cluster.public_info(dict(db.settings(), public_host='198.51.100.55'))
        first = {'id': '11111111', 'name': 'Previously synced',
                 'url': 'https://first.example/panel', 'key': 'k1', 'pin': 'aa' * 32,
                 'enabled': True, 'info': good, 'idmap': {rid: 41},
                 'seen': {rid: [0, 0]}, 'fail_count': 0}
        second = {'id': '22222222', 'name': 'Healthy',
                  'url': 'https://second.example/panel', 'key': 'k2',
                  'pin': 'bb' * 32, 'enabled': True}
        db.set_settings(servers=[first, second])
        broken = {'ok': True, 'info': {'hy2_enabled': True},
                  'idmap': {rid: 42}, 'traffic': {}}
        valid = {'ok': True, 'info': good, 'idmap': {rid: 43},
                 'traffic': {rid: [0, 0]}}
        with mock.patch.object(cluster, '_request',
                               side_effect=_by_server({'11111111': (broken, 'cc' * 32),
                                                       '22222222': (valid, 'dd' * 32)})) as request:
            cluster.sync_all(log=lambda _: None)
        self.assertEqual(request.call_count, 2)
        saved = db.settings()['servers']
        self.assertEqual(saved[0]['info'], good)
        self.assertEqual(saved[0]['idmap'], {rid: 41})
        self.assertEqual(saved[0]['pin'], 'aa' * 32)
        self.assertEqual(saved[0]['fail_count'], 1)
        self.assertEqual(saved[1]['idmap'], {rid: 43})
        self.assertEqual(saved[1]['fail_count'], 0)
        entries = subscription.nodes(db.settings(), db.user(uid))
        self.assertEqual(len([n for n in entries if n['group'] == 'Previously synced']), 3)
        self.assertEqual(len([n for n in entries if n['group'] == 'Healthy']), 3)


class OwnerWalkthrough(tu.Base):
    """What the owner runs into when moving, pausing or removing servers (0.2.19)."""

    def test_paused_server_is_still_synced_with_every_account_off(self):
        uid = db.add_user('mum')
        db.set_settings(servers=[{'id': '33333333', 'name': 'Tokyo', 'url': 'https://tokyo.example/panel',
                                  'key': 'k', 'pin': '', 'enabled': False}])
        answer = {'ok': True, 'info': {'node_name': 'tokyo'}, 'idmap': {}, 'traffic': {}}
        with mock.patch.object(cluster, '_request', return_value=(answer, 'ab' * 32)) as send:
            cluster.sync_all(log=lambda _: None)
        self.assertEqual(send.call_count, 1)
        pushed = send.call_args[0][1]['users']
        self.assertEqual([(x['id'], x['enabled']) for x in pushed], [(uid, False)])

    def test_removing_a_server_leaves_nobody_with_an_empty_subscription(self):
        only = db.add_user('only-tokyo')
        both = db.add_user('both')
        db.update_user(only, servers='33333333')
        db.update_user(both, servers='main,33333333')
        db.set_settings(servers=[{'id': '33333333', 'name': 'Tokyo', 'url': 'https://tokyo.example/panel',
                                  'key': 'k', 'pin': '', 'enabled': True}])
        with mock.patch.object(cluster, '_request', side_effect=cluster.SyncError('unreachable')):
            self.assertFalse(cluster.remove_server('33333333', log=lambda _: None))
        self.assertEqual(db.user(only)['servers'], 'main')
        self.assertEqual(db.user(both)['servers'], 'main')
        self.assertEqual(db.settings()['servers'], [])

    def test_restore_keeps_this_panel_address_and_the_top_ups(self):
        uid = db.add_user('mum')
        db.update_user(uid, quota_gb=50, extra_gb=20)
        db.set_settings(panel_path='oldpath', panel_port=1111, public_host='198.51.100.1')
        backup = db.export_all()
        db.set_settings(panel_path='newpath', panel_port=2222, public_host='203.0.113.9')
        db.import_all(backup)
        s = db.settings()
        self.assertEqual((s['panel_path'], s['panel_port'], s['public_host']), ('newpath', 2222, '203.0.113.9'))
        self.assertEqual(db.user_by_name('mum')['extra_gb'], 20)
        # a domain moves with the backup: its DNS follows the owner to the new server
        db.set_settings(domain='vpn.example.org', public_host='vpn.example.org')
        backup = db.export_all()
        db.set_settings(domain='', public_host='203.0.113.9')
        db.import_all(backup)
        self.assertEqual(db.settings()['public_host'], 'vpn.example.org')


class DomainAndAddress(tu.Base):
    def test_domain_and_server_address_never_disagree_silently(self):
        from vps2vpn import web
        s = dict(db.settings(), domain='vpn.example.org', public_host='vpn.example.org')
        ok = web.validate_settings({'domain': 'vpn.example.org', 'public_host': 'vpn.example.org'}, s)
        self.assertEqual(ok['public_host'], 'vpn.example.org')
        self.assertIsInstance(web.validate_settings({'domain': 'vpn.example.org', 'public_host': '203.0.113.9'}, s), str)
        self.assertIsInstance(web.validate_settings({'domain': '', 'public_host': 'vpn.example.org'}, s), str)
        out = web.validate_settings({'domain': '', 'public_host': '203.0.113.9'}, s)
        self.assertEqual((out['domain'], out['public_host']), ('', '203.0.113.9'))
        new = web.validate_settings({'domain': 'new.example.org', 'public_host': 'vpn.example.org'}, s)
        self.assertEqual(new['public_host'], 'new.example.org')


if __name__ == '__main__':
    unittest.main()
