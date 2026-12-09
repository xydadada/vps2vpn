"""#430 stability: core crash counting (NRestarts), its alert and health check, bounded journald, the soak tool.
python -m unittest tests.test_stability_430 -v
"""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests import test_unit as tu  # noqa: F401 - sets VPS2VPN_ROOT / dev mode first
from tests.test_deploy import TEST_BASH, _posix
from tests.test_deploy_review_install import InstallReviewBase
from vps2vpn import cores, doctor, jobs, notify, restarts

_spec = importlib.util.spec_from_file_location(
    'vps2vpn_soak_tool', os.path.join(os.path.dirname(__file__), '..', 'tools', 'soak.py'))
soak = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(soak)

SHOW = ('Id=vps2vpn-xray.service\nNRestarts=4\n\n'
        'Id=vps2vpn-hysteria.service\nNRestarts=0\n\n'
        'Id=vps2vpn-tuic.service\nNRestarts=\n')


class RestartCounting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(restarts, 'state_file', lambda: os.path.join(self.tmp, 'core-restarts.json'))
        p.start()
        self.addCleanup(p.stop)

    def test_parse_show_blocks(self):
        props = restarts.parse_show(SHOW)
        self.assertEqual(props['vps2vpn-xray']['NRestarts'], '4')
        self.assertEqual(props['vps2vpn-hysteria']['NRestarts'], '0')
        self.assertEqual(props['vps2vpn-tuic']['NRestarts'], '')
        self.assertEqual(restarts.parse_show(''), {})

    def test_counts_one_call_and_old_systemd(self):
        r = mock.Mock(returncode=0, stdout=SHOW)
        with mock.patch.object(restarts.paths, 'LIVE', True), mock.patch.object(restarts.system, 'run', return_value=r) as run:
            got = restarts.counts([cores.XRAY_UNIT, cores.HY2_UNIT, cores.TUIC_UNIT])
        self.assertEqual(run.call_count, 1)
        self.assertEqual(got, {cores.XRAY_UNIT: 4, cores.HY2_UNIT: 0, cores.TUIC_UNIT: None})
        with mock.patch.object(restarts.paths, 'LIVE', True), \
                mock.patch.object(restarts.system, 'run', return_value=mock.Mock(returncode=1, stdout='')):
            self.assertEqual(restarts.counts(['vps2vpn-xray']), {'vps2vpn-xray': None})

    def test_record_first_reading_growth_and_reset(self):
        st = {}
        # first reading ever: restarts at an unknown time are not counted as recent
        self.assertTrue(restarts.record(st, {'u': 7}, 1000))
        self.assertEqual(restarts.recent(st, 'u', 1000), 0)
        self.assertFalse(restarts.record(st, {'u': 7}, 1060))
        restarts.record(st, {'u': 9}, 1120)          # two crashes
        self.assertEqual(restarts.recent(st, 'u', 1120), 2)
        # our own `systemctl restart` (apply, watchdog) sets it back to 0: no crash
        restarts.record(st, {'u': 0}, 1180)
        self.assertEqual(restarts.recent(st, 'u', 1180), 2)
        restarts.record(st, {'u': 1}, 1240)          # one crash after that
        self.assertEqual(restarts.recent(st, 'u', 1240), 3)
        # an hour later they are gone
        restarts.record(st, {'u': 1}, 1240 + restarts.WINDOW)
        self.assertEqual(restarts.recent(st, 'u', 1240 + restarts.WINDOW), 0)
        restarts.record(st, {'u': None}, 9999)       # unknown: nothing changes
        self.assertEqual(st['u']['last'], 1)

    def test_save_load_and_garbage(self):
        st = {}
        restarts.record(st, {'u': 1}, 10)
        restarts.record(st, {'u': 3}, 20)
        restarts.save(st)
        self.assertEqual(restarts.load(), st)
        with open(restarts.state_file(), 'w') as f:
            f.write('{"u": {"last": true, "events": [1, "x", false, 2.5]}, "v": 3}')
        self.assertEqual(restarts.load(), {'u': {'last': None, 'events': [1, 2.5]}})
        with open(restarts.state_file(), 'w') as f:
            f.write('not json')
        self.assertEqual(restarts.load(), {})

    def _crash_check(self, counts_seq, s=None):
        s = s or {'reality_enabled': True, 'hy2_enabled': False, 'tuic_enabled': False}
        sent = []
        with mock.patch.object(notify, 'send', side_effect=lambda text, **kw: sent.append((text, kw))), \
                mock.patch.object(jobs, 'log'):
            for i, n in enumerate(counts_seq):
                with mock.patch.object(restarts, 'counts', return_value={cores.XRAY_UNIT: n}):
                    jobs.crash_check(s, now=1000 + 60 * i)
        return sent

    def test_alert_after_three_crashes_in_an_hour(self):
        sent = self._crash_check([0, 1, 2, 3])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1]['key'], 'crash-' + cores.XRAY_UNIT)
        self.assertIn(cores.XRAY_UNIT, sent[0][0])

    def test_no_alert_for_two_crashes_or_our_restarts(self):
        self.assertEqual(self._crash_check([0, 1, 0, 1]), [])     # resets in between are our own restarts
        os.remove(restarts.state_file())
        self.assertEqual(self._crash_check([5, 5, 5]), [])

    def test_disabled_cores_not_read(self):
        with mock.patch.object(restarts, 'counts') as counts:
            jobs.crash_check({'reality_enabled': False, 'hy2_enabled': False, 'tuic_enabled': False})
        counts.assert_not_called()

    def test_doctor_check(self):
        s = {'reality_enabled': True, 'hy2_enabled': True, 'tuic_enabled': False}
        self.assertEqual(doctor.core_restarts(s), [])           # nothing recorded yet: nothing to say
        st = {cores.XRAY_UNIT: {'last': 3, 'events': [990, 995, 999]},
              cores.HY2_UNIT: {'last': 0, 'events': []}}
        restarts.save(st)
        r = doctor.core_restarts(s, now=1000)
        self.assertEqual(len(r), 1)
        self.assertIs(r[0]['ok'], False)
        self.assertIn('xray 3, hysteria 0', r[0]['detail'])
        self.assertIn('journalctl -u %s' % cores.XRAY_UNIT, r[0]['fix'])
        zh = doctor.localized(r, 'zh')[0]
        self.assertIn('xray 3', zh['detail'])
        self.assertIs(doctor.core_restarts(s, now=1000 + restarts.WINDOW)[0]['ok'], True)


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class BoundedJournal(InstallReviewBase):
    def setUp(self):
        super().setUp()
        self.etc = os.path.join(self.tmp, 'etc-systemd')
        os.makedirs(self.etc)
        self.stub('systemctl', 'echo "$@" >> "$TMPD/systemctl.log"\n')
        self.stub('df', 'printf "Filesystem 1048576-blocks Used Available Capacity Mounted\\n/dev/x %s 1 1 1%% /\\n" '
                        '"${DF_MB:-20480}"\n')

    def env(self):
        return 'SYSTEMD_ETC="%s"\nSYSTEMD_RUN="$TMPD/run"\nSYSTEMD_LIB="$TMPD/lib"\n' % _posix(self.etc)

    def dropin(self):
        return os.path.join(self.etc, 'journald.conf.d', 'vps2vpn.conf')

    def restarts(self):
        try:
            with open(os.path.join(self.tmp, 'systemctl.log')) as f:
                return f.read().count('restart systemd-journald')
        except OSError:
            return 0

    def test_limit_from_disk_size(self):
        for disk, want in ((2048, 102), (10240, 500), (100000, 500), (400, 50)):
            with self.subTest(disk=disk):
                r = self.bash('journald_max_mb %d\n' % disk)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(int(r.stdout), want)
        r = self.bash('journald_max_mb\n', DF_MB='4096')
        self.assertEqual(int(r.stdout), 204)

    def test_writes_dropin_once_and_uninstall_removes_it(self):
        r = self.bash(self.env() + 'bound_journal\nbound_journal\n', DF_MB='4096')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.dropin()) as f:
            text = f.read()
        self.assertIn('[Journal]\nSystemMaxUse=204M\n', text)
        self.assertEqual(self.restarts(), 1)          # the second run changed nothing
        r = self.bash(self.env() + 'unbound_journal\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.dropin()))
        self.assertEqual(self.restarts(), 2)

    def test_owner_limit_wins(self):
        for where in ('journald.conf', 'journald.conf.d/50-mine.conf'):
            with self.subTest(where):
                shutil.rmtree(self.etc)
                os.makedirs(os.path.join(self.etc, 'journald.conf.d'))
                with open(self.dropin(), 'w') as f:
                    f.write('[Journal]\nSystemMaxUse=100M\n')         # ours, from an earlier install
                with open(os.path.join(self.etc, where), 'w') as f:
                    f.write('[Journal]\n  SystemMaxUse = 2G\n')
                r = self.bash(self.env() + 'bound_journal\n')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse(os.path.exists(self.dropin()))

    def test_commented_default_is_not_a_limit(self):
        with open(os.path.join(self.etc, 'journald.conf'), 'w') as f:
            f.write('[Journal]\n#SystemMaxUse=\n')
        r = self.bash(self.env() + 'bound_journal\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(self.dropin()))

    def test_everything_failing_does_not_stop_install(self):
        for name in ('systemctl', 'df', 'awk', 'mkdir', 'rmdir', 'grep', 'cat'):
            self.stub(name, 'exit 1\n')
        r = self.bash(self.env() + 'bound_journal\nunbound_journal\necho FINE\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('FINE', r.stdout)
        r = self.bash('SYSTEMD_ETC="$TMPD/none"\nbound_journal\nunbound_journal\necho FINE\n')
        self.assertIn('FINE', r.stdout)

    def test_install_and_uninstall_call_it(self):
        with open(os.path.join(os.path.dirname(__file__), '..', 'install.sh'), encoding='utf-8') as f:
            text = f.read()
        prep = text[text.index('prepare_system() {'):]
        self.assertIn('bound_journal', prep[:prep.index('\n}\n')])
        un = text[text.index('do_uninstall() {'):]
        self.assertIn('unbound_journal', un[:un.index('\n}\n')])


class SoakTool(unittest.TestCase):
    def test_parse_show_and_disk_usage(self):
        props = soak.parse_show('Id=vps2vpn.service\nMainPID=123\nNRestarts=2\n\nId=vps2vpn-tuic.service\nMainPID=0\n')
        self.assertEqual(props['vps2vpn']['MainPID'], '123')
        self.assertEqual(props['vps2vpn-tuic']['MainPID'], '0')
        self.assertEqual(soak.parse_disk_usage('Archived and active journals take up 56.0M in the file system.'),
                         int(56.0 * (1 << 20)))
        self.assertEqual(soak.parse_disk_usage('Archived and active journals take up 1.5G in the file system.'),
                         int(1.5 * (1 << 30)))
        self.assertEqual(soak.parse_disk_usage('Archived and active journals take up 512B in the file system.'), 512)
        self.assertIsNone(soak.parse_disk_usage('No journal files were found.'))

    def test_proc_sample(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, '42', 'fd'))
        for n in ('0', '1', '2'):
            open(os.path.join(tmp, '42', 'fd', n), 'w').close()
        with open(os.path.join(tmp, '42', 'status'), 'w') as f:
            f.write('Name:\tx\nVmRSS:\t  2048 kB\nThreads:\t3\n')
        self.assertEqual(soak.proc_sample(42, tmp), (2048 * 1024, 3))
        self.assertEqual(soak.proc_sample(43, tmp), (None, None))

    def test_only_grew_and_summary(self):
        rows = [{'time': 0, 'xray_fds': 10, 'xray_rss': 100, 'wal_bytes': 5, 'tuic_rss': '', 'db_bytes': 7},
                {'time': 1800, 'xray_fds': 12, 'xray_rss': 90, 'wal_bytes': 5, 'tuic_rss': '', 'db_bytes': 7},
                {'time': 3600, 'xray_fds': 12, 'xray_rss': 120, 'wal_bytes': 0, 'tuic_rss': None, 'db_bytes': 7},
                {'time': 7200, 'xray_fds': 15, 'xray_rss': 130, 'wal_bytes': 4, 'tuic_rss': '', 'db_bytes': 7}]
        self.assertEqual(soak.only_grew(rows), [('xray_fds', 10.0, 15.0)])
        self.assertEqual(soak.only_grew(rows[:2]), [])        # too few readings to say
        text = soak.summary(rows)
        self.assertIn('4 samples over 2.0 hours', text)
        self.assertIn('xray_fds', text)
        self.assertIn('+5', text)
        self.assertIn('Nothing only grew', soak.summary(rows[:1]))

    def test_columns_cover_units(self):
        cols = soak.columns()
        for short, _ in soak.UNITS:
            self.assertIn('%s_restarts' % short, cols)
        self.assertEqual(len(cols), len(set(cols)))
        json.dumps(cols)


if __name__ == '__main__':
    unittest.main()
