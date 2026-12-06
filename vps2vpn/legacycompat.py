"""Moving over from another panel: its apps keep logging in the old way until they fetch a vps2vpn subscription.

Apps that still hold the old panel's subscription send what that panel gave them: many panels hand Hysteria 2 the
bare password (no account name), keep their own TUIC uuid/password per account, and pin their own self-signed
certificate. This file lets those logins in alongside vps2vpn's own until every app has refreshed once; then the
owner deletes the file (or turns it off in the panel) and nothing here does anything.

/etc/vps2vpn/legacy-compat.json (root only, 0600), all keys optional; tools/legend_import.py --compat-out writes it:
    {"hy2_bare": true,                       # Hysteria 2: the bare password (old apps) is accepted too
     "tuic": {"<account uuid>": {"uuid": "...", "password": "..."}},   # each account's old TUIC login
     "cert": {"crt": "/etc/vps2vpn/cert/legacy.crt", "key": "/etc/vps2vpn/cert/legacy.key",
              "sni": "old-panel.internal"},   # Hysteria 2 / TUIC keep the old certificate apps pinned
     "tunnels": {"203.0.113.5:2053": 42001}}  # older form of a joined server's `via` (vps2vpn server-via)

An older name of the same file, legend-compat.json, is read when the new name is missing.
Accounts are matched by their Reality UUID, which the import keeps and which is the same on every server.
A missing or damaged file means no compatibility at all (never "everyone in").
"""
import json
import os
import re
import threading
import time

from . import paths

FILE = os.path.join(paths.ETC, 'legacy-compat.json')
OLD_FILE = os.path.join(paths.ETC, 'legend-compat.json')
UUID_RE = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
PASS_RE = re.compile(r'^[\x21-\x7e]{6,128}$')
HOST_RE = re.compile(r'^[A-Za-z0-9.-]{1,253}$')
_cache = {'key': None, 'data': {}}
_lock = threading.Lock()
_last_old = {}            # kind -> time of the last login made the old way, since the panel started


def _clean(raw):
    out = {'hy2_bare': raw.get('hy2_bare') is True, 'tuic': {}, 'cert': None, 'tunnels': {}}
    tunnels = raw.get('tunnels')
    if isinstance(tunnels, dict):
        for k, v in tunnels.items():
            if (isinstance(k, str) and re.fullmatch(r'[0-9A-Fa-f.:\[\]]{3,64}:\d{1,5}', k) and type(v) is int
                    and 1024 <= v <= 65535):
                out['tunnels'][k.lower()] = v
    tuic = raw.get('tuic')
    if isinstance(tuic, dict):
        for k, v in tuic.items():
            if (isinstance(k, str) and UUID_RE.match(k) and isinstance(v, dict)
                    and isinstance(v.get('uuid'), str) and UUID_RE.match(v['uuid'])
                    and isinstance(v.get('password'), str) and PASS_RE.match(v['password'])):
                out['tuic'][k.lower()] = {'uuid': v['uuid'], 'password': v['password']}
    cert = raw.get('cert')
    if isinstance(cert, dict):
        crt, key, sni = cert.get('crt'), cert.get('key'), cert.get('sni')
        if (isinstance(crt, str) and isinstance(key, str) and os.path.isfile(crt) and os.path.isfile(key)
                and isinstance(sni, str) and HOST_RE.match(sni)):
            out['cert'] = {'crt': crt, 'key': key, 'sni': sni}
    return out


def load():
    """The cleaned compatibility settings; {'hy2_bare': False, 'tuic': {}, 'cert': None} without the file."""
    path = in_use()
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return _clean({})
    with _lock:
        if _cache['key'] == key:
            return _cache['data']
        try:
            with open(path, encoding='utf-8') as f:
                raw = json.load(f)
            data = _clean(raw) if isinstance(raw, dict) else _clean({})
        except (OSError, ValueError):
            data = _clean({})
        _cache.update(key=key, data=data)
        return data


def in_use():
    """The compatibility file this server reads: the new name, else the older one."""
    return FILE if os.path.exists(FILE) or not os.path.exists(OLD_FILE) else OLD_FILE


def hy2_bare():
    return load()['hy2_bare']


def tuic_login(u):
    """The account's old TUIC login {'uuid', 'password'}, or None."""
    return load()['tuic'].get(str(u['uuid']).lower())


def cert():
    """{'crt', 'key', 'sni'} of the old certificate Hysteria 2 / TUIC keep presenting, or None."""
    return load()['cert']


def tunnel(host, port):
    """The 127.0.0.1 port of an SSH forward to this joined server's panel (older form of its `via`), or None."""
    h = host if ':' not in host else '[%s]' % host
    return load()['tunnels'].get(('%s:%d' % (h, port)).lower())


def note_old_login(kind):
    """Remember that an app just logged in the old way ('hy2': the bare password)."""
    _last_old[kind] = time.time()


def last_old_login(kind):
    """When an app last logged in the old way since the panel started (epoch seconds), or None."""
    return _last_old.get(kind)


def summary():
    """What the doctor shows while the file is there: None without it. The owner reads this to decide when every
    app has refreshed and the file can go (no fixed transition period: it depends on the apps)."""
    path = in_use()
    if not os.path.exists(path):
        return None
    d = load()
    out = {'file': os.path.basename(path), 'hy2_bare': d['hy2_bare'], 'tuic': len(d['tuic']),
           'cert_until': None, 'last_hy2': last_old_login('hy2')}
    if d['cert']:
        from . import certs
        try:
            out['cert_until'] = certs.not_after(d['cert']['crt'])
        except Exception:           # an unreadable certificate shows as "unknown", the check still runs
            out['cert_until'] = None
    return out
