"""SQLite storage: settings, users, sessions, daily traffic, invite codes, quota requests and events."""
import contextlib
import copy
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time

from . import paths, secure

_lock = threading.RLock()
_conn = None
_tx_depth = 0
_settings_epoch = 0
_settings_cache = None
_STR_LIST_KEYS = frozenset(('custom_direct', 'custom_proxy', 'custom_block'))

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    uuid TEXT NOT NULL,
    hy2_pass TEXT NOT NULL,
    sub_token TEXT NOT NULL UNIQUE,
    quota_gb REAL NOT NULL DEFAULT 0,
    expire_at INTEGER NOT NULL DEFAULT 0,
    reset_day INTEGER NOT NULL DEFAULT 0,
    used_up INTEGER NOT NULL DEFAULT 0,
    used_down INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    disabled_reason TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    last_seen INTEGER NOT NULL DEFAULT 0,
    last_reset TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS traffic (
    day TEXT NOT NULL, user_id INTEGER NOT NULL, up INTEGER NOT NULL DEFAULT 0, down INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, user_id));
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS admin_receipts (
    request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_admin_receipts_expires ON admin_receipts(expires);
CREATE TABLE IF NOT EXISTS alerts_sent (key TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS member_sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,                       -- 'admin' or 'member'
    inviter INTEGER NOT NULL DEFAULT 0,       -- member codes: the user whose quota is shared
    quota_gb REAL NOT NULL DEFAULT 0,         -- what each new account gets
    expire_days INTEGER NOT NULL DEFAULT 0,   -- admin codes: account lifetime (0 = never expires)
    reset_day INTEGER NOT NULL DEFAULT 0,
    max_uses INTEGER NOT NULL DEFAULT 1,
    uses INTEGER NOT NULL DEFAULT 0,
    used_by TEXT NOT NULL DEFAULT '',         -- comma-separated user ids
    valid_until INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'unused',    -- unused | used | revoked
    note TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, add_gb REAL NOT NULL, reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending', answer TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL,
    decided_at INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL, user_id INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '');
-- feedback from the vps2vpn app and the member page (feedback.py); not in backups, kept 30 days
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, created_at INTEGER NOT NULL,
    device_id TEXT NOT NULL DEFAULT '', client TEXT NOT NULL DEFAULT '{}', text TEXT NOT NULL DEFAULT '',
    diagnosis TEXT NOT NULL DEFAULT '{}', log TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open',
    answer TEXT NOT NULL DEFAULT '', answered_at INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 1);          -- 0: an answer the member has not read yet
CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id, id);
-- devices the vps2vpn app reports (devices.py); not in backups, forgotten after 90 days
CREATE TABLE IF NOT EXISTS devices (
    user_id INTEGER NOT NULL, device_id TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '', first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL, ip TEXT NOT NULL DEFAULT '', revoked INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, device_id));
CREATE INDEX IF NOT EXISTS idx_feedback_status ON feedback(status);
CREATE INDEX IF NOT EXISTS idx_traffic_user_day ON traffic(user_id, day);
CREATE INDEX IF NOT EXISTS idx_events_kind_id ON events(kind, id);
CREATE INDEX IF NOT EXISTS idx_invites_inviter_status ON invites(inviter, status, valid_until);
CREATE INDEX IF NOT EXISTS idx_requests_user_status ON requests(user_id, status);
CREATE INDEX IF NOT EXISTS idx_requests_status_id ON requests(status, id);
CREATE INDEX IF NOT EXISTS idx_member_sessions_expires ON member_sessions(expires);
CREATE INDEX IF NOT EXISTS idx_member_sessions_user ON member_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires);
CREATE INDEX IF NOT EXISTS idx_users_name_nocase ON users(name COLLATE NOCASE);
"""

# Columns added after the first release; created on start-up when missing.
MIGRATIONS = {
    'users': [('login_hash', "TEXT NOT NULL DEFAULT ''"),        # member-centre password (empty = link only)
              ('invited_by', 'INTEGER NOT NULL DEFAULT 0'),
              ('invite_deduct', 'REAL NOT NULL DEFAULT 0'),        # GB carved out of the inviter's quota
              ('remote_id', 'INTEGER NOT NULL DEFAULT 0'),         # set on a joined node: the main server's user id
              ('max_ips', 'INTEGER NOT NULL DEFAULT 0'),           # device limit (0 = none)
              ('paused_until', 'INTEGER NOT NULL DEFAULT 0'),      # end of a short pause for too many devices
              ('expire_after_days', 'INTEGER NOT NULL DEFAULT 0'),   # lifetime that starts on first use
              ('sub_fetched_at', 'INTEGER NOT NULL DEFAULT 0'),      # last time an app downloaded the subscription
              ('sub_ua', "TEXT NOT NULL DEFAULT ''"),                # ...and its User-Agent (sanitised, short)
              ('servers', "TEXT NOT NULL DEFAULT ''"),               # servers it may use: '' = all, else ids
              ('speed_mbps', 'REAL NOT NULL DEFAULT 0'),             # speed cap at all times (0 = none)
              ('throttle_mbps', 'REAL NOT NULL DEFAULT 0'),          # quota used up: slow down to this (0 = stop)
              ('throttled', 'INTEGER NOT NULL DEFAULT 0'),           # ...and it is slowed down right now
              ('extra_gb', 'REAL NOT NULL DEFAULT 0'),               # approved top-up for the current period only
              # 1: the member-centre password was set through the subscription link (anyone holding the link can do
              # that), so a new link asked for through the link ends it too (0.2.53)
              ('login_by_link', 'INTEGER NOT NULL DEFAULT 0'),
              ('prefs', "TEXT NOT NULL DEFAULT ''")],                # the member's own routing choices (prefs.py)
    'invites': [('servers', "TEXT NOT NULL DEFAULT ''"),           # what accounts made with the code get
                ('speed_mbps', 'REAL NOT NULL DEFAULT 0'),
                ('throttle_mbps', 'REAL NOT NULL DEFAULT 0')],
    'requests': [('asked_gb', 'REAL NOT NULL DEFAULT 0')],         # what the member asked for, when the admin
                                                                     # approved a different amount (0 = as asked)
    'feedback': [('request_id', "TEXT NOT NULL DEFAULT ''")],     # the app's id for one report: a retry is not a 2nd
}

MAIN_SERVER = 'main'        # this server in an account's server list; joined servers use their own ids
SERVER_ID_RE = re.compile(r'[0-9a-z]{1,16}')
MAX_MBPS = 100000


def server_list(u):
    """The servers an account may use, or None for all of them."""
    raw = (u.get('servers') if isinstance(u, dict) else u['servers']) or ''
    return None if not raw else [x for x in raw.split(',') if x]


def forget_server(sid):
    """A removed server leaves every account and invite code that named it. One that named only it keeps this
    server instead of an empty subscription (it is not widened to every server the owner did not pick)."""
    with transaction() as c:
        for table in ('users', 'invites'):
            for row in c.execute("SELECT id, servers FROM %s WHERE servers != ''" % table).fetchall():
                ids = [x for x in row[1].split(',') if x]
                if sid in ids:
                    left = [x for x in ids if x != sid] or [MAIN_SERVER]
                    c.execute('UPDATE %s SET servers=? WHERE id=?' % table, (','.join(left), row[0]))


def allowed_on(u, server_id):
    ids = server_list(u)
    return ids is None or server_id in ids


def clean_servers(value):
    """Panel/backup input -> stored text. '' or a list (all = every server); unknown-looking ids are refused."""
    if value in ('', None) or value == []:
        return ''
    if isinstance(value, str):
        value = value.split(',')
    if not isinstance(value, list) or len(value) > 200:
        raise ValueError('servers: expected a list of server ids')
    out = []
    for x in value:
        if not isinstance(x, str) or not SERVER_ID_RE.fullmatch(x):
            raise ValueError('servers: invalid server id')
        if x not in out:
            out.append(x)
    if not out:
        raise ValueError('servers: pick at least one server')
    return ','.join(out)


def valid_rate(v):
    """A traffic multiplier: 0 (free) up to 100 times."""
    return type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 100


def billed(n, rate):
    """Bytes as they count against quotas on a server with this multiplier."""
    return n if rate == 1 else max(0, min(int(n * rate + 0.5), (1 << 62)))


def limit_mbps(u):
    """The speed an account is held to right now (0 = none): its cap, or its slow-down speed while its
    quota is used up, whichever is lower."""
    caps = [float(u['speed_mbps'] or 0)]
    if u['throttled']:
        caps.append(float(u['throttle_mbps'] or 0))
    caps = [c for c in caps if c > 0]
    return min(caps) if caps else 0.0

# Everything the panel can be configured with, and the defaults a fresh install starts from.
DEFAULTS = {
    'setup_done': False,
    'language': 'zh',
    'admin_user': 'admin',
    'admin_hash': '',
    'admin_totp': '',           # base32 TOTP secret; empty = no second factor
    'admin_totp_step': 0,       # the last 30 s time-step a 2FA login used: that code (or an older one) never again
    'ip_limit_pause': True,     # over a user's device limit: pause 10 minutes (False = only warn)
    'panel_port': 0,            # chosen at install time
    'panel_path': '',           # secret URL prefix for the admin panel
    'public_host': '',          # IP or domain written into subscriptions
    'public_ipv6': '',
    'node_name': 'vps2vpn',
    'brand_seal': '',           # one character shown on the brand seal when there is no logo; '' = V
    'brand_logo': '',           # the owner's logo for the panel and member pages: a small PNG/JPEG/WebP/GIF data URL; '' = the V seal
    # VLESS + REALITY (TCP)
    'reality_enabled': True,
    'reality_port': 443,
    'reality_target': 'www.amd.com',
    'reality_private_key': '',
    'reality_public_key': '',
    'reality_short_id': '',
    # Hysteria 2 (UDP)
    'hy2_enabled': True,
    'hy2_port': 443,
    'hy2_hop': True,            # UDP port hopping: clients spread over a port range
    'hy2_hop_range': '20000-40000',
    'hy2_obfs': '',             # salamander password; empty = off (faster, looks like HTTP/3)
    'hy2_masquerade': 'https://www.bing.com',
    # TUIC v5 (UDP, served by sing-box): a second QUIC protocol to switch to when Hysteria is throttled
    'tuic_enabled': True,
    'tuic_port': 8443,
    # Certificates: 'auto' = Let's Encrypt (domain or IP), falls back to self-signed
    'cert_mode': 'auto',
    'domain': '',
    'acme_email': '',
    'acme_proxy': 'auto',       # how to reach Let's Encrypt: auto (direct, else a local WARP proxy), direct, http://h:p
    'cert_status': '',
    # Routing in client subscriptions
    'block_ads': True,
    'block_bt': True,           # stop BitTorrent through the server (abuse complaints)
    'ai_group': True,
    'block_quic': True,         # refuse QUIC (UDP 443) to proxied sites: apps use TCP, faster through a line (#426)
    'custom_direct': [],        # owner's own domain lists, ahead of every built-in rule
    'custom_proxy': [],
    'custom_block': [],
    # Server tuning
    'tune_network': True,
    'ipv6_nodes': False,        # also list IPv6 entries (when the server has public IPv6)
    'tcp_first': False,         # line order in subscriptions: Reality (TCP) before Hysteria 2 / TUIC (UDP)
    'sub_flags': True,          # a country flag in front of each server's name (off for servers set up before 0.2.57:
                                # cmd_init --from, import_all; Clash apps remember the picked node by its name)
    'sub_compact': False,       # several servers: "Proxy" lists the servers only, not every line of each as well
    'auto_all_rates': False,    # "Auto" may also fail over to servers costing more (after the cheaper ones)
    'time_zone': '',            # monthly resets follow this ("UTC+8", "Asia/Shanghai"); '' = the server's clock
    # Telegram alerts
    'tg_token': '',
    'tg_chat': '',
    'tg_verified': False,       # old bindings are untrusted until an admin completes a fresh /bind
    'tg_backup': True,          # send the daily backup to the Telegram chat as well
    'tg_bot': True,             # answer /status, /users, /backup ... from the owner's chat
    'stats_secret': '',
    'traffic_api_port': 10085,
    'hy2_stats_port': 10086,
    'tuic_api_port': 10087,
    'hy2_auth_port': 10088,     # loopback: Hysteria asks the panel who may log in (hy2auth)
    # Member centre: people log in with their own name and password, see usage, ask for more, invite friends
    'member_path': '',          # secret URL prefix of the member centre (separate from the admin panel)
    'member_enabled': True,
    'member_invites': True,     # members may share part of their quota through invite codes
    'member_requests': True,    # members may ask the admin for more quota
    'member_routing': True,     # members may change their own routing switches and lists (prefs.py, #468)
    'member_notice': '',        # short message from the admin shown at the top of every member page
    'sub_update_hours': 12,     # Profile-Update-Interval: how often apps refresh the subscription (1-168 h)
    'support_url': '',          # http(s):// or tg:// link apps show as "support" (Support-Url header); empty = none
    # Server-wide monthly traffic (many providers bill or cap it)
    'server_cap_gb': 0,         # 0 = no cap; alerts at 80% and 100%
    'server_reset_day': 1,
    'server_month': {},
    'vps_renew_at': '',         # 'YYYY-MM-DD' the VPS plan must be renewed (reminders 7, 3 and 1 days before)
    'vps_renew_note': '',       # where to renew, e.g. 'AWS Lightsail' (shown in the reminder)
    'line_reports': {},
    # vps2vpn app updates: set by hand, or found in /var/lib/vps2vpn/client (newest file wins when no version is set)
    'client_version': '',
    'client_url': '',
    'client_auto_update': True,  # fetch the newest signed client from GitHub into the client folder
    'client_traffic_rank': False,  # our app may show live traffic per app; sent to it as features.traffic_rank
    'client_node_status': False,   # tell our app which servers are in maintenance / congested (api/me "nodes")
    'client_feedback': False,      # members may send feedback from our app and the member page (feedback.py)
    'client_devices': False,       # our app reports its devices; members see them and may revoke one (devices.py)
    'node_status': {},             # this server's: {'state': 'maintenance', 'note': '...', 'until': ts} (nodestatus.py)
    'client_notes': '',         # {'hy2': {'<user id>': [time, host]}} lines the apps say they cannot reach         # {'period': 'YYYY-MM', 'rx': bytes, 'tx': bytes, 'last_rx':..., 'last_tx':...}
    # Watching
    'monitor_enabled': True,    # probe GitHub/YouTube/ChatGPT/Google/X from the server every 5 minutes
    'auto_upgrade': False,      # install new vps2vpn releases by itself, in the day's quietest hour (upgrade.py)
    'abuse_guard': True,        # flag (never ban) accounts that fan out to hundreds of targets and ports
    # Several servers, one subscription. On a node: the key the main server uses. On the main server: the node list.
    'node_key': '',
    'node_master': '',          # set on a node once a main server has synced with it (its name)
    'node_master_id': '',       # ...and its identity: a second, different main server is refused
    'install_id': '',           # random identity of this install (sent to nodes as the main server's id)
    'servers': [],              # main server: [{id, name, url, key, pin, info, idmap, last_ok, error, rate}]
    'servers_leaving': [],      # removed but not told yet: [{id, name, url, key, pin, idmap, seen, rate, removed_at, error}]
    'node_settlements': [],     # node: last counts of accounts that left, kept until the main server confirms
                                #   it billed them: [{id, master_id, rid, up, down, at}] (cluster.py)
    'traffic_rate': 1.0,        # this server's traffic counts this many times against quotas (joined: per server)
}

_DEFAULT_SNAPSHOT = json.dumps(DEFAULTS)


def connect():
    global _conn
    with _lock:
        if _conn is None:
            paths.ensure_dirs()
            _conn = sqlite3.connect(paths.DB, check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute('PRAGMA journal_mode=WAL')
            _conn.execute('PRAGMA busy_timeout=15000')
            _conn.execute('PRAGMA synchronous=NORMAL')
            _conn.execute('PRAGMA wal_autocheckpoint=1000')
            _conn.execute('PRAGMA journal_size_limit=16777216')
            _conn.execute('PRAGMA temp_store=MEMORY')
            # Keys and password hashes live here: owner-only, even inside the owner-only data directory.
            # (SQLite gives the -wal/-shm files the same mode as the database.)
            for f in (paths.DB, paths.DB + '-wal', paths.DB + '-shm'):
                try:
                    os.chmod(f, 0o600)
                except OSError:
                    pass
            _conn.executescript(SCHEMA)
            for table, cols in MIGRATIONS.items():
                have = {r[1] for r in _conn.execute('PRAGMA table_info(%s)' % table)}
                for name, decl in cols:
                    if name not in have:
                        _conn.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, name, decl))
            _hash_stored_sessions(_conn)
            _conn.execute('CREATE INDEX IF NOT EXISTS idx_users_invited_by ON users(invited_by)')
            _conn.execute('CREATE INDEX IF NOT EXISTS idx_users_remote_id ON users(remote_id)')
            _conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_request ON feedback(user_id, request_id) "
                          "WHERE request_id != ''")
        return _conn


def _invalidate_settings():
    global _settings_epoch, _settings_cache
    with _lock:
        _settings_epoch += 1
        _settings_cache = None


_IMMUTABLE = (str, int, float, bool, type(None))


def _clone_json(v):
    """Deep-clone JSON-shaped settings trees without copy.deepcopy's memo/dispatch overhead."""
    t = type(v)
    if t in _IMMUTABLE:
        return v
    if t is dict:
        return {k: (val if type(val) in _IMMUTABLE else _clone_json(val)) for k, val in v.items()}
    if t is list:
        return [item if type(item) in _IMMUTABLE else _clone_json(item) for item in v]
    return copy.deepcopy(v)


def _clone_settings(src):
    out = dict(src)
    for k, v in out.items():
        t = type(v)
        if t is list:
            out[k] = list(v) if k in _STR_LIST_KEYS else _clone_json(v)
        elif t is dict:
            out[k] = _clone_json(v)
    return out


def close():
    global _conn, _tx_depth
    with _lock:
        if _conn is not None:
            try:
                _conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                _conn.execute('PRAGMA optimize')
            except sqlite3.Error:
                pass
            _conn.close()
            _conn = None
            _tx_depth = 0
        _invalidate_settings()
    from . import clock              # another database may hold another time zone
    clock.forget()


@contextlib.contextmanager
def transaction():
    """Re-entrant SQLite write transaction using BEGIN IMMEDIATE (or SAVEPOINT when nested)."""
    global _tx_depth
    with _lock:
        c = connect()
        nested = _tx_depth > 0 or c.in_transaction
        if nested:
            sp = 'sp_%d' % _tx_depth
            c.execute('SAVEPOINT ' + sp)
        else:
            c.execute('BEGIN IMMEDIATE')
        _tx_depth += 1
        try:
            yield c
            if nested:
                c.execute('RELEASE SAVEPOINT ' + sp)
            elif c.in_transaction:
                c.execute('COMMIT')
        except BaseException:
            if nested:
                try:
                    if c.in_transaction:
                        c.execute('ROLLBACK TO SAVEPOINT ' + sp)
                        c.execute('RELEASE SAVEPOINT ' + sp)
                except sqlite3.Error:
                    pass
            elif c.in_transaction:
                c.execute('ROLLBACK')
            _invalidate_settings()
            raise
        finally:
            _tx_depth -= 1


def stored(key):
    """Whether this setting was ever saved (settings() fills in the default for one that was not)."""
    return bool(q('SELECT 1 FROM settings WHERE key=?', (key,)))


def q(sql, args=()):
    with _lock:
        return connect().execute(sql, args).fetchall()


def x(sql, args=()):
    with _lock:
        cur = connect().execute(sql, args)
        if 'settings' in sql.lower():
            _invalidate_settings()
        return cur.lastrowid


# --- alerts that must not repeat after a restart ------------------------------
ALERT_KEEP = 90 * 86400


def alert_sent_at(key):
    """Wall-clock time a long-window alert with this key was last delivered, or None."""
    rows = q('SELECT at FROM alerts_sent WHERE key=?', (key,))
    return rows[0]['at'] if rows else None


def forget_alerts(prefix):
    """Stored keys are '<bot>:<chat>:<key>'; forget every recipient's record of keys starting with prefix."""
    with transaction() as c:
        for row in c.execute('SELECT key FROM alerts_sent').fetchall():
            if row['key'].split(':', 2)[-1].startswith(prefix):
                c.execute('DELETE FROM alerts_sent WHERE key=?', (row['key'],))


def mark_alert_sent(key, at=None):
    at = int(at if at is not None else time.time())
    with transaction() as c:
        c.execute('INSERT INTO alerts_sent(key, at) VALUES(?, ?) '
                  'ON CONFLICT(key) DO UPDATE SET at=excluded.at', (key, at))
        c.execute('DELETE FROM alerts_sent WHERE at<?', (at - ALERT_KEEP,))


# --- settings -----------------------------------------------------------------
def settings():
    global _settings_cache
    with _lock:
        c = connect()
        ver = c.execute('PRAGMA data_version').fetchone()[0]
        key = (id(c), _settings_epoch, ver)
        if _settings_cache is not None and _settings_cache[0] == key:
            return _clone_settings(_settings_cache[1])
        out = json.loads(_DEFAULT_SNAPSHOT)
        for row in c.execute('SELECT key, value FROM settings'):
            out[row['key']] = json.loads(row['value'])
        _settings_cache = (key, _clone_settings(out))
        return out


def set_settings(**kv):
    with transaction() as c:
        for k, v in kv.items():
            if k not in DEFAULTS:
                raise KeyError(k)
            c.execute('INSERT INTO settings(key, value) VALUES(?, ?) '
                      'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, json.dumps(v)))
        _invalidate_settings()
    if 'time_zone' in kv:
        from . import clock          # the reset calendar re-reads it at most every 30 s otherwise
        clock.forget()


def revert_settings(written, before):
    """Undo a save: put `before` back for each key that still holds what `written` stored there. A key that
    someone else saved since keeps their value. Returns the keys put back."""
    with transaction():
        cur = settings()
        back = {k: before[k] for k in written
                if k in before and json.dumps(cur.get(k), sort_keys=True) == json.dumps(written[k], sort_keys=True)}
        if back:
            set_settings(**back)
    return back


def ensure_secrets():
    """Fill in keys a fresh install needs. Never overwrites existing ones."""
    s = settings()
    new = {}
    if not s['reality_private_key']:
        new['reality_private_key'], new['reality_public_key'] = secure.reality_keypair()
    if not s['reality_short_id']:
        new['reality_short_id'] = secure.short_id()
    if not s['stats_secret']:
        new['stats_secret'] = secure.token(18)
    if not s['panel_path']:
        new['panel_path'] = secure.token(9).replace('-', 'x').replace('_', 'y')
    if not s['member_path']:
        new['member_path'] = secure.token(6).replace('-', 'x').replace('_', 'y')
    if not s['node_key']:
        new['node_key'] = secure.token(24)
    if not s['install_id']:
        new['install_id'] = secure.token(12)
    if new:
        set_settings(**new)
    return settings()


# --- users --------------------------------------------------------------------
USER_FIELDS = ('name', 'quota_gb', 'expire_at', 'reset_day', 'enabled', 'note', 'max_ips', 'expire_after_days',
               'servers', 'speed_mbps', 'throttle_mbps')


def users():
    return [dict(r) for r in q('SELECT * FROM users ORDER BY id')]


def user_ids():
    """Set of all user ids (cheaper than users() when only membership is needed)."""
    return {r[0] for r in q('SELECT id FROM users')}


def usage_of(ids):
    """{user id: (used_up, used_down, last_seen)} for these ids only (the Overview's 5 s poll, #442)."""
    ids = sorted(int(i) for i in ids)
    out = {}
    for n in range(0, len(ids), 500):              # SQLite before 3.32 allows 999 parameters
        part = ids[n:n + 500]
        for r in q('SELECT id, used_up, used_down, last_seen FROM users WHERE id IN (%s)' % ','.join('?' * len(part)),
                   tuple(part)):
            out[r[0]] = (r[1], r[2], r[3])
    return out


def user_names():
    """{user id: name} for every user."""
    return {r[0]: r[1] for r in q('SELECT id, name FROM users')}


def user_names_for(ids):
    """{user id: name} for only the requested integer user ids."""
    wanted = set()
    for x in ids:
        try:
            if x:
                wanted.add(int(x))
        except (TypeError, ValueError):
            pass
    wanted = sorted(wanted)
    if not wanted:
        return {}
    out = {}
    # Chunk under SQLite's bind parameter limit when an account has a large list.
    for i in range(0, len(wanted), 500):
        chunk = wanted[i:i + 500]
        marks = ','.join('?' * len(chunk))
        for r in q('SELECT id, name FROM users WHERE id IN (%s)' % marks, chunk):
            out[r[0]] = r[1]
    return out


def users_invited_by(uid):
    """Accounts `uid` invited directly, by id."""
    return [dict(r) for r in q('SELECT * FROM users WHERE invited_by=? ORDER BY id', (uid,))]


def invite_tree(uid):
    """Every account below `uid` in the invite chain (children, their children, ...), by id.

    Enough to work out what `uid` shares with invitees without loading every user. UNION (not UNION ALL)
    stops on a damaged chain that loops back on itself."""
    return [dict(r) for r in q(
        'WITH RECURSIVE tree(id) AS (SELECT id FROM users WHERE invited_by=? '
        'UNION SELECT u.id FROM users u JOIN tree t ON u.invited_by=t.id) '
        'SELECT * FROM users WHERE id IN (SELECT id FROM tree) ORDER BY id', (uid,))]


def user(uid):
    rows = q('SELECT * FROM users WHERE id=?', (uid,))
    return dict(rows[0]) if rows else None


def user_by_token(token):
    rows = q('SELECT * FROM users WHERE sub_token=?', (token,))
    return dict(rows[0]) if rows else None


def add_user(name, quota_gb=0, expire_at=0, reset_day=0, note='', **extra):
    with transaction():
        uid = x('INSERT INTO users(name, uuid, hy2_pass, sub_token, quota_gb, expire_at, reset_day, note, created_at) '
                'VALUES(?,?,?,?,?,?,?,?,?)',
                (name, secure.new_uuid(), secure.token(18), secure.token(18), float(quota_gb), int(expire_at),
                 int(reset_day), note, int(time.time())))
        if extra:
            update_user(uid, **extra)
        return uid


def user_by_name(name):
    rows = q('SELECT * FROM users WHERE name=? COLLATE NOCASE', (name,))
    return dict(rows[0]) if rows else None


def local_day(now=None):
    """YYYY-MM-DD in the panel's time zone (the server's clock when none is set), matching the daily bucket keys
    written by add_traffic_many: "today" and the charts turn over at the owner's midnight, like every other date."""
    from . import clock
    return clock.strftime('%Y-%m-%d', time.time() if now is None else now)


def _traffic_window(days, today=None):
    """Inclusive calendar dates in the panel time zone, even across a daylight-saving change."""
    end = dt.date.fromisoformat(today or local_day())
    return (end - dt.timedelta(days=days - 1)).isoformat(), end.isoformat()


def user_traffic(uid, days=30, *, today=None):
    return [dict(r) for r in q('SELECT day, up, down FROM traffic WHERE user_id=? AND day BETWEEN ? AND ? '
                               'ORDER BY day', (uid, *_traffic_window(days, today)))]


def traffic_by_user(days=30):
    return {r['user_id']: (r['up'], r['down']) for r in
            q('SELECT user_id, SUM(up) up, SUM(down) down FROM traffic WHERE day BETWEEN ? AND ? '
               'GROUP BY user_id', _traffic_window(days))}


def update_user(uid, **kv):
    sets, args = [], []
    for k, v in kv.items():
        if k not in USER_FIELDS + ('disabled_reason', 'used_up', 'used_down', 'last_reset', 'last_seen', 'login_hash',
                                   'invited_by', 'invite_deduct', 'remote_id', 'uuid', 'hy2_pass', 'paused_until', 'extra_gb',
                                   'throttled', 'login_by_link', 'prefs'):
            raise KeyError(k)
        sets.append(k + '=?')
        args.append(v)
    if sets:
        x('UPDATE users SET %s WHERE id=?' % ','.join(sets), args + [uid])


def switch_user(uid, was_enabled, was_reason=None, **kv):
    """Turn an account on or off only while it is still as the caller read it (`enabled`, and `disabled_reason`
    unless None). The scheduler decides from a snapshot; an admin who switched the account off by hand meanwhile
    must not be overruled by it (#172). Returns True when the row was changed."""
    for k in kv:
        if k not in ('enabled', 'disabled_reason', 'paused_until'):
            raise KeyError(k)
    where, args = 'id=? AND enabled=?', [uid, int(bool(was_enabled))]
    if was_reason is not None:
        where += ' AND disabled_reason=?'
        args.append(was_reason)
    with _lock:
        cur = connect().execute('UPDATE users SET %s WHERE %s' % (','.join(k + '=?' for k in kv), where),
                                list(kv.values()) + args)
        return cur.rowcount == 1


def pause_for_devices(uid, until):
    """Pause an account over its device limit, but only while it is still on: the device check works
    from a reading that takes seconds, and an admin who turned the account off meanwhile must not have
    that replaced by a pause that ends by itself. Returns True when it was paused."""
    with _lock:
        cur = connect().execute("UPDATE users SET enabled=0, disabled_reason='devices', paused_until=? "
                                "WHERE id=? AND enabled=1", (int(until), uid))
        return cur.rowcount == 1


SUB_UA_MAX = 120
SUB_FETCH_QUIET = 300           # the same app fetching again within 5 minutes is not written down again
SUB_FETCH_SWITCH = 5            # another app: written at once, but no more often than this (two apps taking
                                # turns would otherwise write on every fetch)


def clean_ua(ua):
    """A User-Agent safe to store and show: printable ASCII only, at most SUB_UA_MAX characters."""
    return ''.join(c for c in str(ua or '') if 32 <= ord(c) < 127).strip()[:SUB_UA_MAX]


def record_sub_fetch(u, ua, now=None):
    """Note that `u` (a user row) downloaded its subscription. Returns True when a row was written."""
    now = int(now if now is not None else time.time())
    ua = clean_ua(ua)
    quiet = SUB_FETCH_QUIET if u.get('sub_ua', '') == ua else SUB_FETCH_SWITCH
    if 0 <= now - int(u.get('sub_fetched_at') or 0) < quiet:
        return False
    # `u` was read when the request began; another fetch may have written since. Check again against the row
    # in the same statement, so concurrent fetches with one old snapshot write once.
    with _lock:
        cur = connect().execute(
            "UPDATE users SET sub_fetched_at=:now, sub_ua=:ua WHERE id=:id AND NOT ("
            ":now - COALESCE(sub_fetched_at, 0) >= 0 AND :now - COALESCE(sub_fetched_at, 0) < "
            "CASE WHEN COALESCE(sub_ua, '') = :ua THEN :quiet ELSE :switch END)",
            {'now': now, 'ua': ua, 'id': u['id'], 'quiet': SUB_FETCH_QUIET, 'switch': SUB_FETCH_SWITCH})
        return cur.rowcount == 1


def rotate_user(uid, by_link=False):
    """Rotate account secrets and revoke all old member sessions atomically.

    `by_link`: the new link was asked for with the old link itself (the member's link page, the app's kick). Whoever
    else holds the old link could have set the member-centre password through it, so a password set that way ends
    too; otherwise they would sign in by name and read the new link. Returns True when it did.

    A stolen subscription token grants access to the link-based member area,
    including password setup and login. Rotating only the URL/proxy keys
    must not leave an already-issued member cookie usable for eight hours.
    """
    with transaction() as c:
        c.execute('UPDATE users SET uuid=?, hy2_pass=?, sub_token=? WHERE id=?',
                  (secure.new_uuid(), secure.token(18), secure.token(18), uid))
        c.execute('DELETE FROM member_sessions WHERE user_id=?', (uid,))
        cleared = by_link and c.execute(
            "UPDATE users SET login_hash='', login_by_link=0 WHERE id=? AND login_by_link=1 AND login_hash!=''",
            (uid,)).rowcount > 0
    return bool(cleared)


def delete_user(uid):
    with transaction() as c:
        row = c.execute('SELECT invited_by, invite_deduct FROM users WHERE id=?', (uid,)).fetchone()
        c.execute('DELETE FROM users WHERE id=?', (uid,))
        c.execute('DELETE FROM traffic WHERE user_id=?', (uid,))
        c.execute('DELETE FROM member_sessions WHERE user_id=?', (uid,))
        c.execute('DELETE FROM requests WHERE user_id=?', (uid,))
        c.execute('DELETE FROM feedback WHERE user_id=?', (uid,))
        c.execute('DELETE FROM devices WHERE user_id=?', (uid,))
        c.execute("UPDATE invites SET status='revoked' WHERE inviter=? AND status='unused'", (uid,))
        parent = row['invited_by'] if row else 0
        if parent and c.execute('SELECT 1 FROM users WHERE id=?', (parent,)).fetchone():
            rem = max(0.0, float(row['invite_deduct'] or 0))
            now = time.time()
            from . import members        # members imports db
            children = c.execute('SELECT id, invited_by, invite_deduct, expire_at, enabled, disabled_reason FROM users '
                                 'WHERE invited_by=? ORDER BY id', (uid,)).fetchall()
            shares = members.reparent_shares(uid, [dict(ch) for ch in children], rem, now)
            moved = []
            for cid, ded in shares.items():
                if ded > 0:
                    c.execute('UPDATE users SET invited_by=?, invite_deduct=? WHERE id=?', (parent, ded, cid))
                    moved.append(cid)
                else:
                    c.execute('UPDATE users SET invited_by=0, invite_deduct=0 WHERE id=?', (cid,))
            if moved:
                # now carved from `parent`: they share its lifetime and reset schedule (#308)
                inviter = user(parent)
                for cid in moved:
                    members.inherit_lifetime(cid, inviter)
        else:
            c.execute('UPDATE users SET invited_by=0, invite_deduct=0 WHERE invited_by=?', (uid,))
        rep_row = c.execute("SELECT value FROM settings WHERE key='line_reports'").fetchone()
        if rep_row:
            try:
                reps = json.loads(rep_row['value']) or {}
            except ValueError:
                reps = {}
            if isinstance(reps, dict):
                owner = str(uid)
                new_reps = {}
                changed = False
                for line, m in reps.items():
                    if not isinstance(m, dict):
                        continue
                    kept = {k: v for k, v in m.items() if k.split('@', 1)[0] != owner}
                    if len(kept) != len(m):
                        changed = True
                    if kept:
                        new_reps[line] = kept
                if changed:
                    c.execute("INSERT INTO settings(key, value) VALUES('line_reports', ?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(new_reps),))
                    _invalidate_settings()


MAX_SQLITE_INT = (1 << 63) - 1


def advance_period(u, now, cache=None):
    """Bring a local account and its in-transaction snapshot up to date. True if its counters were reset."""
    from . import clock
    if u['remote_id']:  # managed counters must stay cumulative for the main server
        return False
    action, period = clock.reset_action(u, now, _cache=cache)
    if not action:
        return False
    changes = {'last_reset': period}
    if action == 'reset':
        changes.update(used_up=0, used_down=0, extra_gb=0)
    update_user(u['id'], **changes)
    u.update(changes)
    return action == 'reset'


def add_traffic(uid, up, down, now=None):
    add_traffic_many([(uid, up, down)], now)


def add_traffic_many(deltas, now=None):
    """Bill non-negative byte deltas atomically without overflowing SQLite INTEGER."""
    deltas = list(deltas)
    if not deltas:
        return
    if any(type(up) is not int or type(down) is not int or
           not (0 <= up <= MAX_SQLITE_INT and 0 <= down <= MAX_SQLITE_INT)
           for _, up, down in deltas):
        raise ValueError('invalid traffic delta')
    with transaction() as c:
        ts = time.time() if now is None else now
        day = local_day(ts)
        # Collection can precede enforcement after midnight. Roll over before the first credit, using
        # the same instant as the daily history. Ignore users deleted while counters were being read.
        existing, cache = set(), {}
        ids = list(dict.fromkeys(d[0] for d in deltas))
        for n in range(0, len(ids), 500):  # stay under SQLite's bind parameter limit
            part = ids[n:n + 500]
            query = 'SELECT id, reset_day, last_reset, created_at, remote_id FROM users WHERE id IN (%s)'
            for row in c.execute(query % ','.join('?' * len(part)), part).fetchall():
                existing.add(row['id'])
                if row['reset_day']:
                    advance_period(dict(row), ts, cache)
        deltas = [d for d in deltas if d[0] in existing]
        if not deltas:
            return
        # SQLite promotes overflowing INTEGER addition to REAL. The bounded
        # UPDATE/UPSERT and row counts keep every batch exact and atomic.
        updated = c.executemany(
            'UPDATE users SET used_up=used_up+?, used_down=used_down+?, last_seen=? '
            "WHERE id=? AND typeof(used_up)='integer' AND used_up BETWEEN 0 AND ? "
            "AND typeof(used_down)='integer' AND used_down BETWEEN 0 AND ?",
            [(up, down, int(ts), uid, MAX_SQLITE_INT - up, MAX_SQLITE_INT - down)
             for uid, up, down in deltas])
        if updated.rowcount != len(deltas):
            raise OverflowError('account traffic exceeds SQLite INTEGER range')
        history = c.executemany(
            'INSERT INTO traffic(day, user_id, up, down) VALUES(?,?,?,?) '
            'ON CONFLICT(day, user_id) DO UPDATE SET up=up+excluded.up, down=down+excluded.down '
            "WHERE typeof(traffic.up)='integer' AND traffic.up BETWEEN 0 AND ? "
            "AND typeof(traffic.down)='integer' AND traffic.down BETWEEN 0 AND ?",
            [(day, uid, up, down, MAX_SQLITE_INT - up, MAX_SQLITE_INT - down)
             for uid, up, down in deltas])
        if history.rowcount != len(deltas):
            raise OverflowError('daily traffic exceeds SQLite INTEGER range')


def traffic_days(days=30, *, today=None):
    return [dict(r) for r in q('SELECT day, SUM(up) up, SUM(down) down FROM traffic WHERE day BETWEEN ? AND ? '
                                'GROUP BY day ORDER BY day', _traffic_window(days, today))]


TRAFFIC_KEEP_DAYS = 800     # daily traffic rows kept; the panel's charts ask for at most 400 days
MAINTAIN_BATCH = 2000       # traffic rows deleted per transaction


def maintain(now=None):
    """Daily housekeeping: daily traffic rows older than any chart shows go (one row per account and day
    otherwise grows for ever), then SQLite refreshes its query planner statistics, as its documentation advises
    for a connection that stays open for months. Returns the number of traffic rows removed."""
    since = local_day((time.time() if now is None else now) - TRAFFIC_KEEP_DAYS * 86400)
    gone = 0
    while True:         # in small batches: the panel's requests wait for the database lock meanwhile
        with transaction() as c:
            n = c.execute('DELETE FROM traffic WHERE rowid IN (SELECT rowid FROM traffic WHERE day<? LIMIT ?)',
                          (since, MAINTAIN_BATCH)).rowcount
        gone += n
        if n < MAINTAIN_BATCH:
            break
    with _lock:
        connect().execute('PRAGMA optimize')
    return gone

# --- sessions -----------------------------------------------------------------
# The database keeps only the SHA-256 of each sign-in cookie (admin and member): a copy of the database (a
# snapshot, a disk image, a file read through some other hole) holds no cookie anyone could sign in with.
def _session_key(tok):
    return hashlib.sha256(str(tok).encode('utf-8', 'surrogatepass')).hexdigest()


def _hash_stored_sessions(conn):
    """Sessions written before tokens were hashed (anything that is not 64 hex digits): stored hashed now, so
    the browsers holding them stay signed in. Safe to run again, and from two processes at once."""
    for table in ('sessions', 'member_sessions'):
        old = [r[0] for r in conn.execute('SELECT token FROM %s' % table)
               if not (len(r[0]) == 64 and all(ch in '0123456789abcdef' for ch in r[0]))]
        for tok in old:
            conn.execute('UPDATE OR IGNORE %s SET token=? WHERE token=?' % table, (_session_key(tok), tok))
            conn.execute('DELETE FROM %s WHERE token=?' % table, (tok,))


def new_session(ttl=7 * 86400):
    tok = secure.token(32)
    now = int(time.time())
    with transaction() as c:
        c.execute('DELETE FROM sessions WHERE expires<?', (now,))
        c.execute('INSERT INTO sessions(token, expires) VALUES(?,?)', (_session_key(tok), now + ttl))
    return tok


def session_ok(tok):
    return bool(tok) and bool(q('SELECT 1 FROM sessions WHERE token=? AND expires>?',
                                (_session_key(tok), int(time.time()))))


def end_session(tok):
    x('DELETE FROM sessions WHERE token=?', (_session_key(tok),))


def end_all_sessions():
    x('DELETE FROM sessions')


def new_member_session(uid, ttl=8 * 3600):
    tok = secure.token(32)
    now = int(time.time())
    with transaction() as c:
        c.execute('DELETE FROM member_sessions WHERE expires<?', (now,))
        c.execute('INSERT INTO member_sessions(token, user_id, expires) VALUES(?,?,?)',
                  (_session_key(tok), uid, now + ttl))
    return tok


def member_session(tok):
    if not tok:
        return None
    rows = q('SELECT user_id FROM member_sessions WHERE token=? AND expires>?', (_session_key(tok), int(time.time())))
    return rows[0]['user_id'] if rows else None


def end_member_session(tok, uid=None):
    if uid is not None:
        x('DELETE FROM member_sessions WHERE user_id=?', (uid,))
    else:
        x('DELETE FROM member_sessions WHERE token=?', (_session_key(tok),))


def end_other_member_sessions(uid, keep):
    x('DELETE FROM member_sessions WHERE user_id=? AND token<>?', (uid, _session_key(keep or '')))


def end_all_member_sessions():
    x('DELETE FROM member_sessions')


# --- invites, requests, events ---------------------------------------------------
INVITE_COLS = ('id', 'code', 'kind', 'inviter', 'quota_gb', 'expire_days', 'reset_day',
               'max_uses', 'uses', 'used_by', 'valid_until', 'status', 'note', 'created_at',
               'servers', 'speed_mbps', 'throttle_mbps')
REQUEST_COLS = ('id', 'user_id', 'add_gb', 'reason', 'status', 'answer', 'created_at', 'decided_at', 'asked_gb')


def invites(inviter=None, now=None, *, limit=100):
    if inviter is None:
        # Every code that still works, then the latest 500 of the rest: a live code older than 500 used or
        # expired ones must stay listed, or the admin can neither see nor revoke it.
        now = time.time() if now is None else now
        return [dict(r) for r in q(
            "SELECT * FROM invites WHERE status='unused' AND valid_until>? AND uses<max_uses "
            'UNION SELECT * FROM (SELECT * FROM invites ORDER BY id DESC LIMIT 500) ORDER BY id DESC', (now,))]
    return [dict(r) for r in q('SELECT * FROM invites WHERE inviter=? ORDER BY id DESC LIMIT ?', (inviter, limit))]


def member_live_invites(inviter, now=None):
    """All unused, unexpired invite codes created by `inviter` (without the display LIMIT)."""
    now = time.time() if now is None else now
    return [dict(r) for r in q(
        "SELECT * FROM invites WHERE inviter=? AND status='unused' AND valid_until>? AND uses<max_uses ORDER BY id DESC",
        (inviter, now))]


def invite(iid):
    rows = q('SELECT * FROM invites WHERE id=?', (iid,))
    return dict(rows[0]) if rows else None


def invite_by_code(code):
    rows = q('SELECT * FROM invites WHERE code=?', (code,))
    return dict(rows[0]) if rows else None


def add_invite(**kv):
    kv.setdefault('created_at', int(time.time()))
    cols = list(kv)
    bad = [c for c in cols if c not in INVITE_COLS]
    if bad:
        raise KeyError(bad[0])
    return x('INSERT INTO invites(%s) VALUES(%s)' % (','.join(cols), ','.join('?' * len(cols))), [kv[c] for c in cols])


def update_invite(iid, **kv):
    if kv:
        bad = [k for k in kv if k not in INVITE_COLS or k == 'id']
        if bad:
            raise KeyError(bad[0])
        x('UPDATE invites SET %s WHERE id=?' % ','.join(k + '=?' for k in kv), list(kv.values()) + [iid])


def requests(user_id=None, status=None):
    sql, args = 'SELECT * FROM requests WHERE 1=1', []
    if user_id is not None:
        sql += ' AND user_id=?'
        args.append(user_id)
    if status:
        sql += ' AND status=?'
        args.append(status)
    return [dict(r) for r in q(sql + ' ORDER BY id DESC LIMIT 200', args)]


def request_queue():
    """The admin's list: every pending request, then the latest 200 of the rest. A pending one older than 200
    answered ones must stay listed, or it can never be approved from the panel."""
    return [dict(r) for r in q(
        "SELECT * FROM requests WHERE status='pending' "
        'UNION SELECT * FROM (SELECT * FROM requests ORDER BY id DESC LIMIT 200) ORDER BY id DESC')]


def pending_requests():
    return q("SELECT COUNT(*) FROM requests WHERE status='pending'")[0][0]


def request_by_id(rid):
    rows = q('SELECT * FROM requests WHERE id=?', (rid,))
    return dict(rows[0]) if rows else None


def add_request(user_id, add_gb, reason):
    return x('INSERT INTO requests(user_id, add_gb, reason, created_at) VALUES(?,?,?,?)',
             (user_id, float(add_gb), reason, int(time.time())))


def decide_request(rid, status, answer='', add_gb=None, *, now=None):
    # An approval for a different amount keeps what was asked in asked_gb, so the member can see why it differs.
    decided_at = int(time.time() if now is None else now)
    x('UPDATE requests SET status=?, answer=?, decided_at=?%s WHERE id=?'
      % (', asked_gb=CASE WHEN add_gb<>? THEN add_gb ELSE 0 END, add_gb=?' if add_gb is not None else ''),
      [status, answer, decided_at] + ([float(add_gb), float(add_gb)] if add_gb is not None else []) + [rid])


def add_event(kind, user_id=0, detail=''):
    with transaction() as c:
        c.execute('INSERT INTO events(at, kind, user_id, detail) VALUES(?,?,?,?)',
                  (int(time.time()), kind, user_id, detail[:500]))
        c.execute('DELETE FROM events WHERE id <= (SELECT MAX(id) - 1000 FROM events)')


def end_other_sessions(keep):
    x('DELETE FROM sessions WHERE token<>?', (_session_key(keep or ''),))


def session_count():
    return q('SELECT COUNT(*) n FROM sessions WHERE expires>?', (int(time.time()),))[0]['n']


def events(kind=None, limit=100):
    if kind:
        return [dict(r) for r in q('SELECT * FROM events WHERE kind=? ORDER BY id DESC LIMIT ?', (kind, limit))]
    return [dict(r) for r in q('SELECT * FROM events ORDER BY id DESC LIMIT ?', (limit,))]


# --- backup -------------------------------------------------------------------
# Largest backup the panel restores (#305). The browser posts it as compact JSON, so that is what counts.
BACKUP_MAX = 64 << 20


def _json_size(data):
    return len(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode())


def export_all(limit=BACKUP_MAX):
    """Everything a restore needs. A backup must always be restorable (#305): if it would be larger than
    `limit`, finished history (used, revoked or expired invite codes, answered traffic requests) is left
    out; if the accounts alone are larger, it raises ValueError instead of writing a file restore refuses."""
    with transaction():
        data = {'format': 'vps2vpn-backup-1', 'settings': settings(), 'users': users(),
                'invites': [dict(r) for r in q('SELECT * FROM invites')],
                'requests': [dict(r) for r in q('SELECT * FROM requests')]}
    if limit and _json_size(data) > limit:
        now = int(time.time())
        data['invites'] = [i for i in data['invites'] if i['status'] == 'unused' and i['valid_until'] > now]
        data['requests'] = [r for r in data['requests'] if r['status'] == 'pending']
        if _json_size(data) > limit:
            raise ValueError('backup larger than %d MiB: too large to restore' % (limit >> 20))
    return data


IMPORT_DEFAULTS = {'enabled': 1, 'note': '', 'disabled_reason': '', 'last_reset': '', 'login_hash': '', 'sub_ua': '',
                   'servers': '', 'extra_gb': 0, 'prefs': ''}
_IMPORT_INT = ('expire_at', 'reset_day', 'used_up', 'used_down', 'enabled', 'last_seen', 'created_at', 'invited_by',
               'remote_id', 'max_ips', 'paused_until', 'expire_after_days', 'sub_fetched_at', 'throttled', 'login_by_link')
_IMPORT_FLAGS = ('enabled', 'throttled', 'login_by_link')       # 0/1 columns: a JSON true/false is taken as 1/0
_IMPORT_REAL = ('quota_gb', 'invite_deduct', 'speed_mbps', 'throttle_mbps', 'extra_gb')
_IMPORT_TEXT = ('name', 'uuid', 'hy2_pass', 'sub_token', 'disabled_reason', 'note', 'last_reset', 'login_hash',
                'sub_ua', 'servers', 'prefs')
_SQLITE_MAX = (1 << 63) - 1
PREFS_MAX = 32 << 10        # prefs.STORED_MAX: a member's routing choices (what they hold is checked when read)
# Account ids go into the low 24 bits of the speed-limit mark (shaper.mark). One larger restored id would also
# push every account created after it past that, since new ids follow the largest one.
USER_ID_MAX = 0xffffff


def _usable_password_hash(h):
    """A hash secure.check_password can verify a password against (an unusable one locks the owner out)."""
    parts = h.split('$') if isinstance(h, str) else []
    if len(parts) != 4 or parts[0] != 'pbkdf2_sha256' or not re.fullmatch(r'[1-9][0-9]{0,9}', parts[1]):
        return False
    if not 1 <= int(parts[1]) <= secure.MAX_PBKDF2_ROUNDS:
        return False
    try:
        salt, digest = secure.b64url_decode(parts[2]), secure.b64url_decode(parts[3])
    except ValueError:
        return False
    return len(salt) >= 8 and len(digest) == 32 and all(re.fullmatch(r'[A-Za-z0-9_-]+', x) for x in parts[2:])


def _check_import_sign_in(keep):
    """The admin must still be able to sign in after the restore (#109)."""
    user = keep.get('admin_user', DEFAULTS['admin_user'])
    if not isinstance(user, str) or not 1 <= len(user) <= 32 or re.search(r'[\x00-\x1f\x7f]', user):
        raise ValueError('invalid admin_user in backup')
    h = keep.get('admin_hash', DEFAULTS['admin_hash'])
    configured = keep.get('setup_done', DEFAULTS['setup_done'])
    if not isinstance(h, str) or ((h or configured) and not _usable_password_hash(h)):
        raise ValueError('invalid admin_hash in backup')
    totp = keep.get('admin_totp', DEFAULTS['admin_totp'])
    if not isinstance(totp, str) or (totp and not re.fullmatch(r'[A-Z2-7]{16,64}', totp)):
        raise ValueError('invalid admin_totp in backup')


def _check_import_request(r, i):
    """Rows the admin list formats and approval adds to a quota (#107)."""
    if not isinstance(r, dict):
        raise ValueError('request %d: not an object' % i)
    for k in ('id', 'user_id'):
        if k in r and (type(r[k]) is not int or not 0 < r[k] <= MAX_SQLITE_INT):
            raise ValueError('request %d: invalid %s' % (i, k))
    if type(r.get('user_id')) is not int:
        raise ValueError('request %d: invalid user_id' % i)
    gb = r.get('add_gb')
    if type(gb) not in (int, float) or not 0 <= gb <= 1e9 or not math.isfinite(gb):
        raise ValueError('request %d: invalid add_gb' % i)
    for k in ('created_at', 'decided_at'):
        if k in r and (type(r[k]) is not int or not 0 <= r[k] <= MAX_SQLITE_INT):
            raise ValueError('request %d: invalid %s' % (i, k))
    if 'asked_gb' in r and (type(r['asked_gb']) not in (int, float) or not math.isfinite(r['asked_gb'])
                            or not 0 <= r['asked_gb'] <= 1e9):
        raise ValueError('request %d: invalid asked_gb' % i)
    if type(r.get('created_at')) is not int:
        raise ValueError('request %d: invalid created_at' % i)
    for k in ('reason', 'status', 'answer'):
        if k in r and not isinstance(r[k], str):
            raise ValueError('request %d: invalid %s' % (i, k))


def _check_import_invite(inv, i, codes):
    """Invite rows as redemption and the quota maths read them: a text quota or a missing valid_until would make
    every later sign-up with any code fail, and a duplicate code aborts the restore half-way."""
    if not isinstance(inv, dict):
        raise ValueError('invite %d: not an object' % i)
    used_by = inv.get('used_by', '')
    if not isinstance(used_by, str) or not re.fullmatch(r'(?:[1-9][0-9]{0,18}(?:,[1-9][0-9]{0,18})*)?', used_by):
        raise ValueError('invite %d: invalid usage history' % i)
    code = inv.get('code')
    if not isinstance(code, str) or not 1 <= len(code) <= 128 or re.search(r'[\x00-\x20\x7f]', code) or code in codes:
        raise ValueError('invite %d: invalid code' % i)
    codes.add(code)
    if inv.get('kind') not in ('admin', 'member'):
        raise ValueError('invite %d: invalid kind' % i)
    if 'status' in inv and inv['status'] not in ('unused', 'used', 'revoked'):
        raise ValueError('invite %d: invalid status' % i)
    if type(inv.get('valid_until')) is not int:
        raise ValueError('invite %d: invalid valid_until' % i)
    for k in ('id', 'inviter', 'expire_days', 'reset_day', 'max_uses', 'uses', 'valid_until', 'created_at'):
        if k in inv and (type(inv[k]) is not int or not 0 <= inv[k] <= MAX_SQLITE_INT):
            raise ValueError('invite %d: invalid %s' % (i, k))
    if 'id' in inv and inv['id'] == 0:
        raise ValueError('invite %d: invalid id' % i)
    if not 0 <= inv.get('reset_day', 0) <= 31 or inv.get('max_uses', 1) < 1:
        raise ValueError('invite %d: invalid reset_day or max_uses' % i)
    gb = inv.get('quota_gb', 0)
    if type(gb) not in (int, float) or not 0 <= gb <= 1e9 or not math.isfinite(gb):
        raise ValueError('invite %d: invalid quota_gb' % i)
    if 'note' in inv and not isinstance(inv['note'], str):
        raise ValueError('invite %d: invalid note' % i)
    _check_import_limits(inv, 'invite %d' % i)


def _check_import_limits(row, what):
    """Server list and speed fields of an account or invite row."""
    try:
        if clean_servers(row.get('servers', '')) != (row.get('servers') or ''):
            raise ValueError('not in stored form')
    except ValueError:
        raise ValueError('%s: invalid servers' % what)
    for k in ('speed_mbps', 'throttle_mbps'):
        v = row.get(k, 0)
        if type(v) not in (int, float) or not 0 <= v <= MAX_MBPS or not math.isfinite(v):
            raise ValueError('%s: invalid %s' % (what, k))


def _check_import_servers(servers):
    """Joined servers as subscriptions read them: the same checks a sync makes before saving (#111)."""
    from . import cluster              # cluster imports db
    if not isinstance(servers, list):
        raise ValueError('backup servers must be a list')
    ids = set()
    for i, x in enumerate(servers, 1):
        if (not isinstance(x, dict) or not isinstance(x.get('id'), str) or not x['id'] or x['id'] in ids
                or not isinstance(x.get('name'), str) or not x['name'] or not isinstance(x.get('url'), str)
                or not x['url'].startswith('https://')):
            raise ValueError('server %d: invalid entry' % i)
        ids.add(x['id'])
        if 'enabled' in x and type(x['enabled']) is not bool:
            raise ValueError('server %d: invalid enabled' % i)
        if 'rate' in x and not valid_rate(x['rate']):
            raise ValueError('server %d: invalid traffic rate' % i)
        info, idmap = x.get('info') or {}, x.get('idmap') or {}
        try:
            cluster._validate_sync_answer({'ok': True, 'info': info, 'idmap': idmap, 'traffic': {}})
        except cluster.SyncError as e:
            raise ValueError('server %d: %s' % (i, e))


def _check_import_user(u, i):
    """A backup's user row, before anything is deleted. SQLite would store "abc" in an INTEGER column as text,
    and that account's subscription would then fail on every request."""
    if not isinstance(u, dict):
        raise ValueError('user %d in the backup is not a record' % i)
    for k in _IMPORT_TEXT:
        if k in u and not isinstance(u[k], str):
            raise ValueError('user %d: %s must be text' % (i, k))
    for k in ('name', 'uuid', 'hy2_pass', 'sub_token'):
        if not isinstance(u.get(k), str) or not u[k]:
            raise ValueError('user %d: %s is missing' % (i, k))
    for k in _IMPORT_INT:
        v = u.get(k, 0)
        if type(v) is bool and k in _IMPORT_FLAGS:
            v = int(v)                 # an on/off switch; any other number given as true/false is a damaged row (#324)
        if type(v) is not int or not 0 <= v <= _SQLITE_MAX:
            raise ValueError('user %d: %s must be a whole number' % (i, k))
    if 'id' in u and u['id'] is not None and (type(u['id']) is not int or not 0 < u['id'] <= USER_ID_MAX):
        raise ValueError('user %d: invalid id' % i)
    for k in _IMPORT_REAL:
        v = u.get(k, 0)
        if type(v) not in (int, float) or not 0 <= v <= 1e9 or not math.isfinite(v):
            raise ValueError('user %d: %s must be a number' % (i, k))
    if u.get('enabled', 1) not in (0, 1) or not 0 <= u.get('reset_day', 0) <= 31:
        raise ValueError('user %d: invalid enabled or reset day' % i)
    if u.get('throttled', 0) not in (0, 1):
        raise ValueError('user %d: invalid throttled' % i)
    if u.get('login_by_link', 0) not in (0, 1):
        raise ValueError('user %d: invalid login_by_link' % i)
    if len(u.get('prefs') or '') > PREFS_MAX:
        raise ValueError('user %d: prefs too long' % i)
    if u.get('login_hash') and not _usable_password_hash(u['login_hash']):
        raise ValueError('user %d: invalid login_hash' % i)    # its password would never match again (#332)
    _check_import_limits(u, 'user %d' % i)


_ASCII_LOWER = str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')


def _check_import_relations(users, invites, requests):
    """What the rows say about each other, after each row passed on its own and before anything is deleted: the
    states sign-up, sign-in, the invite tree and the request queue can produce, and nothing they cannot."""
    from . import members              # members imports db
    ids, names = set(), {}
    for i, u in enumerate(users, 1):
        if u.get('id') is not None:
            if u['id'] in ids:
                raise ValueError('user %d: id %d is used twice' % (i, u['id']))
            ids.add(u['id'])
        # Sign-in and the name check find an account by name COLLATE NOCASE (ASCII letters only): "demo" and "DEMO"
        # would be one name, and only the first account would answer to it (#322, #327).
        key = u['name'].translate(_ASCII_LOWER)
        if key in names:
            raise ValueError('user %d: name %r is already used by user %d' % (i, u['name'], names[key]))
        names[key] = i
    # The invite tree (#335): what an account hands out is charged to the account that invited it, so every
    # deduction needs a real inviter, and the tree must end at the top.
    parent = {}
    for i, u in enumerate(users, 1):
        by, ded = u.get('invited_by', 0), u.get('invite_deduct', 0)
        if by and by not in ids and u.get('id') is not None:
            # an inviter deleted by an older version that left the link behind: detach, as delete_user does now
            u['invited_by'], u['invite_deduct'] = 0, 0
            by, ded = 0, 0
        if not by:
            if ded > 0:
                raise ValueError('user %d: shares quota but has no inviter' % i)
            continue
        if by not in ids or by == u.get('id'):
            raise ValueError('user %d: invited_by names no other account in the backup' % i)
        if u.get('id') is not None:
            parent[u['id']] = by
    done = set()
    for start in parent:
        path, at = set(), start
        while at in parent and at not in done:
            if at in path:
                raise ValueError('account %d: the invite chain loops back on itself' % at)
            path.add(at)
            at = parent[at]
        done |= path
    # #325: a request of an account that is gone is dropped (older versions could leave them behind)
    if ids:                            # a backup from before ids were kept cannot say whose a request is
        requests[:] = [r for r in requests if r['user_id'] in ids]
    for i, r in enumerate(requests, 1):
        if r.get('status', 'pending') not in ('pending', 'approved', 'rejected'):
            raise ValueError('request %d: invalid status' % i)
    # A code that can still be used must be one sign-up can find and redeem, on the terms creating it allows
    # (#319, #328). Used and revoked codes are history only and keep the looser rules.
    now = time.time()
    for i, inv in enumerate(invites, 1):
        if inv.get('status', 'unused') != 'unused':
            continue
        if inv.get('valid_until', 0) <= now or inv.get('uses', 0) >= inv.get('max_uses', 1):
            continue                   # expired or used up: sign-up refuses it anyway, history only
        if members.normalize(inv['code']) != inv['code']:
            raise ValueError('invite %d: an unused code must be written as sign-up reads it' % i)
        uses, most = inv.get('uses', 0), inv.get('max_uses', 1)
        if inv['kind'] == 'member':
            gb_low, top = 0.1, members.MEMBER_MAX_USES
            if inv.get('inviter', 0) not in ids:
                raise ValueError('invite %d: inviter names no account in the backup' % i)
        else:
            gb_low, top = 0, members.ADMIN_MAX_USES
        if not gb_low <= inv.get('quota_gb', 0) <= 100000:
            raise ValueError('invite %d: invalid quota_gb for an unused %s code' % (i, inv['kind']))
        if most > top or uses >= most:
            raise ValueError('invite %d: invalid uses or max_uses for an unused code' % i)


def _is_ip(host):
    import ipaddress
    try:
        ipaddress.ip_address(str(host).strip('[]'))
        return True
    except ValueError:
        return False


def _settlement_ok(x):
    ints = [x.get(k) for k in ('rid', 'up', 'down', 'at')]
    return (isinstance(x.get('id'), str) and len(x['id']) == 32 and isinstance(x.get('master_id'), str)
            and all(type(v) is int and 0 <= v <= MAX_SQLITE_INT for v in ints) and x['rid'] > 0)


def import_all(data):
    if not isinstance(data, dict) or data.get('format') != 'vps2vpn-backup-1':
        raise ValueError('not a vps2vpn backup file')
    if not isinstance(data.get('settings'), dict) or not isinstance(data.get('users'), list):
        raise ValueError('not a vps2vpn backup file')
    keep = {k: v for k, v in data['settings'].items() if k in DEFAULTS}
    if 'sub_flags' not in data['settings']:
        keep['sub_flags'] = False       # a backup from before flags existed: its node names stay as they were
    # A node's unconfirmed last counts are kept (#304): the accounts they came from are gone, so nothing else
    # holds them. Each is tagged with the main server it served (only that one is sent it), and a main server
    # remembers the ids it billed for longer than a node keeps them, so one it already billed is not billed again.
    if 'node_settlements' in keep:
        items = keep['node_settlements']
        keep['node_settlements'] = [x for x in items if isinstance(x, dict) and _settlement_ok(x)] \
            if isinstance(items, list) else []
    # Route prefixes from a damaged/edited backup must not poison every future
    # HTTP request. The panel concatenates these values as strings on *all*
    # requests, and an empty or colliding admin path can lock out the owner.
    # Validate before deleting any existing rows so restore failures are atomic.
    for flag in ('setup_done', 'member_enabled'):
        if flag in keep and type(keep[flag]) is not bool:
            raise ValueError('invalid %s in backup' % flag)
    if 'traffic_rate' in keep and not valid_rate(keep['traffic_rate']):
        raise ValueError('invalid traffic_rate in backup')
    from . import clock
    if 'time_zone' in keep:
        keep['time_zone'] = clock.valid(keep['time_zone']) or ''   # a zone this system lacks: the server's clock
    clock.forget()
    for key in ('panel_path', 'member_path'):
        value = keep.get(key, DEFAULTS[key])
        if not isinstance(value, str) or (value and not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value)):
            raise ValueError('invalid %s in backup' % key)
    panel_path = keep.get('panel_path', DEFAULTS['panel_path'])
    member_path = keep.get('member_path', DEFAULTS['member_path'])
    if keep.get('setup_done', DEFAULTS['setup_done']) and not panel_path:
        raise ValueError('a configured backup needs a panel_path')
    if panel_path and panel_path == member_path:
        raise ValueError('panel_path and member_path must differ')
    for i, u in enumerate(data['users'], 1):
        _check_import_user(u, i)
    _check_import_sign_in(keep)
    if 'servers' in keep:
        _check_import_servers(keep['servers'])
    if 'servers_leaving' in keep:
        _check_import_servers(keep['servers_leaving'])
    if 'requests' in data and not isinstance(data['requests'], list):
        raise ValueError('backup requests must be a list')
    for i, r in enumerate(data.get('requests', []), 1):
        _check_import_request(r, i)
    if 'invites' in data and not isinstance(data['invites'], list):
        raise ValueError('backup invites must be a list')
    codes = set()
    for i, invite in enumerate(data.get('invites', []), 1):
        _check_import_invite(invite, i, codes)
    _check_import_relations(data['users'], data.get('invites', []), data.get('requests', []))
    # A backup can be old, copied from another install, or edited: it is never
    # evidence that this bot/chat was verified on the restored installation.
    keep['tg_verified'] = False
    # Restoring is how an owner moves to a new server. The panel must stay where the owner is looking at it:
    # the old server's secret path and port would leave this page on a 404 (and the new firewall closed),
    # and the old server's IP in every subscription. A domain moves with the backup (its DNS follows).
    here = settings()
    if here.get('panel_path'):
        keep['panel_path'] = here['panel_path']
        if keep.get('member_path') == here['panel_path']:
            keep['member_path'] = DEFAULTS['member_path'] if DEFAULTS['member_path'] != here['panel_path'] else ''
    if here.get('panel_port'):
        keep['panel_port'] = here['panel_port']
    if here.get('public_host') and not keep.get('domain') and _is_ip(keep.get('public_host', '')):
        keep['public_host'] = here['public_host']
    # This machine's own: its IPv6 address (the old one would put the old server in every "IPv6" entry) and its
    # network counter (counts of the old machine's interfaces, and its boot id, would be added to this one's).
    # On the same machine both are as current as the backup's, or more.
    keep['public_ipv6'] = here.get('public_ipv6', '')
    keep['server_month'] = here.get('server_month') or {}
    # The panel port stays this server's (above): a backup whose Reality port is that port would leave Xray
    # unable to start and every later settings save refused for the clash. Reality moves, as on a first install.
    if keep.get('panel_port') and keep.get('reality_port', DEFAULTS['reality_port']) == keep['panel_port']:
        keep['reality_port'] = next(p for p in (8443, 2053, 2083, 2087, 2096, 9443) if p != keep['panel_port'])
    # The 2FA codes this install already took stay used (a backup's value is old, or from another install).
    step = here.get('admin_totp_step')
    keep['admin_totp_step'] = step if type(step) is int and step > 0 else 0
    cols = ('id', 'name', 'uuid', 'hy2_pass', 'sub_token', 'quota_gb', 'expire_at', 'reset_day', 'used_up',
            'used_down', 'enabled', 'disabled_reason', 'note', 'last_seen', 'last_reset', 'created_at',
            'login_hash', 'invited_by', 'invite_deduct', 'remote_id', 'max_ips', 'paused_until', 'expire_after_days',
            'sub_fetched_at', 'sub_ua', 'servers', 'speed_mbps', 'throttle_mbps', 'throttled', 'extra_gb',
            'login_by_link', 'prefs')
    table_cols = {'invites': INVITE_COLS, 'requests': REQUEST_COLS}
    with transaction() as c:
        c.execute('DELETE FROM settings')
        c.execute('DELETE FROM traffic')
        c.execute('DELETE FROM events')
        c.execute('DELETE FROM member_sessions')
        c.execute('DELETE FROM sessions')       # panel sign-ins of the replaced data: sign in again
        c.execute('DELETE FROM admin_receipts')  # receipts refer to the previous account ids
        c.execute('DELETE FROM alerts_sent')    # keys name the old install's users/servers: stale after a restore
        c.execute('DELETE FROM invites')
        c.execute('DELETE FROM requests')
        c.execute('DELETE FROM feedback')       # never in a backup; account ids of the replaced data mean nothing now
        c.execute('DELETE FROM devices')
        c.execute('DELETE FROM users')
        for u in data['users']:
            vals = [u.get(k, IMPORT_DEFAULTS.get(k, 0)) for k in cols]
            vals = [int(v) if type(v) is bool else v for v in vals]     # the on/off columns store 0/1
            if 'id' not in u:
                vals[0] = None                     # backups from before ids were kept
            c.execute('INSERT INTO users(%s) VALUES(%s)' % (','.join(cols), ','.join('?' * len(cols))), vals)
        for table, allowed in table_cols.items():
            if table in data:
                for row in data[table]:
                    ks = [k for k in allowed if k in row]
                    if not ks:
                        continue
                    c.execute('INSERT INTO %s(%s) VALUES(%s)' % (table, ','.join(ks), ','.join('?' * len(ks))),
                              [row[k] for k in ks])
        for k, v in keep.items():
            c.execute('INSERT INTO settings(key, value) VALUES(?, ?) '
                      'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, json.dumps(v)))
        _invalidate_settings()
