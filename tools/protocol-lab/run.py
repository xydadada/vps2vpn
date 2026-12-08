#!/usr/bin/env python3
"""vps2vpn protocol lab (server #210 #211 #222, client #203 #205 #224). Run as root on the TEST server only.

Lab cores are separate processes started from copies of /etc/vps2vpn/{xray,hysteria,tuic}.json: listening on
10.200.0.1 (lab veth) on ports 24xxx, no stats/API listeners, so the production services are never touched.
The client is the app's pinned mihomo (./mihomo) inside netns labc; requests go host -> vctl -> mihomo -> vlab(netem)
-> lab core -> 1.2.3.4 targets (targets.py).

  python3 run.py check            # start every lab core + mihomo once and do one request through each
  python3 run.py e210|e211|e222|e205|e203|e224 [--quick]
  python3 run.py all [--quick]
  python3 run.py e224d|e173 [--quick]   # 2026-12-03: #224 by direction, #173 transport choice on weak / UDP-policed links
  python3 run.py new [--quick]          # e224d then e173
  python3 run.py e173u [--quick]        # #173 fix: client core's UDP throttling check per profile (needs ./udpcheck-lab.test)
  python3 run.py e224f [--quick]        # #224 follow-up: fresh vs shifted connection, server PMTUD on/off (~25 min)
  python3 run.py e427|e427f|e428|e428w [--quick]  # 2026-12-07: #427 latency / failover, #428 throughput / TCP buffers
  python3 run.py tune [--quick]   # e427 e427f e428 e428w, then summarize (~2 h, --quick ~45 min)
  python3 run.py e478 [--quick]   # 2026-12-08: #478 Hysteria 2 download collapse at 250 ms (~40 min, --quick ~15)
  python3 run.py summarize        # results/*.jsonl -> results/summary.md
"""
import http.client, json, os, random, re, signal, socket, ssl, statistics, struct, subprocess, sys, threading, time, urllib.request

LAB = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(LAB, 'results'); LOGS = os.path.join(LAB, 'logs'); RUN = os.path.join(LAB, 'run')
for d in (RES, LOGS, RUN):
    os.makedirs(d, exist_ok=True)
ETC = '/etc/vps2vpn'
BIN = '/usr/local/lib/vps2vpn'
MIHOMO = os.path.join(LAB, 'mihomo')
PROXIES = json.load(open(os.path.join(LAB, 'proxies.json')))   # {"vless": {...}, "hysteria2": {...}, "tuic": {...}}
CTL = '10.201.0.2'; CORE_IP = '10.200.0.1'
TARGET = ('1.2.3.4', 18080); ECHO = ('1.2.3.4', 19999)
QUICK = '--quick' in sys.argv
PROCS = []


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def sh(*cmd, check=True):
    return subprocess.run(cmd, check=check, capture_output=True, text=True).stdout


def netem(rtt, loss, mtu=1500, mode='both'):
    sh(os.path.join(LAB, 'net.sh'), 'netem', str(rtt), str(loss), str(mtu), mode)


def police(pps):
    sh(os.path.join(LAB, 'net.sh'), 'police', str(pps or 'off'))


class Proc:
    def __init__(self, name, argv, env=None, netns=False):
        self.name, self.argv, self.env, self.netns = name, argv, env, netns
        self.start()

    def start(self):
        argv = (['ip', 'netns', 'exec', 'labc'] if self.netns else []) + self.argv
        self.logf = open(os.path.join(LOGS, self.name + '.log'), 'a')
        self.p = subprocess.Popen(argv, stdout=self.logf, stderr=subprocess.STDOUT, env=dict(os.environ, **(self.env or {})))
        if self not in PROCS:
            PROCS.append(self)

    @property
    def pid(self):
        return self.p.pid

    def kill(self, sig=signal.SIGTERM, wait=True):
        try:
            self.p.send_signal(sig)
            if wait:
                self.p.wait(10)
        except Exception:
            try:
                self.p.kill(); self.p.wait(5)
            except Exception:
                pass

    def restart(self, sig=signal.SIGTERM):
        self.kill(sig); self.start()

    def log_count(self, needle):
        try:
            with open(os.path.join(LOGS, self.name + '.log'), errors='replace') as f:
                return sum(1 for line in f if needle in line)
        except OSError:
            return 0


def stop_all():
    for p in PROCS[::-1]:
        p.kill()
    PROCS.clear()


def wait_port(host, port, timeout=20, udp=False):
    end = time.time() + timeout
    while time.time() < end:
        if udp:
            if f':{port:x}'.upper() in open('/proc/net/udp').read().upper():
                return True
        else:
            try:
                socket.create_connection((host, port), 1).close(); return True
            except OSError:
                pass
        time.sleep(0.2)
    raise RuntimeError('port %s:%s did not open' % (host, port))


# ---------------------------------------------------------------- lab cores
def xray(port, handshake=4, buffer=64, tfo=False):
    c = json.load(open(os.path.join(ETC, 'xray.json')))
    c.pop('api', None); c.pop('stats', None)
    c['policy'] = {'levels': {'0': {'handshake': handshake, 'connIdle': 300, 'bufferSize': buffer}}, 'system': {}}
    c['log'] = {'loglevel': 'info', 'access': 'none'}
    c['inbounds'] = [i for i in c['inbounds'] if i.get('protocol') == 'vless'][:1]
    c['inbounds'][0].update(listen=CORE_IP, port=port)
    if tfo:                    # e427: server-side TCP Fast Open on the Reality listener
        c['inbounds'][0]['streamSettings'].setdefault('sockopt', {})['tcpFastOpen'] = True
    c['routing']['rules'] = [r for r in c['routing']['rules'] if r.get('outboundTag') != 'api' and 'inboundTag' not in r]
    path = os.path.join(RUN, 'xray-%d.json' % port); json.dump(c, open(path, 'w'))
    p = Proc('xray-%d' % port, [os.path.join(BIN, 'xray'), 'run', '-c', path], env={'XRAY_LOCATION_ASSET': BIN})
    wait_port(CORE_IP, port); return p


def hysteria(port, pmtud=None, win_scale=None, congestion=None, bbr_debug=False):
    c = json.load(open(os.path.join(ETC, 'hysteria.json')))
    c.pop('trafficStats', None); c['listen'] = '%s:%d' % (CORE_IP, port)
    if congestion:             # e478: server congestion control {'type': 'bbr'|'reno', 'bbrProfile': ...}
        c['congestion'] = congestion
    if win_scale:              # e428: server receive windows (they bound upload) times win_scale
        q = c.setdefault('quic', {})
        for k in ('initStreamReceiveWindow', 'maxStreamReceiveWindow', 'initConnReceiveWindow', 'maxConnReceiveWindow'):
            if k in q:
                q[k] = int(q[k] * win_scale)
    if pmtud is not None:      # e224f: Path MTU discovery on (production) / off
        c.setdefault('quic', {})['disablePathMTUDiscovery'] = not pmtud
    path = os.path.join(RUN, 'hy2-%d.json' % port); json.dump(c, open(path, 'w'))
    env = {'HYSTERIA_LOG_LEVEL': 'info'}
    if bbr_debug:              # e478: BBR prints its phase changes (STARTUP / DRAIN / PROBE_BW / PROBE_RTT) to the log
        env['HYSTERIA_BBR_DEBUG'] = '1'
    p = Proc('hy2-%d' % port, [os.path.join(BIN, 'hysteria'), 'server', '-c', path], env=env)
    wait_port(CORE_IP, port, udp=True); time.sleep(0.5); return p


def tuic(port):
    c = json.load(open(os.path.join(ETC, 'tuic.json')))
    c.pop('experimental', None); c['log'] = {'level': 'info'}
    c['inbounds'][0].update(listen=CORE_IP, listen_port=port)
    path = os.path.join(RUN, 'tuic-%d.json' % port); json.dump(c, open(path, 'w'))
    p = Proc('tuic-%d' % port, [os.path.join(BIN, 'sing-box'), 'run', '-c', path])
    wait_port(CORE_IP, port, udp=True); time.sleep(0.5); return p


def mihomo(name, kind, core_port, mixed_port, **override):
    px = dict(PROXIES[kind]); orig = px['server']
    px.update(name='P', server=CORE_IP, port=core_port)
    px.pop('ports', None); px.pop('hop-interval', None)   # no port hopping in the lab: one fixed lab core port
    if kind in ('hysteria2', 'tuic') and not px.get('sni') and not orig.replace('.', '').isdigit():
        px['sni'] = orig
    px.update(override)
    cfg = {'mixed-port': mixed_port, 'allow-lan': True, 'bind-address': '*', 'mode': 'rule', 'log-level': 'info',
           'ipv6': False, 'proxies': [px], 'rules': ['MATCH,P'],
           'profile': {'store-selected': False, 'store-fake-ip': False},
           'external-controller': '%s:%d' % (CTL, mixed_port + 1000)}
    d = os.path.join(RUN, 'mihomo-' + name); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, 'config.yaml'); json.dump(cfg, open(path, 'w'))
    p = Proc('mihomo-' + name, [MIHOMO, '-d', d, '-f', path], netns=True)
    open_mixed(mixed_port, mixed_port + 1000); return p


def open_mixed(mixed_port, controller):
    """The client's core (FlClash fork) does not open config listeners at start (the app does it over the API),
    so open the mixed port through the external controller, as the app does."""
    wait_port(CTL, controller)
    body = json.dumps({'allow-lan': True, 'bind-address': '*', 'lan-allowed-ips': ['0.0.0.0/0', '::/0'],
                       'mixed-port': mixed_port})
    hc = http.client.HTTPConnection(CTL, controller, timeout=10)
    hc.request('PATCH', '/configs', body, {'Content-Type': 'application/json'})
    r = hc.getresponse(); r.read(); hc.close()
    if r.status >= 300:
        raise RuntimeError('mihomo PATCH /configs: http %d' % r.status)
    wait_port(CTL, mixed_port)


# ---------------------------------------------------------------- client side helpers
def http_get(port, path='/204', timeout=30):
    """One request through mihomo's mixed port, new connection (= new upstream proxy connection for TCP protocols)."""
    t0 = time.monotonic()
    try:
        s = socket.create_connection((CTL, port), 5)
        s.settimeout(timeout)
        s.sendall(('GET http://%s:%d%s HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n' %
                   (TARGET[0], TARGET[1], path, TARGET[0], TARGET[1])).encode())
        first = s.recv(64)
        dt = time.monotonic() - t0
        s.close()
        if not first:
            return False, dt, 'eof'
        code = first.split(b' ')[1:2]
        ok = code in ([b'204'], [b'200'])
        return ok, dt, None if ok else 'http ' + (code[0].decode() if code else '?')
    except socket.timeout:
        return False, time.monotonic() - t0, 'timeout'
    except OSError as e:
        return False, time.monotonic() - t0, type(e).__name__


def until_ok(port, budget=60, each=5):
    t0 = time.monotonic(); fails = 0
    while time.monotonic() - t0 < budget:
        ok, _, _ = http_get(port, timeout=each)
        if ok:
            return time.monotonic() - t0, fails
        fails += 1; time.sleep(0.2)
    return None, fails


def download(port, seconds=15, streams=1, warm=3):
    """Goodput in Mbit/s over [warm, seconds] for `streams` parallel downloads."""
    marks = []; lock = threading.Lock(); errs = []

    def one():
        try:
            s = socket.create_connection((CTL, port), 5); s.settimeout(10)
            s.sendall(('GET http://%s:%d/down HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n' % (TARGET + TARGET)).encode())
            t0 = time.monotonic(); buf = bytearray(1 << 20); got = 0
            while time.monotonic() - t0 < seconds:
                n = s.recv_into(buf)
                if not n:
                    break
                got += n
                with lock:
                    marks.append((time.monotonic(), n))
            s.close()
        except OSError as e:
            errs.append(type(e).__name__)
    t0 = time.monotonic()
    th = [threading.Thread(target=one) for _ in range(streams)]
    [t.start() for t in th]; [t.join() for t in th]
    b = sum(n for t, n in marks if t - t0 >= warm)
    return b * 8 / 1e6 / max(seconds - warm, 1e-9), sum(n for _, n in marks), errs


def _tunnel(port, tls, timeout=10):
    """A CONNECT tunnel to the target through mihomo: plain HTTP on :18080, or TLS on :18443 (so Vision splices)."""
    tp = 18443 if tls else 18080
    s = socket.create_connection((CTL, port), 5); s.settimeout(timeout)
    s.sendall(b'CONNECT 1.2.3.4:%d HTTP/1.1\r\nHost: 1.2.3.4:%d\r\n\r\n' % (tp, tp))
    head = b''
    while b'\r\n\r\n' not in head:
        d = s.recv(4096)
        if not d:
            raise OSError('connect eof')
        head += d
    if b' 200' not in head.split(b'\r\n')[0]:
        raise OSError('connect refused')
    if tls:
        ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        s = ctx.wrap_socket(s)
    return s, '1.2.3.4:%d' % tp


def transfer(port, seconds=12, streams=1, warm=3, up=False, tls=False):
    """Goodput in Mbit/s over [warm, seconds]: download (client counts) or upload (the target counts, so buffering in
    mihomo is not mistaken for progress)."""
    if not up and not tls:
        mbps, total, errs = download(port, seconds, streams, warm)
        return mbps, errs
    marks = []; lock = threading.Lock(); errs = []; tag = 'u%x' % random.getrandbits(40)

    def one(i):
        try:
            s, host = _tunnel(port, tls)
            t0 = time.monotonic()
            if up:
                s.sendall(('POST /up?id=%s-%d HTTP/1.1\r\nHost: %s\r\nContent-Length: %d\r\n\r\n' % (tag, i, host, 1 << 40)).encode())
                chunk = bytes(256 << 10)
                while time.monotonic() - t0 < seconds:
                    s.sendall(chunk)
            else:
                s.sendall(('GET /down HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n' % host).encode())
                buf = bytearray(1 << 20)
                while time.monotonic() - t0 < seconds:
                    n = s.recv_into(buf)
                    if not n:
                        break
                    with lock:
                        marks.append((time.monotonic(), n))
            s.close()
        except OSError as e:
            errs.append(type(e).__name__)
    t0 = time.monotonic()
    th = [threading.Thread(target=one, args=(i,)) for i in range(streams)]
    [t.start() for t in th]; [t.join() for t in th]
    if up:
        time.sleep(0.5)
        try:
            with urllib.request.urlopen('http://%s:%d/upstat?id=%s&warm=%s&seconds=%s' % (TARGET + (tag, warm, seconds)), timeout=5) as r:
                b = json.load(r)['bytes']
        except Exception as e:
            errs.append('upstat ' + type(e).__name__); b = 0
    else:
        b = sum(n for t, n in marks if t - t0 >= warm)
    return b * 8 / 1e6 / max(seconds - warm, 1e-9), errs


class Socks5UDP:
    def __init__(self, port, target=ECHO):
        self.c = socket.create_connection((CTL, port), 5)
        self.c.sendall(b'\x05\x01\x00'); assert self.c.recv(2) == b'\x05\x00'
        self.c.sendall(b'\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00')
        r = self.c.recv(10); assert r[1] == 0, 'udp associate refused'
        host = socket.inet_ntoa(r[4:8]); uport = struct.unpack('>H', r[8:10])[0]
        self.relay = (CTL if host in ('0.0.0.0', '127.0.0.1') else host, uport)
        self.u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.u.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        self.hdr = b'\x00\x00\x00\x01' + socket.inet_aton(target[0]) + struct.pack('>H', target[1])

    def send(self, payload):
        self.u.sendto(self.hdr + payload, self.relay)

    def recv(self, timeout):
        self.u.settimeout(timeout)
        d = self.u.recv(65535)
        return d[10:]

    def close(self):
        self.u.close(); self.c.close()


def proc_stat(pid):
    out = {}
    try:
        out['fds'] = len(os.listdir('/proc/%d/fd' % pid))
        for line in open('/proc/%d/status' % pid):
            if line.startswith(('VmRSS', 'Threads')):
                k, v = line.split(':'); out[k] = int(v.split()[0])
        f = open('/proc/%d/stat' % pid).read().rsplit(')', 1)[1].split()
        out['cpu_ticks'] = int(f[11]) + int(f[12])
    except OSError:
        pass
    return out


def ss_count(port, state):
    out = sh('ss', '-Htan', 'state', state, '( sport = :%d )' % port, check=False)
    return len([l for l in out.splitlines() if l.strip()])


def writer(name):
    f = open(os.path.join(RES, name + '.jsonl'), 'a')

    def w(**rec):
        rec['ts'] = round(time.time(), 3)
        f.write(json.dumps(rec) + '\n'); f.flush()
    return w


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p / 100; lo = int(k); hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


# ---------------------------------------------------------------- experiments
def e210():
    """Xray VLESS header-read deadline 4s (control) vs 6s vs 8s, cold connections, randomised interleaving."""
    w = writer('e210'); arms = {4: 24443, 6: 24453, 8: 24463}; mixed = {4: 7810, 6: 7811, 8: 7812}
    cores = {h: xray(p, h) for h, p in arms.items()}
    for h in arms:
        mihomo('vless%d' % h, 'vless', arms[h], mixed[h])
        http_get(mixed[h])   # warm-up: the first VLESS request after mihomo starts takes ~5 s (seen in check), not a sample
    profiles = [(50, 0), (200, 2), (200, 5), (400, 2), (400, 5), (800, 5)]
    n = 30 if QUICK else 200
    for rtt, loss in profiles:
        netem(rtt, loss); time.sleep(1)
        before = {h: cores[h].log_count('invalid request from') for h in arms}
        jobs = [h for h in arms for _ in range(n)]; random.shuffle(jobs); lock = threading.Lock()
        stats = {}

        def worker():
            while True:
                with lock:
                    if not jobs:
                        return
                    h = jobs.pop()
                ok, dt, err = http_get(mixed[h], timeout=30)
                w(rtt=rtt, loss=loss, arm=h, ok=ok, t=round(dt, 4), err=err)
        th = [threading.Thread(target=worker) for _ in range(8)]
        [t.start() for t in th]; [t.join() for t in th]
        for h in arms:
            stats[h] = dict(proc_stat(cores[h].pid), hdr_fail=cores[h].log_count('invalid request from') - before[h])
        w(kind='profile_end', rtt=rtt, loss=loss, core=stats)
        log('e210', rtt, loss, stats)
    netem(0, 0); stop_all()


def e211():
    """REALITY FD/socket reclamation: load, then client blackhole without FIN, then unauthenticated fallback probes."""
    w = writer('e211'); port = 24473; core = xray(port, 4); mh = mihomo('vless211', 'vless', port, 7820)
    netem(100, 0)
    reality_sni = PROXIES['vless'].get('servername') or PROXIES['vless'].get('sni')

    def sample(phase):
        rec = dict(phase=phase, **proc_stat(core.pid))
        for st in ('established', 'close-wait', 'fin-wait-1', 'fin-wait-2', 'last-ack', 'time-wait'):
            rec[st] = ss_count(port, st)
        rec['to_target'] = len(sh('ss', '-Htan', 'state', 'established', '( dport = :18080 )', check=False).splitlines())
        w(**rec); log('e211', rec)

    for _ in range(4):
        sample('baseline'); time.sleep(30)
    load_min = 3 if QUICK else 15; watch_min = 8 if QUICK else 35
    holders = []

    def drip():
        try:
            s = socket.create_connection((CTL, 7820), 5)
            s.sendall(('GET http://%s:%d/drip?seconds=7200 HTTP/1.1\r\nHost: %s:%d\r\n\r\n' % (TARGET + TARGET)).encode())
            holders.append(s)
        except OSError:
            pass
    for _ in range(20):
        drip()
    stop = time.time() + load_min * 60; nxt = 0
    while time.time() < stop:
        for _ in range(5):
            threading.Thread(target=http_get, args=(7820,), daemon=True).start()
        if time.time() >= nxt:
            sample('load'); nxt = time.time() + 60
        time.sleep(1)
    sample('load_end')
    # client vanishes: blackhole the lab link first (no FIN/RST reaches the core), then kill the client
    netem(100, 100); mh.kill(signal.SIGKILL)
    for h in holders:
        h.close()
    for i in range(watch_min):
        time.sleep(60); sample('blackhole+%dm' % (i + 1))
    netem(100, 0); time.sleep(5)
    # unauthenticated TLS probes -> REALITY fallback (forwarded to the real target site), 100 complete + 100 held open
    probe = os.path.join(RUN, 'probe.py')
    open(probe, 'w').write('''import socket, ssl, sys, time
host, port, sni, n = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
held = []
for i in range(n):
    try:
        s = socket.create_connection((host, port), 10); t = ctx.wrap_socket(s, server_hostname=sni)
        t.sendall(b"GET / HTTP/1.1\\r\\nHost: " + sni.encode() + b"\\r\\n\\r\\n"); t.recv(100)
        (held.append(t) if i % 2 else t.close())
    except Exception as e:
        print("probe err", type(e).__name__)
print("held", len(held), flush=True); time.sleep(100000)
''')
    pr = Proc('probe211', ['python3', probe, CORE_IP, str(port), reality_sni or 'www.microsoft.com', '200'], netns=True)
    time.sleep(90); sample('probes_open')
    netem(100, 100); pr.kill(signal.SIGKILL)
    for i in range(watch_min):
        time.sleep(60); sample('probe_blackhole+%dm' % (i + 1))
    netem(0, 0); stop_all()


def e222():
    """HY2 idle / blackhole / restart / kill -9 recovery, RTT 150 ms. Cold handshakes counted from the server log."""
    w = writer('e222'); port = 24444; core = hysteria(port); mihomo('hy222', 'hysteria2', port, 7830)
    netem(150, 0); rounds = 3 if QUICK else 10
    scen = ['idle25', 'idle35', 'idle90', 'blackhole10', 'blackhole40', 'restart', 'kill9']
    conn_marker = 'client connected'
    for r in range(rounds):
        random.shuffle(scen)
        for sc in scen:
            until_ok(7830, 30)                                   # warm: a live QUIC connection
            c0 = core.log_count(conn_marker); rec = dict(round=r, scenario=sc)
            if sc.startswith('idle'):
                time.sleep(int(sc[4:]))
                ok, dt, err = http_get(7830, timeout=30); rec.update(ok=ok, t=round(dt, 3), err=err)
            elif sc.startswith('blackhole'):
                s = socket.create_connection((CTL, 7830), 5); s.settimeout(1)
                s.sendall(('GET http://%s:%d/drip?seconds=600 HTTP/1.1\r\nHost: %s:%d\r\n\r\n' % (TARGET + TARGET)).encode())
                time.sleep(3)
                netem(150, 100); time.sleep(int(sc[9:])); netem(150, 0); t_restore = time.monotonic()
                ok, dt, err = http_get(7830, timeout=30); rec.update(ok=ok, t=round(dt, 3), err=err)
                alive = False; end = time.monotonic() + 15
                while time.monotonic() < end:           # does the in-flight stream deliver again?
                    try:
                        d = s.recv(4096)
                        if not d:
                            break
                        if time.monotonic() > t_restore:
                            alive = True; break
                    except socket.timeout:
                        pass
                    except OSError:
                        break
                rec['old_stream_alive'] = alive; s.close()
            else:
                core.restart(signal.SIGTERM if sc == 'restart' else signal.SIGKILL)
                wait_port(CORE_IP, port, udp=True); t, fails = until_ok(7830, 120, 5)
                rec.update(ok=t is not None, t=t and round(t, 3), fails=fails)
            rec['new_handshakes'] = core.log_count(conn_marker) - c0
            w(**rec); log('e222', rec)
    netem(0, 0); stop_all()


def e205():
    """HY2 client receive windows (initial=max): MiB stream/conn 4/10, 8/20 (control), 16/40, 32/80."""
    w = writer('e205'); port = 24454; core = hysteria(port)
    arms = {'4/10': (4, 10), '8/20': (8, 20), '16/40': (16, 40), '32/80': (32, 80)}; mh = {}
    for i, (a, (s_, c_)) in enumerate(arms.items()):
        M = 1 << 20
        mh[a] = (7840 + i, mihomo('hy205-%d' % i, 'hysteria2', port, 7840 + i,
                                  **{'initial-stream-receive-window': s_ * M, 'max-stream-receive-window': s_ * M,
                                     'initial-connection-receive-window': c_ * M, 'max-connection-receive-window': c_ * M}))
    profiles = [(50, 0), (150, 0), (300, 0), (50, 1), (150, 1), (300, 1)]
    rounds = 1 if QUICK else 3; secs = 10 if QUICK else 15
    for rtt, loss in profiles:
        netem(rtt, loss); time.sleep(1)
        jobs = [(a, st) for a in arms for st in (1, 4) for _ in range(rounds)]; random.shuffle(jobs)
        for a, st in jobs:
            mport, mp = mh[a]; peak = [0]; stop = threading.Event()
            c0 = proc_stat(core.pid).get('cpu_ticks', 0); m0 = proc_stat(mp.pid).get('cpu_ticks', 0)

            def rss():
                while not stop.is_set():
                    peak[0] = max(peak[0], proc_stat(mp.pid).get('VmRSS', 0)); time.sleep(0.5)
            t = threading.Thread(target=rss); t.start()
            mbps, total, errs = download(mport, secs, st)
            stop.set(); t.join()
            rec = dict(rtt=rtt, loss=loss, arm=a, streams=st, mbps=round(mbps, 1), bytes=total, errs=errs,
                       client_rss_peak_kb=peak[0],
                       server_cpu_s=(proc_stat(core.pid).get('cpu_ticks', 0) - c0) / os.sysconf('SC_CLK_TCK'),
                       client_cpu_s=(proc_stat(mp.pid).get('cpu_ticks', 0) - m0) / os.sysconf('SC_CLK_TCK'))
            w(**rec); log('e205', rec); time.sleep(1)
    netem(0, 0); stop_all()


def e203():
    """HY2 client handshake-timeout 0 (control) / 5 / 10 / 15 s: cold handshake success and latency (mihomo restarted per sample)."""
    w = writer('e203'); port = 24464; hysteria(port)
    profiles = [(200, 0), (200, 5), (400, 0), (400, 5)]; n = 15 if QUICK else 100
    for rtt, loss in profiles:
        netem(rtt, loss); time.sleep(1)
        jobs = [ht for ht in (0, 5, 10, 15) for _ in range(n)]; random.shuffle(jobs)
        for ht in jobs:
            mp = mihomo('hy203', 'hysteria2', port, 7850, **({'handshake-timeout': ht} if ht else {}))
            ok, dt, err = http_get(7850, timeout=40)
            w(rtt=rtt, loss=loss, arm=ht, ok=ok, t=round(dt, 4), err=err)
            mp.kill(); PROCS.remove(mp)
        log('e203 done', rtt, loss)
    netem(0, 0); stop_all()


def e224():
    """UDP datagrams through HY2 and TUIC: sizes x link MTU x loss, on-time (1 s) delivery."""
    w = writer('e224'); cores = {'hysteria2': (24474, hysteria(24474)), 'tuic': (24484, tuic(24484))}
    ports = {'hysteria2': 7860, 'tuic': 7861}
    for k, (cp, _) in cores.items():
        mihomo('udp-' + k, k, cp, ports[k])
    sizes = [100, 500, 1200, 1400, 4000, 8000]; n = 100 if QUICK else 500
    for mtu in (1500, 1400, 1280):
        for loss in (0, 2):
            netem(60, loss, mtu); time.sleep(1)
            for k in random.sample(list(cores), 2):
                for size in sizes:
                    u = Socks5UDP(ports[k]); sent = {}; got = {}; late = dup = bad = 0
                    try:
                        u.send(b'warm' + bytes(8)); u.recv(3)
                    except Exception:
                        pass

                    def rx():
                        nonlocal late, dup, bad
                        end = time.monotonic() + n * 0.002 + 3
                        while time.monotonic() < end:
                            try:
                                d = u.recv(0.5)
                            except (socket.timeout, OSError):
                                continue
                            if len(d) < 12:
                                continue
                            seq, ts = struct.unpack('>Id', d[:12])
                            if seq not in sent:
                                continue
                            if len(d) != size or d[12:] != bytes(size - 12):
                                bad += 1; continue
                            if seq in got:
                                dup += 1; continue
                            got[seq] = time.monotonic() - sent[seq]
                    t = threading.Thread(target=rx); t.start()
                    for i in range(n):
                        sent[i] = time.monotonic(); u.send(struct.pack('>Id', i, sent[i]) + bytes(size - 12)); time.sleep(0.002)
                    t.join(); u.close()
                    ontime = [v for v in got.values() if v <= 1.0]; late = len(got) - len(ontime)
                    rec = dict(mtu=mtu, loss=loss, proto=k, size=size, sent=n, ontime=len(ontime), late=late, dup=dup,
                               corrupt=bad, p95=pct(list(got.values()), 95), p99=pct(list(got.values()), 99))
                    w(**rec); log('e224', rec)
    netem(0, 0); stop_all()


UP_ONLY = ('1.2.3.4', 19998); DOWN_ONLY = ('1.2.3.4', 19997)


class Capture:
    """IP header lines of the lab cores' UDP on vlab0 (host side), by direction. Headers only, lab addresses only."""
    RX = re.compile(r'offset (\d+), flags \[([^\]]*)\], proto UDP \(17\), length (\d+)')

    def __init__(self, port, direction):
        self.direction = direction
        f = ('src host %s and (udp src port %d or (ip[6:2] & 0x3fff != 0))' if direction == 'down' else
             'dst host %s and (udp dst port %d or (ip[6:2] & 0x3fff != 0))') % (CORE_IP, port)
        self.path = os.path.join(RUN, 'cap-%d-%s.txt' % (port, direction))
        self.out = open(self.path, 'w')
        try:
            self.p = subprocess.Popen(['tcpdump', '-l', '-nn', '-v', '-i', 'vlab0', f], stdout=self.out, stderr=subprocess.DEVNULL)
            time.sleep(0.5)
        except OSError:
            self.p = None

    def stop(self):
        if not self.p:
            return {}
        time.sleep(0.3); self.p.terminate()
        try:
            self.p.wait(5)
        except Exception:
            self.p.kill()
        self.out.close()
        lens = []; frag = df = 0
        for line in open(self.path, errors='replace'):
            m = self.RX.search(line)
            if m:
                off, flags, n = int(m.group(1)), m.group(2), int(m.group(3))
                lens.append(n); frag += (off > 0 or '+' in flags); df += 'DF' in flags
        return dict(pkts=len(lens), max_len=max(lens or [0]), frag=frag, df=df)


def udp_run(port, target, n, size, up):
    """n datagrams 2 ms apart; up: `size` bytes up, 12 back; down: 16 up, `size` back. On-time = answered within 1 s."""
    u = Socks5UDP(port, target); sent = {}; got = {}; bad = 0
    want = 12 if up else size
    try:
        u.send(struct.pack('>Id', 0xffffffff, 0) + struct.pack('>I', 16)); u.recv(3)
    except Exception:
        pass

    def rx():
        nonlocal bad
        end = time.monotonic() + n * 0.002 + 3
        while time.monotonic() < end:
            try:
                d = u.recv(0.5)
            except (socket.timeout, OSError):
                continue
            if len(d) < 12:
                continue
            seq = struct.unpack('>I', d[:4])[0]
            if seq not in sent or seq in got:
                continue
            if len(d) != want:
                bad += 1; continue
            got[seq] = time.monotonic() - sent[seq]
    t = threading.Thread(target=rx); t.start()
    for i in range(n):
        sent[i] = time.monotonic()
        head = struct.pack('>Id', i, sent[i])
        u.send(head + bytes(size - 12) if up else head + struct.pack('>I', size))
        time.sleep(0.002)
    t.join(); u.close()
    ontime = [v for v in got.values() if v <= 1.0]
    return dict(sent=n, ontime=len(ontime), late=len(got) - len(ontime), corrupt=bad, p95=pct(list(got.values()), 95))


def e224d():
    """#224 by direction: big datagrams only up (12 B back) or only down (16 B up), MTU known to both ends or a
    silent drop on the way down (blackhole), plus what the server actually put on the wire."""
    w = writer('e224d')
    cores = {'hysteria2': (24474, hysteria(24474)), 'tuic': (24484, tuic(24484))}
    ports = {'hysteria2': 7860, 'tuic': 7861}
    for k, (cp, _) in cores.items():
        mihomo('udpd-' + k, k, cp, ports[k])
    n = 60 if QUICK else 200
    for mtu, mode in ((1500, 'both'), (1400, 'both'), (1280, 'both'), (1400, 'blackhole'), (1280, 'blackhole')):
        netem(60, 0, mtu, mode); time.sleep(1)
        for k in random.sample(list(cores), 2):
            cp, core = cores[k]
            for direction in ('up', 'down'):
                for size in (500, 1200, 1400, 2000, 4000):
                    cap = Capture(cp, direction)
                    before = core.log_count('too large') + core.log_count('TooLarge')
                    r = udp_run(ports[k], UP_ONLY if direction == 'up' else DOWN_ONLY, n, size, direction == 'up')
                    rec = dict(mtu=mtu, mode=mode, proto=k, dir=direction, size=size, **r,
                               wire=cap.stop(), core_too_large=core.log_count('too large') + core.log_count('TooLarge') - before)
                    w(**rec); log('e224d', rec)
        # Does the server learn the path? 1400 B down for 30 s at 20/s, on-time share per 5 s.
        for k in cores:
            u = Socks5UDP(ports[k], DOWN_ONLY); sent = {}; got = {}
            stop = time.monotonic() + 31

            def rx():
                while time.monotonic() < stop + 2:
                    try:
                        d = u.recv(0.5)
                    except (socket.timeout, OSError):
                        continue
                    if len(d) >= 12:
                        seq = struct.unpack('>I', d[:4])[0]
                        if seq in sent and seq not in got:
                            got[seq] = time.monotonic() - sent[seq]
            t = threading.Thread(target=rx); t.start(); i = 0; t0 = time.monotonic()
            while time.monotonic() < stop:
                sent[i] = time.monotonic(); u.send(struct.pack('>Id', i, sent[i]) + struct.pack('>I', 1400)); i += 1; time.sleep(0.05)
            t.join(); u.close()
            buckets = []
            for b in range(6):
                ids = [j for j, ts in sent.items() if b * 5 <= ts - t0 < (b + 1) * 5]
                buckets.append(round(100 * sum(1 for j in ids if got.get(j, 9) <= 1.0) / max(len(ids), 1)))
            rec = dict(kind='converge', mtu=mtu, mode=mode, proto=k, size=1400, ontime_pct_per_5s=buckets)
            w(**rec); log('e224d', rec)
    netem(0, 0); stop_all()


def down_burst(port, size, n=100):
    r = udp_run(port, DOWN_ONLY, n, size, False)
    return round(100 * r['ontime'] / r['sent'], 1)


def e224f():
    """#224 follow-up. e224d kept one HY2 connection from the MTU 1500 phase into the small-MTU phases. Here:
    (a) fresh: core + mihomo restarted after the MTU is set, so the connection is born on the small path;
    (b) shift: connection warmed at 1500 with big datagrams (PMTUD climbs), then the path drops to 1400/1280;
    each with the server's Path MTU discovery on (production) and off; plus (c) TCP goodput through HY2 with PMTUD
    on/off at MTU 1500 and 1400, to see what turning it off costs."""
    w = writer('e224f'); cp, mp = 24474, 7860
    sizes = (1200, 1400, 2000, 4000)
    reps = 1 if QUICK else 2
    for rep in range(reps):
        for pm in random.sample([True, False], 2):
            for mtu, mode in ((1400, 'both'), (1280, 'both'), (1400, 'blackhole'), (1280, 'blackhole')):
                netem(60, 0, mtu, mode); time.sleep(1)
                core = hysteria(cp, pm); _cli = mihomo('f-hy2', 'hysteria2', cp, mp)
                down_burst(mp, 100, 20); time.sleep(3)          # handshake + a few PMTUD rounds
                res = {sz: down_burst(mp, sz) for sz in sizes}
                cap = Capture(cp, 'down'); r10 = down_burst(mp, 1400); wire = cap.stop()
                rec = dict(kind='fresh', rep=rep, pmtud=pm, mtu=mtu, mode=mode, ontime_pct=res, again_1400=r10, wire=wire)
                w(**rec); log('e224f', rec); stop_all()
            for mtu, mode in ((1400, 'blackhole'), (1280, 'blackhole'), (1400, 'both')):
                netem(60, 0, 1500); time.sleep(1)
                core = hysteria(cp, pm); _cli = mihomo('f-hy2', 'hysteria2', cp, mp)
                warm = down_burst(mp, 1400, 300)                 # 0.6 s of big datagrams + time for PMTUD
                time.sleep(5); down_burst(mp, 1400, 50)
                netem(60, 0, mtu, mode); time.sleep(1)
                res = {sz: down_burst(mp, sz) for sz in sizes}
                time.sleep(20); later = down_burst(mp, 1400)
                rec = dict(kind='shift', rep=rep, pmtud=pm, mtu=mtu, mode=mode, warm_1500=warm, ontime_pct=res, after_20s_1400=later)
                w(**rec); log('e224f', rec); stop_all()
        for mtu in (1500, 1400):
            for pm in random.sample([True, False], 2):
                netem(40, 0, mtu); time.sleep(1)
                core = hysteria(cp, pm); _cli = mihomo('f-hy2', 'hysteria2', cp, mp)
                http_get(mp, timeout=10)
                c0 = proc_stat(core.pid).get('cpu_ticks', 0)
                one, _, e1 = download(mp, 15, 1, 3)
                four, _, e4 = download(mp, 15, 4, 3)
                rec = dict(kind='goodput', rep=rep, pmtud=pm, mtu=mtu, mbps_1=round(one, 1), mbps_4=round(four, 1), errs=e1 + e4,
                           server_cpu_s=(proc_stat(core.pid).get('cpu_ticks', 0) - c0) / os.sysconf('SC_CLK_TCK'))
                w(**rec); log('e224f', rec); stop_all()
    netem(0, 0); stop_all()


def mihomo_multi(name, lines, mixed_port, group, controller):
    """One mihomo with several lab lines and one group over them, as the app's smart line builds it."""
    proxies = []
    for line_name, kind, core_port in lines:
        px = dict(PROXIES[kind]); orig = px['server']
        px.update(name=line_name, server=CORE_IP, port=core_port)
        px.pop('ports', None); px.pop('hop-interval', None)
        if kind in ('hysteria2', 'tuic') and not px.get('sni') and not orig.replace('.', '').isdigit():
            px['sni'] = orig
        proxies.append(px)
    cfg = {'mixed-port': mixed_port, 'allow-lan': True, 'bind-address': '*', 'mode': 'rule', 'log-level': 'info',
           'ipv6': False, 'proxies': proxies, 'proxy-groups': [group], 'rules': ['MATCH,' + group['name']],
           'external-controller': '%s:%d' % (CTL, controller),
           'profile': {'store-selected': False, 'store-fake-ip': False}}
    d = os.path.join(RUN, 'mihomo-' + name); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, 'config.yaml'); json.dump(cfg, open(path, 'w'))
    p = Proc('mihomo-' + name, [MIHOMO, '-d', d, '-f', path], netns=True)
    open_mixed(mixed_port, controller); return p


def group_now(controller, group):
    try:
        with urllib.request.urlopen('http://%s:%d/proxies/%s' % (CTL, controller, group), timeout=5) as r:
            return json.load(r).get('now')
    except Exception as e:
        return 'error ' + type(e).__name__


def probes(port, count, gap):
    oks = []; fails = 0
    for _ in range(count):
        ok, dt, _ = http_get(port, timeout=5)
        if ok:
            oks.append(dt)
        else:
            fails += 1
        time.sleep(gap)
    return oks, fails


def e173():
    """#173: does the health check the smart line relies on tell a usable line from a slow one? Per protocol and
    network: idle probe delay (what fallback/url-test see), goodput, and probe delay while a download runs; plus which
    line the app's per-server fallback group (QUIC first, then Reality; 2.5 s timeout, 2 failures) ends up on."""
    w = writer('e173')
    lines = {'hysteria2': 24511, 'tuic': 24512, 'vless': 24513}
    xray(lines['vless']); hysteria(lines['hysteria2']); tuic(lines['tuic'])
    ports = {'hysteria2': 7871, 'tuic': 7872, 'vless': 7873}
    procs = {k: mihomo('t173-' + k, k, lines[k], ports[k]) for k in lines}
    fb_port, fb_ctl = 7874, 9097
    group = {'name': 'SMART', 'type': 'fallback', 'proxies': ['HY2', 'TUIC', 'REALITY'], 'url': 'http://1.2.3.4:18080/204',
             'interval': 15, 'timeout': 2500, 'max-failed-times': 2, 'lazy': False}
    mihomo_multi('t173-fb', [('HY2', 'hysteria2', lines['hysteria2']), ('TUIC', 'tuic', lines['tuic']),
                             ('REALITY', 'vless', lines['vless'])], fb_port, group, fb_ctl)
    profiles = [('clean', 40, 0, None), ('far', 200, 0, None), ('lossy', 100, 2, None), ('bad', 200, 5, None),
                ('udp-qos', 100, 0, 400), ('udp-qos-hard', 100, 0, 120)]
    rounds = 1 if QUICK else 2
    for rnd in range(rounds):
        for name, rtt, loss, pps in profiles:
            netem(rtt, loss); police(pps); time.sleep(2)
            for k in random.sample(list(lines), 3):
                port = ports[k]; pid = procs[k].pid
                c0 = proc_stat(pid).get('cpu_ticks', 0)
                idle, idle_fail = probes(port, 8 if QUICK else 15, 0.3)
                mbps, _, errs = download(port, 12, 1, 3)
                loaded = []; loaded_fail = [0]
                th = threading.Thread(target=lambda: download(port, 14, 1, 3)); th.start(); time.sleep(3)
                for _ in range(20):
                    ok, dt, _ = http_get(port, timeout=5)
                    if ok:
                        loaded.append(dt)
                    else:
                        loaded_fail[0] += 1
                    time.sleep(0.5)
                th.join()
                rec = dict(round=rnd, profile=name, rtt=rtt, loss=loss, police_pps=pps, proto=k,
                           idle_n=len(idle) + idle_fail, idle_fail=idle_fail, idle_p50=pct(idle, 50), idle_p95=pct(idle, 95),
                           mbps=round(mbps, 2), dl_errs=errs,
                           loaded_n=len(loaded) + loaded_fail[0], loaded_fail=loaded_fail[0],
                           loaded_p50=pct(loaded, 50), loaded_p95=pct(loaded, 95),
                           client_cpu_s=(proc_stat(pid).get('cpu_ticks', 0) - c0) / os.sysconf('SC_CLK_TCK'))
                w(**rec); log('e173', rec)
            # The app's fallback group: give it a few probe rounds on this network, then see where it is and what it gives.
            time.sleep(35)
            now = group_now(fb_ctl, 'SMART')
            mbps, _, _ = download(fb_port, 12, 1, 3)
            oks, fails = probes(fb_port, 8, 0.3)
            rec = dict(kind='fallback', round=rnd, profile=name, now=now, mbps=round(mbps, 2), probe_p50=pct(oks, 50), probe_fail=fails)
            w(**rec); log('e173', rec)
    police(None); netem(0, 0); stop_all()


def e173u():
    """#173 fix check: the client core's UDP throttling check (vps2vpn-client core/vps2vpn_udpcheck.go), built as
    ./udpcheck-lab.test (GOOS=linux CGO_ENABLED=0 go test -c in the client's core/), measures one bulk download
    per line exactly as the app would, on each network profile, and prints the verdict for HY2 and TUIC."""
    w = writer('e173u'); test = os.path.join(LAB, 'udpcheck-lab.test')
    lines = {'hysteria2': 24521, 'tuic': 24522, 'vless': 24523}
    xray(lines['vless']); hysteria(lines['hysteria2']); tuic(lines['tuic'])
    cfg = {}
    for k, cp in lines.items():
        px = dict(PROXIES[k]); orig = px['server']
        px.update(name=k, server=CORE_IP, port=cp); px.pop('ports', None); px.pop('hop-interval', None)
        if k in ('hysteria2', 'tuic') and not px.get('sni') and not orig.replace('.', '').isdigit():
            px['sni'] = orig
        cfg[k] = px
    path = os.path.join(RUN, 'udpcheck-lines.json'); json.dump(cfg, open(path, 'w')); os.chmod(path, 0o600)
    env = dict(os.environ, VPS2VPN_LAB_LINES=path, VPS2VPN_LAB_URL='http://%s:%d/down?bytes=%%d' % TARGET)
    profiles = [('clean', 40, 0, None), ('far', 200, 0, None), ('lossy', 100, 2, None), ('bad', 200, 5, None),
                ('udp-qos', 100, 0, 400), ('udp-qos-hard', 100, 0, 120)]
    for rnd in range(1 if QUICK else 3):
        for name, rtt, loss, pps in profiles:
            netem(rtt, loss); police(pps); time.sleep(2)
            r = subprocess.run(['ip', 'netns', 'exec', 'labc', test, '-test.run', 'UDPCheckLab', '-test.v'],
                               env=env, capture_output=True, text=True, timeout=120)
            got = [l[len('UDPCHECK '):] for l in r.stdout.splitlines() if l.startswith('UDPCHECK ')]
            rec = dict(round=rnd, profile=name, rtt=rtt, loss=loss, police_pps=pps,
                       **(json.loads(got[0]) if got else {'error': (r.stdout + r.stderr)[-400:]}))
            w(**rec); log('e173u', rec)
    police(None); netem(0, 0); stop_all()


# ---------------------------------------------------------------- 2026-12-07: #427 latency, #428 throughput
def nstat(netns=False, keys=('TcpExtTCPFastOpenActive', 'TcpExtTCPFastOpenActiveFail', 'TcpExtTCPFastOpenPassive',
                              'TcpExtTCPFastOpenPassiveFail', 'TcpExtTCPFastOpenCookieReqd')):
    out = sh(*((['ip', 'netns', 'exec', 'labc'] if netns else []) + ['nstat', '-az'] + list(keys)), check=False)
    return {l.split()[0]: int(l.split()[1]) for l in out.splitlines() if l.split() and l.split()[0] in keys}


def sysinfo():
    """Box facts for #428: CPU, memory, kernel, buffers, NIC offloads, quic-go buffer warnings in the lab logs."""
    rd = lambda f: open(f).read().strip() if os.path.exists(f) else None
    dev = (sh('ip', 'route', 'get', '1.1.1.1', check=False).split(' dev ') + [' ?'])[1].split()[0]
    off = sh('ethtool', '-k', dev, check=False)
    keep = ('tx-udp-segmentation', 'rx-udp-gro-forwarding', 'generic-receive-offload', 'generic-segmentation-offload',
            'tcp-segmentation-offload', 'rx-gro-list', 'tx-udp_tnl-segmentation')
    return dict(kind='sysinfo', nproc=os.cpu_count(), mem_mb=int(rd('/proc/meminfo').split()[1]) // 1024,
                kernel=os.uname().release, dev=dev, driver=sh('ethtool', '-i', dev, check=False).split('\n')[0],
                offloads={l.split(':')[0].strip(): l.split(':')[1].strip() for l in off.splitlines() if l.split(':')[0].strip() in keep},
                sysctl={k: rd('/proc/sys/' + k.replace('.', '/')) for k in (
                    'net.core.rmem_max', 'net.core.wmem_max', 'net.ipv4.tcp_rmem', 'net.ipv4.tcp_wmem', 'net.ipv4.udp_mem',
                    'net.ipv4.tcp_mem', 'net.ipv4.tcp_fastopen', 'net.ipv4.tcp_notsent_lowat', 'net.core.default_qdisc',
                    'net.ipv4.tcp_congestion_control', 'net.core.optmem_max')},
                quic_buffer_warnings=sum(1 for f in os.listdir(LOGS) if f.startswith(('hy2-', 'tuic-'))
                                         for line in open(os.path.join(LOGS, f), errors='replace') if 'buffer size' in line))


def e427():
    """#427: time to first byte per protocol, cold vs reused connection, Reality with and without TCP Fast Open,
    and Xray's extra name lookup (IPIfNonMatch) for a cached / never-seen name. RTT 50/150/250 x loss 0/1/3 %."""
    w = writer('e427'); w(**sysinfo())
    xp, tp, hp, tq = 24601, 24602, 24603, 24604
    xray(xp); xray(tp, tfo=True); hysteria(hp); tuic(tq)
    ports = {'vless': 7901, 'vless-tfo': 7902, 'hysteria2': 7903, 'tuic': 7904}
    mihomo('l-vless', 'vless', xp, 7901); mihomo('l-tfo', 'vless', tp, 7902, tfo=True)
    mihomo('l-hy2', 'hysteria2', hp, 7903); mihomo('l-tuic', 'tuic', tq, 7904)
    for p in ports.values():
        http_get(p); http_get(p)      # first VLESS request after start waits ~5 s (#210); TFO needs one connection for its cookie
    profiles = [(r, l) for r in (50, 150, 250) for l in (0, 1, 3)]
    n = 10 if QUICK else 30
    for rtt, loss in profiles:
        netem(rtt, loss); time.sleep(1)
        a0, p0 = nstat(True), nstat()
        jobs = [k for k in ports for _ in range(n)]; random.shuffle(jobs)
        for k in jobs:
            ok, dt, err = http_get(ports[k], timeout=20)
            w(rtt=rtt, loss=loss, arm=k, conn='reuse' if k in ('hysteria2', 'tuic') else 'new', ok=ok, t=round(dt, 4), err=err)
            time.sleep(0.1)
        a1, p1 = nstat(True), nstat()
        w(kind='tfo', rtt=rtt, loss=loss, client={k: a1.get(k, 0) - a0.get(k, 0) for k in a1},
          server={k: p1.get(k, 0) - p0.get(k, 0) for k in p1})
        # QUIC cold start: a fresh client each time (what the first request after opening the app or a network change sees)
        for k, cp in (('hysteria2', hp), ('tuic', tq)):
            for _ in range(4 if QUICK else 8):
                mp = mihomo('l-cold', k, cp, 7905)
                ok, dt, err = http_get(7905, timeout=20)
                w(rtt=rtt, loss=loss, arm=k, conn='new', ok=ok, t=round(dt, 4), err=err)
                mp.kill(); PROCS.remove(mp)
        log('e427 done', rtt, loss)
    # name lookups: by IP (none), a name looked up a moment ago (cache), a name nobody asked before (wildcard DNS
    # that answers 1.2.3.4, so the request still lands on the lab target)
    netem(50, 0); time.sleep(1)
    fixed = 'lab-fixed.1.2.3.4.nip.io'

    def get_host(port, host):
        t0 = time.monotonic()
        try:
            s = socket.create_connection((CTL, port), 5); s.settimeout(20)
            s.sendall(('GET http://%s:18080/204 HTTP/1.1\r\nHost: %s:18080\r\nConnection: close\r\n\r\n' % (host, host)).encode())
            first = s.recv(64); s.close()
            return first.split(b' ')[1:2] == [b'204'], time.monotonic() - t0
        except OSError:
            return False, time.monotonic() - t0
    get_host(ports['vless'], fixed)
    jobs = [a for a in ('ip', 'cached', 'new-name') for _ in range(10 if QUICK else 30)]; random.shuffle(jobs)
    for a in jobs:
        host = {'ip': '1.2.3.4', 'cached': fixed, 'new-name': 'n%x.1.2.3.4.nip.io' % random.getrandbits(40)}[a]
        ok, dt = get_host(ports['vless'], host)
        w(kind='dns', arm=a, ok=ok, t=round(dt, 4))
    netem(0, 0); w(**sysinfo()); stop_all()


def e427f():
    """#427: a line dies (packets to it dropped); how long until a url-test group over two Reality lines works again.
    Arms: interval 300 s (what the subscription sets), 120 s, 60 s, and 300 s with max-failed-times 2. RTT 150 ms.
    Also the bytes one health check costs through Reality (the subscription's checks go over the user's own line)."""
    w = writer('e427f'); a, b = 24611, 24612; xray(a); xray(b)
    netem(150, 0)
    arms = [('300', 300, None), ('120', 120, None), ('60', 60, None), ('300-mft2', 300, 2)]
    reps = 1 if QUICK else 3

    def iface_bytes():
        st = '/sys/class/net/vlab0/statistics/'
        return int(open(st + 'rx_bytes').read()) + int(open(st + 'tx_bytes').read())
    for rep in range(reps):
        for name, interval, mft in arms:
            g = {'name': 'G', 'type': 'url-test', 'proxies': ['A', 'B'], 'url': 'http://1.2.3.4:18080/204',
                 'interval': interval, 'lazy': True, 'tolerance': 80, **({'max-failed-times': mft} if mft else {})}
            mihomo_multi('f427', [('A', 'vless', a), ('B', 'vless', b)], 7911, g, 9111)
            for _ in range(5):
                http_get(7911); time.sleep(1)
            if rep == 0 and name == '300':        # cost of one check: one idle request through Reality, both ways on the wire
                b0 = iface_bytes(); http_get(7911); time.sleep(1); w(kind='probe_bytes', bytes=iface_bytes() - b0)
            now = group_now(9111, 'G'); dead = a if now == 'A' else b
            sh('iptables', '-I', 'INPUT', '1', '-i', 'vlab0', '-p', 'tcp', '--dport', str(dead), '-j', 'DROP')
            t0 = time.monotonic(); fails = 0; streak = 0; back = None
            while time.monotonic() - t0 < (120 if QUICK else 420):
                ok, dt, _ = http_get(7911, timeout=5)
                if ok:
                    streak += 1
                    if streak == 3:
                        back = time.monotonic() - t0 - 2; break
                else:
                    fails += 1; streak = 0
                time.sleep(1)
            sh('iptables', '-D', 'INPUT', '-i', 'vlab0', '-p', 'tcp', '--dport', str(dead), '-j', 'DROP', check=False)
            rec = dict(rep=rep, arm=name, was_on=now, now=group_now(9111, 'G'), recovered_s=back and round(back, 1), failed_requests=fails)
            w(**rec); log('e427f', rec)
            [p.kill() for p in PROCS if p.name == 'mihomo-f427']; PROCS[:] = [p for p in PROCS if p.name != 'mihomo-f427']
    netem(0, 0); stop_all()


def e428():
    """#428: throughput (Mbit/s, steady state) per protocol, direction and stream count over RTT and loss; Xray
    bufferSize 16 / 64 (now) / 512 KB (Xray's own default) on an HTTPS target (Vision splices); Hysteria 2 server receive
    windows x0.5 / x1 (now) / x2 for upload; CPU seconds per GB and peak RSS of each core."""
    w = writer('e428'); w(**sysinfo())
    cores = {'x16': xray(24621, buffer=16), 'x64': xray(24622), 'x512': xray(24623, buffer=512),
             'hy2': hysteria(24624), 'hy2-w05': hysteria(24625, win_scale=0.5), 'hy2-w2': hysteria(24626, win_scale=2),
             'tuic': tuic(24627)}
    mp = {'x16': ('vless', 24621), 'x64': ('vless', 24622), 'x512': ('vless', 24623), 'hy2': ('hysteria2', 24624),
          'hy2-w05': ('hysteria2', 24625), 'hy2-w2': ('hysteria2', 24626), 'tuic': ('tuic', 24627)}
    port = {}
    for i, (k, (kind, cp)) in enumerate(mp.items()):
        port[k] = 7921 + i; mihomo('b-' + k, kind, cp, port[k]); http_get(port[k])
    profiles = [(50, 0), (150, 0), (250, 0), (150, 1), (250, 1)]
    rounds = 1 if QUICK else 2; secs = 10 if QUICK else 13
    jobs_all = ([(k, 'down', st, True) for k in ('x16', 'x64', 'x512') for st in (1, 4)]
                + [('x64', 'up', 1, True), ('x64', 'down', 1, False)]
                + [(k, d, st, False) for k in ('hy2', 'tuic') for d in ('down', 'up') for st in (1, 4)]
                + [(k, 'up', 1, False) for k in ('hy2-w05', 'hy2-w2')])
    for rtt, loss in profiles:
        netem(rtt, loss); time.sleep(1)
        jobs = jobs_all * rounds; random.shuffle(jobs)
        for k, d, st, tls in jobs:
            pid = cores[k].pid; peak = [0]; stop = threading.Event(); c0 = proc_stat(pid).get('cpu_ticks', 0)

            def rss():
                while not stop.is_set():
                    peak[0] = max(peak[0], proc_stat(pid).get('VmRSS', 0)); time.sleep(0.5)
            t = threading.Thread(target=rss); t.start()
            mbps, errs = transfer(port[k], secs, st, 3, up=d == 'up', tls=tls)
            stop.set(); t.join()
            cpu = (proc_stat(pid).get('cpu_ticks', 0) - c0) / os.sysconf('SC_CLK_TCK')
            gb = mbps * secs / 8 / 1000
            rec = dict(rtt=rtt, loss=loss, arm=k, dir=d, streams=st, tls=tls, mbps=round(mbps, 1), errs=errs,
                       server_rss_peak_mb=round(peak[0] / 1024), server_cpu_s=round(cpu, 2),
                       cpu_s_per_gb=round(cpu / gb, 2) if gb > 0.01 else None)
            w(**rec); log('e428', rec); time.sleep(0.5)
    w(**sysinfo()); netem(0, 0); stop_all()


def e428w():
    """#428: server TCP send-buffer ceiling (net.ipv4.tcp_wmem max) 4 / 8 / 16 / 32 / 64 MB for one Reality download
    over long routes. The client end is held at 16 MB (Windows' receive-window auto-tuning limit). The host value is put
    back at the end, whatever happens."""
    w = writer('e428w'); orig = open('/proc/sys/net/ipv4/tcp_wmem').read().split()
    crm = sh('ip', 'netns', 'exec', 'labc', 'cat', '/proc/sys/net/ipv4/tcp_rmem').split()
    xray(24631); mihomo('w-x', 'vless', 24631, 7931); http_get(7931)
    try:
        sh('ip', 'netns', 'exec', 'labc', 'sysctl', '-qw', 'net.ipv4.tcp_rmem=4096 131072 %d' % (16 << 20))
        arms = [4, 8, 16, 32, 64]; rounds = 1 if QUICK else 3
        for rtt, loss in ((150, 0), (250, 0), (250, 1)):
            netem(rtt, loss); time.sleep(1)
            jobs = arms * rounds; random.shuffle(jobs)
            for mb in jobs:
                sh('sysctl', '-qw', 'net.ipv4.tcp_wmem=%s %s %d' % (orig[0], orig[1], mb << 20))
                mbps, errs = transfer(7931, 10 if QUICK else 13, 1, 3, tls=True)
                rec = dict(rtt=rtt, loss=loss, wmem_max_mb=mb, mbps=round(mbps, 1), errs=errs); w(**rec); log('e428w', rec)
    finally:
        sh('sysctl', '-qw', 'net.ipv4.tcp_wmem=' + ' '.join(orig))
        sh('ip', 'netns', 'exec', 'labc', 'sysctl', '-qw', 'net.ipv4.tcp_rmem=' + ' '.join(crm), check=False)
        w(kind='restored', tcp_wmem=open('/proc/sys/net/ipv4/tcp_wmem').read().strip())
    netem(0, 0); stop_all()


def hy2_client(name, core_port, http_port):
    """The official Hysteria client (same binary as the server) in netns labc, as an HTTP proxy on CTL:http_port, with
    the same receive windows as the app's subscription (16/40 MiB). Tells a server-side problem from a mihomo one."""
    px = PROXIES['hysteria2']
    cfg = {'server': '%s:%d' % (CORE_IP, core_port), 'auth': px['password'],
           'tls': {'insecure': True, **({'sni': px['sni']} if px.get('sni') else {})},
           'quic': {'initStreamReceiveWindow': 16 << 20, 'maxStreamReceiveWindow': 16 << 20,
                    'initConnReceiveWindow': 40 << 20, 'maxConnReceiveWindow': 40 << 20},
           'http': {'listen': '%s:%d' % (CTL, http_port)}}
    if px.get('obfs'):
        cfg['obfs'] = {'type': 'salamander', 'salamander': {'password': px['obfs-password']}}
    path = os.path.join(RUN, 'hy2c-%s.json' % name); json.dump(cfg, open(path, 'w'))
    p = Proc('hy2c-' + name, [os.path.join(BIN, 'hysteria'), 'client', '-c', path], env={'HYSTERIA_LOG_LEVEL': 'info'}, netns=True)
    wait_port(CTL, http_port); return p


def download_series(port, seconds=16, warm=3):
    """One download: (steady Mbit/s over [warm, seconds], Mbit/s per second, error or None)."""
    marks = []; err = None; t0 = time.monotonic()
    try:
        s = socket.create_connection((CTL, port), 5); s.settimeout(10)
        s.sendall(('GET http://%s:%d/down HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n' % (TARGET + TARGET)).encode())
        buf = bytearray(1 << 20)
        while time.monotonic() - t0 < seconds:
            n = s.recv_into(buf)
            if not n:
                break
            marks.append((time.monotonic() - t0, n))
        s.close()
    except OSError as e:
        err = type(e).__name__
    per = [0] * seconds
    for t, n in marks:
        if int(t) < seconds:
            per[int(t)] += n
    steady = sum(n for t, n in marks if t >= warm) * 8 / 1e6 / (seconds - warm)
    return round(steady, 1), [round(b * 8 / 1e6, 1) for b in per], err


UDP_KEYS = ('UdpRcvbufErrors', 'UdpSndbufErrors', 'UdpInErrors', 'UdpInDatagrams', 'UdpOutDatagrams')


def udp_counters():
    """UDP socket counters on the server side (host) and the client side (netns labc)."""
    return {'host': nstat(False, UDP_KEYS), 'client': nstat(True, UDP_KEYS)}


def counters_delta(a, b):
    return {side: {k: b[side].get(k, 0) - a[side].get(k, 0) for k in UDP_KEYS if b[side].get(k, 0) - a[side].get(k, 0)}
            for side in a}


def log_tail(name, start):
    """Lines a lab process logged since byte offset `start` (BBR debug lines only, at most 40), and the new offset."""
    path = os.path.join(LOGS, name + '.log')
    try:
        with open(path, errors='replace') as f:
            f.seek(start); text = f.read(); end = f.tell()
    except OSError:
        return [], start
    lines = [l.strip() for l in text.splitlines() if 'BBRSender' in l]
    return lines[:20] + (['...'] + lines[-20:] if len(lines) > 40 else lines[20:40]), end


def e478():
    """#478: Hysteria 2 downloads that collapse to a few Mbit/s at 250 ms. Per arm and network profile, a NEW client
    connection each rep, two downloads on it (d1, d2), Mbit/s per second, UDP buffer drops on both ends, server CPU and
    the server's BBR phase log.
      m-fresh    the app's mihomo, connection opened at the profile's RTT (what real users get)
      m-carry    mihomo, connection opened at RTT 0, then the RTT raised (what e428's long-lived lab connection saw)
      m-afterup  mihomo, a 10 s upload first, then the download on the same connection
      h-fresh    the official Hysteria client (server or client problem?)
      cons / aggr / reno   m-fresh against a server with BBR profile conservative / aggressive, or Reno"""
    w = writer('e478'); w(**sysinfo())
    std = hysteria(24781, bbr_debug=True)
    cores = {'std': (std, 24781), 'cons': (hysteria(24782, congestion={'type': 'bbr', 'bbrProfile': 'conservative'}), 24782),
             'aggr': (hysteria(24783, congestion={'type': 'bbr', 'bbrProfile': 'aggressive'}), 24783),
             'reno': (hysteria(24784, congestion={'type': 'reno'}), 24784)}
    arms = {'m-fresh': 'std', 'm-carry': 'std', 'm-afterup': 'std', 'h-fresh': 'std', 'cons': 'cons', 'aggr': 'aggr', 'reno': 'reno'}
    mport = {a: 7781 + 2 * i for i, a in enumerate(arms)}
    profiles = [(250, 0), (250, 1), (150, 1)]
    reps = 1 if QUICK else 3; secs = 16
    for rtt, loss in profiles:
        jobs = [(a, r) for a in arms for r in range(reps)]; random.shuffle(jobs)
        for arm, rep in jobs:
            core, cport = cores[arms[arm]]; port = mport[arm]
            netem(0, 0) if arm == 'm-carry' else netem(rtt, loss)
            time.sleep(0.5)
            try:
                cli = hy2_client(arm, cport, port) if arm == 'h-fresh' else mihomo('478-' + arm, 'hysteria2', cport, port)
            except Exception as e:
                w(rtt=rtt, loss=loss, arm=arm, rep=rep, err='client start: %r' % e); log('e478', arm, 'client start failed', e)
                continue
            ok, t, err = http_get(port, timeout=15)
            if arm == 'm-carry':
                netem(rtt, loss); time.sleep(1)
            if arm == 'm-afterup':
                up, uerr = transfer(port, 10, 1, 3, up=True)
            off = os.path.getsize(os.path.join(LOGS, 'hy2-24781.log')) if os.path.exists(os.path.join(LOGS, 'hy2-24781.log')) else 0
            for d in (('d1',) if arm == 'm-afterup' else ('d1', 'd2')):
                c0 = udp_counters(); cpu0 = proc_stat(core.pid).get('cpu_ticks', 0); ccpu0 = proc_stat(cli.p.pid).get('cpu_ticks', 0)
                mbps, per, derr = download_series(port, secs)
                c1 = udp_counters()
                bbr, off = log_tail('hy2-24781', off) if arms[arm] == 'std' else ([], off)
                rec = dict(rtt=rtt, loss=loss, arm=arm, rep=rep, dl=d, mbps=mbps, per_s=per, err=derr, first_req_ok=ok,
                           first_req_s=round(t, 2), udp=counters_delta(c0, c1),
                           server_cpu_s=round((proc_stat(core.pid).get('cpu_ticks', 0) - cpu0) / os.sysconf('SC_CLK_TCK'), 2),
                           client_cpu_s=round((proc_stat(cli.p.pid).get('cpu_ticks', 0) - ccpu0) / os.sysconf('SC_CLK_TCK'), 2),
                           bbr=bbr)
                if arm == 'm-afterup':
                    rec['up_mbps'] = round(up, 1)
                w(**rec); log('e478', {k: v for k, v in rec.items() if k != 'bbr'})
                time.sleep(0.5)
            cli.kill(); PROCS.remove(cli); time.sleep(0.5)
    w(**sysinfo()); w(kind='buffer_warnings', logs={f: sum(1 for l in open(os.path.join(LOGS, f), errors='replace') if 'buffer size' in l)
                                                     for f in os.listdir(LOGS) if f.startswith(('mihomo-478', 'hy2c-', 'hy2-2478'))})
    netem(0, 0); stop_all()


def summarize_478(load, out):
    r = [x for x in load('e478') if 'mbps' in x]
    if not r:
        return
    out += ['## e478 Hysteria 2 download, new connection each rep (Mbit/s, steady 3-16 s)', '',
            '| RTT/loss | arm | dl | n | mean | min | max | < 20 Mbit/s | client UDP rcvbuf drops | server CPU s |', '|---|---|---|---|---|---|---|---|---|---|']
    for key in sorted({(x['rtt'], x['loss'], x['arm'], x['dl']) for x in r}):
        xs = [x for x in r if (x['rtt'], x['loss'], x['arm'], x['dl']) == key]; m = [x['mbps'] for x in xs]
        drops = sum(x['udp'].get('client', {}).get('UdpRcvbufErrors', 0) for x in xs)
        out.append('| %s/%s%% | %s | %s | %d | %.0f | %.0f | %.0f | %d | %d | %.1f |' % (key + (len(xs), statistics.mean(m), min(m), max(m),
                   sum(1 for v in m if v < 20), drops, statistics.mean(x['server_cpu_s'] for x in xs))))
    out += ['', 'slow runs (< 20 Mbit/s), per second:'] + ['- %s/%s%% %s rep %s %s: %s' % (x['rtt'], x['loss'], x['arm'], x['rep'], x['dl'], x['per_s'])
                                                           for x in r if x['mbps'] < 20] + ['']


def summarize_tune(load, out):
    r = [x for x in load('e427') if 'arm' in x and 'kind' not in x]
    if r:
        out += ['## e427 time to first byte, seconds (new = new connection to the server, reuse = stream on an open QUIC connection)', '',
                '| RTT/loss | arm | conn | n | ok % | p50 | p95 |', '|---|---|---|---|---|---|---|']
        for key in sorted({(x['rtt'], x['loss'], x['arm'], x['conn']) for x in r}):
            xs = [x for x in r if (x['rtt'], x['loss'], x['arm'], x['conn']) == key]; ts = [x['t'] for x in xs if x['ok']]
            out.append('| %s/%s%% | %s | %s | %d | %.0f | %.3f | %.3f |' % (key[0], key[1], key[2], key[3], len(xs), 100 * len(ts) / len(xs),
                       pct(ts, 50) or 0, pct(ts, 95) or 0))
        out += [''] + ['TFO counters %s/%s%%: client %s server %s' % (x['rtt'], x['loss'], x['client'], x['server'])
                       for x in load('e427') if x.get('kind') == 'tfo'] + ['']
        d = [x for x in load('e427') if x.get('kind') == 'dns']
        if d:
            out += ['| Xray name lookup (RTT 50) | n | ok % | p50 | p95 |', '|---|---|---|---|---|']
            for a in ('ip', 'cached', 'new-name'):
                xs = [x for x in d if x['arm'] == a]; ts = [x['t'] for x in xs if x['ok']]
                if xs:
                    out.append('| %s | %d | %.0f | %.3f | %.3f |' % (a, len(xs), 100 * len(ts) / len(xs), pct(ts, 50) or 0, pct(ts, 95) or 0))
            out.append('')
        out += ['sysinfo: ' + json.dumps({k: v for k, v in x.items() if k not in ('ts', 'kind')}) for x in load('e427') if x.get('kind') == 'sysinfo'][-1:] + ['']
    r = load('e427f')
    if r:
        out += ['## e427f line failover (RTT 150 ms, url-test over two Reality lines)', '', '| arm | rep | recovered s | failed requests | on before -> after |', '|---|---|---|---|---|']
        out += ['| %s | %s | %s | %s | %s -> %s |' % (x['arm'], x['rep'], x['recovered_s'], x['failed_requests'], x['was_on'], x['now'])
                for x in r if 'arm' in x]
        out += ['', 'one health check through Reality: %s bytes on the wire' % [x['bytes'] for x in r if x.get('kind') == 'probe_bytes'], '']
    r = [x for x in load('e428') if 'arm' in x]
    if r:
        out += ['## e428 throughput, Mbit/s (mean of rounds)', '', '| RTT/loss | arm | dir | streams | tls | Mbit/s | min | RSS MB | CPU s/GB |', '|---|---|---|---|---|---|---|---|---|']
        for key in sorted({(x['rtt'], x['loss'], x['arm'], x['dir'], x['streams'], x['tls']) for x in r}):
            xs = [x for x in r if (x['rtt'], x['loss'], x['arm'], x['dir'], x['streams'], x['tls']) == key]; m = [x['mbps'] for x in xs]
            cg = [x['cpu_s_per_gb'] for x in xs if x['cpu_s_per_gb'] is not None]
            out.append('| %s/%s%% | %s | %s | %s | %s | %.0f | %.0f | %s | %s |' % (key[0], key[1], key[2], key[3], key[4], 'y' if key[5] else 'n',
                       statistics.mean(m), min(m), max(x['server_rss_peak_mb'] for x in xs), round(statistics.mean(cg), 1) if cg else '-'))
        out += ['', 'sysinfo: ' + json.dumps([{k: v for k, v in x.items() if k not in ('ts', 'kind')} for x in load('e428') if x.get('kind') == 'sysinfo'][-1:]), '']
    r = [x for x in load('e428w') if 'wmem_max_mb' in x]
    if r:
        out += ['## e428w server tcp_wmem max vs one Reality download (client rmem 16 MB)', '', '| RTT/loss | wmem max MB | n | Mbit/s mean | min | max |', '|---|---|---|---|---|---|']
        for key in sorted({(x['rtt'], x['loss'], x['wmem_max_mb']) for x in r}):
            m = [x['mbps'] for x in r if (x['rtt'], x['loss'], x['wmem_max_mb']) == key]
            out.append('| %s/%s%% | %s | %d | %.0f | %.0f | %.0f |' % (key + (len(m), statistics.mean(m), min(m), max(m))))
        out += ['', 'restored: %s' % [x['tcp_wmem'] for x in load('e428w') if x.get('kind') == 'restored'], '']


def check():
    xray(24499); hysteria(24498); tuic(24497)
    for k, cp, mp in (('vless', 24499, 7890), ('hysteria2', 24498, 7891), ('tuic', 24497, 7892)):
        mihomo('check-' + k, k, cp, mp)
        log('check', k, http_get(mp), download(mp, 5, 1))
    stop_all()


def summarize():
    out = ['# vps2vpn lab results', '']

    def load(n):
        p = os.path.join(RES, n + '.jsonl')
        return [json.loads(l) for l in open(p)] if os.path.exists(p) else []

    r = [x for x in load('e210') if 'arm' in x]
    if r:
        out += ['## e210 Xray header deadline (cold requests)', '', '| RTT/loss | arm | n | success % | p50 | p95 | p99 | errors |', '|---|---|---|---|---|---|---|---|']
        for key in sorted({(x['rtt'], x['loss'], x['arm']) for x in r}):
            xs = [x for x in r if (x['rtt'], x['loss'], x['arm']) == key]; ts = [x['t'] for x in xs if x['ok']]
            errs = {}
            for x in xs:
                if not x['ok']:
                    errs[x['err']] = errs.get(x['err'], 0) + 1
            out.append('| %s/%s%% | %ss | %d | %.1f | %.2f | %.2f | %.2f | %s |' % (key[0], key[1], key[2], len(xs), 100 * len(ts) / len(xs),
                       pct(ts, 50) or 0, pct(ts, 95) or 0, pct(ts, 99) or 0, errs or ''))
        out += [''] + ['profile end %s/%s: %s' % (x['rtt'], x['loss'], x['core']) for x in load('e210') if x.get('kind') == 'profile_end'] + ['']
    r = load('e211')
    if r:
        out += ['## e211 REALITY reclamation timeline', '', '| phase | fds | RSS kB | threads | estab | close-wait | fin-wait-2 | to target |', '|---|---|---|---|---|---|---|---|']
        out += ['| %s | %s | %s | %s | %s | %s | %s | %s |' % (x['phase'], x.get('fds'), x.get('VmRSS'), x.get('Threads'), x['established'],
                x['close-wait'], x['fin-wait-2'], x['to_target']) for x in r] + ['']
    r = load('e222')
    if r:
        out += ['## e222 HY2 recovery (RTT 150 ms)', '', '| scenario | n | success % | p50 s | p95 s | max s | new handshakes (mean) | old stream alive | failed tries |', '|---|---|---|---|---|---|---|---|---|']
        for sc in sorted({x['scenario'] for x in r}):
            xs = [x for x in r if x['scenario'] == sc]; ts = [x['t'] for x in xs if x.get('ok')]
            al = [x['old_stream_alive'] for x in xs if 'old_stream_alive' in x]
            out.append('| %s | %d | %.0f | %s | %s | %s | %.1f | %s | %s |' % (sc, len(xs), 100 * len(ts) / len(xs),
                       ts and round(pct(ts, 50), 2), ts and round(pct(ts, 95), 2), ts and round(max(ts), 2),
                       statistics.mean(x['new_handshakes'] for x in xs), al and '%d/%d' % (sum(al), len(al)) or '-',
                       sum(x.get('fails', 0) for x in xs)))
        out.append('')
    r = load('e205')
    if r:
        out += ['## e205 HY2 client receive window (Mbit/s, steady state)', '', '| RTT/loss | streams | arm | mean | min | max | RSS peak MiB | client CPU s | server CPU s |', '|---|---|---|---|---|---|---|---|---|']
        for key in sorted({(x['rtt'], x['loss'], x['streams'], x['arm']) for x in r}, key=lambda k: (k[0], k[1], k[2], int(k[3].split('/')[0]))):
            xs = [x for x in r if (x['rtt'], x['loss'], x['streams'], x['arm']) == key]; m = [x['mbps'] for x in xs]
            out.append('| %s/%s%% | %s | %s | %.0f | %.0f | %.0f | %.0f | %.1f | %.1f |' % (key[0], key[1], key[2], key[3], statistics.mean(m), min(m), max(m),
                       max(x['client_rss_peak_kb'] for x in xs) / 1024, statistics.mean(x['client_cpu_s'] for x in xs), statistics.mean(x['server_cpu_s'] for x in xs)))
        out.append('')
    r = load('e203')
    if r:
        out += ['## e203 HY2 handshake-timeout (cold)', '', '| RTT/loss | arm | n | success % | p50 | p95 | p99 | max | errors |', '|---|---|---|---|---|---|---|---|---|']
        for key in sorted({(x['rtt'], x['loss'], x['arm']) for x in r}):
            xs = [x for x in r if (x['rtt'], x['loss'], x['arm']) == key]; ts = [x['t'] for x in xs if x['ok']]
            errs = {}
            for x in xs:
                if not x['ok']:
                    errs[x['err']] = errs.get(x['err'], 0) + 1
            out.append('| %s/%s%% | %s | %d | %.1f | %.2f | %.2f | %.2f | %.2f | %s |' % (key[0], key[1], key[2], len(xs), 100 * len(ts) / len(xs),
                       pct(ts, 50) or 0, pct(ts, 95) or 0, pct(ts, 99) or 0, max(ts or [0]), errs or ''))
        out.append('')
    r = load('e224')
    if r:
        out += ['## e224 UDP through HY2/TUIC (RTT 60 ms)', '', '| MTU | loss | proto | size | on time % | late | dup | corrupt | p95 ms | p99 ms |', '|---|---|---|---|---|---|---|---|---|---|']
        out += ['| %s | %s | %s | %s | %.1f | %s | %s | %s | %s | %s |' % (x['mtu'], x['loss'], x['proto'], x['size'], 100 * x['ontime'] / x['sent'], x['late'], x['dup'], x['corrupt'],
                x['p95'] and round(x['p95'] * 1000), x['p99'] and round(x['p99'] * 1000)) for x in r] + ['']
    r = [x for x in load('e224d') if x.get('kind') != 'converge']
    if r:
        out += ['## e224d UDP by direction (RTT 60 ms; up = big datagram up / 12 B back, down = 16 B up / big back)', '',
                '| MTU | mode | proto | dir | size | on time % | late | corrupt | wire pkts | wire max len | wire frags | core "too large" |',
                '|---|---|---|---|---|---|---|---|---|---|---|---|']
        out += ['| %s | %s | %s | %s | %s | %.1f | %s | %s | %s | %s | %s | %s |' % (x['mtu'], x['mode'], x['proto'], x['dir'], x['size'],
                100 * x['ontime'] / x['sent'], x['late'], x['corrupt'], x['wire'].get('pkts'), x['wire'].get('max_len'),
                x['wire'].get('frag'), x['core_too_large']) for x in r] + ['']
        out += ['convergence (1400 B down, 20/s, on-time %% per 5 s): ' + '; '.join('%s %s %s: %s' % (x['mtu'], x['mode'], x['proto'], x['ontime_pct_per_5s'])
                for x in load('e224d') if x.get('kind') == 'converge'), '']
    r = load('e224f')
    if r:
        out += ['## e224f HY2 down, server PMTUD on/off (RTT 60 ms; on-time %% of 100 datagrams per size)', '']
        for x in r:
            out.append('- ' + json.dumps({k: v for k, v in x.items() if k != 'ts'}))
        out.append('')
    r = load('e173u')
    if r:
        out += ['## e173u client UDP throttling check (one bulk download per line; verdict vs Reality)', '',
                '| round | profile | HY2 Mbit/s | TUIC Mbit/s | Reality Mbit/s | HY2 verdict | TUIC verdict |', '|---|---|---|---|---|---|---|']
        f = lambda v: '-' if v is None else round(v, 1)
        out += ['| %s | %s | %s | %s | %s | %s | %s |' % (x['round'], x['profile'], f(x.get('hysteria2_mbps')), f(x.get('tuic_mbps')),
                f(x.get('vless_mbps')), x.get('hysteria2_verdict', x.get('error')), x.get('tuic_verdict')) for x in r] + ['']
    r = [x for x in load('e173') if x.get('kind') != 'fallback']
    if r:
        out += ['## e173 transport choice (each row = mean over rounds)', '',
                '| profile | proto | idle probe p50 ms | idle fails | Mbit/s | loaded probe p50 ms | loaded p95 ms | loaded fails | client CPU s |',
                '|---|---|---|---|---|---|---|---|---|']
        order = ['clean', 'far', 'lossy', 'bad', 'udp-qos', 'udp-qos-hard']
        for prof in [p for p in order if any(x['profile'] == p for x in r)]:
            for k in ('hysteria2', 'tuic', 'vless'):
                xs = [x for x in r if x['profile'] == prof and x['proto'] == k]
                if not xs:
                    continue
                def m(f, scale=1):
                    v = [x[f] for x in xs if x[f] is not None]
                    return round(statistics.mean(v) * scale) if v else '-'
                out.append('| %s | %s | %s | %s/%s | %s | %s | %s | %s/%s | %.1f |' % (prof, k, m('idle_p50', 1000), sum(x['idle_fail'] for x in xs),
                           sum(x['idle_n'] for x in xs), round(statistics.mean(x['mbps'] for x in xs), 1), m('loaded_p50', 1000), m('loaded_p95', 1000),
                           sum(x['loaded_fail'] for x in xs), sum(x['loaded_n'] for x in xs), statistics.mean(x['client_cpu_s'] for x in xs)))
        out += ['', '| profile | round | fallback group on | Mbit/s through it | probe p50 ms | probe fails |', '|---|---|---|---|---|---|']
        out += ['| %s | %s | %s | %s | %s | %s |' % (x['profile'], x['round'], x['now'], x['mbps'], x['probe_p50'] and round(x['probe_p50'] * 1000), x['probe_fail'])
                for x in load('e173') if x.get('kind') == 'fallback'] + ['']
    summarize_tune(load, out)
    summarize_478(load, out)
    open(os.path.join(RES, 'summary.md'), 'w').write('\n'.join(out)); print('\n'.join(out))


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'check'
    try:
        if what == 'summarize':
            summarize()
        elif what == 'new':
            for f in (e224d, e173):
                log('=== start', f.__name__)
                try:
                    f()
                except Exception as e:
                    log('!!! failed', f.__name__, repr(e)); stop_all()
            summarize()
        elif what == 'tune':
            for f in (e427, e427f, e428, e428w):
                log('=== start', f.__name__)
                try:
                    f()
                except Exception as e:
                    log('!!! failed', f.__name__, repr(e)); stop_all()
            summarize()
        elif what == 'all':
            for f in (e210, e224, e203, e205, e222, e211):
                log('=== start', f.__name__)
                try:
                    f()
                except Exception as e:
                    log('!!! failed', f.__name__, repr(e)); stop_all()
            summarize()
        else:
            globals()[what]()
    finally:
        stop_all()
        try:
            netem(0, 0); police(None)
        except Exception:
            pass
