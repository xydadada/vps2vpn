"""End-to-end check with the real programs on one machine (no root, no VPS needed).

    python tests/e2e_local.py <dir with xray, hysteria, mihomo, sing-box binaries>

1. render the server configs and let Xray validate its own (`xray run -test`)
2. start Xray, Hysteria and sing-box (TUIC) servers on 127.0.0.1
3. render the Clash and sing-box subscriptions, validate them (`mihomo -t`, `sing-box check`)
4. send real traffic through each protocol with each client, and count it in the panel's stats
"""
import http.client
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

ROOT = tempfile.mkdtemp(prefix='v2v-e2e-')
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ['VPS2VPN_ROOT'] = ROOT
os.environ['VPS2VPN_DEV'] = '1'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vps2vpn import abuse, certs, cores, db, hy2auth, monitor, paths, rules, shaper, subscription  # noqa: E402

BIN = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else '.')
EXE = '.exe' if os.name == 'nt' else ''


def find(name):
    for dp, _, files in os.walk(BIN):
        for f in files:
            if f.lower().startswith(name) and f.lower().endswith(EXE or f.lower()[-0:]) and not f.endswith('.zip'):
                return os.path.join(dp, f)
    sys.exit('missing binary: ' + name)


XRAY = os.environ.get('V2V_XRAY') or find('xray')
HY, MIHOMO, SINGBOX = find('hysteria'), find('mihomo'), find('sing-box')
ASSETS = next(dp for dp, _, files in os.walk(BIN) if 'geoip.dat' in files)
TARGET = 'http://www.baidu.com/'          # any site reachable from this machine
procs = []
results = []


def free_port(udp=False):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM)
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start(cmd, name, env=None):
    with open(os.path.join(ROOT, name + '.log'), 'w') as log:
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, **(env or {})), cwd=ROOT)
    procs.append(p)
    return p


def wait_port(port, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(('127.0.0.1', port), timeout=1).close()
            return True
        except OSError:
            time.sleep(0.2)
    return False


def wait_log(name, text, timeout=15):
    """True once the process logging to <name>.log has written `text`. Hysteria opens its traffic stats port
    before its QUIC listener ("server up and running"), so a ready stats port does not mean it takes clients."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            with open(os.path.join(ROOT, name + '.log'), errors='replace') as log:
                if text in log.read():
                    return True
        except OSError:
            pass
        time.sleep(0.2)
    return False


def fetch_via(port):
    # Connect to the proxy explicitly: NO_PROXY must not turn a tunnel test into a direct request.
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
    t0 = time.time()
    try:
        connection.request('GET', TARGET)
        response = connection.getresponse()
        if response.status >= 400:
            raise OSError('proxy returned HTTP %d' % response.status)
        body = response.read()
        return len(body), int((time.time() - t0) * 1000)
    finally:
        connection.close()


def check(name, ok, detail=''):
    detail = str(detail) if detail else ''
    results.append((name, ok, detail))
    print(('PASS ' if ok else 'FAIL ') + name + ('  ' + detail if detail else ''), flush=True)


def tail(name, n=8):
    try:
        with open(os.path.join(ROOT, name + '.log'), errors='replace') as log:
            return ' | '.join(log.read().strip().splitlines()[-n:])
    except OSError:
        return ''


def check_private_targets(proxy_port, client, label):
    """Connect to the proxy explicitly and keep the dial target distinct from a spoofed Host."""
    marker = ('v2v-private-' + os.urandom(12).hex()).encode()
    reached = set()

    class Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            reached.add(self.path)
            self.send_response(200)
            self.send_header('Content-Length', str(len(marker)))
            self.end_headers()
            self.wfile.write(marker)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Target)
    servers = [server]
    target_port = server.server_address[1]

    class IPv6Target(http.server.ThreadingHTTPServer):
        address_family = socket.AF_INET6

    if socket.has_ipv6:
        try:
            servers.append(IPv6Target(('::1', target_port), Target))
        except OSError:
            pass  # IPv6 may be disabled; the direct localhost control below must still succeed.
    threads = [threading.Thread(target=item.serve_forever, daemon=True) for item in servers]
    for thread in threads:
        thread.start()
    try:
        for host, host_header in (('127.0.0.1', None), ('localhost', None),
                                  ('127.0.0.1', 'www.cloudflare.com')):
            direct = http.client.HTTPConnection(host, target_port, timeout=5)
            try:
                direct.request('GET', '/control')
                response = direct.getresponse()
                ready = response.status == 200 and response.read(1024) == marker
            finally:
                direct.close()
            if not ready:
                raise AssertionError('private target positive control failed for ' + host)
            path = '/blocked-' + os.urandom(8).hex()
            connection = http.client.HTTPConnection('127.0.0.1', proxy_port, timeout=10)
            refused, body = False, b''
            try:
                if host_header:
                    # HTTP proxies can choose the destination from Host rather
                    # than the absolute URI. CONNECT fixes the private dial
                    # authority before the HTTP Host reaches server sniffing.
                    connection.set_tunnel(host, target_port)
                    connection.request('GET', path, headers={'Host': host_header})
                else:
                    connection.request('GET', 'http://%s:%d%s' % (host, target_port, path))
                response = connection.getresponse()
                refused = response.status >= 400
                body = response.read(4096)
            except (OSError, http.client.HTTPException):
                refused = True
            finally:
                connection.close()
            ok = refused and path not in reached and marker not in body and client.poll() is None
            check('%s blocks private target %s%s' % (label, host, ' with spoofed Host' if host_header else ''), ok,
                  'request went through the live proxy; direct control succeeded')
    finally:
        for item in servers:
            item.shutdown()
            item.server_close()
        for thread in threads:
            thread.join(timeout=5)


class BenchmarkOrigin:
    """Controlled payloads for integration checks; these numbers are never public-network benchmarks."""
    def __init__(self):
        self.counts = {'downloaded': 0, 'uploaded': 0, 'latency': 0}
        counts, lock, chunk = self.counts, threading.Lock(), os.urandom(65536)

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path == '/generate_204':
                    with lock:
                        counts['latency'] += 1
                    self.send_response(204)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                if parsed.path != '/__down':
                    self.send_error(404)
                    return
                size = int(urllib.parse.parse_qs(parsed.query).get('bytes', ['0'])[0])
                if not 0 < size <= 64 << 20:
                    self.send_error(400)
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(size))
                self.send_header('Content-Type', 'application/octet-stream')
                self.end_headers()
                try:
                    while size:
                        data = chunk[:min(size, len(chunk))]
                        self.wfile.write(data)
                        with lock:
                            counts['downloaded'] += len(data)
                        size -= len(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # A timed measurement intentionally closes a response at its deadline.

            def do_POST(self):
                size = int(self.headers.get('Content-Length', '0'))
                if self.path != '/__up' or not 0 < size <= 32 << 20:
                    self.send_error(400)
                    return
                received = 0
                while received < size:
                    data = self.rfile.read(min(65536, size - received))
                    if not data:
                        self.send_error(400)
                        return
                    received += len(data)
                with lock:
                    counts['uploaded'] += received
                body = json.dumps({'received': received}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        self.url = 'http://127.0.0.1:%d' % self.port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def main():
    db.ensure_secrets()
    port = free_port()
    db.set_settings(public_host='127.0.0.1', reality_port=port, hy2_port=port, hy2_hop=False, reality_target=os.environ.get('V2V_E2E_TARGET', 'www.taobao.com'),  # must be reachable from this machine
                   
                    traffic_api_port=free_port(), hy2_stats_port=free_port(), panel_port=free_port(), setup_done=True,
                    tuic_port=free_port(udp=True), tuic_api_port=free_port(), hy2_auth_port=free_port())
    certs.ensure_self_signed('127.0.0.1')
    uid = db.add_user('tester')
    s, u = db.settings(), db.user(uid)

    # --- server configs
    xc = cores.xray_config(s, [u])
    raw_xray = os.path.join(ROOT, 'xray-raw.json')            # as generated, before the test overrides below
    with open(raw_xray, 'w') as f:
        json.dump(xc, f)
    hc = cores.hysteria_config(s, [u])
    tc = cores.tuic_config(s, [u])
    # Keep localhost deterministic for the denial probes. Public DoH often cannot resolve it.
    # Only the resolver is overridden; each core's generated private-address rules remain intact.
    xc['dns'] = {'hosts': {'localhost': '127.0.0.1'}, 'servers': ['localhost'], 'queryStrategy': 'UseIP'}
    hc.pop('resolver', None)
    tc['dns'] = {'servers': [{'type': 'local', 'tag': 'local'}], 'final': 'local'}
    tc['route']['default_domain_resolver'] = 'local'
    hc['acl']['geoip'] = os.path.join(ASSETS, 'geoip.dat')
    xc['log'] = {'loglevel': 'debug'}
    with open(paths.XRAY_CONFIG, 'w') as f:
        json.dump(xc, f)
    with open(paths.HY2_CONFIG, 'w') as f:
        json.dump(hc, f)
    with open(paths.TUIC_CONFIG, 'w') as f:
        json.dump(tc, f)
    r = subprocess.run([SINGBOX, 'check', '-c', paths.TUIC_CONFIG], capture_output=True, text=True)
    check('sing-box accepts the TUIC server config', r.returncode == 0, (r.stdout + r.stderr).strip()[-160:])
    env = {'XRAY_LOCATION_ASSET': ASSETS}
    r = subprocess.run([XRAY, 'run', '-test', '-c', raw_xray], capture_output=True, text=True, env=dict(os.environ, **env))
    check('xray accepts the generated config as is (DNS section included)', r.returncode == 0,
          (r.stdout + r.stderr).strip().splitlines()[-1][:160])
    r = subprocess.run([XRAY, 'run', '-test', '-c', paths.XRAY_CONFIG], capture_output=True, text=True, env=dict(os.environ, **env))
    check('xray accepts the server config', r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1][:160])
    # the scratch file the panel validates before replacing a live config (its name must stay readable by Xray)
    test = cores.check_path(paths.XRAY_CONFIG)
    shutil.copy(paths.XRAY_CONFIG, test)
    r = subprocess.run([XRAY, 'run', '-test', '-c', test], capture_output=True, text=True, env=dict(os.environ, **env))
    os.unlink(test)
    check('xray accepts the pre-apply check file', r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1][:160])
    test = cores.check_path(paths.TUIC_CONFIG)
    shutil.copy(paths.TUIC_CONFIG, test)
    r = subprocess.run([SINGBOX, 'check', '-c', test], capture_output=True, text=True)
    os.unlink(test)
    check('sing-box accepts the pre-apply check file', r.returncode == 0, (r.stdout + r.stderr).strip()[-160:])
    r = subprocess.run([XRAY, 'x25519', '-i', s['reality_private_key']], capture_output=True, text=True)
    check('REALITY public key matches xray x25519', s['reality_public_key'] in r.stdout, 'derived from the stored private key')
    xray_server = start([XRAY, 'run', '-c', paths.XRAY_CONFIG], 'xray', env)
    # Hysteria asks the panel's hy2auth listener who may log in (#222)
    def write_hy2_accounts(users):
        with open(paths.HY2_ACCOUNTS, 'w', encoding='utf-8') as f:
            json.dump({'accounts': cores.hysteria_accounts(s, users)}, f)
    write_hy2_accounts([u])
    check('hy2auth listener started', hy2auth.start(s) is not None)
    hysteria_server = start([HY, 'server', '-c', paths.HY2_CONFIG, '--disable-update-check'], 'hysteria')
    check('xray server listening', wait_port(port), tail('xray', 3))
    check('hysteria server running', wait_log('hysteria', 'server up and running') and hysteria_server.poll() is None,
          tail('hysteria', 3))
    tuic_server = start([SINGBOX, 'run', '-c', paths.TUIC_CONFIG], 'tuic')
    check('TUIC server (sing-box) running', wait_port(s['tuic_api_port']) and procs[-1].poll() is None, tail('tuic', 3))
    cores._tuic.sample(s)          # baseline: the TUIC meter counts from its first reading

    base = 'http://127.0.0.1:%d' % s['panel_port']
    # --- full subscriptions must pass the clients' own validators
    clash = subscription.clash(s, u, base)
    sb = subscription.singbox(s, u, base)
    cdir = os.path.join(ROOT, 'mihomo')
    os.makedirs(cdir)
    with open(os.path.join(cdir, 'full.yaml'), 'w', encoding='utf-8') as f:
        f.write(subscription.clash_yaml(s, u, base))
    r = subprocess.run([MIHOMO, '-t', '-d', cdir, '-f', os.path.join(cdir, 'full.yaml')], capture_output=True, text=True, timeout=120)
    check('mihomo -t accepts the full Clash subscription', r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1][:200])
    hop = dict(s, hy2_hop=True)
    with open(os.path.join(cdir, 'hop.yaml'), 'w', encoding='utf-8') as f:
        f.write(subscription.clash_yaml(hop, u, base))
    r = subprocess.run([MIHOMO, '-t', '-d', cdir, '-f', os.path.join(cdir, 'hop.yaml')], capture_output=True, text=True, timeout=120)
    check('mihomo -t accepts port hopping + obfs-free config', r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1][:200])
    # --- long own lists (an old panel's ~8000 rules, #426 item 6): as rule files (what the panel sends) the
    # nameserver-policy refers to them as "rule-set:<name>"; written inline they were thousands of rules. Both
    # must load; the timings go to the log for comparison.
    big = ['site%d.example' % i for i in range(7800)]
    nets = ['10.%d.%d.0/24' % (i // 250, i % 250) for i in range(300)]
    long_s = dict(s, custom_direct=big[:4000] + nets, custom_proxy=big[4000:])
    long_conf = subscription.clash(long_s, u, base)
    inline_conf = json.loads(json.dumps(long_conf))
    inline_conf['rule-providers'] = {k: v for k, v in inline_conf['rule-providers'].items() if not k.startswith('custom-')}
    own = (['DOMAIN-SUFFIX,%s,DIRECT' % d for d in big[:4000]] + ['IP-CIDR,%s,DIRECT,no-resolve' % n for n in nets]
           + ['DOMAIN-SUFFIX,%s,%s' % (d, subscription.names(s)['proxy']) for d in big[4000:]])
    inline_conf['rules'] = own + [r for r in inline_conf['rules'] if ',custom-' not in r]
    policy = {k: v for k, v in inline_conf['dns']['nameserver-policy'].items() if not k.startswith('rule-set:custom-')}
    policy.update(('+.' + d, long_conf['dns']['direct-nameserver']) for d in big[:4000])
    inline_conf['dns']['nameserver-policy'] = policy
    timing = {}
    for label, conf in (('rule files', long_conf), ('inline', inline_conf)):
        f_ = os.path.join(cdir, 'long-%s.yaml' % label.replace(' ', '-'))
        with open(f_, 'w', encoding='utf-8') as f:
            json.dump(conf, f, ensure_ascii=False)
        t0 = time.monotonic()
        r = subprocess.run([MIHOMO, '-t', '-d', cdir, '-f', f_], capture_output=True, text=True, timeout=180)
        timing[label] = (r.returncode, round((time.monotonic() - t0) * 1000), os.path.getsize(f_) // 1024)
        check('mihomo -t accepts long own lists (%s)' % label, r.returncode == 0,
              (r.stdout + r.stderr).strip().splitlines()[-1][:200] if r.returncode else
              '%d ms, %d KB' % timing[label][1:])
    check('long own lists go out as rule files with rule-set: DNS policy',
          {'custom-direct', 'custom-direct-ip', 'custom-proxy'} <= set(long_conf['rule-providers'])
          and 'rule-set:custom-direct' in long_conf['dns']['nameserver-policy'] and len(long_conf['rules']) < 200,
          json.dumps(timing))
    sbf = os.path.join(ROOT, 'singbox-full.json')
    with open(sbf, 'w', encoding='utf-8') as f:
        json.dump(sb, f, ensure_ascii=False)
    r = subprocess.run([SINGBOX, 'check', '-c', sbf], capture_output=True, text=True, timeout=60)
    check('sing-box check accepts the full sing-box subscription', r.returncode == 0, (r.stdout + r.stderr).strip()[-200:])
    sbh = os.path.join(ROOT, 'singbox-hop.json')
    with open(sbh, 'w', encoding='utf-8') as f:
        json.dump(subscription.singbox(dict(s, hy2_hop=True, hy2_obfs='testobfs'), u, base), f)
    r = subprocess.run([SINGBOX, 'check', '-c', sbh], capture_output=True, text=True, timeout=60)
    check('sing-box check accepts hopping + salamander', r.returncode == 0, (r.stdout + r.stderr).strip()[-200:])

    # --- an account taken off the list is refused at its next login, by the same Hysteria process (#222)
    hy_out = next(o for o in sb['outbounds'] if o['type'] == 'hysteria2')
    hy_client_port = free_port()
    hy_client_file = os.path.join(ROOT, 'hy-accounts-client.json')
    with open(hy_client_file, 'w', encoding='utf-8') as config:
        json.dump({'log': {'level': 'warn'},
                   'inbounds': [{'type': 'mixed', 'listen': '127.0.0.1', 'listen_port': hy_client_port}],
                   'outbounds': [hy_out], 'route': {'final': hy_out['tag']}}, config)
    write_hy2_accounts([])
    hy_client = start([SINGBOX, 'run', '-c', hy_client_file], 'hysteria-accounts-client')
    client_ready = wait_port(hy_client_port)
    try:
        fetch_via(hy_client_port)
        denied = False
    except (OSError, http.client.HTTPException):
        denied = True
    check('Hysteria refuses an account no longer in the accounts list, without a restart',
          denied and client_ready and hysteria_server.poll() is None, tail('hysteria', 3))
    hy_client.terminate()
    hy_client.wait(5)
    write_hy2_accounts([u])

    # The no-node fail-closed subscriptions must also parse in real clients.
    # Structural JSON/YAML tests alone cannot catch invalid core schemas.
    empty_settings = dict(s, reality_enabled=False, hy2_enabled=False,
                          tuic_enabled=False, servers=[])
    empty_clash_file = os.path.join(cdir, 'empty.yaml')
    with open(empty_clash_file, 'w', encoding='utf-8') as f:
        json.dump(subscription.clash(empty_settings, u, base), f, ensure_ascii=False)
    r = subprocess.run([MIHOMO, '-t', '-d', cdir, '-f', empty_clash_file],
                       capture_output=True, text=True, timeout=120)
    check('mihomo accepts fail-closed empty subscription',
          r.returncode == 0, (r.stdout + r.stderr).strip()[-600:])
    empty_sb_file = os.path.join(ROOT, 'singbox-empty.json')
    with open(empty_sb_file, 'w', encoding='utf-8') as f:
        json.dump(subscription.singbox(empty_settings, u, base), f)
    r = subprocess.run([SINGBOX, 'check', '-c', empty_sb_file],
                       capture_output=True, text=True, timeout=60)
    check('sing-box accepts fail-closed empty TUN subscription',
          r.returncode == 0, (r.stdout + r.stderr).strip()[-250:])

    # --- real traffic: each protocol through each client
    for p in clash['proxies']:
        mport = free_port()
        conf = {'mixed-port': mport, 'mode': 'rule', 'log-level': 'warning', 'ipv6': False,
                'proxies': [p], 'proxy-groups': [], 'rules': ['MATCH,%s' % p['name']]}
        d = os.path.join(ROOT, 'm-' + p['type'])
        os.makedirs(d)
        with open(os.path.join(d, 'config.yaml'), 'w', encoding='utf-8') as f:
            json.dump(conf, f, ensure_ascii=False)
        pr = start([MIHOMO, '-d', d], 'mihomo-' + p['type'])
        wait_port(mport)
        try:
            n, ms = fetch_via(mport)
            check('mihomo -> %s -> internet' % p['type'], n > 100, '%d bytes in %d ms' % (n, ms))
            if n > 100:
                check_private_targets(mport, pr, 'mihomo -> ' + p['type'])
        except Exception as e:
            check('mihomo -> %s -> internet' % p['type'], False, '%s | %s' % (e, tail('mihomo-' + p['type'], 4)))
        pr.terminate()
    for o in [x for x in sb['outbounds'] if x['type'] in ('vless', 'hysteria2', 'tuic')]:
        sport = free_port()
        conf = {'log': {'level': 'warn'}, 'inbounds': [{'type': 'mixed', 'listen': '127.0.0.1', 'listen_port': sport}],
                'outbounds': [o, {'type': 'direct', 'tag': 'direct'}], 'route': {'final': o['tag']}}
        f = os.path.join(ROOT, 'sb-%s.json' % o['type'])
        with open(f, 'w', encoding='utf-8') as fh:
            json.dump(conf, fh, ensure_ascii=False)
        pr = start([SINGBOX, 'run', '-c', f], 'singbox-' + o['type'])
        wait_port(sport)
        try:
            n, ms = fetch_via(sport)
            check('sing-box -> %s -> internet' % o['type'], n > 100, '%d bytes in %d ms' % (n, ms))
            if n > 100:
                check_private_targets(sport, pr, 'sing-box -> ' + o['type'])
        except Exception as e:
            check('sing-box -> %s -> internet' % o['type'], False, '%s | %s' % (e, tail('singbox-' + o['type'], 4)))
        pr.terminate()

    # --- traffic accounting from both cores
    paths.XRAY_BIN = XRAY
    cores.paths.XRAY_BIN = XRAY
    got = cores.collect_traffic(s)
    up, down = got.get(uid, (0, 0))
    check('per-user traffic counted (xray api + hysteria stats + TUIC meter)', down > 1000, 'up %d B, down %d B' % (up, down))
    # TUIC alone, on a fresh meter: a short connection that opens and closes between two readings
    m = cores.TuicMeter()
    m.collect(s)
    pr = start([SINGBOX, 'run', '-c', os.path.join(ROOT, 'sb-tuic.json')], 'singbox-tuic2')
    with open(os.path.join(ROOT, 'sb-tuic.json')) as config:
        tuic_port = json.load(config)['inbounds'][0]['listen_port']
    wait_port(tuic_port)
    n, _ = fetch_via(tuic_port)
    pr.terminate()
    tu, td = m.collect(s, users={uid}).get(uid, (0, 0))
    check('TUIC traffic attributed to the right user', td >= n * 0.9, 'fetched %d B, counted down %d B, up %d B' % (n, td, tu))

    # --- who is online, from the cores themselves: hold one tunnel open through each protocol
    held, clients = [], []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect(('192.0.2.1', 9))               # no packet sent: just picks this machine's LAN address
    lan = probe.getsockname()[0]
    probe.close()
    for kind in ('vless', 'hysteria2', 'tuic'):
        with open(os.path.join(ROOT, 'sb-%s.json' % kind)) as config:
            cf = json.load(config)
        if kind == 'vless':                       # Xray leaves 127.0.0.1 out of its online list on purpose
            cf['outbounds'][0]['server'] = lan
        cport = free_port()
        cf['inbounds'][0]['listen_port'] = cport
        with open(os.path.join(ROOT, 'hold-%s.json' % kind), 'w', encoding='utf-8') as fh:
            json.dump(cf, fh)
        clients.append(start([SINGBOX, 'run', '-c', os.path.join(ROOT, 'hold-%s.json' % kind)], 'hold-' + kind))
        wait_port(cport)
        host = urllib.parse.urlsplit(TARGET).hostname
        sk = socket.create_connection(('127.0.0.1', cport), timeout=10)
        sk.sendall(('CONNECT %s:443 HTTP/1.1\r\nHost: %s:443\r\n\r\n' % (host, host)).encode())
        sk.recv(256)
        held.append(sk)
    # sing-box lists a TUIC connection only once its first stream is routed, which on a busy CI machine can
    # take more than a second after the local CONNECT answer (#384): ask until all three show, for at most 15 s
    give_up = time.monotonic() + 15
    while True:
        time.sleep(0.5)
        on = cores.online_detail(s, max_age=0) or {}
        mine = on.get(uid, {})
        if set(mine.get('protocols', [])) >= {'reality', 'hy2', 'tuic'} or time.monotonic() > give_up:
            break
    check('online users from Xray + Hysteria + TUIC', set(mine.get('protocols', [])) == {'reality', 'hy2', 'tuic'},
          json.dumps(mine))
    check('client addresses (devices) reported', lan in mine.get('ips', []) and '127.0.0.1' in mine.get('ips', []), str(mine.get('ips')))
    rep = abuse.scan(s)
    a = rep.get(uid, {})
    check('abuse watch reads Hysteria streams + TUIC connections', a.get('streams', 0) >= 2 and a.get('flags') == [],
          'streams %s, targets %s, coverage %s' % (a.get('streams'), a.get('targets'), abuse._last['coverage']))
    for sk in held:
        sk.close()
    for pr in clients:
        pr.terminate()

    # --- a new user reaches the running Xray through its API: no restart, nobody else is disconnected
    u2 = db.user(db.add_user('tester2'))
    xc2 = json.loads(json.dumps(xc))
    xc2['inbounds'][0]['settings']['clients'] = cores.xray_config(s, [u, u2])['inbounds'][0]['settings']['clients']
    diff = cores.xray_user_diff(xc, xc2)
    added = diff is not None and not diff[1] and cores._xray_hot_add(s, xc2, diff[0])
    check('new user added to the running Xray (xray api adu)', added and xray_server.poll() is None,
          'diff %r' % ((None if diff is None else ([c['email'] for c in diff[0]], diff[1])),))
    o2 = next(x for x in subscription.singbox(s, u2, base)['outbounds'] if x['type'] == 'vless')
    sport = free_port()
    f = os.path.join(ROOT, 'sb-vless-new-user.json')
    with open(f, 'w', encoding='utf-8') as fh:
        json.dump({'log': {'level': 'warn'}, 'inbounds': [{'type': 'mixed', 'listen': '127.0.0.1', 'listen_port': sport}],
                   'outbounds': [o2], 'route': {'final': o2['tag']}}, fh, ensure_ascii=False)
    pr = start([SINGBOX, 'run', '-c', f], 'singbox-vless-new-user')
    wait_port(sport)
    try:
        n, ms = fetch_via(sport)
        check('the added user connects through the same Xray process', n > 100 and xray_server.poll() is None,
              '%d bytes in %d ms' % (n, ms))
    except Exception as e:
        check('the added user connects through the same Xray process', False,
              '%s | %s | %s' % (e, tail('singbox-vless-new-user', 3), tail('xray', 3)))
    pr.terminate()

    # --- a removed account is cut off by the running Xray; nobody else is disconnected
    if os.name != 'nt':
        if os.geteuid() != 0:
            cores.SS = ['sudo', '-n', 'ss']        # resetting another process's sockets needs CAP_NET_ADMIN
        check_live_removal(s, env)

    # --- Shadowrocket: real rule list converted, config renders for this server
    try:
        lst = rules.fetch_converted('telegram-ip', 'shadowrocket').decode().splitlines()
        check('Shadowrocket rule list converted from upstream', len(lst) > 5 and all(l.startswith(('IP-CIDR,', 'IP-CIDR6,')) for l in lst),
              '%d lines, first %s' % (len(lst), lst[:1]))
    except OSError as e:
        check('Shadowrocket rule list converted from upstream', False, str(e))
    conf = subscription.shadowrocket(s, db.user(uid), 'https://127.0.0.1:1')
    check('Shadowrocket config has all three protocols', all(k in conf for k in ('= vless,', '= hysteria2,', '= tuic,')))

    # --- site monitor: one real probe with timings (to the test target, reachable from here)
    host = urllib.parse.urlsplit(TARGET).hostname
    pr_ = monitor.probe(host, '/', socket.AF_INET)
    check('site monitor probe times DNS / connect / TLS / first byte', pr_['ok'] and all(k in pr_ for k in ('dns', 'connect', 'tls', 'ttfb')),
          json.dumps({k: pr_.get(k) for k in ('status', 'dns', 'connect', 'tls', 'ttfb', 'error')}))
    # a wrong password must be refused
    bad = dict(clash['proxies'][0], password='wrong-password')
    mport = free_port()
    d = os.path.join(ROOT, 'm-bad')
    os.makedirs(d)
    with open(os.path.join(d, 'config.yaml'), 'w') as f:
        json.dump({'mixed-port': mport, 'mode': 'rule', 'proxies': [bad], 'rules': ['MATCH,%s' % bad['name']]}, f)
    pr = start([MIHOMO, '-d', d], 'mihomo-bad')
    wait_port(mport)
    try:
        fetch_via(mport)
        check('wrong Hysteria password is refused', False)
    except Exception:
        check('wrong Hysteria password is refused', True)
    pr.terminate()

    # --- the benchmark tool runs end to end through both protocols
    if os.environ.get('V2V_E2E_BENCH', '1') == '1':
        # The production rules were already exercised above against 12 private destinations.
        # Permit exactly this fixture address/port in temporary E2E configs, then restart real cores.
        with BenchmarkOrigin() as origin:
            for process in (xray_server, hysteria_server, tuic_server):
                process.terminate()
                process.wait(5)
            xc['routing']['rules'].insert(0, {'ip': ['127.0.0.1/32'], 'port': str(origin.port), 'outboundTag': 'direct'})
            hc['acl']['inline'].insert(0, 'direct(127.0.0.1, tcp/%d)' % origin.port)
            tc['route']['rules'].insert(0, {'ip_cidr': ['127.0.0.1/32'], 'port': origin.port, 'outbound': 'u%d' % uid})
            for path, config in ((paths.XRAY_CONFIG, xc), (paths.HY2_CONFIG, hc), (paths.TUIC_CONFIG, tc)):
                with open(path, 'w', encoding='utf-8') as output:
                    json.dump(config, output)
            start([XRAY, 'run', '-c', paths.XRAY_CONFIG], 'xray-benchmark', env)
            start([HY, 'server', '-c', paths.HY2_CONFIG, '--disable-update-check'], 'hysteria-benchmark')
            start([SINGBOX, 'run', '-c', paths.TUIC_CONFIG], 'tuic-benchmark')
            check('benchmark cores with a scoped fixture exception are ready',
                  wait_port(port) and wait_log('hysteria-benchmark', 'server up and running')
                  and wait_port(s['tuic_api_port']))
            cf = os.path.join(ROOT, 'bench-sub.json')
            out = os.path.join(ROOT, 'bench.json')
            with open(cf, 'w', encoding='utf-8') as f:
                json.dump(clash, f, ensure_ascii=False)
            r = subprocess.run([sys.executable, os.path.join(HERE, '..', 'tools', 'bench.py'), '--config', cf, '--mihomo', MIHOMO,
                                '--quick', '--no-direct', '--origin', origin.url, '--json', out], capture_output=True, text=True, timeout=400,
                               encoding='utf-8', errors='replace')
            with open(os.path.join(ROOT, 'benchmark.stdout.log'), 'w', encoding='utf-8') as log:
                log.write(r.stdout)
            with open(os.path.join(ROOT, 'benchmark.stderr.log'), 'w', encoding='utf-8') as log:
                log.write(r.stderr)
            try:
                with open(out, encoding='utf-8') as f:
                    res = json.load(f)['results']
                ok = r.returncode == 0 and len(res) == len(clash['proxies']) and all(
                    v['latency']['median'] is not None and all(v[k] > 0 for k in ('down_1', 'down_4', 'up_1'))
                    and not any(d.get('errors') for d in v.get('download_diagnostics', {}).values()) for v in res.values())
            except (OSError, ValueError, KeyError):
                ok, res = False, None
            check('tools/bench.py measures every protocol through the controlled origin', ok,
                  'exit %d; %s; %s' % (r.returncode, r.stdout[-1000:], r.stderr[-1000:]) if not ok else
                  '; '.join('%s %sms %sMb' % (k.split()[-1], v['latency']['median'], v['down_4']) for k, v in res.items()))

            check('controlled origin received real download and upload payloads',
                  origin.counts['downloaded'] > 0 and origin.counts['uploaded'] >= len(clash['proxies']) * (8 << 20),
                  json.dumps(origin.counts))


def check_live_removal(s, env):
    """A removed account is cut off by the running Xray, and nobody else is: its connections are reset in the
    kernel, everyone else's stay up (before, every removal restarted Xray and dropped all users).

    A separate Xray of its own, two accounts, each client from its own loopback address (Xray leaves only
    127.0.0.1 and ::1 out of its online list), tunnels to a local echo server. Fixture only: the private-address
    rules are taken out so the tunnels can reach it; everything else is the generated config."""
    echo = socket.socket()
    echo.bind(('127.0.0.1', 0))
    echo.listen(8)
    eport = echo.getsockname()[1]

    def serve():
        while True:
            try:
                c, _ = echo.accept()
            except OSError:
                return

            def pump(c=c):
                try:
                    while True:
                        b = c.recv(4096)
                        if not b:
                            return
                        c.sendall(b)
                except OSError:
                    pass
                finally:
                    c.close()
            threading.Thread(target=pump, daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()

    s2 = dict(s, reality_port=free_port(), traffic_api_port=free_port())
    a, b = db.user(db.add_user('keeps')), db.user(db.add_user('removed'))
    xc = cores.xray_config(s2, [a, b])
    xc['routing']['rules'] = [r for r in xc['routing']['rules'] if 'ip' not in r and 'domain' not in r]
    xc['dns'] = {'servers': ['localhost'], 'queryStrategy': 'UseIP'}
    xf = os.path.join(ROOT, 'xray-live-remove.json')
    with open(xf, 'w') as f:
        json.dump(xc, f)
    xp = start([XRAY, 'run', '-c', xf], 'xray-live-remove', env)
    wait_port(s2['reality_port'])

    def client(u, src):
        o = next(x for x in subscription.singbox(s2, u, 'http://127.0.0.1:1')['outbounds'] if x['type'] == 'vless')
        o['inet4_bind_address'] = src
        cport = free_port()
        f = os.path.join(ROOT, 'live-remove-%s.json' % u['name'])
        with open(f, 'w') as fh:
            json.dump({'log': {'level': 'warn'}, 'inbounds': [{'type': 'mixed', 'listen': '127.0.0.1', 'listen_port': cport}],
                       'outbounds': [o], 'route': {'final': o['tag']}}, fh)
        start([SINGBOX, 'run', '-c', f], 'live-remove-' + u['name'])
        wait_port(cport)
        return cport

    def tunnel(cport):
        sk = socket.create_connection(('127.0.0.1', cport), timeout=5)
        sk.sendall(('CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n' % (eport, eport)).encode())
        head = sk.recv(256)
        if b' 200' not in head.split(b'\r\n')[0]:
            raise OSError('CONNECT refused: %r' % head[:40])
        return sk

    def alive(sk):
        try:
            sk.sendall(b'ping')
            return sk.recv(16) == b'ping'
        except OSError:
            return False
    ca, cb = client(a, '127.0.0.2'), client(b, '127.0.0.3')
    try:
        ta, tb = tunnel(ca), tunnel(cb)
    except OSError as e:
        check('live removal: both accounts connect', False, '%s | %s' % (e, tail('xray-live-remove', 3)))
        xp.terminate()
        return
    time.sleep(0.5)
    check('live removal: both accounts connect, Xray lists them online', alive(ta) and alive(tb) and
          '127.0.0.3' in (cores._xray_online_ips(s2, ['u%d' % b['id']]) or {}).get('u%d' % b['id'], []),
          str(cores._xray_online_ips(s2, ['u%d' % a['id'], 'u%d' % b['id']])))
    t0 = time.time()
    done = cores._xray_live_remove(s2, ['u%d' % b['id']])
    check('live removal: Xray confirms the removed account has no connection left', done,
          '%.1f s | %s' % (time.time() - t0, tail('xray-live-remove', 3)))
    check('live removal: its open tunnel is closed', not alive(tb))
    try:
        again = tunnel(cb)          # sing-box may answer the CONNECT before Xray has said no: send data through it
        refused = not alive(again)
        again.close()
    except OSError:
        refused = True
    check('live removal: it cannot connect again', refused)
    check('live removal: the other account stays connected through the same Xray process',
          alive(ta) and xp.poll() is None)
    # #355: the account that stayed is put on a speed limit and taken off it again in the same process
    ea, tag = 'u%d' % a['id'], 'lim%d' % a['id']
    out = {'protocol': 'freedom', 'tag': tag,
           'streamSettings': {'sockopt': {'domainStrategy': 'UseIP', 'mark': shaper.mark(a['id'])}}}
    rule = {'user': [ea], 'outboundTag': tag, 'ruleTag': tag}
    on = cores._xray_live_limits(s2, {tag: (out, rule)}, [], [tag])
    check('live limit: Xray takes the limit rule and outbound, nobody restarts', on and xp.poll() is None,
          '%s | %s' % (cores._xray_lim_tags(s2), tail('xray-live-remove', 3)))
    check('live limit: the account\'s open tunnel is reset so it comes back through its new outbound',
          not alive(ta))
    off = cores._xray_live_limits(s2, {}, [tag], [])
    check('live limit: taken off again, Xray has no limit left', off and cores._xray_lim_tags(s2) == (set(), set()),
          str(cores._xray_lim_tags(s2)))
    try:
        ta.close()
        ta = tunnel(ca)
        back = alive(ta)
    except OSError:
        back = False
    check('live limit: the account connects again through the same Xray process', back and xp.poll() is None)
    for sk in (ta, tb):
        sk.close()
    echo.close()
    xp.terminate()


def run():
    crashed = True
    try:
        main()
        crashed = False
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        db.close()
        failed = [r for r in results if not r[1]]
        print('\n%d passed, %d failed' % (len(results) - len(failed), len(failed)))
        if crashed or failed:
            print('logs kept in', ROOT)
        else:
            shutil.rmtree(ROOT, ignore_errors=True)
    # An unexpected main() exception propagates after cleanup, preserving its traceback and exit status.
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(run())
