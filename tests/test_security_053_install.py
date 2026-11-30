"""0.2.53 security review: install.sh supply chain.
python -m unittest tests.test_security_053_install -v

- Xray and Hysteria are pinned by SHA-256 in install.sh (like sing-box): a replaced release asset whose own checksum
  file was replaced with it is refused
- a release that cannot be downloaded with its checksum installs nothing unless V2V_ALLOW_UNVERIFIED=1
  (the bash-run cases for that are in tests/test_deploy.py, class Installer)
"""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.test_deploy import CURL_STUB, INSTALL_SH, TEST_BASH, _posix


def _text():
    with open(INSTALL_SH, encoding='utf-8') as f:
        return f.read()


class Pins(unittest.TestCase):
    def test_every_core_is_pinned(self):
        s = _text()
        for name in ('XRAY_SHA256_amd64', 'XRAY_SHA256_arm64', 'HYSTERIA_SHA256_amd64', 'HYSTERIA_SHA256_arm64',
                     'SINGBOX_SHA256_amd64', 'SINGBOX_SHA256_arm64'):
            with self.subTest(name=name):
                self.assertRegex(s, r'(?m)^%s="[0-9a-f]{64}"$' % name)
                self.assertIn('"$%s"' % name, s)          # and used, not only defined

    def test_fallbacks_need_an_explicit_opt_in(self):
        s = _text()
        body = s[s.index('fetch_panel_code() {'):]
        body = body[:body.index('\n}\n')]
        gate = body.index('V2V_ALLOW_UNVERIFIED:-}" != 1')
        self.assertLess(gate, body.index('archive/refs/tags/'))
        self.assertLess(gate, body.index('archive/refs/heads/main'))
        self.assertIn('无法下载带校验的 vps2vpn', body)


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class PinDecides(unittest.TestCase):
    """A fake Xray / Hysteria whose release checksum file agrees with it is still refused: the pin decides."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fix = os.path.join(self.tmp, 'fix')
        self.files = os.path.join(self.fix, 'files')
        self.stubs = os.path.join(self.tmp, 'stubs')
        for d in (self.files, self.stubs):
            os.makedirs(d)
        with open(os.path.join(self.stubs, 'curl'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(CURL_STUB)
        os.chmod(os.path.join(self.stubs, 'curl'), 0o755)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, name, data):
        with open(os.path.join(self.files, name), 'wb') as f:
            f.write(data)

    def run_cores(self, setup, arch='amd64'):
        xray_asset = 'Xray-linux-64.zip' if arch == 'amd64' else 'Xray-linux-arm64-v8a.zip'
        hy_asset = 'hysteria-linux-%s' % arch
        script = ('export PATH="$STUBS:$PATH"\nsource "$INSTALL"\nset -euo pipefail\n'
                  'LIB="$ROOTDIR/lib"; XRAY_ASSET=%s; HY_ASSET=%s; SB_ARCH=%s\n'
                  % (xray_asset, hy_asset, arch) + setup + '\ninstall_cores\necho CORES-INSTALLED\n')
        env = dict(os.environ, FIX=_posix(self.fix), STUBS=_posix(self.stubs), INSTALL=_posix(INSTALL_SH),
                   ROOTDIR=_posix(os.path.join(self.tmp, 'root')))
        p = subprocess.run([TEST_BASH, '-c', script], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=60)
        return p.returncode, p.stdout.decode('utf-8', 'replace')

    def test_replaced_xray_with_matching_dgst_is_refused(self):
        for arch, asset in (('amd64', 'Xray-linux-64.zip'), ('arm64', 'Xray-linux-arm64-v8a.zip')):
            with self.subTest(arch=arch):
                fake = ('not the real xray ' + arch).encode()
                self.put(asset, fake)
                self.put(asset + '.dgst', ('SHA2-256= %s\n' % hashlib.sha256(fake).hexdigest()).encode())
                rc, out = self.run_cores('', arch=arch)
                self.assertNotEqual(rc, 0, out)
                self.assertIn('Xray checksum mismatch', out)
                self.assertIn('pinned', out)
                self.assertNotIn('CORES-INSTALLED', out)
                self.assertFalse(os.path.exists(os.path.join(self.tmp, 'root', 'lib', 'xray')))

    def test_replaced_hysteria_with_matching_hashes_is_refused(self):
        for arch, asset in (('amd64', 'hysteria-linux-amd64'), ('arm64', 'hysteria-linux-arm64')):
            with self.subTest(arch=arch):
                fake = ('not the real hysteria ' + arch).encode()
                self.put(asset, fake)
                self.put('hashes.txt', ('%s  build/%s\n' % (hashlib.sha256(fake).hexdigest(), asset)).encode())
                # Xray already installed at this version, so only Hysteria is fetched
                rc, out = self.run_cores('mkdir -p "$LIB"; printf "#!/bin/sh\\n" > "$LIB/xray"; chmod +x "$LIB/xray"; '
                                         'echo "$XRAY_VERSION" > "$LIB/.xray-version"', arch=arch)
                self.assertNotEqual(rc, 0, out)
                self.assertIn('Hysteria checksum mismatch', out)
                self.assertNotIn('CORES-INSTALLED', out)
                self.assertFalse(os.path.exists(os.path.join(self.tmp, 'root', 'lib', 'hysteria')))

    def test_pins_match_the_versions_they_belong_to(self):
        # bumping a version without its pins would fail every install: keep them next to each other
        s = _text()
        for ver, pin in (('XRAY_VERSION', 'XRAY_SHA256_amd64'), ('HYSTERIA_VERSION', 'HYSTERIA_SHA256_amd64')):
            self.assertLess(abs(s.index('\n%s=' % ver) - s.index('\n%s=' % pin)), 1200)
        self.assertTrue(re.search(r'Bumping XRAY_VERSION / HYSTERIA_VERSION means updating', s))


if __name__ == '__main__':
    unittest.main()
