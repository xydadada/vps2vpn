"""Background work inside the panel process: traffic accounting, limits, certificates, rule mirror,
service watchdog, IP-change follow-up, daily backups, server monthly traffic, site monitor, abuse guard,
multi-server sync and alerts."""
import datetime
import ipaddress
import json
import math
import os
import random
import re
import shutil
import threading
import time
import traceback

from . import abuse, aicheck, certs, clientsync, clock, cluster, cores, db, members, monitor, notify, paths, restarts, rules, shaper, system, upgrade, upgradeall, joining, moving

LOG = []          # recent events shown in the panel
_log_lock = threading.Lock()
_report_lock = threading.Lock()
_enforce_lock = threading.Lock()
_port_lock = threading.Lock()


def log(msg):
    line = time.strftime('%m-%d %H:%M:%S ') + str(msg)
    with _log_lock:
        LOG.append(line)
        del LOG[:-200]
    print(line, flush=True)


def recent_logs(n=60):
    with _log_lock:
        return list(LOG[-n:]) if n else []


def over_limit(u, now=None, quota=None):
    """quota: effective GB (after what the user shares with people they invited); defaults to quota_gb."""
    now = now or time.time()
    quota = u['quota_gb'] if quota is None else quota
    if u['expire_at'] and now >= u['expire_at']:
        return 'expired'
    if u['quota_gb'] and u['used_up'] + u['used_down'] >= quota * (1 << 30):
        return 'quota'
    return ''


_MONTH = re.compile(r'\d{4}-\d{2}')


def reset_action(u, now=None, _cache=None):
    """('reset' | 'mark' | '', period) for the account's monthly reset (in the owner's time zone; see clock).

    `period` is the month in which the current billing period began; `last_reset` holds it after a reset.
    - 'reset': a period has begun since the last reset, also one that began while the server was off
      (one catch-up reset, not one per missed month).
    - 'mark': an account created inside the current period has nothing to reset yet: it only records the
      period, so traffic it used since it was created is kept.
    """
    now = now or time.time()
    day = u['reset_day']
    if not day:
        if _cache is not None:
            month = _cache.get('month')
            if month is None:
                month = clock.month(now)
                _cache['month'] = month
            return '', month
        return '', clock.month(now)
    if _cache is not None and day in _cache:
        y, m, d, period = _cache[day]
    else:
        y, m, d = clock.period_start(day, now)
        period = '%04d-%02d' % (y, m)
        if _cache is not None:
            _cache[day] = (y, m, d, period)
    last = u['last_reset'] or ''
    if _MONTH.fullmatch(last):
        return ('reset' if last < period else ''), period
    if not last:
        if _cache is not None:
            mkey = ('mid', y, m, d)
            mid = _cache.get(mkey)
            if mid is None:
                mid = clock.midnight(y, m, d)
                _cache[mkey] = mid
        else:
            mid = clock.midnight(y, m, d)
        if (u.get('created_at') or 0) >= mid:
            return 'mark', period
    # never reset (a reset day set on an older account) or an unreadable value: on the reset day, as before
    if _cache is not None:
        month = _cache.get('month')
        if month is None:
            month = clock.month(now)
            _cache['month'] = month
    else:
        month = clock.month(now)
    return ('reset' if clock.reached(day, now) and last != month else ''), month


def monthly_reset(u, now=None):
    """(due, period): whether the account's usage is reset now, and the period it then belongs to."""
    action, period = reset_action(u, now)
    return action == 'reset', period


def quota_alert_key(u, quota, now):
    """One 80% warning per billing period and quota. The period follows the account's own reset day (an
    account without one has a single period), so a reset on the 15th re-arms it and the 1st of a month does
    not; raising the quota re-arms it too. A manual traffic reset forgets it (see forget_quota_alerts)."""
    period = period_of(now, u['reset_day']) if u['reset_day'] else 'total'
    return 'q80-%d-%s-%g' % (u['id'], period, quota)


def forget_quota_alerts(uid):
    """After a manual traffic reset the account may warn and pause again in the same period."""
    notify.forget('q80-%d-' % uid)
    notify.forget('off-%d-quota' % uid)
    notify.forget('slow-%d-' % uid)


def enforce(now=None):
    """Turn users off/on according to quota, expiry and reset day. Returns True if cores need new configs."""
    events = []
    pending_alerts = set()

    def defer(fn, *args, **kwargs):
        key = kwargs.get('key')
        if key is not None:
            if key in pending_alerts:
                return
            pending_alerts.add(key)
        events.append((fn, args, kwargs))

    with _enforce_lock:
        try:
            main_slow = cores.can_slow_here(db.settings())
        except Exception:
            main_slow = False
        # Probing may take seconds. Read account state only afterwards, and keep its decisions atomic.
        changed = _enforce_current(now, main_slow, defer)
    for fn, args, kwargs in events:
        try:
            fn(*args, **kwargs)
        except Exception:
            # Reporting failure must not hide committed changes from the core reconciliation caller.
            pass
    return changed


def _enforce_current(now, main_slow, defer):
    with db.transaction():
        changed = False
        users = db.users()
        by_id = {u['id']: u for u in users}
        invitees = members.invitee_index(users)       # once: per-user rebuilding was O(n^2)
        t_now = now or time.time()
        reset_cache = {}
        # Slowing down only means something where speed limits hold; elsewhere (a container without tc)
        # "slow down instead of stopping" would be "never stop". An account slows down where at least one server
        # it may use holds it to that speed; the others leave it out meanwhile (cores.active_users, push_users,
        # subscription.nodes). With none it stops as before.
        try:
            st = db.settings()
            main_slow = main_slow and bool(st['reality_enabled'] or st.get('tuic_enabled'))
            slow_servers = frozenset(x['id'] for x in st.get('servers') or []
                                     if x.get('enabled', True) and cluster.server_can_slow(x.get('info')))
        except Exception:
            main_slow, slow_servers = False, frozenset()

        def can_slow(u):
            if not main_slow and not slow_servers:
                return False
            ids = db.server_list(u)
            if ids is None:
                return True
            if main_slow and db.MAIN_SERVER in ids:
                return True
            return bool(slow_servers and any(sid in slow_servers for sid in ids))

        def switch(u, **kv):
            """Change on/off only if the row is still what `u` says (#172): an admin may have switched the account
            off meanwhile. Otherwise `u` is refreshed and nothing is done; the next pass decides again."""
            was_reason = None if u['enabled'] else u['disabled_reason']
            if db.switch_user(u['id'], u['enabled'], was_reason, **kv):
                u.update(kv)
                return True
            fresh = db.user(u['id'])
            if fresh:
                u.update(fresh)
            defer(log, '%s was changed meanwhile; left as it is now' % u['name'])
            return False
        # Usually one pass; quota shared down an invite tree may need one more per level (stops when nothing moves).
        for _pass in range(max(2, min(len(users), 32))):
            pass_changed = False
            for u in users:
                if u['remote_id']:
                    # an account of a main server: it decides about limits. Only expiry is applied here as well,
                    # so an expired account stops even while the main server is unreachable.
                    if u['enabled'] and u['expire_at'] and t_now >= u['expire_at'] and \
                            switch(u, enabled=0, disabled_reason='expired'):
                        defer(log, 'disabled %s (expired; main server account)' % u['name'])
                        pass_changed = True
                    continue
                if u['expire_after_days'] and not u['expire_at'] and (u['used_up'] + u['used_down'] > 0
                                                                      or u['last_seen']):
                    # "N days from first use": the clock starts with the first traffic. last_seen counts too:
                    # on a x0 server traffic is recorded as 0 bytes, but the visit still sets last_seen.
                    days = u['expire_after_days']
                    u['expire_at'] = int(t_now + days * 86400)
                    u['expire_after_days'] = 0
                    db.update_user(u['id'], expire_at=u['expire_at'], expire_after_days=0)
                    for cid in members.propagate_lifetime(u['id'], u['expire_at']):
                        if cid in by_id:
                            by_id[cid]['expire_at'] = u['expire_at']
                            by_id[cid]['expire_after_days'] = 0
                    defer(log, '%s used the account for the first time; expires in %d days' % (u['name'], days))
                device_due = not u['enabled'] and u['disabled_reason'] == 'devices' and t_now >= u['paused_until']
                action, month = reset_action(u, t_now, _cache=reset_cache)
                if action == 'reset':
                    db.update_user(u['id'], used_up=0, used_down=0, last_reset=month, extra_gb=0)
                    u.update(used_up=0, used_down=0, last_reset=month, extra_gb=0)
                    defer(log, 'monthly reset: %s' % u['name'])
                elif action == 'mark':
                    db.update_user(u['id'], last_reset=month)
                    u.update(last_reset=month)
                quota = members.effective_quota(u, now=t_now, index=invitees)
                reason = over_limit(u, t_now, quota)
                # Quota used up on an account that slows down instead of stopping: it keeps working, held to
                # its slow-down speed until the next reset or more quota.
                # only an account that runs, one stopped for its quota or one whose device pause is over: switched
                # off by hand or still paused for devices it stays so (and is not reported as slowed down)
                slow = int(reason == 'quota' and (u['throttle_mbps'] or 0) > 0 and can_slow(u)
                           and (u['enabled'] or u['disabled_reason'] == 'quota' or device_due))
                if slow:
                    reason = ''
                if slow != (u['throttled'] or 0):
                    db.update_user(u['id'], throttled=slow)
                    u.update(throttled=slow)
                    pass_changed = True
                    if slow:
                        defer(log, 'slowed %s down to %g Mbps (quota used up)' % (u['name'], u['throttle_mbps']))
                        defer(notify.send, '%s used up %g GB: slowed down to %g Mbps / %s 流量已用完，已降速到 %g Mbps' % (
                            u['name'], quota, u['throttle_mbps'], u['name'], u['throttle_mbps']),
                            # with the quota: a top-up that runs out again in the same period is told again
                            key='slow-%d-%s-%g' % (u['id'], u['last_reset'] or 'total', quota), every=40 * 86400)
                    elif not reason:
                        defer(log, 'full speed again: %s' % u['name'])
                if device_due:
                    if reason:
                        if switch(u, enabled=0, disabled_reason=reason, paused_until=0):
                            defer(log, 'device pause over: %s (now disabled: %s)' % (u['name'], reason))
                    elif switch(u, enabled=1, disabled_reason='', paused_until=0):
                        defer(log, 'device pause over: %s' % u['name'])
                        pass_changed = True
                    continue
                # not on a slowed-down account: it was just told its quota is used up, not that 80% is
                if u['quota_gb'] and u['enabled'] and not reason and not slow and \
                        u['used_up'] + u['used_down'] >= 0.8 * quota * (1 << 30):
                    defer(notify.send, '%s has used 80%% of %g GB / %s 已用掉 80%% 流量' % (u['name'], quota, u['name']),
                                key=quota_alert_key(u, quota, t_now), every=40 * 86400)
                if u['enabled'] and reason and switch(u, enabled=0, disabled_reason=reason):
                    defer(log, 'disabled %s (%s)' % (u['name'], reason))
                    defer(notify.send, '%s paused: %s / %s 已停用（%s）' % (u['name'], reason, u['name'],
                                                                 '流量用完' if reason == 'quota' else '已到期'),
                                key='off-%d-%s' % (u['id'], reason), every=86400)
                    pass_changed = True
                elif not u['enabled'] and u['disabled_reason'] in ('quota', 'expired') and not reason and \
                        switch(u, enabled=1, disabled_reason=''):
                    defer(log, 're-enabled %s' % u['name'])
                    pass_changed = True
                elif not u['enabled'] and u['disabled_reason'] in ('quota', 'expired') and reason and \
                        reason != u['disabled_reason'] and switch(u, enabled=0, disabled_reason=reason):
                    # Still paused, but for the other reason now: moved the end date of an account that is also out
                    # of quota, or a quota-paused one that expired and then had its monthly reset. The old reason
                    # would tell the member to ask for data (or the owner to move a date) that cannot help.
                    defer(log, '%s still paused, now: %s' % (u['name'], reason))
            if pass_changed:
                changed = True
            else:
                break
        return changed


COLLECT_EVERY = 20     # seconds between traffic readings (cores.apply also reads right before a restart)


def client_sync(s):
    """The newest signed client release from GitHub into the members' download folder."""
    try:
        clientsync.sync(s, log=log)
    except Exception as e:           # GitHub unreachable, disk full: try again at the next round
        log('client update from GitHub failed: %s' % e)


def collect():
    cores.save_traffic(db.settings())


def period_of(now, reset_day):
    """Billing period label (its first day, YYYY-MM-DD) for a reset on `reset_day` of each month."""
    return '%04d-%02d-%02d' % clock.period_start(reset_day, now)


def server_month(s, health=None, now=None):
    """Add the server's network traffic since the last look to this billing period. Returns the record."""
    now = now or time.time()
    h = health or system.health()
    if 'rx_total' not in h or h.get('net_ifaces') == {}:
        return s['server_month']
    rec = dict(s['server_month'] or {})
    period = period_of(now, max(1, min(31, int(s['server_reset_day'] or 1))))    # 31: the last day of each month
    if rec.get('period') != period:
        if rec.get('period'):
            log('server traffic %s: %.1f GB' % (rec['period'], (rec.get('rx', 0) + rec.get('tx', 0)) / (1 << 30)))
        rec = {'period': period, 'rx': 0, 'tx': 0, 'last_rx': rec.get('last_rx'), 'last_tx': rec.get('last_tx'),
               'last_if': rec.get('last_if'), 'last_boot': rec.get('last_boot')}
    boot = system.boot_id()
    # A new boot restarts every counter from zero, even when one has already grown past the old value.
    rebooted = bool(boot and rec.get('last_boot') and boot != rec['last_boot'])
    ifaces = h.get('net_ifaces')
    if isinstance(ifaces, dict):
        # Per interface: one that goes away (a VPN or container link) must not make the sum drop and look like
        # a reboot, which would count everything since boot a second time.
        last_if = rec.get('last_if') if isinstance(rec.get('last_if'), dict) else None
        if last_if is not None:
            for name, (rx, tx) in ifaces.items():
                prev = last_if.get(name)
                if not prev or rebooted:
                    rec['rx'] += rx                              # a new interface: what it carried so far
                    rec['tx'] += tx
                    continue
                for i, k in ((0, 'rx'), (1, 'tx')):
                    cur, last = (rx, tx)[i], prev[i]
                    rec[k] += cur - last if cur >= last else cur  # counters restart from zero after a reboot
        elif rec.get('last_rx') is not None and rec.get('last_tx') is not None:
            # first look since the per-interface record: continue from the old totals
            rec['rx'] += h['rx_total'] if rebooted else max(0, h['rx_total'] - rec['last_rx'])
            rec['tx'] += h['tx_total'] if rebooted else max(0, h['tx_total'] - rec['last_tx'])
        rec['last_if'] = {name: [int(rx), int(tx)] for name, (rx, tx) in ifaces.items()}
        rec['last_rx'], rec['last_tx'] = h['rx_total'], h['tx_total']
    else:
        for k in ('rx', 'tx'):
            cur, last = h[k + '_total'], rec.get('last_' + k)
            if last is not None:
                rec[k] += cur if rebooted or cur < last else cur - last   # counters restart after a reboot
            rec['last_' + k] = cur
    if boot:
        rec['last_boot'] = boot
    rec['at'] = int(now)
    db.set_settings(server_month=rec)
    cap = s['server_cap_gb'] * (1 << 30)
    if cap:
        used = rec['rx'] + rec['tx']
        for pct in (100, 80):
            if used >= cap * pct / 100:
                notify.send(notify.say('Server traffic this month: %d%% of %g GB' % (pct, s['server_cap_gb']),
                                       '服务器本月流量已用 %d%%（上限 %g GB）' % (pct, s['server_cap_gb'])), key='cap%d-%s' % (pct, period), every=40 * 86400)
                break
    return rec



# --- VPS renewal date --------------------------------------------------------------------------
def renew_days_left(s, now=None):
    """Whole days until the VPS plan must be renewed (negative once past), or None when no date is set."""
    if not s.get('vps_renew_at'):
        return None
    try:
        due = datetime.datetime.strptime(s['vps_renew_at'], '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None
    # Calendar days in the panel's time zone (Settings), like every other date the owner types in: on a server
    # running on UTC, "today" otherwise turned over at 08:00 in China and the reminder came a day late or early.
    today = clock.local(now or time.time())
    return (due - datetime.date(today.tm_year, today.tm_mon, today.tm_mday)).days


def renew_reminder(s, now=None):
    """Telegram reminder 7, 3 and 1 days before the renewal date, and on the day."""
    left = renew_days_left(s, now)
    if left is None or left > 7 or left < 0:
        return None
    step = 0 if left == 0 else 1 if left <= 1 else 3 if left <= 3 else 7
    where = (' (%s)' % s['vps_renew_note']) if s.get('vps_renew_note') else ''
    notify.send(notify.say('VPS renewal due %s, on %s%s. An unpaid VPS is usually deleted.' % (
        'today' if left == 0 else 'in 1 day' if left == 1 else 'in %d days' % left, s['vps_renew_at'], where),
        '服务器%s到期（%s）%s，请及时续费，过期的 VPS 通常会被删除。' % (
        '今天' if left == 0 else ' %d 天后' % left, s['vps_renew_at'], where)),
        key='renew%d-%s' % (step, s['vps_renew_at']), every=40 * 86400)
    return step


# --- accounts about to expire ---------------------------------------------------------------------
ACCOUNT_REMIND_DAYS = (3, 1)        # Telegram heads-up to the owner this many days before an account ends


def _days_until(ts, now):
    """Whole calendar days from today to the day of `ts` (panel time zone): 0 = today, 1 = tomorrow."""
    a, b = clock.local(now), clock.local(ts)
    return (datetime.date(b.tm_year, b.tm_mon, b.tm_mday) -
            datetime.date(a.tm_year, a.tm_mon, a.tm_mday)).days


def expiry_reminders(now=None):
    """Tell the owner (Telegram) about working accounts that end within 3 days, and again the day before.

    Accounts of a main server are left to it, paused ones were already reported, and "N days from first
    use" accounts have no date yet. The key names the expiry date, so an account that is extended and
    later runs out again is reminded again. Accounts carved from another one's quota end with it: they are
    named in its reminder instead of one message each. Returns [(user name, step)] for the reminders due."""
    now = now or time.time()

    def due(u):
        return not u['remote_id'] and u['enabled'] and u['expire_at'] and u['expire_at'] > now

    users = db.users()
    by_id = {u['id']: u for u in users}

    def head(u):
        """The account whose reminder names `u`: the highest one up its invite chain that ends at the same
        moment and is reminded itself (`u` when there is none)."""
        top, seen = u, {u['id']}
        while top['invited_by'] and (top['invite_deduct'] or 0) > 0:
            up = by_id.get(top['invited_by'])
            if not up or up['id'] in seen or not due(up) or up['expire_at'] != u['expire_at']:
                break
            seen.add(up['id'])
            top = up
        return top

    with_them = {}
    for u in users:
        if due(u):
            top = head(u)
            if top is not u:
                with_them.setdefault(top['id'], []).append(u['name'])
    out = []
    for u in users:
        exp = u['expire_at']
        if not due(u) or head(u) is not u:
            continue
        left = _days_until(exp, now)
        step = next((d for d in sorted(ACCOUNT_REMIND_DAYS) if left <= d), None)
        if step is None:
            continue
        date = clock.strftime('%Y-%m-%d %H:%M', exp)
        when = 'today' if left <= 0 else 'tomorrow' if left == 1 else 'in %d days' % left
        when_zh = '今天' if left <= 0 else '明天' if left == 1 else '%d 天后' % left
        names = with_them.get(u['id'], [])
        shown = ', '.join(names[:10]) + (' …' if len(names) > 10 else '')
        also = (' with the accounts it invited (%d): %s' % (len(names), shown)) if names else ''
        also_zh = ('（连同它邀请的 %d 个账号：%s）' % (len(names), shown)) if names else ''
        notify.send(notify.say('%s expires %s (%s)%s. To extend it, open the user in the panel.' % (u['name'], when, date, also),
                                '%s %s到期（%s）%s。要延期，在面板里打开这个用户。' % (u['name'], when_zh, date, also_zh)),
            key='uexp%d-%d-%d' % (step, u['id'], exp), every=40 * 86400)
        out.append((u['name'], step))
    return out


def tg_expiring(s, now=None, days=7):
    """/expiring: working accounts that end within `days` days or have used 80% of their quota."""
    zh = s['language'] != 'en'
    now = now or time.time()
    users = db.users()
    invitees = members.invitee_index(users)
    soon, low = [], []
    for u in users:
        if u['remote_id'] or not u['enabled']:
            continue
        if u['expire_at'] and now < u['expire_at'] <= now + days * 86400:
            soon.append(u)
        quota = members.effective_quota(u, now=now, index=invitees)
        if u['quota_gb'] and u['used_up'] + u['used_down'] >= 0.8 * quota * (1 << 30):
            low.append((u, quota))
    lines = []
    if soon:
        lines.append(('%d 天内到期：' if zh else 'Ending within %d days:') % days)
        for u in sorted(soon, key=lambda u: u['expire_at']):
            lines.append('⏳ %s  %s' % (u['name'], clock.strftime('%Y-%m-%d %H:%M', u['expire_at'])))
    if low:
        lines.append('流量快用完（≥80%）：' if zh else 'Almost out of data (80% or more):')
        for u, quota in sorted(low, key=lambda x: -(x[0]['used_up'] + x[0]['used_down']) / max(x[1], 1e-9)):
            used = (u['used_up'] + u['used_down']) / (1 << 30)
            lines.append('📉 %s  %.2f / %g GB' % (u['name'], used, quota))
    if not lines:
        return ('%d 天内没有要到期或快用完流量的账号' if zh else 'Nothing ends or runs out within %d days') % days
    return '\n'.join(lines)


# --- lines the apps cannot reach ---------------------------------------------------------------
LINES = {'reality': ('reality_port', 'tcp', 'VLESS + REALITY'),
         'hy2': ('hy2_port', 'udp', 'Hysteria 2'),
         'tuic': ('tuic_port', 'udp', 'TUIC v5')}
REPORT_TTL = 24 * 3600
MAX_REPORTED_HOSTS = 64


def _norm_host(host):
    if host is None:
        return ''
    h = str(host).strip().lower()
    if h.startswith('[') and h.endswith(']'):
        h = h[1:-1]
    h = h.rstrip('.')
    if h:
        try:
            h = str(ipaddress.ip_address(h))
        except ValueError:
            pass
    return h


def _local_hosts(s):
    return {_norm_host(h) for h in (s.get('public_host'), s.get('domain'), s.get('public_ipv6')) if h} - {''}


def report_line(uid, line, ok, host='', now=None, auth_guard=None):
    """Keep endpoint state separate; alert counts distinct accounts per (line, host)."""
    if line not in LINES:
        raise ValueError('unknown line')
    now = int(now or time.time())
    if host is not None and len(str(host)) > 512:
        raise ValueError('host too long')
    host = _norm_host(host)
    if len(host) > 253:
        raise ValueError('host too long')
    if any(ord(c) < 33 or ord(c) == 127 for c in host):
        # A member sends it, and it is quoted in the admin's alert: no line breaks or spaces to fake text with.
        raise ValueError('host must be a host name or address')
    owner = str(uid)
    first = False
    with _report_lock, db.transaction():
        if auth_guard is not None:
            auth_guard()
        reps = _prune(db.settings()['line_reports'] or {}, now)
        raw = reps.get(line) or {}
        mine = {}
        for k, v in raw.items():
            if not isinstance(v, (list, tuple)) or len(v) < 2:
                continue
            vh = _norm_host(v[1])
            if '@' in k:
                u_part, h_part = k.split('@', 1)
                nk = '%s@%s' % (u_part, _norm_host(h_part))
            else:
                nk = '%s@%s' % (k, vh)
            nv = [v[0], vh]
            if nk not in mine or nv[0] > mine[nk][0]:
                mine[nk] = nv
        reps[line] = mine
        key = '%s@%s' % (owner, host)
        owned = [k for k in mine if k.split('@', 1)[0] == owner]
        if ok:
            if not host and key not in mine:
                if len(owned) > 1:
                    raise ValueError('host required for multiple reported servers')
                if owned:
                    key = owned[0]
            mine.pop(key, None)
        else:
            first = key not in mine
            if first and len(owned) >= MAX_REPORTED_HOSTS:
                raise ValueError('too many reported hosts')
            mine[key] = [now, host]
        db.set_settings(line_reports=_prune(reps, now))
    if not ok:
        s_now = db.settings()
        cur = _prune(s_now['line_reports'] or {}, now).get(line) or {}
        n = len({k.split('@', 1)[0] for k, v in cur.items() if _norm_host(v[1]) == host})
        if n >= 2:
            is_local = (not host) or (host in _local_hosts(s_now))
            where = (' (%s)' % host) if host else ''
            hint = '，可在面板一键换端口' if is_local else ''
            notify.send(notify.say('%d users report that %s%s does not connect' % (n, LINES[line][2], where),
                                    '%d 个用户报告 %s%s 无法连接%s' % (n, LINES[line][2], where, hint)),
                # per server: one server's broken line must not silence alerts about another's
                key='line-%s-%s' % (line, host or 'local'), every=6 * 3600)


def _prune(reps, now):
    return {k: {u: v for u, v in m.items() if now - v[0] < REPORT_TTL} for k, m in reps.items()
            if any(now - v[0] < REPORT_TTL for v in m.values())}


def line_trouble(s, now=None):
    """{'hy2': {'users': [ids], 'hosts': [...], 'last': time}} for lines reported down in the last 24 hours."""
    now = now or time.time()
    out = {}
    for line, m in _prune(s['line_reports'] or {}, now).items():
        hosts = {_norm_host(v[1]) for v in m.values()} - {''}
        out[line] = {'users': sorted({int(u.split('@', 1)[0]) for u in m}),
                     'hosts': sorted(hosts),
                     'last': max(v[0] for v in m.values())}
    return out


def change_port(line, firewall_failed=None):
    """Move one line to a fresh random port (as when a port gets blocked) and open it in the firewall.
    Returns the new port; the apps pick it up at their next subscription update.
    Any firewall rule failures are appended to `firewall_failed` if passed."""
    if line not in LINES:
        raise ValueError('unknown line')
    key, proto, name = LINES[line]
    with _port_lock:
        s = db.settings()
        taken = {s['panel_port'], s['reality_port'] if proto == 'tcp' else 0,
                 s['hy2_port'] if proto == 'udp' else 0, s['tuic_port'] if proto == 'udp' else 0,
                 s.get('traffic_api_port', 10085), s.get('hy2_stats_port', 10086), s.get('tuic_api_port', 10087),
                 s.get('hy2_auth_port', 10088),
                 80, 443}
        lo, hi = system.parse_range(s['hy2_hop_range']) if proto == 'udp' and s['hy2_hop'] else (0, -1)
        for _ in range(200):
            p = random.randint(10000, 60000)
            if p in taken or lo <= p <= hi or not system.port_free(proto, p):
                continue
            db.set_settings(**{key: p})
            with _report_lock:
                cur_s = db.settings()
                local_h = _local_hosts(cur_s)
                reps = dict(cur_s['line_reports'] or {})
                if line in reps and isinstance(reps[line], dict):
                    kept = {k: v for k, v in reps[line].items()
                            if _norm_host(v[1]) and _norm_host(v[1]) not in local_h}
                    if kept:
                        reps[line] = kept
                    else:
                        reps.pop(line, None)
                    db.set_settings(line_reports=reps)
            fail = [] if firewall_failed is None else firewall_failed
            system.open_firewall(db.settings(), failed=fail)
            if fail:
                log('firewall rules failed when moving %s to port %d: %s' % (name, p, ', '.join(fail)))
            log('%s moved from port %s to %d' % (name, s[key], p))
            return p
        raise RuntimeError('no free port found')


_DAILY_BACKUP = re.compile(r'vps2vpn-\d{8}\.json')
_MANUAL_BACKUP = re.compile(r'vps2vpn-\d{8}-\d{6}\.json')


def backup(keep=14, daily=False):
    """A JSON backup in /var/lib/vps2vpn/backups; the newest `keep` daily ones and `keep` manual ones are kept.

    daily=True (the panel's own once-a-day run): one file per day, written by the first run of the day only, so a
    panel restart later that day (an upgrade, a reboot) neither overwrites it with what came after nor sends
    Telegram another copy. Returns None when today's is already there.
    Otherwise (`vps2vpn backup`, before an upgrade say): a file of its own, named to the second, that no
    daily run replaces."""
    os.makedirs(paths.BACKUPS, exist_ok=True)
    if daily:
        name = os.path.join(paths.BACKUPS, 'vps2vpn-%s.json' % time.strftime('%Y%m%d'))
        if os.path.exists(name):
            return None
    else:
        name = os.path.join(paths.BACKUPS, 'vps2vpn-%s.json' % time.strftime('%Y%m%d-%H%M%S'))
    paths.write_atomic(name, json.dumps(db.export_all(), ensure_ascii=False), 0o600)
    names = os.listdir(paths.BACKUPS)
    for kind in (_DAILY_BACKUP, _MANUAL_BACKUP):
        for f in sorted(f for f in names if kind.fullmatch(f))[:-keep]:
            os.unlink(os.path.join(paths.BACKUPS, f))
    return name


def watchdog(s):
    """Restart a proxy core that died and tell the owner (systemd also restarts, this catches the rest)."""
    for unit, flag in cores._ENABLED.items():
        if not s.get(flag):
            continue
        ok = None
        with cores._apply_lock:
            if not db.settings().get(flag) or system.unit_active(unit) is not False:
                continue
            # No traffic collection first: the core is not running, its counters are already gone.
            log('%s is down, restarting' % unit)
            system.systemctl('restart', unit)
            time.sleep(2)
            ok = system.unit_active(unit)
        if ok is not None:
            # A core that keeps crashing but comes back each time: every 6 hours is enough (it was hourly, all
            # night). One that does not come back is told every hour.
            notify.send(notify.say('%s was down; restart %s' % (unit, 'worked' if ok else 'FAILED, run the health check'),
                                   '%s 停止运行，%s' % (unit, '已自动重启' if ok else '重启失败，请到面板体检')),
                        key=('down-' if ok else 'down-failed-') + unit, every=6 * 3600 if ok else 3600)
    if paths.LIVE and s.get('hy2_enabled') and s.get('hy2_hop') and shutil.which('nft'):
        with cores._apply_lock:
            cur = db.settings()
            if cur['hy2_enabled'] and cur['hy2_hop']:
                try:
                    a, b = system.parse_range(cur['hy2_hop_range'])
                    expected = 'udp dport %d-%d redirect to :%d' % (a, b, cur['hy2_port'])
                except ValueError:
                    expected = None
                r = system.run(['nft', 'list', 'table', 'inet', system.NFT_TABLE])
                if system._hopping_failed or r.returncode != 0 or (expected and expected not in (r.stdout or '')):
                    res = system.port_hopping(cur)
                    log('port hopping table missing; restored (%s)' % res)
    if paths.LIVE and s.get('setup_done') and not system._egress_failed and shutil.which('nft'):
        # A firewall reload (`nft flush ruleset`) drops the cores' egress filter too: put it back.
        if system.run(['nft', 'list', 'table', 'inet', system.EGRESS_TABLE]).returncode != 0:
            with cores._apply_lock:
                log('egress filter table missing; restored (%s)' % system.egress_filter(db.settings()))


def crash_check(s, now=None):
    """Tell the owner when a core keeps crashing (#430). systemd brings a crashed core back within seconds
    (Restart=always), so the watchdog rarely sees it down; its automatic-restart count (NRestarts) does, and
    our own restarts (applying a change, the watchdog, an upgrade) are not in it (see restarts.py)."""
    units = [unit for unit, flag in cores._ENABLED.items() if s.get(flag)]
    if not units:
        return
    now = time.time() if now is None else now
    state = restarts.load()
    if restarts.record(state, restarts.counts(units), now):
        try:
            restarts.save(state)
        except OSError as e:
            log('could not record core restarts: %s' % e)
    for unit in units:
        n = restarts.recent(state, unit, now)
        if n >= restarts.ALERT_AT:
            log('%s crashed %d times in the last hour' % (unit, n))
            notify.send(notify.say('%s crashed and was restarted %d times in the last hour; see the health check and '
                                   'its log (journalctl -u %s)' % (unit, n, unit),
                                   '%s 一小时内崩溃了 %d 次（每次都已自动重启），请到面板体检，看它的日志' % (unit, n)),
                        key='crash-' + unit, every=6 * 3600)


DEVICE_PAUSE = 600
DEVICE_EVENT_EVERY = 3600
_device_events = {}       # user id -> when its last "too many devices" event was recorded
_devices_over = set()   # accounts over their device limit at the last check (device_limits)


def online_everywhere(online, elsewhere):
    """This server's online list with the joined servers' reports added (#351): one account's client
    addresses on all servers together, so a phone on the same address counts once wherever it connects."""
    out = dict(online or {})
    for uid, r in (elsewhere or {}).items():
        d = out.get(uid) or {}
        ips = sorted(set(d.get('ips', [])) | set(r['ips']))
        hy2 = max(int(d.get('hy2', 0) or 0), r['hy2'])
        out[uid] = dict(d, ips=ips, hy2=hy2,
                        devices=max(d.get('devices', len(d.get('ips', []))), cores.device_estimate(ips, hy2)))
    return out


def device_limits(s, online=None, now=None, elsewhere=None):
    """Users over their device limit: a 10-minute pause (or only a warning). Returns True if cores need configs.
    Counts the devices on this server and, on a main server, on its joined servers too (#351)."""
    online = cores.online_detail(s) if online is None else online
    if elsewhere is None:
        try:
            elsewhere = cluster.online_elsewhere()
        except Exception as e:          # the local count still applies
            log('device count of the joined servers unavailable: %s' % e)
            elsewhere = {}
    online = online_everywhere(online, elsewhere)
    over_before = set(_devices_over)
    _devices_over.clear()
    if not online:
        return False
    now = now or time.time()
    changed = False
    for u in db.users():
        d = online.get(u['id'])
        if not d or not u['max_ips'] or u['remote_id'] or not u['enabled']:
            continue
        n = d.get('devices', len(d.get('ips', [])))
        if n <= u['max_ips']:
            continue
        # Over on two checks in a row, not one reading: a phone moving from Wi-Fi to 4G leaves its old address
        # listed until that connection times out, and was counted as a second device for that minute.
        _devices_over.add(u['id'])
        if u['id'] not in over_before:
            continue
        # With warnings only, an account stays over its limit check after check; one event an hour is
        # enough, and the event log keeps only the latest 1000 rows (registrations and requests included).
        # the vps2vpn app's own devices that reported within the hour, to help tell who is who (apps other
        # than ours report nothing, so this is never the whole story)
        from . import devices
        named = devices.recent_names(u['id'], now) if devices.on(s) else []
        seen = (' · vps2vpn: %s' % ', '.join(named)) if named else ''
        if s['ip_limit_pause'] or now - _device_events.get(u['id'], 0) >= DEVICE_EVENT_EVERY:
            _device_events[u['id']] = now
            db.add_event('devices', u['id'], '%s: %d devices online, limit %d (%s)%s' % (
                u['name'], n, u['max_ips'], ', '.join(d.get('ips', [])[:8]), seen))
        if s['ip_limit_pause']:
            if not db.pause_for_devices(u['id'], now + DEVICE_PAUSE):
                continue                        # turned off meanwhile (by an admin, say): leave it so
            log('paused %s for 10 minutes: %d devices, limit %d' % (u['name'], n, u['max_ips']))
            changed = True
        notify.send(notify.say('%s: %d devices online (limit %d)%s' % (
            u['name'], n, u['max_ips'], ', paused 10 min' if s['ip_limit_pause'] else ''),
            '%s 同时在线 %d 台设备（上限 %d）%s' % (
            u['name'], n, u['max_ips'], '，暂停 10 分钟' if s['ip_limit_pause'] else '')) + seen,
            # warnings only: the same account over its limit all day was told every hour; once a day now
            key='dev-%d' % u['id'], every=6 * 3600 if s['ip_limit_pause'] else 86400)
    return changed


class History:
    """Server CPU, memory and network, one point a minute for 24 hours (kept across restarts)."""

    KEEP = 1440

    @staticmethod
    def _valid_point(point):
        # Length alone is not a schema: malformed values in history.json can
        # otherwise reach the browser's CPU/memory/network plots.
        if not isinstance(point, list) or len(point) != 5 or type(point[0]) is not int:
            return False
        if not 0 <= point[0] <= 253402300799:  # JavaScript Date/SQLite-safe epoch
            return False
        for index in range(1, 5):
            value = point[index]
            if value is None:
                continue
            if type(value) not in (int, float):
                return False
            # math.isfinite() converts ints to float; a huge JSON integer
            # would itself raise OverflowError and re-break cache startup.
            if type(value) is float and not math.isfinite(value):
                return False
            if value is not None and index in (1, 2) and not 0 <= value <= 100:
                return False
            if index in (3, 4) and not 0 <= value < (1 << 63):
                return False
        return True

    def __init__(self, path=None, load=True):
        self.path = path or os.path.join(paths.VAR, 'history.json')
        self._lock = threading.Lock()
        self.points, self.cpu_last, self.saved = [], None, 0
        if load:
            try:
                with open(self.path) as f:
                    saved = json.load(f)
                if not isinstance(saved, list):
                    raise ValueError('history cache must be a list')
                self.points = [p for p in saved if self._valid_point(p)][-self.KEEP:]
            except (OSError, ValueError):
                pass

    @staticmethod
    def _cpu_times():
        with open('/proc/stat') as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        return sum(v), idle

    def sample(self, health=None, now=None):
        now = int(now or time.time())
        h = health or system.health()
        cpu = None
        mem = round(h['mem_used'] * 100 / h['mem_total'], 1) if h.get('mem_total') else None
        should_save = False
        with self._lock:
            try:
                total, idle = self._cpu_times()
                if self.cpu_last and total > self.cpu_last[0]:
                    cpu = round(100 * (1 - (idle - self.cpu_last[1]) / (total - self.cpu_last[0])), 1)
                self.cpu_last = (total, idle)
            except (OSError, ValueError, IndexError):
                pass
            self.points.append([now, cpu, mem, h.get('rx_rate'), h.get('tx_rate')])
            del self.points[:-self.KEEP]
            if now - self.saved >= 600:
                self.saved = now
                should_save = True
        if should_save:
            self.save()

    def snapshot(self, n=None):
        with self._lock:
            return list(self.points[-n:]) if n is not None else list(self.points)

    def save(self):
        with self._lock:
            data = json.dumps(self.points)
        try:
            paths.write_atomic(self.path, data, 0o600)
        except OSError:
            pass


HISTORY = History(load=False)           # replaced with a loaded one when the scheduler starts


def tg_status(s):
    zh = s['language'] != 'en'
    h = system.health()
    on = cores.online_detail(s) or {}
    users = db.users()
    svc = []
    for name, unit, enabled in (('REALITY', cores.XRAY_UNIT, s['reality_enabled']), ('Hysteria 2', cores.HY2_UNIT, s['hy2_enabled']),
                                ('TUIC', cores.TUIC_UNIT, s['tuic_enabled'])):
        if enabled:
            svc.append('%s %s' % ('✅' if system.unit_active(unit) else '❌', name))
    sm = s['server_month'] or {}
    used = (sm.get('rx', 0) + sm.get('tx', 0)) / (1 << 30)
    lines = [
        ' · '.join(svc),
        ('在线 %d 人 / 共 %d 个用户（停用 %d）' if zh else 'Online %d / %d users (%d paused)') % (
            len(on), len(users), sum(1 for u in users if not u['enabled'])),
        ('内存 %d%% · 负载 %.2f · 已运行 %d 天' if zh else 'Memory %d%% · load %.2f · up %d days') % (
            h['mem_used'] * 100 / h['mem_total'] if h.get('mem_total') else 0, h.get('load') or 0, (h.get('uptime') or 0) // 86400),
        ('本月服务器流量 %.1f GB%s' if zh else 'Server traffic this month %.1f GB%s') % (
            used, (' / %g GB' % s['server_cap_gb']) if s['server_cap_gb'] else ''),
    ]
    return '\n'.join(lines)


def tg_users(s, name=''):
    zh = s['language'] != 'en'
    users = db.users()
    invitees = members.invitee_index(users)       # before a name narrows the list: shares count all of it
    on = cores.online_detail(s) or {}
    if name:
        u = next((x for x in users if x['name'].lower() == name.lower()), None)
        if not u:
            return '没有这个用户' if zh else 'No such user'
        users = [u]
    now = time.time()
    users.sort(key=lambda u: -(u['used_up'] + u['used_down']))
    out = []
    for u in users[:25]:
        used = (u['used_up'] + u['used_down']) / (1 << 30)
        state = '🟢' if u['id'] in on else ('⚪' if u['enabled'] else '⛔')
        # What the account may really use after sharing with invitees, as the quota pass and the app see it.
        if u['quota_gb']:
            quota = '%g GB' % round(members.effective_quota(u, now=now, index=invitees), 2)
        else:
            quota = '不限' if zh else 'unlimited'
        exp = clock.date_of(u['expire_at']) or ('永久' if zh else 'never')
        out.append('%s %s  %.2f GB / %s  %s %s' % (state, u['name'], used, quota, '到期' if zh else 'until', exp))
    return '\n'.join(out) or ('还没有用户' if zh else 'No users yet')


def tg_command(text):
    s = db.settings()
    zh = s['language'] != 'en'
    cmd, _, arg = text.partition(' ')
    cmd = cmd.split('@')[0].lower()
    if cmd == '/status':
        return tg_status(s)
    if cmd == '/users':
        return tg_users(s)
    if cmd == '/user':
        return tg_users(s, arg.strip()) if arg.strip() else ('用法：/user 名字' if zh else 'Usage: /user NAME')
    if cmd == '/expiring':
        return tg_expiring(s)
    if cmd == '/backup':
        try:
            data = json.dumps(db.export_all(), ensure_ascii=False).encode()
        except ValueError as e:
            return '⚠️ %s' % e
        return ('file', 'vps2vpn-%s.json' % time.strftime('%Y%m%d-%H%M'), data,
                '备份（含密钥，请妥善保存）' if zh else 'Backup (contains keys, keep it private)')
    if cmd == '/doctor':
        from . import doctor
        items = doctor.localized(doctor.run_all(), 'zh' if zh else 'en')
        if not items:
            return '⚠️ 体检没有返回检查结果' if zh else '⚠️ Health check: no checks ran'
        bad = [r for r in items if r.get('ok') is False]
        unk = [r for r in items if doctor.is_unknown(r)]
        if not bad and not unk:
            return '✅ 体检全部正常' if zh else '✅ Health check: all good'
        sep = '：' if zh else ': '
        # the panel's button is a command here
        fix = lambda r: (r.get('fix') or r.get('detail', '')).replace('点击「自动修复」', '发送 /fix ').replace('press "Fix"', 'send /fix')
        lines = ['❌ %s%s%s' % (r['name'], sep, fix(r)) for r in bad]
        lines += ['⚠️ %s%s%s' % (r['name'], sep, r.get('detail') or ('无法判断' if zh else 'unknown')) for r in unk]
        return '\n'.join(lines)
    if cmd == '/fix':
        # the health check's repairs, without the panel: everything it can fix by itself, except a reinstall
        # (that needs a confirmation) and a new camouflage site (every app would have to refresh)
        from . import doctor
        acts = sorted({r['repair'] for r in doctor.run_all() if r.get('repair')} - {'reinstall', 'camouflage'})
        if not acts:
            return '✅ 没有需要自动修复的问题' if zh else '✅ Nothing to fix automatically'
        done, failed = doctor.carry_out(acts, s, log, lambda force=False: cores.apply(force=force))
        return (('🔧 已修复：%s' if zh else '🔧 Fixed: %s') % ', '.join(done or ['-'])
                + (('\n⚠️ 没修好：%s（详情见面板）' if zh else '\n⚠️ Not fixed: %s (see the panel)')
                   % ', '.join(failed) if failed else '') + ('\n再发 /doctor 看看结果。' if zh else '\nSend /doctor to see the result.'))
    if cmd == '/upgrade':
        # every server: this one first, then the joined servers one by one (only this one when it has none)
        st = upgrade.load()
        if not upgrade.newer(st.get('latest')) and not any(upgradeall._can(x) for x in upgradeall.nodes_behind(s, st.get('latest'))):
            return ('✅ 全部服务器都是最新版 %s' % upgrade.VERSION) if zh else ('✅ Every server runs the newest version, %s' % upgrade.VERSION)
        ok, why = upgradeall.start(s, log, why='telegram')
        st = upgrade.load()
        if ok:
            n = sum(1 for x in upgradeall.nodes_behind(s, st.get('latest')) if upgradeall._can(x))
            me = upgrade.newer(st.get('latest'))
            zh_how = ('主服务器先升，然后 %d 台子服务器一台一台来' % n if me else '%d 台子服务器一台一台来' % n) if n else '大约 1–2 分钟'
            en_how = ('this server first, then %d joined one by one' % n if me else '%d joined one by one' % n) if n else 'about 1-2 minutes'
            return ('⏳ 开始升级到 %s：%s，完成后会告诉你结果。' % (st['latest'], zh_how)) if zh else \
                ('⏳ Upgrading to %s: %s; you will be told how it went.' % (st['latest'], en_how))
        if why == 'up_to_date':
            return ('✅ 全部服务器都是最新版 %s' % upgrade.VERSION) if zh else ('✅ Every server runs the newest version, %s' % upgrade.VERSION)
        if why == 'busy':
            return '⏳ 已经在升级了，完成后会告诉你' if zh else '⏳ An upgrade is already running'
        return ('⚠️ 没能开始升级（%s），请在面板「体检与维护」查看' % why) if zh else ('⚠️ Upgrade did not start (%s); see the panel' % why)
    if cmd == '/ai':
        return ai_text(aicheck.run())
    return ('可用命令：\n/status 服务器状态\n/users 用户用量\n/user 名字 某个人的详情\n/expiring 快到期或快用完的账号\n/doctor 一键体检\n/fix 自动修复体检发现的问题\n/upgrade 升级全部服务器到最新版\n/ai AI 可用性检测\n/backup 发送备份' if zh else
            'Commands:\n/status server status\n/users usage per user\n/user NAME one user\n/expiring accounts ending or running out soon\n/doctor health check\n/fix repair what the health check found\n/upgrade upgrade every server to the newest version\n/ai AI availability\n/backup send a backup')


def tg_press(data):
    """A button under one of our Telegram messages: approve or decline a member's request for more data.
    Pressing twice (or after it was decided in the panel) changes nothing and says so."""
    m = re.fullmatch(r'req:(\d{1,12}):([ar])', str(data or ''))
    if not m:
        return ''
    zh = db.settings()['language'] != 'en'
    rid, approve = int(m.group(1)), m.group(2) == 'a'
    req = db.request_by_id(rid)
    if not req or req['status'] != 'pending':
        return '这条申请已经处理过了' if zh else 'This request was already decided'
    if not db.user(req['user_id']):
        return '这个账号已经删除了' if zh else 'That account was deleted'
    try:
        members.decide(rid, approve)
    except members.Refused:
        return '这条申请已经处理过了' if zh else 'This request was already decided'
    # Decided and committed: what follows only applies it sooner (the scheduler does it within a minute anyway),
    # so a failure there must not make the message say the press failed.
    try:
        if approve:
            forget_quota_alerts(req['user_id'])     # more quota: running out again is told again
        enforce()
        from . import web
        web.apply_async()
    except Exception as e:
        log('after a Telegram decision: %s' % e)
    if approve:
        return ('已批准，加了 %g GB（本期有效）' % req['add_gb']) if zh else ('Approved: +%g GB for this period' % req['add_gb'])
    return '已拒绝' if zh else 'Declined'


def ai_text(res):
    ip = res.get('ip') if isinstance(res.get('ip'), dict) else {}
    where = ' '.join(x.strip() for x in (res.get('country'), ip.get('city'), ip.get('org'))
                     if isinstance(x, str) and x.strip())
    lines = ['AI 可用性：' + aicheck.summary(res), '位置：' + where]
    kind = ip.get('kind')
    if isinstance(kind, str) and kind:
        lines.append('类型：' + aicheck.KIND_TEXT.get(kind, kind))
    for k in aicheck.SITES:
        note = (res.get('sites') or {}).get(k, {}).get('note')
        if isinstance(note, str) and note:
            lines.append('%s：%s' % (aicheck.LABEL[k], note))
    advice = [a for a in (res.get('advice') or ()) if isinstance(a, str) and a]
    return '\n'.join(lines + advice)


def ai_recheck(s, log=print):
    """Daily AI check; a change (e.g. Claude stops working here) is sent to Telegram."""
    old = aicheck.latest()
    new = aicheck.run()
    diff = aicheck.changed(old, new)
    if diff:
        log('AI availability changed: ' + '; '.join(diff))
        notify.send(notify.say('AI availability changed', 'AI 可用性有变化') + '\n' + '\n'.join(diff) + '\n' + aicheck.summary(new),
                    key='aicheck', every=3600, s=s)
    return new


LOCAL_NETS = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10',
                                                 '127.0.0.0/8', '169.254.0.0/16', '::1/128', 'fc00::/7', 'fe80::/10')]


def _local(host):
    ip = ipaddress.ip_address(host)
    return any(ip.version == n.version and ip in n for n in LOCAL_NETS)


class IpWatch:
    """Cloud servers sometimes get a new public IP (stop/start, plan change). Follow it automatically."""

    CONFIRM_AFTER = 600

    def __init__(self):
        self.seen, self.seen_at = None, 0.0

    def check(self, s):
        if self.seen and time.monotonic() - self.seen_at < self.CONFIRM_AFTER:
            return None                   # wait before looking again, so a brief glitch is not acted on
        host = s['public_host']
        if not certs.is_ip(host) or s['domain'] or _local(host):
            return None                   # a domain, or an internal address the owner set on purpose
        now = system.public_ip(v6=':' in host)
        if not now or now == host:
            self.seen = None
            return None
        if self.seen != now:              # must be seen twice, 10 minutes apart, before we act
            self.seen, self.seen_at = now, time.monotonic()
            return None
        # #163: the owner may have saved another address since `s` was read (or be saving one right now).
        # Their address wins; this one is only taken while the saved address is still the one seen.
        with certs.address_lock():
            cur = db.settings()
            if cur['public_host'] != host or cur['domain']:
                self.seen = None
                return None
            db.set_settings(public_host=now)
            try:
                certs.ensure_self_signed(now)
            except Exception:
                db.revert_settings({'public_host': now}, {'public_host': host})
                try:
                    certs.ensure_self_signed_saved()
                except Exception:
                    pass
                raise
        cores.apply(force=True)         # after the lock: the cores' lock is never taken inside it
        log('public IP changed %s -> %s; subscriptions now use the new address' % (host, now))
        if s['node_master']:
            # a joined server: the main server reaches it at the address in its join code, the old IP, and this
            # server cannot reach the main one. Pasting the new join code there updates it in place (accounts and
            # counts stay, see cluster._move_server); until then it stops syncing.
            text = notify.say('IP changed %s -> %s. The main server still uses the old address: copy this server\'s '
                              'join code (Servers page here) and add it on the main server; it updates the address and '
                              'keeps the accounts.' % (host, now),
                              '服务器 IP 变了（%s → %s）。主服务器还在连旧地址：在这台面板「多服务器」页复制加入码，'
                              '到主服务器上再添加一次即可，会直接改成新地址，账号和流量都保留。' % (host, now))
        else:
            # the subscription links themselves name the old IP: apps cannot fetch the new subscription at all
            text = notify.say('IP changed %s -> %s. Subscriptions now use it, but every subscription link and member '
                              'page link still names the old IP, so apps cannot fetch the update: send everyone their '
                              'new link (Users page). A domain avoids this.' % (host, now),
                              '服务器 IP 变了（%s → %s），订阅内容已改成新地址。但大家手里的订阅链接和会员中心'
                              '地址写的还是旧 IP，软件拉不到新订阅：要把新链接重新发给每个人（面板「用户」页复制）。'
                              '用域名就不会这样。' % (host, now))
        notify.send(text, key='ip-' + now, every=86400)
        self.seen = None
        return now


def send_backup(name, s):
    with open(name, 'rb') as f:
        return notify.send_file(os.path.basename(name), f.read(), notify.say('Daily backup (contains keys, keep it private)',
                                                                    '每日备份（含密钥，请妥善保存）'), s=s)


class Scheduler:
    def __init__(self):
        self.last = {}
        self.cert_backoff_until = 0.0
        self.apply_owed, self.apply_wait, self.apply_at = False, 0, 0.0   # a failed apply, tried again later
        # a core the last panel process (or `vps2vpn apply`) left behind its config is restarted at once (#166)
        self.apply_owed = cores.restart_pending()
        self.backup_wait, self.backup_at = 0, 0.0
        self.tg_backup_pending, self.tg_backup_wait, self.tg_backup_at = None, 0, 0.0
        self._tg_backup_lock = threading.Lock()
        self._tg_backup_busy = False
        self._tg_backup_gen = 0
        self.stop = threading.Event()
        self.ipwatch = IpWatch()
        self._threads = []
        self._slow = {}

    def _send_backup(self, name, s, gen):
        ok, err = False, None
        try:
            ok = bool(send_backup(name, s))
        except Exception as e:
            err = e
        finally:
            with self._tg_backup_lock:
                if self._tg_backup_gen == gen:
                    self._tg_backup_busy = False
                    if ok:
                        self.tg_backup_pending = None
                        self.tg_backup_wait = 0
                        self.tg_backup_at = 0.0
                    else:
                        self.tg_backup_wait = min(self.tg_backup_wait * 2 or 60, 900)
                        self.tg_backup_at = time.monotonic() + self.tg_backup_wait
                        why = ': %s' % err if err is not None else ''
                        log('telegram backup failed, retrying in %d s%s' % (self.tg_backup_wait, why))

    def in_background(self, name, fn, *args):
        """Run a slow network job (ACME renewal, a Telegram upload) beside the scheduler, one at a time per
        name: a server that does not answer must not hold up the 20-second quota and expiry pass (#112).
        Returns False while the previous one is still running."""
        t = self._slow.get(name)
        if t is not None and t.is_alive():
            return False

        def run():
            try:
                fn(*args)
            except Exception as e:
                log('%s failed: %s' % (name, e))

        t = threading.Thread(target=run, daemon=True, name=name)
        self._slow[name] = t
        t.start()
        return True

    def due(self, name, every):
        now = time.monotonic()
        if name not in self.last or now - self.last[name] >= every:
            self.last[name] = now
            return True
        return False

    def tick(self):
        s = db.settings()
        if paths.LIVE and moving.pending() and self.due('move-here', 15):
            # installed with the old main server's move ticket (before setup: the backup brings it)
            self.in_background('move-here', moving.step, log)
        if not s['setup_done']:
            return
        if paths.LIVE and s.get('domain') and self.due('move-dns', 300) and moving.awaiting_dns(s):
            self.cert_backoff_until = 0.0          # the DNS points here now: ask for the certificate at once
            self.last.pop('cert', None)
        changed = False
        if self.due('collect', COLLECT_EVERY):
            # Often, and cheap (one counter read per core): less is lost if a core dies, and quotas cut in sooner.
            try:
                collect()
            except Exception as e:     # what was read is kept and billed with the next reading
                log('traffic collection failed: %s' % e)
            # Expiry and quotas are enforced even when this reading failed.
            changed = enforce()
        if changed:
            self.apply_owed, self.apply_at = True, 0.0
        traffic_due = self.due('traffic', 60)
        if traffic_due and paths.LIVE and s['hy2_enabled']:
            cores.hy2_kick_strays(s)     # a stopped account's other HY2 connections (one closes per kick)
        if traffic_due and paths.LIVE and device_limits(s):
            self.apply_owed, self.apply_at = True, 0.0
        # new TUIC accounts wait for a restart until nobody is on TUIC, or at most cores.TUIC_ADD_WAIT (#355)
        if paths.LIVE and self.due('tuic_wait', COLLECT_EVERY) and cores.tuic_wait_over(s):
            self.apply_owed = True
        if self.apply_owed and time.monotonic() >= self.apply_at:
            # The database already says who may connect; until the cores have loaded it, an account that was
            # just stopped (quota, expiry) still gets in. A failed apply is tried again with backoff
            # (1, 2, 4 ... 15 min), not only at the next unrelated change, which may never come.
            try:
                cluster.sync_soon()
                cores.apply()
                self.apply_owed, self.apply_wait = False, 0
            except Exception as e:
                self.apply_owed = True
                self.apply_wait = min(self.apply_wait * 2 or 60, 900)
                self.apply_at = time.monotonic() + self.apply_wait
                log('apply failed, retrying in %d s: %s' % (self.apply_wait, e))
        # Monthly accounting and chart history can fail independently of the
        # access policy. Apply committed changes first; keep failed applies
        # pending even if one of these later chores aborts this tick.
        if traffic_due:
            health = system.health()
            server_month(s, health)
            HISTORY.sample(health)
        if s['abuse_guard'] and self.due('abuse', 60) and paths.LIVE:
            abuse.check(s, log)
        if s['monitor_enabled'] and paths.LIVE and self.due('monitor', 300):
            with_speed = self.due('monitor_speed', 3600)
            if not monitor.run_in_background(log, with_speed=with_speed):
                # A previous round still owns the monitor worker. Retry at
                # the next scheduler tick, including any hourly speed refresh.
                self.last.pop('monitor', None)
                if with_speed:
                    self.last.pop('monitor_speed', None)
        if paths.LIVE and self.due('cert', 3600) and time.monotonic() >= self.cert_backoff_until:
            self.in_background('cert-renewal', self.renew_cert, s)
        if paths.LIVE and s.get('client_auto_update', True) and self.due('client', 6 * 3600):
            self.in_background('clientsync', client_sync, s)     # one at a time: a slow one must not overlap
        # None at all: every 10 minutes. Only some (one failed on a first install): hourly, not the next day,
        # and not every 10 minutes for ever in case an upstream list is gone for good.
        if self.due('rules', 86400) or (rules.mirror_age() is None and self.due('rules-missing', 600)) \
                or (rules.incomplete() and self.due('rules-incomplete', 3600)):
            rules.refresh_in_background(log)
        if self.due('renew', 3600):
            renew_reminder(s)
            expiry_reminders()
        if traffic_due and paths.LIVE:
            try:
                crash_check(s)
            except Exception as e:      # an alert only: never a reason to skip the jobs below
                log('core restart check failed: %s' % e)
        if self.due('watchdog', 300) and paths.LIVE:
            watchdog(s)
            if cores.cert_drift(s) and not self.apply_owed:
                self.apply_owed, self.apply_at = True, 0.0
            # the resolver Hysteria and TUIC use stopped answering (#357): asking it can take seconds
            self.in_background('dns-check', self.dns_check, s)
            # tc state is lost on reboot or when the network card changes; cheap when nothing changed
            shaper.apply(cores.limits(cores.active_users()), log)
        if self.due('ip', 6 * 3600) or self.ipwatch.seen:
            # Asks outside servers for our address, which can take several timeouts: beside the quota pass.
            # One at a time, so IpWatch's state has a single writer; cores.apply takes its own lock.
            self.in_background('ipwatch', self.ipwatch.check, s)
        if paths.LIVE and joining.pending() and self.due('join-main', joining.RETRY_EVERY):
            self.in_background('join-main', joining.step, log)     # installed with a one-command invitation
        if paths.LIVE and self.due('upgrade-finish', 10):
            upgrade.finish(log, notify.send)
            if upgradeall.active():
                self.in_background('upgrade-all', upgradeall.step, log, notify.send)
        if paths.LIVE and self.due('upgrade-check', upgrade.CHECK_EVERY):
            self.in_background('upgrade-check', self.upgrade_check)
        if paths.LIVE and s.get('auto_upgrade') and self.due('auto-upgrade', 600):
            self.in_background('auto-upgrade', self.auto_upgrade, s)
        if paths.LIVE and self.due('clock', 6 * 3600):
            self.in_background('clock', self.clock_check)
        if paths.LIVE and self.due('aicheck', 86400):
            self.in_background('aicheck', ai_recheck, s, log)
        if self.due('feedback', 86400):
            from . import devices, feedback
            feedback.prune()
            devices.prune()
            try:
                db.maintain()
            except Exception as e:          # housekeeping only: never a reason to skip the backup below
                log('database housekeeping failed: %s' % e)
        if time.monotonic() >= self.backup_at and self.due('backup', 86400):
            try:
                name = backup(daily=True)
            except Exception as e:
                # due() records the attempt, not a successful backup. A
                # temporary disk error must not suppress another attempt for
                # a full day, nor should it cause a retry every ten seconds.
                self.last.pop('backup', None)
                self.backup_wait = min(self.backup_wait * 2 or 60, 900)
                self.backup_at = time.monotonic() + self.backup_wait
                log('backup failed, retrying in %d s: %s' % (self.backup_wait, e))
            else:
                self.backup_wait, self.backup_at = 0, 0.0
                if name:            # None: today's backup was already made (and sent) before a restart
                    with self._tg_backup_lock:
                        self._tg_backup_gen += 1
                        self._tg_backup_busy = False
                        if s['tg_backup'] and s['tg_token'] and s['tg_chat'] and s.get('tg_verified') is True:
                            self.tg_backup_pending = name
                            self.tg_backup_wait, self.tg_backup_at = 0, 0.0
                        else:
                            self.tg_backup_pending = None
                            self.tg_backup_wait, self.tg_backup_at = 0, 0.0
        target = None
        with self._tg_backup_lock:
            if self.tg_backup_pending:
                if not (s['tg_backup'] and s['tg_token'] and s['tg_chat'] and s.get('tg_verified') is True):
                    self._tg_backup_gen += 1
                    self._tg_backup_busy = False
                    self.tg_backup_pending = None
                    self.tg_backup_wait, self.tg_backup_at = 0, 0.0
                elif not self._tg_backup_busy and time.monotonic() >= self.tg_backup_at:
                    self._tg_backup_busy = True
                    target = (self.tg_backup_pending, self._tg_backup_gen)
        if target is not None:
            pending_name, gen = target
            if not self.in_background('tg-backup', self._send_backup, pending_name, s, gen):
                with self._tg_backup_lock:
                    if self._tg_backup_gen == gen:
                        self._tg_backup_busy = False

    def upgrade_check(self):
        """Twice a day: is there a newer vps2vpn? Tell the owner once per version (Telegram; the panel shows it)."""
        try:
            st = upgrade.check(log)
        except (OSError, ValueError):
            return            # GitHub out of reach: tried again in 12 hours, the panel keeps the last answer
        if upgrade.newer(st.get('latest')) and not db.settings().get('auto_upgrade'):
            notify.send(notify.say('vps2vpn %s is available (this server: %s). Panel > Health & upkeep > Upgrade, or send /upgrade.'
                                   % (st['latest'], upgrade.VERSION),
                                   'vps2vpn 有新版本 %s（这台是 %s）。在面板「体检与维护」点「一键升级全部服务器」，或发送 /upgrade。'
                                   % (st['latest'], upgrade.VERSION)),
                        key='upgrade-available-' + st['latest'], every=30 * 86400)

    def auto_upgrade(self, s):
        """Automatic upgrades: in the hour of the day with the least traffic (measured from the last day),
        once per new version (a failed one waits for the owner, it is not tried every night)."""
        st = upgrade.load()
        quiet = upgrade.quiet_hour(HISTORY.snapshot(), lambda ts: clock.local(ts).tm_hour)
        if not upgrade.auto_due(s, st, clock.local().tm_hour, quiet):
            return
        ok, why = upgradeall.start(s, log, why='automatic')     # this one, then its joined servers
        if ok:
            # remembered only once the installer ran: GitHub out of reach at that hour is tried again
            upgrade.save(auto_tried=st['latest'])

    def clock_check(self):
        """A clock that drifted (NTP blocked, a VM restored from a snapshot) breaks sign-in codes and TLS:
        measure it every 6 hours and put it right."""
        off = system.clock_offset()
        if off is None or abs(off) <= system.CLOCK_TOLERANCE:
            return
        log('clock is %+.1f s off; correcting it' % off)
        try:
            after = system.set_clock(off, log)
        except RuntimeError as e:
            log('clock could not be corrected: %s' % e)
            after = off
        if after is not None and abs(after) > system.CLOCK_TOLERANCE:
            notify.send(notify.say('The server clock is %+.0f s off and could not be corrected; see the health check' % after,
                                   '服务器时间差了 %+.0f 秒，没能自动校准，请到面板体检查看' % after), key='clock', every=86400)

    def dns_check(self, s):
        if cores.dns_drift(s):
            log('the encrypted DNS resolver of Hysteria / TUIC changed; writing their configs again')
            self.apply_owed, self.apply_at = True, 0.0

    def renew_cert(self, s):
        """Renew the certificate when due and hand it to the cores."""
        cert_host = s['domain'] or s['public_host']
        before = certs.current(cert_host)
        res = certs.renew_if_needed(s, log=log)
        if res and res != 'ok':
            self.cert_backoff_until = time.monotonic() + 6 * 3600    # stay well under Let's Encrypt's failure limits
            db.set_settings(cert_status='failed: ' + res[:200])
            # Tell the admin while there is still time to fix it (port 80 blocked, DNS moved): a week ahead for
            # a 90-day domain certificate, 36 hours for a 6-day IP certificate (renewal starts at 72 hours).
            warn_hours = 36 if certs.is_ip(cert_host) else 7 * 24
            # Also once it has already lapsed or no longer covers the host (a new domain, IpWatch's new IP):
            # apps that relied on it then see the self-signed one. A server that never had a trusted
            # certificate (port 80 closed from the start) stays quiet: the panel shows that.
            trusted = certs.trusted(cert_host)
            if (not certs.acme_valid(warn_hours) if trusted else os.path.exists(paths.ACME_CRT)):
                notify.send(notify.say('Certificate renewal failing: %s' % res[:200], '证书续期失败：%s' % res[:200]),
                            key='cert', every=86400)
        elif res == 'ok':
            db.set_settings(cert_status='ok')
        if certs.current(cert_host) != before:
            cores.apply()            # other files: the configs change and the cores restart
        elif res == 'ok':
            # Same files, new certificate: both QUIC servers pick it up by themselves, no restart (which
            # would drop every connection). Checked for the pinned versions:
            # - Hysteria app/v2.14.0 serves through tls.Config.GetCertificate = LocalCertificateLoader, which
            #   stats cert and key on every handshake and reloads them when a modification time changes
            #   (app/cmd/server.go, app/internal/utils/certloader.go).
            # - sing-box v1.14.4 watches certificate_path / key_path (fsnotify on the directory, so the
            #   atomic rename in paths.write_atomic is seen) and swaps in a new tls.Config that
            #   GetConfigForClient hands to each new handshake, QUIC included (common/tls/std_server.go).
            log('certificate renewed; Hysteria and TUIC load it on their next handshakes')

    def run(self):
        while not self.stop.wait(10):
            try:
                self.tick()
            except Exception:        # keep the loop alive no matter what
                log('job error: ' + traceback.format_exc(limit=3))

    def tuic_sampler(self):
        """TUIC per-user accounting needs frequent looks at open connections (see cores.TuicMeter).
        Also samples NIC rates every 5 s so the live traffic chart already has minutes of smooth
        history the instant the admin opens the panel, even when nobody had the page open."""
        last_net = 0.0
        try:
            system.sample_net_rate()
            last_net = time.monotonic()
        except Exception:
            pass
        while not self.stop.wait(2):
            now_mono = time.monotonic()
            if now_mono - last_net >= 5.0:
                last_net = now_mono
                try:
                    system.sample_net_rate()
                except Exception:
                    pass
            try:
                s = db.settings()
                if s['setup_done'] and s['tuic_enabled'] and not cores.is_pre_restore(cores.TUIC_UNIT):
                    cores._tuic.sample(s, users={u['id'] for u in cores.active_users()})
            except Exception:
                pass

    def start(self):
        global HISTORY
        HISTORY = History()
        self._threads = [
            threading.Thread(target=notify.bot_loop, args=(self.stop, tg_command, log, tg_press), daemon=True, name='tg-bot'),
            threading.Thread(target=self.run, daemon=True, name='jobs'),
            threading.Thread(target=self.tuic_sampler, daemon=True, name='tuic-meter'),
            threading.Thread(target=cluster.loop, args=(self.stop, log), daemon=True, name='servers'),
        ]
        for t in self._threads:
            t.start()

    def stop_all(self, timeout=5):
        self.stop.set()
        cluster.sync_soon()
        deadline = time.monotonic() + timeout
        for t in self._threads:
            rem = max(0.0, deadline - time.monotonic())
            t.join(rem)
        HISTORY.save()
