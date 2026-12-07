"""Opening the cloud provider's firewall by its API (#463), optional.

Most VPS providers put a firewall in front of the server, in their web console, and it blocks the panel's ports
until the owner adds rules by hand (and again after "Change port"). When the owner gives the panel an API key
that may only change that firewall, the panel opens the ports it needs by itself: at once, and whenever they
change (system.open_firewall calls sync()). Without a key nothing changes: the panel still lists the ports and
says where to click.

Providers: AWS Lightsail (OpenInstancePublicPorts). The key needs only lightsail:GetInstances and
lightsail:OpenInstancePublicPorts. Rules are only ever added, never removed: a port the owner opened for
something else stays open.

The key lives in /etc/vps2vpn/cloud-key.json (root only), not in the settings: it never goes into a backup.
"""
import datetime
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from . import netio, paths

KEY_FILE = paths.ETC + '/cloud-key.json'
PROVIDERS = ('lightsail',)
REGION_RE = re.compile(r'[a-z]{2}(?:-[a-z]+){1,2}-\d')
AKID_RE = re.compile(r'[A-Z0-9]{16,128}')
_lock = threading.Lock()
_last = {'at': 0, 'ok': None, 'error': '', 'opened': []}


def load():
    try:
        with open(KEY_FILE) as f:
            k = json.load(f)
        return k if isinstance(k, dict) and k.get('provider') in PROVIDERS else None
    except (OSError, ValueError):
        return None


def save_key(provider, key_id, secret, region=''):
    provider = str(provider or '').strip().lower()
    key_id, secret, region = str(key_id or '').strip(), str(secret or '').strip(), str(region or '').strip().lower()
    if provider not in PROVIDERS:
        raise ValueError('unsupported provider (supported: %s)' % ', '.join(PROVIDERS))
    if not AKID_RE.fullmatch(key_id) or not 20 <= len(secret) <= 128 or any(c.isspace() for c in secret):
        raise ValueError('that does not look like an access key id and secret')
    if region and not REGION_RE.fullmatch(region):
        raise ValueError('region looks like ap-southeast-1')
    paths.write_atomic(KEY_FILE, json.dumps({'provider': provider, 'key_id': key_id, 'secret': secret,
                                             'region': region}), 0o600)


def forget():
    try:
        os.unlink(KEY_FILE)
    except OSError:
        pass
    _last.update(at=0, ok=None, error='', opened=[])


def view():
    k = load()
    return {'on': bool(k), 'provider': k['provider'] if k else '', 'key_id': (k['key_id'][:4] + '…') if k else '',
            'region': (k or {}).get('region', ''), 'last': dict(_last)}


# ---------------------------------------------------------------- AWS Signature Version 4

def _hmac(key, msg):
    return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()


def sigv4_headers(method, host, path, query, headers, body, key_id, secret, region, service, now=None):
    """The Authorization (and X-Amz-Date) headers for one request, as AWS documents Signature Version 4."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    amz_date, day = now.strftime('%Y%m%dT%H%M%SZ'), now.strftime('%Y%m%d')
    h = {k.lower(): ' '.join(str(v).strip().split()) for k, v in headers.items()}
    h['host'] = host
    h['x-amz-date'] = amz_date
    signed = ';'.join(sorted(h))
    canonical = '\n'.join([method, path, query, ''.join('%s:%s\n' % (k, h[k]) for k in sorted(h)), signed,
                           hashlib.sha256(body).hexdigest()])
    scope = '%s/%s/%s/aws4_request' % (day, region, service)
    to_sign = '\n'.join(['AWS4-HMAC-SHA256', amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = _hmac(_hmac(_hmac(_hmac(('AWS4' + secret).encode(), day), region), service), 'aws4_request')
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return {'X-Amz-Date': amz_date,
            'Authorization': 'AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s' % (key_id, scope, signed, sig)}


def _lightsail(k, region, action, params, timeout=20):
    host = 'lightsail.%s.amazonaws.com' % region
    body = json.dumps(params).encode()
    headers = {'Content-Type': 'application/x-amz-json-1.1', 'X-Amz-Target': 'Lightsail_20161128.' + action}
    headers.update(sigv4_headers('POST', host, '/', '', headers, body, k['key_id'], k['secret'], region, 'lightsail'))
    req = urllib.request.Request('https://%s/' % host, data=body, headers=headers, method='POST')
    try:
        with netio.urlopen(req, timeout) as r:
            return json.loads(netio.read(r, 8 << 20, 'Lightsail answer') or b'{}')
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read(4096)).get('message') or ''
        except (ValueError, AttributeError, OSError):
            msg = ''
        raise ValueError('Lightsail %s: %s %s' % (action, e.code, msg[:200]))


def _region(k):
    if k.get('region'):
        return k['region']
    # the instance's own metadata (IMDSv2) knows its region; Lightsail instances answer it like EC2
    try:
        tok = urllib.request.Request('http://169.254.169.254/latest/api/token', method='PUT',
                                     headers={'X-aws-ec2-metadata-token-ttl-seconds': '60'})
        with urllib.request.urlopen(tok, timeout=2) as r:
            t = r.read(256).decode()
        req = urllib.request.Request('http://169.254.169.254/latest/meta-data/placement/region',
                                     headers={'X-aws-ec2-metadata-token': t})
        with urllib.request.urlopen(req, timeout=2) as r:
            region = r.read(64).decode().strip()
    except (OSError, ValueError):
        region = ''
    if not REGION_RE.fullmatch(region):
        raise ValueError('cannot tell this server\'s region: type it in (like ap-southeast-1)')
    return region


def _instance(k, region, s, call=None):
    """This server's Lightsail instance name, found by its public address."""
    mine = {s.get('public_host'), s.get('public_ipv6')} - {'', None}
    token = None
    for _ in range(20):
        ans = (call or _lightsail)(k, region, 'GetInstances', {'pageToken': token} if token else {})
        for x in ans.get('instances') or ():
            addrs = {x.get('publicIpAddress')} | set(x.get('ipv6Addresses') or ())
            if mine & addrs:
                return x['name']
        token = ans.get('nextPageToken')
        if not token:
            break
    raise ValueError('no Lightsail instance in %s has this server\'s address (%s)' % (region, ', '.join(sorted(mine))))


def port_rules(s):
    from . import system
    out = []
    for proto, port in system.needed_ports(s):
        a, _, b = port.partition('-')
        out.append({'fromPort': int(a), 'toPort': int(b or a), 'protocol': proto,
                    'cidrs': ['0.0.0.0/0'], 'ipv6Cidrs': ['::/0']})
    return out


def sync(s, log=print, call=None):
    """Open every port this server needs in the provider's firewall. Returns the opened rules; raises ValueError.
    Without a key: [] and nothing is done."""
    k = load()
    if not k:
        return []
    call = call or _lightsail
    with _lock:
        try:
            region = _region(k)
            name = _instance(k, region, s, call)
            opened = []
            for rule in port_rules(s):
                call(k, region, 'OpenInstancePublicPorts', {'instanceName': name, 'portInfo': rule})
                opened.append('%s %s' % (rule['protocol'], rule['fromPort'] if rule['fromPort'] == rule['toPort']
                                         else '%d-%d' % (rule['fromPort'], rule['toPort'])))
        except (OSError, ValueError, KeyError) as e:
            _last.update(at=int(time.time()), ok=False, error=str(e)[:300], opened=[])
            log('cloud firewall: %s' % e)
            raise ValueError(str(e)[:300])
        _last.update(at=int(time.time()), ok=True, error='', opened=opened)
        log('cloud firewall: opened %s' % ', '.join(opened))
        return opened


def sync_in_background(s, log=print):
    if not load():
        return
    def run():
        try:
            sync(s, log)
        except ValueError:
            pass                       # recorded in _last; the panel shows it
    threading.Thread(target=run, daemon=True, name='cloudfw').start()
