"""#194: a leaving account's last count survives a lost sync answer:  python -m unittest tests.test_settlements -v"""
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import cluster, cores, db, web

GB = 1 << 30
SID = '44444444'
INFO = {'public_host': '203.0.113.7', 'hy2_enabled': False, 'reality_enabled': False}
GUEST = {'id': 9, 'name': 'guest', 'uuid': '11111111-2222-4333-8444-555555555555',
         'hy2_pass': 'secretsecretsecret1', 'enabled': True}


def _quiet(_):
    pass


class NodeKeepsTheLastCount(tu.Base):
    def _sync(self, users, counted=None, **extra):
        with mock.patch.object(web, 'apply_async', lambda *a, **k: None), \
                mock.patch.object(cores, 'collect_traffic', return_value=counted or {}):
            return cluster.handle_sync(db.settings(), dict({'master': 'main', 'master_id': 'm1', 'users': users},
                                                           **extra))

    def setUp(self):
        super().setUp()
        self._sync([GUEST])
        guest = next(u for u in db.users() if u['remote_id'] == 9)
        db.update_user(guest['id'], used_up=GB, used_down=3 * GB)

    def test_the_last_count_is_sent_until_the_main_server_confirms_it(self):
        first = self._sync([])
        self.assertEqual(first['traffic'].get('9'), [GB, 3 * GB])         # older main servers still get it once
        [item] = first['settlements']
        self.assertEqual((item['rid'], item['up'], item['down']), ('9', GB, 3 * GB))
        # the answer was lost: the account is gone here, but the next answer still carries its last count
        again = self._sync([])
        self.assertNotIn('9', again['traffic'])
        self.assertEqual(again['settlements'], [item])
        done = self._sync([], settled_ack=[item['id']])
        self.assertEqual(done['settlements'], [])
        self.assertEqual(db.settings()['node_settlements'], [])

    def test_what_the_cores_counted_since_the_last_collection_is_in_the_last_count(self):
        """#316: 1 GB more was used since the last collection; the account leaves before the next one."""
        guest = next(u for u in db.users() if u['remote_id'] == 9)
        first = self._sync([], counted={guest['id']: (0, GB)})
        self.assertEqual(first['settlements'][0]['down'], 4 * GB)
        self.assertEqual(first['traffic']['9'], [GB, 4 * GB])

    def test_no_collection_while_nobody_leaves(self):
        with mock.patch.object(cores, 'counted_up') as counted:
            self._sync([GUEST])
        counted.assert_not_called()

    def test_a_collection_waits_until_the_account_is_gone(self):
        """#316: the collection lock is held across the deletion, so a sample in between cannot read counts
        of an account whose last count is already taken (and then drop them as belonging to nobody)."""
        held = []
        real = cluster.db.delete_user

        def delete(uid):
            held.append(cores._unsaved_lock.locked())
            return real(uid)
        with mock.patch.object(cluster.db, 'delete_user', delete):
            self._sync([])
        self.assertEqual(held, [True])
        self.assertFalse(cores._unsaved_lock.locked())

    def test_a_release_keeps_it_for_the_same_main_server_only(self):
        first = self._sync([], release=True)
        self.assertEqual(len(first['settlements']), 1)
        self.assertEqual(len(self._sync([], release=True)['settlements']), 1)     # the retried release
        with mock.patch.object(web, 'apply_async', lambda *a, **k: None):
            other = cluster.handle_sync(db.settings(), {'master': 'x', 'master_id': 'm2', 'users': []})
        self.assertEqual(other['settlements'], [])                       # another main server never sees it

    def test_a_restored_backup_keeps_the_unconfirmed_count(self):
        """#304: the backup holds the last count of an account that is gone; restoring it must not drop it."""
        first = self._sync([])
        backup = db.export_all()
        db.set_settings(node_settlements=[])
        db.import_all(backup)
        self.assertEqual(self._sync([])['settlements'], first['settlements'])
        backup['settings']['node_settlements'] = [{'id': 'x'}, 'junk', {'id': 'f' * 32, 'master_id': 'm1', 'rid': 0,
                                                                         'up': 1, 'down': 1, 'at': 1}]
        db.import_all(backup)
        self.assertEqual(db.settings()['node_settlements'], [])

    def test_a_full_list_keeps_the_account_switched_off_instead_of_dropping_a_count(self):
        """#302: SETTLE_MAX counts not confirmed yet. The account that leaves now is not deleted (its count would
        have nowhere to go): it is switched off, still reported, and leaves once there is room."""
        full = [{'id': '%032x' % i, 'master_id': 'm1', 'rid': 100 + i, 'up': 1, 'down': 1, 'at': 2 ** 40}
                for i in range(3)]
        db.set_settings(node_settlements=full)
        with mock.patch.object(cluster, 'SETTLE_MAX', 3):
            held = self._sync([], release=True)
            guest = next(u for u in db.users() if u['remote_id'] == 9)
            self.assertFalse(guest['enabled'])
            self.assertEqual(held['idmap'], {'9': guest['id']})
            self.assertEqual(held['traffic']['9'], [GB, 3 * GB])
            self.assertEqual([x['id'] for x in held['settlements']], [x['id'] for x in full])
            self.assertEqual(db.settings()['node_master_id'], 'm1')          # not free while one is left
            done = self._sync([], release=True, settled_ack=[full[0]['id']])
        self.assertEqual(done['idmap'], {})
        self.assertEqual(done['settlements'][-1]['rid'], '9')
        self.assertEqual(len(done['settlements']), 3)
        self.assertEqual(db.settings()['node_master_id'], '')

    def test_bad_acks_are_ignored_and_the_list_is_bounded(self):
        first = self._sync([], settled_ack=['nope', 7, None, 'A' * 32])
        self.assertEqual(len(first['settlements']), 1)
        old = [{'id': '%032x' % i, 'master_id': 'm1', 'rid': 100 + i, 'up': 1, 'down': 1, 'at': 0}
               for i in range(3)]
        db.set_settings(node_settlements=old + db.settings()['node_settlements'])
        self.assertEqual(len(self._sync([])['settlements']), 1)          # older than SETTLE_DAYS: dropped


class MainBillsItOnce(tu.Base):
    def setUp(self):
        super().setUp()
        self.uid = db.add_user('traveller', 50)
        self.server = {'id': SID, 'name': 'Osaka', 'url': 'https://osaka.example/panel', 'key': 'k', 'pin': '',
                       'enabled': True, 'idmap': {str(self.uid): 7}, 'seen': {str(self.uid): [0, 1 * GB]}}

    def _answer(self, server, ans):
        with db.transaction():
            cluster._apply_sync_answer(server, dict({'ok': True, 'info': INFO, 'idmap': {}, 'traffic': {}}, **ans),
                                       'ab' * 32, log=_quiet)

    def _used(self):
        u = db.user(self.uid)
        return u['used_up'] + u['used_down']

    def test_a_replayed_settlement_is_billed_once_and_then_confirmed(self):
        item = {'id': 'a' * 32, 'rid': str(self.uid), 'up': 0, 'down': 3 * GB}
        self._answer(self.server, {'traffic': {str(self.uid): [0, 3 * GB]}, 'settlements': [item]})
        self.assertEqual(self._used(), 2 * GB)                           # 3 GB there, 1 GB already billed
        self.assertEqual(self.server['settled'], ['a' * 32])             # sent back as settled_ack next time
        self._answer(self.server, {'settlements': [item]})               # the node did not get our ack yet
        self.assertEqual(self._used(), 2 * GB)
        self._answer(self.server, {'settlements': []})                   # it did: nothing left to remember
        self.assertEqual(self.server['settled'], [])

    def test_the_answer_that_carried_it_was_lost(self):
        """The node deleted the account and answered; that answer never arrived. The retry has no traffic entry
        for it any more, only the settlement, billed against the baseline we still hold."""
        item = {'id': 'b' * 32, 'rid': str(self.uid), 'up': 0, 'down': 3 * GB}
        self._answer(self.server, {'settlements': [item]})
        self.assertEqual(self._used(), 2 * GB)
        self.assertNotIn(str(self.uid), self.server['seen'])

    def test_an_account_added_again_there_counts_from_zero(self):
        item = {'id': 'c' * 32, 'rid': str(self.uid), 'up': 0, 'down': 3 * GB}
        self._answer(self.server, {'idmap': {str(self.uid): 8}, 'traffic': {str(self.uid): [0, GB // 2]},
                                   'settlements': [item]})
        self.assertEqual(self._used(), 2 * GB + GB // 2)                 # the old one's last 2 GB, the new 0.5 GB

    def test_an_older_node_with_a_new_local_account_is_not_billed_as_a_difference(self):
        """No settlements (an older node), and the account was re-created there (a new local id): its counter
        starts again, so 160 after 100 is 160 new, not 60."""
        self.server['seen'] = {str(self.uid): [0, 100]}
        self._answer(self.server, {'idmap': {str(self.uid): 8}, 'traffic': {str(self.uid): [0, 160]}})
        self.assertEqual(self._used(), 160)

    def test_the_ack_goes_out_with_the_next_sync(self):
        self.server['settled'] = ['d' * 32]
        db.set_settings(servers=[self.server])
        answer = {'ok': True, 'info': {}, 'idmap': {}, 'traffic': {}, 'settlements': []}
        with mock.patch.object(cluster, '_request', return_value=(answer, 'ab' * 32)) as send:
            cluster.sync_all(log=_quiet)
        self.assertEqual(send.call_args[0][1]['settled_ack'], ['d' * 32])
        self.assertEqual(db.settings()['servers'][0]['settled'], [])

    def test_an_old_settlement_sent_again_after_a_node_restore_is_not_billed_twice(self):
        """#304: billed and acked, the node dropped it; then the node was restored from a backup made before
        that and sends it again. Our ack list no longer has it, the billed record does."""
        item = {'id': '9' * 32, 'rid': str(self.uid), 'up': 0, 'down': 3 * GB}
        self._answer(self.server, {'settlements': [item]})
        self._answer(self.server, {'settlements': []})
        self.assertEqual(self.server['settled'], [])
        self.server['seen'] = {str(self.uid): [0, 0]}                    # whatever baseline there is now
        self._answer(self.server, {'settlements': [item]})
        self.assertEqual(self._used(), 2 * GB)
        self.assertEqual(self.server['settled'], ['9' * 32])             # acked again so the node drops it
        self.server['billed'] = {'9' * 32: 1, 'bad': 5}                   # past BILLED_DAYS: forgotten
        self.assertEqual(cluster._billed_record(self.server), {})

    def test_a_release_that_left_accounts_there_is_repeated(self):
        """#302: the node kept an account (its list was full). The server waits in servers_leaving and is told
        again, with our ack, until the node holds none."""
        db.set_settings(servers=[self.server])
        item = {'id': '8' * 32, 'rid': '999', 'up': 0, 'down': 5}
        kept = {'ok': True, 'info': INFO, 'idmap': {str(self.uid): 7}, 'traffic': {str(self.uid): [0, 2 * GB]},
                'settlements': [item]}
        with mock.patch.object(cluster, '_request', return_value=(kept, 'ab' * 32)):
            self.assertFalse(cluster.remove_server(SID, log=_quiet))
        self.assertEqual(self._used(), GB)
        [waiting] = db.settings()['servers_leaving']
        self.assertEqual(waiting['settled'], ['8' * 32])
        self.assertEqual(db.settings()['servers'], [])
        last = {'id': '7' * 32, 'rid': str(self.uid), 'up': 0, 'down': 3 * GB}
        gone = {'ok': True, 'info': INFO, 'idmap': {}, 'traffic': {str(self.uid): [0, 3 * GB]}, 'settlements': [last]}
        with mock.patch.object(cluster, '_request', return_value=(gone, 'ab' * 32)) as send:
            cluster._release_leaving(log=_quiet)
        self.assertEqual(send.call_args[0][1]['settled_ack'], ['8' * 32])
        self.assertEqual(self._used(), 2 * GB)
        self.assertEqual(db.settings()['servers_leaving'], [])

    def test_a_node_cannot_bill_an_account_it_was_not_given(self):
        """#277: B may use only this server; a node that reports it anyway never gets a baseline for it."""
        other = db.add_user('homebody', 50, servers=db.MAIN_SERVER)
        db.set_settings(servers=[self.server])
        for down in (GB, 5 * GB):
            ans = {'ok': True, 'info': INFO, 'idmap': {str(self.uid): 7, str(other): 8},
                   'traffic': {str(self.uid): [0, 2 * GB], str(other): [0, down]}}
            with mock.patch.object(cluster, '_request', return_value=(ans, 'ab' * 32)) as send:
                cluster.sync_all(log=_quiet)
            self.assertEqual([u['id'] for u in send.call_args[0][1]['users']], [self.uid])
        saved = db.settings()['servers'][0]
        self.assertNotIn(str(other), saved['seen'])
        self.assertNotIn(str(other), saved['idmap'])
        u = db.user(other)
        self.assertEqual(u['used_up'] + u['used_down'], 0)
        self.assertEqual(self._used(), GB)                               # the one it was given is billed

    def test_a_bill_that_rolls_back_is_not_confirmed(self):
        """#281: the write fails (a counter overflow); the error path saves the server, and must not save an ack
        for the settlement that was never billed."""
        db.set_settings(servers=[self.server])
        item = {'id': 'e' * 32, 'rid': str(self.uid), 'up': 0, 'down': 3 * GB}
        answer = {'ok': True, 'info': {}, 'idmap': {}, 'traffic': {}, 'settlements': [item]}
        with mock.patch.object(cluster, '_request', return_value=(answer, 'ab' * 32)), \
                mock.patch.object(db, 'add_traffic_many', side_effect=OverflowError('too much')):
            cluster.sync_all(log=_quiet)
        saved = db.settings()['servers'][0]
        self.assertEqual(saved.get('settled') or [], [])
        self.assertIn('too much', saved['error'])
        self.assertEqual(self._used(), 0)
        with mock.patch.object(cluster, '_request', return_value=(answer, 'ab' * 32)):
            cluster.sync_all(log=_quiet)                                 # the next round bills it
        self.assertEqual(self._used(), 2 * GB)

    def test_pausing_a_server_syncs_it_now(self):
        """#287: a pause switches its accounts off there, which only a sync does: wake the loop."""
        db.set_settings(servers=[self.server])
        cluster._wake.clear()
        cluster.update_server(SID, name='Osaka')
        self.assertFalse(cluster._wake.is_set())
        cluster.update_server(SID, enabled=False)
        self.assertTrue(cluster._wake.is_set())
        cluster._wake.clear()
        cluster.update_server(SID, enabled=True)
        self.assertTrue(cluster._wake.is_set())
        cluster._wake.clear()

    def test_a_new_rate_does_not_reach_back_to_bytes_used_before_it(self):
        """#285: 1 GB used at x1 before the rate became x100 and before the next answer: billed at x1."""
        db.set_settings(servers=[self.server])
        cluster.update_server(SID, rate=100)
        self.assertEqual(cluster.view(db.settings())[0]['rate'], 100.0)    # the panel shows the new one
        for down in (2 * GB, 2 * GB + 10):
            ans = {'ok': True, 'info': INFO, 'idmap': {str(self.uid): 7}, 'traffic': {str(self.uid): [0, down]}}
            with mock.patch.object(cluster, '_request', return_value=(ans, 'ab' * 32)):
                cluster.sync_all(log=_quiet)
        self.assertEqual(self._used(), GB + 1000)
        saved = db.settings()['servers'][0]
        self.assertEqual((saved['rate'], 'rate_next' in saved), (100.0, False))

    def test_a_server_added_again_while_waiting_to_leave_keeps_its_baselines(self):
        """#290: removed while unreachable, then added again with the same address: what its accounts used
        meanwhile is billed from the old baselines, and the waiting entry goes."""
        waiting = dict(self.server, removed_at=1, error='down')
        db.set_settings(servers_leaving=[waiting])
        join = {'url': self.server['url'], 'key': 'k', 'pin': '', 'name': 'Osaka'}
        ans = {'ok': True, 'info': INFO, 'idmap': {str(self.uid): 7}, 'traffic': {str(self.uid): [0, 3 * GB]}}
        with mock.patch.object(cluster, 'parse_join_code', return_value=join), \
                mock.patch.object(cluster, '_request', return_value=(ans, 'ab' * 32)):
            cluster.add_server('code')
        self.assertEqual(self._used(), 2 * GB)
        self.assertEqual(db.settings()['servers_leaving'], [])
        self.assertEqual(db.settings()['servers'][0]['seen'], {str(self.uid): [0, 3 * GB]})

    def test_malformed_settlements_are_refused(self):
        for bad in ('x', [{'id': 'z' * 32, 'rid': '1', 'up': 0, 'down': 0}],
                    [{'id': 'a' * 32, 'rid': '01', 'up': 0, 'down': 0}],
                    [{'id': 'a' * 32, 'rid': '1', 'up': -1, 'down': 0}],
                    [{'id': 'a' * 32, 'rid': '1', 'up': True, 'down': 0}]):
            with self.subTest(bad=bad), self.assertRaises(cluster.SyncError):
                cluster._validate_sync_answer({'ok': True, 'info': {}, 'idmap': {}, 'traffic': {},
                                               'settlements': bad})
