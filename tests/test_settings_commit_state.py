"""Concurrent valid patches must not jointly disable all protocols or collide ports."""
import threading
from unittest import mock

from tests.test_issue163 import _Web
from vps2vpn import db, secure, system, web


class SettingsCommitState(_Web):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, admin_hash=secure.hash_password('synthetic-password'))
        self.assertEqual(self.req('POST', self.pp + '/api/login',
                                 {'username': 'admin', 'password': 'synthetic-password'})[0], 200)
        for patch in (mock.patch.object(system, 'open_firewall'),
                      mock.patch.object(system, 'tune_network'),
                      mock.patch.object(web, 'apply_async')):
            patch.start()
            self.addCleanup(patch.stop)

    def race(self, initial, first, second):
        db.set_settings(**initial)
        barrier = threading.Barrier(2)
        validate = web.validate_settings
        answers, errors = [], []
        response_lock_states = []
        original_json = web.Handler.json

        def checked_json(handler, *args, **kwargs):
            response_lock_states.append(db._lock._is_owned())
            return original_json(handler, *args, **kwargs)

        def gated(data, state):
            result = validate(data, state)
            barrier.wait(10)
            return result

        def save(data):
            try:
                answers.append(self.req('POST', self.pp + '/api/settings', data)[0])
            except BaseException as exc:
                errors.append(exc)

        with mock.patch.object(web, 'validate_settings', gated), \
             mock.patch.object(web.Handler, 'json', checked_json):
            threads = [threading.Thread(target=save, args=(d,)) for d in (first, second)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(15)
            self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors, [])
        self.assertEqual(sorted(answers), [200, 400])
        self.assertFalse(any(response_lock_states), 'HTTP response held the database lock')
        self.assertIsNone(web._settings_conflict(db.settings()))

    def test_cannot_concurrently_turn_off_last_two_protocols(self):
        self.race({'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': False, 'hy2_hop': False},
                  {'reality_enabled': False}, {'hy2_enabled': False})

    def test_two_udp_port_changes_are_validated_together(self):
        self.race({'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': True,
                   'hy2_port': 12001, 'tuic_port': 12002, 'hy2_hop': False},
                  {'hy2_port': 12003}, {'tuic_port': 12003})

    def test_hopping_enable_racing_tuic_port_change(self):
        self.race({'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': True,
                   'hy2_port': 12001, 'tuic_port': 12002, 'hy2_hop': False, 'hy2_hop_range': '13000-13100'},
                  {'hy2_hop': True}, {'tuic_port': 13001})

    def test_pure_commit_validation_performs_no_external_lookup(self):
        with mock.patch.object(web, '_is_private_host', side_effect=AssertionError('external lookup')):
            self.assertIsNone(web._settings_conflict(db.settings()))
