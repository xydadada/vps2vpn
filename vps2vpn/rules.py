"""Routing rule sets for clients, mirrored on the server so clients in China load them fast.

Rule data comes from MetaCubeX/meta-rules-dat (built from v2fly domain-list-community and
GeoIP data): `.mrs` files for Clash/mihomo, `.srs` files for sing-box, and `.list` text files that are
rewritten into Shadowrocket's rule-set syntax (DOMAIN-SUFFIX / DOMAIN / IP-CIDR lines).
"""
import functools
import hashlib
import http.client
import ipaddress
import json
import os
import stat
import threading
import time
import urllib.request
import zlib

from . import netio, paths

UPSTREAM = 'https://github.com/MetaCubeX/meta-rules-dat/raw/%s/geo/%s/%s.%s'
CDN = 'https://testingcf.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@%s/geo/%s/%s.%s'

# name -> (kind, upstream file name). Order does not matter here; rule order lives in ROUTES.
SETS = {
    'private':        ('geosite', 'private'),
    'ads':            ('geosite', 'category-ads-all'),
    'ai':             ('geosite', 'category-ai-!cn'),
    'cn-download':    ('geosite', 'category-games@cn'),
    'steam-cn':       ('geosite', 'steam@cn'),
    'apple-cn':       ('geosite', 'apple-cn'),
    'microsoft-cn':   ('geosite', 'microsoft@cn'),
    'telegram':       ('geosite', 'telegram'),
    'proxy':          ('geosite', 'geolocation-!cn'),
    'cn':             ('geosite', 'cn'),
    'telegram-ip':    ('geoip', 'telegram'),
    'private-ip':     ('geoip', 'private'),
    'cn-ip':          ('geoip', 'cn'),
}

# Small, high-value lists kept inline (no download needed).
AD_EXCEPTIONS_PROXY = ['googletagmanager.com', 'google-analytics.com', 'app-measurement.com', 'clarity.ms']
# Chinese push and device-check SDKs the ad list blocks: bank apps' sign-in and face checks and app notifications
# need them (the old panel let them through; the owner chose the same on 12-07). Direct, before the ad list.
AD_EXCEPTIONS_DIRECT = ['getui.com', 'igexin.com', 'umeng.com', 'umengcloud.com']
# Google's .cn names (Play Store downloads use services.googleapis.cn) resolve to Google servers that are blocked
# in China; the cn list's catch-all "DOMAIN-SUFFIX,cn" would send them direct and Google Play stalls.
FOREIGN_CN_PROXY = ['googleapis.cn', 'google.cn', 'g.cn']
CN_DIRECT_SUFFIX = ['steamcontent.com', 'steamserver.net', 'dl.steam.clngaa.com', 'windowsupdate.com',
                    'update.microsoft.com', 'delivery.mp.microsoft.com', 'officecdn.microsoft.com',
                    'officecdn.microsoft.com.edgesuite.net', 'mzstatic.com',
                    'cdn-apple.com', 'epicgames-download1-1251447533.file.myqcloud.com']
# Microsoft 365 (Office, Outlook, Teams, work OneDrive on SharePoint) and iCloud are reachable from China and have
# edges there, but the geolocation-!cn list would send them through the proxy: mail, meetings and sync then cross
# the ocean twice. They go direct like the lists above; an owner who wants them proxied puts a name in their own
# proxy list, which comes first. Only the sign-in and mail names of live.com go direct: personal OneDrive
# (onedrive.live.com, onedrive.com, 1drv.ms) is often unreachable from China, so it stays on the proxy, and so
# does Skype (retired in 2025).
OFFICE_CLOUD_DIRECT = ['office.com', 'office.net', 'office365.com', 'microsoft365.com', 'outlook.com',
                       'outlook.live.com', 'login.live.com', 'microsoftonline.com', 'msauth.net', 'msftauth.net',
                       'sharepoint.com', 'onenote.com', 'lync.com', 'teams.microsoft.com', 'teams.live.com',
                       'icloud.com', 'icloud-content.com', 'apple-cloudkit.com', 'me.com']

# Chinese banks, payment and their risk checks: always direct (not the "国内服务" choice), looked up by the
# Chinese resolver and given their real address, never a fake one. A bank app that sees a foreign exit or a
# 198.18.x.x address may refuse to log in or flag the account; several of these names are .com names that the cn
# list does not have, so they would otherwise go through the proxy.
BANK_DIRECT = ['icbc.com.cn', 'icbc.com', 'ccb.com', 'abchina.com', 'abchina.com.cn', 'boc.cn',
               'bankofchina.com', 'bankcomm.com', 'cmbchina.com', 'cmbimg.com', 'cmbc.com.cn', 'spdb.com.cn',
               'cib.com.cn', 'citicbank.com', 'cebbank.com', 'hxb.com.cn', 'pingan.com', 'pingan.com.cn',
               'pinganbank.com', 'psbc.com', 'cgbchina.com.cn', 'bankofbeijing.com.cn', 'bosc.cn', 'czbank.com',
               'webank.com', 'mybank.cn', 'unionpay.com', 'unionpaysecure.com', '95516.com', 'chinaums.com',
               'alipay.com', 'alipay.cn', 'alipayobjects.com', 'tenpay.com',
               'jdpay.com', 'bestpay.com.cn', 'cmpay.com', 'yeepay.com', 'lakala.com', 'chinapay.com',
               '95599.cn', 'cfca.com.cn', 'chinabond.com.cn', 'chinaclear.cn']

# AI services, kept inline so they are routed right even before the rule files are downloaded. They all go to
# the "AI" group, which stays on one server until that server is down (see subscription.ai_failover).
AI_SUFFIX = ['anthropic.com', 'claude.ai', 'claude.com', 'claudeusercontent.com', 'clau.de', 'openai.com',
             'chatgpt.com', 'oaistatic.com', 'oaiusercontent.com', 'sora.com', 'gemini.google.com',
             'aistudio.google.com', 'generativelanguage.googleapis.com', 'notebooklm.google.com',
             'alkalimakersuite-pa.clients6.google.com', 'proactivebackend-pa.googleapis.com',
             'ai.google.dev', 'deepmind.google', 'x.ai', 'grok.com', 'perplexity.ai', 'chatgptusercontent.com',
             'character.ai', 'replicate.com', 'suno.com', 'runwayml.com']
# What the AI sites load from other companies while you use them: sign-in, captchas, payments, feature flags, usage
# and error reports (the old panel's AI group had them too; several are in the ad list, which comes later). Through the normal proxy they would leave from another server than the AI site itself, and two
# exits in one session is what their risk checks flag. They follow the AI group too (only while it is on).
AI_HELPER_SUFFIX = ['auth0.com', 'hcaptcha.com', 'arkoselabs.com', 'challenges.cloudflare.com',
                    'stripe.com', 'stripe.network', 'stripecdn.com', 'statsig.com', 'statsigapi.net',
                    'featuregates.org', 'statsigcdn.com', 'featureassets.org', 'prodregistryv2.org',
                    'funcaptcha.com', 'workos.com', 'workoscdn.com', 'growthbook.io', 'usefathom.com',
                    'livekit.cloud', 'segment.io', 'segment.com', 'datadoghq.com', 'browser-intake-datadoghq.com',
                    'anthropic.com.cdn.cloudflare.net',
                    'sentry.io', 'intercom.io', 'intercom.com', 'intercomcdn.com',
                    'gemini.google', 'bard.google.com', 'makersuite.google.com', 'aisandbox-pa.googleapis.com']
# Anthropic's published address ranges (for apps that connect by address)
AI_CIDR = ['160.79.104.0/23', '2607:6bc0::/48']


# The owner's own lists (custom_block / custom_direct / custom_proxy). Up to this many domains in a list are written
# into the subscription itself; a longer list (an old panel's ~8000 imported rules) becomes a rule file the apps
# download from the panel like the built-in lists. Written inline, such a list made the subscription about 1 MB and
# every app's DNS policy thousands of entries long, and the panel rebuilt all of it for every api/me request.
CUSTOM_INLINE_MAX = 100
CUSTOM_TARGET = (('custom_block', 'reject'), ('custom_direct', 'direct'), ('custom_proxy', 'proxy'))


KEYWORD = 'keyword:'      # an own-list entry "keyword:google": every name that contains the word (DOMAIN-KEYWORD)


def entry_kind(entry):
    """'keyword', 'ip' (an address block such as 203.0.113.0/24 or 2001:db8::/32) or 'domain'."""
    if entry.startswith(KEYWORD):
        return 'keyword'
    return 'ip' if '/' in entry else 'domain'


def _raw_custom_tuple(val):
    if not val:
        return ()
    return val if isinstance(val, tuple) else tuple(val)


def _custom_tuples(s):
    return tuple(_raw_custom_tuple(s.get(k)) for k, _ in CUSTOM_TARGET)


def _safe_custom_tuples(s):
    return tuple(tuple(d for d in (s.get(k) or ()) if isinstance(d, str)) for k, _ in CUSTOM_TARGET)


@functools.lru_cache(maxsize=32)
def _split_custom_cached(block_t, direct_t, proxy_t):
    seen = set()
    domains, keywords, ips, digests = {}, {}, {}, {}
    for (key, _), raw in zip(CUSTOM_TARGET, (block_t, direct_t, proxy_t)):
        d_list, k_list, i_list = [], [], []
        for d in raw:
            if isinstance(d, str) and d not in seen:
                seen.add(d)
                kind = entry_kind(d)
                if kind == 'keyword':
                    k_list.append(d[len(KEYWORD):])
                elif kind == 'ip':
                    i_list.append(d)
                else:
                    d_list.append(d)
        domains[key] = tuple(d_list)
        keywords[key] = tuple(k_list)
        ips[key] = tuple(i_list)
        digests[(key, False)] = custom_digest(domains[key])
        digests[(key, True)] = custom_digest(ips[key])
    return domains, keywords, ips, digests


def _split_custom(s):
    try:
        return _split_custom_cached(*_custom_tuples(s))
    except TypeError:
        return _split_custom_cached(*_safe_custom_tuples(s))


def custom_lists(s, kind='domain'):
    """{setting key: [entries of this kind]} in rule order, each entry only in the first list that names it."""
    domains, keywords, ips, _ = _split_custom(s)
    src = keywords if kind == 'keyword' else (ips if kind == 'ip' else domains)
    return {k: list(v) for k, v in src.items()}


def custom_name(key, ip=False):
    """'custom_direct' -> 'custom-direct' (its domains) or 'custom-direct-ip' (its address blocks): the rule file's
    name in subscriptions."""
    return key.replace('_', '-') + ('-ip' if ip else '')


def custom_digest(domains):
    """Part of the rule file's address: it changes with the list (apps then fetch the new one), and nobody can
    ask for the owner's list without the address a subscription carries."""
    return hashlib.sha256('\n'.join(domains).encode()).hexdigest()[:16]


def custom_path(s, key, fmt, ip=False):
    """'/rules/custom-direct[-ip]-<digest>.<ext>' for one of the owner's lists, served by the panel."""
    ext = {'clash': 'txt', 'singbox': 'json', 'shadowrocket': 'list'}[fmt]
    _, _, _, digests = _split_custom(s)
    return '/rules/%s-%s.%s' % (custom_name(key, ip), digests[(key, bool(ip))], ext)


@functools.lru_cache(maxsize=32)
def _render_custom_file(entries_t, ip, ext):
    if ext == 'txt':          # mihomo rule provider, format text: "+." = the name and below; ipcidr: one block a line
        return 'text/plain; charset=utf-8', ''.join(('%s\n' if ip else '+.%s\n') % d for d in entries_t).encode()
    if ext == 'json':         # sing-box source rule set
        rule = {'ip_cidr': list(entries_t)} if ip else {'domain_suffix': list(entries_t)}
        return 'application/json', json.dumps({'version': 1, 'rules': [rule]}, separators=(',', ':')).encode()
    if ext == 'list':         # Shadowrocket RULE-SET
        return 'text/plain; charset=utf-8', ''.join(
            ('%s,%s\n' % (cidr_rule(d), d)) if ip else 'DOMAIN-SUFFIX,%s\n' % d for d in entries_t).encode()
    return None


def custom_file(s, name, digest, ext):
    """(content type, body) of one of the owner's lists as a rule file, or None when there is no such file now."""
    found = {custom_name(k, ip): (k, ip) for k, _ in CUSTOM_TARGET for ip in (False, True)}.get(name)
    if found is None:
        return None
    key, ip = found
    domains, _, ips, digests = _split_custom(s)
    entries = (ips if ip else domains)[key]
    if len(entries) <= CUSTOM_INLINE_MAX or digest != digests[(key, ip)]:
        return None
    return _render_custom_file(entries, ip, ext)


def cidr_rule(net):
    """'IP-CIDR' or 'IP-CIDR6': the rule type Clash and Shadowrocket use for this address block."""
    return 'IP-CIDR6' if ':' in net else 'IP-CIDR'


def safety_exceptions(s):
    """[(domain, target)] of the built-in names that must keep their route even under a broad entry of the
    owner's: Google's .cn names, the ad-list exceptions, banks and the AI services."""
    out = [(d, 'proxy') for d in FOREIGN_CN_PROXY] + [(d, 'direct') for d in BANK_DIRECT]
    if s.get('block_ads', True):
        out += [(d, 'proxy') for d in AD_EXCEPTIONS_PROXY] + [(d, 'cn') for d in AD_EXCEPTIONS_DIRECT]
    if s.get('ai_group', True):
        out += [(d, 'ai') for d in AI_SUFFIX + AI_HELPER_SUFFIX]
    return out


def _safety_exceptions_flags(block_ads, ai_group):
    out = [(d, 'proxy') for d in FOREIGN_CN_PROXY] + [(d, 'direct') for d in BANK_DIRECT]
    if block_ads:
        out += [(d, 'proxy') for d in AD_EXCEPTIONS_PROXY] + [(d, 'cn') for d in AD_EXCEPTIONS_DIRECT]
    if ai_group:
        out += [(d, 'ai') for d in AI_SUFFIX + AI_HELPER_SUFFIX]
    return out


def _broadly_covered_indexed(d, entries, parents, all_words):
    if d in entries or d in parents:
        return False
    idx = d.find('.')
    while idx != -1:
        if d[idx + 1:] in entries:
            return True
        idx = d.find('.', idx + 1)
    return any(w in d for w in all_words)


def broadly_covered(d, own, words):
    """True when an owner's entry covers d only as part of something larger (a parent domain or a keyword)
    and no entry names d or a name under it."""
    entries = {e for key, _ in CUSTOM_TARGET for e in own[key]}
    if d in entries or any(e.endswith('.' + d) for e in entries):
        return False
    parts = d.split('.')
    return (any('.'.join(parts[i:]) in entries for i in range(1, len(parts)))
            or any(w in d for key, _ in CUSTOM_TARGET for w in words[key]))


@functools.lru_cache(maxsize=32)
def _plan_bundle_cached(block_t, direct_t, proxy_t, block_ads, ai_group):
    plan = [('set', 'private', 'direct'), ('set', 'private-ip', 'direct')]
    seen = set()
    own, words, nets, _ = _split_custom_cached(block_t, direct_t, proxy_t)
    # A broad entry of the owner's (a whole top-level domain like "cn", a parent domain, a keyword) does not
    # swallow the built-in exceptions under it: services.googleapis.cn still goes through the proxy when the
    # direct list says "cn" (#426). An entry that names the exception itself, or a name under it, still wins.
    entries = {e for key, _ in CUSTOM_TARGET for e in own[key]}
    parents = set()
    for e in entries:
        idx = e.find('.')
        while idx != -1:
            parents.add(e[idx + 1:])
            idx = e.find('.', idx + 1)
    all_words = tuple(w for key, _ in CUSTOM_TARGET for w in words[key])
    for d, to in _safety_exceptions_flags(block_ads, ai_group):
        if _broadly_covered_indexed(d, entries, parents, all_words):
            seen.add(d)
            plan.append(('suffix', d, to))
    # The owner's own lists come first: block, then direct, then proxy (a domain in two lists: first wins).
    for key, to in CUSTOM_TARGET:
        seen.update(own[key])
        if len(own[key]) > CUSTOM_INLINE_MAX:
            plan.append(('custom', key, to))
        else:
            plan += [('suffix', d, to) for d in own[key]]
        plan += [('keyword', w, to) for w in words[key]]
        if len(nets[key]) > CUSTOM_INLINE_MAX:
            plan.append(('custom-ip', key, to))
        else:
            plan += [('cidr', n, to) for n in nets[key]]
    if block_ads:          # exceptions only matter when the ad list is in use
        for d in AD_EXCEPTIONS_PROXY:
            if d not in seen:
                seen.add(d)
                plan.append(('suffix', d, 'proxy'))
    for d in FOREIGN_CN_PROXY:
        if d not in seen:
            seen.add(d)
            plan.append(('suffix', d, 'proxy'))
    for d in BANK_DIRECT:                 # banks: before the ad, AI and proxy lists
        if d not in seen:
            seen.add(d)
            plan.append(('suffix', d, 'direct'))
    if block_ads:          # next to the banks: both are looked up by the Chinese resolver
        for d in AD_EXCEPTIONS_DIRECT:
            if d not in seen:
                seen.add(d)
                plan.append(('suffix', d, 'cn'))
    if ai_group:
        for d in AI_SUFFIX + AI_HELPER_SUFFIX:
            if d not in seen:
                seen.add(d)
                plan.append(('suffix', d, 'ai'))
        plan += [('cidr', n, 'ai') for n in AI_CIDR]
    if block_ads:
        plan.append(('set', 'ads', 'reject'))
    if ai_group:
        plan.append(('set', 'ai', 'ai'))
    for d in CN_DIRECT_SUFFIX + OFFICE_CLOUD_DIRECT:
        if d not in seen:                 # the owner's own lists win over the built-in direct list
            seen.add(d)
            plan.append(('suffix', d, 'cn'))
    plan += [('set', 'cn-download', 'cn'), ('set', 'steam-cn', 'cn'), ('set', 'apple-cn', 'cn'),
             ('set', 'microsoft-cn', 'cn'), ('set', 'telegram', 'proxy'), ('set', 'telegram-ip', 'proxy'),
             ('set', 'proxy', 'proxy'), ('set', 'cn', 'cn'), ('set', 'cn-ip', 'cn'), ('final', None, 'final')]
    plan_t = tuple(plan)
    dp_t = tuple((v, 'local' if to in ('direct', 'cn') else 'remote') for kind, v, to in plan_t
                 if kind == 'suffix' and to in ('direct', 'cn', 'proxy'))
    df_t = tuple((custom_name(v), 'local' if to == 'direct' else 'remote') for kind, v, to in plan_t
                 if kind == 'custom' and to in ('direct', 'proxy'))
    sets_t = tuple(m[1] for m in plan_t if m[0] == 'set')
    return plan_t, dp_t, df_t, sets_t


def _plan_bundle(s):
    block_ads = bool(s.get('block_ads', True))
    ai_group = bool(s.get('ai_group', True))
    try:
        return _plan_bundle_cached(*_custom_tuples(s), block_ads, ai_group)
    except TypeError:
        return _plan_bundle_cached(*_safe_custom_tuples(s), block_ads, ai_group)


def dns_plan(s):
    """[(domain, 'local' | 'remote')] for the domains route_plan names, in its order (first match wins): names
    sent direct are looked up by the Chinese resolver, names sent through the proxy by the remote one. Built
    from route_plan itself, so a domain the owner moved to the other list is looked up where its traffic goes
    (the cn list's catch-all would otherwise ask a Chinese resolver about Google's .cn names)."""
    return list(_plan_bundle(s)[1])


def dns_files(s):
    """[(rule file name, 'local' | 'remote')] for the owner's lists that go out as rule files (see dns_plan)."""
    return list(_plan_bundle(s)[2])


def route_plan(s):
    """Ordered (match, target) pairs shared by every client format.

    match: ('set', name) | ('suffix', domain) | ('keyword', word) | ('cidr', address block) |
           ('custom', setting key: its domains as a rule file) | ('custom-ip', setting key: its address blocks as a
           rule file) | ('final', None). Address blocks only match connections made to an address (no lookup).
    target: 'proxy' | 'direct' | 'reject' | 'ai' | 'cn' | 'final'
    """
    return list(_plan_bundle(s)[0])


def used_sets(s):
    return list(_plan_bundle(s)[3])


FORMATS = ('clash', 'singbox', 'shadowrocket')
MAX_RULE_DOWNLOAD_BYTES = 50 << 20
DOWNLOAD_DEADLINE = 10 * 60      # one rule download, in all: a trickling upstream must not hold the refresh lock
MRS_ZSTD_MAGIC = b'\x28\xb5\x2f\xfd'  # outer zstd frame; Mihomo's MRS marker is inside

MAX_SRS_DECODE_BYTES = 256 << 20   # bounded streaming validation, not a rule-set decode


def _valid_mrs_zstd_frame(data):
    """Check the complete outer Zstandard frame boundaries without needing a zstd dependency.

    This cannot verify the compressed contents or its checksum; those remain
    the rule client's job. It does reject truncated frames, reserved block
    types and HTTP-200 error bodies that merely start with the magic bytes.
    """
    if len(data) < 9:
        return False
    pos, blocks = 0, 0
    while pos < len(data):
        if data[pos:pos + 4] != MRS_ZSTD_MAGIC:
            return False
        pos += 4
        if pos >= len(data):
            return False
        descriptor = data[pos]
        pos += 1
        if descriptor & 0x08:       # reserved frame-header bit
            return False
        single = bool(descriptor & 0x20)
        dict_bytes = (0, 1, 2, 4)[descriptor & 3]
        flag = descriptor >> 6
        fcs_bytes = (1 if single else 0) if flag == 0 else (2, 4, 8)[flag - 1]
        hdr = dict_bytes + fcs_bytes + (0 if single else 1)
        if pos + hdr > len(data):
            return False
        pos += hdr
        while True:
            if pos + 3 > len(data) or blocks >= 100000:
                return False
            block = int.from_bytes(data[pos:pos + 3], 'little')
            pos += 3
            blocks += 1
            kind = (block >> 1) & 3
            if kind == 3:          # reserved block type
                return False
            payload_size = 1 if kind == 1 else block >> 3  # RLE has only one stored byte
            if pos + payload_size > len(data):
                return False
            pos += payload_size
            if block & 1:          # last block
                break
        if descriptor & 4:         # optional 4-byte content checksum
            if pos + 4 > len(data):
                return False
            pos += 4
    return pos == len(data)


def _valid_srs_zlib_stream(data):
    """Check SRS version and zlib checksum without allocating its expanded rule set."""
    if len(data) <= 6 or not data.startswith(b'SRS') or data[3] < 1:
        return False
    try:
        decoder = zlib.decompressobj()
        total = 0
        for offset in range(4, len(data), 65536):
            chunk = memoryview(data)[offset:offset + 65536]
            chunk_end = offset + len(chunk)
            while chunk:
                before = len(chunk)
                decoded = decoder.decompress(chunk, 1 << 20)
                total += len(decoded)
                if total > MAX_SRS_DECODE_BYTES:
                    return False
                if decoder.eof:
                    return not decoder.unused_data and chunk_end == len(data)
                chunk = decoder.unconsumed_tail
                if len(chunk) == before and not decoded:
                    return False
        return decoder.eof and not decoder.unused_data
    except zlib.error:
        return False



def ext(fmt):
    return {'clash': 'mrs', 'singbox': 'srs', 'shadowrocket': 'list'}[fmt]


def branch(fmt):
    return 'sing' if fmt == 'singbox' else 'meta'


def _plain_domain(v):
    return bool(v) and not v.startswith('.') and all(c.isalnum() or c in '.-_' for c in v)


def to_shadowrocket(data, kind):
    """meta-rules-dat .list text -> Shadowrocket rule-set lines."""
    out = []
    for line in data.decode('utf-8', 'replace').splitlines():
        v = line.strip()
        if not v or v.startswith('#'):
            continue
        if kind == 'geoip':
            try:
                net = ipaddress.ip_network(v, strict=False)
            except ValueError:
                continue
            out.append('%s,%s' % ('IP-CIDR' if net.version == 4 else 'IP-CIDR6', net))
        elif v.startswith('+.') or v.startswith('.'):
            name = v[2:] if v.startswith('+.') else v[1:]
            if _plain_domain(name):          # a comma would add a policy field to the Shadowrocket rule
                out.append('DOMAIN-SUFFIX,' + name)
        elif _plain_domain(v):
            out.append('DOMAIN,' + v)
        # anything else (regex/keyword forms) has no safe Shadowrocket equivalent and is skipped
    return ('\n'.join(out) + '\n').encode()


def _rule_payload(url, fmt):
    """Reject 200 error documents and wrong binary framing before cache publication."""
    data = _fetch(url)
    # Both mirrors sometimes return a branded error page with HTTP 200. That
    # is never a valid .mrs/.srs or a MetaCubeX text rule list. Avoid silently
    # replacing the last working rules with an HTML/JSON error response.
    head = data[:256].lstrip().lower()
    if head.startswith((b'<!doctype', b'<html', b'<?xml', b'{"message"', b'{"error"')):
        raise OSError('rule download returned an error document')
    # Mihomo's .mrs is a Zstandard stream: its inner MRS + version marker is
    # written via zstd.NewWriter and is NOT the on-disk file prefix.
    # sing-box writes 'SRS' + version directly before its zlib payload.
    # These are framing checks, not substitutes for full client-side parsing.
    if fmt == 'clash' and not _valid_mrs_zstd_frame(data):
        raise OSError('invalid or truncated MRS Zstandard frame')
    if fmt == 'singbox' and not _valid_srs_zlib_stream(data):
        raise OSError('invalid or truncated SRS zlib stream')
    return data


def fetch_converted(name, fmt):
    try:
        data = _rule_payload(upstream_url(name, fmt, cdn=False), fmt)
    except OSError:
        data = _rule_payload(upstream_url(name, fmt, cdn=True), fmt)
    return to_shadowrocket(data, SETS[name][0]) if fmt == 'shadowrocket' else data


def local_file(name, fmt):
    return os.path.join(paths.RULES, '%s.%s' % (name, ext(fmt)))


def upstream_url(name, fmt, cdn=False):
    kind, fname = SETS[name]
    return (CDN if cdn else UPSTREAM) % (branch(fmt), kind, fname, ext(fmt))


def mrs_behavior(name):
    return 'ipcidr' if SETS[name][0] == 'geoip' else 'domain'


def _content_length(headers):
    if not headers:
        return None
    raw = (headers.get_all('Content-Length') or []) if hasattr(headers, 'get_all') else (
        [headers['Content-Length']] if 'Content-Length' in headers else [])
    if not raw:
        return None
    vals = []
    for item in raw:
        for part in str(item).split(','):
            s = part.strip()
            if not s or not s.isascii() or not s.isdecimal():
                raise OSError('invalid Content-Length')
            vals.append(int(s))
    if len(set(vals)) != 1:
        raise OSError('conflicting Content-Length')
    return vals[0]


def _fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={'User-Agent': 'vps2vpn-rules'})
    try:
        with netio.urlopen(req, DOWNLOAD_DEADLINE, timeout=timeout) as r:
            headers = getattr(r, 'headers', None)
            te_vals = ((headers.get_all('Transfer-Encoding') or []) if hasattr(headers, 'get_all')
                       else ([headers.get('Transfer-Encoding')] if headers.get('Transfer-Encoding') else [])) if headers else []
            chunked = bool(getattr(r, 'chunked', False)) or any('chunked' in str(v).lower() for v in te_vals)
            expected = None if chunked else _content_length(headers)
            if expected is not None and expected > MAX_RULE_DOWNLOAD_BYTES:
                raise OSError('rule download exceeds %d bytes' % MAX_RULE_DOWNLOAD_BYTES)
            # Reading precisely the limit would silently publish a truncated
            # binary rule set. A one-byte lookahead makes oversized responses a
            # recoverable error so the CDN fallback or old mirror remains in use.
            data = r.read(MAX_RULE_DOWNLOAD_BYTES + 1)
            if len(data) > MAX_RULE_DOWNLOAD_BYTES:
                raise OSError('rule download exceeds %d bytes' % MAX_RULE_DOWNLOAD_BYTES)
            if expected is not None and len(data) != expected:
                raise OSError('incomplete rule download (%d of %d bytes)' % (len(data), expected))
            return data
    except http.client.HTTPException as e:
        raise OSError(str(e) or type(e).__name__) from e


def refresh(log=print):
    """Download every rule set. A bad or suspiciously small download keeps the old file."""
    os.makedirs(paths.RULES, exist_ok=True)
    ok = 0
    for name in SETS:
        for fmt in FORMATS:
            dst = local_file(name, fmt)
            try:
                data = fetch_converted(name, fmt)
            except OSError as e:
                log('rules: %s.%s download failed: %s' % (name, ext(fmt), e))
                continue
            old = os.path.getsize(dst) if os.path.exists(dst) else 0
            if len(data) < 16 or (old and len(data) < old * 0.5):
                log('rules: %s.%s looks wrong (%d bytes, had %d), keeping the old copy' % (name, ext(fmt), len(data), old))
                continue
            paths.write_atomic(dst, data, 0o644)
            ok += 1
    return ok


def mirror_status():
    """Snapshot over the expected SETS x FORMATS rule files: {expected, present, missing, age}."""
    now = time.time()
    expected = len(SETS) * len(FORMATS)
    mtimes = []
    missing = 0
    for name in SETS:
        for fmt in FORMATS:
            p = local_file(name, fmt)
            try:
                st = os.stat(p)
            except OSError:
                missing += 1
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size <= 0:
                missing += 1
                continue
            mtimes.append(st.st_mtime)
    age = max(0, int(now - min(mtimes))) if mtimes else None
    return {'expected': expected, 'present': len(mtimes), 'missing': missing, 'age': age}


def mirror_age():
    return mirror_status()['age']


def incomplete():
    """True while some expected rule file is missing or empty."""
    return mirror_status()['missing'] > 0


_refresh_lock = threading.Lock()


def refresh_in_background(log=print):
    def go():
        if _refresh_lock.acquire(blocking=False):
            try:
                refresh(log)
            finally:
                _refresh_lock.release()
    threading.Thread(target=go, daemon=True).start()
