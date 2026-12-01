"""The doctor's per-core open-file / memory sample (#211): read-only /proc counts, one process generation."""
import os
import tempfile
import unittest
from unittest import mock

from vps2vpn import doctor, system


def _fake_proc(root, pid, start=12345, fds=3, limit='1048576', rss_kb=20480, threads=7, name='xray'):
    d = os.path.join(root, str(pid))
    os.makedirs(os.path.join(d, 'fd'), exist_ok=True)
    for i in range(fds):
        open(os.path.join(d, 'fd', str(i)), 'w').close()
    # the name may hold spaces and ')' : the start time is counted from the last ')'
    fields = ['S'] + ['0'] * 18 + [str(start)] + ['0'] * 10
    with open(os.path.join(d, 'stat'), 'w') as f:
        f.write('%d (%s) %s\n' % (pid, name, ' '.join(fields)))
    with open(os.path.join(d, 'limits'), 'w') as f:
        f.write('Limit                     Soft Limit           Hard Limit           Units\n'
                'Max open files            %s              %s              files\n' % (limit, limit))
    with open(os.path.join(d, 'status'), 'w') as f:
        f.write('Name:\t%s\nVmRSS:\t   %d kB\nThreads:\t%d\n' % (name, rss_kb, threads))


class ProcessSample(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_counts(self):
        _fake_proc(self.root, 42, fds=5, rss_kb=2048, threads=9, name='x) y')
        self.assertEqual(system.process_sample(42, self.root),
                         {'fds': 5, 'fd_limit': 1048576, 'rss': 2048 * 1024, 'threads': 9})

    def test_unlimited(self):
        _fake_proc(self.root, 42, limit='unlimited')
        self.assertIsNone(system.process_sample(42, self.root)['fd_limit'])

    def test_gone_or_unreadable(self):
        self.assertIsNone(system.process_sample(99, self.root))
        _fake_proc(self.root, 42)
        os.remove(os.path.join(self.root, '42', 'status'))
        self.assertIsNone(system.process_sample(42, self.root))

    def test_pid_reused_while_reading(self):
        _fake_proc(self.root, 42)
        starts = iter([100, 200])
        with mock.patch.object(system, '_proc_start', lambda pid, proc: next(starts)):
            self.assertIsNone(system.process_sample(42, self.root))


class DoctorCheck(unittest.TestCase):
    S = {'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': False}

    def run_with(self, pids, samples):
        with mock.patch.object(system, 'unit_main_pid', lambda unit: pids.get(unit)), \
                mock.patch.object(system, 'process_sample', lambda pid: samples.get(pid)):
            return doctor.core_processes(self.S)

    def test_ok_near_limit_and_unread(self):
        from vps2vpn import cores
        r = self.run_with({cores.XRAY_UNIT: 10, cores.HY2_UNIT: 11},
                          {10: {'fds': 120, 'fd_limit': 1048576, 'rss': 50 << 20, 'threads': 8}})
        self.assertEqual([(x['id'], x['ok']) for x in r], [('core_xray', True), ('core_hysteria', None)])
        self.assertIn('120 open files', r[0]['detail'])
        self.assertEqual(r[1]['key'], 'core_unread')
        zh = doctor.localized(r, 'zh')
        self.assertEqual(zh[0]['detail'], '打开 120 个文件（上限 1048576），内存 50 MB，8 个线程')

        r = self.run_with({cores.XRAY_UNIT: 10}, {10: {'fds': 900, 'fd_limit': 1024, 'rss': 0, 'threads': 1}})
        self.assertEqual([(x['id'], x['ok']) for x in r], [('core_xray', False)])
        self.assertTrue(r[0]['fix'])

    def test_stopped_core_left_to_the_service_check(self):
        self.assertEqual(self.run_with({}, {}), [])

    def test_disabled_core_not_sampled(self):
        from vps2vpn import cores
        with mock.patch.object(system, 'unit_main_pid', side_effect=AssertionError) as m:
            doctor.core_processes({'reality_enabled': False, 'hy2_enabled': False, 'tuic_enabled': False})
        m.assert_not_called()
        self.assertTrue(cores.TUIC_UNIT)


if __name__ == '__main__':
    unittest.main()
