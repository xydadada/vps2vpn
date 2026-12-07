"""Regression tests for #414: pure-stdlib Xray h2c gRPC client, batched systemctl cache, and static cache."""
import gzip
import http.client
import os
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import cores, db, secure, system, web, xraygrpc


class _Web(tu.Web):
    """tu.Web server helpers without re-running tu.Web's own tests."""


for _name in [n for n in dir(tu.Web) if n.startswith('test')]:
    setattr(_Web, _name, None)


def _huff_encode(raw):
    acc, nbits, out = 0, 0, bytearray()
    for b in raw:
        code, ln = xraygrpc._HUFF_CODES[b]
        acc = (acc << ln) | code
        nbits += ln
        while nbits >= 8:
            nbits -= 8
            out.append((acc >> nbits) & 0xFF)
    if nbits:
        out.append(((acc << (8 - nbits)) | ((1 << (8 - nbits)) - 1)) & 0xFF)
    return bytes(out)


def _hpack_huff_str(text):
    enc = _huff_encode(text.encode('ascii'))
    return xraygrpc._hpack_enc_int(len(enc), 7, 0x80) + enc


def _encode_stat_resp(stats):
    out = bytearray()
    for name, val in stats:
        entry = xraygrpc._pb_field_str(1, name) + xraygrpc._pb_varint((2 << 3) | 0) + xraygrpc._pb_varint(val)
        out.extend(xraygrpc._pb_field_bytes(1, entry))
    return bytes(out)


def _encode_online_users_resp(users):
    out = bytearray()
    for u in users:
        out.extend(xraygrpc._pb_field_str(1, u))
    return bytes(out)


def _encode_online_ips_resp(name, ips):
    out = bytearray(xraygrpc._pb_field_str(1, name))
    for ip, ts in ips.items():
        entry = xraygrpc._pb_field_str(1, ip) + xraygrpc._pb_varint((2 << 3) | 0) + xraygrpc._pb_varint(ts)
        out.extend(xraygrpc._pb_field_bytes(2, entry))
    return bytes(out)


class _FakeH2GrpcServer:
    """Minimal pure-Python HTTP/2 cleartext (h2c) gRPC server implementing Xray's StatsService."""

    def __init__(self, handler):
        self.handler = handler
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.connections = 0
        self.calls = []
        self.drop_after_next = False
        self.drop_mid_stream = False
        self._stop = threading.Event()
        self._clients = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        for c in list(self._clients):
            try:
                c.close()
            except OSError:
                pass
        self._thread.join(timeout=2)

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                break
            self.connections += 1
            self._clients.append(conn)
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    @staticmethod
    def _recv_exact(conn, n):
        buf = bytearray(n)
        view = memoryview(buf)
        got = 0
        while got < n:
            k = conn.recv_into(view[got:])
            if k == 0:
                return None
            got += k
        return bytes(buf)

    def _handle_conn(self, conn):
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(5)
            preface = self._recv_exact(conn, len(xraygrpc._H2_PREFACE))
            if preface != xraygrpc._H2_PREFACE:
                return
            conn.sendall(xraygrpc._frame(xraygrpc._FRAME_SETTINGS, 0, 0, b''))
            hpack = xraygrpc._HpackDecoder()
            streams = {}
            while not self._stop.is_set():
                hdr = self._recv_exact(conn, 9)
                if hdr is None:
                    break
                length = (hdr[0] << 16) | (hdr[1] << 8) | hdr[2]
                ftype, flags = hdr[3], hdr[4]
                sid = struct.unpack('>I', hdr[5:9])[0] & 0x7FFFFFFF
                payload = self._recv_exact(conn, length)
                if payload is None:
                    break
                if ftype == xraygrpc._FRAME_SETTINGS:
                    if not (flags & xraygrpc._FLAG_ACK):
                        conn.sendall(xraygrpc._frame(xraygrpc._FRAME_SETTINGS, xraygrpc._FLAG_ACK, 0, b''))
                elif ftype == xraygrpc._FRAME_HEADERS:
                    st = streams.setdefault(sid, {'headers': {}, 'data': bytearray()})
                    for k, v in hpack.decode(payload):
                        st['headers'][k] = v
                    if flags & xraygrpc._FLAG_END_STREAM:
                        self._respond(conn, sid, streams.pop(sid))
                elif ftype == xraygrpc._FRAME_DATA:
                    st = streams.setdefault(sid, {'headers': {}, 'data': bytearray()})
                    st['data'].extend(payload)
                    if flags & xraygrpc._FLAG_END_STREAM:
                        if self.drop_mid_stream:
                            conn.close()
                            return
                        self._respond(conn, sid, streams.pop(sid))
                        if self.drop_after_next:
                            self.drop_after_next = False
                            conn.close()
                            return
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _respond(self, conn, sid, st):
        path = st['headers'].get(':path', '')
        raw = bytes(st['data'])
        req = raw[5:5 + struct.unpack('>BI', raw[:5])[1]] if len(raw) >= 5 else b''
        self.calls.append((path, req))
        # Exercise client PING handling alongside a real RPC.
        conn.sendall(xraygrpc._frame(xraygrpc._FRAME_PING, 0, 0, b'12345678'))
        grpc_status, msg_bytes, grpc_msg = self.handler(path, req)
        # Initial HEADERS (:status 200, content-type: application/grpc with Huffman encoding).
        init_hdrs = bytes([0x88]) + xraygrpc._hpack_enc_int(31, 4, 0) + _hpack_huff_str('application/grpc')
        conn.sendall(xraygrpc._frame(xraygrpc._FRAME_HEADERS, xraygrpc._FLAG_END_HEADERS, sid, init_hdrs))
        if msg_bytes is not None:
            body = struct.pack('>BI', 0, len(msg_bytes)) + msg_bytes
            conn.sendall(xraygrpc._frame(xraygrpc._FRAME_DATA, 0, sid, body))
        # Trailers with Huffman-encoded grpc-status (+ optional grpc-message).
        trailers = bytearray()
        trailers.extend(b'\x00' + _hpack_huff_str('grpc-status') + _hpack_huff_str(str(grpc_status)))
        if grpc_msg:
            trailers.extend(b'\x00' + _hpack_huff_str('grpc-message') + _hpack_huff_str(grpc_msg))
        conn.sendall(xraygrpc._frame(xraygrpc._FRAME_HEADERS,
                                     xraygrpc._FLAG_END_HEADERS | xraygrpc._FLAG_END_STREAM,
                                     sid, bytes(trailers)))


class GrpcAndStaticCacheTests(_Web):
    def setUp(self):
        super().setUp()
        xraygrpc.close_all()
        system.invalidate_unit_cache()
        with web._static_lock:
            web._static_cache.clear()
        db.set_settings(setup_done=True, admin_hash=secure.hash_password('rightpassword'))

    def tearDown(self):
        xraygrpc.close_all()
        system.invalidate_unit_cache()
        super().tearDown()

    def test_xray_grpc_stats_online_reuse_and_reconnect(self):
        state = {
            'stats': [
                ('user>>>u1>>>traffic>>>uplink', 12345),
                ('user>>>u1>>>traffic>>>downlink', 67890),
                ('user>>>u2>>>traffic>>>uplink', 500),
            ],
            'users': ['user>>>u1>>>online', 'user>>>u2>>>online'],
            'ips': {
                'user>>>u1>>>online': {'192.0.2.10': 1700000001, '[2001:db8::1]': 1700000002},
                'user>>>u2>>>online': {'198.51.100.7': 1700000003},
            },
        }

        def handle(path, req):
            if path == '/xray.app.stats.command.StatsService/QueryStats':
                reset = False
                for fno, wire, val in xraygrpc._pb_iter_fields(req):
                    if fno == 2 and wire == 0:
                        reset = bool(val)
                resp = _encode_stat_resp(state['stats'])
                if reset:
                    state['stats'] = []
                return 0, resp, ''
            if path == '/xray.app.stats.command.StatsService/GetAllOnlineUsers':
                return 0, _encode_online_users_resp(state['users']), ''
            if path == '/xray.app.stats.command.StatsService/GetStatsOnlineIpList':
                name = ''
                for fno, wire, val in xraygrpc._pb_iter_fields(req):
                    if fno == 1 and wire == 2:
                        name = val.decode('utf-8')
                if name not in state['ips']:
                    return 2, None, name + ' not found.'
                return 0, _encode_online_ips_resp(name, state['ips'][name]), ''
            return 12, None, 'unimplemented'

        srv = _FakeH2GrpcServer(handle)
        try:
            s = dict(db.settings(), traffic_api_port=srv.port, reality_enabled=True, hy2_enabled=False, tuic_enabled=False)
            with mock.patch.object(cores.os.path, 'exists', return_value=True), \
                    mock.patch.object(cores.subprocess, 'run', side_effect=AssertionError('CLI spawned!')):
                # Traffic counters without reset, then with reset, plus online probe & online_ips:
                # all served over ONE persistent TCP/HTTP2 connection with zero subprocess spawns.
                c1 = cores._xray_counters(s, reset=False)
                self.assertEqual(c1, {(1, 0): 12345, (1, 1): 67890, (2, 0): 500})
                c2 = cores._xray_counters(s, reset=True)
                self.assertEqual(c2, {(1, 0): 12345, (1, 1): 67890, (2, 0): 500})
                self.assertEqual(cores._xray_counters(s, reset=False), {})

                detail, reality_ok = cores._online_probe(s)
                self.assertTrue(reality_ok)
                self.assertEqual(detail[1]['ips'], ['192.0.2.10', '2001:db8::1'])
                self.assertEqual(detail[2]['ips'], ['198.51.100.7'])
                self.assertEqual(cores._xray_online_ips(s, ['u1']), {'u1': ['192.0.2.10', '2001:db8::1']})
                self.assertEqual(srv.connections, 1)

                # Non-zero gRPC status (user vanished mid-probe) returns None cleanly without spawning CLI.
                del state['ips']['user>>>u2>>>online']
                detail2, reality_ok2 = cores._online_probe(s)
                self.assertFalse(reality_ok2)
                self.assertEqual(detail2[2]['ips'], [])
                self.assertEqual(srv.connections, 1)

            # Simulate server restart dropping the idle persistent socket -> auto-reconnects transparently.
            srv.drop_after_next = True
            self.assertEqual(xraygrpc.online_users(srv.port), state['users'])
            # Next call sees EOF on the dropped connection and reconnects automatically.
            self.assertEqual(xraygrpc.online_users(srv.port), state['users'])
            self.assertEqual(srv.connections, 2)

            # Safety: if a reset=True call drops mid-stream AFTER sending, do NOT double-reset via CLI.
            srv.drop_mid_stream = True
            with mock.patch.object(cores.subprocess, 'run', side_effect=AssertionError('double-reset CLI!')):
                with self.assertRaises(OSError):
                    cores._xray_counters(s, reset=True)
        finally:
            srv.close()

    def test_xray_grpc_reconnects_when_idle_peer_closed(self):
        # Xray restart closes the pooled connection while idle: the next reset=True query
        # must open a fresh connection instead of failing the collection cycle.
        conn = xraygrpc._H2Conn('127.0.0.1', 1)
        a, b = socket.socketpair()
        try:
            conn._sock = a
            self.assertFalse(conn._idle_peer_gone())
            b.close()
            self.assertTrue(conn._idle_peer_gone())
        finally:
            conn.close()

    def test_xray_grpc_falls_back_to_cli_when_unreachable(self):
        # Bind and immediately close a loopback port so connect gets ConnectionRefusedError immediately.
        sk = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sk.bind(('127.0.0.1', 0))
        dead_port = sk.getsockname()[1]
        sk.close()
        s = dict(db.settings(), traffic_api_port=dead_port, reality_enabled=True, hy2_enabled=False, tuic_enabled=False)

        def fake_run(cmd, **kw):
            if 'statsquery' in cmd:
                return subprocess.CompletedProcess(cmd, 0, '{"stat":[{"name":"user>>>u3>>>traffic>>>uplink","value":"42"}]}', '')
            if 'statsgetallonlineusers' in cmd:
                return subprocess.CompletedProcess(cmd, 0, 'user>>>u3>>>online', '')
            if 'statsonlineiplist' in cmd:
                return subprocess.CompletedProcess(cmd, 0, '{"192.0.2.9": 1}', '')
            raise AssertionError('unexpected cmd: %r' % (cmd,))

        with mock.patch.object(cores.os.path, 'exists', return_value=True), \
                mock.patch.object(cores.subprocess, 'run', side_effect=fake_run):
            self.assertEqual(cores._xray_counters(s, reset=False), {(3, 0): 42})
            detail, ok = cores._online_probe(s)
            self.assertTrue(ok)
            self.assertEqual(detail[3]['ips'], ['192.0.2.9'])

    def test_units_active_batching_cache_invalidation_and_mock_compat(self):
        units = ('vps2vpn-xray', 'vps2vpn-hysteria', 'vps2vpn-tuic')
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if cmd[:2] == ['systemctl', 'is-active']:
                out = '\n'.join('active' if u != 'vps2vpn-tuic' else 'inactive' for u in cmd[2:]) + '\n'
                return subprocess.CompletedProcess(cmd, 3, out, '')
            return subprocess.CompletedProcess(cmd, 0, '', '')

        with mock.patch.object(system.paths, 'LIVE', True), \
                mock.patch.object(system, 'run', side_effect=fake_run):
            res1 = system.units_active(units, max_age=5.0)
            self.assertEqual(res1, {'vps2vpn-xray': True, 'vps2vpn-hysteria': True, 'vps2vpn-tuic': False})
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0], ['systemctl', 'is-active', 'vps2vpn-xray', 'vps2vpn-hysteria', 'vps2vpn-tuic'])

            # Cached within TTL -> zero systemctl invocations.
            res2 = system.units_active(units, max_age=5.0)
            self.assertEqual(res2, res1)
            self.assertEqual(len(calls), 1)

            # Mutating systemctl call invalidates only that unit.
            system.systemctl('restart', 'vps2vpn-xray')
            self.assertEqual(len(calls), 2)
            system.units_active(units, max_age=5.0)
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[2], ['systemctl', 'is-active', 'vps2vpn-xray'])

            # daemon-reload invalidates all units.
            system.systemctl('daemon-reload')
            system.units_active(units, max_age=5.0)
            self.assertEqual(calls[-1], ['systemctl', 'is-active', 'vps2vpn-xray', 'vps2vpn-hysteria', 'vps2vpn-tuic'])

        # Monkeypatching system.unit_active continues to be honoured directly.
        with mock.patch.object(system, 'unit_active', side_effect=lambda u: u == 'vps2vpn-tuic'):
            self.assertEqual(system.units_active(units),
                             {'vps2vpn-xray': False, 'vps2vpn-hysteria': False, 'vps2vpn-tuic': True})

    def test_static_memory_cache_pre_gzip_and_etag_304(self):
        def raw_req(path, headers=None):
            c = http.client.HTTPSConnection('127.0.0.1', self.port,
                                            context=ssl._create_unverified_context(), timeout=5)
            c.request('GET', path, headers=headers or {})
            r = c.getresponse()
            data = r.read()
            hdrs = {k.lower(): v for k, v in r.getheaders()}
            st = r.status
            c.close()
            return st, hdrs, data

        url = self.pp + '/static/app.js'
        st1, h1, gz1 = raw_req(url, {'Accept-Encoding': 'gzip'})
        self.assertEqual(st1, 200)
        self.assertEqual(h1.get('content-encoding'), 'gzip')
        self.assertIn('accept-encoding', h1.get('vary', '').lower())
        etag = h1.get('etag')
        self.assertTrue(etag and etag.startswith('"') and etag.endswith('"'))
        raw_js = gzip.decompress(gz1)
        self.assertIn(b'function', raw_js)

        # Second request must hit memory cache without opening the file OR running gzip.compress again.
        with mock.patch('builtins.open', side_effect=AssertionError('re-opened static file')), \
                mock.patch.object(web.gzip, 'compress', side_effect=AssertionError('re-compressed static file')):
            st2, h2, gz2 = raw_req(url, {'Accept-Encoding': 'gzip'})
            self.assertEqual(st2, 200)
            self.assertEqual(gz2, gz1)
            self.assertEqual(h2.get('etag'), etag)

            # Plain client gets cached raw bytes without re-opening disk.
            st_plain, h_plain, plain_body = raw_req(url, {'Accept-Encoding': 'identity'})
            self.assertEqual(st_plain, 200)
            self.assertIsNone(h_plain.get('content-encoding'))
            self.assertEqual(plain_body, raw_js)

            # Conditional request with matching ETag (exact and weak) returns 304 with empty body.
            st304, h304, body304 = raw_req(url, {'If-None-Match': etag, 'Accept-Encoding': 'gzip'})
            self.assertEqual(st304, 304)
            self.assertEqual(body304, b'')
            self.assertEqual(h304.get('etag'), etag)
            self.assertIsNone(h304.get('content-length'))

            st304w, _, body304w = raw_req(url, {'If-None-Match': '"other", W/' + etag})
            self.assertEqual(st304w, 304)
            self.assertEqual(body304w, b'')

        # Updating a file on disk invalidates the stat cache and changes the ETag immediately.
        with tempfile.TemporaryDirectory() as td:
            asset = os.path.join(td, 'demo.js')
            with open(asset, 'wb') as fh:
                fh.write(b'const v = 1;\n' * 200)
            with mock.patch.object(web.paths, 'STATIC', td):
                st_a, h_a, b_a = raw_req(self.pp + '/static/demo.js', {'Accept-Encoding': 'identity'})
                self.assertEqual(st_a, 200)
                with open(asset, 'wb') as fh:
                    fh.write(b'const v = 222;\n' * 200)
                st_b, h_b, b_b = raw_req(self.pp + '/static/demo.js', {'If-None-Match': h_a['etag'],
                                                                       'Accept-Encoding': 'identity'})
                self.assertEqual(st_b, 200)
                self.assertNotEqual(h_b['etag'], h_a['etag'])
                self.assertNotEqual(b_b, b_a)


if __name__ == '__main__':
    unittest.main()
