"""Abuse guard: notice accounts that behave like a scanner, a botnet relay or a link shared with strangers.

Observation only - it never pauses anyone by itself. It reads what the cores already expose:
  * Hysteria 2  /dump/streams       - every open TCP stream with its user and destination
  * TUIC        Clash API connections - user, destination and client address of each connection
  * Xray/TUIC   online IP lists     - how many different client addresses use one account
Short-lived connections and Xray destinations are invisible here, so a quiet result is not proof of
innocence and a flag is a reason to look, not a verdict. Flags go to the event log and Telegram.
"""
import json
import threading
import time
import urllib.request

from . import cores, db, netio, notify

FANOUT_TARGETS = 100       # distinct destinations...
FANOUT_PORTS = 20          # ...on many different ports...
FANOUT_STREAMS = 200       # ...with many streams at once: looks like scanning or a proxy for a botnet
SHARED_IPS = 8             # this many client addresses on one account at once: the link has probably spread
MAIL_PORTS = {25, 465, 587}
# Remote-login, file-share and database ports: a member's browser never opens these to dozens of different hosts
# at once, a worm or a credential sprayer does. One port is enough here, unlike the many-port rule above.
SCAN_PORTS = {22, 23, 135, 139, 445, 1433, 2375, 3306, 3389, 5432, 5900, 6379, 9200, 27017}
SCAN_TARGETS = 50
STREAMS_MAX = 16 << 20     # the stream dump of a busy Hysteria core is a few MB; never buffer an unbounded body

_last = {'at': 0, 'accounts': {}, 'coverage': []}
_last_lock = threading.Lock()
_check_lock = threading.Lock()     # two overlapping rounds must not both log/announce the same flag


def _hy2_streams(s):
    req = urllib.request.Request('http://127.0.0.1:%d/dump/streams' % s['hy2_stats_port'],
                                 headers={'Authorization': s['stats_secret']})
    with netio.urlopen(req, 10, timeout=4) as r:     # 4 s idle, 10 s in all: a trickle cannot hold the scheduler
        body = r.read(STREAMS_MAX + 1)
    if len(body) > STREAMS_MAX:
        raise ValueError('Hysteria streams response too large')
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError('invalid Hysteria streams response')
    streams = payload.get('streams')
    if streams is None:
        return []
    if not isinstance(streams, list):
        raise ValueError('invalid Hysteria stream list')
    return streams


def aggregate(flows, online=None):
    """flows: iterable of (uid, host, port). online: {uid: {'ips': [...], 'devices': n}}. Returns {uid: report}."""
    acc = {}
    scan_ports = SCAN_PORTS
    mail_ports = MAIL_PORTS
    for uid, host, port in flows:
        a = acc.get(uid)
        if a is None:
            a = [0, set(), set(), 0, {}]
            acc[uid] = a
        a[0] += 1
        h = host.lower() if host else ''
        a[1].add(h)
        a[2].add(port)
        if port in scan_ports:
            sw = a[4]
            sset = sw.get(port)
            if sset is None:
                sw[port] = {h}
            else:
                sset.add(h)
        if port in mail_ports:
            a[3] += 1
    online_map = online or {}
    for uid in online_map:
        if uid not in acc:
            acc[uid] = [0, set(), set(), 0, {}]
    out = {}
    for uid, a in acc.items():
        info = online_map.get(uid, {})
        ips = len(info.get('ips', []))
        # The cores' estimate already folds IPv6 privacy addresses of one /64 and both stacks of one phone into
        # one device; the raw address count would flag a single phone as a shared link.
        devices = int(info['devices'] or 0) if 'devices' in info else ips
        streams_n, targets_set, ports_set, mail_n, sweep = a
        n_targets = len(targets_set)
        n_ports = len(ports_set)
        flags = []
        if ((n_targets >= FANOUT_TARGETS and n_ports >= FANOUT_PORTS and streams_n >= FANOUT_STREAMS)
                or any(len(hosts) >= SCAN_TARGETS for hosts in sweep.values())):
            flags.append('fanout')
        if devices >= SHARED_IPS:
            flags.append('shared')
        if mail_n >= 20:
            flags.append('mail')
        out[uid] = {'streams': streams_n, 'targets': n_targets, 'ports': n_ports,
                    'mail': mail_n, 'ips': ips, 'devices': devices, 'flags': flags}
    return out


def split_addr(addr):
    """'host:port' or '[v6]:port' -> (host, port); anything else (bare v6, no/invalid port) -> None."""
    addr = str(addr or '').strip()
    if addr.startswith('['):
        host, sep, port = addr[1:].partition(']:')
    else:
        if addr.count(':') != 1:
            return None
        host, sep, port = addr.partition(':')
    # A remote stream address is telemetry, not a trusted integer. Reject
    # Unicode numeric characters and enormous decimal strings before int().
    if (not sep or not host or not 1 <= len(port) <= 5
            or not port.isascii() or not port.isdecimal()):
        return None
    number = int(port)
    return (host, number) if 1 <= number <= 65535 else None


def _scan_hy2(s):
    out = []
    streams = _hy2_streams(s)
    if not isinstance(streams, list):
        raise ValueError('invalid Hysteria stream list')
    for st in streams:
        if not isinstance(st, dict):
            continue
        auth = st.get('auth')
        hp = split_addr(st.get('req_addr'))
        uid = cores._stat_uid(auth)          # u<id> or u<id>.<password tag> (cores.hy2_stat_id)
        if uid is not None and hp:
            out.append((uid, hp[0], hp[1]))
    return out


def _scan_tuic(s):
    out = []
    response = cores.TuicMeter.poll(s, 3)
    if not isinstance(response, dict):
        raise ValueError('invalid TUIC connections response')
    connections = response.get('connections')
    if connections is None:
        connections = []
    if not isinstance(connections, list):
        raise ValueError('invalid TUIC connections list')
    for c in connections:
        if not isinstance(c, dict):
            continue
        m = c.get('metadata')
        if not isinstance(m, dict):
            continue
        port = str(m.get('destinationPort', ''))
        if not port or len(port) > 5 or not port.isascii() or not port.isdecimal():
            continue
        port_num = int(port)
        if not 1 <= port_num <= 65535:
            continue
        try:
            uid = cores.TuicMeter.owner(c)
        except (TypeError, ValueError, AttributeError):
            # One malformed connection must not discard the whole snapshot.
            continue
        if uid is not None:
            # An API response can contain non-string host metadata.
            # aggregate() calls .lower(), so one malformed value must
            # not discard every otherwise valid connection in the poll.
            host = m.get('host') or m.get('destinationIP') or ''
            if not isinstance(host, str):
                continue
            out.append((uid, host, port_num))
    return out


def scan(s=None):
    s = s or db.settings()
    flows, coverage = [], []
    hy2_on = bool(s['hy2_enabled'])
    tuic_on = bool(s['tuic_enabled'])
    if hy2_on and tuic_on:
        got = {}

        def _worker(key, fn):
            try:
                got[key] = fn(s)
            except (OSError, ValueError):
                pass

        ts = [
            threading.Thread(target=_worker, args=('hy2', _scan_hy2), daemon=True),
            threading.Thread(target=_worker, args=('tuic', _scan_tuic), daemon=True),
        ]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        if 'hy2' in got:
            flows.extend(got['hy2'])
            coverage.append('hy2')
        if 'tuic' in got:
            flows.extend(got['tuic'])
            coverage.append('tuic')
    else:
        if hy2_on:
            try:
                flows.extend(_scan_hy2(s))
                coverage.append('hy2')
            except (OSError, ValueError):
                pass
        if tuic_on:
            try:
                flows.extend(_scan_tuic(s))
                coverage.append('tuic')
            except (OSError, ValueError):
                pass
    with cores._online_lock:
        seq0 = cores._online_cache.get('seq', 0)
    online = cores.online_detail(s, max_age=0)
    if s['reality_enabled'] and online is not None:
        with cores._online_lock:
            same = cores._online_cache.get('seq', 0) == seq0
            reality_ok = bool(cores._online_cache.get('reality_ok'))
        if same or reality_ok:
            coverage.append('reality-ips')
    rep = aggregate(flows, online or {})
    with _last_lock:
        _last.update(at=int(time.time()), accounts=rep, coverage=coverage)
    return rep


def check(s=None, log=print):
    """One round: scan, and record/announce newly flagged accounts (once a day per account and kind)."""
    with _check_lock:
        s = s or db.settings()
        if not s.get('abuse_guard', True):
            return {}
        rep = scan(s)
        names = db.user_names()
        words = {'fanout': ('connects to hundreds of targets on many ports, or to dozens of hosts on one login/database port (scanner or relay?)', '短时间连了几百个目标和端口，或在同一个登录/数据库端口连了几十台主机（像扫描或被当跳板）'),
                 'shared': ('used from many addresses at once (link shared?)', '同时有很多个 IP 在用（链接可能被转发了）'),
                 'mail': ('sends lots of mail traffic (spam?)', '大量发邮件端口连接（可能在发垃圾邮件）')}
        day = time.strftime('%Y-%m-%d')
        for uid, r in rep.items():
            for f in r['flags']:
                key = 'abuse-%s-%d-%s' % (f, uid, day)
                name = names.get(uid, '#%d' % uid)
                if not db.q('SELECT 1 FROM events WHERE kind=? AND detail LIKE ?', ('abuse', key + ' |%')):
                    db.add_event('abuse', uid, '%s | %s: %s | streams %d, targets %d, ports %d, devices %d' % (
                        key, name, words[f][0], r['streams'], r['targets'], r['ports'], r['devices']))
                    log('abuse guard: %s %s' % (name, words[f][0]))
                notify.send(notify.say('%s: %s (not paused automatically; see the panel)' % (name, words[f][0]),
                                       '%s：%s（不会自动停用，请到面板查看）' % (name, words[f][1])),
                            key=key, every=86400)
        return rep


def latest():
    names = db.user_names()
    with _last_lock:
        snap = dict(_last)
        accounts = dict(snap['accounts'])
        coverage = list(snap['coverage'])
    rows = [dict(r, id=uid, name=names.get(uid, '#%d' % uid)) for uid, r in accounts.items()]
    rows.sort(key=lambda r: (-len(r['flags']), -r['streams']))
    events = []
    for e in db.events('abuse', 50):
        _, _, text = e['detail'].partition(' | ')
        events.append({'at': e['at'], 'user_id': e['user_id'], 'text': text})
    return {'at': snap['at'], 'coverage': coverage, 'accounts': rows, 'events': events,
            'thresholds': {'targets': FANOUT_TARGETS, 'ports': FANOUT_PORTS, 'streams': FANOUT_STREAMS, 'ips': SHARED_IPS}}
