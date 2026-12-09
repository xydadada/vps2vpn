"""How often each proxy core crashed (#430).

systemd's NRestarts counts only the restarts its own Restart= setting made after a core exited or crashed. A
`systemctl restart` (cores.apply after a settings change, the watchdog, an upgrade) is not counted: it starts the
count again from 0. So a rise in NRestarts is a crash, never our own doing. With Restart=always and RestartSec=2 a
crashing core is back within seconds, so `systemctl is-active` (and the watchdog's "down" alert) rarely sees it.

The scheduler reads the counters every minute and keeps when each new restart was seen (the last hour) in a small
file, so the health check, also run from the command line, and the Telegram alert see the same thing.
"""
import json
import os

from . import paths, system

WINDOW = 3600        # seconds looked back
ALERT_AT = 3         # this many automatic restarts within WINDOW: the core is crash-looping
_KEEP = 50           # events kept per unit (enough to say "50+" without the file growing)


def state_file():
    return os.path.join(paths.VAR, 'core-restarts.json')


def _int(v):
    v = (v or '').strip()
    return int(v) if v.isdigit() else None       # empty or "[not set]": systemd older than 235


def parse_show(text):
    """`systemctl show -p Id,NRestarts a b` -> {unit name without .service: {property: value}}. systemctl prints
    one block of Key=value lines per unit, blocks separated by a blank line."""
    out, cur = {}, {}
    for line in (text or '').splitlines() + ['']:
        line = line.strip()
        if not line:
            if cur.get('Id'):
                name = cur['Id']
                out[name[:-len('.service')] if name.endswith('.service') else name] = cur
            cur = {}
            continue
        k, sep, v = line.partition('=')
        if sep:
            cur[k] = v
    return out


def counts(units):
    """{unit: automatic restarts since it was last started by hand, or None when unknown}. One systemctl call."""
    units = list(units)
    if not units or not paths.LIVE:
        return {u: None for u in units}
    r = system.run(['systemctl', 'show', '-p', 'Id,NRestarts'] + units, timeout=10)
    props = parse_show(r.stdout if r.returncode == 0 else '')
    return {u: _int(props.get(u, {}).get('NRestarts')) for u in units}


def record(state, now_counts, now):
    """Add one event per automatic restart seen since the last reading; drop events older than WINDOW.
    `state` is {unit: {'last': count, 'events': [time, ...]}}. Returns True when it changed."""
    changed = False
    for unit, n in now_counts.items():
        if n is None:
            continue
        st = state.setdefault(unit, {'last': None, 'events': []})
        last = st.get('last')
        if last is None:
            new = 0             # the first reading ever: these restarts happened at some unknown time
        elif n >= last:
            new = n - last
        else:
            new = n             # started by hand (or a reboot) since: the count began again from 0
        if new:
            st['events'] = (st.get('events') or []) + [now] * min(new, _KEEP)
            changed = True
        if last != n:
            st['last'] = n
            changed = True
    for st in state.values():
        events = [t for t in st.get('events') or [] if now - t < WINDOW][-_KEEP:]
        if events != st.get('events'):
            st['events'] = events
            changed = True
    return changed


def recent(state, unit, now, window=WINDOW):
    """Automatic restarts of `unit` seen within the last `window` seconds."""
    return sum(1 for t in (state.get(unit) or {}).get('events') or [] if 0 <= now - t < window)


def load():
    try:
        with open(state_file(), encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for unit, st in data.items():
        if not isinstance(st, dict):
            continue
        last = st.get('last')
        events = [t for t in st.get('events') or [] if isinstance(t, (int, float)) and not isinstance(t, bool)]
        out[unit] = {'last': last if type(last) is int and last >= 0 else None, 'events': events}
    return out


def save(state):
    paths.write_atomic(state_file(), json.dumps(state, sort_keys=True), 0o600)
