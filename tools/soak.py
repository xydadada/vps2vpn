"""Soak test recorder (#430): find anything on a vps2vpn server that only grows.

Usage (on the test server, as root):  python3 soak.py [--every 60] [--hours 72] [--out soak.csv]

Every `--every` seconds it appends one CSV row: memory (RSS) and open files of the panel and the three cores
(their systemd MainPID), how often systemd restarted each by itself (NRestarts), the size of the database and its
WAL, the journal's disk use (`journalctl --disk-usage`) and the used space on /. Ctrl-C (or the end of `--hours`)
prints which columns never went down and ended higher than they started. Standard library only; it records
counts and sizes, never addresses, names or traffic, so the CSV can go into the issue as it is.
"""
import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import time

UNITS = (('panel', 'vps2vpn'), ('xray', 'vps2vpn-xray'), ('hysteria', 'vps2vpn-hysteria'), ('tuic', 'vps2vpn-tuic'))
DB = '/var/lib/vps2vpn/vps2vpn.db'


def columns():
    cols = ['time']
    for short, _ in UNITS:
        cols += ['%s_rss' % short, '%s_fds' % short, '%s_restarts' % short]
    return cols + ['db_bytes', 'wal_bytes', 'journal_bytes', 'disk_used_bytes']


def parse_show(text):
    """`systemctl show -p Id,MainPID,NRestarts a b ...` -> {unit without .service: {property: value}}."""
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


_UNITS_MULT = {'': 1, 'B': 1, 'K': 1 << 10, 'M': 1 << 20, 'G': 1 << 30, 'T': 1 << 40}


def parse_disk_usage(text):
    """`journalctl --disk-usage` ("Archived and active journals take up 56.0M in the file system.") -> bytes."""
    m = re.search(r'take up ([0-9.]+)\s*([KMGT]?)i?B?\b', text or '')
    if not m:
        return None
    return int(float(m.group(1)) * _UNITS_MULT[m.group(2)])


def proc_sample(pid, proc='/proc'):
    """(RSS bytes, open files) of one process, or (None, None) when it is gone or unreadable."""
    try:
        fds = len(os.listdir('%s/%d/fd' % (proc, pid)))
        rss = None
        with open('%s/%d/status' % (proc, pid)) as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    rss = int(line.split()[1]) * 1024
        return rss, fds
    except (OSError, ValueError, IndexError):
        return None, None


def _num(v):
    v = (v or '').strip()
    return int(v) if v.isdigit() else None


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def sample(now=None):
    row = {'time': int(now if now is not None else time.time())}
    show = parse_show(_run(['systemctl', 'show', '-p', 'Id,MainPID,NRestarts'] + [u for _, u in UNITS]))
    for short, unit in UNITS:
        props = show.get(unit, {})
        pid = _num(props.get('MainPID'))
        rss, fds = proc_sample(pid) if pid else (None, None)
        row.update({'%s_rss' % short: rss, '%s_fds' % short: fds, '%s_restarts' % short: _num(props.get('NRestarts'))})
    row['db_bytes'] = _size(DB)
    row['wal_bytes'] = _size(DB + '-wal')
    row['journal_bytes'] = parse_disk_usage(_run(['journalctl', '--disk-usage']))
    row['disk_used_bytes'] = shutil.disk_usage('/').used
    return row


def _value(v):
    if v is None or v == '':
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def only_grew(rows, cols=None):
    """[(column, first, last)] for every column that never went down between samples and ended higher than it
    started. Empty cells (a process that was not running) are skipped; at least 3 readings are needed."""
    cols = cols or [c for c in columns() if c != 'time']
    out = []
    for c in cols:
        vals = [v for v in (_value(r.get(c)) for r in rows) if v is not None]
        if len(vals) < 3 or vals[-1] <= vals[0]:
            continue
        if all(b >= a for a, b in zip(vals, vals[1:])):
            out.append((c, vals[0], vals[-1]))
    return out


def summary(rows):
    grew = only_grew(rows)
    hours = (rows[-1]['time'] - rows[0]['time']) / 3600.0 if len(rows) > 1 else 0
    lines = ['%d samples over %.1f hours.' % (len(rows), hours)]
    if not grew:
        lines.append('Nothing only grew.')
    for c, a, b in grew:
        lines.append('only grew: %-22s %d -> %d (+%d)' % (c, a, b, b - a))
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Record what a vps2vpn server uses over hours (#430).')
    ap.add_argument('--every', type=float, default=60, help='seconds between samples (default 60)')
    ap.add_argument('--hours', type=float, default=0, help='stop after this many hours (default: until Ctrl-C)')
    ap.add_argument('--out', default='soak-%s.csv' % time.strftime('%Y%m%d-%H%M%S'), help='CSV file (appended to)')
    a = ap.parse_args(argv)
    cols = columns()
    rows = []
    end = time.time() + a.hours * 3600 if a.hours > 0 else None
    new = not os.path.exists(a.out) or os.path.getsize(a.out) == 0
    print('writing %s every %g s; Ctrl-C to stop' % (a.out, a.every), flush=True)
    try:
        with open(a.out, 'a', newline='') as f:
            w = csv.DictWriter(f, fieldnames=cols)
            if new:
                w.writeheader()
            while end is None or time.time() < end:
                row = sample()
                rows.append(row)
                w.writerow({c: '' if row.get(c) is None else row[c] for c in cols})
                f.flush()
                time.sleep(a.every)
    except KeyboardInterrupt:
        pass
    if rows:
        print(summary(rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
