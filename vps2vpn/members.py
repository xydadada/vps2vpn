"""Member centre rules: invite codes, self-registration, shared quota and quota requests.

Two kinds of invite codes, each usable `max_uses` times before it runs out:

* admin  - made by the admin with any quota and account lifetime; nobody is charged.
* member - made by a member. Each new account's quota is carved out of the inviter's: while the
           invitee is active, the inviter's effective quota shrinks by that amount. An inviter always
           keeps at least 1 GB, unlimited accounts cannot carve, and a member may have at most 5 live codes.
"""
import collections
import functools
import math
import re
import secrets
import threading
import time

from . import clock, db, secure

ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'   # no 0/O, 1/I/L
MIN_KEEP_GB = 1.0
MEMBER_PENDING_MAX = 5
MEMBER_VALID_DAYS = (1, 30)
ADMIN_VALID_DAYS = (1, 90)
MEMBER_MAX_USES = 20
ADMIN_MAX_USES = 1000
NAME_RE = re.compile(r'^[\w.\-一-鿿]{2,32}$')
MIN_PASSWORD = 8


_lock = threading.Lock()


def _serial(fn):
    """Check-then-write steps (quota room, uses left) must not interleave between web threads."""
    @functools.wraps(fn)
    def run(*a, **kw):
        with _lock:
            return fn(*a, **kw)
    return run


def _write(fn):
    """Keep the business lock before the DB lock, and check authority in the write transaction.

    auth_guard is optional for internal/admin callers. HTTP member callers supply a callback which raises
    StaleAuthorization when the cookie or link used to start the request has since been revoked.
    """
    @functools.wraps(fn)
    def run(*a, **kw):
        guard = kw.pop('auth_guard', None)
        with _lock, db.transaction():
            if guard is not None:
                guard()
            return fn(*a, **kw)
    return run


class Refused(ValueError):
    """A rule said no; the message is shown to the person."""


class UnlimitedPlan(Refused):
    """The account became unlimited while a top-up request was pending."""


class StaleAuthorization(Refused):
    """The request lost its authority before its write could be committed."""


class CodeRefused(Refused):
    """The invite code itself is wrong, used up or expired: the only sign-up error that counts as a guess."""


def new_code():
    pick = lambda: ''.join(secrets.choice(ALPHABET) for _ in range(5))
    return pick() + '-' + pick()


def normalize(code):
    if not isinstance(code, str) or len(code) > 32:
        return ''
    c = ''.join(ch for ch in code.upper() if ch in ALPHABET)
    return c[:5] + '-' + c[5:] if len(c) == 10 else ''


def _active(u, now):
    return bool(u['enabled']) and not (u['expire_at'] and u['expire_at'] <= now)


def _can_honour(u, now):
    """Can this inviter's codes still be used? A short pause for too many devices ends by itself: the friend's
    sign-up must not be refused as "void" for those minutes (#374). Switched off, expired or out of quota: no."""
    if u['expire_at'] and u['expire_at'] <= now:
        return False
    return bool(u['enabled']) or u.get('disabled_reason') == 'devices'


def deducting(u, now=None):
    """Is this account currently charged to the person who invited it?"""
    now = time.time() if now is None else now
    if not u.get('invited_by') or u.get('invite_deduct', 0) <= 0:
        return False
    if u['expire_at'] and u['expire_at'] <= now:
        return False
    # An expired account with a new date has just been renewed. Its share counts even before enforcement
    # clears the old reason, including when its own quota is already used up.
    return bool(u['enabled']) or u.get('disabled_reason') in ('quota', 'devices', 'expired')


def _given_away(uid, by_inviter, now, seen):
    """What `uid` has handed out through invites. An invitee who no longer deducts (paused, expired) still passes
    on what it handed out itself, up to its own deduction. A loop with its own stack, not recursion: a chain of
    invites over ~1000 deep would end in RecursionError. Same order and same `seen` rule as the recursive form."""
    if uid in seen:
        return 0.0
    seen.add(uid)
    # frame: [user id, its invitees still to look at, total so far, deduction of the invitee being walked]
    stack = [[uid, iter(by_inviter.get(uid, ())), 0.0, 0.0]]
    while True:
        frame = stack[-1]
        for u in frame[1]:
            ded = u.get('invite_deduct', 0)
            if ded <= 0:
                continue
            if deducting(u, now):
                frame[2] += ded
            elif u['id'] not in seen:                # one already walked hands out nothing more here
                seen.add(u['id'])
                frame[3] = ded
                stack.append([u['id'], iter(by_inviter.get(u['id'], ())), 0.0, 0.0])
                break
        else:
            stack.pop()
            if not stack:
                return frame[2]
            parent = stack[-1]
            if frame[2] > 0:
                parent[2] += min(parent[3], frame[2])


def invitee_index(users):
    """{inviter id: [invited user rows]} for given_away / effective_quota.

    Build it once when working through many users: each call without it walks the whole list again,
    which turns a loop over all users into O(n^2). The rows are shared, not copied, so in-place updates
    to them (enabled, expire_at ...) are seen; a change to `invited_by` needs a new index."""
    by_inviter = {}
    for u in users:
        if u.get('invited_by'):
            by_inviter.setdefault(u['invited_by'], []).append(u)
    return by_inviter


def given_away(uid, users=None, now=None, index=None):
    """GB this user currently shares with accounts they invited.

    `index` (from invitee_index) or `users` (all users) may be passed by callers that already have them;
    otherwise only this user's invite chain is read from the database."""
    now = time.time() if now is None else now
    if index is None:
        index = invitee_index(users if users is not None else db.invite_tree(uid))
    return _given_away(uid, index, now, set())


def reparent_shares(uid, children, remaining, now):
    """Distribute a deleted inviter's share among its children, ordered by id.

    Directly charged accounts come first. A paused branch still passes on its active descendants'
    deductions, capped at each level. Reserve those amounts before handing out any unused room.
    """
    shares = {ch['id']: max(0.0, float(ch['invite_deduct'] or 0)) for ch in children}
    if sum(shares.values()) <= remaining:
        return shares
    assigned = dict.fromkeys(shares, 0.0)

    def allocate(cid, wanted):
        nonlocal remaining
        amount = min(remaining, shares[cid] - assigned[cid], wanted)
        assigned[cid] += amount
        remaining -= amount
        # A sub-byte rounding residue (e.g. 0.9 - 0.3 - 0.6) must not transfer a whole account's lifetime.
        if remaining * (1 << 30) < 1:
            remaining = 0.0

    held = []
    for ch in children:
        cid = ch['id']
        if deducting(ch, now):
            allocate(cid, shares[cid])
        elif shares[cid]:
            held.append(cid)
    if remaining and held:
        index = invitee_index(db.invite_tree(uid))
        for cid in held:
            allocate(cid, given_away(cid, now=now, index=index))
            if not remaining:
                break
        for cid in held:
            if not remaining:
                break
            allocate(cid, shares[cid])
    return assigned


def effective_quota(u, users=None, now=None, index=None, shared=None):
    """Quota in GB after what the user shares with invitees (0 = unlimited)."""
    if not u['quota_gb']:
        return 0
    used_shared = given_away(u['id'], users, now, index) if shared is None else shared
    return max(0.0, u['quota_gb'] + extra(u) - used_shared)


def extra(u):
    """GB added by approved requests for the current period (cleared at the next traffic reset)."""
    try:
        return max(0.0, float(u.get('extra_gb') or 0))
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _live(inv, now):
    return inv['status'] == 'unused' and inv['valid_until'] > now and inv['uses'] < inv['max_uses']


def reserved(uid, now=None, *, live=None):
    """GB promised by this member's still-usable codes (quota x remaining uses)."""
    if live is None:
        live = db.member_live_invites(uid, now)
    return math.fsum(i['quota_gb'] * (i['max_uses'] - i['uses']) for i in live if i['kind'] == 'member')


def capacity(u, now=None, *, shared=None, reserved_gb=None):
    """Largest total GB this member may still share; None for unlimited accounts. The member page already
    has both deductions. Redeeming a code uses _redeem_room instead: spending the kept 1 GB must not void it."""
    if not u['quota_gb']:
        return None
    now = time.time() if now is None else now
    if shared is None:
        shared = given_away(u['id'], now=now)
    if reserved_gb is None:
        reserved_gb = reserved(u['id'], now)
    used_gb = (u.get('used_up', 0) + u.get('used_down', 0)) / (1 << 30)
    # This period's top-up (approved requests) is used first: what it covers takes nothing from the room.
    # The top-up itself is never room to share: it ends at the next reset, a share would outlive it.
    used_from_base = max(0.0, used_gb - extra(u))
    # Creation compares this amount with every promised use. Rounding to display precision can
    # either grant more than remains or reject a valid fractional share.
    room = math.fsum((u['quota_gb'], -shared, -reserved_gb, -used_from_base, -MIN_KEEP_GB))
    return max(0.0, room)


def _redeem_room(inviter, grant, now, *, shared=None):
    """GB the inviter has left after handing `grant` GB to one more account, or None when it cannot share at all
    (unlimited). Counts what it already shares and what it used, not its other unused codes: a code redeemed first
    is honoured while the quota still holds it, and the codes left over are the ones that cannot be (#373).
    Requiring every reservation to fit voided all of them at once, even one the quota still had room for."""
    if not inviter['quota_gb']:
        return None
    used_gb = (inviter.get('used_up', 0) + inviter.get('used_down', 0)) / (1 << 30)
    used_from_base = max(0.0, used_gb - extra(inviter))
    if shared is None:
        shared = given_away(inviter['id'], now=now)
    return inviter['quota_gb'] - shared - used_from_base - grant


def _inherited(child, fields, after_days, new_reset_day, label):
    """The lifetime fields one shared invitee takes from the account above it."""
    out = dict(fields)
    if after_days is not None:
        if not after_days:
            # "never" from now on: an invitee's own first-use clock only stood in for the inviter's, which now
            # never starts, so it goes too
            out.update(expire_at=0, expire_after_days=0)
        elif not out.get('expire_at', child['expire_at']):
            # N days from first use, not started here yet: the new N. One whose own clock already runs keeps
            # its date until the inviter's starts and replaces it (enforce -> propagate_lifetime).
            out['expire_after_days'] = after_days
    if new_reset_day and int(new_reset_day) != child['reset_day']:
        out['last_reset'] = label
    return out


def propagate_lifetime(uid, new_expire_at, new_reset_day=None, new_expire_after_days=None):
    """Propagate expiry (and optionally reset_day) to all descendants carved from uid.

    `new_expire_after_days` is the "N days from first use" of an account without an end date yet
    (0 = never ends); pass it only when that account's expire_at is 0. Returns the ids changed."""
    fields = {}
    if new_expire_at is not None:
        fields['expire_at'] = int(new_expire_at)
        if int(new_expire_at):
            fields['expire_after_days'] = 0
            new_expire_after_days = None
    if new_reset_day is not None:
        fields['reset_day'] = int(new_reset_day)
    after_days = None if new_expire_after_days is None else int(new_expire_after_days)
    if not fields and after_days is None:
        return []
    updated = []
    label = clock.label_after_change(new_reset_day) if new_reset_day else ''
    with db.transaction():
        by_inviter = invitee_index(db.invite_tree(uid))
        queue = collections.deque([uid])     # popleft is O(1); list.pop(0) made a wide tree O(n^2) under the lock
        visited = {uid}
        while queue:
            cur = queue.popleft()
            for child in by_inviter.get(cur, ()):
                cid = child['id']
                if cid in visited:
                    continue
                visited.add(cid)
                if child.get('invite_deduct', 0) > 0:
                    child_fields = _inherited(child, fields, after_days, new_reset_day, label)
                    if child_fields:
                        db.update_user(cid, **child_fields)
                        updated.append(cid)
                    queue.append(cid)
    return updated


LIMIT_FIELDS = ('servers', 'speed_mbps', 'throttle_mbps', 'max_ips')


def propagate_limits(uid, old, new_fields):
    """The owner changed this account's servers, speed limits or device limit: accounts carved from its quota
    that still have what they took from it at sign-up (what the inviter may use is all the invitee may use)
    take the new value too, all the way down. One the owner set apart by hand (a value of its own) keeps it.
    `old` is the account as it was before the save. Returns the ids changed."""
    keys = [k for k in LIMIT_FIELDS if k in new_fields and new_fields[k] != old[k]]
    if not keys:
        return []
    updated = []
    with db.transaction():
        by_inviter = invitee_index(db.invite_tree(uid))
        # per account: the keys it passed on (only an account that changed hands a change further down)
        queue = collections.deque([(uid, keys)])
        visited = {uid}
        while queue:
            cur, passing = queue.popleft()
            for child in by_inviter.get(cur, ()):
                cid = child['id']
                if cid in visited or child.get('invite_deduct', 0) <= 0:
                    continue
                visited.add(cid)
                same = [k for k in passing if child[k] == old[k]]
                if same:
                    db.update_user(cid, **{k: new_fields[k] for k in same})
                    updated.append(cid)
                    queue.append((cid, same))
    return updated


def deduct_after_quota(u, new_quota):
    """What an account carved from its inviter's quota is charged to the inviter after the owner sets its quota
    to `new_quota` GB, or None when that stays as it is. Lowered below the share: only what it can still use
    (the inviter got the rest back). Made unlimited: nothing, it is no longer a share of anybody's quota. Raised:
    unchanged, the owner gives the extra."""
    ded = float(u.get('invite_deduct') or 0)
    if not u.get('invited_by') or ded <= 0:
        return None
    if not new_quota:
        return 0.0
    return float(new_quota) if new_quota < ded else None


def inherit_lifetime(uid, inviter):
    """`uid` was just put under `inviter` (its own inviter was deleted): it and the accounts carved from it take
    the inviter's lifetime and reset schedule, as an account registered with the inviter's code would."""
    exp = int(inviter['expire_at'] or 0)
    after = None if exp else int(inviter.get('expire_after_days') or 0)
    reset = int(inviter['reset_day'] or 0)
    label = clock.label_after_change(reset) if reset else ''
    with db.transaction():
        child = db.user(uid)
        if not child:
            return []
        fields = {'expire_at': exp, 'expire_after_days': 0} if exp else {}
        fields['reset_day'] = reset
        db.update_user(uid, **_inherited(child, fields, after, reset, label))
        return [uid] + propagate_lifetime(uid, exp or None, reset, after)


def _num(v, low, high, label, integer=False):
    if isinstance(v, bool):                       # JSON true is no amount
        raise Refused('%s must be a number' % label)
    try:
        n = int(v) if integer else float(v)
    except (TypeError, ValueError, OverflowError):
        raise Refused('%s must be a number' % label)
    if integer and isinstance(v, float) and v != int(v):
        raise Refused('%s must be a whole number' % label)
    if not low <= n <= high:
        raise Refused('%s must be between %s and %s' % (label, low, high))
    return n


@_write
def create_invite(kind, quota_gb, valid_days, max_uses=1, inviter=0, expire_days=0, reset_day=0, note='',
                  by_member=False, now=None, servers='', speed_mbps=0, throttle_mbps=0):
    now = time.time() if now is None else now
    note = str(note or '').strip()
    if len(note) > 100 or any(ord(c) < 32 for c in note):
        raise Refused('note: at most 100 characters')
    rec = {'code': new_code(), 'kind': kind, 'note': note, 'created_at': int(now)}
    if kind == 'member':
        u = db.user(inviter)
        if not u:
            raise Refused('inviter not found')
        if not _active(u, now):
            raise Refused('a paused or expired account cannot invite')
        low, high = MEMBER_VALID_DAYS if by_member else ADMIN_VALID_DAYS
        grant = _num(quota_gb, 0.1, 100000, 'quota (GB)')
        times = _num(max_uses, 1, MEMBER_MAX_USES, 'uses', True)
        live = db.member_live_invites(inviter, now)
        room = capacity(u, now, reserved_gb=reserved(inviter, live=live))
        if room is None:
            raise Refused('unlimited accounts cannot share quota; ask the admin for an invite code')
        total = grant * times
        if total > room and not math.isclose(total, room, rel_tol=1e-15, abs_tol=1e-12):
            raise Refused('not enough quota: %d x %.12g GB is more than the %.12g GB you can share '
                          '(you always keep at least 1 GB)' % (times, grant, room))
        if by_member and len(live) >= MEMBER_PENDING_MAX:
            raise Refused('at most %d unused codes; use or revoke one first' % MEMBER_PENDING_MAX)
        # what the inviter may use is all the invitee may use: same servers, same speed rules
        rec.update(inviter=inviter, quota_gb=grant, max_uses=times, reset_day=u['reset_day'],
                   servers=u['servers'] or '', speed_mbps=u['speed_mbps'] or 0, throttle_mbps=u['throttle_mbps'] or 0)
    elif kind == 'admin':
        low, high = ADMIN_VALID_DAYS
        rec.update(quota_gb=_num(quota_gb, 0, 100000, 'quota (GB)'),
                   expire_days=_num(expire_days, 0, 3650, 'account lifetime (days)', True),
                   reset_day=_num(reset_day, 0, 31, 'reset day', True),
                   max_uses=_num(max_uses, 1, ADMIN_MAX_USES, 'uses', True),
                   speed_mbps=_num(speed_mbps or 0, 0, db.MAX_MBPS, 'speed limit (Mbps)'),
                   throttle_mbps=_num(throttle_mbps or 0, 0, db.MAX_MBPS, 'slow-down speed (Mbps)'))
        try:
            rec['servers'] = db.clean_servers(servers)
        except ValueError as e:
            raise Refused(str(e))
    else:
        raise Refused('unknown invite kind')
    rec['valid_until'] = int(now + _num(valid_days, low, high, 'code valid for (days)', True) * 86400)
    while db.invite_by_code(rec['code']):
        rec['code'] = new_code()
    rec['id'] = db.add_invite(**rec)
    return rec


@_write
def revoke_invite(iid, by_member=None):
    inv = db.invite(iid)
    if not inv or (by_member is not None and inv['inviter'] != by_member):
        raise Refused('no such invite code')
    if inv['status'] != 'unused':
        raise Refused('this code is already used up or revoked')
    db.update_invite(iid, status='revoked')


def check_name(name):
    name = str(name or '').strip()
    if not NAME_RE.match(name):
        raise Refused('name: 2-32 letters, digits, Chinese characters, "." "_" or "-"')
    if db.user_by_name(name):
        raise Refused('that name is taken, pick another')
    return name


def check_password(pw):
    pw = str(pw or '')
    if len(pw) < MIN_PASSWORD or len(pw) > 128:
        raise Refused('password: %d to 128 characters' % MIN_PASSWORD)
    return pw


def _register(code, name, password, now=None, make_session=False):
    norm = normalize(code)
    pre_t = time.time() if now is None else now
    pre_inv = db.invite_by_code(norm) if norm else None
    if not pre_inv or not _live(pre_inv, pre_t):
        raise CodeRefused('invite code is wrong, used up or expired')
    name = check_name(name)
    password = check_password(password)
    login_hash = secure.hash_password(password)     # slow PBKDF2: outside locks and transactions
    with _lock:
        with db.transaction():
            t = time.time() if now is None else now
            inv = db.invite_by_code(norm)
            if not inv or not _live(inv, t):
                raise CodeRefused('invite code is wrong, used up or expired')
            if db.user_by_name(name):
                raise Refused('that name is taken, pick another')
            fields = {'login_hash': login_hash}
            if inv['kind'] == 'member':
                if not db.settings().get('member_invites', True):
                    # switched off: members can no longer see or revoke their codes, so none may still be used
                    raise Refused('member invite codes are switched off; the code is void')
                inviter = db.user(inv['inviter'])
                if not inviter or not _can_honour(inviter, t):
                    raise Refused('the person who invited you can no longer invite; the code is void')
                if not inv['quota_gb'] > 0:
                    # 0 GB would be an unlimited account charged to nobody (#319): only a damaged row has it
                    raise Refused('this invite code is damaged; ask for a new one')
                # This use was promised when the code was made. It is honoured while the inviter's quota still
                # holds it after what is shared and used: the quota may have been lowered, or burned past the
                # kept allowance, since.
                room = _redeem_room(inviter, inv['quota_gb'], t)
                if room is None or room < -1e-9:
                    raise Refused("the inviter's quota has run short; the code is void")
                fields.update(invited_by=inviter['id'], invite_deduct=inv['quota_gb'])
                expire_at = inviter['expire_at']
                if not expire_at and inviter.get('expire_after_days'):
                    # The inviter's "N days from first use" has not started. Without this the invitee would have no
                    # end at all while the inviter never connects; it gets the same N days from its own first use,
                    # and the inviter's date replaces it once the inviter's clock starts (propagate_lifetime).
                    fields['expire_after_days'] = inviter['expire_after_days']
            else:
                expire_at = int(t + inv['expire_days'] * 86400) if inv['expire_days'] else 0
            src = inviter if inv['kind'] == 'member' else inv     # the inviter's limits now: the admin may have tightened them
            fields.update(servers=src['servers'] or '', speed_mbps=src['speed_mbps'] or 0,
                          throttle_mbps=src['throttle_mbps'] or 0)
            if inv['kind'] == 'member' and inviter['max_ips']:
                # The inviter's device limit too: a member held to 2 devices could otherwise hand out (or keep)
                # a carved-off account with no limit at all on the same quota.
                fields['max_ips'] = inviter['max_ips']
            # in the panel's language (the panel shows a pre-0.2.50 English one in Chinese too)
            note = ('invite %s' if db.settings()['language'] == 'en' else '邀请码 %s') % inv['code'] + (
                ' · ' + inv['note'] if inv['note'] else '')
            uid = db.add_user(name, inv['quota_gb'], expire_at, src['reset_day'], note[:200], **fields)
            used = [x for x in inv['used_by'].split(',') if x] + [str(uid)]
            db.update_invite(inv['id'], uses=inv['uses'] + 1, used_by=','.join(used),
                             status='used' if inv['uses'] + 1 >= inv['max_uses'] else 'unused')
            db.add_event('register', uid, '%s via %s' % (name, inv['code']))
            session = db.new_member_session(uid) if make_session else None
    return (uid, name, session) if make_session else uid


def register(code, name, password, now=None):
    """Use an invite code to create an account with a member-centre login. Returns the new user id."""
    return _register(code, name, password, now=now, make_session=False)


def register_and_session(code, name, password, now=None):
    """Register an account and mint its member-centre session in the same transaction."""
    return _register(code, name, password, now=now, make_session=True)


def void_code(inv, now=None, *, inviter=None, shared=None):
    """A usable member code that would be refused now: the inviter has no room left to honour it, or is
    unlimited now (an unlimited account cannot share quota)."""
    now = time.time() if now is None else now
    if inv['kind'] != 'member' or not _live(inv, now):
        return False
    if not db.settings().get('member_invites', True):
        return True
    if inviter is None or inviter['id'] != inv['inviter']:
        inviter, shared = db.user(inv['inviter']), None
    if not inviter or not _can_honour(inviter, now):
        return True
    room = _redeem_room(inviter, inv['quota_gb'], now, shared=shared)
    # The same test as _register: an inviter made unlimited since cannot carve a share, so the code is refused.
    return room is None or room < -1e-9


def invite_view(inv, names, register_url='', *, now=None, inviter=None, shared=None):
    now = time.time() if now is None else now
    status = 'expired' if inv['status'] == 'unused' and inv['valid_until'] <= now else inv['status']
    # Registration inherits the inviter's current terms. History and admin
    # codes keep the stored values, including when a member code is void.
    live_member = inv['kind'] == 'member' and _live(inv, now)
    if live_member and (inviter is None or inviter['id'] != inv['inviter']):
        inviter, shared = db.user(inv['inviter']), None
    void = live_member and (not inviter or void_code(inv, now, inviter=inviter, shared=shared))
    source = inviter if live_member and not void else inv
    used = [int(x) for x in inv['used_by'].split(',') if x]
    return {'id': inv['id'], 'code': inv['code'], 'kind': inv['kind'], 'status': status, 'quota_gb': inv['quota_gb'],
            'inviter': inv['inviter'], 'inviter_name': names.get(inv['inviter'], ''), 'uses': inv['uses'],
            'max_uses': inv['max_uses'], 'used_by': [names.get(u, '#%d' % u) for u in used],
            'expire_days': inv['expire_days'], 'reset_day': source['reset_day'], 'valid_until': inv['valid_until'],
            'created_at': inv['created_at'], 'note': inv['note'], 'servers': db.server_list(source),
            'speed_mbps': source['speed_mbps'] or 0, 'throttle_mbps': source['throttle_mbps'] or 0,
            'register_url': register_url + '#register=' + inv['code'] if register_url else '',
            'void': void}


@_write
def request_more(uid, add_gb, reason):
    u = db.user(uid)
    if not u:
        raise Refused('no such account')
    if not u['quota_gb']:
        raise Refused('this account has no traffic limit')
    add_gb = _num(add_gb, 1, 10000, 'extra quota (GB)')
    reason = str(reason or '').strip()[:300]
    if db.requests(uid, 'pending'):
        raise Refused('you already have a request waiting; the admin will answer it first')
    rid = db.add_request(uid, add_gb, reason)
    db.add_event('request', uid, '%s asks for +%g GB' % (u['name'], add_gb))
    return rid


@_write
def decide(rid, approve, add_gb=None, answer=''):
    answer = str(answer or '')[:200]
    explicit_gb = None if not approve or add_gb in (None, '') else _num(add_gb, 0.1, 100000, 'extra quota (GB)')
    with db.transaction():
        r = db.request_by_id(rid)
        if not r or r['status'] != 'pending':
            raise Refused('no pending request with that id')
        u = db.user(r['user_id'])
        if not u:
            raise Refused('the account no longer exists')
        if not approve:
            db.decide_request(rid, 'rejected', answer)
            return
        gb = r['add_gb'] if explicit_gb is None else explicit_gb
        # Use the same instant for the credit and its receipt, even across a monthly reset.
        now = int(time.time())
        if not top_up(u, gb, now=now):
            raise UnlimitedPlan('This account now has unlimited data. Decline the request or set a quota and try again.')
        db.decide_request(rid, 'approved', answer, gb, now=now)


def top_up(u, gb, now=None):
    """`gb` more for the current period ("exams this month"), dropped at the account's next traffic reset. Raising
    the plan itself is the owner's edit. An approved request and the owner's own "Add data" both come here.
    Call it inside a transaction; returns True when the account had a quota to add to (unlimited stays so)."""
    if not u['quota_gb']:
        return False
    now = time.time() if now is None else now
    if u['reset_day']:
        db.advance_period(u, now)
    db.update_user(u['id'], extra_gb=extra(u) + gb)
    if u['disabled_reason'] == 'quota' or u['throttled']:
        # Switch it back on (or back to full speed) only if the new quota really covers what was used;
        # otherwise the next enforce pass would pause it again and tell the owner a second time.
        fresh = db.user(u['id'])
        quota = effective_quota(fresh, None, now)
        expired = bool(fresh['expire_at']) and fresh['expire_at'] <= now
        if not expired and fresh['used_up'] + fresh['used_down'] < quota * (1 << 30):
            upd = {'throttled': 0}
            if u['disabled_reason'] == 'quota':
                upd.update(enabled=1, disabled_reason='')
            db.update_user(u['id'], **upd)
    return True
