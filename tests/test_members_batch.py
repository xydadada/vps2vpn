"""Invite-tree bookkeeping, admin bulk actions and the request queue (issues #279-#330)."""
import json
import time
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import clock, db, devices, jobs, members, secure, web


def mk(name, quota=0, **kv):
    uid = db.add_user(name, quota)
    if kv:
        db.update_user(uid, **kv)
    return db.user(uid)


class LiveInviteView(tu.Base):
    def test_member_preview_matches_registration_but_history_keeps_the_snapshot(self):
        parent = mk('parent', 20, reset_day=1, servers='abcd1234', speed_mbps=50, throttle_mbps=3)
        code = members.create_invite('member', 5, 7, inviter=parent['id'])
        db.update_user(parent['id'], reset_day=15, servers='main', speed_mbps=10, throttle_mbps=1)
        code = db.invite(code['id'])
        current = db.user(parent['id'])
        fields = ('reset_day', 'servers', 'speed_mbps', 'throttle_mbps')
        def values(row):
            return tuple(row[k] for k in fields)
        before = values(members.invite_view(code, {}))
        with mock.patch.object(db, 'user', side_effect=AssertionError('unexpected user lookup')):
            self.assertEqual(values(members.invite_view(code, {}, inviter=current)), before)
        child = db.user(members.register(code['code'], 'new-member', 'sample-pass-1234'))
        self.assertEqual(before, (15, db.server_list(child), 10, 1))
        self.assertEqual(before, (child['reset_day'], db.server_list(child), child['speed_mbps'], child['throttle_mbps']))
        self.assertEqual(values(members.invite_view(db.invite(code['id']), {})), (1, ['abcd1234'], 50, 3))
        self.assertEqual(values(members.invite_view(code, {}, now=code['valid_until'])), (1, ['abcd1234'], 50, 3))

    def test_admin_invite_does_not_inherit_member_settings(self):
        admin = members.create_invite('admin', 5, 7, reset_day=6, speed_mbps=20)
        view = members.invite_view(db.invite(admin['id']), {}, inviter=mk('other', 20, reset_day=10))
        self.assertEqual((view['reset_day'], view['speed_mbps']), (6, 20))


class WideTree(tu.Base):
    def test_wide_tree_updates_every_shared_descendant_once(self):
        # #330 / #321: the walk used list.pop(0); the result must stay the same with the O(1) queue.
        root = mk('root', 1000)
        kids = [mk('kid-%03d' % i, 1, invited_by=root['id'], invite_deduct=1)['id'] for i in range(300)]
        free = mk('free', 1, invited_by=root['id'], invite_deduct=0)['id']      # not carved: not followed
        grand = mk('grand', 1, invited_by=kids[-1], invite_deduct=1)['id']
        db.update_user(root['id'], invited_by=grand, invite_deduct=1)          # a damaged chain that loops back
        calls = []
        real = db.update_user
        with mock.patch.object(db, 'update_user', side_effect=lambda uid, **kv: (calls.append(uid), real(uid, **kv))):
            updated = members.propagate_lifetime(root['id'], 2000000000)
        self.assertEqual(sorted(updated), sorted(kids + [grand]))
        self.assertEqual(sorted(calls), sorted(kids + [grand]))
        self.assertEqual(db.user(kids[0])['expire_at'], 2000000000)
        self.assertEqual(db.user(free)['expire_at'], 0)


class UnlimitedInviterCodes(tu.Base):
    def test_code_of_an_inviter_made_unlimited_shows_void_and_is_refused(self):
        # #311: void_code read room=None (unlimited) as "fine" while _register refuses it.
        uid = db.add_user('lim', 10)
        code = members.create_invite('member', 3, 7, inviter=uid)
        inv = db.invite_by_code(code['code'])
        self.assertFalse(members.void_code(inv))
        db.update_user(uid, quota_gb=0)
        self.assertTrue(members.void_code(inv))
        self.assertTrue(members.invite_view(inv, {})['void'])
        with self.assertRaises(members.Refused):
            members.register(code['code'], 'friend', 'goodpassword')
        db.update_user(uid, quota_gb=10)                 # limited again with room: usable again
        self.assertFalse(members.void_code(inv))
        self.assertTrue(members.register(code['code'], 'friend', 'goodpassword'))
        admin = db.invite_by_code(members.create_invite('admin', 5, 7)['code'])
        self.assertFalse(members.void_code(admin))


class InviteCapacity(tu.Base):
    def test_creation_uses_available_quota_before_display_rounding(self):
        uid = db.add_user('small', 1.0996)
        self.assertLess(members.capacity(db.user(uid)), 0.1)
        with self.assertRaises(members.Refused):
            members.create_invite('member', 0.1, 7, inviter=uid, by_member=True)
        db.update_user(uid, quota_gb=1.2004)
        code = members.create_invite('member', 0.1002, 7, 2, inviter=uid, by_member=True)
        self.assertAlmostEqual(members.capacity(db.user(uid)), 0)
        members.revoke_invite(code['id'], by_member=uid)
        self.assertAlmostEqual(members.capacity(db.user(uid)), 0.2004)

    def test_one_byte_and_topups_do_not_create_an_extra_use(self):
        uid = mk('edge', 3, used_down=1)['id']
        with self.assertRaises(members.Refused):
            members.create_invite('member', 1, 7, 2, inviter=uid, by_member=True)
        db.update_user(uid, extra_gb=50)
        with self.assertRaises(members.Refused):
            members.create_invite('member', 1, 7, 3, inviter=uid, by_member=True)
        code = members.create_invite('member', 0.1, 7, 20, inviter=uid, by_member=True)
        self.assertAlmostEqual(members.reserved(uid), 2)
        members.register(code['code'], 'guest', 'member-test-password')
        self.assertAlmostEqual(members.reserved(uid), 1.9)
        self.assertAlmostEqual(members.capacity(db.user(uid)), 0)
        members.revoke_invite(code['id'], by_member=uid)
        self.assertAlmostEqual(members.capacity(db.user(uid)), 1.9)


class Lists(tu.Base):
    def test_a_live_admin_code_is_listed_behind_500_newer_ones(self):
        # #301
        live = members.create_invite('admin', 5, 30)
        expired = members.create_invite('admin', 5, 1)
        db.update_invite(expired['id'], valid_until=int(time.time()) - 10)
        with db.transaction():
            for i in range(500):
                db.add_invite(code='USED%d' % i, kind='admin', quota_gb=1, max_uses=1, uses=1, status='used',
                              valid_until=int(time.time()) + 86400)
        listed = db.invites()
        ids = [i['id'] for i in listed]
        self.assertIn(live['id'], ids)
        self.assertNotIn(expired['id'], ids)             # history beyond 500 is still cut
        self.assertEqual(len(listed), 501)
        self.assertEqual(ids, sorted(ids, reverse=True))
        members.revoke_invite(live['id'])
        self.assertNotIn(live['id'], [i['id'] for i in db.invites()])


class SubFetch(tu.Base):
    def test_fetches_from_one_old_snapshot_write_once(self):
        # #323: every caller holding the same stale row passed the quiet-window check.
        u = mk('fetcher', 10)
        stale = db.user(u['id'])
        self.assertTrue(db.record_sub_fetch(stale, 'clash', now=1000))
        self.assertFalse(db.record_sub_fetch(stale, 'clash', now=1001))          # same app, same old snapshot
        self.assertFalse(db.record_sub_fetch(stale, 'sing-box', now=1002))       # another app within 5 s
        self.assertEqual((db.user(u['id'])['sub_fetched_at'], db.user(u['id'])['sub_ua']), (1000, 'clash'))
        self.assertTrue(db.record_sub_fetch(stale, 'sing-box', now=1000 + db.SUB_FETCH_SWITCH))
        self.assertTrue(db.record_sub_fetch(stale, 'sing-box', now=1005 + db.SUB_FETCH_QUIET))
        self.assertEqual(db.user(u['id'])['sub_fetched_at'], 1005 + db.SUB_FETCH_QUIET)


class DeleteReparent(tu.Base):
    def life(self, uid):
        u = db.user(uid)
        return (u['invited_by'], u['expire_at'], u['expire_after_days'], u['reset_day'])

    def test_paused_leaf_cannot_take_a_live_descendants_share(self):
        root = db.add_user('root', 100)
        middle = db.add_user('middle', 40, invited_by=root, invite_deduct=10)
        held = dict(invited_by=middle, enabled=0, disabled_reason='manual')
        leaf = db.add_user('leaf', 15, invite_deduct=15, **held)
        branch = db.add_user('branch', 12, invite_deduct=12, **held)
        db.add_user('active', 7, invited_by=branch, invite_deduct=7)
        self.assertEqual(members.given_away(middle), 7)
        db.delete_user(middle)
        self.assertEqual(members.effective_quota(db.user(root)), 93)
        self.assertEqual(db.user(branch)['invited_by'], root)
        self.assertEqual(db.user(branch)['invite_deduct'], 7)
        self.assertEqual(db.user(leaf)['invite_deduct'], 3)  # spare room still follows id order
        self.assertEqual(db.user(branch)['disabled_reason'], 'manual')

    def test_share_only_the_part_still_charged_through_each_paused_branch_first(self):
        root = db.add_user('root', 100)
        middle = db.add_user('middle', 60, invited_by=root, invite_deduct=10)
        held = dict(invited_by=middle, enabled=0, disabled_reason='manual', invite_deduct=12)
        first = db.add_user('first', 12, **held)
        second = db.add_user('second', 12, **held)
        live = db.add_user('direct', 2, invited_by=middle, invite_deduct=2)
        nested = db.add_user('nested', 8, invited_by=first, invite_deduct=3, enabled=0, disabled_reason='manual')
        db.add_user('deep', 5, invited_by=nested, invite_deduct=5)  # nested branch only passes on 3
        db.add_user('other', 6, invited_by=second, invite_deduct=6)
        self.assertEqual(members.given_away(middle), 11)
        db.delete_user(middle)
        self.assertEqual([db.user(i)['invite_deduct'] for i in (live, first, second)], [2, 3, 5])
        self.assertEqual(members.effective_quota(db.user(root)), 90)

    def test_roundoff_must_not_reparent_an_unfunded_branch(self):
        root = db.add_user('root', 100, reset_day=15)
        middle = db.add_user('middle', 10, invited_by=root, invite_deduct=0.9)
        leaf = db.add_user('leaf', 2, invited_by=middle, invite_deduct=2,
                           enabled=0, disabled_reason='manual', reset_day=7)
        db.add_user('first', 0.3, invited_by=middle, invite_deduct=0.3)
        db.add_user('second', 0.6, invited_by=middle, invite_deduct=0.6)
        db.delete_user(middle)
        self.assertEqual(self.life(leaf), (0, 0, 0, 7))
        self.assertAlmostEqual(members.given_away(root), 0.9)

    def test_reparented_invitees_take_the_new_inviters_lifetime(self):
        # #308: delete_user moved the share to the grandparent but kept the deleted account's lifetime.
        ea, eb = int(time.time()) + 90 * 86400, int(time.time()) + 10 * 86400
        a = mk('del-a', 100, expire_at=ea, reset_day=1)['id']
        b = mk('del-b', 30, invited_by=a, invite_deduct=10, expire_at=eb, reset_day=15)['id']
        c = mk('del-c', 10, invited_by=b, invite_deduct=10, expire_at=eb, reset_day=15)['id']
        d = mk('del-d', 5, invited_by=c, invite_deduct=5, expire_at=eb, reset_day=15)['id']
        e = mk('del-e', 10, invited_by=b, invite_deduct=10, expire_at=eb, reset_day=15)['id']   # no share left
        db.delete_user(b)
        self.assertEqual(self.life(c), (a, ea, 0, 1))
        self.assertEqual(self.life(d), (c, ea, 0, 1))
        self.assertEqual(self.life(e), (0, eb, 0, 15))       # detached: keeps its own lifetime
        self.assertNotEqual(db.user(c)['last_reset'], '')

    def test_reparented_under_a_first_use_inviter(self):
        a = mk('fu-a', 100, expire_after_days=30)['id']
        b = mk('fu-b', 30, invited_by=a, invite_deduct=10, expire_after_days=7)['id']
        c = mk('fu-c', 10, invited_by=b, invite_deduct=10, expire_after_days=7)['id']
        db.delete_user(b)
        self.assertEqual(self.life(c), (a, 0, 30, 0))


class BulkPeriod(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(time_zone='UTC+8')
        clock.forget()
        self.addCleanup(clock.forget)
        self.midnight = clock.midnight(2027, 2, 28)  # also the reset day for a 31st plan
        self.first = mk('first', 10, reset_day=31, last_reset='2027-01', extra_gb=4, used_down=123)['id']
        self.second = mk('second', 10, reset_day=31, last_reset='2027-01', extra_gb=2, used_down=456)['id']
        self.later = mk('later', 10, reset_day=1, last_reset='2027-02', extra_gb=5, used_down=789)['id']
        self.total = mk('total', 10, extra_gb=1)['id']
        self.ids = [self.first, self.second, self.later, self.total]

    def across_midnight(self):
        handler = mock.Mock(headers={})
        handler.body_json.return_value = {'action': 'add_extra', 'ids': self.ids + [self.first], 'value': 3}
        handler.json.side_effect = lambda result: result
        top_up = members.top_up

        def credit(*args, **kwargs):
            result = top_up(*args, **kwargs)
            now.return_value = self.midnight + .01
            return result

        with mock.patch('time.time', return_value=self.midnight - .01) as now, \
                mock.patch.object(members, 'top_up', credit), mock.patch.object(web, 'apply_async'), \
                mock.patch.object(jobs.cores, 'can_slow_here', return_value=False):
            return web.Handler.api_users_bulk(handler, 'POST', db.settings())

    def test_only_credits_crossing_a_reset_move_to_the_new_period(self):
        result = self.across_midnight()
        self.assertEqual(result['done'], 4)
        self.assertEqual((result['applied'], result['skipped']), (4, 0))
        jobs.enforce(self.midnight + 1)
        rows = [db.user(uid) for uid in self.ids]
        self.assertEqual([u['extra_gb'] for u in rows], [3, 3, 8, 4])
        self.assertEqual([u['used_down'] for u in rows], [0, 0, 789, 0])
        self.assertEqual([u['last_reset'] for u in rows[:3]], ['2027-02'] * 3)
        jobs.enforce(clock.midnight(2027, 3, 1))
        self.assertEqual([db.user(uid)['extra_gb'] for uid in self.ids], [3, 3, 0, 4])

    def test_failed_rollover_rolls_back_the_whole_batch(self):
        before = db.users()
        advance = db.advance_period

        def fail_after_reset(u, now, *args, **kwargs):
            if advance(u, now, *args, **kwargs):
                raise RuntimeError('reset failed')
            return False

        with mock.patch.object(db, 'advance_period', fail_after_reset), \
                mock.patch.object(jobs, 'forget_quota_alerts') as forget:
            with self.assertRaisesRegex(RuntimeError, 'reset failed'):
                self.across_midnight()
            forget.assert_not_called()
        self.assertEqual(db.users(), before)

    def test_approval_uses_the_period_recorded_on_the_request(self):
        rid = db.add_request(self.first, 8, '')
        credit = members.top_up

        def cross_midnight(*args, **kwargs):
            result = credit(*args, **kwargs)
            now.return_value = self.midnight + .01
            return result

        with mock.patch('time.time', return_value=self.midnight - .01) as now, \
                mock.patch.object(members, 'top_up', cross_midnight):
            members.decide(rid, True, add_gb=3)
        req = db.request_by_id(rid)
        self.assertEqual((req['status'], req['add_gb']), ('approved', 3))
        user = db.user(self.first)
        period = jobs.period_of(req['decided_at'], user['reset_day'])[:7]
        self.assertEqual(user['last_reset'], period)
        self.assertEqual(user['extra_gb'], 7 if period == '2027-01' else 3)
        jobs.enforce(self.midnight + 1)
        self.assertEqual(db.user(self.first)['extra_gb'], 0 if period == '2027-01' else 3)


class _Web(tu.Web):
    pass


for _name in [n for n in dir(tu.Web) if n.startswith('test')]:
    setattr(_Web, _name, None)


class Admin(_Web):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, admin_hash=secure.hash_password('REDACTED-password'))
        status, body, _ = self.req('POST', self.pp + '/api/login', {'username': 'admin', 'password': 'REDACTED-password'})
        self.assertEqual(status, 200, body)

    def post(self, path, body):
        status, data, _ = self.req('POST', self.pp + '/api/' + path, body)
        self.assertEqual(status, 200, data)
        return json.loads(data)

    def test_joined_server_deletes_only_its_own_accounts(self):
        # The Users page of a managed server offers to delete the accounts made there (the setup wizard's first
        # user): the bulk delete it sends must leave the accounts synced from the main server alone.
        db.set_settings(node_master='main-a')
        mine = mk('wizard-me', 0)
        synced = mk('from-main', 0, remote_id=7)
        r = self.post('users-bulk', {'action': 'delete', 'ids': [mine['id'], synced['id']], 'value': 0})
        self.assertEqual(r['done'], 1)
        self.assertIsNone(db.user(mine['id']))
        self.assertIsNotNone(db.user(synced['id']))
        src = open(tu.os.path.join(tu.os.path.dirname(tu.os.path.dirname(tu.os.path.abspath(__file__))),
                                   'vps2vpn', 'static', 'app.js'), encoding='utf-8').read()
        self.assertIn("const local = us.filter(u => !u.remote_id);", src)

    def test_add_data_for_this_period_without_a_request(self):
        # The owner gives one person more this month: the plan stays, the top-up ends at the next reset, and an
        # account paused for its quota comes back once the top-up covers what it used.
        GB = 1 << 30
        out = mk('out', 50, used_down=60 * GB, enabled=0, disabled_reason='quota')
        free = mk('free', 0)
        r = self.post('users-bulk', {'action': 'add_extra', 'ids': [out['id'], free['id']], 'value': 20})
        self.assertEqual(r['done'], 2)
        self.assertEqual((r['applied'], r['skipped']), (1, 1))
        u = db.user(out['id'])
        self.assertEqual((u['quota_gb'], u['extra_gb'], u['enabled'], u['disabled_reason']), (50, 20, 1, ''))
        self.assertEqual(db.user(free['id'])['extra_gb'], 0)               # unlimited stays unlimited
        self.post('users/%d/reset' % out['id'], {})                         # a new period: the top-up ends
        self.assertEqual(db.user(out['id'])['extra_gb'], 0)
        short = mk('short', 50, used_down=80 * GB, enabled=0, disabled_reason='quota')
        self.post('users-bulk', {'action': 'add_extra', 'ids': [short['id']], 'value': 10})
        self.assertEqual(db.user(short['id'])['enabled'], 0)             # 60 GB do not cover 80: still paused
        status, _, _ = self.req('POST', self.pp + '/api/users-bulk', {'action': 'add_extra', 'ids': [short['id']], 'value': 0})
        self.assertEqual(status, 400)

    def test_stale_drawer_cannot_claim_a_top_up_or_extension(self):
        uid = mk('changed', 10, expire_at=int(time.time()) + 86400)['id']
        db.update_user(uid, quota_gb=0, expire_at=0)
        for action, why in [('add_extra', 'unlimited'), ('add_gb', 'unlimited'), ('extend', 'no_expiry')]:
            r = self.post('users-bulk', {'action': action, 'ids': [uid], 'value': 5})
            self.assertEqual((r['done'], r['applied'], r['skipped'], r['skip_reason']), (1, 0, 1, why))
        self.assertEqual([db.user(uid)[k] for k in ('quota_gb', 'extra_gb', 'expire_at')], [0, 0, 0])
        db.delete_user(uid)
        r = self.post('users-bulk', {'action': 'extend', 'ids': [uid], 'value': 1})
        self.assertEqual((r['done'], r['applied'], r['skipped'], r['skip_reason']), (0, 0, 1, 'unavailable'))

    def test_extend_usable_through_dates_across_short_and_long_days(self):
        try:
            zone = clock.parse('America/New_York')
        except ValueError:
            self.skipTest('IANA time zones unavailable')
        parent = mk('parent', 20)['id']
        child = mk('child', 10, invited_by=parent, invite_deduct=10)['id']
        with mock.patch.object(clock, 'zone', return_value=zone), mock.patch.object(web, 'time', wraps=time) as t:
            t.time.return_value = clock.day_end('2030-01-01')
            for before, after in [('2030-03-09', '2030-03-10'), ('2030-11-02', '2030-11-03')]:
                with self.subTest(before=before):
                    self.post('users/%d/save' % parent, {'expire_date': before})
                    r = self.post('users-bulk', {'action': 'extend', 'ids': [child, parent], 'value': 1})
                    self.assertEqual((r['applied'], r['skipped']), (2, 0))
                    self.assertEqual([db.user(i)['expire_at'] for i in (parent, child)], [clock.day_end(after)] * 2)

    def test_extend_keeps_elapsed_time_for_custom_expiry_fraction_and_expired_account(self):
        try:
            zone = clock.parse('America/New_York')
        except ValueError:
            self.skipTest('IANA time zones unavailable')
        with mock.patch.object(clock, 'zone', return_value=zone), mock.patch.object(web, 'time', wraps=time) as t:
            end = clock.day_end('2030-03-09')
            t.time.return_value = end - 3600
            for n, (expiry, days) in enumerate([(end - 1800, 1), (end, 0.5), (end - 86400, 1)]):
                uid = mk('timer%d' % n, 10, expire_at=expiry)['id']
                self.post('users-bulk', {'action': 'extend', 'ids': [uid], 'value': days})
                self.assertEqual(db.user(uid)['expire_at'], max(expiry, t.time.return_value) + days * 86400)

    def test_bulk_receipt_counts_selected_accounts_once_including_inherited_expiry(self):
        expiry = int(time.time()) + 86400
        parent = mk('parent', 20, expire_at=expiry)['id']
        child = mk('child', 10, invited_by=parent, invite_deduct=10, expire_at=expiry)['id']
        other = mk('other', 1, invited_by=parent, invite_deduct=1, expire_at=expiry)['id']
        free = mk('free', 0)['id']
        db.set_settings(node_master='main-a')
        managed = mk('managed', 4, remote_id=7, expire_at=expiry)['id']
        for ids in ([child, parent], [parent, child]):
            r = self.post('users-bulk', {'action': 'extend', 'ids': ids + [child, free, managed, 999999], 'value': 1})
            self.assertEqual((r['done'], r['applied'], r['skipped']), (3, 2, 3))
            expiry += 86400
            self.assertEqual([db.user(i)['expire_at'] for i in (parent, child, other)], [expiry] * 3)
        r = self.post('users-bulk', {'action': 'add_gb', 'ids': [parent, free, managed, 999999], 'value': 1})
        self.assertEqual((r['done'], r['applied'], r['skipped']), (2, 1, 3))
        self.assertEqual([db.user(i)['quota_gb'] for i in (parent, free, managed)], [21, 0, 4])
        r = self.post('users-bulk', {'action': 'add_extra', 'ids': [parent], 'value': 3})
        self.assertEqual((r['done'], r['applied'], r['skipped']), (1, 1, 0))
        self.assertEqual(db.user(parent)['extra_gb'], 3)
        for action in ('add_gb', 'add_extra', 'extend'):
            r = self.post('users-bulk', {'action': action, 'ids': [parent], 'value': 1e-20})
            self.assertEqual((r['applied'], r['skipped'], r['skip_reason']), (0, 1, 'unchanged'))

    def test_bulk_rotate_forgets_devices_like_the_single_rotate(self):
        # #310
        one, two, other = (mk(n, 10) for n in ('rot-one', 'rot-two', 'keep'))
        for u in (one, two, other):
            for i in (1, 2):
                devices.report(u, {'device_id': '00000000-0000-4000-8000-00000000000%d' % i, 'platform': 'windows'},
                               '192.0.2.1')
            self.assertEqual(len(devices.listing(u['id'])), 2)
        self.post('users/%d/rotate' % one['id'], {})
        self.post('users-bulk', {'action': 'rotate', 'ids': [two['id'], 999999]})
        self.assertEqual(devices.listing(one['id']), [])
        self.assertEqual(devices.listing(two['id']), [])
        self.assertEqual(len(devices.listing(other['id'])), 2)
        self.assertNotEqual(db.user(two['id'])['sub_token'], two['sub_token'])

    def test_old_pending_request_stays_in_the_queue_and_the_badge_counts_all(self):
        # #280
        users = [mk('asker-%03d' % i, 10)['id'] for i in range(202)]
        old = members.request_more(users[0], 5, 'old')
        with db.transaction():
            for uid in users[1:201]:
                db.decide_request(db.add_request(uid, 1, ''), 'approved')
        newest = members.request_more(users[201], 5, 'new')
        status, body, _ = self.req('GET', self.pp + '/api/requests')
        self.assertEqual(status, 200)
        rows = json.loads(body)['requests']
        pending = [r['id'] for r in rows if r['status'] == 'pending']
        self.assertEqual(pending, [newest, old])
        self.assertEqual(len(rows), 201)                 # both pending + the latest 200 (one of them pending)
        status, body, _ = self.req('GET', self.pp + '/api/state')
        self.assertEqual(json.loads(body)['pending_requests'], 2)
        with self.assertRaises(members.Refused):          # one waiting request per member still holds
            members.request_more(users[0], 5, 'again')

    def lifetimes(self, *ids):
        return [(db.user(i)['expire_at'], db.user(i)['expire_after_days']) for i in ids]

    def test_first_use_days_reach_shared_invitees(self):
        # #309: only expire_at changes were propagated; "N days from first use" keeps expire_at at 0.
        a = mk('fu-a', 100)['id']
        b = mk('fu-b', 20, invited_by=a, invite_deduct=20)['id']
        c = mk('fu-c', 5, invited_by=b, invite_deduct=5)['id']
        free = mk('fu-free', 5, invited_by=a, invite_deduct=0)['id']
        self.post('users/%d/save' % a, {'expire_at': 0, 'expire_after_days': 30})
        self.assertEqual(self.lifetimes(a, b, c, free), [(0, 30)] * 3 + [(0, 0)])
        db.update_user(b, expire_at=2000000000, expire_after_days=0)     # b's own clock started first
        db.update_user(c, expire_at=0, expire_after_days=30)
        self.post('users/%d/save' % a, {'note': 'x', 'expire_at': 0, 'expire_after_days': 30})   # no change
        self.assertEqual(self.lifetimes(b, c), [(2000000000, 0), (0, 30)])
        self.post('users/%d/save' % a, {'expire_at': 0, 'expire_after_days': 60})
        self.assertEqual(self.lifetimes(a, b, c), [(0, 60), (2000000000, 0), (0, 60)])
        self.post('users/%d/save' % a, {'expire_at': 0, 'expire_after_days': 0})     # never
        self.assertEqual(self.lifetimes(a, b, c), [(0, 0)] * 3)
        self.post('users/%d/save' % a, {'expire_at': 2100000000, 'expire_after_days': 0})
        self.assertEqual(self.lifetimes(b, c), [(2100000000, 0)] * 2)
        self.post('users/%d/save' % a, {'expire_at': 0, 'expire_after_days': 7})     # a date back to first use
        self.assertEqual(self.lifetimes(a, b, c), [(0, 7)] * 3)

    def test_bulk_top_up_starts_a_due_period_once_and_respects_manual_pauses(self):
        due = dict(reset_day=1, last_reset='2000-01', used_down=20 << 30, extra_gb=4, enabled=0)
        out = mk('out', 10, disabled_reason='quota', **due)['id']
        paused = mk('paused', 10, disabled_reason='manual', **due)['id']
        r = self.post('users-bulk', {'action': 'add_extra', 'ids': [out, paused, out], 'value': 2.5})
        self.assertEqual(r['done'], 2)
        for uid, enabled, reason in ((out, 1, ''), (paused, 0, 'manual')):
            u = db.user(uid)
            self.assertEqual((u['used_down'], u['extra_gb'], u['enabled'], u['disabled_reason']),
                             (0, 2.5, enabled, reason))
        self.post('users-bulk', {'action': 'add_extra', 'ids': [out], 'value': 1})
        self.assertEqual(db.user(out)['extra_gb'], 3.5)


if __name__ == '__main__':
    unittest.main()
