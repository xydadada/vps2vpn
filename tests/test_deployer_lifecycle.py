"""Exercise the production PowerShell control flow with process and UI substitutes."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


POWERSHELL = os.environ.get('V2V_TEST_PWSH') or shutil.which('pwsh') or shutil.which('powershell')
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(POWERSHELL, 'needs PowerShell for isolated AST lifecycle tests')
class DeployerLifecycle(unittest.TestCase):
    def invoke(self, headless=False, expired=False):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory) / 'work'
            work.mkdir()
            trace = Path(directory) / 'waits.txt'
            args = [POWERSHELL, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-File', str(ROOT / 'tests/deployer_lifecycle_test.ps1'),
                    '-DeployerPath', str(ROOT / 'deploy/deploy.ps1'), '-WorkDirectory', str(work)]
            if headless:
                args += ['-HeadlessScenario', '-TracePath', str(trace)]
            if expired:
                args += ['-ExpiredHeadlessScenario']
            result = subprocess.run(args, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 2 if expired else 0,
                             (result.stdout + result.stderr).decode('utf-8', 'replace'))
            return result.stdout.decode('utf-8', 'replace'), trace.read_text() if trace.exists() else ''

    def test_gui_and_process_lifecycle(self):
        output, _ = self.invoke()
        self.assertIn('16 passed; 0 failed', output)

    def test_actual_headless_branch_uses_one_budget_for_both_usernames(self):
        _, trace = self.invoke(headless=True)
        self.assertEqual(trace.splitlines(), ['58766', '58766'])

    def test_actual_headless_branch_does_not_retry_an_expired_probe(self):
        _, trace = self.invoke(headless=True, expired=True)
        self.assertEqual(trace.splitlines(), ['0'])


if __name__ == '__main__':
    unittest.main()
