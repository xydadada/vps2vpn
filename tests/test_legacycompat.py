"""legacycompat: apps of a panel moved over keep logging in the old way until they fetch a vps2vpn subscription."""
import json
import os
import shutil
import unittest
import unittest.mock
import uuid

from tests import test_unit as tu
from vps2vpn import certs, cores, db, legacycompat, paths, subscription


class LegacyCompat(tu.Base):
    def setUp(self):
        super().setUp()
        legacycompat._cache['key'] = None
        legacycompat._last_old.clear()
        os.makedirs(paths.ETC, exist_ok=True)

    def write(self, data):
        with open(legacycompat.FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        legacycompat._cache['key'] = None

    def test_without_file_nothing_changes(self):
        uid = db.add_user('alice')
        s, u = db.settings(), db.user(uid)
        self.assertEqual(cores.hysteria_accounts(s, [u]), {'u%d:%s' % (uid, u['hy2_pass']): cores.hy2_stat_id(u)})
        self.assertEqual(len(cores.tuic_config(s, [u])['inbounds'][0]['users']), 1)
        self.assertEqual(cores.quic_cert(s), certs.current('203.0.113.7'))

    def test_bare_password_and_old_tuic_login(self):
        uid = db.add_user('bob')
        s, u = db.settings(), db.user(uid)
        old_uuid = str(uuid.uuid4())
        self.write({'hy2_bare': True, 'tuic': {u['uuid'].upper(): {'uuid': old_uuid, 'password': 'oldTuicPass1'}}})
        acc = cores.hysteria_accounts(s, [u])
        self.assertEqual(acc[u['hy2_pass']], cores.hy2_stat_id(u))
        self.assertEqual(acc['u%d:%s' % (uid, u['hy2_pass'])], cores.hy2_stat_id(u))
        users = cores.tuic_config(s, [u])['inbounds'][0]['users']
        self.assertEqual(users[1], {'name': 'u%d' % uid, 'uuid': old_uuid, 'password': 'oldTuicPass1'})
        self.assertEqual(users[0]['name'], users[1]['name'])          # counted as the same account

    def test_stopped_account_gets_no_old_login(self):
        uid = db.add_user('carol')
        db.update_user(uid, enabled=0)
        self.write({'hy2_bare': True})
        s = db.settings()
        self.assertEqual(cores.hysteria_accounts(s, cores.active_users()), {})

    def test_damaged_file_means_no_compat(self):
        with open(legacycompat.FILE, 'w') as f:
            f.write('{not json')
        self.assertEqual(legacycompat.load(), {'hy2_bare': False, 'tuic': {}, 'cert': None})
        self.write({'hy2_bare': 'yes', 'tuic': {'x': {'uuid': 'y', 'password': 'z'}}})
        self.assertEqual(legacycompat.load(), {'hy2_bare': False, 'tuic': {}, 'cert': None})

    def test_old_certificate_is_served_and_pinned(self):
        crt, key = paths.SELF_CRT, paths.SELF_KEY
        old_crt, old_key = os.path.join(paths.CERT_DIR, 'legacy.crt'), os.path.join(paths.CERT_DIR, 'legacy.key')
        certs.ensure_self_signed('198.51.100.9')            # another certificate than the panel's
        shutil.copy(crt, old_crt)
        shutil.copy(key, old_key)
        certs.ensure_self_signed('203.0.113.7')
        self.write({'cert': {'crt': old_crt, 'key': old_key, 'sni': 'old-panel.internal'}})
        s = db.settings()
        self.assertEqual(cores.hysteria_config(s, [])['tls'], {'cert': old_crt, 'key': old_key})
        self.assertEqual(cores.tuic_config(s, [])['inbounds'][0]['tls']['certificate_path'], old_crt)
        info = subscription.tls_info(s)
        self.assertEqual((info['sni'], info['pin']), ('old-panel.internal', certs.fingerprint(old_crt)))
        uid = db.add_user('dave')
        c = subscription.clash(db.settings(), db.user(uid), 'https://203.0.113.7:54321')
        hy = [p for p in c['proxies'] if p['type'] == 'hysteria2'][0]
        self.assertEqual((hy['sni'], hy['fingerprint']), ('old-panel.internal', certs.fingerprint(old_crt)))



    def test_older_file_name_is_read_when_the_new_one_is_missing(self):
        uid = db.add_user('erin')
        u = db.user(uid)
        with open(legacycompat.OLD_FILE, 'w', encoding='utf-8') as f:
            json.dump({'hy2_bare': True}, f)
        legacycompat._cache['key'] = None
        self.assertEqual(legacycompat.in_use(), legacycompat.OLD_FILE)
        self.assertIn(u['hy2_pass'], cores.hysteria_accounts(db.settings(), [u]))
        self.write({})                                   # the new name wins once it is there
        self.assertEqual(legacycompat.in_use(), legacycompat.FILE)
        self.assertNotIn(u['hy2_pass'], cores.hysteria_accounts(db.settings(), [u]))

    def test_doctor_shows_it_only_while_the_file_is_there(self):
        from vps2vpn import doctor
        self.assertEqual(doctor.legacy_compat(), [])
        self.write({'hy2_bare': True, 'tuic': {str(uuid.uuid4()): {'uuid': str(uuid.uuid4()), 'password': 'p4ssw0rd'}}})
        r, = doctor.legacy_compat()
        self.assertIs(r['ok'], True)
        self.assertIn('1 old TUIC logins', r['detail'])
        self.assertIn('none since the panel started', r['detail'])
        zh, = doctor.localized([r], 'zh')
        self.assertIn('1 个旧 TUIC 账号', zh['detail'])

    def test_doctor_warns_when_the_old_certificate_runs_out_soon(self):
        from vps2vpn import doctor
        old_crt, old_key = os.path.join(paths.CERT_DIR, 'legacy.crt'), os.path.join(paths.CERT_DIR, 'legacy.key')
        certs.ensure_self_signed('198.51.100.9')
        shutil.copy(paths.SELF_CRT, old_crt)
        shutil.copy(paths.SELF_KEY, old_key)
        self.write({'cert': {'crt': old_crt, 'key': old_key, 'sni': 'old-panel.internal'}})
        with unittest.mock.patch('vps2vpn.certs.not_after', return_value='2000-01-01'):
            r, = doctor.legacy_compat()
        self.assertIs(r['ok'], False)
        self.assertIn('2000-01-01', r['detail'])

    def test_an_old_style_hy2_login_is_noted(self):
        from vps2vpn import hy2auth
        uid = db.add_user('fay')
        u = db.user(uid)
        self.write({'hy2_bare': True})
        legacycompat._last_old.clear()
        with unittest.mock.patch('vps2vpn.hy2auth.accounts', return_value=cores.hysteria_accounts(db.settings(), [u])):
            self.assertIsNotNone(hy2auth.check('u%d:%s' % (uid, u['hy2_pass'])))
            self.assertIsNone(legacycompat.last_old_login('hy2'))     # vps2vpn's own login is not counted
            self.assertIsNotNone(hy2auth.check(u['hy2_pass']))
            self.assertIsNotNone(legacycompat.last_old_login('hy2'))


if __name__ == '__main__':
    unittest.main()
