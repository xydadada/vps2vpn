"""Client subscriptions: Clash/mihomo (Clash Verge, FlClash, Mihomo Party, Stash...), sing-box
(sing-box apps, Hiddify, Karing...), a native Shadowrocket config (nodes + routing + DNS in one file)
and plain share links (v2rayN, NekoBox...). Entries of joined servers (see cluster.py) are included."""
import base64
import collections
import hashlib
import json
import os
import re
import threading
import time
import urllib.parse

from . import certs, clock, db, legacycompat, prefs, rules, system

GROUP_NAMES = {
    'zh': {'proxy': '节点选择', 'auto': '自动选择', 'ai': 'AI服务', 'cn': '国内服务', 'final': '漏网之鱼'},
    'en': {'proxy': 'Proxy', 'auto': 'Auto', 'ai': 'AI', 'cn': 'China', 'final': 'Final'},
}


def names(s):
    return GROUP_NAMES.get(s.get('language'), GROUP_NAMES['zh'])


_CERT_INFO_CACHE = {}
_CERT_INFO_LOCK = threading.Lock()
_CERT_INFO_MAX = 16


def _read_cert_info(cert_path, sni):
    """Stat-validated cache of a certificate file's PEM text and SHA-256 fingerprint."""
    st = os.stat(cert_path)
    key = (cert_path, sni, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _CERT_INFO_LOCK:
        cached = _CERT_INFO_CACHE.get(key)
    if cached is not None:
        return dict(cached)
    with open(cert_path, encoding='utf-8') as f:
        pem = f.read()
    info = {'sni': sni, 'pin': certs.fingerprint(cert_path), 'pem': pem}
    with _CERT_INFO_LOCK:
        if len(_CERT_INFO_CACHE) >= _CERT_INFO_MAX:
            _CERT_INFO_CACHE.clear()
        _CERT_INFO_CACHE[key] = info
    return dict(info)


def tls_info(s):
    """What clients need to trust Hysteria's certificate."""
    old = legacycompat.cert()
    if old:                 # the old panel's certificate, pinned as the old panel's subscriptions did
        try:
            return _read_cert_info(old['crt'], old['sni'])
        except (OSError, ValueError):
            pass
    host = s.get('domain') or s['public_host']
    if certs.trusted(host):
        return {'sni': host, 'pin': '', 'pem': ''}
    cert, _ = certs.current(host)
    try:
        return _read_cert_info(cert, host)
    except OSError:
        return {'sni': host, 'pin': '', 'pem': ''}


_FLAG_RE = re.compile('[\U0001F1E6-\U0001F1FF]{2}')
_CC_RE = re.compile(r'[A-Z]{2}')
_UNSAFE_LINE_RE = re.compile(r'[\x00-\x1f\x7f\u0085\u2028\u2029]+')
_SR_OBFS_RE = re.compile(r'[A-Za-z0-9._~@%+=^-]{1,64}')
_PIN_HEX_RE = re.compile(r'[0-9a-f]{64}')


def flag(country):
    """'SG' -> the Singapore flag emoji; '' for anything that is not a two-letter country code."""
    cc = country.upper() if isinstance(country, str) else ''
    if not _CC_RE.fullmatch(cc) or cc in ('XX', 'T1', 'EU', 'AP', 'ZZ'):
        return ''
    return ''.join(chr(0x1F1E6 + ord(c) - ord('A')) for c in cc)


def flagged(s, name, country):
    """A server's name with its country's flag in front, as most subscriptions show it, so that several servers
    with similar names ("新加坡", "新加坡2") are told apart at a glance in any app. The country is where the server
    itself measured its address to be (aicheck). A name that already holds a flag keeps it (the owner's own
    choice wins). Setting "sub_flags": on, except on servers set up before 0.2.57 (their node names stay)."""
    if not s.get('sub_flags', True) or _FLAG_RE.search(name):
        return name
    f = flag(country)
    return '%s %s' % (f, name) if f else name


def own_country():
    """This server's country as its own AI check measured it, or ''."""
    from . import aicheck
    res = aicheck.latest() or {}
    cc = res.get('country') if isinstance(res.get('country'), str) else ''
    return cc if flag(cc) else ''


def rate_label(label, rate):
    """'Tokyo' -> 'Tokyo x2' on a server whose traffic counts twice (what airport subscriptions show)."""
    return label if rate == 1 else '%s \u00d7%g' % (label, rate)


def server_nodes(s, tls, label, local_id, u):
    """Entries of one server. `s` holds its protocol settings, `local_id` is the user's id on that server."""
    out = []
    # Hysteria cannot hold one account to a speed: where that server enforces limits, a limited account
    # gets its other protocols only (unless Hysteria is all it has).
    skip_hy2 = (db.limit_mbps(u) > 0 and s.get('shaping') and (s['reality_enabled'] or s.get('tuic_enabled')))
    if s['hy2_enabled'] and not skip_hy2:
        n = {'type': 'hy2', 'name': '%s Hysteria2' % label, 'server': s['public_host'], 'port': s['hy2_port'],
             # Hysteria's userpass auth expects "user:password" from the client
             'password': 'u%d:%s' % (local_id, u['hy2_pass']), 'obfs': s['hy2_obfs'], **tls}
        if s['hy2_hop']:
            n['hop'] = s['hy2_hop_range'].replace(':', '-').replace(' ', '')
        out.append(n)
    if s['reality_enabled']:
        out.append({'type': 'reality', 'name': '%s Reality' % label, 'server': s['public_host'],
                    'port': s['reality_port'], 'uuid': u['uuid'], 'sni': s['reality_target'],
                    'pbk': s['reality_public_key'], 'sid': s['reality_short_id']})
    if s.get('tuic_enabled'):
        out.append({'type': 'tuic', 'name': '%s TUIC' % label, 'server': s['public_host'], 'port': s['tuic_port'],
                    'uuid': u['uuid'], 'password': u['hy2_pass'], **tls})
    if s.get('ipv6_nodes') and s.get('public_ipv6') and ':' not in s['public_host']:
        # Same proxies over IPv6: useful where the IPv4 route is congested or blocked. TLS names stay the same.
        out += [dict(n, server=s['public_ipv6'], name=n['name'] + ' IPv6') for n in list(out)]
    for n in out:
        n['group'] = label
    return out


def nodes(s, u, _tls=None):
    """Protocol-neutral description of this user's proxies: this server first, then joined servers."""
    from . import aicheck, cluster, cores, shaper
    # a slowed-down account gets only the servers that hold it to its speed: elsewhere it is switched off
    slowed = bool(u.get('throttled')) and not u.get('remote_id')
    main_rate = float(s.get('traffic_rate', 1)) if db.valid_rate(s.get('traffic_rate', 1)) else 1.0
    main_label = rate_label(flagged(s, s['node_name'] or 'vps2vpn', own_country()), main_rate)
    out = []
    if db.allowed_on(u, db.MAIN_SERVER) and not (slowed and not cores.can_slow_here(s)):
        tls = _tls if _tls is not None else tls_info(s)
        out = _ordered(s, server_nodes(dict(s, hy2_hop=system.hopping_listed(s), shaping=shaper.active()),
                                       tls, main_label, u['id'], u))
    # a server the owner marked "maintenance" (and announces: client_node_status) is left out of "Auto"
    from . import nodestatus
    marked = nodestatus.on(s)
    if out:
        main_ai_score = aicheck.score(aicheck.latest())
        main_maint = marked and nodestatus.of(s, db.MAIN_SERVER)['state'] == 'maintenance'
        for n in out:
            n['ai_score'] = main_ai_score
            n['rate'] = main_rate
            n['server_id'] = db.MAIN_SERVER
            n['maintenance'] = main_maint
    seen_labels = {_sr_label(main_label)}
    for x in s.get('servers') or []:
        info, lid = x.get('info'), (x.get('idmap') or {}).get(str(u['id']))
        if not x.get('enabled', True) or not info or lid is None or not db.allowed_on(u, x['id']):
            continue                       # not synced yet: the next sync (within a minute) adds it
        try:
            if slowed and not cluster.server_can_slow(info):
                continue
            name = flagged(s, x['name'], info.get('country'))
            label = rate_label(name, cluster.server_rate(x))
            # Compare Shadowrocket-normalized labels so "A,B" and "A B" (or "A=B" and "A-B") do not collapse.
            if _sr_label(label) in seen_labels:
                label = rate_label('%s %s' % (name, x['id'][:4]), cluster.server_rate(x))
            while _sr_label(label) in seen_labels:
                label += '_'
            more = server_nodes(info, info.get('tls') or {'sni': info['public_host'], 'pin': '', 'pem': ''}, label, lid, u)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            # what a joined server reported lacks a field (another version, a damaged record): leave that
            # server out, so the member page and the subscription still work with the others
            _warn_bad_server(x, e)
            continue
        seen_labels.add(_sr_label(label))
        down = marked and nodestatus.current(x.get('status'))['state'] == 'maintenance'
        for n in more:
            n['ai_score'] = info.get('ai_score', -1)
            n['rate'] = cluster.server_rate(x)
            n['server_id'] = x['id']
            n['maintenance'] = down
        out += _ordered(s, more)
    out = legacycompat.old_nodes(out, s, db.MAIN_SERVER, normalize=_sr_label)
    if s.get('ipv4_only'):            # the old panel's ".ipv4.yaml" link
        out = [n for n in out if ':' not in n['server']]
    return _free_groups(s, out)


# Names a client already uses: Clash/mihomo's built-in policies and sing-box's direct outbound tag.
CLIENT_RESERVED = {'DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'PASS-RULE', 'COMPATIBLE', 'GLOBAL', 'direct'}
_RESERVED_LABELS = None


def _free_groups(s, out):
    """Renames a server's group when it would clash with a built-in group ("Auto", "节点选择"...), a name the
    client reserves, or an entry name: with two servers one name would then mean two things and mihomo rejects
    the whole profile ("duplicate group name"). Compare Shadowrocket-normalized forms so names that differ only
    by ','/'=' vs ' '/'_'/'-' stay unique after _sr_label(). Only the group changes; entry names stay as they were."""
    global _RESERVED_LABELS
    if _RESERVED_LABELS is None:
        _RESERVED_LABELS = frozenset(
            _sr_label(x) for x in CLIENT_RESERVED | {v for lang in GROUP_NAMES.values() for v in lang.values()}
        )
    taken = set(_RESERVED_LABELS)
    taken.update(_sr_label(n['name']) for n in out)
    renamed = {}
    for n in out:
        label = n['group']
        if label not in renamed:
            free = label
            norm = _sr_label(free)
            while norm in taken:
                free += '_'
                norm = _sr_label(free)
            taken.add(norm)
            renamed[label] = free
        n['group'] = renamed[label]
    return out


_bad_warned = {}


def _warn_bad_server(x, e):
    """Log a joined server left out of subscriptions, at most once in 10 minutes per server."""
    sid, now = str(x.get('id', '?')), time.time()
    if now - _bad_warned.get(sid, 0) < 600:
        return
    _bad_warned[sid] = now
    from . import jobs
    jobs.log('warning: server %s (%s) left out of subscriptions, its info is incomplete: %r'
             % (x.get('name', '?'), sid, e))


def _ordered(s, entries):
    """One server's entries in the owner's line order. "TCP first" puts Reality (TCP) ahead of Hysteria 2 and
    TUIC (both UDP) for networks that slow UDP down; IPv4 entries stay ahead of their IPv6 copies."""
    if not s.get('tcp_first'):
        return entries
    return sorted(entries, key=lambda n: (n['name'].endswith(' IPv6'), n['type'] != 'reality'))


# A server's own group picks by measurement once it offers IPv4 and IPv6 copies of its lines: the two
# families can take very different routes (China Mobile reached Singapore over IPv4 through Los Angeles in
# ~200 ms, over IPv6 in ~95 ms; elsewhere IPv4 was the faster one), and only the member's own app, on the
# member's own network, can tell which. A fallback group would always use the first (IPv4) entry that
# answers. Within the tolerance the app keeps the line it has, which follows the owner's order (Hysteria 2
# first, or Reality with "TCP first").
# Without IPv6 copies it picks by measurement too (2026-12-05): a fallback kept a member on Hysteria 2 while their
# network only slowed UDP down, as long as the line still answered its test. Only "TCP first" stays a plain
# fallback: the owner asked for Reality first, and the vps2vpn app reads that order from this group.
LINE_TOLERANCE = 80

# Between servers "Auto" and the AI group only fail over (HISTORY R-13): another server means another exit address,
# and sites that watch the address (Claude, ChatGPT, banks, sign-ins) see it hop whenever the evening's jitter
# makes another server look a little faster. Clash and Shadowrocket use a fallback group: the first server in the
# owner's order that answers (one costing more or in maintenance last, see auto_servers). sing-box has no
# fallback; its urltest keeps the outbound it has until that one fails its test, and with no history yet it
# takes the first that answers in list order, so a tolerance above any delay a test can report makes it one.
# A server is tested through the line its own group is on: when that line dies just before the test, the server
# can look down for one round until its group has moved to another line. That was so before as well.
STICKY_TOLERANCE = 10000


def measures_lines(members):
    return any(name.endswith(' IPv6') for name in members)


def line_pick(s, members):
    """Whether one server's lines are picked by measurement (url-test) rather than in order (fallback)."""
    return measures_lines(members) or not s.get('tcp_first')


def compact(s):
    """Setting "sub_compact": with several servers "Proxy" lists "Auto" and one entry per server, not every line of
    every server as well. Plain Clash / FlClash then shows a short list like most subscriptions; a server's own
    lines stay one tap away in its group. Off by default: the vps2vpn app marks single lines in that list."""
    return bool(s.get('sub_compact'))


def server_groups(ns):
    """[(server label, [entry names])] in order; only interesting when there is more than one server."""
    groups = []
    for n in ns:
        if not groups or groups[-1][0] != n['group']:
            groups.append((n['group'], []))
        groups[-1][1].append(n['name'])
    return groups


def auto_servers(ns, per, s=None):
    """Server labels "Auto" may switch to, in its order. Not one whose traffic counts more than once (x2, x5): "Auto"
    moves on by itself, and the member would burn quota several times as fast without ever choosing that server. It
    stays in the server list, with its rate in its name. When every server costs more, all of them.
    Not one marked "maintenance" either: it may still answer the speed test right up to the moment it goes away,
    and apps other than ours cannot see the status. It stays in the list to pick by hand; its node names do not
    change (the app matches api/me "nodes" to them). When every server is in maintenance, all of them."""
    rate, down = {}, {}
    for n in ns:
        rate.setdefault(n['group'], n.get('rate', 1))
        down.setdefault(n['group'], bool(n.get('maintenance')))
    pool = [label for label, _ in per if not down.get(label)] or [label for label, _ in per]
    cheap = [label for label in pool if rate.get(label, 1) <= 1]
    if s and s.get('auto_all_rates'):
        # the owner's choice: when every cheaper server is down, a dearer one rather than no connection at all
        return cheap + [label for label in pool if label not in cheap]
    return cheap or pool


def ai_servers(ns, per):
    """Server labels for the AI group, the one whose address suits Claude / ChatGPT best first (this server
    wins ties). AI traffic then stays on one server - one address - instead of following "Auto" around:
    services like Claude are wary of accounts whose address keeps changing country."""
    score, down = {}, {}
    for n in ns:
        score.setdefault(n['group'], n.get('ai_score', -1))
        down.setdefault(n['group'], bool(n.get('maintenance')))
    # a server in maintenance last: it is the group's default choice when first
    return sorted((label for label, _ in per), key=lambda label: (down.get(label, False), -score.get(label, -1)))


def ai_failover(ns, per, s=None):
    """(servers the AI group may move to by itself, the others): the best server for AI first, as before, then
    the next best among those "Auto" may use. It moves only when the server it is on stops answering, and never
    to any other server outside that pool. The rest must only appear in a manual selector."""
    order = ai_servers(ns, per)
    allowed = set(auto_servers(ns, per, s))
    auto = order[:1] + [label for label in order[1:] if label in allowed]
    return auto, [label for label in order if label not in auto]


def _ai_groups(ns, per, s):
    """Clash and Shadowrocket try every fallback member, even those after Proxy (#544).
    Wrap the fallback in a selector only when there are manual-only choices to preserve."""
    g = names(s)
    auto, manual = ai_failover(ns, per, s)
    candidates = auto + [g['proxy']]
    if not manual:
        return [(g['ai'], 'fallback', candidates)]
    # Proxy may default to an app-generated smart line whose standby pool includes manual servers.
    # Keep Proxy selectable, but out of the automatic path. One eligible server needs no wrapper.
    if len(auto) == 1:
        return [(g['ai'], 'select', candidates + manual)]
    # Avoid renaming existing servers (including names normalized by Shadowrocket).
    label = 'AI Auto' if s.get('language') == 'en' else 'AI 自动选择'
    taken = {_sr_label(n[key]) for n in ns for key in ('group', 'name')}
    while label in taken:
        label += '_'
    return [(g['ai'], 'select', [label] + candidates + manual), (label, 'fallback', auto)]


def userinfo_header(u, quota_gb=None):
    """`quota_gb`: the effective quota (after what the account shares with invitees), where it is cut off.
    total=0 means unlimited to the apps, so a capped account that shared everything says 1 byte, not 0."""
    if not u['quota_gb']:
        total = 0
    else:
        quota = u['quota_gb'] if quota_gb is None else quota_gb
        total = max(1, int(quota * (1 << 30)))
    return 'upload=%d; download=%d; total=%d; expire=%d' % (u['used_up'], u['used_down'], total, u['expire_at'] or 0)


# Why an account gets no proxies: (Chinese, English). Shown as a placeholder entry and in the Announce header.
STATUS_TEXT = {
    'quota': ('流量已用完', 'Quota used up'),
    'expired': ('已到期', 'Expired'),
    'devices': ('设备过多，暂停中', 'Paused (too many devices)'),
}
DISABLED_TEXT = ('已停用', 'Disabled')
# The placeholder must never carry traffic: an unspecified address, a port nothing listens on, a dummy key,
# and the routing of a disabled profile rejects everything anyway.
PLACEHOLDER_HOST, PLACEHOLDER_PORT = '0.0.0.0', 1
PLACEHOLDER_UUID = '00000000-0000-0000-0000-000000000000'
# ASCII only: it goes out in an HTTP header (\U0010ffff, not \uffff: an emoji is outside the BMP).
SUPPORT_URL_RE = r'(?:https?://|tg://)[^\s<>"\x00-\x1f\x7f-\U0010ffff]{3,300}'


def status_text(u):
    """(zh, en) reason for a disabled account, or None while it works."""
    if u.get('enabled', 1):
        return None
    return STATUS_TEXT.get(u.get('disabled_reason') or '', DISABLED_TEXT)


# A working account close to its end: the apps that show `Announce` (Happ, Hiddify, Streisand...) say so,
# with the same thresholds as the member page.
WARN_DAYS = 7
WARN_USED = 0.9


def warning_text(u, quota_gb=None, now=None):
    """(zh, en) heads-up for a working account that expires within WARN_DAYS days or has used WARN_USED of
    its quota (`quota_gb`: the effective quota, defaults to the account's own), or None."""
    if not u.get('enabled', 1):
        return None
    now = time.time() if now is None else now
    parts = []
    exp = int(u.get('expire_at') or 0)
    if exp and now < exp <= now + WARN_DAYS * 86400:
        days = max(1, int(-(-(exp - now) // 86400)))          # 1.2 days left reads "2 days"
        date = clock.date_of(exp)          # the panel's time zone, as the member page and the panel show it
        parts.append(('%d 天后到期（%s）' % (days, date), 'expires in %d day(s) on %s' % (days, date)))
    quota = u.get('quota_gb') if quota_gb is None else quota_gb
    if u.get('throttled') and u.get('throttle_mbps'):
        mbps = db.limit_mbps(u) if u.get('speed_mbps') else u['throttle_mbps']
        parts.append(('流量已用完，已降速到 %g Mbps' % mbps, 'quota used up, slowed down to %g Mbps' % mbps))
    elif quota and quota > 0:
        total = quota * (1 << 30)
        used = int(u.get('used_up') or 0) + int(u.get('used_down') or 0)
        if used >= WARN_USED * total:
            left = max(0.0, (total - used) / (1 << 30))
            parts.append(('流量只剩 %.2f GB' % left, '%.2f GB of data left' % left))
    if not parts:
        return None
    return ('，'.join(p[0] for p in parts), '; '.join(p[1] for p in parts))


UPDATE_HOURS_DEFAULT = 12
PAUSED_UPDATE_HOURS = 1             # a paused account's apps ask again this soon (1 hour: the header's smallest step)


def update_hours(s):
    """Profile-Update-Interval in hours, from the `sub_update_hours` setting (1-168, anything else: 12)."""
    try:
        v = int(s.get('sub_update_hours') or UPDATE_HOURS_DEFAULT)
    except (TypeError, ValueError, OverflowError):
        return UPDATE_HOURS_DEFAULT
    return v if 1 <= v <= 168 else UPDATE_HOURS_DEFAULT


RECENT_CHANGE = 86400              # after a server is added or removed, apps ask hourly for this long


def refresh_hours(s, now=None):
    """Profile-Update-Interval for a working account: hourly for a day after a server was added or removed (a
    newly joined server only appears in plain apps once they fetch the subscription again, 12 hours later by
    default), else the owner's setting. The vps2vpn app notices sooner through api/me's config_version."""
    now = time.time() if now is None else now
    stamps = [x.get('added_at') for x in s.get('servers') or []] + \
        [x.get('removed_at') for x in s.get('servers_leaving') or []]
    if any(isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= now - t < RECENT_CHANGE for t in stamps):
        return min(PAUSED_UPDATE_HOURS, update_hours(s))
    return update_hours(s)


def placeholder_name(u):
    """Name of the unusable entry a disabled account sees in its app, or '' while it works."""
    st = status_text(u)
    return '%s %s - 请联系管理员 Contact admin' % st if st else ''


def header_b64(text):
    """`base64:` header form (Profile-Title, Announce): UTF-8 text survives, the value itself is ASCII."""
    return 'base64:' + base64.b64encode(str(text).encode('utf-8')).decode('ascii')


def safe_header(v):
    """A header value without CR/LF or any other control or non-ASCII character."""
    return ''.join(c for c in str(v) if 32 <= ord(c) < 127)


# --- share links ------------------------------------------------------------------
def share_link(n):
    tag = urllib.parse.quote(n['name'])
    if n['type'] == 'tuic':
        q = {'sni': n['sni'], 'alpn': 'h3', 'congestion_control': 'bbr', 'udp_relay_mode': 'native'}
        return 'tuic://%s:%s@%s:%d?%s#%s' % (n['uuid'], urllib.parse.quote(n['password'], safe=''), _host(n['server']),
                                            n['port'], urllib.parse.urlencode(q), tag)
    if n['type'] == 'reality':
        q = {'encryption': 'none', 'flow': 'xtls-rprx-vision', 'security': 'reality', 'sni': n['sni'],
             'fp': 'chrome', 'pbk': n['pbk'], 'sid': n['sid'], 'type': 'tcp', 'headerType': 'none'}
        return 'vless://%s@%s:%d?%s#%s' % (n['uuid'], _host(n['server']), n['port'], urllib.parse.urlencode(q), tag)
    q = {'sni': n['sni']}
    if n.get('pin'):
        q['pinSHA256'] = n['pin']
        q['insecure'] = '1'        # some apps only accept a pinned self-signed cert this way
    if n.get('obfs'):
        q['obfs'] = 'salamander'
        q['obfs-password'] = n['obfs']
    if n.get('hop'):
        q['mport'] = n['hop']
    return 'hysteria2://%s@%s:%d/?%s#%s' % (urllib.parse.quote(n['password'], safe=''), _host(n['server']),
                                           n['port'], urllib.parse.urlencode(q), tag)


def _host(h):
    return '[%s]' % h if ':' in h else h


def placeholder_link(u):
    name = placeholder_name(u)
    if not name:
        return ''
    q = {'encryption': 'none', 'security': 'none', 'type': 'tcp'}
    return 'vless://%s@%s:%d?%s#%s' % (PLACEHOLDER_UUID, PLACEHOLDER_HOST, PLACEHOLDER_PORT,
                                      urllib.parse.urlencode(q), urllib.parse.quote(name))


def links_base64(s, u):
    # TUIC links have no certificate pinning, so they are only listed with a publicly trusted certificate
    lines = [share_link(n) for n in nodes(s, u) if n['type'] != 'tuic' or not n.get('pin')]
    if not lines and placeholder_link(u):
        lines = [placeholder_link(u)]      # a disabled account: one dead entry that names the reason
    text = '\n'.join(lines) + '\n'
    return base64.b64encode(text.encode()).decode()


# --- Clash / mihomo -----------------------------------------------------------------
# The download direction is bounded by the client's QUIC receive windows; mihomo's default
# is 8 MiB per stream / 20 MiB per connection. Measured in the 2026-12-01 lab (#205 on the
# client, 150 ms RTT, one stream): 230 -> 379 Mbit/s with 16/40, at 99 -> 113 MiB peak client
# RSS; 32/80 gained more but peaked near 200 MiB, too much for phones.
HY2_CLIENT_WINDOWS = {
    'initial-stream-receive-window': 16 << 20, 'max-stream-receive-window': 16 << 20,
    'initial-connection-receive-window': 40 << 20, 'max-connection-receive-window': 40 << 20,
}


# QUIC (HTTP/3, UDP 443) to a site the proxy carries is refused, so the browser or app uses TCP at once (#426
# item 8). Measured 2026-12-07 (150 ms round trip, 30 Mbit/s, the app's mihomo, Xray and Hysteria 2 servers): through
# Reality a 10 MB download took 3.9 s over TCP and 11 s over QUIC with no loss, 4.6 s and 27 s at 3 % loss; a page
# of 30 objects 1.7 / 1.9 s and 2.7 / 4.4 s. Through Hysteria 2 the page took 0.9 s over TCP and 1.4 s over QUIC, and
# 1.0 s and 14 s at 1 % loss. Over TCP only the short hop from the server to the site starts slowly and sees the
# site's losses; the long hop rides the line's own warm connection. QUIC runs end to end across the long hop, and
# inside a TCP line it is held up by every retransmission. Sites reached directly keep QUIC. Setting block_quic.
QUIC_PROXIED = ('proxy', 'ai', 'final')


def quic_runs(plan):
    """{index of a run's first entry: the run's (kind, value) entries} for each run of consecutive route_plan
    entries that send a connection through the proxy. Refusing QUIC to everything in a run just before it gives
    each name the same answer as the first match would: a blocked name in a run is refused either way."""
    runs, cur = {}, None
    for i, (kind, value, to) in enumerate(plan):
        if to in QUIC_PROXIED:
            if cur is None:
                cur = runs[i] = []
            cur.append((kind, value))
        elif to != 'reject' or cur is None:
            cur = None
    return runs


def _clash_match(kind, value):
    """One route_plan match as a sub-rule of a Clash logic rule (no target)."""
    if kind == 'set':
        nr = rules.mrs_behavior(value) == 'ipcidr' and value != 'cn-ip'
        return 'RULE-SET,%s%s' % (value, ',no-resolve' if nr else '')
    if kind == 'custom':
        return 'RULE-SET,%s' % rules.custom_name(value)
    if kind == 'custom-ip':
        return 'RULE-SET,%s,no-resolve' % rules.custom_name(value, ip=True)
    if kind == 'keyword':
        return 'DOMAIN-KEYWORD,%s' % value
    if kind == 'cidr':
        return '%s,%s,no-resolve' % (rules.cidr_rule(value), value)
    return 'DOMAIN-SUFFIX,%s' % value


def _clash_quic_rule(run):
    quic = '(NETWORK,UDP),(DST-PORT,443)'
    if any(kind == 'final' for kind, _ in run):
        return 'AND,(%s),REJECT' % quic
    subs = ['(%s)' % _clash_match(kind, value) for kind, value in run]
    which = subs[0] if len(subs) == 1 else '(OR,(%s))' % ','.join(subs)
    return 'AND,(%s,%s),REJECT' % (quic, which)


def clash(s, u, base_url, _tls=None):
    g = names(s)
    proxies = []
    tls = _tls if _tls is not None else tls_info(s)
    ns = nodes(s, u, _tls=tls)
    for n in ns:
        if n['type'] == 'hy2':
            p = {'name': n['name'], 'type': 'hysteria2', 'server': n['server'], 'port': n['port'],
                 'password': n['password'], 'sni': n['sni'], 'skip-cert-verify': False, 'alpn': ['h3'],
                 **HY2_CLIENT_WINDOWS}
            if n.get('pin'):
                p['fingerprint'] = n['pin']
            if n.get('hop'):
                p['ports'] = n['hop']
                p['hop-interval'] = 30
            if n.get('obfs'):
                p.update({'obfs': 'salamander', 'obfs-password': n['obfs']})
        elif n['type'] == 'tuic':
            p = {'name': n['name'], 'type': 'tuic', 'server': n['server'], 'port': n['port'], 'uuid': n['uuid'],
                 'password': n['password'], 'sni': n['sni'], 'alpn': ['h3'], 'skip-cert-verify': False,
                 'congestion-controller': 'bbr', 'udp-relay-mode': 'native', 'reduce-rtt': False}
            if n.get('pin'):
                p['fingerprint'] = n['pin']
        else:
            p = {'name': n['name'], 'type': 'vless', 'server': n['server'], 'port': n['port'], 'uuid': n['uuid'],
                 'network': 'tcp', 'udp': True, 'tls': True, 'flow': 'xtls-rprx-vision', 'servername': n['sni'],
                 'client-fingerprint': 'chrome', 'reality-opts': {'public-key': n['pbk'], 'short-id': n['sid']}}
        proxies.append(p)
    pn = [p['name'] for p in proxies]
    per = server_groups(ns)
    many = len(per) > 1
    if pn:
        pick = not many and line_pick(s, pn)
        auto_group = {'name': g['auto'], 'type': 'url-test' if pick else 'fallback',
                      'proxies': pn if not many else auto_servers(ns, per, s), 'url': 'https://www.gstatic.com/generate_204',
                      'interval': 300, 'lazy': True, **({'tolerance': LINE_TOLERANCE} if pick else {})}
    else:
        # Disabled accounts carry no proxies; keep a valid non-empty group so mihomo still loads Subscription-Userinfo.
        auto_group = {'name': g['auto'], 'type': 'select', 'proxies': ['REJECT']}
    groups = [
        {'name': g['proxy'], 'type': 'select', 'proxies': [g['auto']] + ([x[0] for x in per] if many else []) +
         ([] if many and compact(s) else pn)},
        # Hysteria 2 first: it copes best with lossy routes; Reality takes over when UDP is blocked.
        auto_group,
    ]
    if many:      # one group per server: its protocols in fallback order; "Auto" moves on only when one is down
        groups += [dict({'name': label, 'type': 'url-test' if line_pick(s, members) else 'fallback', 'proxies': members,
                         'url': 'https://www.gstatic.com/generate_204', 'interval': 300, 'lazy': True},
                        **({'tolerance': LINE_TOLERANCE} if line_pick(s, members) else {}))
                   for label, members in per]
    if s.get('ai_group', True):
        if many:
            for label, kind, members in _ai_groups(ns, per, s):
                group = {'name': label, 'type': kind, 'proxies': members}
                if kind == 'fallback':
                    group.update(url='https://www.gstatic.com/generate_204', interval=300, lazy=True)
                groups.append(group)
        else:
            groups.append({'name': g['ai'], 'type': 'select', 'proxies': [g['proxy']] + pn})
    groups += [{'name': g['cn'], 'type': 'select', 'proxies': ['DIRECT', g['proxy']]},
               {'name': g['final'], 'type': 'select', 'proxies': [g['proxy'], 'DIRECT']}]
    if pn and legacycompat.layout():
        # a panel moved over: its short list - Proxy holds servers only; each server is a hidden group of its lines
        labels = [x[0] for x in per]
        groups = [{'name': g['proxy'], 'type': 'select', 'proxies': labels}]
        if s.get('ai_group', True):
            groups.append({'name': g['ai'], 'type': 'select', 'proxies': [g['proxy']] + labels})
        groups += [{'name': g['cn'], 'type': 'select', 'proxies': ['DIRECT', g['proxy']]},
                   {'name': g['final'], 'type': 'select', 'proxies': [g['proxy'], 'DIRECT']},
                   {'name': 'GLOBAL', 'type': 'select', 'proxies': [g['proxy']] + labels}]
        groups += [dict({'name': label, 'type': 'fallback', 'proxies': members}, **legacycompat.GROUP_TEST)
                   for label, members in per]
    target = {'proxy': g['proxy'], 'direct': 'DIRECT', 'reject': 'REJECT', 'ai': g['ai'], 'cn': g['cn'],
              'final': g['final']}
    providers, rule_lines = {}, []
    plan = rules.route_plan(s)
    quic = quic_runs(plan) if s.get('block_quic', True) else {}
    for i, (kind, value, to) in enumerate(plan):
        if i in quic:
            rule_lines.append(_clash_quic_rule(quic[i]))
        t = target[to]
        if kind == 'set':
            providers[value] = {'type': 'http', 'behavior': rules.mrs_behavior(value), 'format': 'mrs',
                                'url': '%s/rules/%s.mrs' % (base_url, value), 'path': './vps2vpn/%s.mrs' % value,
                                'interval': 86400, 'proxy': 'DIRECT'}
            line = 'RULE-SET,%s,%s' % (value, t)
            # IP lists never make mihomo look a name up, except the last one (#353): a Chinese site missing
            # from every domain list would otherwise go out through the proxy and come back. Only names no
            # list knows get that far, and with respect-rules they are looked up by the remote resolver
            # through the proxy, so neither the ISP nor a Chinese resolver sees them.
            if rules.mrs_behavior(value) == 'ipcidr' and value != 'cn-ip':
                line += ',no-resolve'
            rule_lines.append(line)
        elif kind == 'suffix':
            rule_lines.append('DOMAIN-SUFFIX,%s,%s' % (value, t))
        elif kind in ('custom', 'custom-ip'):
            ip = kind == 'custom-ip'
            name = rules.custom_name(value, ip=ip)
            path = rules.custom_path(s, value, 'clash', ip=ip)
            # Mihomo reads an existing cache file before checking the URL. Keep the content digest in both.
            providers[name] = {'type': 'http', 'behavior': 'ipcidr' if ip else 'domain', 'format': 'text',
                               'url': base_url + path, 'path': './vps2vpn/' + path.rsplit('/', 1)[1],
                               'interval': 86400, 'proxy': 'DIRECT'}
            rule_lines.append('RULE-SET,%s,%s%s' % (name, t, ',no-resolve' if ip else ''))
        elif kind == 'keyword':
            rule_lines.append('DOMAIN-KEYWORD,%s,%s' % (value, t))
        elif kind == 'cidr':             # only connections made to an address: no lookup for every name here
            rule_lines.append('%s,%s,%s,no-resolve' % (rules.cidr_rule(value), value, t))
        else:
            rule_lines.append('MATCH,%s' % t)
    if not pn:
        # No proxy nodes means no outbound routing or DNS lookups. The normal
        # DNS nameserver policy refers to remote rule providers and would be
        # invalid once those providers disappear. Do not configure them at all.
        dead = []
        ph = placeholder_name(u)
        if ph:
            # Only there to show the reason in the app: it points nowhere and the only rule is REJECT.
            dead = [{'name': ph, 'type': 'socks5', 'server': PLACEHOLDER_HOST, 'port': PLACEHOLDER_PORT}]
            groups[0]['proxies'] = [ph] + groups[0]['proxies']
        return dict({'mixed-port': 7890, 'allow-lan': False, 'mode': 'rule',
                     'log-level': 'warning', 'dns': {'enable': False},
                     'proxies': dead, 'proxy-groups': groups, 'rule-providers': {},
                     'rules': ['MATCH,REJECT']}, **_panel_pin(s, _tls=tls))
    cn_dns = ['https://223.5.5.5/dns-query', 'https://1.12.12.12/dns-query']
    remote_dns = ['https://1.1.1.1/dns-query', 'https://8.8.8.8/dns-query']
    # in route_plan's order (first match wins): the named domains, then the Chinese lists
    ns_policy = {('rule-set:' if kind == 'custom' else '+.') + value: cn_dns if where == 'local' else remote_dns
                 for kind, value, where in rules.dns_entries(s)}
    ns_policy['rule-set:cn,cn-download,steam-cn,apple-cn,microsoft-cn,private'] = cn_dns
    return {
        'mixed-port': 7890, 'allow-lan': False, 'mode': 'rule', 'log-level': 'warning', 'ipv6': True,
        'unified-delay': True, 'tcp-concurrent': True, 'find-process-mode': 'strict',
        'profile': {'store-selected': True, 'store-fake-ip': True},
        # parse-pure-ip: an app that dialled an address it resolved itself still gets its name from the
        # TLS / HTTP header, so the name rules apply (as the old panel's files did).
        'sniffer': {'enable': True, 'force-dns-mapping': True, 'parse-pure-ip': True,
                    'sniff': {'HTTP': {'ports': [80, '8080-8880'], 'override-destination': True},
                              'TLS': {'ports': [443, 8443]}, 'QUIC': {'ports': [443, 8443]}},
                    'skip-domain': ['Mijia Cloud', '+.push.apple.com']},
        'dns': {
            # No AAAA answers: on a home line with poor IPv6, Chinese sites reached directly waited a second
            # or two for IPv6 first. Lines to the servers are written as addresses, so IPv6 lines still work.
            'enable': True, 'ipv6': False, 'enhanced-mode': 'fake-ip', 'fake-ip-range': '198.18.0.1/16',
            'fake-ip-filter': ['*.lan', '*.local', 'localhost.ptlogin2.qq.com', '+.msftconnecttest.com',
                               '+.msftncsi.com', 'time.*.com', 'ntp.*.com', '+.stun.*.*', '+.stun.*.*.*']
            + ['+.' + d for d in rules.BANK_DIRECT],          # banks get their real address
            'respect-rules': True,
            'default-nameserver': ['223.5.5.5', '119.29.29.29'],
            'proxy-server-nameserver': cn_dns,
            # with respect-rules, names whose traffic goes DIRECT are resolved here instead of through the proxy
            'direct-nameserver': cn_dns,
            # Foreign lookups go through the proxy, so neither the ISP nor a Chinese resolver sees them.
            'nameserver': remote_dns,
            'nameserver-policy': ns_policy,
        },
        'proxies': proxies,
        'proxy-groups': groups,
        'rule-providers': providers,
        'rules': rule_lines,
        **_panel_pin(s, _tls=tls),
    }


def _panel_pin(s, _tls=None):
    """With a self-signed certificate the vps2vpn app trusts the panel by this pin (mihomo ignores the key). The
    Hysteria 2 / TUIC entries carry it too, but a REALITY-only or a disabled account's subscription has none."""
    pin = (_tls if _tls is not None else tls_info(s))['pin']
    return {'x-vps2vpn-pin': pin} if pin else {}


def _paused(s, u):
    """A paused account gets no proxies (only the usage header and the entry that says why)."""
    if u['enabled']:
        return s
    return dict(s, reality_enabled=False, hy2_enabled=False, tuic_enabled=False, servers=[])


def with_prefs(s, u):
    """The admin's settings with this member's own routing choices on top (prefs.apply, #468)."""
    return prefs.apply(s, u)


def for_account(s, u):
    """The settings this account's subscription is built from: the admin's, the member's own routing choices
    on top (#468), and no proxies while the account is paused."""
    return with_prefs(_paused(s, u), u)


_CFG_VER_MAX = 256
_cfg_ver_lock = threading.Lock()
_cfg_ver_cache = collections.OrderedDict()
# Columns that move with traffic or with each fetch: they never reach the Clash form, so a change misses nothing.
_VOLATILE_USER = frozenset(('used_up', 'used_down', 'last_seen', 'sub_fetched_at'))


def _freeze(v):
    """A hashable copy that compares equal only when the value is the same (True is not 1, 1 is not 1.0)."""
    t = type(v)
    if t is str:
        return v
    if t is int or t is bool or v is None or t is float:
        return (t, v)
    if isinstance(v, dict):
        return (dict, tuple((k, _freeze(val)) for k, val in sorted(v.items(), key=lambda kv: str(kv[0]))))
    if isinstance(v, (list, tuple)):
        if all(type(x) is str for x in v):       # the owner's lists: thousands of names, kept as they are
            return (list, tuple(v))
        return (list, tuple(_freeze(x) for x in v))
    return (t, v)


_SYNC_RECORDS = frozenset(('idmap', 'seen', 'settled', 'billed', 'health', 'last_ok', 'error', 'fail_count',
                           'upgrade', 'upgrade_to', 'upgrade_at', 'version'))


def _freeze_server_shared(x):
    """Ignore sync bookkeeping, especially all users' traffic baselines. The caller keys this user's id separately."""
    if not isinstance(x, dict):
        return _freeze(x)
    return (dict, tuple((k, _freeze(val)) for k, val in sorted(x.items(), key=lambda kv: str(kv[0]))
                        if k not in _SYNC_RECORDS))


_last_settings = [None]
# Removed servers only affect the refresh interval header, not the Clash form.
_SKIP_SETTINGS = frozenset(('line_reports', 'brand_logo', 'brand_seal', 'servers_leaving'))


def _shared_settings(sa):
    """The settings part of a cache key, one object per version of the settings: every account's key holds the
    same one instead of its own copy of the owner's (possibly long) lists."""
    items = []
    for k, v in sorted(sa.items(), key=lambda kv: str(kv[0])):
        if k in _SKIP_SETTINGS:
            continue
        if k == 'servers' and isinstance(v, list):
            items.append((k, (list, tuple(_freeze_server_shared(x) for x in v))))
        else:
            items.append((k, _freeze(v)))
    frozen = (dict, tuple(items))
    with _cfg_ver_lock:
        if frozen == _last_settings[0]:
            return _last_settings[0]
        _last_settings[0] = frozen
    return frozen


def _cfg_version_key(sa, u, base_url, tls):
    """Everything clash() reads, so a cached version is only reused when the form would come out the same. The
    settings and the account go in whole (but for counters): a setting or column added later is covered without
    touching this. The rest is what clash() reads from outside them, the node states as they are right now."""
    from . import aicheck, cores, nodestatus, shaper
    ns_on = nodestatus.on(sa)
    servers = sa.get('servers') or ()
    try:
        uid_key = str(u['id'])
    except (KeyError, IndexError, TypeError):
        uid_key = ''
    user_lids = tuple(
        _freeze(x['idmap'].get(uid_key)) if isinstance(x, dict) and isinstance(x.get('idmap'), dict) else None
        for x in servers
    )
    return (
        base_url,
        _shared_settings(sa),
        user_lids,
        _freeze({k: u[k] for k in (u.keys() if hasattr(u, 'keys') else ()) if k not in _VOLATILE_USER}),
        (tls['sni'], tls['pin']),
        own_country(), aicheck.score(aicheck.latest()),
        _freeze(legacycompat.layout()),
        bool(system.hopping_listed(sa)), bool(shaper.active()), bool(cores.can_slow_here(sa)),
        _freeze([nodestatus.of(sa, db.MAIN_SERVER)['state']] +
                [nodestatus.current(x.get('status'))['state'] for x in servers]) if ns_on else None,
    )


def config_version(s, u, base_url):
    """A short value that changes whenever this account's subscription would: a server, port, key or name, the
    routing rules, the account being paused. api/me sends it, so our app (which reads api/me far more often than
    it refreshes the subscription) updates at once after a change instead of at the next refresh. Built from
    the Clash form, which holds everything the other formats do. The AI group's order follows the daily AI
    check, so it can also change once a day with nothing else changed."""
    # The key is built from the admin's settings, not the member's copy of them: the member's choices are in
    # the account's row (the key holds it whole), and every account's key then shares one frozen settings
    # object instead of each holding its own (_shared_settings).
    base = _paused(s, u)
    sa = with_prefs(base, u)
    tls = tls_info(sa)
    key = _cfg_version_key(base, u, base_url, tls)
    try:
        with _cfg_ver_lock:
            cached = _cfg_ver_cache.get(key)
            if cached is not None:
                _cfg_ver_cache.move_to_end(key)
                return cached
    except TypeError:
        key = None
    config = clash(sa, u, base_url, _tls=tls)
    # Moving a rule file behind an inline exception changes DNS selection even if all key/value pairs are
    # identical. Preserve their order in the version hash without forcing a refresh on profiles without files.
    policy = config['dns'].get('nameserver-policy', {})
    if any(k.startswith('rule-set:custom-') for k in policy):
        config['dns']['nameserver-policy'] = list(policy.items())
    body = json.dumps(config, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    ver = hashlib.sha256(body.encode()).hexdigest()[:16]
    if key is not None:
        with _cfg_ver_lock:
            try:
                _cfg_ver_cache[key] = ver
                _cfg_ver_cache.move_to_end(key)
                if len(_cfg_ver_cache) > _CFG_VER_MAX:
                    _cfg_ver_cache.popitem(last=False)
            except TypeError:
                pass
    return ver


def _profile_json(profile):
    # Retain line breaks for large profiles without indenting every level of the tree.
    return json.dumps(profile, ensure_ascii=False, separators=(',\n ', ': '))


def clash_yaml(s, u, base_url):
    """JSON is valid YAML 1.2, and every Clash/mihomo build reads it as a YAML profile."""
    # a comment line: a line break in the name (older panels let a rename through) would end it and add YAML
    name = _UNSAFE_LINE_RE.sub(' ', str(u['name']))
    return '# vps2vpn %s - %s\n' % (name, time.strftime('%Y-%m-%d %H:%M')) + \
        _profile_json(clash(s, u, base_url))


# --- sing-box (1.12+ format) -----------------------------------------------------
def singbox(s, u, base_url):
    g = names(s)
    outs = []
    ns = nodes(s, u)
    for n in ns:
        if n['type'] == 'hy2':
            o = {'type': 'hysteria2', 'tag': n['name'], 'server': n['server'],
                 'password': n['password'], 'tls': {'enabled': True, 'server_name': n['sni'], 'alpn': ['h3']}}
            if n.get('pem'):
                o['tls']['certificate'] = n['pem'].strip().splitlines()
            if n.get('hop'):
                # sing-box uses either server_port or server_ports; with both it ignores the hopping range
                o['server_ports'] = [n['hop'].replace('-', ':')]
                o['hop_interval'] = '30s'
            else:
                o['server_port'] = n['port']
            if n.get('obfs'):
                o['obfs'] = {'type': 'salamander', 'password': n['obfs']}
        elif n['type'] == 'tuic':
            o = {'type': 'tuic', 'tag': n['name'], 'server': n['server'], 'server_port': n['port'], 'uuid': n['uuid'],
                 'password': n['password'], 'congestion_control': 'bbr', 'udp_relay_mode': 'native', 'zero_rtt_handshake': False,
                 'tls': {'enabled': True, 'server_name': n['sni'], 'alpn': ['h3']}}
            if n.get('pem'):
                o['tls']['certificate'] = n['pem'].strip().splitlines()
        else:
            o = {'type': 'vless', 'tag': n['name'], 'server': n['server'], 'server_port': n['port'], 'uuid': n['uuid'],
                 'flow': 'xtls-rprx-vision', 'packet_encoding': 'xudp',
                 'tls': {'enabled': True, 'server_name': n['sni'], 'utls': {'enabled': True, 'fingerprint': 'chrome'},
                         'reality': {'enabled': True, 'public_key': n['pbk'], 'short_id': n['sid']}}}
        outs.append(o)
    tags = [o['tag'] for o in outs]
    if not tags:
        # A disabled or exhausted subscription must not silently switch from
        # proxy to direct Internet access when all usable nodes disappear.
        dead = []
        ph = placeholder_name(u)
        if ph:
            # Shows the reason in the app; never used: the only route rule rejects everything.
            dead = [{'type': 'selector', 'tag': g['proxy'], 'outbounds': [ph], 'default': ph},
                    {'type': 'socks', 'tag': ph, 'server': PLACEHOLDER_HOST, 'server_port': PLACEHOLDER_PORT}]
        return {
            'log': {'level': 'warn'},
            'inbounds': [
                {'type': 'tun', 'tag': 'tun-in', 'address': ['172.19.0.1/30', 'fdfe:dcba:9876::1/126'],
                 'auto_route': True, 'strict_route': True, 'stack': 'mixed'},
                {'type': 'mixed', 'tag': 'mixed-in', 'listen': '127.0.0.1', 'listen_port': 7890},
            ],
            'outbounds': [{'type': 'direct', 'tag': 'direct'}] + dead,
            'route': {'rules': [{'action': 'reject'}], 'final': 'direct', 'auto_detect_interface': True},
        }
    per = server_groups(ns)
    many = len(per) > 1
    # With several servers "Auto" holds the servers' own groups, as in Clash and Shadowrocket, and only fails over.
    auto_group = {'type': 'urltest', 'tag': g['auto'], 'outbounds': auto_servers(ns, per, s) if many else tags,
                  'url': 'https://www.gstatic.com/generate_204', 'interval': '5m',
                  'tolerance': STICKY_TOLERANCE if many else 150}
    groups = [{'type': 'selector', 'tag': g['proxy'],
               'outbounds': [g['auto']] + ([x[0] for x in per] if many else []) + ([] if many and compact(s) else tags),
               'default': g['auto']},
              auto_group]
    if many:
        groups += [{'type': 'urltest', 'tag': label, 'outbounds': members, 'url': 'https://www.gstatic.com/generate_204',
                    'interval': '5m', 'tolerance': 150} for label, members in per]
    if s.get('ai_group', True):
        if many:
            # the best server for AI until it is down (a urltest cannot be picked by hand; "Proxy" stays the last resort)
            groups.append({'type': 'urltest', 'tag': g['ai'], 'outbounds': ai_failover(ns, per, s)[0] + [g['proxy']],
                           'url': 'https://www.gstatic.com/generate_204', 'interval': '5m', 'tolerance': STICKY_TOLERANCE})
        else:
            groups.append({'type': 'selector', 'tag': g['ai'], 'outbounds': [g['proxy']] + tags, 'default': g['proxy']})
    groups += [{'type': 'selector', 'tag': g['cn'], 'outbounds': ['direct', g['proxy']]},
               {'type': 'selector', 'tag': g['final'], 'outbounds': [g['proxy'], 'direct']}]
    target = {'proxy': g['proxy'], 'direct': 'direct', 'ai': g['ai'], 'cn': g['cn'], 'final': g['final']}
    route_rules = [{'action': 'sniff'}, {'protocol': 'dns', 'action': 'hijack-dns'},
                   {'ip_is_private': True, 'outbound': 'direct'}]
    rule_sets, final = [], g['final']
    plan = rules.route_plan(s)
    quic = quic_runs(plan) if s.get('block_quic', True) else {}
    for i, (kind, value, to) in enumerate(plan):
        if i in quic:
            route_rules += _singbox_quic_rules(quic[i])
        if kind == 'final':
            final = target[to]
            continue
        if kind == 'set' and value == 'cn-ip':
            # A name in no list was answered with a fake address (#356): look it up now, through the proxy with
            # the remote resolver, so a Chinese site that is in no list still goes direct (#353). Only names
            # that got this far are looked up; like Clash's cn-ip rule without no-resolve.
            route_rules.append({'action': 'resolve', 'server': 'remote'})
        if kind == 'custom':             # one of the owner's long lists, as a rule file (rules.CUSTOM_INLINE_MAX)
            rule_sets.append({'type': 'remote', 'tag': rules.custom_name(value), 'format': 'source',
                              'url': base_url + rules.custom_path(s, value, 'singbox'), 'download_detour': 'direct',
                              'update_interval': '1d'})
        elif kind == 'custom-ip':
            rule_sets.append({'type': 'remote', 'tag': rules.custom_name(value, ip=True), 'format': 'source',
                              'url': base_url + rules.custom_path(s, value, 'singbox', ip=True),
                              'download_detour': 'direct', 'update_interval': '1d'})
        rule = _singbox_match(kind, value)
        if to == 'reject':
            rule['action'] = 'reject'
        else:
            rule['outbound'] = target[to]
        if not _singbox_merge(route_rules, rule):
            route_rules.append(rule)
        if kind == 'set':
            rule_sets.append({'type': 'remote', 'tag': value, 'format': 'binary',
                              'url': '%s/rules/%s.srs' % (base_url, value), 'download_detour': 'direct',
                              'update_interval': '1d'})
    cn_sets = ['private', 'cn', 'cn-download', 'steam-cn', 'apple-cn', 'microsoft-cn']
    # in route_plan's order (first match wins): the named domains, one rule per run going to the same resolver,
    # then the Chinese lists. Every other name gets a fake address (#356), like Clash's fake-ip: the app
    # connects at once and the server looks the name up, instead of a lookup through the tunnel first, one
    # round trip to the VPS (150-300 ms from China) for each new foreign name. Only addresses (A/AAAA) are
    # faked; other record types of those names are asked through the proxy, as before.
    runs = []
    for kind, value, where in rules.dns_entries(s):
        field = 'rule_set' if kind == 'custom' else 'domain_suffix'
        if field == 'domain_suffix' and runs and runs[-1][:2] == (field, where):
            runs[-1][2].append(value)
        else:
            runs.append((field, where, [value]))
    dns_rules = []
    for field, where, values in runs:
        if where == 'remote':
            dns_rules.append({field: values, 'query_type': ['A', 'AAAA'], 'server': 'fakeip'})
        dns_rules.append({field: list(values), 'server': where})
    dns_rules.append({'rule_set': cn_sets, 'server': 'local'})
    # names that need a real address: the local network, and Windows' connectivity check (with a fake one it
    # reports "no internet")
    dns_rules.append({'domain_suffix': FAKEIP_SKIP, 'server': 'local'})
    dns_rules.append({'query_type': ['A', 'AAAA'], 'server': 'fakeip'})
    return {
        'log': {'level': 'warn'},
        'dns': {
            'servers': [
                {'type': 'https', 'tag': 'remote', 'server': '1.1.1.1', 'detour': g['proxy']},
                {'type': 'https', 'tag': 'local', 'server': '223.5.5.5'},
                {'type': 'fakeip', 'tag': 'fakeip', 'inet4_range': '198.18.0.0/15', 'inet6_range': 'fc00::/18'},
            ],
            'rules': dns_rules,
            'final': 'remote', 'strategy': 'prefer_ipv4',
        },
        'inbounds': [
            {'type': 'tun', 'tag': 'tun-in', 'address': ['172.19.0.1/30', 'fdfe:dcba:9876::1/126'],
             'auto_route': True, 'strict_route': True, 'stack': 'mixed'},
            {'type': 'mixed', 'tag': 'mixed-in', 'listen': '127.0.0.1', 'listen_port': 7890},
        ],
        'outbounds': groups + outs + [{'type': 'direct', 'tag': 'direct'}],
        'route': {'rules': route_rules, 'rule_set': rule_sets, 'final': final, 'auto_detect_interface': True,
                  'default_domain_resolver': 'local'},
        # the fake addresses an app may still hold survive a restart of the app
        'experimental': {'cache_file': {'enabled': True, 'store_fakeip': True}},
    }


def _singbox_match(kind, value):
    if kind == 'custom':
        return {'rule_set': rules.custom_name(value)}
    if kind == 'custom-ip':
        return {'rule_set': rules.custom_name(value, ip=True)}
    if kind == 'keyword':
        return {'domain_keyword': [value]}
    if kind == 'cidr':
        return {'ip_cidr': [value]}
    return {'rule_set': value} if kind == 'set' else {'domain_suffix': [value]}


_SB_QUIC = {'network': ['udp'], 'port': [443], 'action': 'reject'}


def _singbox_merge(route_rules, rule):
    """A run of names (or address blocks) going to the same place is one rule: same first match, fewer rules."""
    last = route_rules[-1]
    for field in ('domain_suffix', 'ip_cidr'):
        if field in rule and set(rule) == set(last) and all(last[k] == rule[k] for k in rule if k != field):
            last[field] = last[field] + rule[field]
            return True
    return False


def _singbox_quic_rules(run):
    """Refuse QUIC to a run of proxied matches (see quic_runs); sing-box answers a refused UDP packet with ICMP
    port unreachable, so the app moves to TCP at once."""
    if any(kind == 'final' for kind, _ in run):
        return [dict(_SB_QUIC)]
    out = []
    for kind, value in run:
        rule = dict(_singbox_match(kind, value), **_SB_QUIC)
        if not (out and _singbox_merge(out, rule)):
            out.append(rule)
    return out


FAKEIP_SKIP = ['lan', 'local', 'localdomain', 'home.arpa', 'msftconnecttest.com', 'msftncsi.com']


# --- Shadowrocket (native config: nodes + groups + rules + DNS in one file) ------------------
def _sr_safe(v):
    v = str(v)
    if any(c in v for c in '\r\n,='):
        raise ValueError('field not allowed in a Shadowrocket line: %r' % v[:20])
    return v


def _sr_pin(fp):
    """Shadowrocket hpkp = SHA-256 of the certificate DER, written AA:BB:..."""
    fp = fp.replace(':', '').upper()
    return ':'.join(fp[i:i + 2] for i in range(0, 64, 2)) if len(fp) == 64 else ''


def _sr_label(text):
    # Text names can come from a joined node's join code. Unlike JSON/YAML,
    # Shadowrocket's INI-like syntax treats raw newlines as new records.
    safe = _UNSAFE_LINE_RE.sub(' ', str(text))
    return safe.replace(',', ' ').replace('=', '-').strip()


def _sr_name(n):
    return _sr_label(n['name'])


def shadowrocket_proxy(n):
    """One [Proxy] line, or None for an entry Shadowrocket cannot express safely."""
    host = _sr_safe(n['server'])
    if n['type'] == 'reality':
        params = [('password', n['uuid']), ('tls', 'true'), ('peer', n['sni']), ('pbk', n['pbk']), ('sid', n['sid']),
                  ('xtls', '2'), ('fingerprint', 'chrome'), ('udp', '1')]
        head = 'vless, %s, %d' % (host, n['port'])
    elif n['type'] in ('hy2', 'tuic'):
        obfs = n.get('obfs') if n['type'] == 'hy2' else ''
        # Salamander goes in Shadowrocket's obfsParam (its published Hysteria2 line: auth=, obfsParam=). Dropping
        # the node instead left a Hysteria-only server with no node at all; if an app build ignored the field,
        # the node only fails its group's URL test and Reality/TUIC take over (#283). The panel only stores
        # [A-Za-z0-9._~@%+=^-]; anything else (an old backup, a joined server) is not written into the line.
        if obfs and not _SR_OBFS_RE.fullmatch(obfs):
            return None
        common = [('udp', '1'), ('peer', n['sni']), ('alpn', 'h3')]
        if n.get('pin'):
            common.append(('hpkp', _sr_pin(n['pin'])))
        if n['type'] == 'hy2':
            # No port hopping: its "443,20000-40000" form collides with the comma-separated line.
            head, params = 'hysteria2, %s, %d' % (host, n['port']), [('auth', n['password'])] + \
                ([('obfsParam', obfs)] if obfs else []) + common
        else:
            head = 'tuic, %s, %d' % (host, n['port'])
            params = [('password', n['password']), ('user', n['uuid'])] + common + \
                [('congestion_control', 'bbr'), ('udp_relay_mode', 'native')]
    else:
        return None
    # Credentials bypass _sr_safe for comma escaping; never emit record separators.
    if any(_UNSAFE_LINE_RE.search(str(v)) for _, v in params):
        return None
    return '%s = %s, %s' % (_sr_name(n), head, ', '.join('%s=%s' % (k, _sr_safe(v) if k not in ('auth', 'password', 'obfsParam')
                                                                       else str(v).replace(',', '%2C'))
                                                          for k, v in params))


def _sr_line_group(s, label, members, test):
    """A server's own Shadowrocket group (or the only server's "Auto"): see LINE_TOLERANCE."""
    if members and line_pick(s, members):
        return '%s = url-test, %s, %s, tolerance=%d' % (label, ', '.join(members), test, LINE_TOLERANCE)
    return '%s = fallback, %s, %s' % (label, ', '.join(members) or 'REJECT', test)


def shadowrocket(s, u, base_url, sub_url=''):
    g = names(s)
    ns = nodes(s, u)
    old = bool(legacycompat.layout())
    if old:     # a panel moved over: like its Shadowrocket file, Reality over IPv4 only
        ns = [n for n in ns if n['type'] == 'reality' and ':' not in n['server']]
    lines, ok = [], []
    for n in ns:
        line = shadowrocket_proxy(n)
        if line:
            lines.append(line)
            ok.append(n)
    pn = [_sr_name(n) for n in ok]
    ph = _sr_label(placeholder_name(u)) if not ok else ''
    if ph:
        # Shows the reason in the app; points nowhere and the only rule is FINAL,REJECT.
        lines.append('%s = socks5, %s, %d' % (ph, PLACEHOLDER_HOST, PLACEHOLDER_PORT))
    raw_per = server_groups(ok)
    per = [(_sr_label(label), [_sr_name(n) for n in ok if n['group'] == label]) for label, _ in raw_per]
    many = len(per) > 1
    test = 'url=http://www.gstatic.com/generate_204, interval=120, timeout=5'
    groups = ['%s = select, %s' % (g['proxy'], ', '.join(([ph] if ph else []) + [g['auto']] +
                                                         ([p[0] for p in per] if many else []) +
                                                         ([] if many and compact(s) else pn)))]
    if many:
        label_of = {raw: p[0] for p, (raw, _) in zip(per, raw_per)}
        groups.append('%s = fallback, %s, %s' % (
            g['auto'], ', '.join(label_of[raw] for raw in auto_servers(ok, raw_per, s)), test))
        groups += [_sr_line_group(s, label, m, test) for label, m in per if m]
    else:
        groups.append(_sr_line_group(s, g['auto'], pn, test))
    if s.get('ai_group', True):
        if many:
            for label, kind, members in _ai_groups(ok, raw_per, s):
                choices = ', '.join(_sr_label(m) for m in members)
                groups.append('%s = %s, %s%s' % (label, kind, choices, ', ' + test if kind == 'fallback' else ''))
        else:
            groups.append('%s = select, %s' % (g['ai'], ', '.join([g['proxy']] + pn)))
    groups += ['%s = select, DIRECT, %s' % (g['cn'], g['proxy']), '%s = select, %s, DIRECT' % (g['final'], g['proxy'])]
    if old and pn:
        labels = [p[0] for p in per]
        groups = ['%s = select, %s' % (g['proxy'], ', '.join(labels))]
        if s.get('ai_group', True):
            groups.append('%s = select, %s' % (g['ai'], ', '.join([g['proxy']] + labels)))
        groups += ['%s = select, DIRECT, %s' % (g['cn'], g['proxy']), '%s = select, %s, DIRECT' % (g['final'], g['proxy'])]
        groups += ['%s = fallback, %s, %s' % (label, ', '.join(m), test) for label, m in per if m]
    target = {'proxy': g['proxy'], 'direct': 'DIRECT', 'reject': 'REJECT', 'ai': g['ai'], 'cn': g['cn'],
              'final': g['final']}
    rule_lines = []
    for kind, value, to in rules.route_plan(s):
        t = target[to]
        if kind == 'set':
            line = 'RULE-SET,%s/rules/%s.list,%s' % (base_url, value, t)
            if rules.mrs_behavior(value) == 'ipcidr':
                line += ',no-resolve'
            rule_lines.append(line)
        elif kind == 'suffix':
            rule_lines.append('DOMAIN-SUFFIX,%s,%s' % (value, t))
        elif kind == 'custom':
            rule_lines.append('RULE-SET,%s%s,%s' % (base_url, rules.custom_path(s, value, 'shadowrocket'), t))
        elif kind == 'custom-ip':
            rule_lines.append('RULE-SET,%s%s,%s,no-resolve' % (base_url, rules.custom_path(s, value, 'shadowrocket', ip=True), t))
        elif kind == 'keyword':
            rule_lines.append('DOMAIN-KEYWORD,%s,%s' % (value, t))
        elif kind == 'cidr':
            rule_lines.append('%s,%s,%s,no-resolve' % (rules.cidr_rule(value), value, t))
        else:
            rule_lines.append('FINAL,%s,dns-failed' % t)
    if not pn:
        # Ordinary DIRECT routing rules must not remain active after every
        # proxy has been withdrawn.
        rule_lines = ['FINAL,REJECT,dns-failed']
    general = [
        '[General]',
        'bypass-system = true',
        'skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, 127.0.0.1, localhost, *.local, captive.apple.com',
        'tun-excluded-routes = 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, '
        '192.0.2.0/24, 192.88.99.0/24, 192.168.0.0/16, 198.51.100.0/24, 203.0.113.0/24, 224.0.0.0/4, 255.255.255.255/32, '
        'fc00::/7, fe80::/10, ff00::/8, ::1/128',
        # Chinese resolvers only see Chinese names: foreign names are sent to the proxy unresolved.
        'dns-server = https://223.5.5.5/dns-query, https://1.12.12.12/dns-query',
        'fallback-dns-server = system',
        'ipv6 = true',
        'prefer-ipv6 = false',
        'dns-direct-system = false',
        'icmp-auto-reply = true',
        'always-reject-url-rewrite = false',
        'private-ip-answer = true',
        'dns-direct-fallback-proxy = true',
        # banks and payment: their apps get the real address, not a fake one (as Clash's fake-ip-filter)
        'always-real-ip = ' + ', '.join(x for d in rules.BANK_DIRECT for x in (d, '*.' + d)),
        'udp-policy-not-supported-behaviour = REJECT',
    ]
    if sub_url:
        general.append('update-url = %s?format=shadowrocket' % sub_url)
    head = '# vps2vpn %s - %s\n# Nodes, routing and DNS in one file. Pick this config, set Global Routing to "Config".\n' % (
        _sr_label(u['name']), time.strftime('%Y-%m-%d %H:%M'))
    return head + '\n'.join(general) + '\n\n[Proxy]\n' + '\n'.join(lines) + '\n\n[Proxy Group]\n' + \
        '\n'.join(groups) + '\n\n[Rule]\n' + '\n'.join(rule_lines) + '\n'


# --- choose a format from the client's User-Agent ---------------------------------
def detect_format(ua, wanted='', accept=None):
    """'' means "show the web page". `accept` is the Accept header: when given, only a client asking for
    text/html gets the page, and any app we do not recognise (Happ, Streisand, V2Box...) the plain share
    links. Without it an unknown User-Agent means a browser, as before."""
    if wanted in ('clash', 'singbox', 'links', 'shadowrocket'):
        return wanted
    ua = (ua or '').lower()
    if any(k in ua for k in ('sing-box', 'singbox', 'hiddify', 'karing', 'sfa', 'sfi', 'sfm')):
        return 'singbox'
    # 'meta' alone: Clash.Meta builds, but not Facebook's and Instagram's in-app browser ("MetaIAB").
    if (any(k in ua for k in ('clash', 'mihomo', 'stash', 'flclash', 'verge', 'nyanpasu'))
            or re.search(r'(?<![a-z])meta(?!iab)', ua)):
        return 'clash'
    if any(k in ua for k in ('shadowrocket', 'v2ray', 'nekobox', 'nekoray', 'quantumult', 'surge', 'loon')):
        return 'links'
    if accept is not None and 'text/html' not in accept.lower():
        return 'links'      # an unknown app: the generic share-link list imports almost everywhere
    return ''      # a browser: show the landing page


def render(fmt, s, u, base_url, quota_gb=None):
    """(content_type, body, extra_headers). `quota_gb`: the account's effective quota (after what it shares
    with invitees), used for the low-data heads-up; defaults to its own quota."""
    title = s['node_name'] or 'vps2vpn'
    qname = urllib.parse.quote(title, safe='')
    st = status_text(u)
    # A paused account has nothing to use until it is switched on again (a top-up, the monthly reset, a new date,
    # the end of a device pause). Apps that go by this header would keep the empty profile for the whole interval
    # (12 hours by default) after that: a paused one asks again every hour.
    headers = {'Subscription-Userinfo': userinfo_header(u, quota_gb),
               'Profile-Update-Interval': str(PAUSED_UPDATE_HOURS if st else refresh_hours(s)),
               'Content-Disposition': "attachment; filename*=UTF-8''%s" % qname,
               'Profile-Title': header_b64(title),
               # the person's own page (usage, requests); a browser opening the subscription link gets it
               'Profile-Web-Page-Url': safe_header('%s/s/%s' % (base_url, u['sub_token'])),
               'Cache-Control': 'no-store'}
    support = s.get('support_url') or ''
    if support and re.fullmatch(SUPPORT_URL_RE, support):
        headers['Support-Url'] = support
    if st and u.get('disabled_reason') == 'devices':
        # ends by itself: asking the admin cannot help
        headers['Announce'] = header_b64('%s %s - 几分钟后自动恢复，请先断开多余的设备 / '
                                         'resumes by itself in a few minutes; disconnect the extra devices' % st)
    elif st:
        headers['Announce'] = header_b64('%s %s - 请联系管理员 / Contact the admin' % st)
    else:
        from . import nodestatus
        warn = warning_text(u, quota_gb)
        if warn:
            headers['Announce'] = header_b64('%s，续期或加流量请联系管理员 / Account %s - contact the admin' % warn)
        elif nodestatus.on(s):
            # the apps that show Announce (Hiddify, Happ...) say which server is down for maintenance; the node
            # list itself never changes for it (docs/phase2-api.md 3.3)
            m = nodestatus.maintenance_text(s, u)
            if m:
                headers['Announce'] = header_b64('维护中 / Maintenance: %s' % m)
    if fmt == 'clash':
        return 'text/yaml; charset=utf-8', clash_yaml(s, u, base_url), headers
    if fmt == 'singbox':
        return 'application/json; charset=utf-8', _profile_json(singbox(s, u, base_url)), headers
    if fmt == 'shadowrocket':
        headers['Content-Disposition'] = "attachment; filename*=UTF-8''%s.conf" % qname
        return 'text/plain; charset=utf-8', shadowrocket(s, u, base_url, '%s/s/%s' % (base_url, u['sub_token'])), headers
    return 'text/plain; charset=utf-8', links_base64(s, u), headers


def link_pin(s, sub_url):
    """The panel certificate's SHA-256 when `sub_url` is a plain-http link (no trusted certificate), else ''.
    Carried in the vps2vpn app's import link so the app can fetch over HTTPS and trust the self-signed
    certificate by this pin, from a link handed over out of band, instead of a pin read from a plain-http answer."""
    if not str(sub_url).startswith('http://'):
        return ''
    try:
        return tls_info(s)['pin']
    except (OSError, KeyError, ValueError):
        return ''


def import_links(sub_url, name, pin=''):
    """One-tap import URLs for common apps. With `pin` (link_pin()), the vps2vpn app's link also carries
    `pin` and `https_url`, the same subscription over HTTPS on the same port: apps that know them fetch it
    there and trust only that certificate; older ones ignore both and use `url` as before."""
    q = urllib.parse.quote(sub_url, safe='')
    qn = urllib.parse.quote(name, safe='')
    b64 = base64.b64encode(sub_url.encode()).decode()
    own = 'vps2vpn://install-config?url=%s&name=%s' % (urllib.parse.quote(sub_url + '?format=clash', safe=''), qn)
    if pin and _PIN_HEX_RE.fullmatch(pin) and sub_url.startswith('http://'):
        own += '&pin=%s&https_url=%s' % (pin, urllib.parse.quote('https://' + sub_url[7:] + '?format=clash', safe=''))
    return {
        # our own client (Windows): opens it and imports in one click
        'vps2vpn': own,
        'clash': 'clash://install-config?url=%s&name=%s' % (urllib.parse.quote(sub_url + '?format=clash', safe=''), qn),
        'shadowrocket': 'shadowrocket://add/sub://%s?remark=%s' % (b64, qn),
        # the full config (nodes + routing + DNS), not just a node list
        'shadowrocket_conf': 'shadowrocket://config/add/%s' % urllib.parse.quote(sub_url + '?format=shadowrocket', safe=''),
        'singbox': 'sing-box://import-remote-profile?url=%s#%s' % (urllib.parse.quote(sub_url + '?format=singbox', safe=''), qn),
        'hiddify': 'hiddify://import/%s#%s' % (urllib.parse.quote(sub_url + '?format=singbox', safe=''), qn),
        'v2rayng': 'v2rayng://install-sub?url=%s&name=%s' % (q, qn),
        # iPhone apps besides Shadowrocket: Stash reads the Clash config, Karing picks its format by User-Agent
        'stash': 'stash://install-config?url=%s&name=%s' % (urllib.parse.quote(sub_url + '?format=clash', safe=''), qn),
        'karing': 'karing://install-config?url=%s&name=%s' % (q, qn),
    }
