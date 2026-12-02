"""#185: a resolver counts only when it answers a DNS question:  python -m unittest tests.test_doh_probe -v"""
import unittest
from unittest import mock

from tests import test_unit as tu          # noqa: F401  sets VPS2VPN_ROOT / dev mode first
from vps2vpn import system

Q = system._DOH_QUESTION


def dns(rcode=0, qid=b'\x00\x00', qr=True, question=Q[12:]):
    flags = (0x80 if qr else 0) | 0x01, 0x80 | rcode
    return qid + bytes(flags) + b'\x00\x01\x00\x01\x00\x00\x00\x00' + question + \
        b'\xc0\x0c\x00\x01\x00\x01\x00\x00\x0e\x10\x00\x04' + bytes([192, 0, 2, 1])


def http(body, status=b'200 OK', ctype=b'application/dns-message', length=True, extra=b''):
    head = b'HTTP/1.1 ' + status + b'\r\nContent-Type: ' + ctype + b'\r\n' + extra
    if length:
        head += b'Content-Length: %d\r\n' % len(body)
    return head + b'\r\n' + body


class Sock:
    def __init__(self, reply):
        self.reply, self.sent = reply, b''

    def sendall(self, data):
        self.sent += data

    def recv(self, n):
        out, self.reply = self.reply[:n], self.reply[n:]
        return out


class DohProbe(unittest.TestCase):
    def check(self, reply):
        return bool(system._doh_answers(Sock(reply), 'dns.example'))

    def test_a_real_answer(self):
        s = Sock(http(dns()))
        self.assertTrue(system._doh_answers(s, 'dns.example'))
        self.assertIn(b'POST /dns-query HTTP/1.1', s.sent)
        self.assertIn(b'Host: dns.example', s.sent)
        self.assertTrue(s.sent.endswith(Q))
        self.assertTrue(self.check(http(dns(), ctype=b'application/dns-message; charset=x')))

    def test_a_handshake_is_not_an_answer(self):
        for name, reply in (('nothing', b''), ('503', http(b'busy', b'503 Service Unavailable', b'text/plain')),
                            ('429', http(dns(), b'429 Too Many Requests')),
                            ('html', http(b'<html>', ctype=b'text/html')),
                            ('servfail', http(dns(rcode=2))), ('nxdomain', http(dns(rcode=3))),
                            ('not a response', http(dns(qr=False))), ('other id', http(dns(qid=b'\x12\x34'))),
                            ('other question', http(dns(question=b'\x03foo\x00\x00\x01\x00\x01'))),
                            ('truncated', http(dns()[:10])), ('short body', http(dns())[:-5]),
                            ('chunked', http(dns(), length=False, extra=b'Transfer-Encoding: chunked\r\n')),
                            ('no header end', b'HTTP/1.1 200 OK\r\nContent-Type: application/dns-message\r\n')):
            with self.subTest(name):
                self.assertFalse(self.check(reply))

    def test_the_first_fails_the_second_answers(self):
        class Conn:
            def __init__(self, addr, timeout):
                self.ip = addr[0]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class Ctx:
            def wrap_socket(self, raw, server_hostname):
                replies = {'1.1.1.1': http(b'busy', b'503 Service Unavailable', b'text/plain'),
                           '8.8.8.8': http(dns())}
                if raw.ip == '9.9.9.9':
                    raise OSError('blocked')
                sock = Sock(replies[raw.ip])
                sock.settimeout = lambda t: None
                sock.__enter__ = lambda: sock
                return _Ctx(sock)

        class _Ctx:
            def __init__(self, sock):
                self.sock = sock

            def __enter__(self):
                return self.sock

            def __exit__(self, *a):
                return False

        system._doh_cache.clear()
        with mock.patch.object(system.netio.Deadline, 'connect', lambda self, addr, timeout=None: Conn(addr, timeout)), \
                mock.patch.object(system.ssl, 'create_default_context', Ctx):
            self.assertEqual(system.doh_servers(), [('8.8.8.8', 'dns.google')])
        system._doh_cache.clear()
