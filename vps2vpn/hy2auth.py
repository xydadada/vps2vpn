"""Who may log in to Hysteria: a loopback-only HTTP listener in the panel process (#222).

Hysteria 2's `auth: {type: http}` posts {"addr", "auth", "tx"} for every new connection and lets it in when the
answer is HTTP 200 with {"ok": true, "id": "<stats id>"} (extras/auth/http.go, app/v2.14.0). The accounts come
from paths.HY2_ACCOUNTS, which cores.write_configs writes next to the core configs, so an account change takes
effect without restarting Hysteria. A restart costs every HY2 user about 30 s, because the new process has a
new stateless-reset key and the apps wait for their idle timeout. Connections of an account that is no longer
in the file are closed through Hysteria's /kick (cores.hy2_kick_strays).

While the panel is down, Hysteria lets nobody new in; connections already open keep working.
"""
import hmac
import http.server
import json
import os
import threading

from . import cores, legacycompat, paths

MAX_BODY = 4096
_cache = {'key': None, 'accounts': {}}
_cache_lock = threading.Lock()


def accounts():
    """{auth string: stats id} from paths.HY2_ACCOUNTS, re-read only when the file changed. {} when unreadable,
    so a missing or broken file lets nobody in rather than everybody."""
    try:
        st = os.stat(paths.HY2_ACCOUNTS)
    except OSError:
        return {}
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    with _cache_lock:
        if _cache['key'] == key:
            return _cache['accounts']
        try:
            with open(paths.HY2_ACCOUNTS, encoding='utf-8') as f:
                data = json.load(f).get('accounts')
            ok = isinstance(data, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in data.items())
            acc = data if ok else {}
        except (OSError, ValueError, AttributeError):
            acc = {}
        _cache.update(key=key, accounts=acc)
        return acc


def check(auth):
    """The stats id the auth string belongs to, or None."""
    if not isinstance(auth, str) or not auth:
        return None
    uid = accounts().get(auth)
    if uid is not None and ':' not in auth:     # vps2vpn's own logins are "name:password"; this is an old app's
        legacycompat.note_old_login('hy2')
    return uid


_DENY_BODY = b'{"ok":false,"id":""}'


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    disable_nagle_algorithm = True
    server_version = 'vps2vpn'
    sys_version = ''
    timeout = 5

    def log_message(self, *a):        # one line per login would flood the journal
        pass

    def _answer(self, code, body=b'', close=False):
        if close:
            self.close_connection = True
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        if close:
            self.send_header('Connection', 'close')
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_POST(self):
        if not hmac.compare_digest(self.path.encode(), self.server.auth_path.encode()):
            return self._answer(404, close=True)
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if not 0 < n <= MAX_BODY:
            return self._answer(400, close=True)
        try:
            req = json.loads(self.rfile.read(n))
            uid = check(req.get('auth')) if isinstance(req, dict) else None
        except (ValueError, UnicodeDecodeError):
            return self._answer(400)
        body = _DENY_BODY if uid is None else json.dumps({'ok': True, 'id': uid}, separators=(',', ':')).encode()
        self._answer(200, body)

    def do_GET(self):
        self._answer(404, close=True)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, addr, handler):
        self._sem = threading.BoundedSemaphore(64)
        super().__init__(addr, handler)

    def process_request(self, request, client_address):
        if not self._sem.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._sem.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._sem.release()


def start(s, log=print):
    """Serve on 127.0.0.1:<hy2_auth_port> in a daemon thread. Returns the server, or None if the port is taken
    (then Hysteria lets nobody new in, which `vps2vpn doctor` and the log say)."""
    url = cores.hy2_auth_url(s)
    port = s.get('hy2_auth_port') or 10088
    try:
        srv = Server(('127.0.0.1', port), Handler)
    except OSError as e:
        log('Hysteria logins: could not listen on 127.0.0.1:%d (%s); HY2 lets nobody new in' % (port, e))
        return None
    srv.auth_path = url.split(str(port), 1)[1]
    threading.Thread(target=srv.serve_forever, name='hy2auth', daemon=True).start()
    return srv
