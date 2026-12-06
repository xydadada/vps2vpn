"""Sign-in cookies are stored only as their SHA-256: python -m unittest tests.test_session_hash -v"""
import hashlib
import time

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db


def _stored(table):
    return [r['token'] for r in db.q('SELECT token FROM %s' % table)]


class SessionHash(tu.Base):
    def test_admin_cookie_is_not_in_the_database(self):
        tok = db.new_session()
        self.assertNotIn(tok, _stored('sessions'))
        self.assertEqual(_stored('sessions'), [hashlib.sha256(tok.encode()).hexdigest()])
        self.assertTrue(db.session_ok(tok))
        # the stored value is not a cookie: presenting it signs nobody in
        self.assertFalse(db.session_ok(_stored('sessions')[0]))
        other = db.new_session()
        db.end_other_sessions(tok)
        self.assertTrue(db.session_ok(tok))
        self.assertFalse(db.session_ok(other))
        db.end_session(tok)
        self.assertFalse(db.session_ok(tok))
        self.assertEqual(db.session_count(), 0)

    def test_member_cookie_is_not_in_the_database(self):
        uid = db.add_user('amy', 10)
        tok = db.new_member_session(uid)
        self.assertEqual(_stored('member_sessions'), [hashlib.sha256(tok.encode()).hexdigest()])
        self.assertEqual(db.member_session(tok), uid)
        self.assertIsNone(db.member_session(_stored('member_sessions')[0]))
        other = db.new_member_session(uid)
        db.end_other_member_sessions(uid, tok)
        self.assertIsNone(db.member_session(other))
        db.end_member_session(tok)
        self.assertIsNone(db.member_session(tok))

    def test_sessions_from_before_stay_signed_in(self):
        uid = db.add_user('bob', 10)
        later = int(time.time()) + 3600
        db.x('INSERT INTO sessions(token, expires) VALUES(?,?)', ('old-admin-cookie-AAAAAAAAAAAAAAAAAAAAAAAAAAAAA', later))
        db.x('INSERT INTO member_sessions(token, user_id, expires) VALUES(?,?,?)',
             ('old-member-cookie-BBBBBBBBBBBBBBBBBBBBBBBBBBBB', uid, later))
        kept = db.new_session()
        db.close()                          # the next panel start hashes what an older version stored
        self.assertTrue(db.session_ok('old-admin-cookie-AAAAAAAAAAAAAAAAAAAAAAAAAAAAA'))
        self.assertEqual(db.member_session('old-member-cookie-BBBBBBBBBBBBBBBBBBBBBBBBBBBB'), uid)
        self.assertTrue(db.session_ok(kept))           # already hashed: left as it was
        for table in ('sessions', 'member_sessions'):
            for t in _stored(table):
                self.assertRegex(t, r'^[0-9a-f]{64}$')
        before = _stored('sessions')
        db.close()                          # and again: nothing changes the second time
        db.connect()
        self.assertEqual(sorted(_stored('sessions')), sorted(before))
