"""Self-check ("一键体检"): finds the usual reasons a VPN stops working and says how to fix them.

Every check returns {id, ok, detail, fix, key, args}. ok is True, False, or None (could not tell / not applicable).
`detail` and `fix` are English (the command line and logs); `key` and `args` let localized() say the same in
the panel's language, keeping the English as the original.
"""
import concurrent.futures
import json
import os
import shutil
import socket
import ssl
import time
import urllib.request

from . import XRAY_VERSION, certs, cores, db, paths, restarts, rules, system


def _check(cid, ok, detail='', fix='', key='', **args):
    return {'id': cid, 'ok': ok, 'detail': detail, 'fix': fix if ok is not True else '', 'key': key, 'args': args}


def services(s):
    wanted = [(name, unit) for name, unit, on in (
        ('panel', 'vps2vpn', True), ('xray', cores.XRAY_UNIT, s['reality_enabled']),
        ('hysteria', cores.HY2_UNIT, s['hy2_enabled']), ('tuic', cores.TUIC_UNIT, s['tuic_enabled']),
    ) if on]
    active_map = system.units_active([unit for _, unit in wanted], max_age=0)
    return [
        _check('service_' + name, active_map.get(unit), unit,
               'journalctl -u %s -n 50   then: vps2vpn apply --force' % unit, 'unit', unit=unit)
        for name, unit in wanted
    ]


def reality_handshake(s):
    """Unauthenticated TLS to our REALITY port must be forwarded to the camouflage site and show its certificate."""
    if not s['reality_enabled']:
        return []
    if system.unit_active(cores.XRAY_UNIT) is False:
        return [_check('reality_camouflage', None, 'skipped: Xray is not running (see above)', key='skip_xray')]
    t0 = time.monotonic()
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection(('127.0.0.1', s['reality_port']), timeout=8) as raw:
            with ctx.wrap_socket(raw, server_hostname=s['reality_target']) as tls:
                ok = tls.version() == 'TLSv1.3'
                ms = int((time.monotonic() - t0) * 1000)
                return [_check('reality_camouflage', ok, '%s, %d ms' % (tls.version(), ms),
                               'pick another camouflage site in Settings', 'tls', ver=tls.version(), ms=ms)]
    except ssl.SSLCertVerificationError as e:
        return [_check('reality_camouflage', False, 'certificate mismatch: %s' % e,
                       'the camouflage site sent an unexpected certificate; pick another site in Settings', 'cert_mismatch')]
    except OSError as e:
        return [_check('reality_camouflage', False, str(e)[:160],
                       'Xray is not answering, or this server cannot reach %s. Pick another camouflage site.' % s['reality_target'],
                       'reality_down', target=s['reality_target'])]


def hysteria_api(s):
    if not s['hy2_enabled']:
        return []
    if system.unit_active(cores.HY2_UNIT) is False:
        return [_check('hysteria_api', None, 'skipped: Hysteria is not running (see above)', key='skip_hy2')]
    try:
        req = urllib.request.Request('http://127.0.0.1:%d/online' % s['hy2_stats_port'],
                                     headers={'Authorization': s['stats_secret']})
        with urllib.request.urlopen(req, timeout=2) as resp:
            data = json.loads(resp.read())
        if not isinstance(data, dict):
            raise ValueError('unexpected /online reply: %s' % type(data).__name__)
        n = sum(1 for v in data.values() if isinstance(v, (int, float, str)) and int(v or 0) > 0)
        return [_check('hysteria_api', True, 'online: %d' % n, key='hy2_online', n=n)]
    except (OSError, ValueError, TypeError) as e:
        return [_check('hysteria_api', False, str(e)[:120], 'systemctl restart %s' % cores.HY2_UNIT, 'hy2_silent')]


def udp_listening(s):
    if not paths.LIVE:
        return []
    out = []
    for on, cid, port, prog, name, unit in (
        (s['hy2_enabled'], 'hysteria_port', s['hy2_port'], 'hysteria', 'Hysteria', cores.HY2_UNIT),
        (s['tuic_enabled'], 'tuic_port', s['tuic_port'], 'sing-box', 'TUIC', cores.TUIC_UNIT),
    ):
        if on:
            owner = system.port_owner('udp', port) or ''
            fix = ('%s is not listening on UDP %d; check: journalctl -u %s -n 50' % (name, port, unit)
                   if not owner else
                   'another program (%s) holds UDP %d; change the %s port in Settings' % (owner, port, name))
            out.append(_check(cid, prog in owner, 'UDP %d: %s' % (port, owner or 'nobody'), fix,
                              'udp_owner' if owner else 'udp_nobody', port=port, owner=owner))
    return out


def port_hopping(s):
    if not (s['hy2_enabled'] and s['hy2_hop'] and paths.LIVE):
        return []
    r = system.run(['nft', 'list', 'table', 'inet', system.NFT_TABLE])
    return [_check('port_hopping', r.returncode == 0 and 'redirect' in r.stdout, s['hy2_hop_range'],
                   'vps2vpn apply --force   (needs the nftables package)', 'hop', range=s['hy2_hop_range'])]



def egress_filter(s):
    """The kernel rule that keeps the cores from connecting to private addresses (DNS rebinding, #313)."""
    if not paths.LIVE:
        return []
    if not shutil.which('nft'):
        return [_check('egress_filter', None, 'nft is not installed: cores may reach private addresses',
                       'apt install nftables, then: vps2vpn apply --force', 'egress_nonft')]
    r = system.run(['nft', 'list', 'table', 'inet', system.EGRESS_TABLE])
    return [_check('egress_filter', r.returncode == 0 and 'reject' in r.stdout,
                   'cores may not connect to private addresses', 'vps2vpn apply --force', 'egress')]


def certificate(s):
    host = s['domain'] or s['public_host']
    if certs.trusted(host):
        # Renewal starts when 3 days (an IP certificate) or 30 days (a domain) are left. A failed renewal in that
        # window is a problem now, not only on the last day: the hourly retries may keep failing until it lapses.
        due = not certs.acme_valid(72 if certs.is_ip(host) else 30 * 24)
        failing = due and (s.get('cert_status') or '').startswith('failed')
        if failing or not certs.acme_valid(24):
            try:
                until = certs.not_after(paths.ACME_CRT)
            except Exception:
                until = '?'
            why = (s.get('cert_status') or 'not renewed yet')[:160]
            return [_check('certificate', False, "Let's Encrypt for %s runs out %s; renewal: %s" % (host, until, why),
                           'the server must reach acme-v02.api.letsencrypt.org and be reachable on TCP 80 '
                           '(provider firewall), then run  vps2vpn cert. If only the way out is blocked, a local '
                           'proxy works:  vps2vpn cert --proxy http://127.0.0.1:PORT --save  (Cloudflare WARP in '
                           'proxy mode, port 40000, is found by itself)', 'le_failing', host=host, until=until, why=why)]
        return [_check('certificate', True, "Let's Encrypt for %s" % host, '', 'le', host=host)]
    # Apps other than the vps2vpn client cannot pin a self-signed certificate, so subscription links fall back
    # to plain HTTP and the account credentials in them cross the network readable. Say so.
    if s['cert_mode'] == 'self':
        return [_check('certificate', None, 'self-signed (chosen in Settings): subscription links use plain HTTP',
                       'switch the certificate to automatic so subscriptions are encrypted', 'self_chosen')]
    st = s['cert_status'] or 'not requested yet'
    return [_check('certificate', None, 'self-signed, so subscription links use plain HTTP; '
                                        'Let\'s Encrypt: %s' % st[:160],
                   'open TCP 80 in the provider firewall, then press "Get certificate now"',
                   'self_failed' if s['cert_status'].startswith('failed') else 'self_pending')]


def kernel(s):
    on = system.bbr_active()
    out = [_check('bbr', on, 'tcp_congestion_control', 'vps2vpn apply   (kernel may be too old for BBR)',
                  'bbr_on' if on else 'bbr_off' if on is False else '')]
    try:
        with open('/proc/sys/net/core/default_qdisc') as f:
            qdisc = f.read().strip()
        if qdisc:
            fq_ok = qdisc == 'fq'
            out.append(_check('fq', fq_ok, 'default_qdisc = %s' % qdisc,
                              'turn on "Automatic network tuning" in Settings',
                              'fq_on' if fq_ok else 'fq_off', qdisc=qdisc))
    except OSError:
        pass
    try:
        with open('/proc/sys/net/core/rmem_max') as f:
            rmem = int(f.read())
        wmem = None
        try:
            with open('/proc/sys/net/core/wmem_max') as f:
                wmem = int(f.read())
        except (OSError, ValueError):
            pass
        ok = rmem >= 7 << 20 and (wmem is None or wmem >= 7 << 20)
        if wmem is not None and wmem < 7 << 20 <= rmem:
            out.append(_check('udp_buffers', False, 'rmem_max = %d, wmem_max = %d' % (rmem, wmem),
                              'turn on "Automatic network tuning" in Settings', 'rmem_wmem',
                              rmb=round(rmem / (1 << 20), 1), wmb=round(wmem / (1 << 20), 1)))
        else:
            out.append(_check('udp_buffers', ok, 'rmem_max = %d' % rmem,
                              'turn on "Automatic network tuning" in Settings', 'rmem',
                              mb=round(rmem / (1 << 20), 1)))
    except OSError:
        pass
    return out


def clock():
    if not paths.LIVE:
        return []
    ntp = ''
    if shutil.which('timedatectl'):
        ntp = system.run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value']).stdout.strip()
    off = system.clock_offset()
    if off is None:
        # could not reach the time reference: the NTP flag is all there is
        if not ntp:
            return []
        return [_check('clock', ntp == 'yes', 'NTP synchronized: %s' % ntp, 'timedatectl set-ntp true',
                       'ntp_yes' if ntp == 'yes' else 'ntp_no')]
    ok = abs(off) <= system.CLOCK_TOLERANCE
    return [_check('clock', ok, 'off by %+.1f s (NTP synchronized: %s)' % (off, ntp or '?'),
                   'press "Fix", or run: timedatectl set-ntp true', 'clock_ok' if ok else 'clock_off',
                   sec='%+.1f' % off)]


def public_address(s):
    host = (s.get('domain') or s.get('public_host') or '').strip()
    if not host:
        return [_check('address', False, 'server address is not configured', 'set the server address in Settings',
                       'addr_unset')]
    if not certs.is_ip(host):
        try:
            ips = {certs._norm_host(a[4][0].split('%', 1)[0]) for a in socket.getaddrinfo(host, None)}
        except OSError as e:
            return [_check('address', False, '%s does not resolve: %s' % (host, e), 'check the domain\'s DNS records',
                           'dns_fail', host=host)]
        mine = [ip for ip in (system.public_ip(),) if ip]
        if not any(certs._norm_host(ip) in ips for ip in mine):
            mine += [ip for ip in (system.public_ip(v6=True),) if ip]     # IPv6-only / AAAA-only setups
        got = ', '.join(sorted(ips))
        if not mine:
            return [_check('address', None, '%s -> %s (could not look up this server\'s public IP)' % (host, got),
                           key='dns_noip', host=host, ips=got)]
        ok = any(certs._norm_host(ip) in ips for ip in mine)
        return [_check('address', ok, '%s -> %s (this server: %s)' % (host, got, ', '.join(mine)),
                       'point the domain\'s %s record at %s' % ('AAAA' if ':' in mine[0] else 'A', mine[0]),
                       'dns_match', host=host, ips=got, mine=', '.join(mine), rec='AAAA' if ':' in mine[0] else 'A')]
    v6 = ':' in host                     # an IPv6-only server must be compared with its IPv6 egress address
    now = system.public_ip(v6=v6)
    if not now:
        return [_check('address', None, 'could not look up this server\'s public IP', key='ip_unknown')]
    return [_check('address', certs._norm_host(now) == certs._norm_host(host), 'configured %s, actual %s' % (host, now),
                   'the server\'s IP changed: Settings > server address = %s (vps2vpn does this by itself within a day)' % now,
                   'ip_compare', host=host, now=now)]


def outbound():
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen('https://www.gstatic.com/generate_204', timeout=8) as r:
            r.read()
        ms = int((time.monotonic() - t0) * 1000)
        return [_check('internet', True, '%d ms' % ms, key='ms', ms=ms)]
    except OSError as e:
        return [_check('internet', False, str(e)[:160], 'this server cannot reach the internet; check its network / DNS',
                       'net_fail')]


def _swap_total_kb(path='/proc/meminfo'):
    """Total configured swap/zram in KiB from /proc/meminfo, or None if unreadable."""
    try:
        with open(path) as f:
            for line in f:
                if line.startswith('SwapTotal:'):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def resources():
    out = []
    try:
        st = os.statvfs('/')
        free = st.f_bavail * st.f_frsize
        out.append(_check('disk', free > 300 << 20, '%d MB free' % (free >> 20), 'free some disk space',
                          'disk', mb=free >> 20))
    except (OSError, AttributeError):
        pass
    h = system.health()
    if h.get('mem_total'):
        used = h['mem_used'] / h['mem_total']
        out.append(_check('memory', used < 0.92, '%d%% used' % (used * 100), 'upgrade the plan or reduce other programs',
                          'mem', pct=int(used * 100)))
    # Advisory only (#429): small (<1 GB) VPSes without swap/zram have no cushion during traffic spikes.
    mem_mb = system.mem_total_mb()
    if mem_mb < 1024 and _swap_total_kb() == 0:
        out.append(_check('swap', None, 'no swap or zram on a %d MB server' % mem_mb,
                          'consider enabling a 512 MB swap file or zram so traffic spikes do not trigger OOM kills',
                          'low_mem_no_swap', mb=mem_mb))
    return out


def core_processes(s):
    """Open files, memory and threads of each running core: a core that keeps sockets after their clients left
    shows a count that keeps climbing between runs, long before it reaches its limit. Read-only, counts only."""
    out = []
    for name, unit, on in (('xray', cores.XRAY_UNIT, s['reality_enabled']), ('hysteria', cores.HY2_UNIT, s['hy2_enabled']),
                           ('tuic', cores.TUIC_UNIT, s['tuic_enabled'])):
        if not on:
            continue
        pid = system.unit_main_pid(unit)
        if not pid:
            continue        # not running: the service check above already says so
        p = system.process_sample(pid)
        if p is None:
            out.append(_check('core_' + name, None, 'could not read its process information', key='core_unread'))
            continue
        mb = p['rss'] >> 20
        limit = p['fd_limit']
        ok = limit is None or p['fds'] < limit * 0.8
        out.append(_check('core_' + name, ok, '%d open files (limit %s), %d MB, %d threads'
                          % (p['fds'], limit if limit is not None else 'unlimited', mb, p['threads']),
                          'journalctl -u %s -n 50   then: systemctl restart %s' % (unit, unit),
                          'core_proc', fds=p['fds'], limit=limit if limit is not None else '不限', mb=mb, threads=p['threads']))
    return out


def core_restarts(s, now=None):
    """Cores that keep crashing (#430): systemd restarts them within seconds, so the service check above shows
    them running. Counts only systemd's own automatic restarts, as the scheduler recorded them (restarts.py);
    nothing to say before it has recorded any."""
    state = restarts.load()
    now = time.time() if now is None else now
    seen = [(name, unit) for name, unit, on in (
        ('xray', cores.XRAY_UNIT, s['reality_enabled']), ('hysteria', cores.HY2_UNIT, s['hy2_enabled']),
        ('tuic', cores.TUIC_UNIT, s['tuic_enabled'])) if on and unit in state]
    if not seen:
        return []
    n = {name: restarts.recent(state, unit, now) for name, unit in seen}
    bad = [unit for name, unit in seen if n[name] >= restarts.ALERT_AT]
    text = ', '.join('%s %d' % (name, n[name]) for name, _ in seen)
    return [_check('core_restarts', not bad, '%s automatic restarts (crashes) in the last hour' % text,
                   'it keeps crashing; look for the error: journalctl -u %s -n 100' % ' -u '.join(bad),
                   'core_restarts', list=text)]


def versions():
    try:
        with open(os.path.join(os.path.dirname(paths.XRAY_BIN), '.xray-version')) as f:
            v = f.read().strip()
    except OSError:
        return []
    return [_check('xray_version', v == XRAY_VERSION, v, 'bash install.sh   (re-run to get the tested version %s)' % XRAY_VERSION,
                   'xray_ver', v=v, want=XRAY_VERSION)]


def rule_mirror():
    st = rules.mirror_status()
    age = st['age']
    fix = 'press "Update routing rules now"; the server needs to reach github.com'
    if (not st['present'] or st['missing'] or age is None or age >= 3 * 86400) and joined_only():
        # Apps take their rule files from the main server's address: a server that only serves the main server's
        # accounts never hands one out, and a missing file here was shown in red for nothing.
        return [_check('rules', True, 'not needed: a joined server, apps get the rules from the main server',
                       '', 'rules_joined')]
    if not st['present']:
        return [_check('rules', False, 'never', fix, 'rules_never')]
    if st['missing']:
        return [_check('rules', False,
                       'partial: %d of %d rule files (%d missing)' % (st['present'], st['expected'], st['missing']),
                       fix, 'rules_partial', present=st['present'], expected=st['expected'], missing=st['missing'])]
    return [_check('rules', age is not None and age < 3 * 86400,
                   'updated %s hours ago' % (age // 3600),
                   fix, 'rules_age', h=age // 3600)]


def joined_only():
    """A server another (main) server has joined, with no accounts of its own: no app ever uses its links."""
    if not db.settings().get('node_master'):
        return False
    return all(u.get('remote_id') for u in db.users())


def speed_limits():
    """Accounts with a speed limit on a server that cannot hold them to it."""
    from . import shaper
    # the accounts this server's cores serve (not those only on other servers, nor a slowed-down one sent to
    # servers that can hold it to its speed)
    limited = [u for u in cores.active_users() if db.limit_mbps(u) > 0]
    if not limited:
        return []
    n = len(limited)
    if shaper.active():
        st = shaper.status()
        ok = not st['error']
        # `vps2vpn doctor` runs in its own process, where nothing has been applied yet: name the card it would use
        dev = st['dev'] or shaper.default_dev()
        detail, key = st['error'], 'limits_err'
        if ok and not (dev and shaper.intact(dev, cores.limits(limited))):
            # checked on the machine itself (card, ifb device, ingress redirect, nft rule, and each account's
            # class, rate and mark): this process applied
            # nothing, the panel may have failed to, or a firewall reload took part of it away
            ok, detail, key = False, 'the speed limits are not (fully) set up on %s' % (dev or 'the network card'), 'limits_partial'
        return [_check('speed_limits', ok, '%d account%s limited on %s' % (n, '' if n == 1 else 's', dev) if ok else detail,
                       'vps2vpn apply --force   (then see journalctl -u vps2vpn)',
                       'limits_ok' if ok else key, n=n, dev=dev or '')]
    if not shaper.available():
        return [_check('speed_limits', None, '%d account%s a speed limit, but this kernel has no tc/ifb '
                       '(container VPS?): they run at full speed' % (n, ' has' if n == 1 else 's have'),
                       key='limits_unsupported', n=n)]
    return [_check('speed_limits', False, 'the Xray/TUIC services may not mark traffic yet',
                   'bash install.sh   (re-run once: it lets the cores mark limited accounts)', 'limits_nomark')]


# What the panel's "Fix" button does for a failed check: (check id, detail key or None for any) -> action.
# Actions are carried out by web.Handler.api_doctor_fix. Checks not listed need the owner (a provider firewall,
# a bigger plan) and keep only their written advice.
REPAIRS = {
    'service_xray': 'restart', 'service_hysteria': 'restart', 'service_tuic': 'restart', 'hysteria_api': 'restart',
    'port_hopping': 'restart', 'core_xray': 'restart', 'core_hysteria': 'restart', 'core_tuic': 'restart',
    ('hysteria_port', 'udp_nobody'): 'restart', ('tuic_port', 'udp_nobody'): 'restart', ('egress_filter', 'egress'): 'restart',
    ('speed_limits', 'limits_partial'): 'restart', ('speed_limits', 'limits_err'): 'restart',
    'reality_camouflage': 'camouflage',
    ('certificate', 'le'): 'cert', ('certificate', 'le_failing'): 'cert', ('certificate', 'self_failed'): 'cert', ('certificate', 'self_pending'): 'cert',
    'bbr': 'tune', 'fq': 'tune', 'udp_buffers': 'tune',
    'clock': 'clock',
    'rules': 'rules',
    'xray_version': 'reinstall', ('speed_limits', 'limits_nomark'): 'reinstall',
    'disk': 'cleanup',
}
ACTIONS = frozenset(REPAIRS.values())


def repair_for(r):
    """The action that fixes this result, or '' (it is fine, or only the owner can fix it)."""
    if r.get('ok') is True or (r.get('key') or '') in NEUTRAL_KEYS:
        return ''
    return REPAIRS.get((r.get('id'), r.get('key') or ''), REPAIRS.get(r.get('id'), ''))


def fix_clock(log=print):
    """The "Fix" for a wrong clock (slow: NTP gets a few seconds before the clock is stepped)."""
    try:
        off = system.clock_offset()
        if off is None:
            log('clock: could not measure the time difference (no route to the time reference)')
            return
        after = system.set_clock(off, log)
        log('clock: was %+.1f s off, now %s' % (off, 'unknown' if after is None else '%+.1f s' % after))
    except Exception as e:
        log('clock fix failed: %s' % e)


def carry_out(acts, s, log, apply, start_cert=None):
    """Do the repairs `acts` (names from ACTIONS). Quick ones are done before returning; restarts (through
    `apply(force=True)`), certificates (`start_cert(s)` -> False when one is already being issued), the clock and
    a reinstall go on in the background. Returns (done, {action: why it failed})."""
    import threading
    from . import cluster, upgrade
    done, failed = [], {}
    restart = 'restart' in acts
    for a in acts:
        try:
            if a == 'camouflage':
                best, _ = system.best_target()
                if best and best != s['reality_target']:
                    db.set_settings(reality_target=best)
                    log('camouflage site changed by the health check: %s -> %s' % (s['reality_target'], best))
                    cluster.sync_soon()
                restart = True
            elif a == 'tune':
                db.set_settings(tune_network=True)
                res = system.tune_network(True)
                if res and res.startswith('partial'):
                    log('network tuning %s' % res.replace('\n', ' '))
            elif a == 'rules':
                rules.refresh_in_background(log)
            elif a == 'cert':
                if start_cert is None or not start_cert(s):
                    failed[a] = 'busy' if start_cert else 'panel_only'
                    continue
            elif a == 'clock':
                threading.Thread(target=fix_clock, args=(log,), daemon=True, name='clock-fix').start()
            elif a == 'reinstall':
                ok, why = upgrade.start(s, log, reinstall=True, why='health check')
                if not ok:
                    failed[a] = why
                    continue
            elif a == 'cleanup':
                system.cleanup_disk(log)
            done.append(a)
        except Exception as e:             # one repair failing must not stop the others
            failed[a] = str(e)[:200]
            log('repair %s failed: %s' % (a, e))
    if restart and 'reinstall' not in done:      # the installer restarts everything itself
        apply(force=True)
    return done, failed


def forwards():
    """Joined servers reached through an SSH forward on this machine (add-server --via / server-via): is each
    forward's local port open? A closed one means the main server cannot change accounts there."""
    from . import cluster
    via = [(x['name'], cluster.via_of(x)) for x in db.settings().get('servers') or []
           if x.get('enabled', True) and cluster.via_of(x)]
    if not via:
        return []
    down = []
    for name, v in via:
        try:
            ip, port = cluster.parse_via(v)
            socket.create_connection((ip, port), timeout=2).close()
        except (OSError, ValueError):
            down.append('%s (%s)' % (name, v))
    detail = ('%d forwards open' % len(via)) if not down else 'not open: %s' % ', '.join(down)
    return [_check('forwards', not down, detail,
                   'start the SSH forward again (its systemd unit) and check the joined server\'s sshd allows it',
                   'forwards_ok' if not down else 'forwards_down', n=len(via), down='、'.join(down))]


def legacy_compat():
    """Shown only while tools/legend_import.py's compatibility file is there (apps of a panel moved over still log
    in the old way). Not a problem by itself; red only when the old certificate those apps pinned runs out soon."""
    from . import legacycompat
    sm = legacycompat.summary()
    if sm is None:
        return []
    soon = None
    if sm['cert_until']:
        soon = sm['cert_until'] <= time.strftime('%Y-%m-%d', time.gmtime(time.time() + 30 * 86400))
    last = (time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(sm['last_hy2'])) if sm['last_hy2']
            else 'none since the panel started')
    detail = ('%s: bare HY2 password %s, %d old TUIC logins, old certificate %s; last old-style HY2 login: %s'
              % (sm['file'], 'accepted' if sm['hy2_bare'] else 'off', sm['tuic'],
                 'until %s' % sm['cert_until'] if sm['cert_until'] else 'not used', last))
    return [_check('legacy_compat', not soon, detail,
                   'the old certificate runs out soon: have every app refresh its subscription, then delete /etc/vps2vpn/%s'
                   % sm['file'], 'legacy', file=sm['file'], tuic=sm['tuic'], until=sm['cert_until'] or '-',
                   bare='接受' if sm['hy2_bare'] else '不接受',
                   last=time.strftime('%m-%d %H:%M', time.gmtime(sm['last_hy2'])) if sm['last_hy2'] else '面板启动以来没有')]


def run_all():
    s = db.settings()
    tasks = (
        ('services', services, (s,)),
        ('reality_handshake', reality_handshake, (s,)),
        ('hysteria_api', hysteria_api, (s,)),
        ('udp_listening', udp_listening, (s,)),
        ('port_hopping', port_hopping, (s,)),
        ('egress_filter', egress_filter, (s,)),
        ('certificate', certificate, (s,)),
        ('kernel', kernel, (s,)),
        ('core_processes', core_processes, (s,)),
        ('core_restarts', core_restarts, (s,)),
        ('clock', clock, ()),
        ('outbound', outbound, ()),
        ('resources', resources, ()),
        ('versions', versions, ()),
        ('rule_mirror', rule_mirror, ()),
        ('speed_limits', speed_limits, ()),
        ('forwards', forwards, ()),
        ('legacy_compat', legacy_compat, ()),
        ('address', public_address, (s,)),
    )

    def _run(item):
        cid, fn, args = item
        try:
            return fn(*args)
        except Exception as e:      # a broken check must not hide the others
            return [_check(cid, None, 'check failed: %s' % e, key='check_failed')]

    out = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for batch in pool.map(_run, tasks):
            out += batch
    for r in out:
        r['repair'] = repair_for(r)
    return out


# --- the panel's language -----------------------------------------------------------------------------
# id -> (name, what to do when it fails). Plain words: the person reading this may not run commands.
ZH_NAMES = {
    'service_panel': ('面板服务', ''),
    'service_xray': ('REALITY 服务（Xray）', '点击「自动修复」重启它；仍然不行，就看下方「最近日志」里的报错'),
    'service_hysteria': ('Hysteria 2 服务', '点击「自动修复」重启它；仍然不行，可能是 UDP 端口被占用，请在设置中更换端口'),
    'service_tuic': ('TUIC 服务（sing-box）', '点击「自动修复」重启它；仍然不行，可能是 UDP 端口被占用，请在设置中更换端口'),
    'reality_camouflage': ('伪装网站可用', '点击「自动修复」，自动换成现在最快的伪装网站；之后大家的 App 要更新一次订阅'),
    'hysteria_api': ('Hysteria 2 响应', '点击「自动修复」重启它'),
    'hysteria_port': ('UDP 端口归属', '这个 UDP 端口被其他程序占用，请在设置中更换端口'),
    'tuic_port': ('TUIC 端口归属', '这个 UDP 端口被其他程序占用，请在设置中更换 TUIC 端口'),
    'port_hopping': ('端口跳跃规则', '点击「自动修复」重新写入规则'),
    'egress_filter': ('内网访问保护', '点击「自动修复」重新写入规则；没有 nftables 时请先在服务器上安装 nftables'),
    'certificate': ('证书', '在云服务商防火墙中放行 TCP 80，再点击「自动修复」重新申请。在此之前订阅链接使用 HTTP，链接和其中的账号信息可能在传输途中被读取或篡改'),
    'bbr': ('BBR 加速', '点击「自动修复」打开自动网络调优；仍然不行，说明内核太旧，需要升级系统'),
    'fq': ('fq 控速队列', '点击「自动修复」打开自动网络调优；BBR 需要 fq 队列配合才能发挥最佳带宽与低延迟'),
    'udp_buffers': ('UDP 缓冲区', '点击「自动修复」打开自动网络调优'),
    'clock': ('系统时间', '时间不准会导致无法连接、两步验证码不对；点击「自动修复」校准时间'),
    'internet': ('服务器访问外网', '服务器自己无法访问外网，请检查云服务商的网络和 DNS 设置'),
    'disk': ('磁盘空间', '点击「自动修复」清理系统日志和安装包缓存；仍然不够，就删掉服务器上不用的大文件或升级套餐'),
    'memory': ('内存', '关闭服务器上其他占用内存的程序，或升级套餐'),
    'swap': ('虚拟内存（Swap / zram）', ''),
    'xray_version': ('内核版本', '点击「自动修复」重新安装一次（约 1–2 分钟，用户和设置都保留）'),
    'rules': ('分流规则', '点击「自动修复」立即更新；仍然失败，说明服务器访问不了 github.com'),
    'address': ('服务器地址', 'IP 变化后，vps2vpn 会在一天内自动更新；如需立即生效，请在设置中把服务器地址改成新 IP'),
    'speed_limits': ('按账号限速', '点击「自动修复」；容器 VPS 不支持限速，这些账号按全速使用'),
    # a check that failed by itself is reported under its function's name
    'services': ('服务', ''), 'reality_handshake': ('伪装网站可用', ''), 'udp_listening': ('UDP 端口归属', ''),
    'kernel': ('内核参数', ''), 'outbound': ('服务器访问外网', ''), 'resources': ('磁盘和内存', ''),
    'versions': ('内核版本', ''), 'rule_mirror': ('分流规则', ''),
    'core_xray': ('Xray 资源占用', '打开的连接接近上限：点击「自动修复」重启它'),
    'core_hysteria': ('Hysteria 2 资源占用', '打开的连接接近上限：点击「自动修复」重启它'),
    'core_tuic': ('TUIC 资源占用', '打开的连接接近上限：点击「自动修复」重启它'),
    'core_processes': ('内核资源占用', ''),
    'core_restarts': ('内核崩溃次数', '有内核一小时内反复崩溃（每次都被自动重启，在线的人会断线）：看下方「最近日志」里的报错；内存不够时升级套餐'),
    'forwards': ('到子服务器的 SSH 转发', '重新启动那条 SSH 转发（它的 systemd 服务），并确认子服务器的 sshd 允许这个转发'),
    'legacy_compat': ('旧软件过渡兼容', '旧证书快到期了：让大家的软件都更新一次订阅，然后删掉服务器上的这个兼容文件'),
}


def _hours_zh(a):
    return '不到 1 小时前更新' if not a.get('h') else '%d 小时前更新' % a['h']


ZH_DETAIL = {
    'unit': '服务名 {unit}',
    'skip_xray': '已跳过：Xray 没有运行（见上一项）',
    'skip_hy2': '已跳过：Hysteria 没有运行（见上一项）',
    'tls': '{ver}，耗时 {ms} ms',
    'cert_mismatch': '伪装网站返回的证书不对',
    'reality_down': 'Xray 没有响应，或者这台服务器访问不了 {target}',
    'hy2_online': '当前在线 {n} 个连接',
    'hy2_silent': 'Hysteria 2 的统计接口没有响应',
    'udp_owner': 'UDP {port} 由 {owner} 占用',
    'udp_nobody': 'UDP {port} 上没有程序在监听',
    'hop': '端口范围 {range}',
    'egress': '代理内核不能连接内网地址',
    'egress_nonft': '没有安装 nft：代理内核可能被诱导连接内网地址',
    'le': '{host} 使用 Let\'s Encrypt 证书',
    'le_failing': '{host} 的 Let\'s Encrypt 证书 {until} 到期，续期失败：{why}',
    'self_chosen': '自签名证书（在设置中选择）：订阅链接使用 HTTP，不加密',
    'self_pending': '自签名证书：订阅链接使用 HTTP，不加密；还没有申请 Let\'s Encrypt 证书',
    'self_failed': '自签名证书：订阅链接使用 HTTP，不加密；申请 Let\'s Encrypt 证书失败',
    'bbr_on': '已开启 BBR',
    'bbr_off': '没有使用 BBR',
    'fq_on': '已开启 fq（配合 BBR 控速）',
    'fq_off': '当前为 {qdisc}（BBR 需要 fq 队列）',
    'rmem': '接收缓冲区上限 {mb} MB',
    'rmem_wmem': '接收缓冲区 {rmb} MB，发送缓冲区仅 {wmb} MB',
    'ntp_yes': '已与时间服务器同步',
    'ntp_no': '没有与时间服务器同步',
    'clock_ok': '与标准时间相差 {sec} 秒',
    'clock_off': '与标准时间相差 {sec} 秒，太多了',
    'addr_unset': '还没有设置服务器地址',
    'dns_fail': '域名 {host} 解析失败',
    'dns_noip': '{host} 解析到 {ips}（查不到本机的公网 IP）',
    'dns_match': '{host} 解析到 {ips}（本机 {mine}）',
    'ip_unknown': '查不到本机的公网 IP',
    'ip_compare': '设置的地址 {host}，实际 {now}',
    'ms': '耗时 {ms} ms',
    'net_fail': '访问外网失败',
    'disk': '剩余 {mb} MB',
    'mem': '已用 {pct}%',
    'low_mem_no_swap': '内存只有 {mb} MB 且未开启 swap/zram，建议增加 512 MB swap 或 zram 以防高峰 OOM',
    'core_proc': '打开 {fds} 个文件（上限 {limit}），内存 {mb} MB，{threads} 个线程',
    'core_unread': '读不到它的进程信息',
    'core_restarts': '最近一小时崩溃后自动重启的次数：{list}',
    'xray_ver': '当前 {v}，测试过的版本 {want}',
    'rules_age': _hours_zh,
    'rules_partial': '只下载了一部分（{present}/{expected}，缺少 {missing} 个文件）',
    'rules_never': '从未更新',
    'rules_joined': '不需要：这是加入到主服务器的服务器，软件从主服务器下载规则',
    'limits_ok': '{n} 个账号在网卡 {dev} 上限速',
    'limits_partial': '限速没有完全生效（网卡 {dev}）',
    'limits_err': '限速设置失败',
    'limits_unsupported': '{n} 个账号设置了限速，但内核不支持 tc/ifb（可能是容器 VPS），这些账号按全速使用',
    'limits_nomark': '内核服务可能还不能标记限速账号的流量',
    'check_failed': '这一项检查本身出错了',
    'forwards_ok': '{n} 条转发都通',
    'forwards_down': '不通：{down}',
    'legacy': '从旧面板迁过来的软件还能按旧方式登录（{file}）：HY2 只发密码：{bare}，{tuic} 个旧 TUIC 账号，旧证书到 {until}；最近一次旧方式登录：{last}',
}
ZH_PLAIN = {True: '正常', False: '有问题', None: '无法判断'}
# Intentional or expected-unavailable ok=None states that should stay neutral rather than "unknown".
NEUTRAL_KEYS = frozenset({'skip_xray', 'skip_hy2', 'self_chosen', 'limits_unsupported', 'low_mem_no_swap'})


def is_unknown(r):
    """True when a check crashed or could not verify (ok is None, excluding intentional skips)."""
    return r.get('ok') is not True and r.get('ok') is not False and (r.get('key') or '') not in NEUTRAL_KEYS


def check_state(r):
    if r.get('ok') is True:
        return 'ok'
    if r.get('ok') is False:
        return 'bad'
    return 'skipped' if (r.get('key') or '') in NEUTRAL_KEYS else 'unknown'


def localized(results, lang):
    """The results as the panel shows them: name, detail and fix in `lang`; `orig` is the English detail when it
    was translated (the panel shows it on hover / a click). English keeps the server's own text."""
    out = []
    for r in results:
        r = dict(r)
        state = check_state(r)
        if lang == 'en':
            r.update(name=r['id'].replace('_', ' '), orig='', state=state)
            out.append(r)
            continue
        name, fix = ZH_NAMES.get(r['id'], (r['id'].replace('_', ' '), ''))
        tpl, args = ZH_DETAIL.get(r.get('key') or ''), r.get('args') or {}
        try:
            zh = tpl(args) if callable(tpl) else tpl.format(**args) if tpl else ''
        except (KeyError, IndexError, ValueError):
            zh = ''
        if not zh and r.get('detail'):
            zh = ZH_PLAIN.get(r.get('ok'), '无法判断')    # no translation: a word, and the original on hover
        r.update(name=name, orig=r.get('detail') or '', detail=zh, state=state,
                 fix=(fix or r.get('fix') or '') if r.get('ok') is False else '')
        out.append(r)
    return out


def report_text(results):
    mark = {True: ' OK ', False: 'FAIL', None: ' -- '}
    lines = []
    for r in results:
        lines.append('[%s] %-20s %s' % (mark.get(r.get('ok'), ' ?? '), r['id'], r.get('detail', '')))
        if r.get('fix'):
            lines.append('       fix: ' + r['fix'])
    bad = sum(r.get('ok') is False for r in results)
    unk = sum(is_unknown(r) for r in results)
    if not results:
        summary = 'No checks ran.'
    elif bad and unk:
        summary = '%d problem(s) found, %d unknown.' % (bad, unk)
    elif bad:
        summary = '%d problem(s) found.' % bad
    elif unk:
        summary = '%d check(s) unknown (could not complete).' % unk
    else:
        summary = 'All good.'
    lines.append('\n' + summary)
    return '\n'.join(lines)


def dump(results):
    return json.dumps(results, ensure_ascii=False)
