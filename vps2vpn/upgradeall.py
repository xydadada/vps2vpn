"""Upgrading every server with one press (#458): the main server first, then each joined server in turn.

start() is the panel's "Upgrade all servers" button, Telegram's `/upgrade all` and `vps2vpn upgrade --all`.
The main server upgrades itself first (upgrade.start: a backup, the verified release, install.sh's snapshot and
its rollback when the new panel does not start, then upgrade.finish's check that every proxy came back). The
panel that comes up afterwards carries on (step(), from the scheduler every few seconds): it asks one joined
server at a time to upgrade (cluster.request_upgrade; that server backs itself up and checks itself the same
way, putting its previous version back by itself when the new one fails) and waits for it to answer on the new
version before the next one. The first server that fails stops the run, so a bad release never reaches the
rest. Paused, unreachable and too-old servers are left as they are and named in the result. At the end the
owner gets one message: what was upgraded, where it stopped and why.

The run lives in upgrade-state.json (key "all") beside the single-server state, so it survives the restart.
"""
import threading
import time

from . import cluster, db, paths, upgrade

NODE_ANSWER = 150              # a joined server that answered since the ask but never started: it refused
NODE_MAX = 25 * 60             # a joined server not back on the new version after this: stopped
STALE = 3 * 3600               # a run left half way (the panel was rolled back to a version without this code)
MAIN_START = 10 * 60          # `upgrade --all` from a shell: its own upgrade may take this long to be recorded as running
_lock = threading.Lock()


def state():
    st = upgrade.load().get('all')
    return st if isinstance(st, dict) else None


def active(run=None):
    run = state() if run is None else run
    return bool(run) and not run.get('ended')


def _save(run):
    upgrade.save(all=run)
    return run


def nodes_behind(s, latest):
    """Joined servers older than `latest` (paused ones included: the run names them)."""
    return [x for x in s.get('servers') or () if latest and upgrade.newer(latest, x.get('version') or '0')]


def status(s):
    """For the panel: the run (or the last one) and how many joined servers are behind."""
    latest = upgrade.load().get('latest') or ''
    return {'run': state(), 'nodes': len(s.get('servers') or ()), 'nodes_behind': len(nodes_behind(s, latest)),
            'nodes_can': sum(1 for x in nodes_behind(s, latest) if _can(x))}


def _can(x):
    return bool(x.get('enabled', True) and (x.get('upgrade') or {}).get('can'))


def start(s, log=print, why='panel'):
    """Returns (ok, key): ('started'), or why not: not_live, busy, check_failed, up_to_date, or upgrade.start's."""
    if not paths.LIVE:
        return False, 'not_live'
    with _lock:
        if active() or upgrade.running():
            return False, 'busy'
        st = upgrade.load()
        if not st.get('latest') or time.time() - st.get('checked_at', 0) > 600:
            try:
                st = upgrade.check(log)
            except (OSError, ValueError):
                return False, 'check_failed'
        latest = st.get('latest') or ''
        main_behind = upgrade.newer(latest)
        nodes = nodes_behind(s, latest)
        if not main_behind and not any(_can(x) for x in nodes):
            return False, 'up_to_date'       # none that can be upgraded from here (paused or too old ones are named)
        now = int(time.time())
        run = {'to': latest, 'at': now, 'why': why, 'phase': 'main' if main_behind else 'nodes',
               'queue': [x['id'] for x in nodes], 'results': [], 'current': None}
        if main_behind:
            _save(run)
            ok, key = upgrade.start(s, log, why='all:' + why)
            if not ok:
                last = upgrade.load().get('last') or {}
                _end(run, log, None, error='main:' + (last.get('error') if key == 'failed' and last.get('error') else key))
                return False, key
            log('upgrading every server to %s: this one first, then %d joined server(s) one by one' % (latest, len(nodes)))
            return True, 'started'
        try:
            from . import jobs
            jobs.backup()                # the main server's data, before its joined servers change
        except Exception as e:           # never a reason not to go on: each joined server backs itself up
            log('backup before upgrading the joined servers failed: %s' % e)
        _save(run)
    log('upgrading %d joined server(s) to %s one by one' % (len(nodes), latest))
    step(log)
    return True, 'started'


def _end(run, log, notify_fn, error=''):
    run.update(ended=int(time.time()), ok=not error, error=error, current=None)
    _save(run)
    if error:
        log('upgrading every server to %s stopped: %s' % (run['to'], error))
    else:
        log('upgrading every server to %s finished' % run['to'])
    if notify_fn:
        from .notify import say
        en, zh = summary(run)
        notify_fn(say(en, zh), key='upgrade-all-%s-%d' % (run['to'], run['at']), every=86400)
    return run


def summary(run):
    """One message (English, Chinese) for the owner."""
    done = [r['name'] for r in run['results'] if r.get('ok') and not r.get('main')]
    main = any(r.get('main') for r in run['results'])
    skipped = [(r['name'], r.get('skipped')) for r in run['results'] if r.get('skipped')]
    failed = [r for r in run['results'] if not r.get('ok') and not r.get('skipped')]
    left = len(run.get('queue') or ())
    zh_skip = {'paused': '已暂停', 'unreachable': '无法连接', 'old': '版本太旧，要在那台运行一次安装命令',
               'removed': '已删除'}
    if run.get('ok') and not skipped:
        en, zh = 'Every server is on vps2vpn %s' % run['to'], '全部服务器已升级到 %s' % run['to']
    elif run.get('ok'):
        en, zh = 'Upgrade to vps2vpn %s done' % run['to'], '升级到 %s 完成' % run['to']
    else:
        en, zh = 'Upgrading to %s stopped' % run['to'], '升级到 %s 停下了' % run['to']
    if failed:
        f = failed[-1]
        en += ' at %s: %s%s' % (f['name'], f.get('error') or 'failed',
                                '; it put its previous version back' if f.get('rolled_back') else '')
        zh += '：「%s」没升级成功（%s）%s' % (f['name'], f.get('error') or '失败',
                                       '，它已自动退回原来的版本' if f.get('rolled_back') else '')
    elif run.get('error', '').startswith('main:'):
        en += ': this server did not upgrade (%s); no joined server was touched' % run['error'][5:]
        zh += '：主服务器没升级成功（%s），子服务器都没动' % run['error'][5:]
    elif run.get('error'):
        en += ': ' + run['error']
        zh += '：' + run['error']
    if done or main:
        en += '\nUpgraded: ' + ', '.join((['this server'] if main else []) + done)
        zh += '\n已升级：' + '、'.join((['主服务器'] if main else []) + done)
    if skipped:
        en += '\nLeft as they are: ' + ', '.join('%s (%s)' % s for s in skipped)
        zh += '\n没动：' + '、'.join('%s（%s）' % (n, zh_skip.get(k, k)) for n, k in skipped)
    if left and not run.get('ok'):
        en += '\nNot started: %d server(s)' % left
        zh += '\n还没开始的：%d 台' % left
    if failed or left:
        zh += '\n其他服务器照常运行，用户不受影响。'
        en += '\nThe other servers keep running as before.'
    return en, zh


def _verdict(x, cur, to, now):
    """How the upgrade of joined server x (cur: the ask) went: None while it runs, else (ok, error, rolled_back)."""
    up = x.get('upgrade') or {}
    if up.get('running'):
        cur['seen'] = True
        return None
    on_new = not upgrade.newer(to, x.get('version') or '0')
    answered = x.get('last_ok', 0) > cur['at'] and not x.get('error')
    if up.get('last_to') == to and up.get('last_ok') is False and (cur['seen'] or answered):
        return False, up.get('error') or 'upgrade failed', up.get('rolled_back') is True
    if on_new and answered:
        # (a joined server keeps saying "running" until its own check after the upgrade is done)
        return True, '', False
    if answered and not on_new and now - cur['at'] > NODE_ANSWER:
        # it answers on the old version and is not upgrading: it refused (or its installer failed and put the old
        # version back, which an older vps2vpn reports only as an error)
        return False, up.get('error') or 'did not start the upgrade', bool(cur['seen'])
    if now - cur['at'] > NODE_MAX:
        return False, ('not answering since the upgrade: %s' % x['error'][:120]) if x.get('error') else \
            'not on %s after %d minutes' % (to, NODE_MAX // 60), False
    return None


def step(log=print, notify_fn=None, now=None):
    """From the scheduler: move the run on. Returns the run (None when none is running)."""
    with _lock:
        run = state()
        if not active(run):
            return None
        now = now or time.time()
        if now - run.get('moved', run.get('at', now)) > STALE and not upgrade.running():
            # left half way: the panel was put back to a version without this code, which never moved it on
            return _end(run, log, notify_fn, error='left unfinished')
        if run.get('phase') == 'main':
            if upgrade.running():
                return run
            last = upgrade.load().get('last') or {}
            this_try = last.get('to') == run['to'] and last.get('at', run['at']) >= run['at']
            if upgrade.newer(run['to']) and not this_try and now - run['at'] < MAIN_START:
                # Not running yet and no result: `vps2vpn upgrade --all` from a shell saves the run, then backs up and
                # downloads before it records its upgrade as running, and this scheduler runs in the panel's process,
                # which does not share that lock (0.2.61: the run ended at once and no joined server was upgraded).
                return run
            # the main server did not get there (or its check afterwards failed and it is being put back):
            # nothing else is touched
            if upgrade.newer(run['to']) or (last.get('to') == run['to'] and not last.get('ok')):
                return _end(run, log, notify_fn, error='main:' + (last.get('error') or 'upgrade did not finish'))
            run['results'].append({'id': '', 'name': '', 'main': True, 'ok': True})
            run.update(phase='nodes', moved=int(now))
        servers = {x['id']: x for x in db.settings().get('servers') or ()}
        cur = run.get('current')
        if cur:
            x = servers.get(cur['id'])
            if x is None:
                run['results'].append({'id': cur['id'], 'name': cur['name'], 'ok': False, 'skipped': 'removed'})
            else:
                v = _verdict(x, cur, run['to'], now)
                if v is None:
                    return _save(run)
                ok, err, rolled = v
                run['results'].append({'id': cur['id'], 'name': cur['name'], 'ok': ok, 'error': err[:200],
                                       'rolled_back': rolled, 'from': cur.get('from', '')})
                if not ok:
                    run['current'] = None
                    return _end(run, log, notify_fn, error=x['name'])
                log('joined server %s is on %s' % (x['name'], run['to']))
            run['current'] = None
        while run['queue']:
            sid = run['queue'].pop(0)
            x = servers.get(sid)
            if x is None:
                continue
            if not upgrade.newer(run['to'], x.get('version') or '0'):
                run['results'].append({'id': sid, 'name': x['name'], 'ok': True})
                continue
            why = ('paused' if not x.get('enabled', True) else 'old' if not (x.get('upgrade') or {}).get('can')
                   else 'unreachable' if x.get('error') else '')
            if not why:
                try:
                    cluster.request_upgrade(sid, run['to'])
                except (KeyError, ValueError) as e:
                    why = str(e) or 'refused'
            if why:
                run['results'].append({'id': sid, 'name': x['name'], 'ok': False, 'skipped': why})
                continue
            run['current'] = {'id': sid, 'name': x['name'], 'from': x.get('version', ''), 'at': int(now), 'seen': False}
            run['moved'] = int(now)
            log('asking joined server %s to upgrade to %s' % (x['name'], run['to']))
            return _save(run)
        return _end(run, log, notify_fn)
