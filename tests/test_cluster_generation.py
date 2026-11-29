"""Manual cluster requests cannot commit into a restored or replaced server/account generation."""
import base64
import json
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cluster, db

SID = '11111111'


class ManualClusterGeneration(tu.Base):
    def setUp(self):
        super().setUp()
        self.uid = db.add_user('synthetic-member', 10, servers=SID)
        self.server = {'id': SID, 'name': 'test node', 'url': 'https://example.com/panel', 'key': 'REDACTED',
                       'pin': '', 'enabled': True,
                       'info': cluster.public_info(dict(db.settings(), public_host='example.com')),
                       'idmap': {str(self.uid): 7},
                       'seen': {str(self.uid): [100, 100]}}
        db.set_settings(servers=[self.server])
        self.answer = {'ok': True, 'info': {}, 'idmap': {}, 'traffic': {str(self.uid): [150, 160]}}

    def test_remove_drops_success_and_error_after_restore(self):
        for error in (None, cluster.SyncError('synthetic outage'), cluster.SyncError('revoked', 403)):
            with self.subTest(error=type(error).__name__):
                original = db.export_all()
                def respond(*args, **kwargs):
                    with cluster.restoring():
                        db.import_all(original)
                    if error:
                        raise error
                    return self.answer, ''
                with mock.patch.object(cluster, '_request', side_effect=respond):
                    with self.assertRaises(cluster.StaleOperation):
                        cluster.remove_server(SID, log=lambda _: None)
                self.assertEqual(db.settings()['servers'], original['settings']['servers'])
                self.assertEqual(db.settings()['servers_leaving'], [])
                self.assertEqual(db.user(self.uid)['used_up'], 0)
                self.assertEqual(db.user(self.uid)['servers'], SID)

    def test_remove_drops_replaced_identity(self):
        def replace(*args, **kwargs):
            db.set_settings(servers=[dict(self.server, key='replacement')])
            return self.answer, ''
        with mock.patch.object(cluster, '_request', side_effect=replace):
            with self.assertRaises(cluster.StaleOperation):
                cluster.remove_server(SID)
        self.assertEqual(db.settings()['servers'][0]['key'], 'replacement')
        self.assertEqual(db.user(self.uid)['used_up'], 0)

    def test_settlement_and_removal_roll_back_together(self):
        with mock.patch.object(cluster, '_request', return_value=(self.answer, '')), \
                mock.patch.object(db, 'forget_server', side_effect=RuntimeError('synthetic write failure')):
            with self.assertRaises(RuntimeError):
                cluster.remove_server(SID)
        self.assertEqual(db.user(self.uid)['used_up'], 0)
        self.assertEqual(db.settings()['servers'], [self.server])

    def test_add_drops_success_after_restore_before_publishing(self):
        db.set_settings(servers=[])
        payload = {'u': 'https://example.com/panel', 'k': 'REDACTED', 'p': ''}
        code = 'v2v1.' + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        def restore(*args, **kwargs):
            with cluster.restoring():
                db.set_settings(node_name='restored panel')
            return self.answer, ''
        with mock.patch.object(cluster, '_request', side_effect=restore), \
                mock.patch.object(cluster, '_check_server_host'):
            with self.assertRaises(cluster.StaleOperation):
                cluster.add_server(code)
        self.assertEqual(db.settings()['servers'], [])
        self.assertEqual(db.user(self.uid)['used_up'], 0)
