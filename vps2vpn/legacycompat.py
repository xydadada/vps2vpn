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
     "tunnels": {"203.0.113.5:2053": 42001},  # older form of a joined server's `via` (vps2vpn server-via)
     "layout": {"servers": [                 # main server only: subscriptions look exactly like the old panel's
         {"server": "main", "label": "\U0001f1f8\U0001f1ec Name \u00b7 2.0x", "v4": "192.0.2.1", "v6": "2001:db8::1",
          "v6_first": true},                 # "main" = this server, else a joined server's name in the panel
         {"server": "main", "label": "... relay ...", "relay": {"via": "198.51.100.7", "ports": {"443": 10443}}}]}}

An older name of the same file, legend-compat.json, is read when the new name is missing.
Accounts are matched by their Reality UUID, which the import keeps and which is the same on every server.
A missing or damaged file means no compatibility at all (never "everyone in").
"""
import ipaddress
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
    out = {'hy2_bare': raw.get('hy2_bare') is True, 'tuic': {}, 'cert': None, 'tunnels': {},
           'layout': _clean_layout(raw.get('layout'))}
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


# --- the old panel's subscription layout --------------------------------------------------------------------
LABEL_RE = re.compile(r'^[^\x00-\x1f\x7f,=]{1,64}$')
# The old panel's line names, in its "TCP first" order (Reality, then Hysteria 2 / TUIC; IPv4 before IPv6).
LINES = (('Reality', 'reality', 4), ('Hysteria2', 'hy2', 4), ('TUIC-v5-IPv4', 'tuic', 4),
         ('Reality-IPv6', 'reality', 6), ('HY2-IPv6', 'hy2', 6), ('TUIC-v5-IPv6', 'tuic', 6))
# The old panel's per-server group: hidden, tries the lines in order.
GROUP_TEST = {'url': 'https://www.gstatic.com/generate_204', 'expected-status': 204, 'timeout': 5000, 'lazy': True,
              'max-failed-times': 3, 'interval': 300, 'hidden': True}


def _ip(v):
    try:
        return str(ipaddress.ip_address(v)) if isinstance(v, str) else None
    except ValueError:
        return None


def _clean_layout(raw):
    out = []
    if not isinstance(raw, dict) or not isinstance(raw.get('servers'), list):
        return out
    for x in raw['servers']:
        if not isinstance(x, dict):
            continue
        srv, label = x.get('server'), x.get('label')
        if not (isinstance(srv, str) and 0 < len(srv) <= 64 and isinstance(label, str) and LABEL_RE.match(label)):
            continue
        item = {'server': srv, 'label': label, 'v6_first': x.get('v6_first') is True}
        relay = x.get('relay')
        if relay is not None:
            via = _ip(relay.get('via')) if isinstance(relay, dict) else None
            ports = relay.get('ports') if isinstance(relay, dict) else None
            pm = {int(k): v for k, v in (ports or {}).items()
                  if isinstance(k, str) and k.isdigit() and 0 < int(k) < 65536 and type(v) is int and 0 < v < 65536} \
                if isinstance(ports, dict) else {}
            if not via or not pm:
                continue
            item['relay'] = {'via': via, 'ports': pm}
        else:
            v4 = _ip(x.get('v4'))
            if not v4:
                continue
            item.update(v4=v4, v6=_ip(x.get('v6')))
        out.append(item)
    return out


def layout():
    """The old panel's server list [{server, label, v4, v6, v6_first} or {server, label, relay}], or []."""
    return load()['layout']


def _unique_names(values, normalize, taken=()):
    """Keep the first spelling and skip suffixes already in use, even further down the list."""
    reserved = {normalize(value) for value in values}
    seen = {normalize(value) for value in taken}
    next_number = {}
    for value in values:
        key = normalize(value)
        name = value if key else 'server'
        if normalize(name) in seen or (not key and name in reserved):
            number = next_number.get(key, 2)
            while True:
                name = '%s %d' % (value.rstrip() if key else 'server', number)
                number += 1
                if normalize(name) not in reserved and normalize(name) not in seen:
                    break
            next_number[key] = number
        seen.add(normalize(name))
        yield name


def old_nodes(entries, s, main_id='main', normalize=str.strip):
    """Rename and regroup subscription entries the way the old panel showed them: one group per server named
    like before (flag, name, rate), the old line names, the old IPv4/IPv6 addresses and relay entry points.
    Servers the layout does not mention follow them, keeping their names unless they collide."""
    lay = layout()
    if not lay:
        return entries
    servers = {x.get('id'): x.get('name') for x in s.get('servers') or []}

    def key(n):
        return 'main' if n.get('server_id') == main_id else servers.get(n.get('server_id'))
    have = {}
    for n in entries:
        if not n['name'].endswith(' IPv6'):          # vps2vpn's own IPv6 copies: the layout has its own
            have.setdefault(key(n), {}).setdefault(n['type'], n)
    out, used = [], set()
    # Assign names before account filtering so a hidden server cannot renumber another server.
    labels = list(_unique_names([item['label'] for item in lay], normalize))
    for item, label in zip(lay, labels):
        by_type = have.get(item['server'])
        if not by_type:
            continue
        used.add(item['server'])
        lines = []
        if 'relay' in item:
            for name, kind, _ in LINES[:3]:
                n = by_type.get(kind)
                if n and int(n['port']) in item['relay']['ports']:
                    m = dict(n, server=item['relay']['via'], port=item['relay']['ports'][int(n['port'])])
                    m.pop('hop', None)
                    lines.append((name, m))
        else:
            for name, kind, fam in LINES:
                n, addr = by_type.get(kind), item['v4'] if fam == 4 else item['v6']
                if n and addr:
                    lines.append((name, dict(n, server=addr)))
            if item['v6_first']:
                lines.sort(key=lambda x: not x[0].endswith('IPv6'))
        for name, m in lines:
            m['name'] = '%s \u00b7 %s' % (label, name)
            m['group'] = label
            out.append(m)
    extra = [n for n in entries if key(n) not in used]
    if not extra:
        return out
    groups = dict.fromkeys(n['group'] for n in extra)
    renamed = dict(zip(groups, _unique_names(groups, normalize, labels)))
    # A member restricted to the new server must see the same names as one with both servers.
    reserved = ('%s \u00b7 %s' % (label, name) for item, label in zip(lay, labels)
                for name, _, family in LINES if family == 4 or item.get('v6'))
    names = _unique_names([n['name'] for n in extra], normalize, reserved)
    return out + [dict(n, group=renamed[n['group']], name=name) for n, name in zip(extra, names)]
