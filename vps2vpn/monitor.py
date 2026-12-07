"""Site monitor: can this server reach the sites people care about, and how fast?

Every 5 minutes the server itself opens GitHub, YouTube, ChatGPT, Google, X and Telegram over IPv4 and
IPv6 and times each step (DNS, TCP connect, TLS, first byte). ChatGPT's trace page also reveals the region
the site sees, which tells you whether it will let your users in. A small Cloudflare download measures
the server's own bandwidth. The last 288 rounds (24 hours) are kept.
"""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time

from . import paths

TARGETS = [
    # id, label, host, path
    ('github', 'GitHub', 'github.com', '/'),
    ('youtube', 'YouTube', 'www.youtube.com', '/generate_204'),
    ('chatgpt', 'ChatGPT', 'chatgpt.com', '/cdn-cgi/trace'),
    ('google', 'Google', 'www.google.com', '/generate_204'),
    ('x', 'X', 'x.com', '/'),
    ('telegram', 'Telegram', 'api.telegram.org', '/'),
]
SPEED_URL = ('speed.cloudflare.com', '/__down?bytes=%d')
SPEED_BYTES = 4 << 20
SPEED_EVERY = 3600
KEEP = 288
MAX_TIME = 253402300799  # Last second of year 9999, also used by traffic history.
FILE = paths.VAR + '/monitor.json'
# ChatGPT refuses these regions (OpenAI's list of unsupported countries includes them)
BLOCKED_REGIONS = {'CN', 'HK', 'MO', 'RU', 'IR', 'KP', 'SY', 'CU', 'BY', 'VE'}

_lock = threading.Lock()
_run_lock = threading.Lock()
_hist = None
ROUND_SECONDS = 20
PROBE_WORKERS = 12          # a stuck resolver cannot add another batch on every five-minute round
_worker_lock = threading.Lock()
_workers = {}              # stable target/family key -> identity of the actually living worker
_SPEED_WORKER = ('speed',)


def _ms(t0):
    return round((time.perf_counter() - t0) * 1000, 1)


PROBE_HEADER_MAX = 16384
_STATUS_RE = re.compile(r'^HTTP/\d+(?:\.\d+)?[ \t]+(\d{3})(?:[ \t].*)?$')


def _budget(seconds):
    """One monotonic deadline for every step of a probe: a socket wait never gets more than what is left."""
    end = time.monotonic() + seconds

    def left():
        rest = end - time.monotonic()
        if rest <= 0:
            raise socket.timeout('probe deadline exceeded')
        return rest
    return left


def _recv(sock, left, size=4096):
    if left is not None:
        sock.settimeout(left())
    return sock.recv(size)


def _read_probe_headers(tls, first, left=None):
    """Read until the final HTTP response headers end, skipping interim 1xx blocks (bounded to 16 KB)."""
    buf = first
    pos = 0
    for _ in range(16):
        end = buf.find(b'\r\n\r\n', pos)
        while end < 0:
            if len(buf) - pos >= PROBE_HEADER_MAX:
                raise ValueError('HTTP response headers too large')
            more = _recv(tls, left)
            if not more:
                raise ValueError('incomplete HTTP headers')
            buf += more
            end = buf.find(b'\r\n\r\n', pos)
        if end - pos > PROBE_HEADER_MAX:
            raise ValueError('HTTP response headers too large')
        line = buf[pos:end].split(b'\r\n', 1)[0].decode('latin-1')
        m = _STATUS_RE.match(line)
        if not m:
            raise ValueError('invalid HTTP status line')
        status = int(m.group(1))
        pos = end + 4
        if not (100 <= status < 200):
            return status, buf[pos:]
    raise ValueError('too many interim HTTP responses')


_DEFAULT_SSL_CTX_FN = ssl.create_default_context
_ssl_ctx_lock = threading.Lock()
_ssl_ctx_cached = None


def _ssl_context():
    """Reuse one thread-safe default SSLContext instead of reloading the CA bundle on every probe."""
    global _ssl_ctx_cached
    if ssl.create_default_context is not _DEFAULT_SSL_CTX_FN:
        return ssl.create_default_context()
    ctx = _ssl_ctx_cached
    if ctx is None:
        with _ssl_ctx_lock:
            ctx = _ssl_ctx_cached
            if ctx is None:
                ctx = _ssl_ctx_cached = _DEFAULT_SSL_CTX_FN()
    return ctx


def probe(host, path, family, timeout=8):
    """One HTTPS request with per-step timings. Never raises.

    Connect, TLS, the request and every read share one `timeout` budget. The system resolver cannot be
    cancelled; a resolver that hangs keeps its worker, and run_once's bounded worker slots cap how many."""
    r = {'ok': False}
    t0 = time.perf_counter()
    sock = tls = None
    try:
        infos = socket.getaddrinfo(host, 443, family, socket.SOCK_STREAM)
        left = _budget(max(0.001, timeout - (time.perf_counter() - t0)))
        r['dns'] = _ms(t0)
        addrs = list(dict.fromkeys(info[4][:2] for info in infos))
        if not addrs:
            raise ValueError('no address')
        t1 = time.perf_counter()
        # A name often has several addresses and clients move on when one is down (#320). Each try gets
        # an equal share of what is left of the budget, so one dead address cannot use it all up.
        for i, addr in enumerate(addrs):
            r['ip'] = addr[0]
            try:
                sock = socket.create_connection(addr, timeout=left() / (len(addrs) - i))
                break
            except OSError:
                if i == len(addrs) - 1:
                    raise
        r['connect'] = _ms(t1)
        t2 = time.perf_counter()
        sock.settimeout(left())
        ctx = _ssl_context()
        tls = ctx.wrap_socket(sock, server_hostname=host)
        sock = None
        r['tls'] = _ms(t2)
        t3 = time.perf_counter()
        method = 'HEAD' if path == '/' else 'GET'
        tls.settimeout(left())
        tls.sendall(('%s %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\nAccept: */*\r\nConnection: close\r\n\r\n'
                     % (method, path, host)).encode())
        first = _recv(tls, left)
        if not first:
            raise ValueError('empty HTTP response')
        r['ttfb'] = _ms(t3)
        status, body = _read_probe_headers(tls, first, left)
        r['status'] = status
        r['ok'] = 200 <= status < 500 and status != 403
        if path.endswith('/trace'):
            while len(body) < 16384:
                more = _recv(tls, left)
                if not more:
                    break
                body += more
            for kv in body.decode('latin-1').splitlines():
                if kv.startswith('loc='):
                    r['loc'] = kv[4:].strip()
        r['total'] = _ms(t0)
    except (OSError, ValueError, IndexError) as e:
        r['error'] = (type(e).__name__ + ': ' + str(e))[:120]
        r['total'] = _ms(t0)
    finally:
        for s_obj in (tls, sock):
            if s_obj is not None:
                try:
                    s_obj.close()
                except OSError:
                    pass
    return r


def speed(timeout=20):
    host, path = SPEED_URL
    t0 = time.perf_counter()
    got = 0
    sock = tls = response = None
    left = _budget(timeout)
    try:
        sock = socket.create_connection((host, 443), timeout=left())
        sock.settimeout(left())
        tls = _ssl_context().wrap_socket(sock, server_hostname=host)
        sock = None
        tls.settimeout(left())
        tls.sendall(('GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: vps2vpn\r\n'
                     'Accept-Encoding: identity\r\nConnection: close\r\n\r\n'
                     % (path % SPEED_BYTES, host)).encode())
        response = http.client.HTTPResponse(tls)
        tls.settimeout(left())
        response.begin()
        if response.status != 200:
            raise ValueError('speed endpoint returned HTTP %d' % response.status)
        if response.getheader('Content-Encoding', 'identity').strip().lower() != 'identity':
            raise ValueError('compressed speed response is not a payload measurement')
        if response.length is not None and response.length != SPEED_BYTES:
            raise ValueError('speed response Content-Length does not match requested bytes')
        first_byte_at = None
        while got < SPEED_BYTES and time.perf_counter() - t0 < timeout:
            tls.settimeout(left())     # a trickle of small reads cannot outlive the budget
            chunk = response.read(min(65536, SPEED_BYTES - got))
            if not chunk:
                break
            if first_byte_at is None:
                first_byte_at = time.perf_counter()
            got += len(chunk)
        if got != SPEED_BYTES:
            raise ValueError('incomplete speed download (%d/%d bytes)' % (got, SPEED_BYTES))
        if response.length is None:
            tls.settimeout(min(left(), 1.0))
        if response.length is None and response.read(1):
            raise ValueError('speed endpoint sent extra payload')
        dt = max(time.perf_counter() - (first_byte_at or t0), 0.001)
        return {'ok': True, 'bytes': got, 'mbps': round(got * 8 / dt / 1e6, 1), 'at': int(time.time())}
    except (OSError, ValueError, http.client.HTTPException) as e:
        return {'ok': False, 'bytes': got, 'error': str(e)[:120], 'at': int(time.time())}
    finally:
        if response is not None:
            response.close()
        for s_obj in (tls, sock):
            if s_obj is not None:
                try:
                    s_obj.close()
                except OSError:
                    pass


def has_ipv6():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.connect(('2606:4700:4700::1111', 53))
            ip = s.getsockname()[0].split('%', 1)[0]
            return ipaddress.ip_address(ip).is_global
    except (OSError, ValueError):
        return False


def _recent_speed(now):
    """The newest speed measurement if it succeeded and is younger than SPEED_EVERY, else None.
    A failed measurement ({'ok': False}) is never reused, so one bad round does not stick for an hour."""
    with _lock:
        h = _load()
        for item in reversed(h):
            sp = item.get('speed')
            if not sp:
                continue
            at = sp.get('at', item.get('at', 0))
            if sp.get('ok') is True and 0 <= now - at < SPEED_EVERY:
                return sp
            return None
    return None


def _start_worker(key, fn, args, publish):
    """No queue: a living task owns its key until its real finally, even after its round expires."""
    token = object()
    with _worker_lock:
        if key in _workers:
            return None
        if key != _SPEED_WORKER and sum(k != _SPEED_WORKER for k in _workers) >= PROBE_WORKERS:
            return None
        _workers[key] = token

    def release():
        with _worker_lock:
            if _workers.get(key) is token:
                del _workers[key]

    def go():
        try:
            try:
                result = fn(*args)
            except Exception as e:
                result = {'ok': False, 'error': 'WorkerError: ' + type(e).__name__}
            publish(result)
        finally:
            release()

    try:
        worker = threading.Thread(target=go, args=(), daemon=True)
        worker.start()
    except BaseException:
        release()                       # a thread that could not start owns no resource
        raise
    return worker


def run_once(force_speed=False):
    deadline = time.monotonic() + ROUND_SECONDS
    v6 = has_ipv6()
    now = int(time.time())
    results = {}
    res_lock = threading.Lock()
    accepting = [True]
    threads = []
    cached_speed = None if force_speed else _recent_speed(now)
    measured_speed = [cached_speed or {'ok': False, 'error': 'Timeout: speed deadline exceeded', 'at': now}]

    def publish(key, value):
        with res_lock:
            if not accepting[0] or time.monotonic() > deadline:
                return                  # a late result belongs to neither this history nor a later round
            if key == _SPEED_WORKER:
                measured_speed[0] = value
            else:
                results[key] = value

    def start(key, fn, args, result_key):
        try:
            worker = _start_worker(key, fn, args, lambda value: publish(result_key, value))
        except Exception:
            return 'WorkerError: could not start probe'
        if worker is None:
            return 'Busy: a previous probe is still running or worker capacity is full'
        threads.append(worker)
        return None

    for tid, label, host, path in TARGETS:
        for fam, tag in ((socket.AF_INET, '4'), (socket.AF_INET6, '6')):
            if tag == '6' and not v6:
                continue
            result_key = tid + '/' + tag
            results[result_key] = {'ok': False, 'error': 'Timeout: probe deadline exceeded'}
            error = start(('site', tid, tag), probe, (host, path, fam), result_key)
            if error:
                results[result_key] = {'ok': False, 'error': error}
    if cached_speed is None:
        error = start(_SPEED_WORKER, speed, (), _SPEED_WORKER)
        if error:
            measured_speed[0] = {'ok': False, 'error': error, 'at': now}
    for th in threads:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        th.join(remaining)              # all site and speed workers share one parent-round budget
    # snapshot: a probe thread still running past the deadline must not mutate what we store/serialise
    with res_lock:
        accepting[0] = False
        snap = dict(results)
        sp = measured_speed[0]
    entry = {'at': now, 'v6': v6, 'sites': snap, 'speed': sp}
    loc = (snap.get('chatgpt/4') or {}).get('loc') or (snap.get('chatgpt/6') or {}).get('loc')
    if loc:
        entry['region'] = loc
        entry['chatgpt_region_ok'] = loc.upper() not in BLOCKED_REGIONS
    _append(entry)
    return entry


def _measurement(value):
    # Comparison avoids arbitrary JSON integers overflowing a float conversion.
    return type(value) in (int, float) and 0 <= value < (1 << 63)


def _timestamp(value):
    return type(value) is int and 0 <= value <= MAX_TIME


def _region(value):
    return isinstance(value, str) and len(value) == 2 and value.isascii() and value.isalpha()


def _clean_probe(value):
    if not isinstance(value, dict) or type(value.get('ok')) is not bool:
        return None
    if value['ok'] and not _measurement(value.get('total')):
        return None
    result = {'ok': value['ok']}
    for key in ('total', 'dns', 'connect', 'tls', 'ttfb'):
        if _measurement(value.get(key)):
            result[key] = value[key]
    status = value.get('status')
    if type(status) is int and (status == 0 or 100 <= status <= 599):
        result['status'] = status
    if isinstance(value.get('ip'), str) and len(value['ip']) <= 64:
        result['ip'] = value['ip']
    if _region(value.get('loc')):
        result['loc'] = value['loc']
    if isinstance(value.get('error'), str):
        result['error'] = value['error'][:120]
    return result


def _clean_speed(value, at):
    if not isinstance(value, dict) or type(value.get('ok')) is not bool:
        return None
    if not _timestamp(value.get('at', at)):
        return None
    if value['ok'] and not _measurement(value.get('mbps')):
        return None
    result = {'ok': value['ok']}
    if 'at' in value:
        result['at'] = value['at']
    if value['ok']:
        result['mbps'] = value['mbps']
    if type(value.get('bytes')) is int and _measurement(value['bytes']):
        result['bytes'] = value['bytes']
    if isinstance(value.get('error'), str):
        result['error'] = value['error'][:120]
    return result


def _clean_history_entry(item):
    """Keep usable samples, but only expose fields with the monitor's scalar schema."""
    if not isinstance(item, dict) or not _timestamp(item.get('at')):
        return None
    if not isinstance(item.get('sites'), dict):
        return None
    sites = {}
    for key, value in item['sites'].items():
        cleaned = _clean_probe(value)
        if isinstance(key, str) and cleaned is not None:
            sites[key] = cleaned
    if item['sites'] and not sites:
        return None
    result = {'at': item['at'], 'sites': sites}
    if type(item.get('v6')) is bool:
        result['v6'] = item['v6']
    if _region(item.get('region')):
        result['region'] = item['region']
        if type(item.get('chatgpt_region_ok')) is bool:
            result['chatgpt_region_ok'] = item['chatgpt_region_ok']
    if 'speed' in item:
        cleaned = _clean_speed(item['speed'], item['at'])
        if cleaned is not None or item['speed'] is None:
            result['speed'] = cleaned
        elif not sites:
            return None  # A corrupt speed-only row has no usable measurement.
    return result


def _cache_int(text):
    # Even a digit string beyond Python's int limit must only invalidate its field.
    return int(text) if len(text) <= 19 else None


def _load():
    global _hist
    if _hist is None:
        try:
            with open(FILE, encoding='utf-8') as f:
                saved = json.load(f, parse_int=_cache_int)
            # A valid JSON object is still a corrupt history file. Slicing it
            # used to raise KeyError, taking the panel's monitor API down.
            if not isinstance(saved, list):
                raise ValueError('monitor history must be an array')
            _hist = [cleaned for item in saved[-KEEP:]
                     if (cleaned := _clean_history_entry(item)) is not None]
        except (OSError, ValueError):
            _hist = []
    return _hist


def _append(entry):
    entry = _clean_history_entry(entry)
    if entry is None:
        return
    with _lock:
        h = _load()
        h.append(entry)
        del h[:-KEEP]
        try:
            paths.write_atomic(FILE, json.dumps(h, separators=(',', ':'), allow_nan=False), 0o600)
        except OSError:
            pass


def history():
    with _lock:
        return list(_load())


UNMEASURED = ('Busy:', 'WorkerError:')


def _median(values):
    n = len(values)
    if not n:
        return None
    mid = n // 2
    return values[mid] if n % 2 else (values[mid - 1] + values[mid]) / 2


def _unmeasured(x):
    return not x['ok'] and str(x.get('error', '')).startswith(UNMEASURED)


def summary(now=None):
    """Latest round plus per-site 24 h availability and median latency, for the panel.

    Only rounds from the last 24 hours count (#333): after the monitor was off for a day, the kept
    rounds are old and say nothing about today."""
    h = history()
    if not h:
        return {'latest': None, 'sites': [], 'history': []}
    last = h[-1]
    since = (time.time() if now is None else now) - 86400
    h = [e for e in h if e['at'] >= since]
    sites = []
    for tid, label, host, _ in TARGETS:
        row = {'id': tid, 'label': label, 'host': host}
        for tag in ('4', '6'):
            # A probe that never ran (its worker still busy, or failed to start) says nothing about the site:
            # not counted as an outage, not drawn as a gap.
            seq = [x for e in h if (x := e['sites'].get(tid + '/' + tag)) and not _unmeasured(x)]
            if not seq:
                continue
            ok = [x for x in seq if x['ok']]
            lat = sorted(x['total'] for x in ok)
            row['v' + tag] = {'now': last['sites'].get(tid + '/' + tag), 'uptime': round(len(ok) / len(seq), 4),
                              'median_ms': _median(lat),
                              'spark': [x['total'] if x['ok'] else None for x in seq[-48:]]}
        sites.append(row)
    return {'latest': {k: last.get(k) for k in ('at', 'v6', 'region', 'chatgpt_region_ok', 'speed')}, 'sites': sites,
            'speed_history': [[e['at'], (e.get('speed') or {}).get('mbps')] for e in h[-96:]]}


def run_in_background(log=print, with_speed=False):
    """Return whether the monitor job was accepted, not merely requested.

    Reserve before spawning: the scheduler must know when a forced-speed
    request was skipped and retry it instead of consuming its hourly slot.
    """
    if not _run_lock.acquire(blocking=False):
        return False

    def go():
        try:
            e = run_once(force_speed=with_speed)
            unmeasured = [k for k, v in e['sites'].items() if not v['ok'] and k.endswith('/4')
                          and _unmeasured(v)]
            down = [k for k, v in e['sites'].items() if not v['ok'] and k.endswith('/4') and k not in unmeasured]
            if down:
                log('monitor: cannot reach %s' % ', '.join(k.split('/')[0] for k in down))
            if unmeasured:
                log('monitor: %d probes not measured (local worker capacity/start failure)' % len(unmeasured))
        except Exception as ex:          # never take the scheduler down
            log('monitor error: %r' % ex)
        finally:
            _run_lock.release()

    try:
        threading.Thread(target=go, daemon=True, name='monitor').start()
    except Exception:
        _run_lock.release()
        raise
    return True


if __name__ == '__main__':
    print(json.dumps(run_once(), indent=1))
