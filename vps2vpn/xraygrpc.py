"""Pure-stdlib loopback HTTP/2 (h2c) gRPC client for Xray's StatsService.

Replaces spawning the Go `xray api ...` binary on every traffic poll (every 20 s) and online probe
(N+1 spawns every 5 s) with a persistent HTTP/2 connection to 127.0.0.1:<traffic_api_port>.
Callers fall back to the CLI on GrpcError or OSError.
"""
import select
import socket
import struct
import threading
import time

_H2_PREFACE = b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'
_FRAME_DATA = 0x0
_FRAME_HEADERS = 0x1
_FRAME_RST_STREAM = 0x3
_FRAME_SETTINGS = 0x4
_FRAME_PING = 0x6
_FRAME_GOAWAY = 0x7
_FRAME_WINDOW_UPDATE = 0x8
_FRAME_CONTINUATION = 0x9

_FLAG_ACK = 0x1
_FLAG_END_STREAM = 0x1
_FLAG_END_HEADERS = 0x4
_FLAG_PADDED = 0x8
_FLAG_PRIORITY = 0x20

_WINDOW_SIZE = 4 * 1024 * 1024
_DEFAULT_WINDOW = 65535
_WINDOW_REFILL = 256 * 1024
_MAX_FRAME_SIZE = 16384
_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
_MAX_STREAM_ID = 0x7FFFFFF0

# RFC 7541 Appendix A static table (1-indexed; index 0 is unused).
_STATIC_TABLE = (
    None,
    (':authority', ''), (':method', 'GET'), (':method', 'POST'), (':path', '/'), (':path', '/index.html'),
    (':scheme', 'http'), (':scheme', 'https'), (':status', '200'), (':status', '204'), (':status', '206'),
    (':status', '304'), (':status', '400'), (':status', '404'), (':status', '500'), ('accept-charset', ''),
    ('accept-encoding', 'gzip, deflate'), ('accept-language', ''), ('accept-ranges', ''), ('accept', ''),
    ('access-control-allow-origin', ''), ('age', ''), ('allow', ''), ('authorization', ''), ('cache-control', ''),
    ('content-disposition', ''), ('content-encoding', ''), ('content-language', ''), ('content-length', ''),
    ('content-location', ''), ('content-range', ''), ('content-type', ''), ('cookie', ''), ('date', ''),
    ('etag', ''), ('expect', ''), ('expires', ''), ('from', ''), ('host', ''), ('if-match', ''),
    ('if-modified-since', ''), ('if-none-match', ''), ('if-range', ''), ('if-unmodified-since', ''),
    ('last-modified', ''), ('link', ''), ('location', ''), ('max-forwards', ''), ('proxy-authenticate', ''),
    ('proxy-authorization', ''), ('range', ''), ('referer', ''), ('refresh', ''), ('retry-after', ''),
    ('server', ''), ('set-cookie', ''), ('strict-transport-security', ''), ('transfer-encoding', ''),
    ('user-agent', ''), ('vary', ''), ('via', ''), ('www-authenticate', ''),
)

# RFC 7541 Appendix B Huffman codes: (code, bit_length) for symbols 0..255.
_HUFF_CODES = (
    (0x1ff8, 13), (0x7fffd8, 23), (0xfffffe2, 28), (0xfffffe3, 28), (0xfffffe4, 28), (0xfffffe5, 28),
    (0xfffffe6, 28), (0xfffffe7, 28), (0xfffffe8, 28), (0xffffea, 24), (0x3ffffffc, 30), (0xfffffe9, 28),
    (0xfffffea, 28), (0x3ffffffd, 30), (0xfffffeb, 28), (0xfffffec, 28), (0xfffffed, 28), (0xfffffee, 28),
    (0xfffffef, 28), (0xffffff0, 28), (0xffffff1, 28), (0xffffff2, 28), (0x3ffffffe, 30), (0xffffff3, 28),
    (0xffffff4, 28), (0xffffff5, 28), (0xffffff6, 28), (0xffffff7, 28), (0xffffff8, 28), (0xffffff9, 28),
    (0xffffffa, 28), (0xffffffb, 28), (0x14, 6), (0x3f8, 10), (0x3f9, 10), (0xffa, 12), (0x1ff9, 13),
    (0x15, 6), (0xf8, 8), (0x7fa, 11), (0x3fa, 10), (0x3fb, 10), (0xf9, 8), (0x7fb, 11), (0xfa, 8),
    (0x16, 6), (0x17, 6), (0x18, 6), (0x0, 5), (0x1, 5), (0x2, 5), (0x19, 6), (0x1a, 6), (0x1b, 6),
    (0x1c, 6), (0x1d, 6), (0x1e, 6), (0x1f, 6), (0x5c, 7), (0xfb, 8), (0x7ffc, 15), (0x20, 6),
    (0xffb, 12), (0x3fc, 10), (0x1ffa, 13), (0x21, 6), (0x5d, 7), (0x5e, 7), (0x5f, 7), (0x60, 7),
    (0x61, 7), (0x62, 7), (0x63, 7), (0x64, 7), (0x65, 7), (0x66, 7), (0x67, 7), (0x68, 7), (0x69, 7),
    (0x6a, 7), (0x6b, 7), (0x6c, 7), (0x6d, 7), (0x6e, 7), (0x6f, 7), (0x70, 7), (0x71, 7), (0x72, 7),
    (0xfc, 8), (0x73, 7), (0xfd, 8), (0x1ffb, 13), (0x7fff0, 19), (0x1ffc, 13), (0x3ffc, 14), (0x22, 6),
    (0x7ffd, 15), (0x3, 5), (0x23, 6), (0x4, 5), (0x24, 6), (0x5, 5), (0x25, 6), (0x26, 6), (0x27, 6),
    (0x6, 5), (0x74, 7), (0x75, 7), (0x28, 6), (0x29, 6), (0x2a, 6), (0x7, 5), (0x2b, 6), (0x76, 7),
    (0x2c, 6), (0x8, 5), (0x9, 5), (0x2d, 6), (0x77, 7), (0x78, 7), (0x79, 7), (0x7a, 7), (0x7b, 7),
    (0x7ffe, 15), (0x7fc, 11), (0x3ffd, 14), (0x1ffd, 13), (0xffffffc, 28), (0xfffe6, 20), (0x3fffd2, 22),
    (0xfffe7, 20), (0xfffe8, 20), (0x3fffd3, 22), (0x3fffd4, 22), (0x3fffd5, 22), (0x7fffd9, 23),
    (0x3fffd6, 22), (0x7fffda, 23), (0x7fffdb, 23), (0x7fffdc, 23), (0x7fffdd, 23), (0x7fffde, 23),
    (0xffffeb, 24), (0x7fffdf, 23), (0xffffec, 24), (0xffffed, 24), (0x3fffd7, 22), (0x7fffe0, 23),
    (0xffffee, 24), (0x7fffe1, 23), (0x7fffe2, 23), (0x7fffe3, 23), (0x7fffe4, 23), (0x1fffdc, 21),
    (0x3fffd8, 22), (0x7fffe5, 23), (0x3fffd9, 22), (0x7fffe6, 23), (0x7fffe7, 23), (0xffffef, 24),
    (0x3fffda, 22), (0x1fffdd, 21), (0xfffe9, 20), (0x3fffdb, 22), (0x3fffdc, 22), (0x7fffe8, 23),
    (0x7fffe9, 23), (0x1fffde, 21), (0x7fffea, 23), (0x3fffdd, 22), (0x3fffde, 22), (0xfffff0, 24),
    (0x1fffdf, 21), (0x3fffdf, 22), (0x7fffeb, 23), (0x7fffec, 23), (0x1fffe0, 21), (0x1fffe1, 21),
    (0x3fffe0, 22), (0x1fffe2, 21), (0x7fffed, 23), (0x3fffe1, 22), (0x7fffee, 23), (0x7fffef, 23),
    (0xfffea, 20), (0x3fffe2, 22), (0x3fffe3, 22), (0x3fffe4, 22), (0x7ffff0, 23), (0x3fffe5, 22),
    (0x3fffe6, 22), (0x7ffff1, 23), (0x3ffffe0, 26), (0x3ffffe1, 26), (0xfffeb, 20), (0x7fff1, 19),
    (0x3fffe7, 22), (0x7ffff2, 23), (0x3fffe8, 22), (0x1ffffec, 25), (0x3ffffe2, 26), (0x3ffffe3, 26),
    (0x3ffffe4, 26), (0x7ffffde, 27), (0x7ffffdf, 27), (0x3ffffe5, 26), (0xfffff1, 24), (0x1ffffed, 25),
    (0x7fff2, 19), (0x1fffe3, 21), (0x3ffffe6, 26), (0x7ffffe0, 27), (0x7ffffe1, 27), (0x3ffffe7, 26),
    (0x7ffffe2, 27), (0xfffff2, 24), (0x1fffe4, 21), (0x1fffe5, 21), (0x3ffffe8, 26), (0x3ffffe9, 26),
    (0xffffffd, 28), (0x7ffffe3, 27), (0x7ffffe4, 27), (0x7ffffe5, 27), (0xfffec, 20), (0xfffff3, 24),
    (0xfffed, 20), (0x1fffe6, 21), (0x3fffe9, 22), (0x1fffe7, 21), (0x1fffe8, 21), (0x7ffff3, 23),
    (0x3fffea, 22), (0x3fffeb, 22), (0x1ffffee, 25), (0x1ffffef, 25), (0xfffff4, 24), (0xfffff5, 24),
    (0x3ffffea, 26), (0x7ffff4, 23), (0x3ffffeb, 26), (0x7ffffe6, 27), (0x3ffffec, 26), (0x3ffffed, 26),
    (0x7ffffe7, 27), (0x7ffffe8, 27), (0x7ffffe9, 27), (0x7ffffea, 27), (0x7ffffeb, 27), (0xffffffe, 28),
    (0x7ffffec, 27), (0x7ffffed, 27), (0x7ffffee, 27), (0x7ffffef, 27), (0x7fffff0, 27), (0x3ffffee, 26),
)

_HUFF_TREE = None
_HUFF_LOCK = threading.Lock()


class GrpcError(OSError):
    """Any transport, HTTP/2 framing, HPACK, gRPC status, or protobuf error."""

    def __init__(self, message, sent=False):
        super().__init__(message)
        self.sent = sent


class GrpcStatusError(GrpcError):
    """Server replied over HTTP/2 with a non-zero grpc-status code."""

    def __init__(self, code, message=''):
        super().__init__('gRPC status=%s message=%s' % (code, message), sent=True)
        self.code = code
        self.grpc_message = message


def _huff_tree():
    global _HUFF_TREE
    if _HUFF_TREE is not None:
        return _HUFF_TREE
    with _HUFF_LOCK:
        if _HUFF_TREE is None:
            root = [None, None, None]
            for sym, (code, nbits) in enumerate(_HUFF_CODES):
                node = root
                for shift in range(nbits - 1, -1, -1):
                    bit = (code >> shift) & 1
                    nxt = node[bit]
                    if nxt is None:
                        nxt = [None, None, None]
                        node[bit] = nxt
                    node = nxt
                node[2] = sym
            _HUFF_TREE = root
        return _HUFF_TREE


def _huff_decode(data):
    root = _huff_tree()
    node = root
    out = bytearray()
    depth = 0
    for byte in data:
        for shift in range(7, -1, -1):
            bit = (byte >> shift) & 1
            node = node[bit]
            if node is None:
                raise GrpcError('invalid HPACK Huffman sequence')
            depth += 1
            sym = node[2]
            if sym is not None:
                out.append(sym)
                node = root
                depth = 0
    # Remaining bits must be <= 7 all-1 EOS padding bits.
    if depth > 7:
        raise GrpcError('overlong HPACK Huffman padding')
    if depth > 0:
        cur = root
        for _ in range(depth):
            cur = cur[1]
            if cur is None:
                raise GrpcError('non-EOS HPACK Huffman padding')
        if cur is not node:
            raise GrpcError('invalid HPACK Huffman padding')
    return bytes(out)


def _hpack_enc_int(value, prefix_bits, mask):
    max_prefix = (1 << prefix_bits) - 1
    if value < max_prefix:
        return bytes([mask | value])
    out = bytearray([mask | max_prefix])
    value -= max_prefix
    while value >= 128:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _hpack_enc_str(raw):
    if isinstance(raw, str):
        raw = raw.encode('ascii')
    return _hpack_enc_int(len(raw), 7, 0) + raw


def _hpack_dec_int(buf, pos, prefix_bits):
    if pos >= len(buf):
        raise GrpcError('truncated HPACK integer')
    max_prefix = (1 << prefix_bits) - 1
    val = buf[pos] & max_prefix
    pos += 1
    if val < max_prefix:
        return val, pos
    shift = 0
    while True:
        if pos >= len(buf) or shift > 28:
            raise GrpcError('truncated HPACK integer continuation')
        b = buf[pos]
        pos += 1
        val += (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7


def _hpack_dec_str(buf, pos):
    if pos >= len(buf):
        raise GrpcError('truncated HPACK string')
    huff = bool(buf[pos] & 0x80)
    length, pos = _hpack_dec_int(buf, pos, 7)
    if pos + length > len(buf):
        raise GrpcError('truncated HPACK string payload')
    raw = buf[pos:pos + length]
    pos += length
    if huff:
        raw = _huff_decode(raw)
    return raw.decode('latin1'), pos


class _HpackDecoder:
    def __init__(self, max_size=4096):
        self._table = []
        self._size = 0
        self._max_size = max_size

    def _evict(self):
        while self._size > self._max_size and self._table:
            k, v = self._table.pop()
            self._size -= len(k) + len(v) + 32

    def _add(self, name, value):
        entry_size = len(name) + len(value) + 32
        if entry_size > self._max_size:
            self._table.clear()
            self._size = 0
            return
        self._table.insert(0, (name, value))
        self._size += entry_size
        self._evict()

    def _get(self, index):
        if index <= 0:
            raise GrpcError('invalid HPACK index 0')
        if index < len(_STATIC_TABLE):
            return _STATIC_TABLE[index]
        dyn = index - len(_STATIC_TABLE)
        if dyn >= len(self._table):
            raise GrpcError('HPACK index out of range: %d' % index)
        return self._table[dyn]

    def decode(self, block):
        headers = []
        pos = 0
        end = len(block)
        while pos < end:
            b = block[pos]
            if b & 0x80:
                idx, pos = _hpack_dec_int(block, pos, 7)
                headers.append(self._get(idx))
            elif b & 0x40:
                idx, pos = _hpack_dec_int(block, pos, 6)
                name = self._get(idx)[0] if idx else None
                if name is None:
                    name, pos = _hpack_dec_str(block, pos)
                val, pos = _hpack_dec_str(block, pos)
                self._add(name, val)
                headers.append((name, val))
            elif b & 0x20:
                new_size, pos = _hpack_dec_int(block, pos, 5)
                self._max_size = new_size
                self._evict()
            else:
                idx, pos = _hpack_dec_int(block, pos, 4)
                name = self._get(idx)[0] if idx else None
                if name is None:
                    name, pos = _hpack_dec_str(block, pos)
                val, pos = _hpack_dec_str(block, pos)
                headers.append((name, val))
        return headers


def _encode_request_headers(authority, path, timeout_ms):
    out = bytearray()
    out.append(0x83)                                        # :method: POST
    out.append(0x86)                                        # :scheme: http
    out.extend(b'\x04' + _hpack_enc_str(path))              # :path
    out.extend(b'\x01' + _hpack_enc_str(authority))         # :authority
    out.extend(_hpack_enc_int(31, 4, 0) + _hpack_enc_str(b'application/grpc'))   # content-type
    out.extend(b'\x00' + _hpack_enc_str(b'te') + _hpack_enc_str(b'trailers'))
    if timeout_ms > 0:
        out.extend(b'\x00' + _hpack_enc_str(b'grpc-timeout') + _hpack_enc_str(('%dm' % timeout_ms).encode('ascii')))
    return bytes(out)


def _frame(ftype, flags, sid, payload):
    n = len(payload)
    return struct.pack('>BHBB I', n >> 16, n & 0xFFFF, ftype, flags, sid & 0x7FFFFFFF) + payload


# --- minimal protobuf wire codec ----------------------------------------------------
def _pb_varint(val):
    if val < 0:
        val &= (1 << 64) - 1
    out = bytearray()
    while val >= 0x80:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    out.append(val)
    return bytes(out)


def _pb_field_bytes(field_no, raw):
    return _pb_varint((field_no << 3) | 2) + _pb_varint(len(raw)) + raw


def _pb_field_str(field_no, text):
    if not text:
        return b''
    return _pb_field_bytes(field_no, text.encode('utf-8'))


def _pb_field_bool(field_no, flag):
    if not flag:
        return b''
    return _pb_varint((field_no << 3) | 0) + b'\x01'


def _pb_read_varint(buf, pos):
    val = 0
    shift = 0
    while True:
        if pos >= len(buf) or shift >= 70:
            raise GrpcError('truncated protobuf varint')
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7


def _pb_signed64(val):
    val &= (1 << 64) - 1
    return val - (1 << 64) if val >= (1 << 63) else val


def _pb_iter_fields(buf):
    pos = 0
    end = len(buf)
    while pos < end:
        tag, pos = _pb_read_varint(buf, pos)
        field_no = tag >> 3
        wire = tag & 0x7
        if wire == 0:
            val, pos = _pb_read_varint(buf, pos)
            yield field_no, wire, val
        elif wire == 2:
            length, pos = _pb_read_varint(buf, pos)
            if pos + length > end:
                raise GrpcError('truncated protobuf length-delimited field')
            yield field_no, wire, buf[pos:pos + length]
            pos += length
        elif wire == 1:
            if pos + 8 > end:
                raise GrpcError('truncated protobuf fixed64 field')
            yield field_no, wire, buf[pos:pos + 8]
            pos += 8
        elif wire == 5:
            if pos + 4 > end:
                raise GrpcError('truncated protobuf fixed32 field')
            yield field_no, wire, buf[pos:pos + 4]
            pos += 4
        else:
            raise GrpcError('unsupported protobuf wire type %d' % wire)


# --- persistent h2c connection ------------------------------------------------------
class _H2Conn:
    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.authority = '%s:%d' % (host, port)
        self.lock = threading.Lock()
        self._sock = None
        self._next_sid = 1
        self._hpack = None
        self._rx_unacked = 0
        self._closing = False
        self._rx_buf = bytearray()
        self._rx_pos = 0

    def close(self):
        sock, self._sock = self._sock, None
        self._hpack = None
        self._closing = False
        self._rx_buf.clear()
        self._rx_pos = 0
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _connect(self, deadline):
        self.close()
        left = deadline - time.monotonic()
        if left <= 0:
            raise GrpcError('gRPC connect timeout')
        sock = socket.create_connection((self.host, self.port), timeout=left)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            settings = struct.pack('>HIHI', 0x1, 0, 0x4, _WINDOW_SIZE)
            win_inc = struct.pack('>I', _WINDOW_SIZE - _DEFAULT_WINDOW)
            preface = (_H2_PREFACE +
                       _frame(_FRAME_SETTINGS, 0, 0, settings) +
                       _frame(_FRAME_WINDOW_UPDATE, 0, 0, win_inc))
            sock.settimeout(max(0.05, deadline - time.monotonic()))
            sock.sendall(preface)
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            raise
        self._sock = sock
        self._next_sid = 1
        self._hpack = _HpackDecoder()
        self._rx_unacked = 0
        self._closing = False

    def _recv_exact(self, n, deadline):
        if n == 0:
            return b''
        buf = self._rx_buf
        pos = self._rx_pos
        while len(buf) - pos < n:
            if pos > 0:
                del buf[:pos]
                pos = 0
            left = deadline - time.monotonic()
            if left <= 0:
                self._rx_pos = pos
                raise GrpcError('gRPC read timeout')
            self._sock.settimeout(left)
            chunk = self._sock.recv(max(65536, n - len(buf)))
            if not chunk:
                self._rx_pos = pos
                raise GrpcError('unexpected EOF on gRPC connection')
            buf.extend(chunk)
        out = bytes(buf[pos:pos + n])
        pos += n
        if pos == len(buf):
            buf.clear()
            pos = 0
        self._rx_pos = pos
        return out

    def _send_all(self, data, deadline):
        left = deadline - time.monotonic()
        if left <= 0:
            raise GrpcError('gRPC write timeout')
        self._sock.settimeout(left)
        self._sock.sendall(data)

    def _read_frame(self, deadline):
        hdr = self._recv_exact(9, deadline)
        length = (hdr[0] << 16) | (hdr[1] << 8) | hdr[2]
        ftype = hdr[3]
        flags = hdr[4]
        sid = struct.unpack('>I', hdr[5:9])[0] & 0x7FFFFFFF
        if length > _MAX_RESPONSE_BYTES:
            raise GrpcError('oversized HTTP/2 frame: %d' % length)
        payload = self._recv_exact(length, deadline)
        return ftype, flags, sid, payload

    @staticmethod
    def _strip_header_payload(flags, payload):
        start = 0
        end = len(payload)
        if flags & _FLAG_PADDED:
            if start >= end:
                raise GrpcError('truncated padded HEADERS frame')
            pad_len = payload[start]
            start += 1
            end -= pad_len
        if flags & _FLAG_PRIORITY:
            start += 5
        if start > end:
            raise GrpcError('invalid HEADERS frame layout')
        return payload[start:end]

    @staticmethod
    def _strip_data_payload(flags, payload):
        if not (flags & _FLAG_PADDED):
            return payload
        if not payload:
            raise GrpcError('truncated padded DATA frame')
        pad_len = payload[0]
        end = len(payload) - pad_len
        if end < 1:
            raise GrpcError('invalid padded DATA frame')
        return payload[1:end]

    def _idle_peer_gone(self):
        # Unary calls are serialised, so an idle connection has no open streams.  If it is
        # readable now, Xray either closed it (restart: EOF/GOAWAY) or sent housekeeping
        # frames; reconnecting costs one local handshake and avoids sending a reset=True
        # query into a dead socket, which would fail that whole collection cycle.
        try:
            readable, _, _ = select.select([self._sock], [], [], 0)
        except (OSError, ValueError):
            return True
        return bool(readable)

    def _unary_once(self, path, req_bytes, timeout, deadline):
        if (self._sock is None or self._closing or self._next_sid >= _MAX_STREAM_ID
                or self._idle_peer_gone()):
            self._connect(deadline)
        sid = self._next_sid
        self._next_sid += 2
        timeout_ms = max(1, int(timeout * 1000))
        hdr_block = _encode_request_headers(self.authority, path, timeout_ms)
        grpc_msg = struct.pack('>BI', 0, len(req_bytes)) + req_bytes
        out = bytearray(_frame(_FRAME_HEADERS, _FLAG_END_HEADERS, sid, hdr_block))
        if len(grpc_msg) <= _MAX_FRAME_SIZE:
            out.extend(_frame(_FRAME_DATA, _FLAG_END_STREAM, sid, grpc_msg))
        else:
            for i in range(0, len(grpc_msg), _MAX_FRAME_SIZE):
                chunk = grpc_msg[i:i + _MAX_FRAME_SIZE]
                fl = _FLAG_END_STREAM if i + _MAX_FRAME_SIZE >= len(grpc_msg) else 0
                out.extend(_frame(_FRAME_DATA, fl, sid, chunk))
        self._send_all(out, deadline)

        status = None
        grpc_status = None
        grpc_message = ''
        data_buf = bytearray()
        stream_rx_unacked = 0
        stream_done = False

        try:
            while not stream_done:
                ftype, flags, fsid, payload = self._read_frame(deadline)
                if ftype == _FRAME_SETTINGS:
                    if not (flags & _FLAG_ACK):
                        self._send_all(_frame(_FRAME_SETTINGS, _FLAG_ACK, 0, b''), deadline)
                    continue
                if ftype == _FRAME_PING:
                    if not (flags & _FLAG_ACK):
                        self._send_all(_frame(_FRAME_PING, _FLAG_ACK, 0, payload[:8].ljust(8, b'\x00')), deadline)
                    continue
                if ftype == _FRAME_WINDOW_UPDATE:
                    continue
                if ftype == _FRAME_GOAWAY:
                    self._closing = True
                    if len(payload) >= 8:
                        last_sid = struct.unpack('>I', payload[:4])[0] & 0x7FFFFFFF
                        if sid > last_sid:
                            raise GrpcError('HTTP/2 GOAWAY before stream %d' % sid, sent=False)
                    continue
                if fsid != sid:
                    continue
                if ftype == _FRAME_RST_STREAM:
                    code = struct.unpack('>I', payload[:4])[0] if len(payload) >= 4 else -1
                    raise GrpcError('HTTP/2 RST_STREAM code=%d' % code, sent=True)
                if ftype == _FRAME_HEADERS:
                    hblock = bytearray(self._strip_header_payload(flags, payload))
                    end_stream = bool(flags & _FLAG_END_STREAM)
                    while not (flags & _FLAG_END_HEADERS):
                        cf_type, flags, cf_sid, cf_payload = self._read_frame(deadline)
                        if cf_type != _FRAME_CONTINUATION or cf_sid != sid:
                            raise GrpcError('expected CONTINUATION frame on stream %d' % sid, sent=True)
                        hblock.extend(cf_payload)
                        if len(hblock) > _MAX_RESPONSE_BYTES:
                            raise GrpcError('oversized HPACK header block', sent=True)
                    for k, v in self._hpack.decode(hblock):
                        if k == ':status':
                            status = v
                        elif k == 'grpc-status':
                            grpc_status = v
                        elif k == 'grpc-message':
                            grpc_message = v
                    if end_stream:
                        stream_done = True
                elif ftype == _FRAME_DATA:
                    raw_len = len(payload)
                    chunk = self._strip_data_payload(flags, payload)
                    if len(data_buf) + len(chunk) > _MAX_RESPONSE_BYTES:
                        raise GrpcError('oversized gRPC response body', sent=True)
                    data_buf.extend(chunk)
                    if raw_len > 0:
                        self._rx_unacked += raw_len
                        stream_rx_unacked += raw_len
                        updates = bytearray()
                        if self._rx_unacked >= _WINDOW_REFILL:
                            updates.extend(_frame(_FRAME_WINDOW_UPDATE, 0, 0, struct.pack('>I', self._rx_unacked)))
                            self._rx_unacked = 0
                        if not (flags & _FLAG_END_STREAM) and stream_rx_unacked >= _WINDOW_REFILL:
                            updates.extend(_frame(_FRAME_WINDOW_UPDATE, 0, sid, struct.pack('>I', stream_rx_unacked)))
                            stream_rx_unacked = 0
                        if updates:
                            self._send_all(updates, deadline)
                    if flags & _FLAG_END_STREAM:
                        stream_done = True
        except GrpcError as exc:
            if not exc.sent and not str(exc).startswith('HTTP/2 GOAWAY before stream'):
                exc.sent = True
            raise
        except OSError as exc:
            raise GrpcError(str(exc), sent=True) from exc

        if status != '200':
            raise GrpcError('HTTP/2 status %s' % (status or '?'), sent=True)
        if grpc_status not in ('0', ''):
            raise GrpcStatusError(grpc_status, grpc_message)
        if len(data_buf) == 0:
            return b''
        if len(data_buf) < 5:
            raise GrpcError('truncated gRPC message header', sent=True)
        compressed, msg_len = struct.unpack('>BI', data_buf[:5])
        if compressed != 0:
            raise GrpcError('compressed gRPC response not supported', sent=True)
        if 5 + msg_len > len(data_buf):
            raise GrpcError('truncated gRPC message payload', sent=True)
        return bytes(data_buf[5:5 + msg_len])

    def unary(self, path, req_bytes, timeout=4.0, retry_stale=True):
        deadline = time.monotonic() + max(0.1, float(timeout))
        with self.lock:
            reused = self._sock is not None
            try:
                return self._unary_once(path, req_bytes, timeout, deadline)
            except GrpcStatusError:
                raise
            except (OSError, GrpcError) as exc:
                self.close()
                if reused and retry_stale and time.monotonic() < deadline:
                    try:
                        return self._unary_once(path, req_bytes, max(0.1, deadline - time.monotonic()), deadline)
                    except GrpcStatusError:
                        raise
                    except (OSError, GrpcError) as exc2:
                        self.close()
                        if isinstance(exc2, GrpcError):
                            raise
                        raise GrpcError(str(exc2), sent=False) from exc2
                if isinstance(exc, GrpcError):
                    raise
                raise GrpcError(str(exc), sent=False) from exc


_pool_lock = threading.Lock()
_pool = {}


def _conn_for(port, host='127.0.0.1'):
    key = (host, int(port))
    with _pool_lock:
        conn = _pool.get(key)
        if conn is None:
            conn = _H2Conn(host, int(port))
            _pool[key] = conn
        return conn


def close_port(port, host='127.0.0.1'):
    with _pool_lock:
        conn = _pool.pop((host, int(port)), None)
    if conn is not None:
        with conn.lock:
            conn.close()


def close_all():
    with _pool_lock:
        conns = list(_pool.values())
        _pool.clear()
    for conn in conns:
        with conn.lock:
            conn.close()


# --- Xray StatsService RPCs ---------------------------------------------------------
def query_stats(port, pattern='user>>>', reset=False, timeout=15.0, host='127.0.0.1'):
    """Call StatsService.QueryStats and return [(name, int_value), ...]."""
    req = _pb_field_str(1, pattern) + _pb_field_bool(2, reset)
    resp = _conn_for(port, host).unary(
        '/xray.app.stats.command.StatsService/QueryStats',
        req,
        timeout=timeout,
        retry_stale=not reset,
    )
    out = []
    for field_no, wire, val in _pb_iter_fields(resp):
        if field_no == 1 and wire == 2:
            name, count = '', 0
            for sf, sw, sv in _pb_iter_fields(val):
                if sf == 1 and sw == 2:
                    name = sv.decode('utf-8', 'replace')
                elif sf == 2 and sw == 0:
                    count = _pb_signed64(sv)
            if name:
                out.append((name, count))
    return out


def online_users(port, timeout=4.0, host='127.0.0.1'):
    """Call StatsService.GetAllOnlineUsers and return [user_stat_name, ...]."""
    resp = _conn_for(port, host).unary(
        '/xray.app.stats.command.StatsService/GetAllOnlineUsers',
        b'',
        timeout=timeout,
        retry_stale=True,
    )
    out = []
    for field_no, wire, val in _pb_iter_fields(resp):
        if field_no == 1 and wire == 2:
            out.append(val.decode('utf-8', 'replace'))
    return out


def online_ip_list(port, email, timeout=4.0, host='127.0.0.1'):
    """Call StatsService.GetStatsOnlineIpList for `email` and return {ip_str: int_ts}."""
    name = email if '>>>' in email else ('user>>>%s>>>online' % email)
    req = _pb_field_str(1, name)
    resp = _conn_for(port, host).unary(
        '/xray.app.stats.command.StatsService/GetStatsOnlineIpList',
        req,
        timeout=timeout,
        retry_stale=True,
    )
    ips = {}
    for field_no, wire, val in _pb_iter_fields(resp):
        if field_no == 2 and wire == 2:
            ip, ts = '', 0
            for mf, mw, mv in _pb_iter_fields(val):
                if mf == 1 and mw == 2:
                    ip = mv.decode('utf-8', 'replace')
                elif mf == 2 and mw == 0:
                    ts = _pb_signed64(mv)
            if ip:
                ips[ip] = ts
    return ips
