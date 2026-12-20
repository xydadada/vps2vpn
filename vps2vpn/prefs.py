"""A member's own routing choices (#468), kept as JSON in the account's `prefs` column.

The admin's settings stay the default for everyone. A member may override six routing switches for their own
subscription (each one: follow the admin / on / off), and keep three short lists of their own (block, direct,
proxy). What the admin made a hard rule stays theirs alone: BitTorrent is refused on the server itself (Xray,
sing-box), and the admin's block list comes before every rule of a member's (rules.route_plan). The admin can
turn the whole feature off ("member_routing"); the stored choices then wait unused.

Everything here builds on subscription.for_account, the one place a subscription and its config_version take
their settings from, so an account's changes never reach another account's subscription or cached version.
"""
import json
import re

# The switches a member may set for their own subscription, as the admin panel's setting names.
SWITCHES = ('tcp_first', 'block_ads', 'ai_group', 'sub_compact', 'sub_flags', 'auto_all_rates')
# A member's lists, in rule order after the admin's block list (rules.route_plan): block, then direct, then proxy.
LISTS = ('block', 'direct', 'proxy')
LIST_MAX = 100              # entries per list: every one is written into the subscription itself
# A row can contain 300 quoted ASCII entries plus all switches. Even ENTRY_RE's optional
# keyword prefix fits in this bound. The backup reader must accept these same rows.
STORED_MAX = 80 << 10
# What a cleaned entry looks like (web.clean_own_list): a domain, "keyword:word" or an address block. Checked
# again on every read, since a backup can be edited: an entry is written into Clash, sing-box and Shadowrocket
# rule lines, where a comma or a line break would start a rule of its own.
ENTRY_RE = re.compile(r'(?:keyword:)?[a-z0-9][a-z0-9._:/-]{0,252}\Z')


def _admin_default(key):
    from . import db
    return db.DEFAULTS[key]


def allowed(s):
    """The admin lets members choose (the default)."""
    return s.get('member_routing', True) is not False


def load(u):
    """{'switches': {key: True/False}, 'lists': {'block': [...], ...}} from the account's column; anything
    malformed (a hand-edited backup) is left out, never an error: the subscription must still work."""
    raw = ''
    try:
        raw = u['prefs'] or ''
    except (KeyError, IndexError, TypeError):
        pass
    out = {'switches': {}, 'lists': {k: [] for k in LISTS}}
    if not isinstance(raw, str) or not raw or len(raw) > STORED_MAX:
        return out
    try:
        data = json.loads(raw)
    except ValueError:
        return out
    if not isinstance(data, dict):
        return out
    sw = data.get('switches')
    if isinstance(sw, dict):
        out['switches'] = {k: sw[k] for k in SWITCHES if type(sw.get(k)) is bool}
    ls = data.get('lists')
    if isinstance(ls, dict):
        for k in LISTS:
            v = ls.get(k)
            if isinstance(v, list):
                seen = []
                for e in v:
                    if isinstance(e, str) and ENTRY_RE.match(e) and e not in seen:
                        seen.append(e)
                out['lists'][k] = seen[:LIST_MAX]
    return out


def dump(p):
    """The column's text: '' when nothing is set, so an account that never chose anything stays as it was."""
    sw = {k: v for k, v in p['switches'].items() if k in SWITCHES and type(v) is bool}
    ls = {k: list(p['lists'].get(k) or ()) for k in LISTS if p['lists'].get(k)}
    if not sw and not ls:
        return ''
    data = {}
    if sw:
        data['switches'] = sw
    if ls:
        data['lists'] = ls
    return json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def apply(s, u):
    """The settings this account's subscription is built from: the admin's, with the member's own choices on
    top. Returns `s` itself when there is nothing to change (the common case: no copy of the admin's lists)."""
    if not allowed(s):
        return s
    p = load(u)
    lists = {k: tuple(v) for k, v in p['lists'].items() if v}
    if not p['switches'] and not lists:
        return s
    out = dict(s, **p['switches'])
    if lists:
        out['member_rules'] = tuple(lists.get(k, ()) for k in LISTS)
    return out


def view(s, u):
    """For the member page: each switch's own value (None = follows the admin) and the admin's value, and the
    lists. None when the admin has not opened this to members."""
    if not allowed(s):
        return None
    p = load(u)
    return {'switches': {k: {'mine': p['switches'].get(k), 'admin': bool(s.get(k, _admin_default(k)))}
                         for k in SWITCHES},
            'lists': p['lists'], 'max': LIST_MAX}


def merged(u, switches=None, lists=None):
    """The account's choices with a change on top: `switches` {key: True/False/None (follow the admin)},
    `lists` {name: [cleaned entries]}. Only the keys given change. Raises ValueError for an unknown key, a
    value that is not on/off/None, or a list longer than LIST_MAX."""
    p = load(u)
    for k, v in (switches or {}).items():
        if k not in SWITCHES:
            raise ValueError('unknown switch: %s' % str(k)[:40])
        if v is None:
            p['switches'].pop(k, None)
        elif type(v) is bool:
            p['switches'][k] = v
        else:
            raise ValueError('%s: expected true, false or null' % k)
    for k, v in (lists or {}).items():
        if k not in LISTS:
            raise ValueError('unknown list: %s' % str(k)[:40])
        if len(v) > LIST_MAX:
            raise ValueError('at most %d entries per list' % LIST_MAX)
        if any(not ENTRY_RE.match(e) for e in v):
            raise ValueError('not a domain: %s' % next(e for e in v if not ENTRY_RE.match(e))[:60])
        p['lists'][k] = list(v)
    return p
