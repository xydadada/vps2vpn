"""#351: an account's device limit counts its devices on every server, not only on the main one.
python -m unittest tests.test_cluster_devices -v
"""
import time
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import cluster, cores, db, jobs, web

GUEST = {'id': 9, 'name': 'guest', 'uuid': '11111111-2222-4333-8444-555555555555',
         'hy2_pass': 'secretsecretsecret1', 'enabled': True}
INFO = {'public_host': '203.0.113.7', 'hy2_enabled': False, 'reality_enabled': False}


def _quiet(_):
    pass


class JoinedServerReports(tu.Base):
    def test_the_sync_answer_lists_who_is_online_here_by_main_server_id(self):
        sync = lambda: cluster.handle_sync(db.settings(), {'master': 'main', 'master_id': 'm1', 'users': [GUEST]})
        with mock.patch.object(web, 'apply_async', lambda *a, **k: None):
            sync()
            here = next(u for u in db.users() if u['remote_id'] == 9)
            local = db.add_user('local-only')
            online = {here['id']: {'ips': ['198.51.100.4', '2001:db8::5'], 'hy2': 1, 'devices': 2},
                      local: {'ips': ['198.51.100.9'], 'hy2': 0, 'devices': 1}}
            with mock.patch.object(cores, 'online_detail', lambda s, max_age=4: online):
                ans = sync()
        # the main server's own id (9), never the local id; its own local accounts are none of its business
        self.assertEqual(ans['online'], {'9': {'ips': ['198.51.100.4', '2001:db8::5'], 'hy2': 1}})
        with mock.patch.object(web, 'apply_async', lambda *a, **k: None), \
                mock.patch.object(cores, 'online_detail', lambda s, max_age=4: None):
            self.assertEqual(sync()['online'], {})          # cores unreachable: nobody, not an error


class MainServerCounts(tu.Base):
    def setUp(self):
        super().setUp()
        cluster._online.clear()
        self.addCleanup(cluster._online.clear)
        # over the limit pauses on the second check in a row (#377): no reading left over from another test
        jobs._devices_over.clear()
        self.addCleanup(jobs._devices_over.clear)
        self.uid = db.add_user('traveller', 0)
        db.update_user(self.uid, max_ips=2)
        servers = []
        for sid in ('11111111', '22222222'):
            servers.append({'id': sid, 'name': 'S' + sid[0], 'url': 'https://%s.example/panel' % sid, 'key': 'k',
                            'pin': '', 'enabled': True, 'idmap': {}, 'seen': {}})
        db.set_settings(servers=servers, setup_done=True, ip_limit_pause=True)
        self.servers = servers

    def answer(self, server, online, uids=None):
        idmap = {str(u): 100 + u for u in (uids or [self.uid])}
        with db.transaction():
            cluster._apply_sync_answer(server, {'ok': True, 'info': INFO, 'idmap': idmap, 'traffic': {},
                                                'online': online}, '', log=_quiet,
                                       sent=[int(k) for k in idmap])

    def test_reports_are_merged_and_cleaned(self):
        a, b = self.servers
        u = str(self.uid)
        self.answer(a, {u: {'ips': ['198.51.100.4', 'not-an-ip', 7], 'hy2': 2},
                        '424242': {'ips': ['198.51.100.5']},           # an account it was never given
                        '01': {'ips': ['198.51.100.6']}, 'x': 'y'})
        self.answer(b, {u: {'ips': ['198.51.100.4', '203.0.113.8'], 'hy2': True}})
        got = cluster.online_elsewhere()
        self.assertEqual(list(got), [self.uid])
        self.assertEqual(got[self.uid]['ips'], {'198.51.100.4', '203.0.113.8'})   # one address counts once
        self.assertEqual(got[self.uid]['hy2'], 2)                                  # largest, not the sum
        # an old answer no longer counts; neither does a server that was removed
        cluster._online[a['id']] = (time.monotonic() - cluster.ONLINE_MAX_AGE - 1, cluster._online[a['id']][1])
        self.assertEqual(cluster.online_elsewhere()[self.uid]['ips'], {'198.51.100.4', '203.0.113.8'})
        db.set_settings(servers=[a])
        self.assertEqual(cluster.online_elsewhere(), {})

    def test_an_answer_without_a_report_counts_nobody(self):
        self.answer(self.servers[0], None)
        self.assertEqual(cluster.online_elsewhere(), {})

    def test_devices_on_joined_servers_reach_the_limit(self):
        # one device here, two more on joined servers: three, limit two -> paused everywhere
        self.answer(self.servers[0], {str(self.uid): {'ips': ['203.0.113.8'], 'hy2': 0}})
        self.answer(self.servers[1], {str(self.uid): {'ips': ['203.0.113.9'], 'hy2': 0}})
        local = {self.uid: {'ips': ['198.51.100.4'], 'hy2': 0, 'devices': 1}}
        with mock.patch.object(jobs.notify, 'send'):
            self.assertFalse(jobs.device_limits(db.settings(), online=local))     # one reading is not enough
            self.assertTrue(jobs.device_limits(db.settings(), online=local))
        self.assertFalse(db.user(self.uid)['enabled'])

    def test_the_same_phone_on_two_servers_is_one_device(self):
        self.answer(self.servers[0], {str(self.uid): {'ips': ['198.51.100.4'], 'hy2': 0}})
        self.answer(self.servers[1], {str(self.uid): {'ips': ['2001:db8::1', '2001:db8::2'], 'hy2': 1}})
        local = {self.uid: {'ips': ['198.51.100.4'], 'hy2': 1, 'devices': 1}}
        with mock.patch.object(jobs.notify, 'send'):
            self.assertFalse(jobs.device_limits(db.settings(), online=local))
        self.assertTrue(db.user(self.uid)['enabled'])

    def test_an_account_only_on_joined_servers_has_a_limit_too(self):
        self.answer(self.servers[0], {str(self.uid): {'ips': ['203.0.113.8', '203.0.113.9', '198.51.100.1'],
                                                      'hy2': 0}})
        with mock.patch.object(jobs.notify, 'send'):
            self.assertFalse(jobs.device_limits(db.settings(), online={}))
            self.assertTrue(jobs.device_limits(db.settings(), online={}))
        self.assertFalse(db.user(self.uid)['enabled'])
