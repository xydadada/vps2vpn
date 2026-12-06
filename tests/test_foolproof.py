"""Panel upgrades, the health check's repairs and the measured clock: python -m unittest tests.test_foolproof -v"""
import base64
import hashlib
import io
import json
import os
import shutil
import tarfile
import tempfile
import time
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from tests import test_features as tf      # _ed25519_sign: a test release key
from vps2vpn import VERSION, clientsync, doctor, jobs, system, upgrade

SEED = b'\x22' * 32                        # the test release key (the real one only signs in release.yml)
TEST_KEY = tf._ed25519_sign(SEED, b'')[0]


def _sig(name, data, seed=SEED):
    st = clientsync.statement(name, hashlib.sha256(data).hexdigest(), len(data))
    return base64.b64encode(tf._ed25519_sign(seed, st)[1]) + b'\n'


def _assets(tag, names=('', '.sha256', '.sig')):
    return [{'name': 'vps2vpn-%s.tar.gz%s' % (tag, x)} for x in names]


def _bump(v, by=1):
    parts = [int(x) for x in v.split('.')]
    parts[-1] += by
    return '.'.join(map(str, parts))


NEXT = _bump(VERSION)


def _tarball(tag, version=None, extra=None):
    """A release tarball like release.yml makes: everything under vps2vpn-<tag>/."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tf:
        files = {'install.sh': b'#!/bin/bash\necho hi\n',
                 'vps2vpn/__init__.py': ("VERSION = '%s'\n" % (version or tag[1:])).encode()}
        files.update(extra or {})
        for name, data in files.items():
            info = tarfile.TarInfo('vps2vpn-%s/%s' % (tag, name))
            info.size = len(data)
            info.mode = 0o755 if name.endswith('.sh') else 0o644
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _getter(files):
    def get(url, limit, timeout=20, accept=''):
        for suffix, data in files.items():
            if url.endswith(suffix):
                return data
        raise OSError('404 %s' % url)
    return get


class Versions(tu.Base):
    def test_newer_compares_numbers_not_text(self):
        self.assertTrue(upgrade.newer('0.2.10', '0.2.9'))
        self.assertFalse(upgrade.newer('0.2.9', '0.2.10'))
        self.assertFalse(upgrade.newer('', '0.2.9'))
        self.assertTrue(upgrade.newer(NEXT))

    def test_check_records_the_newest_release(self):
        rel = {'tag_name': 'v' + NEXT, 'html_url': 'https://github.com/%s/releases/tag/v%s' % (upgrade.REPO, NEXT),
               'assets': _assets('v' + NEXT)}
        with mock.patch.object(upgrade, '_get', return_value=json.dumps(rel).encode()):
            st = upgrade.check(log=lambda *_: None)
        self.assertEqual((st['latest'], st['tag']), (NEXT, 'v' + NEXT))
        s = upgrade.status()
        self.assertTrue(s['newer'])
        self.assertEqual(s['notes_url'], rel['html_url'])

    def test_check_refuses_odd_tags_and_foreign_links(self):
        for tag in ('latest', 'v1;rm', '', 'v1'):
            with mock.patch.object(upgrade, '_get', return_value=json.dumps({'tag_name': tag}).encode()):
                with self.assertRaises(ValueError):
                    upgrade.check(log=lambda *_: None)
        self.assertTrue(upgrade.load().get('check_error'))
        rel = {'tag_name': 'v' + NEXT, 'html_url': 'https://evil.example/x', 'assets': _assets('v' + NEXT)}
        with mock.patch.object(upgrade, '_get', return_value=json.dumps(rel).encode()):
            st = upgrade.check(log=lambda *_: None)
        self.assertEqual(st['notes_url'], 'https://github.com/%s/releases/latest' % upgrade.REPO)
        self.assertNotIn('check_error', st)

    def test_release_without_its_signed_tarball_is_not_offered(self):
        # the release workflow attaches the files a few minutes after the tag (or failed): wait for them
        upgrade.save(latest=VERSION, tag='v' + VERSION)
        for names in ((), ('', '.sha256'), ('.sig',)):
            rel = {'tag_name': 'v' + NEXT, 'assets': _assets('v' + NEXT, names)}
            with mock.patch.object(upgrade, '_get', return_value=json.dumps(rel).encode()):
                st = upgrade.check(log=lambda *_: None)
            self.assertEqual((st['latest'], st['tag']), (VERSION, 'v' + VERSION))
            self.assertEqual(st['unsigned'], NEXT)
            self.assertFalse(upgrade.status()['newer'])
        rel = {'tag_name': 'v' + NEXT, 'assets': _assets('v' + NEXT)}
        with mock.patch.object(upgrade, '_get', return_value=json.dumps(rel).encode()):
            st = upgrade.check(log=lambda *_: None)
        self.assertEqual(st['latest'], NEXT)
        self.assertNotIn('unsigned', st)

    def test_prerelease_is_not_offered(self):
        rel = {'tag_name': 'v' + NEXT, 'prerelease': True}
        with mock.patch.object(upgrade, '_get', return_value=json.dumps(rel).encode()):
            with self.assertRaises(ValueError):
                upgrade.check(log=lambda *_: None)


class ReleaseKey(tu.Base):
    def test_a_real_release_key_is_built_in(self):
        # empty or a placeholder would refuse every upgrade (or, for a small-order point, accept forgeries)
        self.assertEqual(len(upgrade.PUBLIC_KEY), 32)
        self.assertNotEqual(upgrade.PUBLIC_KEY, bytes(32))
        self.assertNotEqual(upgrade.PUBLIC_KEY, clientsync.PUBLIC_KEY)
        self.assertIsNotNone(clientsync._decompress(upgrade.PUBLIC_KEY))


class Prepare(tu.Base):
    def setUp(self):
        super().setUp()
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)
        p = mock.patch.object(upgrade, 'PUBLIC_KEY', TEST_KEY)
        p.start()
        self.addCleanup(p.stop)

    def files(self, tgz, digest=None, sig=None):
        name = 'vps2vpn-v%s.tar.gz' % NEXT
        line = '%s  %s\n' % (digest or hashlib.sha256(tgz).hexdigest(), name)
        return {name: tgz, name + '.sha256': line.encode(), name + '.sig': _sig(name, tgz) if sig is None else sig}

    def prepare(self, files):
        return upgrade.prepare('v' + NEXT, work=os.path.join(self.work, 'w'), get=_getter(files))

    def test_signature_from_another_key_refused(self):
        tgz = _tarball('v' + NEXT)
        name = 'vps2vpn-v%s.tar.gz' % NEXT
        for sig in (_sig(name, tgz, seed=b'\x33' * 32),          # someone else's key
                    _sig('vps2vpn-v0.0.1.tar.gz', tgz),           # the release key, but for another file name
                    _sig(name, tgz + b'x'),                       # for other bytes
                    b'', b'not base64!\n', base64.b64encode(b'\0' * 64)):
            with self.assertRaisesRegex(ValueError, 'signature'):
                self.prepare(self.files(tgz, sig=sig))
        self.assertFalse(os.path.exists(os.path.join(self.work, 'w', 'src')))   # nothing unpacked

    def test_missing_signature_refused(self):
        tgz = _tarball('v' + NEXT)
        files = self.files(tgz)
        del files['vps2vpn-v%s.tar.gz.sig' % NEXT]
        with self.assertRaises(OSError):
            self.prepare(files)
        self.assertFalse(os.path.exists(os.path.join(self.work, 'w', 'src')))

    def test_client_key_is_not_the_release_key(self):
        # the client's update key signs app installers by hand; it must never pass a server tarball
        tgz = _tarball('v' + NEXT)
        name = 'vps2vpn-v%s.tar.gz' % NEXT
        self.assertFalse(upgrade.signature_ok(name, tgz, _sig(name, tgz).decode(), public=b''))
        with mock.patch.object(clientsync, 'PUBLIC_KEY', TEST_KEY), mock.patch.object(upgrade, 'PUBLIC_KEY', b''):
            with self.assertRaisesRegex(ValueError, 'signature'):
                self.prepare(self.files(tgz))

    def test_checked_and_unpacked(self):
        tgz = _tarball('v' + NEXT)
        script = upgrade.prepare('v' + NEXT, work=os.path.join(self.work, 'w'), get=_getter(self.files(tgz)))
        self.assertTrue(script.endswith('/src/install.sh'))
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(script), 'vps2vpn', '__init__.py')))

    def test_checksum_mismatch_refused(self):
        tgz = _tarball('v' + NEXT)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            upgrade.prepare('v' + NEXT, work=os.path.join(self.work, 'w'), get=_getter(self.files(tgz, 'ab' * 32)))

    def test_archive_of_another_version_refused(self):
        tgz = _tarball('v' + NEXT, version=VERSION)
        with self.assertRaisesRegex(ValueError, 'does not hold'):
            upgrade.prepare('v' + NEXT, work=os.path.join(self.work, 'w'), get=_getter(self.files(tgz)))

    def test_paths_outside_refused(self):
        tgz = _tarball('v' + NEXT, extra={'../../evil': b'x'})
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            upgrade.prepare('v' + NEXT, work=os.path.join(self.work, 'w'), get=_getter(self.files(tgz)))
        self.assertFalse(os.path.exists(os.path.join(self.work, 'evil')))


class StartAndFinish(tu.Base):
    def setUp(self):
        super().setUp()
        upgrade.save(latest=NEXT, tag='v' + NEXT, checked_at=int(time.time()))

    def test_not_live_does_nothing(self):
        self.assertEqual(upgrade.start({}, log=lambda *_: None), (False, 'not_live'))

    def live(self):
        return mock.patch.multiple(upgrade.paths, LIVE=True)

    def test_start_runs_the_installer_in_its_own_unit(self):
        calls = []
        with self.live(), mock.patch.object(upgrade.shutil, 'which', return_value='/usr/bin/systemd-run'), \
                mock.patch.object(upgrade, 'prepare', return_value='/w/src/install.sh'), \
                mock.patch.object(jobs, 'backup', return_value='b.json') as backup, \
                mock.patch.object(upgrade.system, 'run', side_effect=lambda cmd, **k: calls.append(cmd) or
                                  mock.Mock(returncode=0, stdout='', stderr='')):
            ok, why = upgrade.start({}, log=lambda *_: None)
        self.assertEqual((ok, why), (True, 'started'))
        backup.assert_called_once()
        [cmd] = calls
        self.assertEqual(cmd[0], 'systemd-run')
        self.assertIn('/w/src/install.sh', cmd)
        self.assertEqual(upgrade.running()['to'], NEXT)
        # a second press while it runs
        with self.live(), mock.patch.object(upgrade.shutil, 'which', return_value='/usr/bin/systemd-run'):
            self.assertEqual(upgrade.start({}, log=lambda *_: None), (False, 'busy'))

    def test_up_to_date_is_not_reinstalled_unless_asked(self):
        upgrade.save(latest=VERSION, tag='v' + VERSION)
        with self.live(), mock.patch.object(upgrade.shutil, 'which', return_value='/usr/bin/systemd-run'):
            self.assertEqual(upgrade.start({}, log=lambda *_: None), (False, 'up_to_date'))

    def test_failed_download_is_recorded(self):
        with self.live(), mock.patch.object(upgrade.shutil, 'which', return_value='/usr/bin/systemd-run'), \
                mock.patch.object(jobs, 'backup'), \
                mock.patch.object(upgrade, 'prepare', side_effect=ValueError('checksum mismatch')):
            self.assertEqual(upgrade.start({}, log=lambda *_: None), (False, 'failed'))
        last = upgrade.load()['last']
        self.assertFalse(last['ok'])
        self.assertIn('checksum', last['error'])
        self.assertIsNone(upgrade.running())

    def _ran(self, log_text, to=VERSION):
        upgrade.save(running={'unit': 'vps2vpn-upgrade-1', 'from': '0.0.1', 'to': to, 'at': int(time.time())})
        with open(upgrade.LOG, 'w') as f:
            f.write(log_text)

    def test_finish_waits_for_the_installer(self):
        self._ran('==> downloading\n')
        with mock.patch.object(upgrade.system, 'unit_active', return_value=True):
            self.assertIsNone(upgrade.finish(log=lambda *_: None))
        self.assertTrue(upgrade.running())

    def test_finish_success(self):
        self._ran('ok\nvps2vpn-upgrade-exit=0\n')
        sent = []
        with mock.patch.object(upgrade.system, 'unit_active', return_value=False):
            rec = upgrade.finish(log=lambda *_: None, notify_fn=lambda text, **k: sent.append(text))
        self.assertTrue(rec['ok'])
        self.assertIsNone(upgrade.running())
        self.assertIn('已升级', sent[0])

    def test_finish_rolled_back(self):
        # install.sh put the old version back: the panel that runs is older than the one asked for
        # (die() colours "error:" and may add a second, Chinese line: only the first line is the reason)
        self._ran('==> installing\n\x1b[31merror:\x1b[0m the new version failed to start, so the previous version '
                  'was restored\n  details\nvps2vpn-upgrade-exit=1\n', to=NEXT)
        with mock.patch.object(upgrade.system, 'unit_active', return_value=False):
            rec = upgrade.finish(log=lambda *_: None)
        self.assertFalse(rec['ok'])
        self.assertEqual(rec['error'], 'installer exit status 1: the new version failed to start, so the previous '
                                       'version was restored')
        self.assertIn('failed to start', rec['log'])

    def test_finish_without_an_installer_message(self):
        self._ran('Killed\nvps2vpn-upgrade-exit=137\n', to=NEXT)
        with mock.patch.object(upgrade.system, 'unit_active', return_value=False):
            rec = upgrade.finish(log=lambda *_: None)
        self.assertEqual(rec['error'], 'installer exit status 137')

    def test_finish_stuck_installer(self):
        self._ran('==> downloading\n', to=NEXT)
        with mock.patch.object(upgrade.system, 'unit_active', return_value=True):
            rec = upgrade.finish(log=lambda *_: None, now=time.time() + upgrade.MAX_RUN + 1)
        self.assertFalse(rec['ok'])
        self.assertIn('still running', rec['error'])


class Automatic(tu.Base):
    def test_quiet_hour_is_measured(self):
        base = 1_700_000_000 - 1_700_000_000 % 86400
        pts = [[base + m * 60, 1, 1, 100 if (m // 60) != 3 else 1, 0] for m in range(1440)]
        hour = lambda ts: time.gmtime(ts).tm_hour
        self.assertEqual(upgrade.quiet_hour(pts, hour), 3)
        self.assertEqual(upgrade.quiet_hour(pts[:600], hour), 4)       # not a day of history yet: 4 a.m.

    def test_auto_due_once_per_version(self):
        st = {'latest': NEXT}
        self.assertFalse(upgrade.auto_due({'auto_upgrade': False}, st, 3, 3))
        self.assertFalse(upgrade.auto_due({'auto_upgrade': True}, st, 2, 3))
        self.assertTrue(upgrade.auto_due({'auto_upgrade': True}, st, 3, 3))
        self.assertFalse(upgrade.auto_due({'auto_upgrade': True}, dict(st, auto_tried=NEXT), 3, 3))
        self.assertFalse(upgrade.auto_due({'auto_upgrade': True}, {'latest': VERSION}, 3, 3))


class Repairs(tu.Base):
    def test_each_failure_names_its_repair(self):
        self.assertEqual(doctor.repair_for({'id': 'service_xray', 'ok': False, 'key': 'unit'}), 'restart')
        self.assertEqual(doctor.repair_for({'id': 'hysteria_port', 'ok': False, 'key': 'udp_owner'}), '')
        self.assertEqual(doctor.repair_for({'id': 'hysteria_port', 'ok': False, 'key': 'udp_nobody'}), 'restart')
        self.assertEqual(doctor.repair_for({'id': 'certificate', 'ok': None, 'key': 'self_failed'}), 'cert')
        self.assertEqual(doctor.repair_for({'id': 'certificate', 'ok': None, 'key': 'self_chosen'}), '')
        self.assertEqual(doctor.repair_for({'id': 'speed_limits', 'ok': False, 'key': 'limits_nomark'}), 'reinstall')
        self.assertEqual(doctor.repair_for({'id': 'clock', 'ok': True, 'key': 'clock_ok'}), '')
        self.assertEqual(doctor.repair_for({'id': 'memory', 'ok': False, 'key': 'mem'}), '')

    def test_results_carry_the_repair(self):
        with mock.patch.object(doctor, 'services', return_value=[doctor._check('service_xray', False, 'x', key='unit')]):
            res = doctor.run_all()
        [r] = [r for r in res if r['id'] == 'service_xray']
        self.assertEqual(r['repair'], 'restart')
        loc = doctor.localized([r], 'zh')[0]
        self.assertEqual(loc['repair'], 'restart')
        self.assertIn('自动修复', loc['fix'])

    def test_carry_out(self):
        applied = []
        s = tu.db.settings()
        with mock.patch.object(system, 'best_target', return_value=('www.example.com', [])), \
                mock.patch.object(doctor.rules, 'refresh_in_background') as rules, \
                mock.patch.object(system, 'cleanup_disk') as clean:
            done, failed = doctor.carry_out(['restart', 'camouflage', 'rules', 'cleanup', 'cert'], s,
                                            lambda *_: None, lambda force=False: applied.append(force))
        self.assertEqual(done, ['restart', 'camouflage', 'rules', 'cleanup'])
        self.assertEqual(failed, {'cert': 'panel_only'})
        self.assertEqual(applied, [True])                 # one restart for everything
        self.assertEqual(tu.db.settings()['reality_target'], 'www.example.com')
        rules.assert_called_once()
        clean.assert_called_once()

    def test_reinstall_does_not_restart_twice(self):
        applied = []
        with mock.patch('vps2vpn.upgrade.start', return_value=(True, 'started')) as start:
            done, failed = doctor.carry_out(['restart', 'reinstall'], tu.db.settings(), lambda *_: None,
                                            lambda force=False: applied.append(force))
        start.assert_called_once()
        self.assertEqual(done, ['restart', 'reinstall'])
        self.assertEqual(applied, [])                     # the installer restarts everything


class Clock(tu.Base):
    def _trace(self, ts):
        class R:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def read(self_, n):
                return ('fl=1\nh=1.1.1.1\nip=203.0.113.5\nts=%.3f\nvisit_scheme=https\n' % ts).encode()
        return R()

    def test_offset_measured_from_the_reference(self):
        with mock.patch.object(system.netio, 'urlopen', side_effect=lambda *a, **k: self._trace(time.time() - 120)):
            off = system.clock_offset()
        self.assertAlmostEqual(off, 120, delta=2)

    def test_offset_unknown_when_unreachable(self):
        with mock.patch.object(system.netio, 'urlopen', side_effect=OSError('down')):
            self.assertIsNone(system.clock_offset())

    def test_doctor_uses_the_measured_offset(self):
        with mock.patch.object(doctor.paths, 'LIVE', True), mock.patch.object(doctor.shutil, 'which', return_value=None), \
                mock.patch.object(system, 'clock_offset', return_value=-75.0):
            [r] = doctor.clock()
        self.assertIs(r['ok'], False)
        self.assertEqual(r['args']['sec'], '-75.0')
        self.assertEqual(doctor.repair_for(r), 'clock')
        with mock.patch.object(doctor.paths, 'LIVE', True), mock.patch.object(doctor.shutil, 'which', return_value=None), \
                mock.patch.object(system, 'clock_offset', return_value=0.4):
            [r] = doctor.clock()
        self.assertIs(r['ok'], True)


class Telegram(tu.Base):
    def test_upgrade_command_when_up_to_date(self):
        upgrade.save(latest=VERSION, tag='v' + VERSION)
        self.assertIn(VERSION, jobs.tg_command('/upgrade'))

    def test_help_lists_new_commands(self):
        text = jobs.tg_command('/help')
        self.assertIn('/fix', text)
        self.assertIn('/upgrade', text)


class RemoteUpgrade(tu.Base):
    """The main server's panel upgrades a joined server: it only asks, the joined server installs GitHub's newest."""

    def setUp(self):
        super().setUp()
        from vps2vpn import cluster
        self.cluster = cluster
        cluster._upgrade_asked.clear()
        self.srv = {'id': 'abcdef01', 'name': 'Tokyo', 'url': 'https://203.0.113.9:8443/p', 'key': 'k', 'enabled': True,
                    'version': VERSION, 'upgrade': {'can': True, 'running': False, 'error': ''}}
        tu.db.set_settings(servers=[self.srv])

    def test_node_starts_once_per_version(self):
        started = []
        with mock.patch.object(self.cluster.paths, 'LIVE', True), \
                mock.patch.object(self.cluster.threading, 'Thread',
                                  side_effect=lambda **k: mock.Mock(start=lambda: started.append(k['kwargs']))):
            first = self.cluster._node_upgrade(NEXT)
            again = self.cluster._node_upgrade(NEXT)
        self.assertTrue(first['running'])
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0], {'why': 'main server'})
        self.assertTrue(again['can'])

    def test_node_ignores_odd_or_old_versions_and_a_failed_one(self):
        with mock.patch.object(self.cluster.paths, 'LIVE', True), \
                mock.patch.object(self.cluster.threading, 'Thread') as th:
            for want in (None, '', VERSION, 'v9', '1.2.3; rm -rf /', 5):
                self.cluster._node_upgrade(want)
            upgrade.save(last={'to': NEXT, 'ok': False, 'error': 'installer exit status 1'})
            res = self.cluster._node_upgrade(NEXT)
        th.assert_not_called()
        self.assertEqual(res['error'], 'installer exit status 1')

    def test_request_and_ask(self):
        upgrade.save(latest=NEXT, tag='v' + NEXT)
        self.cluster.request_upgrade('abcdef01')
        [srv] = tu.db.settings()['servers']
        self.assertEqual(self.cluster._upgrade_ask(srv), {'upgrade': NEXT})
        self.assertEqual(self.cluster._upgrade_ask(srv, now=time.time() + self.cluster.UPGRADE_WAIT + 1), {})
        self.assertEqual(self.cluster.view(tu.db.settings())[0]['upgrade_to'], NEXT)

    def test_request_refused(self):
        upgrade.save(latest=VERSION, tag='v' + VERSION)
        with self.assertRaisesRegex(ValueError, 'up_to_date'):
            self.cluster.request_upgrade('abcdef01')
        upgrade.save(latest=NEXT, tag='v' + NEXT)
        tu.db.set_settings(servers=[dict(self.srv, upgrade={})])          # an older joined server
        with self.assertRaisesRegex(ValueError, 'cannot_remote'):
            self.cluster.request_upgrade('abcdef01')

    def test_answer_records_state_and_clears_the_ask(self):
        srv = dict(self.srv, upgrade_to=NEXT, upgrade_at=int(time.time()))
        ans = {'ok': True, 'info': {}, 'idmap': {}, 'traffic': {}, 'version': VERSION,
               'upgrade': {'can': True, 'running': True, 'error': ''}}
        self.cluster._apply_sync_answer(srv, ans, 'aa' * 32, sent=())
        self.assertEqual((srv['upgrade']['running'], srv['upgrade_to']), (True, NEXT))
        self.cluster._apply_sync_answer(srv, dict(ans, version=NEXT, upgrade={'can': True}), 'aa' * 32, sent=())
        self.assertNotIn('upgrade_to', srv)
        self.cluster._apply_sync_answer(srv, {k: v for k, v in ans.items() if k != 'upgrade'}, 'aa' * 32, sent=())
        self.assertNotIn('upgrade', srv)                                   # an old version: no remote upgrade
