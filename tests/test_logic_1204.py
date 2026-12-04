"""2026-12-04 logic review: python -m unittest tests.test_logic_1204 -v"""
import os
import time
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import certs, cluster, db, jobs, monitor, paths

GB = 1 << 30
SID = '55555555'
INFO = {'public_host': '203.0.113.7', 'hy2_enabled': False, 'reality_enabled': False}


def _quiet(_):
    pass


class MovedServer(tu.Base):
    """A joined server whose IP changed: its new join code updates it in place."""

    def setUp(self):
        super().setUp()
        self.uid = db.add_user('traveller', 50)
        self.server = {'id': SID, 'name': 'Osaka', 'url': 'https://203.0.113.7:8443/p', 'key': 'nodekey',
                       'pin': 'aa' * 32, 'enabled': True, 'info': INFO, 'idmap': {str(self.uid): 7},
                       'seen': {str(self.uid): [0, 1 * GB]}, 'fail_count': 9, 'error': 'down'}
        db.set_settings(servers=[self.server])

    def test_new_address_same_key_updates_in_place_and_bills_from_old_baseline(self):
        join = {'url': 'https://198.51.100.9:8443/p', 'key': 'nodekey', 'pin': 'bb' * 32, 'name': 'Osaka'}
        ans = {'ok': True, 'info': dict(INFO, public_host='198.51.100.9'), 'idmap': {str(self.uid): 7},
               'traffic': {str(self.uid): [0, 3 * GB]}}
        with mock.patch.object(cluster, 'parse_join_code', return_value=join), \
                mock.patch.object(cluster, '_check_server_host'), \
                mock.patch.object(cluster, '_request', return_value=(ans, 'bb' * 32)):
            cluster.add_server('code')
        [srv] = db.settings()['servers']
        self.assertEqual((srv['id'], srv['url'], srv['pin'], srv['fail_count']), (SID, join['url'], 'bb' * 32, 0))
        u = db.user(self.uid)
        self.assertEqual(u['used_up'] + u['used_down'], 2 * GB)      # 3 GB seen now, 1 GB already billed

    def test_same_address_is_still_already_added(self):
        join = {'url': self.server['url'], 'key': 'nodekey', 'pin': '', 'name': 'Osaka'}
        with mock.patch.object(cluster, 'parse_join_code', return_value=join), \
                mock.patch.object(cluster, '_check_server_host'), self.assertRaises(ValueError):
            cluster.add_server('code')

    def test_unreachable_new_address_changes_nothing(self):
        join = {'url': 'https://198.51.100.9:8443/p', 'key': 'nodekey', 'pin': '', 'name': 'Osaka'}
        with mock.patch.object(cluster, 'parse_join_code', return_value=join), \
                mock.patch.object(cluster, '_check_server_host'), \
                mock.patch.object(cluster, '_request', side_effect=cluster.SyncError('timeout')), \
                self.assertRaises(ValueError):
            cluster.add_server('code')
        self.assertEqual(db.settings()['servers'][0]['url'], self.server['url'])


class SyncAlerts(tu.Base):
    def test_unreachable_alert_is_offered_again_after_the_fifth_failure(self):
        srv = {'id': SID, 'name': 'Osaka', 'fail_count': 4}
        self.assertIsNotNone(cluster._record_sync_error(srv, 'x'))
        self.assertIsNotNone(cluster._record_sync_error(srv, 'x'))     # 6th: a lost 5th send is retried
        self.assertIsNone(cluster._record_sync_error({'id': SID, 'name': 'O', 'fail_count': 0}, 'x'))


class SelfSignedFallbackPin(tu.Base):
    def test_public_info_reports_the_fallback_certificate(self):
        certs.ensure_self_signed(db.settings()['public_host'] or '192.0.2.1')
        info = cluster.public_info(db.settings())
        self.assertEqual(info['self_pin'], certs.fingerprint(paths.SELF_CRT))


class CertAlert(tu.Base):
    def _renew(self, trusted, acme_file, valid_for_warn):
        sent = []
        sched = jobs.Scheduler.__new__(jobs.Scheduler)
        with mock.patch.object(certs, 'renew_if_needed', return_value='port 80 closed'), \
                mock.patch.object(certs, 'trusted', return_value=trusted), \
                mock.patch.object(certs, 'acme_valid', return_value=valid_for_warn), \
                mock.patch.object(jobs.os.path, 'exists', side_effect=lambda p: acme_file if p == paths.ACME_CRT
                                  else os.path.lexists(p)), \
                mock.patch.object(jobs.notify, 'send', side_effect=lambda *a, **k: sent.append(a)), \
                mock.patch.object(jobs.cores, 'apply'):
            sched.renew_cert(dict(db.settings(), domain='vpn.example.org'))
        return sent

    def test_lapsed_certificate_still_alerts(self):
        self.assertTrue(self._renew(trusted=False, acme_file=True, valid_for_warn=False))

    def test_expiring_soon_alerts_and_never_issued_stays_quiet(self):
        self.assertTrue(self._renew(trusted=True, acme_file=True, valid_for_warn=False))
        self.assertFalse(self._renew(trusted=True, acme_file=True, valid_for_warn=True))
        self.assertFalse(self._renew(trusted=False, acme_file=False, valid_for_warn=False))


class MonitorUnmeasured(tu.Base):
    def test_busy_probes_are_not_outages(self):
        now = time.time()
        hist = [{'at': now - 60, 'sites': {}}, {'at': now - 30, 'sites': {}}]
        tid = monitor.TARGETS[0][0]
        hist[0]['sites'][tid + '/4'] = {'ok': True, 'total': 100}
        hist[1]['sites'][tid + '/4'] = {'ok': False, 'total': 0, 'error': 'Busy: previous probe still running'}
        with mock.patch.object(monitor, 'history', return_value=hist):
            row = monitor.summary(now)['sites'][0]['v4']
        self.assertEqual((row['uptime'], row['spark']), (1.0, [100]))


class Hy2RotationKicks(tu.Base):
    def test_new_password_gives_a_new_stats_id_and_old_one_is_a_stray(self):
        from vps2vpn import cores, hy2auth
        uid = db.add_user('leaky')
        before = cores.hy2_stat_id(db.user(uid))
        db.rotate_user(uid)
        after = cores.hy2_stat_id(db.user(uid))
        self.assertNotEqual(before, after)
        self.assertEqual((cores._stat_uid(before), cores._stat_uid(after)), (uid, uid))
        self.assertIsNone(cores._stat_uid('u%d.zz' % uid))
        online = {before: 1, after: 1, 'u%d' % uid: 1, 'u999': 1}
        with mock.patch.object(hy2auth, 'accounts', return_value={'x': after}), \
                mock.patch.object(cores.urllib.request, 'urlopen') as op:
            op.return_value.__enter__.return_value.read.return_value = __import__('json').dumps(online).encode()
            kicked = cores.hy2_kick_strays(db.settings())
        # the old password's id is kicked, and a bare pre-upgrade id (its password unknown) too
        self.assertEqual(kicked, sorted([before, 'u%d' % uid, 'u999']))


class AdminRotate(tu.Base):
    def test_admin_new_link_ends_a_password_set_through_the_old_link(self):
        uid = db.add_user('victim')
        db.update_user(uid, login_hash='x', login_by_link=1)
        self.assertTrue(db.rotate_user(uid, by_link=True))
        self.assertEqual(db.user(uid)['login_hash'], '')
        src = open(os.path.join(os.path.dirname(db.__file__), 'web.py'), encoding='utf-8').read()
        self.assertNotIn('db.rotate_user(uid)\n', src)        # both admin paths pass by_link=True


class InvitesSwitchedOff(tu.Base):
    def test_member_code_is_void_while_member_invites_are_off(self):
        from vps2vpn import members
        inviter = db.add_user('host', 100)
        inv = {'kind': 'member', 'inviter': inviter, 'status': 'unused', 'valid_until': time.time() + 3600,
               'uses': 0, 'max_uses': 1, 'quota_gb': 10}
        with mock.patch.object(members, '_live', return_value=True), \
                mock.patch.object(members, '_room', return_value=50.0):
            self.assertFalse(members.void_code(inv))
            db.set_settings(member_invites=False)
            self.assertTrue(members.void_code(inv))


class TrafficDayZone(tu.Base):
    def test_local_day_uses_the_panel_time_zone(self):
        from vps2vpn import clock
        db.set_settings(time_zone='UTC+8')
        clock.forget()
        self.addCleanup(clock.forget)
        ts = 1767225600 - 3600            # 2025-12-31 23:00 UTC = 2026-01-01 07:00 in UTC+8
        self.assertEqual(db.local_day(ts), '2026-01-01')


class RestoreOntoNewServer(tu.Base):
    def test_ipv6_counter_and_port_clash(self):
        db.set_settings(public_ipv6='2001:db8::new', panel_port=8443,
                        server_month={'period': '2026-12-01', 'rx': 5, 'tx': 6, 'last_boot': 'here'})
        data = db.export_all()
        data['settings'].update(public_ipv6='2001:db8::old', reality_port=8443, panel_port=9999,
                                server_month={'period': '2026-12-01', 'rx': 1 << 40, 'tx': 0, 'last_boot': 'old'})
        db.import_all(data)
        s = db.settings()
        self.assertEqual(s['public_ipv6'], '2001:db8::new')
        self.assertEqual(s['server_month']['last_boot'], 'here')
        self.assertEqual(s['panel_port'], 8443)
        self.assertNotEqual(s['reality_port'], 8443)


class ServerResetDayChange(tu.Base):
    def test_new_reset_day_keeps_the_period_counts(self):
        from vps2vpn import web
        rec = {'period': '2026-03-01', 'rx': 500, 'tx': 1}
        db.set_settings(server_reset_day=1, server_month=rec)
        with mock.patch.object(web.time, 'time', return_value=1773100800):   # 2026-03-10 UTC
            web.relabel_server_month(db.settings(), {'server_reset_day': 5})
        got = db.settings()['server_month']
        self.assertEqual((got['rx'], got['tx']), (500, 1))
        self.assertEqual(got['period'], jobs.period_of(1773100800, 5))


class TuicRemainder(tu.Base):
    def test_old_remainder_is_not_dumped_on_the_next_busy_account(self):
        from vps2vpn import cores
        m = cores.TuicMeter()
        clock_now = [1000.0]
        with mock.patch.object(cores.time, 'monotonic', lambda: clock_now[0]):
            m.sample({}, data={'uploadTotal': 0, 'downloadTotal': 0, 'connections': []}, users={1, 2})
            # 10 GB through short connections nobody could be credited with, for longer than the limit
            for i in range(1, 12):
                clock_now[0] += 60
                m.sample({}, data={'uploadTotal': i * GB, 'downloadTotal': i * GB, 'connections': []}, users={1, 2})
            clock_now[0] += 2
            conn = {'id': 'c', 'chains': ['u2'], 'upload': 1000, 'download': 1000}
            m.sample({}, data={'uploadTotal': 11 * GB + 1000, 'downloadTotal': 11 * GB + 1000,
                               'connections': [conn]}, users={1, 2})
        up, down = m.acc.get(2, (0, 0))
        self.assertLess(up, 6 * GB)            # at most the last few minutes, not the 11 GB backlog


class DeviceCountIpv6Lines(tu.Base):
    def test_one_phone_on_both_hysteria_lines_is_one_device(self):
        from vps2vpn import cores
        s = dict(db.settings(), ipv6_nodes=True, public_ipv6='2001:db8::1', public_host='192.0.2.1',
                 reality_enabled=False, hy2_enabled=True, tuic_enabled=False)
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b'{"u7.0123abcd": 2}'
        with mock.patch.object(cores.urllib.request, 'urlopen', return_value=resp):
            out, _ = cores._online_probe(s)
        self.assertEqual(out[7]['devices'], 1)
        with mock.patch.object(cores.urllib.request, 'urlopen', return_value=resp):
            out, _ = cores._online_probe(dict(s, ipv6_nodes=False))
        self.assertEqual(out[7]['devices'], 2)
