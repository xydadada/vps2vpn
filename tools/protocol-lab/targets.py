#!/usr/bin/env python3
"""Lab test targets on 1.2.3.4 (labsink): HTTP :18080 and UDP echo :19999. Run as root on the host.
  /204              -> 204, empty body
  /down?bytes=N     -> N bytes of zeros (default 64 GiB, i.e. until the client stops reading)
  /drip?seconds=S   -> one byte per second for S seconds (long idle-ish TCP stream)
UDP :19998 answers only the first 12 bytes of each datagram (upstream-only test: big up, small back).
UDP :19997 answers a datagram of the size named in bytes 12..16 (big-endian), the first 12 bytes copied and the rest
zeros (downstream-only test: small up, big back).
"""
import http.server, socket, socketserver, struct, threading, time, urllib.parse

ZERO = bytes(256 << 10)


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path == '/204':
                self.send_response(204); self.send_header('Content-Length', '0'); self.end_headers(); return
            if u.path == '/down':
                n = int(q.get('bytes', 64 << 30))
                self.send_response(200); self.send_header('Content-Length', str(n)); self.end_headers()
                while n > 0:
                    k = min(n, len(ZERO)); self.wfile.write(ZERO[:k] if k < len(ZERO) else ZERO); n -= k
                return
            if u.path == '/drip':
                s = int(q.get('seconds', 3600))
                self.send_response(200); self.send_header('Content-Length', str(s)); self.end_headers()
                for _ in range(s):
                    self.wfile.write(b'.'); self.wfile.flush(); time.sleep(1)
                return
            self.send_response(404); self.send_header('Content-Length', '0'); self.end_headers()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass


class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    request_queue_size = 1024


def udp_echo():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
    s.bind(('1.2.3.4', 19999))
    while True:
        d, a = s.recvfrom(65535)
        s.sendto(d, a)


def udp_short(port, answer):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
    s.bind(('1.2.3.4', port))
    while True:
        d, a = s.recvfrom(65535)
        r = answer(d)
        if r:
            s.sendto(r, a)


def up_only(d):
    return d[:12] if len(d) >= 12 else None


def down_only(d):
    if len(d) < 16:
        return None
    n = min(max(struct.unpack('>I', d[12:16])[0], 12), 65000)
    return d[:12] + bytes(n - 12)


if __name__ == '__main__':
    threading.Thread(target=udp_echo, daemon=True).start()
    threading.Thread(target=udp_short, args=(19998, up_only), daemon=True).start()
    threading.Thread(target=udp_short, args=(19997, down_only), daemon=True).start()
    S(('1.2.3.4', 18080), H).serve_forever()
