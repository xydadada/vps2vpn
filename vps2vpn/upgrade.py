"""Upgrading the server from the panel, so the owner never has to open a terminal for it.

check() asks GitHub for the newest published release (twice a day, or when the owner presses "Check for
updates"). start() downloads that release's source tarball, checks it against the release's .sha256 file (the
same check the one-line installer makes) and its .sig (the server release key's Ed25519 signature, made by the
release workflow: a file swapped on GitHub without that key is refused), unpacks it under
/var/lib/vps2vpn/upgrade-work and runs its install.sh in a transient systemd unit, so the installer outlives the
panel it restarts. install.sh does the rest exactly as it does on the command line: a snapshot of the database
and the code first, and the previous version put back by itself when the new one does not start.

The panel that comes up afterwards finishes the record (finish()): it reads the installer's exit status from
the log, tells the owner on Telegram and shows the result on the maintenance page.

State lives in a small JSON file beside the database, not in the settings: it must not travel with a backup.
"""
import hashlib
import json
import os
import re
import shutil
import tarfile
import threading
import time
import urllib.request

from . import VERSION, clientsync, netio, paths, system

REPO = 'xydadada/vps2vpn'
API = 'https://api.github.com/repos/%s/releases/latest' % REPO
DOWNLOAD = 'https://github.com/%s/releases/download/%s/%s'
STATE = paths.VAR + '/upgrade-state.json'
LOG = paths.VAR + '/upgrade.log'
WORK = paths.VAR + '/upgrade-work'
CHECK_EVERY = 12 * 3600
# The server release key: the release workflow signs each source tarball with its private half (the repository
# secret SERVER_RELEASE_SIGNING_KEY, made with tools/new_release_key.sh). Changing it means servers running a
# version with the old key cannot upgrade from the panel to a release signed with the new one: keep the key.
PUBLIC_KEY = bytes.fromhex('1cd65647cc840f728ec695648c8941742181156e181d915bc5f60f9222d63ef6')
MAX_SIG = 4096
MAX_TARBALL = 32 << 20               # the source tarball is well under 1 MB; anything this big is not ours
MAX_RUN = 30 * 60                    # an installer still running after this long is reported as stuck
TAG_RE = re.compile(r'v(\d+(?:\.\d+){1,3})')
EXIT_RE = re.compile(r'^vps2vpn-upgrade-exit=(\d+)$', re.M)
# install.sh prints where its snapshot (database, previous code and replaced cores) is: "... sudo bash <dir>/restore.sh"
SNAP_RE = re.compile(r'sudo bash (/\S+/restore\.sh)')
SNAPS = paths.VAR + '/upgrade-snapshots'
ROLLBACK_LOG = paths.VAR + '/upgrade-rollback.log'
VERIFY_WAIT = 120                    # after the installer: how long the proxies get to come back before a rollback
_lock = threading.Lock()             # one check or start at a time
_state_lock = threading.Lock()


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r'\d+', str(v or '')))


def newer(latest, current=VERSION):
    return bool(latest) and version_tuple(latest) > version_tuple(current)


def load():
    try:
        with open(STATE) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def save(**changes):
    with _state_lock:
        st = load()
        st.update(changes)
        for k in [k for k, v in changes.items() if v is None]:
            st.pop(k, None)
        paths.write_atomic(STATE, json.dumps(st), 0o600)
        return st


def _get(url, limit, timeout=20, accept='application/vnd.github+json'):
    req = urllib.request.Request(url, headers={'User-Agent': 'vps2vpn-panel', 'Accept': accept})
    with netio.urlopen(req, timeout * 3, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError('%s is larger than expected' % url)
    return data


def check(log=print):
    """Ask GitHub for the newest release. Returns the state; raises OSError/ValueError when it cannot tell."""
    with _lock:
        return _check(log)


def _check(log):
    try:
        rel = json.loads(_get(API, 1 << 20))
        if not isinstance(rel, dict) or rel.get('draft') or rel.get('prerelease'):
            raise ValueError('no published release')
        m = TAG_RE.fullmatch(str(rel.get('tag_name') or ''))
        if not m:
            raise ValueError('unexpected release tag %r' % str(rel.get('tag_name'))[:40])
    except (OSError, ValueError) as e:
        save(check_error=str(e)[:200], checked_at=int(time.time()))
        raise
    url = str(rel.get('html_url') or '')
    if not url.startswith('https://github.com/%s/releases/' % REPO):
        url = 'https://github.com/%s/releases/latest' % REPO
    if not _complete(rel, m.group(0)):
        # The release exists but its signed tarball is not attached (yet: the release workflow adds it a few
        # minutes after the tag, or it failed). Not offered until it is, so no upgrade fails on a missing file.
        if newer(m.group(1)):
            log('vps2vpn %s is published without its signed tarball yet; not offered until it has one' % m.group(1))
        return save(unsigned=m.group(1), checked_at=int(time.time()), check_error=None)
    st = save(latest=m.group(1), tag=m.group(0), notes_url=url, checked_at=int(time.time()), check_error=None,
              unsigned=None)
    if newer(st['latest']):
        log('vps2vpn %s is available (this server runs %s)' % (st['latest'], VERSION))
    return st


def _complete(rel, tag):
    """Whether release `rel` carries the tarball, its checksum and its signature."""
    name = 'vps2vpn-%s.tar.gz' % tag
    have = {str(a.get('name')) for a in rel.get('assets') or () if isinstance(a, dict)}
    return {name, name + '.sha256', name + '.sig'} <= have


def signature_ok(name, data, sig_text, public=None):
    """Whether sig_text is the release key's signature for the file `name` holding `data`. The statement signed
    is the client's (vps2vpn-update-v1, name, sha256, size); the name keeps a server tarball's signature from
    passing for any other file."""
    import base64
    import binascii
    public = PUBLIC_KEY if public is None else public
    if len(public) != 32:
        return False                     # no key built in: nothing passes (never the client's key instead)
    try:
        sig = base64.b64decode(sig_text.strip(), validate=True)
    except (binascii.Error, ValueError):
        return False
    return clientsync.ed25519_verify(public, clientsync.statement(name, hashlib.sha256(data).hexdigest(),
                                                                  len(data)), sig)


def running(st=None):
    st = load() if st is None else st
    run = st.get('running')
    return run if isinstance(run, dict) and run.get('unit') else None


def status(s=None):
    """What the panel shows: this version, the newest one, whether an upgrade runs, how the last one went."""
    st = load()
    latest = st.get('latest') or ''
    last = st.get('last') if isinstance(st.get('last'), dict) else None
    return {'current': VERSION, 'latest': latest, 'newer': newer(latest), 'checked_at': st.get('checked_at', 0),
            'check_error': st.get('check_error', ''), 'notes_url': st.get('notes_url', ''),
            'running': running(st), 'last': last, 'auto': bool((s or {}).get('auto_upgrade'))}


def _safe_extract(tgz, dest):
    """Unpack the release tarball into dest, dropping its top folder. Only plain files and folders, all inside."""
    os.makedirs(dest, exist_ok=True)
    root = os.path.realpath(dest)
    with tarfile.open(tgz, 'r:gz') as tf:
        for m in tf.getmembers():
            parts = m.name.split('/', 1)
            if len(parts) < 2 or not parts[1].strip('/'):
                continue
            rel = parts[1]
            target = os.path.realpath(os.path.join(root, rel))
            if os.path.isabs(rel) or '..' in rel.split('/') or not target.startswith(root + os.sep):
                raise ValueError('unsafe path in the release archive: %s' % m.name[:80])
            if m.isdir():
                os.makedirs(target, exist_ok=True)
            elif m.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(m)
                with src, open(target, 'wb') as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, 0o755 if m.mode & 0o100 else 0o644)
            # links and devices: the release has none, and they are never needed


def _pkg_version(init_py):
    try:
        with open(init_py) as f:
            m = re.search(r"^VERSION = ['\"]([^'\"]+)['\"]", f.read(), re.M)
        return m.group(1) if m else ''
    except OSError:
        return ''


def prepare(tag, work=WORK, get=_get):
    """Download and check release `tag`, unpacked in work/src. Returns the path of its install.sh."""
    name = 'vps2vpn-%s.tar.gz' % tag
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, mode=0o700)
    data = get(DOWNLOAD % (REPO, tag, name), MAX_TARBALL, timeout=60, accept='application/octet-stream')
    listed = get(DOWNLOAD % (REPO, tag, name + '.sha256'), 4096, accept='application/octet-stream')
    got = hashlib.sha256(data).hexdigest()
    want = ''
    for line in listed.decode('ascii', 'replace').splitlines():
        f = line.split()
        if f and (len(f) == 1 or f[-1].lstrip('*') == name):
            want = f[0].lower()
            break
    if not want or want != got:
        raise ValueError('checksum mismatch for %s (expected %s, got %s)' % (name, want or 'nothing', got))
    sig = get(DOWNLOAD % (REPO, tag, name + '.sig'), MAX_SIG, accept='application/octet-stream')
    if not signature_ok(name, data, sig.decode('ascii', 'replace')):
        raise ValueError('signature check failed for %s: not signed with the release key, not installed' % name)
    tgz = os.path.join(work, name)
    with open(tgz, 'wb') as f:
        f.write(data)
    src = os.path.join(work, 'src')
    _safe_extract(tgz, src)
    script = os.path.join(src, 'install.sh')
    have = _pkg_version(os.path.join(src, 'vps2vpn', '__init__.py'))
    if not os.path.isfile(script) or version_tuple(have) != version_tuple(tag):
        raise ValueError('the release archive does not hold vps2vpn %s' % tag)
    return script


def start(s, log=print, reinstall=False, why='panel'):
    """Upgrade to the newest release (reinstall=True: also when it is the version already running, which puts
    the cores and services back as the installer writes them). Returns (ok, message key)."""
    if not paths.LIVE:
        return False, 'not_live'
    if not shutil.which('systemd-run'):
        return False, 'no_systemd_run'
    if not _lock.acquire(blocking=False):
        return False, 'busy'
    st = {}
    try:
        if running():
            return False, 'busy'
        st = load()
        if not st.get('latest') or time.time() - st.get('checked_at', 0) > 600:
            st = _check(log)           # asked again: the owner may press the button long after the last check
        latest, tag = st.get('latest') or '', st.get('tag') or ''
        if not tag or not (newer(latest) or (reinstall and version_tuple(latest) == version_tuple(VERSION))):
            return False, 'up_to_date' if not reinstall else 'not_latest'
        try:
            from . import jobs
            jobs.backup()                     # a named backup beside install.sh's own snapshot
        except Exception as e:                # never a reason not to upgrade: install.sh snapshots anyway
            log('backup before the upgrade failed: %s' % e)
        script = prepare(tag)
        unit = 'vps2vpn-upgrade-%d' % int(time.time())
        paths.write_atomic(LOG, '', 0o600)
        cmd = ['systemd-run', '--unit=' + unit, '--collect', '--quiet', '--description=vps2vpn upgrade to ' + tag]
        if reinstall:
            # a repair (the health check's "reinstall"): every core restarts, not only the ones that changed
            cmd.append('--setenv=V2V_RESTART_ALL=1')
        cmd += ['/bin/bash', '-c', 'bash "$0" install </dev/null >"$1" 2>&1; echo "vps2vpn-upgrade-exit=$?" >>"$1"',
                script, LOG]
        r = system.run(cmd, timeout=30)
        if r.returncode != 0:
            raise RuntimeError('systemd-run failed: %s' % (r.stderr or r.stdout)[-200:])
        save(running={'unit': unit, 'from': VERSION, 'to': latest, 'at': int(time.time()), 'why': why,
                      'cores': cores_running(s)})
        log('upgrading vps2vpn %s -> %s (%s); the panel restarts on its own' % (VERSION, latest, why))
        return True, 'started'
    except (OSError, ValueError, RuntimeError) as e:
        log('upgrade could not start: %s' % e)
        save(last={'from': VERSION, 'to': st.get('latest', ''), 'ok': False,
                   'at': int(time.time()), 'error': str(e)[:300], 'log': ''})
        return False, 'failed'
    finally:
        _lock.release()


def log_tail(n=40):
    try:
        with open(LOG, errors='replace') as f:
            return '\n'.join(f.read().splitlines()[-n:])
    except OSError:
        return ''


ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')


def _installer_error(tail):
    """The first line of install.sh's last "error: ..." message (die()), without colours; '' if it printed none."""
    found = ''
    for line in ANSI_RE.sub('', tail).splitlines():
        if line.startswith('error: '):
            found = line[len('error: '):].strip()
    return found[:200]


def cores_running(s):
    """The proxy services (systemd units) enabled in settings `s` that are running now."""
    from . import cores
    units = [u for u, on in ((cores.XRAY_UNIT, s.get('reality_enabled')), (cores.HY2_UNIT, s.get('hy2_enabled')),
                             (cores.TUIC_UNIT, s.get('tuic_enabled'))) if on]
    try:
        act = system.units_active(units, max_age=0)
    except Exception:                    # never a reason not to upgrade: the check afterwards is skipped
        return []
    return [u for u in units if act.get(u)]


def _ended_at(default):
    try:
        return os.path.getmtime(LOG)
    except OSError:
        return default


def snapshot_of(tail):
    """The restore.sh of install.sh's snapshot for this upgrade, if the log names one under SNAPS."""
    found = ''
    for m in SNAP_RE.finditer(ANSI_RE.sub('', tail)):
        found = m.group(1)
    if not found:
        return ''
    real = os.path.realpath(found)
    return real if real.startswith(os.path.realpath(SNAPS) + os.sep) and os.path.isfile(real) else ''


def rollback(script, log=print):
    """Put the snapshot back (database, code and the cores it replaced: install.sh's restore.sh) in a unit of its own: it stops and
    starts this panel. Returns True once it is started."""
    if not shutil.which('systemd-run'):
        return False
    unit = 'vps2vpn-rollback-%d' % int(time.time())
    r = system.run(['systemd-run', '--unit=' + unit, '--collect', '--quiet', '--description=vps2vpn rollback',
                    '/bin/bash', '-c', 'sleep 5; bash "$0" </dev/null >"$1" 2>&1', script, ROLLBACK_LOG], timeout=30)
    if r.returncode != 0:
        log('rollback could not start: %s' % (r.stderr or r.stdout)[-200:])
        return False
    return True


def _verify(run, s, now):
    """After an upgrade that installed: the proxies that ran before it must run again. Returns None to wait,
    or [units still down] (empty: all good)."""
    before = run.get('cores')
    if not isinstance(before, list) or not before or run.get('from') == VERSION:
        return []                        # nothing to compare with (started by an older panel), or a reinstall
    act = system.units_active(before, max_age=0)
    down = [u for u in before if not act.get(u)]
    if down and now - _ended_at(now) < VERIFY_WAIT:
        return None
    return down


def finish(log=print, notify_fn=None, now=None, s=None):
    """Called by the scheduler: once the installer's unit has ended, record how it went. Returns the record.

    An upgrade whose installer succeeded is checked once more: each proxy that ran before it must run again
    within VERIFY_WAIT. If one does not, the snapshot install.sh took (database and previous code) is put back
    by itself and the upgrade counts as failed, so a release that breaks a proxy never stays on a server."""
    run = running()
    if not run:
        return None
    now = now or time.time()
    active = system.unit_active(run['unit'])
    if active and now - run.get('at', now) < MAX_RUN:
        return None
    tail = log_tail()
    m = EXIT_RE.search(tail)
    code = int(m.group(1)) if m else None
    ok = code == 0 and version_tuple(VERSION) >= version_tuple(run.get('to'))
    err = '' if ok else ('still running after %d minutes' % (MAX_RUN // 60) if active else
                         'installer exit status %s' % (code if code is not None else 'unknown'))
    why = _installer_error(tail) if not ok and not active else ''
    if why:
        err += ': ' + why                # install.sh's own reason, e.g. "the new version failed to start, ..."
    script = ''
    if ok:
        if s is None:
            from . import db
            s = db.settings()
        down = _verify(run, s, now)
        if down is None:
            return None                  # the proxies are still coming up
        if down:
            ok = False
            script = snapshot_of(tail)
            err = '%s did not start after the upgrade; %s' % (
                ', '.join(down), 'the previous version and its data are put back' if script else
                'no snapshot to put back, still on %s' % VERSION)
    rec = {'from': run.get('from', ''), 'to': run.get('to', ''), 'ok': ok, 'at': int(now), 'error': err,
           'log': '' if ok else tail[-4000:], 'why': run.get('why', ''), 'rolled_back': bool(script)}
    save(running=None, last=rec)
    shutil.rmtree(WORK, ignore_errors=True)
    if ok:
        log('upgrade finished: vps2vpn %s -> %s' % (rec['from'], VERSION))
    else:
        log('upgrade to %s failed (%s); vps2vpn %s is running' % (rec['to'], err, VERSION))
    if notify_fn and not str(rec['why']).startswith('all'):   # an "upgrade every server" run sends one summary
        from .notify import say
        if ok:
            notify_fn(say('vps2vpn upgraded %s -> %s' % (rec['from'], VERSION), '已升级到 %s（原来是 %s）' % (VERSION, rec['from'])),
                      key='upgrade-done-' + VERSION, every=86400)
        elif script:
            notify_fn(say('vps2vpn %s: %s; putting %s back by itself' % (rec['to'], err.split(';')[0], rec['from']),
                          '升级到 %s 后 %s 没能启动，正在自动退回 %s（数据一起退回到升级前）' % (rec['to'], err.split(' did not')[0], rec['from'])),
                      key='upgrade-failed-' + str(rec['to']), every=86400)
        elif not ok:
            notify_fn(say('vps2vpn upgrade to %s failed; still on %s (see Health & upkeep in the panel)' % (rec['to'], VERSION),
                          '升级到 %s 失败，仍在运行 %s，详情见面板「体检与维护」' % (rec['to'], VERSION)),
                      key='upgrade-failed-' + str(rec['to']), every=86400)
    if script and not rollback(script, log):  # last: it stops this panel a few seconds later
        rec = dict(rec, rolled_back=False, error=err.split(';')[0] + '; the rollback did not start, still on ' + VERSION)
        save(last=rec)
    return rec


def quiet_hour(points, hour_of, default=4):
    """The hour of the day with the least traffic in the last day's history (points: [ts, cpu, mem, rx, tx]).
    Needs most of a day of samples; until then `default` (4 a.m.)."""
    sums, counts = {}, {}
    for p in points or ():
        try:
            rate = (p[3] or 0) + (p[4] or 0)
            h = hour_of(p[0])
        except (TypeError, IndexError, ValueError):
            continue
        sums[h] = sums.get(h, 0) + rate
        counts[h] = counts.get(h, 0) + 1
    if len(counts) < 18:
        return default
    return min(sums, key=lambda h: (sums[h] / counts[h], h))


def auto_due(s, st, hour_now, quiet):
    """Automatic upgrades (setting auto_upgrade): a newer release for this server or one of its joined servers,
    in the quietest hour, tried once per version."""
    latest = st.get('latest') or ''
    behind = newer(latest) or any(newer(latest, x.get('version') or '0') for x in s.get('servers') or ()
                                  if x.get('enabled', True) and (x.get('upgrade') or {}).get('can'))
    run_all = st.get('all') if isinstance(st.get('all'), dict) else {}
    if not s.get('auto_upgrade') or not behind or running(st) or (run_all and not run_all.get('ended')):
        return False
    if st.get('auto_tried') == latest:
        return False
    return hour_now == quiet
