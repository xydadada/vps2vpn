"""Server-side configs for Xray (VLESS+REALITY), Hysteria 2 and sing-box (TUIC), applying them, and reading
traffic and who is online."""
import contextlib
import copy
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
import uuid

from . import certs, db, legacycompat, netio, paths, shaper, system, xraygrpc

XRAY_UNIT = 'vps2vpn-xray'
HY2_UNIT = 'vps2vpn-hysteria'
TUIC_UNIT = 'vps2vpn-tuic'
TUIC_CONNECTIONS_MAX = 16 << 20   # sing-box /connections body; never buffer an unbounded one
XRAY_ONLINE_BUDGET = 8           # seconds for all per-account Xray address lookups in one online snapshot
XRAY_INBOUND = 'reality'          # tag of the REALITY inbound, used by the user API (`xray api adu`)
_ENABLED = {XRAY_UNIT: 'reality_enabled', HY2_UNIT: 'hy2_enabled', TUIC_UNIT: 'tuic_enabled'}

_apply_lock = threading.Lock()
_online_lock = threading.Lock()        # guards _online_cache only; never held while asking the cores
_online_refresh_lock = threading.Lock()  # single-flight: one thread refreshes, the others serve the cache


def _listen_addr():
    """'::' when this machine has IPv6 (dual-stack sockets), else '0.0.0.0' so the cores still start."""
    try:
        sk = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    except OSError:
        return '0.0.0.0'
    try:
        sk.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sk.bind(('::', 0))
        return '::'
    except OSError:
        return '0.0.0.0'
    finally:
        sk.close()


def can_slow_here(s=None):
    """This server holds a slowed-down account to its speed: limits work here and it has a protocol besides
    Hysteria (which cannot hold one account to a speed)."""
    s = s or db.settings()
    return shaper.active() and bool(s['reality_enabled'] or s.get('tuic_enabled'))


def active_users():
    """Accounts the cores here serve: enabled, and (a main server's own accounts) allowed on this server. A
    slowed-down account is left out where it cannot be held to its speed (it runs on servers that can). On a
    joined server that holds for the main server's accounts too: the main decides from this server's last
    answer, and this server checks again now, in case Reality/TUIC or the limits stopped working since."""
    users = db.users()
    here = None
    out = []
    for u in users:
        if not u['enabled'] or not (u['remote_id'] or db.allowed_on(u, db.MAIN_SERVER)):
            continue
        if u['throttled']:
            if here is None:
                here = can_slow_here()
            # an id too large for a mark of its own cannot be held to its speed either (see shaper.markable)
            if not here or not shaper.markable(u['id']):
                continue
        out.append(u)
    return out


def limits(users):
    """{uid: Mbps} of the accounts held to a speed here, or {} where limits cannot be enforced. An account
    whose id does not fit in a mark is left out, like every account on a server without limits."""
    if not users or not shaper.active():
        return {}
    out = {}
    for u in users:
        uid = u['id']
        if shaper.markable(uid):
            mbps = db.limit_mbps(u)
            if mbps > 0:
                out[uid] = mbps
    return out


def email(u):
    """Stats key Xray reports traffic under."""
    return 'u%d' % u['id']


def hy2_stat_id(u):
    """Hysteria's stats id of an account: u<id> plus a tag of its password. A new password (a new link, "sign
    out other devices") gives a new id, so the connections opened with the old one become strays that
    hy2_kick_strays closes; with the bare u<id> they stayed open until the app dropped them."""
    return '%s.%s' % (email(u), hashlib.sha256(u['hy2_pass'].encode()).hexdigest()[:8])


_STAT_TAG = re.compile(r'[0-9a-f]{8}\Z')


def _stat_uid(label):
    """Parse a core's u<id> marker (Hysteria's may end in .<password tag>, see hy2_stat_id) without Unicode-digit
    or bigint surprises."""
    if not isinstance(label, str) or not label.startswith('u'):
        return None
    dot = label.find('.', 1)
    if dot != -1:
        if not _STAT_TAG.match(label, dot + 1):
            return None
        digits = label[1:dot]
    else:
        digits = label[1:]
    if not digits or len(digits) > 19 or not digits.isascii() or not digits.isdecimal():
        return None
    uid = int(digits)
    return uid if 0 < uid < (1 << 63) else None


def xray_config(s, users):
    clients = [{'id': u['uuid'], 'flow': 'xtls-rprx-vision', 'email': email(u)} for u in users]
    # Private destinations are blocked by IP and by name. Sniffing is not routeOnly, so a sniffed (possibly
    # spoofed) SNI/Host replaces the destination and is resolved here (IPIfNonMatch) before geoip:private
    # is checked: a client cannot reach 127.0.0.1 / LAN addresses by sending a fake domain.
    rules = [{'ip': ['geoip:private'], 'outboundTag': 'block'}]
    # geosite.dat ships with Xray and install.sh puts it next to the binary; without it Xray would refuse the
    # whole config, so the name rule is only added when the file is there (IPIfNonMatch still covers names).
    if not paths.LIVE or os.path.exists(os.path.join(os.path.dirname(paths.XRAY_BIN), 'geosite.dat')):
        rules.append({'domain': ['geosite:private'], 'outboundTag': 'block'})
    if s['block_bt']:
        rules.append({'protocol': ['bittorrent'], 'outboundTag': 'block'})
    held = limits(users)
    # A limited account leaves through an outbound of its own whose connections carry its mark (see shaper).
    # The rule's ruleTag lets the panel take it out of the running core again (`xray api rmrules`).
    rules += [{'user': ['u%d' % uid], 'outboundTag': 'lim%d' % uid, 'ruleTag': 'lim%d' % uid} for uid in sorted(held)]
    out_sockopt = {'domainStrategy': 'UseIP', 'tcpKeepAliveIdle': 60, 'tcpKeepAliveInterval': 15, 'tcpUserTimeout': 30000}
    limited_out = [{'protocol': 'freedom', 'tag': 'lim%d' % uid,
                    'streamSettings': {'sockopt': dict(out_sockopt, mark=shaper.mark(uid))}}
                   for uid in sorted(held)]
    return {
        'log': {'loglevel': 'warning', 'access': 'none'},
        # HandlerService lets the panel add and remove users in the running core instead of restarting it
        # (_xray_live_update), RoutingService move one onto or off a speed limit (_xray_live_limits)
        'api': {'tag': 'api', 'listen': '127.0.0.1:%d' % s['traffic_api_port'],
                'services': ['HandlerService', 'StatsService', 'RoutingService']},
        'stats': {},
        'policy': {'levels': {'0': {'statsUserUplink': True, 'statsUserDownlink': True, 'statsUserOnline': True,
                                    'handshake': 4, 'connIdle': 300, 'bufferSize': 64}},
                   'system': {}},
        # encrypted DNS when reachable from this server, the system resolver otherwise.
        # unexpectedIPs drops private addresses from every answer (#314): the router (IPIfNonMatch) and the
        # outbound (UseIP) each look the name up again, so with a TTL-0 record a name could answer public to the
        # geoip:private rule and private to the dial. Filtered at the resolver, no lookup can return one.
        'dns': {'servers': [{'address': a, 'unexpectedIPs': ['geoip:private']}
                            for a in ['https+local://%s/dns-query' % ip for ip, _ in doh_choice(s)[:2]]
                            + ['localhost']],
                # A name whose answer has expired is served from the cache at once and looked up again in the
                # background: a lookup Xray has to wait for added ~0.15 s to the first byte (lab, #427). Answers
                # were filtered (unexpectedIPs) when they were cached, so this cannot bring back a private address.
                'serveStale': True, 'serveExpiredTTL': 3600,
                'queryStrategy': 'UseIP'},
        'inbounds': [{
            'tag': XRAY_INBOUND, 'listen': _listen_addr(), 'port': s['reality_port'], 'protocol': 'vless',
            'settings': {'clients': clients, 'decryption': 'none'},
            'streamSettings': {
                'network': 'raw', 'security': 'reality',
                'sockopt': {'tcpFastOpen': True, 'tcpKeepAliveIdle': 60, 'tcpKeepAliveInterval': 15, 'tcpUserTimeout': 30000},
                'realitySettings': {
                    'show': False, 'target': '%s:443' % s['reality_target'], 'xver': 0,
                    'serverNames': [s['reality_target']],
                    'privateKey': s['reality_private_key'], 'shortIds': [s['reality_short_id']]}},
            'sniffing': {'enabled': True, 'destOverride': ['http', 'tls', 'quic']},
        }],
        'outbounds': [
            {'protocol': 'freedom', 'tag': 'direct', 'streamSettings': {'sockopt': dict(out_sockopt)}},
            {'protocol': 'blackhole', 'tag': 'block'},
        ] + limited_out,
        # IPIfNonMatch resolves domain destinations before evaluating geoip:private, blocking DNS-based SSRF.
        'routing': {'domainStrategy': 'IPIfNonMatch', 'rules': rules},
    }


def _quic_windows(mem_mb=None):
    """Scale QUIC receive windows with host RAM so small 512 MB VPSes do not OOM under bursts.

    These windows bound what one client can upload. Lab, 2026-12-07 (#428, 1 GB server, one upload stream):
    8/20 MiB gave 197 Mbit/s at 150 ms and 103 at 250 ms; 16/40 MiB gave 307 and 198, peak Hysteria RSS ~55 MB.
    Machines from 900 MB on use that doubled size; 512 MB ones keep the small windows."""
    mem_mb = mem_mb or system.mem_total_mb()
    if mem_mb >= 1800:
        return 32 << 20, 80 << 20
    if mem_mb >= 900:
        return 16 << 20, 40 << 20
    return 4 << 20, 10 << 20


def quic_cert(s):
    """(cert, key) for Hysteria 2 and TUIC: the old panel's certificate while legacycompat names one (apps that
    came from it pinned that certificate), else certs.current()."""
    old = legacycompat.cert()
    if old:
        return old['crt'], old['key']
    return certs.current(s.get('domain') or s.get('public_host', ''))


def hysteria_config(s, users):
    cert, key = quic_cert(s)
    stream_win, conn_win = _quic_windows()
    # Hysteria cannot hold one account to a speed: limited accounts use Reality and TUIC instead (see shaper).
    # Only where Reality or TUIC can carry them: on a Hysteria-only server they keep Hysteria (unlimited), as the
    # subscription assumes (subscription.server_nodes).
    conf = {
        'listen': ':%d' % s['hy2_port'],
        'tls': {'cert': cert, 'key': key},
        # The accounts are not in this file: Hysteria asks the panel (hy2auth) at each login, so adding, stopping
        # or rotating an account does not restart Hysteria. A restart costs every HY2 user ~30 s: the new process
        # has a new stateless-reset key, so the apps cannot tell their old connection is gone and wait for its
        # idle timeout (#222). Hysteria 2.14 has no setting to keep that key across restarts.
        'auth': {'type': 'http', 'http': {'url': hy2_auth_url(s)}},
        'trafficStats': {'listen': '127.0.0.1:%d' % s['hy2_stats_port'], 'secret': s['stats_secret']},
        # Bigger receive windows than the defaults help on long, fast routes (e.g. China <-> US, ~200-300 ms).
        # Windows start at half their ceiling and grow (init < max), so idle connections stay cheap.
        'quic': {'initStreamReceiveWindow': stream_win // 2, 'maxStreamReceiveWindow': stream_win,
                 'initConnReceiveWindow': conn_win // 2, 'maxConnReceiveWindow': conn_win,
                 'maxIdleTimeout': '60s', 'disablePathMTUDiscovery': False},
        # Always BBR: a client must not be able to demand an arbitrary Brutal send rate and flood the VPS.
        'ignoreClientBandwidth': True,
        'speedTest': False,
        'acl': {'inline': ['reject(geoip:private)', 'direct(all)'],
                'geoip': '/usr/local/lib/vps2vpn/geoip.dat'},
        'masquerade': {'type': 'proxy', 'proxy': {'url': s['hy2_masquerade'], 'rewriteHost': True}},
    }
    if s['hy2_obfs']:
        conf['obfs'] = {'type': 'salamander', 'salamander': {'password': s['hy2_obfs']}}
        del conf['masquerade']   # salamander traffic is not HTTP/3, so there is nothing to masquerade as
    doh = doh_choice(s)
    if doh:                      # otherwise Hysteria uses the system resolver
        conf['resolver'] = {'type': 'https', 'https': {'addr': doh[0][0] + ':443', 'timeout': '4s', 'sni': doh[0][1]}}
    return conf


def hy2_auth_url(s):
    """Where Hysteria asks who may log in: the panel's loopback-only listener (hy2auth). The path holds a secret
    derived from stats_secret, so another local program cannot use it to test passwords."""
    token = hashlib.sha256(('vps2vpn-hy2-auth:' + s['stats_secret']).encode()).hexdigest()[:32]
    return 'http://127.0.0.1:%d/auth/%s' % (s.get('hy2_auth_port') or 10088, token)


def hysteria_accounts(s, users):
    """{auth string the app sends: stats id} of the accounts Hysteria lets in (written to paths.HY2_ACCOUNTS).
    Hysteria cannot hold one account to a speed: limited accounts use Reality and TUIC instead (see shaper).
    Only where Reality or TUIC can carry them: on a Hysteria-only server they keep Hysteria (unlimited), as the
    subscription assumes (subscription.server_nodes). The app sends "u<id>:<password>" (subscription.nodes)."""
    held = limits(users) if (s['reality_enabled'] or s.get('tuic_enabled')) else {}
    out = {'%s:%s' % (email(u), u['hy2_pass']): hy2_stat_id(u) for u in users if u['id'] not in held and u['hy2_pass']}
    if legacycompat.hy2_bare():
        # apps still holding the old panel's subscription send the bare password (legacycompat)
        for u in users:
            if u['id'] not in held and u['hy2_pass'] and u['hy2_pass'] not in out:
                out[u['hy2_pass']] = hy2_stat_id(u)
    return out


def hy2_kick_strays(s, timeout=2):
    """Close the Hysteria connections of accounts no longer in paths.HY2_ACCOUNTS (stopped, deleted, slowed
    down, new password). Hysteria's /kick closes one connection of an id at its next packet and is then
    forgotten (extras/trafficlogger/http.go LogTraffic), so this runs after each account change and every
    minute (jobs.Scheduler) until /online no longer lists the id. Returns the ids kicked; [] on any error."""
    from . import hy2auth
    allowed = set(hy2auth.accounts().values())
    base = 'http://127.0.0.1:%d' % s['hy2_stats_port']
    hdr = {'Authorization': s['stats_secret']}
    try:
        with urllib.request.urlopen(urllib.request.Request(base + '/online', headers=hdr), timeout=timeout) as r:
            online = json.loads(r.read(1 << 20))
        if not isinstance(online, dict):
            return []
        # A bare u<id> logged in before ids carried a password tag, with whatever password was current then:
        # closed too (once, after the upgrade; the apps reconnect at once), or a leaked link that was already
        # connected would outlive the new link.
        strays = sorted(k for k in online if isinstance(k, str) and k not in allowed)
        if strays:
            req = urllib.request.Request(base + '/kick', data=json.dumps(strays).encode(), method='POST',
                                         headers=dict(hdr, **{'Content-Type': 'application/json'}))
            with urllib.request.urlopen(req, timeout=timeout):
                pass
        return strays
    except (OSError, ValueError):
        return []


def tuic_config(s, users):
    """sing-box serving TUIC v5. Each user leaves through an outbound tagged with their stats key, so the
    Clash API's connection list tells whose traffic is whose (official builds have no per-user counters)."""
    cert, key = quic_cert(s)
    # Where limits work, every account leaves with its own mark, held to a speed or not: an account without a
    # class of its own falls into the shaper's default class (100 Gbit), and putting one on a limit or taking
    # it off then only changes the kernel's classes, not this file. sing-box cannot change its users or
    # outbounds while it runs, so a changed file means a restart, and every TUIC user is cut off (#355).
    marked = bool(users) and shaper.active()
    # With no enabled user sing-box still needs one user to start: a random placeholder nobody knows.
    tuic_users = ([{'name': email(u), 'uuid': u['uuid'], 'password': u['hy2_pass']} for u in users]
                  # the old panel's own TUIC login of an account it moved over, under the same name (legacycompat)
                  + [{'name': email(u), 'uuid': old['uuid'], 'password': old['password']}
                     for u in users for old in [legacycompat.tuic_login(u)]
                     if old and old['uuid'].lower() != str(u['uuid']).lower()]
                  or [{'name': 'u0', 'uuid': str(uuid.uuid5(uuid.NAMESPACE_OID, _placeholder(s))), 'password': _placeholder(s)}])
    conf = {
        'log': {'level': 'warn'},
        'experimental': {'clash_api': {'external_controller': '127.0.0.1:%d' % s['tuic_api_port'],
                                       'secret': s['stats_secret']}},
        'inbounds': [{
            'type': 'tuic', 'tag': 'tuic', 'listen': _listen_addr(), 'listen_port': s['tuic_port'],
            'users': tuic_users,
            'congestion_control': 'bbr', 'auth_timeout': '3s', 'zero_rtt_handshake': False, 'heartbeat': '10s',
            'tls': {'enabled': True, 'alpn': ['h3'], 'certificate_path': cert, 'key_path': key}}],
        'outbounds': [{'type': 'direct', 'tag': 'direct'}] + [
            dict({'type': 'direct', 'tag': email(u)},
                 **({'routing_mark': shaper.mark(u['id'])} if marked and shaper.markable(u['id']) else {}))
            for u in users],
        'route': {'rules': ([{'action': 'sniff'}, {'protocol': 'bittorrent', 'action': 'reject'}] if s['block_bt'] else [])
                  # resolve domains first so ip_is_private also catches names pointing at private addresses
                  + [{'action': 'resolve'}, {'ip_is_private': True, 'action': 'reject'}]
                  + [{'auth_user': [email(u)], 'outbound': email(u)} for u in users],
                  'final': 'direct'},
    }
    doh = doh_choice(s)
    if doh:                      # encrypted DNS when reachable from this server, the system resolver otherwise
        conf['dns'] = {'servers': [{'type': 'https', 'tag': 'doh', 'server': doh[0][0], 'tls': {'server_name': doh[0][1]}},
                                   {'type': 'local', 'tag': 'local'}], 'final': 'doh'}
        conf['route']['default_domain_resolver'] = 'doh'
    else:
        # The resolve rule above needs a resolver; name the system one rather than rely on a default.
        conf['dns'] = {'servers': [{'type': 'local', 'tag': 'local'}], 'final': 'local'}
        conf['route']['default_domain_resolver'] = 'local'
    return conf


def _placeholder(s):
    """Credential for the no-users placeholder account (a core refuses an empty user list). Nobody is given it,
    and it is the same on every build, so an unchanged panel does not rewrite the config and restart the core."""
    return hashlib.sha256(('vps2vpn-placeholder:' + s['stats_secret']).encode()).hexdigest()[:32]


def write_configs(s=None, errors=None, changed=None):
    """Render the core configs. Returns the paths that changed; a config a core rejects is reported in `errors`.
    Each path is added to `changed` as soon as it is written, so a caller still knows which files are new when a
    later one fails."""
    s = s or db.settings()
    errors = [] if errors is None else errors
    users = active_users()
    changed = [] if changed is None else changed
    group = 'vps2vpn'
    for path, build, on in ((paths.XRAY_CONFIG, xray_config, s['reality_enabled']),
                            (paths.HY2_CONFIG, hysteria_config, s['hy2_enabled']),
                            (paths.TUIC_CONFIG, tuic_config, s['tuic_enabled']),
                            (paths.HY2_ACCOUNTS, lambda s, u: {'accounts': hysteria_accounts(s, u)}, s['hy2_enabled'])):
        if not on:
            continue
        data = build(s, users)
        text = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
        try:
            with open(path, encoding='utf-8') as f:     # written as UTF-8 by write_atomic
                if f.read() == text:
                    continue
        except (FileNotFoundError, UnicodeDecodeError):
            pass
        cmd = None
        if paths.LIVE and path == paths.XRAY_CONFIG and os.path.exists(paths.XRAY_BIN):
            cmd = [paths.XRAY_BIN, 'run', '-test', '-c']
        if paths.LIVE and path == paths.TUIC_CONFIG and os.path.exists(paths.SINGBOX_BIN):
            cmd = [paths.SINGBOX_BIN, 'check', '-c']
        if cmd:
            test = check_path(path)
            paths.write_atomic(test, text, 0o640, group)
            try:
                r = subprocess.run(cmd + [test], capture_output=True, text=True, timeout=30,
                                   env=dict(os.environ, XRAY_LOCATION_ASSET='/usr/local/lib/vps2vpn'))
            finally:
                os.unlink(test)
            if r.returncode != 0:
                # Keep the old file for this core, but still write the others (one bad config must not take all down).
                errors.append('%s rejected the new config, kept the old one: %s' % (
                    os.path.basename(cmd[0]), (r.stdout + r.stderr)[-400:]))
                continue
        hook = _write_hook[0]
        if hook is not None:
            hook(path, True)
        try:
            # the accounts list is read by the panel only (hy2auth), not by the core's group
            paths.write_atomic(path, text, 0o600 if path == paths.HY2_ACCOUNTS else 0o640, group)
        except BaseException:
            if hook is not None:
                hook(path, False)
            raise
        changed.append(path)
    return changed


def cert_drift(s=None):
    """True when an enabled QUIC core's on-disk config names a different certificate than certs.current()."""
    s = s or db.settings()
    cert = quic_cert(s)[0]
    if s.get('hy2_enabled'):
        conf = _read_json(paths.HY2_CONFIG)
        tls = conf.get('tls') if isinstance(conf, dict) else None
        if isinstance(tls, dict) and tls.get('cert') != cert:
            return True
    if s.get('tuic_enabled'):
        conf = _read_json(paths.TUIC_CONFIG)
        inbounds = conf.get('inbounds') if isinstance(conf, dict) else None
        tls = inbounds[0].get('tls') if isinstance(inbounds, list) and inbounds and isinstance(inbounds[0], dict) else None
        if isinstance(tls, dict) and tls.get('certificate_path') != cert:
            return True
    return False


def _resolver_in_use(s):
    """The DoH addresses the Hysteria and TUIC configs on disk resolve with ('' = the system resolver), for the
    enabled cores whose config could be read."""
    used = set()
    if s.get('hy2_enabled'):
        conf = _read_json(paths.HY2_CONFIG)
        if isinstance(conf, dict):
            r = conf.get('resolver')
            addr = r.get('https', {}).get('addr', '') if isinstance(r, dict) and r.get('type') == 'https' else ''
            used.add(addr.rsplit(':', 1)[0] if isinstance(addr, str) else '')
    if s.get('tuic_enabled'):
        conf = _read_json(paths.TUIC_CONFIG)
        if isinstance(conf, dict):
            servers = (conf.get('dns') or {}).get('servers') if isinstance(conf.get('dns'), dict) else None
            doh = [x.get('server') for x in servers or [] if isinstance(x, dict) and x.get('type') == 'https']
            used.add(doh[0] if doh and isinstance(doh[0], str) else '')
    return used


def doh_choice(s):
    """The DoH resolvers that answer, the one the configs already use first while it still answers. Probing
    again (daily, or after one missed health check) can reorder them; switching back to the first of the list
    when the one in use still works would rewrite Hysteria's and TUIC's configs and restart both for nothing
    (a Hysteria restart costs its users ~30 s, #222)."""
    ok = system.doh_servers()
    used = _resolver_in_use(s)
    keep = [x for x in ok if x[0] in used]
    return keep[:1] + [x for x in ok if x not in keep[:1]]


def dns_drift(s=None):
    """True when Hysteria or TUIC should get another resolver (#357). Neither falls back by itself (Hysteria takes
    one resolver; sing-box's DNS final is the DoH server), and the choice used to be made only when a config was
    written: a resolver that stopped answering left every HY2/TUIC lookup failing until some unrelated change.
    The one in use is asked the health question each time (every 5 minutes, from the watchdog); when it does not
    answer, all are probed again. Also true when the configs use the system resolver and a DoH one answers again.
    Xray needs none of this: it lists two DoH resolvers and the system one after them."""
    s = s or db.settings()
    used = _resolver_in_use(s)
    if not used:
        return False
    ok = doh_choice(s)
    want = ok[0][0] if ok else ''
    if used != {want}:
        return True
    if want and not system.doh_answers(*ok[0]):
        system.forget_doh()
        ok = doh_choice(s)
        return (ok[0][0] if ok else '') != want
    return False


def check_path(path):
    """Scratch file for `xray -test` / `sing-box check`. It must end in .json: Xray picks the format from the
    extension and refuses anything else (a `.check` suffix once stopped every fresh install from starting)."""
    base, ext = os.path.splitext(path)
    return base + '.check' + (ext or '.json')


def _read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _split_clients(conf):
    """({email: client} of the REALITY inbound, the config with that list emptied), or None if unrecognisable."""
    try:
        inbounds = conf['inbounds']
        idx = None
        for i, inb in enumerate(inbounds):
            if inb.get('tag') == XRAY_INBOUND:
                if idx is not None:
                    return None
                idx = i
        if idx is None:
            return None
        target = inbounds[idx]
        settings = target['settings']
        clients = {}
        for c in settings['clients']:
            if not isinstance(c, dict):
                return None
            e = c.get('email')
            if not isinstance(e, str) or not e:
                return None
            el = e.lower()
            if el in clients:
                return None              # Xray keys users by lower-cased email; the API cannot address these
            clients[el] = c
        new_settings = dict(settings)
        new_settings['clients'] = []
        new_target = dict(target)
        new_target['settings'] = new_settings
        new_inbounds = list(inbounds)
        new_inbounds[idx] = new_target
        rest = dict(conf)
        rest['inbounds'] = new_inbounds
        return clients, rest
    except (KeyError, TypeError, AttributeError):
        return None


LIM_TAG = re.compile(r'lim\d+\Z')


def _is_lim(tag):
    return isinstance(tag, str) and bool(LIM_TAG.match(tag))


def _split_limits(conf):
    """({tag: (outbound, rule)} of the accounts held to a speed, the config without them), or None when they
    cannot be told apart (a rule without its ruleTag, written before the panel could change them live)."""
    try:
        outs, rules = {}, {}
        kept_outs = []
        for o in conf['outbounds']:
            tag = o.get('tag')
            if _is_lim(tag):
                if tag in outs:
                    return None
                outs[tag] = o
            else:
                kept_outs.append(o)
        routing = conf['routing']
        kept_rules = []
        for r in routing['rules']:
            otag = r.get('outboundTag')
            if _is_lim(otag):
                rtag = r.get('ruleTag')
                if rtag != otag or rtag in rules:
                    return None
                rules[rtag] = r
            else:
                kept_rules.append(r)
        if len(outs) != len(rules) or outs.keys() != rules.keys():
            return None
        new_routing = dict(routing)
        new_routing['rules'] = kept_rules
        rest = dict(conf)
        rest['outbounds'] = kept_outs
        rest['routing'] = new_routing
        return {t: (outs[t], rules[t]) for t in outs}, rest
    except (KeyError, TypeError, AttributeError):
        return None


def xray_diff(old, new):
    """(added clients, removed emails, {tag: (outbound, rule)} of limits added, limit tags removed) when the
    two Xray configs differ only in the REALITY client list and in who is held to a speed, else None
    (anything else changed, or a config is missing: the core must be restarted). A client whose entry
    changed (new UUID after a link rotation) counts as removed and added; so does a limit whose speed
    outbound changed."""
    a = _split_clients(old) if old else None
    b = _split_clients(new) if new else None
    if not a or not b:
        return None
    la, lb = _split_limits(a[1]), _split_limits(b[1])
    if not la or not lb or la[1] != lb[1]:
        return None
    a_clients, b_clients = a[0], b[0]
    added = [b_clients[e] for e in sorted(e for e, c in b_clients.items() if a_clients.get(e) != c)]
    removed = sorted(e for e, c in a_clients.items() if b_clients.get(e) != c)
    a_lim, b_lim = la[0], lb[0]
    lim_added = {t: b_lim[t] for t in sorted(t for t, v in b_lim.items() if a_lim.get(t) != v)}
    lim_removed = sorted(t for t, v in a_lim.items() if b_lim.get(t) != v)
    return added, removed, lim_added, lim_removed


def xray_user_diff(old, new):
    """(added clients, removed emails) when the two Xray configs differ only in the REALITY client list,
    else None."""
    d = xray_diff(old, new)
    if d is None or d[2] or d[3]:
        return None
    return d[0], d[1]


def _xray_hot_add(s, conf, added):
    """Add users to the running Xray through its HandlerService. True only if every one was accepted.

    `xray api adu [--server=...] <file.json>` (Xray-core main/commands/all/api/inbound_user_add.go, v26.3.27)
    reads a config file's "inbounds", builds each one and adds its clients to the running inbound with the same
    tag. It exits 0 even when a user is refused (e.g. the email already exists) and only prints "Added N
    user(s) in total.", so N is checked. Go's flag parser stops at the first positional argument, so the
    flags go before the file."""
    if not added or not os.path.exists(paths.XRAY_BIN):
        return False
    path = os.path.splitext(paths.XRAY_CONFIG)[0] + '.adu.json'      # holds UUIDs: root-only, removed at once
    try:
        inb = copy.deepcopy(next(i for i in conf['inbounds'] if i.get('tag') == XRAY_INBOUND))
        inb['settings']['clients'] = added
        paths.write_atomic(path, json.dumps({'inbounds': [inb]}), 0o600)
        r = subprocess.run([paths.XRAY_BIN, 'api', 'adu', '--server=127.0.0.1:%d' % s['traffic_api_port'],
                            '-timeout=5', path], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError, StopIteration, KeyError, TypeError):
        return False
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    m = re.search(r'Added (\d+) user', r.stdout or '')
    return r.returncode == 0 and bool(m) and int(m.group(1)) == len(added)


LIVE_REMOVE_WAIT = 3.0      # seconds Xray gets to let go of a removed account's connections before we restart it
SS = ['ss']                 # iproute2; the panel runs as root, which SOCK_DESTROY needs (the tests prefix sudo)


def _clean_xray_ips(raw_ips):
    out = []
    for raw in raw_ips:
        ip = str(raw).strip().strip('[]')
        if _valid_ip(ip):
            out.append(ip)
    return sorted(set(out))


def _xray_online_ips(s, emails):
    """{email: [client addresses]} of the given accounts that have open connections in Xray, or None when
    Xray cannot be asked. Xray (v26.3.27) counts an address while a connection from it is open
    (app/stats/online_map.go: reference counts, AddIP when the dispatcher takes a connection, RemoveIP when it
    ends), so this is every connection the account has, not just recent ones."""
    if _xray_api is _ORIG_XRAY_API:
        try:
            users = xraygrpc.online_users(s['traffic_api_port'], timeout=4)
        except (xraygrpc.GrpcError, OSError):
            users = None
        if users is not None:
            online = set()
            for entry in users:
                online.update(re.findall(r'user>>>(u\d+)>>>online', entry))
            out = {}
            for e in emails:
                if e not in online:
                    continue
                try:
                    ip_map = xraygrpc.online_ip_list(s['traffic_api_port'], e, timeout=4)
                except (xraygrpc.GrpcError, OSError):
                    return None
                out[e] = _clean_xray_ips(ip_map)
            return out
    text = _xray_api(s, 'statsgetallonlineusers')
    if text is None:
        return None
    online = set(re.findall(r'user>>>(u\d+)>>>online', text))
    out = {}
    for e in emails:
        if e not in online:
            continue
        ip_text = _xray_api(s, 'statsonlineiplist', '-email', e)
        if ip_text is None:
            return None
        out[e] = sorted({ip for ip in IP_RE.findall(ip_text) if _valid_ip(ip)})
    return out


def _valid_ip(text):
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def _ss_kill(port, ips):
    """Close every TCP connection to our `port` from these client addresses (sock_diag SOCK_DESTROY, the
    kernel's own way to reset a socket another process holds). An IPv4 rule also matches the IPv4-mapped
    sockets of a dual-stack listener (iproute2 ss and the kernel's inet_diag both treat them as IPv4)."""
    conds = ' or '.join('dst %s' % ('[%s]' % ip if ':' in ip else ip) for ip in ips)
    try:
        r = subprocess.run(SS + ['-K', '-tn', 'sport = :%d and ( %s )' % (port, conds)],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def _xray_live_remove(s, emails):
    """Take accounts out of the running Xray and close the connections they already have, without touching
    anyone else's. True only when Xray then reports none of them online; False means restart.

    `xray api rmu` only takes an account out of the VLESS validator (proxy/vless/validator.go Del): new logins
    fail, but the connections it already has stay open, and no Xray API closes them. So the account's client
    addresses are read from Xray's own online list and their connections to the REALITY port are reset in the
    kernel. Someone else behind the same address (one home network, a carrier's NAT) loses their Reality
    connections too and reconnects at once; before, every user of the server was cut off."""
    if not shutil.which(SS[-1]):
        return False
    # Go's flag parser stops at the first positional argument: the flags go before the emails
    try:
        r = subprocess.run([paths.XRAY_BIN, 'api', 'rmu', '--server=127.0.0.1:%d' % s['traffic_api_port'],
                            '-timeout=5', '-tag=%s' % XRAY_INBOUND] + list(emails),
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    # like adu, rmu exits 0 even when an account was refused; only the count tells
    m = re.search(r'Removed (\d+) user', r.stdout or '')
    if r.returncode != 0 or not m or int(m.group(1)) != len(emails):
        return False
    end = time.monotonic() + LIVE_REMOVE_WAIT
    killed = False
    while True:
        online = _xray_online_ips(s, emails)
        if online is None:
            return False
        ips = sorted({ip for v in online.values() for ip in v})
        if not online:
            return True
        if time.monotonic() >= end:
            return False
        if ips and not _ss_kill(s['reality_port'], ips):
            return False
        if not ips and killed:
            return False             # online, but from no address we could reset
        killed = True
        time.sleep(0.2)


def _xray_api_file(s, command, data, *flags):
    """Run `xray api <command> [flags] <file>` with `data` in a root-only scratch file. True on exit code 0
    (ado and adrules exit 1 when Xray refuses, e.g. a tag that is already there)."""
    path = os.path.splitext(paths.XRAY_CONFIG)[0] + '.%s.json' % command
    try:
        paths.write_atomic(path, json.dumps(data), 0o600)
        r = subprocess.run([paths.XRAY_BIN, 'api', command, '--server=127.0.0.1:%d' % s['traffic_api_port'],
                            '-timeout=5'] + list(flags) + [path], capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _xray_lim_tags(s):
    """(limit rule tags, limit outbound tags) the running Xray has, or None when it cannot be asked."""
    rules, outs = _xray_api(s, 'lsrules'), _xray_api(s, 'lso')
    try:
        rules, outs = json.loads(rules), json.loads(outs)
        return ({r.get('ruleTag') for r in rules.get('rules') or [] if _is_lim(r.get('ruleTag'))},
                {o.get('tag') for o in outs.get('outbounds') or [] if _is_lim(o.get('tag'))})
    except (TypeError, ValueError, AttributeError):
        return None


def _xray_live_limits(s, added, removed, want):
    """Put accounts on a speed limit, or take them off, in the running Xray (#355). True only when Xray then
    has exactly the limit rules and outbounds in `want` (tags) and the accounts' open connections were reset,
    so they come back through their new outbound; False means restart.

    A limit is an outbound whose connections carry the account's mark, and a routing rule (ruleTag = the
    outbound's tag) that sends the account there. Removing either always exits 0, even for a tag Xray does
    not have, so the result is read back with lsrules / lso. A connection keeps the outbound it was dialled
    through, so without the reset a download that was running when the limit started would stay fast."""
    if not shutil.which(SS[-1]):
        return False
    server = '--server=127.0.0.1:%d' % s['traffic_api_port']
    try:
        for tag in removed:              # the rule first: nothing may be sent to an outbound that is gone
            for cmd in ('rmrules', 'rmo'):
                r = subprocess.run([paths.XRAY_BIN, 'api', cmd, server, '-timeout=5', tag],
                                   capture_output=True, text=True, timeout=15)
                if r.returncode != 0:
                    return False
    except (OSError, subprocess.SubprocessError):
        return False
    if added:
        tags = sorted(added)
        if not _xray_api_file(s, 'ado', {'outbounds': [added[t][0] for t in tags]}):
            return False
        # -append: without it the rules in the file replace every rule Xray has
        if not _xray_api_file(s, 'adrules', {'routing': {'rules': [added[t][1] for t in tags]}}, '-append'):
            return False
    have = _xray_lim_tags(s)
    if have is None or have[0] != set(want) or have[1] != set(want):
        return False
    emails = sorted('u' + t[3:] for t in set(added) | set(removed))
    online = _xray_online_ips(s, emails)
    if online is None:
        return False
    ips = sorted({ip for v in online.values() for ip in v})
    return not ips or _ss_kill(s['reality_port'], ips)


def _xray_live_update(s, old, new):
    """Bring the running Xray to the new config without a restart, when that is safe. True if it worked
    (or nothing needed doing); False means restart.

    Accounts that were added go in through the API (_xray_hot_add). Accounts that were removed (switched off
    for quota, expiry or a device-limit pause, deleted, or given a new link) are taken out and their open
    connections closed (_xray_live_remove). Accounts put on a speed limit or taken off one are moved between
    outbounds (_xray_live_limits). If any of that cannot be confirmed, Xray restarts as before. A change of
    anything else (settings) still restarts it."""
    diff = xray_diff(old, new)
    if diff is None:
        return False
    added, removed, lim_added, lim_removed = diff
    if not (added or removed or lim_added or lim_removed):
        return True                      # same configuration, only written differently
    if system.unit_active(XRAY_UNIT) is not True:
        return False                     # not running (or not a live system): a (re)start loads the file
    if removed and not _xray_live_remove(s, removed):
        return False
    # before the accounts are added: a new account that starts on a limit must not get one fast connection
    if (lim_added or lim_removed) and not _xray_live_limits(s, lim_added, lim_removed,
                                                            sorted(_split_limits(_split_clients(new)[1])[0])):
        return False
    return not added or _xray_hot_add(s, new, added)


# Reading a core's counters resets them, so bytes read but not yet stored exist nowhere else.
# If storing them fails (database locked, disk full), they wait here for the next reading.
_unsaved = {}
# Held from reading the cores to storing what they said, and by a restore while it replaces the
# accounts, so bytes counted for one account id are never billed to whoever has that id afterwards.
# Lock order: _apply_lock, then this, then the database and TUIC meter locks.
_unsaved_lock = threading.Lock()
_user_rates_lock = threading.Lock()
_user_rates = {'at': 0.0, 'rates': {}}   # monotonic ts -> {uid: (up_Bps, down_Bps)}
# Units still running pre-restore configs after a backup restore (#224): their counters belong
# to pre-restore account IDs and are discarded until _apply restarts (or stops) each unit.
_pre_restore = set()
_pre_restore_lock = threading.Lock()


def is_pre_restore(unit):
    with _pre_restore_lock:
        return unit in _pre_restore


def user_rates(max_age=90):
    """Per-user recent throughput {uid: (up_Bps, down_Bps)} from the last traffic collection window."""
    with _user_rates_lock:
        at = _user_rates['at']
        if not at or (time.monotonic() - at) > max_age:
            return {}
        return dict(_user_rates['rates'])


def save_traffic(s=None):
    """Read and reset the cores' counters and add them to the users' usage. Returns the deltas.
    A failed database write raises, and what was read is billed with the next successful one."""
    with _unsaved_lock:
        return _save_traffic_held(s or db.settings())


@contextlib.contextmanager
def counted_up(s=None):
    """Hold while accounts are deleted (#316): what the cores counted so far is stored first, and no
    collection runs until the block ends, so an account's stored usage is final when it goes. A failed
    collection is reported and the block still runs: the cores keep counting what was not read."""
    with _unsaved_lock:
        try:
            _save_traffic_held(s or db.settings())
        except Exception as e:
            print('traffic collection before deleting accounts failed: %s' % e, flush=True)
        yield


def _save_traffic_held(s):
    """save_traffic's work; the caller holds _unsaved_lock."""
    known = db.user_ids()
    fresh = collect_traffic(s)
    now_mono = time.monotonic()
    with _user_rates_lock:
        prev_at = _user_rates['at']
        dt = (now_mono - prev_at) if prev_at and 1.0 <= (now_mono - prev_at) <= 120.0 else 20.0
        _user_rates['at'] = now_mono
        _user_rates['rates'] = {
            uid: (int(up / dt), int(down / dt))
            for uid, (up, down) in fresh.items()
            if uid in known and (up or down)
        }
    for uid, (up, down) in fresh.items():
        if up or down:
            up0, down0 = _unsaved.get(uid, (0, 0))
            _unsaved[uid] = (up0 + up, down0 + down)
    # Accounts deleted meanwhile have nobody left to bill.
    for uid in [uid for uid in _unsaved if uid not in known]:
        del _unsaved[uid]
    # This server's multiplier bills its own accounts; a main server's accounts are billed there.
    rate = float(s.get('traffic_rate', 1)) if db.valid_rate(s.get('traffic_rate', 1)) else 1.0
    remote = {u['id'] for u in db.users() if u['remote_id']} if rate != 1 else set()
    deltas = [(uid, up, down) if uid in remote else (uid, db.billed(up, rate), db.billed(down, rate))
              for uid, (up, down) in _unsaved.items()]
    if deltas:
        db.add_traffic_many(deltas)
    _unsaved.clear()
    return deltas


@contextlib.contextmanager
def replacing_accounts(s):
    """Hold while a backup replaces the accounts. Once it has, what the cores counted so far and
    whatever was waiting to be stored belong to accounts that no longer exist (the restored ids may
    name other people): drop it. A restore that fails leaves both untouched."""
    with _unsaved_lock:
        yield
        try:
            collect_traffic(s)      # reading resets the counters, still under the old accounts
        except Exception as e:      # a core that cannot be read restarts with zero counters anyway
            print('could not reset traffic counters after restore: %s' % e, flush=True)
        _unsaved.clear()
        with _user_rates_lock:
            _user_rates['at'] = 0.0
            _user_rates['rates'] = {}
        _tuic.forget_accounts()     # its own buffers (an unassigned remainder) outlive the reading above (#106)
        with _pre_restore_lock:
            _pre_restore.update(_ENABLED)


def _save_before_restart(s, units):
    """A core starts its counters from zero when it restarts, so whatever it counted since the last
    collection would be lost: collect from the cores about to go down first. Only running ones are asked
    (a stopped core has nothing left, and asking it would only wait for a timeout). Never raises: a failed
    reading must not keep a core from restarting. Lock order is _apply_lock, then _unsaved_lock, then the
    database and TUIC meter locks, as write_configs already does; no holder of those ever waits for
    _apply_lock."""
    try:
        running = [u for u in units if system.unit_active(u) is True]
        if running:
            save_traffic(dict(s, **{flag: unit in running for unit, flag in _ENABLED.items()}))
    except Exception as e:           # accounting is best effort here, the restart is not
        print('traffic collection before restart failed: %s' % e, flush=True)


# Units whose config on disk may be newer than what the running core loaded: a restart failed (#141), or an
# apply stopped between writing a config and restarting its core (a later write failed, systemctl timed out:
# #166). The next apply restarts them even though the files are "unchanged". Kept on disk too, so a panel
# restart or a `vps2vpn apply` from the command line in between does not lose it; a reboot does (every core
# then starts from its file).
_restart_owed = set()
_owed_loaded = [False]
_CONFIG_UNITS = ((paths.XRAY_CONFIG, XRAY_UNIT), (paths.HY2_CONFIG, HY2_UNIT), (paths.TUIC_CONFIG, TUIC_UNIT))
_UNIT_BY_PATH = dict(_CONFIG_UNITS)
_write_hook = [None]


def _owed_file():
    return os.path.join(paths.VAR, 'restart-owed.json')


def _boot_id():
    try:
        with open('/proc/sys/kernel/random/boot_id', encoding='ascii') as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ''


def _owed_on_disk():
    """The units a panel process still owed a restart, if it ran since this boot."""
    try:
        with open(_owed_file(), encoding='utf-8') as f:
            d = json.load(f)
        if d.get('boot') == _boot_id():
            return {u for u in d.get('units', []) if u in _ENABLED}
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return set()


# New or restored TUIC accounts wait for a restart (#355). sing-box reads its users only at start, so every
# account change restarts it and drops every TUIC user. A removal must take effect at once; an addition can
# wait: the new account's apps use Reality or Hysteria 2 meanwhile (they pick the line that answers). The
# restart then comes as soon as nobody has a TUIC connection open (measured, so nobody notices), and at the
# latest TUIC_ADD_WAIT seconds after the first waiting account, so a busy server still restarts once for all
# of them instead of once each. Kept on disk with the boot id, like _restart_owed.
TUIC_ADD_WAIT = 600
_tuic_wait = {'since': None}


def _tuic_wait_file():
    return os.path.join(paths.VAR, 'tuic-wait.json')


def _tuic_wait_on_disk():
    try:
        with open(_tuic_wait_file(), encoding='utf-8') as f:
            d = json.load(f)
        if d.get('boot') == _boot_id() and type(d.get('since')) in (int, float):
            return float(d['since'])
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def _set_tuic_wait(since):
    _tuic_wait['since'] = since
    try:
        if since is None:
            if os.path.exists(_tuic_wait_file()):
                os.remove(_tuic_wait_file())
        else:
            paths.write_atomic(_tuic_wait_file(), json.dumps({'boot': _boot_id(), 'since': since}), 0o600)
    except OSError as e:
        print('could not record the waiting TUIC restart: %s' % e, flush=True)


def _tuic_split(conf):
    """({account: (user, outbound, rule)}, the config without them) of a TUIC config, or None."""
    try:
        inbounds = conf['inbounds']
        idx = None
        for i, inb in enumerate(inbounds):
            if inb.get('tag') == 'tuic':
                if idx is not None:
                    return None
                idx = i
        if idx is None:
            return None
        target = inbounds[idx]
        users = {}
        for u in target['users']:
            name = u.get('name')
            if not isinstance(name, str) or name in users:
                return None
            users[name] = [u, None, None]
        outs = []
        for o in conf['outbounds']:
            entry = users.get(o.get('tag'))
            if entry is not None:
                entry[1] = o
            else:
                outs.append(o)
        route = conf['route']
        rules = []
        for r in route['rules']:
            names = r.get('auth_user')
            if isinstance(names, list) and len(names) == 1:
                n0 = names[0]
                entry = users.get(n0)
                if entry is not None and r.get('outbound') == n0:
                    entry[2] = r
                    continue
            rules.append(r)
        new_target = dict(target)
        new_target['users'] = []
        new_inbounds = list(inbounds)
        new_inbounds[idx] = new_target
        new_route = dict(route)
        new_route['rules'] = rules
        rest = dict(conf)
        rest['inbounds'] = new_inbounds
        rest['outbounds'] = outs
        rest['route'] = new_route
        return {k: tuple(v) for k, v in users.items()}, rest
    except (KeyError, TypeError, AttributeError):
        return None


def tuic_user_diff(old, new):
    """(added accounts, removed or changed accounts) when two TUIC configs differ only in their accounts, else
    None. The placeholder account (u0, no real user) counts like any other: its removal restarts."""
    a = _tuic_split(old) if old else None
    b = _tuic_split(new) if new else None
    if not a or not b or a[1] != b[1]:
        return None
    return sorted(k for k in b[0] if k not in a[0]), sorted(k for k, v in a[0].items() if b[0].get(k) != v)


TUIC_QUIET = 30       # seconds nobody may have had a TUIC connection open before a waiting restart counts as unnoticed


def _tuic_busy(s):
    """True when someone has a TUIC connection open (or sing-box cannot say), False when nobody does.

    One reading alone can miss a user (#384): sing-box lists a connection only once its first stream has been
    routed, so a tunnel that is being opened, or a browser between two page loads, reads as nobody. The
    sampler looks every 2 seconds; a connection it saw in the last TUIC_QUIET seconds still counts as busy."""
    online = _tuic.online(s)
    return online is None or bool(online) or _tuic.busy_within(TUIC_QUIET)


def _tuic_may_wait(s, old, new, diff=None):
    """The TUIC config changed only by accounts added, sing-box runs, and someone is on it: the restart waits."""
    if diff is None:
        diff = tuic_user_diff(old, new)
    if diff is None or diff[1]:
        return False
    if system.unit_active(TUIC_UNIT) is not True:
        return False
    return not diff[0] or _tuic_busy(s)


def tuic_wait_over(s=None):
    """A waiting TUIC restart is due: nobody is on TUIC now, or the longest wait has passed."""
    since = _tuic_wait['since']
    if since is None:
        return False
    s = s or db.settings()
    if not s['tuic_enabled']:
        return True                      # apply clears it
    return time.time() - since >= TUIC_ADD_WAIT or not _tuic_busy(s)


def restart_pending():
    """True when a core restart is owed (by this process or an earlier one): the scheduler applies at once."""
    return bool(_restart_owed or _owed_on_disk())


def _sync_owed():
    """Record _restart_owed on disk. Best effort: the set in memory still works when the disk does not."""
    try:
        if _restart_owed:
            text = json.dumps({'boot': _boot_id(), 'units': sorted(_restart_owed)})
            try:
                with open(_owed_file(), encoding='utf-8') as f:
                    if f.read() == text:
                        return
            except OSError:
                pass
            paths.write_atomic(_owed_file(), text, 0o600)
        elif os.path.exists(_owed_file()):
            os.remove(_owed_file())
    except OSError as e:
        print('could not record pending core restarts: %s' % e, flush=True)


def apply(s=None, force=False, also=()):
    """Write configs and restart only what changed. Safe to call any time.
    `also`: units restarted as well even when their config did not change (the installer replaced their program
    or their systemd unit); those that are switched off are left alone."""
    with _apply_lock:
        if not _owed_loaded[0]:
            _owed_loaded[0] = True
            _restart_owed.update(_owed_on_disk())
            _tuic_wait['since'] = _tuic_wait_on_disk()
        try:
            return _apply(s, force, also)
        finally:
            _sync_owed()


def _apply(s, force, also=()):
    s = s or db.settings()
    errors = []
    old_xray = None if force or not s['reality_enabled'] else _read_json(paths.XRAY_CONFIG)
    old_tuic = None if force or not s['tuic_enabled'] else _read_json(paths.TUIC_CONFIG)
    units = {XRAY_UNIT: s['reality_enabled'], HY2_UNIT: s['hy2_enabled'], TUIC_UNIT: s['tuic_enabled']}
    owed_before = set(_restart_owed)
    with _pre_restore_lock:
        stale_before = set(_pre_restore)
    changed = []

    def mark_owed(path, writing):
        unit = _UNIT_BY_PATH.get(path)
        if not unit or not units.get(unit):
            return
        if writing:
            mark_owed.had[unit] = unit in _restart_owed
            _restart_owed.add(unit)
            _sync_owed()
        elif not mark_owed.had.get(unit):
            _restart_owed.discard(unit)
            _sync_owed()

    mark_owed.had = {}
    _write_hook[0] = mark_owed
    try:
        changed = write_configs(s, errors, changed)
    finally:
        _write_hook[0] = None
        # a new file is owed its restart from the moment it is written, even if this call stops half way (#166)
        _restart_owed.update(unit for path, unit in _CONFIG_UNITS if path in changed and units[unit])
    restart = []
    if force or paths.XRAY_CONFIG in changed:
        # Users only added: hand them to the running core and keep everyone else connected. The file is
        # already written, so a later restart comes up in the same state. Not when an earlier file is still
        # waiting for its restart: the running core is then further behind than this one change (#166).
        if force or XRAY_UNIT in owed_before or XRAY_UNIT in stale_before or not s['reality_enabled'] or \
                not _xray_live_update(s, old_xray, _read_json(paths.XRAY_CONFIG)):
            restart.append(XRAY_UNIT)
        else:
            _restart_owed.discard(XRAY_UNIT)
    if force or paths.HY2_CONFIG in changed:
        restart.append(HY2_UNIT)
    if force or paths.TUIC_CONFIG in changed:
        # Accounts only added: the restart may wait (see TUIC_ADD_WAIT). Never when this core already owes one.
        tuic_waited = False
        if not force and s['tuic_enabled'] and TUIC_UNIT not in owed_before and TUIC_UNIT not in stale_before:
            new_tuic = _read_json(paths.TUIC_CONFIG)
            tdiff = tuic_user_diff(old_tuic, new_tuic)
            if tdiff is not None and _tuic_may_wait(s, old_tuic, new_tuic, diff=tdiff):
                tuic_waited = True
                _restart_owed.discard(TUIC_UNIT)
                if _tuic_wait['since'] is None and tdiff[0]:
                    _set_tuic_wait(time.time())
        if not tuic_waited:
            restart.append(TUIC_UNIT)
    elif _tuic_wait['since'] is not None and s['tuic_enabled'] and tuic_wait_over(s):
        restart.append(TUIC_UNIT)
    # a new program or unit file is only loaded by a restart (an added TUIC account waiting is then loaded too)
    restart += [u for u in also if u in units and u not in restart]
    # A restart that failed while the old process kept running: the file on disk is already the new one, so
    # the next call sees "no change, service active" and would call it done. Owe it until it works (#141).
    restart += [u for u in sorted(_restart_owed | stale_before) if u not in restart and units.get(u)]
    # also when the config did not change but the service is down (protocol switched back on, crash)
    start = [u for u, on in units.items() if on and (u in restart or system.unit_active(u) is False)]
    # owed until each restart has worked: a systemctl that times out on one unit leaves the others untouched
    _restart_owed.update(start)
    _save_before_restart(s, start + [u for u, on in units.items() if not on])
    for unit, on in units.items():
        if not on:
            r = system.systemctl('disable', '--now', unit)
            if r.returncode == 0 or system.unit_active(unit) is False:
                _restart_owed.discard(unit)        # stopped: it reads its file when it is switched back on
                if unit == TUIC_UNIT and _tuic_wait['since'] is not None:
                    _set_tuic_wait(None)
                with _unsaved_lock:
                    with _pre_restore_lock:
                        _pre_restore.discard(unit)
                    if unit == TUIC_UNIT:
                        _tuic.forget_accounts()
                        _tuic.not_busy()         # nobody is on the new (or stopped) sing-box yet
            else:
                # a protocol switched off that still serves (accounts it should no longer let in): an error,
                # so apply_async tries again (#171). A unit that is not running at all is not one.
                errors.append('%s did not stop: %s' % (unit, (r.stderr or r.stdout or '').strip()[-200:]))
        elif unit in start:
            system.systemctl('enable', unit)
            r = system.systemctl('restart', unit)
            if r.returncode != 0:      # surfaces as an error, and apply_async retries with backoff
                errors.append('%s did not start: %s' % (unit, (r.stderr or r.stdout or '').strip()[-200:]))
            else:
                _restart_owed.discard(unit)
                if unit == TUIC_UNIT and _tuic_wait['since'] is not None:
                    _set_tuic_wait(None)         # it loaded every account that was waiting
                with _unsaved_lock:
                    with _pre_restore_lock:
                        _pre_restore.discard(unit)
                    if unit == TUIC_UNIT:
                        _tuic.forget_accounts()
                        _tuic.not_busy()         # nobody is on the new (or stopped) sing-box yet
    # Hysteria reads its accounts at each login (hy2auth): an account that left the list is cut off here
    # instead of by a restart. Not needed when Hysteria was just (re)started.
    if s['hy2_enabled'] and HY2_UNIT not in start and (force or paths.HY2_ACCOUNTS in changed):
        hy2_kick_strays(s)
    # after the cores: they now mark exactly the accounts these classes are for
    # A host that cannot shape at all (no tc / IFB, a container) is reported by the health check
    # ("limits_unsupported"); retrying would never help there, so only a failure that can pass counts.
    if not shaper.apply(limits(active_users())) and shaper.available():
        errors.append('speed limits could not be applied')
    hop = system.port_hopping(s)
    if hop and hop.startswith('failed'):
        # Subscriptions stop listing the hop range; the watchdog tries again every 5 minutes.
        print('port hopping could not be set up (%s); listing only the Hysteria port' % hop, flush=True)
    egress = system.egress_filter(s)
    if egress and egress.startswith('failed'):
        print('egress filter for the cores could not be set up (%s)' % egress, flush=True)
    if errors:
        raise RuntimeError('; '.join(errors))
    return changed


_MAX_COUNT = 1 << 60


def _count(v):
    """A byte counter as a core reported it: a non-negative int, or 0 when the value is malformed. A broken
    stats reply must neither stop the collection for everyone nor bill (or refund) a user a negative amount."""
    if type(v) is int:
        return v if 0 <= v < _MAX_COUNT else 0
    try:
        n = int(v)
    except (TypeError, ValueError, OverflowError):
        return 0
    return n if 0 <= n < _MAX_COUNT else 0


def _cumulative_count(v):
    """Strict non-negative counter for cumulative totals: missing or invalid values must not become 0."""
    return v if type(v) is int and 0 <= v < _MAX_COUNT else None


_COUNTER_ERRORS = (OSError, ValueError, subprocess.SubprocessError)


def _read_and_reset(query):
    """query(reset) -> {(uid, 0 up / 1 down): bytes}. Xray (-reset) and Hysteria (clear=1) zero their counters
    before the reply reaches us, so a reply cut short would lose that usage (#286). The counters are therefore
    read first without resetting; when the resetting read fails, a third read tells whether the reset
    happened (a counter went down) and the first read stands in for the lost reply. Only the bytes that
    arrived between the first read and the reset are lost then. When that cannot be told, nothing is counted,
    as before: counting a reset that did not happen would bill the same bytes twice."""
    try:
        before = query(False)
    except _COUNTER_ERRORS:
        before = None
    try:
        return query(True)
    except _COUNTER_ERRORS:
        if not before:
            return {}
    try:
        after = query(False)
    except _COUNTER_ERRORS:
        return {}
    return {k: v for k, v in before.items() if after.get(k, 0) < v}


def _xray_counters(s, reset):
    try:
        items = xraygrpc.query_stats(s['traffic_api_port'], 'user>>>', reset=reset, timeout=15)
    except xraygrpc.GrpcError as exc:
        if reset and exc.sent:
            raise OSError('xray gRPC statsquery failed after send: %s' % exc) from exc
        items = None
    except OSError:
        items = None
    if items is not None:
        out = {}
        for name, val in items:
            parts = name.split('>>>')        # user>>>u12>>>traffic>>>uplink
            uid = _stat_uid(parts[1]) if len(parts) == 4 else None
            if uid is not None and parts[3] in ('uplink', 'downlink'):
                k = (uid, 0 if parts[3] == 'uplink' else 1)
                out[k] = out.get(k, 0) + _count(val)
        return out
    r = subprocess.run([paths.XRAY_BIN, 'api', 'statsquery', '--server=127.0.0.1:%d' % s['traffic_api_port'],
                        '-pattern', 'user>>>'] + (['-reset'] if reset else []),
                       capture_output=True, text=True, timeout=15)
    if r.returncode:
        raise OSError('xray statsquery exited with %s' % r.returncode)
    stats = json.loads(r.stdout or '{}')
    out = {}
    for st in (stats.get('stat') if isinstance(stats, dict) else None) or []:
        if not isinstance(st, dict) or not isinstance(st.get('name'), str):
            continue
        parts = st['name'].split('>>>')        # user>>>u12>>>traffic>>>uplink
        uid = _stat_uid(parts[1]) if len(parts) == 4 else None
        if uid is not None and parts[3] in ('uplink', 'downlink'):
            k = (uid, 0 if parts[3] == 'uplink' else 1)
            out[k] = out.get(k, 0) + _count(st.get('value', 0))
    return out


def _hy2_counters(s, reset):
    req = urllib.request.Request('http://127.0.0.1:%d/traffic%s' % (s['hy2_stats_port'], '?clear=1' if reset else ''),
                                 headers={'Authorization': s['stats_secret']})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read())
    out = {}
    for name, t in (data.items() if isinstance(data, dict) else ()):
        uid = _stat_uid(name)
        if uid is not None and isinstance(t, dict):
            # Hysteria reports tx = bytes from the client (upload), rx = bytes to the client (download)
            out[(uid, 0)] = out.get((uid, 0), 0) + _count(t.get('tx', 0))
            out[(uid, 1)] = out.get((uid, 1), 0) + _count(t.get('rx', 0))
    return out


def collect_traffic(s=None):
    """Read and reset the per-user counters of both cores. Returns {user_id: (up, down)}."""
    s = s or db.settings()
    out = {}
    with _pre_restore_lock:
        stale = set(_pre_restore)

    def add(uid, up, down):
        a, b = out.get(uid, (0, 0))
        out[uid] = (a + up, b + down)

    if s['reality_enabled'] and XRAY_UNIT not in stale and os.path.exists(paths.XRAY_BIN):
        for (uid, i), v in _read_and_reset(lambda reset: _xray_counters(s, reset)).items():
            add(uid, v if i == 0 else 0, v if i == 1 else 0)
    if s['hy2_enabled'] and HY2_UNIT not in stale:
        for (uid, i), v in _read_and_reset(lambda reset: _hy2_counters(s, reset)).items():
            add(uid, v if i == 0 else 0, v if i == 1 else 0)
    if s['tuic_enabled']:
        if TUIC_UNIT in stale:
            _tuic.forget_accounts()
        else:
            for uid, (up, down) in _tuic.collect(s, users={u['id'] for u in active_users()}).items():
                add(uid, up, down)
    return out


TUIC_PENDING_MAX_AGE = 300     # seconds TUIC traffic nobody can be credited with is kept (TuicMeter)


class TuicMeter:
    """Per-user TUIC traffic from sing-box's Clash API (official builds have no per-user counters).

    Open connections carry their user (the outbound tag) and byte counts; the panel samples them every
    couple of seconds. A connection that opens and closes between two samples is only visible in the
    server-wide totals, so that remainder is split between users in proportion to what they were recently
    seen using (or given to the only user, when there is one). Per-user sums therefore match the server total."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last_busy = None      # monotonic time a reading last listed somebody's connection (kept by _clear)
        self._clear()

    def _clear(self):
        self.conns = {}            # connection id -> (uid, up, down) at the last sample
        self.total = None          # (up, down) server-wide at the last sample
        self.share = {}            # uid -> recent bytes (decaying): how to split the remainder
        self.acc = {}              # uid -> (up, down) not yet handed to collect_traffic
        self.pending = [0, 0]      # remainder nobody could be credited with yet
        self.pending_since = None  # monotonic time the remainder has waited for someone to credit it to

    @staticmethod
    def poll(s, timeout=3):
        req = urllib.request.Request('http://127.0.0.1:%d/connections' % s['tuic_api_port'],
                                     headers={'Authorization': 'Bearer ' + s['stats_secret']})
        # `timeout` is the whole request, and the body is capped: this runs at the front of the scheduler tick
        with netio.urlopen(req, timeout) as resp:
            return json.loads(netio.read(resp, TUIC_CONNECTIONS_MAX, 'TUIC connections response'))

    @staticmethod
    def owner(c):
        """Decode a bounded, SQLite-compatible account ID from TUIC telemetry."""
        if not isinstance(c, dict):
            return None
        chains = c.get('chains')
        if not isinstance(chains, list):
            return None
        for tag in chains:
            if not isinstance(tag, str) or not tag.startswith('u'):
                continue
            uid = _stat_uid(tag)
            if uid is not None:
                return uid
        return None

    def _add(self, uid, up, down):
        if not (up or down):
            return
        a, b = self.acc.get(uid, (0, 0))
        self.acc[uid] = (a + up, b + down)

    def _sample_locked(self, s, data=None, users=None):
        try:
            d = data if data is not None else self.poll(s)
        except (OSError, ValueError):
            # Keep the last reading: once sing-box answers again the deltas since then are still credited.
            # (After a restart its connections have new ids and its totals start lower, which is handled below.)
            return False
        if not isinstance(d, dict):
            return False
        up_total = _cumulative_count(d.get('uploadTotal'))
        down_total = _cumulative_count(d.get('downloadTotal'))
        if up_total is None or down_total is None:
            return False
        total = (up_total, down_total)
        raw = d.get('connections')
        # A non-list snapshot is invalid, not a genuine zero-connection poll.
        # Advancing total/conns here loses the running per-connection baseline
        # and can double-bill a persistent connection on the next valid poll.
        if raw is not None and not isinstance(raw, list):
            return False
        raw = raw or []
        # Connection IDs become dictionary keys. A malformed JSON array/object
        # ID is unhashable and must not abort quota accounting for valid users.
        first = self.total is None
        prev_conns = self.conns
        uid_cache = {}
        seen, conns = {}, {}
        has_owner = False
        seen_up = 0
        seen_down = 0
        for c in raw:
            if not isinstance(c, dict):
                continue
            cid = c.get('id')
            if not ((type(cid) is int and cid >= 0) or
                    (isinstance(cid, str) and 0 < len(cid) <= 128)):
                continue
            chains = c.get('chains')
            if not isinstance(chains, list):
                continue
            uid = None
            for tag in chains:
                if not isinstance(tag, str):
                    continue
                uid = uid_cache.get(tag)
                if uid is None and tag not in uid_cache:
                    uid = _stat_uid(tag) if tag.startswith('u') else None
                    uid_cache[tag] = uid
                if uid is not None:
                    break
            if uid is None:
                continue
            has_owner = True
            up = _count(c.get('upload', 0))
            down = _count(c.get('download', 0))
            conns[cid] = (uid, up, down)
            if not first:
                prev = prev_conns.get(cid)
                if prev is not None:
                    du = up - prev[1]
                    dd = down - prev[2]
                    if du < 0:
                        du = 0
                    if dd < 0:
                        dd = 0
                else:
                    du, dd = up, down
                if du or dd:
                    seen_up += du
                    seen_down += dd
                    cur = seen.get(uid)
                    if cur is None:
                        seen[uid] = (du, dd)
                    else:
                        seen[uid] = (cur[0] + du, cur[1] + dd)
        if has_owner:
            self._busy_now()
        if first:
            # First reading: only record a baseline. Bytes that open connections carried before we started
            # watching are not credited to anyone a second time.
            self.total, self.conns = total, conns
            return True
        for uid, (a, b) in seen.items():
            self._add(uid, a, b)
        for uid in set(self.share) | set(seen):
            val = self.share.get(uid, 0.0) * 0.9 + sum(seen.get(uid, (0, 0)))
            if val < 1.0:
                self.share.pop(uid, None)
            else:
                self.share[uid] = val
        if total[0] >= self.total[0] and total[1] >= self.total[1]:
            # Totals and connection counters are read non-atomically: keep negative skew so the
            # next sample offsets it instead of double-billing (#204).
            self.pending[0] += total[0] - self.total[0] - seen_up
            self.pending[1] += total[1] - self.total[1] - seen_down
        else:
            # Core restarted: drop any negative skew from the old instance while keeping positive remainder.
            self.pending = [max(0, self.pending[0]), max(0, self.pending[1])]
        self.total, self.conns = total, conns
        weights = {k: v for k, v in self.share.items() if v > 0 and (users is None or k in users)}
        if not weights and users is not None and len(users) == 1:
            weights = {next(iter(users)): 1}
        if (self.pending[0] > 0 or self.pending[1] > 0) and weights:
            w, given = float(sum(weights.values())), [0, 0]
            p0, p1 = max(0, self.pending[0]), max(0, self.pending[1])
            for uid, v in weights.items():
                a, b = int(p0 * v / w), int(p1 * v / w)
                self._add(uid, a, b)
                given[0], given[1] = given[0] + a, given[1] + b
            self.pending = [self.pending[0] - given[0], self.pending[1] - given[1]]   # rounding is carried, not lost
            self.pending_since = None
        elif self.pending[0] > 0 or self.pending[1] > 0:
            # Nobody to credit it to (only short connections, or the account that made it was switched off). It
            # waits a little for a busy account to show up, then is dropped: a backlog of hours landing on the
            # first account that opens one long connection would bill that person for everybody's traffic.
            now = time.monotonic()
            if self.pending_since is None:
                self.pending_since = now
            elif now - self.pending_since > TUIC_PENDING_MAX_AGE:
                self.pending = [min(0, self.pending[0]), min(0, self.pending[1])]
                self.pending_since = None
        return True

    def sample(self, s, data=None, users=None):
        """Take one reading. `users` (ids) lets a lone user receive traffic nobody else could have made."""
        with self.lock:
            return self._sample_locked(s, data=data, users=users)

    def collect(self, s, users=None):
        with self.lock:
            self._sample_locked(s, users=users)
            out, self.acc = self.acc, {}
        return out

    def forget_accounts(self):
        """The accounts were replaced (a restore): everything kept here was measured under the old ones.
        The remainder nobody was credited with yet, who was recently busy, and the per-connection baseline
        all name old account ids that may now be other people. Start over: the next reading is a baseline."""
        with self.lock:
            self._clear()

    def online(self, s):
        try:
            data = self.poll(s, 1.5)
            if not isinstance(data, dict):
                return None
            connections = data.get('connections') or []
            if not isinstance(connections, list):
                return None
            found = {'u%d' % uid for uid in (self.owner(c) for c in connections) if uid is not None}
            if found:
                self._busy_now()     # not under self.lock: the sampler holds it for a whole poll (up to 3 s)
            return found
        except (OSError, ValueError):
            return None

    def _busy_now(self):
        """Record a sighting. Never moves back: a slower reading may land last."""
        self.last_busy = max(self.last_busy or 0.0, time.monotonic())

    def not_busy(self):
        """sing-box was restarted or stopped: sightings of the old process say nothing about the new one."""
        with self.lock:
            self.last_busy = None

    def busy_within(self, seconds, now=None):
        """True when a reading listed somebody's TUIC connection in the last `seconds`."""
        at = self.last_busy
        return at is not None and (time.monotonic() if now is None else now) - at < seconds


_tuic = TuicMeter()


UID_RE = re.compile(r'\bu(\d+)\b')
# Keys of `xray api statsonlineiplist`. Xray writes an IPv6 client in brackets ("[2001:db8::1]",
# common/net/address.go ipv6Address.String), an IPv4 one bare: both are read, without the brackets.
IP_RE = re.compile(r'"\[?((?:[0-9a-fA-F:]*:)?(?:\d{1,3}\.){3}\d{1,3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+)\]?"\s*:')


def _xray_api(s, *args, timeout=4):
    r = subprocess.run([paths.XRAY_BIN, 'api'] + list(args) + ['--server=127.0.0.1:%d' % s['traffic_api_port']],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout if r.returncode == 0 else None


_ORIG_XRAY_API = _xray_api


_online_cache = {'at': None, 'value': None, 'reality_ok': False, 'seq': 0}


def online_detail(s=None, max_age=4):
    """Who is connected right now: {uid: {'protocols': [...], 'ips': [...], 'conns': n}}, or None if no core
    could be asked. Xray and TUIC also report the client addresses (= devices); Hysteria reports a count.
    Cached for a few seconds: the panel asks on every refresh."""
    def fresh():
        with _online_lock:
            at = _online_cache['at']
            if max_age and at is not None and time.monotonic() - at < max_age:
                return True, _online_cache['value']
            return False, (_online_cache['value'] if at is not None else None)

    ok, value = fresh()
    if ok:
        return value
    # Asking the cores can block for seconds; never do it while holding _online_lock. Only one thread
    # refreshes at a time; while it does, others get the last snapshot (or wait if there is none yet).
    if not _online_refresh_lock.acquire(blocking=False):
        if max_age:
            with _online_lock:
                if _online_cache['at'] is not None:
                    return _online_cache['value']
        _online_refresh_lock.acquire()
    try:
        ok, value = fresh()          # someone else may have refreshed while we waited
        if ok:
            return value
        value, reality_ok = _online_probe(s or db.settings())
        with _online_lock:
            _online_cache.update(at=time.monotonic(), value=value, reality_ok=reality_ok,
                                 seq=_online_cache['seq'] + 1)
        return value
    finally:
        _online_refresh_lock.release()


def _online_detail(s):
    return _online_probe(s)[0]


def _online_probe(s):
    out, known, reality_ok = {}, False, False

    def mark(uid, proto, ips=(), conns=0):
        d = out.setdefault(uid, {'protocols': set(), 'ips': set(), 'conns': 0, 'hy2': 0})
        d['protocols'].add(proto)
        if proto == 'hy2':
            d['hy2'] += conns      # Hysteria reports clients per user, not their addresses
        d['ips'].update(ip for ip in ips if ip)
        d['conns'] += conns

    if s['reality_enabled'] and os.path.exists(paths.XRAY_BIN):
        grpc_users = None
        if _xray_api is _ORIG_XRAY_API:
            try:
                grpc_users = xraygrpc.online_users(s['traffic_api_port'], timeout=4)
            except (xraygrpc.GrpcError, OSError):
                grpc_users = None
        if grpc_users is not None:
            known = True
            reality_ok = True
            ids = {_stat_uid('u' + marker) for entry in grpc_users for marker in UID_RE.findall(entry)}
            end = time.monotonic() + XRAY_ONLINE_BUDGET
            for uid in sorted(ids - {None}):
                left = end - time.monotonic()
                try:
                    ip_map = (xraygrpc.online_ip_list(s['traffic_api_port'], 'u%d' % uid, timeout=min(4, left))
                              if left > 0.1 else None)
                except (xraygrpc.GrpcError, OSError):
                    ip_map = None
                if ip_map is None:
                    reality_ok = False
                    mark(uid, 'reality', (), 1)
                else:
                    ips = _clean_xray_ips(ip_map)
                    mark(uid, 'reality', ips, max(1, len(ips)))
        else:
            try:
                text = _xray_api(s, 'statsgetallonlineusers')
                if text is not None:
                    known = True
                    reality_ok = True
                    # Xray stats strings are not trusted numeric input: a single
                    # 5000-digit or Unicode-digit marker must not abort this snapshot.
                    ids = {_stat_uid('u' + marker) for marker in UID_RE.findall(text)}
                    # One budget for the whole loop, not 4 s per account: this runs on the scheduler thread
                    # (device limits, abuse scan), and many online accounts must not hold a tick for minutes.
                    end = time.monotonic() + XRAY_ONLINE_BUDGET
                    for uid in sorted(ids - {None}):
                        left = end - time.monotonic()
                        try:
                            ip_text = (_xray_api(s, 'statsonlineiplist', '-email', 'u%d' % uid, timeout=min(4, left))
                                       if left > 0.1 else None)
                        except (OSError, subprocess.SubprocessError):
                            ip_text = None
                        if ip_text is None:
                            reality_ok = False
                            mark(uid, 'reality', (), 1)
                        else:
                            ips = IP_RE.findall(ip_text)
                            mark(uid, 'reality', ips, max(1, len(ips)))
            except (OSError, subprocess.SubprocessError):
                pass
    if s['hy2_enabled']:
        try:
            req = urllib.request.Request('http://127.0.0.1:%d/online' % s['hy2_stats_port'],
                                         headers={'Authorization': s['stats_secret']})
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                online_map = json.loads(resp.read())
            if not isinstance(online_map, dict):
                raise ValueError('invalid Hysteria online response')
            for name, n in online_map.items():
                if not isinstance(name, str) or not name.startswith('u'):
                    continue
                uid = _stat_uid(name)
                if uid is None:
                    continue
                # Hysteria normally reports integer counts. Keep compatible
                # ASCII decimal strings, but reject arrays, booleans, and huge values.
                if type(n) is int:
                    cnt = n
                elif isinstance(n, str) and 1 <= len(n) <= 10 and n.isascii() and n.isdecimal():
                    cnt = int(n)
                else:
                    continue
                if 0 < cnt <= 1000000:
                    mark(uid, 'hy2', conns=cnt)
            known = True
        except (OSError, ValueError):
            pass
    if s['tuic_enabled']:
        try:
            snapshot = TuicMeter.poll(s, 1.5)
            if not isinstance(snapshot, dict):
                raise ValueError('invalid TUIC online response')
            connections = snapshot.get('connections') or []
            if not isinstance(connections, list):
                raise ValueError('invalid TUIC connection list')
            for c in connections:
                uid = TuicMeter.owner(c)
                if uid is None:
                    continue
                metadata = c.get('metadata')
                source = metadata.get('sourceIP') if isinstance(metadata, dict) else None
                if not isinstance(source, str):
                    source = ''
                mark(uid, 'tuic', [source], 1)
            known = True
        except (OSError, ValueError):
            pass
    if not known:
        return None, False
    # With IPv6 entries every server has two Hysteria 2 lines ("X Hysteria2" and "X Hysteria2 IPv6"); a group
    # that tests both keeps one connection on each, so one phone counted as two Hysteria clients and an account
    # limited to one device was paused for using one phone.
    copies = 2 if s.get('ipv6_nodes') and s.get('public_ipv6') and ':' not in str(s.get('public_host', '')) else 1

    def hy2(d):
        return -(-d['hy2'] // copies)
    return {uid: {'protocols': sorted(d['protocols']), 'ips': sorted(d['ips']), 'conns': d['conns'], 'hy2': hy2(d),
                  'devices': device_estimate(d['ips'], hy2(d))} for uid, d in out.items()}, reality_ok


def device_estimate(ips, hy2_clients=0):
    """How many devices an account has online, never more than it can prove.

    One phone shows up several times: the app's smart line keeps Reality, Hysteria 2 and TUIC open at once,
    a dual-stack phone uses both the IPv4 and the IPv6 lines, and IPv6 privacy addresses rotate inside one
    /64. Adding these up paused people with a limit of 1 for using a single phone. So the estimate is the
    largest of: distinct IPv4 addresses, distinct IPv6 /64 networks, Hysteria clients (Hysteria reports a
    count, not addresses). Two devices on different families or protocols can be undercounted; a single
    device is never counted twice."""
    v4, v6 = set(), set()
    for raw in ips:
        try:
            ip = ipaddress.ip_address(str(raw).strip('[]').split('%')[0])
        except ValueError:
            continue
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if ip.version == 4:
            v4.add(ip)
        else:
            v6.add(ipaddress.ip_network((ip, 64), strict=False))
    return max(len(v4), len(v6), int(hy2_clients or 0))


def online_count(s=None):
    d = online_detail(s)
    return None if d is None else len(d)
