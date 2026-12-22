"""Command line: python3 -m vps2vpn <command>"""
import argparse
import getpass
import json
import os
import random
import re
import sys
import time
import urllib.parse

from . import VERSION, certs, cores, db, doctor, jobs, paths, rules, secure, system, web


def free_port():
    for _ in range(50):
        p = random.randint(20000, 60000)
        if 20000 <= p <= 40000:      # keep clear of the default hopping range
            continue
        if system.port_free('tcp', p):      # checks IPv4 and IPv6, like the panel's dual-stack listener
            return p
    # #315: never hand back a port that was not checked; walk the rest of the range, then give up loudly
    for p in [54321] + list(range(40001, 60001)):
        if system.port_free('tcp', p):
            return p
    sys.exit('no free TCP port for the panel in 40001-60000 / 找不到可用的面板端口，'
             'set one with V2V_PANEL_PORT')


def older_than(version, than):
    """'0.2.56' < (0, 2, 57); False for '' or anything that is not a version (a fresh install, a dev build)."""
    m = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)\S*', (version or '').strip())
    return bool(m) and tuple(int(x) for x in m.groups()) < than


def keep_node_names(s, from_version):
    """Flags in server names came with 0.2.57. A server set up before keeps its node names: Clash apps remember the
    picked node by name and would fall back to the default one. The owner can turn flags on in the panel."""
    if s['setup_done'] and older_than(from_version, (0, 2, 57)) and not db.stored('sub_flags'):
        db.set_settings(sub_flags=False)


def panel_url(s, setup=False):
    host = s['domain'] or s['public_host'] or '<server-ip>'
    h = '[%s]' % host if ':' in host else host
    url = 'https://%s:%d/%s/' % (h, s['panel_port'], s['panel_path'])
    if setup:
        tok = web.setup_token()
        if tok:
            url += '?setup=' + tok
    return url


def cmd_init(a):
    """First-time preparation, run by install.sh. Safe to run again."""
    paths.ensure_dirs()
    s = db.ensure_secrets()
    if not s['panel_port']:
        if a.port and not (1 <= a.port <= 65535 and system.port_free('tcp', a.port)):
            # asked for on purpose (V2V_PANEL_PORT, to keep the subscription links of a moved main server)
            sys.exit('panel port %d is not free on this server / 面板端口 %d 被占用' % (a.port, a.port))
        db.set_settings(panel_port=a.port or free_port())
    v6 = system.public_ip(v6=True)
    if v6:
        db.set_settings(public_ipv6=v6)
    ip = None if s['public_host'] else (system.public_ip() or v6)   # IPv6-only servers get their IPv6 address
    # #163: this is another process than the panel; the address lock's file lock makes the two take turns
    # between reading the address and writing its certificate
    with certs.address_lock():
        if ip and not db.settings()['public_host']:
            db.set_settings(public_host=ip)
        s = certs.ensure_self_signed_saved()
    keep_node_names(s, getattr(a, 'from_version', ''))
    if not s['setup_done'] and not web.setup_token():
        paths.write_atomic(web.SETUP_TOKEN_FILE, secure.token(16), 0o600)
    warnings = []
    if not s['setup_done']:
        best, _ = system.best_target()
        db.set_settings(reality_target=best)
        warnings += pick_ports(db.settings())
    elif not os.path.exists(paths.TUIC_CONFIG):     # upgrade from a version without TUIC
        warnings += pick_ports(db.settings(), keys=(('tuic_port', 'udp'),))
    # open the host firewall (incl. TCP 80 for the http-01 challenge) before asking Let's Encrypt
    tune = system.tune_network(db.settings()['tune_network'])
    if tune and tune.startswith('partial'):
        jobs.log('network tuning %s' % tune.replace('\n', ' '))
    system.open_firewall(db.settings())
    s_cur = db.settings()
    cert_host = s_cur['domain'] or s_cur['public_host']
    if a.acme and s_cur['cert_mode'] == 'auto' and cert_host and not certs.trusted(cert_host):
        try:
            certs.issue(cert_host, s_cur['acme_email'], proxy=s_cur.get('acme_proxy') or 'auto')
            db.set_settings(cert_status='ok')
        except Exception as e:      # never fail the install over a certificate
            db.set_settings(cert_status='failed: %s' % str(e)[:200])
            print('Let\'s Encrypt: %s (using a self-signed certificate for now)' % e)
    if not system.port_free('tcp', 80) and not certs.trusted(cert_host):
        owner = system.port_owner('tcp', 80) or 'another program'
        warnings.append("TCP 80 is used by %s, so no free Let's Encrypt certificate yet (self-signed is used, "
                        "still encrypted). / 80 端口被 %s 占用，暂用自签名证书（照样加密）。" % (owner, owner))
    ai = None
    if a.auto:
        from . import aicheck
        try:
            ai = aicheck.run()          # ~1-10 s; shown by the deployer and used for the server's name
        except Exception:
            ai = None
    auto = quick_setup(ai) if a.auto and not db.settings()['setup_done'] else None
    s = db.settings()
    done = s['setup_done']
    cloud = system.cloud_provider()
    name, how = system.CLOUD_HINTS.get(cloud, ('', ''))
    out = {'url': panel_url(s, setup=not done), 'setup_done': done, 'ports': system.needed_ports(s),
           'warnings': warnings, 'cloud': name, 'cloud_firewall': how}
    if a.auto:
        out['auto'] = dict(auto or {}, **result_info(s))
        if ai:
            out['auto']['ai'] = ai_brief(ai)
    print(json.dumps(out, ensure_ascii=False))


def ai_brief(res):
    """The AI check in the shape the deployers show."""
    from . import aicheck
    ip = res.get('ip') if isinstance(res.get('ip'), dict) else {}
    kind = ip.get('kind') if isinstance(ip.get('kind'), str) else ''
    return {'summary': aicheck.summary(res), 'place': aicheck.place_name(res),
            'country': res.get('country') if isinstance(res.get('country'), str) else '',
            'org': ip.get('org') if isinstance(ip.get('org'), str) else '',
            'kind': aicheck.KIND_TEXT.get(kind, ''),
            'sites': {k: res['sites'][k] for k in aicheck.SITES},
            'advice': [a for a in (res.get('advice') or ()) if isinstance(a, str)]}


def quick_setup(ai=None, first_user=True):
    """Finish the first-time setup without the web wizard (used by the one-click deployers).
    Returns the new admin login; it is shown once by the deployer and stored only on the owner's computer."""
    pw = secure.token(12)
    db.set_settings(admin_user='admin', admin_hash=secure.hash_password(pw))
    if ai and db.settings()['node_name'] == 'vps2vpn':
        from . import aicheck
        place = re.sub(r'[\x00-\x1f\x7f#,=]', '', aicheck.place_name(ai) or '').strip()[:24]   # ends up in share links
        if place:
            db.set_settings(node_name=place)        # entries read "悉尼 Hysteria2" in the apps
    if first_user and not db.users():          # a server joining a main server gets its accounts from there
        db.add_user('我' if db.settings()['language'] == 'zh' else 'me')
    db.set_settings(setup_done=True)
    try:
        os.unlink(web.SETUP_TOKEN_FILE)
    except OSError:
        pass
    return {'admin_user': 'admin', 'admin_password': pw}


def result_info(s):
    """What a deployer needs to show and remember: links for the first account and the join code."""
    from . import cluster, subscription
    host = s['domain'] or s['public_host'] or '<server-ip>'
    h = '[%s]' % host if ':' in host else host
    base = '%s://%s:%d' % ('https' if certs.trusted(host) else 'http', h, s['panel_port'])
    crt, _ = certs.current(s['domain'] or s['public_host'])
    try:
        pin = certs.fingerprint(crt)
    except (OSError, ValueError):
        pin = ''
    info = {'panel': panel_url(s), 'pin': pin, 'join_code': cluster.join_code(s, base),
            'name': s['node_name'] or s['public_host'], 'host': s['public_host'], 'checks': port_checks(s)}
    users = db.users()
    if users:
        u = users[0]
        sub = '%s/s/%s' % (base, u['sub_token'])
        info.update(user=u['name'], sub_url=sub, qr_url=sub + '/qr.svg',
                    links=subscription.import_links(sub, s['node_name'] or 'vps2vpn', pin=subscription.link_pin(s, sub)))
    return info


def port_checks(s):
    """Ports a deployer should test from the outside, with a plain name for each."""
    out = [['tcp', s['panel_port'], '管理面板']]
    if s['reality_enabled']:
        out.append(['tcp', s['reality_port'], 'REALITY 线路（TCP）'])
    if s['hy2_enabled']:
        out.append(['udp', s['hy2_port'], 'Hysteria 2 高速线路（UDP）'])
    if s.get('tuic_enabled'):
        out.append(['udp', s['tuic_port'], 'TUIC 备用线路（UDP）'])
    return out


def pick_ports(s, keys=(('reality_port', 'tcp'), ('hy2_port', 'udp'), ('tuic_port', 'udp'))):
    """On a first install, move off ports another program (nginx, another panel...) already holds."""
    out, change = [], {}
    for key, proto in keys:
        port = s[key]
        taken = {change.get('hy2_port', s['hy2_port'])} if key == 'tuic_port' else set()
        if proto == 'tcp' and s['panel_port']:
            taken.add(s['panel_port'])           # the panel is not running yet during init, so binding would succeed
        if port not in taken and system.port_free(proto, port):
            continue
        owner = 'the vps2vpn panel' if proto == 'tcp' and port == s['panel_port'] else \
            (system.port_owner(proto, port) or 'another program')
        for alt in (8443, 2053, 2083, 2087, 2096, 9443):
            if system.port_free(proto, alt) and alt != s['panel_port'] and alt not in taken:
                change[key] = alt
                out.append('%s %d is used by %s; vps2vpn uses %d instead. / %s %d 端口被 %s 占用，改用 %d。'
                           % (proto.upper(), port, owner, alt, proto.upper(), port, owner, alt))
                break
    if change:
        db.set_settings(**change)
    return out


def cmd_serve(a):
    web.serve(a.port)


def cmd_apply(a):
    also = [u if u.startswith('vps2vpn-') else 'vps2vpn-' + u
            for u in (a.restart or '').lower().replace(',', ' ').split()]
    unknown = sorted(set(also) - set(cores._ENABLED))
    if unknown:
        sys.exit('unknown core: %s (xray, hysteria or tuic)' % ', '.join(unknown))
    print('changed:', cores.apply(force=a.force, also=also) or 'nothing')


def cmd_info(a):
    s = db.settings()
    print('vps2vpn %s' % VERSION)
    print('panel:  %s' % panel_url(s, setup=not s['setup_done']))
    print('setup:  %s' % ('done' if s['setup_done'] else 'waiting - open the link above'))
    print('cert:   %s' % ('trusted (Let\'s Encrypt)' if certs.trusted(s['domain'] or s['public_host']) else 'self-signed'))
    print('users:  %d' % len(db.users()))
    print('ports:  %s' % ', '.join('%s/%s' % (p, proto) for proto, p in system.needed_ports(s)))


def cmd_reset_password(a):
    pw = a.password or getpass.getpass('new admin password: ')
    if not 8 <= len(pw) <= 128:            # sign-in refuses longer ones: that would lock the admin out
        sys.exit('password must be 8 to 128 characters')
    user = (a.username or db.settings()['admin_user']).strip()[:32]
    if not user or any(ord(c) < 32 or ord(c) == 127 for c in user):
        sys.exit('invalid username')
    db.set_settings(admin_hash=secure.hash_password(pw), admin_user=user)
    db.end_all_sessions()
    print('password changed, all sessions logged out')


def cmd_disable_2fa(a):
    # For a lost authenticator phone: as turning it off in the panel, every session ends and the password
    # alone signs in again (whoever is root on the server could change everything anyway).
    if not db.settings()['admin_totp']:
        print('two-step sign-in is already off')
        return
    db.set_settings(admin_totp='', admin_totp_step=0)
    db.end_all_sessions()
    print('two-step sign-in turned off, all sessions logged out; sign in with the password and turn it on again')


def cmd_rules(a):
    print('updated %d rule files' % rules.refresh())


def cmd_cert(a):
    s = db.settings()
    host = s['domain'] or s['public_host']
    if not host:
        sys.exit('no server address or domain configured')
    try:
        if a.proxy:
            err = certs.proxy_setting_error(a.proxy)
            if err:
                sys.exit(err)
        proxy = a.proxy or s.get('acme_proxy') or 'auto'
        before = certs.current(host)
        certs.issue(host, s['acme_email'], staging=a.staging, proxy=proxy)
    except SystemExit:
        raise
    except Exception as e:
        if not a.staging:
            db.set_settings(cert_status='failed: %s' % str(e)[:200])
        sys.exit('Let\'s Encrypt%s: %s' % (' (staging)' if a.staging else '', e))
    if a.staging:
        # a staging certificate is untrusted and stored aside: do not mark the real one ok or hand it to the cores
        print('staging certificate obtained (test only; nothing was changed)')
        return
    if a.proxy and a.save:
        db.set_settings(acme_proxy=a.proxy.strip())
        print('certificate proxy saved: renewals use %s from now on' % a.proxy.strip())
    db.set_settings(cert_status='ok')
    if certs.current(host) != before:
        print('changed:', cores.apply() or 'nothing')       # other certificate files: the configs change
    else:
        # same files, new certificate: Hysteria and sing-box reload it on their next handshakes (see
        # jobs.Scheduler's renewal), so no restart that would drop every connection
        print('certificate renewed; Hysteria and TUIC load it on their next handshakes')


def cmd_doctor(a):
    res = doctor.run_all()
    print(doctor.dump(res) if a.json else doctor.report_text(res))
    sys.exit(1 if any(r['ok'] is False for r in res) else 0)


def cmd_fix(a):
    """The health check's automatic repairs (what the panel's "Fix all" does), then the check again."""
    acts = sorted({r['repair'] for r in doctor.run_all() if r.get('repair')})
    if not a.all:
        acts = [x for x in acts if x not in ('reinstall', 'camouflage')]
    if not acts:
        print('nothing to fix automatically')
        return
    done, failed = doctor.carry_out([x for x in acts if x != 'clock'], db.settings(), jobs.log,
                                    lambda force=False: cores.apply(force=force), _cert_now)
    if 'clock' in acts:
        doctor.fix_clock(print)           # the panel does this in the background; here wait for it
        done.append('clock')
    print('fixed: %s' % (', '.join(done) or '-'))
    for k, why in failed.items():
        print('not fixed: %s (%s)' % (k, why))
    print('run  vps2vpn doctor  to see the result')


def _cert_now(s):
    try:
        certs.issue(s['domain'] or s['public_host'], s['acme_email'], proxy=s.get('acme_proxy') or 'auto')
        db.set_settings(cert_status='ok')
    except Exception as e:
        db.set_settings(cert_status='failed: %s' % str(e)[:200])
        print("Let's Encrypt: %s" % e)
    return True


def cmd_upgrade(a):
    """The panel's "Upgrade" from the command line: newest release, verified, in its own systemd unit."""
    from . import upgrade
    if a.status:
        from . import upgradeall
        run = upgradeall.state()
        print(json.dumps({'upgrade': upgrade.status(db.settings()), 'all': run}, indent=2, ensure_ascii=False))
        return
    try:
        st = upgrade.check(print)
    except (OSError, ValueError) as e:
        sys.exit('GitHub cannot be reached: %s' % e)
    if a.all:
        from . import upgradeall
        ok, why = upgradeall.start(db.settings(), print, why='command line')
        if why == 'up_to_date':
            print('every server runs vps2vpn %s, the newest version' % st['latest'])
            return
        if not ok:
            sys.exit('upgrade did not start: %s' % why)
        print('the panel carries on with the joined servers one by one and sends the result on Telegram;')
        print('progress: Health & upkeep in the panel, or  vps2vpn upgrade --status')
        return
    if not upgrade.newer(st['latest']) and not a.reinstall:
        print('vps2vpn %s is the newest version' % VERSION)
        return
    ok, why = upgrade.start(db.settings(), print, reinstall=a.reinstall, why='command line')
    if not ok:
        sys.exit('upgrade did not start: %s' % why)
    print('follow it with:  tail -f %s' % upgrade.LOG)


def cmd_bench(a):
    from . import bench
    print('server: %s' % bench.server_info())
    r = bench.run(None, a.quick)
    print(bench.table([('this server -> internet', r)]))
    print('\nThis is the most the server itself can do; speeds through the VPN cannot be higher.')


def cmd_server_via(a):
    """Show or set the SSH forward a joined server's panel is reached through (as add-server --via)."""
    from . import cluster
    servers = db.settings()['servers']
    hit = [x for x in servers if a.server in (str(x['id']), x['name'])]
    if len(hit) != 1:
        sys.exit('no single joined server is called %r; joined: %s / 找不到这台服务器'
                 % (a.server, ', '.join('%s (%s)' % (x['name'], x['id']) for x in servers) or 'none'))
    x = hit[0]
    if a.via is None:
        print(cluster.via_of(x) or 'reached at its own address / 直接连它自己的地址')
        return
    try:
        cluster.update_server(x['id'], via='' if a.via in ('', 'off', 'none') else a.via)
    except ValueError as e:
        sys.exit(str(e))
    now = [y for y in db.settings()['servers'] if y['id'] == x['id']][0]
    print('%s: %s' % (now['name'], cluster.via_of(now) or 'its own address / 直接连它自己的地址'))


def cmd_add_server(a):
    """The panel's "Add server" from the command line: paste the other server's join code."""
    from . import cluster
    rate = None
    if a.rate is not None:
        if not db.valid_rate(a.rate):
            sys.exit('--rate must be 0-100 / 倍率必须在 0-100 之间')
        rate = float(a.rate)
    try:
        server = cluster.add_server(a.code, a.name or '', a.via or '')
    except (ValueError, cluster.SyncError) as e:
        sys.exit('could not add the server / 加入失败: %s' % e)
    if rate is not None:
        cluster.update_server(server['id'], rate=rate)
    print('added %s (id %s%s); its accounts are set up within a minute'
          % (server['name'], server['id'], ', rate x%g' % rate if rate is not None else ''))


def cmd_invite_server(a):
    """On the main server: the one line that installs a new server and adds it here (joining.py)."""
    from . import joining
    s = db.settings()
    if s['node_master']:
        sys.exit('this server is managed by %s: make the invitation there' % s['node_master'])
    host = s['domain'] or s['public_host']
    h = '[%s]' % host if ':' in host else host
    code, cmd, exp = joining.make_invite(s, 'https://%s:%d' % (h, s['panel_port']), a.name or '')
    print('Run this on the new server (valid 24 hours, once) / 在新服务器上运行（24 小时内有效，只能用一次）：')
    print()
    print(cmd)


def cmd_join_main(a):
    """On a new server (install.sh with V2V_JOIN): finish its setup and join the main server of the invitation."""
    from . import joining
    try:
        inv = joining.parse(a.code)
    except ValueError as e:
        sys.exit(str(e))
    s = db.settings()
    if s['servers']:
        sys.exit('this server is a main server with servers of its own; it does not join another one')
    login = None
    if not s['setup_done']:
        ai = None
        try:
            from . import aicheck
            ai = aicheck.run()           # names the server after its place ("东京"), as the one-click deployer does
        except Exception:
            ai = None
        login = quick_setup(ai, first_user=False)
        print('changed:', cores.apply(force=True) or 'nothing')
    joining.start(a.code)
    host = urllib.parse.urlsplit(inv['url']).hostname
    print('joining the main server %s / 正在加入主服务器 %s' % (host, host))
    state = 'waiting'
    until = time.time() + max(0, a.wait)
    while True:
        state = joining.step(print)
        if state != 'waiting' or time.time() >= until:
            break
        time.sleep(10)
    st = joining.status()
    s = db.settings()
    if login:
        print()
        print('This server\'s own panel / 这台服务器自己的面板: %s' % panel_url(s))
        print('  admin / 管理员: %s   password / 密码: %s   (shown once / 只显示这一次)' % (login['admin_user'], login['admin_password']))
    print()
    if state == 'joined':
        print('Joined: its entries are in everyone\'s subscription within a minute.')
        print('已加入主服务器（显示为「%s」）：一分钟内大家的订阅里就有这台的节点。' % (st['joined'] or {}).get('name', ''))
        return
    if state == 'failed':
        sys.exit('could not join / 没能加入: %s' % (st['joined'] or {}).get('error', ''))
    ports = '  '.join('%s/%s' % (p, t) for t, p in system.needed_ports(s))
    print('The main server cannot reach this one yet (%s).' % ((st['pending'] or {}).get('error') or 'no answer'))
    print('主服务器暂时无法连接这台。请在云服务商的防火墙 / 安全组放行这些端口：')
    print('  ' + ports)
    print('Once they are open this server joins by itself (it keeps trying for 24 hours); nothing else to run.')
    print('放行后这台会自己加入（24 小时内每分钟试一次），不用再运行任何命令。')


def cmd_move_ticket(a):
    """On the old main server: the one line that moves everything to a new machine (moving.py)."""
    from . import moving
    s = db.settings()
    host = s['domain'] or s['public_host']
    h = '[%s]' % host if ':' in host else host
    code, cmd, exp = moving.make_ticket(s, 'https://%s:%d' % (h, s['panel_port']))
    print('Run this on the NEW server (valid 2 hours, once). It copies everything from this one.')
    print('在新服务器上运行（2 小时内有效，只能用一次），它会把这台的一切搬过去：')
    print()
    print(cmd)


def cmd_move_from(a):
    """On a new server (install.sh with V2V_MOVE): take over everything from the old main server."""
    from . import moving
    try:
        t = moving.parse(a.code)
    except ValueError as e:
        sys.exit(str(e))
    s = db.settings()
    if s['setup_done'] and (db.users() or s['servers']) and not a.force:
        sys.exit('this server already has accounts or servers; a move replaces all of them (add --force to go on)')
    moving.start(a.code)
    host = urllib.parse.urlsplit(t['url']).hostname
    print('copying everything from %s / 正在从 %s 搬过来…' % (host, host))
    until = time.time() + max(30, a.wait)
    st = moving.status()
    while st['pending'] and time.time() < until:
        time.sleep(3)                    # the panel does it (moving.step): the restore belongs in its process
        st = moving.status()
    done = st['done'] or {}
    s = db.settings()
    if st['pending']:
        sys.exit('not done yet (%s); the panel keeps trying until the ticket expires. Check: vps2vpn info'
                 % (st['pending'].get('error') or 'waiting'))
    if not done.get('ok'):
        sys.exit('the move did not work / 搬家没成功: %s' % done.get('error', ''))
    print()
    print('Moved: %d accounts, %d joined servers. The admin login is the old one.' % (done['users'], done['servers']))
    print('搬好了：%d 个账号、%d 台子服务器。管理员账号和密码和旧服务器一样。' % (done['users'], done['servers']))
    print('Panel / 面板: %s' % panel_url(s))
    print()
    if s['domain']:
        print('Now point %s to this server (%s) in your DNS. The certificate is requested as soon as it does.' % (s['domain'], s['public_host']))
        print('现在去域名解析把 %s 改成这台的地址 %s，改好后证书会自动申请。等大家都连上这台再关旧服务器。' % (s['domain'], s['public_host']))
    else:
        print('Keep the old server on for now: it sends everyone\'s apps here. Its panel shows how many still come;')
        print('switch it off once that is 0. Tip: a domain makes the next move invisible to everyone.')
        print('旧服务器先别关：它会把大家的 App 转到这台。旧面板上会显示还有几个人从旧地址来，变成 0 再关。')
        print('建议绑一个域名，以后再搬家大家都不用做任何事。')


def cmd_backup(a):
    print(jobs.backup())


def cmd_version(a):
    print('vps2vpn %s' % VERSION)


def cmd_sysctl(a):
    print(system.sysctl_text())


def main(argv=None):
    p = argparse.ArgumentParser(prog='vps2vpn', description='vps2vpn %s' % VERSION)
    p.add_argument('--version', action='version', version='vps2vpn %s' % VERSION)
    sub = p.add_subparsers(dest='cmd', required=True)
    x = sub.add_parser('init', help='prepare a fresh install (used by install.sh)')
    x.add_argument('--port', type=int, default=0)
    x.add_argument('--acme', action='store_true', help='try a Let\'s Encrypt certificate right away')
    x.add_argument('--auto', action='store_true', help='finish setup without the web wizard and print the login')
    x.add_argument('--from', dest='from_version', default='', help='the version this upgrade replaces (install.sh)')
    x.set_defaults(fn=cmd_init)
    x = sub.add_parser('serve', help='run the panel')
    x.add_argument('--port', type=int, default=0)
    x.set_defaults(fn=cmd_serve)
    x = sub.add_parser('apply', help='rewrite core configs and restart what changed')
    x.add_argument('--force', action='store_true', help='restart every core')
    x.add_argument('--restart', metavar='CORES', default='',
                   help='also restart these cores (xray, hysteria, tuic; comma or space separated)')
    x.set_defaults(fn=cmd_apply)
    sub.add_parser('info', help='show the panel link and status').set_defaults(fn=cmd_info)
    x = sub.add_parser('reset-password', help='set a new admin password')
    x.add_argument('--username')
    x.add_argument('--password')
    x.set_defaults(fn=cmd_reset_password)
    sub.add_parser('disable-2fa', help='turn off two-step sign-in (lost authenticator)').set_defaults(fn=cmd_disable_2fa)
    sub.add_parser('rules', help='refresh the routing rule mirror').set_defaults(fn=cmd_rules)
    x = sub.add_parser('cert', help='get a Let\'s Encrypt certificate now')
    x.add_argument('--staging', action='store_true')
    x.add_argument('--proxy', default='', help='auto (default: direct, else a local WARP proxy), direct, '
                   'or http://host:port to reach Let\'s Encrypt through')
    x.add_argument('--save', action='store_true', help='keep --proxy for automatic renewals once it worked')
    x.set_defaults(fn=cmd_cert)
    x = sub.add_parser('doctor', help='check everything and say how to fix problems')
    x.add_argument('--json', action='store_true')
    x.set_defaults(fn=cmd_doctor)
    x = sub.add_parser('fix', help='repair what the health check found (as the panel\'s "Fix all")')
    x.add_argument('--all', action='store_true', help='also reinstall / pick a new camouflage site when needed')
    x.set_defaults(fn=cmd_fix)
    x = sub.add_parser('invite-server', help='print the one command that installs a new server and adds it here')
    x.add_argument('--name', default='', help='its name in the subscriptions (default: its place, e.g. Tokyo)')
    x.set_defaults(fn=cmd_invite_server)
    x = sub.add_parser('join-main', help='finish setup and join the main server of a one-command invitation (install.sh)')
    x.add_argument('code')
    x.add_argument('--wait', type=int, default=60, help='seconds to keep trying here (the panel goes on for 24 hours)')
    x.set_defaults(fn=cmd_join_main)
    x = sub.add_parser('move-ticket', help='print the one command that moves this main server to a new machine')
    x.set_defaults(fn=cmd_move_ticket)
    x = sub.add_parser('move-from', help='take over everything from the old main server of a move ticket (install.sh)')
    x.add_argument('code')
    x.add_argument('--wait', type=int, default=300)
    x.add_argument('--force', action='store_true', help='also when this server already has accounts')
    x.set_defaults(fn=cmd_move_from)
    x = sub.add_parser('upgrade', help='install the newest release (verified), as the panel\'s Upgrade button')
    x.add_argument('--reinstall', action='store_true', help='also when this is the newest version')
    x.add_argument('--all', action='store_true', help='this server, then each joined server in turn (stops at the first failure)')
    x.add_argument('--status', action='store_true', help='show the current or last upgrade, as JSON')
    x.set_defaults(fn=cmd_upgrade)
    x = sub.add_parser('bench', help='measure this server\'s own speed to the internet')
    x.add_argument('--quick', action='store_true')
    x.set_defaults(fn=cmd_bench)
    x = sub.add_parser('add-server', help='join another server to this one with its join code (as the panel\'s Servers page)')
    x.add_argument('code', help='the join code shown on the other server\'s Servers page (v2v1....)')
    x.add_argument('--name', help='name shown in apps (default: the other server\'s own name)')
    x.add_argument('--rate', type=float, help='traffic rate: 2 counts its traffic twice')
    x.add_argument('--via', help='reach it through an SSH forward on this machine, e.g. 127.0.0.1:42001 '
                                 '(ssh -N -L 127.0.0.1:42001:127.0.0.1:<its panel port> <it>): its panel port '
                                 'then needs no opening in a cloud firewall')
    x.set_defaults(fn=cmd_add_server)
    x = sub.add_parser('server-via', help='show or set the SSH forward a joined server\'s panel is reached through')
    x.add_argument('server', help='the joined server\'s name or id (as on the Servers page)')
    x.add_argument('via', nargs='?', help='127.0.0.1:PORT of an ssh -L forward to its panel; "off" to dial it directly')
    x.set_defaults(fn=cmd_server_via)
    sub.add_parser('backup', help='write a backup to /var/lib/vps2vpn/backups now').set_defaults(fn=cmd_backup)
    sub.add_parser('sysctl', help='print the kernel tuning this machine would get').set_defaults(fn=cmd_sysctl)
    sub.add_parser('version', help='print the installed version').set_defaults(fn=cmd_version)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == '__main__':
    main()
