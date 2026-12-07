"""The cloud provider's firewall by API (#463): python -m unittest tests.test_cloud_firewall -v"""
import datetime
import json
import os
from unittest import mock

from tests import test_admin as ta
from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import cloudfw, db, system

quiet = lambda *_: None
KEY = ('AKIDEXAMPLE1234567', 'wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY')


class SigV4(tu.Base):
    def test_aws_example(self):
        # AWS's published Signature Version 4 test vector "get-vanilla"
        h = cloudfw.sigv4_headers('GET', 'example.amazonaws.com', '/', '', {}, b'', 'AKIDEXAMPLE',
                                  'wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY', 'us-east-1', 'service',
                                  now=datetime.datetime(2015, 8, 30, 12, 36, tzinfo=datetime.timezone.utc))
        self.assertEqual(h['Authorization'],
                         'AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/service/aws4_request, '
                         'SignedHeaders=host;x-amz-date, '
                         'Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31')
        self.assertEqual(h['X-Amz-Date'], '20150830T123600Z')


class Key(tu.Base):
    def test_save_and_forget(self):
        for bad in (('lightsail', 'short', KEY[1]), ('lightsail', KEY[0], 'x'), ('ec2', *KEY),
                    ('lightsail', KEY[0], KEY[1], 'Asia')):
            with self.assertRaises(ValueError):
                cloudfw.save_key(*bad)
        cloudfw.save_key('Lightsail', *KEY, region='ap-southeast-1')
        self.assertEqual(os.stat(cloudfw.KEY_FILE).st_mode & 0o777, 0o600)
        v = cloudfw.view()
        self.assertTrue(v['on'])
        self.assertNotIn(KEY[1], json.dumps(v))                       # the secret is never shown back
        self.assertNotIn('cloud', json.dumps(db.export_all()))        # and never in a backup
        cloudfw.forget()
        self.assertFalse(cloudfw.view()['on'])


class Open(tu.Base):
    def setUp(self):
        super().setUp()
        db.set_settings(hy2_enabled=True, hy2_hop=True, hy2_hop_range='20000-40000', tuic_enabled=True)
        cloudfw.save_key('lightsail', *KEY, region='ap-southeast-1')

    def test_opens_every_needed_port_on_this_instance(self):
        calls = []

        def call(k, region, action, params, timeout=20):
            calls.append((region, action, params))
            if action == 'GetInstances':
                if not params:
                    return {'instances': [{'name': 'other', 'publicIpAddress': '198.51.100.1'}], 'nextPageToken': 'p2'}
                return {'instances': [{'name': 'mine', 'publicIpAddress': '203.0.113.7'}]}
            return {'operation': {}}
        opened = cloudfw.sync(db.settings(), quiet, call)
        opens = [p for _, a, p in calls if a == 'OpenInstancePublicPorts']
        self.assertTrue(all(p['instanceName'] == 'mine' for p in opens))
        want = {(p, n) for p, n in system.needed_ports(db.settings())}
        self.assertEqual({(p['portInfo']['protocol'], str(p['portInfo']['fromPort']) if p['portInfo']['fromPort'] == p['portInfo']['toPort']
                           else '%d-%d' % (p['portInfo']['fromPort'], p['portInfo']['toPort'])) for p in opens}, want)
        self.assertIn(('udp', '20000-40000'), want)
        self.assertEqual(opens[0]['portInfo']['cidrs'], ['0.0.0.0/0'])
        self.assertEqual(len(opened), len(want))
        self.assertTrue(cloudfw.view()['last']['ok'])

    def test_not_found_is_said(self):
        call = lambda k, region, action, params, timeout=20: {'instances': []}
        with self.assertRaisesRegex(ValueError, 'no Lightsail instance'):
            cloudfw.sync(db.settings(), quiet, call)
        self.assertFalse(cloudfw.view()['last']['ok'])

    def test_without_a_key_nothing_happens(self):
        cloudfw.forget()
        call = mock.Mock()
        self.assertEqual(cloudfw.sync(db.settings(), quiet, call), [])
        call.assert_not_called()

    def test_port_changes_open_the_cloud_too(self):
        with mock.patch.object(system.paths, 'LIVE', True), mock.patch.object(system.shutil, 'which', return_value=None), \
                mock.patch.object(system, '_iptables_open', return_value=[]), mock.patch.object(system, '_nft_open', return_value=[]), \
                mock.patch.object(cloudfw, 'sync_in_background') as bg:
            system.open_firewall(db.settings())
            system.open_firewall(db.settings(), startup=True)
        self.assertEqual(bg.call_count, 1)                            # not at every panel start


class OverHttps(ta.AdminWeb):
    def test_api(self):
        st, _, _ = self.req('GET', '/adm/api/cloud-firewall')
        self.assertEqual(st, 401)
        self.login()
        st, body, _ = self.req('POST', '/adm/api/cloud-firewall', {'action': 'save', 'key_id': 'x', 'secret': 'y'})
        self.assertEqual(st, 400)
        with mock.patch.object(cloudfw, 'sync', return_value=['tcp 443']) as sync:
            st, body, _ = self.req('POST', '/adm/api/cloud-firewall', {'action': 'save', 'key_id': KEY[0], 'secret': KEY[1]})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(body)['on'])
        sync.assert_called_once()
        st, body, _ = self.req('POST', '/adm/api/cloud-firewall', {'action': 'off'})
        self.assertFalse(json.loads(body)['on'])


for _name in [n for n in vars(ta.AdminWeb) if n.startswith('test_')]:
    setattr(OverHttps, _name, None)       # AdminWeb's own tests run once, in AdminWeb
