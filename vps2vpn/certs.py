"""TLS certificates: a self-signed fallback and a small ACME (Let's Encrypt) client.

Let's Encrypt issues certificates for bare IP addresses since January 2026 (profile
"shortlived", valid about 6 days, http-01 challenge on port 80). That lets the panel and
Hysteria 2 use a trusted certificate even when the owner has no domain name.
The client below uses only the standard library plus the `openssl` command.
"""
import contextlib
import errno
import hashlib
import http.server
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

from . import netio, paths, secure

try:
    import fcntl                  # not on Windows, where the tests also run
except ImportError:               # pragma: no cover
    fcntl = None

LE_DIRECTORY = 'https://acme-v02.api.letsencrypt.org/directory'
LE_STAGING = 'https://acme-staging-v02.api.letsencrypt.org/directory'
ACME_DEADLINE = 90     # one ACME request, in all: a trickling reply must not keep the single renewal worker alive

_FIRST_CERT_RE = re.compile(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', re.S)


def _openssl(*args, data=None):
    r = subprocess.run(['openssl'] + list(args), input=data, capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError('openssl %s failed: %s' % (args[0], r.stderr.decode(errors='replace')[-300:]))
    return r.stdout


def _pem(path):
    """Read a PEM file with plain \n line endings (some openssl builds write \r\r\n, which Go rejects)."""
    with open(path, 'rb') as f:
        return f.read().replace(b'\r', b'')


def _norm_host(host):
    """Normalize an IPv4/IPv6 literal or DNS name for consistent SAN and cache matching."""
    h = (host or '').strip()
    if not h:
        return ''
    unbracketed = h.strip('[]')
    try:
        return str(ipaddress.ip_address(unbracketed))
    except ValueError:
        return h.lower().rstrip('.')


def is_ip(host):
    h = _norm_host(host)
    if not h:
        return False
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return False


def _san(host):
    h = _norm_host(host)
    return ('IP:' if is_ip(h) else 'DNS:') + h


def _pair_ok(crt, key):
    """The certificate's public key belongs to this private key (what a TLS server needs to start)."""
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(crt, key)
        return True
    except (OSError, ValueError):
        return False


def _publish_pair(key_dst, key_data, crt_dst, crt_data):
    """Install a key and its certificate. They are two files: if the second write fails the old key is put
    back, so the server is never left holding a key that does not fit its certificate."""
    try:
        with open(key_dst, 'rb') as f:
            old_key = f.read()
    except OSError:
        old_key = None
    paths.write_atomic(key_dst, key_data, 0o640, 'vps2vpn')
    try:
        paths.write_atomic(crt_dst, crt_data, 0o644, 'vps2vpn')
    except BaseException:
        try:
            if old_key is None:
                os.remove(key_dst)
            else:
                paths.write_atomic(key_dst, old_key, 0o640, 'vps2vpn')
        except OSError:
            pass
        raise


# --- self-signed ----------------------------------------------------------------
_address_rlock = threading.RLock()
_address_depth = 0
_address_fd = None


def _open_address_lock():
    """The cross-process half of address_lock: an exclusive flock on a file in the certificate folder, so
    `vps2vpn init` (a separate process) and the panel take turns. None when that is not possible (no fcntl,
    or the file cannot be opened); the thread lock alone then still orders this process."""
    if fcntl is None:
        return None
    try:
        paths.ensure_dirs()
        fd = os.open(os.path.join(paths.CERT_DIR, '.address.lock'), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError:
        os.close(fd)
        return None
    return fd


@contextlib.contextmanager
def address_lock():
    """Owner of the server's address and its self-signed certificate (#163).

    Whoever reads the saved address (settings `public_host` / `domain`) to write the self-signed pair, or
    changes the address and then writes the pair for it, holds this from the read to the end of the write:
    the settings save, IpWatch, first-time setup, restore, the TLS fallback, `serve` start-up and
    `vps2vpn init`. Otherwise one writer's certificate (or its rollback) lands after another writer's newer
    address, and the address and the certificate disagree. ensure_self_signed takes it itself.

    Re-entrant: a holder may call ensure_self_signed. The flock is taken once, by the outermost level (a
    second flock on a new descriptor in the same process would wait for itself forever).
    Lock order: this, then the database. Never take TLSContext.lock, cores' or web's _apply_lock while holding
    it, never hold it across a db.transaction() that is already open, and never across Let's Encrypt
    issuance (that writes the ACME files, not these, and talks to the network)."""
    global _address_depth, _address_fd
    with _address_rlock:
        if _address_depth == 0:
            _address_fd = _open_address_lock()
        _address_depth += 1
        try:
            yield
        finally:
            _address_depth -= 1
            if _address_depth == 0:
                fd, _address_fd = _address_fd, None
                if fd is not None:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    os.close(fd)


def saved_cert_host(s):
    """The name the self-signed certificate is made for, from these settings."""
    return s['domain'] or s['public_host'] or 'vps2vpn.local'


def ensure_self_signed_saved():
    """Make the self-signed certificate match the address saved right now; returns those settings."""
    from . import db
    with address_lock():
        s = db.settings()
        ensure_self_signed(saved_cert_host(s))
        return s


def ensure_self_signed(host):
    """Create (or recreate for a new host) a 10-year self-signed ECDSA certificate.

    The `.host` marker names the host the pair on disk is for, or is missing: it is removed before a new pair
    is published and written after, so a failure in between makes the next call build the pair again."""
    raw = (host or '').strip()
    if not raw or any(c in raw for c in '/\n\r,\x00'):
        raise ValueError('invalid host for self-signed certificate: %r' % (host,))
    h = _norm_host(raw)
    if not h or any(c in h for c in '/\n\r,\x00'):
        raise ValueError('invalid host for self-signed certificate: %r' % (host,))
    paths.ensure_dirs()
    marker = paths.SELF_CRT + '.host'
    with address_lock():
        # a lost or damaged key is not "already there": make a new pair
        if os.path.exists(paths.SELF_CRT) and os.path.exists(marker) and _pair_ok(paths.SELF_CRT, paths.SELF_KEY):
            try:
                with open(marker, encoding='utf-8') as f:
                    if f.read() == h:
                        return
            except OSError:
                pass
        subj = '/CN=' + h if len(h) <= 64 else '/O=vps2vpn'
        with tempfile.TemporaryDirectory() as d:
            key, crt = os.path.join(d, 'k'), os.path.join(d, 'c')
            _openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes',
                     '-keyout', key, '-out', crt, '-days', '3650', '-subj', subj,
                     '-addext', 'subjectAltName=' + _san(h))
            key_data, crt_data = _pem(key), _pem(crt)
        try:
            os.remove(marker)
        except FileNotFoundError:
            pass
        _publish_pair(paths.SELF_KEY, key_data, paths.SELF_CRT, crt_data)
        paths.write_atomic(marker, h, 0o644)


_valid_lock = threading.Lock()
_valid_cache = {}
_na_lock = threading.Lock()
_na_cache = {}
_fp_lock = threading.Lock()
_fp_cache = {}


def acme_valid(min_hours=24):
    """True when a Let's Encrypt certificate exists and is good for at least `min_hours`."""
    try:
        crt_st = os.stat(paths.ACME_CRT)
        key_st = os.stat(paths.ACME_KEY)
    except OSError:
        return False
    stamp = (paths.ACME_CRT, crt_st.st_dev, crt_st.st_ino, crt_st.st_mtime_ns, crt_st.st_size,
             paths.ACME_KEY, key_st.st_dev, key_st.st_ino, key_st.st_mtime_ns, key_st.st_size)
    cache_key = (stamp, min_hours, int(time.monotonic() // 60))
    with _valid_lock:
        cached = _valid_cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        out = _openssl('x509', '-in', paths.ACME_CRT, '-noout', '-checkend', str(min_hours * 3600))
        ok = b'will not expire' in out
    except RuntimeError:
        return False
    with _valid_lock:
        if len(_valid_cache) > 16:
            _valid_cache.clear()
        _valid_cache[cache_key] = ok
    return ok


def not_after(path):
    """The certificate's last valid day as 'YYYY-MM-DD' (UTC)."""
    try:
        st = os.stat(path)
        stamp = (path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    if stamp is not None:
        with _na_lock:
            cached = _na_cache.get(path)
            if cached is not None and cached[0] == stamp:
                return cached[1]
    out = _openssl('x509', '-in', path, '-noout', '-enddate').decode().strip()
    when = time.strptime(out.split('=', 1)[1].replace('  ', ' '), '%b %d %H:%M:%S %Y %Z')
    day = time.strftime('%Y-%m-%d', when)
    if stamp is not None:
        with _na_lock:
            if len(_na_cache) > 64:
                _na_cache.clear()
            _na_cache[path] = (stamp, day)
    return day


_names_lock = threading.Lock()
_names_cache = {}


def acme_names():
    """Names in the ACME certificate. The panel asks on every refresh, so the answer is kept until the
    file changes instead of starting openssl each time."""
    try:
        st = os.stat(paths.ACME_CRT)
    except OSError:
        return []                 # no certificate (openssl would only fail on the missing file)
    stamp = (paths.ACME_CRT, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)   # the path too: it can be repointed
    with _names_lock:
        if _names_cache.get('stamp') == stamp:
            return list(_names_cache['names'])
    try:
        out = _openssl('x509', '-in', paths.ACME_CRT, '-noout', '-ext', 'subjectAltName').decode()
        names = [_norm_host(n) for n in re.findall(r'(?:DNS:|IP Address:)([^,\s]+)', out)]
    except (RuntimeError, FileNotFoundError):
        return []                 # not cached: a half-written file is read again next time
    with _names_lock:
        _names_cache.clear()
        _names_cache.update(stamp=stamp, names=names)
    return list(names)


_trust_lock = threading.Lock()
_trust_cache = {}


def trusted(host):
    """Require a valid matching leaf, OS-trusted CA chain and matching private key."""
    h = _norm_host(host)
    if not h:
        return False
    try:
        # the whole identity of both files, as in acme_names(): a repointed path or a file replaced with the
        # same time stamp is a new certificate
        stamp = tuple((p, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
                      for p, st in ((p, os.stat(p)) for p in (paths.ACME_CRT, paths.ACME_KEY)))
    except OSError:
        return False
    cache_key = (h, stamp, int(time.monotonic() // 60))
    with _trust_lock:
        cached = _trust_cache.get(cache_key)
    if cached is not None:
        return cached
    valid = acme_valid(1) and h in acme_names()
    if valid:
        try:
            # SAN+expiry alone also accept self-signed and staging certificates.
            # Verify the leaf and attached intermediate chain against OS roots.
            _openssl('verify', '-purpose', 'sslserver', '-untrusted', paths.ACME_CRT, paths.ACME_CRT)
            # A trusted chain is unusable unless the server also owns its key.
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(paths.ACME_CRT, paths.ACME_KEY)
        except (OSError, RuntimeError, ValueError):
            valid = False
    with _trust_lock:
        if len(_trust_cache) > 16:
            _trust_cache.clear()
        _trust_cache[cache_key] = valid
    return valid


def current(host=None):
    """(cert, key) paths to use right now."""
    if host is None:
        from . import db
        s = db.settings()
        host = s['domain'] or s['public_host']
    if host and trusted(host):
        return paths.ACME_CRT, paths.ACME_KEY
    return paths.SELF_CRT, paths.SELF_KEY


def cert_pem_and_pin(cert_path):
    """(pem text, SHA-256 hex fingerprint) of the leaf certificate, stat-cached."""
    st = os.stat(cert_path)
    stamp = (cert_path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _fp_lock:
        cached = _fp_cache.get(cert_path)
        if cached is not None and cached[0] == stamp:
            return cached[2], cached[1]
    with open(cert_path, encoding='utf-8') as f:
        pem = f.read()
    m = _FIRST_CERT_RE.search(pem)
    leaf = m.group(0) if m else pem
    der = ssl.PEM_cert_to_DER_cert(leaf)
    fp = hashlib.sha256(der).hexdigest()
    with _fp_lock:
        if len(_fp_cache) > 64:
            _fp_cache.clear()
        _fp_cache[cert_path] = (stamp, fp, pem)
    return pem, fp


def fingerprint(cert_path):
    """SHA-256 of the leaf certificate (hex), what clients pin for a self-signed cert."""
    return cert_pem_and_pin(cert_path)[1]


# --- ACME -------------------------------------------------------------------------
class AcmeError(RuntimeError):
    pass


# Cloudflare WARP in proxy mode listens here unless its port was changed (`warp-cli proxy port`). Some hosts cannot
# reach Let's Encrypt directly (its API address is filtered on the way out) but can through WARP.
WARP_PROXY = 'http://127.0.0.1:40000'
DIRECT_PROBE = 20     # seconds to wait for Let's Encrypt directly before looking for another way out


def proxy_setting_error(v):
    """None if `v` is a valid acme_proxy value: 'auto', 'direct' or http://host:port."""
    v = (v or '').strip()
    if v in ('auto', 'direct'):
        return None
    m = re.fullmatch(r'http://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+):(\d{1,5})/?', v)
    if not m or not 0 < int(m.group(2)) < 65536:
        return 'certificate proxy must be auto, direct or http://host:port'
    return None


def _port_answers(url, timeout=3):
    host, _, port = url.split('://', 1)[1].rstrip('/').rpartition(':')
    try:
        with socket.create_connection((host.strip('[]'), int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def acme_route(directory, setting='auto', log=print):
    """How to reach the ACME server: (proxy or None, its directory). 'auto' tries directly first and, when that
    fails, a local WARP proxy if one answers. Raises OSError / AcmeError when no way works."""
    v = (setting or 'auto').strip() or 'auto'
    if v not in ('auto', 'direct'):
        return v, _Acme.fetch(directory, v)
    try:
        return None, _Acme.fetch(directory, None, timeout=DIRECT_PROBE if v == 'auto' else 30)
    except (OSError, ValueError) as e:
        if v == 'direct' or not _port_answers(WARP_PROXY):
            raise
        direct_error = e
    try:
        found = _Acme.fetch(directory, WARP_PROXY)
    except (OSError, ValueError) as e:
        raise AcmeError('cannot reach Let\'s Encrypt directly (%s) or through the local WARP proxy %s (%s)'
                        % (direct_error, WARP_PROXY, e)) from None
    log('ACME: Let\'s Encrypt is not reachable directly (%s); going through the local WARP proxy %s'
        % (direct_error, WARP_PROXY))
    return WARP_PROXY, found


class _Acme:
    def __init__(self, directory, account_key, proxy=None, found=None):
        self.key = account_key
        self.proxy = proxy
        self.dir = found if found is not None else self.fetch(directory, proxy)
        self.kid = None
        self._nonce = None
        mod = _openssl('rsa', '-in', account_key, '-noout', '-modulus').decode().strip().split('=', 1)[1]
        self.jwk = {'e': secure.b64url((65537).to_bytes(3, 'big')), 'kty': 'RSA',
                    'n': secure.b64url(bytes.fromhex(mod))}
        thumb = json.dumps(self.jwk, sort_keys=True, separators=(',', ':')).encode()
        self.thumbprint = secure.b64url(hashlib.sha256(thumb).digest())

    @staticmethod
    def fetch(url, proxy=None, timeout=30):
        with netio.urlopen(url, ACME_DEADLINE, timeout=timeout, proxy=proxy) as r:
            got = json.loads(r.read())
        if not isinstance(got, dict) or 'newOrder' not in got:
            raise ValueError('not an ACME directory')
        return got

    def _nonce_get(self):
        if self._nonce:
            n, self._nonce = self._nonce, None
            return n
        req = urllib.request.Request(self.dir['newNonce'], method='HEAD')
        with netio.urlopen(req, ACME_DEADLINE, timeout=30, proxy=self.proxy) as r:
            return r.headers['Replay-Nonce']

    def post(self, url, payload, tries=3):
        protected = {'alg': 'RS256', 'nonce': self._nonce_get(), 'url': url}
        if self.kid:
            protected['kid'] = self.kid
        else:
            protected['jwk'] = self.jwk
        p64 = secure.b64url(json.dumps(protected).encode())
        b64 = '' if payload is None else secure.b64url(json.dumps(payload).encode())
        sig = _openssl('dgst', '-sha256', '-sign', self.key, data=('%s.%s' % (p64, b64)).encode())
        body = json.dumps({'protected': p64, 'payload': b64, 'signature': secure.b64url(sig)}).encode()
        req = urllib.request.Request(url, data=body, headers={'Content-Type': 'application/jose+json',
                                                              'User-Agent': 'vps2vpn-acme'})
        try:
            with netio.urlopen(req, ACME_DEADLINE, timeout=60, proxy=self.proxy) as r:
                self._nonce = r.headers.get('Replay-Nonce')
                raw = r.read()
                return r, (json.loads(raw) if raw and 'json' in r.headers.get('Content-Type', '') else raw)
        except urllib.error.HTTPError as e:
            self._nonce = e.headers.get('Replay-Nonce')
            err = e.read().decode(errors='replace')
            if 'badNonce' in err and tries > 1:
                return self.post(url, payload, tries - 1)
            raise AcmeError('%s -> HTTP %d: %s' % (url, e.code, err[:400]))

    def poll(self, url, done=('valid',), timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            _, obj = self.post(url, None)
            if not isinstance(obj, dict):
                raise AcmeError('unexpected ACME response: %r' % (obj,))
            st = obj.get('status')
            if st in done:
                return obj
            if st in ('invalid', 'deactivated', 'expired', 'revoked'):
                raise AcmeError('validation %s: %s' % (st, json.dumps(obj)[:600]))
            time.sleep(2)
        raise AcmeError('timed out waiting for ' + url)


class _ChallengeServer:
    """Answers http-01 challenges on port 80 for the few seconds an order takes."""

    def __init__(self):
        self.tokens = {}
        tokens = self.tokens
        prefix = '/.well-known/acme-challenge/'

        class H(http.server.BaseHTTPRequestHandler):
            timeout = 10

            def do_GET(self):
                t = self.path[len(prefix):] if self.path.startswith(prefix) else ''
                if t and self.path == prefix + t and t in tokens:
                    body = tokens[t].encode()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/octet-stream')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)

            def log_message(self, *a):
                pass

        class S6(http.server.ThreadingHTTPServer):
            address_family = socket.AF_INET6
            daemon_threads = True

            def server_bind(self):
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                super().server_bind()

        class S4(http.server.ThreadingHTTPServer):
            address_family = socket.AF_INET
            daemon_threads = True

        try:
            self.httpd = S6(('::', 80), H)
        except OSError as e6:
            # Only fall back to IPv4 when IPv6 itself is unavailable. A busy port (EADDRINUSE) or a
            # permission problem must be reported, not hidden behind a second bind attempt.
            if e6.errno not in (errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL):
                raise AcmeError('port 80 is busy or blocked (%s); Let\'s Encrypt needs it for a few seconds' % e6)
            try:
                self.httpd = S4(('0.0.0.0', 80), H)
            except OSError as e:
                raise AcmeError('port 80 is busy or blocked (%s); Let\'s Encrypt needs it for a few seconds' % e)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


_issue_lock = threading.Lock()


def _ensure_acme_account():
    if os.path.exists(paths.ACME_ACCOUNT) and os.path.getsize(paths.ACME_ACCOUNT) > 0:
        try:
            _openssl('rsa', '-in', paths.ACME_ACCOUNT, '-noout', '-modulus')
            return
        except RuntimeError:
            pass
    pem = _openssl('genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048')
    paths.write_atomic(paths.ACME_ACCOUNT, pem.replace(b'\r', b''), 0o600)


def issue(host, email='', staging=False, log=print, proxy='auto'):
    """Get a Let's Encrypt certificate for a domain or an IP address. Raises AcmeError on failure.
    `proxy`: the acme_proxy setting: 'auto', 'direct' or http://host:port."""
    raw = (host or '').strip()
    if not raw or any(c in raw for c in '/\\\n\r,[]=\x00 \t'):
        # Bracketed IPv6 literals are valid input before normalization; reject brackets only if not an IP.
        if not (raw.startswith('[') and raw.endswith(']') and is_ip(raw)):
            raise AcmeError('invalid host for ACME certificate: %r' % (host,))
    h = _norm_host(raw)
    if not h or any(c in h for c in '/\\\n\r,[]=\x00 \t'):
        raise AcmeError('invalid host for ACME certificate: %r' % (host,))
    with _issue_lock:
        paths.ensure_dirs()
        _ensure_acme_account()
        directory = LE_STAGING if staging else LE_DIRECTORY
        via, found = acme_route(directory, proxy, log)
        ac = _Acme(directory, paths.ACME_ACCOUNT, via, found)
        reg = {'termsOfServiceAgreed': True}
        if email:
            reg['contact'] = ['mailto:' + email]
        r, _ = ac.post(ac.dir['newAccount'], reg)
        ac.kid = r.headers['Location']
        ident = {'type': 'ip' if is_ip(h) else 'dns', 'value': h}
        order_req = {'identifiers': [ident]}
        profiles = ac.dir.get('meta', {}).get('profiles', {})
        if ident['type'] == 'ip':
            if 'shortlived' not in profiles:
                raise AcmeError('this ACME server does not offer IP certificates')
            order_req['profile'] = 'shortlived'
        log('ACME: ordering a certificate for %s' % h)
        r, order = ac.post(ac.dir['newOrder'], order_req)
        order_url = r.headers['Location']
        srv = None
        try:
            for auth_url in order['authorizations']:
                _, auth = ac.post(auth_url, None)
                if not isinstance(auth, dict):
                    raise AcmeError('unexpected authorization response')
                if auth.get('status') == 'valid':
                    continue
                ch = next((c for c in auth.get('challenges', []) if c.get('type') == 'http-01'), None)
                if not ch:
                    raise AcmeError('no http-01 challenge offered')
                if srv is None:
                    srv = _ChallengeServer()
                srv.tokens[ch['token']] = ch['token'] + '.' + ac.thumbprint
                ac.post(ch['url'], {})
                ac.poll(auth_url)
        finally:
            if srv is not None:
                srv.close()
        with tempfile.TemporaryDirectory() as d:
            key = os.path.join(d, 'k')
            _openssl('genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256', '-out', key)
            cfg = os.path.join(d, 'c')
            with open(cfg, 'w') as f:
                f.write('[req]\ndistinguished_name=dn\nreq_extensions=ext\nprompt=no\n[dn]\nO=vps2vpn\n'
                        '[ext]\nsubjectAltName=%s\n' % _san(h))
            csr = _openssl('req', '-new', '-key', key, '-config', cfg, '-outform', 'DER')
            order = ac.poll(order_url, done=('ready', 'valid'))
            if order.get('status') == 'ready':
                _, order = ac.post(order['finalize'], {'csr': secure.b64url(csr)})
                order = ac.poll(order_url)
            _, chain = ac.post(order['certificate'], None)
            if isinstance(chain, bytes):
                chain = chain.decode()
            if '-----BEGIN CERTIFICATE-----' not in chain:
                raise AcmeError('unexpected certificate response')
            got = os.path.join(d, 'chain')
            with open(got, 'w') as f:
                f.write(chain.replace('\r', ''))
            if not _pair_ok(got, key):
                # an order that was already finished (by an earlier run) carries a certificate for another key
                raise AcmeError('the issued certificate does not match this key; run it again for a fresh order')
            key_dst = paths.ACME_KEY + '.staging' if staging else paths.ACME_KEY
            crt_dst = paths.ACME_CRT + '.staging' if staging else paths.ACME_CRT
            _publish_pair(key_dst, _pem(key), crt_dst, chain.replace('\r', ''))
            if not staging:
                with _trust_lock:
                    _trust_cache.clear()
                with _names_lock:
                    _names_cache.clear()
                with _valid_lock:
                    _valid_cache.clear()
                with _na_lock:
                    _na_cache.clear()
                with _fp_lock:
                    _fp_cache.clear()
        log('ACME: certificate installed for %s%s' % (h, ' (staging)' if staging else ''))
        return True


def renew_if_needed(s, log=print):
    """Called periodically. IP certificates live ~6 days (~3 days left); domain certs live 90 days (30 days left)."""
    host = s['domain'] or s['public_host']
    if s['cert_mode'] != 'auto' or not host:
        return None
    min_hours = 72 if is_ip(host) else 30 * 24
    if trusted(host) and acme_valid(min_hours):
        return None
    try:
        issue(host, s['acme_email'], log=log, proxy=s.get('acme_proxy') or 'auto')
        return 'ok'
    except (AcmeError, OSError, RuntimeError) as e:
        log('ACME failed: %s' % e)
        return str(e)
