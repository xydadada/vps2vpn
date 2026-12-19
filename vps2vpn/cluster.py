"""Several servers, one subscription.

Every install can be a *node*: it has a secret `node_key` and shows a join code (its panel address, the
key and its certificate fingerprint). Pasting that code into another install's panel makes that one the
*main server* for it. Once a minute the main server

  * pushes its users to each node (credentials + on/off); the node serves them next to its own users,
  * reads back how much each of those users has used there and adds it to their quota and history,
  * reads the node's public protocol settings, so subscriptions list the node's entries too.

Quotas, expiry and invites stay on the main server; a node only follows. The connection is HTTPS to the
node's panel, authenticated with the key and pinned to the node's certificate (a publicly trusted
certificate is accepted as well, so routine renewals never break the link).
"""
import base64
import concurrent.futures
import contextlib
import hashlib
import http.client
import ipaddress
import json
import math
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse

from . import certs, db, netio, notify, paths, secure, system, upgrade

SYNC_EVERY = 60
SYNC_PARALLEL = 8          # joined servers asked at the same time in one sync round
UUID_RE = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
PASS_RE = re.compile(r'^[!-~]{6,128}$')   # printable ASCII, no spaces
PIN_RE = re.compile(r'^[0-9a-fA-F]{64}$')
ROLLBACK_CAP = 64 << 20                   # cap counter-drop recovery when idmap didn't change (prevents backup rollback spikes)
_wake = threading.Event()
_lock = threading.Lock()
_node_lock = threading.Lock()
_round_lock = threading.Lock()
_generation = [0]          # bumped by a restore: sync answers asked for before it belong to other data
LEAVE_DAYS = 30            # a removed server that could not be told is retried this long
UPGRADE_WAIT = 3600       # a joined server asked to upgrade is asked again in each sync for this long
UPGRADE_RETRY = 1800      # on the joined server: one start per this long for the same version (a failed one waits)
VERSION_RE = re.compile(r'\d{1,4}(?:\.\d{1,6}){1,3}')
_upgrade_asked = {}        # on a joined server: version -> monotonic time an upgrade was started for it
LEAVE_RETRY = 300          # seconds between tries (each one may wait 8 s for an unreachable server)
_leave_next = {}           # server id -> monotonic time of its next try


# Who is online on each joined server, for the device limit (#351): server id -> (monotonic time of the
# answer, {main server account id: {'ips': [...], 'hy2': n}}). In memory only; an answer older than
# ONLINE_MAX_AGE (a server that stopped answering) no longer counts.
ONLINE_MAX_AGE = 3 * SYNC_EVERY
ONLINE_IPS = 64                     # client addresses one account reports per server, at most
_online = {}


@contextlib.contextmanager
def restoring():
    """Hold while a backup replaces the database. A sync round in flight then drops its answers instead of
    billing their traffic to whichever accounts the restored ids now name (or reviving removed servers)."""
    with _lock, _node_lock:
        _generation[0] += 1
        _online.clear()                 # it names the accounts by their old ids
        yield


# --- node side -------------------------------------------------------------------------
def public_info(s):
    """What a main server needs to build subscription entries for this server."""
    from .subscription import tls_info
    keys = ('node_name', 'public_host', 'public_ipv6', 'ipv6_nodes', 'reality_enabled', 'reality_port',
            'reality_target', 'reality_public_key', 'reality_short_id', 'hy2_enabled', 'hy2_port', 'hy2_hop',
            'hy2_hop_range', 'hy2_obfs', 'tuic_enabled', 'tuic_port')
    info = {k: s[k] for k in keys}
    info['hy2_hop'] = system.hopping_listed(s)     # the main server lists what actually works here
    from . import shaper
    info['shaping'] = shaper.active()       # limited accounts get no Hysteria entry for this server then
    info['tls'] = tls_info(s)
    try:
        # The certificate this panel falls back to when its Let's Encrypt one lapses (a renewal failing for
        # days): the main server keeps accepting it (_request), instead of a sync that stops until the server
        # is removed and added again while it keeps serving accounts switched off there.
        info['self_pin'] = certs.fingerprint(paths.SELF_CRT)
    except (OSError, ValueError):
        pass
    from . import aicheck
    res = aicheck.latest()      # lets the main server send AI traffic to the server that suits it best
    info['ai'], info['ai_score'] = aicheck.summary(res), aicheck.score(res)
    from .subscription import own_country
    info['country'] = own_country()     # the main server puts this country's flag in front of the name
    return info


def join_code(s, base_url):
    crt, _ = certs.current(s.get('domain') or s['public_host'])
    try:
        pin = certs.fingerprint(crt)
    except OSError:
        pin = ''
    # The panel port always speaks HTTPS (the pin covers a self-signed certificate), even when the
    # subscription links use plain http:// because apps would refuse that certificate.
    if base_url.startswith('http://'):
        base_url = 'https://' + base_url[7:]
    raw = json.dumps({'u': '%s/%s' % (base_url, s['panel_path']), 'k': s['node_key'], 'p': pin, 'n': s['node_name']},
                     separators=(',', ':'))
    return 'v2v1.' + base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')


def parse_join_code(code):
    # a code pasted from a chat or a terminal can be wrapped or carry invisible characters (zero-width space, BOM)
    code = re.sub(r'[\s\u200b-\u200d\u2060\ufeff]+', '', code or '')
    if not code.startswith('v2v1.'):
        raise ValueError('not a vps2vpn join code')
    try:
        d = secure.loads_json(secure.b64url_decode(code[5:]))
        url = urllib.parse.urlsplit(d['u'])
        pin = d.get('p', '')
        # urlsplit defers invalid-port errors until the .port property is read.
        # Reject malformed and explicit zero ports while decoding the join code.
        if url.port == 0:
            raise ValueError
        if url.scheme != 'https' or not url.hostname or not isinstance(d['k'], str) or not d['k']:
            raise ValueError
        if not isinstance(pin, str) or (pin and not PIN_RE.fullmatch(pin)):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError('the join code is damaged; copy it again')
    return {'url': d['u'].rstrip('/'), 'key': d['k'], 'pin': pin.lower(), 'name': d.get('n') or url.hostname}


def _clean_label(text, limit=24):
    return re.sub(r'[\x00-\x1f\x7f\u0085\u2028\u2029]', '', str(text or '')).strip()[:limit]


_ASCII_LOWER = str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')


def _nocase_key(name):
    """Match SQLite's built-in COLLATE NOCASE (ASCII-only case folding)."""
    return name.lower() if name.isascii() else name.translate(_ASCII_LOWER)


def _remote_name(uname, master, rid, skip_uid=None, by_name=None):
    base = ('%s@%s' % (uname, master))[:32]
    if by_name is not None:
        owner = by_name.get(_nocase_key(base))
        if owner is None or owner == skip_uid:
            return base
        suffix = '#%d' % rid
        cand = base[:max(1, 32 - len(suffix))] + suffix
        owner = by_name.get(_nocase_key(cand))
        if owner is None or owner == skip_uid:
            return cand
        i = 2
        while True:
            suffix = '#%d-%d' % (rid, i)
            cand = base[:max(1, 32 - len(suffix))] + suffix
            owner = by_name.get(_nocase_key(cand))
            if owner is None or owner == skip_uid:
                return cand
            i += 1
    existing = db.user_by_name(base)
    if not existing or existing['id'] == skip_uid:
        return base
    suffix = '#%d' % rid
    cand = base[:max(1, 32 - len(suffix))] + suffix
    existing = db.user_by_name(cand)
    if not existing or existing['id'] == skip_uid:
        return cand
    i = 2
    while True:
        suffix = '#%d-%d' % (rid, i)
        cand = base[:max(1, 32 - len(suffix))] + suffix
        existing = db.user_by_name(cand)
        if not existing or existing['id'] == skip_uid:
            return cand
        i += 1


def _validated_sync_snapshot(body):
    """Validate the entire main-server snapshot before any account mutation."""
    if not isinstance(body, dict) or not isinstance(body.get('users'), list):
        raise ValueError('node sync requires a complete user list')
    if len(body['users']) > 20000:
        raise ValueError('node sync has too many users')
    master_raw, master_id = body.get('master') or 'main', body.get('master_id') or ''
    if not isinstance(master_raw, str) or not isinstance(master_id, str) or len(master_id) > 64:
        raise ValueError('invalid main-server identity')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in master_raw + master_id):
        raise ValueError('invalid main-server identity')
    master = _clean_label(master_raw, 24) or 'main'
    wanted, uuids = {}, set()
    for u in body['users']:
        if not isinstance(u, dict):
            raise ValueError('malformed node sync user')
        rid = u.get('id')
        if type(rid) is not int or not 0 < rid < (1 << 63) or rid in wanted:
            raise ValueError('duplicate or invalid remote account ID')
        name, uuid, secret, enabled = (u.get('name'), u.get('uuid'), u.get('hy2_pass'), u.get('enabled'))
        if not isinstance(name, str):
            raise ValueError('invalid remote user name')
        if not isinstance(uuid, str) or not UUID_RE.fullmatch(uuid) or uuid.lower() in uuids:
            raise ValueError('duplicate or invalid remote UUID')
        if not isinstance(secret, str) or not PASS_RE.fullmatch(secret):
            raise ValueError('invalid remote user credential')
        if type(enabled) not in (int, bool) or enabled not in (0, 1):
            raise ValueError('invalid remote enabled state')
        expire_at = u.get('expire_at', 0)          # absent from main servers older than 0.2.4: never
        if type(expire_at) is not int or not 0 <= expire_at < (1 << 40):
            raise ValueError('invalid remote expiry')
        limit = u.get('limit_mbps', 0)            # absent from main servers older than 0.2.17: none
        if type(limit) not in (int, float) or not math.isfinite(limit) or not 0 <= limit <= db.MAX_MBPS:
            raise ValueError('invalid remote speed limit')
        slowed = u.get('slowed', False)          # absent from main servers older than 0.2.37: not slowed
        if type(slowed) not in (int, bool) or slowed not in (0, 1):
            raise ValueError('invalid remote slow-down state')
        uuids.add(uuid.lower())
        wanted[rid] = {'name': _clean_label(name, 24) or 'u%d' % rid, 'uuid': uuid, 'hy2_pass': secret,
                       'enabled': int(enabled), 'expire_at': expire_at, 'limit': float(limit), 'slowed': int(slowed)}
    return master, master_id, wanted, uuids


SETTLE_DAYS = 30          # a node keeps an unconfirmed last count this long (like a removed server's retries)
SETTLE_MAX = 1000         # and at most this many: a main server that never confirms cannot grow it forever
_SETTLE_ID = re.compile(r'[0-9a-f]{32}')


def _settlement_acks(body):
    acks = body.get('settled_ack')
    if not isinstance(acks, list):
        return []
    return [a for a in acks[:SETTLE_MAX] if isinstance(a, str) and _SETTLE_ID.fullmatch(a)]


def handle_sync(s, body, base_url=''):
    """Apply an authenticated snapshot atomically; never treat malformed rows as deletions."""
    authenticated_key = s.get('node_key')
    master, master_id, wanted, uuids = _validated_sync_snapshot(body)
    now = time.time()
    for w in wanted.values():
        # An account past its expiry stays off here even if the main server has not noticed yet (its job runs
        # once a minute, clocks differ a little); jobs.enforce applies the same rule while the main is away.
        w['reason'] = 'remote' if not w['enabled'] else ''
        if w['enabled'] and w['expire_at'] and now >= w['expire_at']:
            w['enabled'], w['reason'] = 0, 'expired'
    # #316: an account that leaves takes its stored usage as its last count, so whatever the cores counted since
    # the last collection is stored first, and no collection runs until it is deleted. Lock order: the cores'
    # traffic lock, then _node_lock, then the database (a restore takes them in that order too).
    from . import cores
    leaving = any(u['remote_id'] and u['remote_id'] not in wanted for u in db.users())
    with (cores.counted_up() if leaving else contextlib.nullcontext()), _node_lock, db.transaction():
        s = db.settings()
        if not secure.hmac_eq(authenticated_key, s['node_key']):
            raise PermissionError('bad node key')
        if s['node_master_id'] and master_id != s['node_master_id']:
            return {'error': 'this server already belongs to main server "%s"; on it press "New join code" to free it'
                             % s['node_master'], 'conflict': True}
        all_users = db.users()
        if any(u['uuid'].lower() in uuids for u in all_users if not u['remote_id']):
            raise ValueError('remote UUID conflicts with a local account')
        changed = False
        mine = {u['remote_id']: u for u in all_users if u['remote_id']}
        by_name = {_nocase_key(u['name']): u['id'] for u in all_users}
        for rid, w in wanted.items():
            u = mine.get(rid)
            if u is None:
                name = _remote_name(w['name'], master, rid, by_name=by_name)
                uid = db.add_user(name, expire_at=w['expire_at'], note='from main server %s' % master,
                                  remote_id=rid, uuid=w['uuid'], hy2_pass=w['hy2_pass'], enabled=w['enabled'],
                                  disabled_reason=w['reason'], speed_mbps=w['limit'], throttled=w['slowed'])
                by_name[_nocase_key(name)] = uid
                mine[rid] = db.user(uid)
                changed = True
            else:
                new_name = _remote_name(w['name'], master, rid, skip_uid=u['id'], by_name=by_name)
                core_changed = ((u['uuid'], u['hy2_pass'], u['enabled'], float(u['speed_mbps'] or 0), u['throttled'] or 0)
                                != (w['uuid'], w['hy2_pass'], w['enabled'], w['limit'], w['slowed']))
                if core_changed or u['name'] != new_name or u['expire_at'] != w['expire_at']:
                    db.update_user(u['id'], name=new_name, uuid=w['uuid'], hy2_pass=w['hy2_pass'], enabled=w['enabled'],
                                   disabled_reason=w['reason'], expire_at=w['expire_at'], speed_mbps=w['limit'],
                                   throttled=w['slowed'])
                    if u['name'] != new_name:
                        old_key = _nocase_key(u['name'])
                        if by_name.get(old_key) == u['id']:
                            del by_name[old_key]
                        by_name[_nocase_key(new_name)] = u['id']
                    u.update(name=new_name, uuid=w['uuid'], hy2_pass=w['hy2_pass'], enabled=w['enabled'],
                             expire_at=w['expire_at'], speed_mbps=w['limit'], throttled=w['slowed'])
                    if core_changed:
                        changed = True
        # An account leaving this server reports what it used here one last time: the main server bills it.
        # The count is also kept as a settlement until the main server confirms it billed it (#194): an answer
        # lost after this commit would otherwise lose that last count for good.
        gone = {}
        acked = set(_settlement_acks(body))
        owner = master_id or s['node_master_id']
        settlements = [x for x in s['node_settlements'] if x.get('master_id') == owner and x.get('id') not in acked
                       and now - x.get('at', 0) < SETTLE_DAYS * 86400]
        for rid, u in list(mine.items()):
            if rid not in wanted:
                if u['used_up'] or u['used_down']:
                    if len(settlements) >= SETTLE_MAX:
                        # #302: the list is full of counts not confirmed yet, and dropping one would lose it. This
                        # account is switched off and kept instead (reported as usual) and leaves in a later sync,
                        # once the main server has confirmed some.
                        if u['enabled'] or u['disabled_reason'] != 'remote':
                            db.update_user(u['id'], enabled=0, disabled_reason='remote')
                            u.update(enabled=0, disabled_reason='remote')
                            changed = True
                        continue
                    gone[str(rid)] = [u['used_up'], u['used_down']]
                    settlements.append({'id': secrets.token_hex(16), 'master_id': owner, 'rid': rid,
                                        'up': u['used_up'], 'down': u['used_down'], 'at': int(now)})
                db.delete_user(u['id'])
                del mine[rid]
                changed = True
        if settlements != s['node_settlements']:
            db.set_settings(node_settlements=settlements)
        if body.get('release') is True and not wanted and not mine:
            # the main server removed this one: nothing of it is left here, so this server is free again
            if s['node_master'] or s['node_master_id']:
                db.set_settings(node_master='', node_master_id='')
        elif s['node_master'] != master or (master_id and s['node_master_id'] != master_id):
            db.set_settings(node_master=master, node_master_id=master_id or s['node_master_id'])
        idmap = {str(rid): u['id'] for rid, u in mine.items()}
        traffic = dict(gone, **{str(rid): [u['used_up'], u['used_down']] for rid, u in mine.items()})
    # Outside the transaction: the database lock is not held while the cores reload or health is sampled.
    if changed:
        from . import web
        web.apply_async()
    from . import system
    h = system.health()
    up = _node_upgrade(body.get('upgrade'))
    return {'ok': True, 'info': public_info(db.settings()), 'idmap': idmap, 'traffic': traffic, 'upgrade': up,
            'online': _online_here(s, mine),
            'settlements': [{'id': x['id'], 'rid': str(x['rid']), 'up': x['up'], 'down': x['down']}
                            for x in settlements],
            'health': {k: h.get(k) for k in ('load', 'cpus', 'mem_total', 'mem_used', 'uptime', 'rx_rate', 'tx_rate')},
            'version': __import__('vps2vpn').VERSION, 'at': int(time.time())}


def _node_upgrade(want):
    """On a joined server: the main server's owner pressed "Upgrade" for it. Only the newest official release
    from GitHub is ever installed (upgrade.start checks it), so the main server can ask for an upgrade, never
    hand over code. One start per version every UPGRADE_RETRY; an installer that failed (and rolled back) for
    that version is not run again by itself. Returns what the main server shows."""
    st = upgrade.load()
    last = st.get('last') if isinstance(st.get('last'), dict) else {}
    failed = last.get('error', '') if last and not last.get('ok') else ''
    if isinstance(want, str) and VERSION_RE.fullmatch(want) and upgrade.newer(want) and paths.LIVE \
            and not upgrade.running(st) and not (failed and last.get('to') == want):
        now = time.monotonic()
        if now - _upgrade_asked.get(want, -UPGRADE_RETRY) >= UPGRADE_RETRY:
            _upgrade_asked[want] = now
            from . import jobs
            threading.Thread(target=upgrade.start, args=(db.settings(), jobs.log), kwargs={'why': 'main server'},
                             daemon=True, name='upgrade').start()
            return dict(_last_of(last), can=True, running=True, error='')
    return dict(_last_of(last), can=True, running=bool(upgrade.running(st)), error=str(failed)[:200])


def _last_of(last):
    """How this server's last upgrade went, for the main server's "upgrade every server" (upgradeall.py)."""
    if not last or not isinstance(last.get('to'), str) or not VERSION_RE.fullmatch(last['to']):
        return {}
    return {'last_to': last['to'], 'last_ok': last.get('ok') is True, 'rolled_back': last.get('rolled_back') is True}


def request_upgrade(sid, latest=None):
    """The owner pressed "Upgrade" for a joined server: ask it in the next syncs (for an hour) to install the
    newest release this server knows of. Raises ValueError when there is nothing to do."""
    latest = latest or upgrade.load().get('latest') or ''
    with _lock:
        servers = db.settings()['servers']
        x = next((x for x in servers if x['id'] == sid), None)
        if x is None:
            raise KeyError(sid)
        if not (x.get('upgrade') or {}).get('can'):
            raise ValueError('cannot_remote')
        if not upgrade.newer(latest, x.get('version') or '0'):
            raise ValueError('up_to_date')
        x.update(upgrade_to=latest, upgrade_at=int(time.time()))
        db.set_settings(servers=servers)
    sync_soon()


def _upgrade_ask(server, now=None):
    want = server.get('upgrade_to')
    if want and (now or time.time()) - server.get('upgrade_at', 0) < UPGRADE_WAIT:
        return {'upgrade': want}
    return {}


def _online_here(s, mine):
    """{main server account id: {'ips': [...], 'hy2': n}} of the main server's accounts online here: the
    main server adds them to its own count for the device limit (#351). This server's own scheduler reads
    the cores every minute, so the answer usually comes from that reading instead of asking them again."""
    from . import cores
    try:
        online = cores.online_detail(s, max_age=SYNC_EVERY + 30)
    except Exception:
        online = None
    out = {}
    for rid, u in (mine or {}).items():
        d = (online or {}).get(u['id'])
        if d:
            out[str(rid)] = {'ips': [ip for ip in d.get('ips', []) if isinstance(ip, str)][:ONLINE_IPS],
                             'hy2': int(d.get('hy2', 0) or 0)}
    return out


def _valid_online(raw, accounts):
    """A joined server's online report, cleaned: only the accounts it was given, real addresses, sane counts.
    A malformed report (or none, from a server before 0.2.56) counts as nobody online there; it never fails
    the sync, whose traffic must still be billed."""
    out = {}
    if not isinstance(raw, dict):
        return out
    for rid, d in raw.items():
        if not _valid_rid(rid) or int(rid) not in accounts or not isinstance(d, dict):
            continue
        ips = d.get('ips') if isinstance(d.get('ips'), list) else []
        clean = []
        for ip in ips[:ONLINE_IPS]:
            try:
                clean.append(str(ipaddress.ip_address(ip)) if isinstance(ip, str) and len(ip) <= 64 else None)
            except ValueError:
                continue
        hy2 = d.get('hy2')
        hy2 = hy2 if type(hy2) is int and 0 <= hy2 <= 1000000 else 0
        clean = sorted({ip for ip in clean if ip})
        if clean or hy2:
            out[int(rid)] = {'ips': clean, 'hy2': hy2}
    return out


def online_elsewhere():
    """{account id: {'ips': set, 'hy2': n}} of the main server's accounts online on its joined servers, from
    their last answers (at most ONLINE_MAX_AGE old). Hysteria reports a count per server, not addresses: the
    largest one is taken, so one phone that moved between servers is not counted twice."""
    now = time.monotonic()
    current = {x['id'] for x in db.settings()['servers']}
    merged = {}
    for sid, (at, report) in list(_online.items()):
        if sid not in current or now - at > ONLINE_MAX_AGE:
            _online.pop(sid, None)
            continue
        for uid, d in report.items():
            m = merged.setdefault(uid, {'ips': set(), 'hy2': 0})
            m['ips'].update(d['ips'])
            m['hy2'] = max(m['hy2'], d['hy2'])
    return merged


# --- main-server side ---------------------------------------------------------------------
class SyncError(RuntimeError):
    def __init__(self, msg, status=0, body=None):
        super().__init__(msg)
        self.status = status       # the node's HTTP answer, 0 when it was not reached
        self.body = body           # that answer's JSON object, if it was one


def _resolve_public_node_targets(host, port, budget):
    """Reject every non-global DNS answer before opening an outbound connection."""
    try:
        infos = budget.resolve(host, port)
    except (OSError, ValueError) as e:
        raise SyncError('cannot resolve node: %s' % e)
    if not infos:
        raise SyncError('node has no DNS answers')
    targets = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split('%', 1)[0])
        except (IndexError, TypeError, ValueError):
            raise SyncError('node DNS returned an invalid address')
        if not _public_ip(ip):
            raise SyncError('node DNS resolved to a non-public address')
        endpoint = (str(ip), port)
        if endpoint not in targets:
            targets.append(endpoint)
    return targets


def _connect_node_targets(targets, budget, timeout, source_address=None):
    """Connect to checked numeric addresses, never re-resolve the hostname."""
    last_error = None
    for i, endpoint in enumerate(targets):
        # Until connect returns the watchdog has no socket to shut down. Reserve a share for
        # each remaining address, giving unused time back immediately on a fast failure.
        wait = budget.bound(timeout) / (len(targets) - i)
        try:
            sock = socket.create_connection(endpoint, wait, source_address)
        except OSError as e:
            last_error = e
            continue
        try:
            remaining = budget.bound(timeout)
            if remaining != wait:
                sock.settimeout(remaining)   # TLS gets the rest, not just this address's share
            return sock
        except OSError:
            sock.close()
            raise
    raise last_error or OSError('node has no reachable public address')


def _valid_rid(rid):
    return (isinstance(rid, str) and 1 <= len(rid) <= 19 and rid.isascii() and rid.isdecimal() and rid[0] != '0'
            and int(rid) <= db.MAX_SQLITE_INT)


def _validate_sync_answer(ans):
    """Refuse an HTTP 200 conflict or malformed snapshot before any state change."""
    if not isinstance(ans, dict):
        raise SyncError('node sync response is not an object')
    if ans.get('conflict') or ans.get('error') or ans.get('ok') is not True:
        raise SyncError('node sync refused: %s' % str(ans.get('error') or 'unknown error')[:200])
    for key in ('info', 'idmap', 'traffic'):
        if not isinstance(ans.get(key), dict):
            raise SyncError('node sync response has invalid %s' % key)
    if 'health' in ans and not isinstance(ans['health'], dict):
        raise SyncError('node sync response has invalid health')
    # idmap is consumed by subscription.server_nodes as a numeric user ID.
    # Validate *before* saving it, not on the next subscription request.
    for rid, local_uid in ans['idmap'].items():
        if (not isinstance(rid, str) or not 1 <= len(rid) <= 19 or
                not rid.isascii() or not rid.isdecimal() or rid[0] == '0' or
                int(rid) > db.MAX_SQLITE_INT or type(local_uid) is not int or
                not 0 < local_uid <= db.MAX_SQLITE_INT):
            raise SyncError('node sync response has invalid account mapping')
    if ans['idmap']:
        # An empty mapping cannot produce remote subscription entries. Keep
        # accepting older nodes with no accounts, but reject incomplete active
        # metadata before it can break every client format for a mapped user.
        info = ans['info']
        host = info.get('public_host')
        # The host is written verbatim into every subscription format.
        if (not isinstance(host, str) or not host or len(host) > 255 or
                any(ord(c) < 33 or ord(c) == 127 for c in host)):
            raise SyncError('node sync response has invalid public host')
        for key in ('hy2_enabled', 'reality_enabled'):
            if type(info.get(key)) is not bool:
                raise SyncError('node sync response has invalid ' + key)
        for key in ('tuic_enabled', 'ipv6_nodes'):
            if key in info and type(info[key]) is not bool:
                raise SyncError('node sync response has invalid ' + key)
        if 'country' in info and (not isinstance(info['country'], str) or len(info['country']) > 2):
            info.pop('country')         # only shown as a flag: an odd value means no flag, not a failed sync
        for enabled, port in (('hy2_enabled', 'hy2_port'), ('reality_enabled', 'reality_port'),
                              ('tuic_enabled', 'tuic_port')):
            if info.get(enabled) and (type(info.get(port)) is not int or not 1 <= info[port] <= 65535):
                raise SyncError('node sync response has invalid ' + port)
        if info['hy2_enabled']:
            if (type(info.get('hy2_hop')) is not bool or not isinstance(info.get('hy2_obfs'), str) or
                    (info['hy2_hop'] and not isinstance(info.get('hy2_hop_range'), str))):
                raise SyncError('node sync response has invalid Hysteria options')
        if info['reality_enabled'] and any(not isinstance(info.get(k), str)
                                          for k in ('reality_target', 'reality_public_key', 'reality_short_id')):
            raise SyncError('node sync response has invalid Reality options')
        tls = info.get('tls')
        if tls is not None and (not isinstance(tls, dict) or
                                set(tls) - {'sni', 'pin', 'pem'} or
                                any(k in tls and not isinstance(tls[k], str) for k in ('sni', 'pin', 'pem')) or
                                (tls and (info['hy2_enabled'] or info.get('tuic_enabled')) and
                                 not isinstance(tls.get('sni'), str))):
            raise SyncError('node sync response has invalid TLS metadata')
        if 'public_ipv6' in info and not isinstance(info['public_ipv6'], str):
            raise SyncError('node sync response has invalid IPv6 host')
        # Shadowrocket's INI fields cannot carry separators or line breaks.
        # TLS PEM is deliberately excluded: a valid PEM certificate is multiline.
        for key in ('public_host', 'public_ipv6', 'reality_target', 'reality_public_key', 'reality_short_id'):
            value = info.get(key)
            if isinstance(value, str) and re.search(r'[\x00-\x1f\x7f\u0085\u2028\u2029,=]', value):
                raise SyncError('node sync response has unsafe ' + key)
        if tls:
            for key in ('sni', 'pin'):
                if key in tls and re.search(r'[\x00-\x1f\x7f\u0085\u2028\u2029,=]', tls[key]):
                    raise SyncError('node sync response has unsafe TLS ' + key)
        score = info.get('ai_score', -1)
        if type(score) is not int or not -1 <= score <= 4:
            raise SyncError('node sync response has invalid AI score')
    if 'settlements' in ans:
        items = ans['settlements']
        if not isinstance(items, list) or len(items) > SETTLE_MAX:
            raise SyncError('node sync response has invalid settlements')
        for x in items:
            if (not isinstance(x, dict) or not isinstance(x.get('id'), str) or not _SETTLE_ID.fullmatch(x['id']) or
                    not _valid_rid(x.get('rid')) or
                    any(type(x.get(k)) is not int or not 0 <= x[k] <= db.MAX_SQLITE_INT for k in ('up', 'down'))):
                raise SyncError('node sync response has invalid settlements')
    for rid, pair in ans['traffic'].items():
        # Reject aliases ("01", "+1") before they can bill the same user twice.
        if (not isinstance(rid, str) or not 1 <= len(rid) <= 19 or
                not rid.isascii() or not rid.isdecimal() or rid[0] == '0' or
                int(rid) > db.MAX_SQLITE_INT):
            raise SyncError('node sync response has invalid traffic user ID')
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2 or
                any(type(v) is not int or not 0 <= v <= db.MAX_SQLITE_INT for v in pair)):
            raise SyncError('node sync response has invalid traffic counters')
    return ans


class _Deadline:
    """A whole request's time limit (#282). The socket timeout only bounds each single read: a node that keeps
    sending a byte now and then would hold the round (and every server after it) for as long as it likes. When
    the time is up this shuts the connection's socket down, which ends any read in progress."""

    def __init__(self, conn, seconds):
        self.conn, self.expired = conn, False
        self._response_sock = None
        self._timer = threading.Timer(max(0.0, seconds), self._fire)
        self._timer.daemon = True

    def getresponse(self):
        # With Connection: close, getresponse() clears conn.sock but the response's
        # makefile keeps that same socket open until the body has been read.
        self._response_sock = self.conn.sock
        return self.conn.getresponse()

    def _fire(self):
        self.expired = True
        sock = self.conn.sock or self._response_sock
        if sock is not None:
            try:
                socket.socket.shutdown(sock, socket.SHUT_RDWR)  # the plain socket's: leaves the TLS state alone
            except (OSError, TypeError):    # already closed
                pass

    def __enter__(self):
        self._timer.start()
        return self

    def __exit__(self, *exc):
        self._timer.cancel()


_PIN_RE = re.compile(r'[0-9a-f]{64}')
_SSL_DEFAULT_FACTORY = ssl.create_default_context
_SSL_LOCK = threading.Lock()
_SSL_PIN_CTX = None
_SSL_PUBLIC_CTX = None


def _ssl_context(pinned):
    global _SSL_PIN_CTX, _SSL_PUBLIC_CTX
    if ssl.create_default_context is not _SSL_DEFAULT_FACTORY:
        ctx = ssl.create_default_context()
        if pinned:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if pinned:
        ctx = _SSL_PIN_CTX
        if ctx is not None:
            return ctx
        with _SSL_LOCK:
            if _SSL_PIN_CTX is None:
                c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                c.minimum_version = ssl.TLSVersion.TLSv1_2
                c.check_hostname = False
                c.verify_mode = ssl.CERT_NONE
                _SSL_PIN_CTX = c
            return _SSL_PIN_CTX
    ctx = _SSL_PUBLIC_CTX
    if ctx is not None:
        return ctx
    with _SSL_LOCK:
        if _SSL_PUBLIC_CTX is None:
            _SSL_PUBLIC_CTX = _SSL_DEFAULT_FACTORY()
        return _SSL_PUBLIC_CTX


def _request(server, body, timeout=15):
    """POST to the node's sync endpoint over HTTPS with the pinned certificate. Returns (answer, pin).
    `timeout` limits the whole request, both certificate attempts included."""
    budget = netio.Deadline(timeout)
    late = 'node took longer than %g s to answer' % timeout
    url = urllib.parse.urlsplit(server['url'])
    try:
        port = url.port or 443
    except ValueError as e:
        raise SyncError('invalid node port: %s' % e)
    if not url.hostname:
        raise SyncError('node URL has no host')
    # DNS can rebind after the node was added. Re-check on every live sync. A server reached through an SSH
    # forward (added with --via on the command line) is dialled there; SNI and the pin stay the node's own.
    targets = _via_target(server)
    if targets is None and paths.LIVE:
        targets = _resolve_public_node_targets(url.hostname, port, budget)
    pin = (server.get('pin') or '').strip().lower()
    pins = {pin} - {''}
    self_pin = (server.get('info') or {}).get('self_pin')
    if isinstance(self_pin, str) and _PIN_RE.fullmatch(self_pin):
        pins.add(self_pin)           # its own fallback, reported over this pinned channel (see public_info)
    payload = json.dumps(body).encode()
    attempts = ('pin', 'public') if pins else ('public',)
    for attempt in attempts:
        ctx = _ssl_context(attempt == 'pin')
        left = budget.end - time.monotonic()
        if left <= 0:
            raise SyncError(late)
        conn = http.client.HTTPSConnection(url.hostname, port, context=ctx, timeout=left)
        limit = _Deadline(conn, left)
        if targets is not None:
            # Retain the original hostname for SNI and CA hostname verification.
            conn._create_connection = lambda _address, dial_timeout, source_address=None: (
                _connect_node_targets(targets, budget, dial_timeout, source_address))
        try:
            with limit:
                conn.connect()
                if limit.expired or time.monotonic() >= budget.end:
                    raise SyncError(late)
                der = conn.sock.getpeercert(True)
                got = hashlib.sha256(der).hexdigest()
                if attempt == 'pin' and got not in pins:
                    conn.close()
                    continue                             # maybe it renewed to a trusted certificate: try that
                conn.request('POST', url.path + '/api/node/sync', body=payload,
                             headers={'Content-Type': 'application/json', 'X-V2V': '1',
                                      'Authorization': 'Bearer ' + server['key']})
                r = limit.getresponse()
                # one byte past the limit tells a complete answer from a cut one: a cut answer can still be valid
                # JSON (an object that simply ends early), so it must be refused, not parsed
                data = r.read(SYNC_ANSWER_MAX + 1)
                if limit.expired or time.monotonic() >= budget.end:
                    raise SyncError(late)       # what came before the cut can still look like a whole answer
                if len(data) > SYNC_ANSWER_MAX:
                    raise SyncError('node sync response is too large (over %d MiB)' % (SYNC_ANSWER_MAX >> 20))
                if r.status != 200:
                    # A proxy or a broken node can return valid JSON that is not an
                    # object ([], null, "error"). It must still become SyncError:
                    # callers catch only that type to keep other nodes syncing.
                    try:
                        response_body = secure.loads_json(data)
                    except ValueError:
                        response_body = None
                    why = response_body.get('error') if isinstance(response_body, dict) else None
                    if not isinstance(why, str) or not why:
                        why = data[:120].decode('utf-8', 'replace')
                    raise SyncError('node answered %d: %s' % (r.status, why[:200]), r.status,
                                    response_body if isinstance(response_body, dict) else None)
                try:
                    answer = secure.loads_json(data)
                except ValueError as e:
                    raise SyncError('node sync response is not valid JSON: %s' % e)
                return _validate_sync_answer(answer), got
        except ssl.SSLError as e:
            if limit.expired:
                raise SyncError(late)
            if attempt == 'public':
                raise SyncError('certificate changed and is not publicly trusted (%s); remove and re-add the server'
                                % e.reason)
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise SyncError(late if limit.expired else '%s: %s' % (type(e).__name__, e))
        finally:
            conn.close()
    raise SyncError('certificate does not match; remove and re-add the server')


def server_can_slow(info):
    """A joined server (by the info its last sync answered) holds a slowed-down account to its speed: limits work
    there and it has a protocol besides Hysteria, which cannot hold one account to a speed."""
    return bool(isinstance(info, dict) and info.get('shaping')
                and (info.get('reality_enabled') or info.get('tuic_enabled')))


def push_users(server_id=None, users=None, can_slow=True):
    """The accounts a joined server serves: this server's own ones that may use it (all when server_id is None),
    each with the speed it is held to right now (enforced there; 0 = none). On a server that cannot hold an
    account to a speed (can_slow False) a slowed-down account is off: there it would run at full speed for free."""
    users = db.users() if users is None else users
    return [{'id': u['id'], 'name': u['name'], 'uuid': u['uuid'], 'hy2_pass': u['hy2_pass'],
             'enabled': bool(u['enabled']) and (can_slow or not u['throttled']),
             'expire_at': int(u['expire_at'] or 0), 'limit_mbps': db.limit_mbps(u),
             # slowed down because its quota is used up: a joined server that cannot hold it to its speed right
             # now (its own settings changed since its last answer) leaves it out until the next round
             'slowed': bool(u['throttled'])}
            for u in users if not u['remote_id'] and (server_id is None or db.allowed_on(u, server_id))]


def _pushed(server, users=None):
    """What one joined server is sent: a paused server is still synced, with every account switched off there
    (otherwise anyone paused or removed meanwhile would keep using it, and nothing it carries would be counted
    until it is resumed)."""
    pushed = push_users(server['id'], users, can_slow=server_can_slow(server.get('info')))
    if not server.get('enabled', True):
        pushed = [dict(x, enabled=False) for x in pushed]
    return pushed


def server_rate(server):
    rate = server.get('rate', 1)
    return float(rate) if db.valid_rate(rate) else 1.0


BILLED_DAYS = SETTLE_DAYS + 2   # outlives any settlement a node still keeps (its clock may differ a little)
BILLED_MAX = 50000


def _billed_record(server):
    """Settlement ids already billed from this server, with when (#304). `settled` only holds the ids the node
    still sends, to ack them; this one outlives the node's own list, so a node restored from a backup made
    before our ack reached it (its old settlements are back) is acked again, not billed twice."""
    rec = server.get('billed')
    now = time.time()
    out = {k: v for k, v in rec.items()
           if isinstance(k, str) and _SETTLE_ID.fullmatch(k) and type(v) is int and now - v < BILLED_DAYS * 86400} \
        if isinstance(rec, dict) else {}
    if len(out) > BILLED_MAX:
        out = dict(sorted(out.items(), key=lambda kv: kv[1])[-BILLED_MAX:])
    return out


def _apply_sync_answer(server, ans, got_pin, log=print, sent=None):
    """Apply a node's sync response to `server` and record traffic deltas in DB. `sent`: the ids of the accounts
    the request gave it (default: what it would be given now)."""
    _validate_sync_answer(ans)
    known = db.user_ids()
    old_seen = server.get('seen') or {}
    seen = {}
    for k, v in old_seen.items():
        try:
            uid = int(k)
            if str(uid) == k and uid in known and isinstance(v, (list, tuple)) and len(v) == 2:
                seen[k] = (int(v[0]), int(v[1]))
        except (TypeError, ValueError, OverflowError):
            continue
    old_idmap = server.get('idmap') or {}
    # #277: a node counts only the accounts we gave it. One it was never given gets no baseline here, so nothing
    # it reports for it is ever billed; one it was given and still holds (switched off, #302) keeps its own.
    if sent is None:
        sent = {x['id'] for x in _pushed(server)} if 'id' in server else known
    sent = set(sent)
    new_idmap = {k: v for k, v in (ans.get('idmap') or {}).items() if int(k) in sent or k in seen}
    rate = server_rate(server)
    deltas = []

    def bill(uid, dup, ddown):
        if dup or ddown:
            deltas.append((uid, db.billed(dup, rate), db.billed(ddown, rate)))

    # #194: a node that keeps settlements reports each leaving account's last count until we confirm it. Bill
    # each once (its id is remembered until the node stops sending it), against the baseline of the instance
    # that left; its plain traffic entry is then not billed a second time.
    settles = ans.get('settlements')
    settled = set(server.get('settled') or [])
    billed = _billed_record(server)
    seen_now, settled_rids = set(), set()
    for x in settles or []:
        seen_now.add(x['id'])
        if x['id'] in settled or x['id'] in billed:
            settled.add(x['id'])            # acked again: a node restored from a backup may send an old one
            continue
        settled.add(x['id'])
        billed[x['id']] = int(time.time())
        uid, rid_key = int(x['rid']), x['rid']
        settled_rids.add(rid_key)
        if uid in known and rid_key in seen:
            up0, down0 = seen[rid_key]
            bill(uid, max(0, x['up'] - up0), max(0, x['down'] - down0))
        # the instance that left is settled: a new one there (a new local id) counts from zero
        if rid_key in new_idmap and new_idmap.get(rid_key) != old_idmap.get(rid_key):
            seen[rid_key] = (0, 0)
        else:
            seen.pop(rid_key, None)
    for rid, pair in (ans.get('traffic') or {}).items():
        try:
            uid = int(rid)
        except (TypeError, ValueError, OverflowError):
            continue
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        up, down = pair
        if isinstance(up, bool) or isinstance(down, bool) or not isinstance(up, int) or not isinstance(down, int):
            continue
        if up < 0 or down < 0:
            continue
        rid_key = str(rid)
        if settles is not None and rid_key not in new_idmap:
            continue                    # a leaving account: its settlement above is what counts
        if uid in known and rid_key in seen:
            up0, down0 = seen[rid_key]
            # A new local account there (re-added) counts from zero; its counter is not the old one's.
            new_instance = rid_key in old_idmap and rid_key in new_idmap \
                and old_idmap[rid_key] != new_idmap[rid_key] \
                and rid_key not in settled_rids
            if new_instance:
                dup, ddown = up, down
            else:
                if up >= up0:
                    dup = up - up0
                elif up <= ROLLBACK_CAP:
                    dup = up
                else:
                    dup = 0
                    log('server %s user %s upload counter rolled back (%d -> %d); re-baselining' % (
                        server.get('name', ''), rid_key, up0, up))
                if down >= down0:
                    ddown = down - down0
                elif down <= ROLLBACK_CAP:
                    ddown = down
                else:
                    ddown = 0
                    log('server %s user %s download counter rolled back (%d -> %d); re-baselining' % (
                        server.get('name', ''), rid_key, down0, down))
            bill(uid, dup, ddown)
        if uid in known and rid_key in new_idmap:
            seen[rid_key] = (up, down)
        else:
            seen.pop(rid_key, None)     # its last count (an account that left that server): nothing more comes
    if deltas:
        # The shared DB writer also guards local core traffic and duplicates.
        db.add_traffic_many(deltas)
    # Only now, with the bill written: an ack (or any other change to `server`) made before a write that fails
    # would be saved by the caller's error path and tell the node to drop a count that was never billed (#281).
    if settles is not None:
        server['settled'] = sorted(settled & seen_now)
        server['billed'] = billed
    if server.get('id') is not None:
        _online[server['id']] = (time.monotonic(), _valid_online(ans.get('online'), {int(k) for k in new_idmap}))
    server.update(info=ans.get('info') or {}, idmap=new_idmap, seen=seen, health=ans.get('health') or {},
                  version=ans.get('version', ''), last_ok=int(time.time()), error='', fail_count=0, pin=got_pin)
    up = ans.get('upgrade')
    if isinstance(up, dict):
        server['upgrade'] = {'can': up.get('can') is True, 'running': up.get('running') is True,
                             'error': up.get('error')[:200] if isinstance(up.get('error'), str) else ''}
        if isinstance(up.get('last_to'), str) and VERSION_RE.fullmatch(up['last_to']):
            server['upgrade'].update(last_to=up['last_to'], last_ok=up.get('last_ok') is True,
                                     rolled_back=up.get('rolled_back') is True)
    else:
        server.pop('upgrade', None)      # a version without remote upgrades
    if server.get('upgrade_to') and (not upgrade.newer(server['upgrade_to'], server['version'] or '0')
                                     or time.time() - server.get('upgrade_at', 0) >= UPGRADE_WAIT):
        server.pop('upgrade_to', None)
        server.pop('upgrade_at', None)
    if 'rate_next' in server:           # #285: a new rate starts from this answer's counts
        rate_next = server.pop('rate_next')
        if db.valid_rate(rate_next):
            server['rate'] = float(rate_next)


def _record_sync_error(server, e):
    """Returns the alert to send (or None). The caller sends it after releasing its locks: a slow Telegram
    must not hold the database write transaction or block panel edits."""
    server.update(error=str(e)[:200], fail_count=server.get('fail_count', 0) + 1)
    # From the 5th failure on, not only at it: a send that failed then (Telegram down, or this server's own
    # network, the usual reason every server looks down) would otherwise never be tried again. notify.send's
    # key keeps it to one message per 6 hours while the server stays down.
    if server['fail_count'] >= 5:
        return (notify.say('Server %s unreachable: %s' % (server['name'], e), '子服务器 %s 无法连接：%s' % (server['name'], e)),
                'node-down-' + server['id'])
    return None


def _alert(pending):
    """Several joined servers unreachable in one round (usually this server's own network, or a provider
    outage) make one message, not one each."""
    downs = [(t, k) for t, k in pending if k.startswith('node-down-')]
    rest = [(t, k) for t, k in pending if not k.startswith('node-down-')]
    if len(downs) > 1:
        rest.append((notify.say('%d servers unreachable:' % len(downs), '%d 台子服务器无法连接：' % len(downs))
                     + '\n' + '\n'.join(t for t, _ in downs),
                     'node-down-' + ','.join(sorted(k[10:] for _, k in downs))))
    else:
        rest += downs
    for text, key in rest:
        notify.send(text, key=key, every=6 * 3600)


def sync_one(server, s=None, log=print):
    with _lock:
        s = s or db.settings()
        gen = _generation[0]
        payload = dict({'master': s['node_name'] or 'main', 'master_id': s['install_id'], 'users': _pushed(server),
                        'settled_ack': list(server.get('settled') or [])}, **_upgrade_ask(server))
        sent = [x['id'] for x in payload['users']]
    try:
        ans, got_pin = _request(server, payload)
        with _lock:
            if _generation[0] != gen:
                log('server sync answer dropped: the data was restored meanwhile')
                server['error'] = 'data was restored meanwhile'
                return False
            with db.transaction():
                _apply_sync_answer(server, ans, got_pin, log, sent)
    except (SyncError, OverflowError) as e:
        alert = None
        with _lock:
            if _generation[0] == gen:
                alert = _record_sync_error(server, e)
            else:
                server['error'] = 'data was restored meanwhile'
        if alert:
            _alert([alert])
        return False
    return True


def sync_all(log=print):
    with _round_lock:          # one round at a time: answers are applied in the order they were asked for
        _sync_all(log)
        _release_leaving(log)


def _release_body(s):
    return {'master': s['node_name'] or 'main', 'master_id': s['install_id'], 'users': [], 'release': True}


def _freed_there(e):
    """403: its join code was renewed there, which deletes our accounts. 409: another main server took it
    over, and its first sync replaced our accounts. Either way nothing of ours is left to delete. Only the
    answers vps2vpn itself gives count (#278): a proxy or firewall in front of it saying 403 or 409 has
    deleted nothing, and the server must stay on the waiting list."""
    if not isinstance(e, SyncError) or not isinstance(e.body, dict):
        return False
    if e.status == 403:
        return e.body.get('error') == 'bad node key'
    return e.status == 409 and e.body.get('conflict') is True


def _release_leaving(log=print):
    """Tell each removed server that could not be told at the time. Until it answers it keeps serving the accounts
    it got from here, unbilled; when it answers, their last traffic is billed like any sync."""
    with _lock:
        s = db.settings()
        now = time.monotonic()
        todo = [dict(x) for x in s['servers_leaving'] if now >= _leave_next.get(x['id'], 0)]
        if not todo:
            return
        gen, body = _generation[0], _release_body(s)
    alerts = []
    for rec in todo:
        _leave_next[rec['id']] = time.monotonic() + LEAVE_RETRY
        ans, got_pin, err = None, '', None
        try:
            ans, got_pin = _request(rec, dict(body, settled_ack=list(rec.get('settled') or [])), timeout=8)
        except SyncError as e:
            err = e
        with _lock:
            if _generation[0] != gen:
                return
            cur = db.settings()['servers_leaving']
            target = next((x for x in cur if x['id'] == rec['id'] and x.get('key') == rec.get('key')), None)
            if target is None:
                continue                    # "do not wait" was pressed meanwhile
            rest = [x for x in cur if x is not target]
            if err is None:
                try:
                    with db.transaction():
                        _apply_sync_answer(target, ans, got_pin, log, sent=())
                        if ans['idmap']:
                            # #302: it still keeps some (switched off) until it has room for their last counts
                            target['error'] = 'still releasing %d accounts' % len(ans['idmap'])
                            db.set_settings(servers_leaving=cur)
                        else:
                            db.set_settings(servers_leaving=rest)
                    if ans['idmap']:
                        _leave_next[rec['id']] = 0
                        continue
                    _leave_next.pop(rec['id'], None)
                    log('removed server %s was told: the accounts it got from here are deleted there' % rec['name'])
                    continue
                except (SyncError, OverflowError) as e:
                    err = e
            if _freed_there(err):
                db.set_settings(servers_leaving=rest)
                _leave_next.pop(rec['id'], None)
                log('removed server %s is already free (%s)' % (rec['name'], err))
            elif time.time() - (target.get('removed_at') or 0) > LEAVE_DAYS * 86400:
                db.set_settings(servers_leaving=rest)
                _leave_next.pop(rec['id'], None)
                log('removed server %s never answered in %d days; no longer trying' % (rec['name'], LEAVE_DAYS))
                alerts.append((notify.say(
                    'Server %s was removed %d days ago and never answered: the accounts it got from here may still '
                    'work there. On its own panel click "New join code".' % (rec['name'], LEAVE_DAYS),
                    '子服务器 %s 已移除 %d 天，一直无法连接，没能通知它删除账号：从这里同步过去的账号在那边可能仍然可用。'
                    '请到那台服务器面板的「多服务器」页点击「更换加入码」。' % (rec['name'], LEAVE_DAYS)),
                               'leave-' + rec['id']))
            else:
                target['error'] = str(err)[:200]
                db.set_settings(servers_leaving=cur)
    _alert(alerts)


def _sync_all(log):
    with _lock:
        s = db.settings()
        servers = [dict(x) for x in s['servers']]
        if not servers:
            return
        before = json.dumps([(x.get('info'), x.get('idmap')) for x in servers], sort_keys=True)
        gen = _generation[0]
        users = db.users()
        payload = {'master': s['node_name'] or 'main', 'master_id': s['install_id']}
    # Perform network I/O outside _lock so panel edits/restores never block on slow nodes. The servers are asked
    # at the same time: one that does not answer used to hold every server after it for up to 15 s each.
    # Answers are still applied one by one below, in the order of the server list.
    keys = {x['id']: x.get('key') for x in servers}
    asks = [(srv, _pushed(srv, users)) for srv in servers]

    def ask(job):
        srv, pushed = job
        try:
            ans, got_pin = _request(srv, dict(payload, users=pushed, settled_ack=list(srv.get('settled') or []),
                                              **_upgrade_ask(srv)))
            _validate_sync_answer(ans)
            return srv['id'], srv.get('url'), ans, got_pin, None, [x['id'] for x in pushed]
        except SyncError as e:
            return srv['id'], srv.get('url'), None, '', e, ()

    if len(asks) == 1:
        results = [ask(asks[0])]
    else:
        with concurrent.futures.ThreadPoolExecutor(min(SYNC_PARALLEL, len(asks)),
                                                   thread_name_prefix='server-sync') as pool:
            results = list(pool.map(ask, asks))
    # Persist traffic + updated server state atomically per-server so a crash never double-counts
    # and concurrent removals/restores are never clobbered.
    alerts = []
    for sid, surl, ans, got_pin, err, sent in results:
        with _lock:
            if _generation[0] != gen:
                log('server sync answers dropped: the data was restored meanwhile')
                alerts = []
                break
            cur_servers = db.settings()['servers']
            # same server, same credentials: a re-added server (new key) must not take the old one's answer
            target = next((x for x in cur_servers if x['id'] == sid and x.get('url') == surl
                           and x.get('key') == keys.get(sid)), None)
            if target is None:
                continue
            try:
                with db.transaction():
                    if err is not None:
                        alert = _record_sync_error(target, err)
                        if alert:
                            alerts.append(alert)
                    else:
                        _apply_sync_answer(target, ans, got_pin, log, sent)
                    db.set_settings(servers=cur_servers)
            except (SyncError, OverflowError) as e:
                # The failed transaction rolled back all traffic writes.
                # Mark this node failed and keep processing the next node.
                with db.transaction():
                    alert = _record_sync_error(target, e)
                    if alert:
                        alerts.append(alert)
                    db.set_settings(servers=cur_servers)
    _alert(alerts)
    final_servers = db.settings()['servers']
    if json.dumps([(x.get('info'), x.get('idmap')) for x in final_servers], sort_keys=True) != before:
        log('servers synced: %s' % ', '.join('%s %s' % (x['name'], 'ok' if not x.get('error') else 'FAILED')
                                            for x in final_servers))


def unique_name(name, s, skip=None):
    """Two servers in one city would both be "悉尼"; apps refuse duplicate entry names, so the next is "悉尼 2"."""
    taken = {s.get('node_name') or 'vps2vpn'} | {x['name'] for x in s['servers'] if x['id'] != skip}
    name = _clean_label(name) or 'server'
    out, i = name, 2
    while out in taken:
        out = '%s %d' % (name[:21], i)
        i += 1
    return out


SYNC_ANSWER_MAX = 8 << 20
_NAT64 = ipaddress.ip_network('64:ff9b::/96')
_NONPUBLIC_V6 = tuple(ipaddress.ip_network(prefix) for prefix in (
    '64:ff9b:1::/48', '100::/64', '100:0:0:1::/64', '3fff::/20', '5f00::/16',
))  # IANA non-global allocations are not all known to older supported Python versions.


def _public_ip(ip):
    """Globally routable, and not a private IPv4 address carried in IPv6 (mapped, NAT64, 6to4, Teredo), which
    `is_global` alone lets through for NAT64 and 6to4."""
    if not ip.is_global or ip.is_multicast:
        return False
    if ip.version == 6:
        if any(ip in network for network in _NONPUBLIC_V6):
            return False
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is None and ip in _NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None and not _public_ip(inner):
            return False
    return True


def _check_server_host(hostname):
    """Block loopback/private/link-local addresses in live mode to prevent SSRF via join codes."""
    if not paths.LIVE:
        return
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None
    if ip is not None:
        if not _public_ip(ip):
            raise ValueError('server address must be a public IP or domain')
        return
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except OSError as e:
        raise ValueError('cannot resolve server address: %s' % e)
    if not infos:
        raise ValueError('cannot resolve server address')
    for info in infos:
        if not _public_ip(ipaddress.ip_address(info[4][0].split('%', 1)[0])):
            raise ValueError('server address must be a public IP or domain')


def parse_via(text):
    """'127.0.0.1:42001' or '[::1]:42001' -> ('127.0.0.1', 42001). Only this machine's own loopback: an SSH
    forward (ssh -L 127.0.0.1:42001:127.0.0.1:<panel port> node) that reaches a joined server's panel without
    opening its panel port in a cloud firewall. Only the command line sets it (root on this server)."""
    m = re.fullmatch(r'\[?([0-9a-fA-F:.]+?)\]?:(\d{1,5})', (text or '').strip())
    if not m:
        raise ValueError('--via must look like 127.0.0.1:42001')
    try:
        ip = ipaddress.ip_address(m.group(1))
    except ValueError:
        raise ValueError('--via must be an IP address and port, like 127.0.0.1:42001')
    port = int(m.group(2))
    if not ip.is_loopback or not 1 <= port <= 65535:
        raise ValueError('--via must be a port on this machine (127.0.0.1 or ::1), like 127.0.0.1:42001')
    return str(ip), port


def via_of(server):
    """The loopback forward a server is reached through ('' when none): its own `via`, else the older form, a
    `tunnels` entry {"<its address>:<port>": <local port>} in legacycompat's file (from a panel moved over)."""
    if server.get('via'):
        return server['via']
    from . import legacycompat
    url = urllib.parse.urlsplit(server.get('url') or '')
    try:
        local = legacycompat.tunnel(url.hostname or '', url.port or 443)
    except ValueError:
        return ''
    return '127.0.0.1:%d' % local if local else ''


def _via_target(server):
    """[(ip, port)] of the server's loopback forward, or None when it is reached at its own address."""
    via = via_of(server)
    if not via:
        return None
    server = dict(server, via=via)
    try:
        return [parse_via(server['via'])]
    except ValueError as e:
        raise SyncError('invalid forward address: %s' % e)


def add_server(code, name='', via=''):
    j = parse_join_code(code)
    if via:
        parse_via(via)            # the join code's address stays its identity; connections go to the forward
    else:
        _check_server_host(urllib.parse.urlsplit(j['url']).hostname)
    # one sync round at a time (#290): a waiting release of the same server must not bill from the old
    # baselines it hands over here as well
    with _round_lock:
        with _lock:
            s = db.settings()
            gen = _generation[0]
        if any(x['url'] == j['url'] for x in s['servers']):
            raise ValueError('that server is already added')
        same = next((x for x in s['servers'] if x.get('key') == j['key']), None)
        if same is not None:
            return _move_server(same, j, gen)
        server = {'id': secrets.token_hex(4), 'name': unique_name(name or j['name'], s), 'url': j['url'], 'key': j['key'],
                  'pin': j['pin'], 'enabled': True, 'info': {}, 'idmap': {}, 'seen': {}, 'added_at': int(time.time())}
        if via:
            server['via'] = via.strip()
        # #290: added again while it still waits to be told it was removed: it still has the accounts it got from
        # here, so their counts go on from the old baselines (and rate) instead of starting again unbilled.
        # (by its node key too: removed after its address changed, then added with its new join code)
        old = next((x for x in s['servers_leaving'] if x['url'] == j['url'] or x.get('key') == j['key']), None)
        if old:
            server.update({k: old[k] for k in ('idmap', 'seen', 'settled', 'billed', 'rate') if k in old})
        if not sync_one(server, s):
            raise ValueError('cannot reach that server: %s' % server['error'])
        with _lock:
            if _generation[0] != gen:
                raise ValueError('data was restored while adding the server; please try again')
            s2 = db.settings()
            if any(x['url'] == j['url'] for x in s2['servers']):
                raise ValueError('that server is already added')
            server['name'] = unique_name(name or j['name'], s2)
            db.set_settings(servers=s2['servers'] + [server],
                            servers_leaving=[x for x in s2['servers_leaving']
                                             if x['url'] != j['url'] and x.get('key') != j['key']])
        return server


def _move_server(same, j, gen, log=print):
    """The join code of a server already added, at a new address (no domain, and its provider gave it a new IP;
    or a new domain): the same server, since only it has that node key. Its address and certificate are
    updated in place; its accounts, their counts and baselines stay, so nothing it carried goes unbilled and
    it is not listed twice. Caller holds _round_lock."""
    moved = dict(same, url=j['url'], pin=j['pin'])
    with _lock:
        s = db.settings()
        payload = {'master': s['node_name'] or 'main', 'master_id': s['install_id'], 'users': _pushed(moved),
                   'settled_ack': list(moved.get('settled') or [])}
        sent = [x['id'] for x in payload['users']]
    try:
        ans, got_pin = _request(moved, payload)
    except (SyncError, OverflowError) as e:
        raise ValueError('cannot reach that server: %s' % e)
    with _lock:
        if _generation[0] != gen:
            raise ValueError('data was restored while adding the server; please try again')
        cur = db.settings()['servers']
        target = next((x for x in cur if x['id'] == same['id'] and x.get('key') == same.get('key')), None)
        if target is None:
            raise ValueError('that server was removed meanwhile; please try again')
        target.update(url=j['url'], pin=j['pin'])
        with db.transaction():          # its counts and its new address in one commit
            _apply_sync_answer(target, ans, got_pin, log, sent)
            db.set_settings(servers=cur)
    log('server %s: address updated to %s' % (target['name'], urllib.parse.urlsplit(j['url']).hostname))
    return target


def remove_server(sid, log=print):
    """Take a joined server out. It is told first, like a sync with no accounts and a release mark: the accounts
    this server sent it stop working there at once, it no longer counts as managed, and their last traffic is
    billed here. Returns True when that worked. A server that cannot be reached right now (restarting, a network
    blip) leaves subscriptions at once but is kept on a waiting list: every sync round tells it again, for up to
    LEAVE_DAYS, and the panel shows it until then."""
    released, why, ans, got_pin = False, '', None, ''
    with _round_lock:              # no sync round may send the accounts back after the release
        with _lock:
            s = db.settings()
            srv = next((dict(x) for x in s['servers'] if x['id'] == sid), None)
            gen, body = _generation[0], _release_body(s)
        if srv:
            try:
                ans, got_pin = _request(srv, body, timeout=8)
            except (SyncError, OverflowError) as e:
                if _freed_there(e):
                    released = True
                else:
                    why = str(e)[:200]
                    log('server %s was not told it is removed (%s); trying again until it answers' % (srv['name'], e))
        with _lock:
            if _generation[0] != gen:
                log('server remove dropped: the data was restored meanwhile')
                return False
            if ans is not None:
                try:
                    # billing its last traffic and taking it out are one commit: a crash between them must
                    # neither bill it twice (a retried release) nor drop the bill (#194)
                    with db.transaction():
                        _apply_sync_answer(srv, ans, got_pin, log, sent=())
                        if not ans['idmap']:
                            db.set_settings(servers=[x for x in db.settings()['servers'] if x['id'] != sid])
                            db.forget_server(sid)
                            return True
                        # #302: it keeps some accounts (switched off) until its list of last counts has room;
                        # the release is repeated next round, with our ack, until none is left
                        _take_out(srv, sid, 'still releasing %d accounts' % len(ans['idmap']), retry=0)
                    return False
                except (SyncError, OverflowError) as e:
                    why = str(e)[:200]
                    log('server %s was not told it is removed (%s); trying again until it answers' % (srv['name'], e))
            _take_out(srv if not released else None, sid, why)
    return released


def _take_out(srv, sid, why, retry=LEAVE_RETRY):
    """Take server `sid` out of the list. With `srv` it waits in servers_leaving to be told again."""
    cur = db.settings()
    changes = {'servers': [x for x in cur['servers'] if x['id'] != sid]}
    if srv:
        keep = {k: srv[k] for k in ('id', 'name', 'url', 'via', 'key', 'pin', 'idmap', 'seen', 'settled', 'billed',
                                    'rate') if k in srv}
        keep.update(removed_at=int(time.time()), error=why)
        changes['servers_leaving'] = [x for x in cur['servers_leaving'] if x['id'] != sid] + [keep]
        _leave_next[sid] = time.monotonic() + retry
    with db.transaction():
        db.set_settings(**changes)
        db.forget_server(sid)


def forget_leaving(sid):
    """"Do not wait": stop telling a removed server. Its copies of the accounts keep working until its own panel
    gets a new join code."""
    with _lock:
        cur = db.settings()['servers_leaving']
        if not any(x['id'] == sid for x in cur):
            return False
        db.set_settings(servers_leaving=[x for x in cur if x['id'] != sid])
        _leave_next.pop(sid, None)
        return True


def leaving_view(s):
    now = time.time()
    return [{'id': x['id'], 'name': x['name'], 'host': urllib.parse.urlsplit(x['url']).hostname or '',
             'removed_at': x.get('removed_at', 0), 'error': x.get('error', ''),
             'days_left': max(0, LEAVE_DAYS - int((now - (x.get('removed_at') or now)) // 86400))}
            for x in s.get('servers_leaving') or []]


def update_server(sid, **kv):
    wake = False
    with _lock:
        servers = db.settings()['servers']
        for x in servers:
            if x['id'] == sid:
                if 'name' in kv:
                    x['name'] = unique_name(str(kv['name']), db.settings(), sid) if str(kv['name']).strip() else x['name']
                if 'via' in kv:
                    if kv['via']:
                        ip, port = parse_via(kv['via'])
                        x['via'] = ('[%s]:%d' if ':' in ip else '%s:%d') % (ip, port)
                    else:
                        x.pop('via', None)
                    wake = True
                if 'enabled' in kv:
                    wake = x.get('enabled', True) != bool(kv['enabled'])
                    x['enabled'] = bool(kv['enabled'])
                if 'rate' in kv:
                    if not db.valid_rate(kv['rate']):
                        raise ValueError('traffic rate must be 0-100')
                    # #285: what it carried since its last answer was used at the old rate. The new one counts
                    # from the next answer on (asked for right away), not for those bytes too.
                    x.pop('rate_next', None)
                    if x.get('seen') and float(kv['rate']) != server_rate(x):
                        x['rate_next'] = float(kv['rate'])
                        wake = True
                    else:
                        x['rate'] = float(kv['rate'])
        db.set_settings(servers=servers)
    if wake:
        sync_soon()             # #287: a pause switches its accounts off there: tell it now, not in a minute


def view(s):
    """Server list for the panel, without keys."""
    out = []
    for x in s['servers']:
        info = x.get('info') or {}
        out.append({'id': x['id'], 'name': x['name'], 'host': info.get('public_host') or urllib.parse.urlsplit(x['url']).hostname,
                    'enabled': x.get('enabled', True), 'last_ok': x.get('last_ok', 0), 'error': x.get('error', ''),
                    'version': x.get('version', ''), 'health': x.get('health') or {},
                    'upgrade': x.get('upgrade') or {}, 'via': via_of(x), 'upgrade_to': x.get('upgrade_to', '') if _upgrade_ask(x) else '',
                    'rate': float(x['rate_next']) if db.valid_rate(x.get('rate_next')) else server_rate(x),
                    'protocols': [p for p, k in (('reality', 'reality_enabled'), ('hy2', 'hy2_enabled'), ('tuic', 'tuic_enabled'))
                                  if info.get(k)], 'users': len(x.get('idmap') or {})})
    return out


def sync_soon():
    _wake.set()


def loop(stop, log=print):
    while not stop.is_set():
        _wake.wait(SYNC_EVERY)
        _wake.clear()
        if stop.is_set():
            return
        try:
            time.sleep(1)           # let a burst of edits settle
            from . import moving
            if moving.moved():
                continue            # moved to a new main server (moving.py): it syncs them now, not twice
            sync_all(log)
        except Exception as e:      # never let the loop die
            log('server sync error: %r' % e)
