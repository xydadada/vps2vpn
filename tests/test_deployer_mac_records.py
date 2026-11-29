"""Run only the Mac record-saving block with real files and a JXA environment shim."""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_deploy import ROOT_DIR, TEST_BASH, _posix


NODE = shutil.which('node')
BRIDGE = r'''
const vm = require('node:vm');
const source = process.argv[process.argv.indexOf('-e') + 1];
const context = {
  ObjC: {import() {}, unwrap(value) {return value;}},
  $: {NSProcessInfo: {processInfo: {environment: {
    objectForKey(key) {return process.env[key];}
  }}}}
};
try {
  const result = vm.runInNewContext(source + '\nrun()', context);
  if (result !== undefined) process.stdout.write(String(result) + '\n');
} catch (_) {process.exitCode = 1;}
'''


@unittest.skipUnless(TEST_BASH and NODE, 'needs bash and node for the isolated JXA shim')
class MacRecords(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.records = self.root / 'records'
        self.records.mkdir(mode=0o700)
        self.record = self.records / 'example.com.json'
        self.old = {'host': 'example.com', 'ssh_port': 22, 'admin_user': 'admin',
                    'admin_password': 'REDACTED_OLD', 'panel': 'https://example.com/old/'}
        self.record.write_text(json.dumps(self.old), encoding='utf-8')
        self.record.chmod(0o644)
        self.receipt = {'auto': {'panel': 'https://example.com/new/', 'join_code': 'REDACTED',
                                 'admin_user': 'admin', 'admin_password': 'REDACTED_NEW'}}
        self.stubs = self.root / 'stubs'
        self.stubs.mkdir()
        self.bridge = self.root / 'jxa.js'
        self.bridge.write_text(BRIDGE, encoding='utf-8')
        osascript = self.stubs / 'osascript'
        osascript.write_text('#!/bin/sh\nexec "$V2V_TEST_NODE" "$V2V_TEST_BRIDGE" "$@"\n', encoding='utf-8')
        osascript.chmod(0o700)
        source = (Path(ROOT_DIR) / 'deploy-mac.command').read_text(encoding='utf-8')
        start = source.index('# Save the login next to the other servers')
        stop = source.index('PANEL=$(read_json', start)
        self.block = source[start:stop]

    def save(self, before=''):
        env = dict(os.environ, V2V_TEST_NODE=_posix(NODE), V2V_TEST_BRIDGE=_posix(str(self.bridge)),
                   V2V_TEST_STUBS=_posix(str(self.stubs)), REC_DIR=_posix(str(self.records)),
                   HOST='example.com', LUSER='root', PORT='22',
                   B64=base64.b64encode(json.dumps(self.receipt).encode()).decode())
        script = 'set -u\nexport PATH="$V2V_TEST_STUBS:$PATH"\nsay() { echo "$*"; }\n' + before + '\n' + self.block + '\necho SAVED\n'
        result = subprocess.run([TEST_BASH, '-c', script], env=env, capture_output=True, timeout=15)
        output = (result.stdout + result.stderr).decode('utf-8', 'replace')
        self.assertNotIn('REDACTED_OLD', output)
        self.assertNotIn('REDACTED_NEW', output)
        self.assertFalse(list(self.records.glob('.tmp-record.*')))
        return result

    def recovered(self):
        files = list(self.records.glob('.deploy-receipt.*'))
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_text()), self.receipt)
        if os.name != 'nt':
            self.assertEqual(files[0].stat().st_mode & 0o777, 0o600)

    def test_success_replaces_complete_record_with_private_permissions(self):
        result = self.save()
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads(self.record.read_text())
        self.assertEqual(saved['admin_password'], 'REDACTED_NEW')
        self.assertEqual(saved['panel'], 'https://example.com/new/')
        self.assertEqual(saved['ssh_port'], 22)
        self.assertEqual(list(self.records.iterdir()), [self.record])
        if os.name != 'nt':
            self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)

    def test_upgrade_without_new_password_keeps_the_saved_login(self):
        del self.receipt['auto']['admin_password']
        result = self.save()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.record.read_text())['admin_password'], 'REDACTED_OLD')

    def test_invalid_old_json_is_preserved_with_private_new_receipt(self):
        old = '{REDACTED'
        self.record.write_text(old)
        result = self.save()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'SAVED', result.stdout)
        self.assertEqual(self.record.read_text(), old)
        self.recovered()

    def test_non_object_old_record_is_not_replaced_by_an_empty_array(self):
        for value in ([], None, 'REDACTED', 42):
            with self.subTest(kind=type(value).__name__):
                for file in self.records.glob('.deploy-receipt.*'):
                    file.unlink()
                old = json.dumps(value)
                self.record.write_text(old)
                result = self.save()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.record.read_text(), old)
                self.recovered()

    def test_invalid_auto_shape_does_not_overwrite_old_record(self):
        self.receipt['auto'] = []
        result = self.save()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.record.read_text()), self.old)
        self.recovered()

    def test_rename_failure_preserves_old_record_and_new_receipt(self):
        result = self.save('mv() { return 73; }')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'SAVED', result.stdout)
        self.assertEqual(json.loads(self.record.read_text()), self.old)
        self.recovered()

    def test_write_failure_cannot_truncate_the_old_record(self):
        result = self.save('printf() { case "${2:-}" in *REDACTED_NEW*) return 73;; esac; builtin printf "$@"; }')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'SAVED', result.stdout)
        self.assertEqual(json.loads(self.record.read_text()), self.old)
        self.assertEqual(list(self.records.iterdir()), [self.record])

    def test_no_temporary_file_can_be_created(self):
        result = self.save('mktemp() { return 73; }')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.record.read_text()), self.old)
        self.assertEqual(list(self.records.iterdir()), [self.record])

    def test_existing_directory_is_not_treated_as_a_successful_destination(self):
        self.record.unlink()
        self.record.mkdir()
        result = self.save()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.record.is_dir())
        self.assertEqual(list(self.record.iterdir()), [])
        self.recovered()


if __name__ == '__main__':
    unittest.main()
