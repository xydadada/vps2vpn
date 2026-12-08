"""Per-account speed limits with the kernel's traffic control, for the official (unpatched) cores.

How a limited account's traffic is found: Xray (Reality) and sing-box (TUIC) send that account's outgoing
connections with a socket mark of its own (MARK | user id). Upload leaves through the network card with that
mark, so an HTB class per account on the card's egress holds it to its speed. Download comes back on the same
connections: an nft rule copies the mark into the connection's conntrack entry, and the card's ingress restores
it (act_connmark) and redirects marked packets to an ifb device with the same per-account classes. Unmarked
traffic (everyone else) passes untouched.

Hysteria 2 has no per-user outbound settings, so a limited account is simply not served over Hysteria while
limits work here: the apps switch to Reality or TUIC. Where the kernel lacks these modules (OpenVZ/LXC and
other containers), limits are reported as unavailable and nothing is changed.
"""
import math
import os
import re
import shutil
import subprocess
import threading

from . import paths

MARK = 0x56000000           # high byte names our marks; the low 24 bits are the user id
MARK_MASK = 0xff000000
IFB = 'v2vifb0'
NFT_TABLE = 'vps2vpn_shape'
_ROOT = '1a5'               # our HTB handle on the card and on the ifb device

_lock = threading.Lock()
_state = {'applied': None, 'dev': '', 'error': '', 'available': None}


def markable(uid):
    """An account id that fits in the low 24 bits of a mark. A restored backup may carry larger ids (up to
    2^63 - 1); cutting them down would give two accounts one mark, so one class, and break both limits."""
    return type(uid) is int and 0 < uid <= 0xffffff


def mark(uid):
    if not markable(uid):
        raise ValueError('account id %r does not fit in a mark' % (uid,))
    return MARK | uid


def _run(cmd, stdin=None, timeout=15):
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or '') + (r.stderr or '')
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def default_dev():
    for target in ('1.1.1.1', '2606:4700:4700::1111'):
        code, out = _run(['ip', '-o', 'route', 'get', target], timeout=5)
        if code == 0:
            words = out.split()
            if 'dev' in words and words.index('dev') + 1 < len(words):
                return words[words.index('dev') + 1]
    return ''


def available():
    """Whether limits can be enforced on this machine (tools, an ifb device and HTB). Cached."""
    if not paths.LIVE:
        return False
    with _lock:
        if _state['available'] is not None:
            return _state['available']
        ok = all(shutil.which(t) for t in ('tc', 'ip', 'nft'))
        if ok:
            # A probe device of this process's own: `vps2vpn doctor` runs beside the panel, and probing with
            # v2vifb0 itself could delete the live one the panel had just set up.
            probe = 'v2vprobe%d' % (os.getpid() % 10000000)
            code, _ = _run(['ip', 'link', 'add', probe, 'type', 'ifb'])
            code2, _ = _run(['ip', 'link', 'show', probe])
            ok = code2 == 0
            if ok and code == 0:
                _run(['ip', 'link', 'del', probe])
        _state['available'] = ok
        if not ok:
            _state['error'] = 'tc/ifb not available on this kernel'
        return ok


_unit_mark_cache = {}


def _unit_can_mark(name):
    """The core's unit grants CAP_NET_ADMIN (installs before 0.2.17 do not until install.sh runs again):
    without it Xray/sing-box could not set the mark and a limited account's connections would fail."""
    path = paths._root + '/etc/systemd/system/%s.service' % name
    try:
        st = os.stat(path)
    except OSError:
        return False
    stamp = (path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _lock:
        cached = _unit_mark_cache.get(stamp)
    if cached is not None:
        return cached
    try:
        with open(path, encoding='utf-8') as f:
            ok = 'CAP_NET_ADMIN' in f.read()
    except OSError:
        return False
    with _lock:
        if len(_unit_mark_cache) >= 16:
            _unit_mark_cache.clear()
        _unit_mark_cache[stamp] = ok
    return ok


def active():
    """Limits are enforced here: the cores mark limited accounts and Hysteria leaves them out."""
    return available() and _unit_can_mark('vps2vpn-xray') and _unit_can_mark('vps2vpn-tuic')


def status():
    with _lock:
        state = {'available': bool(_state['available']), 'dev': _state['dev'], 'error': _state['error'],
                 'limited': len(_state['applied'] or {})}
    state['active'] = active()
    return state


def _kbit(mbps):
    return max(8, int(round(float(mbps) * 1000)))


def script(dev, limits):
    """tc -batch text for {uid: mbps} (both directions); '' when there is nothing to limit."""
    lines = []
    for d in (dev, IFB):
        default_qdisc = 'fq' if d == dev else 'fq_codel'
        lines += ['qdisc add dev %s root handle %s: htb default 1' % (d, _ROOT),
                  'class add dev %s parent %s: classid %s:1 htb rate 100gbit quantum 200000' % (d, _ROOT, _ROOT),
                  'qdisc add dev %s parent %s:1 %s' % (d, _ROOT, default_qdisc)]
        for i, uid in enumerate(sorted(limits), 16):
            rate = _kbit(limits[uid])
            minor = '%x' % i
            lines += ['class add dev %s parent %s: classid %s:%s htb rate %dkbit ceil %dkbit quantum 1514'
                      % (d, _ROOT, _ROOT, minor, rate, rate),
                      'qdisc add dev %s parent %s:%s fq_codel' % (d, _ROOT, minor),
                      'filter add dev %s parent %s: protocol all prio 1 handle 0x%x fw classid %s:%s'
                      % (d, _ROOT, mark(uid), _ROOT, minor)]
    lines += ['qdisc add dev %s handle ffff: ingress' % dev,
              # restore the connection's mark on the way in, then send only our marked packets to the ifb device
              'filter add dev %s parent ffff: protocol all prio 1 u32 match u32 0 0 action connmark continue' % dev,
              'filter add dev %s parent ffff: protocol all prio 2 handle 0x%x/0x%x fw action mirred egress redirect dev %s'
              % (dev, MARK, MARK_MASK, IFB)]
    return '\n'.join(lines) + '\n'


NFT_RULES = ('table inet %s\ndelete table inet %s\ntable inet %s {\n'
             ' chain out { type filter hook output priority mangle; policy accept;\n'
             '  meta mark & 0x%x == 0x%x ct mark set meta mark\n }\n}\n'
             % (NFT_TABLE, NFT_TABLE, NFT_TABLE, MARK_MASK, MARK))


def _teardown(dev):
    # only qdiscs we set up: a root or ingress qdisc someone else put on the card stays
    if dev:
        mine = _ours(dev)
        if mine:
            _run(['tc', 'qdisc', 'del', 'dev', dev, 'root'])
        code, out = _run(['tc', 'filter', 'show', 'dev', dev, 'parent', 'ffff:'])
        # ours: it redirects to our ifb device. With our root qdisc also there, an ingress that a batch left
        # empty or with only its connmark step (failed before the redirect) is ours too.
        leftover = not out.strip() or ('connmark' in out and 'mirred' not in out)
        # Our redirect also carries our mark as its handle: once the ifb device is gone, tc shows its target
        # as "device *", and a rebuild would fail on the ingress qdisc left behind ("Exclusivity flag on").
        our_mark = 'handle 0x%x/0x%x' % (MARK, MARK_MASK) in out
        if code == 0 and (IFB in out or our_mark or (mine and leftover)):
            _run(['tc', 'qdisc', 'del', 'dev', dev, 'ingress'])
    _run(['ip', 'link', 'del', IFB])
    _run(['nft', 'delete', 'table', 'inet', NFT_TABLE])


def _ours(dev):
    code, out = _run(['tc', 'qdisc', 'show', 'dev', dev])
    return code == 0 and ('htb %s:' % _ROOT) in out


_RATE = re.compile(r'\brate (\d+(?:\.\d+)?)([KMG]?)bit\b')
_CEIL = re.compile(r'\bceil (\d+(?:\.\d+)?)([KMG]?)bit\b')
_SCALE = {'': 0.001, 'K': 1, 'M': 1000, 'G': 1000000}


def _kbit_of(match):
    return float(match.group(1)) * _SCALE[match.group(2)] if match else None


def _classes(dev):
    """{minor: (rate kbit, ceil kbit)} of our HTB classes on dev, or None when tc cannot say."""
    code, out = _run(['tc', 'class', 'show', 'dev', dev])
    if code != 0:
        return None
    found = {}
    for line in out.splitlines():
        m = re.match(r'\s*class htb %s:([0-9a-f]+) ' % _ROOT, line)
        if m:
            found[m.group(1)] = (_kbit_of(_RATE.search(line)), _kbit_of(_CEIL.search(line)))
    return found


def _fw_filters(dev):
    """{mark: minor} of the fw filters under our root on dev, or None when tc cannot say."""
    code, out = _run(['tc', 'filter', 'show', 'dev', dev, 'parent', '%s:' % _ROOT])
    if code != 0:
        return None
    return {int(m.group(1), 16): m.group(2)
            for m in re.finditer(r'handle (0x[0-9a-f]+) classid %s:([0-9a-f]+)' % _ROOT, out)}


def _close(a, b):
    return a is not None and abs(a - b) <= max(1.0, b * 0.01)        # tc rounds what it prints


def _accounts_hold(dev, limits):
    """Each limited account still has its class at its rate on dev, and its mark still leads there."""
    classes, filters = _classes(dev), _fw_filters(dev)
    if classes is None or filters is None:
        return False
    for i, uid in enumerate(sorted(limits), 16):
        minor, rate = '%x' % i, _kbit(limits[uid])
        got = classes.get(minor)
        if not got or not _close(got[0], rate) or not _close(got[1], rate) or filters.get(mark(uid)) != minor:
            return False
    return True


def intact(dev, limits=None):
    """Every piece of the limits is in place: our classes on the card (upload) and on the ifb device (download),
    the ifb device up, the card's ingress (connmark, then the redirect to it), and the nft rule that keeps the
    mark on the connection. A firewall reload (`nft flush ruleset`) or a lost ifb device leaves the card's
    classes alone but stops every download limit, so the card alone says too little. Given the {uid: mbps}
    plan, each account's class, rate and mark are checked on both devices too: a class or filter that went
    missing, or a rate someone changed, leaves the root in place but that account unlimited."""
    if not dev or not _ours(dev) or not _ours(IFB):
        return False
    code, out = _run(['ip', '-o', 'link', 'show', 'dev', IFB])
    if code != 0 or not re.search(r'<[^>]*\bUP\b[^>]*>', out):          # the UP flag, not LOWER_UP
        return False
    code, out = _run(['tc', 'filter', 'show', 'dev', dev, 'parent', 'ffff:'])
    if code != 0 or 'mirred' not in out or IFB not in out:
        return False
    if limits is not None and 'connmark' not in out:
        return False
    code, out = _run(['nft', 'list', 'table', 'inet', NFT_TABLE])
    if code != 0:
        return False
    if limits is None:
        return True
    if 'ct mark set meta mark' not in out:
        return False
    return all(_accounts_hold(d, limits) for d in (dev, IFB))


def apply(limits, log=print, force=False):
    """Make the kernel hold each {uid: mbps} account to its speed. Idempotent; returns True when it holds."""
    limits = {int(k): float(v) for k, v in limits.items()
              if type(v) in (int, float) and math.isfinite(v) and 0 < v <= 100000 and markable(int(k))}
    if not available():
        return not limits
    with _lock:
        dev = default_dev()
        same = (_state['applied'] == limits and _state['dev'] == dev)
        if same and not force and (not limits or intact(dev, limits)):
            return True
        old_dev = _state['dev']
        if old_dev and old_dev != dev:
            _teardown(old_dev)
        if not limits:
            if _state['applied'] or force or (dev and _ours(dev)):
                _teardown(dev)
            _state.update(applied={}, dev=dev, error='')
            return True
        if not dev:
            _state['error'] = 'no default network interface'
            return False
        _teardown(dev)
        steps = [(['ip', 'link', 'add', IFB, 'type', 'ifb'], None), (['ip', 'link', 'set', IFB, 'up'], None),
                 (['nft', '-f', '-'], NFT_RULES), (['tc', '-batch', '-'], script(dev, limits))]
        for cmd, stdin in steps:
            code, out = _run(cmd, stdin)
            if code != 0 and not (cmd[:3] == ['ip', 'link', 'add'] and 'exists' in out):
                _teardown(dev)
                _state.update(applied=None, dev=dev, error=(' '.join(cmd[:2]) + ': ' + out.strip())[:300])
                log('speed limits could not be applied: %s' % _state['error'])
                return False
        _state.update(applied=limits, dev=dev, error='')
        log('speed limits: %s' % ', '.join('u%d %g Mbps' % (k, v) for k, v in sorted(limits.items())))
        return True


def clear(log=print):
    with _lock:
        dev = _state['dev'] or default_dev()
    if available():
        apply({}, log, force=True)
    return dev
