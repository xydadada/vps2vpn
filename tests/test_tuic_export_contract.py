"""TUIC v5 exports use the server's conservative early-data policy."""
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cores, db, subscription


class TuicExportContract(tu.Base):
    def test_both_export_formats_match_server_early_data_policy(self):
        settings = dict(db.settings(), public_host='198.51.100.1', domain='',
                        tuic_enabled=True, reality_enabled=False, hy2_enabled=False)
        user = dict(db.user(db.add_user('synthetic', 10)),
                    uuid='00000000-0000-4000-8000-000000000001', hy2_pass='REDACTED')
        with mock.patch.object(subscription, 'tls_info', return_value={'sni': 'example.com', 'pin': '', 'pem': ''}), \
                mock.patch.object(cores.certs, 'current', return_value=('certificate.pem', 'private-key.pem')), \
                mock.patch.object(cores.system, 'doh_servers', return_value=[]):
            clash = subscription.clash(settings, user, 'https://example.com')['proxies'][0]
            singbox = next(out for out in subscription.singbox(settings, user, 'https://example.com')['outbounds']
                           if out['type'] == 'tuic')
            server = cores.tuic_config(settings, [user])['inbounds'][0]
        self.assertIs(clash['reduce-rtt'], False)
        self.assertIs(singbox['zero_rtt_handshake'], False)
        self.assertIs(server['zero_rtt_handshake'], False)
        self.assertNotIn('request-timeout', clash)
        self.assertEqual(clash['uuid'], user['uuid'])
        self.assertEqual(clash['password'], user['hy2_pass'])
        self.assertEqual(clash['congestion-controller'], 'bbr')
        self.assertEqual(clash['udp-relay-mode'], 'native')
        self.assertIs(clash['skip-cert-verify'], False)
        self.assertEqual(clash['alpn'], ['h3'])
