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
