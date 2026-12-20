"""Tests for the management features: bulk actions, batch creation, CSV export, device limits, lifetime from
first use, two-step sign-in, sign-in history, custom routing, Telegram commands, 24-hour server history.

    python -m unittest tests.test_admin
"""
import json
import os
import sqlite3
import threading
import time
import unittest
import urllib.parse
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import certs, cores, db, jobs, notify, rules, secure, subscription, web

PW = {'X-V2V-Password': 'adminpassword'}     # a restore asks for the admin password again

GIB = 1 << 30


class Totp(unittest.TestCase):
    def test_rfc6238_vector(self):
        # RFC 6238 appendix B, SHA-1, secret "12345678901234567890"
        import base64
        sec = base64.b32encode(b'12345678901234567890').decode()
        self.assertEqual(secure.totp(sec, at=59, digits=8), '94287082')
        self.assertEqual(secure.totp(sec, at=1111111109, digits=8), '07081804')

    def test_check_window(self):
        sec = secure.totp_secret()
        now = 1_700_000_000
        self.assertTrue(secure.totp_check(sec, secure.totp(sec, now), at=now))
        self.assertTrue(secure.totp_check(sec, secure.totp(sec, now - 30), at=now))     # clock drift
        self.assertFalse(secure.totp_check(sec, secure.totp(sec, now - 120), at=now))
        self.assertFalse(secure.totp_check(sec, '', at=now))
        self.assertFalse(secure.totp_check('', '123456', at=now))


class Limits(tu.Base):
    def test_lifetime_starts_on_first_use(self):
        uid = db.add_user('later', 0, expire_after_days=30)
        jobs.enforce()
        self.assertEqual(db.user(uid)['expire_at'], 0)                 # not used yet: clock not started
        db.add_traffic(uid, 10, 1000)
        jobs.enforce()
        u = db.user(uid)
        self.assertAlmostEqual(u['expire_at'], time.time() + 30 * 86400, delta=60)
        self.assertEqual(u['expire_after_days'], 0)

    def test_lifetime_starts_on_a_free_server_too(self):
        # On a x0 server the traffic is billed as 0 bytes; the first visit still starts the clock.
        uid = db.add_user('free', 0, expire_after_days=7)
        db.add_traffic(uid, db.billed(5000, 0), db.billed(90000, 0))
        self.assertEqual(db.user(uid)['used_up'] + db.user(uid)['used_down'], 0)
        jobs.enforce()
        self.assertAlmostEqual(db.user(uid)['expire_at'], time.time() + 7 * 86400, delta=60)

    def test_device_limit_pause_and_release(self):
        uid = db.add_user('busy', 0, max_ips=2)
        other = db.add_user('fine', 0, max_ips=2)
        online = {uid: {'ips': ['1.1.1.1', '2.2.2.2'], 'devices': 3, 'protocols': ['hy2', 'reality']},
                  other: {'ips': ['3.3.3.3'], 'devices': 1, 'protocols': ['reality']}}
        now = time.time()
        self.assertFalse(jobs.device_limits(db.settings(), online, now - 60))     # one reading is not enough
        self.assertTrue(db.user(uid)['enabled'])
        self.assertTrue(jobs.device_limits(db.settings(), online, now))
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'devices'))
        self.assertTrue(db.user(other)['enabled'])
        self.assertEqual(db.events('devices')[0]['user_id'], uid)
        jobs.enforce(now + 60)
        self.assertFalse(db.user(uid)['enabled'])                      # still inside the 10 minutes
        jobs.enforce(now + jobs.DEVICE_PAUSE + 1)
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (1, ''))

    def test_device_pause_does_not_replace_an_admin_turning_the_account_off(self):
        # The check reads who is online (seconds) and the accounts before the admin's change lands.
        uid = db.add_user('busy', 0, max_ips=1)
        stale = db.users()
        db.update_user(uid, enabled=0, disabled_reason='')            # the admin turns it off by hand
        now = time.time()
        with mock.patch.object(db, 'users', return_value=stale):
            for t in (now - 60, now):                                 # over on two checks in a row
                self.assertFalse(jobs.device_limits(db.settings(), {uid: {'ips': ['1.1.1.1', '2.2.2.2'], 'devices': 2}}, t))
        jobs.enforce(now + jobs.DEVICE_PAUSE + 1)
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason'], u['paused_until']), (0, '', 0))   # stays off

    def test_device_limit_warn_only(self):
        db.set_settings(ip_limit_pause=False)
        uid = db.add_user('warned', 0, max_ips=1)
        for _ in range(2):                                            # over on two checks in a row
            self.assertFalse(jobs.device_limits(db.settings(), {uid: {'ips': ['1.1.1.1', '2.2.2.2'], 'devices': 2}}))
        self.assertTrue(db.user(uid)['enabled'])
        self.assertEqual(len(db.events('devices')), 1)
        now = time.time()
        for minute in range(1, 30):                                   # still over the limit every check
            jobs.device_limits(db.settings(), {uid: {'ips': ['1.1.1.1', '2.2.2.2'], 'devices': 2}}, now + 60 * minute)
        self.assertEqual(len(db.events('devices')), 1)
        jobs.device_limits(db.settings(), {uid: {'ips': ['1.1.1.1', '2.2.2.2'], 'devices': 2}}, now + 3700)
        self.assertEqual(len(db.events('devices')), 2)


class Routing(tu.Base):
    def test_google_play_cn_names_go_through_the_proxy(self):
        # services.googleapis.cn must not fall into the cn list's catch-all .cn rule (Google Play stalls direct)
        plan = rules.route_plan(db.settings())
        for d in ('googleapis.cn', 'google.cn'):
            self.assertLess(plan.index(('suffix', d, 'proxy')), plan.index(('set', 'cn', 'cn')))
        uid = db.add_user('gp', 0)
        s = dict(db.settings(), public_host='203.0.113.5')
        clash = subscription.clash(s, db.user(uid), 'https://x')
        self.assertIn('DOMAIN-SUFFIX,googleapis.cn,%s' % subscription.names(s)['proxy'], clash['rules'])
        # the owner's own direct list still wins
        plan = rules.route_plan(dict(db.settings(), custom_direct=['google.cn']))
        self.assertIn(('suffix', 'google.cn', 'direct'), plan)
        self.assertNotIn(('suffix', 'google.cn', 'proxy'), plan)

    def test_custom_lists_in_every_format(self):
        s = dict(db.settings(), custom_direct=['corp.example'], custom_proxy=['news.example'],
                 custom_block=['tracker.example', 'corp.example'])
        plan = rules.route_plan(s)
        mine = [p for p in plan if p[1] in ('corp.example', 'news.example', 'tracker.example')]
        self.assertEqual(mine, [('suffix', 'tracker.example', 'reject'), ('suffix', 'corp.example', 'reject'),
                                ('suffix', 'news.example', 'proxy')])                 # block wins, no duplicates
        self.assertLess(plan.index(mine[0]), plan.index(('set', 'cn', 'cn')))
        uid = db.add_user('r', 0)
        u = db.user(uid)
        s['public_host'] = '203.0.113.5'
        clash = subscription.clash(s, u, 'https://x')
        self.assertIn('DOMAIN-SUFFIX,tracker.example,REJECT', clash['rules'])
        self.assertIn('DOMAIN-SUFFIX,news.example,%s' % subscription.names(s)['proxy'], clash['rules'])
        sb = subscription.singbox(s, u, 'https://x')
        self.assertTrue(any('tracker.example' in r.get('domain_suffix', ()) and r.get('action') == 'reject'
                            for r in sb['route']['rules']))
        sr = subscription.shadowrocket(s, u, 'https://x')
        self.assertIn('DOMAIN-SUFFIX,tracker.example,REJECT', sr)

    def test_validation(self):
        s = db.settings()
        out = web.validate_settings({'custom_direct': 'https://Example.COM/path\n*.foo.org, +.bar.net\n\nexample.com'}, s)
        self.assertEqual(out['custom_direct'], ['example.com', 'foo.org', 'bar.net'])
        self.assertIsInstance(web.validate_settings({'custom_block': 'not a domain!'}, s), str)


class TelegramCommands(tu.Base):
    def test_commands(self):
        db.add_user('heavy', 10, used_down=5 * GIB)
        db.add_user('light', 0)
        out = jobs.tg_command('/users')
        self.assertLess(out.index('heavy'), out.index('light'))         # biggest first
        self.assertIn('heavy', jobs.tg_command('/user HEAVY'))
        self.assertIn('/status', jobs.tg_command('/help'))
        kind, name, data, _ = jobs.tg_command('/backup')
        self.assertEqual(kind, 'file')
        self.assertEqual(json.loads(data)['format'], 'vps2vpn-backup-1')

    def test_bot_answers_only_the_owner(self):
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True, setup_done=True)
        calls, sent = [], []
        stop = threading.Event()
        batches = [{'result': [{'update_id': 1, 'message': {'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42}, 'text': '/old'}}]},   # before start
                   {'result': [{'update_id': 2, 'message': {'chat': {'id': 7}, 'text': '/status'}},  # stranger
                               {'update_id': 3, 'message': {'chat': {'id': 42, 'type': 'group'}, 'from': {'id': 9},
                                                            'text': '/backup'}},       # a group that took the id
                               {'update_id': 4, 'message': {'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42},
                                                            'text': '/help'}}]}]

        def fake_call(token, method, params=None, timeout=10):
            calls.append((method, dict(params or {})))
            if method == 'getUpdates':
                if not batches:
                    stop.set()
                    return {'result': []}
                return batches.pop(0)
            sent.append(params)
            return {'ok': True}
        real = notify._call
        notify._call = fake_call
        try:
            notify.bot_loop(stop, lambda text: 'reply to ' + text, lambda m: None)
        finally:
            notify._call = real
        self.assertEqual([p['text'] for p in sent], ['reply to /help'])
        self.assertEqual(sent[0]['chat_id'], '42')
        self.assertEqual(calls[1][1]['offset'], 2)                       # old update acknowledged, not answered

    def test_unlimited_approval_keeps_the_decline_button_available(self):
        uid = db.add_user('member', 10)
        rid = db.add_request(uid, 3, 'extra')
        db.update_user(uid, quota_gb=0)
        query = {'id': 'press', 'message': {'message_id': 5, 'text': 'request'}}
        with mock.patch.object(notify, '_call') as call, mock.patch.object(web, 'apply_async') as apply, \
                mock.patch.object(jobs, 'enforce') as enforce:
            for lang, hint in [('zh', '拒绝'), ('en', 'Decline')]:
                db.set_settings(language=lang)
                result = jobs.tg_press('req:%d:a' % rid)
                notify._answer_button(db.settings(), query, result)
                self.assertIn(hint, result)
                self.assertEqual([c.args[1] for c in call.call_args_list], ['answerCallbackQuery'])
                call.reset_mock()
                self.assertEqual(db.request_by_id(rid)['status'], 'pending')
                self.assertEqual(db.user(uid)['extra_gb'], 0)
                apply.assert_not_called()
                enforce.assert_not_called()
            result = jobs.tg_press('req:%d:r' % rid)
            notify._answer_button(db.settings(), query, result)
            self.assertEqual([c.args[1] for c in call.call_args_list], ['answerCallbackQuery', 'editMessageText'])
            self.assertEqual(db.request_by_id(rid)['status'], 'rejected')
            self.assertEqual(db.user(uid)['extra_gb'], 0)
            apply.assert_called_once_with()
            enforce.assert_called_once_with()

    def test_request_buttons_only_from_the_owner_and_only_once(self):
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True, setup_done=True, tg_bot=True)
        uid = db.add_user('bea', 10, used_down=12 * GIB, enabled=0, disabled_reason='quota')
        rid = db.add_request(uid, 5, 'exams')
        stop = threading.Event()
        press = lambda frm, chat_type='private', data='req:%d:a' % rid: {'id': 'q%d' % frm, 'data': data, 'from': {'id': frm},
            'message': {'message_id': 5, 'text': 'bea asks', 'chat': {'id': 42, 'type': chat_type}}}
        batches = [{'result': []},                                                   # priming
                   {'result': [{'update_id': 2, 'callback_query': press(7)},          # a stranger
                               {'update_id': 3, 'callback_query': press(9, 'group')},
                               {'update_id': 4, 'callback_query': press(42)},         # the owner
                               {'update_id': 5, 'callback_query': press(42)}]}]       # pressed twice
        calls = []

        def fake_call(token, method, params=None, timeout=10):
            calls.append((method, dict(params or {})))
            if method == 'getUpdates':
                if not batches:
                    stop.set()
                    return {'result': []}
                return batches.pop(0)
            return {'ok': True}
        # An actual apply would race the next test's database reset and notification recorder.
        with mock.patch.object(notify, '_call', fake_call), mock.patch.object(jobs, 'enforce') as enforce, \
                mock.patch.object(web, 'apply_async') as apply:
            notify.bot_loop(stop, lambda text: '', lambda m: None, jobs.tg_press)
        apply.assert_called_once_with()
        enforce.assert_called_once_with()
        self.assertIn('callback_query', calls[0][1]['allowed_updates'])
        answers = [p['text'] for m, p in calls if m == 'answerCallbackQuery']
        self.assertEqual(len(answers), 2)                                  # strangers get nothing
        self.assertIn('5 GB', answers[0])
        self.assertIn('已经处理过', answers[1])
        self.assertEqual(db.request_by_id(rid)['status'], 'approved')
        u = db.user(uid)
        self.assertEqual((u['extra_gb'], u['enabled']), (5, 1))            # 15 GB now cover the 12 used
        self.assertEqual(jobs.tg_press('req:x:a'), '')                     # not ours: no answer

    def test_buttons_only_while_the_command_bot_runs(self):
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True, tg_bot=False)
        sent = []
        real = notify._call
        notify._call = lambda token, method, params=None, timeout=10: (sent.append(params), {'ok': True})[1]
        try:
            notify.send('a', buttons=[[('Approve', 'req:1:a')]])
            db.set_settings(tg_bot=True)
            notify.send('b', buttons=[[('Approve', 'req:1:a')]])
        finally:
            notify._call = real
        self.assertNotIn('reply_markup', sent[0])
        self.assertEqual(json.loads(sent[1]['reply_markup'])['inline_keyboard'][0][0]['callback_data'], 'req:1:a')

    def test_day_scale_reminder_is_not_repeated_after_a_restart(self):
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True)
        sent = []

        def fake_call(token, method, params=None, timeout=10):
            sent.append((params or {}).get('text'))
            return {'ok': True}
        real = notify._call
        notify._call = fake_call
        try:
            self.assertTrue(notify.send('ends tomorrow', key='uexp1-7-100', every=40 * 86400))
            with notify._recent_lock:
                notify._recent.clear()                                   # what a restart forgets
            self.assertFalse(notify.send('ends tomorrow', key='uexp1-7-100', every=40 * 86400))
            # Short-window alerts stay in memory only and may repeat after a restart.
            self.assertTrue(notify.send('core down', key='down', every=600))
            with notify._recent_lock:
                notify._recent.clear()
            self.assertTrue(notify.send('core down', key='down', every=600))
            # A new owner chat still gets its first reminder.
            db.set_settings(tg_chat='43')
            self.assertTrue(notify.send('ends tomorrow', key='uexp1-7-100', every=40 * 86400))
            # Once the window has passed it is sent again.
            db.set_settings(tg_chat='42')
            with notify._recent_lock:
                notify._recent.clear()
            stored = [r['key'] for r in db.q('SELECT key FROM alerts_sent') if r['key'].endswith(':42:uexp1-7-100')]
            db.mark_alert_sent(stored[0], at=time.time() - 41 * 86400)
            self.assertTrue(notify.send('ends tomorrow', key='uexp1-7-100', every=40 * 86400))
        finally:
            notify._call = real
        self.assertEqual(len(sent), 5)

    def test_disabled_or_rebound_during_poll_must_drop_stale_commands(self):
        changes = (
            {'tg_token': '', 'tg_chat': ''},
            {'tg_token': '2:y'},
            {'tg_chat': '99'},
            {'tg_bot': False},
        )
        for changed in changes:
            with self.subTest(changed=changed):
                db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True, tg_bot=True, setup_done=True)
                handled, sent = [], []
                stop = threading.Event()
                poll_count = [0]

                def fake_call(token, method, params=None, timeout=10):
                    if method == 'getUpdates':
                        poll_count[0] += 1
                        if poll_count[0] == 1:
                            return {'ok': True, 'result': []}  # initial backlog drained
                        db.set_settings(**changed)  # admin acts during the long-poll
                        stop.set()
                        return {'ok': True, 'result': [
                            {'update_id': 2, 'message': {'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42}, 'text': '/status'}}]}
                    sent.append((token, params))
                    return {'ok': True}

                def handle(command):
                    handled.append(command)
                    return 'private data'
                orig = notify._call
                notify._call = fake_call
                try:
                    notify.bot_loop(stop, handle, lambda line: None)
                finally:
                    notify._call = orig
                self.assertEqual(poll_count[0], 2)
                self.assertEqual(handled, [])
                self.assertEqual(sent, [])

    def test_disabling_during_handler_cancels_reply_and_later_commands(self):
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True, tg_bot=True, setup_done=True)
        handled, sent = [], []
        stop = threading.Event()
        polls = [0]

        def fake_call(token, method, params=None, timeout=10):
            if method == 'getUpdates':
                polls[0] += 1
                if polls[0] == 1:
                    return {'ok': True, 'result': []}
                stop.set()
                return {'ok': True, 'result': [
                    {'update_id': 2, 'message': {'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42}, 'text': '/status'}},
                    {'update_id': 3, 'message': {'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42}, 'text': '/backup'}}]}
            sent.append(params)
            return {'ok': True}

        def handle(command):
            handled.append(command)
            db.set_settings(tg_token='', tg_chat='')  # revocation while handle() is working
            return 'must not be sent'
        orig = notify._call
        notify._call = fake_call
        try:
            notify.bot_loop(stop, handle, lambda line: None)
        finally:
            notify._call = orig
        self.assertEqual(handled, ['/status'])
        self.assertEqual(sent, [])

    def test_long_reply_stops_between_chunks_after_revocation(self):
        db.set_settings(tg_token='1:x', tg_chat='42', tg_verified=True, tg_bot=True, setup_done=True)
        snapshot = db.settings()
        sent = []
        orig = notify._call

        def fake_call(token, method, params=None, timeout=10):
            sent.append((token, params['chat_id'], params['text']))
            db.set_settings(tg_token='', tg_chat='')
            return {'ok': True}
        notify._call = fake_call
        try:
            notify.reply(snapshot, '42', 'x' * (notify.MAX_TEXT + 10))
        finally:
            notify._call = orig
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1], '42')
        self.assertEqual(len(sent[0][2]), notify.MAX_TEXT)


class BackupSize(tu.Base):
    """#305: an export is never larger than what the panel restores."""

    def test_finished_history_is_dropped_to_fit_and_accounts_alone_too_big_is_an_error(self):
        uid = db.add_user('backup-size', 10)
        now = int(time.time())
        db.add_invite(code='LIVE', kind='admin', valid_until=now + 86400, note='x' * 2000)
        for i in range(20):
            db.add_invite(code='OLD%d' % i, kind='admin', valid_until=now - 1, status='used', note='x' * 2000)
        pending = db.add_request(uid, 5, 'please')
        for i in range(20):
            rid = db.add_request(uid, 5, 'y' * 2000)
            db.x("UPDATE requests SET status='approved' WHERE id=?", (rid,))
        full = db.export_all()
        self.assertEqual((len(full['invites']), len(full['requests'])), (21, 21))
        small = db._json_size(full) - 40000
        trimmed = db.export_all(limit=small)
        self.assertLessEqual(db._json_size(trimmed), small)
        self.assertEqual([i['code'] for i in trimmed['invites']], ['LIVE'])
        self.assertEqual([r['id'] for r in trimmed['requests']], [pending])
        self.assertEqual(len(trimmed['users']), len(full['users']))
        with self.assertRaises(ValueError):
            db.export_all(limit=1000)
        self.assertGreaterEqual(db.BACKUP_MAX, 64 << 20)


class History(tu.Base):
    def test_sample_and_reload(self):
        path = os.path.join(tu.ROOT if hasattr(tu, 'ROOT') else '.', 'hist-test.json')
        hst = jobs.History(path)
        hst.sample({'mem_total': 1000, 'mem_used': 250, 'rx_rate': 10, 'tx_rate': 20}, now=100)
        self.assertEqual(hst.points[-1][2:], [25.0, 10, 20])
        hst.save()
        self.assertEqual(jobs.History(path).points, hst.points)
        os.unlink(path)


class AdminWeb(tu.Base):
    """The admin API over real HTTPS."""

    def setUp(self):
        super().setUp()
        db.set_settings(public_host='127.0.0.1', setup_done=True, member_path='mem', panel_path='adm',
                        admin_hash=secure.hash_password('adminpassword'))
        certs.ensure_self_signed('127.0.0.1')
        self.httpd = web.Server(('127.0.0.1', 0), web.Handler, web.TLSContext())
        self.port = self.httpd.server_address[1]
        db.set_settings(panel_port=self.port)
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        self.cookie = ''
        web._fails.clear()
        self._apply = web.apply_async
        web.apply_async = lambda force=False: None

    def tearDown(self):
        web.apply_async = self._apply
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(5)

    req = tu.Web.req

    def test_live_part_lists_only_busy_accounts_and_skips_rows(self):
        """#442: the Overview's 5 s poll (state?part=live) carries only busy accounts and no settings."""
        self.login()
        idle = db.add_user('idle')
        talking = db.add_user('talking')
        moving = db.add_user('moving')
        db.update_user(moving, used_up=5, used_down=7)
        online = {talking: {'protocols': ['vless'], 'ips': ['198.51.100.7'], 'conns': 1}}
        with mock.patch.object(web, 'online_all', return_value=online), \
                mock.patch.object(cores, 'user_rates', return_value={moving: (10, 20)}), \
                mock.patch.object(web.Handler, 'trouble_view', side_effect=AssertionError('whole state built')):
            st, body, _ = self.req('GET', '/adm/api/state?part=live')
        self.assertEqual(st, 200, body)
        lv = json.loads(body)
        self.assertEqual((lv['part'], lv['online']), ('live', 1))
        rows = {u['id']: u for u in lv['users']}
        self.assertEqual(set(rows), {talking, moving})
        self.assertNotIn(idle, rows)
        self.assertEqual(rows[talking]['online'], online[talking])
        self.assertEqual((rows[moving]['rate_up'], rows[moving]['rate_down'], rows[moving]['used_down']), (10, 20, 7))
        for key in ('health', 'services', 'log', 'pending_requests', 'open_feedback', 'version'):
            self.assertIn(key, lv)
        self.assertNotIn('settings', lv)
        self.assertNotIn('sub_url', json.dumps(lv))

    def test_live_part_needs_a_session(self):
        self.assertEqual(self.req('GET', '/adm/api/state?part=live')[0], 401)

    def test_switching_on_an_expired_account_says_why_it_stays_paused(self):
        self.login()
        uid = db.add_user('late')
        db.update_user(uid, expire_at=int(time.time()) - 60, enabled=0, disabled_reason='expired')
        st, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, {'enabled': True})
        self.assertEqual((st, json.loads(body).get('still_paused')), (200, 'expired'))
        st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': [uid], 'action': 'enable'})
        self.assertEqual(json.loads(body)['still_paused'], 1)

    def test_main_server_accounts_are_read_only_on_a_joined_server(self):
        self.login()
        uid = db.add_user('mum@main')
        db.update_user(uid, remote_id=7)
        db.set_settings(node_master='main-sg', node_master_id='abc')
        for action, body in (('save', {'quota_gb': 5}), ('reset', {}), ('rotate', {}), ('delete', {})):
            st, _, _ = self.req('POST', '/adm/api/users/%d/%s' % (uid, action), body)
            self.assertEqual(st, 409, action)
        st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': [uid], 'action': 'disable'})
        self.assertEqual(json.loads(body)['done'], 0)
        self.assertTrue(db.user(uid)['enabled'])
        # once this server has left its main server, the leftovers are its own to tidy up
        db.set_settings(node_master='', node_master_id='')
        st, _, _ = self.req('POST', '/adm/api/users/%d/delete' % uid, {})
        self.assertEqual(st, 200)

    def login(self, **extra):
        return self.req('POST', '/adm/api/login', dict({'username': 'admin', 'password': 'adminpassword'}, **extra))


    def test_restore_rejects_bad_invite_history_over_https(self):
        self.login()
        uid = db.add_user('restore-http-member', quota_gb=3)
        db.add_invite(code='restore-http-code', kind='admin', valid_until=int(time.time()) + 86400,
                      used_by=str(uid), uses=1, status='used')
        before = db.export_all()
        damaged = json.loads(json.dumps(before))
        damaged['invites'][0]['used_by'] = 'not-an-id'
        status, body, _ = self.req('POST', '/adm/api/restore', damaged, headers=PW)
        self.assertEqual(status, 400, body)
        self.assertEqual(db.export_all(), before)
        self.assertEqual(self.req('GET', '/adm/api/invites')[0], 200)
        # every field redemption and the quota maths read, not only the history
        for field, value in (('code', ''), ('code', 7), ('kind', 'root'), ('quota_gb', '5'), ('quota_gb', -1),
                             ('valid_until', None), ('max_uses', 0), ('reset_day', 40), ('status', 'odd')):
            damaged = json.loads(json.dumps(before))
            damaged['invites'][0][field] = value
            status, body, _ = self.req('POST', '/adm/api/restore', damaged, headers=PW)
            self.assertEqual(status, 400, (field, value, body))
        damaged = json.loads(json.dumps(before))
        damaged['invites'].append(dict(damaged['invites'][0], id=damaged['invites'][0]['id'] + 1))
        self.assertEqual(self.req('POST', '/adm/api/restore', damaged, headers=PW)[0], 400)    # duplicate code
        self.assertEqual(db.export_all(), before)
        # a good restore forgets the old install's alert history (its keys name other users)
        db.x('INSERT OR REPLACE INTO alerts_sent(key, at) VALUES(?, ?)', ('old-key', int(time.time())))
        self.assertEqual(self.req('POST', '/adm/api/restore', before, headers=PW)[0], 200)
        self.assertEqual(db.q('SELECT COUNT(*) AS n FROM alerts_sent')[0]['n'], 0)

    def test_speed_limits_servers_and_traffic_rate_over_https(self):
        self.login()
        st, body, _ = self.req('POST', '/adm/api/users', {'name': 'capped', 'quota_gb': 5, 'speed_mbps': 20,
                                                          'throttle_mbps': 2, 'servers': ['main']})
        self.assertEqual(st, 200, body)
        uid = json.loads(body)['id']
        u = db.user(uid)
        self.assertEqual((u['speed_mbps'], u['throttle_mbps'], u['servers']), (20.0, 2.0, 'main'))
        for bad in ({'speed_mbps': -1}, {'throttle_mbps': 'x'}, {'speed_mbps': 10 ** 9}, {'servers': ['Bad id']},
                    {'servers': 'main;rm'}):
            st, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, bad)
            self.assertEqual(st, 400, (bad, body))
        self.assertEqual(db.user(uid)['speed_mbps'], 20.0)
        st, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, {'speed_mbps': 0, 'servers': ''})
        self.assertEqual(st, 200, body)
        self.assertEqual((db.user(uid)['speed_mbps'], db.user(uid)['servers']), (0.0, ''))
        st, body, _ = self.req('POST', '/adm/api/invites', {'kind': 'admin', 'quota_gb': 10, 'valid_days': 7,
                                                            'speed_mbps': 50, 'servers': ['main']})
        self.assertEqual(st, 200, body)
        st, body, _ = self.req('GET', '/adm/api/invites')
        inv = json.loads(body)['invites'][0]
        self.assertEqual((inv['speed_mbps'], inv['servers']), (50, ['main']))
        for value in (-1, 101, 'two', float('inf')):
            st, body, _ = self.req('POST', '/adm/api/settings', {'traffic_rate': value}) if value != float('inf') \
                else self.req('POST', '/adm/api/settings', {'traffic_rate': '1e999'})
            self.assertEqual(st, 400, (value, body))
        self.assertEqual(self.req('POST', '/adm/api/settings', {'traffic_rate': 1.5})[0], 200)
        self.assertEqual(db.settings()['traffic_rate'], 1.5)
        st, body, _ = self.req('GET', '/adm/api/state')
        row = next(r for r in json.loads(body)['users'] if r['id'] == uid)
        self.assertEqual((row['throttle_mbps'], row['limit_mbps']), (2.0, 0.0))
        self.assertIn('active', json.loads(body)['shaper'])

    def test_concurrent_creation_preserves_login_and_backup_name_uniqueness(self):
        self.login()
        ready = threading.Barrier(2)
        validate = web.user_fields
        results = []

        def together(data):
            fields = validate(data)
            ready.wait(timeout=5)
            return fields

        def create(name):
            results.append(self.req('POST', '/adm/api/users', {'name': name, 'quota_gb': 10})[0])

        with mock.patch.object(web, 'user_fields', together):
            threads = [threading.Thread(target=create, args=(name,)) for name in ('Team', 'team')]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(sorted(results), [200, 400])
        self.assertEqual(len(db.users()), 1)
        db.import_all(db.export_all())
        self.assertEqual(db.user_by_name('TEAM')['quota_gb'], 10)

    def test_single_creation_lost_receipt_returns_the_original_account(self):
        self.login()
        data = {'name': 'Team', 'quota_gb': 10}
        headers = {'X-V2V-Request': 'a' * 32}
        first = self.req('POST', '/adm/api/users', data, headers=headers)[:2]
        self.assertEqual(first[0], 200)
        retry = self.req('POST', '/adm/api/users', data, headers=headers)[:2]
        self.assertEqual(retry, first)
        self.assertEqual(len(db.users()), 1)
        self.assertEqual(self.req('POST', '/adm/api/users', data)[0], 400)
        other = dict(data, name='New')
        self.assertEqual(self.req('POST', '/adm/api/users', other, headers=headers)[0], 400)
        self.assertEqual(len(db.users()), 1)

    def test_creation_and_rename_use_the_same_display_name(self):
        self.login()
        raw = 'Team' + chr(0x85) + 'A' + chr(0x2028) + 'B' + chr(0x2029) + 'C'
        code, body, _ = self.req('POST', '/adm/api/users', {'name': raw})
        self.assertEqual(code, 200)
        self.assertEqual(db.user(json.loads(body)['id'])['name'], 'TeamABC')
        self.assertEqual(self.req('POST', '/adm/api/users', {'name': 'teamabc'})[0], 400)

    def test_batch_rolls_back_a_partial_creation_before_retry(self):
        self.login()
        data = {'prefix': 'trial', 'count': 3, 'quota_gb': 10}
        add_user = db.add_user

        def fail_second(name, *args, **kwargs):
            if name == 'trial-02':
                raise sqlite3.OperationalError('interrupted batch')
            return add_user(name, *args, **kwargs)

        with mock.patch.object(db, 'add_user', fail_second), mock.patch.object(web, 'apply_async') as apply:
            with mock.patch.object(jobs, 'log'):
                self.assertEqual(self.req('POST', '/adm/api/users-batch', data)[0], 500)
            apply.assert_not_called()
        self.assertEqual(db.q('SELECT id FROM users WHERE name=?', ('trial-01',)), [])
        status, body, _ = self.req('POST', '/adm/api/users-batch', data)
        self.assertEqual(status, 200, body)
        self.assertEqual([db.user(i)['name'] for i in json.loads(body)['ids']],
                         ['trial-01', 'trial-02', 'trial-03'])

    def test_batch_fills_gaps_and_continues_past_a_thousand_taken_names(self):
        self.login()
        with db.transaction():
            for i in range(1, 1002):
                if i != 42:
                    db.add_user('Team-%02d' % i)
        status, body, _ = self.req('POST', '/adm/api/users-batch', {'prefix': 'team', 'count': 2})
        self.assertEqual(status, 200, body)
        self.assertEqual([db.user(i)['name'] for i in json.loads(body)['ids']], ['team-42', 'team-1002'])

    def test_retried_batch_grants_return_the_original_receipt(self):
        self.login()
        def post(endpoint, payload, key):
            return self.req('POST', '/adm/api/' + endpoint, payload, headers={'X-V2V-Request': key})[:2]

        batch = {'prefix': 'trial', 'count': 2, 'quota_gb': 10, 'expire_days': 1}
        first = post('users-batch', batch, 'a' * 32)
        self.assertEqual(first[0], 200)
        self.assertEqual(post('users-batch', batch, 'a' * 32), first)
        self.assertEqual(post('users-batch', dict(batch, count=3), 'a' * 32)[0], 400)
        self.assertEqual(post('users-batch', batch, 'invalid')[0], 400)
        self.assertEqual(len(db.users()), 2)
        ids = json.loads(first[1])['ids']
        expiry = db.user(ids[0])['expire_at']
        for action, key in [('add_extra', 'b'), ('extend', 'c'), ('add_gb', 'd')]:
            grant = {'action': action, 'ids': ids, 'value': 5}
            receipt = post('users-bulk', grant, key * 32)
            self.assertEqual(receipt[0], 200)
            self.assertEqual(post('users-bulk', grant, key * 32), receipt)
        for uid in ids:
            user = db.user(uid)
            self.assertEqual((user['extra_gb'], user['quota_gb'], user['expire_at']), (5, 15, expiry + 5 * 86400))
        self.assertEqual(post('users-bulk', grant, 'e' * 32)[0], 200)
        self.assertEqual(db.user(ids[0])['quota_gb'], 20)
        db.x('UPDATE admin_receipts SET expires=0')
        self.assertEqual(post('users-bulk', grant, 'e' * 32)[0], 200)
        self.assertEqual(db.user(ids[0])['quota_gb'], 25)
        self.assertEqual(len(db.q('SELECT request_id FROM admin_receipts')), 1)

    def test_batch_bulk_and_export(self):
        self.login()
        st, body, _ = self.req('POST', '/adm/api/users-batch', {'prefix': 'team', 'count': 3, 'quota_gb': 10,
                                                               'expire_after_days': 7, 'max_ips': 2})
        self.assertEqual(st, 200, body)
        ids = json.loads(body)['ids']
        users = [db.user(i) for i in ids]
        self.assertEqual([u['name'] for u in users], ['team-01', 'team-02', 'team-03'])
        self.assertEqual({(u['quota_gb'], u['expire_after_days'], u['max_ips']) for u in users}, {(10, 7, 2)})
        st, body, _ = self.req('POST', '/adm/api/users-batch', {'prefix': 'team', 'count': 1})
        self.assertEqual(db.user(json.loads(body)['ids'][0])['name'], 'team-04')     # skips taken names
        dated = db.add_user('dated', 0, expire_at=int(time.time()) - 86400)            # already expired
        for action, value in (('add_gb', 5), ('extend', 10), ('disable', 0)):
            st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': ids + [dated], 'action': action, 'value': value})
            self.assertEqual(st, 200, body)
        self.assertEqual(db.user(ids[0])['quota_gb'], 15)
        self.assertAlmostEqual(db.user(dated)['expire_at'], time.time() + 10 * 86400, delta=60)   # from today
        self.assertEqual(db.user(ids[0])['expire_at'], 0)            # no date yet: extend leaves it alone
        self.assertEqual(db.user(ids[1])['disabled_reason'], 'manual')
        self.assertEqual(self.req('POST', '/adm/api/users-bulk', {'ids': ids, 'action': 'extend', 'value': -1})[0], 400)
        self.assertEqual(self.req('POST', '/adm/api/users-bulk', {'ids': ids, 'action': 'drop'})[0], 400)
        st, body, headers = self.req('GET', '/adm/api/users-export')
        self.assertEqual(st, 200)
        text = body.decode('utf-8-sig')
        self.assertIn('team-01', text)
        self.assertIn('/s/' + db.user(ids[0])['sub_token'], text)
        st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': ids, 'action': 'delete'})
        self.assertIsNone(db.user(ids[0]))

    def _chain(self, exp):
        a = db.add_user('chain-a', 100, expire_at=exp)
        b = db.add_user('chain-b', 30, expire_at=exp)
        c = db.add_user('chain-c', 10, expire_at=exp)
        d = db.add_user('chain-d', 5, expire_at=exp)
        e = db.add_user('chain-e', 10, expire_at=exp)
        for child, parent, deduct in ((b, a, 10), (c, b, 10), (d, c, 5), (e, b, 10)):
            db.update_user(child, invited_by=parent, invite_deduct=deduct)
        return a, b, c, d, e

    def test_bulk_extend_of_parent_and_child_adds_the_days_once(self):
        """#306: the result must not depend on the order the accounts were selected in."""
        self.login()
        exp = int(time.time()) + 10 * 86400
        results = []
        for order in ((0, 1, 2), (2, 1, 0)):
            for u in db.users():
                db.delete_user(u['id'])
            a, b, c, _, _ = self._chain(exp)
            chosen = [(a, b, c)[i] for i in order]
            st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': chosen, 'action': 'extend', 'value': 5})
            self.assertEqual(st, 200, body)
            results.append([db.user(i)['expire_at'] for i in (a, b, c)])
        self.assertEqual(results[0], [exp + 5 * 86400] * 3)
        self.assertEqual(results[0], results[1])

    def test_single_reset_does_not_undo_a_disable_made_meanwhile(self):
        """#279: a manual disable racing a reset ends up disabled, whatever the interleaving."""
        self.login()
        uid = db.add_user('racer', 10, expire_at=int(time.time()) + 86400)
        db.update_user(uid, enabled=0, disabled_reason='quota', used_down=20 << 30)
        real_update = db.update_user
        other = []

        def disable():
            with db.transaction():
                real_update(uid, enabled=0, disabled_reason='manual')

        def racing_update(i, **fields):
            real_update(i, **fields)
            if not other:      # right after the reset's first write, another admin disables the account
                other.append(threading.Thread(target=disable))
                other[0].start()
                other[0].join(0.2)
        with mock.patch.object(db, 'update_user', racing_update):
            st, body, _ = self.req('POST', '/adm/api/users/%d/reset' % uid, {})
        other[0].join(5)
        self.assertEqual(st, 200, body)
        u = db.user(uid)
        self.assertEqual((u['enabled'], u['disabled_reason']), (0, 'manual'))

    def test_bulk_delete_in_an_invite_chain_ignores_id_order(self):
        """#312: same set of accounts, any order, same invite links and carved quota afterwards."""
        self.login()
        exp = int(time.time()) + 10 * 86400
        outcomes = []
        for forward in (True, False):
            for u in db.users():
                db.delete_user(u['id'])
            a, b, c, d, e = self._chain(exp)
            chosen = [b, c] if forward else [c, b]
            st, body, _ = self.req('POST', '/adm/api/users-bulk', {'ids': chosen, 'action': 'delete'})
            self.assertEqual(st, 200, body)
            name = {a: 'a', 0: ''}
            outcomes.append([(name.get(db.user(i)['invited_by'], '?'), db.user(i)['invite_deduct']) for i in (d, e)])
        self.assertEqual(outcomes[0], outcomes[1])

    def test_nonfinite_admin_numbers_are_bad_requests_without_changes(self):
        # JSON numbers such as 1e309 decode to float('inf'), then int(inf)
        # raises OverflowError. Every affected API should return HTTP 400.
        self.login()
        users_before = len(db.users())
        invites_before = len(db.invites())
        settings_before = db.settings()
        nonfinite = float('inf')
        cases = (
            ('users-batch', {'prefix': 'nonfinite', 'count': nonfinite}),
            ('invites', {'kind': 'admin', 'inviter': nonfinite}),
            ('invites', {'kind': 'admin', 'max_uses': nonfinite}),
            ('invites', {'kind': 'admin', 'valid_days': nonfinite}),
            ('settings', {'hy2_port': nonfinite}),
            ('settings', {'server_reset_day': nonfinite}),
        )
        for endpoint, payload in cases:
            with self.subTest(endpoint=endpoint, payload=payload):
                status, body, _ = self.req('POST', '/adm/api/' + endpoint, payload)
                self.assertEqual(status, 400, body)
        self.assertEqual(len(db.users()), users_before)
        self.assertEqual(len(db.invites()), invites_before)
        self.assertEqual(db.settings()['hy2_port'], settings_before['hy2_port'])
        self.assertEqual(db.settings()['server_reset_day'], settings_before['server_reset_day'])

    def test_bulk_rejects_oversized_requests_atomically(self):
        self.login()
        uid = db.add_user('bulk-limit', 10)
        ids = [uid] + list(range(100000, 102000))
        st, body, _ = self.req('POST', '/adm/api/users-bulk',
                               {'ids': ids, 'action': 'disable'})
        self.assertEqual(st, 400, body)
        self.assertIn('2000', json.loads(body)['error'])
        self.assertEqual(db.user(uid)['enabled'], 1)

    def test_bulk_expire_extension_respects_max_epoch_atomically(self):
        self.login()
        first_expiry = int(time.time()) + 15 * 86400
        first = db.add_user('expiry-ok-first', 1, expire_at=first_expiry)
        boundary = db.add_user('expiry-at-max', 1, expire_at=web.MAX_ACCOUNT_EXPIRE_AT)
        status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                   {'ids': [first, boundary], 'action': 'extend', 'value': 1})
        self.assertEqual(status, 400, body)
        self.assertIn('expire_at', json.loads(body)['error'])
        self.assertEqual(db.user(first)['expire_at'], first_expiry)
        self.assertEqual(db.user(boundary)['expire_at'], web.MAX_ACCOUNT_EXPIRE_AT)

    def test_bulk_repeated_ids_are_applied_only_once(self):
        self.login()
        expires = int(time.time()) + 20 * 86400
        uid = db.add_user('bulk-once', 10, expire_at=expires)
        repeated = [uid, str(uid), uid]

        status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                   {'ids': repeated, 'action': 'add_gb', 'value': 3})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)['done'], 1)
        self.assertEqual(db.user(uid)['quota_gb'], 13)

        status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                   {'ids': repeated, 'action': 'extend', 'value': 2})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)['done'], 1)
        self.assertEqual(db.user(uid)['expire_at'], expires + 2 * 86400)

        # A string is not an ID array: iterating its characters used to
        # silently mutate unrelated accounts that happened to have those IDs.
        for bad in (str(uid), {'id': uid}, 10, True):
            status, _, _ = self.req('POST', '/adm/api/users-bulk',
                                    {'ids': bad, 'action': 'add_gb', 'value': 99})
            self.assertEqual(status, 400)
        # Even inside a correctly typed array, lossy int(True/1.9) must not
        # silently edit user #1. Parse and validate the complete target list
        # before touching any account.
        for bad_id in (True, False, 1.5, -1, 0, '1e0', {'id': uid}):
            status, _, _ = self.req('POST', '/adm/api/users-bulk',
                                    {'ids': [uid, bad_id], 'action': 'add_gb', 'value': 99})
            self.assertEqual(status, 400, bad_id)
        self.assertEqual(db.user(uid)['quota_gb'], 13)

    def test_bulk_database_failure_rolls_back_the_whole_batch(self):
        self.login()
        first = db.add_user('bulk-atomic-first', 10)
        second = db.add_user('bulk-atomic-second', 10)
        original = db.update_user

        def fail_second(uid, **fields):
            if uid == second:
                raise sqlite3.OperationalError('injected write failure')
            return original(uid, **fields)

        payload = {'ids': [first, second], 'action': 'add_gb', 'value': 5}
        with mock.patch.object(db, 'update_user', side_effect=fail_second), \
                mock.patch.object(web.jobs, 'enforce') as enforce, \
                mock.patch.object(web, 'apply_async') as apply:
            status, body, _ = self.req('POST', '/adm/api/users-bulk', payload)
            self.assertEqual(status, 500, body)
            enforce.assert_not_called()
            apply.assert_not_called()
        self.assertEqual([db.user(i)['quota_gb'] for i in (first, second)], [10, 10])
        status, body, _ = self.req('POST', '/adm/api/users-bulk', payload)
        self.assertEqual(status, 200, body)
        self.assertEqual([db.user(i)['quota_gb'] for i in (first, second)], [15, 15])

    def test_failed_bulk_reset_keeps_usage_and_alert_receipts(self):
        self.login()
        first = db.add_user('reset-atomic-first', 10)
        second = db.add_user('reset-atomic-second', 10)
        for uid in (first, second):
            db.update_user(uid, used_up=100, used_down=200, extra_gb=1)
        original = db.update_user

        def fail_second(uid, **fields):
            if uid == second:
                raise sqlite3.OperationalError('injected write failure')
            return original(uid, **fields)

        with mock.patch.object(db, 'update_user', side_effect=fail_second), \
                mock.patch.object(web.jobs, 'forget_quota_alerts') as forget:
            status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                       {'ids': [first, second], 'action': 'reset'})
            self.assertEqual(status, 500, body)
            forget.assert_not_called()
        self.assertEqual([(db.user(i)['used_up'], db.user(i)['used_down'], db.user(i)['extra_gb'])
                          for i in (first, second)], [(100, 200, 1), (100, 200, 1)])

    def test_blank_quota_cannot_reactivate_a_paused_account(self):
        self.login()
        uid = db.add_user('quota-paused', 10, enabled=0, disabled_reason='quota', used_down=11 * GIB)
        other = db.add_user('still-capped', 20)
        for fields in ({}, {'value': None}, {'value': ''}, {'value': ' '}, {'value': False}):
            with self.subTest(fields=fields):
                status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                           {'ids': [other, uid], 'action': 'set_quota', **fields})
                self.assertEqual(status, 400, body)
                self.assertEqual(db.user(other)['quota_gb'], 20)
                self.assertEqual(db.user(uid)['enabled'], 0)
        for blank in (None, ''):
            status, body, _ = self.req('POST', '/adm/api/users/%d/save' % uid, {'quota_gb': blank})
            self.assertEqual(status, 400, body)
            self.assertEqual(db.user(uid)['quota_gb'], 10)
            self.assertEqual(db.user(uid)['disabled_reason'], 'quota')
        status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                   {'ids': [uid], 'action': 'set_quota', 'value': 0})
        self.assertEqual(status, 200, body)
        self.assertEqual((db.user(uid)['quota_gb'], db.user(uid)['enabled']), (0, 1))

    def test_bulk_value_too_large_for_float_is_rejected_not_500(self):
        self.login()
        uid = db.add_user('bulk-huge', 10)
        with mock.patch.object(web.jobs, 'enforce') as enforce:
            for action in ('extend', 'add_gb', 'set_quota'):
                status, body, _ = self.req('POST', '/adm/api/users-bulk',
                                           {'ids': [uid], 'action': action, 'value': 10 ** 309})
                self.assertEqual(status, 400, body)
                self.assertIn('invalid number', json.loads(body)['error'])
            enforce.assert_not_called()
        self.assertEqual(db.user(uid)['quota_gb'], 10)
        self.assertEqual(db.user(uid)['expire_at'], 0)

    def test_two_step_sign_in_and_history(self):
        self.login()
        st, body, _ = self.req('GET', '/adm/api/totp')
        sec = json.loads(body)['secret']
        now = time.time()
        valid = {secure.totp(sec, now + d) for d in (-30, 0, 30)}
        wrong = next('%06d' % i for i in range(10) if '%06d' % i not in valid)
        self.assertEqual(self.req('POST', '/adm/api/totp', {'secret': sec, 'code': wrong})[0], 400)
        st, body, _ = self.req('POST', '/adm/api/totp', {'secret': sec, 'code': secure.totp(sec)})
        self.assertEqual(st, 200, body)
        state = json.loads(self.req('GET', '/adm/api/state')[1])
        self.assertTrue(state['settings']['totp_on'])
        self.assertNotIn('admin_totp', state['settings'])
        # A stolen-but-valid session must not replace the enrolled factor:
        # the attacker can generate a valid code for its own proposed secret.
        replacement_secret = secure.totp_secret()
        self.assertNotEqual(replacement_secret, sec)
        st, body, _ = self.req('POST', '/adm/api/totp',
                               {'secret': replacement_secret,
                                'code': secure.totp(replacement_secret)})
        self.assertEqual(st, 409, body)
        self.assertEqual(db.settings()['admin_totp'], sec)
        self.cookie = ''
        st, body, _ = self.login()
        self.assertEqual((st, json.loads(body)['error']), (403, 'totp_required'))
        self.assertEqual(self.login(code=wrong)[0], 403)
        st, body, _ = self.login(code=secure.totp(sec))
        self.assertEqual(st, 200, body)
        hist = json.loads(self.req('GET', '/adm/api/security')[1])
        self.assertEqual([x['kind'] for x in hist['logins'][:3]], ['ok', 'fail2fa', 'ok'])
        self.assertEqual(self.req('POST', '/adm/api/totp', {'off': True, 'password': 'wrong'})[0], 403)
        self.assertEqual(self.req('POST', '/adm/api/totp', {'off': True, 'password': 'adminpassword'})[0], 200)
        self.assertEqual(db.settings()['admin_totp'], '')

    def test_a_used_2fa_code_stays_used_after_a_restart(self):
        """#307: the used time-step was only in memory, so after a restart the same code signed in again."""
        sec = secure.totp_secret()
        db.set_settings(admin_totp=sec)
        code = secure.totp(sec)
        st, body, _ = self.login(code=code)
        self.assertEqual(st, 200, body)
        self.assertGreater(db.settings()['admin_totp_step'], 0)
        web._totp_last_step.clear()                                          # what a restart forgets
        self.cookie = ''
        sessions = db.session_count()
        st, body, _ = self.login(code=code)
        self.assertEqual((st, json.loads(body)['error']), (403, 'wrong 2FA code'))
        self.assertEqual(db.session_count(), sessions)
        # a restore keeps this install's used steps; turning 2FA off and on again starts over with the new secret
        backup = db.export_all()
        backup['settings']['admin_totp_step'] = 0
        db.import_all(backup)
        web._totp_last_step.clear()
        self.assertGreater(db.settings()['admin_totp_step'], 0)
        self.assertEqual(self.login(code=code)[0], 403)


    def _login_paused_during_auth_change(self, change):
        """Hold a real HTTPS login after its old settings snapshot was read."""
        self.assertEqual(self.login()[0], 200)
        entered, resume = threading.Event(), threading.Event()
        result = []
        original_check = secure.check_password

        def slow_password_check(password, stored):
            # Authentication runs on ThreadingHTTPServer's worker, not the
            # client thread calling self.req(). Pause only its first check.
            if not entered.is_set():
                entered.set()
                if not resume.wait(10):
                    raise RuntimeError('login race test timed out')
            return original_check(password, stored)

        def old_login():
            result.append(self.req('POST', '/adm/api/login',
                                   {'username': 'admin', 'password': 'adminpassword'}))

        worker = threading.Thread(target=old_login, daemon=True)
        with mock.patch.object(secure, 'check_password', side_effect=slow_password_check):
            worker.start()
            try:
                self.assertTrue(entered.wait(5), 'old login never reached password validation')
                change()
            finally:
                resume.set()
                worker.join(5)
        self.assertFalse(worker.is_alive(), 'old login did not complete')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 409, result[0][1])
        self.assertEqual(json.loads(result[0][1])['error'], 'login settings changed; retry')
        self.assertTrue(db.session_ok(self.cookie.split('=', 1)[1]))

    def test_pending_password_only_login_cannot_outrun_totp_enrollment(self):
        secret = secure.totp_secret()

        def enable():
            st, body, _ = self.req('POST', '/adm/api/totp',
                                    {'secret': secret, 'code': secure.totp(secret)})
            self.assertEqual(st, 200, body)

        self._login_paused_during_auth_change(enable)
        self.cookie = ''
        st, body, _ = self.login()
        self.assertEqual((st, json.loads(body)['error']), (403, 'totp_required'))
        self.assertEqual(self.login(code=secure.totp(secret))[0], 200)

    def test_pending_old_password_login_cannot_outrun_password_change(self):
        def change_password():
            st, body, _ = self.req('POST', '/adm/api/password',
                                    {'old': 'adminpassword', 'new': 'newadminpassword'})
            self.assertEqual(st, 200, body)

        self._login_paused_during_auth_change(change_password)
        self.cookie = ''
        self.assertEqual(self.login()[0], 403)
        self.assertEqual(self.login(password='newadminpassword')[0], 200)

    def _admin_change_paused(self, path, body, change):
        """Hold an authenticated sign-in change in its password check while `change` runs (#110)."""
        self.assertEqual(self.login()[0], 200)
        entered, resume = threading.Event(), threading.Event()
        result = []
        original_check = secure.check_password

        def slow_password_check(password, stored):
            if not entered.is_set():
                entered.set()
                if not resume.wait(10):
                    raise RuntimeError('sign-in change race test timed out')
            return original_check(password, stored)

        worker = threading.Thread(target=lambda: result.append(self.req('POST', path, body)), daemon=True)
        with mock.patch.object(secure, 'check_password', side_effect=slow_password_check):
            worker.start()
            try:
                self.assertTrue(entered.wait(5), 'the change never reached its password check')
                change()
            finally:
                resume.set()
                worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0][0], 409, result[0][1])

    def test_pending_password_change_cannot_undo_a_later_one(self):
        def other_change():
            st, body, _ = self.req('POST', '/adm/api/password', {'old': 'adminpassword', 'new': 'secondpassword'})
            self.assertEqual(st, 200, body)

        self._admin_change_paused('/adm/api/password', {'old': 'adminpassword', 'new': 'firstpassword1'},
                                  other_change)
        self.assertTrue(secure.check_password('secondpassword', db.settings()['admin_hash']))
        self.cookie = ''
        self.assertEqual(self.req('POST', '/adm/api/login', {'username': 'admin', 'password': 'firstpassword1'})[0], 403)
        self.assertEqual(self.req('POST', '/adm/api/login', {'username': 'admin', 'password': 'secondpassword'})[0], 200)

    def test_pending_2fa_disable_cannot_undo_a_password_change(self):
        secret = secure.totp_secret()
        self.login()
        self.assertEqual(self.req('POST', '/adm/api/totp', {'secret': secret, 'code': secure.totp(secret)})[0], 200)

        def change_password():
            st, body, _ = self.req('POST', '/adm/api/password', {'old': 'adminpassword', 'new': 'secondpassword'})
            self.assertEqual(st, 200, body)

        with mock.patch.object(type(self), 'login', lambda self_, **kw: (200, '', {})):
            self._admin_change_paused('/adm/api/totp', {'off': True, 'password': 'adminpassword'}, change_password)
        self.assertEqual(db.settings()['admin_totp'], secret)

    def test_parallel_totp_disable_cannot_erase_successful_enrollment(self):
        self.login()
        new_secret = secure.totp_secret()
        off_entered = threading.Event()
        off_continue = threading.Event()
        enroll_verified = threading.Event()
        enroll_done = threading.Event()
        results = {}
        original_set = db.set_settings
        original_check = secure.totp_check

        def slow_disable(**values):
            if values.get('admin_totp') == '':
                off_entered.set()
                if not off_continue.wait(5):
                    raise RuntimeError('disable interleaving timed out')
            return original_set(**values)

        def signal_verify(secret, code, *args, **kwargs):
            if secret == new_secret:
                enroll_verified.set()
            return original_check(secret, code, *args, **kwargs)

        def disable():
            results['off'] = self.req('POST', '/adm/api/totp',
                                      {'off': True, 'password': 'adminpassword'})

        def enroll():
            try:
                results['enroll'] = self.req('POST', '/adm/api/totp',
                                              {'secret': new_secret, 'code': secure.totp(new_secret)})
            finally:
                enroll_done.set()

        # Starting with no factor is intentional: the off endpoint currently
        # permits a password-confirmed no-op; it must still be serializable.
        with mock.patch.object(db, 'set_settings', side_effect=slow_disable), \
             mock.patch.object(secure, 'totp_check', side_effect=signal_verify):
            off_thread = threading.Thread(target=disable)
            enroll_thread = threading.Thread(target=enroll)
            off_thread.start()
            try:
                self.assertTrue(off_entered.wait(5), 'disable never reached the DB write')
                enroll_thread.start()
                # The disable holds the settings transaction from its check to its write, so the
                # enrollment may not even get to validate its code before that commits.
                enroll_verified.wait(1)
                self.assertFalse(enroll_done.wait(0.1),
                                 'enrollment must wait for in-flight disable to commit')
            finally:
                off_continue.set()
                off_thread.join(5)
                if enroll_thread.ident is not None:
                    enroll_thread.join(5)
        self.assertFalse(off_thread.is_alive())
        self.assertFalse(enroll_thread.is_alive())
        self.assertEqual(results['off'][0], 200, results)
        # The disable ends every session; an enrollment that reaches its session check after that is
        # signed out. Either way a reported success is never erased.
        if results['enroll'][0] == 200:
            self.assertEqual(db.settings()['admin_totp'], new_secret)
        else:
            self.assertEqual(results['enroll'][0], 401, results)
            self.assertEqual(db.settings()['admin_totp'], '')

    def test_sign_out_other_devices(self):
        self.login()
        mine = self.cookie
        other = db.new_session()
        self.req('POST', '/adm/api/security', {'logout_others': True})
        self.assertFalse(db.session_ok(other))
        self.assertEqual(self.req('GET', '/adm/api/state')[0], 200)
        self.assertEqual(self.cookie, mine)


class AuthHardening(tu.Base):
    """Security audit 2026-11: lockout bypasses, session rotation, secrets in logs, headers."""

    def setUp(self):
        super().setUp()
        db.set_settings(public_host='127.0.0.1', setup_done=True, member_path='mem', panel_path='adm',
                        admin_hash=secure.hash_password('adminpassword'))
        certs.ensure_self_signed('127.0.0.1')
        self.httpd = web.Server(('127.0.0.1', 0), web.Handler, web.TLSContext())
        self.port = self.httpd.server_address[1]
        db.set_settings(panel_port=self.port)
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        self.cookie = ''
        web._fails.clear()
        self._apply = web.apply_async
        web.apply_async = lambda force=False: None

    tearDown = AdminWeb.tearDown
    req = tu.Web.req
    login = AdminWeb.login

    def _member(self, name, password):
        uid = db.add_user(name, 0)
        db.update_user(uid, login_hash=secure.hash_password(password))
        return uid

    def test_own_member_login_does_not_reset_the_admin_or_member_lockout(self):
        self._member('mallory', 'mallorypassword')
        self._member('victim', 'victimpassword')
        for _ in range(7):
            self.assertEqual(self.login(password='guess')[0], 403)
        # a successful login to an account the attacker owns must not wipe the count
        self.assertEqual(self.req('POST', '/mem/api/login', {'name': 'mallory', 'password': 'mallorypassword'})[0], 200)
        self.cookie = ''
        self.assertEqual(self.login(password='guess')[0], 403)
        self.assertEqual(self.login()[0], 429)
        web._fails.clear()
        for _ in range(7):
            self.assertEqual(self.req('POST', '/mem/api/login', {'name': 'victim', 'password': 'guess'})[0], 403)
        self.assertEqual(self.req('POST', '/mem/api/login', {'name': 'mallory', 'password': 'mallorypassword'})[0], 200)
        self.cookie = ''
        self.assertEqual(self.req('POST', '/mem/api/login', {'name': 'victim', 'password': 'guess'})[0], 403)
        self.assertEqual(self.req('POST', '/mem/api/login', {'name': 'victim', 'password': 'victimpassword'})[0], 429)

    def test_member_failures_do_not_lock_out_the_admin(self):
        for _ in range(8):
            self.req('POST', '/mem/api/login', {'name': 'nobody', 'password': 'guess'})
        self.assertEqual(self.login()[0], 200)

    def test_parallel_guesses_cannot_exceed_the_limit(self):
        codes = []
        lock = threading.Lock()

        def guess():
            st = self.req('POST', '/adm/api/login', {'username': 'admin', 'password': 'guess'})[0]
            with lock:
                codes.append(st)
        threads = [threading.Thread(target=guess) for _ in range(24)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(len(codes), 24)
        self.assertLessEqual(codes.count(403), 8, codes)
        self.assertEqual(codes.count(403) + codes.count(429), 24, codes)

    def test_admin_password_change_is_rate_limited_and_bounded(self):
        self.login()
        for _ in range(8):
            self.assertEqual(self.req('POST', '/adm/api/password', {'old': 'guess', 'new': 'newpassword'})[0], 403)
        self.assertEqual(self.req('POST', '/adm/api/password', {'old': 'adminpassword', 'new': 'newpassword'})[0], 429)
        self.assertTrue(secure.check_password('adminpassword', db.settings()['admin_hash']))
        web._fails.clear()
        # login refuses passwords over 128 characters, so one must not be settable here
        st, _, _ = self.req('POST', '/adm/api/password', {'old': 'adminpassword', 'new': 'x' * 129})
        self.assertEqual(st, 400)
        self.assertTrue(secure.check_password('adminpassword', db.settings()['admin_hash']))

    def test_unusable_text_and_usernames_are_refused_not_crashed_on(self):
        # A lone surrogate is valid JSON but cannot be hashed: a clear 400, not an internal error.
        self.assertEqual(self.req('POST', '/adm/api/login', {'username': 'admin', 'password': chr(0xd800)})[0], 400)
        self.login()
        for name in ('   ', 'ad\nmin', 'ad\x7fmin'):
            st, body, _ = self.req('POST', '/adm/api/password', {'old': 'adminpassword', 'new': 'newpassword1',
                                                                 'username': name})
            self.assertEqual(st, 400, (name, body))
        self.assertEqual(db.settings()['admin_user'], 'admin')
        self.assertTrue(secure.check_password('adminpassword', db.settings()['admin_hash']))

    def test_panel_address_without_the_slash_redirects_and_the_qr_code_is_sandboxed(self):
        st, _, r = self.req('GET', '/adm?x=1')
        self.assertEqual((st, r.getheader('Location')), (301, '/adm/?x=1'))
        self.login()
        st, body, r = self.req('GET', '/adm/api/qr?text=hello')
        self.assertEqual(st, 200, body)
        self.assertEqual(r.getheader('Content-Security-Policy'), web._SVG_CSP)

    def test_restore_fills_in_keys_the_backup_does_not_have(self):
        self.login()
        backup = db.export_all()
        backup['settings']['stats_secret'] = ''
        backup['settings']['node_key'] = ''
        st, body, _ = self.req('POST', '/adm/api/restore', backup, headers=PW)
        self.assertEqual(st, 200, body)
        s = db.settings()
        self.assertTrue(s['stats_secret'] and s['node_key'])

    def test_member_password_change_is_rate_limited(self):
        uid = self._member('zed', 'zedpassword1')
        link = '/s/%s/api/password' % db.user(uid)['sub_token']
        for i in range(8):                  # link mode needs no old password, but every change counts
            self.assertEqual(self.req('POST', link, {'new': 'otherpassword%d' % i})[0], 200)
        self.assertEqual(self.req('POST', link, {'new': 'lastpassword1'})[0], 429)
        self.assertTrue(secure.check_password('otherpassword7', db.user(uid)['login_hash']))

    def test_pending_member_login_cannot_reauthorize_an_old_password(self):
        uid = self._member('member-race', 'oldmemberpassword')
        self.assertEqual(self.req('POST', '/mem/api/login',
                                  {'name': 'member-race', 'password': 'oldmemberpassword'})[0], 200)
        entered, resume = threading.Event(), threading.Event()
        result = []
        original_check = secure.check_password

        def slow_check(password, stored):
            # The login is checked by the HTTPS server worker, not the
            # client thread that calls self.req(). Pause its first check.
            if password == 'oldmemberpassword' and not entered.is_set():
                entered.set()
                if not resume.wait(10):
                    raise RuntimeError('member login race timed out')
            return original_check(password, stored)

        def old_login():
            result.append(self.req('POST', '/mem/api/login',
                                   {'name': 'member-race', 'password': 'oldmemberpassword'}))

        worker = threading.Thread(target=old_login, daemon=True)
        with mock.patch.object(secure, 'check_password', side_effect=slow_check):
            worker.start()
            try:
                self.assertTrue(entered.wait(5), 'login never reached password verification')
                status, body, _ = self.req('POST', '/mem/api/password',
                                           {'old': 'oldmemberpassword', 'new': 'newmemberpassword'})
                self.assertEqual(status, 200, body)
            finally:
                resume.set()
                worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 409, result[0][1])
        self.assertEqual(db.member_session(self.cookie.split('=', 1)[1]), uid)
        self.cookie = ''
        self.assertEqual(self.req('POST', '/mem/api/login',
                                  {'name': 'member-race', 'password': 'oldmemberpassword'})[0], 403)
        self.assertEqual(self.req('POST', '/mem/api/login',
                                  {'name': 'member-race', 'password': 'newmemberpassword'})[0], 200)

    def test_member_password_change_ends_a_stolen_copy_of_the_session(self):
        self._member('yan', 'yanpassword1')
        self.assertEqual(self.req('POST', '/mem/api/login', {'name': 'yan', 'password': 'yanpassword1'})[0], 200)
        stolen = self.cookie
        st, body, _ = self.req('POST', '/mem/api/password', {'old': 'yanpassword1', 'new': 'yanpassword2'})
        self.assertEqual(st, 200, body)
        self.assertNotEqual(self.cookie, stolen)
        self.assertEqual(self.req('GET', '/mem/api/me')[0], 200)
        self.cookie = stolen
        self.assertEqual(self.req('GET', '/mem/api/me')[0], 401)

    def test_pending_member_password_change_cannot_overwrite_new_credentials(self):
        uid = self._member('password-race', 'oldmemberpassword')
        self.assertEqual(self.req('POST', '/mem/api/login',
                                  {'name': 'password-race', 'password': 'oldmemberpassword'})[0], 200)
        entered, resume = threading.Event(), threading.Event()
        original_hash = secure.hash_password
        result = []

        def paused_hash(password):
            if password == 'pendingpassword':
                entered.set()
                if not resume.wait(10):
                    raise RuntimeError('member password race timed out')
            return original_hash(password)

        worker = threading.Thread(target=lambda: result.append(self.req(
            'POST', '/mem/api/password', {'old': 'oldmemberpassword', 'new': 'pendingpassword'})), daemon=True)
        with mock.patch.object(secure, 'hash_password', side_effect=paused_hash):
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                st, body, _ = self.req('POST', '/mem/api/password',
                                      {'old': 'oldmemberpassword', 'new': 'newmemberpassword'})
                self.assertEqual(st, 200, body)
                fresh_cookie = self.cookie
            finally:
                resume.set()
                worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0][0], 409, result[0][1])
        self.assertTrue(secure.check_password('newmemberpassword', db.user(uid)['login_hash']))
        self.assertEqual(self.cookie, fresh_cookie)
        self.assertEqual(db.member_session(fresh_cookie.split('=', 1)[1]), uid)

    def test_pending_link_password_change_cannot_outlive_rotation_or_deletion(self):
        for remove in (False, True):
            with self.subTest(remove=remove):
                uid = self._member('link-race-%s' % remove, 'oldmemberpassword')
                link = '/s/%s/api/password' % db.user(uid)['sub_token']
                entered, resume = threading.Event(), threading.Event()
                result = []
                original_hash = secure.hash_password

                def paused_hash(password):
                    entered.set()
                    if not resume.wait(10):
                        raise RuntimeError('link password race timed out')
                    return original_hash(password)

                worker = threading.Thread(target=lambda: result.append(self.req(
                    'POST', link, {'new': 'pendingpassword'})), daemon=True)
                with mock.patch.object(secure, 'hash_password', side_effect=paused_hash):
                    worker.start()
                    try:
                        self.assertTrue(entered.wait(5))
                        (db.delete_user if remove else db.rotate_user)(uid)
                        current = db.user(uid)
                    finally:
                        resume.set()
                        worker.join(5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(result[0][0], 409, result[0][1])
                self.assertEqual(db.user(uid), current)

    def test_revoked_member_session_cannot_finish_credential_changes(self):
        for endpoint in ('password', 'rotate', 'devices/kick-others'):
            with self.subTest(endpoint=endpoint):
                uid = self._member('session-race-' + endpoint, 'oldmemberpassword')
                db.set_settings(client_devices=True)
                self.cookie = 'v2vm=' + db.new_member_session(uid)
                original_body = web.Handler.body_json
                entered, resume = threading.Event(), threading.Event()
                result = []

                def paused_body(handler, *args, **kwargs):
                    value = original_body(handler, *args, **kwargs)
                    entered.set()
                    if not resume.wait(10):
                        raise RuntimeError('session race timed out')
                    return value

                worker = threading.Thread(target=lambda: result.append(self.req(
                    'POST', '/mem/api/' + endpoint,
                    {'old': 'oldmemberpassword', 'new': 'pendingpassword'})), daemon=True)
                with mock.patch.object(web.Handler, 'body_json', paused_body):
                    worker.start()
                    try:
                        self.assertTrue(entered.wait(5))
                        db.end_member_session(None, uid)
                        current = db.user(uid)
                    finally:
                        resume.set()
                        worker.join(5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(result[0][0], 409, result[0][1])
                self.assertEqual(db.user(uid), current)
                self.assertIsNone(db.member_session(self.cookie.split('=', 1)[1]))

    def test_revoked_member_authority_cannot_finish_noncredential_writes(self):
        from vps2vpn import devices, members
        did = '11111111-1111-4111-8111-111111111111'
        for by_link in (False, True):
            for endpoint in ('request', 'invite', 'invite-revoke', 'feedback', 'report', 'device',
                             'devices/' + did + '/revoke', 'devices/' + did + '/unrevoke'):
                with self.subTest(by_link=by_link, endpoint=endpoint):
                    uid = self._member('commit-%d-%d' % (by_link, len(db.users())), 'goodpassword')
                    db.update_user(uid, quota_gb=20)
                    db.set_settings(client_devices=True, client_feedback=True, member_requests=True,
                                    member_enabled=True, member_invites=True)
                    u = db.user(uid)
                    rec = members.create_invite('member', 1, 7, inviter=uid)
                    devices.report(u, {'device_id': did, 'platform': 'windows'}, '198.51.100.1')
                    self.cookie = '' if by_link else 'v2vm=' + db.new_member_session(uid)
                    data = {'add_gb': 2, 'quota_gb': 1, 'id': rec['id'], 'valid_days': 7,
                            'client': {'version': '1.0.0', 'platform': 'windows'}, 'text': 'synthetic report',
                            'line': 'reality', 'host': 'example.com', 'device_id': did, 'platform': 'windows'}
                    entered, resume = threading.Event(), threading.Event()
                    result = []
                    original_body = web.Handler.body_json
                    def paused_body(handler, *args, **kwargs):
                        value = original_body(handler, *args, **kwargs)
                        entered.set()
                        if not resume.wait(10):
                            raise RuntimeError('member commit race timed out')
                        return value
                    url = ('/s/%s/api/' % u['sub_token'] if by_link else '/mem/api/') + endpoint
                    worker = threading.Thread(target=lambda: result.append(self.req('POST', url, data)), daemon=True)
                    with mock.patch.object(web.Handler, 'body_json', paused_body), mock.patch.object(notify, 'send') as sent:
                        worker.start()
                        try:
                            self.assertTrue(entered.wait(5))
                            if by_link:
                                db.rotate_user(uid)
                            else:
                                db.end_member_session(None, uid)
                            before = [db.q('SELECT * FROM ' + table) for table in
                                      ('invites', 'requests', 'feedback', 'devices')]
                            reports = db.settings()['line_reports']
                        finally:
                            resume.set()
                            worker.join(5)
                        self.assertFalse(worker.is_alive())
                        self.assertEqual(result[0][0], 409, result[0][1])
                        self.assertEqual([db.q('SELECT * FROM ' + table) for table in
                                          ('invites', 'requests', 'feedback', 'devices')], before)
                        self.assertEqual(db.settings()['line_reports'], reports)
                        sent.assert_not_called()

    def test_accepted_feedback_survives_deletion_before_its_http_reply(self):
        from vps2vpn import feedback
        uid = self._member('feedback-member', 'goodpassword')
        db.set_settings(client_feedback=True)
        self.cookie = 'v2vm=' + db.new_member_session(uid)
        original = feedback.admin_get
        def removed(fid):
            feedback.admin_act(fid, 'delete', {})
            return original(fid)
        with mock.patch.object(feedback, 'admin_get', side_effect=removed), mock.patch.object(notify, 'send') as send:
            status, body, _ = self.req('POST', '/mem/api/feedback', {
                'client': {'platform': 'windows', 'version': '1.0.0'}, 'text': 'synthetic report'})
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)['ok'])
        self.assertEqual(db.q('SELECT * FROM feedback'), [])
        send.assert_not_called()

    def test_registration_does_not_mint_session_after_notification_restores_database(self):
        from vps2vpn import members
        rec = members.create_invite('admin', 5, 7)
        snapshot = db.export_all()
        def restore(*args, **kwargs):
            db.import_all(snapshot)
            return True
        with mock.patch.object(notify, 'send', side_effect=restore):
            status, body, _ = self.req('POST', '/mem/api/register', {
                'code': rec['code'], 'name': 'new-member', 'password': 'goodpassword'})
        self.assertEqual(status, 200, body)
        self.assertIsNone(db.user_by_name('new-member'))
        self.assertIsNone(db.member_session(self.cookie.split('=', 1)[1]))

    def test_2fa_changes_end_every_other_session(self):
        self.login()
        other = db.new_session()
        stolen = self.cookie
        sec = secure.totp_secret()
        st, body, _ = self.req('POST', '/adm/api/totp', {'secret': sec, 'code': secure.totp(sec)})
        self.assertEqual(st, 200, body)
        self.assertNotEqual(self.cookie, stolen)
        self.assertFalse(db.session_ok(other))
        self.assertFalse(db.session_ok(stolen.split('=', 1)[1]))
        self.assertEqual(self.req('GET', '/adm/api/state')[0], 200)
        other, stolen = db.new_session(), self.cookie
        st, body, _ = self.req('POST', '/adm/api/totp', {'off': True, 'password': 'adminpassword'})
        self.assertEqual(st, 200, body)
        self.assertFalse(db.session_ok(other))
        self.assertFalse(db.session_ok(stolen.split('=', 1)[1]))
        self.assertEqual(self.req('GET', '/adm/api/state')[0], 200)

    def test_session_ended_while_the_body_arrives_cannot_write(self):
        # #289: the session is checked when the headers arrive; a slow body can outlast a sign-out elsewhere.
        self.login()
        before = db.settings()['node_name']
        read = web.Handler._read_body

        def slow_body(handler, limit):
            db.end_all_sessions()          # signed out elsewhere while this body was still arriving
            return read(handler, limit)

        with mock.patch.object(web.Handler, '_read_body', slow_body):
            st, body, _ = self.req('POST', '/adm/api/settings', {'node_name': 'after-logout'})
        self.assertEqual(st, 401, body)
        self.assertEqual(db.settings()['node_name'], before)

    def test_request_errors_do_not_log_link_tokens_or_secret_paths(self):
        db.set_settings(panel_path='Pq7secretpanel', member_path='Mx9secretmember')
        uid = db.add_user('logged', 0)
        token = db.user(uid)['sub_token']
        self._member('mlog', 'mlogpassword')
        jobs.LOG.clear()
        with mock.patch.object(web.Handler, 'member_view', side_effect=RuntimeError('boom')), \
                mock.patch.object(web.Handler, 'api_state', side_effect=RuntimeError('boom')):
            self.assertEqual(self.req('GET', '/s/%s/api/me' % token)[0], 500)
            self.assertEqual(self.req('POST', '/Pq7secretpanel/api/login',
                                      {'username': 'admin', 'password': 'adminpassword'})[0], 200)
            self.assertEqual(self.req('GET', '/Pq7secretpanel/api/state')[0], 500)
            self.cookie = ''
            self.assertEqual(self.req('POST', '/Mx9secretmember/api/login',
                                      {'name': 'mlog', 'password': 'mlogpassword'})[0], 200)
            self.assertEqual(self.req('GET', '/Mx9secretmember/api/me')[0], 500)
        text = '\n'.join(jobs.LOG)
        self.assertEqual(text.count('http error'), 3, text)
        for secret in (token, token[:12], 'Pq7secretpanel', 'Mx9secretmember'):
            self.assertNotIn(secret, text)

    def test_member_page_csp_restricts_base_and_forms(self):
        uid = db.add_user('csp', 0)
        for path in ('/mem/', '/s/%s/' % db.user(uid)['sub_token']):
            st, _, resp = self.req('GET', path, headers={'Accept': 'text/html'})
            self.assertEqual(st, 200)
            csp = resp.getheader('Content-Security-Policy')
            self.assertIn("base-uri 'self'", csp)
            self.assertIn("form-action 'self'", csp)
            self.assertIn("object-src 'none'", csp)


class PasswordAgain(AdminWeb):
    """A backup holds the password hash, the 2FA secret and every key, and a restore replaces the admin's password
    and 2FA: a session cookie alone (stolen, or a browser left signed in) must not do either."""

    def test_backup_needs_the_password(self):
        self.login()
        self.assertEqual(self.req('GET', '/adm/api/backup')[0], 405)          # no plain download link any more
        for body in ({}, {'password': ''}, {'password': 'wrong-password'}, {'password': 'x' * 129}):
            st, data, _ = self.req('POST', '/adm/api/backup', body)
            self.assertEqual(st, 403, body)
            self.assertTrue(json.loads(data)['password_required'])
        st, data, r = self.req('POST', '/adm/api/backup', {'password': 'adminpassword'})
        self.assertEqual(st, 200, data)
        self.assertEqual(json.loads(data)['format'], 'vps2vpn-backup-1')
        self.assertIn('attachment', r.getheader('Content-Disposition'))

    def test_restore_needs_the_password_before_the_backup_is_read(self):
        self.login()
        before = db.export_all()
        changed = json.loads(json.dumps(before))
        changed['settings']['admin_hash'] = secure.hash_password('attacker-password')
        changed['settings']['admin_totp'] = ''
        for headers in ({}, {'X-V2V-Password': 'wrong-password'}, {'X-V2V-Password': '%FF%FE'}):
            st, data, _ = self.req('POST', '/adm/api/restore', changed, headers=headers)
            self.assertEqual(st, 403, (headers, data))
        self.assertEqual(db.export_all(), before)
        # percent-encoded UTF-8, as the panel sends it
        db.set_settings(admin_hash=secure.hash_password('密码-password'))
        st, data, _ = self.req('POST', '/adm/api/restore', before,
                               headers={'X-V2V-Password': urllib.parse.quote('密码-password')})
        self.assertEqual(st, 200, data)

    def test_wrong_passwords_are_rate_limited(self):
        self.login()
        for _ in range(web.FAIL_PER_ADDRESS):
            self.assertEqual(self.req('POST', '/adm/api/backup', {'password': 'wrong-password'})[0], 403)
        self.assertEqual(self.req('POST', '/adm/api/backup', {'password': 'adminpassword'})[0], 429)
        self.assertEqual(self.req('POST', '/adm/api/restore', db.export_all(), headers=PW)[0], 429)

    def test_panel_asks_for_the_password(self):
        with open(os.path.join(os.path.dirname(web.__file__), 'static', 'app.js'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn("href: 'api/backup'", src)
        self.assertIn("api('backup', {password: pw}, {blob: true})", src)
        self.assertIn("'X-V2V-Password': encodeURIComponent(pw)", src)


for _name in [n for n in vars(AdminWeb) if n.startswith('test_')]:
    setattr(PasswordAgain, _name, None)       # AdminWeb's own tests run once, in AdminWeb


if __name__ == '__main__':
    unittest.main()
