"""Outbound calls with one total deadline.

A socket timeout only limits each single wait: a peer that sends a byte every few seconds keeps a read going
for hours, and the name lookup before connect() has no timeout at all. Here every step of a call (lookup,
connect, TLS, headers, body, redirects) shares one wall-clock budget. When it runs out, the connection is shut
down from a watchdog thread, so whatever read is blocked returns at once and the call fails with a timeout."""
import contextlib
import http.client
import io
import ipaddress
import socket
import threading
import time
import urllib.error
import urllib.request

# Lookups that hang in the system resolver cannot be cancelled; this many may be stuck at once before new
# lookups fail fast instead of piling up more threads.
_resolvers = threading.BoundedSemaphore(8)
ERROR_BODY_MAX = 65536


class Deadline:
    def __init__(self, seconds):
        self.seconds = seconds
        self.end = time.monotonic() + seconds
        self.expired = False
        self._lock = threading.Lock()
        self._watched = []          # private dup()s of each socket: shutting one down interrupts the original
        self._timer = None
        self._closed = False

    def left(self):
        rest = self.end - time.monotonic()
        if rest <= 0 or self.expired:
            self.expired = True
            raise socket.timeout('deadline of %gs exceeded' % self.seconds)
        return rest

    def bound(self, timeout):
        """A per-wait timeout never longer than what is left of the budget."""
        rest = self.left()
        return rest if not isinstance(timeout, (int, float)) or timeout is None else min(timeout, rest)

    def watch(self, sock):
        """Shut `sock` down when the budget runs out (a dup is kept: TLS wrapping detaches the original)."""
        dup = sock.dup()
        with self._lock:
            if self._closed or self.expired:
                dup.close()
                raise socket.timeout('deadline of %gs exceeded' % self.seconds)
            self._watched.append(dup)
            if self._timer is None:
                self._timer = threading.Timer(max(0.0, self.end - time.monotonic()), self._expire)
                self._timer.daemon = True
                self._timer.start()
        return dup

    def unwatch(self, dup):
        with self._lock:
            if dup in self._watched:
                self._watched.remove(dup)
        dup.close()

    def _expire(self):
        with self._lock:
            if self._closed:
                return
            self.expired = True
            for dup in self._watched:
                try:
                    dup.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def close(self):
        with self._lock:
            self._closed = True
            if self._timer is not None:
                self._timer.cancel()
            watched, self._watched = self._watched, []
        for dup in watched:
            dup.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def resolve(self, host, port):
        """getaddrinfo() within the budget. It cannot be interrupted, so it runs in a daemon thread that is
        abandoned (not waited for) when the budget runs out."""
        try:
            ipaddress.ip_address(host.split('%', 1)[0])
            return socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        except ValueError:
            pass
        if not _resolvers.acquire(timeout=self.left()):
            raise socket.timeout('too many name lookups still pending')
        box, done = {}, threading.Event()

        def run():
            try:
                box['r'] = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
            except Exception as e:      # handed to the caller below
                box['e'] = e
            finally:
                _resolvers.release()
                done.set()
        try:
            threading.Thread(target=run, name='netio-dns', daemon=True).start()
        except BaseException:
            _resolvers.release()
            raise
        if not done.wait(self.left()):
            self.expired = True
            raise socket.timeout('name lookup for %s timed out' % host)
        if 'e' in box:
            raise box['e']
        return box['r']

    def connect(self, address, timeout=None, source_address=None):
        """socket.create_connection() whose lookup, connect and every later wait are inside the budget."""
        host, port = address[:2]
        err = None
        # Preserve resolver order, but do not spend the full deadline on a stalled
        # first family or give duplicate answers extra attempts.
        targets = dict.fromkeys((af, kind, proto, sa) for af, kind, proto, _, sa in self.resolve(host, port))
        for index, (af, kind, proto, sa) in enumerate(targets):
            wait = min(self.bound(timeout), self.left() / (len(targets) - index))
            sock = dup = None
            try:
                sock = socket.socket(af, kind, proto)
                sock.settimeout(wait)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sa)
                # Duplicate the connected socket. On Windows a pre-connect duplicate
                # may fail to interrupt a trickling response when the timer fires.
                dup = self.watch(sock)
                # TLS and reads get the remaining budget, not the shorter connect slice.
                sock.settimeout(self.bound(timeout))
                return sock
            except OSError as e:
                err = e
                if dup is not None:
                    self.unwatch(dup)
                if sock is not None:
                    sock.close()
                if self.expired:
                    raise
        raise err or OSError('no address for %s' % host)

    def connection_class(self, base):
        dl = self

        class Conn(base):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self._create_connection = dl.connect
        return Conn


class _HTTP(urllib.request.HTTPHandler):
    def __init__(self, dl):
        super().__init__()
        self._dl = dl

    def http_open(self, req):
        return self.do_open(self._dl.connection_class(http.client.HTTPConnection), req)


class _HTTPS(urllib.request.HTTPSHandler):
    def __init__(self, dl, context):
        super().__init__(context=context)
        self._dl = dl

    def https_open(self, req):
        return self.do_open(self._dl.connection_class(http.client.HTTPSConnection), req, context=self._context)


_current = threading.local()


def _open(req, timeout):
    """The one network call (tests replace it with a fake that returns a file-like response)."""
    return _current.opener.open(req, timeout=timeout)


@contextlib.contextmanager
def urlopen(req, deadline, timeout=None, context=None, proxy=None):
    """Like `with urllib.request.urlopen(req, timeout) as r:`, but the whole call, body reads inside the with
    block included, ends within `deadline` seconds: past it, the block fails with socket.timeout (an OSError),
    even if a short read had already returned. An HTTPError's body (up to 64 KB) is read before it is raised.
    `proxy` ('http://host:port') sends the request through that HTTP proxy (CONNECT for https); None keeps
    urllib's usual behaviour (the http_proxy / https_proxy environment variables, if set)."""
    dl = Deadline(deadline)
    try:
        handlers = [_HTTP(dl), _HTTPS(dl, context)]
        if proxy:
            handlers.insert(0, urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
        _current.opener = urllib.request.build_opener(*handlers)
        try:
            resp = _open(req, dl.bound(timeout if timeout is not None else deadline))
        except urllib.error.HTTPError as e:
            try:
                body = e.read(ERROR_BODY_MAX)
            except (OSError, http.client.HTTPException):
                body = b''
            finally:
                e.close()
            if dl.expired:
                raise socket.timeout('deadline of %gs exceeded' % deadline) from None
            raise urllib.error.HTTPError(e.url, e.code, e.msg, e.headers, io.BytesIO(body)) from None
        finally:
            _current.opener = None
        with resp:
            yield resp
        if dl.expired:          # a cut connection can look like a short, complete body
            raise socket.timeout('deadline of %gs exceeded' % deadline)
    except socket.timeout:
        raise
    except Exception as e:
        if dl.expired:
            raise socket.timeout('deadline of %gs exceeded' % deadline) from e
        raise
    finally:
        dl.close()


def read(resp, limit, what='response'):
    """Read at most `limit` bytes of the body; a longer body is an error, never silently cut."""
    data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError('%s is larger than %d bytes' % (what, limit))
    return data
