"""Security review (0.2.53): sign-in budgets that rotating addresses cannot get around.
python -m unittest tests.test_security_053_ratelimit -v

- an IPv6 /48 shares one budget of wrong guesses on top of the 8 per address (/64)
- wrong passwords for one member name count from every address together
- wrong admin sign-ins count from every address together, except from addresses the admin signed in from
- one /48 cannot take every connection slot
- reservations are handed back in every budget; flooding the table never resets a shared budget
"""
import threading
import time
import unittest

from tests import test_member_page as tm
from tests import test_unit as tu
from vps2vpn import db, secure, web


def attempt(ip, scope='admin', account=None):
    """One sign-in attempt from `ip` as rate_limited sees it: (limited, handler)."""
    h = web.Handler.__new__(web.Handler)
    h.client_address = (ip, 1)
    h._rl_slot = None
    return h.rate_limited(scope, account), h


def fail(ip, scope='admin', account=None):
    limited, h = attempt(ip, scope, account)
    if not limited:
        h._record_fail()
    return limited


class Budgets(tu.Base):
    def test_one_slash_48_shares_a_budget(self):
        # 8 per /64 as before
        self.assertFalse(any(fail('2001:db8:1:1::%x' % i) for i in range(1, 9)))
        self.assertTrue(fail('2001:db8:1:1::99'))
        # ...but other /64s of the same /48 only get the rest of its 32
        results = [fail('2001:db8:1:%x::1' % n) for n in range(2, 40)]
        self.assertEqual(results.count(False), web.FAIL_PER_NET - web.FAIL_PER_ADDRESS)
        self.assertTrue(fail('2001:db8:1:ffff::1'))
        # another /48 and IPv4 clients are not held back by it
        self.assertFalse(fail('2001:db8:2:1::1'))
        self.assertFalse(fail('203.0.113.5'))
        self.assertFalse(fail('::ffff:203.0.113.6'))
        # admin and member budgets stay separate at /48 too
        self.assertFalse(fail('2001:db8:1:77::1', 'member'))

    def test_ipv4_is_not_grouped(self):
        for n in range(1, 40):             # carrier NAT and neighbours in a /24 are different people
            self.assertFalse(fail('203.0.113.%d' % n, 'member'))

    def test_one_member_name_from_many_addresses(self):
        results = [fail('198.51.100.%d' % (n % 200 + 1), 'member', 'Alice') for n in range(40)]
        self.assertEqual(results.count(False), web.FAIL_PER_ACCOUNT)
        self.assertTrue(fail('203.0.113.9', 'member', ' alice '))        # same name however it is typed
        self.assertFalse(fail('203.0.113.9', 'member', 'bob'))           # other names are not locked
        self.assertFalse(fail('203.0.113.9', 'member'))                  # nor invite codes from that address

    def test_admin_all_addresses_budget_spares_the_admins_own_address(self):
        _, h = attempt('203.0.113.50')
        h._clear_fails()                                                 # the admin signed in from here once
        results = [fail('198.51.100.%d' % (n % 250 + 1)) for n in range(web.FAIL_ADMIN_ALL + 20)]
        self.assertEqual(results.count(False), web.FAIL_ADMIN_ALL)
        self.assertTrue(fail('192.0.2.77'))                              # a new address waits
        limited, h = attempt('203.0.113.50')                             # the admin's own one does not
        self.assertFalse(limited)
        self.assertFalse(fail('198.51.100.1', 'member'))                 # members are not touched by it
        # known address exemption expires after ADMIN_KNOWN_DAYS and table is bounded
        web._admin_known['203.0.113.50'] = time.monotonic() - web.ADMIN_KNOWN_DAYS * 86400 - 1
        self.assertTrue(fail('203.0.113.50'))
        for n in range(web.ADMIN_KNOWN_MAX + 10):
            _, kh = attempt('192.0.2.%d' % (n + 1))
            kh._clear_fails()
        self.assertLessEqual(len(web._admin_known), web.ADMIN_KNOWN_MAX)

    def test_handing_back_releases_every_budget(self):
        limited, h = attempt('2001:db8:5:5::1', 'member', 'carol')
        self.assertFalse(limited)
        self.assertEqual(len(h._rl_slot), 3)                             # address, /48, name
        h._release_attempt()
        self.assertEqual(web._fails, {})
        # an admin sign-in clears its address but leaves others' guesses in the /48 counted
        for n in range(1, 6):
            fail('2001:db8:6:%x::1' % n)
        limited, h = attempt('2001:db8:6:1::1')
        self.assertFalse(limited)
        h._clear_fails()
        self.assertNotIn(('admin', '2001:db8:6:1::/64'), web._fails)
        self.assertEqual(len(web._fails[('admin/48', '2001:db8:6::/48')]), 5)

    def test_flooding_the_table_keeps_shared_budgets_and_bounds_table(self):
        for n in range(web.FAIL_PER_ACCOUNT):
            fail('2001:db8:%x::1' % (n + 1), 'member', 'dave')
        for n in range(web._FAIL_CAP + 50):                              # many fresh IPv4 addresses
            fail('198.18.%d.%d' % (n >> 8, n & 255), 'member')
        self.assertLessEqual(len(web._fails), web._FAIL_CAP + 1)
        self.assertTrue(fail('203.0.113.200', 'member', 'dave'))         # still locked
        # flooding distinct member names / /48s also keeps _fails bounded and never evicts admin/all
        for n in range(web.FAIL_ADMIN_ALL):
            fail('203.0.113.%d' % (n % 200 + 1), 'admin')
        for n in range(web._FAIL_CAP + 50):
            fail('198.18.%d.%d' % (n >> 8, n & 255), 'member', 'user-%d' % n)
        self.assertLessEqual(len(web._fails), web._FAIL_CAP + 1)
        self.assertIn(('admin/all', ''), web._fails)
        self.assertTrue(fail('192.0.2.88', 'admin'))

    def test_old_failures_expire(self):
        for _ in range(web.FAIL_PER_ADDRESS):
            fail('203.0.113.1')
        self.assertTrue(fail('203.0.113.1'))
        old = time.monotonic() - web.FAIL_WINDOW - 1
        for k in list(web._fails):
            web._fails[k] = [old for _ in web._fails[k]]
        self.assertFalse(fail('203.0.113.1'))


class ConnectionSlots(unittest.TestCase):
    def test_one_slash_48_cannot_take_every_worker(self):
        srv = web.Server.__new__(web.Server)
        srv._per_client, srv._per_client_lock = {}, threading.Lock()
        addrs = [('2001:db8:9:%x::1' % n, 1) for n in range(1, 20)]
        taken = [a for a in addrs for _ in range(web.Server.PER_CLIENT) if srv._client_slot(a, True)]
        self.assertEqual(len(taken), web.Server.PER_NET)
        self.assertLess(web.Server.PER_NET, 128)
        self.assertTrue(srv._client_slot(('2001:db8:a::1', 1), True))   # another /48
        self.assertTrue(srv._client_slot(('203.0.113.4', 1), True))
        for a in taken:
            srv._client_slot(a, False)
        srv._client_slot(('2001:db8:a::1', 1), False)
        srv._client_slot(('203.0.113.4', 1), False)
        self.assertEqual(srv._per_client, {})                            # nothing left behind


class MemberSignIn(tm.Server):
    def test_wrong_passwords_for_one_name_lock_it_not_others(self):
        uid = db.add_user('erin', 10)
        db.update_user(uid, login_hash=secure.hash_password('rightpassword'))
        db.add_user('frank', 10)
        # spread over addresses, as a botnet would: earlier failures from elsewhere fill the name's budget
        for n in range(web.FAIL_PER_ACCOUNT - 1):
            fail('198.51.100.%d' % (n + 1), 'member', 'erin')
        st, d = self.j('POST', '/mem/api/login', {'name': 'erin', 'password': 'wrongpassword'})
        self.assertEqual(st, 403, d)
        st, d = self.j('POST', '/mem/api/login', {'name': 'ERIN', 'password': 'rightpassword'})
        self.assertEqual(st, 429, d)                                     # even the right one waits
        st, d = self.j('POST', '/mem/api/login', {'name': 'frank', 'password': 'wrongpassword'})
        self.assertEqual(st, 403, d)                                     # other names are still checked
        st, d = self.j('POST', '/mem/api/register', {'code': 'AAAAA-BBBBB', 'name': 'gina', 'password': 'goodpassword'})
        self.assertEqual(st, 400, d)                                     # invite codes too
        # the link page still opens without a password
        st, _, _ = self.req('GET', '/s/%s/api/me' % db.user(uid)['sub_token'])
        self.assertEqual(st, 200)

    def test_right_password_hands_the_attempt_back(self):
        uid = db.add_user('hank', 10)
        db.update_user(uid, login_hash=secure.hash_password('rightpassword'))
        for _ in range(3):
            st, d = self.j('POST', '/mem/api/login', {'name': 'hank', 'password': 'rightpassword'})
            self.assertEqual(st, 200, d)
        self.assertEqual(web._fails, {})


if __name__ == '__main__':
    unittest.main()
