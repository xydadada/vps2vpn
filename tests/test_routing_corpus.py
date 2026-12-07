"""Where common names end up, in all three subscription formats (#426 item 7).

The built-in rule lists are not in CI, so small stand-ins play them (FAKE_SETS: the names each list would hold,
as suffixes or keywords). Each format's rules are read the way its app reads them, first match wins, and every
name must go the same way in Clash, sing-box and Shadowrocket, and where the corpus expects."""
import re
import unittest

from tests.test_053_subs import _SubBase, _mk
from vps2vpn import db, subscription

BASE = 'https://192.0.2.1:8443'

# rule list -> (suffixes, keywords); a stand-in for the real list, holding names the corpus uses
FAKE_SETS = {
    'ads': ({'doubleclick.net', 'umeng.com', 'google-analytics.com', 'segment.io', 'getui.com', 'adnxs.com'}, set()),
    'ai': ({'openai.com', 'anthropic.com', 'huggingface.co'}, set()),
    'cn-download': ({'game-download.example.cn'}, set()),
    'steam-cn': (set(), set()),
    'apple-cn': ({'apple.com.cn'}, set()),
    'microsoft-cn': (set(), set()),
    'telegram': ({'telegram.org', 't.me'}, set()),
    'proxy': ({'google.com', 'youtube.com', 'github.com', 'twitter.com', 'stripe.com', 'icbc.com', 'microsoft.com',
               'windowsupdate.com'}, {'google'}),
    'cn': ({'cn', 'baidu.com', 'qq.com', 'taobao.com', 'alipay.com', 'getui.com'}, set()),
    'private': ({'lan', 'local'}, set()),
}

# name -> where it goes with the default settings
CORPUS = {
    'www.google.com': 'proxy', 'mail.google.com': 'proxy', 'www.youtube.com': 'proxy', 'github.com': 'proxy',
    'services.googleapis.cn': 'proxy', 'www.google.cn': 'proxy', 'www.google-analytics.com': 'proxy',
    'www.baidu.com': 'cn', 'news.qq.com': 'cn', 'some-site.cn': 'cn', 'item.taobao.com': 'cn',
    'ad.doubleclick.net': 'reject', 'ib.adnxs.com': 'reject',
    'sdk.getui.com': 'cn', 'msg.umeng.com': 'cn', 'alog.umeng.com': 'cn',
    'chat.openai.com': 'ai', 'claude.ai': 'ai', 'api.anthropic.com': 'ai', 'huggingface.co': 'ai',
    'js.stripe.com': 'ai', 'api.statsig.com': 'ai', 'api.segment.io': 'ai', 'o1.ingest.sentry.io': 'ai',
    'mybank.icbc.com': 'direct', 'www.pinganbank.com': 'direct', 'mclient.alipay.com': 'direct',
    'download.windowsupdate.com': 'cn', 'teams.microsoft.com': 'cn', 'outlook.office.com': 'cn',
    'www.microsoft.com': 'proxy', 'www.apple.com.cn': 'cn', 'game-download.example.cn': 'cn',
    't.me': 'proxy', 'web.telegram.org': 'proxy', 'printer.lan': 'direct',
    'unknown.example': 'final',
}


def _suffix(name, d):
    return name == d or name.endswith('.' + d)


def _in_set(name, setname):
    suffixes, words = FAKE_SETS.get(setname, (set(), set()))
    return any(_suffix(name, d) for d in suffixes) or any(w in name for w in words)


def _canon(s):
    m = {v: k for k, v in subscription.names(s).items()}
    m.update({'DIRECT': 'direct', 'direct': 'direct', 'REJECT': 'reject'})
    return m


QUIC_PROXIED = ('proxy', 'ai', 'final')
_SUB = re.compile(r'\((DOMAIN-SUFFIX|DOMAIN-KEYWORD|RULE-SET|IP-CIDR6?),([^,()]+)')


def clash_target(conf, name, canon, quic=False):
    """Where a connection to name goes; quic: a UDP packet to port 443."""
    for line in conf['rules']:
        if line.startswith('AND,('):
            assert line.startswith('AND,((NETWORK,UDP),(DST-PORT,443)') and line.endswith(',REJECT'), line
            subs = _SUB.findall(line)
            if quic and (not subs or any(
                    (k == 'DOMAIN-SUFFIX' and _suffix(name, v)) or (k == 'DOMAIN-KEYWORD' and v in name)
                    or (k == 'RULE-SET' and conf['rule-providers'][v]['behavior'] == 'domain' and _in_set(name, v))
                    for k, v in subs)):
                return 'reject'
            continue
        kind, value, target = (line.split(',') + ['', ''])[:3]
        if kind == 'MATCH':
            return canon[value]
        hit = ((kind == 'DOMAIN-SUFFIX' and _suffix(name, value)) or (kind == 'DOMAIN' and name == value)
               or (kind == 'DOMAIN-KEYWORD' and value in name)
               or (kind == 'RULE-SET' and conf['rule-providers'][value]['behavior'] == 'domain'
                   and _in_set(name, value)))
        if hit:
            return canon[target]
    return None


def singbox_target(conf, name, canon, quic=False):
    tags = {o['tag'] for o in conf['outbounds']}
    for r in conf['route']['rules']:
        if 'action' in r and r['action'] != 'reject':
            continue                                    # sniff, hijack-dns, resolve
        if 'network' in r:
            assert r['network'] == ['udp'] and r['port'] == [443] and r['action'] == 'reject', r
            if not quic:
                continue
            if set(r) == {'network', 'port', 'action'}:
                return 'reject'
        hit = (any(_suffix(name, d) for d in r.get('domain_suffix', ()))
               or any(w in name for w in r.get('domain_keyword', ()))
               or ('rule_set' in r and _in_set(name, r['rule_set'])))
        if hit:
            if r.get('action') == 'reject':
                return 'reject'
            assert r['outbound'] in tags, r
            return canon[r['outbound']]
    return canon[conf['route']['final']]


def shadowrocket_target(conf, name, canon):
    rule_lines = conf.split('\n[Rule]\n', 1)[1].splitlines()
    for line in rule_lines:
        parts = line.split(',')
        kind = parts[0]
        if kind == 'FINAL':
            return canon[parts[1]]
        value, target = parts[1], parts[2]
        if kind == 'RULE-SET':
            value = value.rsplit('/', 1)[-1].rsplit('.', 1)[0]
            hit = _in_set(name, value)
        else:
            hit = ((kind == 'DOMAIN-SUFFIX' and _suffix(name, value)) or (kind == 'DOMAIN-KEYWORD' and value in name))
        if hit:
            return canon[target]
    return None


class RoutingCorpus(_SubBase):
    def check(self, s, corpus):
        u = _mk('corpus', 10)
        canon = _canon(s)
        confs = (subscription.clash(s, u, BASE), subscription.singbox(s, u, BASE),
                 subscription.shadowrocket(s, u, BASE))
        for name, want in corpus.items():
            got = (clash_target(confs[0], name, canon), singbox_target(confs[1], name, canon),
                   shadowrocket_target(confs[2], name, canon))
            self.assertEqual(got, (want,) * 3, name)
            # QUIC (#426 item 8): refused where the connection would go through the proxy, unless switched off
            quic = 'reject' if want in QUIC_PROXIED and s.get('block_quic', True) else want
            got = (clash_target(confs[0], name, canon, quic=True), singbox_target(confs[1], name, canon, quic=True))
            self.assertEqual(got, (quic,) * 2, name + ' (QUIC)')

    def test_defaults(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True)
        self.check(db.settings(), CORPUS)

    def test_owner_lists_and_broad_entries(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True,
                        custom_direct=['cn', 'github.com'], custom_proxy=['icbc.com', 'com.cn'],
                        custom_block=['keyword:tracker', 'google-analytics.com'])
        want = dict(CORPUS)
        want.update({
            'github.com': 'direct',                     # the owner's own choice
            'mybank.icbc.com': 'proxy',                 # named by the owner: wins over the bank list
            'www.google-analytics.com': 'reject',       # named by the owner: wins over the exception
            'some-site.cn': 'direct', 'game-download.example.cn': 'direct',
            'www.apple.com.cn': 'direct',               # "cn" (direct) comes before "com.cn" (proxy): lists go
                                                        # block, direct, proxy
            'services.googleapis.cn': 'proxy',          # under "cn", but a built-in exception: stays
            'www.google.cn': 'proxy',
            'web.tracker.example': 'reject',
        })
        self.check(db.settings(), want)

    def test_without_ads_or_ai_group(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True, block_ads=False, ai_group=False)
        want = dict(CORPUS)
        want.update({'ad.doubleclick.net': 'final', 'ib.adnxs.com': 'final', 'chat.openai.com': 'final',
                     'claude.ai': 'final', 'api.anthropic.com': 'final', 'huggingface.co': 'final',
                     'js.stripe.com': 'proxy', 'api.statsig.com': 'final', 'api.segment.io': 'final',
                     'o1.ingest.sentry.io': 'final', 'msg.umeng.com': 'final', 'alog.umeng.com': 'final'})
        self.check(db.settings(), want)

    def test_quic_allowed(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True, block_quic=False)
        s = db.settings()
        self.check(s, CORPUS)
        u = _mk('corpus2', 10)
        self.assertFalse([r for r in subscription.clash(s, u, BASE)['rules'] if r.startswith('AND')])
        self.assertFalse([r for r in subscription.singbox(s, u, BASE)['route']['rules'] if 'network' in r])

    def test_quic_rules_are_few(self):
        db.set_settings(hy2_enabled=True, reality_enabled=True)
        s = db.settings()
        u = _mk('corpus3', 10)
        quic = [r for r in subscription.clash(s, u, BASE)['rules'] if r.startswith('AND')]
        self.assertLessEqual(len(quic), 6, quic)          # one per run of proxied rules, not one per rule
        self.assertEqual(quic[-1], 'AND,((NETWORK,UDP),(DST-PORT,443)),REJECT')
        sb = subscription.singbox(s, u, BASE)['route']['rules']
        self.assertEqual(sb[-1], {'network': ['udp'], 'port': [443], 'action': 'reject'})


if __name__ == '__main__':
    unittest.main()
