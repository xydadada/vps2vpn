"""One command adds a new server (#461).

On the main server the owner presses "Add a server with one command" (or runs `vps2vpn invite-server`). That
makes a one-time invitation (24 hours, used once) and shows one line to paste on the new machine:

    sudo V2V_JOIN='v2vi1.…' bash -c 'bash <(curl -fsSL …/install.sh)'

install.sh installs as usual, then runs `vps2vpn join-main` with the invitation: the new server finishes its own
setup (a random admin password, printed once; no first account, the main server's accounts come by sync) and
hands its join code to the main server over HTTPS pinned to the main server's certificate (the pin is in the
invitation). The main server checks the invitation and adds it exactly as if the owner had pasted the join code.
When the main server cannot reach the new one yet (its cloud firewall), the new server keeps trying every
minute until the invitation expires, so opening the port later is all that is left to do.

The invitation and the pending join live in a small file beside the database, not in the settings: neither
belongs in a backup.
"""
import base64
import hashlib
import http.client
import json
import re
import secrets
import ssl
import threading
import time
import urllib.parse

from . import certs, cluster, db, paths, secure

PREFIX = 'v2vi1.'
LIFE = 24 * 3600
MAX_INVITES = 10
RETRY_EVERY = 60
STATE = paths.VAR + '/join-state.json'
INSTALL_URL = 'https://raw.githubusercontent.com/xydadada/vps2vpn/main/install.sh'
CODE_RE = re.compile(r'v2vi1\.[A-Za-z0-9_-]{20,2000}')
_lock = threading.Lock()


class Refused(Exception):
    """The main server said no for good (unknown or used invitation): trying again cannot help."""


def _load():
    try:
        with open(STATE) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(**changes):
    st = _load()
    st.update(changes)
    for k in [k for k, v in changes.items() if v is None]:
        st.pop(k, None)
    paths.write_atomic(STATE, json.dumps(st), 0o600)
    return st


def _digest(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def _clean_name(name):
    return re.sub(r'[\x00-\x1f\x7f\x85  ]', '', str(name or '')).strip()[:24]


# ---------------------------------------------------------------- main server

def invites(now=None):
    now = now or time.time()
    return [x for x in _load().get('invites') or () if isinstance(x, dict) and x.get('exp', 0) > now]


def make_invite(s, base_url, name=''):
    """A new one-time invitation. Returns (code, command, expires)."""
    crt, _ = certs.current(s.get('domain') or s['public_host'])
    try:
        pin = certs.fingerprint(crt)
    except (OSError, ValueError):
        pin = ''
    if base_url.startswith('http://'):
        base_url = 'https://' + base_url[7:]      # the panel port always speaks HTTPS (see cluster.join_code)
    token = secrets.token_urlsafe(24)
    now = int(time.time())
    name = _clean_name(name)
    with _lock:
        keep = invites(now)[-(MAX_INVITES - 1):]
        _save(invites=keep + [{'h': _digest(token), 'exp': now + LIFE, 'name': name, 'at': now}])
    raw = json.dumps({'u': '%s/%s' % (base_url, s['panel_path']), 't': token, 'p': pin, 'e': now + LIFE, 'n': name},
                     separators=(',', ':'))
    code = PREFIX + base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')
    return code, command(code), now + LIFE


def command(code):
    return "sudo V2V_JOIN='%s' bash -c 'bash <(curl -fsSL %s)'" % (code, INSTALL_URL)


def _find(token, now=None):
    want = _digest(token)
    return next((x for x in invites(now) if secure.hmac_eq(x.get('h', ''), want)), None)


def accept(token, code, name='', log=print):
    """The new server's request (api/node-join): a valid invitation adds it. Returns the server; raises Refused
    (bad or used invitation), ValueError (its join code is damaged, or it cannot be reached: it tries again)."""
    if not isinstance(token, str) or not 16 <= len(token) <= 64 or not isinstance(code, str):
        raise Refused('bad invitation')
    inv = _find(token)
    if inv is None:
        raise Refused('this invitation is unknown, used or expired; make a new one on the main server')
    j = cluster.parse_join_code(code)
    same = next((x for x in db.settings()['servers'] if x.get('key') == j['key'] and x['url'] == j['url']), None)
    if same is None:
        same = cluster.add_server(code, inv.get('name') or _clean_name(name))
        log('server %s joined with a one-command invitation' % same['name'])
    with _lock:
        _save(invites=[x for x in invites() if x.get('h') != inv['h']])
    return same


# ---------------------------------------------------------------- new server

def parse(code):
    code = re.sub(r'\s+', '', code or '')
    if not CODE_RE.fullmatch(code):
        raise ValueError('not a vps2vpn invitation (it starts with v2vi1.)')
    try:
        d = secure.loads_json(secure.b64url_decode(code[len(PREFIX):]))
        url = urllib.parse.urlsplit(d['u'])
        if url.scheme != 'https' or not url.hostname or url.port == 0:
            raise ValueError
        if not isinstance(d['t'], str) or not 16 <= len(d['t']) <= 64:
            raise ValueError
        pin = d.get('p') or ''
        if not isinstance(pin, str) or (pin and not cluster.PIN_RE.fullmatch(pin)):
            raise ValueError
        exp = d.get('e')
        if type(exp) is not int:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError('the invitation is damaged; copy the whole command again')
    return {'url': d['u'].rstrip('/'), 'token': d['t'], 'pin': pin.lower(), 'exp': exp, 'name': _clean_name(d.get('n'))}


def _post(url, pin, body, timeout=40, api='node-join', limit=1 << 16):
    """POST JSON to <url>/api/<api> (the main server's panel); with a pin, its certificate must be exactly that
    one. Returns (status, answer dict)."""
    u = urllib.parse.urlsplit(url)
    if pin:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE           # checked below: the certificate must be the pinned one
    else:
        ctx = ssl.create_default_context()
    conn = http.client.HTTPSConnection(u.hostname, u.port or 443, context=ctx, timeout=timeout)
    try:
        conn.connect()
        if pin and hashlib.sha256(conn.sock.getpeercert(True)).hexdigest() != pin:
            raise ValueError('the main server answered with another certificate; not sending anything')
        conn.request('POST', u.path + '/api/' + api, json.dumps(body),
                     {'Content-Type': 'application/json', 'X-V2V': '1', 'User-Agent': 'vps2vpn-join'})
        r = conn.getresponse()
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError('the answer is larger than expected')
    finally:
        conn.close()
    try:
        ans = json.loads(data)
    except ValueError:
        ans = {}
    return r.status, ans if isinstance(ans, dict) else {}


def own_join_code(s):
    host = s['domain'] or s['public_host']
    h = '[%s]' % host if ':' in host else host
    return cluster.join_code(s, 'https://%s:%d' % (h, s['panel_port']))


def try_join(inv, log=print, post=_post):
    """One try. Returns (joined, message); raises Refused when trying again cannot help."""
    s = db.settings()
    if time.time() > inv['exp']:
        raise Refused('the invitation expired; make a new one on the main server')
    try:
        status, ans = post(inv['url'], inv['pin'], {'t': inv['token'], 'code': own_join_code(s), 'name': s['node_name']})
    except (OSError, ValueError, http.client.HTTPException) as e:
        return False, 'cannot reach the main server: %s' % str(e)[:160]
    if status == 200 and ans.get('ok'):
        return True, ans.get('name') or ''
    if status in (403, 404) or ans.get('final'):
        raise Refused(str(ans.get('error') or 'refused (%d)' % status)[:200])
    return False, str(ans.get('error') or 'HTTP %d' % status)[:200]


def start(code):
    """Remember the invitation: the panel keeps trying (step) until it joins or the invitation expires."""
    inv = parse(code)
    _save(pending=dict(inv, tries=0, error=''), joined=None)
    return inv


def pending():
    p = _load().get('pending')
    return p if isinstance(p, dict) and p.get('token') else None


def status():
    st = _load()
    return {'pending': {k: st['pending'].get(k) for k in ('url', 'exp', 'error', 'tries')} if pending() else None,
            'joined': st.get('joined')}


def step(log=print, post=_post):
    """From the scheduler (and join-main): try the pending join once. Returns 'joined', 'waiting', 'failed' or None."""
    inv = pending()
    if not inv:
        return None
    with _lock:
        try:
            ok, msg = try_join(inv, log, post)
        except Refused as e:
            _save(pending=None, joined={'ok': False, 'error': str(e), 'at': int(time.time())})
            log('joining the main server failed: %s' % e)
            return 'failed'
        if ok:
            host = urllib.parse.urlsplit(inv['url']).hostname
            _save(pending=None, joined={'ok': True, 'main': host, 'name': msg, 'at': int(time.time())})
            log('joined the main server %s as %s' % (host, msg))
            return 'joined'
        _save(pending=dict(inv, tries=inv.get('tries', 0) + 1, error=msg))
        return 'waiting'
