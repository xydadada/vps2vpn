"""Can this server's address use Claude, ChatGPT and Gemini, and what kind of address is it?

The checks run from the server itself, so they see what a browser behind the VPN sees. They are a guide,
not a promise: these services also look at payment details, the account and how it is used.
"""
import copy
import json
import os
import threading
import time
import urllib.error
import urllib.request

from . import netio, paths

FILE = os.path.join(paths.VAR, 'aicheck.json')
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0 Safari/537.36')
# Countries and regions where these services offer no accounts (their published lists, kept short on purpose:
# only places all of them exclude). Used together with the live answers.
UNSUPPORTED = {'CN', 'HK', 'MO', 'RU', 'BY', 'IR', 'KP', 'SY', 'CU'}
SITES = ('claude', 'claude_api', 'chatgpt', 'gemini')
LABEL = {'claude': 'Claude', 'claude_api': 'Claude API', 'chatgpt': 'ChatGPT', 'gemini': 'Gemini'}
MARK = {'ok': '✓', 'blocked': '✗', 'unreachable': '✗', 'unknown': '?'}


def _req(url, method='GET', data=None, headers=None, timeout=12):
    """(status, headers, body, final url). Status 0 means the site could not be reached at all."""
    h = {'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'}
    h.update(headers or {})
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        # `timeout` is the whole request (lookup and body included), so a check thread never outlives the
        # 20 s join in _run_once and cannot pile up across rounds
        with netio.urlopen(r, timeout) as resp:
            return resp.status, resp.headers, resp.read(65536), resp.geturl()
    except urllib.error.HTTPError as e:
        try:
            body = e.read(65536)
        except OSError:
            body = b''
        finally:
            try:
                e.close()
            except OSError:
                pass
        return e.code, e.headers, body, e.geturl() or url
    except Exception as e:          # DNS, TLS, timeout...
        return 0, {}, str(e).encode()[:300], url


def trace(host):
    """Cloudflare's trace page: which country the site sees us in."""
    st, _, body, _ = _req('https://%s/cdn-cgi/trace' % host, timeout=8)
    if st != 200:
        return {}
    return dict(line.split('=', 1) for line in body.decode('utf-8', 'replace').splitlines() if '=' in line)


def _hdr(h, name):
    try:
        return (h.get(name) or '').lower()
    except AttributeError:
        return ''


def check_claude(cc):
    st, h, body, final = _req('https://claude.ai/')
    if st == 0:
        return {'status': 'unreachable', 'note': '无法连接 claude.ai'}
    if 'unavailable-in-region' in final or b'unavailable-in-region' in body:
        return {'status': 'blocked', 'note': 'Claude 说这个地区用不了'}
    if cc in UNSUPPORTED:
        return {'status': 'blocked', 'note': '这个地区 Claude 不提供服务'}
    if st == 200:
        return {'status': 'ok', 'note': ''}
    if st == 403 and _hdr(h, 'cf-mitigated') == 'challenge':
        # Data-centre addresses get a human check first; a real browser normally passes it by itself.
        return {'status': 'ok', 'note': '网页会先做一次人机验证（机房 IP 常见，浏览器里一般自动通过）'}
    return {'status': 'unknown', 'note': '网页返回 %d' % st}


def check_claude_api():
    st, _, body, _ = _req('https://api.anthropic.com/v1/messages', 'POST', b'{}',
                          {'content-type': 'application/json', 'anthropic-version': '2023-06-01'})
    text = body.decode('utf-8', 'replace').lower()
    if st == 401 and 'authentication_error' in text:
        return {'status': 'ok', 'note': ''}            # reachable and allowed: only the (missing) key is refused
    if st == 403 and ('not allowed' in text or 'forbidden' in text or 'region' in text):
        return {'status': 'blocked', 'note': 'API 拒绝了这个地区'}
    if st == 0:
        return {'status': 'unreachable', 'note': '无法连接 api.anthropic.com'}
    return {'status': 'unknown', 'note': 'API 返回 %d' % st}


def check_chatgpt(cc):
    st, _, body, _ = _req('https://api.openai.com/compliance/cookie_requirements',
                          headers={'authorization': 'Bearer null'})
    if st == 0:
        return {'status': 'unreachable', 'note': '无法连接 OpenAI'}
    if b'unsupported_country' in body:
        return {'status': 'blocked', 'note': 'ChatGPT 说这个地区用不了'}
    if cc in UNSUPPORTED:
        return {'status': 'blocked', 'note': '这个地区 ChatGPT 不提供服务'}
    if st == 200:
        return {'status': 'ok', 'note': ''}
    return {'status': 'unknown', 'note': 'OpenAI 返回 %d' % st}


def check_gemini(cc):
    st, _, _, _ = _req('https://gemini.google.com/')
    if st == 0:
        return {'status': 'unreachable', 'note': '无法连接 gemini.google.com'}
    if cc in UNSUPPORTED:
        return {'status': 'blocked', 'note': '这个地区 Gemini 不提供服务'}
    if st == 200:
        return {'status': 'ok', 'note': '按地区判断'}
    return {'status': 'unknown', 'note': 'Gemini 返回 %d' % st}


def _text(v, limit=128):
    if not isinstance(v, str):
        return ''
    return ''.join(c for c in v if c.isprintable()).strip()[:limit]


def _bool(v):
    if type(v) is bool:
        return v
    if isinstance(v, str):
        low = v.strip().lower()
        if low == 'true':
            return True
        if low == 'false':
            return False
    return None


def _normalize_ip(raw):
    if not isinstance(raw, dict):
        return {}
    ip = {}
    for k in ('country', 'city', 'region', 'org', 'timezone', 'isp'):
        if k in raw:
            v = _text(raw.get(k), 16 if k == 'country' else 128)
            ip[k] = v.upper() if k == 'country' else v
    for k in ('hosting', 'proxy', 'mobile'):
        if k in raw:
            b = _bool(raw.get(k))
            if b is not None:
                ip[k] = b
    if type(ip.get('hosting')) is bool:
        ip['kind'] = ('mobile' if ip.get('mobile') else 'hosting' if ip.get('hosting') else 'residential')
    elif isinstance(raw.get('kind'), str) and raw.get('kind') in KIND_TEXT:
        ip['kind'] = raw['kind']
    return ip


def ip_info():
    """Country, city, network owner and whether it is a data-centre address."""
    got = {}

    def fetch(key, url):
        got[key] = _req(url, timeout=8)

    # ip-api.com's free tier is plain http; it only learns the server's own address.
    threads = [
        threading.Thread(target=fetch, args=('ipinfo', 'https://ipinfo.io/json'), daemon=True),
        threading.Thread(
            target=fetch,
            args=('ipapi', 'http://ip-api.com/json/?fields=status,countryCode,isp,hosting,proxy,mobile'),
            daemon=True,
        ),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    info = {}
    st, _, body, _ = got.get('ipinfo', (0, {}, b'', ''))
    if st == 200:
        try:
            j = json.loads(body)
            if isinstance(j, dict):
                info.update(country=_text(j.get('country'), 16).upper(), city=j.get('city'),
                            region=j.get('region'), org=j.get('org'), timezone=j.get('timezone'))
        except ValueError:
            pass
    st, _, body, _ = got.get('ipapi', (0, {}, b'', ''))
    if st == 200:
        try:
            j = json.loads(body)
            if isinstance(j, dict) and j.get('status') == 'success':
                if not info.get('country'):
                    info['country'] = _text(j.get('countryCode'), 16).upper()
                info.update(isp=j.get('isp'), hosting=j.get('hosting'), proxy=j.get('proxy'), mobile=j.get('mobile'))
        except ValueError:
            pass
    return _normalize_ip(info)


KIND_TEXT = {'hosting': '机房 IP（数据中心）', 'residential': '家庭宽带 IP', 'mobile': '手机网络 IP'}

# Readable server names for the usual VPS locations ("悉尼 Hysteria2" reads better than "vps2vpn Hysteria2").
CITY_ZH = {'Tokyo': '东京', 'Osaka': '大阪', 'Seoul': '首尔', 'Chuncheon': '春川', 'Singapore': '新加坡',
           'Hong Kong': '香港', 'Taipei': '台北', 'Sydney': '悉尼', 'Melbourne': '墨尔本', 'Mumbai': '孟买',
           'Los Angeles': '洛杉矶', 'San Jose': '圣何塞', 'Santa Clara': '圣克拉拉', 'Fremont': '弗里蒙特',
           'Seattle': '西雅图', 'Portland': '波特兰', 'Boardman': '俄勒冈', 'Phoenix': '凤凰城', 'Dallas': '达拉斯',
           'Chicago': '芝加哥', 'Ashburn': '弗吉尼亚', 'New York City': '纽约', 'New York': '纽约', 'Columbus': '俄亥俄',
           'Miami': '迈阿密', 'Atlanta': '亚特兰大', 'Toronto': '多伦多', 'Montréal': '蒙特利尔', 'London': '伦敦',
           'Frankfurt am Main': '法兰克福', 'Frankfurt': '法兰克福', 'Amsterdam': '阿姆斯特丹', 'Paris': '巴黎',
           'Stockholm': '斯德哥尔摩', 'Dublin': '都柏林', 'Milan': '米兰', 'Madrid': '马德里', 'Zurich': '苏黎世',
           'Warsaw': '华沙', 'São Paulo': '圣保罗', 'Jakarta': '雅加达', 'Bangkok': '曼谷', 'Kuala Lumpur': '吉隆坡',
           'Dubai': '迪拜', 'Tel Aviv': '特拉维夫', 'Johannesburg': '约翰内斯堡'}
COUNTRY_ZH = {'US': '美国', 'JP': '日本', 'KR': '韩国', 'SG': '新加坡', 'HK': '香港', 'TW': '台湾', 'AU': '澳大利亚',
              'IN': '印度', 'GB': '英国', 'DE': '德国', 'NL': '荷兰', 'FR': '法国', 'CA': '加拿大', 'SE': '瑞典',
              'IE': '爱尔兰', 'IT': '意大利', 'ES': '西班牙', 'CH': '瑞士', 'PL': '波兰', 'BR': '巴西', 'ID': '印尼',
              'TH': '泰国', 'MY': '马来西亚', 'VN': '越南', 'PH': '菲律宾', 'AE': '阿联酋', 'IL': '以色列', 'ZA': '南非',
              'RU': '俄罗斯', 'TR': '土耳其', 'MX': '墨西哥', 'FI': '芬兰', 'NO': '挪威', 'AT': '奥地利'}


def place_name(res):
    """'悉尼', '东京', or the country when the city is not a usual one; '' when unknown."""
    ip = (res or {}).get('ip')
    ip = ip if isinstance(ip, dict) else {}
    city = _text(ip.get('city'))
    cc = (_text(ip.get('country'), 16) or _text((res or {}).get('country'), 16)).upper()
    return CITY_ZH.get(city) or COUNTRY_ZH.get(cc) or city or cc


_flight_lock = threading.Lock()
_flight = None


def _run_once():
    """Check everything (about 10 seconds), save and return the result."""
    out = {}

    def job(key, fn):
        try:
            out[key] = fn()
        except Exception as e:                 # never let one check break the rest
            out[key] = {} if key in ('ip', 'trace') else {'status': 'unknown', 'note': str(e)[:120]}
    t = [threading.Thread(target=job, args=('ip', ip_info), daemon=True),
         threading.Thread(target=job, args=('trace', lambda: trace('claude.ai')), daemon=True)]
    for x in t:
        x.start()
    for x in t:
        x.join(timeout=20)
    ip = _normalize_ip(out.get('ip'))
    tr = out.get('trace') if isinstance(out.get('trace'), dict) else {}
    cc = (_text(tr.get('loc'), 16) or ip.get('country') or '').upper()
    checks = {'claude': lambda: check_claude(cc), 'claude_api': check_claude_api,
              'chatgpt': lambda: check_chatgpt(cc), 'gemini': lambda: check_gemini(cc)}
    t = [threading.Thread(target=job, args=(k, fn), daemon=True) for k, fn in checks.items()]
    for x in t:
        x.start()
    for x in t:
        x.join(timeout=20)
    res = {'at': int(time.time()), 'country': cc, 'ip': ip,
           'sites': {k: out.get(k) or {'status': 'unreachable', 'note': 'timeout'} for k in SITES}}
    res['advice'] = advice(res)
    try:
        paths.write_atomic(FILE, json.dumps(res, ensure_ascii=False), 0o600)
    except OSError:
        pass
    return res


def _clone_result(res):
    if not isinstance(res, dict):
        return copy.deepcopy(res)
    out = dict(res)
    ip = res.get('ip')
    if isinstance(ip, dict):
        out['ip'] = dict(ip)
    sites = res.get('sites')
    if isinstance(sites, dict):
        out['sites'] = {k: dict(v) if isinstance(v, dict) else copy.deepcopy(v) for k, v in sites.items()}
    advice_val = res.get('advice')
    if isinstance(advice_val, list):
        out['advice'] = list(advice_val)
    return out


def run():
    """Check everything (about 10 seconds), save and return the result.
    Concurrent callers share the active run instead of running overlapping probes (#226)."""
    global _flight
    with _flight_lock:
        flight = _flight
        if flight is None:
            flight = {'done': threading.Event(), 'result': None, 'error': None}
            _flight = flight
            leader = True
        else:
            leader = False
    if not leader:
        flight['done'].wait()
        if flight['error'] is not None:
            raise flight['error']
        return _clone_result(flight['result'])
    try:
        res = _run_once()
        flight['result'] = res
        return res
    except BaseException as e:
        flight['error'] = e
        raise
    finally:
        with _flight_lock:
            if _flight is flight:
                _flight = None
        flight['done'].set()


_latest_lock = threading.Lock()
_latest_cache = {}


def latest():
    """The last saved result, or None when there is none or it is not shaped like one (a damaged file must
    not break the panel, the deployers or the servers that read it through public_info)."""
    try:
        st = os.stat(FILE)
    except OSError:
        return None
    stamp = (FILE, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _latest_lock:
        if _latest_cache.get('stamp') == stamp:
            return _clone_result(_latest_cache['res'])
    try:
        with open(FILE, encoding='utf-8') as f:
            res = json.load(f)
    except (OSError, ValueError):
        return None
    sites = res.get('sites') if isinstance(res, dict) else None
    ip = res.get('ip', {}) if isinstance(res, dict) else {}
    if not isinstance(sites, dict) or not isinstance(ip, dict):
        return None
    if not isinstance(res.get('country', ''), str):
        return None
    # place_name() uses city as a dict key and calls .upper() on the IP
    # country field. Syntactically valid JSON arrays/objects crash both.
    # A provider may legitimately return null for an unavailable field.
    for field in ('city', 'country'):
        if ip.get(field) is not None and not isinstance(ip[field], str):
            return None
    # Merely having a status key is insufficient: malformed JSON may contain
    # lists/dicts, which later crash summary() when used as dictionary keys.
    allowed = {'ok', 'blocked', 'unreachable', 'unknown'}
    for name in SITES:
        site = sites.get(name)
        if not isinstance(site, dict) or type(site.get('status')) is not str or site['status'] not in allowed:
            return None
    with _latest_lock:
        _latest_cache.clear()
        _latest_cache.update(stamp=stamp, res=_clone_result(res))
    return res


def summary(res):
    """'Claude ✓  ChatGPT ✓  Gemini ✗' (Claude counts as usable only when both the site and the API are)."""
    if not res:
        return ''
    s = res['sites']
    c_web, c_api = s['claude']['status'], s['claude_api']['status']
    if c_web == 'ok' and c_api == 'ok':
        claude = 'ok'
    elif 'blocked' in (c_web, c_api):
        claude = 'blocked'
    elif 'unreachable' in (c_web, c_api):
        claude = 'unreachable'
    else:
        claude = 'unknown'
    parts = [('Claude', claude), ('ChatGPT', s['chatgpt']['status']), ('Gemini', s['gemini']['status'])]
    return '  '.join('%s %s' % (n, MARK.get(st, '?')) for n, st in parts)


def score(res):
    """0-4: how many of Claude / ChatGPT / Gemini look usable (Claude counted twice as heavy for ties)."""
    if not res:
        return -1
    s = res['sites']
    return (2 * (s['claude']['status'] == 'ok' and s['claude_api']['status'] == 'ok') +
            (s['chatgpt']['status'] == 'ok') + (s['gemini']['status'] == 'ok'))


def advice(res):
    out = []
    s = res['sites']
    if 'blocked' in (s['claude']['status'], s['claude_api']['status']):
        out.append('这台服务器所在地区用不了 Claude。想用 Claude，换一台美国、日本、新加坡等地区的服务器。')
    if (res.get('ip') or {}).get('kind') == 'hosting':
        out.append('这是机房 IP（VPS 都是这样），一般能正常用；固定用这一台登录 AI 网站，别频繁换地区。')
    if res.get('country') and res['country'] in UNSUPPORTED:
        out.append('这个地区大部分 AI 服务都不开放。')
    return out


def changed(old, new):
    """Sites whose status changed between two results, as text lines."""
    if not old or not new:
        return []
    out = []
    for k in SITES:
        a, b = old['sites'].get(k, {}).get('status'), new['sites'][k]['status']
        if a and a != b:
            out.append('%s: %s → %s' % (LABEL[k], MARK.get(a, '?'), MARK.get(b, '?')))
    return out
