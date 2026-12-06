"""Self-signed panels: the vps2vpn app's import link carries the certificate pin and the HTTPS address, so the
app need not trust a pin it read over plain HTTP: python -m unittest tests.test_link_pin -v"""
import urllib.parse
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import certs, db, subscription

PIN = 'ab' * 32


def _params(link):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)


class LinkPin(tu.Base):
    def test_http_link_carries_pin_and_https_url(self):
        links = subscription.import_links('http://203.0.113.5:8443/s/tok', 'n', pin=PIN)
        q = _params(links['vps2vpn'])
        self.assertEqual(q['url'], ['http://203.0.113.5:8443/s/tok?format=clash'])     # old apps: as before
        self.assertEqual(q['pin'], [PIN])
        self.assertEqual(q['https_url'], ['https://203.0.113.5:8443/s/tok?format=clash'])
        # only our app's link: the others stay exactly as they were
        self.assertEqual({k: v for k, v in links.items() if k != 'vps2vpn'},
                         {k: v for k, v in subscription.import_links('http://203.0.113.5:8443/s/tok', 'n').items()
                          if k != 'vps2vpn'})

    def test_no_pin_for_https_links_or_bad_pins(self):
        for sub, pin in (('https://h:1/s/tok', PIN), ('http://h:1/s/tok', ''), ('http://h:1/s/tok', 'zz' * 32),
                         ('http://h:1/s/tok', PIN + '&x=1')):
            q = _params(subscription.import_links(sub, 'n', pin=pin)['vps2vpn'])
            self.assertNotIn('pin', q)
            self.assertNotIn('https_url', q)

    def test_link_pin_is_the_panel_certificate(self):
        db.set_settings(public_host='203.0.113.5')
        certs.ensure_self_signed('203.0.113.5')
        s = db.settings()
        with mock.patch.object(certs, 'trusted', return_value=False):
            pin = subscription.link_pin(s, 'http://203.0.113.5:1/s/tok')
            self.assertEqual(pin, subscription.tls_info(s)['pin'])
            self.assertRegex(pin, r'^[0-9a-f]{64}$')
            self.assertEqual(subscription.link_pin(s, 'https://203.0.113.5:1/s/tok'), '')
        with mock.patch.object(subscription, 'tls_info', side_effect=OSError('gone')):
            self.assertEqual(subscription.link_pin(s, 'http://203.0.113.5:1/s/tok'), '')
