"""After an upgrade only the cores that changed restart (2026-12-06).

install.sh used to end every upgrade with `vps2vpn apply --force`, which restarted all three cores and cut off
everyone online even when an upgrade changed nothing they use. Now it passes `--restart` with the cores whose
program or systemd unit it replaced; apply restarts those, the ones whose generated config changed and any that
is down. A reinstall of the same version (a repair) and an unknown previous version still restart everything.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.test_deploy import INSTALL_SH, TEST_BASH, _posix
from tests.test_detours_1203 import LiveCores, mk
from vps2vpn import __main__ as cli
from vps2vpn import cores, db


class ApplyAlso(LiveCores):
    def setUp(self):
        super().setUp()
        db.set_settings(setup_done=True, reality_enabled=True, hy2_enabled=False, tuic_enabled=True)
        self.running = {cores.XRAY_UNIT, cores.TUIC_UNIT}
        self.a = mk('a')
        cores.apply(force=True)          # configs on disk as the running cores loaded them
        self.calls[:] = []

    def test_nothing_changed_nothing_restarts(self):
        cores.apply(also=[])
        self.assertEqual(self.restarted(), [])

    def test_only_the_named_core_restarts(self):
        cores.apply(also=[cores.TUIC_UNIT])
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])

    def test_a_switched_off_core_is_not_started(self):
        db.set_settings(tuic_enabled=False)
        self.calls[:] = []
        cores.apply(also=[cores.TUIC_UNIT])
        self.assertNotIn(cores.TUIC_UNIT, self.restarted())
        self.assertIn(('disable', '--now', cores.TUIC_UNIT), self.calls)

    def test_a_changed_config_still_restarts_its_core(self):
        db.set_settings(hy2_enabled=True)
        self.calls[:] = []
        cores.apply(also=[])
        self.assertEqual(self.restarted(), [cores.HY2_UNIT])      # new config, and it was not running

    def test_a_named_tuic_restart_loads_the_waiting_accounts(self):
        self.tuic_online = {'u%d' % self.a['id']}
        mk('new')
        cores.apply()
        self.assertIsNotNone(cores._tuic_wait['since'])           # the new account waits (#355)
        self.calls[:] = []
        cores.apply(also=[cores.TUIC_UNIT])                       # a new sing-box: restarts now anyway
        self.assertEqual(self.restarted(), [cores.TUIC_UNIT])
        self.assertIsNone(cores._tuic_wait['since'])

    def test_force_still_restarts_everything(self):
        cores.apply(force=True)
        self.assertEqual(sorted(self.restarted()), sorted([cores.XRAY_UNIT, cores.TUIC_UNIT]))


class UpgradeAsksForARepair(LiveCores):
    def run_start(self, reinstall):
        from vps2vpn import VERSION, jobs, upgrade
        nxt = '.'.join(VERSION.split('.')[:-1] + [str(int(VERSION.split('.')[-1]) + 1)])
        upgrade.save(latest=nxt, tag='v' + nxt, checked_at=int(__import__('time').time()))
        calls = []
        with mock.patch.multiple(upgrade.paths, LIVE=True), \
                mock.patch.object(upgrade.shutil, 'which', return_value='/usr/bin/systemd-run'), \
                mock.patch.object(upgrade, 'prepare', return_value='/w/src/install.sh'), \
                mock.patch.object(jobs, 'backup', return_value='b.json'), \
                mock.patch.object(upgrade.system, 'run', side_effect=lambda cmd, **k: calls.append(cmd) or
                                  mock.Mock(returncode=0, stdout='', stderr='')):
            self.assertEqual(upgrade.start({}, log=lambda *_: None, reinstall=reinstall), (True, 'started'))
        upgrade.save(running=None)
        return calls[0]

    def test_only_a_repair_restarts_every_core(self):
        self.assertIn('--setenv=V2V_RESTART_ALL=1', self.run_start(True))
        self.assertNotIn('--setenv=V2V_RESTART_ALL=1', self.run_start(False))


class ApplyCommand(unittest.TestCase):
    def run_cli(self, *args):
        seen = []
        with mock.patch.object(cores, 'apply', lambda force=False, also=(): seen.append((force, list(also))) or []), \
                mock.patch('sys.argv', ['vps2vpn', 'apply'] + list(args)), mock.patch('builtins.print'):
            cli.main()
        return seen

    def test_names(self):
        self.assertEqual(self.run_cli('--restart', ' xray tuic'), [(False, [cores.XRAY_UNIT, cores.TUIC_UNIT])])
        self.assertEqual(self.run_cli('--restart', 'hysteria,vps2vpn-tuic'), [(False, [cores.HY2_UNIT, cores.TUIC_UNIT])])
        self.assertEqual(self.run_cli('--restart', ''), [(False, [])])
        self.assertEqual(self.run_cli('--restart', 'Xray,TUIC'), [(False, [cores.XRAY_UNIT, cores.TUIC_UNIT])])
        self.assertEqual(self.run_cli('--force'), [(True, [])])

    def test_unknown_core_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.run_cli('--restart', 'xray nginx')
        self.assertIn('vps2vpn-nginx', str(e.exception.code))


@unittest.skipUnless(TEST_BASH, 'needs bash (on Windows set V2V_TEST_BASH to Git bash)')
class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stubs = os.path.join(self.tmp, 'stubs')
        os.makedirs(self.stubs)

    def stub(self, name, body):
        with open(os.path.join(self.stubs, name), 'w', encoding='utf-8', newline='\n') as f:
            f.write('#!/bin/sh\n' + body)
        os.chmod(os.path.join(self.stubs, name), 0o755)

    def bash(self, script):
        env = dict(os.environ, STUBS=_posix(self.stubs), INSTALL=_posix(INSTALL_SH), T=_posix(self.tmp))
        p = subprocess.run([TEST_BASH, '-c', 'export PATH="$STUBS:$PATH"\nsource "$INSTALL"\nset -euo pipefail\n'
                            + script], env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def apply_args(self, prev, new, restart, extra=''):
        """The `vps2vpn apply` arguments do_install ends an install with."""
        # the python stub: `-m vps2vpn init` prints the result line, `-c <reads setup_done>` says 1 after reading
        # its input like python does (exiting first made printf in that pipe die of SIGPIPE: setup_done 0, no apply)
        self.stub('fakepy', 'case "$*" in *apply*) echo "$@" >> "$T/applied" ;; *setup_done*) cat >/dev/null; echo 1 ;; '
                            '*init*) echo \'{"setup_done": true}\' ;; esac\nexit 0\n')
        self.stub('systemctl', 'case "$1" in show) echo active ;; esac\nexit 0\n')
        self.bash('LIB="$T/lib"; PY="$STUBS/fakepy"; SNAPSHOT=""\n'
                  'for f in keep_going_if_cut_off need_root need_running_systemd detect_arch install_packages prepare_system stage_app snapshot_before_upgrade '
                  'install_cores install_units show_result; do eval "$f() { :; }"; done\n'
                  'install_app() { PREV_VERSION=%s; NEW_VERSION=%s; RESTART_CORES=%s; }\n'
                  'sleep() { :; }\npanel_up() { return 0; }\n%s\ndo_install\n' % (prev, new, restart, extra))
        with open(os.path.join(self.tmp, 'applied')) as f:
            return f.read().split('vps2vpn', 1)[1].split()

    def test_an_upgrade_restarts_only_what_it_replaced(self):
        self.assertEqual(self.apply_args('0.2.56', '0.2.57', '" tuic"'), ['apply', '--restart', 'tuic'])
        os.remove(os.path.join(self.tmp, 'applied'))
        self.assertEqual(self.apply_args('0.2.56', '0.2.57', '""'), ['apply', '--restart'])

    def test_a_reinstall_or_an_unknown_version_restarts_everything(self):
        self.assertEqual(self.apply_args('0.2.57', '0.2.57', '""'), ['apply', '--force'])
        os.remove(os.path.join(self.tmp, 'applied'))
        self.assertEqual(self.apply_args('""', '0.2.57', '""'), ['apply', '--force'])

    def test_a_new_certificate_or_tuning_restarts_everything(self):
        # init (or the restarted panel) wrote a new certificate or kernel tuning: the cores read those only at start
        changes = 'core_inputs() { echo x >> "$T/reads"; wc -l < "$T/reads"; }'
        self.assertEqual(self.apply_args('0.2.56', '0.2.57', '""', changes), ['apply', '--force'])
        os.remove(os.path.join(self.tmp, 'applied'))
        same = 'core_inputs() { echo same; }'
        self.assertEqual(self.apply_args('0.2.56', '0.2.57', '""', same), ['apply', '--restart'])
        os.remove(os.path.join(self.tmp, 'applied'))
        broken = 'core_inputs() { return 1; }'                   # cannot tell: restart
        self.assertEqual(self.apply_args('0.2.56', '0.2.57', '""', broken), ['apply', '--force'])

    def test_a_repair_reinstall_restarts_everything(self):
        self.assertEqual(self.apply_args('0.2.56', '0.2.57', '""', 'export V2V_RESTART_ALL=1'), ['apply', '--force'])

    def test_core_inputs_follow_certificates(self):
        out = self.bash('ETC="$T/etc"; mkdir -p "$ETC/cert"; a=$(core_inputs); echo k > "$ETC/cert/acme.crt"; '
                        'b=$(core_inputs); c=$(core_inputs); [ "$a" != "$b" ] && [ "$b" = "$c" ] && echo DIFFERS\n')
        self.assertEqual(out.strip(), 'DIFFERS')

    def test_changed_unit_files_are_noted(self):
        old, new = os.path.join(self.tmp, 'old'), os.path.join(self.tmp, 'new')
        os.makedirs(old)
        os.makedirs(new)
        for core, before, after in (('xray', 'A\n', 'A\n'), ('hysteria', 'A\n', 'B\n'), ('tuic', '', 'A\n')):
            with open(os.path.join(old, core), 'w') as f:
                f.write(before)                                  # tuic: there was no unit file before
            with open(os.path.join(new, 'vps2vpn-%s.service' % core), 'w') as f:
                f.write(after)
        out = self.bash('RESTART_CORES=""; note_changed_units "$T/old" "$T/new"; echo "[$RESTART_CORES]"\n')
        self.assertEqual(out.strip(), '[ hysteria tuic]')

    def test_settings_systemd_applies_on_reload_restart_nothing(self):
        # 0.2.57 adds StartLimitIntervalSec=0 (and a comment) to every core unit: no reason to cut anyone off
        old, new = os.path.join(self.tmp, 'old'), os.path.join(self.tmp, 'new')
        os.makedirs(old)
        os.makedirs(new)
        for core in ('xray', 'hysteria', 'tuic'):
            with open(os.path.join(old, core), 'w') as f:
                f.write('[Unit]\nDescription=x\n\n[Service]\nExecStart=/bin/true\n')
            with open(os.path.join(new, 'vps2vpn-%s.service' % core), 'w') as f:
                f.write('[Unit]\nDescription=x\n# never give up\nStartLimitIntervalSec=0\n\n[Service]\nExecStart=/bin/true\n')
        out = self.bash('RESTART_CORES=""; note_changed_units "$T/old" "$T/new"; echo "[$RESTART_CORES]"\n')
        self.assertEqual(out.strip(), '[]')

    def test_cores_already_at_their_versions_are_not_noted(self):
        self.stub('curl', 'echo "no download expected: $*" >&2; exit 1\n')
        out = self.bash('LIB="$T/lib"; mkdir -p "$LIB"\n'
                        'for b in xray hysteria sing-box; do printf "#!/bin/sh\\n" > "$LIB/$b"; chmod +x "$LIB/$b"; done\n'
                        'echo "$XRAY_VERSION" > "$LIB/.xray-version"\n'
                        'echo "$HYSTERIA_VERSION" > "$LIB/.hysteria-version"\n'
                        'echo "$SINGBOX_VERSION" > "$LIB/.sing-box-version"\n'
                        'selinux_label() { :; }\nRESTART_CORES=""; install_cores; echo "[$RESTART_CORES]"\n')
        self.assertEqual(out.strip().splitlines()[-1], '[]')


if __name__ == '__main__':
    unittest.main()
