"""The owner's logo and name on the admin panel and member center."""
import base64
import json

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from tests import test_admin as ta
from vps2vpn import db, subscription

PNG = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'\0' * 40).decode()


class BrandLogo(ta.AdminWeb):
    def test_logo_is_saved_checked_and_shown_where_pages_start(self):
        self.login()
        st, body, _ = self.req('POST', '/adm/api/settings', {'brand_logo': PNG})
        self.assertEqual(st, 200, body)
        self.assertEqual(db.settings()['brand_logo'], PNG)
        # the admin and member pages read it (and the name) before anyone signs in
        hello = json.loads(self.req('GET', '/adm/api/hello')[1])
        self.assertEqual((hello['brand_logo'], hello['node_name']), (PNG, 'vps2vpn'))
        self.assertEqual(json.loads(self.req('GET', '/mem/api/hello')[1])['brand_logo'], PNG)
        # but not the 5 s overview poll
        self.assertNotIn('brand_logo', json.loads(self.req('GET', '/adm/api/state')[1])['settings'])
        # back to the seal (the first character of the name)
        self.assertEqual(self.req('POST', '/adm/api/settings', {'brand_logo': ''})[0], 200)
        self.assertEqual(db.settings()['brand_logo'], '')

    def test_seal_letter_is_one_character_and_v_by_default(self):
        self.login()
        self.assertEqual(json.loads(self.req('GET', '/adm/api/hello')[1])['brand_seal'], '')     # the page shows V
        for given, kept in (('恩情', '恩'), ('  x ', 'x'), ('\u2028\nA', 'A'), ('', '')):
            st, body, _ = self.req('POST', '/adm/api/settings', {'brand_seal': given})
            self.assertEqual(st, 200, body)
            self.assertEqual(db.settings()['brand_seal'], kept, repr(given))
        db.set_settings(brand_seal='恩')
        self.assertEqual(json.loads(self.req('GET', '/mem/api/hello')[1])['brand_seal'], '恩')
        u = db.user(db.add_user('seal-sub'))
        before = subscription.config_version(db.settings(), u, 'https://x')
        db.set_settings(brand_seal='Q')
        self.assertEqual(subscription.config_version(db.settings(), u, 'https://x'), before)

    def test_only_small_raster_data_urls(self):
        self.login()
        svg = 'data:image/svg+xml;base64,' + base64.b64encode(b'<svg onload="alert(1)"/>').decode()
        big = 'data:image/png;base64,' + 'A' * 90000
        for bad in (svg, big, 'https://example.com/logo.png', 'data:image/png;base64,AA"><script>'):
            st, body, _ = self.req('POST', '/adm/api/settings', {'brand_logo': bad})
            self.assertEqual(st, 400, (bad[:40], body))
        self.assertEqual(db.settings()['brand_logo'], '')

    def test_a_new_logo_does_not_make_apps_refetch(self):
        u = db.user(db.add_user('logo-sub'))
        before = subscription.config_version(db.settings(), u, 'https://x')
        db.set_settings(brand_logo=PNG)
        self.assertEqual(subscription.config_version(db.settings(), u, 'https://x'), before)


for _name in dir(ta.AdminWeb):            # its own tests run in test_admin
    if _name.startswith('test_') and _name not in BrandLogo.__dict__:
        setattr(BrandLogo, _name, None)

if __name__ == '__main__':
    tu.unittest.main()
