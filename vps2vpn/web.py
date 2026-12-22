"""The web panel and subscription server.

One port serves both HTTPS and plain HTTP: the first byte of a connection tells them apart.
Plain HTTP only serves subscriptions and rule files (for clients that refuse a self-signed
certificate); the admin panel and the member centre always require HTTPS.

URL map (paths are secret random prefixes chosen at install time):
  /s/<token>                 subscription (apps) or the person's own page (browsers)
  /s/<token>/api/...         that page's API, authorised by the token in the path
  /rules/<set>.mrs|srs|list  routing rule sets for Clash / sing-box / Shadowrocket
  /<member_path>/            member centre: sign in with name + password, or register with an invite code
  /<panel_path>/             admin panel (and /api/node/sync for a main server, authorised by the node key)
"""
import gzip
import hashlib
import hmac
import html
import http.server
import io
import ipaddress
import json
import math
import mimetypes
import os
import re
import signal
import socket
import sqlite3
import ssl
import stat
import threading
import time
import urllib.error
import urllib.parse

from . import (VERSION, abuse, aicheck, certs, clock, cluster, cores, db, devices, doctor, feedback, jobs, members,
               monitor, nodestatus, notify, paths, prefs, qr, rules, secure, shaper, subscription, system, upgrade,
               upgradeall, joining, moving, cloudfw)

SETUP_TOKEN_FILE = paths.ETC + '/setup-token'
_fails = {}                    # rate-limit bucket -> [monotonic timestamps] of failed attempts
_fails_lock = threading.Lock()
_FAIL_CAP = 2000
FAIL_WINDOW = 600              # seconds a wrong guess stays counted
# Failure budgets per FAIL_WINDOW. One address (an IPv6 /64) gets 8. A free tunnel-broker /48 holds 65536 /64s,
# so the /48 around them gets 32 in all: without it one such prefix could make ~500k password or invite-code
# guesses (and as many PBKDF2 runs) every 10 minutes.
FAIL_PER_ADDRESS = 8
FAIL_PER_NET = 32
# Wrong passwords for one member name, from every address together: a botnet cannot spread its guesses at one
# account over thousands of addresses. Such a lock also stops the real member's password sign-in for up to 10
# minutes; that is accepted, because the member's own subscription link opens the same page without a password.
FAIL_PER_ACCOUNT = 30
# Wrong admin sign-ins from every address together. The panel path is secret, so this only matters once it has
# leaked and many addresses guess at once. Addresses the admin signed in from (kept in memory, ADMIN_KNOWN_MAX
# of them) are not held back by it, so the owner's usual browser still gets in during such an attack; from a new
# address the owner waits until the guessing stops for 10 minutes, or restarts the panel
# (`systemctl restart vps2vpn`), which empties these counters. `vps2vpn reset-password` runs in another process
# and does not reach them.
FAIL_ADMIN_ALL = 100
ADMIN_KNOWN_MAX = 32
_admin_known = {}              # rate key of an address the admin signed in from -> monotonic time of that sign-in
ADMIN_KNOWN_DAYS = 30
_totp_lock = threading.Lock()
_totp_last_step = {}           # secret -> last accepted 30s time-step (prevents replay)
_apply_lock = threading.Lock()
_apply_pending = False
_apply_force = False
_apply_running = False
_cert_lock = threading.Lock()
_SVG_CSP = "default-src 'none'; style-src 'none'; sandbox"
# Building a whole subscription (or hashing one for config_version) costs CPU and memory per request. These slots
# keep that work from taking every HTTP worker on a small VPS (#212): a request that finds none free is answered
# 503 + Retry-After at once, never queued, and never with an empty config an app would keep.
RENDER_SLOTS = max(2, min(8, 2 * (os.cpu_count() or 1)))
_render_slots = threading.BoundedSemaphore(RENDER_SLOTS)
_BUSY = {'Retry-After': '5', 'Cache-Control': 'no-store'}



def relabel_server_month(current, changes):
    """A new server reset day keeps this period's server traffic: the record is relabelled to the period the new
    day gives now, so it runs on until that day comes (like an account's, clock.label_after_change). Without
    this the next look saw an unknown label and started the month again from zero, and the 80% / 100% alerts
    of the provider's cap came late or never."""
    if 'server_reset_day' not in changes or changes['server_reset_day'] == current.get('server_reset_day'):
        return
    rec = current.get('server_month')
    if isinstance(rec, dict) and rec.get('period'):
        day = max(1, min(31, int(changes['server_reset_day'] or 1)))
        db.set_settings(server_month=dict(rec, period=jobs.period_of(time.time(), day)))


def online_all(s):
    """Who is online, with the joined servers' reports added: the same count the device limit uses (#351), so the
    member page does not show 1 device under a limit of 2 while the account is paused for 3."""
    online = cores.online_detail(s)
    try:
        elsewhere = cluster.online_elsewhere()
    except Exception:
        elsewhere = {}
    return jobs.online_everywhere(online, elsewhere) if elsewhere else online

class _BadRequest(ValueError):
    """Malformed HTTP request framing, JSON body, or query parameter (answered with 400)."""


class _BatchReplay(Exception):
    """Unwind the write transaction before sending a previous receipt."""


def _batch_receipt(conn, headers, endpoint, body):
    """Called inside the same transaction as the write. Older clients omit the key."""
    key = headers.get('X-V2V-Request')
    if key is None:
        return None
    if not devices.REQUEST_ID_RE.fullmatch(key):
        raise _BadRequest('invalid batch request id')
    fingerprint = hashlib.sha256(json.dumps([endpoint, body], sort_keys=True).encode()).hexdigest()
    now = int(time.time())
    conn.execute('DELETE FROM admin_receipts WHERE expires <= ?', (now,))
    row = conn.execute('SELECT fingerprint, result FROM admin_receipts WHERE request_id=?', (key,)).fetchone()
    if row:
        if row['fingerprint'] != fingerprint:
            raise _BadRequest('batch request id already used for a different operation')
        raise _BatchReplay(json.loads(row['result']))

    def record(result):
        conn.execute('INSERT INTO admin_receipts(request_id, fingerprint, result, expires) VALUES(?,?,?,?)',
                     (key, fingerprint, json.dumps(result), now + 3600))
    return record


class _SessionEnded(Exception):
    """The admin session this request was let in with ended while its body was arriving (answered with 401)."""


# Each read from a client waits at most REQUEST_IDLE seconds, but a client sending one byte every few seconds
# would pass every single read and keep a worker for ever (128 of them serve everybody). So the request line and
# headers, counted from their first byte, must arrive within HEADER_SECONDS and HEADER_MAX bytes, and a body within
# BODY_SECONDS plus the time its length takes at BODY_MIN_RATE (a 32 MB restore: about 35 minutes).
REQUEST_IDLE = 20
HEADER_SECONDS = 20
HEADER_MAX = 32 << 10
BODY_SECONDS = 30
BODY_MIN_RATE = 16 << 10          # bytes per second


class _HeadersTooLarge(ValueError):
    """The request line and headers went past HEADER_MAX bytes."""


class _DeadlineReader(io.RawIOBase):
    """The socket under a handler's rfile: every read is held to the deadline and byte budget of the part of the
    request being read. Works the same on a plain socket and an SSLSocket (both have recv_into)."""

    def __init__(self, sock):
        super().__init__()
        self.sock = sock
        self.deadline = None       # monotonic time the current part must be in by (None: only REQUEST_IDLE per read)
        self.budget = None         # bytes the current part may still read (None: no cap)
        self.waiting = False       # headers expected, first byte not seen yet: the deadline starts with it

    def readable(self):
        return True

    def head(self):
        """The next request's line and headers come now (an idle keep-alive connection waits REQUEST_IDLE)."""
        self.deadline, self.budget, self.waiting = None, HEADER_MAX, True

    def body(self, size):
        """A body of up to `size` bytes comes now."""
        self.deadline = time.monotonic() + BODY_SECONDS + size / BODY_MIN_RATE
        self.budget, self.waiting = None, False

    def done_reading(self):
        """Headers parsed: the handler works without a deadline until it reads a body."""
        self.deadline, self.budget, self.waiting = None, None, False

    def readinto(self, b):
        view = memoryview(b).cast('B')
        if self.budget is not None:
            if self.budget <= 0:
                raise _HeadersTooLarge('request headers too large')
            view = view[:self.budget]
        timeout = REQUEST_IDLE
        if self.deadline is not None:
            left = self.deadline - time.monotonic()
            if left <= 0:
                raise socket.timeout('request too slow')
            timeout = min(timeout, left)
        self.sock.settimeout(timeout)
        n = self.sock.recv_into(view)
        if n and self.waiting:
            self.waiting = False
            self.deadline = time.monotonic() + HEADER_SECONDS
        if self.budget is not None:
            self.budget -= n
        return n


def _net_key(ip):
    """The IPv6 /48 around a client (one site's prefix, e.g. a tunnel broker's), or None for IPv4 clients."""
    try:
        addr = ipaddress.ip_address(ip.split('%', 1)[0])
    except ValueError:
        return None
    if addr.version != 6 or addr.ipv4_mapped is not None:
        return None
    return str(ipaddress.ip_network((addr, 48), strict=False))


def _rate_key(ip):
    """Aggregate IPv6 clients to /64 so a single host cannot rotate IIDs to bypass rate limits."""
    try:
        addr = ipaddress.ip_address(ip.split('%', 1)[0])
        # A dual-stack listener brings IPv4 clients as ::ffff:a.b.c.d, which would all fall into one /64.
        if addr.version == 6 and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        if addr.version == 6:
            return str(ipaddress.ip_network((addr, 64), strict=False))
        return str(addr)
    except ValueError:
        return ip


def _totp_consume(secret, code):
    """Verify a TOTP code and reject replaying the same or an older 30 s time-step. Returns the code's
    time-step, or None. This memory only stops a replay racing within this process: api_login also checks
    and stores the step in the database (admin_totp_step), which a restart does not forget."""
    digits = ''.join(c for c in str(code or '') if c.isdigit())
    if not isinstance(secret, str) or not secret or len(digits) != 6:
        return False
    cur = int(time.time() // 30)
    matched = None
    try:
        for k in (-1, 0, 1):
            if hmac.compare_digest(secure.totp(secret, (cur + k) * 30), digits):
                matched = cur + k
                break
    except (ValueError, TypeError, AttributeError):
        return False
    if matched is None:
        return False
    with _totp_lock:
        if matched <= _totp_last_step.get(secret, -1):
            return None
        if len(_totp_last_step) > 64:
            _totp_last_step.clear()
        _totp_last_step[secret] = matched
    return matched


def _totp_step_used(s):
    """The last 2FA time-step a login used, as stored (0 when none or not a whole number)."""
    v = s.get('admin_totp_step')
    return v if type(v) is int and v > 0 else 0


def _norm_host(host):
    if hasattr(certs, '_norm_host'):
        return certs._norm_host(host)
    h = str(host or '').strip()
    if not h:
        return ''
    try:
        return str(ipaddress.ip_address(h.strip('[]')))
    except ValueError:
        return h.lower().rstrip('.')


def _is_private_ip(addr):
    if addr.version == 6:
        # An IPv4 address carried inside IPv6 (mapped, NAT64, 6to4, Teredo) is judged as that IPv4 address.
        # (NAT64's 64:ff9b::/96 is already reserved.)
        inner = addr.ipv4_mapped or addr.sixtofour or (addr.teredo[1] if addr.teredo else None)
        if inner is not None and _is_private_ip(inner):
            return True
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_multicast or addr.is_reserved or addr.is_unspecified)



def _is_private_host(host):
    h = (host or '').strip().strip('[]').lower()
    if not h or h == 'localhost' or h.endswith('.localhost') or h.endswith('.local'):
        return True
    try:
        return _is_private_ip(ipaddress.ip_address(h))
    except ValueError:
        pass
    if paths.LIVE:
        try:
            infos = socket.getaddrinfo(h, 443, type=socket.SOCK_STREAM)
        except OSError:
            return True      # fail closed: a name we cannot check is not shown to be public (#313)
        if not infos:
            return True
        for info in infos:
            try:
                if _is_private_ip(ipaddress.ip_address(info[4][0].split('%', 1)[0])):
                    return True
            except ValueError:
                continue
    return False


def _propagate_lifetime(uid, old_expire, new_expire=None, old_reset=None, new_reset=None, new_after=None):
    """Propagate expiry and reset_day recursively to accounts carved from this user's quota.
    Returns the ids changed."""
    updated = members.propagate_lifetime(uid, new_expire, new_reset, new_after)
    if updated and new_reset and not old_reset:
        if clock.reached(new_reset):
            month = clock.month()
            for cid in updated:
                child = db.user(cid)
                if child and not child['last_reset']:
                    db.update_user(cid, last_reset=month)
    return updated


def _csv_cell(v):
    """Neutralize spreadsheet formula prefixes in exported CSV cells."""
    if isinstance(v, (int, float)) and v >= 0:
        return v
    s = str(v)
    if s and (s[0] in ('=', '+', '-', '@', '\t', '\r') or s.lstrip()[:1] in ('=', '+', '-', '@')):
        return "'" + s
    return s


_SETUP_LOCK = threading.Lock()   # first-time setup runs once: see api_setup


def setup_token():
    try:
        with open(SETUP_TOKEN_FILE, encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return ''


def upgrade_view(s):
    """This server's version and upgrades, plus the "upgrade every server" run and how many joined servers are
    behind (upgradeall.py)."""
    out = upgrade.status(s)
    out['all'] = upgradeall.status(s)
    return out


def ai_view(res):
    """The last AI check, for the member page and the app: {'summary': 'Claude ✓ ...', 'sites': {'claude': 'ok'}}."""
    if not res or not res.get('sites'):
        return None
    return {'summary': aicheck.summary(res), 'place': aicheck.place_name(res), 'at': res.get('at', 0),
            'sites': {k: res['sites'][k]['status'] for k in aicheck.SITES if k in res['sites']}}


CLIENT_FILE = re.compile(r'vps2vpn-v?(\d+(?:\.\d+){0,3})-([a-z0-9]+)[a-z0-9._-]*\.(exe|msi|apk|dmg|zip|AppImage|deb)')
# Matches client lib/common/release_asset.dart's current releaseAssetName().
# The legacy numeric-first naming above remains valid for older installers.
CLIENT_FILE_RELEASE = re.compile(
    r'vps2vpn-(dev|rs)-(\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?)-'
    r'(windows|macos|linux|android)-(amd64|arm64|armv7|universal)'
    r'(?:-(setup|portable))?\.(exe|msi|apk|dmg|zip|AppImage|deb)')


def _ver(v):
    core, _, prerelease = v.partition('-')
    numbers = tuple(int(x) for x in core.split('.'))
    # SemVer: a normal release outranks a prerelease of the same core.
    # Compare numeric prerelease identifiers numerically (rs.10 > rs.2).
    pre = tuple((0, int(p)) if p.isdigit() else (1, p) for p in prerelease.split('.')) if prerelease else ()
    return (numbers + (0,) * (4 - len(numbers)), int(not bool(prerelease)), pre)


def _client_asset(name):
    """(version, platform, preference) for a legacy or current client artifact."""
    modern = CLIENT_FILE_RELEASE.fullmatch(name)
    if modern:
        line, version, platform, arch, form, ext = modern.groups()
        # The updater consumes one download per OS. Prefer common builds
        # and a Windows installer when several architectures/forms coexist.
        ranks = {
            'windows': ('amd64', 'arm64', 'universal', 'armv7'),
            'android': ('arm64', 'armv7', 'amd64', 'universal'),
            'macos': ('universal', 'arm64', 'amd64', 'armv7'),
            'linux': ('amd64', 'arm64', 'universal', 'armv7'),
        }
        arch_score = 4 - ranks[platform].index(arch)
        return version, platform, (2, arch_score, int(form == 'setup'), int(line == 'rs'), name)
    legacy = CLIENT_FILE.fullmatch(name)
    if legacy:
        return legacy.group(1), legacy.group(2), (1, 0, 0, 0, name)
    return None


_client_files_lock = threading.Lock()
_client_files_cache = {}


def _copy_client_files(v):
    if v is None:
        return None
    return {'version': v['version'], 'files': dict(v['files']),
            'versions': dict(v['versions']), 'unsigned': list(v['unsigned']),
            'android_apks': dict(v['android_apks'])}


def client_files():
    """Newest available installer per OS, including platforms absent from a newer release."""
    try:
        with os.scandir(paths.CLIENT) as it:
            regular = frozenset(e.name for e in it if e.is_file())
    except OSError:
        return None
    stamp = (paths.CLIENT, regular)
    with _client_files_lock:
        cached = _client_files_cache.get('entry')
        if cached is not None and cached[0] == stamp:
            return _copy_client_files(cached[1])
    best, apks = {}, {}
    for name in regular:
        asset = _client_asset(name)
        if not asset:
            continue
        version, platform, preference = asset
        # A browser cannot tell which Android ABIs the device supports. Keep same-release
        # alternatives for the member page without changing the updater's preferred file.
        if platform == 'android':
            match = re.search(r'-android-(arm64|armv7|amd64|universal)\.apk$', name)
            if match:
                key = (version, match.group(1))
                if key not in apks or preference > apks[key][0]:
                    apks[key] = (preference, name)
        current = best.get(platform)
        if current is None or (_ver(version), preference) > (_ver(current[0]), current[1]):
            best[platform] = (version, preference, name)
    if not best:
        out = None
    else:
        versions = {platform: entry[0] for platform, entry in best.items()}
        v = max(versions.values(), key=_ver)
        files = {platform: entry[2] for platform, entry in best.items()}
        choices = {arch: entry[1] for (version, arch), entry in apks.items() if version == versions.get('android')}
        # The app refuses an installer without its signature (<installer>.sig from the same GitHub release).
        offered = set(files.values()) | set(choices.values())
        unsigned = sorted(n for n in offered if (n + '.sig') not in regular)
        out = {'version': v, 'files': files, 'versions': versions, 'unsigned': unsigned, 'android_apks': choices}
    with _client_files_lock:
        _client_files_cache['entry'] = (stamp, out)
    return _copy_client_files(out)


def client_info(s, link):
    """What the app shows as "new version": {'version', 'url', 'notes', 'files'} or None.
    `link` is the member's /s/<token> URL; installers in paths.CLIENT are downloaded through it."""
    found = client_files()
    files = {k: '%s/download/%s' % (link, n) for k, n in (found or {}).get('files', {}).items()}
    versions = dict((found or {}).get('versions', {}))
    held = (found or {}).get('version', '')
    manual = (s['client_version'] or '').strip().lstrip('vV')
    version, link_ok = held or manual, True
    if manual and held and manual != held:
        try:
            newer = _ver(manual) > _ver(held)
        except ValueError:          # not a version number: the files here decide
            newer = False
        if newer:
            # Newer than the installers here: those would be refused as "not newer", so only the link is offered.
            version, files, versions = manual, {}, {}
        else:
            # A version typed in long ago must not hide the newer release synced since, nor its link.
            link_ok = False
    url = (s['client_url'] if link_ok else '') or files.get('windows') or next(iter(files.values()), '')
    if not version or not url:
        return None
    info = {'version': version, 'url': url, 'notes': s['client_notes'], 'files': files, 'versions': versions}
    if 'android' in files and found.get('android_apks'):
        info['android_apks'] = {arch: '%s/download/%s' % (link, name) for arch, name in found['android_apks'].items()}
    return info


_apply_retry = [0]          # seconds until the next retry after a failed apply (0 = last apply worked)


def apply_async(force=False):
    """Restarting cores can take a second; coalesce bursts and never block the HTTP response on it."""
    global _apply_pending, _apply_force, _apply_running
    start = False
    with _apply_lock:
        _apply_pending = True
        _apply_force = _apply_force or bool(force)
        if not _apply_running:
            _apply_running = True
            start = True
    if start:
        def go():
            global _apply_pending, _apply_force, _apply_running
            while True:
                with _apply_lock:
                    if not _apply_pending:
                        _apply_running = False
                        return
                    f = _apply_force
                    _apply_pending = False
                    _apply_force = False
                try:
                    cores.apply(force=f)
                    jobs.log('configs applied')
                    _apply_retry[0] = 0
                except Exception as e:
                    # The database already says who may connect; until a core has loaded that, a disabled
                    # account could still get in. Try again with backoff (1, 2, 4 … 15 min) instead of waiting
                    # for the next unrelated change.
                    _apply_retry[0] = min(_apply_retry[0] * 2 or 60, 900)
                    jobs.log('apply failed, retrying in %d s: %s' % (_apply_retry[0], e))
                    t = threading.Timer(_apply_retry[0], apply_async, kwargs={'force': f})
                    t.daemon = True
                    t.start()
        threading.Thread(target=go, daemon=True, name='apply').start()
    cluster.sync_soon()          # joined servers learn about user changes within seconds


class TLSContext:
    """Reloads the certificate when the files change (Let's Encrypt IP certs renew every few days)."""

    def __init__(self):
        self.ctx, self.key, self.checked = None, None, 0.0
        self.lock = threading.Lock()

    def get(self):
        with self.lock:
            now = time.monotonic()
            if self.ctx is not None and now - self.checked < 5.0:
                return self.ctx
            s = db.settings()
            host = s['domain'] or s['public_host']
            crt, key = certs.current(host)
            try:
                sc, sk = os.stat(crt), os.stat(key)
            except OSError:
                # lock order: this lock, then certs.address_lock (whose holders never take this one)
                s = certs.ensure_self_signed_saved()
                host = s['domain'] or s['public_host']
                crt, key = certs.current(host)
                sc, sk = os.stat(crt), os.stat(key)
            stamp = (crt, key, sc.st_ino, sc.st_mtime_ns, sc.st_size,
                     sk.st_ino, sk.st_mtime_ns, sk.st_size)
            if stamp != self.key:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                try:
                    ctx.load_cert_chain(crt, key)
                except (ssl.SSLError, OSError):
                    if self.ctx is not None:
                        return self.ctx
                    raise
                ctx.set_alpn_protocols(['http/1.1'])
                self.ctx, self.key = ctx, stamp
            self.checked = now
            return self.ctx


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    PER_CLIENT = 16          # open connections one address (an IPv6 /64) may hold at once
    PER_NET = 48             # ...and all /64s of one IPv6 /48 together (a /48 has 65536 of them)

    def __init__(self, addr, handler, tls):
        self.tls = tls
        self._sem = threading.BoundedSemaphore(128)
        # Without a per-address share, one client opening 128 idle connections (each may wait 20 s for its
        # request) takes every worker and locks everyone else out of the panel and the subscriptions.
        self._per_client = {}
        self._per_client_lock = threading.Lock()
        if ':' in addr[0]:
            self.address_family = socket.AF_INET6
        super().__init__(addr, handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            try:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except OSError:
                pass
        super().server_bind()

    def _client_slot(self, client_address, take):
        host = client_address[0] if client_address else ''
        try:
            ip = ipaddress.ip_address(host.split('%', 1)[0])
            loopback = ip.is_loopback or (ip.version == 6 and ip.ipv4_mapped is not None and ip.ipv4_mapped.is_loopback)
        except ValueError:
            loopback = False
        if loopback:
            # A reverse proxy on this machine (Caddy, nginx) brings every visitor from 127.0.0.1; a per-address
            # share would then cap the whole panel at PER_CLIENT. The global 128 still applies.
            return True
        shares = [(_rate_key(host), self.PER_CLIENT)]
        net = _net_key(host)
        if net:
            shares.append(('net:' + net, self.PER_NET))
        with self._per_client_lock:
            if take:
                if any(self._per_client.get(k, 0) >= cap for k, cap in shares):
                    return False
                for k, _ in shares:
                    self._per_client[k] = self._per_client.get(k, 0) + 1
            else:
                for k, _ in shares:
                    n = self._per_client.get(k, 0)
                    if n <= 1:
                        self._per_client.pop(k, None)
                    else:
                        self._per_client[k] = n - 1
        return True

    def process_request(self, request, client_address):
        if not self._client_slot(client_address, True):
            self.shutdown_request(request)
            return
        if not self._sem.acquire(blocking=False):
            self._client_slot(client_address, False)
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._sem.release()
            self._client_slot(client_address, False)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._sem.release()
            self._client_slot(client_address, False)

    def finish_request(self, request, client_address):
        request.settimeout(REQUEST_IDLE)
        try:
            first = request.recv(1, socket.MSG_PEEK)
        except OSError:
            return
        if not first:
            return
        is_tls = first == b'\x16'
        if is_tls:
            try:
                request = self.tls.get().wrap_socket(request, server_side=True)
            except (ssl.SSLError, OSError):
                return
        h = self.RequestHandlerClass.__new__(self.RequestHandlerClass)
        h.is_tls = is_tls
        try:
            h.__init__(request, client_address, self)
        finally:
            if is_tls:
                try:
                    request.close()
                except OSError:
                    pass

    def handle_error(self, request, client_address):
        pass          # scanners hammer every public port; don't fill the journal


def fmt_bytes(n):
    n = float(n or 0)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return ('%.0f %s' if unit in ('B', 'KB') else '%.2f %s') % (n, unit)
        n /= 1024


_COMPRESSIBLE_TYPES = frozenset((
    'text/plain', 'text/html', 'text/css', 'text/javascript',
    'application/json', 'application/javascript', 'application/yaml', 'image/svg+xml',
))


def _accepts_gzip(header_val):
    if not header_val:
        return False
    for part in header_val.split(','):
        items = [p.strip().lower() for p in part.split(';')]
        if items[0] != 'gzip':
            continue
        for param in items[1:]:
            m = re.fullmatch(r'q\s*=\s*(.*)', param)
            if m:
                try:
                    return float(m.group(1)) > 0
                except ValueError:
                    return False
        return True
    return False


_static_lock = threading.Lock()
_static_cache = {}
_STATIC_CACHE_MAX = 64


def _etag_matches(header_val, etag):
    if not header_val or not etag:
        return False
    for raw in header_val.split(','):
        tok = raw.strip()
        if tok == '*':
            return True
        if tok.startswith('W/'):
            tok = tok[2:].strip()
        if tok == etag:
            return True
    return False


def _load_static(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    stamp = (path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _static_lock:
        cached = _static_cache.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1]
    try:
        with open(path, 'rb') as fh:
            raw = fh.read()
    except OSError:
        return None
    ctype = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    base_ctype = ctype.split(';', 1)[0].strip().lower()
    if ctype.startswith('text/') or ctype.endswith('javascript'):
        ctype += '; charset=utf-8'
    etag = '"%s"' % hashlib.sha256(raw).hexdigest()[:16]
    gz = None
    if len(raw) >= 1024 and (base_ctype.startswith('text/') or base_ctype in _COMPRESSIBLE_TYPES):
        comp = gzip.compress(raw, compresslevel=9)
        if len(comp) < len(raw):
            gz = comp
    entry = (raw, gz, etag, ctype)
    with _static_lock:
        if len(_static_cache) >= _STATIC_CACHE_MAX:
            _static_cache.clear()
        _static_cache[path] = (stamp, entry)
    return entry


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'nginx'
    sys_version = ''
    protocol_version = 'HTTP/1.1'
    disable_nagle_algorithm = True
    is_tls = False

    def log_message(self, *a):
        pass

    def setup(self):
        super().setup()
        old, self._reader = self.rfile, _DeadlineReader(self.connection)
        self.rfile = io.BufferedReader(self._reader)
        old.close()                      # only lets go of the socket's file reference, the socket stays open

    def handle_one_request(self):
        self._reader.head()
        try:
            super().handle_one_request()
        except _HeadersTooLarge:
            self.close_connection = True
            try:
                self.wfile.write(b'HTTP/1.1 431 Request Header Fields Too Large\r\nContent-Length: 0\r\n'
                                 b'Connection: close\r\n\r\n')
            except OSError:
                pass

    def parse_request(self):
        ok = super().parse_request()
        if ok:
            self._reader.done_reading()
        return ok

    # --- helpers ----------------------------------------------------------------
    def send(self, code, body=b'', ctype='text/plain; charset=utf-8', headers=None):
        if isinstance(body, str):
            body = body.encode()
        if getattr(self, '_raw', b'') is None:
            # Read what the client sent even if the endpoint did not need it: replying with unread request
            # data still in the socket makes the kernel reset the connection, and the reply is lost on real
            # networks (seen with "check now" buttons that POST an empty JSON body). Only a small body,
            # though: endpoints that take a large one read it themselves, and buffering megabytes for any
            # request (a subscription URL is public) would let a few clients use up the memory. A larger
            # or chunked one closes the connection instead.
            te_vals = self.headers.get_all('Transfer-Encoding') or []
            cl_vals = self.headers.get_all('Content-Length') or []
            if (not te_vals and len(cl_vals) == 1
                    and re.fullmatch(r'\d{1,6}', cl_vals[0].strip())
                    and int(cl_vals[0].strip()) <= 65536):
                try:
                    self._read_body(65536)
                except (_BadRequest, ValueError, OSError):
                    self.close_connection = True
            elif te_vals or cl_vals:
                self.close_connection = True
        base_ctype = ctype.split(';', 1)[0].strip().lower()
        out_headers = dict(headers or {})
        has_ce = any(k.lower() == 'content-encoding' for k in out_headers)
        compressible = (code != 304 and len(body) >= 1024 and not has_ce and
                        (base_ctype.startswith('text/') or base_ctype in _COMPRESSIBLE_TYPES))
        if compressible:
            existing_vary = next((v for k, v in out_headers.items() if k.lower() == 'vary'), '')
            tokens = [t.strip() for t in existing_vary.split(',') if t.strip()]
            if not any(t.lower() == 'accept-encoding' for t in tokens):
                tokens.append('Accept-Encoding')
            for k in list(out_headers):
                if k.lower() == 'vary':
                    del out_headers[k]
            out_headers['Vary'] = ', '.join(tokens)
            hdrs = getattr(self, 'headers', None)
            req_ae = ', '.join(hdrs.get_all('Accept-Encoding') or ()) if hdrs else ''
            if _accepts_gzip(req_ae):
                gz = gzip.compress(body, compresslevel=5)
                if len(gz) < len(body):
                    body = gz
                    out_headers['Content-Encoding'] = 'gzip'
        self.send_response(code)
        if code != 304:
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
        if self.close_connection and not any(k.lower() == 'connection' for k in out_headers):
            self.send_header('Connection', 'close')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        # No Strict-Transport-Security: if the certificate ever lapses (a failed renewal, a removed domain) the
        # panel falls back to a self-signed one, and HSTS would leave the admin no way to click through.
        for k, v in out_headers.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD' and code != 304:
            self.wfile.write(body)

    def json(self, obj, code=200, headers=None):
        self.send(code, json.dumps(obj, ensure_ascii=False), 'application/json; charset=utf-8',
                  dict({'Cache-Control': 'no-store'}, **(headers or {})))

    def not_found(self):
        self.send(404, '<html><head><title>404 Not Found</title></head><body><center><h1>404 Not Found</h1>'
                       '</center><hr><center>nginx</center></body></html>', 'text/html')

    def _read_body(self, limit):
        if getattr(self, '_raw', b'') is not None:
            return                       # already read (or nothing to read)
        te_vals = self.headers.get_all('Transfer-Encoding') or []
        cl_vals = self.headers.get_all('Content-Length') or []
        if te_vals and cl_vals:
            self._raw = b''
            self.close_connection = True
            raise _BadRequest('conflicting length headers')
        if te_vals:
            te = ','.join(te_vals).strip().lower()
            if te != 'chunked':
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('unsupported transfer-encoding')
            self._reader.body(limit)
            self._raw = self._read_chunked(limit)    # some HTTP libraries (Dart, Go) send bodies this way
            return
        if len(cl_vals) > 1:
            self._raw = b''
            self.close_connection = True
            raise _BadRequest('duplicate content-length')
        if cl_vals:
            raw_len = cl_vals[0].strip()
            if not re.fullmatch(r'\d{1,12}', raw_len):
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('bad Content-Length')
            n = int(raw_len)
        else:
            n = 0
        if n > limit:
            self._raw = b''
            self.close_connection = True
            raise _BadRequest('request too large')
        self._reader.body(n)
        data = self.rfile.read(n) if n > 0 else b''
        if len(data) != n:
            self._raw = b''
            self.close_connection = True
            raise _BadRequest('incomplete request body')
        self._raw = data

    def _read_chunked(self, limit):
        out = bytearray()
        while True:
            line = self.rfile.readline(64)
            if not line or not line.endswith(b'\n'):
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('incomplete chunked body')
            raw_size = line.split(b';', 1)[0].strip()
            if not re.fullmatch(rb'[0-9a-fA-F]{1,8}', raw_size):
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('bad chunked body')
            size = int(raw_size, 16)
            if size == 0:
                for _ in range(33):
                    tr = self.rfile.readline(1024)
                    if tr in (b'\r\n', b'\n'):
                        return bytes(out)
                    if not tr or not tr.endswith(b'\n'):
                        self._raw = b''
                        self.close_connection = True
                        raise _BadRequest('bad chunked body')
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('too many trailers')
            if len(out) + size > limit:
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('request too large')
            chunk = self.rfile.read(size)
            if len(chunk) != size:
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('incomplete chunked body')
            out += chunk
            crlf = self.rfile.readline(4)       # CRLF after each chunk
            if crlf not in (b'\r\n', b'\n'):
                self._raw = b''
                self.close_connection = True
                raise _BadRequest('bad chunked body')

    def body_json(self, limit=4 << 20):
        self._read_body(limit)
        # The admin session was checked when the headers came in; a body may take minutes (a 32 MB restore at
        # the slowest allowed rate). If the session was ended meanwhile (sign out elsewhere, sign-in change,
        # restore), the request must not go on to write with it (#289). Checked here, before the handler
        # acts, not inside its transaction: sign-out, sign-in change and restore end the session themselves.
        cookie = getattr(self, '_admin_cookie', None)
        if cookie is not None and not db.session_ok(cookie):
            raise _SessionEnded()
        try:
            # strict: duplicate keys, NaN, overflowing numbers, very deep nesting and lone surrogates are refused
            # here instead of becoming a 500 (RecursionError) or a value two readers disagree on
            obj = secure.loads_json(self._raw or b'{}')
        except secure.BadJson as e:
            raise _BadRequest('invalid unicode' if e.kind == 'unicode' else 'invalid json')
        if not isinstance(obj, dict):
            raise _BadRequest('json object required')
        return obj

    def client_ip(self):
        ip = self.client_address[0]
        return ip[7:] if ip.startswith('::ffff:') else ip

    def _local_host(self):
        try:
            ip = self.connection.getsockname()[0]
            if ip.startswith('::ffff:'):
                ip = ip[7:]
            if ip and ip not in ('0.0.0.0', '::'):
                return ip
        except (AttributeError, OSError, IndexError):
            pass
        return '127.0.0.1'

    def cookie(self, name):
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == name:
                return v
        return ''

    def base_url(self, s):
        host = s['domain'] or s['public_host'] or self._local_host()
        scheme = 'https' if certs.trusted(host) else 'http'
        h = '[%s]' % host if ':' in host and not host.startswith('[') else host
        return '%s://%s:%d' % (scheme, h, s['panel_port'])

    def _https_location(self, s):
        """Safe HTTPS redirect URL using configured host or local socket address (never Host header)."""
        host = s['domain'] or s['public_host'] or self._local_host()
        h = '[%s]' % host if ':' in host and not host.startswith('[') else host
        url = urllib.parse.urlsplit(self.path)
        safe_path = '/' + url.path.lstrip('/')
        if url.query:
            safe_path += '?' + url.query
        safe_path = safe_path.replace('\r', '').replace('\n', '')
        return 'https://%s:%d%s' % (h, s['panel_port'], safe_path)

    # --- routing ----------------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def route(self, method):
        self._raw = None                 # request body not read yet (one handler serves a keep-alive connection)
        self._s = None
        self._rl_slot = None             # sign-in attempt reserved by rate_limited()
        self._admin_cookie = None        # set once panel() let the request in with an admin session
        try:
            return self._route(method)
        finally:
            self._release_attempt()

    def _route(self, method):
        try:
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            self.query = dict(urllib.parse.parse_qsl(url.query))
            s = db.settings()
            self._s = s
            if method == 'GET' and (re.match(r'/(?:s|sub|import)/[A-Za-z0-9_-]{16,64}', path) or (
                    s['member_path'] and (path == '/' + s['member_path'] or path.startswith('/' + s['member_path'] + '/')))):
                loc = moving.redirect(s, path, url.query, self.secure_ok())
                if loc:              # moved to a new main server without a domain: the apps follow this
                    return self.send(302, '', headers={'Location': loc, 'Cache-Control': 'no-store'})
            m = re.fullmatch(r'/s/([A-Za-z0-9_-]{16,64})(?:/(qr\.svg))?', path)
            if m and method == 'GET':
                return self.subscription(s, m.group(1), m.group(2))
            # Links of the old panel accounts were moved from (tools/legend_import.py keeps their tokens).
            m = re.fullmatch(r'/(sub|import)/([A-Za-z0-9_-]{16,64})(\.ipv4\.yaml|\.yaml|\.conf|\.html)', path)
            if m and method == 'GET' and (m.group(1) == 'sub' or m.group(3) == '.html'):
                return self.legacy_subscription(s, m.group(2), m.group(3))
            m = re.fullmatch(r'/s/([A-Za-z0-9_-]{16,64})(/.*)', path)
            if m:
                u = db.user_by_token(m.group(1))
                # The app may hold a plain-http subscription link; tell it to use https instead of a bare 404
                # (which it would read as "link changed"). Only for a valid token: probes keep seeing nginx's 404.
                if (u and s['setup_done']
                        and (m.group(2) in ('/api/me', '/api/report') or m.group(2).startswith('/download/'))
                        and not self.secure_ok()):
                    return self.json({'service': 'vps2vpn', 'error': 'https_required'}, 426, {'Upgrade': 'TLS/1.2'})
                if (not u and method == 'POST' and m.group(2) == '/api/devices/kick-others' and s['setup_done']
                        and self.secure_ok() and self.headers.get('X-V2V') == '1' and devices.on(s)):
                    return self.kick_retry(s, m.group(1))       # the answer to a kick got lost: same new link
                if not u or not s['setup_done'] or not self.secure_ok():
                    return self.not_found()
                return self.member_area(method, m.group(2), s, u, '/s/%s/' % m.group(1))
            m = re.fullmatch(r'/rules/(custom-(?:block|direct|proxy)(?:-ip)?)-([0-9a-f]{16})\.(txt|json|list)', path)
            if m and method == 'GET':
                found = rules.custom_file(s, m.group(1), m.group(2), m.group(3))
                if not found:
                    return self.not_found()
                # no-cache: the address changes with the list, but a restored backup can bring an old one back
                return self.send(200, found[1], found[0], {'Cache-Control': 'no-cache'})
            m = re.fullmatch(r'/rules/([a-z0-9-]{2,32})\.(mrs|srs|list)', path)
            if m and method == 'GET':
                return self.rule_file(m.group(1), m.group(2))
            mp = '/' + s['member_path']
            if s['member_path'] and s['member_enabled'] and s['setup_done'] and (path == mp or path.startswith(mp + '/')):
                if not self.secure_ok():
                    loc = self._https_location(s)
                    return self.send(301, '', headers={'Location': loc}) if loc else self.not_found()
                if path == mp:
                    return self.send(301, '', headers={'Location': mp + '/'})
                uid = db.member_session(self.cookie('v2vm'))
                return self.member_area(method, path[len(mp):], s, db.user(uid) if uid else None, mp + '/')
            pp = '/' + s['panel_path']
            if s['panel_path'] and (path == pp or path.startswith(pp + '/')):
                if not self.secure_ok():
                    loc = self._https_location(s)
                    return self.send(301, '', headers={'Location': loc}) if loc else self.not_found()
                if path == pp and method in ('GET', 'HEAD'):
                    # The page's relative links (api/..., assets) only resolve under the trailing slash.
                    url = urllib.parse.urlsplit(self.path)
                    return self.send(301, '', headers={'Location': pp + '/' + ('?' + url.query if url.query else '')})
                return self.panel(method, path[len(pp):] or '/', s)
            return self.not_found()
        except _BatchReplay as replay:
            return self.json(replay.args[0])
        except members.StaleAuthorization:
            return self.json({'error': 'account credentials changed; retry'}, 409)
        except _SessionEnded:
            return self.json({'error': 'login required'}, 401)
        except _BadRequest as e:
            try:
                self.json({'error': str(e)[:120]}, 400)
            except OSError:
                pass
        except (ConnectionError, socket.timeout, ssl.SSLError):
            self.close_connection = True
            return
        except Exception as e:   # never leak a traceback to the network
            import traceback
            self.close_connection = True     # part of a reply may be out already: no second one on this connection
            jobs.log('http error %s %s: %r %s' % (method, self._log_path(), e,
                                                 traceback.format_exc(limit=-2).replace(chr(10), ' | ')[-300:]))
            try:
                self.json({'error': 'internal error'}, 500)
            except OSError:
                pass

    def _log_path(self):
        """The request path for the journal, without the secrets it carries: a subscription token is the
        account's credentials, and the panel and member-centre paths are meant to stay unguessable."""
        path = self.path.split('?')[0]
        path = re.sub(r'^/s/[^/]*', '/s/<token>', path)
        path = re.sub(r'^/(sub|import)/[^/]*?(\.ipv4\.yaml|\.yaml|\.conf|\.html)?$', r'/\1/<token>\2', path)
        s = self._s or {}
        for key, label in (('panel_path', '/<panel>'), ('member_path', '/<member>')):
            prefix = '/' + str(s.get(key) or '')
            if len(prefix) > 1 and (path == prefix or path.startswith(prefix + '/')):
                path = label + path[len(prefix):]
                break
        return path[-60:]

    def secure_ok(self):
        """HTTPS, or plain HTTP from this machine in development mode."""
        return self.is_tls or (paths.DEV and self.client_ip() in ('127.0.0.1', '::1'))

    # --- public: subscriptions ------------------------------------------------------
    def legacy_subscription(self, s, token, ext):
        """The old panel's addresses: .yaml (Clash), .ipv4.yaml (Clash, IPv4 entries only), .conf (Shadowrocket)
        and .html (its import page, now the account's own page). Like the old panel, a switched-off account gets
        403 for the .conf and .html links; the Clash ones still carry the usage header with no proxies in them."""
        u = db.user_by_token(token)
        if not u or not s['setup_done']:
            return self.not_found()
        if self.base_url(s).startswith('https://') and not self.is_tls:
            # as subscription(): with a trusted certificate the old http:// link moves to HTTPS first. The 302
            # to /s/<token> below would otherwise send the token over plain HTTP a second time.
            return self.send(308, '', headers={'Location': self._https_location(s), 'Cache-Control': 'no-store'})
        if ext in ('.conf', '.html') and not u['enabled']:
            return self.send(403, 'account disabled / 账号已停用', 'text/plain; charset=utf-8', {'Cache-Control': 'no-store'})
        if ext == '.html':
            return self.send(302, '', headers={'Location': '/s/%s' % token, 'Cache-Control': 'no-store'})
        fmt = 'shadowrocket' if ext == '.conf' else 'clash'
        return self.subscription(dict(s, ipv4_only=ext == '.ipv4.yaml'), token, None, fmt)

    def subscription(self, s, token, qr_svg, force_fmt=None):
        u = db.user_by_token(token)
        if not u or not s['setup_done']:
            return self.not_found()
        base = self.base_url(s)
        if base.startswith('https://') and not self.is_tls:
            # A trusted certificate exists, so every app can use HTTPS: never send the account's proxy
            # credentials in clear text. Old http:// links keep working through the redirect (apps follow it).
            # Only a self-signed panel still serves plain HTTP, which most apps need there.
            return self.send(308, '', headers={'Location': self._https_location(s), 'Cache-Control': 'no-store'})
        sub_url = '%s/s/%s' % (base, token)
        if qr_svg:
            target = self.query.get('t', 'sub')
            text = sub_url
            if target == 'links':
                nodes = subscription.nodes(subscription.with_prefs(s, u), u) if u['enabled'] else []
                text = subscription.share_link(nodes[0]) if nodes else sub_url
            try:          # a cut-off link would scan "fine" and then not work: refuse instead
                image = qr.svg(text, scale=5)
            except ValueError:
                return self.json({'error': 'too long for a QR code; copy the link instead'}, 413)
            return self.send(200, image, 'image/svg+xml',
                             {'Cache-Control': 'no-store', 'Content-Security-Policy': _SVG_CSP})
        ua = self.headers.get('User-Agent')
        fmt = force_fmt or subscription.detect_format(ua, self.query.get('format', ''), self.headers.get('Accept') or '')
        if not fmt:
            if self.secure_ok():          # the person's own page (usage, import buttons, requests, invites)
                return self.member_page('/s/%s/' % token)
            return self.send(200, landing_page(s, u, sub_url), 'text/html; charset=utf-8',
                             {'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY', 'Content-Security-Policy':
                              "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
                              "script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
        s = subscription.for_account(s, u)
        try:
            quota_eff = members.effective_quota(u)   # also when paused: the app's usage bar must match the page
        except Exception as e:          # only for the heads-up text: never fail the subscription over it
            jobs.log('could not work out the effective quota: %r' % e)
            quota_eff = None
        if not _render_slots.acquire(blocking=False):
            return self.send(503, 'busy, try again shortly', headers=_BUSY)
        try:            # held until the body is written: the rendered body is what takes the memory
            ctype, body, headers = subscription.render(fmt, s, u, base, quota_eff)
            if self.command == 'GET':
                try:
                    db.record_sub_fetch(u, ua)
                except Exception as e:      # bookkeeping only: never fail the subscription itself over it
                    jobs.log('could not record a subscription fetch: %r' % e)
            return self.send(200, body, ctype, headers)
        finally:
            _render_slots.release()

    def rule_file(self, name, ext):
        if name not in rules.SETS:
            return self.not_found()
        fmt = {'mrs': 'clash', 'srs': 'singbox', 'list': 'shadowrocket'}[ext]
        f = rules.local_file(name, fmt)
        if not os.path.exists(f):
            if fmt == 'shadowrocket':     # needs converting, so it cannot be a redirect: fetch it now
                # Do not park every public HTTP worker behind a slow upstream
                # fetch. The first cold request owns the refresh; all other
                # callers either use its completed atomic cache or fail fast.
                if not rules._refresh_lock.acquire(blocking=False):
                    if not os.path.exists(f):
                        return self.send(503, 'rule set not available yet')
                else:
                    try:
                        if not os.path.exists(f):
                            try:
                                converted = rules.fetch_converted(name, fmt)
                                # A successful HTTP response can still contain no
                                # convertible rules (e.g. a CDN's HTML error page).
                                # Do not make this empty result a persistent 200
                                # cache entry on the first anonymous request.
                                rows = converted.splitlines()
                                prefixes = (b'DOMAIN,', b'DOMAIN-SUFFIX,', b'IP-CIDR,', b'IP-CIDR6,')
                                if not rows or any(not row.startswith(prefixes) or row.endswith(b',') for row in rows):
                                    return self.send(503, 'rule set not available yet')
                                paths.write_atomic(f, converted, 0o644)
                            except OSError:
                                return self.send(503, 'rule set not available yet')
                    finally:
                        rules._refresh_lock.release()
            else:
                return self.send(302, '', headers={'Location': rules.upstream_url(name, fmt, cdn=True)})
        with open(f, 'rb') as fh:
            data = fh.read()
        return self.send(200, data, 'application/octet-stream', {'Cache-Control': 'public, max-age=3600'})

    # --- admin panel ------------------------------------------------------------------
    def panel(self, method, sub, s):
        if method == 'GET' and sub in ('/', '/index.html'):
            return self.static('index.html')
        m = re.fullmatch(r'/static/([a-z0-9_.-]+)', sub)
        if method == 'GET' and m:
            return self.static(m.group(1))
        if not sub.startswith('/api/'):
            return self.not_found()
        api = sub[5:]
        if method == 'POST' and self.headers.get('X-V2V') != '1':
            return self.json({'error': 'missing header'}, 403)     # blocks cross-site form posts
        # endpoints that work without a session
        if api == 'hello':
            if method != 'GET':
                return self.json({'error': 'GET only'}, 405)
            return self.json({'setup_done': s['setup_done'], 'language': s['language'], 'version': VERSION,
                              'logged_in': db.session_ok(self.cookie('v2v')), 'node_name': s['node_name'],
                              'brand_logo': s['brand_logo'], 'brand_seal': s['brand_seal']})
        if api == 'setup':
            return self.api_setup(s) if method == 'POST' else self.json({'error': 'POST only'}, 405)
        if api == 'setup-info':
            return self.api_setup_info(s) if method == 'GET' else self.json({'error': 'GET only'}, 405)
        if api == 'login':
            return self.api_login(s) if method == 'POST' else self.json({'error': 'POST only'}, 405)
        if api == 'node/sync':
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            auth = self.headers.get('Authorization', '')
            if not s['setup_done'] or not secure.hmac_eq(auth[7:] if auth.startswith('Bearer ') else '', s['node_key']):
                time.sleep(0.5)
                return self.json({'error': 'bad node key'}, 403)
            try:
                res = cluster.handle_sync(s, self.body_json(8 << 20))
            except PermissionError:
                return self.json({'error': 'bad node key'}, 403)
            except ValueError as e:      # a damaged account list is refused whole, nothing is changed
                return self.json({'error': 'sync refused: %s' % str(e)[:200]}, 400)
            return self.json(res, 409 if res.get('conflict') else 200)
        if api in ('move-export', 'move-done'):
            # the new main server installed with this one's move ticket (moving.py, #462)
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            if not s['setup_done']:
                return self.json({'error': 'nothing to move'}, 404)
            if self.rate_limited('move'):
                return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
            d = self.body_json(1 << 12)
            try:
                if api == 'move-done':
                    to = moving.finish(d.get('t'))
                    jobs.log('moved to the new main server %s: this one no longer syncs or alerts' % to)
                    self._release_attempt()
                    return self.json({'ok': True})
                data = moving.export(d.get('t'), d.get('host'), self.client_ip())
            except PermissionError as e:
                self._record_fail()
                time.sleep(0.5)
                return self.json({'error': str(e)}, 403)
            except ValueError as e:
                self._release_attempt()
                return self.json({'error': str(e)[:200]}, 500)
            self._release_attempt()
            jobs.log('the backup was handed to the new main server')
            return self.json(data)
        if api == 'node-join':
            # a new server installed with this server's one-command invitation (joining.py, #461)
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            if not s['setup_done'] or s.get('node_master'):
                return self.json({'error': 'this server does not take new servers', 'final': True}, 403)
            if self.rate_limited('join'):
                return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
            d = self.body_json(1 << 16)
            try:
                srv = joining.accept(d.get('t'), d.get('code'), d.get('name') or '', jobs.log)
            except joining.Refused as e:
                self._record_fail()
                time.sleep(0.5)
                return self.json({'error': str(e), 'final': True}, 403)
            except ValueError as e:
                # its join code is damaged (final), or it cannot be reached yet: its cloud firewall (tries again)
                self._release_attempt()
                final = 'damaged' in str(e) or 'already added' in str(e)
                return self.json({'error': str(e)[:200], 'final': final}, 400 if final else 502)
            self._release_attempt()
            return self.json({'ok': True, 'name': srv['name']})
        if not s['setup_done'] or not db.session_ok(self.cookie('v2v')):
            return self.json({'error': 'login required'}, 401)
        self._admin_cookie = self.cookie('v2v')
        m = re.fullmatch(r'users/(\d+)/(save|delete|rotate|reset|login)', api)
        if m:
            return self.api_user_action(int(m.group(1)), m.group(2)) if method == 'POST' else self.json({'error': 'POST only'}, 405)
        m = re.fullmatch(r'users/(\d+)/devices(?:/([0-9a-f-]{36})/(revoke|unrevoke))?', api)
        if m:
            uid = int(m.group(1))
            if not db.user(uid):
                return self.json({'error': 'no such user'}, 404)
            if not m.group(2):
                return self.json({'on': devices.on(s), 'devices': devices.listing(uid)})
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            if not devices.set_revoked(uid, m.group(2), m.group(3) == 'revoke'):
                return self.json({'error': 'no such device'}, 404)
            return self.json({'ok': True})
        m = re.fullmatch(r'users/(\d+)/history', api)
        if m:
            if method != 'GET':
                return self.json({'error': 'GET only'}, 405)
            try:
                days = max(1, min(400, int(self.query.get('days', 30))))
            except ValueError:
                days = 30
            today = db.local_day()
            return self.json({'days': db.user_traffic(int(m.group(1)), days, today=today), 'today': today})
        m = re.fullmatch(r'invites/(\d+)/revoke', api)
        if m:
            return self.refused(lambda: members.revoke_invite(int(m.group(1)))) if method == 'POST' else self.json({'error': 'POST only'}, 405)
        m = re.fullmatch(r'feedback/(\d+)(?:/(answer|done|reopen|delete))?', api)
        if m:
            fid = int(m.group(1))
            if not m.group(2):
                row = feedback.admin_get(fid) if method == 'GET' else None
                return self.json(row) if row else self.json({'error': 'no such feedback'}, 404)
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            try:
                found = feedback.admin_act(fid, m.group(2), self.body_json().get('answer', ''))
            except feedback.Refused as e:
                return self.json({'error': str(e)}, 400)
            return self.json({'ok': True}) if found else self.json({'error': 'no such feedback'}, 404)
        m = re.fullmatch(r'requests/(\d+)/(approve|reject)', api)
        if m:
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            d = self.body_json()
            req = db.request_by_id(int(m.group(1)))

            def after():
                if m.group(2) == 'approve' and req:
                    # more quota: when it runs out again, even the same day, the owner is told again
                    jobs.forget_quota_alerts(req['user_id'])
                jobs.enforce()
                apply_async()
            return self.refused(lambda: members.decide(int(m.group(1)), m.group(2) == 'approve', d.get('add_gb'),
                                                       d.get('answer', '')), after=after)
        m = re.fullmatch(r'servers/([0-9a-f]{8})/(remove|save|sync|forget|upgrade)', api)
        if m:
            return self.api_server_action(m.group(1), m.group(2)) if method == 'POST' else self.json({'error': 'POST only'}, 405)
        routes = {
            'security': (('GET', 'POST'), self.api_security),
            'totp': (('GET', 'POST'), self.api_totp),
            'sys-history': (('GET',), self.api_sys_history),
            'aicheck': (('GET', 'POST'), self.api_aicheck),
            'logout': (('POST',), self.api_logout),
            'state': (('GET',), self.api_state),
            'change-port': (('POST',), self.api_change_port),
            'traffic': (('GET',), self.api_traffic),
            'settings': (('POST',), self.api_settings),
            'users': (('GET', 'POST'), self.api_users),
            'users-batch': (('POST',), self.api_users_batch),
            'users-bulk': (('POST',), self.api_users_bulk),
            'users-export': (('GET',), self.api_users_export),
            'invites': (('GET', 'POST'), self.api_invites),
            'requests': (('GET',), self.api_requests),
            'monitor': (('GET', 'POST'), self.api_monitor),
            'abuse': (('GET', 'POST'), self.api_abuse),
            'servers': (('GET', 'POST'), self.api_servers),
            'server-invite': (('POST',), self.api_server_invite),
            'move': (('GET', 'POST'), self.api_move),
            'cloud-firewall': (('GET', 'POST'), self.api_cloud_firewall),
            'feedback': (('GET',), lambda method, s: self.json({'on': feedback.on(s), 'items': feedback.admin_list()})),
            'node-status': (('GET', 'POST'), self.api_node_status),
            'node-key': (('POST',), self.api_node_key),
            'password': (('POST',), self.api_password),
            'check-targets': (('GET', 'POST'), self.api_check_targets),
            'cert': (('POST',), self.api_cert),
            'qr': (('GET',), self.api_qr),
            'user-links': (('GET',), self.api_user_links),
            'restart': (('POST',), self.api_restart),
            'rules-refresh': (('POST',), self.api_rules_refresh),
            'doctor': (('POST',), self.api_doctor),
            'doctor-fix': (('POST',), self.api_doctor_fix),
            'upgrade': (('GET', 'POST'), self.api_upgrade),
            'telegram': (('POST',), self.api_telegram),
            'backup': (('POST',), self.api_backup),
            'restore': (('POST',), self.api_restore),
        }
        entry = routes.get(api)
        if entry is None:
            return self.json({'error': 'unknown endpoint'}, 404)
        allowed, fn = entry
        if method not in allowed:
            return self.json({'error': '%s only' % '/'.join(allowed)}, 405)
        return fn(method, s)

    def static(self, name):
        entry = _load_static(os.path.join(paths.STATIC, name))
        if entry is None:
            return self.not_found()
        raw, gz, etag, ctype = entry
        hdrs = {
            'Cache-Control': 'no-cache',
            'ETag': etag,
            'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
            'X-Frame-Options': 'DENY',
        }
        if gz is not None:
            hdrs['Vary'] = 'Accept-Encoding'
        req_hdrs = getattr(self, 'headers', None)
        inm = ', '.join(req_hdrs.get_all('If-None-Match') or ()) if req_hdrs else ''
        if _etag_matches(inm, etag):
            return self.send(304, b'', ctype, hdrs)
        req_ae = ', '.join(req_hdrs.get_all('Accept-Encoding') or ()) if req_hdrs else ''
        if gz is not None and _accepts_gzip(req_ae):
            hdrs['Content-Encoding'] = 'gzip'
            return self.send(200, gz, ctype, hdrs)
        return self.send(200, raw, ctype, hdrs)

    def session_cookie(self, tok, max_age=7 * 86400):
        return 'v2v=%s; Path=/%s/; Max-Age=%d; HttpOnly; Secure; SameSite=Strict' % (
            tok, db.settings()['panel_path'], max_age)

    def _budgets(self, scope, account=None):
        """The failure buckets one attempt counts in, each with its limit, and the ones exempt from the
        all-addresses admin budget."""
        ip = self.client_ip()
        addr = _rate_key(ip)
        out = [((scope, addr), FAIL_PER_ADDRESS)]
        net = _net_key(ip)
        if net:
            out.append(((scope + '/48', net), FAIL_PER_NET))
        if account is not None:
            out.append(((scope + '/name', str(account).strip().lower()[:64]), FAIL_PER_ACCOUNT))
        if scope == 'admin':
            seen = _admin_known.get(addr)
            if seen is None or time.monotonic() - seen > ADMIN_KNOWN_DAYS * 86400:
                out.append((('admin/all', ''), FAIL_ADMIN_ALL))
        return out

    def rate_limited(self, scope='admin', account=None):
        """Check the failure budgets of this attempt and, when every one has room, reserve one attempt in each.

        Budgets: this address (an IPv6 /64), the IPv6 /48 around it, with `account` the member name signed in
        to (from every address), and for the admin all addresses together (see FAIL_ADMIN_ALL).
        The reservation is taken under the lock, so parallel guesses cannot all pass the check before the
        first one is counted. It becomes a failure with _record_fail(); otherwise route() hands it back.
        Admin and member sign-ins count separately: a member's typos never lock the admin out, and
        signing in to an account the attacker owns never refills the budget for guessing someone else's."""
        now = time.monotonic()
        with _fails_lock:
            budgets = self._budgets(scope, account)
            live = []
            for key, limit in budgets:
                hits = [t for t in _fails.get(key, ()) if now - t < FAIL_WINDOW]
                if hits:
                    _fails[key] = hits
                else:
                    _fails.pop(key, None)
                if len(hits) >= limit:
                    return True
                live.append((key, hits))
            slot = list(getattr(self, '_rl_slot', None) or [])
            for key, hits in live:
                hits.append(now)
                _fails[key] = hits
                slot.append((key, now))
            self._rl_slot = slot
            if len(_fails) > _FAIL_CAP:
                for k in list(_fails):
                    kept = [t for t in _fails[k] if now - t < FAIL_WINDOW]
                    if kept:
                        _fails[k] = kept
                    else:
                        _fails.pop(k, None)
                # Drop oldest per-address buckets first so flooding with fresh addresses cannot reset shared
                # /48, member-name, or admin-global budgets. If shared buckets themselves pass _FAIL_CAP
                # (e.g. a flood of distinct names or /48s), trim the stalest shared ones (never admin/all).
                if len(_fails) > _FAIL_CAP:
                    for k in [k for k in _fails if k[0] in ('admin', 'member')][:len(_fails) - _FAIL_CAP]:
                        _fails.pop(k, None)
                if len(_fails) > _FAIL_CAP:
                    shared = [k for k in _fails if k[0] != 'admin/all']
                    for k in sorted(shared, key=lambda k: _fails[k][-1])[:len(_fails) - _FAIL_CAP]:
                        _fails.pop(k, None)
            return False

    def _record_fail(self):
        """The reserved attempt failed: it stays counted (in every budget) for 10 minutes."""
        self._rl_slot = None

    def _release_attempt(self):
        """The reserved attempt was not a wrong guess (or the request ended without a verdict)."""
        slot, self._rl_slot = getattr(self, '_rl_slot', None), None
        if slot:
            with _fails_lock:
                for key, stamp in slot:
                    hits = _fails.get(key)
                    if hits and stamp in hits:
                        hits.remove(stamp)
                        if not hits:
                            _fails.pop(key, None)

    def _clear_fails(self):
        """The admin signed in: the admin budget of this address starts over, and this address no longer counts
        against the all-addresses budget. (The /48 and all-addresses buckets only get this attempt back: others'
        wrong guesses in them stay counted. Member sign-ins only hand back their own attempt: a member account
        proves nothing about any other password.)"""
        addr = _rate_key(self.client_ip())
        self._release_attempt()
        now = time.monotonic()
        with _fails_lock:
            _fails.pop(('admin', addr), None)
            _admin_known[addr] = now
            if len(_admin_known) > ADMIN_KNOWN_MAX:
                for k in sorted(_admin_known, key=_admin_known.get)[:len(_admin_known) - ADMIN_KNOWN_MAX]:
                    _admin_known.pop(k, None)

    # --- setup wizard ----------------------------------------------------------------
    def api_setup_info(self, s):
        if s['setup_done']:
            return self.json({'error': 'already set up'}, 409)
        if self.rate_limited():
            return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
        if not secure.hmac_eq(self.query.get('token', ''), setup_token()):
            self._record_fail()
            return self.json({'error': 'bad setup link'}, 403)
        host = s['domain'] or s['public_host'] or self._local_host()
        return self.json({'host': host, 'targets': system.GOOD_TARGETS,
                          'target': s['reality_target'], 'language': s['language']})

    def api_setup(self, s):
        if s['setup_done']:
            return self.json({'error': 'already set up'}, 409)
        if self.rate_limited():
            return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
        d = self.body_json()
        if not secure.hmac_eq(str(d.get('token', '')), setup_token()):
            self._record_fail()
            return self.json({'error': 'bad setup link'}, 403)
        pw = str(d.get('password', ''))
        if len(pw) < 8:
            return self.json({'error': 'password must be at least 8 characters'}, 400)
        if len(pw) > 128:
            return self.json({'error': 'password: 8 to 128 characters'}, 400)
        changes = validate_settings(d.get('settings', {}), s)
        if isinstance(changes, str):
            return self.json({'error': changes}, 400)
        admin_user = re.sub(r'[\x00-\x1f\x7f]', '', str(d.get('username') or 'admin')).strip()[:32] or 'admin'
        changes.update(admin_user=admin_user, admin_hash=secure.hash_password(pw))   # slow: before the lock
        first = _account_name(d.get('first_user')) or 'me'
        # Two requests with the setup link (a double click, two tabs) both passed the checks above on the
        # settings read at the start. Only the first one sets the server up; the second must not replace its
        # admin password or get a session of its own.
        with _SETUP_LOCK:
            if db.settings()['setup_done'] or not secure.hmac_eq(str(d.get('token', '')), setup_token()):
                return self.json({'error': 'already set up'}, 409)
            with certs.address_lock():          # lock order: _SETUP_LOCK, then the address (#163)
                with db.transaction():
                    db.set_settings(**changes)
                    if not db.users():
                        db.add_user(first)
                s = certs.ensure_self_signed_saved()
            db.set_settings(setup_done=True)
            try:
                os.unlink(SETUP_TOKEN_FILE)
            except OSError:
                pass
        tune = system.tune_network(s['tune_network'])
        if tune and tune.startswith('partial'):
            jobs.log('network tuning %s' % tune)
        system.open_firewall(s)
        apply_async(force=True)
        rules.refresh_in_background(jobs.log)
        self._clear_fails()
        tok = db.new_session()
        return self.json({'ok': True}, headers={'Set-Cookie': self.session_cookie(tok)})

    def api_login(self, s):
        if self.rate_limited():
            return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
        d = self.body_json()
        ua = re.sub(r'[\x00-\x1f\x7f]', '', self.headers.get('User-Agent', ''))[:120]
        pw = str(d.get('password', ''))
        ok = (len(pw) <= 128
              and (secure.hmac_eq(str(d.get('username', '')), s['admin_user'])
                   & secure.check_password(pw, s['admin_hash'])))
        if not ok:
            self._record_fail()
            db.add_event('login', 0, 'fail|%s|%s' % (self.client_ip(), ua))
            time.sleep(0.5)
            return self.json({'error': 'wrong username or password'}, 403)
        step = None
        if s['admin_totp']:
            code = str(d.get('code') or '').strip()
            if not code:
                return self.json({'error': 'totp_required'}, 403)
            step = _totp_consume(s['admin_totp'], code)
            if step is None:
                return self._wrong_totp(ua)
        # PBKDF2 and TOTP checks above use the snapshot from request entry.
        # Do not mint a session if 2FA, password or username changed meanwhile.
        # Reuse the DB transaction lock for the comparison and insert.
        # The code's time-step is checked against the stored one and stored with the session, in one commit:
        # after a restart the same code (still valid for up to a minute and a half) cannot sign in again.
        replayed = False
        with db.transaction():
            current = db.settings()
            stale = any(current[k] != s[k] for k in ('admin_user', 'admin_hash', 'admin_totp'))
            tok = None
            if not stale and step is not None:
                replayed = step <= _totp_step_used(current)
                if not replayed:
                    db.set_settings(admin_totp_step=step)
            if not stale and not replayed:
                tok = db.new_session()
        if stale:
            return self.json({'error': 'login settings changed; retry'}, 409)
        if replayed:
            return self._wrong_totp(ua)
        self._clear_fails()
        db.add_event('login', 0, 'ok|%s|%s' % (self.client_ip(), ua))
        return self.json({'ok': True}, headers={'Set-Cookie': self.session_cookie(tok)})

    def _wrong_totp(self, ua):
        self._record_fail()
        db.add_event('login', 0, 'fail2fa|%s|%s' % (self.client_ip(), ua))
        time.sleep(0.5)
        return self.json({'error': 'wrong 2FA code'}, 403)

    def api_security(self, method, s):
        """Login history, open sessions, sign out everywhere else."""
        if method == 'POST':
            d = self.body_json()
            if d.get('logout_others'):
                db.end_other_sessions(self.cookie('v2v'))
            if 'ip_limit_pause' in d:
                try:
                    db.set_settings(ip_limit_pause=as_bool(d['ip_limit_pause']))
                except ValueError:
                    return self.json({'error': 'ip_limit_pause: expected true or false'}, 400)
            return self.json({'ok': True})
        hist = []
        for e in db.events('login', 40):
            kind, _, rest = e['detail'].partition('|')
            ip, _, ua = rest.partition('|')
            hist.append({'at': e['at'], 'ok': kind == 'ok', 'kind': kind, 'ip': ip, 'ua': ua})
        return self.json({'logins': hist, 'sessions': db.session_count(), 'totp': bool(s['admin_totp']),
                          'devices': [dict(e) for e in db.events('devices', 30)]})

    def api_totp(self, method, s):
        """GET: a fresh secret to scan. POST {secret, code}: turn on. POST {off, password}: turn off."""
        if method != 'POST':
            sec = secure.totp_secret()
            uri = 'otpauth://totp/%s:%s?secret=%s&issuer=%s' % (
                urllib.parse.quote(s['node_name'] or 'vps2vpn'), urllib.parse.quote(s['admin_user']), sec,
                urllib.parse.quote(s['node_name'] or 'vps2vpn'))
            return self.json({'secret': sec, 'uri': uri})
        d = self.body_json()
        if d.get('off'):
            if self.rate_limited():
                return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
            pw = str(d.get('password', ''))
            if len(pw) > 128 or not secure.check_password(pw, s['admin_hash']):
                self._record_fail()
                return self.json({'error': 'current password is wrong'}, 403)
            # Disable and enrollment must have one serialization point. A
            # concurrent enrollment must not report success only to have this
            # request overwrite its newly enrolled secret after releasing the lock.
            with _totp_lock:
                def off():
                    _totp_last_step.pop(s['admin_totp'], None)
                    db.set_settings(admin_totp='', admin_totp_step=0)
                return self._change_admin_sign_in(s, off)
        sec = str(d.get('secret', '')).strip().upper()
        if not re.fullmatch(r'[A-Z2-7]{16,64}', sec):
            return self.json({'error': 'bad secret'}, 400)
        if not secure.totp_check(sec, d.get('code')):
            return self.json({'error': 'wrong 2FA code'}, 400)
        # An authenticated session is not sufficient to replace an already
        # enrolled second factor. The normal UI first requires the password
        # to disable the old authenticator before enrolling a new one.
        # Check and write atomically: simultaneous enrollments must not win
        # against each other using stale request-level settings.
        with _totp_lock:
            if db.settings()['admin_totp']:
                return self.json({'error': 'disable existing 2FA before enrolling again'}, 409)

            def on():
                _totp_last_step.pop(sec, None)
                db.set_settings(admin_totp=sec, admin_totp_step=0)     # steps of another secret
            # Like turning it off: not from a session another change ended meanwhile.
            return self._change_admin_sign_in(s, on)

    def _change_admin_sign_in(self, s, change):
        """Apply `change` to how the admin signs in, then end every session and start one for this browser.

        The password check that allowed it ran against `s`, read when the request came in. If the user
        name, password or 2FA changed since then, or this session was ended meanwhile (another request
        changed them), the change would undo that one with credentials that no longer count: refuse.
        """
        with db.transaction():
            current = db.settings()
            if (any(current[k] != s[k] for k in ('admin_user', 'admin_hash', 'admin_totp'))
                    or not db.session_ok(self.cookie('v2v'))):
                stale = True
            else:
                stale = False
                change()
                db.end_all_sessions()
                tok = db.new_session()
        if stale:
            return self.json({'error': 'sign-in settings changed meanwhile; reload and try again'}, 409)
        return self.json({'ok': True}, headers={'Set-Cookie': self.session_cookie(tok)})

    def _new_admin_session(self):
        """After a change to how the admin signs in: every session ends (a stolen copy of this one too) and
        this browser goes on with a new one."""
        db.end_all_sessions()
        return self.json({'ok': True}, headers={'Set-Cookie': self.session_cookie(db.new_session())})

    def api_sys_history(self, method, s):
        return self.json({'points': jobs.HISTORY.snapshot(1440), 'live': system.live_rates(300)})

    def api_aicheck(self, method, s):
        """AI availability from this server (GET: last result; POST: check again now, ~10 s).
        Joined servers' summaries come from their last sync."""
        from . import aicheck
        res = jobs.ai_recheck(s, jobs.log) if method == 'POST' else aicheck.latest()
        others = [{'name': x['name'], 'summary': (x.get('info') or {}).get('ai', ''),
                   'score': (x.get('info') or {}).get('ai_score', -1)} for x in s.get('servers') or []]
        return self.json({'result': res, 'summary': aicheck.summary(res), 'servers': others})

    # --- logged-in API ----------------------------------------------------------------
    def api_logout(self, method, s):
        db.end_session(self.cookie('v2v'))
        return self.json({'ok': True}, headers={'Set-Cookie': self.session_cookie('', 0)})

    def api_state(self, method, s):
        if self.query.get('part') == 'live':
            return self.json(self.live_state(s))
        base = self.base_url(s)
        users = []
        all_users = db.users()
        names = {u['id']: u['name'] for u in all_users}
        invitees = members.invitee_index(all_users)
        online = online_all(s)
        rates = cores.user_rates()
        now = time.time()
        tz = clock.zone()
        for u in all_users:
            sub = '%s/s/%s' % (base, u['sub_token'])
            row = {k: u[k] for k in ('id', 'name', 'quota_gb', 'expire_at', 'reset_day', 'used_up', 'used_down',
                                     'enabled', 'disabled_reason', 'note', 'last_seen', 'created_at', 'invited_by',
                                     'invite_deduct', 'remote_id', 'max_ips', 'paused_until', 'expire_after_days',
                                     'sub_fetched_at', 'sub_ua', 'speed_mbps', 'throttle_mbps', 'throttled', 'extra_gb')}
            row['servers'] = db.server_list(u)
            row['expire_day'] = clock.date_of(u['expire_at'], tz=tz)      # in the panel's time zone, not the browser's
            row['limit_mbps'] = db.limit_mbps(u)
            row['sub_url'] = sub
            shared = members.given_away(u['id'], now=now, index=invitees)
            row['quota_eff'] = members.effective_quota(u, now=now, index=invitees, shared=shared)
            row['shared_gb'] = shared
            row['has_login'] = bool(u['login_hash'])
            row['own_routing'] = bool(u.get('prefs'))      # the member changed their own routing (#468)
            row['invited_by_name'] = names.get(u['invited_by'], '')
            row['online'] = (online or {}).get(u['id'])
            ru, rd = rates.get(u['id'], (0, 0))
            row['rate_up'] = ru
            row['rate_down'] = rd
            users.append(row)
        public = {k: v for k, v in s.items() if k not in ('admin_hash', 'reality_private_key', 'stats_secret', 'tg_token',
                                                           'node_key', 'servers', 'servers_leaving', 'server_month', 'admin_totp', 'admin_totp_step',
                                                           'line_reports', 'brand_logo')}
        public['totp_on'] = bool(s['admin_totp'])
        public['tg_ready'] = bool(s['tg_token'] and s['tg_chat'] and s.get('tg_verified') is True)
        public['tg_repair_needed'] = bool(s['tg_token'] and s['tg_chat'] and s.get('tg_verified') is not True)
        public['tg_token_set'] = bool(s['tg_token'])
        host = s['domain'] or s['public_host']
        svc = system.units_active((cores.XRAY_UNIT, cores.HY2_UNIT, cores.TUIC_UNIT))
        return self.json({
            'settings': public, 'users': users, 'health': system.health(), 'version': VERSION,
            'services': {'xray': svc[cores.XRAY_UNIT], 'hysteria': svc[cores.HY2_UNIT],
                         'tuic': svc[cores.TUIC_UNIT]},
            'cert': {'trusted': certs.trusted(host), 'names': certs.acme_names(), 'status': s['cert_status']},
            'online': None if online is None else len(online), 'rules_age': rules.mirror_age(), 'log': jobs.LOG[-60:],
            'ports': system.needed_ports(s), 'os': system.os_info(), 'base_url': base,
            'member_url': '%s/%s/' % (base, s['member_path']) if s['member_enabled'] else '',
            'node_master': s['node_master'],
            'pending_requests': db.pending_requests(), 'servers': cluster.view(s),
            'open_feedback': feedback.open_count(),
            'server_month': {k: v for k, v in (s['server_month'] or {}).items() if not k.startswith('last_')},
            'renew_days': jobs.renew_days_left(s), 'line_trouble': self.trouble_view(s),
            'client': {'found': client_files(), 'dir': paths.CLIENT},
            'shaper': shaper.status(), 'upgrade': upgrade_view(s), 'moved': moving.view()['moved'],
        })

    def live_state(self, s):
        """#442: what the Overview shows that changes between two 5 s polls, without building every account's row.
        Only accounts that are online or moving traffic are listed; the page takes every other account as idle and
        still loads the whole state every 30 s and after each change it makes."""
        online = online_all(s)
        rates = cores.user_rates()
        busy = set(online or ()) | {i for i, (ru, rd) in rates.items() if ru or rd}
        users = []
        for uid, (up, down, seen) in sorted(db.usage_of(busy).items()):
            ru, rd = rates.get(uid, (0, 0))
            users.append({'id': uid, 'online': (online or {}).get(uid), 'rate_up': ru, 'rate_down': rd,
                          'used_up': up, 'used_down': down, 'last_seen': seen})
        svc = system.units_active((cores.XRAY_UNIT, cores.HY2_UNIT, cores.TUIC_UNIT))
        return {'part': 'live', 'version': VERSION, 'health': system.health(), 'users': users,
                'online': None if online is None else len(online), 'log': jobs.LOG[-60:],
                'services': {'xray': svc[cores.XRAY_UNIT], 'hysteria': svc[cores.HY2_UNIT],
                             'tuic': svc[cores.TUIC_UNIT]},
                'pending_requests': db.pending_requests(), 'open_feedback': feedback.open_count()}

    def trouble_view(self, s):
        mine = {_norm_host(s['public_host']), _norm_host(s['domain']), _norm_host(s.get('public_ipv6', ''))} - {''}
        out = []
        for line, r in jobs.line_trouble(s).items():
            hosts = {_norm_host(h) for h in r['hosts']} - {''}
            out.append({'line': line, 'name': jobs.LINES[line][2], 'users': len(r['users']), 'last': r['last'],
                        'hosts': r['hosts'], 'here': not hosts or bool(mine & hosts)})
        return out

    def api_change_port(self, method, s):
        """Move one line to a new random port (e.g. after the apps report it unreachable)."""
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        line = str(self.body_json().get('line', ''))
        if line not in jobs.LINES:
            return self.json({'error': 'unknown line'}, 400)
        fw_failed = []
        try:
            port = jobs.change_port(line, firewall_failed=fw_failed)
        except RuntimeError as e:
            return self.json({'error': str(e)}, 500)
        apply_async(force=True)
        cluster.sync_soon()
        return self.json({'ok': True, 'port': port, 'firewall_failed': fw_failed})

    def api_traffic(self, method, s):
        try:
            days = max(1, min(400, int(self.query.get('days', 30))))
        except ValueError:
            days = 30
        today = db.local_day()
        return self.json({'days': db.traffic_days(days, today=today), 'today': today})

    def api_settings(self, method, s):
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        changes = validate_settings(self.body_json(), s)
        if isinstance(changes, str):
            return self.json({'error': changes}, 400)
        failed = None
        # #163: every save, not only an address change, holds the address lock from its read to its
        # certificate: a failed address save that undoes itself must not undo a save that finished meanwhile,
        # and certificates must be written in the order the addresses were saved.
        with certs.address_lock():
            # Input/DNS checks use the request snapshot; cross-field invariants must
            # use the state that this write actually commits against. Keep network
            # and certificate work outside the short SQLite transaction.
            with db.transaction():
                current = db.settings()
                conflict = _settings_conflict(dict(current, **changes))
                if not conflict:
                    before = {k: v for k, v in current.items() if k in changes}
                    db.set_settings(**changes)
                    relabel_server_month(current, changes)
                    s2 = db.settings()
            if not conflict and ('public_host' in changes or 'domain' in changes):
                try:
                    certs.ensure_self_signed(certs.saved_cert_host(s2))
                except Exception as e:
                    # #126: the new address must not stay saved without its certificate. Put the old values
                    # back (only where nobody saved since) and make the certificate match what is saved now
                    # (a half-written pair is replaced).
                    failed = e
                    db.revert_settings(changes, before)
                    try:
                        certs.ensure_self_signed_saved()
                    except Exception:
                        pass
        if conflict:
            return self.json({'error': conflict}, 400)
        if failed is not None:
            jobs.log('settings not saved: certificate for the new address failed: %s' % failed)
            return self.json({'error': 'certificate for the new address could not be written: %s' % failed}, 500)
        if 'tune_network' in changes:
            tune = system.tune_network(s2['tune_network'])
            if tune and tune.startswith('partial'):
                jobs.log('network tuning %s' % tune)
        system.open_firewall(s2)
        apply_async()
        return self.json({'ok': True})

    def api_users(self, method, s):
        if method != 'POST':
            secret_fields = {'login_hash', 'uuid', 'hy2_pass', 'sub_token'}
            clean = [{k: v for k, v in u.items() if k not in secret_fields} for u in db.users()]
            return self.json({'users': clean})
        d = self.body_json()
        fields = user_fields(d)
        if isinstance(fields, str):
            return self.json({'error': fields}, 400)
        name = fields.get('name')
        if not name:
            return self.json({'error': 'name required'}, 400)
        # Login and restore compare names with NOCASE, but SQLite's UNIQUE
        # constraint is case sensitive. Reserve the name in the write transaction.
        with db.transaction() as conn:
            record = _batch_receipt(conn, self.headers, 'users', d)
            if db.user_by_name(name):
                raise _BadRequest('name already used')
            uid = db.add_user(name, fields.get('quota_gb', 0), fields.get('expire_at', 0), fields.get('reset_day', 0),
                              fields.get('note', ''), max_ips=fields.get('max_ips', 0),
                              expire_after_days=fields.get('expire_after_days', 0), **_limit_fields(fields))
            result = {'ok': True, 'id': uid}
            if record:
                record(result)
        apply_async()
        return self.json(result)

    def api_users_batch(self, method, s):
        """Create many accounts at once: prefix-01, prefix-02, ... with the same limits."""
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        d = self.body_json()
        prefix = re.sub(r'[\s\x00-\x1f\x7f]+', '', str(d.get('prefix', '')))[:24]
        try:
            count = number(d.get('count', 0), True)
        except (TypeError, ValueError, OverflowError):
            return self.json({'error': 'invalid number'}, 400)
        if not prefix or not 1 <= count <= 200:
            return self.json({'error': 'prefix and a count of 1-200 required'}, 400)
        fields = user_fields(d)
        if isinstance(fields, str):
            return self.json({'error': fields}, 400)
        width = max(2, len(str(count)))
        made, n = [], 1
        # Reserve names and commit the whole batch together. On retry after a failed insert
        # no earlier accounts from that batch should be left behind. The NOCASE index also
        # lets a long-running panel reuse a prefix without an arbitrary skipped-name limit.
        with db.transaction() as conn:
            record = _batch_receipt(conn, self.headers, 'users-batch', d)
            while len(made) < count:
                name = '%s-%0*d' % (prefix, width, n)
                n += 1
                if conn.execute('SELECT 1 FROM users WHERE name=? COLLATE NOCASE', (name,)).fetchone():
                    continue
                made.append(db.add_user(name, fields.get('quota_gb', 0), fields.get('expire_at', 0),
                                        fields.get('reset_day', 0), fields.get('note', ''),
                                        max_ips=fields.get('max_ips', 0),
                                        expire_after_days=fields.get('expire_after_days', 0), **_limit_fields(fields)))
            result = {'ok': True, 'ids': made}
            if record:
                record(result)
        apply_async()
        return self.json(result)

    def api_users_bulk(self, method, s):
        """Apply one action to selected users. For extensions and additions distinguish processed from changed."""
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        d = self.body_json()
        action = d.get('action')
        raw_ids = d.get('ids', [])
        if not isinstance(raw_ids, list):
            return self.json({'error': 'ids must be an array'}, 400)
        if len(raw_ids) > 2000:
            return self.json({'error': 'too many IDs (maximum 2000)'}, 400)
        def user_id(raw):
            # bool and fractional float are accepted by int() but do not
            # identify the account the caller intended.
            if type(raw) is int:
                uid = raw
            elif isinstance(raw, str) and re.fullmatch(r'[0-9]{1,19}', raw):
                uid = int(raw)
            else:
                raise ValueError('invalid user ID')
            if not 0 < uid < (1 << 63):
                raise ValueError('invalid user ID')
            return uid

        try:
            # A repeated account must not have its quota or expiry extended
            # twice. Preserve request order after de-duplication.
            ids = list(dict.fromkeys(user_id(i) for i in raw_ids))
            # Zero explicitly removes the cap. Missing data must never do that.
            value = number(d.get('value'), empty=math.nan if action == 'set_quota' else 0)
        except (TypeError, ValueError, OverflowError):    # a 310-digit JSON integer overflows float()
            return self.json({'error': 'invalid number'}, 400)
        if not math.isfinite(value) or abs(value) > 1e6:
            return self.json({'error': 'invalid number'}, 400)
        if action not in ('enable', 'disable', 'reset', 'rotate', 'delete', 'extend', 'add_gb', 'add_extra', 'set_quota'):
            return self.json({'error': 'unknown action'}, 400)
        if action in ('extend', 'add_gb', 'add_extra') and value <= 0:
            return self.json({'error': 'invalid number'}, 400)
        if action == 'set_quota' and value < 0:          # max(0, -5) would make every chosen account unlimited
            return self.json({'error': 'invalid number'}, 400)
        reset_ids = []
        grant = action in ('extend', 'add_gb', 'add_extra')
        with db.transaction() as conn:
            record = _batch_receipt(conn, self.headers, 'users-bulk', d) if grant else None
            now = int(time.time())
            done = 0
            applied = 0
            skip_reason = 'unavailable'   # missing or managed by another server
            managed = bool(db.settings()['node_master'])
            covered = set()
            if action in ('extend', 'delete'):
                chosen = {uid: db.user(uid) for uid in ids}
                if action == 'extend':
                    # Validate the entire batch before writing. Reuse the checked timestamp for each account.
                    extensions = {uid: clock.extend_expiry(u['expire_at'], value, now)
                                  for uid, u in chosen.items() if u and u['expire_at']}
                    if any(exp > MAX_ACCOUNT_EXPIRE_AT for exp in extensions.values()):
                        return self.json({'error': 'expire_at is out of supported range'}, 400)
                depth = {}
                for uid, user in chosen.items():
                    # Walk up the invite chain. #306: a selected ancestor's extension already reaches
                    # every account carved from it, so extending that account again would add the days twice.
                    n, cur, seen = 0, user, {uid}
                    while cur and cur['invited_by'] and cur['invited_by'] not in seen:
                        if action == 'extend' and not cur['invite_deduct']:
                            break                       # propagation stops at an account with its own quota
                        seen.add(cur['invited_by'])
                        parent = chosen.get(cur['invited_by'])
                        if (action == 'extend' and parent and parent['expire_at']
                                and not (managed and parent['remote_id'])):
                            covered.add(uid)
                            break
                        cur = parent if parent is not None else db.user(cur['invited_by'])
                        n += 1
                    depth[uid] = n
                if action == 'delete':
                    # #312: deleting an inviter re-hangs its children, so the order changes the outcome.
                    # Delete the deepest accounts first (ties by id) whatever order the ids came in.
                    ids = sorted(ids, key=lambda i: (-depth[i], i))
            for uid in ids:
                u = db.user(uid)
                if not u or (managed and u['remote_id']):    # the main server's accounts are changed over there
                    continue
                done += 1
                if action == 'enable':
                    db.update_user(uid, enabled=1, disabled_reason='', paused_until=0)
                elif action == 'disable':
                    db.update_user(uid, enabled=0, disabled_reason='manual')
                elif action == 'reset':
                    db.update_user(uid, used_up=0, used_down=0, extra_gb=0)   # a new period: last one's top-up ends
                    reset_ids.append(uid)
                    if u['disabled_reason'] == 'quota':
                        db.update_user(uid, enabled=1, disabled_reason='')
                elif action == 'rotate':
                    db.rotate_user(uid, by_link=True)   # a password set through the leaked link ends too
                    devices.forget_others(uid)      # as the single-account rotate: in this transaction
                elif action == 'delete':
                    db.delete_user(uid)
                elif action == 'extend':
                    skip_reason = 'unchanged' if u['expire_at'] else 'no_expiry'
                    if u['expire_at'] and uid not in covered:  # from the old date, or today if it passed
                        new_exp = extensions[uid]
                        if new_exp == u['expire_at']:
                            continue
                        db.update_user(uid, expire_at=new_exp)
                        updated = _propagate_lifetime(uid, u['expire_at'], new_exp)
                        # Count selected descendants here, even if their turn came first. The owner may
                        # have selected just part of a tree or a child already at the resulting date.
                        applied += 1
                        for cid in covered.intersection(updated):
                            child = chosen[cid]
                            if child['expire_at'] != new_exp and not (managed and child['remote_id']):
                                applied += 1
                elif action == 'add_gb':
                    skip_reason = 'unchanged' if u['quota_gb'] else 'unlimited'
                    if u['quota_gb']:      # unlimited stays unlimited
                        if u['quota_gb'] + value == u['quota_gb']:
                            continue
                        db.update_user(uid, quota_gb=u['quota_gb'] + value)
                        applied += 1
                        reset_ids.append(uid)          # more quota: running out again is told again
                elif action == 'add_extra':
                    # this period only, like an approved request: what the owner gives without being asked
                    skip_reason = 'unlimited'
                    if members.top_up(u, value, now):
                        # top_up can roll the period forward. Use its updated snapshot as the base.
                        base = members.extra(u)
                        if base + value == base:
                            skip_reason = 'unchanged'
                            continue
                        applied += 1
                        reset_ids.append(uid)          # more quota: running out again is told again
                elif action == 'set_quota':
                    db.update_user(uid, quota_gb=value)
                    if value != u['quota_gb']:
                        reset_ids.append(uid)
                    ded = members.deduct_after_quota(u, value)
                    if ded is not None:
                        db.update_user(uid, invite_deduct=ded)
            if action == 'add_extra' and reset_ids:
                # The batch becomes visible together. If it crossed local midnight, carry just this
                # grant into each newly due period, leaving other accounts' accumulated extras alone.
                finished = time.time()
                if clock.date_of(finished) != clock.date_of(now):
                    cache = {}
                    for uid in reset_ids:
                        u = db.user(uid)
                        if u['reset_day'] and db.advance_period(u, finished, cache):
                            db.update_user(uid, extra_gb=value)
            result = {'ok': True, 'done': done, 'still_paused': 0}
            if grant:
                result.update(applied=applied, skipped=len(ids) - applied)
                if len(ids) == 1 and not applied:
                    result['skip_reason'] = skip_reason
                if record:
                    record(result)
        # Alert receipts include an in-memory cache: change them only after commit.
        for uid in reset_ids:
            jobs.forget_quota_alerts(uid)
        jobs.enforce()
        apply_async()
        if action == 'enable':
            result['still_paused'] = sum(1 for uid in ids if (lambda x: x and not x['enabled'] and x['disabled_reason'] in ('expired', 'quota'))(db.user(uid)))
        return self.json(result)

    def api_users_export(self, method, s):
        """All users as CSV (opens in Excel / Numbers). Contains subscription links: keep it private."""
        import csv
        import io
        base = self.base_url(s)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(['id', 'name', 'status', 'used_gb', 'quota_gb', 'expires', 'reset_day', 'device_limit',
                    'last_seen', 'created', 'note', 'subscription'])
        day = clock.date_of
        for u in db.users():
            row = [u['id'], u['name'], 'active' if u['enabled'] else (u['disabled_reason'] or 'paused'),
                   round((u['used_up'] + u['used_down']) / (1 << 30), 3), u['quota_gb'] or '',
                   day(u['expire_at']) or ('%d days from first use' % u['expire_after_days']
                                           if u['expire_after_days'] else ''),
                   u['reset_day'] or '', u['max_ips'] or '', day(u['last_seen']), day(u['created_at']), u['note'],
                   '%s/s/%s' % (base, u['sub_token'])]
            w.writerow([_csv_cell(c) for c in row])
        name = 'vps2vpn-users-%s.csv' % time.strftime('%Y%m%d')
        # BOM so Excel reads the UTF-8 names correctly
        return self.send(200, '﻿' + buf.getvalue(), 'text/csv; charset=utf-8',
                         {'Content-Disposition': 'attachment; filename=' + name, 'Cache-Control': 'no-store'})

    def api_user_action(self, uid, action):
        u = db.user(uid)
        fields = {}             # set by 'save' only
        if not u:
            return self.json({'error': 'no such user'}, 404)
        if u['remote_id'] and db.settings()['node_master'] and action in ('save', 'reset', 'rotate', 'delete', 'login'):
            # The main server owns this account and overwrites it on every sync: a change here would not last.
            return self.json({'error': 'managed by the main server: change it there'}, 409)
        if action == 'delete':
            db.delete_user(uid)
        elif action == 'rotate':
            # by_link: whoever holds the old link may have set a member-centre password through it; it ends
            # too, or they would sign in by name and read the new link
            db.rotate_user(uid, by_link=True)
            devices.forget_others(uid)          # every device imports the new link: the list starts again
        elif action == 'reset':
            # #279: read and write in one transaction, so a manual disable in between is not undone
            with db.transaction():
                u = db.user(uid)
                if not u:
                    return self.json({'error': 'no such user'}, 404)
                db.update_user(uid, used_up=0, used_down=0, extra_gb=0)   # a new period: last one's top-up ends
                if u['disabled_reason'] == 'quota':
                    db.update_user(uid, enabled=1, disabled_reason='')
            jobs.forget_quota_alerts(uid)       # it has an in-memory cache: only after the commit
        elif action == 'login':
            pw = str(self.body_json().get('password') or '')
            if pw:
                try:
                    members.check_password(pw)
                except members.Refused as e:
                    return self.json({'error': str(e)}, 400)
            # set by the admin: not something a holder of the link could have chosen
            db.update_user(uid, login_hash=secure.hash_password(pw) if pw else '', login_by_link=0)
            db.end_member_session(None, uid)
            return self.json({'ok': True})
        else:
            fields = user_fields(self.body_json())
            if isinstance(fields, str):
                return self.json({'error': fields}, 400)
            # #279: read, save and pass the lifetime on in one transaction, so two saves (or a reset
            # and a disable) cannot interleave and leave the account and its shared accounts apart
            with db.transaction():
                u = db.user(uid)
                if not u:
                    return self.json({'error': 'no such user'}, 404)
                if 'enabled' in fields:
                    fields['disabled_reason'] = '' if fields['enabled'] else 'manual'
                    if fields['enabled']:
                        fields['paused_until'] = 0
                period_ends, passed_on = '', []
                if 'reset_day' in fields and fields['reset_day'] > 0 and fields['reset_day'] != u['reset_day']:
                    # The period running now ends the next time the new day comes: not at once (that would wipe
                    # what was used so far), and not a month after it (that would stretch it to ~50 days).
                    fields['last_reset'] = clock.label_after_change(fields['reset_day'])
                    period_ends = clock.date_of(clock.next_reset(fields['reset_day']))
                other = db.user_by_name(fields['name']) if 'name' in fields else None
                if other and other['id'] != uid:
                    return self.json({'error': 'name already used'}, 400)
                db.update_user(uid, **fields)
                if 'quota_gb' in fields:
                    # a share made smaller (or unlimited) no longer charges the inviter for what it cannot use
                    ded = members.deduct_after_quota(u, fields['quota_gb'])
                    if ded is not None:
                        db.update_user(uid, invite_deduct=ded)
                # servers, speed and device limits reach the accounts carved from this one, as at sign-up
                passed_on = members.propagate_limits(uid, u, fields)
                exp_changed = 'expire_at' in fields and fields['expire_at'] != u['expire_at']
                rst_changed = 'reset_day' in fields and fields['reset_day'] != u['reset_day']
                after = fields.get('expire_after_days', u['expire_after_days'])
                # "N days from first use" keeps expire_at at 0: a change of N alone is a lifetime change too
                first_use = (exp_changed or after != u['expire_after_days']) and not fields.get('expire_at', u['expire_at'])
                if exp_changed or rst_changed or first_use:
                    # Accounts carved from this one's quota share its lifetime and reset schedule.
                    _propagate_lifetime(uid, u['expire_at'], fields['expire_at'] if exp_changed else None,
                                        u['reset_day'], fields['reset_day'] if rst_changed else None,
                                        after if first_use else None)
            if 'quota_gb' in fields and fields['quota_gb'] != u['quota_gb']:
                jobs.forget_quota_alerts(uid)     # a new quota: running out of it is told again (after the commit)
            jobs.enforce()
            apply_async()
            after = db.user(uid)
            if after and fields.get('enabled') and not after['enabled'] and after['disabled_reason'] in ('expired', 'quota'):
                # Switched on, but still expired or out of quota: enforce paused it again at once. Say so.
                return self.json({'ok': True, 'still_paused': after['disabled_reason'], 'period_ends': period_ends,
                                  'limits_passed_on': len(passed_on)})
            return self.json({'ok': True, 'period_ends': period_ends, 'limits_passed_on': len(passed_on)})
        jobs.enforce()
        apply_async()
        return self.json({'ok': True})

    def refused(self, fn, after=None):
        """Run a members.* action; a refusal becomes a 400 with its message."""
        try:
            out = fn()
        except members.StaleAuthorization:
            raise
        except members.Refused as e:
            return self.json({'error': str(e)}, 400)
        if after:
            after()
        return self.json(dict({'ok': True}, **(out if isinstance(out, dict) else {})))

    def api_invites(self, method, s):
        names = db.user_names()
        reg = '%s/%s/' % (self.base_url(s), s['member_path'])
        if method != 'POST':
            return self.json({'invites': [members.invite_view(i, names, reg) for i in db.invites()]})
        d = self.body_json()
        try:
            inviter = number(d.get('inviter'), True)
        except (TypeError, ValueError, OverflowError):
            return self.json({'error': 'invalid inviter'}, 400)
        rec = lambda: {'invite': members.invite_view(db.invite(members.create_invite(
            d.get('kind', 'admin'), d.get('quota_gb', 0), d.get('valid_days', 7), d.get('max_uses', 1),
            inviter=inviter, expire_days=d.get('expire_days', 0), reset_day=d.get('reset_day', 0),
            note=d.get('note', ''), servers=d.get('servers', ''), speed_mbps=d.get('speed_mbps', 0),
            throttle_mbps=d.get('throttle_mbps', 0))['id']), names, reg)}
        return self.refused(rec)

    def api_requests(self, method, s):
        names = db.user_names()
        return self.json({'requests': [dict(r, name=names.get(r['user_id'], '#%d' % r['user_id'])) for r in db.request_queue()]})

    def api_monitor(self, method, s):
        if method == 'POST':
            monitor.run_in_background(jobs.log)
            return self.json({'ok': True})
        return self.json(monitor.summary())

    def api_abuse(self, method, s):
        if method == 'POST':
            abuse.check(s, jobs.log)
        return self.json(abuse.latest())

    def api_servers(self, method, s):
        if method != 'POST':
            return self.json({'servers': cluster.view(s), 'join_code': cluster.join_code(s, self.base_url(s)),
                              'node_master': s['node_master'], 'leaving': cluster.leaving_view(s)})
        d = self.body_json()
        try:
            x = cluster.add_server(str(d.get('code', '')), str(d.get('name', '')).strip())
        except ValueError as e:
            return self.json({'error': str(e)}, 400)
        jobs.log('server added: %s' % x['name'])
        return self.json({'ok': True, 'id': x['id']})

    def api_server_invite(self, method, s):
        """A one-command invitation for a new server (joining.py): the line to paste on it."""
        if s['node_master']:
            return self.json({'error': 'this server is managed by %s: add servers there' % s['node_master']}, 409)
        code, cmd, exp = joining.make_invite(s, self.base_url(s), str(self.body_json().get('name') or ''))
        jobs.log('one-command invitation made for a new server (valid 24 hours, once)')
        return self.json({'ok': True, 'command': cmd, 'expires': exp})

    def api_cloud_firewall(self, method, s):
        """The cloud provider's firewall by API (cloudfw.py). POST {action: 'save', provider, key_id, secret, region}
        stores the key and opens the ports now; {action: 'sync'} opens them again; {action: 'off'} forgets the key."""
        if method == 'GET':
            return self.json(cloudfw.view())
        d = self.body_json()
        act = d.get('action')
        if act == 'off':
            cloudfw.forget()
            jobs.log('cloud firewall key removed')
            return self.json(cloudfw.view())
        if act == 'save':
            try:
                cloudfw.save_key(d.get('provider') or 'lightsail', d.get('key_id'), d.get('secret'), d.get('region'))
            except ValueError as e:
                return self.json({'error': str(e)}, 400)
        elif act != 'sync':
            return self.json({'error': 'action: save, sync or off'}, 400)
        try:
            cloudfw.sync(s, jobs.log)
        except ValueError as e:
            return self.json(dict(cloudfw.view(), error=str(e)), 502)
        return self.json(cloudfw.view())

    def api_move(self, method, s):
        """Moving the main server (moving.py). GET: state; POST {action: 'ticket'} (the admin password again: the
        ticket hands over every key) or {action: 'undo'}."""
        if method == 'GET':
            return self.json(moving.view())
        d = self.body_json()
        if d.get('action') == 'undo':
            moving.undo()
            jobs.log('the move was undone: this server syncs and alerts again')
            cluster.sync_soon()
            return self.json(moving.view())
        if d.get('action') != 'ticket':
            return self.json({'error': 'action: ticket or undo'}, 400)
        if self._password_again(s, str(d.get('password', ''))):
            return None
        code, cmd, exp = moving.make_ticket(s, self.base_url(s))
        jobs.log('move ticket made (valid 2 hours, once)')
        return self.json(dict(moving.view(), command=cmd, expires=exp))

    def api_node_status(self, method, s):
        """Maintenance / congested per server (docs/phase2-api.md section 3). POST {id, state, note, until_local}."""
        if method == 'POST':
            d = self.body_json()
            sid = str(d.get('id', ''))
            try:
                st = nodestatus.set_status(sid, d)
            except LookupError:
                return self.json({'error': 'no such server'}, 404)
            except ValueError as e:
                return self.json({'error': str(e)}, 400)
            jobs.log('server status: %s %s%s' % (sid, st['state'], (' - ' + st['note']) if st['note'] else ''))
            s = db.settings()
        return self.json({'on': nodestatus.on(s), 'servers': nodestatus.panel_list(s)})

    def api_server_action(self, sid, action):
        if action == 'forget':
            if not cluster.forget_leaving(sid):
                return self.json({'error': 'no such server'}, 404)
            jobs.log('removed server %s: no longer waiting to tell it' % sid)
            return self.json({'ok': True})
        if not any(x['id'] == sid for x in db.settings()['servers']):
            return self.json({'error': 'no such server'}, 404)
        if action == 'remove':
            released = cluster.remove_server(sid, jobs.log)
            jobs.log('server removed%s' % ('' if released else ' (unreachable: it is told when it answers again)'))
            return self.json({'ok': True, 'released': released, 'servers': cluster.view(db.settings())})
        elif action == 'upgrade':
            try:
                cluster.request_upgrade(sid)
            except ValueError as e:
                return self.json({'error': str(e)}, 409)
            jobs.log('asked server %s to upgrade' % sid)
        elif action == 'save':
            d = self.body_json()
            fields = {k: d[k] for k in ('name', 'enabled', 'rate') if k in d}
            if 'enabled' in fields:
                try:
                    fields['enabled'] = as_bool(fields['enabled'])
                except ValueError:
                    return self.json({'error': 'enabled: expected true or false'}, 400)
            if 'rate' in fields:
                try:
                    fields['rate'] = number(fields['rate'], empty=None)
                except (TypeError, ValueError, OverflowError):
                    return self.json({'error': 'traffic rate must be 0-100'}, 400)
            try:
                cluster.update_server(sid, **fields)
            except ValueError as e:
                return self.json({'error': str(e)}, 400)
        else:
            cluster.sync_all(jobs.log)
        return self.json({'ok': True, 'servers': cluster.view(db.settings())})

    def api_node_key(self, method, s):
        """New node key (the old join code stops working; re-add this server on the main server)."""
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        removed = False
        # under the sync lock: a sync from the old main server running meanwhile would otherwise bring back the
        # accounts deleted here and its own name as node_master
        with cluster._node_lock, db.transaction():
            db.set_settings(node_key=secure.token(24), node_master='', node_master_id='')
            for u in db.users():
                if u['remote_id']:
                    db.delete_user(u['id'])
                    removed = True
        if removed:
            apply_async()
        return self.json({'ok': True, 'join_code': cluster.join_code(db.settings(), self.base_url(s))})

    # --- member centre ---------------------------------------------------------------------------
    def member_page(self, base):
        with open(os.path.join(paths.STATIC, 'member.html'), encoding='utf-8') as f:
            page = f.read().replace('{{BASE}}', html.escape(base, quote=True))
        return self.send(200, page, 'text/html; charset=utf-8', {
            'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                       "object-src 'none'; base-uri 'self'; form-action 'self'; "
                                       "frame-ancestors 'none'"})

    def member_cookie(self, tok, max_age=8 * 3600):
        return 'v2vm=%s; Path=/%s/; Max-Age=%d; HttpOnly; Secure; SameSite=Strict' % (
            tok, db.settings()['member_path'], max_age)

    def _member_auth_current(self, u, by_link):
        """Recheck the request's authority inside the database write transaction."""
        current = db.user(u['id'])
        return (current is not None
                and all(current[k] == u[k] for k in ('name', 'login_hash', 'sub_token', 'uuid'))
                and (by_link or db.member_session(self.cookie('v2vm')) == u['id']))

    def _member_write_guard(self, u, by_link):
        def check():
            if not self._member_auth_current(u, by_link):
                raise members.StaleAuthorization('account credentials changed; retry')
        return check

    def member_area(self, method, sub, s, u, base):
        """Shared by the link page (/s/<token>/, `u` from the token) and the member centre (`u` from the login)."""
        by_link = base.startswith('/s/')
        if method == 'GET' and sub in ('/', '/index.html'):
            return self.member_page(base)
        m = re.fullmatch(r'/static/(kit\.js|style\.css|member\.js)', sub)
        if method == 'GET' and m:
            return self.static(m.group(1))
        m = re.fullmatch(r'/download/([A-Za-z0-9._-]{5,120})', sub)
        if method in ('GET', 'HEAD') and m and u is not None:
            return self.download(m.group(1))
        if not sub.startswith('/api/'):
            return self.not_found()
        api = sub[5:]
        if method == 'POST' and self.headers.get('X-V2V') != '1':
            return self.json({'error': 'missing header'}, 403)
        if api == 'hello':
            return self.json({'mode': 'link' if by_link else 'login', 'logged_in': u is not None,
                              'language': s['language'], 'node_name': s['node_name'], 'brand_logo': s['brand_logo'], 'brand_seal': s['brand_seal'],
                              'invites': s['member_invites'] and s['member_enabled'], 'requests': s['member_requests'],
                              'notice': s['member_notice'] if u is not None else '',
                              'member_url': '%s/%s/' % (self.base_url(s), s['member_path']) if s['member_enabled'] else ''})
        if not by_link and method == 'POST' and api in ('login', 'register'):
            d = self.body_json()
            # A sign-in also counts against the name it tries (from every address): see FAIL_PER_ACCOUNT.
            account = ('' if d.get('name') is None else str(d.get('name'))) if api == 'login' else None
            if self.rate_limited('member', account=account):
                return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
            if api == 'login':
                cand = db.user_by_name(str(d.get('name', '')).strip())
                good = secure.check_password(str(d.get('password', '')),
                                             cand['login_hash'] if cand and cand['login_hash'] else _dummy_hash())
                if not cand or not cand['login_hash'] or not good:
                    self._record_fail()
                    time.sleep(0.5)
                    return self.json({'error': 'wrong name or password'}, 403)
                # Password or subscription-token rotation may have revoked sessions
                # while PBKDF2 ran. Recheck the account and mint the cookie atomically.
                with db.transaction():
                    current = db.user(cand['id'])
                    stale = current is None or any(
                        current[k] != cand[k] for k in ('name', 'login_hash', 'sub_token', 'uuid'))
                    session = None if stale else db.new_member_session(cand['id'])
                if stale:
                    return self.json({'error': 'account credentials changed; retry'}, 409)
                self._release_attempt()
                return self.json({'ok': True}, headers={'Set-Cookie': self.member_cookie(session)})
            try:
                uid, reg_name, session = members.register_and_session(
                    d.get('code', ''), d.get('name', ''), d.get('password', ''))
            except members.Refused as e:
                # Only a wrong or used-up code is a guess; a taken name or a short password is a typo.
                if isinstance(e, members.CodeRefused):
                    self._record_fail()
                else:
                    self._release_attempt()
                return self.json({'error': str(e)}, 400)
            self._release_attempt()
            headers = {'Set-Cookie': self.member_cookie(session)}
            jobs.log('new account from an invite code: %s' % reg_name)
            notify.send(notify.say('New account %s (invite code)' % reg_name, '新用户 %s 通过邀请码注册' % reg_name),
                        key='reg-%d' % uid)
            apply_async()
            return self.json({'ok': True}, headers=headers)
        if u is None:
            return self.json({'error': 'login required', 'code': 'login_required'}, 401)
        if api in ('feedback', 'feedback/seen'):
            return self.member_feedback(method, s, u, by_link, seen=api == 'feedback/seen')
        if api == 'device' or api == 'devices' or api.startswith('devices/'):
            return self.member_devices(method, api, s, u, by_link)
        if api == 'logout' and not by_link:
            if method != 'POST':
                return self.json({'error': 'POST only'}, 405)
            db.end_member_session(self.cookie('v2vm'))
            return self.json({'ok': True}, headers={'Set-Cookie': self.member_cookie('', 0)})
        if api == 'me':
            # config_version builds the account's whole Clash config to hash it: same budget as a subscription
            if not _render_slots.acquire(blocking=False):
                return self.json({'error': 'busy, try again shortly'}, 503, headers=_BUSY)
            try:
                client = method == 'GET' and self.query.get('part') == 'client'
                return self.json(self.member_view(s, u, client=client))
            finally:
                _render_slots.release()
        if api == 'qr':
            try:          # same as the other two QR codes: a link too long to encode is refused, not a 500
                image = qr.svg('%s/s/%s' % (self.base_url(s), u['sub_token']), scale=5)
            except ValueError:
                return self.json({'error': 'too long for a QR code; copy the link instead'}, 413)
            return self.send(200, image, 'image/svg+xml',
                             {'Cache-Control': 'no-store', 'Content-Security-Policy': _SVG_CSP})
        if method != 'POST':
            return self.json({'error': 'unknown endpoint'}, 404)
        d = self.body_json()
        if api == 'password':
            if u['login_hash']:
                # A session must not become an unlimited guesser of the login password. The subscription link
                # is the key itself (it can rotate the link too), so it sets a new password without the old one;
                # the attempt budget still applies to it.
                if self.rate_limited('member'):
                    return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
                if by_link:
                    self._record_fail()          # each change counts (8 per 10 minutes): no free stream of hashes
                elif not secure.check_password(str(d.get('old', '')), u['login_hash']):
                    self._record_fail()
                    return self.json({'error': 'current password is wrong'}, 403)
                else:
                    self._release_attempt()
            try:
                new_hash = secure.hash_password(members.check_password(d.get('new')))
            except members.Refused as e:
                return self.json({'error': str(e)}, 400)
            fresh = {}
            with db.transaction():
                stale = not self._member_auth_current(u, by_link)
                if not stale:
                    # Through the link, anyone holding it could have chosen this password: a new link asked for
                    # through the link ends it (db.rotate_user). Changed with the old one, it keeps the old mark:
                    # knowing a password the link set proves no more than the link did.
                    if by_link:
                        db.update_user(u['id'], login_hash=new_hash, login_by_link=1)
                    else:
                        db.update_user(u['id'], login_hash=new_hash)
                    db.end_member_session(None, u['id'])
                    if not by_link:
                        fresh['Set-Cookie'] = self.member_cookie(db.new_member_session(u['id']))
            if stale:
                return self.json({'error': 'account credentials changed; retry'}, 409)
            return self.json({'ok': True}, headers=fresh or None)
        if api == 'request' and s['member_requests']:
            def ask():
                members.request_more(u['id'], d.get('add_gb'), d.get('reason', ''),
                                     auth_guard=self._member_write_guard(u, by_link))
                # the number as checked, not the text sent: float() also takes "10" followed by line breaks
                # and the start of a made-up notice
                gb = round(float(d.get('add_gb')), 2)
                # what the owner needs to decide from the phone: the reason, how much was used of how much,
                # and buttons to approve or decline there (the request just stored is this account's newest)
                fresh = db.user(u['id']) or u
                mine = db.requests(u['id'], 'pending')
                reason = ' '.join(str(mine[0]['reason'] or '').split())[:200] if mine else ''
                used = (fresh['used_up'] + fresh['used_down']) / (1 << 30)
                quota = members.effective_quota(fresh)
                notify.send(notify.say('%s asks for +%g GB%s (used %.1f GB of %g GB)' % (
                                           u['name'], gb, (': ' + reason) if reason else '', used, round(quota, 1)),
                                       '%s 申请增加 %g GB 流量%s（已用 %.1f GB / 共 %g GB）' % (
                                           u['name'], gb, ('：' + reason) if reason else '', used, round(quota, 1))),
                            # one alert per request: a new one right after a decline is announced too
                            key='req-%d' % (mine[0]['id'] if mine else 0), every=600,
                            buttons=[[(notify.say('Approve', '批准'), 'req:%d:a' % mine[0]['id']),
                                      (notify.say('Decline', '拒绝'), 'req:%d:r' % mine[0]['id'])]] if mine else None)
            return self.refused(ask)
        if api == 'invite' and s['member_invites'] and s['member_enabled']:   # a code needs a sign-up page
            def make():
                code = members.create_invite('member', d.get('quota_gb'), d.get('valid_days', 7), d.get('max_uses', 1), inviter=u['id'], note=d.get('note', ''), by_member=True,
                                             auth_guard=self._member_write_guard(u, by_link))['code']
                # The friend needs somewhere to type the code: hand back the ready sign-up link too.
                return {'code': code, 'register_url': '%s/%s/#register=%s' % (self.base_url(s), s['member_path'], code)}
            return self.refused(make)
        if api == 'rotate':
            # New link and credentials (the old link stops working at once), e.g. after it leaked.
            with db.transaction():
                stale = not self._member_auth_current(u, by_link)
                if not stale:
                    cleared = db.rotate_user(u['id'], by_link=by_link)
                    devices.forget_others(u['id'], self.headers.get('X-V2V-Device', '').strip().lower())
                    nu = db.user(u['id'])
                    headers = None if by_link else {'Set-Cookie': self.member_cookie(db.new_member_session(u['id']))}
            if stale:
                return self.json({'error': 'account credentials changed; retry'}, 409)
            apply_async()
            jobs.log('%s changed their own subscription link' % nu['name'])
            return self.json(dict({'ok': True, 'sub_url': '%s/s/%s' % (self.base_url(s), nu['sub_token']),
                                   'base': '/s/%s/' % nu['sub_token'] if by_link else ''},
                                  **({'login_cleared': True} if cleared else {})), headers=headers)
        if api == 'report':
            # Sent by the vps2vpn app when a line keeps failing (or works again); shown to the admin.
            try:
                host = d.get('host', '')
                if not isinstance(host, str):
                    raise ValueError('host must be text')
                jobs.report_line(u['id'], str(d.get('line', '')), as_bool(d.get('ok', False)), host,
                                 auth_guard=self._member_write_guard(u, by_link))
            except members.StaleAuthorization:
                raise
            except ValueError as e:
                return self.json({'error': str(e)}, 400)
            return self.json({'ok': True})
        if api == 'routing':
            return self.member_routing(s, u, by_link, d)
        if api == 'invite-revoke' and s['member_invites']:
            try:
                iid = number(d.get('id', 0), True)
            except (TypeError, ValueError, OverflowError):
                return self.json({'error': 'invalid invite id'}, 400)
            return self.refused(lambda: members.revoke_invite(
                iid, by_member=u['id'], auth_guard=self._member_write_guard(u, by_link)))
        return self.json({'error': 'unknown endpoint'}, 404)

    def member_routing(self, s, u, by_link, d):
        """POST {"switches": {key: true | false | null (follow the admin)}, "lists": {"block" | "direct" | "proxy":
        text or [entries]}}: the member's own routing (#468). Only the keys sent change. Their subscription and
        config_version follow at once (subscription.for_account); nobody else's change."""
        if not prefs.allowed(s):
            return self.json({'error': 'the admin has not opened routing to members', 'code': 'feature_off'}, 403)
        sw, ls = d.get('switches'), d.get('lists')
        if (sw is not None and not isinstance(sw, dict)) or (ls is not None and not isinstance(ls, dict)):
            return self.json({'error': 'switches and lists must be objects'}, 400)
        try:
            lists = {}
            for k, v in (ls or {}).items():
                if k not in prefs.LISTS:
                    raise ValueError('unknown list: %s' % str(k)[:40])
                lists[k] = clean_own_list(v, prefs.LIST_MAX)
        except ValueError as e:
            return self.json({'error': str(e)}, 400)
        with db.transaction():
            if not self._member_auth_current(u, by_link):
                return self.json({'error': 'account credentials changed; retry'}, 409)
            cur = db.user(u['id'])
            try:
                p = prefs.merged(cur, sw, lists)
            except ValueError as e:
                return self.json({'error': str(e)}, 400)
            db.update_user(u['id'], prefs=prefs.dump(p))
            fresh = db.user(u['id'])
        jobs.log('%s changed their own routing' % fresh['name'])
        # api/me's config_version changes with it: the vps2vpn app picks the new subscription up on its next look
        return self.json({'ok': True, 'routing': prefs.view(s, fresh)})

    def download(self, name):
        """Stream an app installer from paths.CLIENT (only names the update check would offer), or its
        detached update signature `<installer>.sig`, which the app checks before it offers the file."""
        sig = name.endswith('.sig')
        if not _client_asset(name[:-4] if sig else name):
            return self.not_found()
        # Opened once, and the size taken from that open file: a client sync may swap in a new installer at
        # any moment, and a size read from one file with bytes sent from another breaks Content-Length (and
        # the next request on the connection). Not through a symlink.
        try:
            fd = os.open(os.path.join(paths.CLIENT, name), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) |
                         getattr(os, 'O_BINARY', 0))
        except OSError:
            return self.not_found()
        with os.fdopen(fd, 'rb') as fh:
            st = os.fstat(fh.fileno())
            size = st.st_size
            if not stat.S_ISREG(st.st_mode) or (sig and size > 4096):
                return self.not_found()
            self.send_response(200)
            for k, v in (('Content-Type', 'application/octet-stream'), ('Content-Length', str(size)),
                         ('Content-Disposition', 'attachment; filename="%s"' % name), ('Cache-Control', 'no-store'),
                         ('X-Content-Type-Options', 'nosniff')):
                self.send_header(k, v)
            self.end_headers()
            if self.command == 'HEAD':
                return
            left = size
            while left:
                chunk = fh.read(min(left, 1 << 16))
                if not chunk:                    # shorter than it said: the client must not wait for the rest
                    self.close_connection = True
                    return
                self.wfile.write(chunk)
                left -= len(chunk)

    def member_feedback(self, method, s, u, by_link, seen=False):
        """GET: this account's last 10 with the admin's answers (?peek=1: without marking them read). POST: send
        one (docs/phase2-api.md section 1). POST feedback/seen {"ids": [...]}: the app showed those replies."""
        if not feedback.on(s):
            return self.json({'error': 'feedback is turned off', 'code': 'feature_off'}, 503)
        if seen:
            if method != 'POST':
                return self.json({'error': 'POST only', 'code': 'post_only'}, 405)
            try:
                d = self.body_json()
            except _BadRequest as e:
                return self.json({'error': str(e)[:120], 'code': 'bad_request'}, 400)
            ids = d.get('ids') if isinstance(d, dict) else None
            if not isinstance(ids, list):
                return self.json({'error': 'ids must be a list', 'code': 'bad_request'}, 400)
            n = feedback.mark_seen(u['id'], ids, auth_guard=self._member_write_guard(u, by_link))
            return self.json({'ok': True, 'marked': n})
        if method == 'GET':
            peek = self.query.get('peek') == '1'
            return self.json({'items': feedback.for_member(u['id'], mark_seen=not peek,
                                                           auth_guard=self._member_write_guard(u, by_link))})
        if method != 'POST':
            return self.json({'error': 'POST only', 'code': 'post_only'}, 405)
        # read up to the usual 4 MB first, so the app gets the 413 (closing on an unread body loses the answer)
        too_large = {'error': 'request too large (128 KB at most)', 'code': 'too_large'}
        try:
            d = self.body_json()
        except _BadRequest as e:
            if str(e) == 'request too large':
                return self.json(too_large, 413)
            return self.json({'error': str(e)[:120], 'code': 'bad_request'}, 400)
        if len(self._raw or b'') > feedback.BODY_MAX:
            return self.json(too_large, 413)
        try:
            fid, created = feedback.add_once(u, d, auth_guard=self._member_write_guard(u, by_link))
        except feedback.Refused as e:
            return self.json({'error': str(e), 'code': e.code}, e.status,
                             headers={'Retry-After': str(e.retry)} if e.retry else None)
        if not created:
            return self.json({'ok': True, 'id': fid})
        row = feedback.admin_get(fid)
        if row is None:
            # The report was accepted; an admin deletion/prune after commit cannot make that POST fail.
            return self.json({'ok': True, 'id': fid})
        short = (row['text'] or ('(diagnosis)' if row['diagnosis'] else '(log)'))[:50].replace('\n', ' ')
        jobs.log('feedback from %s' % u['name'])
        notify.send(notify.say('Feedback from %s: %s' % (u['name'], short), '%s 发来反馈：%s' % (u['name'], short)),
                    key='fb-%d' % u['id'], every=3600)
        return self.json({'ok': True, 'id': fid})

    def member_devices(self, method, api, s, u, by_link):
        """docs/phase2-api.md section 2: the app's report (POST device), the list (GET devices), the soft kick
        (POST devices/<id>/revoke, .../unrevoke) and the hard kick (POST devices/kick-others: a new link)."""
        if not devices.on(s):
            return self.json({'error': 'devices are turned off', 'code': 'feature_off'}, 503)
        this = self.headers.get('X-V2V-Device', '').strip().lower()
        if api == 'devices':
            if method != 'GET':
                return self.json({'error': 'GET only', 'code': 'bad_request'}, 405)
            online = (online_all(s) or {}).get(u['id']) or {}
            return self.json({'devices': devices.listing(u['id'], this),
                              'online_ips': online.get('devices', len(online.get('ips', []))) if online else 0,
                              'max_ips': u['max_ips']})
        if method != 'POST':
            return self.json({'error': 'POST only', 'code': 'post_only'}, 405)
        try:
            d = self.body_json(limit=64 << 10)
        except _BadRequest as e:
            return self.json({'error': str(e)[:120], 'code': 'too_large' if 'too large' in str(e) else 'bad_request'},
                             413 if 'too large' in str(e) else 400)
        if api == 'device':
            try:
                revoked = devices.report(u, d, self.client_ip(), auth_guard=self._member_write_guard(u, by_link))
            except devices.Refused as e:
                return self.json({'error': str(e), 'code': e.code}, e.status,
                                 headers={'Retry-After': str(e.retry)} if e.retry else None)
            return self.json({'ok': True, 'revoked': revoked})
        if api == 'devices/kick-others':
            try:
                rid = devices.request_id(d.get('request_id'))
            except devices.Refused as e:
                return self.json({'error': str(e), 'code': 'bad_request'}, 400)
            old = u['sub_token']
            with devices.kick_lock:
                with db.transaction():
                    stale = not self._member_auth_current(u, by_link)
                    busy = 0 if stale or not (by_link and rid) else devices.replay_room()
                    wait = 0 if stale or busy else devices.kick_allowed(u['id'])
                    if not stale and not busy and not wait:
                        keep = this or str(d.get('device_id') or '').strip().lower()
                        cleared = db.rotate_user(u['id'], by_link=by_link)
                        nu = db.user(u['id'])
                        devices.forget_others(u['id'], keep)
                        headers = None if by_link else {'Set-Cookie': self.member_cookie(db.new_member_session(u['id']))}
                if stale:
                    return self.kick_retry(s, old, rid) if by_link else self.json(
                        {'error': 'account credentials changed; retry'}, 409)
                if busy:
                    return self.json({'error': 'too many new links on this server right now; try again shortly',
                                      'code': 'rate_limited'}, 429, headers={'Retry-After': str(busy)})
                if wait:
                    return self.json({'error': 'too many new links, wait an hour', 'code': 'rate_limited'}, 429,
                                     headers={'Retry-After': str(wait)})
                if by_link:
                    devices.remember_kick(old, rid, u['id'], nu['sub_token'], login_cleared=cleared)
            apply_async()
            jobs.log('%s changed their own subscription link (kick other devices)' % nu['name'])
            return self.json(dict({'ok': True, 'sub_url': '%s/s/%s' % (self.base_url(s), nu['sub_token']),
                                   'base': '/s/%s/' % nu['sub_token'] if by_link else ''},
                                  **({'login_cleared': True} if cleared else {})), headers=headers)
        m = re.fullmatch(r'devices/([0-9a-f-]{36})/(revoke|unrevoke)', api)
        if m and devices.UUID_RE.fullmatch(m.group(1)):
            if not devices.set_revoked(u['id'], m.group(1), m.group(2) == 'revoke',
                                       auth_guard=self._member_write_guard(u, by_link)):
                return self.json({'error': 'no such device', 'code': 'not_found'}, 404)
            jobs.log('%s %s a device' % (u['name'], 'revoked' if m.group(2) == 'revoke' else 'restored'))
            return self.json({'ok': True})
        return self.json({'error': 'unknown endpoint', 'code': 'not_found'}, 404)

    def kick_retry(self, s, old_token, rid=None):
        """A kick-others retried on the link that kick ended: the same new link again, if the request_id matches
        and the account still has that link. Anything else gets the usual 404 of an unknown link."""
        if rid is None:
            try:
                rid = self.body_json(limit=64 << 10).get('request_id')
            except _BadRequest:
                return self.not_found()
            if not isinstance(rid, str) or not devices.REQUEST_ID_RE.fullmatch(rid):
                return self.not_found()
        hit = devices.replayed_kick(old_token, rid, with_cleared=True)
        cur = db.user(hit[0]) if hit else None
        if not cur or cur['sub_token'] != hit[1]:
            return self.not_found()
        return self.json(dict({'ok': True, 'sub_url': '%s/s/%s' % (self.base_url(s), cur['sub_token']),
                               'base': '/s/%s/' % cur['sub_token'], 'replayed': True},
                              **({'login_cleared': True} if hit[2] else {})))

    def member_view(self, s, u, *, client=False):
        base = self.base_url(s)
        sub_url = '%s/s/%s' % (base, u['sub_token'])
        # Installer downloads are only served over TLS (route() requires secure_ok), so never emit http:// here.
        dl_url = 'https://' + sub_url[7:] if sub_url.startswith('http://') else sub_url
        now = time.time()
        invitees = members.invitee_index(db.invite_tree(u['id'])) if u['quota_gb'] or not client else {}
        shared = members.given_away(u['id'], now=now, index=invitees)
        nxt = clock.next_reset(u['reset_day'])
        view = {
            'name': u['name'], 'enabled': bool(u['enabled']), 'disabled_reason': u['disabled_reason'],
            'used_up': u['used_up'], 'used_down': u['used_down'], 'quota_gb': u['quota_gb'],
            'quota_eff': members.effective_quota(u, shared=shared),
            'expire_at': u['expire_at'], 'expire_after_days': u['expire_after_days'],
            'expire_day': clock.date_of(u['expire_at']), 'next_reset_day': clock.date_of(nxt),
            # changes whenever this account's subscription would: our app refreshes it at once (logic review O-10)
            'config_version': subscription.config_version(s, u, base),
            'throttled': bool(u['throttled']), 'limit_mbps': db.limit_mbps(u),
            'ai': ai_view(aicheck.latest()),
            'client': client_info(s, dl_url),
            # switches for our own app; an app that finds no key keeps that feature off, so older panels are safe
            'features': {'traffic_rank': s.get('client_traffic_rank') is True,   # a hand-edited backup's "false" stays off
                         'node_status': nodestatus.on(s), 'feedback': feedback.on(s), 'devices': devices.on(s),
                         # peek + feedback/seen (#221) and request_id on POST (#207)
                         'feedback_receipts': feedback.on(s), 'feedback_seen_versions': feedback.on(s),
                         # the member can ask for more data on the member page (an unlimited account has nothing to
                         # ask for): an app tells a member who ran out to do that instead of "contact the admin"
                         'requests': bool(s['member_requests'] and u['quota_gb'])},
            # a paused account's subscription has no servers, so neither does this list
            # the member's own choices change the names (flags) and the order (TCP first): as in the subscription
            **({'nodes': nodestatus.for_member(subscription.with_prefs(s, u), u) if u['enabled'] else []}
               if nodestatus.on(s) else {}),
            **({'feedback_unread': feedback.unread(u['id']),
                'feedback_replies': feedback.unread_replies(u['id'])} if feedback.on(s) else {}),
        }
        if client:
            return view

        # Keep every reservation revocable, even behind a long history of used codes.
        # Reuse the same live rows when calculating capacity and the member's code limit.
        live = db.member_live_invites(u['id'], now) if s['member_invites'] or u['quota_gb'] else []
        invs = []
        if s['member_invites']:
            live_ids = {i['id'] for i in live}
            history = [i for i in db.invites(u['id'], limit=20) if i['id'] not in live_ids]
            invs = live + history[:max(0, 20 - len(live))]
        need_ids = [u['invited_by']]
        for inv in invs:
            need_ids.append(inv.get('inviter'))
            need_ids += (inv.get('used_by') or '').split(',')      # "3,5": every account that used the code
        names = db.user_names_for(need_ids)
        reserved = members.reserved(u['id'], live=live) if u['quota_gb'] else 0
        reg = '%s/%s/' % (base, s['member_path'])
        online = (online_all(s) or {}).get(u['id'])
        if online:
            # The member side never sees whole addresses (devices list, feedback): whoever holds the link would
            # otherwise learn where every other device of the account is, the owner's included.
            online = dict(online, ips=[feedback.mask_ips(str(ip)) for ip in online.get('ips') or ()])
        today = db.local_day(now)
        return {
            **view,
            'extra_gb': members.extra(u), 'max_ips': u['max_ips'],
            'shared_gb': round(shared, 2), 'reserved_gb': reserved,
            'invite_limit_reached': len(live) >= members.MEMBER_PENDING_MAX,
            'capacity': members.capacity(u, now, shared=shared, reserved_gb=reserved) if s['member_invites'] else None,
            'reset_day': u['reset_day'], 'next_reset': nxt, 'created_at': u['created_at'],
            'invited_by': names.get(u['invited_by'], ''), 'has_login': bool(u['login_hash']),
            'sub_url': sub_url, 'import': subscription.import_links(sub_url, s['node_name'] or 'vps2vpn',
                                                                    pin=subscription.link_pin(s, sub_url)),
            'history': db.user_traffic(u['id'], 30, today=today),
            'today': today,
            'requests': db.requests(u['id'])[:10] if s['member_requests'] else [],
            'invites': [members.invite_view(i, names, reg, now=now, inviter=u, shared=shared) for i in invs],
            'invitees': [{'name': x['name'], 'quota_gb': x['invite_deduct'], 'active': members.deducting(x, now)}
                         for x in invitees.get(u['id'], ())],
            'online': online,
            'servers': int(db.allowed_on(u, db.MAIN_SERVER)) + len([x for x in s['servers'] if x.get('info')
                                                                     and x.get('enabled', True) and db.allowed_on(u, x['id'])]),
            'speed_mbps': u['speed_mbps'] or 0, 'throttle_mbps': u['throttle_mbps'] or 0,
            'routing': prefs.view(s, u),     # None: the admin keeps routing to themselves (#468)
        }

    def api_password(self, method, s):
        d = self.body_json()
        if self.rate_limited():          # a session must not become an unlimited guesser of the password
            return self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
        old = str(d.get('old', ''))
        if len(old) > 128 or not secure.check_password(old, s['admin_hash']):
            self._record_fail()
            return self.json({'error': 'current password is wrong'}, 403)
        new = str(d.get('new', ''))
        if len(new) < 8:
            return self.json({'error': 'password must be at least 8 characters'}, 400)
        if len(new) > 128:               # sign-in refuses longer passwords: it would lock the admin out
            return self.json({'error': 'password: 8 to 128 characters'}, 400)
        new_hash = secure.hash_password(new)     # slow: before the transaction, not inside it
        user = str(d.get('username') or s['admin_user']).strip()[:32]
        if not user or any(ord(c) < 32 or ord(c) == 127 for c in user):
            return self.json({'error': 'invalid username'}, 400)
        return self._change_admin_sign_in(s, lambda: db.set_settings(admin_hash=new_hash, admin_user=user))

    def api_check_targets(self, method, s):
        best, res = system.best_target()
        return self.json({'best': best, 'results': res})

    def api_cert(self, method, s):
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        if not self._start_cert(s):
            return self.json({'error': 'certificate renewal already in progress'}, 409)
        return self.json({'ok': True, 'started': s['domain'] or s['public_host']})

    def api_qr(self, method, s):
        text = self.query.get('text', '')
        if not text:
            return self.json({'error': 'text required'}, 400)
        try:
            image = qr.svg(text, scale=5)
        except ValueError:
            return self.json({'error': 'too long for a QR code; copy the link instead'}, 413)
        return self.send(200, image, 'image/svg+xml', {'Cache-Control': 'no-store', 'Content-Security-Policy': _SVG_CSP})

    def api_user_links(self, method, s):
        try:
            uid = int(self.query.get('id', 0))
        except ValueError:
            return self.json({'error': 'invalid user id'}, 400)
        u = db.user(uid)
        if not u:
            return self.json({'error': 'no such user'}, 404)
        sub = '%s/s/%s' % (self.base_url(s), u['sub_token'])
        return self.json({'sub': sub, 'import': subscription.import_links(sub, s['node_name'] or 'vps2vpn',
                                                                         pin=subscription.link_pin(s, sub)),
                          'nodes': [subscription.share_link(n) for n in subscription.nodes(subscription.with_prefs(s, u), u)]})

    def api_restart(self, method, s):
        apply_async(force=True)
        return self.json({'ok': True})

    def api_rules_refresh(self, method, s):
        rules.refresh_in_background(jobs.log)
        return self.json({'ok': True})

    def api_doctor(self, method, s):
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        return self.json({'results': doctor.localized(doctor.run_all(), s['language'])})

    def api_doctor_fix(self, method, s):
        """POST {actions: [...]}: carry out the repairs the health check offered (doctor.REPAIRS). Quick ones are
        done before answering; restarts, certificates, the clock and a reinstall go on in the background."""
        acts = self.body_json().get('actions')
        if not isinstance(acts, list) or not acts or not all(isinstance(a, str) for a in acts):
            return self.json({'error': 'actions: a list of repairs'}, 400)
        acts = list(dict.fromkeys(acts))
        bad = [a for a in acts if a not in doctor.ACTIONS]
        if bad:
            return self.json({'error': 'unknown repair: %s' % bad[0][:40]}, 400)
        done, failed = doctor.carry_out(acts, s, jobs.log, apply_async, self._start_cert)
        return self.json({'ok': not failed, 'done': done, 'failed': failed})

    def _start_cert(self, s):
        host = s['domain'] or s['public_host']
        if not _cert_lock.acquire(blocking=False):
            return False

        def go():
            try:
                certs.issue(host, s['acme_email'], log=jobs.log, proxy=s.get('acme_proxy') or 'auto')
                db.set_settings(cert_status='ok')
                apply_async(force=True)
            except Exception as e:
                db.set_settings(cert_status='failed: %s' % str(e)[:200])
                jobs.log('certificate failed: %s' % e)
            finally:
                _cert_lock.release()
        threading.Thread(target=go, daemon=True).start()
        return True

    def api_upgrade(self, method, s):
        """GET: versions and the last upgrade. POST {action: 'check'}: ask GitHub now; {action: 'start'}: upgrade."""
        if method == 'GET':
            return self.json(upgrade_view(s))
        action = self.body_json().get('action')
        if action == 'check':
            try:
                upgrade.check(jobs.log)
            except (OSError, ValueError) as e:
                return self.json(dict(upgrade_view(s), error='check_failed', detail=str(e)[:200]), 502)
            return self.json(upgrade_view(s))
        if action in ('start', 'all'):
            # 'all': this server, then each joined server in turn (upgradeall.py); with none it is 'start'
            ok, why = (upgradeall.start if action == 'all' else upgrade.start)(s, jobs.log, why='panel')
            if not ok:
                return self.json(dict(upgrade_view(db.settings()), error=why),
                                 409 if why in ('busy', 'up_to_date') else 502 if why == 'check_failed' else 500)
            return self.json(dict(upgrade_view(db.settings()), ok=True))
        return self.json({'error': 'action: check, start or all'}, 400)

    def api_telegram(self, method, s):
        """POST {token?, challenge} -> verify a private chat pairing code before saving."""
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        d = self.body_json()
        if d.get('off'):
            db.set_settings(tg_token='', tg_chat='', tg_verified=False)
            return self.json({'ok': True})
        token = str(d.get('token') or s['tg_token']).strip()
        if not re.fullmatch(r'\d{5,15}:[A-Za-z0-9_-]{30,64}', token):
            return self.json({'error': 'bad_token'}, 400)
        if d.get('link'):
            # the bot's name, for a t.me/<bot>?start=<code> link: one tap in Telegram sends the pairing code
            try:
                return self.json({'bot': notify.bot_name(token)})
            except urllib.error.HTTPError as e:
                return self.json({'error': 'bad_token' if e.code in (401, 404) else 'telegram %d' % e.code}, 400)
            except (OSError, ValueError) as e:
                return self.json({'error': 'cannot reach api.telegram.org: %s' % e}, 502)
        challenge = str(d.get('challenge') or '').strip()
        if not re.fullmatch(r'[0-9a-f]{32}', challenge):
            return self.json({'error': 'pairing_required'}, 400)
        try:
            chat, who = notify.find_chat(token, challenge)
        except urllib.error.HTTPError as e:
            return self.json({'error': 'bad_token' if e.code in (401, 404) else 'telegram %d' % e.code}, 400)
        except OSError as e:
            return self.json({'error': 'cannot reach api.telegram.org: %s' % e}, 502)
        if not chat:
            return self.json({'error': 'no_chat'}, 400)
        # Only this authenticated panel flow confirms ownership of a chat.
        db.set_settings(tg_token=token, tg_chat=chat, tg_verified=True)
        ok = notify.send(notify.say('Alerts are on', '告警已开启'), s=db.settings())
        return self.json({'ok': ok, 'who': who})

    def _password_again(self, s, pw):
        """The admin password typed again, for what a stolen session alone must not do: a backup holds the
        password hash, the 2FA secret and every key; a restore replaces the admin's password and 2FA with the
        backup's (a lasting takeover that skips both). Returns True when it was refused (the answer is sent)."""
        if self.rate_limited():
            self.json({'error': 'too many attempts, wait 10 minutes'}, 429)
            return True
        if not pw or len(pw) > 128 or not secure.check_password(pw, s['admin_hash']):
            self._record_fail()
            self.json({'error': 'current password is wrong', 'password_required': True}, 403)
            return True
        return False

    def api_backup(self, method, s):
        if self._password_again(s, str(self.body_json().get('password', ''))):
            return None
        try:
            data = json.dumps(db.export_all(), ensure_ascii=False, indent=1)
        except ValueError as e:
            return self.json({'error': str(e)}, 413)
        name = 'vps2vpn-backup-%s.json' % time.strftime('%Y%m%d-%H%M')
        return self.send(200, data, 'application/json', {'Content-Disposition': 'attachment; filename=' + name,
                                                         'Cache-Control': 'no-store'})

    def api_restore(self, method, s):
        if method != 'POST':
            return self.json({'error': 'POST only'}, 405)
        # In a header, checked before the (up to 32 MB) backup is read: percent-encoded UTF-8, as a header
        # cannot carry every character of a password as it is.
        if self._password_again(s, urllib.parse.unquote(self.headers.get('X-V2V-Password', ''), errors='replace')):
            return None
        try:
            restore_data(self.body_json(limit=db.BACKUP_MAX), s)
        except (ValueError, KeyError, TypeError, sqlite3.Error) as e:
            return self.json({'error': 'restore failed: %s' % e}, 400)
        return self.json({'ok': True}, headers={'Set-Cookie': self.session_cookie(db.new_session())})


def restore_data(body, s=None):
    """Replace everything with backup `body` (the panel's "Restore", and moving.py's one-step move).
    Raises ValueError (and the others api_restore catches) when the backup is refused; nothing is changed then."""
    s = s or db.settings()
    with cores.replacing_accounts(s), cluster.restoring():
        db.import_all(body)
    db.end_all_sessions()
    db.end_all_member_sessions()
    db.ensure_secrets()    # a backup without some keys (older, or made by hand) gets them now, not at restart
    certs.ensure_self_signed_saved()    # reads the address under the address lock (#163)
    # Restoring is how an owner moves to a new server: the backup's line ports (a moved Reality / TUIC port,
    # the hop range) must be let through this server's firewall too, not only at the next settings save
    system.open_firewall(db.settings())
    # the restored "tune network" setting, applied: otherwise the panel shows it on (or off) while the
    # server's sysctl/BBR stay as they were until it is switched twice
    tune = system.tune_network(db.settings()['tune_network'])
    if tune and tune.startswith('partial'):
        jobs.log('network tuning %s' % tune)
    apply_async(force=True)


_DUMMY = []


def _dummy_hash():
    if not _DUMMY:
        _DUMMY.append(secure.hash_password(secure.token(12)))
    return _DUMMY[0]


# Latest supported account expiry is 9999-12-31 23:59:59 UTC.
# Keep values representable in SQLite and in client calendar/date APIs.
MAX_ACCOUNT_EXPIRE_AT = 253402300799


def _limit_fields(fields):
    return {k: fields[k] for k in ('servers', 'speed_mbps', 'throttle_mbps') if k in fields}


def _account_name(value):
    # Names also appear in a one-line comment in the subscription.
    return re.sub(r'[\x00-\x1f\x7f\x85\u2028\u2029]+', '', str(value or '')).strip()[:32].rstrip()


def user_fields(d):
    out = {}
    try:
        if 'quota_gb' in d:
            q = number(d['quota_gb'], empty=math.nan)
            if not math.isfinite(q) or q > 1e6:     # max(0, nan) would quietly mean "unlimited"
                return 'invalid number'
            if q < 0:                                # -5 typed for 5 would be 0 = unlimited, not 5 GB
                return 'quota must be 0 (unlimited) or more'
            out['quota_gb'] = q
        if 'expire_at' in d:
            expiry = number(d['expire_at'], True)
            if expiry > MAX_ACCOUNT_EXPIRE_AT:
                return 'expire_at is out of supported range'
            out['expire_at'] = max(0, expiry)
        if 'expire_date' in d:            # "usable through" this day, in the panel's time zone (Settings)
            text = str(d['expire_date'] or '').strip()
            if not text:
                out['expire_at'] = 0
            else:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
                    return 'date must look like 2026-12-31'
                try:
                    out['expire_at'] = clock.day_end(text)
                except (ValueError, OverflowError, OSError):
                    return 'date must look like 2026-12-31'
                if not 0 < out['expire_at'] <= MAX_ACCOUNT_EXPIRE_AT:
                    return 'expire_at is out of supported range'
        if 'reset_day' in d:
            out['reset_day'] = number(d['reset_day'], True)
            if not 0 <= out['reset_day'] <= 31:
                return 'reset day must be 1-31 (0 = never)'
        if 'enabled' in d:
            try:
                out['enabled'] = int(as_bool(d['enabled']))
            except ValueError:
                return 'enabled: expected true or false'
        if 'max_ips' in d:
            out['max_ips'] = number(d['max_ips'], True)
            if not 0 <= out['max_ips'] <= 100:
                return 'device limit must be 0-100'
        if 'expire_after_days' in d:
            out['expire_after_days'] = number(d['expire_after_days'], True)
            if not 0 <= out['expire_after_days'] <= 3650:
                return 'days must be 0-3650'
        if 'expire_days' in d and number(d['expire_days'], True):      # batch creation: lifetime from today
            days = number(d['expire_days'], True)
            if not 0 < days <= 3650:
                return 'days must be 0-3650'
            out['expire_at'] = int(time.time() + days * 86400)
        if 'note' in d:
            out['note'] = str(d['note'])[:200]
        for k, label in (('speed_mbps', 'speed limit'), ('throttle_mbps', 'slow-down speed')):
            if k in d:
                v = number(d[k])
                if not math.isfinite(v) or not 0 <= v <= db.MAX_MBPS:
                    return '%s must be 0-%d Mbps' % (label, db.MAX_MBPS)
                out[k] = v
        if 'servers' in d:
            try:
                out['servers'] = db.clean_servers(d['servers'])
            except ValueError as e:
                return str(e)
        name = _account_name(d.get('name'))
        if name:
            out['name'] = name
    except (TypeError, ValueError, OverflowError):
        return 'invalid number'
    return out


HOST_RE = re.compile(r'^(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$')
CUSTOM_LIST_MAX = 10000           # domains per custom direct / proxy / block list


def as_bool(v):
    """A switch from JSON. bool('false') is True, so strings and numbers are read the way they are meant;
    anything else (lists, objects, 'maybe') is refused rather than guessed."""
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in ('true', '1', 'on', 'yes'):
        return True
    if isinstance(v, str) and v.strip().lower() in ('false', '0', 'off', 'no', ''):
        return False
    raise ValueError('expected true or false')


def number(v, whole=False, empty=0):
    """float() / int() of a number from JSON, with null and '' as `empty`. true / false are no numbers:
    int(True) == 1 would quietly move a port to 1 or set a quota of 1 GB. With `whole`, 443.9 is refused, not
    cut to 443 (443.0 from a client that sends every number as a float is 443)."""
    if isinstance(v, bool):
        raise ValueError('expected a number')
    if v is None or v == '':
        return empty
    if whole and isinstance(v, float) and not v.is_integer():     # also inf and nan
        raise ValueError('expected a whole number')
    return int(v) if whole else float(v)


def _own_list_network(item):
    """'203.0.113.7/24' -> '203.0.113.0/24', '198.51.100.9' -> '198.51.100.9/32' (an address or address block in an
    own routing list), else ''."""
    if not re.fullmatch(r'[0-9a-f:.]+(/\d{1,3})?', item) or ('/' not in item and not re.fullmatch(r'[\d.]+|.*:.*', item)):
        return ''
    try:
        return str(ipaddress.ip_network(item, strict=False))
    except ValueError:
        return ''


# A data URL, never a link: the pages' CSP allows images only from the panel itself and data:, and SVG is left out
# (an image that can carry script). 64 KB of image is about 87,400 characters of base64.
BRAND_LOGO_MAX = 87400 + 40
BRAND_LOGO_RE = re.compile(r'data:image/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/]+={0,2}\Z')


def clean_own_list(v, limit):
    """An own routing list (the owner's, or a member's, #468) as entered: text with one entry per line (commas,
    spaces and semicolons work too) or a JSON list. Each entry becomes a domain, "keyword:word" or an address
    block; a duplicate is dropped. Raises ValueError with what is wrong."""
    if isinstance(v, str):
        items = re.split(r'[\s,;]+', v)
    elif v is None or isinstance(v, list):
        items = [str(i) for i in (v or [])]
    else:
        raise ValueError('expected a list')
    clean = []
    for item in items:
        item = item.strip().lower()
        net = _own_list_network(item)
        if net:
            item = net                      # an address block: 203.0.113.0/24, 2001:db8::/32
        elif item.startswith(rules.KEYWORD):
            if not re.fullmatch(r'[a-z0-9._-]{2,63}', item[len(rules.KEYWORD):]):
                raise ValueError('not a keyword: %s' % item[:60])
        else:
            item = re.sub(r'^(https?://)?(\+\.|\*\.|\.)?', '', item).split('/')[0]
        if not item:
            continue
        if not (net or item.startswith(rules.KEYWORD) or HOST_RE.match(item)
                or re.fullmatch(r'[a-z0-9-]{1,63}', item)):
            raise ValueError('not a domain: %s' % item[:60])
        if item not in clean:
            clean.append(item)
    if len(clean) > limit:
        raise ValueError('at most %d domains per list' % limit)
    return clean


def validate_settings(d, s):
    """Check and normalise settings from the panel. Returns a dict of changes or an error string."""
    out = {}
    bools = ('reality_enabled', 'hy2_enabled', 'tuic_enabled', 'hy2_hop', 'block_ads', 'block_bt', 'ai_group', 'block_quic',
             'tune_network', 'ipv6_nodes', 'tcp_first', 'sub_flags', 'sub_compact', 'auto_all_rates',
             'member_enabled', 'member_invites', 'member_requests', 'member_routing', 'monitor_enabled',
             'abuse_guard', 'tg_backup', 'tg_bot', 'ip_limit_pause', 'client_auto_update', 'auto_upgrade',
             'client_traffic_rank', 'client_node_status', 'client_feedback', 'client_devices')
    for k in bools:
        if k in d:
            try:
                out[k] = as_bool(d[k])
            except ValueError:
                return '%s: expected true or false' % k
    for k in ('custom_direct', 'custom_proxy', 'custom_block'):
        if k in d:
            try:
                # room for a whole imported rule set (an old panel's template is ~9000 lines over three lists)
                out[k] = clean_own_list(d[k], CUSTOM_LIST_MAX)
            except ValueError as e:
                return str(e)
    if 'traffic_rate' in d:
        try:
            rate = number(d['traffic_rate'], empty=None)
        except (TypeError, ValueError, OverflowError):
            return 'traffic rate must be 0-100'
        if not db.valid_rate(rate):
            return 'traffic rate must be 0-100'
        out['traffic_rate'] = rate
    if 'language' in d:
        out['language'] = 'en' if d['language'] == 'en' else 'zh'
    if 'member_notice' in d:
        out['member_notice'] = ''.join(c for c in str(d['member_notice']) if c == '\n' or ord(c) >= 32).strip()[:500]
    if 'node_name' in d:
        out['node_name'] = re.sub(r'[\r\n#]', '', str(d['node_name']))[:40] or 'vps2vpn'
    if 'brand_seal' in d:
        seal = ''.join(c for c in str(d['brand_seal'] or '') if ord(c) >= 32 and c not in '\x7f\x85\u2028\u2029').strip()
        out['brand_seal'] = seal[:1]
    if 'brand_logo' in d:
        logo = str(d['brand_logo'] or '').strip()
        if logo and (len(logo) > BRAND_LOGO_MAX or not BRAND_LOGO_RE.match(logo)):
            return 'logo must be a PNG, JPEG, WebP or GIF image of at most 64 KB'
        out['brand_logo'] = logo
    if 'public_host' in d:
        h = str(d['public_host']).strip().strip('[]')
        if not (certs.is_ip(h) or HOST_RE.match(h)):
            return 'server address must be an IP address or a domain name'
        out['public_host'] = h
    if 'domain' in d:
        h = str(d['domain']).strip().lower()
        if h and not HOST_RE.match(h):
            return 'invalid domain name'
        out['domain'] = h
        old_domain = s.get('domain') or ''
        typed = out.get('public_host')
        if h:
            # With a domain, subscriptions and certificates use it. A different address typed alongside an
            # unchanged domain would be dropped without a word: say so instead.
            if h == old_domain and typed and typed.lower() != h:
                return 'a domain is set, so the server address is the domain: clear the domain first to use an IP'
            out['public_host'] = h
        elif old_domain and (not typed or typed.lower() == old_domain.lower()):
            # Domain removed but the address still names it: nothing would point at this server's IP.
            return 'the domain was cleared: enter this server IP as the server address'
    if 'acme_email' in d:
        e = str(d['acme_email']).strip()
        if e and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', e):
            return 'invalid e-mail address'
        out['acme_email'] = e
    if 'cert_mode' in d:
        out['cert_mode'] = 'self' if d['cert_mode'] == 'self' else 'auto'
    if 'acme_proxy' in d:
        v = str(d['acme_proxy'] or '').strip() or 'auto'
        err = certs.proxy_setting_error(v)
        if err:
            return err
        out['acme_proxy'] = v
    if 'reality_target' in d:
        t = str(d['reality_target']).strip().lower()
        if not HOST_RE.match(t):
            return 'camouflage site must be a domain name like www.microsoft.com'
        if t != s.get('reality_target') and _is_private_host(t):
            # REALITY hands every non-client connection to this site; a local one would expose this machine.
            return 'camouflage site must be a public website, not this machine or a private network'
        out['reality_target'] = t
    for k in ('reality_port', 'hy2_port', 'tuic_port'):
        if k in d:
            try:
                p = number(d[k], True)
            except (TypeError, ValueError, OverflowError):
                return 'invalid port'
            if not 1 <= p <= 65535:
                return 'port must be 1-65535'
            out[k] = p
    if 'server_cap_gb' in d:
        try:
            cap = number(d['server_cap_gb'])
        except (TypeError, ValueError, OverflowError):
            return 'invalid number'
        if not math.isfinite(cap) or cap > 1e7:
            return 'invalid number'
        out['server_cap_gb'] = max(0.0, cap)
    if 'server_reset_day' in d:
        try:
            out['server_reset_day'] = number(d['server_reset_day'], True, 1)
        except (TypeError, ValueError, OverflowError):
            return 'invalid number'
        if not 1 <= out['server_reset_day'] <= 31:      # 29-31: the last day in shorter months, as for accounts
            return 'server reset day must be 1-31'
    if 'time_zone' in d:
        tz = clock.valid(d['time_zone'])
        if tz is None:
            return 'unknown time zone (use e.g. UTC+8)'
        out['time_zone'] = tz
    if 'vps_renew_at' in d:
        v = str(d['vps_renew_at'] or '').strip()
        if v:
            try:
                time.strptime(v, '%Y-%m-%d')
            except ValueError:
                return 'date must look like 2026-12-31'
        out['vps_renew_at'] = v
    if 'client_version' in d:
        v = str(d['client_version'] or '').strip().lstrip('vV')
        if v and not re.fullmatch(r'\d+(\.\d+){0,3}', v):
            return 'version must look like 1.2.3'
        out['client_version'] = v
    if 'client_url' in d:
        v = str(d['client_url'] or '').strip()
        if v and not re.fullmatch(r'https?://[^\s<>"]{3,500}', v):
            return 'download link must start with http:// or https://'
        out['client_url'] = v
    if 'client_notes' in d:
        out['client_notes'] = str(d['client_notes'] or '').strip()[:300]
    if 'support_url' in d:
        v = str(d['support_url'] or '').strip()
        if v and not re.fullmatch(subscription.SUPPORT_URL_RE, v):
            return 'support link must start with http://, https:// or tg:// (one line, no spaces)'
        out['support_url'] = v
    if 'sub_update_hours' in d:
        v = d['sub_update_hours']
        try:
            if isinstance(v, bool) or (isinstance(v, float) and not v.is_integer()):
                raise ValueError(v)
            h = int(v)
        except (TypeError, ValueError, OverflowError):
            return 'update interval must be a whole number of hours'
        if not 1 <= h <= 168:
            return 'update interval must be 1-168 hours'
        out['sub_update_hours'] = h
    if 'vps_renew_note' in d:
        out['vps_renew_note'] = str(d['vps_renew_note'] or '').strip()[:40]
    if 'hy2_hop_range' in d:
        try:
            a, b = system.parse_range(str(d['hy2_hop_range']))
        except ValueError as e:
            return str(e)
        out['hy2_hop_range'] = '%d-%d' % (a, b)
    if 'hy2_obfs' in d:
        v = str(d['hy2_obfs']).strip()
        if v == 'random':
            v = secure.token(12)
        # It goes into every subscription and share link: a pasted line break or invisible character would make
        # the server and the apps disagree (Hysteria 2 then fails while Reality still works), a comma would cut
        # Shadowrocket's line. Refused, with the reason, instead of saved.
        if v and not re.fullmatch(r'[A-Za-z0-9._~@%+=^-]{1,64}', v):
            return 'obfuscation password: 1-64 letters, digits or . _ ~ @ % + = ^ -, no spaces'
        out['hy2_obfs'] = v
    if 'hy2_masquerade' in d:
        v = str(d['hy2_masquerade']).strip()
        if not re.fullmatch(r'https://[A-Za-z0-9.-]+(/\S*)?', v):
            return 'masquerade must be an https:// URL'
        if v != s.get('hy2_masquerade') and _is_private_host(urllib.parse.urlsplit(v).hostname):
            # Hysteria 2 proxies every visitor without the password to this URL.
            return 'masquerade must be a public website, not this machine or a private network'
        out['hy2_masquerade'] = v
    merged = dict(s, **out)
    if any(k in out for k in ('reality_port', 'reality_enabled', 'cert_mode')):
        # only when one of these is saved: an install already on such a port can still save other settings
        clash = _reality_port_clash(merged)
        if clash:
            return clash
    return _settings_conflict(merged) or out


def _reality_port_clash(merged):
    """Reality listens on every address of its TCP port. The panel's own helpers listen on 127.0.0.1 ports of their
    own (Xray's API, Hysteria's counters, TUIC's API, Hysteria's sign-in check): Reality on one of them and one of
    the two does not start. TCP 80 is where Let's Encrypt checks the server for a few seconds at each renewal (every
    few days for an IP certificate): Reality on it and every renewal fails (#375). (jobs.change_port avoids them too.)"""
    if not merged['reality_enabled']:
        return None
    port = merged['reality_port']
    inside = {merged.get(k) or d for k, d in (('traffic_api_port', 10085), ('hy2_stats_port', 10086),
                                               ('tuic_api_port', 10087), ('hy2_auth_port', 10088))}
    if port in inside:
        return 'TCP %d is used inside the server (the proxies\' local API); pick another port for Reality' % port
    if port == 80 and merged['cert_mode'] == 'auto':
        return ("TCP 80 is needed for free Let's Encrypt certificates; pick another port for Reality, "
                'or switch certificates to self-signed')
    return None


def _settings_conflict(merged):
    """Pure cross-field constraints, also checked against current state at commit."""
    if not (merged['reality_enabled'] or merged['hy2_enabled'] or merged['tuic_enabled']):
        return 'turn on at least one protocol'
    if merged['hy2_enabled'] and merged['tuic_enabled'] and merged['hy2_port'] == merged['tuic_port']:
        return 'Hysteria 2 and TUIC need different UDP ports'
    if merged['panel_port'] in (merged['reality_port'],) and merged['reality_enabled']:
        return 'the panel already uses that TCP port'
    if merged['hy2_hop'] and merged['hy2_enabled']:
        a, b = system.parse_range(merged['hy2_hop_range'])
        if a <= merged['hy2_port'] <= b:
            return 'Hysteria port must be outside the hopping range'
        if merged['tuic_enabled'] and a <= merged['tuic_port'] <= b:
            return 'TUIC port must be outside the hopping range'
    return None


# --- landing page for people who open their link in a browser ----------------------
LANDING = {
    'zh': {
        'title': '我的订阅', 'used': '已用', 'of': '共', 'unlimited': '不限量', 'expires': '到期', 'never': '永不过期',
        'disabled': '此订阅已停用（流量用完、已到期或被管理员关闭）', 'step1': '第 1 步：装一个 App',
        'step2': '第 2 步：一键导入', 'copy': '复制订阅链接', 'copied': '已复制', 'scan': '手机扫码导入',
        'manual': '未能复制，请长按或选中下方链接，手动复制。', 'other_device': '在另一台设备上扫码', 'more_apps': '其他客户端',
        'chat': '请在浏览器中打开此页，或复制订阅链接到 App 中导入。',
        'miss': '如果 App 没有打开，可能是这台设备上没有安装。可以先安装，或复制订阅链接，在 App 里手动添加。',
        'miss_sr': '小火箭只有苹果设备能用（iPhone、iPad 等）。这台设备请选择其他 App，或把订阅链接发到苹果设备上添加。',
        'apps': [('Windows', 'vps2vpn 客户端（免费，推荐），或 Clash Verge Rev、FlClash'), ('macOS', 'Clash Verge Rev 或 FlClash（免费）'),
                 ('Android', 'FlClash 或 Hiddify（免费）'),
                 ('iPhone / iPad', 'Shadowrocket（小火箭）或 Stash（都要付费），免费的用 Karing')],
        'tip': '导入后打开 App 里的“系统代理”或“VPN/TUN 模式”开关即可。订阅会自动更新，不用重复导入。',
    },
    'en': {
        'title': 'My subscription', 'used': 'Used', 'of': 'of', 'unlimited': 'unlimited', 'expires': 'Expires',
        'never': 'never', 'disabled': 'This subscription is paused (quota used up, expired or turned off).',
        'step1': 'Step 1: install an app', 'step2': 'Step 2: import with one tap', 'copy': 'Copy link',
        'copied': 'Copied', 'scan': 'Scan with your phone',
        'manual': 'Could not copy. Select the link below and copy it manually.', 'other_device': 'Scan on another device', 'more_apps': 'Other apps',
        'chat': 'Open this page in your browser, or copy the subscription link into your app.',
        'miss': 'If the app did not open, it is probably not installed on this device. Install it first, or copy the link and add it inside the app.',
        'miss_sr': 'Shadowrocket only runs on Apple devices (iPhone, iPad and so on). Pick another app here, or send the link to your Apple device.',
        'apps': [('Windows', 'the vps2vpn app (free, recommended), or Clash Verge Rev / FlClash'), ('macOS', 'Clash Verge Rev or FlClash (free)'),
                 ('Android', 'FlClash or Hiddify (free)'),
                 ('iPhone / iPad', 'Shadowrocket or Stash (both paid), or Karing (free)')],
        'tip': 'After importing, switch on "System proxy" or "VPN/TUN mode" in the app. The subscription updates itself.',
    },
}


def _js_str(v):
    """`v` as a JavaScript string literal that is safe inside an inline <script>."""
    return (json.dumps(str(v)).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
            .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))


def landing_page(s, u, sub_url):
    t = LANDING.get(s['language'], LANDING['zh'])
    e = html.escape
    used = u['used_up'] + u['used_down']
    # what this account may really use: plus top-ups, minus what it shared with invitees (as on the member page)
    q_bytes = max(0, members.effective_quota(u) * (1 << 30)) if u['quota_gb'] else None
    quota = fmt_bytes(q_bytes) if q_bytes is not None else t['unlimited']
    pct = (min(100, int(used * 100 / q_bytes)) if q_bytes else 100) if q_bytes is not None else 0
    exp = clock.date_of(u['expire_at']) or t['never']
    links = subscription.import_links(sub_url, s['node_name'] or 'vps2vpn', pin=subscription.link_pin(s, sub_url))
    btns = [('vps2vpn app' if s['language'] == 'en' else 'vps2vpn 客户端', links['vps2vpn']), ('Clash Verge / FlClash', links['clash']), ('Shadowrocket', links['shadowrocket']),
            ('Stash', links['stash']), ('Karing', links['karing']),
            ('Hiddify', links['hiddify']), ('sing-box', links['singbox']), ('v2rayNG', links['v2rayng'])]
    apps = ''.join('<li><b>%s</b>：%s</li>' % (e(a), e(b)) for a, b in t['apps'])
    buttons = ''.join('<a class="btn" href="%s">%s</a>' % (e(href), e(label)) for label, href in btns)
    warn = '<p class="warn">%s</p>' % e(t['disabled']) if not u['enabled'] else ''
    return '''<!doctype html><html lang="%(lang)s"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>%(title)s</title><style>
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--mute:#667085;--acc:#2563eb;--line:#e5e7eb}
@media (prefers-color-scheme:dark){:root{--bg:#0f1218;--card:#171b23;--fg:#e8eaf0;--mute:#98a2b3;--acc:#5b8cff;--line:#2a3140}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:560px;margin:0 auto;padding:24px 16px}.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin:14px 0}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 10px}.mute{color:var(--mute)}.bar{height:8px;border-radius:4px;background:var(--line);overflow:hidden}
.bar i{display:block;height:100%%;background:var(--acc)}.btn{display:block;text-align:center;padding:12px;border-radius:10px;background:var(--acc);color:#fff;text-decoration:none;margin:8px 0;font-weight:600}
button{width:100%%;padding:12px;border-radius:10px;border:1px solid var(--line);background:transparent;color:var(--fg);font:inherit;cursor:pointer}
.qr{display:block;margin:8px auto;width:220px;max-width:100%%;border-radius:8px}.warn{background:#fee4e2;color:#912018;padding:10px;border-radius:8px}
summary{cursor:pointer;font-weight:600;min-height:44px;line-height:44px}main{overflow-wrap:anywhere}ul{padding-left:18px;margin:0}code{word-break:break-all;font-size:12px;color:var(--mute)}</style></head><body><main>
<h1>%(name)s</h1><div class="mute">%(node)s</div>%(warn)s
<div class="card"><div>%(used_l)s %(used)s %(of)s %(quota)s</div><div class="bar"><i style="width:%(pct)d%%"></i></div>
<div class="mute">%(exp_l)s：%(exp)s</div></div>
<details class="card" id="apps" open><summary>%(step1)s</summary><ul>%(apps)s</ul></details>
<div class="card"><h2>%(step2)s</h2><p id="chat" hidden>%(chat)s</p><div id="links">%(buttons)s</div>
<button id="cp">%(copy)s</button><div id="notice" role="status"></div><p><code id="u">%(sub)s</code></p></div>
<details class="card" id="scan" open><summary>%(scan)s</summary><img class="qr" alt="QR" src="%(qr)s"></details>
<p class="mute">%(tip)s</p></main>
<script>
const byId = id => document.getElementById(id);
byId('cp').onclick = async function () {
  this.disabled = true;
  byId('notice').textContent = '';
  let copied = false;
  try {
    await navigator.clipboard.writeText(byId('u').textContent);
    copied = true;
  } catch {
    try {
      const range = document.createRange(), selection = getSelection();
      range.selectNodeContents(byId('u'));
      selection.removeAllRanges();
      selection.addRange(range);
      copied = document.execCommand('copy');
    } catch {}
  } finally {
    byId('notice').textContent = copied ? %(copied)s : %(manual)s;
    this.disabled = false;
  }
};
// an app link does nothing visible when that app is not installed: say so if this page is still in front
document.addEventListener('click', e => {
  const link = e.target.closest('a.btn');
  if (!link) return;
  const apple = /iPhone|iPad|iPod|Macintosh/i.test(navigator.userAgent), wrong = link.protocol === 'shadowrocket:' && !apple;
  byId('notice').textContent = '';
  setTimeout(() => {
    if (document.hidden) return;
    byId('notice').textContent = wrong ? %(miss_sr)s : %(miss)s;
    byId('notice').scrollIntoView({block: 'nearest'});
  }, wrong ? 300 : 2000);
});
(function(){var ua=navigator.userAgent||'',k='v2v-app-opened',tag=%(tag)s,seen=[];
if (/Android|iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1)) {
  byId('apps').open = false;
  byId('scan').open = false;
  const links = byId('links'), more = document.createElement('details'), summary = document.createElement('summary');
  summary.textContent = %(more_apps)s;
  more.appendChild(summary);
  for (const link of Array.from(links.children)) {
    if (!/Android/i.test(ua) || !link.href.startsWith('vps2vpn:')) more.appendChild(link);
  }
  if (!/MicroMessenger|QQ\\//i.test(ua)) byId('u').parentNode.after(more);
  byId('scan').querySelector('summary').textContent = %(other_device)s;
}
if (/MicroMessenger|QQ\\//i.test(ua)) {
  byId('chat').hidden = false;
  byId('links').hidden = true;
}
if(!/Windows/i.test(ua)||/MicroMessenger|QQ\\//i.test(ua))return;
try{seen=JSON.parse(localStorage.getItem(k)||'[]')}catch(e){}if(!Array.isArray(seen))seen=[];if(seen.indexOf(tag)>=0)return;
function took(){stop();try{localStorage.setItem(k,JSON.stringify(seen.concat([tag]).slice(-20)))}catch(e){}}
function vis(){if(document.hidden)took()}var timer=0;
function stop(){clearTimeout(timer);removeEventListener('blur',took);document.removeEventListener('visibilitychange',vis)}
setTimeout(function(){addEventListener('blur',took);document.addEventListener('visibilitychange',vis);timer=setTimeout(stop,5000);
location.href=%(app)s},300)})()</script></body></html>''' % {
        'lang': 'zh-CN' if s['language'] == 'zh' else 'en', 'title': e(t['title']), 'name': e(u['name']),
        'node': e(s['node_name']), 'warn': warn, 'used_l': e(t['used']), 'used': fmt_bytes(used), 'of': e(t['of']),
        'quota': e(quota), 'pct': pct, 'exp_l': e(t['expires']), 'exp': e(exp), 'step1': e(t['step1']),
        'apps': apps, 'step2': e(t['step2']), 'buttons': buttons, 'copy': e(t['copy']), 'sub': e(sub_url),
        'scan': e(t['scan']), 'qr': e('/s/%s/qr.svg' % u['sub_token']), 'tip': e(t['tip']), 'chat': e(t['chat']),
        'more_apps': _js_str(t['more_apps']), 'copied': _js_str(t['copied']), 'manual': _js_str(t['manual']), 'miss': _js_str(t['miss']), 'miss_sr': _js_str(t['miss_sr']), 'other_device': _js_str(t['other_device']),
        # opened on Windows, the page hands the subscription to the vps2vpn app once per browser (as member.js)
        'app': _js_str(links['vps2vpn']), 'tag': _js_str(hashlib.sha256(sub_url.encode()).hexdigest()[:12])}


def serve(port=None, host='::'):
    paths.ensure_dirs()
    s = db.ensure_secrets()
    port = port or s['panel_port']
    ip = None if s['public_host'] else system.public_ip()     # the network, before the address lock
    with certs.address_lock():
        if ip and not db.settings()['public_host']:
            db.set_settings(public_host=ip)
        s = certs.ensure_self_signed_saved()
    if s['setup_done']:
        system.port_hopping(s)
        system.egress_filter(s)      # the boot unit loaded the last file; refresh resolver and ports
    try:
        system.open_firewall(s, startup=True)      # plain iptables rules are lost at reboot: put ours back
    except Exception:
        pass
    tls = TLSContext()
    tls.get()
    try:
        httpd = Server((host, port), Handler, tls)
    except OSError:
        httpd = Server(('0.0.0.0', port), Handler, tls)    # no IPv6 on this machine
    from . import hy2auth
    hy2auth.start(s, jobs.log)         # Hysteria asks it who may log in (#222)
    sched = jobs.Scheduler()
    sched.start()
    stopping = threading.Event()

    def _stop(signum=None, frame=None):
        if stopping.is_set():
            return
        stopping.set()
        sched.stop.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _stop)
        except (ValueError, OSError):
            pass
    jobs.log('vps2vpn %s panel on port %d' % (VERSION, port))
    try:
        httpd.serve_forever()
    finally:
        _stop()
        try:
            httpd.server_close()
        except OSError:
            pass
        try:
            if db.settings()['setup_done']:
                jobs.collect()      # flush traffic counted since the last minute tick
        except Exception:
            pass
        try:
            jobs.HISTORY.save()
        except Exception:
            pass
        db.close()
