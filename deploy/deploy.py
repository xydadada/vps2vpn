"""vps2vpn one-click deployer - runs on YOUR computer, installs vps2vpn on your VPS over SSH.

    Windows: double-click deploy-windows.bat      macOS / Linux: python3 deploy/deploy.py

A page opens in your browser. Type the server's IP, drop in the SSH key file you got from your
provider (or type the root password), click Deploy. Everything else is automatic: the installer
creates the admin login and your first account, this tool checks the cloud firewall from the
outside, and (if you choose) adds the new server to one you deployed before. Nothing is installed
on your computer; it only uses the `ssh` program that Windows 10+, macOS and Linux already have.

The admin login of each server is saved only on this computer, in ~/vps2vpn/<server>.json.

Headless (testing):  python3 deploy/deploy.py --headless HOST KEYFILE [USER] [--main MAIN_HOST]
"""
import base64
import glob
import hashlib
import http.client
import http.server
import io
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WORK = None
TOKEN = secrets.token_urlsafe(16)          # only the browser tab we open can use this local page
DEFAULT_RECORDS = os.path.join(os.path.expanduser('~'), 'vps2vpn')
RECORDS = os.environ.get('V2V_RECORDS') or DEFAULT_RECORDS
JOBS = {}
# the whole remote install (upload, packages, cores); it normally takes 1-3 minutes, a slow VPS ten


def _deadline(text, default=30 * 60):
    """V2V_INSTALL_DEADLINE in seconds; anything but a positive whole number means the default (as in the other deployers)."""
    text = (text or '').strip()
    return int(text) if re.fullmatch(r'\d{1,6}', text) and int(text) > 0 else default


INSTALL_DEADLINE = _deadline(os.environ.get('V2V_INSTALL_DEADLINE'))


def work_dir():
    """Lazily create the temporary work directory on first use (never at import time)."""
    global WORK
    if not WORK or not os.path.isdir(WORK):
        candidate = tempfile.mkdtemp(prefix='vps2vpn-deploy-')
        try:
            restrict(candidate)
        except BaseException:
            shutil.rmtree(candidate, ignore_errors=True)
            raise
        WORK = candidate
    return WORK


def package():
    """The panel code and installer, packed for upload."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        tar.add(os.path.join(REPO, 'install.sh'), arcname='install.sh')
        for root, dirs, files in os.walk(os.path.join(REPO, 'vps2vpn')):
            # ._name: macOS metadata (AppleDouble) next to files unzipped from a download; not Python
            dirs[:] = [d for d in dirs if d != '__pycache__' and not d.startswith('._')]
            for f in files:
                if f.startswith('._') or f.endswith('.pyc'):
                    continue
                p = os.path.join(root, f)
                tar.add(p, arcname=os.path.relpath(p, REPO).replace(os.sep, '/'))
    return buf.getvalue()


# --- saved servers (only on this computer) ---------------------------------------------------
def _split_record_key(host, port=None):
    if port is not None:
        return host, int(port or 22)
    if '__' in host:
        h, p = host.rsplit('__', 1)
        if p.isdigit() and 1 <= int(p) <= 65535:
            return h, int(p)
    return host, 22


def record_key(host, port=22):
    p = int(port or 22)
    return host if p == 22 else '%s__%d' % (host, p)


def record_path(host, port=None):
    h, p = _split_record_key(host, port)
    return os.path.join(RECORDS, re.sub(r'[^A-Za-z0-9._-]', '_', record_key(h, p)) + '.json')


def load_record(host, port=None):
    try:
        with open(record_path(host, port), encoding='utf-8') as f:
            record = json.load(f)
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def load_records():
    out = []
    for p in sorted(glob.glob(os.path.join(RECORDS, '*.json'))):
        try:
            with open(p, encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get('host'), str) and d['host']:
                out.append(d)
        except (OSError, ValueError):
            pass
    return out


LINK_SCHEMES = ('vps2vpn', 'clash', 'hiddify', 'sing-box', 'shadowrocket')
DEFAULT_SAFE_SCHEMES = ('https', 'http') + LINK_SCHEMES


def safe_url(url, schemes=None, host=None):
    """Validate a URL before opening or requesting it."""
    if schemes is None:
        schemes = DEFAULT_SAFE_SCHEMES
    if not isinstance(url, str) or not url or url.startswith('-'):
        return ''
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        return ''
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return ''
    if u.scheme.lower() not in schemes:
        return ''
    if u.scheme.lower() in ('http', 'https') and not u.hostname:
        return ''
    if host and u.hostname and u.hostname.lower() != host.lower():
        return ''
    return url


def records_dir():
    """Make sure the records folder exists. Only a folder this program creates, or its own default ~/vps2vpn,
    gets this-user-only permissions: a V2V_RECORDS folder that already exists may be shared, and its permissions
    are not ours to change (#341). The record files inside are still made private one by one."""
    try:
        os.makedirs(RECORDS)
        created = True
    except FileExistsError:
        created = False
    if created or os.path.normcase(os.path.abspath(RECORDS)) == os.path.normcase(os.path.abspath(DEFAULT_RECORDS)):
        restrict(RECORDS)


def save_record(host, rec, port=None):
    records_dir()
    if port is None and isinstance(rec, dict) and rec.get('ssh_port'):
        port = rec['ssh_port']
    p = record_path(host, port)
    fd, tmp = tempfile.mkstemp(dir=RECORDS, prefix='.tmp-')
    try:
        try:
            os.fchmod(fd, 0o600)
        except AttributeError:
            pass
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        restrict(p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return p


def merge_record(job, res):
    """Remember this server. An upgrade has no new password, so the one saved earlier is kept."""
    a = res.get('auto') or {}
    rec = load_record(job['host'], job.get('port', 22))
    rec.update({k: a[k] for k in ('panel', 'pin', 'join_code', 'name', 'user', 'sub_url', 'qr_url', 'links', 'checks', 'ai')
                if a.get(k) is not None})
    if rec.get('panel'):
        rec['panel'] = safe_url(rec['panel'], ('https',))
    if rec.get('sub_url'):
        rec['sub_url'] = safe_url(rec['sub_url'], ('http', 'https'))
    if rec.get('qr_url'):
        rec['qr_url'] = safe_url(rec['qr_url'], ('http', 'https'))
    if isinstance(rec.get('links'), dict):
        rec['links'] = {k: v for k, v in rec['links'].items() if safe_url(v, LINK_SCHEMES)}
    if a.get('admin_password'):
        rec.update(admin_user=a.get('admin_user', 'admin'), admin_password=a['admin_password'])
    rec.update(host=job['host'], ssh_user=job['user'], ssh_port=job['port'], cloud=res.get('cloud', ''),
               cloud_firewall=res.get('cloud_firewall', ''), updated=time.strftime('%Y-%m-%d %H:%M'),
               说明='vps2vpn 一键部署工具保存的登录信息。只在你自己的电脑上，不要发给别人。')
    return rec


# --- firewall check from the outside ---------------------------------------------------------
def tcp_open(host, port, timeout=5):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def quic_probe(host, port, timeout=3.0):
    """A QUIC packet with an unknown version: Hysteria 2 and TUIC answer with 'version negotiation',
    so an answer proves the UDP port is open all the way through the cloud firewall."""
    pkt = bytes([0xC3]) + b'\x1a\x2a\x3a\x4a' + b'\x08' + os.urandom(8) + b'\x08' + os.urandom(8)
    pkt += b'\x00' * (1200 - len(pkt))
    try:
        infos = socket.getaddrinfo(host, int(port), 0, socket.SOCK_DGRAM)
    except (OSError, ValueError):
        return False
    for fam, socktype, proto, _, addr in infos:
        try:
            with socket.socket(fam, socktype, proto) as s:
                s.settimeout(timeout)
                for _ in range(2):
                    try:
                        s.sendto(pkt, addr)
                        d, _ = s.recvfrom(2048)
                        if len(d) >= 7 and d[0] & 0x80 and d[1:5] == b'\0\0\0\0':
                            return True
                    except socket.timeout:
                        continue
                    except OSError:
                        break
        except OSError:
            continue
    return False


def check_ports(host, checks, tries=3):
    """[{proto, port, name, ok}]. Retries a few times: the services were only just started."""
    out = []
    for c in checks or []:
        if not isinstance(c, (list, tuple)) or len(c) < 3:
            continue
        proto = str(c[0]).lower()
        if proto not in ('tcp', 'udp'):
            continue
        try:
            port = int(c[1])
        except (TypeError, ValueError):
            continue
        if not 1 <= port <= 65535:
            continue
        out.append({'proto': proto, 'port': port, 'name': str(c[2]), 'ok': False})
    if not out:
        return out
    for i in range(tries):
        todo = [c for c in out if not c['ok']]
        threads = []
        for c in todo:
            def run(c=c):
                c['ok'] = tcp_open(host, c['port']) if c['proto'] == 'tcp' else quic_probe(host, c['port'])
            t = threading.Thread(target=run)
            t.start()
            threads.append(t)
        for t in threads:
            t.join()
        if all(c['ok'] for c in out):
            break
        if i < tries - 1:
            time.sleep(4)
    return out


# --- the VPN app on this computer ----------------------------------------------------------
CLIENTS = [('vps2vpn', 'vps2vpn'), ('clash-verge', 'Clash Verge'), ('clash verge', 'Clash Verge'), ('flclash', 'FlClash'),
           ('mihomo', 'Mihomo Party'), ('nyanpasu', 'Clash Nyanpasu'), ('clash for windows', 'Clash for Windows'),
           ('clashx', 'ClashX'), ('stash', 'Stash'), ('hiddify', 'Hiddify'), ('sing-box', 'sing-box')]
LINK_FOR = {'vps2vpn': 'vps2vpn', 'clash': 'clash', 'hiddify': 'hiddify', 'sing-box': 'singbox'}
MAC_APPS = [('vps2vpn.app', 'vps2vpn'), ('Clash Verge.app', 'clash'), ('FlClash.app', 'clash'), ('Mihomo Party.app', 'clash'),
            ('Clash Nyanpasu.app', 'clash'), ('ClashX Meta.app', 'clash'), ('ClashX.app', 'clash'), ('Stash.app', 'clash'),
            ('Hiddify.app', 'hiddify'), ('SFM.app', 'sing-box')]
# our own client is Windows only for now; Mac users get Clash Verge Rev, which imports the same clash:// link
CLIENT_DOWNLOAD = 'https://github.com/xydadada/vps2vpn-client/releases/latest'
MAC_DOWNLOAD = 'https://github.com/clash-verge-rev/clash-verge-rev/releases/latest'


def client_download():
    """(url, how to pick the file) for the app we recommend on this computer."""
    if sys.platform == 'darwin':
        return MAC_DOWNLOAD, '推荐装免费开源的 Clash Verge Rev（下载 .dmg）。'
    return CLIENT_DOWNLOAD, ('推荐装 vps2vpn 客户端（免费，下载名字里带 setup 的 .exe），'
                             '能直接看到剩余流量、到期时间和 AI 可用情况。')


def client_name(path):
    low = os.path.basename(path).lower()
    for k, name in CLIENTS:
        if k in low:
            return name
    return os.path.splitext(os.path.basename(path))[0] or 'VPN 软件'


def detect_client():
    """Which installed app opens vps2vpn:// or clash:// (or hiddify:// / sing-box://) links. Read-only. {'name', 'link'} or None."""
    if os.name == 'nt':
        import winreg
        for scheme in ('vps2vpn', 'clash', 'hiddify', 'sing-box'):
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, r'Software\Classes\%s\shell\open\command' % scheme) as k:
                        cmd = winreg.QueryValue(k, None)
                except OSError:
                    continue
                m = re.match(r'\s*"?([^"]+?\.exe)', cmd or '', re.I)
                if m and os.path.exists(m.group(1)):
                    return {'name': client_name(m.group(1)), 'link': LINK_FOR[scheme]}
        return None
    if sys.platform == 'darwin':
        for app, scheme in MAC_APPS:
            for d in ('/Applications', os.path.expanduser('~/Applications')):
                if os.path.isdir(os.path.join(d, app)):
                    return {'name': app[:-4], 'link': LINK_FOR[scheme]}
        return None
    for scheme in ('vps2vpn', 'clash', 'hiddify', 'sing-box'):
        try:
            r = subprocess.run(['xdg-mime', 'query', 'default', 'x-scheme-handler/' + scheme], capture_output=True,
                               text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return None
        if r.stdout.strip():
            return {'name': client_name(r.stdout.strip()), 'link': LINK_FOR[scheme]}
    return None


def open_link(url, schemes=LINK_SCHEMES):
    url = safe_url(url, schemes)
    if not url:
        raise ValueError('unsafe url')
    if os.name == 'nt':
        os.startfile(url)
    else:
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', url], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


def auto_import(job):
    """Hand the subscription to the VPN app: it starts and asks once to add the profile (routing rules included)."""
    rec = job['rec']
    if job.get('imported') or rec.get('main') or not rec.get('links'):
        return
    c = job.get('client')
    if not c:
        return
    if job.get('no_import'):
        return
    links = rec.get('links') or {}
    raw = links.get(c['link']) or (links.get('clash') if c['link'] == 'vps2vpn' else '')
    link = safe_url(raw, LINK_SCHEMES)
    if not link:
        return
    try:
        open_link(link, LINK_SCHEMES)
        job['imported'] = True
    except (OSError, ValueError, KeyError):
        pass


# --- adding a server to one deployed before ------------------------------------------------
class PanelError(RuntimeError):
    pass


def panel_call(rec, path, body, cookie=''):
    """POST to a saved server's panel API over HTTPS. The certificate must be the one saved when it was
    deployed, or one any browser trusts (it may have switched to Let's Encrypt since)."""
    panel = safe_url(rec.get('panel'), ('https',))
    if not panel:
        raise PanelError('主服务器的面板地址无效。')
    url = urllib.parse.urlsplit(panel)
    attempts = ('pin', 'public') if rec.get('pin') else ('public',)
    for attempt in attempts:
        ctx = ssl.create_default_context()
        if attempt == 'pin':
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(url.hostname, url.port or 443, context=ctx, timeout=30)
        try:
            conn.connect()
            if attempt == 'pin' and hashlib.sha256(conn.sock.getpeercert(True)).hexdigest() != rec['pin']:
                continue
            h = {'Content-Type': 'application/json', 'X-V2V': '1'}
            if cookie:
                h['Cookie'] = cookie
            conn.request('POST', url.path.rstrip('/') + '/api/' + path, body=json.dumps(body).encode(), headers=h)
            r = conn.getresponse()
            data = r.read(1 << 20)
            try:
                j = json.loads(data or b'{}')
            except ValueError:
                j = {}
            return r.status, j, (r.getheader('Set-Cookie') or '').split(';')[0]
        except ssl.SSLError:
            if attempt == 'public':
                raise PanelError('主服务器的证书和部署时记下的不一样，为了安全没有继续。')
        except OSError as e:
            raise PanelError('连不上主服务器的面板（%s）。' % e)
        finally:
            conn.close()
    raise PanelError('主服务器的证书和部署时记下的不一样，为了安全没有继续。')


def join_main(main, rec, name):
    """Log in to the main server's panel and paste this server's join code there."""
    if not main.get('admin_password'):
        raise PanelError('没有保存主服务器的面板密码。')
    st, j, cookie = panel_call(main, 'login', {'username': main.get('admin_user', 'admin'),
                                               'password': main['admin_password']})
    if st == 403 and j.get('error') == 'totp_required':
        return 'totp'
    if st != 200 or not cookie:
        raise PanelError('登录主服务器失败：%s（如果你改过面板密码，请到主面板手动粘贴加入码）' % (j.get('error') or st))
    st, j, _ = panel_call(main, 'servers', {'code': rec['join_code'], 'name': name}, cookie)
    if st == 200 or 'already added' in str(j.get('error', '')):
        return 'ok'
    raise PanelError('主服务器没能加上这台：%s' % (j.get('error') or st))


# --- ssh ---------------------------------------------------------------------------------------
# Unpack the upload and run its installer as root. Minimal RHEL images lack tar, so install it first if missing.
# CR characters are taken out of install.sh first: a Git checkout with core.autocrlf (Git for Windows' default) has
# CRLF line ends, and bash stops at "set -euo pipefail\r". deploy.ps1 and deploy-mac.command send the same command.
def remote_install_cmd(user):
    sudo = '' if user == 'root' else 'sudo -n '
    run_as = '' if user == 'root' else 'sudo -n env '
    need_tar = ('command -v tar >/dev/null 2>&1 || '
                '{ if command -v dnf >/dev/null 2>&1; then %sdnf install -y -q tar </dev/null; '
                'elif command -v yum >/dev/null 2>&1; then %syum install -y -q tar </dev/null; fi; }' % (sudo, sudo))
    return ('set -e; T=$(mktemp -d); trap \'rm -rf "$T"\' EXIT; base64 -d > "$T/v.tgz"; %s; '
            'tar -xzf "$T/v.tgz" -C "$T"; tr -d \'\\r\' < "$T/install.sh" > "$T/i.sh"; '
            '%sV2V_AUTO=1 V2V_SRC="$T/v.tgz" bash "$T/i.sh" install' % (need_tar, run_as))


def installer_error(lines):
    """The installer's own last error (its die() prints "error: ..." and indents further lines by two spaces),
    so the page can say what went wrong instead of only pointing at the log."""
    block, open_ = [], False
    for line in lines:
        line = re.sub(r'\x1b\[[0-9;]*m', '', line).rstrip()
        if line.startswith('error:'):
            block, open_ = [line[len('error:'):].strip()], True
        elif open_ and line.startswith('  ') and len(block) < 8:
            block.append(line.strip())
        else:
            open_ = False
    return '\n'.join(x for x in block if x)


SERVER_LOG = '/var/log/vps2vpn-install.log'     # install.sh keeps it, and keeps going, when the connection drops


def install_failed_msg(lines):
    """What the page says when the remote install did not finish."""
    why = installer_error(lines)
    msg = ('安装没有完成：%s\n' % why) if why else ''
    if 'newer than the' in why:         # the server already runs a newer version than this deploy tool carries
        msg += '→ 请下载最新的部署工具再运行。\n'
    return msg + '安装过程出错了，详情见上面的日志（服务器上也有一份：%s）。' % SERVER_LOG


def known_hosts_option(path):
    """-o value for a known_hosts file. ssh splits the value on spaces (it takes a list of files) and expands
    %-tokens in it, so "C:\\Users\\John Smith\\..." would otherwise become two files and the key is never kept."""
    return 'UserKnownHostsFile="%s"' % path.replace('%', '%%')


def known_host_name(host, port):
    """How ssh names the server in known_hosts (and what ssh-keygen -R wants)."""
    return host if int(port) == 22 else '[%s]:%d' % (host, int(port))


def ssh_base(job):
    records_dir()
    kh = os.path.join(RECORDS, 'known_hosts')     # persisted per user, separate from ~/.ssh
    # -F none: ignore the user's own ssh config (it may route through proxies or have bad permissions)
    cmd = [ssh_program() or 'ssh', '-F', 'none', '-p', str(job['port']), '-o', 'StrictHostKeyChecking=accept-new', '-o', known_hosts_option(kh),
           '-o', 'ConnectTimeout=15', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=8']
    env = dict(os.environ)
    if job.get('key'):
        cmd += ['-i', job['key'], '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes']
    elif job.get('password'):
        # ssh asks this helper for the password instead of the keyboard
        wdir = work_dir()
        tag = secrets.token_hex(6)
        reader = os.path.join(wdir, 'askpass-%s.py' % tag)
        fd = os.open(reader, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write('import os, sys\nsys.stdout.write(os.environ.get("V2V_PW", "") + "\\n")\n')
        restrict(reader)
        helper = os.path.join(wdir, ('askpass-%s.cmd' if os.name == 'nt' else 'askpass-%s.sh') % tag)
        fd = os.open(helper, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\r\n' if os.name == 'nt' else '\n') as f:
            if os.name == 'nt':
                f.write('@"%s" "%s"\n' % (sys.executable, reader))
            else:
                f.write('#!/bin/sh\nexec "%s" "%s"\n' % (sys.executable, reader))
        if os.name == 'nt':
            restrict(helper)
        else:
            os.chmod(helper, 0o700)
        job['_askpass'] = [reader, helper]
        env.update(SSH_ASKPASS=helper, SSH_ASKPASS_REQUIRE='force', DISPLAY=env.get('DISPLAY', ':0'),
                   V2V_PW=job['password'])
        cmd += ['-o', 'PreferredAuthentications=password,keyboard-interactive', '-o', 'NumberOfPasswordPrompts=1']
    cmd += ['--', '%s@%s' % (job['user'], job['host'])]
    return cmd, env


def probe(cmd, env, user):
    sudo = '' if user == 'root' else 'sudo -n '
    return subprocess.run(cmd + ['echo connected; uname -sm; %sid -u' % sudo], capture_output=True, text=True,
                          errors='replace', env=env, timeout=60, stdin=subprocess.DEVNULL)


def run_job(job):
    log = job['log']

    def say(line):
        log.append(line.rstrip())

    try:
        if not ssh_program():
            raise RuntimeError('这台电脑没有 ssh 程序。Windows 10/11：设置 > 应用 > 可选功能 > 添加“OpenSSH 客户端”。')
        if job.get('password') and not ssh_supports_askpass():
            raise RuntimeError(OLD_SSH_MSG)
        cmd, env = ssh_base(job)
        say('正在连接 %s（用户名 %s，SSH 端口 %d）…' % (job['host'], job['user'], job['port']))
        r = probe(cmd, env, job['user'])
        wanted = login_as_hint(r.stdout + r.stderr)
        if 'connected' not in r.stdout and wanted and wanted != job['user']:
            # e.g. AWS images: root's key only prints 'Please login as the user "ubuntu" rather than "root"'
            say('服务器要求用 %s 登录（不是 %s），正在换成 %s 重试…' % (wanted, job['user'], wanted))
            job['user'] = wanted
            cmd = cmd[:-1] + ['%s@%s' % (wanted, job['host'])]
            r = probe(cmd, env, wanted)
        if r.returncode != 0 or 'connected' not in r.stdout:
            msg = (r.stderr or r.stdout).strip()[-400:]
            wanted = login_as_hint(r.stdout + r.stderr)
            if wanted and wanted != job['user']:
                msg += '\n-> 服务器要求用 %s 登录：把用户名改成 %s 再试。' % (wanted, wanted)
            if 'Permission denied' in msg:
                msg += '\n-> 密钥或密码不对，或者用户名不对（亚马逊一般是 ubuntu / ec2-user / admin）。'
            if re.search(r'Connection (closed|reset)|kex_exchange_identification', msg):
                msg += ('\n-> 连接被断开了：检查 SSH 端口是否填对；服务器刚开机就等一两分钟再试；'
                        '电脑上开着 VPN 或代理软件（尤其是 TUN / 虚拟网卡模式）的话，先关掉再部署。')
            if 'Could not resolve' in msg:
                msg += '\n-> 服务器地址写错了：只填 IP（例如 203.0.113.10）或域名。'
            if 'timed out' in msg or 'Connection refused' in msg or 'No route to host' in msg or 'unreachable' in msg:
                msg += '\n-> 连不上服务器的 %s 端口。检查 IP 是否写对、服务器是否开机、云厂商防火墙是否放行 SSH。' % job['port']
            if 'sudo' in msg:
                msg += '\n-> 这个用户不能免密码使用 sudo，请改用 root 登录。'
            if 'IDENTIFICATION HAS CHANGED' in msg or 'Host key verification failed' in msg:
                msg += ('\n-> 这台服务器的身份和上次连接时不一样。如果你刚重装过系统或换了同一个 IP 的新服务器，这是正常的：'
                        '运行  ssh-keygen -R %s -f "%s"  后再部署一次。没有重装过就先别继续，可能有人在冒充你的服务器。'
                        % (known_host_name(job['host'], job['port']), os.path.join(RECORDS, 'known_hosts')))
            raise RuntimeError(msg)
        say(r.stdout.strip().replace('\n', ' | '))
        say('正在上传 vps2vpn 并在服务器上安装（大约 1-3 分钟）…')
        payload = base64.b64encode(package()) + b'\n'
        remote = remote_install_cmd(job['user'])
        p = subprocess.Popen(cmd + [remote], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=env)

        def feed():
            try:
                p.stdin.write(payload)
                p.stdin.close()
            except OSError:
                pass
        threading.Thread(target=feed, daemon=True).start()
        # SSH keepalives only notice a dead link. A server that still answers while the installer hangs (a stuck
        # package manager) would keep this loop reading forever, so the whole install has a deadline (#157).
        stalled = threading.Event()

        def stop_stalled():
            stalled.set()
            try:
                p.kill()
            except OSError:
                pass
        watchdog = threading.Timer(INSTALL_DEADLINE, stop_stalled)
        watchdog.daemon = True
        watchdog.start()
        res = None
        try:
            for raw in p.stdout:
                line = re.sub(r'\x1b\[[0-9;]*m', '', raw.decode('utf-8', 'replace'))
                if line.startswith('V2V_RESULT:'):          # holds the new admin password: never shown in the log
                    try:
                        res = json.loads(base64.b64decode(line.split(':', 1)[1].strip()))
                    except ValueError:
                        pass
                    continue
                say(line)
        finally:
            watchdog.cancel()
            try:
                p.stdout.close()
            except OSError:
                pass
        if stalled.is_set():
            p.wait(timeout=10)
            raise RuntimeError('安装超过 %d 分钟还没有结束，已断开本机的连接。服务器上的安装可能还在进行：'
                               '请等几分钟，再登录服务器运行  vps2vpn info  查看结果；不要马上重新部署。'
                               '安装日志在服务器的 %s。'
                               % (INSTALL_DEADLINE // 60, SERVER_LOG))
        try:
            p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=5)
            raise RuntimeError('安装进程超时未退出')
        if p.returncode != 0 or not res:
            raise RuntimeError(install_failed_msg(log))
        finish(job, res, say)
        job['state'] = 'done'
        say('安装完成。')
    except Exception as e:      # shown on the page
        job['state'] = 'error'
        job['error'] = str(e)
    finally:
        for path in ([job.get('key')] if job.get('key') else []) + list(job.get('_askpass') or []):
            try:
                os.unlink(path)
            except OSError:
                pass
        job.pop('password', None)


def finish(job, res, say):
    rec = merge_record(job, res)
    main = load_record(job['main']) if job.get('main') else {}
    my_key = record_key(job['host'], job['port'])
    if main and record_key(main['host'], main.get('ssh_port', 22)) != my_key:
        rec['main'] = record_key(main['host'], main.get('ssh_port', 22))
    job['record_file'] = save_record(job['host'], rec, job['port'])
    job['rec'] = rec
    for w in res.get('warnings') or []:
        say('! ' + w)
    try:
        job['client'] = detect_client()
    except Exception:       # never fail a finished install over this
        job['client'] = None
    say('正在从这台电脑检查服务器防火墙…')
    recheck(job)


def recheck(job):
    """Firewall check, then (once the panel port is reachable) the pending join to the main server."""
    rec = job['rec']
    job['ports'] = check_ports(job['host'], rec.get('checks') or [])
    panel_ports = [c for c in job['ports'] if c['name'] == '管理面板']
    panel_ok = bool(panel_ports) and all(c['ok'] for c in panel_ports)
    if panel_ok:            # the app downloads the subscription from the panel port
        auto_import(job)
    if rec.get('main') and job.get('join') != 'ok':
        if not panel_ok:
            job['join'], job['join_msg'] = 'wait', '先放行防火墙，再点“再检查一次”，会自动加入。'
        else:
            try:
                job['join'] = join_main(load_record(rec['main']), rec, rec.get('name') or job['host'])
                job['join_msg'] = ''
            except PanelError as e:
                job['join'], job['join_msg'] = 'fail', str(e)
    return job


def page_view(job):
    """What the page shows. The page is local and token-protected, so it may show the password."""
    out = {k: job.get(k) for k in ('state', 'log', 'error', 'ports', 'join', 'join_msg', 'record_file', 'client', 'imported')}
    out['download'], out['download_tip'] = client_download()
    out['link_key'] = 'clash' if sys.platform == 'darwin' else 'vps2vpn'     # our app opens vps2vpn:// links
    rec = job.get('rec') or {}
    out['rec'] = {k: rec.get(k) for k in ('host', 'panel', 'admin_user', 'admin_password', 'sub_url', 'qr_url',
                                          'links', 'join_code', 'main', 'cloud', 'cloud_firewall', 'ai', 'name')}
    return out


SHARED_STATIC = {'/static/style.css': 'text/css', '/static/kit.js': 'application/javascript'}

PAGE = r'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">
<title>vps2vpn 一键部署</title>
<link rel="stylesheet" href="/static/style.css?t=__TOKEN__">
<style>/* the panel's own design (vps2vpn/static/style.css) plus the few pieces only this page has */
[hidden]{display:none!important}
.login-card{max-width:440px}
.login-card .btn.sm{width:auto;margin-top:8px;padding:5px 10px;font-size:12px}
.login-card .row{gap:10px}.login-card .row>.field{flex:1;min-width:0}
#drop{border:1.5px dashed var(--line-2);border-radius:var(--r-sm);padding:20px 14px;text-align:center;cursor:pointer;font-size:13px;color:var(--text-2);background:var(--panel-2);transition:border-color .15s,background .15s}
#drop:hover,#drop.on{border-color:var(--accent);background:var(--accent-soft)}#drop b{color:var(--accent)}
#fname{font-size:12px;color:var(--ok);font-weight:700}#fname:not(:empty){margin-top:6px}
details>summary{cursor:pointer;font-size:12.5px;color:var(--muted);margin:2px 0 12px}
.mute{color:var(--muted)}.ok{color:var(--ok);font-weight:700}.bad{color:var(--danger);font-weight:700}.err{color:var(--danger)}
#out{margin-top:20px}#status{font-size:13px;font-weight:600}
#res{margin-top:22px;padding-top:20px;border-top:1px solid var(--line)}
#res h2{font-size:22px;font-weight:800;margin:0 0 8px}#res h3{font-size:13px;font-weight:700;margin:24px 0 8px}
#res p{font-size:13px;line-height:1.75;margin:6px 0}
#res .btn{width:auto;margin-top:0;padding:8px 14px;font-size:13px}
.note{background:var(--panel-2);border:1px solid var(--line);border-radius:var(--r-sm);padding:12px 14px;margin:10px 0;font-size:13px;line-height:1.75}
.btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.qrbox{display:flex;gap:14px;align-items:center;margin-top:14px;font-size:12.5px;line-height:1.7}.qrbox img{width:128px;height:128px;flex:none;background:#fff;border-radius:10px;padding:6px}
.chk{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid var(--line);font-size:13px}.chk:last-of-type{border:0}
.cred{display:grid;grid-template-columns:52px minmax(0,1fr) auto;gap:8px 10px;align-items:center;font-size:13px}.cred code{overflow-wrap:anywhere;font:12.5px var(--mono)}
.login-foot{line-height:1.7}
@media (min-width:821px){.login-art{position:sticky;top:0;height:100vh}}
</style></head><body>
<div class="login"><section class="login-art"><div class="brand"><span class="seal">V</span><div><b>vps2vpn</b><small>SELF-HOSTED VPN</small></div></div>
<div><h2>买好服务器，<br>点一下就是你的 VPN。</h2><p>填 IP、拖入密钥，剩下的全自动：装好三种线路、建好账号、从你电脑检查防火墙，再导入到电脑上的 VPN 软件。</p>
<div class="points"><span id="p1"></span><span id="p2"></span><span id="p3"></span></div></div><canvas id="lineArt" aria-hidden="true"></canvas></section>
<section class="login-form"><div class="login-card">
<div id="form"><div class="kicker">ONE-CLICK DEPLOY</div><h1>一键部署</h1><p class="intro">大约 1-3 分钟。密钥和密码只用这一次，用完立刻删除。</p>
<label class="field"><span>服务器 IP</span><input id="host" type="text" placeholder="例如 203.0.113.10" autocomplete="off">
<em>带用户名和端口也行，比如 ubuntu@203.0.113.10:2222；也可以直接粘贴云服务商给的整条 ssh 命令。</em></label>
<div class="field"><span>SSH 密钥文件</span><div id="drop">把密钥文件拖到这里，或<b>点击选择</b><div id="fname"></div></div>
<em>.pem / .key / id_ed25519 都可以</em><button type="button" id="clearKey" class="btn sm" hidden>清除已选密钥</button></div>
<input type="file" id="file" hidden>
<label class="field"><span>没有密钥文件？填服务器的 root 密码</span><input id="pw" type="password" autocomplete="off"></label>
<div id="mainbox" hidden><label class="field"><span>这台服务器怎么用</span><select id="main"></select>
<em>选“加到…下面”：两台共用同一套账号，你原来的订阅里会自动多出这台，不用重新导入。</em></label></div>
<details><summary>其它选项（一般不用改）</summary><div class="row">
<label class="field"><span>登录用户名</span><input id="user" type="text" value="root"></label><label class="field"><span>SSH 端口</span><input id="port" type="text" value="22"></label></div>
<p class="mute" style="font-size:12px;margin:0 0 6px">亚马逊 Lightsail/EC2 的用户名一般是 ubuntu、admin 或 ec2-user。</p></details>
<button id="go" class="btn primary">一键部署</button></div>
<div id="out" hidden><div id="status"></div><details id="logbox"><summary>安装日志</summary><pre id="log" class="log"></pre></details></div>
<div id="res" hidden></div>
<p class="login-foot">面板登录信息只保存在你这台电脑的用户文件夹里（vps2vpn 文件夹）。</p>
</div></section></div>
<script src="/static/kit.js?t=__TOKEN__"></script><script>
const T='__TOKEN__';let key=null,jobId='';const q=s=>document.querySelector(s);
const el=(tag,attrs,...kids)=>{const e=document.createElement(tag);for(const k in attrs||{}){if(k==='text')e.textContent=attrs[k];else if(k.startsWith('on'))e[k]=attrs[k];else e.setAttribute(k,attrs[k])}kids.filter(Boolean).forEach(c=>e.append(c));return e};
const LINK_SCHEMES=['vps2vpn','clash','hiddify','sing-box','shadowrocket'];
function safeHref(u,schemes){if(typeof u!=='string'||!u||/^-|[\x00-\x20\x7f]/.test(u))return '';try{const p=new URL(u);return schemes.includes(p.protocol.slice(0,-1).toLowerCase())?u:''}catch{return ''}}
const drop=q('#drop'),file=q('#file'),clearKey=q('#clearKey');
function take(f){if(!f)return;if(f.size>32768){alert('这不像密钥文件（太大了）');return}
 const r=new FileReader();r.onload=()=>{key=r.result;q('#fname').textContent='已选：'+f.name;clearKey.hidden=false;
 if(/\.pem$/i.test(f.name)&&/LightsailDefaultKey|ec2|aws/i.test(f.name)&&q('#user').value==='root'){q('#user').value='ubuntu'}};r.readAsText(f)}
clearKey.onclick=()=>{key=null;file.value='';q('#fname').textContent='';clearKey.hidden=true};
drop.onclick=()=>file.click();file.onchange=()=>take(file.files[0]);
['dragenter','dragover'].forEach(e=>drop.addEventListener(e,ev=>{ev.preventDefault();drop.classList.add('on')}));
['dragleave','drop'].forEach(e=>drop.addEventListener(e,ev=>{ev.preventDefault();drop.classList.remove('on')}));
drop.addEventListener('drop',ev=>take(ev.dataTransfer.files[0]));
(async()=>{try{const r=await fetch('/records?t='+T);if(!r.ok)return;const list=await r.json();if(!list.length)return;const s=q('#main');
 s.append(el('option',{value:'',text:'单独使用（第一台，或不想和别的服务器共用账号）'}));
 list.forEach(x=>{const lb=x.port&&x.port!==22?x.host+':'+x.port:x.host;const o=el('option',{value:x.key||x.host,text:'加到 '+lb+' 下面（共用账号和订阅）'+(x.can?'':' —— 没保存它的面板密码，不能自动加')});if(!x.can)o.disabled=true;s.append(o)});
 q('#mainbox').hidden=false}catch{}})();
function fallbackCopy(t,done){const a=document.createElement('textarea');a.value=t;a.style.position='fixed';a.style.opacity='0';document.body.append(a);a.select();try{document.execCommand('copy');done()}catch{}finally{a.remove()}}
function copy(t,b){const done=()=>{if(!b.dataset.orig)b.dataset.orig=b.textContent;b.textContent='已复制';clearTimeout(b._tm);b._tm=setTimeout(()=>{b.textContent=b.dataset.orig},1500)};
 if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t).then(done).catch(()=>fallbackCopy(t,done))}else fallbackCopy(t,done)}
function render(s){const r=s.rec||{},box=q('#res');box.hidden=false;box.replaceChildren();
 const blocked=(s.ports||[]).filter(c=>!c.ok).length;
 // "success" only when it can actually be used; a blocked firewall is the most common beginner trap
 box.append(el('h2',{text:blocked?'⚠️ 装好了，还差一步':'✅ 部署成功'}));
 if(blocked)box.append(el('p',{class:'bad',text:'现在还连不上：有 '+blocked+' 个端口被云服务商的防火墙挡住了。按下面「防火墙检查」里说的放行，再点「我已放行，再检查一次」。'}));
 if(r.main){const ml=(r.main||'').replace(/__(\d+)$/,':$1');const m={ok:['ok','已加入主服务器 '+ml+'：你在那边的订阅里会自动多出这台服务器（在 Clash / Shadowrocket 里点一下“更新订阅”）。'],
  totp:['bad','主服务器开了两步验证，没法自动加入。请打开主服务器面板 → 多服务器 → 粘贴下面的加入码。'],
  wait:['bad',s.join_msg],fail:['bad','没能自动加入主服务器：'+(s.join_msg||'')+' 你可以打开主服务器面板 → 多服务器 → 粘贴下面的加入码。']}[s.join]||['mute',''];
  box.append(el('p',{class:m[0],text:m[1]}));
  if(s.join==='totp'||s.join==='fail'){const b=el('button',{class:'btn',text:'复制加入码'});b.onclick=()=>copy(r.join_code,b);box.append(b)}}
 if(r.ai&&r.ai.summary){const a=r.ai;box.append(el('div',{class:'note'},el('b',{text:'AI 可用性（从服务器测试）：'+a.summary}),
  el('div',{class:'mute',text:[a.place,a.org,a.kind].filter(Boolean).join(' · ')}),...(a.advice||[]).map(x=>el('div',{text:x})),
  el('div',{class:'mute',style:'font-size:13px',text:'结果只作参考；以后可以在管理面板 →「体检与维护」里重新检测。'})))}
 const subUrl=safeHref(r.sub_url,['http','https']);
 if(!r.main&&subUrl){box.append(el('h3',{text:'① 把 VPN 装到你的设备上'}));
  const c=s.client;
  if(c&&s.imported)box.append(el('div',{class:'note'},el('b',{class:'ok',text:'检测到你电脑上的 '+c.name+'，已经自动打开它导入。'}),
   el('div',{text:'在它弹出的窗口点“确定/导入”，然后在软件里选中这个配置、打开“系统代理”开关就能用了。分流规则（国内网站直连、国外走代理）已经写好在里面，不用自己设置。'})));
  else if(c)box.append(el('p',{text:'检测到你电脑上的 '+c.name+'。防火墙放行后会自动导入，也可以直接点下面的按钮。'}));
  else{const dl=safeHref(s.download,['https']);box.append(el('div',{class:'note'},el('b',{text:'没检测到电脑上的 VPN 软件。'}),
   el('div',{text:(s.download_tip||'')+'装好后回来点下面的红色按钮，它会打开软件并导入。'}),
   dl?el('p',{style:'margin:10px 0 0'},el('a',{class:'btn',href:dl,target:'_blank',rel:'noopener noreferrer',text:'打开下载页'})):null))}
  const L=r.links||{};const b3=el('button',{class:'btn',text:'复制订阅链接'});b3.onclick=()=>copy(subUrl,b3);
  const mainLink=safeHref((c&&L[c.link])||L[s.link_key]||L.clash,LINK_SCHEMES),srLink=safeHref(L.shadowrocket_conf,LINK_SCHEMES);
  box.append(el('div',{class:'btns'},mainLink?el('a',{class:'btn primary',href:mainLink,text:c?(s.imported?'再导入一次到 ':'在 ')+c.name+(s.imported?'':' 中打开'):s.link_key==='vps2vpn'&&L.vps2vpn?'在 vps2vpn 客户端中打开':'一键导入（电脑）'}):null,
   srLink?el('a',{class:'btn',href:srLink,text:'导入到 Shadowrocket'}):null,b3));
  const qrSrc=safeHref(r.qr_url,['http','https']);
  box.append(el('div',{class:'qrbox'},qrSrc?el('img',{src:qrSrc,alt:'QR'}):null,el('div',{class:'mute',text:'手机打开 Shadowrocket 或 Clash，扫这个二维码就导入好了。电脑上没反应的话：先装好上面推荐的软件，再点上面的按钮；或者复制订阅链接，在软件里“新建订阅”粘贴。'})))}
 box.append(el('h3',{text:(r.main?'':'② ')+'防火墙检查（从你这台电脑测试）'}));
 const bad=(s.ports||[]).filter(c=>!c.ok);
 (s.ports||[]).forEach(c=>box.append(el('div',{class:'chk'},el('span',{text:c.name+'  '+c.proto.toUpperCase()+' '+c.port}),el('span',{class:c.ok?'ok':'bad',text:c.ok?'✓ 通了':'✗ 不通'}))));
 if(bad.length){box.append(el('div',{class:'note'},el('b',{text:'有端口被云服务商的防火墙挡住了。'}),el('div',{text:r.cloud_firewall?('这台在 '+r.cloud+' 上。'+r.cloud_firewall):'请到云服务商控制台的“防火墙 / 安全组”，仅为这台实例放行下列 TCP/UDP 端口，来源填 0.0.0.0/0（手机等设备会从各种网络连接）。'}),
  el('div',{class:'mute',text:'需要放行：'+bad.map(c=>c.proto.toUpperCase()+' '+c.port).join('、')})));
  const rb=el('button',{class:'btn primary',text:'我已放行，再检查一次'});rb.onclick=async()=>{rb.disabled=true;rb.textContent='正在检查…';
   try{const res=await fetch('/recheck?t='+T+'&id='+encodeURIComponent(jobId),{method:'POST'});if(!res.ok)throw new Error('HTTP '+res.status);const x=await res.json();render(x)}
   catch(e){rb.disabled=false;rb.textContent='我已放行，再检查一次';alert('检查失败：'+(e.message||e))}};box.append(el('p',{},rb))}
 else if(s.ports&&s.ports.length)box.append(el('p',{class:'ok',text:'全部通了，可以用了。'}));
 box.append(el('h3',{text:(r.main?'':'③ ')+'管理面板（加用户、看流量）'}));
 const panelUrl=safeHref(r.panel,['https']);
 if(panelUrl){const pw=r.admin_password||'';const pv=el('code',{text:pw?'••••••••••••':'（用你自己设置的密码）'});
  const show=el('button',{class:'btn',text:'显示'});show.onclick=()=>{pv.textContent=pv.textContent===pw?'••••••••••••':pw;show.textContent=pv.textContent===pw?'隐藏':'显示'};
  const cp=el('button',{class:'btn',text:'复制'});cp.onclick=()=>copy(pw,cp);const cu=el('button',{class:'btn',text:'打开'});cu.onclick=()=>window.open(panelUrl,'_blank','noopener,noreferrer');
  box.append(el('div',{class:'cred'},el('span',{class:'mute',text:'地址'}),el('code',{text:panelUrl}),cu,el('span',{class:'mute',text:'用户名'}),el('code',{text:r.admin_user||'admin'}),el('span'),
   el('span',{class:'mute',text:'密码'}),pv,pw?el('div',{class:'btns'},show,cp):el('span')));
  if(!pw)box.append(el('p',{class:'bad',style:'font-size:13px',text:NO_PW}));
  box.append(el('p',{class:'mute',style:'font-size:13px',text:'浏览器若提示“不安全”，点“高级 → 继续访问”即可（照样加密）。这些信息已保存在：'+(s.record_file||'')}))}
 box.append(el('h3',{text:'接下来可以做什么'}),el('div',{class:'mute'},...NEXT_STEPS.map(t=>el('div',{text:'· '+t}))))}
// the server was set up before (a deploy that was cut off, or the web wizard) and this computer has no password for it
const NO_PW='这台电脑上没有保存这台服务器的面板密码。忘了的话，登录服务器运行  sudo vps2vpn reset-password  设一个新密码。';
const NEXT_STEPS=['给家人朋友开账号：打开管理面板 →「使用者」添加，每人有自己的订阅链接、流量和到期时间。',
 '再加一台服务器：买好后再运行一次部署工具，在「这台服务器怎么用」里选「加到 … 下面」，大家的订阅里会自动多出它。',
 '以后想升级：再运行一次部署工具、填同一个 IP 就行，账号和设置都会保留。'];
q('#go').onclick=async()=>{
 const host=q('#host').value.trim();if(!host)return alert('先填服务器 IP');if(!key&&!q('#pw').value)return alert('拖入密钥文件，或者填密码');
 q('#go').disabled=true;q('#out').hidden=false;q('#res').hidden=true;q('#status').textContent='正在部署，大约 1-3 分钟，别关这个页面…';
 let r,j;try{r=await fetch('/start?t='+T,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({host,key,pw:q('#pw').value,user:q('#user').value.trim()||'root',port:q('#port').value.trim()||'22',main:q('#main').value||''})});
  j=await r.json()}catch(e){q('#status').replaceChildren(el('span',{class:'err',text:'无法连接本地部署服务：'+(e.message||e)}));q('#go').disabled=false;return}
 if(!r.ok){q('#status').replaceChildren(el('span',{class:'err',text:j.error||'启动失败'}));q('#go').disabled=false;return}
 jobId=j.id;
 const poll=async()=>{let s;try{const pr=await fetch('/job?t='+T+'&id='+encodeURIComponent(j.id));if(!pr.ok)throw new Error('HTTP '+pr.status);s=await pr.json()}catch(e){q('#status').replaceChildren(el('span',{class:'err',text:'获取进度失败：'+(e.message||e)}));q('#go').disabled=false;return}
  q('#log').textContent=(s.log||[]).join('\n');q('#log').scrollTop=1e9;
  if(s.state==='running')return setTimeout(poll,1000);q('#go').disabled=false;
  if(s.state==='done'){q('#status').textContent='部署完成。';render(s);q('#res').scrollIntoView({behavior:'smooth'})}
  else{q('#logbox').open=true;q('#status').replaceChildren(el('span',{class:'err',text:'失败：'+(s.error||'未知错误')}))}};poll()}

for(const [id,ic,tx] of [['p1','shield','自动装好 REALITY · Hysteria 2 · TUIC 三种线路'],['p2','bolt','从你电脑检查防火墙，挡住了告诉你怎么放行'],['p3','check','自动导入到电脑上的 VPN 软件，手机扫码就行']])q('#'+id).append(icon(ic),tx);
(()=>{const cv=q('#lineArt');Ticker.add({el:cv,tick(tm){const {ctx,w,h:hh}=setupCanvas(cv);ctx.clearRect(0,0,w,hh);
 [['#ff6b4a',.62],['#7b93ff',.74],['#3fe0c5',.86]].forEach(([c,y0],k)=>{const pts=[];for(let i=0;i<=40;i++)pts.push([i/40*w,hh*y0+Math.sin(i/6+k*2)*hh*.05]);
  ctx.strokeStyle=alpha(c,.35);ctx.lineWidth=2;ctx.beginPath();traceMonotone(ctx,pts,true);ctx.stroke();
  for(let j=0;j<5;j++){const p=((tm/9000+j/5+k*.13)%1),i=Math.floor(p*40),f=p*40-i,a=pts[i],b=pts[Math.min(40,i+1)];
   const x=a[0]+(b[0]-a[0])*f,y=a[1]+(b[1]-a[1])*f,g=ctx.createRadialGradient(x,y,0,x,y,14);
   g.addColorStop(0,alpha(c,.9));g.addColorStop(1,alpha(c,0));ctx.fillStyle=g;ctx.beginPath();ctx.arc(x,y,14,0,7);ctx.fill()}});
 return !matchMedia('(prefers-reduced-motion: reduce)').matches}})})();
</script></body></html>'''


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype='application/json'):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header('Content-Type', ctype + '; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' http: https: data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(b)

    def ok_token(self):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        # bytes: compare_digest raises TypeError on a str with non-ASCII characters (?t=%E4%B8%AD)
        return secrets.compare_digest((q.get('t') or [''])[0].encode('utf-8'), TOKEN.encode('ascii'))

    def job(self):
        jid = (urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('id') or [''])[0]
        return JOBS.get(jid)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if not self.ok_token():
            return self.reply(404, '{}')
        if path == '/':
            return self.reply(200, PAGE.replace('__TOKEN__', TOKEN), 'text/html')
        if path in SHARED_STATIC:       # the panel's own look, so this page matches it
            with open(os.path.join(REPO, 'vps2vpn', 'static', path.rsplit('/', 1)[1]), 'rb') as f:
                return self.reply(200, f.read(), SHARED_STATIC[path])
        if path == '/records':        # which servers can be the main one (no passwords sent)
            return self.reply(200, json.dumps([{'host': r['host'], 'port': int(r.get('ssh_port') or 22),
                                                'key': record_key(r['host'], r.get('ssh_port') or 22),
                                                'can': bool(r.get('admin_password') and r.get('panel'))}
                                               for r in load_records()]))
        if path == '/job':
            job = self.job()
            return self.reply(200, json.dumps(page_view(job))) if job else self.reply(404, '{}')
        self.reply(404, '{}')

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if not self.ok_token():
            return self.reply(403, '{}')
        if path == '/recheck':
            job = self.job()
            if not job or job.get('state') != 'done':
                return self.reply(404, '{}')
            return self.reply(200, json.dumps(page_view(recheck(job))))
        if path != '/start':
            return self.reply(404, '{}')
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            return self.reply(400, json.dumps({'error': '请求格式不对'}))
        if length < 0 or length > (1 << 20):
            return self.reply(413, json.dumps({'error': '请求内容太大'}))
        try:
            d = json.loads(self.rfile.read(length) or b'{}')
        except ValueError:
            return self.reply(400, json.dumps({'error': '请求格式不对'}))
        if not isinstance(d, dict):
            return self.reply(400, json.dumps({'error': '请求格式不对'}))
        job, err = new_job(str(d.get('host', '')), str(d.get('user', 'root')), str(d.get('port', '22')),
                           str(d.get('main', '')))
        if err:
            return self.reply(400, json.dumps({'error': err}))
        if d.get('key'):
            bad = key_problem(str(d['key']))
            if bad:
                return self.reply(400, json.dumps({'error': bad}))
            job['key'] = write_key(str(d['key']))
        elif d.get('pw'):
            job['password'] = str(d['pw'])
        else:
            return self.reply(400, json.dumps({'error': '需要密钥文件或密码'}))
        jid = secrets.token_hex(6)
        JOBS[jid] = job
        threading.Thread(target=run_job, args=(job,), daemon=True).start()
        self.reply(200, json.dumps({'id': jid}))


BAD_HOST_MSG = 'IP 地址格式不对：只填服务器的 IP（例如 203.0.113.10）或域名，不要带 http:// 或路径。'


def parse_target(text):
    """What a beginner pastes into the IP box -> (host, user or '', port or ''). Takes a bare IP or name,
    "203.0.113.10:22", "root@203.0.113.10", "[v6]:2222", a whole "ssh -i key.pem -p 2222 ubuntu@203.0.113.10" copied from a
    cloud console, http://203.0.113.10/, and dots or digits typed by a Chinese input method (。．１２３)."""
    t = unicodedata.normalize('NFKC', text or '').replace('。', '.').replace('｡', '.').strip()
    if len(t) >= 2 and t[0] in '"\'' and t[-1] == t[0] and t[0] not in t[1:-1]:
        t = t[1:-1].strip()                           # the whole paste in one pair of quotes
    user = port = ''
    words = t.split()
    if words and words[0].lower() in ('ssh', 'ssh.exe'):
        # split before any quote is taken off: stripping first left ssh "ubuntu@203.0.113.10" with one quote
        # that broke the split and came back in the user name
        try:
            words = shlex.split(t)                    # -i "My Key.pem", -p "2222", "ubuntu@203.0.113.10"
        except ValueError:
            pass
        dest, i = '', 1
        while i < len(words):
            w = words[i]
            if w in ('-p', '-l') and i + 1 < len(words):
                # the same rules as -p2222 and ROOT@host: digits only, user names in lower case
                if w == '-p':
                    port = words[i + 1] if re.fullmatch(r'\d+', words[i + 1]) else port
                else:
                    user = words[i + 1].lower()
                i += 2
                continue
            if re.fullmatch(r'-p\d+', w):
                port = w[2:]
            elif w in ('-i', '-o', '-F', '-J', '-L', '-R', '-D', '-b', '-c', '-m', '-E', '-W'):
                i += 1                                # an option with a value: skip both
            elif not w.startswith('-') and not dest:
                dest = w
            i += 1
        t = dest
    words = t.strip('\'"').split()                    # quotes around what is left: "203.0.113.10"
    if len(words) > 1:
        return '', '', ''
    t = words[0] if words else ''
    t = re.sub(r'^[A-Za-z][A-Za-z0-9+.-]*://', '', t).split('/')[0]
    if '@' in t:
        u, t = t.rsplit('@', 1)
        user = user or u.lower()
    m = re.fullmatch(r'\[([0-9A-Fa-f:.]+)\](?::(\d+))?', t)
    if m:
        t, port = m.group(1), m.group(2) or port
    elif t.count(':') == 1:                           # IPv4 or a name with a port; IPv6 has more colons
        t, p = t.split(':')
        port = p or port
    return t, user, port


def new_job(host, user, port, main=''):
    h, u, p = parse_target(host)
    host, user, port = h, (u or user).strip(), (p or port).strip()
    if not re.fullmatch(r'[A-Za-z0-9.:\-]{3,255}', host) or host.startswith('-'):
        return None, BAD_HOST_MSG
    if not re.fullmatch(r'[a-z_][a-z0-9_.-]{0,31}', user) or not port.isdigit() or not 1 <= int(port) <= 65535:
        return None, '用户名或端口格式不对'
    if main and (main == record_key(host, int(port)) or not load_record(main).get('admin_password')):
        return None, '选的主服务器不能用（不能加到它自己下面，或者没保存它的面板密码）'
    return {'state': 'running', 'log': [], 'host': host, 'user': user, 'port': int(port), 'main': main}, ''


def key_problem(text):
    """A plain-language reason this file cannot be used as an ssh key, or '' if it looks usable."""
    t = text.replace('\r\n', '\n').strip()
    if t.startswith('PuTTY-User-Key-File'):
        return ('这是 PuTTY 格式的密钥（.ppk），ssh 不能直接用。请用 PuTTYgen 打开它，'
                '点「Conversions > Export OpenSSH key」另存一份，再把新文件拖进来。')
    if 'PRIVATE KEY' not in t:
        if re.match(r'(ssh-(rsa|ed25519|dss)|ecdsa-sha2-\S+|sk-\S+) AAAA', t):
            return '这是公钥（通常是 .pub 文件），要用的是同名但不带 .pub 的私钥文件。'
        return '这不是私钥文件（里面没有 PRIVATE KEY）。请选 .pem / .key / id_ed25519 这类文件。'
    if 'ENCRYPTED' in t.split('\n\n')[0] or encrypted_openssh_key(t):
        return ('这个私钥设了密码保护，部署工具不能替你输入。请换一个没有密码的密钥，'
                '或者先复制一份密钥，再在命令行运行  ssh-keygen -p -f 复制出的文件  去掉密码后拖入那份。')
    return ''


def encrypted_openssh_key(text):
    """True for a new-format OpenSSH key protected by a passphrase (its cipher name is not 'none')."""
    m = re.search(r'-----BEGIN OPENSSH PRIVATE KEY-----(.*?)-----END', text, re.S)
    if not m:
        return False
    try:
        raw = base64.b64decode(''.join(m.group(1).split()))
    except ValueError:
        return False
    magic = b'openssh-key-v1\x00'
    if not raw.startswith(magic) or len(raw) < len(magic) + 4:
        return False
    n = int.from_bytes(raw[len(magic):len(magic) + 4], 'big')
    return raw[len(magic) + 4:len(magic) + 4 + n] != b'none'


def login_as_hint(text):
    """Cloud images (AWS and others) answer root logins with 'Please login as the user "ubuntu" ...'."""
    m = re.search(r'login as the user "?([a-z_][a-z0-9_.-]{0,31})"? rather than', text or '')
    return m.group(1) if m else ''


NEW_SSH_URL = 'https://github.com/PowerShell/Win32-OpenSSH/releases/latest'
OLD_SSH_MSG = ('这台电脑自带的 ssh 太旧（Windows 10 自带的是 8.1 版），不能替你自动填密码。两个办法任选一个：\n'
               '① 改用密钥文件：在云服务商的控制台下载或新建一个 SSH 密钥，拖进来；\n'
               '② 装新版 OpenSSH：打开 %s ，下载名字是 OpenSSH-Win64-….msi 的文件，双击安装，再重新打开部署工具。'
               % NEW_SSH_URL)


def ssh_version(path):
    """(major, minor) from `ssh -V`, or None."""
    try:
        v = subprocess.run([path, '-V'], capture_output=True, text=True, errors='replace', timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'OpenSSH(?:_for_Windows)?_(\d+)\.(\d+)', (v.stderr or '') + (v.stdout or ''))
    return (int(m.group(1)), int(m.group(2))) if m else None


def ssh_program():
    """The ssh to run. On Windows: Windows' own OpenSSH or a newer one installed from the Win32-OpenSSH releases
    (Program Files), whichever is newer, since Windows 10's own 8.1 cannot be handed a password."""
    if os.name == 'nt':
        found = [p for p in (os.path.join(os.environ.get('ProgramFiles') or r'C:\Program Files', 'OpenSSH', 'ssh.exe'),
                             os.path.join(os.environ.get('SystemRoot') or r'C:\Windows', 'System32', 'OpenSSH', 'ssh.exe'))
                 if os.path.isfile(p)]
        if len(found) > 1:
            return max(found, key=lambda p: ssh_version(p) or (0, 0))     # ties: the first one
        if found:
            return found[0]
    return shutil.which('ssh') or ''


def ssh_supports_askpass():
    """Windows' own OpenSSH before 8.4 ignores SSH_ASKPASS_REQUIRE (Windows 10 ships 8.1), so it cannot be handed
    a password. Elsewhere an older ssh still asks the helper or the terminal."""
    if os.name != 'nt':
        return True
    v = ssh_version(ssh_program() or 'ssh')
    return not v or v >= (8, 4)


def write_key(text):
    path = os.path.join(work_dir(), 'key-' + secrets.token_hex(4))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', newline='\n') as f:
        f.write(text.replace('\r\n', '\n').strip() + '\n')
    restrict(path)
    return path


SID = None


def windows_account():
    """This account for icacls: its SID (*S-1-...), as deploy.ps1 does. %USERNAME% alone does not name every
    account icacls can resolve (Microsoft and work accounts, service accounts such as NETWORK SERVICE)."""
    global SID
    if SID is None:
        whoami = os.path.join(os.environ.get('SystemRoot') or 'C:' + os.sep + 'Windows', 'System32', 'whoami.exe')
        try:
            # bytes: the account name is in the console code page, the SID is ASCII
            out = subprocess.run([whoami, '/user', '/fo', 'csv', '/nh'], capture_output=True, check=True,
                                 timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            out = None
        sid = out.decode('ascii', 'replace').strip().rsplit(',', 1)[-1].strip().strip('"')             if isinstance(out, bytes) else ''
        if not re.fullmatch(r'S-1-[0-9-]+', sid):
            return os.environ.get('USERNAME', '')
        SID = sid
    return '*' + SID


def restrict(path):
    """Only this user may read it. OpenSSH refuses keys others can read; on Windows that means the ACL."""
    if os.name != 'nt':
        os.chmod(path, 0o700 if os.path.isdir(path) else 0o600)
        return
    user = windows_account()
    grant = '%s:(OI)(CI)F' % user if os.path.isdir(path) else '%s:F' % user
    subprocess.run(['icacls', path, '/inheritance:r', '/grant:r', grant], capture_output=True, check=True)


restrict_key_file = restrict      # old name


def headless(argv):
    """python3 deploy/deploy.py --headless HOST KEYFILE [USER] [--main MAIN_HOST]   (prints no secrets)"""
    try:
        sys.stdout.reconfigure(errors='replace')     # a Chinese Windows console cannot show ✓
    except (AttributeError, ValueError):
        pass
    main = ''
    if '--main' in argv:
        i = argv.index('--main')
        main = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    host, keyfile = argv[0], argv[1]
    job, err = new_job(host, argv[2] if len(argv) > 2 else 'root', '22', main)
    if err:
        sys.exit(err)
    job['no_import'] = True         # tests never touch the VPN app on this computer
    with open(keyfile, encoding='utf-8', errors='replace') as f:
        text = f.read()
    bad = key_problem(text)
    if bad:
        sys.exit(bad)
    job['key'] = write_key(text)
    run_job(job)
    print('\n'.join(job['log']))
    v = page_view(job)
    rec = v.pop('rec')
    v.pop('log')
    v['saved_password'] = bool(rec.get('admin_password'))
    v['has_sub_url'] = bool(rec.get('sub_url'))
    v['name'] = rec.get('name')
    v['ai'] = (rec.get('ai') or {}).get('summary', '')
    print(json.dumps(v))
    sys.exit(0 if job['state'] == 'done' else 1)


def main():
    if sys.argv[1:2] == ['--headless']:
        try:
            return headless(sys.argv[2:])
        finally:
            if WORK:
                shutil.rmtree(WORK, ignore_errors=True)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', port), H)
    url = 'http://127.0.0.1:%d/?t=%s' % (srv.server_address[1], TOKEN)
    print('vps2vpn deployer is running. If your browser did not open, visit:\n  ' + url)
    print('Close this window when you are done.', flush=True)
    if not port and os.environ.get('V2V_NO_BROWSER') != '1':      # a fixed port means a developer is driving it
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)


if __name__ == '__main__':
    main()
