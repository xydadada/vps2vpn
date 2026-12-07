"""#212: building subscriptions has its own small budget:  python -m unittest tests.test_render_budget -v"""
import json
import threading
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db, secure, subscription, web


class _Web(tu.Web):
    """tu.Web's server and helpers without its own tests (they already run in test_unit)."""


for _name in [n for n in dir(tu.Web) if n.startswith('test')]:
    setattr(_Web, _name, None)


class RenderBudget(_Web):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, admin_hash=secure.hash_password('rightpassword'))
        self.token = db.user(db.add_user('lee', 10))['sub_token']

    def test_a_full_budget_answers_503_at_once_and_the_panel_still_works(self):
        slots = threading.BoundedSemaphore(1)
        self.assertTrue(slots.acquire(blocking=False))                # every slot is busy
        with mock.patch.object(web, '_render_slots', slots):
            st, body, r = self.req('GET', '/s/%s?format=clash' % self.token)
            self.assertEqual(st, 503)
            self.assertEqual(r.getheader('Retry-After'), '5')
            self.assertEqual(r.getheader('Cache-Control'), 'no-store')
            self.assertNotIn(b'proxies', body)                         # never an empty config an app would keep
            st, _, r = self.req('GET', '/s/%s/api/me' % self.token)
            self.assertEqual(st, 503)
            self.assertEqual(r.getheader('Retry-After'), '5')
            st, _, _ = self.req('POST', self.pp + '/api/login', {'username': 'admin', 'password': 'rightpassword'})
            self.assertEqual(st, 200)                                  # the admin is not locked out
            slots.release()
            st, body, _ = self.req('GET', '/s/%s?format=clash' % self.token)
            self.assertEqual(st, 200)
            self.assertIn(b'proxies', body)
            # The slot is held until the body is written, so it comes back just after the client has it.
            self.assertTrue(slots.acquire(timeout=5))                  # given back after each request
            slots.release()
            st, body, _ = self.req('GET', '/s/%s/api/me' % self.token)
            self.assertEqual(st, 200)
            self.assertIn('config_version', json.loads(body))
            self.assertTrue(slots.acquire(timeout=5))
            slots.release()

    def test_a_failing_render_gives_its_slot_back(self):
        slots = threading.BoundedSemaphore(1)
        with mock.patch.object(web, '_render_slots', slots), \
                mock.patch.object(subscription, 'render', side_effect=RuntimeError('boom')):
            st, _, _ = self.req('GET', '/s/%s?format=clash' % self.token)
            self.assertEqual(st, 500)
        self.assertTrue(slots.acquire(timeout=5))
        slots.release()

    def test_the_budget_is_small_and_never_zero(self):
        self.assertGreaterEqual(web.RENDER_SLOTS, 2)
        self.assertLessEqual(web.RENDER_SLOTS, 8)
