"""A valid prefix of a short HTTP response must not replace an existing rule mirror."""
import http.client
import io
import os
from unittest import mock

from tests import test_unit as tu
from vps2vpn import paths, rules


class Response(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {} if length is None else {'Content-Length': length}


class RuleTransferHealth(tu.Base):
    def test_declared_short_response_is_rejected_even_with_valid_text(self):
        with mock.patch.object(rules.urllib.request, 'urlopen', return_value=Response(b'+.example.com\n', '200')):
            with self.assertRaisesRegex(OSError, 'incomplete'):
                rules._fetch('https://example.com/rules')

    def test_fallback_uses_complete_second_response(self):
        data = b'+.example.com\n'
        with mock.patch.object(rules.urllib.request, 'urlopen',
                               side_effect=[Response(data, '200'), Response(data, str(len(data)))]) as fetch:
            self.assertEqual(rules.fetch_converted('private', 'shadowrocket'), b'DOMAIN-SUFFIX,example.com\n')
            self.assertEqual(fetch.call_count, 2)

    def test_two_short_responses_keep_old_file(self):
        paths.ensure_dirs()
        target = rules.local_file('private', 'shadowrocket')
        old = b'DOMAIN-SUFFIX,example.com\n'
        paths.write_atomic(target, old, 0o644)
        with mock.patch.object(rules, 'SETS', {'private': ('geosite', 'private')}), \
             mock.patch.object(rules, 'FORMATS', ('shadowrocket',)), \
             mock.patch.object(rules.urllib.request, 'urlopen',
                               side_effect=lambda *a, **kw: Response(b'+.example.com\n', '200')):
            self.assertEqual(rules.refresh(log=lambda message: None), 0)
        with open(target, 'rb') as src:
            self.assertEqual(src.read(), old)

    def test_invalid_or_oversized_declared_length(self):
        for declared in ('-1', 'x', '10, 10', str(rules.MAX_RULE_DOWNLOAD_BYTES + 1)):
            with self.subTest(length=declared), \
                 mock.patch.object(rules.urllib.request, 'urlopen', return_value=Response(b'x', declared)):
                with self.assertRaises(OSError):
                    rules._fetch('https://example.com/rules')

    def test_chunked_incomplete_read_is_a_retryable_error(self):
        response = Response(b'')
        response.read = mock.Mock(side_effect=http.client.IncompleteRead(b'prefix', 20))
        with mock.patch.object(rules.urllib.request, 'urlopen', return_value=response):
            with self.assertRaisesRegex(OSError, 'incomplete'):
                rules._fetch('https://example.com/rules')

    def test_missing_length_remains_supported(self):
        with mock.patch.object(rules.urllib.request, 'urlopen', return_value=Response(b'complete')):
            self.assertEqual(rules._fetch('https://example.com/rules'), b'complete')

    def test_health_requires_all_expected_nonempty_regular_files(self):
        paths.ensure_dirs()
        for name in rules.SETS:
            for fmt in rules.FORMATS:
                target = rules.local_file(name, fmt)
                paths.write_atomic(target, b'synthetic rules', 0o644)
                os.utime(target, (1000, 1000))
        paths.write_atomic(os.path.join(paths.RULES, 'stray.txt'), b'not a rule', 0o644)
        os.utime(os.path.join(paths.RULES, 'stray.txt'), (1, 1))
        with mock.patch.object(rules.time, 'time', return_value=1100):
            self.assertEqual(rules.mirror_age(), 100)
        self.assertFalse(rules.incomplete())
        target = rules.local_file('private', 'clash')
        os.unlink(target)
        for state in ('missing', 'empty', 'directory', 'symlink'):
            with self.subTest(state=state):
                if state == 'empty':
                    paths.write_atomic(target, b'', 0o644)
                elif state == 'directory':
                    os.unlink(target)
                    os.mkdir(target)
                elif state == 'symlink':
                    os.rmdir(target)
                    os.symlink(os.path.join(paths.RULES, 'stray.txt'), target)
                self.assertTrue(rules.incomplete())
                self.assertIsNone(rules.mirror_age())
