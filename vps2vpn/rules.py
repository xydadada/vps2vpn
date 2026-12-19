"""Routing rule sets for clients, mirrored on the server so clients in China load them fast.

Rule data comes from MetaCubeX/meta-rules-dat (built from v2fly domain-list-community and
GeoIP data): `.mrs` files for Clash/mihomo, `.srs` files for sing-box, and `.list` text files that are
rewritten into Shadowrocket's rule-set syntax (DOMAIN-SUFFIX / DOMAIN / IP-CIDR lines).
"""
import concurrent.futures
import functools
import hashlib
import http.client
import ipaddress
import json
import os
import re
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


@functools.lru_cache(maxsize=8)
def _split_custom(lists):
    """The owner's three lists (block, direct, proxy, as tuples) split by kind, each entry only in the first list
    that names it: {kind: {setting key: (entries...)}}. Cached on the lists themselves, so a change misses."""
    seen, out = set(), {'domain': {}, 'keyword': {}, 'ip': {}}
    for (key, _), entries in zip(CUSTOM_TARGET, lists):
        split = {'domain': [], 'keyword': [], 'ip': []}
        for d in entries:
            if isinstance(d, str) and d not in seen:
                seen.add(d)
                kind = entry_kind(d)
                split[kind].append(d[len(KEYWORD):] if kind == 'keyword' else d)
        for kind, got in split.items():
            out[kind][key] = tuple(got)
    return out


def _custom_split(s):
    lists = tuple(tuple(s.get(key) or ()) for key, _ in CUSTOM_TARGET)
    try:
        return _split_custom(lists)
    except TypeError:                     # a hand-edited backup with a non-text entry: it is skipped anyway
        return _split_custom(tuple(tuple(d for d in x if isinstance(d, str)) for x in lists))


def custom_lists(s, kind='domain'):
    """{setting key: [entries of this kind]} in rule order, each entry only in the first list that names it.
    (Split once per version of the lists: an owner's imported list can hold thousands of entries.)"""
    return {key: list(v) for key, v in _custom_split(s)[kind].items()}


def custom_name(key, ip=False):
    """'custom_direct' -> 'custom-direct' (its domains) or 'custom-direct-ip' (its address blocks): the rule file's
    name in subscriptions."""
    return key.replace('_', '-') + ('-ip' if ip else '')


def custom_digest(domains):
    """Part of the rule file's address: it changes with the list (apps then fetch the new one), and nobody can
    ask for the owner's list without the address a subscription carries."""
    return _digest(tuple(domains))


@functools.lru_cache(maxsize=16)
def _digest(domains):
    return hashlib.sha256('\n'.join(domains).encode()).hexdigest()[:16]


def custom_path(s, key, fmt, ip=False):
    """'/rules/custom-direct[-ip]-<digest>.<ext>' for one of the owner's lists, served by the panel."""
    ext = {'clash': 'txt', 'singbox': 'json', 'shadowrocket': 'list'}[fmt]
    entries = custom_lists(s, 'ip' if ip else 'domain')[key]
    return '/rules/%s-%s.%s' % (custom_name(key, ip), custom_digest(entries), ext)


_CUSTOM_NAME_MAP = {custom_name(k, ip): (k, ip) for k, _ in CUSTOM_TARGET for ip in (False, True)}


@functools.lru_cache(maxsize=12)
def _render_custom_file(ip, entries, ext):
    if ext == 'txt':          # mihomo rule provider, format text: "+." = the name and below; ipcidr: one block a line
        return 'text/plain; charset=utf-8', ''.join(('%s\n' if ip else '+.%s\n') % d for d in entries).encode()
    if ext == 'json':         # sing-box source rule set
        rule = {'ip_cidr': list(entries)} if ip else {'domain_suffix': list(entries)}
        return 'application/json', json.dumps({'version': 1, 'rules': [rule]}, separators=(',', ':')).encode()
    if ext == 'list':         # Shadowrocket RULE-SET
        return 'text/plain; charset=utf-8', ''.join(
            ('%s,%s\n' % (cidr_rule(d), d)) if ip else 'DOMAIN-SUFFIX,%s\n' % d for d in entries).encode()
    return None


def custom_file(s, name, digest, ext):
    """(content type, body) of one of the owner's lists as a rule file, or None when there is no such file now."""
    found = _CUSTOM_NAME_MAP.get(name)
    if found is None:
        return None
    key, ip = found
    entries = _custom_split(s)['ip' if ip else 'domain'][key]
    if len(entries) <= CUSTOM_INLINE_MAX or digest != _digest(entries):
        return None
    return _render_custom_file(ip, entries, ext)


def cidr_rule(net):
    """'IP-CIDR' or 'IP-CIDR6': the rule type Clash and Shadowrocket use for this address block."""
    return 'IP-CIDR6' if ':' in net else 'IP-CIDR'


def dns_entries(s):
    """Yield inline suffixes and domain files together, in the same first-match order as routing."""
    seen = set()
    for kind, value, to in _route_plan_tuple(s):
        if to not in ('direct', 'cn', 'proxy'):
            continue
        where = 'remote' if to == 'proxy' else 'local'
        if kind == 'custom':
            yield kind, custom_name(value), where
        elif kind == 'suffix':
            # Mihomo groups adjacent suffixes in a longest-match trie. A later, more specific name must
            # not undo a member's earlier parent rule. An earlier child followed by a parent is valid.
            candidate = value
            while candidate and candidate not in seen:
                candidate = candidate.partition('.')[2]
            if not candidate:
                seen.add(value)
                yield kind, value, where


def dns_plan(s):
    """The inline domain part of dns_entries, with each name's effective resolver."""
    return [(v, where) for kind, v, where in dns_entries(s) if kind == 'suffix']


def dns_files(s):
    """[(rule file name, 'local' | 'remote')] for the owner's lists that go out as rule files (see dns_plan)."""
    return [(v, where) for kind, v, where in dns_entries(s) if kind == 'custom']


def safety_exceptions(s):
    """[(domain, target)] of the built-in names that must keep their route even under a broad entry of the
    owner's: Google's .cn names, the ad-list exceptions, banks and the AI services."""
    out = [(d, 'proxy') for d in FOREIGN_CN_PROXY] + [(d, 'direct') for d in BANK_DIRECT]
    if s.get('block_ads', True):
        out += [(d, 'proxy') for d in AD_EXCEPTIONS_PROXY] + [(d, 'cn') for d in AD_EXCEPTIONS_DIRECT]
    if s.get('ai_group', True):
        out += [(d, 'ai') for d in AI_SUFFIX + AI_HELPER_SUFFIX]
    return out


@functools.lru_cache(maxsize=8)
def _coverage(domains):
    """(every domain entry, every name some entry lies under) for the owner's domain lists: built once per version
    of the lists, so checking the built-in exceptions against thousands of entries is a set lookup each."""
    entries = frozenset(e for key_entries in domains for e in key_entries)
    parents = set()
    for e in entries:
        parts = e.split('.')
        parents.update('.'.join(parts[i:]) for i in range(1, len(parts)))
    return entries, frozenset(parents)


def broadly_covered(d, own, words, coverage=None):
    """True when an owner's entry covers d only as part of something larger (a parent domain or a keyword)
    and no entry names d or a name under it."""
    cov = coverage or _coverage(tuple(tuple(own[key]) for key, _ in CUSTOM_TARGET))
    return _broadly(d, (cov,), [w for ws in words.values() for w in ws])


def _broadly(d, coverages, words):
    """broadly_covered over several lists' coverage at once (the owner's, a member's)."""
    if any(d in entries or d in parents for entries, parents in coverages):
        return False
    parts = d.split('.')
    return (any('.'.join(parts[i:]) in entries for entries, _ in coverages for i in range(1, len(parts)))
            or any(w in d for w in words))


# A member's own lists (prefs.LISTS order) as route_plan places them: after the owner's block list (a hard rule a
# member cannot get around) and before the owner's direct and proxy lists (#468).
MEMBER_TARGET = (('member_block', 'reject'), ('member_direct', 'direct'), ('member_proxy', 'proxy'))


@functools.lru_cache(maxsize=64)
def _split_member(member, blocked):
    """A member's three lists (block, direct, proxy) split by kind like _split_custom, each entry only in the first
    of them that names it, and none the owner already blocks (`blocked`: the owner's block list as is)."""
    seen, out = set(blocked), {'domain': {}, 'keyword': {}, 'ip': {}}
    for (key, _), entries in zip(MEMBER_TARGET, member + ((),) * (len(MEMBER_TARGET) - len(member))):
        split = {'domain': [], 'keyword': [], 'ip': []}
        for d in entries:
            if isinstance(d, str) and d not in seen:
                seen.add(d)
                kind = entry_kind(d)
                split[kind].append(d[len(KEYWORD):] if kind == 'keyword' else d)
        for kind, got in split.items():
            out[kind][key] = tuple(got)
    return out


# one per member with rules of their own as well: 64 keeps the busy ones without rebuilding each request
@functools.lru_cache(maxsize=64)
def _route_plan_cached(block_ads, ai_group, lists, member=()):
    split = _split_custom(lists)
    own, words, nets = split['domain'], split['keyword'], split['ip']
    coverages = [_coverage(tuple(own[key] for key, _ in CUSTOM_TARGET))]
    order = list(CUSTOM_TARGET)
    if any(member):
        # The owner's lists keep their own split (and so their rule files' addresses): a member's entry that is
        # in one of them as well only adds a rule that comes first.
        msplit = _split_member(member, lists[0])
        own, words, nets = dict(own, **msplit['domain']), dict(words, **msplit['keyword']), dict(nets, **msplit['ip'])
        coverages.append(_coverage(tuple(msplit['domain'][key] for key, _ in MEMBER_TARGET)))
        order = [CUSTOM_TARGET[0]] + list(MEMBER_TARGET) + list(CUSTOM_TARGET[1:])
    plan = [('set', 'private', 'direct'), ('set', 'private-ip', 'direct')]
    seen = set()
    all_words = [w for key, _ in order for w in words[key]]
    ex_s = {'block_ads': block_ads, 'ai_group': ai_group}
    for d, to in safety_exceptions(ex_s):
        if _broadly(d, coverages, all_words):
            seen.add(d)
            plan.append(('suffix', d, to))
    for key, to in order:
        seen.update(own[key])
        # a member's list is short (prefs.LIST_MAX) and always inline: a rule file is served for the owner's only
        if len(own[key]) > CUSTOM_INLINE_MAX and key.startswith('custom_'):
            plan.append(('custom', key, to))
        else:
            plan += [('suffix', d, to) for d in own[key]]
        plan += [('keyword', w, to) for w in words[key]]
        if len(nets[key]) > CUSTOM_INLINE_MAX and key.startswith('custom_'):
            plan.append(('custom-ip', key, to))
        else:
            plan += [('cidr', n, to) for n in nets[key]]
    if block_ads:
        for d in AD_EXCEPTIONS_PROXY:
            if d not in seen:
                seen.add(d)
                plan.append(('suffix', d, 'proxy'))
    for d in FOREIGN_CN_PROXY:
        if d not in seen:
            seen.add(d)
            plan.append(('suffix', d, 'proxy'))
    for d in BANK_DIRECT:
        if d not in seen:
            seen.add(d)
            plan.append(('suffix', d, 'direct'))
    if block_ads:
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
        if d not in seen:
            seen.add(d)
            plan.append(('suffix', d, 'cn'))
    plan += [('set', 'cn-download', 'cn'), ('set', 'steam-cn', 'cn'), ('set', 'apple-cn', 'cn'),
             ('set', 'microsoft-cn', 'cn'), ('set', 'telegram', 'proxy'), ('set', 'telegram-ip', 'proxy'),
             ('set', 'proxy', 'proxy'), ('set', 'cn', 'cn'), ('set', 'cn-ip', 'cn'), ('final', None, 'final')]
    return tuple(plan)


def _route_plan_tuple(s):
    lists = tuple(tuple(s.get(key) or ()) for key, _ in CUSTOM_TARGET)
    block_ads = bool(s.get('block_ads', True))
    ai_group = bool(s.get('ai_group', True))
    member = s.get('member_rules') or ()           # prefs.apply: a member's own (block, direct, proxy)
    try:
        return _route_plan_cached(block_ads, ai_group, lists, member)
    except TypeError:
        clean = tuple(tuple(d for d in x if isinstance(d, str)) for x in lists)
        member = tuple(tuple(d for d in x if isinstance(d, str)) for x in member if isinstance(x, (list, tuple)))
        return _route_plan_cached(block_ads, ai_group, clean, member)


def route_plan(s):
    """Ordered (match, target) pairs shared by every client format.

    match: ('set', name) | ('suffix', domain) | ('keyword', word) | ('cidr', address block) |
           ('custom', setting key: its domains as a rule file) | ('custom-ip', setting key: its address blocks as a
           rule file) | ('final', None). Address blocks only match connections made to an address (no lookup).
    target: 'proxy' | 'direct' | 'reject' | 'ai' | 'cn' | 'final'
    """
    return list(_route_plan_tuple(s))


def used_sets(s):
    return [m[1] for m in _route_plan_tuple(s) if m[0] == 'set']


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


_PLAIN_ASCII_RE = re.compile(r'\A(?!\.)[A-Za-z0-9._-]+\Z')
REFRESH_WORKERS = 6


def _plain_domain(v):
    if not v:
        return False
    if v.isascii():
        return _PLAIN_ASCII_RE.match(v) is not None
    return not v.startswith('.') and all(c.isalnum() or c in '.-_' for c in v)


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


def _refresh_one(name, fmt, log_lock, log):
    dst = local_file(name, fmt)
    try:
        data = fetch_converted(name, fmt)
    except OSError as e:
        with log_lock:
            log('rules: %s.%s download failed: %s' % (name, ext(fmt), e))
        return 0
    old = os.path.getsize(dst) if os.path.exists(dst) else 0
    if len(data) < 16 or (old and len(data) < old * 0.5):
        with log_lock:
            log('rules: %s.%s looks wrong (%d bytes, had %d), keeping the old copy' % (name, ext(fmt), len(data), old))
        return 0
    paths.write_atomic(dst, data, 0o644)
    return 1


def refresh(log=print):
    """Download every rule set concurrently. A bad or suspiciously small download keeps the old file."""
    os.makedirs(paths.RULES, exist_ok=True)
    tasks = [(name, fmt) for name in SETS for fmt in FORMATS]
    log_lock = threading.Lock()
    with concurrent.futures.ThreadPoolExecutor(max_workers=REFRESH_WORKERS) as pool:
        futs = [pool.submit(_refresh_one, name, fmt, log_lock, log) for name, fmt in tasks]
        return sum(f.result() for f in futs)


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
