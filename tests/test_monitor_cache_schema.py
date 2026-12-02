"""A malformed cache field must not poison unrelated monitor measurements."""
import copy
import json
import os
import tempfile
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import monitor


class MonitorCacheSchema(tu.Base):
    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patches = [mock.patch.object(monitor, 'FILE', os.path.join(directory.name, 'monitor.json')),
                   mock.patch.object(monitor, '_hist', None)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.good = {'at': 123, 'v6': False,
                     'sites': {'github/4': {'ok': True, 'total': 12.5}},
                     'speed': {'ok': True, 'at': 123, 'mbps': 32}}

    def load(self, rows):
        with open(monitor.FILE, 'w', encoding='utf-8') as out:
            json.dump(rows, out)
        monitor._hist = None
        result = monitor.history()
        json.dumps(monitor.summary(now=123), allow_nan=False)
        return result

    def test_extreme_required_measurements_do_not_discard_good_rows(self):
        for value in (10 ** 400, -(10 ** 400), -1, float('inf'), float('nan'), True, None, 'slow'):
            with self.subTest(value=type(value).__name__):
                bad = copy.deepcopy(self.good)
                bad['sites']['github/4']['total'] = value
                self.assertEqual(self.load([bad, self.good]), [self.good])

    def test_invalid_optional_speed_preserves_valid_sites(self):
        bad_speeds = [[], {'ok': 'false', 'mbps': 10}, {'ok': 1, 'mbps': 10}, {'ok': True},
                      {'mbps': 10}, {'ok': True, 'mbps': -1}, {'ok': True, 'mbps': 10 ** 400},
                      {'ok': True, 'mbps': float('nan')}, {'ok': True, 'mbps': float('inf')},
                      {'ok': True, 'mbps': True}, {'ok': True, 'mbps': 1, 'at': 10 ** 400},
                      {'ok': True, 'mbps': 1, 'at': -1}, {'ok': True, 'mbps': 1, 'at': True}]
        for value in bad_speeds:
            with self.subTest(value=value):
                bad = dict(self.good, speed=value)
                expected = {key: val for key, val in bad.items() if key != 'speed'}
                self.assertEqual(self.load([self.good, bad]), [self.good, expected])
                self.assertIsNone(monitor.summary(now=123)['latest']['speed'])
                self.assertEqual(monitor.summary(now=123)['sites'][0]['v4']['median_ms'], 12.5)

    def test_timestamp_requires_supported_integer_date(self):
        for value in (-1, 253402300800, 10 ** 400, float('nan'), 123.0, True, None):
            with self.subTest(value=type(value).__name__):
                self.assertEqual(self.load([dict(self.good, at=value), self.good]), [self.good])
        for value in (0, 253402300799):
            row = dict(self.good, at=value, speed={'ok': False, 'at': value})
            self.assertEqual(self.load([row]), [row])

    def test_more_than_python_integer_digit_limit_is_locally_discarded(self):
        with open(monitor.FILE, 'w', encoding='utf-8') as out:
            out.write('[{"at":' + '9' * 5000 + ',"sites":{}},' + json.dumps(self.good) + ']')
        self.assertEqual(monitor.history(), [self.good])

    def test_successful_site_keeps_valid_timings_and_drops_bad_optional_values(self):
        probe = {'ok': True, 'total': 12.5, 'dns': 1, 'connect': 0.0, 'tls': 3.5, 'ttfb': 4,
                 'status': 200, 'ip': '198.51.100.1', 'loc': 'US',
                 'error': float('nan'), 'extra': {'private': float('inf')}}
        row = dict(self.good, sites={'github/4': probe})
        expected = {key: value for key, value in probe.items() if key not in ('error', 'extra')}
        self.assertEqual(self.load([row])[0]['sites']['github/4'], expected)

    def test_failed_probe_cannot_carry_non_finite_or_wrong_type_metadata(self):
        probe = {'ok': False, 'total': float('nan'), 'dns': float('inf'), 'connect': -1,
                 'tls': 10 ** 400, 'ttfb': True, 'status': 10 ** 400, 'ip': [],
                 'loc': ['US'], 'error': {'cause': float('nan')}, 'extra': float('nan')}
        row = dict(self.good, sites={'github/4': probe})
        self.assertEqual(self.load([self.good, row])[-1]['sites']['github/4'], {'ok': False})
        self.assertEqual(monitor.summary(now=123)['sites'][0]['v4']['uptime'], 0.5)

    def test_bad_site_does_not_erase_another_valid_site_in_the_same_round(self):
        row = dict(self.good, sites={'github/4': {'ok': True, 'total': float('nan')},
                                    'chatgpt/4': {'ok': False, 'error': 'REDACTED'}})
        self.assertEqual(self.load([row])[0]['sites'],
                         {'chatgpt/4': {'ok': False, 'error': 'REDACTED'}})

    def test_wrong_optional_region_and_boolean_metadata_is_removed(self):
        for region in (float('nan'), ['US'], {'loc': 'US'}, 'USA', 'éé', 10 ** 400):
            with self.subTest(region=type(region).__name__):
                row = dict(self.good, region=region, chatgpt_region_ok=True, v6='false')
                result = self.load([row])[0]
                self.assertNotIn('region', result)
                self.assertNotIn('chatgpt_region_ok', result)
                self.assertNotIn('v6', result)
        row = dict(self.good, region='US', chatgpt_region_ok='false')
        self.assertEqual(self.load([row])[0]['region'], 'US')
        self.assertNotIn('chatgpt_region_ok', monitor.history()[0])

    def test_known_good_optional_metadata_and_legacy_missing_speed_timestamp_are_kept(self):
        rows = []
        for i, value in enumerate((0, 0.0, 12, 12.5)):
            rows.append({'at': 123 + i, 'v6': True, 'region': 'SG', 'chatgpt_region_ok': True,
                         'sites': {'github/4': {'ok': True, 'total': value}},
                         'speed': {'ok': True, 'mbps': value, 'bytes': 1024}})
        rows.append({'at': 127, 'sites': {'github/4': {'ok': False, 'error': 'REDACTED'}},
                     'speed': {'ok': False, 'bytes': 0, 'error': 'REDACTED'}})
        rows.append({'at': 128, 'sites': {'github/4': {'ok': False}}, 'speed': None})
        self.assertEqual(self.load(rows), rows)
        self.load(rows[:4])
        self.assertEqual(monitor._recent_speed(127), rows[3]['speed'])

    def test_speed_error_extra_and_partial_bytes_are_normalised(self):
        row = dict(self.good, speed={'ok': False, 'bytes': 512, 'mbps': float('nan'),
                                     'error': float('nan'), 'extra': {'value': float('nan')}})
        self.assertEqual(self.load([row])[0]['speed'], {'ok': False, 'bytes': 512})
        row['speed'] = {'ok': True, 'mbps': 32, 'bytes': 10 ** 400,
                        'extra': {'value': float('nan')}}
        self.assertEqual(self.load([row])[0]['speed'], {'ok': True, 'mbps': 32})

    def test_incomplete_success_is_never_reused(self):
        self.load([dict(self.good, speed={'ok': True})])
        self.assertIsNone(monitor._recent_speed(124))
        self.load([dict(self.good, speed={'ok': 'false', 'mbps': 32})])
        self.assertIsNone(monitor._recent_speed(124))
        self.load([dict(self.good, speed={'ok': False})])
        self.assertIsNone(monitor._recent_speed(124))

    def test_append_applies_the_same_schema_and_persists_strict_json(self):
        self.load([self.good])
        row = dict(self.good, at=124, region=float('nan'), extra={'value': float('nan')},
                   speed={'ok': True, 'mbps': 40, 'extra': float('nan')})
        monitor._append(row)
        expected = dict(self.good, at=124, speed={'ok': True, 'mbps': 40})
        self.assertEqual(monitor.history(), [self.good, expected])
        with open(monitor.FILE, encoding='utf-8') as saved:
            text = saved.read()
        self.assertNotIn('NaN', text)
        self.assertNotIn('Infinity', text)
        monitor._hist = None
        self.assertEqual(monitor.history(), [self.good, expected])
        monitor._append(dict(row, at=10 ** 400))
        self.assertEqual(monitor.history(), [self.good, expected])
        json.dumps(monitor.summary(now=123), allow_nan=False)


if __name__ == '__main__':
    unittest.main()
