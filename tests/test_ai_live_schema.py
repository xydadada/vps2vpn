"""Malformed optional provider metadata must not interrupt valid AI observations."""
import contextlib
import json
from unittest import mock

from tests import test_unit as tu
from vps2vpn import aicheck, jobs, paths


class AiLiveSchema(tu.Base):
    def fetch_metadata(self, first, second):
        replies = [(200, {}, json.dumps(x).encode(), 'https://example.com') for x in (first, second)]
        with mock.patch.object(aicheck, '_req', side_effect=replies):
            return aicheck.ip_info()

    def test_malformed_text_and_boolean_strings_are_unknown(self):
        ip = self.fetch_metadata({'country': ['US'], 'city': {}, 'org': 5, 'timezone': None},
                                 {'status': 'success', 'countryCode': 'jp', 'isp': [],
                                  'hosting': 'false', 'mobile': 'false', 'proxy': 'true'})
        self.assertEqual(ip['country'], 'JP')
        self.assertEqual((ip['city'], ip['org'], ip['timezone'], ip['isp']), ('', '', '', ''))
        self.assertFalse(any(k in ip for k in ('hosting', 'mobile', 'proxy', 'kind')))

    def test_boolean_evidence_required_for_residential_classification(self):
        for flags, kind in (({'hosting': False}, None), ({'hosting': False, 'mobile': False}, 'residential'),
                            ({'hosting': True}, 'hosting'), ({'mobile': True}, 'mobile')):
            with self.subTest(flags=flags):
                ip = self.fetch_metadata({}, dict(status='success', **flags))
                self.assertEqual(ip.get('kind'), kind)

    def test_text_is_bounded_and_multilingual(self):
        ip = self.fetch_metadata({'country': ' jp ', 'city': '东京\n', 'org': 'x' * 1000}, {})
        self.assertEqual((ip['city'], ip['country'], len(ip['org'])), ('东京', 'JP', 128))

    def run_fixture(self, ip, trace, site=None):
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(aicheck, 'ip_info', return_value=ip))
            stack.enter_context(mock.patch.object(aicheck, 'trace', return_value=trace))
            for name in ('check_claude', 'check_claude_api', 'check_chatgpt', 'check_gemini'):
                stack.enter_context(mock.patch.object(aicheck, name, return_value=site or {'status': 'ok', 'note': ''}))
            return aicheck.run()

    def test_bad_live_metadata_does_not_break_run_or_direct_consumers(self):
        for value in (None, [], {}, {'country': ['ZZ'], 'city': {}, 'org': 8}):
            with self.subTest(value=value):
                result = self.run_fixture(value, {'loc': ['US']})
                self.assertEqual(result['country'], '')
                self.assertTrue(all(s['status'] == 'ok' for s in result['sites'].values()))
                self.assertIsNotNone(aicheck.latest())
                self.assertIsInstance(aicheck.place_name(result), str)
                self.assertIn('AI', jobs.ai_text(result))

    def test_bad_site_becomes_unknown_and_does_not_echo_input(self):
        result = self.run_fixture({'country': 'JP'}, [], {'status': ['ok'], 'note': {'secret': 'REDACTED'}})
        self.assertEqual(result['country'], 'JP')
        self.assertTrue(all(s == {'status': 'unknown', 'note': 'incomplete check'} for s in result['sites'].values()))
        self.assertNotIn('REDACTED', json.dumps(result))

    def test_valid_trace_wins_without_bad_provider_overwrite(self):
        result = self.run_fixture({'country': 'US', 'city': 'Tokyo'}, {'loc': 'jp'})
        self.assertEqual(result['country'], 'JP')
        self.assertEqual(aicheck.place_name(result), '东京')

    def test_old_cache_extra_text_fields_are_validated(self):
        result = self.run_fixture({}, {})
        result['ip']['org'] = {'bad': 'value'}
        paths.write_atomic(aicheck.FILE, json.dumps(result), 0o600)
        self.assertIsNone(aicheck.latest())
