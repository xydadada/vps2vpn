"""Talking to the operating system: services, kernel tuning, port hopping, firewall, health."""
import collections
import ipaddress
import json
import math
import os
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import threading
import time

from . import netio, paths


def run(cmd, check=False, timeout=60):
    if not paths.LIVE:
        return subprocess.CompletedProcess(cmd, 0, '', '')
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except OSError as e:        # not installed (minimal images lack modprobe, sysctl, ss...): a failed command
        r = subprocess.CompletedProcess(cmd, 127, '', '%s: %s' % (cmd[0], e.strerror or e))
    if check and r.returncode != 0:
        raise RuntimeError('%s failed: %s' % (' '.join(cmd), (r.stderr or r.stdout)[-300:]))
    return r


_UNIT_MUTATE_VERBS = frozenset((
    'start', 'stop', 'restart', 'reload', 'reload-or-restart', 'try-restart',
    'enable', 'disable', 'reset-failed', 'daemon-reload', 'mask', 'unmask',
))
_unit_active_lock = threading.Lock()
_unit_active_cache = {}


def invalidate_unit_cache(units=None):
    with _unit_active_lock:
        if units is None:
            _unit_active_cache.clear()
        else:
            for u in units:
                _unit_active_cache.pop(u, None)


def systemctl(*args):
    r = run(['systemctl'] + list(args))
    if args and args[0] in _UNIT_MUTATE_VERBS:
        targets = [a for a in args[1:] if isinstance(a, str) and not a.startswith('-')]
        invalidate_unit_cache(targets if targets and args[0] != 'daemon-reload' else None)
    return r


def unit_active(unit):
    if not paths.LIVE:
        return None
    return run(['systemctl', 'is-active', unit]).stdout.strip() == 'active'


_ORIG_UNIT_ACTIVE = unit_active


def units_active(units, max_age=2.0):
    """Query active state for multiple units in one `systemctl is-active` call, with short TTL caching."""
    ordered = list(dict.fromkeys(units))
    if not ordered:
        return {}
    if unit_active is not _ORIG_UNIT_ACTIVE:
        return {u: unit_active(u) for u in ordered}
    if not paths.LIVE:
        return {u: None for u in ordered}
    now = time.monotonic()
    out = {}
    missing = []
    if max_age > 0:
        with _unit_active_lock:
            for u in ordered:
                cached = _unit_active_cache.get(u)
                if cached is not None and now - cached[0] < max_age:
                    out[u] = cached[1]
                else:
                    missing.append(u)
    else:
        missing = ordered
    if not missing:
        return out
    r = run(['systemctl', 'is-active'] + missing)
    lines = r.stdout.splitlines()
    if len(lines) == len(missing):
        ts = time.monotonic()
        with _unit_active_lock:
            for u, line in zip(missing, lines):
                active = line.strip() == 'active'
                out[u] = active
                _unit_active_cache[u] = (ts, active)
        return out
    for u in missing:
        active = unit_active(u)
        out[u] = active
        with _unit_active_lock:
            _unit_active_cache[u] = (time.monotonic(), active)
    return out


# --- kernel network tuning ----------------------------------------------------------
CGROUP_MEMORY_LIMITS = ('/sys/fs/cgroup/memory.max',                       # cgroup v2 (a container's own root)
                        '/sys/fs/cgroup/memory/memory.limit_in_bytes')     # cgroup v1


def _cgroup_limit_mb(files=CGROUP_MEMORY_LIMITS):
    """A container's memory limit in MB, or None. "max" or a huge v1 value means no limit."""
    for name in files:
        try:
            with open(name) as f:
                raw = f.read().strip()
        except OSError:
            continue
        if raw.isdigit() and 0 < int(raw) < (1 << 50):
            return int(raw) >> 20
    return None


def mem_total_mb():
    """Memory this server may really use: the host's RAM, or a container's limit when that is smaller
    (inside a container /proc/meminfo shows the whole host)."""
    try:
        with open('/proc/meminfo') as f:
            total = int(re.search(r'MemTotal:\s+(\d+)', f.read()).group(1)) // 1024
    except (OSError, AttributeError):
        total = 1024
    limit = _cgroup_limit_mb()
    return max(64, min(total, limit)) if limit else total


def sysctl_text(mem_mb=None):
    """BBR + fq, and socket buffers big enough for long, fast routes, scaled to the machine's memory.

    Buffer ceiling ~ bandwidth x round-trip time: 1 Gbit/s over 250 ms needs ~32 MB per connection.
    Small VPSes get smaller ceilings so a burst of connections cannot exhaust memory.
    """
    mem_mb = mem_mb or mem_total_mb()
    if mem_mb >= 3500:
        cap, default_buf = 64 << 20, 1 << 20
    elif mem_mb >= 1800:
        cap, default_buf = 32 << 20, 1 << 20
    elif mem_mb >= 900:
        cap, default_buf = 16 << 20, 512 << 10
    else:
        cap, default_buf = 8 << 20, 256 << 10
    try:
        page_size = os.sysconf('SC_PAGE_SIZE')
    except (AttributeError, ValueError, OSError):
        page_size = 4096
    pages = (mem_mb << 20) // max(4096, page_size)
    lines = {
        'net.core.default_qdisc': 'fq',
        'net.ipv4.tcp_congestion_control': 'bbr',
        'net.core.rmem_max': cap, 'net.core.wmem_max': cap,
        'net.core.rmem_default': default_buf, 'net.core.wmem_default': default_buf,
        'net.core.optmem_max': 65536,           # ancillary cmsg buffer for QUIC GSO/GRO + ECN
        'net.ipv4.tcp_rmem': '4096 131072 %d' % cap,
        'net.ipv4.tcp_wmem': '4096 65536 %d' % cap,
        'net.ipv4.udp_rmem_min': 16384, 'net.ipv4.udp_wmem_min': 16384,
        # Total TCP memory: at most ~1/4 of RAM under pressure.
        'net.ipv4.tcp_mem': '%d %d %d' % (pages // 16, pages // 8, pages // 4),
        'net.ipv4.udp_mem': '%d %d %d' % (pages // 16, pages // 8, pages // 4),
        'net.ipv4.tcp_notsent_lowat': 131072,   # less queueing delay inside the server
        'net.ipv4.tcp_slow_start_after_idle': 0,
        'net.ipv4.tcp_window_scaling': 1,
        'net.ipv4.tcp_sack': 1,
        'net.ipv4.tcp_mtu_probing': 1,          # survive paths that drop large packets
        'net.ipv4.tcp_fastopen': 3,
        'net.ipv4.tcp_fin_timeout': 15,
        'net.ipv4.tcp_keepalive_time': 300, 'net.ipv4.tcp_keepalive_intvl': 30, 'net.ipv4.tcp_keepalive_probes': 5,
        'net.ipv4.tcp_max_syn_backlog': 8192, 'net.core.somaxconn': 8192,
        'net.core.netdev_max_backlog': 16384,
        'net.ipv4.ip_local_port_range': '10240 65000',
        'net.ipv4.tcp_tw_reuse': 1,
        'fs.file-max': 1048576,
    }
    head = '# Written by vps2vpn. Delete this file and reboot to undo.\n'
    return head + ''.join('%s = %s\n' % kv for kv in lines.items())


def tune_network(enabled=True):
    if not paths.LIVE:
        return 'skipped (not running as root on Linux)'
    if not enabled:
        for p in (paths.SYSCTL_FILE, paths.MODULES_FILE):
            try:
                os.unlink(p)
            except OSError:
                pass
        return 'off'
    run(['modprobe', 'tcp_bbr'])
    run(['modprobe', 'sch_fq'])
    # Load the modules at boot too, before systemd-sysctl applies tcp_congestion_control = bbr.
    try:
        paths.write_atomic(paths.MODULES_FILE, 'tcp_bbr\nsch_fq\n', 0o644)
    except OSError:
        pass
    paths.write_atomic(paths.SYSCTL_FILE, sysctl_text(), 0o644)
    r = run(['sysctl', '-p', paths.SYSCTL_FILE])
    apply_live_fq()
    return 'ok' if r.returncode == 0 else 'partial: ' + (r.stderr or '')[-200:]


def bbr_active():
    try:
        with open('/proc/sys/net/ipv4/tcp_congestion_control') as f:
            return f.read().strip() == 'bbr'
    except OSError:
        return None


_STOCK_QDISCS = frozenset({'pfifo_fast', 'fq_codel', 'sfq'})
_QDISC_ROOT_RE = re.compile(r'^qdisc\s+(\S+)\s+([0-9a-fA-F]+:)\s+root\b')
_QDISC_CHILD_RE = re.compile(r'^qdisc\s+(\S+)\s+[0-9a-fA-F]+:\s+parent\s+(\S+)\b')


def default_dev():
    for target in ('1.1.1.1', '2606:4700:4700::1111'):
        r = run(['ip', '-o', 'route', 'get', target], timeout=5)
        if r.returncode == 0:
            m = re.search(r'\bdev\s+(\S+)', r.stdout)
            if m:
                return m.group(1)
    return ''


def parse_live_qdisc(text):
    root, handle, raw_children = '', '', []
    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        if not root:
            mr = _QDISC_ROOT_RE.match(line)
            if mr:
                root, handle = mr.group(1), mr.group(2)
                continue
        mc = _QDISC_CHILD_RE.match(line)
        if mc:
            raw_children.append((mc.group(2), mc.group(1)))
    if not root:
        return None
    h_low = handle.lower()
    leaves = []
    for parent, kind in raw_children:
        p_low = parent.lower()
        if kind in ('ingress', 'clsact') or p_low.startswith('ffff:'):
            continue
        if h_low == '0:':
            if not (p_low.startswith(':') or p_low.startswith('0:')):
                continue
        elif not p_low.startswith(h_low):
            continue
        leaves.append((parent, kind))
    return {
        'root': root,
        'handle': handle,
        'shaper': (root == 'htb' and h_low == '1a5:'),
        'leaves': leaves,
    }


def live_qdisc(dev=None):
    if not paths.LIVE:
        return None
    d = dev or default_dev()
    if not d or not shutil.which('tc'):
        return None
    r = run(['tc', 'qdisc', 'show', 'dev', d], timeout=5)
    if r.returncode != 0:
        return None
    info = parse_live_qdisc(r.stdout)
    if info is not None:
        info['dev'] = d
    return info


def apply_live_fq(dev=None):
    """Switch the active default NIC from a stock qdisc to fq immediately so BBR pacing works without rebooting."""
    if not paths.LIVE:
        return 'skipped'
    info = live_qdisc(dev)
    if not info:
        return 'skipped'
    if info['shaper']:
        return 'shaper'
    d = info['dev']
    if info['root'] == 'fq':
        return 'ok'
    if info['root'] in _STOCK_QDISCS:
        r = run(['tc', 'qdisc', 'replace', 'dev', d, 'root', 'fq'], timeout=5)
        return 'ok' if r.returncode == 0 else 'failed'
    if info['root'] == 'mq':
        targets = [parent for parent, kind in info['leaves'] if kind in _STOCK_QDISCS]
        if not targets:
            return 'ok' if any(kind == 'fq' for _, kind in info['leaves']) else 'kept'
        has_custom_leaf = any(kind not in _STOCK_QDISCS and kind != 'fq' for _, kind in info['leaves'])
        if not has_custom_leaf:
            if info['handle'] == '0:':
                r = run(['tc', 'qdisc', 'replace', 'dev', d, 'root', 'mq'], timeout=5)
                if r.returncode == 0:
                    after = live_qdisc(d)
                    if not after or not any(kind in _STOCK_QDISCS for _, kind in after['leaves']):
                        return 'ok'
            r_fq = run(['tc', 'qdisc', 'replace', 'dev', d, 'root', 'fq'], timeout=5)
            if r_fq.returncode != 0:
                return 'failed'
            run(['tc', 'qdisc', 'replace', 'dev', d, 'root', 'mq'], timeout=5)
            after = live_qdisc(d)
            if not after or after['root'] == 'fq' or not any(kind in _STOCK_QDISCS for _, kind in after['leaves']):
                return 'ok'
            targets = [parent for parent, kind in after['leaves']
                       if kind in _STOCK_QDISCS and not parent.startswith(':')]
            if not targets:
                return 'failed'
        elif info['handle'] == '0:':
            return 'kept'
        ok = True
        for parent in targets:
            if run(['tc', 'qdisc', 'replace', 'dev', d, 'parent', parent, 'fq'], timeout=5).returncode != 0:
                ok = False
        return 'ok' if ok else 'partial'
    return 'kept'


# --- UDP port hopping for Hysteria 2 ----------------------------------------------
NFT_TABLE = 'vps2vpn'


def parse_range(text):
    m = re.fullmatch(r'\s*(\d{1,5})\s*[-:]\s*(\d{1,5})\s*', text or '')
    if not m:
        raise ValueError('port range must look like 20000-40000')
    a, b = int(m.group(1)), int(m.group(2))
    if not (1024 <= a < b <= 65535):
        raise ValueError('port range must be inside 1024-65535')
    return a, b


def nft_rules(s):
    """One nft transaction that (re)creates our table: `table` makes sure it exists so `delete` cannot fail,
    then the fresh definition. Applied atomically by `nft -f`, and the same file is loaded at boot."""
    a, b = parse_range(s['hy2_hop_range'])
    return ('table inet %s\n'
            'delete table inet %s\n'
            'table inet %s {\n'
            ' chain prerouting {\n'
            '  type nat hook prerouting priority dstnat; policy accept;\n'
            # Only packets for this machine: a container's or VPN peer's own UDP to such a port passes on.
            '  iifname != "lo" fib daddr type local udp dport %d-%d redirect to :%d\n'
            ' }\n'
            '}\n') % (NFT_TABLE, NFT_TABLE, NFT_TABLE, a, b, s['hy2_port'])


def nft_unit_text(nft_bin):
    return ('[Unit]\n'
            'Description=vps2vpn UDP port hopping rules\n'
            'After=network-pre.target nftables.service\n'
            'Wants=network-pre.target\n'
            'ConditionPathExists=%s\n'
            '\n'
            '[Service]\n'
            'Type=oneshot\n'
            'RemainAfterExit=yes\n'
            'ExecStart=%s -f %s\n'
            '\n'
            '[Install]\n'
            'WantedBy=multi-user.target\n') % (paths.NFT_FILE, nft_bin, paths.NFT_FILE)


def _persist_hopping(rules_text, rules_file=None, unit_file=None, unit=None, start=False):
    """Best effort: keep the rules across reboots (kernel nft state is lost on reboot)."""
    rules_file, unit_file = rules_file or paths.NFT_FILE, unit_file or paths.NFT_UNIT
    try:
        # nft rules are read by root/systemd; avoid world-readable files in /etc/vps2vpn.
        paths.write_atomic(rules_file, rules_text, 0o600)
        unit = unit or nft_unit_text(shutil.which('nft') or '/usr/sbin/nft')
        try:
            with open(unit_file, encoding='utf-8') as f:
                same = f.read() == unit
        except OSError:
            same = False
        if not same:
            paths.write_atomic(unit_file, unit, 0o644)
            run(['systemctl', 'daemon-reload'], timeout=30)
        # start=True: also mark the boot unit active now (it only reloads the rules just loaded), so
        # `systemctl is-active` is right before the first reboot
        run(['systemctl', 'enable'] + (['--now'] if start else []) + [os.path.basename(unit_file)], timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def _unpersist_hopping():
    try:
        if os.path.exists(paths.NFT_UNIT):
            run(['systemctl', 'disable', os.path.basename(paths.NFT_UNIT)], timeout=30)
        for p in (paths.NFT_FILE, paths.NFT_UNIT):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass
    except (OSError, subprocess.SubprocessError):
        pass


_hopping_failed = False     # port hopping is on, but its kernel rule could not be installed


def port_hopping(s):
    """Clients pick random UDP ports in the range; the kernel sends them all to Hysteria.
    Returns None (not a live server), 'off', 'ok' or 'failed: <why>'."""
    global _hopping_failed
    if not paths.LIVE:
        return None
    wanted = bool(s['hy2_enabled'] and s['hy2_hop'])
    if not shutil.which('nft'):
        _hopping_failed = wanted
        return 'failed: nft is not installed' if wanted else None
    if not wanted:
        run(['nft', 'delete', 'table', 'inet', NFT_TABLE], timeout=15)
        _unpersist_hopping()
        _hopping_failed = False
        return 'off'
    # Atomic replace in one nft transaction (avoids packet-drop window between delete and recreate).
    script = nft_rules(s)
    try:
        r = subprocess.run(['nft', '-f', '-'], input=script, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as e:
        _hopping_failed = True
        return 'failed: %s' % e
    if r.returncode != 0:
        _hopping_failed = True
        return 'failed: ' + r.stderr[-200:]
    _persist_hopping(script)
    _hopping_failed = False
    return 'ok'


# --- egress filter for the cores (#313) ---------------------------------------------------------------
# The REALITY target and the Hysteria masquerade are dialled by the cores through the system resolver, so a
# camouflage name that later resolves to a private address (DNS rebinding) would make a core connect inside the
# server's own network. The kernel refuses new connections from the cores' user to such addresses instead.
EGRESS_TABLE = 'vps2vpn_egress'
CORE_USER = 'vps2vpn'
EGRESS_V4 = ('0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16', '172.16.0.0/12',
             '192.0.0.0/24', '192.0.2.0/24', '192.168.0.0/16', '198.18.0.0/15', '198.51.100.0/24',
             '203.0.113.0/24', '224.0.0.0/3')      # 224/3: multicast, reserved and broadcast
# Not 64:ff9b::/96: on an IPv6-only host with NAT64 that is how the cores reach the IPv4 internet.
EGRESS_V6 = ('::/127', '::ffff:0:0/96', '100::/64', '2001:db8::/32', 'fc00::/7', 'fe80::/10', 'ff00::/8')

_egress_failed = False


def system_resolvers(path='/etc/resolv.conf'):
    """The nameserver addresses the cores' system lookups go to (at most 3 are used by libc / Go)."""
    out = []
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == 'nameserver':
                    try:
                        ip = ipaddress.ip_address(parts[1].split('%')[0])
                    except ValueError:
                        continue
                    if str(ip) not in out:
                        out.append(str(ip))
    except OSError:
        pass
    return out[:3]


def egress_rules(s, uid, resolvers):
    """nft script: the cores' user (uid) may not open new connections to private / special addresses, except
    the loopback ports they need (the panel's Hysteria auth, their own stats/API) and DNS to the system
    resolver (127.0.0.53, or 169.254.169.254 on some clouds). Atomic replace, like nft_rules()."""
    ports = sorted({int(p) for p in (s.get('hy2_auth_port') or 10088, s.get('traffic_api_port'),
                                     s.get('hy2_stats_port'), s.get('tuic_api_port')) if p})
    lines = [' chain output {',
             '  type filter hook output priority 0; policy accept;',
             '  meta skuid != %d accept' % int(uid),
             '  ct state != new accept',
             '  ip daddr 127.0.0.1 tcp dport { %s } accept' % ', '.join(str(p) for p in ports)]
    for r in resolvers:
        fam = 'ip6' if ':' in r else 'ip'
        lines += ['  %s daddr %s udp dport 53 accept' % (fam, r), '  %s daddr %s tcp dport 53 accept' % (fam, r)]
    lines += ['  ip daddr { %s } reject' % ', '.join(EGRESS_V4),
              '  ip6 daddr { %s } reject' % ', '.join(EGRESS_V6),
              ' }']
    return ('table inet %s\ndelete table inet %s\ntable inet %s {\n%s\n}\n'
            % (EGRESS_TABLE, EGRESS_TABLE, EGRESS_TABLE, '\n'.join(lines)))


def egress_unit_text(nft_bin):
    return ('[Unit]\n'
            'Description=vps2vpn: cores may not connect to private addresses\n'
            'After=network-pre.target nftables.service\n'
            'Before=vps2vpn-xray.service vps2vpn-hysteria.service vps2vpn-tuic.service\n'
            'Wants=network-pre.target\n'
            'ConditionPathExists=%s\n'
            '\n'
            '[Service]\n'
            'Type=oneshot\n'
            'RemainAfterExit=yes\n'
            'ExecStart=%s -f %s\n'
            '\n'
            '[Install]\n'
            'WantedBy=multi-user.target\n') % (paths.NFT_EGRESS_FILE, nft_bin, paths.NFT_EGRESS_FILE)


def egress_filter(s):
    """(Re)load the egress rules for the cores' user and keep them for the next boot. Idempotent.
    Returns None (not a live server), 'ok' or 'failed: <why>'. A host without nft (or without the
    vps2vpn user) keeps working without the filter; the health check says so."""
    global _egress_failed
    if not paths.LIVE:
        return None
    if not shutil.which('nft'):
        _egress_failed = True
        return 'failed: nft is not installed'
    try:
        import pwd
        uid = pwd.getpwnam(CORE_USER).pw_uid
    except (ImportError, KeyError):
        _egress_failed = True
        return 'failed: no %s user' % CORE_USER
    script = egress_rules(s, uid, system_resolvers())
    try:
        r = subprocess.run(['nft', '-f', '-'], input=script, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as e:
        _egress_failed = True
        return 'failed: %s' % e
    if r.returncode != 0:
        _egress_failed = True
        return 'failed: ' + r.stderr[-200:]
    _persist_hopping(script, paths.NFT_EGRESS_FILE, paths.NFT_EGRESS_UNIT,
                     egress_unit_text(shutil.which('nft') or '/usr/sbin/nft'), start=True)
    _egress_failed = False
    return 'ok'


def hopping_listed(s):
    """Whether subscriptions list the hop range. Not while its kernel rule is known to be missing:
    a client would pick ports nothing listens on. They keep the plain Hysteria port meanwhile."""
    return bool(s['hy2_hop']) and not _hopping_failed


# --- host firewall (only if one is already active; we never enable one) ----------
def needed_ports(s):
    out = [('tcp', str(s['panel_port'])), ('tcp', '80')]
    if s['reality_enabled']:
        out.append(('tcp', str(s['reality_port'])))
    if s['hy2_enabled']:
        out.append(('udp', str(s['hy2_port'])))
        if s['hy2_hop']:
            a, b = parse_range(s['hy2_hop_range'])
            out.append(('udp', '%d-%d' % (a, b)))
    if s.get('tuic_enabled'):
        out.append(('udp', str(s['tuic_port'])))
    return out


def open_firewall(s, startup=False, failed=None):
    """Let our ports through a host firewall that is already on (we never switch one on). ufw and firewalld
    keep what they are told; plain iptables rules (Oracle Cloud's Ubuntu images end INPUT with a REJECT)
    are only in the kernel, so the panel puts its own back at every start (startup=True does only that).
    Any failing rule or reload is appended to `failed` instead of being recorded in `done`."""
    if not paths.LIVE:
        return []
    done = []
    fail = failed if failed is not None else []
    try:
        if shutil.which('ufw') and 'Status: active' in run(['ufw', 'status']).stdout:
            if not startup:
                _ufw_open(s, done, fail)
                _nft_open(s, add=False)     # rules of ours from before ufw was switched on
        elif shutil.which('firewall-cmd') and run(['firewall-cmd', '--state']).stdout.strip() == 'running':
            if not startup:
                _firewalld_open(s, done, fail)
                _nft_open(s, add=False)
        else:
            for tool in ('iptables', 'ip6tables'):
                done += _iptables_open(tool, s, failed=fail)
            done += _nft_open(s, failed=fail)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass                        # best effort: never fail an install or a settings change over this
    if not startup:
        # and the cloud provider's own firewall, when the owner gave the panel a key for it (cloudfw.py, #463)
        from . import cloudfw
        cloudfw.sync_in_background(s)
    return done


IPT_TAG = 'vps2vpn'                 # comment on every iptables rule we add, so we can find and remove ours


FW_SERVICE = 'vps2vpn'              # firewalld service holding our ports (one place to change or remove them)
_UFW_RULE = re.compile(r"ufw allow (\d+(?::\d+)?/(?:tcp|udp))(?: comment '([^']*)')?")


def _ufw_added():
    """{'443/tcp': comment} of the plain allow rules in ufw, or None when this ufw cannot list them."""
    try:
        r = run(['ufw', 'show', 'added'])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out = {}
    for line in (r.stdout or '').splitlines():
        m = _UFW_RULE.fullmatch(line.strip())
        if m:
            out[m.group(1)] = m.group(2) or ''
    return out


def _ufw_open(s, done, fail):
    """Allow our ports in ufw, tagged with our comment, and delete the tagged ones no longer used (a line moved
    to another port, a protocol switched off). A port the owner allowed already is left as the owner's: never
    tagged, so never deleted. Rules from versions before the tag cannot be told apart and stay."""
    have = _ufw_added()
    want = {}
    for proto, port in needed_ports(s):
        want['%s/%s' % (port.replace('-', ':'), proto)] = 'ufw %s/%s' % (port, proto)
    for spec, label in want.items():
        if have is not None and spec in have:
            done.append(label)
            continue
        try:
            r = run(['ufw', 'allow', spec] + (['comment', IPT_TAG] if have is not None else []))
            (done if r.returncode == 0 else fail).append(label)
        except (OSError, ValueError, subprocess.SubprocessError):
            fail.append(label)
    for spec, comment in (have or {}).items():
        if comment == IPT_TAG and spec not in want:
            try:
                run(['ufw', 'delete', 'allow', spec])
            except (OSError, ValueError, subprocess.SubprocessError):
                pass


def _firewalld_open(s, done, fail):
    """Our ports live in a firewalld service of their own, so a port we stop using is removed from it and the
    uninstaller removes the service. Where the service cannot be made (a firewalld too old), ports are added to
    the zone as before."""
    fc = lambda *a: run(['firewall-cmd', '--permanent'] + list(a))
    try:
        svc = fc('--info-service=' + FW_SERVICE).returncode == 0 or fc('--new-service=' + FW_SERVICE).returncode == 0
    except (OSError, ValueError, subprocess.SubprocessError):
        svc = False
    want = ['%s/%s' % (port, proto) for proto, port in needed_ports(s)]
    have = []
    if svc:
        try:
            r = fc('--service=' + FW_SERVICE, '--get-ports')
            have = (r.stdout or '').split() if r.returncode == 0 else []
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    for spec in want:
        label = 'firewalld ' + spec
        if spec in have:
            done.append(label)
            continue
        try:
            r = fc('--service=' + FW_SERVICE, '--add-port=' + spec) if svc else fc('--add-port=' + spec)
            (done if r.returncode == 0 else fail).append(label)
        except (OSError, ValueError, subprocess.SubprocessError):
            fail.append(label)
    for spec in have:
        if spec not in want:
            try:
                fc('--service=' + FW_SERVICE, '--remove-port=' + spec)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    if svc:
        try:
            if fc('--query-service=' + FW_SERVICE).returncode != 0 and fc('--add-service=' + FW_SERVICE).returncode != 0:
                fail.append('firewalld service')
        except (OSError, ValueError, subprocess.SubprocessError):
            fail.append('firewalld service')
    try:
        if run(['firewall-cmd', '--reload']).returncode != 0:
            fail.append('firewalld reload')
    except (OSError, ValueError, subprocess.SubprocessError):
        fail.append('firewalld reload')


def _iptables_blocks(listing):
    """True if an INPUT chain (iptables -S INPUT) drops what it does not explicitly allow."""
    for line in listing.splitlines():
        w = line.split()
        if w[:3] in (['-P', 'INPUT', 'DROP'], ['-P', 'INPUT', 'REJECT']):
            return True
        if w[:2] == ['-A', 'INPUT'] and ('-j REJECT' in line or '-j DROP' in line) and IPT_TAG not in line:
            return True
    return False


def _iptables_ours(listing):
    """Our own rules in `iptables -S INPUT` output, as argument lists for iptables -D."""
    out = []
    for line in listing.splitlines():
        if not line.startswith('-A INPUT '):
            continue
        try:
            w = shlex.split(line)
        except ValueError:
            continue
        if any(a == '--comment' and b == IPT_TAG for a, b in zip(w, w[1:])):
            out.append(w[1:])                         # drop "-A": the same spec deletes it
    return out


def _iptables_open(tool, s, failed=None):
    """Put ACCEPT rules for our ports at the top of INPUT when a REJECT/DROP there would stop them."""
    if not shutil.which(tool):
        return []
    r = run([tool, '-w', '5', '-S', 'INPUT'], timeout=20)
    if r.returncode != 0:
        return []
    for spec in _iptables_ours(r.stdout):             # ports may have moved since: start from none of ours
        run([tool, '-w', '5', '-D'] + spec, timeout=20)
    if not _iptables_blocks(r.stdout):
        return []
    done = []
    for proto, port in needed_ports(s):
        rule = ['INPUT', '1', '-p', proto, '-m', proto, '--dport', port.replace('-', ':'),
                '-m', 'comment', '--comment', IPT_TAG, '-j', 'ACCEPT']
        label = '%s %s/%s' % (tool, port, proto)
        try:
            if run([tool, '-w', '5', '-I'] + rule, timeout=20).returncode == 0:
                done.append(label)
            elif failed is not None:
                failed.append(label)
        except (OSError, ValueError, subprocess.SubprocessError):
            if failed is not None:
                failed.append(label)
    return done


# A firewall written for nftables itself (an nftables.conf with "policy drop" or a final catch-all reject):
# every base chain on the input hook must accept a packet, so a rule in iptables' table or our own does not get
# past it. Our accept rules go at the end of each such chain, or just before its catch-all reject, so the owner's
# own drops (banned addresses) still come first. They are tagged with a comment; like plain iptables rules
# they live only in the kernel, so the panel puts them back at every start. Chains that iptables-nft and
# firewalld manage are left to those tools.
_NFT_NAME = re.compile(r'[A-Za-z0-9_.-]{1,64}')


_NFT_BROAD_META = {'l4proto', 'nfproto', 'protocol'}      # not iifname: dropping one card is not a catch-all
_NFT_BROAD_PAYLOAD = {('ip', 'protocol'), ('ip6', 'nexthdr')}


def _nft_broad_match(m):
    """A match on the protocol only ("meta l4proto udp", "ip protocol tcp"), which is how hand-written firewalls
    end: "ip protocol tcp reject with tcp reset"."""
    left = m.get('left') if isinstance(m, dict) else None
    if not isinstance(left, dict):
        return False
    meta, payload = left.get('meta'), left.get('payload')
    if isinstance(meta, dict):
        return meta.get('key') in _NFT_BROAD_META
    if isinstance(payload, dict):
        return (payload.get('protocol'), payload.get('field')) in _NFT_BROAD_PAYLOAD
    return False


def _nft_drops_the_rest(rule):
    """True for a catch-all "drop" / "reject" rule (nft JSON): no match, or matches on the protocol only,
    optionally counted or logged. A drop that matches an address or a set first (fail2ban's or
    CrowdSec's banned addresses, "ct state invalid") does not count: our accept rules in front of it would let a
    banned address through."""
    exprs = [e for e in rule.get('expr') or () if isinstance(e, dict)]
    verdict = False
    for e in exprs:
        if 'drop' in e or 'reject' in e:
            verdict = True
        elif 'match' in e:
            if not _nft_broad_match(e['match']):
                return False
        elif not set(e) <= {'counter', 'log'}:
            return False
    return verdict


def _nft_input_chains(ruleset, iptables_nft=True):
    """[(family, table, chain, blocks, before, [handles of our rules])] for the base chains on the input hook that
    are neither iptables-nft's nor firewalld's nor ours. `before` is the handle of the first catch-all drop, or
    None (the chain's policy drops: append). `ruleset` is `nft -j list ruleset` parsed. `iptables_nft`: the
    iptables command writes into nftables (its INPUT chains are left to _iptables_open); otherwise an upper-case
    INPUT is a firewall translated from iptables and handled here."""
    chains, rules = {}, {}
    items = ruleset.get('nftables') if isinstance(ruleset, dict) else None
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        if isinstance(item.get('chain'), dict):
            c = item['chain']
            if c.get('hook') == 'input' and c.get('type', 'filter') == 'filter':
                chains[(c.get('family'), c.get('table'), c.get('name'))] = c.get('policy') == 'drop'
        elif isinstance(item.get('rule'), dict):
            r = item['rule']
            rules.setdefault((r.get('family'), r.get('table'), r.get('chain')), []).append(r)
    out = []
    for (fam, table, name), drops in chains.items():
        if fam not in ('ip', 'ip6', 'inet') or not all(isinstance(x, str) and _NFT_NAME.fullmatch(x) for x in (table, name)):
            continue
        if table == 'firewalld' or table.startswith(NFT_TABLE) or (iptables_nft and fam in ('ip', 'ip6') and name.isupper()):
            continue                    # firewalld's, ours (hopping / egress / shaper), iptables-nft's INPUT
        ours, before = [], None
        for r in rules.get((fam, table, name), ()):
            if r.get('comment') == IPT_TAG and isinstance(r.get('handle'), int):
                ours.append(r['handle'])
            elif before is None and _nft_drops_the_rest(r) and isinstance(r.get('handle'), int):
                before = r['handle']
        out.append((fam, table, name, drops or before is not None, before, ours))
    return out


def _iptables_is_nft():
    """True when the iptables command writes into nftables (iptables-nft), or there is no iptables at all."""
    if not shutil.which('iptables'):
        return True
    try:
        r = run(['iptables', '-V'], timeout=10)
    except (OSError, ValueError, subprocess.SubprocessError):
        return True
    return r.returncode != 0 or 'legacy' not in (r.stdout or '')


def _nft_open(s, failed=None, add=True):
    """Accept our ports in every nftables input chain that drops what it does not allow (and drop our old rules
    first: ports may have moved). add=False only removes ours (ufw or firewalld took over). Returns labels of the
    rules added."""
    if not shutil.which('nft'):
        return []
    # -t: without set elements (a CrowdSec or fail2ban set can hold tens of thousands of addresses)
    r = run(['nft', '-j', '-t', 'list', 'ruleset'], timeout=20)
    if r.returncode != 0:
        return []
    try:
        # removing only: look at every chain (ours carry the tag, whoever manages the chain)
        chains = _nft_input_chains(json.loads(r.stdout or '{}'), add and _iptables_is_nft())
    except ValueError:
        return []                       # an nft without JSON output (older than 0.9): leave it alone
    done = []
    for fam, table, chain, blocks, before, ours in chains:
        for h in ours:
            run(['nft', 'delete', 'rule', fam, table, chain, 'handle', str(h)], timeout=20)
        if not blocks or not add:
            continue
        where = ['add', 'rule', fam, table, chain] if before is None else \
            ['insert', 'rule', fam, table, chain, 'position', str(before)]      # insert ... position: in front of it
        for proto, port in needed_ports(s):
            label = 'nft %s %s %s/%s' % (fam, table, port, proto)
            try:
                ok = run(['nft'] + where + [proto, 'dport', port, 'accept', 'comment', '"%s"' % IPT_TAG],
                         timeout=20).returncode == 0
            except (OSError, ValueError, subprocess.SubprocessError):
                ok = False
            if ok:
                done.append(label)
            elif failed is not None:
                failed.append(label)
    return done


def port_free(proto, port):
    """True if nothing else listens on this port (checked by binding it ourselves)."""
    kind = socket.SOCK_DGRAM if proto == 'udp' else socket.SOCK_STREAM
    for f in (socket.AF_INET, socket.AF_INET6):
        try:
            sk = socket.socket(f, kind)
        except OSError:
            continue                                  # this address family is not available here
        try:
            if proto == 'tcp' and os.name != 'nt':    # ignore TIME_WAIT leftovers (Windows means something else by it)
                sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if f == socket.AF_INET6:
                sk.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sk.bind(('::' if f == socket.AF_INET6 else '0.0.0.0', port))
        except OSError as e:
            if f == socket.AF_INET6 and e.errno in (97, 99, 10047, 10049):    # IPv6 switched off on this machine
                continue
            return False
        finally:
            sk.close()
    return True


def port_owner(proto, port):
    """Name of the program holding a port, for friendlier messages (Linux only)."""
    r = run(['ss', '-H', '-lnp' + ('u' if proto == 'udp' else 't'), 'sport = :%d' % port])
    m = re.search(r'users:\(\("([^"]+)"', r.stdout or '')
    return m.group(1) if m else ''


# --- encrypted DNS ------------------------------------------------------------------
DOH = (('1.1.1.1', 'cloudflare-dns.com'), ('8.8.8.8', 'dns.google'), ('9.9.9.9', 'dns.quad9.net'))
_doh_cache = {}
DOH_DEADLINE = 6
_doh_lock = threading.Lock()


# One fixed health question (example.com, type A, id 0 as RFC 8484 asks), never a name a user looked up.
_DOH_QUESTION = (b'\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'
                 b'\x07example\x03com\x00\x00\x01\x00\x01')


def _doh_complete(data):
    head, sep, body = data.partition(b'\r\n\r\n')
    if not sep:
        return False
    m = re.search(rb'(?im)^content-length:[ \t]*(\d{1,5})[ \t]*$', head)
    return bool(m) and len(body) >= int(m.group(1))


def _doh_answers(sock, name):
    """Send the health question over this TLS socket as an RFC 8484 POST; True only for a well-formed DNS answer
    to it with NOERROR. A finished TLS handshake alone does not mean the resolver answers (#185): a 503, a rate
    limit, an HTML error page or a SERVFAIL all looked fine before."""
    sock.sendall(b'POST /dns-query HTTP/1.1\r\nHost: %s\r\nAccept: application/dns-message\r\n'
                 b'Content-Type: application/dns-message\r\nContent-Length: %d\r\nConnection: close\r\n\r\n'
                 % (name.encode(), len(_DOH_QUESTION)) + _DOH_QUESTION)
    data = b''
    while len(data) < 8192:
        chunk = sock.recv(8192 - len(data))
        if not chunk:
            break
        data += chunk
        if _doh_complete(data):
            break                       # the whole answer is here: do not wait for the peer to close
    head, sep, body = data.partition(b'\r\n\r\n')
    if not sep:
        return False
    lines = head.split(b'\r\n')
    status = lines[0].split()
    if len(status) < 2 or status[1] != b'200':
        return False
    headers = {}
    for line in lines[1:]:
        k, _, v = line.partition(b':')
        headers[k.strip().lower()] = v.strip().lower()
    if headers.get(b'content-type', b'').split(b';')[0] != b'application/dns-message':
        return False
    if b'chunked' in headers.get(b'transfer-encoding', b''):
        return False                    # resolvers answer this small question with a length; keep the parser small
    length = headers.get(b'content-length')
    if length is not None:
        if not length.isdigit() or len(body) < int(length):
            return False
        body = body[:int(length)]
    # header: same id (0), a response (QR) to a standard query, NOERROR, and the question echoed back
    return (len(body) >= len(_DOH_QUESTION) and body[:2] == b'\x00\x00' and body[2] & 0x80
            and body[2] & 0x78 == 0 and body[3] & 0x0f == 0 and body[12:len(_DOH_QUESTION)] == _DOH_QUESTION[12:])


def doh_servers(max_age=86400):
    """Encrypted DNS resolvers this server can actually reach and that answer (some hosts block them). Probed once
    a day, again after 5 minutes when none answered: a resolver that does not answer would add seconds to every
    new connection."""
    with _doh_lock:
        ttl = max_age if _doh_cache.get('ok') else min(max_age, 300)
        if _doh_cache and time.monotonic() - _doh_cache['at'] < ttl:
            return list(_doh_cache['ok'])
    ok = [(ip, name) for ip, name in DOH if doh_answers(ip, name)]
    with _doh_lock:
        _doh_cache.update(at=time.monotonic(), ok=ok)
    return list(ok)


def doh_answers(ip, name):
    """One resolver answers the health question right now."""
    try:
        ctx = ssl.create_default_context()
        # 3 s per wait, 6 s per resolver in all: a resolver trickling bytes cannot hold cores.apply()
        with netio.Deadline(DOH_DEADLINE) as dl, dl.connect((ip, 443), timeout=3) as raw:
            with ctx.wrap_socket(raw, server_hostname=name) as tls:
                return bool(_doh_answers(tls, name))
    except (OSError, ValueError):
        return False


def forget_doh():
    """Probe every resolver again at the next doh_servers() (the one in use stopped answering)."""
    with _doh_lock:
        _doh_cache.clear()


# --- addresses ---------------------------------------------------------------------
def public_ip(v6=False):
    """Return only a canonical public IP obtained over verified HTTPS."""
    host = '[2606:4700:4700::1111]' if v6 else '1.1.1.1'
    ctx = ssl.create_default_context()
    for url in ('https://%s/cdn-cgi/trace' % host, 'https://one.one.one.one/cdn-cgi/trace'):
        try:
            with netio.urlopen(url, 10, timeout=6, context=ctx) as response:
                text = response.read(4096).decode()
            raw = next((line[3:].strip() for line in text.splitlines()
                        if line.startswith('ip=')), '')
            addr = ipaddress.ip_address(raw)
            if (addr.version == 6) == v6 and addr.is_global:
                return str(addr)
        except (OSError, AttributeError, ValueError, UnicodeError):
            continue
    return ''


def clock_offset():
    """How far this server's clock is off, in seconds (positive: ahead), or None when it cannot be measured.

    Measured, not taken from the NTP flag: a clock can say "synchronized" through a time source that is itself
    wrong, or have NTP off and still be right. Cloudflare's trace page gives its own time to the millisecond;
    the request's round trip bounds the error (half of it), so a slow answer is not used."""
    ctx = ssl.create_default_context()
    best = None
    for url in ('https://1.1.1.1/cdn-cgi/trace', 'https://[2606:4700:4700::1111]/cdn-cgi/trace',
                'https://one.one.one.one/cdn-cgi/trace'):
        try:
            t0 = time.time()
            m0 = time.monotonic()
            with netio.urlopen(url, 8, timeout=5, context=ctx) as response:
                text = response.read(4096).decode()
            rtt = time.monotonic() - m0
            ts = next((line[3:].strip() for line in text.splitlines() if line.startswith('ts=')), '')
            there = float(ts)
        except (OSError, ValueError, UnicodeError):
            continue
        if not math.isfinite(there) or rtt > 4:
            continue
        off = t0 + rtt / 2 - there
        if best is None or rtt < best[1]:
            best = (off, rtt)
        if rtt < 1:
            break
    return None if best is None else round(best[0], 1)


def set_clock(offset, log=print):
    """Put the clock right: NTP on first; if it stays off by more than CLOCK_TOLERANCE (NTP blocked by the
    provider, a broken time source), step it once to the measured time through timedated. Returns the new
    offset (None: could not measure) or raises RuntimeError with what failed."""
    if not paths.LIVE:
        return offset
    if shutil.which('timedatectl'):
        run(['timedatectl', 'set-ntp', 'true'])
        for _ in range(3):
            time.sleep(3)
            now = clock_offset()
            if now is not None and abs(now) <= CLOCK_TOLERANCE:
                return now
        now = clock_offset()
        if now is None:
            return None
        target = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - now + 1))
        # timedated refuses set-time while NTP is on; it is turned on again right after
        run(['timedatectl', 'set-ntp', 'false'])
        r = run(['timedatectl', 'set-time', target])
        run(['timedatectl', 'set-ntp', 'true'])
        if r.returncode != 0:
            raise RuntimeError('timedatectl set-time failed: %s' % (r.stderr or r.stdout).strip()[-200:])
        log('clock was %+.0f s off; set to the measured time' % now)
        return clock_offset()
    raise RuntimeError('timedatectl is not installed')


def cleanup_disk(log=print):
    """The health check's "Fix" for a full disk: things that are safe to drop on any server (old system logs,
    the package manager's download cache). Never touches the owner's files, backups or snapshots."""
    if not paths.LIVE:
        return
    if shutil.which('journalctl'):
        run(['journalctl', '--vacuum-size=50M'], timeout=120)
    for tool, cmd in (('apt-get', ['apt-get', 'clean']), ('dnf', ['dnf', 'clean', 'packages']),
                      ('yum', ['yum', 'clean', 'packages']), ('zypper', ['zypper', '-n', 'clean']),
                      ('pacman', ['pacman', '-Sc', '--noconfirm'])):
        if shutil.which(tool):
            run(cmd, timeout=120)
            break
    log('disk clean-up: old system logs and package downloads removed')


CLOCK_TOLERANCE = 10      # seconds: two-step sign-in codes last 30 s, certificates and TLS want much less than that


# --- REALITY camouflage site check ------------------------------------------------
# Big sites that speak TLS 1.3 + HTTP/2. Xray warns against microsoft.com, apple.com and icloud.com
# because so many servers already use them.
TARGET_CHECK_DEADLINE = 15     # all camouflage-site checks together (each one has 5 s)
GOOD_TARGETS = ['www.amd.com', 'www.nvidia.com', 'www.samsung.com', 'www.tesla.com', 'www.oracle.com',
                'www.cisco.com', 'www.intel.com', 'www.lenovo.com', 'www.asus.com', 'www.sony.com',
                'www.yahoo.co.jp', 'addons.mozilla.org']


def check_target(host, timeout=5):
    """REALITY needs a site that speaks TLS 1.3 and HTTP/2 and answers fast from this server."""
    t0 = time.time()
    try:
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.set_alpn_protocols(['h2', 'http/1.1'])
        # One deadline for the name lookup too: create_connection's timeout does not cover getaddrinfo()
        with netio.Deadline(timeout) as dl, dl.connect((host, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as tls:
                ok = tls.version() == 'TLSv1.3' and tls.selected_alpn_protocol() == 'h2'
                return {'host': host, 'ok': ok, 'ms': int((time.time() - t0) * 1000),
                        'tls': tls.version(), 'alpn': tls.selected_alpn_protocol()}
    except (OSError, ssl.SSLError) as e:
        return {'host': host, 'ok': False, 'ms': None, 'error': str(e)[:120]}


def best_target():
    """Pick the fastest suitable camouflage site from this server."""
    import concurrent.futures as cf
    # Every check has its own deadline; still never wait for a straggler past the total (a with-block would).
    ex = cf.ThreadPoolExecutor(8)
    try:
        futs = [ex.submit(check_target, h) for h in GOOD_TARGETS]
        cf.wait(futs, timeout=TARGET_CHECK_DEADLINE)
    finally:
        ex.shutdown(wait=False)
    res = [f.result() if f.done() and not f.exception() else {'host': h, 'ok': False, 'ms': None, 'error': 'timeout'}
           for f, h in zip(futs, GOOD_TARGETS)]
    good = sorted((r for r in res if r['ok']), key=lambda r: r['ms'])
    return (good[0]['host'] if good else GOOD_TARGETS[0]), res


# --- health -----------------------------------------------------------------------
_last_net = {}
_net_lock = threading.Lock()
NET_RATE_WINDOW = 4.0         # seconds; the panel polls every 5 s
_LIVE_RATES_KEEP = 120        # 10 min at 5 s resolution (~6 KB in RAM)
_live_rates = collections.deque(maxlen=_LIVE_RATES_KEEP)


def _record_live_rate_locked(ts, rx_rate, tx_rate):
    ts = int(ts)
    if _live_rates:
        last = _live_rates[-1]
        if abs(ts - last[0]) < 2:
            last[0], last[1], last[2] = ts, rx_rate, tx_rate
            return
        if ts < last[0]:
            _live_rates.clear()
    _live_rates.append([ts, rx_rate, tx_rate])


def _update_net_rates_locked(wall_now=None):
    # Read and compare under one lock: a sample taken earlier must not be stored after a newer one.
    ifaces = net_counters()
    now = time.monotonic()      # a wall clock stepped back by NTP would freeze the rates
    rx = sum(v[0] for v in ifaces.values())
    tx = sum(v[1] for v in ifaces.values())
    last = _last_net.get('ifaces')
    if last is not None:
        dt = now - _last_net['t']
        # A rate over a second or two of bursty traffic swings wildly: the panel's poll, the
        # scheduler and a second open tab each read here, and the live chart drew those swings as
        # sharp peaks and dips. Until NET_RATE_WINDOW has passed, everyone gets the last rate.
        if dt >= NET_RATE_WINDOW:
            # Only interfaces seen both times, and only counters that went up: one going away or a
            # new one with everything it carried since boot is not traffic of these few seconds.
            drx = dtx = 0
            for name, (r, t) in ifaces.items():
                prev = last.get(name)
                if prev:
                    drx += max(0, r - prev[0])
                    dtx += max(0, t - prev[1])
            rx_rate, tx_rate = int(drx / dt), int(dtx / dt)
            _last_net.update(t=now, ifaces=ifaces, rx_rate=rx_rate, tx_rate=tx_rate)
            _record_live_rate_locked(wall_now if wall_now is not None else time.time(), rx_rate, tx_rate)
        return ifaces, rx, tx, _last_net.get('rx_rate', 0), _last_net.get('tx_rate', 0), True
    _last_net.update(t=now, ifaces=ifaces, rx_rate=0, tx_rate=0)
    return ifaces, rx, tx, 0, 0, False


def sample_net_rate(now=None):
    """Cheap background NIC rate sample (/proc/net/dev only) for the live traffic ring buffer."""
    try:
        with _net_lock:
            _, _, _, rx_rate, tx_rate, ready = _update_net_rates_locked(now)
        return (rx_rate, tx_rate) if ready else None
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def live_rates(seconds=300, now=None):
    """Recent 5-second [unix_ts, rx_Bps, tx_Bps] samples recorded continuously in the background."""
    cutoff = int(now if now is not None else time.time()) - max(1, int(seconds))
    with _net_lock:
        return [list(p) for p in _live_rates if p[0] >= cutoff]


def health():
    out = {'time': int(time.time())}
    try:
        with open('/proc/loadavg') as f:
            out['load'] = float(f.read().split()[0])
        out['cpus'] = os.cpu_count()
        mi = {}
        with open('/proc/meminfo') as f:
            for line in f:
                if line.startswith(('MemTotal:', 'MemAvailable:', 'MemFree:')):
                    k, v = line.split(':', 1)
                    mi[k] = int(v.split()[0])
                    if len(mi) == 3:
                        break
        out['mem_total'] = mi['MemTotal'] * 1024
        out['mem_used'] = (mi['MemTotal'] - mi.get('MemAvailable', mi['MemFree'])) * 1024
        with open('/proc/uptime') as f:
            out['uptime'] = int(float(f.read().split()[0]))
        with _net_lock:
            ifaces, rx, tx, rx_rate, tx_rate, ready = _update_net_rates_locked(out['time'])
            out['net_ifaces'] = ifaces
            if ready:
                out['rx_rate'] = rx_rate
                out['tx_rate'] = tx_rate
        out['rx_total'], out['tx_total'] = rx, tx
        st = os.statvfs('/')
        out['disk_total'] = st.f_blocks * st.f_frsize
        out['disk_used'] = (st.f_blocks - st.f_bfree) * st.f_frsize
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    out['bbr'] = bbr_active()
    return out


def unit_main_pid(unit):
    """The main process of a running systemd unit, or None."""
    if not paths.LIVE:
        return None
    out = run(['systemctl', 'show', '-p', 'MainPID', '--value', unit], timeout=10).stdout.strip()
    return int(out) if out.isdigit() and int(out) > 0 else None


def _proc_start(pid, proc):
    """Start time of `pid` in clock ticks since boot (field 22 of stat): with the pid it names one process, so a
    pid reused while we read is not taken for the same one."""
    with open('%s/%d/stat' % (proc, pid)) as f:
        text = f.read()
    return int(text[text.rindex(')') + 2:].split()[19])     # the name in (...) may hold spaces


def process_sample(pid, proc='/proc'):
    """Open files, their limit, RSS and threads of one process, read only from /proc: counts, never what the
    files point to (no addresses leave this). None when the process is gone, changed under us, or unreadable."""
    try:
        start = _proc_start(pid, proc)
        fds = len(os.listdir('%s/%d/fd' % (proc, pid)))
        limit = None
        with open('%s/%d/limits' % (proc, pid)) as f:
            for line in f:
                if line.startswith('Max open files'):
                    soft = line[len('Max open files'):].split()[0]
                    limit = int(soft) if soft.isdigit() else None   # 'unlimited'
        status = {}
        with open('%s/%d/status' % (proc, pid)) as f:
            for line in f:
                k, _, v = line.partition(':')
                status[k] = v.split()
        rss = int(status['VmRSS'][0]) * 1024 if status.get('VmRSS') else 0     # kB; a kernel thread has none
        threads = int(status['Threads'][0])
        if _proc_start(pid, proc) != start:
            return None
    except (OSError, ValueError, IndexError, KeyError):
        return None
    return {'fds': fds, 'fd_limit': limit, 'rss': rss, 'threads': threads}


def boot_id():
    """This boot's random id: interface counters restart with it. Kept private, never shown or sent."""
    try:
        with open('/proc/sys/kernel/random/boot_id') as f:
            value = f.read().strip()
        return value if 0 < len(value) <= 64 else None
    except OSError:
        return None


def _is_virtual_iface(name):
    try:
        return '/virtual/' in os.path.realpath('/sys/class/net/' + name)
    except (OSError, ValueError):
        return False


def net_counters(text=None, is_virtual=None):
    """{interface: [rx bytes, tx bytes]} for the traffic the provider bills: the physical NICs. Traffic of
    docker/veth, WireGuard or tun interfaces also crosses a physical NIC, so counting them too would count it
    twice. A container or OpenVZ guest has only virtual interfaces; then all of them (but lo) are used."""
    if text is None:
        with open('/proc/net/dev') as f:
            text = f.read()
    is_virtual = is_virtual or _is_virtual_iface
    rows = {}
    for line in text.splitlines()[2:]:
        if ':' not in line:
            continue
        name, data = line.split(':', 1)
        name, v = name.strip(), data.split()
        if name == 'lo' or len(v) < 9:
            continue
        rows[name] = [int(v[0]), int(v[8])]
    rows.pop('v2vifb0', None)       # the slow-down's ingress mirror (shaper.IFB): that traffic is counted already
    physical = {k: v for k, v in rows.items() if not is_virtual(k)}
    return physical or rows


_os_info_cache = None


def os_info():
    global _os_info_cache
    if _os_info_cache is not None:
        return _os_info_cache
    try:
        with open('/etc/os-release') as f:
            m = re.search(r'^PRETTY_NAME="?([^"\n]+)', f.read(), re.M)
            _os_info_cache = m.group(1) if m else ''
    except OSError:
        _os_info_cache = ''
    return _os_info_cache


def dump(obj):
    return json.dumps(obj, ensure_ascii=False)


# Cloud firewalls live in the provider's web console, outside the server, so the installer cannot open them.
# Name the provider and the exact place, which beats a bare list of port numbers.
CLOUD_HINTS = {
    'lightsail': ('AWS Lightsail', 'Lightsail console > your instance > Networking > Firewall: add TCP/UDP rules '
                  'for the listed ports. 控制台 > 点实例 > 联网 > 防火墙：按下列端口添加 TCP/UDP 规则。'),
    'ec2': ('AWS EC2', 'EC2 console > Instances > your instance > Security > the security group > Edit inbound rules > '
            'Add TCP/UDP rules for the listed ports, source 0.0.0.0/0. 实例 > 安全 > 安全组 > 编辑入站规则：按下列端口添加 TCP/UDP 规则，来源 0.0.0.0/0。'),
    'oracle': ('Oracle Cloud', 'Add TCP/UDP ingress rules for the listed ports, source 0.0.0.0/0, to the instance network security group. '
               '在该实例的网络安全组中，按下列端口添加 TCP/UDP 入站规则，来源 0.0.0.0/0。'),
    'gcp': ('Google Cloud', 'VPC network > Firewall: target this instance with a network tag; source 0.0.0.0/0, allow only the '
            'listed TCP/UDP ports. VPC 网络 > 防火墙：用网络标记限定这台实例，来源 0.0.0.0/0，只放行下列 TCP/UDP 端口。'),
    'azure': ('Azure', 'Virtual machine > Networking > Add inbound port rule: allow the listed TCP/UDP ports. '
              '虚拟机 > 网络 > 添加入站端口规则：放行下列 TCP/UDP 端口。'),
    'aliyun': ('Alibaba Cloud', '实例 > 安全组 > 配置规则 > 入方向：按下列端口添加 TCP/UDP 规则（轻量服务器：防火墙 > 添加规则）。'),
    'tencent': ('Tencent Cloud', '实例 > 安全组 > 修改规则 > 入站规则：按下列端口添加 TCP/UDP 规则（轻量服务器：防火墙 > 添加规则）。'),
}


def cloud_provider():
    """Best guess at the hosting provider from DMI data (no network calls). Returns a CLOUD_HINTS key or ''."""
    def read(name):
        try:
            with open('/sys/class/dmi/id/' + name) as f:
                return f.read().strip().lower()
        except OSError:
            return ''
    dmi = ' '.join(read(n) for n in ('sys_vendor', 'product_name', 'bios_vendor', 'board_vendor', 'chassis_asset_tag'))
    if 'amazon' in dmi or read('product_uuid').startswith('ec2') or read('bios_version').find('amazon') >= 0:
        # Lightsail instances sit in AWS's own 172.26.0.0/16 network
        return 'lightsail' if socket.gethostname().startswith('ip-172-26-') else 'ec2'
    for key, words in (('oracle', ('oraclecloud', 'oracle')), ('gcp', ('google',)), ('aliyun', ('alibaba', 'aliyun')),
                       ('tencent', ('tencent',))):
        if any(w in dmi for w in words):
            return key
    if 'microsoft' in dmi and '7783-7084-3265-9085-8269-3286-77' in dmi:     # Azure's chassis asset tag
        return 'azure'
    return ''

