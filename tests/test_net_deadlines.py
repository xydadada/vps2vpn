"""Outbound calls end within one total deadline, not a per-read timeout (#284 #292-#300 #303 #331 #338):
python -m unittest tests.test_net_deadlines -v"""
import socket
import threading
import time
import unittest
import urllib.error
from unittest import mock

from tests import test_unit as tu          # noqa: F401  sets VPS2VPN_ROOT / dev mode first
from vps2vpn import cores, netio, notify, system


class Server:
    """A loopback HTTP peer that runs `serve(conn)` for each connection."""

    def __init__(self, serve):
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.serve = serve
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            conn.recv(65536)
            self.serve(conn, self.stop)
        except OSError:
            pass
        finally:
            conn.close()

    def close(self):
        self.stop.set()
        self.sock.close()

    def url(self, path='/'):
        return 'http://127.0.0.1:%d%s' % (self.port, path)


def trickle(prefix, every=0.02):
    def serve(conn, stop):
        conn.sendall(prefix)
        while not stop.wait(every):
            conn.sendall(b'x')
    return serve


class AddressFallback(unittest.TestCase):
    v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('2001:db8::1', 443, 0, 0))
    v4 = (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.0.2.1', 443))

    def setUp(self):
        self.now = 0
        clock = mock.Mock(wraps=time)
        clock.monotonic.side_effect = lambda: self.now
        self.start_patch(mock.patch.object(netio, 'time', clock))
        self.deadline = netio.Deadline(12)
        self.addCleanup(self.deadline.close)
        self.resolve = self.start_patch(mock.patch.object(self.deadline, 'resolve', return_value=[self.v6, self.v4]))
        self.open = self.start_patch(mock.patch.object(netio.socket, 'socket'))

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def peer(self, result):
        sock = mock.Mock()

        def connect(address):
            wait = sock.settimeout.call_args.args[0]
            if result == 'timeout':
                self.now += wait
                raise socket.timeout('connect timeout')
            if result == 'refused':
                raise ConnectionRefusedError()
            self.now += result
        sock.connect.side_effect = connect
        return sock

    def test_slow_first_address_leaves_time_for_the_next_and_for_tls(self):
        self.now = 2  # DNS used two seconds
        self.resolve.return_value = [self.v6, self.v6, self.v4]
        first, second = self.peer('timeout'), self.peer(1)
        self.open.side_effect = [first, second]
        self.assertIs(self.deadline.connect(('example.invalid', 443), 12), second)
        first.settimeout.assert_called_once_with(5)
        first.close.assert_called_once()
        first.dup.assert_not_called()
        second.connect.assert_called_once_with(self.v4[-1])
        self.assertEqual(second.settimeout.call_args.args, (4,))
        self.assertEqual(self.deadline._watched, [second.dup.return_value])

    def test_unsupported_family_does_not_skip_the_working_address(self):
        good = self.peer(1)
        self.open.side_effect = [OSError('IPv6 unavailable'), good]
        self.assertIs(self.deadline.connect(('example.invalid', 443)), good)
        good.connect.assert_called_once_with(self.v4[-1])

    def test_short_idle_timeout_and_source_binding_survive_fast_failure(self):
        first, second = self.peer('refused'), self.peer(1)
        self.open.side_effect = [first, second]
        self.deadline.connect(('example.invalid', 443), 2, ('', 0))
        first.settimeout.assert_called_once_with(2)
        second.bind.assert_called_once_with(('', 0))
        self.assertEqual(second.settimeout.call_args.args, (2,))

    def test_first_success_restores_the_read_budget(self):
        good = self.peer(1)
        self.open.side_effect = [good]
        self.assertIs(self.deadline.connect(('example.invalid', 443)), good)
        self.assertEqual(good.settimeout.call_args_list, [mock.call(6), mock.call(11)])
        self.open.assert_called_once()

    def test_no_socket_leaks_if_deadline_passes_during_connect(self):
        slow = self.peer(13)
        self.open.side_effect = [slow]
        with self.assertRaises(socket.timeout):
            self.deadline.connect(('example.invalid', 443))
        slow.close.assert_called_once()
        slow.dup.return_value.close.assert_called_once()
        self.assertEqual(self.deadline._watched, [])

    def test_all_candidates_share_a_single_deadline(self):
        a, b = self.peer('timeout'), self.peer('timeout')
        self.open.side_effect = [a, b]
        with self.assertRaises(socket.timeout):
            self.deadline.connect(('example.invalid', 443))
        self.assertEqual(self.now, 12)
        for sock in (a, b):
            sock.close.assert_called_once()
        self.assertEqual(self.deadline._watched, [])


class TotalDeadline(unittest.TestCase):
    def run_server(self, serve):
        srv = Server(serve)
        self.addCleanup(srv.close)
        return srv

    def assertEndsFast(self, fn, limit=2.0):
        t0 = time.monotonic()
        with self.assertRaises(OSError):
            fn()
        self.assertLess(time.monotonic() - t0, limit)

    def test_a_trickling_body_cannot_outlive_the_deadline(self):
        srv = self.run_server(trickle(b'HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n'))

        def call():
            with netio.urlopen(srv.url(), 0.4, timeout=5) as r:
                r.read()
        self.assertEndsFast(call)

    def test_trickling_headers_cannot_outlive_the_deadline(self):
        srv = self.run_server(trickle(b'HTTP/1.1 200 OK\r\nX-Slow: '))

        def call():
            with netio.urlopen(srv.url(), 0.4, timeout=5) as r:
                r.read()
        self.assertEndsFast(call)

    def test_a_normal_answer_and_an_error_body_still_work(self):
        def serve(conn, stop):
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello')
        srv = self.run_server(serve)
        with netio.urlopen(srv.url(), 2) as r:
            self.assertEqual(netio.read(r, 5), b'hello')
        with netio.urlopen(srv.url(), 2) as r:
            with self.assertRaises(ValueError):
                netio.read(r, 4)

        def deny(conn, stop):
            conn.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 4\r\nConnection: close\r\n\r\nnope')
        srv2 = self.run_server(deny)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            with netio.urlopen(srv2.url(), 2):
                pass
        self.assertEqual((cm.exception.code, cm.exception.read()), (403, b'nope'))

    def test_a_hung_name_lookup_is_abandoned_at_the_deadline(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def hang(*a, **kw):
            gate.wait(5)
            raise socket.gaierror('released')
        with mock.patch.object(netio.socket, 'getaddrinfo', side_effect=hang):
            self.assertEndsFast(lambda: netio.Deadline(0.3).connect(('slow.example', 443), timeout=5))
            # #331: the camouflage-site check reports a failure instead of hanging
            t0 = time.monotonic()
            res = system.check_target('slow.example', timeout=0.3)
            self.assertLess(time.monotonic() - t0, 2)
            self.assertFalse(res['ok'])

    def test_best_target_does_not_wait_for_a_straggler(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def check(host):
            if host == system.GOOD_TARGETS[0]:
                gate.wait(5)
            return {'host': host, 'ok': True, 'ms': 10}
        with mock.patch.object(system, 'check_target', side_effect=check), \
                mock.patch.object(system, 'TARGET_CHECK_DEADLINE', 0.3):
            t0 = time.monotonic()
            best, res = system.best_target()
            self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual(best, system.GOOD_TARGETS[1])
        self.assertEqual(res[0]['error'], 'timeout')

    def test_tuic_poll_has_a_size_cap(self):
        def serve(conn, stop):
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 64\r\nConnection: close\r\n\r\n' + b' ' * 64)
        srv = self.run_server(serve)
        s = {'tuic_api_port': srv.port, 'stats_secret': 'x'}
        with mock.patch.object(cores, 'TUIC_CONNECTIONS_MAX', 16), self.assertRaises(ValueError):
            cores.TuicMeter.poll(s)

    def test_hy2_streams_and_public_ip_use_the_total_deadline(self):
        srv = self.run_server(trickle(b'HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n'))
        real = netio.urlopen

        def short(req, deadline, timeout=None, context=None):
            return real(srv.url(), 0.3, timeout=5)
        from vps2vpn import abuse
        with mock.patch.object(netio, 'urlopen', side_effect=short):
            self.assertEndsFast(lambda: abuse._hy2_streams({'hy2_stats_port': srv.port, 'stats_secret': 'x'}))
            t0 = time.monotonic()
            self.assertEqual(system.public_ip(), '')
            self.assertLess(time.monotonic() - t0, 2)


class DohStopsAtContentLength(unittest.TestCase):
    def test_a_complete_answer_does_not_wait_for_close(self):
        body = b'\x00\x00\x81\x80' + system._DOH_QUESTION[4:]
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        a.settimeout(1)
        b.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/dns-message\r\nContent-Length: %d\r\n\r\n'
                  % len(body) + body)            # and the peer keeps the connection open
        t0 = time.monotonic()
        self.assertTrue(system._doh_answers(a, 'dns.example'))
        self.assertLess(time.monotonic() - t0, 0.5)


class XrayOnlineBudget(unittest.TestCase):
    def test_slow_per_account_lookups_share_one_budget(self):
        calls = []

        def api(_s, cmd, *args, timeout=4):
            if cmd == 'statsgetallonlineusers':
                return ' '.join('u%d' % i for i in range(1, 21))
            calls.append(timeout)
            time.sleep(0.05)
            return None
        s = {'reality_enabled': True, 'hy2_enabled': False, 'tuic_enabled': False, 'traffic_api_port': 1}
        with mock.patch.object(cores.os.path, 'exists', return_value=True), \
                mock.patch.object(cores, '_xray_api', side_effect=api), \
                mock.patch.object(cores, 'XRAY_ONLINE_BUDGET', 0.2):
            t0 = time.monotonic()
            value, reality_ok = cores._online_probe(s)
            self.assertLess(time.monotonic() - t0, 1)
        self.assertLess(len(calls), 8)
        # Adding a fractional budget to a coarse monotonic tick and subtracting
        # the same tick can round a few picoseconds above the original budget.
        self.assertLessEqual(max(calls), 0.2 + 1e-9)
        self.assertFalse(reality_ok)
        self.assertEqual(len(value), 20)           # every online account is still counted


class TelegramCall(unittest.TestCase):
    def test_send_has_a_total_deadline(self):
        srv = Server(trickle(b'HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n'))
        self.addCleanup(srv.close)
        with mock.patch.object(notify, 'API', srv.url('/bot%s/%s')):
            t0 = time.monotonic()
            with self.assertRaises(OSError):
                notify._call('token', 'sendMessage', {'text': 'hi'}, timeout=0.3)
            self.assertLess(time.monotonic() - t0, 2)

    def test_cursor_is_dropped_after_a_long_idle(self):
        # #338: after a week without updates Telegram may restart update_id lower than the old cursor
        settings = {'tg_token': 'bot-token', 'tg_chat': '42', 'tg_verified': True, 'tg_bot': True, 'setup_done': True}

        def msg(text, uid):
            return {'update_id': uid, 'message': {'text': text, 'chat': {'id': 42, 'type': 'private'},
                                                  'from': {'id': 42, 'is_bot': False}}}
        replies = [{'ok': True, 'result': []}, {'ok': True, 'result': [msg('/status', 1000)]},
                   {'ok': True, 'result': [msg('/help', 5)]}]
        clock = iter([0.0, 10.0, 10.0 + notify.CURSOR_IDLE_RESET + 1] + [10 ** 7] * 10)
        fake_time = mock.Mock(wraps=time)
        fake_time.monotonic.side_effect = lambda: next(clock)
        stop = mock.Mock()
        stop.is_set.side_effect = [False] * 3 + [True]
        handle = mock.Mock(return_value=None)
        with mock.patch.object(notify.db, 'settings', return_value=settings), \
                mock.patch.object(notify, '_bot_binding_active', return_value=True), \
                mock.patch.object(notify, 'time', fake_time), \
                mock.patch.object(notify, '_call', side_effect=replies) as call:
            notify.bot_loop(stop, handle, lambda line: None)
        self.assertEqual([c.args[2].get('offset') for c in call.call_args_list], [None, None, None])
        self.assertEqual([c.args[0] for c in handle.call_args_list], ['/status', '/help'])


if __name__ == '__main__':
    unittest.main()
