"""#429: low-RAM VPS core GOMEMLIMIT auto-tuning, OOM priority, and swap advisory:
python -m unittest tests.test_core_memlimits -v
"""
import os
import unittest
from unittest import mock

from tests import test_unit as tu  # noqa: F401 - sets VPS2VPN_ROOT / dev mode first
from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix
from tests.test_deploy_review_install import InstallReviewBase
from vps2vpn import doctor, system


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class InstallCoreMemLimits(InstallReviewBase):
    def _mem(self, meminfo_kb=None, cgv2=None, cgv1=None):
        env_lines = []
        if meminfo_kb is not None:
            p = self.write('meminfo', 'MemTotal:       %d kB\nMemFree:        65536 kB\n' % meminfo_kb)
            env_lines.append('PROC_MEMINFO="%s"' % _posix(p))
        else:
            env_lines.append('PROC_MEMINFO="$TMPD/no-meminfo"')
        if cgv2 is not None:
            p = self.write('cgv2', str(cgv2) + '\n')
            env_lines.append('CGROUP_MEM_V2="%s"' % _posix(p))
        else:
            env_lines.append('CGROUP_MEM_V2="$TMPD/no-cgv2"')
        if cgv1 is not None:
            p = self.write('cgv1', str(cgv1) + '\n')
            env_lines.append('CGROUP_MEM_V1="%s"' % _posix(p))
        else:
            env_lines.append('CGROUP_MEM_V1="$TMPD/no-cgv1"')
        return '\n'.join(env_lines) + '\n'

    def test_mem_total_mb_reads_meminfo_and_cgroup_caps(self):
        cases = [
            ('512mb host', 512 * 1024, None, None, '512'),
            ('1gb host', 1024 * 1024, None, None, '1024'),
            ('cgroup v2 caps big host', 8192 * 1024, 512 * 1024 * 1024, None, '512'),
            ('cgroup v2 max ignored', 2048 * 1024, 'max', None, '2048'),
            ('cgroup v1 caps big host', 4096 * 1024, None, 768 * 1024 * 1024, '768'),
            ('cgroup v1 huge sentinel ignored', 2048 * 1024, None, '9223372036854771712', '2048'),
            ('missing meminfo defaults to 1024', None, None, None, '1024'),
            ('floor at 64mb', 32 * 1024, None, None, '64'),
        ]
        for label, kb, v2, v1, want in cases:
            with self.subTest(label):
                r = self.bash(self._mem(kb, v2, v1) + 'mem_total_mb\n')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), want)

    def test_mem_total_mb_survives_failing_awk_under_set_e(self):
        self.stub('awk', 'exit 1\n')
        r = self.bash(self._mem(512 * 1024, 512 * 1024 * 1024, None) + 'mem_total_mb\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '1024')

    def test_core_mem_limit_tiers_and_caps(self):
        cases = [
            (512, (128, 128, 96)),
            (1024, (256, 256, 192)),
            (2048, (512, 512, 384)),
            (4096, (1228, 1228, 819)),
            (16384, (2048, 2048, 1536)),
        ]
        for ram, want in cases:
            with self.subTest(ram=ram):
                r = self.bash(
                    'echo "$(core_mem_limit_mb xray %d) $(core_mem_limit_mb hysteria %d) $(core_mem_limit_mb tuic %d)"\n'
                    % (ram, ram, ram)
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                got = tuple(int(x) for x in r.stdout.strip().split())
                self.assertEqual(got, want)
                self.assertLess(sum(got), ram)

    def test_core_oom_adjust_respects_container_permission(self):
        writable = self.write('oom_ok', '0\n')
        r = self.bash('PROC_OOM_ADJ="%s"\ncore_oom_adjust\n' % _posix(writable))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), 'OOMScoreAdjust=-200')

        # Unwritable path simulates an unprivileged container refusing negative oom_score_adj
        denied = os.path.join(self.tmp, 'no-such-dir', 'oom_score_adj')
        r = self.bash('PROC_OOM_ADJ="%s"\ncore_oom_adjust\necho OK\n' % _posix(denied))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), 'OK')

    def test_units_include_gomemlimit_overrides_and_oom_priority(self):
        with open(INSTALL_SH, encoding='utf-8') as f:
            src = f.read()
        units = src[src.index('install_units() {'):src.index('unit_for_process() {')]
        panel = units[units.index('vps2vpn.service'):units.index('vps2vpn-xray.service')]
        xray = units[units.index('vps2vpn-xray.service'):units.index('vps2vpn-hysteria.service')]
        hy2 = units[units.index('vps2vpn-hysteria.service'):units.index('vps2vpn-tuic.service')]
        tuic = units[units.index('vps2vpn-tuic.service'):]

        # Panel yields first under OOM so live VPN tunnels keep running
        self.assertIn('OOMScoreAdjust=200', panel)
        self.assertIn('EnvironmentFile=-$ETC/memlimit.env', panel)

        for name, block, var in (('xray', xray, 'XRAY_MEM'), ('hysteria', hy2, 'HY2_MEM'), ('tuic', tuic, 'TUIC_MEM')):
            with self.subTest(core=name):
                lim_line = 'Environment=GOMEMLIMIT=${%s}MiB' % var
                global_override = 'EnvironmentFile=-$ETC/memlimit.env'
                core_override = 'EnvironmentFile=-$ETC/memlimit-%s.env' % name
                self.assertIn(lim_line, block)
                self.assertIn(global_override, block)
                self.assertIn(core_override, block)
                self.assertIn('$CORE_OOM', block)
                # EnvironmentFile must appear after Environment=GOMEMLIMIT so admin overrides win
                self.assertLess(block.index(lim_line), block.index(global_override))
                self.assertLess(block.index(global_override), block.index(core_override))


class DoctorLowMemSwapCheck(unittest.TestCase):
    def test_low_ram_without_swap_reports_neutral_advisory(self):
        with mock.patch.object(system, 'mem_total_mb', return_value=512), \
                mock.patch.object(doctor, '_swap_total_kb', return_value=0), \
                mock.patch.object(system, 'health', return_value={'mem_total': 512 << 20, 'mem_used': 200 << 20}):
            res = doctor.resources()
        swap = [r for r in res if r['id'] == 'swap']
        self.assertEqual(len(swap), 1)
        self.assertIsNone(swap[0]['ok'])
        self.assertEqual(swap[0]['key'], 'low_mem_no_swap')
        self.assertEqual(doctor.check_state(swap[0]), 'skipped')
        self.assertTrue(doctor.report_text(res).endswith('\nAll good.'))
        zh = doctor.localized(swap, 'zh')[0]
        self.assertIn('512 MB', zh['detail'])
        self.assertIn('swap', zh['detail'])

    def test_suppressed_when_swap_present_or_ram_at_least_1gb(self):
        for mem_mb, swap_kb in ((512, 524288), (1024, 0), (2048, 0)):
            with self.subTest(mem_mb=mem_mb, swap_kb=swap_kb):
                with mock.patch.object(system, 'mem_total_mb', return_value=mem_mb), \
                        mock.patch.object(doctor, '_swap_total_kb', return_value=swap_kb), \
                        mock.patch.object(system, 'health', return_value={'mem_total': mem_mb << 20, 'mem_used': 200 << 20}):
                    res = doctor.resources()
                self.assertEqual([r for r in res if r['id'] == 'swap'], [])


if __name__ == '__main__':
    unittest.main()
