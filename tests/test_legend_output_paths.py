"""The importer's output must remain distinct from every input file."""
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from tools import legend_import


class LegendOutputPaths(unittest.TestCase):
    def make_inputs(self, root):
        original = root / 'original'
        original.mkdir()
        alias = root / 'alias'
        try:
            alias.symlink_to(original, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest('directory symlinks unavailable: %s' % error)
        (original / 'base.json').write_text(json.dumps({
            'format': 'vps2vpn-backup-1', 'settings': {}, 'users': [],
        }), encoding='utf-8')
        (original / 'settings.json').write_text('{"users": []}', encoding='utf-8')
        (original / 'template.json').write_text('{"rules": []}', encoding='utf-8')
        usage = sqlite3.connect(str(original / 'usage.sqlite3'))
        try:
            usage.execute('CREATE TABLE daily(user_id TEXT, cycle TEXT, day TEXT, '
                          'upload INTEGER, download INTEGER)')
            usage.commit()
        finally:
            usage.close()
        return original, alias

    def run_import(self, inputs, output):
        args = ['--base', str(inputs / 'base.json'), '--settings', str(inputs / 'settings.json'),
                '--usage', str(inputs / 'usage.sqlite3'), '--template', str(inputs / 'template.json'),
                '--now', '1700000000', '-o', str(output)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = legend_import.main(args)
        return code, stderr.getvalue()

    def test_directory_alias_cannot_replace_any_input(self):
        for inputs_use_alias in (False, True):
            for name in ('base.json', 'settings.json', 'usage.sqlite3', 'template.json'):
                with self.subTest(inputs_use_alias=inputs_use_alias, name=name):
                    with tempfile.TemporaryDirectory(prefix='legend-paths-') as tmp:
                        original, alias = self.make_inputs(Path(tmp))
                        before = {path: path.read_bytes() for path in original.iterdir()}
                        inputs, output_dir = (alias, original) if inputs_use_alias else (original, alias)
                        code, error = self.run_import(inputs, output_dir / name)
                        self.assertEqual(code, 2)
                        self.assertIn('-o 不能覆盖输入文件', error)
                        for path, data in before.items():
                            self.assertEqual(path.read_bytes(), data)

    def test_new_output_in_aliased_directory_remains_supported(self):
        with tempfile.TemporaryDirectory(prefix='legend-paths-') as tmp:
            original, alias = self.make_inputs(Path(tmp))
            before = {path: path.read_bytes() for path in original.iterdir()}
            output = alias / 'merged.json'
            code, error = self.run_import(original, output)
            self.assertEqual(code, 0, error)
            self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['format'], 'vps2vpn-backup-1')
            for path, data in before.items():
                self.assertEqual(path.read_bytes(), data)

    def test_existing_hard_link_is_rejected_before_conversion(self):
        with tempfile.TemporaryDirectory(prefix='legend-identity-') as tmp:
            original, _ = self.make_inputs(Path(tmp))
            target = Path(tmp) / 'output.json'
            os.link(original / 'settings.json', target)
            before = target.read_bytes()
            code, error = self.run_import(original, target)
            self.assertEqual(code, 2)
            self.assertIn('-o 不能覆盖输入文件', error)
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual((original / 'settings.json').read_bytes(), before)

    def test_case_alias_on_a_case_insensitive_volume_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix='legend-case-') as tmp:
            original, _ = self.make_inputs(Path(tmp))
            target = original / 'SETTINGS.JSON'
            if not target.exists() or not os.path.samefile(target, original / 'settings.json'):
                self.skipTest('the temporary volume is case-sensitive')
            before = target.read_bytes()
            code, error = self.run_import(original, target)
            self.assertEqual(code, 2)
            self.assertIn('-o 不能覆盖输入文件', error)
            self.assertEqual(target.read_bytes(), before)

    def test_identity_read_errors_never_allow_an_existing_output_to_be_written(self):
        with tempfile.TemporaryDirectory(prefix='legend-stat-') as tmp:
            original, _ = self.make_inputs(Path(tmp))
            output = Path(tmp) / 'output.json'
            output.write_bytes(b'REDACTED_EXISTING_BACKUP')
            stat = os.stat
            for blocked in [output, original / 'settings.json']:
                with self.subTest(blocked=blocked.name):
                    def denied(path, *args, **kwargs):
                        if os.fspath(path) == str(blocked):
                            raise PermissionError('REDACTED')
                        return stat(path, *args, **kwargs)
                    with mock.patch.object(legend_import.os, 'stat', side_effect=denied):
                        code, error = self.run_import(original, output)
                    self.assertEqual(code, 2)
                    self.assertIn('无法确认', error)
                    self.assertNotIn('REDACTED', error)
                    self.assertEqual(output.read_bytes(), b'REDACTED_EXISTING_BACKUP')


if __name__ == '__main__':
    unittest.main()
