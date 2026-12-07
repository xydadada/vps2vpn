"""Moving the main server to another machine in one step (#462).

On the old server the owner presses "Move to a new server" (or runs `vps2vpn move-ticket`). That makes a
one-time ticket (2 hours, used once) and one line to paste on the new machine:

    sudo V2V_PANEL_PORT=<this port> V2V_MOVE='v2vm1.…' bash -c 'bash <(curl -fsSL …/install.sh)'

The same panel port keeps every subscription link's port. install.sh installs as usual, then runs
`vps2vpn move-from` with the ticket: the new panel fetches the whole backup straight from the old one over HTTPS
pinned to the old one's certificate (the pin is in the ticket; the backup holds every key and never passes
through the owner's computer), restores it exactly as the panel's "Restore" does, and tells the old one it is
done (step()).

From then on the old server is "moved" (moved()): it no longer syncs the joined servers (the new main server
does, with the same identity) and sends no Telegram messages, so nothing is done twice. Without a domain the
links name the old address, so the old server sends every subscription and member-page request on to the new
address (a redirect the apps follow) and counts who still comes, so the owner knows when it is safe to switch it
off. With a domain only the DNS changes; the new panel asks for its certificate as soon as the name points to it.
"""
import base64
import hashlib
import json
import re
import secrets
import socket
import threading
import time
import urllib.parse

from . import certs, db, joining, paths, secure

PREFIX = 'v2vm1.'
LIFE = 2 * 3600
STATE = paths.VAR + '/move-state.json'
CODE_RE = re.compile(r'v2vm1\.[A-Za-z0-9_-]{20,2000}')
SEEN_DAYS = 3
_lock = threading.Lock()
_seen = {}                 # on the old server: subscription token -> last time it was sent on (in memory)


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


# ---------------------------------------------------------------- old server

def make_ticket(s, base_url):
    """Returns (code, command, expires). One ticket at a time: a new one replaces the last."""
    crt, _ = certs.current(s.get('domain') or s['public_host'])
    try:
        pin = certs.fingerprint(crt)
    except (OSError, ValueError):
        pin = ''
    if base_url.startswith('http://'):
        base_url = 'https://' + base_url[7:]
    token = secrets.token_urlsafe(24)
    exp = int(time.time()) + LIFE
    with _lock:
        _save(ticket={'h': _digest(token), 'exp': exp})
    raw = json.dumps({'u': '%s/%s' % (base_url, s['panel_path']), 't': token, 'p': pin, 'e': exp,
                      'port': s['panel_port']}, separators=(',', ':'))
    code = PREFIX + base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')
    cmd = "sudo V2V_PANEL_PORT=%d V2V_MOVE='%s' bash -c 'bash <(curl -fsSL %s)'" % (s['panel_port'], code,
                                                                                  joining.INSTALL_URL)
    return code, cmd, exp


def _ticket(token, now=None):
    t = _load().get('ticket')
    if not isinstance(t, dict) or not isinstance(token, str) or not 16 <= len(token) <= 64:
        return None
    if t.get('exp', 0) <= (now or time.time()) or not secure.hmac_eq(t.get('h', ''), _digest(token)):
        return None
    return t


def export(token, host, client_ip):
    """The new server asks for the backup (api/move-export). Returns the backup; raises PermissionError."""
    with _lock:
        t = _ticket(token)
        if t is None or t.get('exported'):
            raise PermissionError('this move ticket is unknown, used or expired; make a new one on the old server')
        data = db.export_all()
        new_host = host if isinstance(host, str) and _public_address(host) else client_ip
        _save(ticket=dict(t, exported=int(time.time()), to=new_host))
    return data


def finish(token):
    """The new server restored the backup (api/move-done): from now on this one is "moved"."""
    with _lock:
        t = _ticket(token)
        if t is None or not t.get('exported'):
            raise PermissionError('unknown move ticket')
        _save(ticket=None, moved={'to': t['to'], 'at': int(time.time())})
        _seen.clear()
    return t['to']


def moved():
    """{'to': new address, 'at': time} once this server handed over to a new main server, else None."""
    m = _load().get('moved')
    return m if isinstance(m, dict) and m.get('to') else None


def undo():
    """The owner moved back (or the move was a mistake): this server works as before."""
    _save(moved=None, ticket=None)


def redirect(s, path, query, secure_req):
    """Where a subscription / member-page request goes once moved without a domain, or None."""
    m = moved()
    if not m or s.get('domain'):
        return None
    tok = re.match(r'/(?:s|sub|import)/([A-Za-z0-9_-]{16,64})', path)
    if tok:
        _seen[tok.group(1)] = time.time()
    host = m['to']
    h = '[%s]' % host if ':' in host else host
    return '%s://%s:%d%s%s' % ('https' if secure_req else 'http', h, s['panel_port'], path,
                               ('?' + query) if query else '')


def still_coming():
    """Accounts whose apps fetched from this (old) address in the last SEEN_DAYS days."""
    cut = time.time() - SEEN_DAYS * 86400
    return sum(1 for t in list(_seen.values()) if t > cut)


def view():
    m = moved()
    t = _load().get('ticket')
    return {'moved': dict(m, still=still_coming()) if m else None,
            'ticket': {'exp': t.get('exp'), 'exported': bool(t.get('exported'))} if isinstance(t, dict) else None}


def _public_address(host):
    try:
        import ipaddress
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return False


# ---------------------------------------------------------------- new server

def parse(code):
    code = re.sub(r'\s+', '', code or '')
    if not CODE_RE.fullmatch(code):
        raise ValueError('not a vps2vpn move ticket (it starts with v2vm1.)')
    try:
        d = secure.loads_json(secure.b64url_decode(code[len(PREFIX):]))
        url = urllib.parse.urlsplit(d['u'])
        if url.scheme != 'https' or not url.hostname or url.port == 0:
            raise ValueError
        if not isinstance(d['t'], str) or not 16 <= len(d['t']) <= 64:
            raise ValueError
        pin = d.get('p') or ''
        if not isinstance(pin, str) or (pin and not re.fullmatch(r'[0-9a-fA-F]{64}', pin)):
            raise ValueError
        if type(d.get('e')) is not int or type(d.get('port')) is not int or not 1 <= d['port'] <= 65535:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError('the move ticket is damaged; copy the whole command again')
    return {'url': d['u'].rstrip('/'), 'token': d['t'], 'pin': pin.lower(), 'exp': d['e'], 'port': d['port']}


def start(code):
    t = parse(code)
    _save(pending=dict(t, error=''), done=None)
    return t


def pending():
    p = _load().get('pending')
    return p if isinstance(p, dict) and p.get('token') else None


def status():
    st = _load()
    return {'pending': {k: st['pending'].get(k) for k in ('url', 'exp', 'error')} if pending() else None,
            'done': st.get('done')}


def step(log=print, post=None, restore=None):
    """In the new server's panel: fetch the backup, restore it, tell the old server. Returns 'done', 'waiting',
    'failed' or None."""
    post = post or joining._post
    t = pending()
    if not t:
        return None
    with _lock:
        if time.time() > t['exp']:
            _save(pending=None, done={'ok': False, 'error': 'the move ticket expired; make a new one on the old server'})
            return 'failed'
        s = db.settings()
        try:
            status, data = post(t['url'], t['pin'], {'t': t['token'], 'host': s['public_host']}, timeout=120,
                                api='move-export', limit=db.BACKUP_MAX)
        except (OSError, ValueError) as e:
            _save(pending=dict(t, error='cannot reach the old server: %s' % str(e)[:160]))
            return 'waiting'
        if status != 200 or data.get('format') != 'vps2vpn-backup-1':
            err = str(data.get('error') or 'HTTP %d' % status)[:200]
            if status in (403, 404):
                _save(pending=None, done={'ok': False, 'error': err})
                return 'failed'
            _save(pending=dict(t, error=err))
            return 'waiting'
        try:
            if restore is None:
                from .web import restore_data as restore
            restore(data)
        except Exception as e:           # a refused backup changes nothing here; the old server is untouched
            _save(pending=None, done={'ok': False, 'error': 'restore failed: %s' % str(e)[:200]})
            log('moving here failed: restore: %s' % e)
            return 'failed'
        try:
            import os
            from .web import SETUP_TOKEN_FILE
            os.unlink(SETUP_TOKEN_FILE)  # set up by the backup: the first-time setup link must not stay valid
        except OSError:
            pass
        users = len(data.get('users') or ())
        servers = len((data.get('settings') or {}).get('servers') or ())
        told, st2 = '', 0
        for _ in range(3):
            try:
                st2, _ans = post(t['url'], t['pin'], {'t': t['token']}, api='move-done')
                if st2 == 200:
                    break
                told = 'HTTP %d' % st2
            except (OSError, ValueError) as e:
                told = str(e)[:120]
            time.sleep(2)
        else:
            log('moved here, but the old server could not be told (%s): stop its syncing by switching it off' % told)
        _save(pending=None, done={'ok': True, 'users': users, 'servers': servers, 'at': int(time.time()),
                                  'old_told': not told or st2 == 200})
        log('moved here from %s: %d accounts, %d joined servers' % (urllib.parse.urlsplit(t['url']).hostname, users, servers))
        return 'done'


def awaiting_dns(s):
    """Moved here with a domain whose certificate is not ours yet: True once the DNS points here (ask now)."""
    d = _load().get('done')
    if not isinstance(d, dict) or not d.get('ok') or time.time() - d.get('at', 0) > 7 * 86400:
        return False
    return bool(s.get('domain')) and not certs.trusted(s['domain']) and domain_points_here(s)


def domain_points_here(s):
    """Whether the panel's domain already resolves to this server's address (after the owner changed the DNS)."""
    if not s.get('domain') or not s.get('public_host'):
        return False
    try:
        found = {a[4][0] for a in socket.getaddrinfo(s['domain'], None)}
    except OSError:
        return False
    return s['public_host'] in found or (s.get('public_ipv6') or '') in found
