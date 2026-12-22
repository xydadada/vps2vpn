"""One press upgrades every server (#458): python -m unittest tests.test_upgrade_all -v"""
import json
import os
import time
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from tests.test_foolproof import NEXT
from vps2vpn import VERSION, cluster, cores, jobs, upgrade, upgradeall

quiet = lambda *_: None


def _srv(sid, name, version=VERSION, **kw):
    return dict({'id': sid, 'name': name, 'url': 'https://203.0.113.9:8443/p', 'key': 'k', 'enabled': True,
                 'version': version, 'last_ok': int(time.time()) - 30, 'error': '',
                 'upgrade': {'can': True, 'running': False, 'error': ''}}, **kw)


def _set_node(sid, **changes):
    servers = tu.db.settings()['servers']
    for x in servers:
        if x['id'] == sid:
            up = changes.pop('upgrade', None)
            x.update(changes)
            if up is not None:
                x['upgrade'] = dict(x.get('upgrade') or {}, **up)
    tu.db.set_settings(servers=servers)


class Verify(tu.Base):
    """After the installer, each proxy that ran before must run again, or the snapshot is put back."""

    def setUp(self):
        super().setUp()
        tu.db.set_settings(reality_enabled=True, hy2_enabled=True, tuic_enabled=False)
        self.snap = os.path.join(upgrade.SNAPS, '20261207-101010-v0.0.1')
        os.makedirs(self.snap)
        with open(os.path.join(self.snap, 'restore.sh'), 'w') as f:
            f.write('#!/bin/bash\n')
        # install.sh logs a Linux path even when the test directory has a drive letter or spaces.
        self.log_snap = self.snap
        if os.name == 'nt' or any(c.isspace() for c in self.snap):
            self.log_snap = '/var/lib/vps2vpn/upgrade-snapshots/' + os.path.basename(self.snap)
            host = mock.Mock(wraps=os, sep=os.sep)
            host.path.realpath.side_effect = lambda p: os.path.realpath(
                os.path.join(tu.ROOT, p.lstrip('/')) if p.startswith('/var/lib/vps2vpn/') else p)
            patch = mock.patch.object(upgrade, 'os', host)
            patch.start()
            self.addCleanup(patch.stop)
        upgrade.save(running={'unit': 'vps2vpn-upgrade-1', 'from': '0.0.1', 'to': VERSION, 'at': int(time.time()),
                              'cores': [cores.XRAY_UNIT, cores.HY2_UNIT], 'why': 'panel'})
        with open(upgrade.LOG, 'w') as f:
            f.write('to roll back this upgrade later / 以后想退回这次升级:  sudo bash %s/restore.sh\nvps2vpn-upgrade-exit=0\n'
                    % self.log_snap)

    def finish(self, act, now=None, rollback=True):
        calls = []
        with mock.patch.object(upgrade.system, 'unit_active', return_value=False), \
                mock.patch.object(upgrade.system, 'units_active', side_effect=lambda units, max_age=0: {u: act.get(u) for u in units}), \
                mock.patch.object(upgrade, 'rollback', side_effect=lambda script, log: calls.append(script) or rollback):
            rec = upgrade.finish(log=quiet, notify_fn=lambda *a, **k: None, now=now)
        return rec, calls

    def test_all_back_is_ok(self):
        rec, calls = self.finish({cores.XRAY_UNIT: True, cores.HY2_UNIT: True})
        self.assertTrue(rec['ok'])
        self.assertEqual(calls, [])

    def test_waits_for_a_slow_core(self):
        rec, calls = self.finish({cores.XRAY_UNIT: True, cores.HY2_UNIT: False})
        self.assertIsNone(rec)
        self.assertTrue(upgrade.running())          # still "upgrading": the main server keeps waiting

    def test_core_down_puts_the_snapshot_back(self):
        rec, calls = self.finish({cores.XRAY_UNIT: True, cores.HY2_UNIT: False}, now=time.time() + upgrade.VERIFY_WAIT + 5)
        self.assertFalse(rec['ok'])
        self.assertTrue(rec['rolled_back'])
        self.assertIn(cores.HY2_UNIT, rec['error'])
        self.assertEqual(calls, [os.path.realpath(os.path.join(self.snap, 'restore.sh'))])
        self.assertFalse(upgrade.load()['last']['ok'])
        self.assertIsNone(upgrade.running())

    def test_rollback_that_does_not_start_is_said(self):
        rec, calls = self.finish({cores.XRAY_UNIT: False, cores.HY2_UNIT: True}, now=time.time() + upgrade.VERIFY_WAIT + 5,
                                 rollback=False)
        last = upgrade.load()['last']
        self.assertFalse(last['rolled_back'])
        self.assertIn('rollback did not start', last['error'])

    def test_a_core_already_down_before_is_not_a_reason(self):
        upgrade.save(running=dict(upgrade.running(), cores=[cores.XRAY_UNIT]))
        rec, calls = self.finish({cores.XRAY_UNIT: True, cores.HY2_UNIT: False}, now=time.time() + upgrade.VERIFY_WAIT + 5)
        self.assertTrue(rec['ok'])
        self.assertEqual(calls, [])

    def test_snapshot_must_be_install_sh_s(self):
        self.assertEqual(upgrade.snapshot_of('sudo bash /tmp/evil/restore.sh'), '')
        outside = os.path.join(tu.paths.VAR, 'x')
        os.makedirs(outside)
        with open(os.path.join(outside, 'restore.sh'), 'w') as f:
            f.write('#!/bin/bash\n')
        self.assertEqual(upgrade.snapshot_of('sudo bash %s/../../x/restore.sh' % self.log_snap), '')
        self.assertEqual(upgrade.snapshot_of('nothing here'), '')
        self.assertEqual(upgrade.snapshot_of('\x1b[1m  sudo bash %s/restore.sh\x1b[0m' % self.log_snap),
                         os.path.realpath(os.path.join(self.snap, 'restore.sh')))

    def test_start_records_the_cores_running(self):
        upgrade.save(running=None, latest=NEXT, tag='v' + NEXT, checked_at=int(time.time()))
        with mock.patch.object(upgrade.paths, 'LIVE', True), \
                mock.patch.object(upgrade.shutil, 'which', return_value='/usr/bin/systemd-run'), \
                mock.patch.object(upgrade, 'prepare', return_value='/w/src/install.sh'), \
                mock.patch.object(jobs, 'backup'), \
                mock.patch.object(upgrade.system, 'units_active', return_value={cores.XRAY_UNIT: True, cores.HY2_UNIT: False}), \
                mock.patch.object(upgrade.system, 'run', return_value=mock.Mock(returncode=0, stdout='', stderr='')):
            self.assertEqual(upgrade.start(tu.db.settings(), log=quiet), (True, 'started'))
        self.assertEqual(upgrade.running()['cores'], [cores.XRAY_UNIT])


class NodeAnswer(tu.Base):
    def test_node_reports_its_last_upgrade(self):
        upgrade.save(last={'to': NEXT, 'ok': False, 'error': 'x did not start', 'rolled_back': True})
        with mock.patch.object(cluster.paths, 'LIVE', True):
            res = cluster._node_upgrade(None)
        self.assertEqual((res['last_to'], res['last_ok'], res['rolled_back']), (NEXT, False, True))
        upgrade.save(last={'to': '1.2.3; rm', 'ok': True})
        self.assertNotIn('last_to', cluster._node_upgrade(None))

    def test_main_keeps_it(self):
        srv = _srv('abcdef01', 'Tokyo')
        ans = {'ok': True, 'info': {}, 'idmap': {}, 'traffic': {}, 'version': VERSION,
               'upgrade': {'can': True, 'running': False, 'error': 'e', 'last_to': NEXT, 'last_ok': False, 'rolled_back': True}}
        cluster._apply_sync_answer(srv, ans, 'aa' * 32, sent=())
        self.assertEqual((srv['upgrade']['last_to'], srv['upgrade']['last_ok'], srv['upgrade']['rolled_back']),
                         (NEXT, False, True))
        cluster._apply_sync_answer(srv, dict(ans, upgrade={'can': True, 'last_to': 'v; x'}), 'aa' * 32, sent=())
        self.assertNotIn('last_to', srv['upgrade'])


class Run(tu.Base):
    """The run: main server first, then one joined server at a time; the first failure stops it."""

    def setUp(self):
        super().setUp()
        cluster._upgrade_asked.clear()
        upgrade.save(latest=NEXT, tag='v' + NEXT, checked_at=int(time.time()))
        tu.db.set_settings(servers=[_srv('aaaaaaa1', 'Tokyo'), _srv('aaaaaaa2', 'Seoul'),
                                    _srv('aaaaaaa3', 'Paused', enabled=False),
                                    _srv('aaaaaaa4', 'Old', upgrade={}),
                                    _srv('aaaaaaa5', 'Fresh', version=NEXT)])
        self.live = mock.patch.object(upgradeall.paths, 'LIVE', True)
        self.live.start()
        self.addCleanup(self.live.stop)
        self.sent = []

    def step(self, now=None):
        with mock.patch.object(cluster, 'sync_soon'):
            return upgradeall.step(quiet, lambda text, **k: self.sent.append(text), now=now)

    def start_nodes_only(self):
        """The main server already runs NEXT (as after its own upgrade)."""
        with mock.patch.object(upgradeall.upgrade, 'newer', side_effect=lambda a, b=NEXT: upgrade.version_tuple(a) > upgrade.version_tuple(b)), \
                mock.patch.object(jobs, 'backup') as backup, mock.patch.object(cluster, 'sync_soon'):
            ok = upgradeall.start(tu.db.settings(), quiet)
        backup.assert_called_once()
        return ok

    def node_done(self, sid, version=NEXT, ok=True, rolled=False):
        _set_node(sid, version=version, last_ok=int(time.time()) + 5,
                  upgrade={'running': False, 'last_to': NEXT, 'last_ok': ok, 'rolled_back': rolled,
                           'error': '' if ok else 'hysteria did not start after the upgrade'})

    def test_main_first(self):
        with mock.patch.object(upgrade, 'start', return_value=(True, 'started')) as st:
            self.assertEqual(upgradeall.start(tu.db.settings(), quiet), (True, 'started'))
        self.assertEqual(st.call_args.kwargs['why'], 'all:panel')
        run = upgradeall.state()
        self.assertEqual(run['phase'], 'main')
        self.assertEqual(run['queue'], ['aaaaaaa1', 'aaaaaaa2', 'aaaaaaa3', 'aaaaaaa4'])   # Fresh is not behind
        self.assertEqual(upgradeall.start(tu.db.settings(), quiet), (False, 'busy'))
        # the main server's installer still runs: nothing else moves
        upgrade.save(running={'unit': 'u', 'to': NEXT, 'from': VERSION, 'at': int(time.time())})
        self.assertEqual(self.step()['phase'], 'main')
        self.assertIsNone(tu.db.settings()['servers'][0].get('upgrade_to'))

    def test_main_failure_touches_no_joined_server(self):
        with mock.patch.object(upgrade, 'start', return_value=(True, 'started')):
            upgradeall.start(tu.db.settings(), quiet)
        upgrade.save(last={'to': NEXT, 'ok': False, 'error': 'installer exit status 1'})
        run = self.step()
        self.assertTrue(run['ended'])
        self.assertFalse(run['ok'])
        self.assertTrue(all(not x.get('upgrade_to') for x in tu.db.settings()['servers']))
        self.assertIn('主服务器没升级成功', self.sent[0])
        self.assertIn('子服务器都没动', self.sent[0])

    def test_main_rolled_back_after_its_check(self):
        # the new panel's own check failed and the snapshot is being put back: still on NEXT for a few seconds
        with mock.patch.object(upgrade, 'start', return_value=(True, 'started')):
            upgradeall.start(tu.db.settings(), quiet)
        upgrade.save(last={'to': NEXT, 'ok': False, 'error': 'x did not start', 'rolled_back': True})
        with mock.patch.object(upgradeall.upgrade, 'newer', return_value=False):
            run = self.step()
        self.assertFalse(run['ok'])

    def test_command_line_start_is_not_ended_before_it_runs(self):
        # `vps2vpn upgrade --all` runs in its own process: the panel's scheduler can step the run after it is saved
        # and before upgrade.start has recorded the upgrade as running (backup, download)
        upgrade.save(last={'to': NEXT, 'ok': False, 'at': 1, 'error': 'an older try'})
        with mock.patch.object(upgrade, 'start', return_value=(True, 'started')):   # records nothing yet
            self.assertEqual(upgradeall.start(tu.db.settings(), quiet), (True, 'started'))
        run = self.step()
        self.assertFalse(run.get('ended'), run)
        self.assertEqual(run['phase'], 'main')
        # never started at all (the shell was closed): given up after a while, nothing else touched
        run = self.step(now=time.time() + upgradeall.MAIN_START + 1)
        self.assertTrue(run['ended'])
        self.assertIn('main:', run['error'])
        self.assertTrue(all(not x.get('upgrade_to') for x in tu.db.settings()['servers']))

    def test_main_start_refused(self):
        with mock.patch.object(upgrade, 'start', return_value=(False, 'no_systemd_run')):
            self.assertEqual(upgradeall.start(tu.db.settings(), quiet), (False, 'no_systemd_run'))
        self.assertTrue(upgradeall.state()['ended'])
        self.assertFalse(upgradeall.active())

    def test_nodes_one_by_one(self):
        self.assertEqual(self.start_nodes_only(), (True, 'started'))
        servers = {x['id']: x for x in tu.db.settings()['servers']}
        self.assertEqual(servers['aaaaaaa1']['upgrade_to'], NEXT)          # the first one is asked
        self.assertNotIn('upgrade_to', servers['aaaaaaa2'])                # the second waits its turn
        _set_node('aaaaaaa1', upgrade={'running': True})
        self.assertEqual(self.step()['current']['id'], 'aaaaaaa1')
        self.node_done('aaaaaaa1')
        run = self.step()
        self.assertEqual(run['current']['id'], 'aaaaaaa2')
        self.assertEqual(tu.db.settings()['servers'][1]['upgrade_to'], NEXT)
        self.node_done('aaaaaaa2')
        run = self.step()
        self.assertTrue(run['ended'])
        self.assertTrue(run['ok'])
        res = {r['name']: r for r in run['results']}
        self.assertTrue(res['Tokyo']['ok'] and res['Seoul']['ok'])
        self.assertEqual((res['Paused']['skipped'], res['Old']['skipped']), ('paused', 'old'))
        self.assertEqual(len(self.sent), 1)
        self.assertIn('升级到 %s 完成' % NEXT, self.sent[0])
        self.assertIn('Tokyo、Seoul', self.sent[0])
        self.assertIn('Paused（已暂停）', self.sent[0])

    def test_failed_node_stops_the_run(self):
        self.start_nodes_only()
        _set_node('aaaaaaa1', upgrade={'running': True})
        self.step()
        self.node_done('aaaaaaa1', version=VERSION, ok=False, rolled=True)
        run = self.step()
        self.assertTrue(run['ended'])
        self.assertFalse(run['ok'])
        self.assertNotIn('upgrade_to', tu.db.settings()['servers'][1])     # Seoul never asked
        [f] = [r for r in run['results'] if r['name'] == 'Tokyo']
        self.assertTrue(f['rolled_back'])
        self.assertIn('「Tokyo」没升级成功', self.sent[0])
        self.assertIn('已自动退回原来的版本', self.sent[0])
        self.assertIn('还没开始的：3 台', self.sent[0])

    def test_old_node_that_refused(self):
        # an older joined server that does not say which version failed: it answers, on the old version, idle
        self.start_nodes_only()
        _set_node('aaaaaaa1', last_ok=int(time.time()) + 5, upgrade={'error': 'installer exit status 1'})
        self.assertFalse(self.step().get('ended'))                         # right after the ask: wait
        run = self.step(now=time.time() + upgradeall.NODE_ANSWER + 10)
        self.assertTrue(run['ended'])
        self.assertIn('installer exit status 1', run['results'][0]['error'])

    def test_node_that_never_comes_back(self):
        self.start_nodes_only()
        _set_node('aaaaaaa1', upgrade={'running': True})
        self.step()
        _set_node('aaaaaaa1', error='timed out', upgrade={'running': False})
        self.assertFalse(self.step(now=time.time() + 600).get('ended'))
        run = self.step(now=time.time() + upgradeall.NODE_MAX + 10)
        self.assertTrue(run['ended'])
        self.assertIn('not answering', run['results'][0]['error'])

    def test_unreachable_node_is_skipped(self):
        _set_node('aaaaaaa1', error='timed out')
        self.start_nodes_only()
        run = upgradeall.state()
        self.assertEqual(run['results'][0]['skipped'], 'unreachable')
        self.assertEqual(run['current']['id'], 'aaaaaaa2')

    def test_up_to_date(self):
        tu.db.set_settings(servers=[_srv('aaaaaaa5', 'Fresh', version=NEXT), _srv('aaaaaaa4', 'Old', upgrade={})])
        with mock.patch.object(upgradeall.upgrade, 'newer', side_effect=lambda a, b=NEXT: upgrade.version_tuple(a) > upgrade.version_tuple(b)):
            self.assertEqual(upgradeall.start(tu.db.settings(), quiet), (False, 'up_to_date'))

    def test_stale_run_is_closed(self):
        upgrade.save(all={'to': NEXT, 'at': 1, 'phase': 'main', 'queue': ['aaaaaaa1'], 'results': [], 'current': None})
        run = self.step()
        self.assertTrue(run['ended'])
        self.assertNotIn('upgrade_to', tu.db.settings()['servers'][0])

    def test_status_for_the_panel(self):
        st = upgradeall.status(tu.db.settings())
        self.assertEqual((st['nodes'], st['nodes_behind'], st['nodes_can']), (5, 4, 2))


class Entrances(tu.Base):
    def test_telegram_upgrades_everything(self):
        upgrade.save(latest=NEXT, tag='v' + NEXT)
        tu.db.set_settings(servers=[_srv('aaaaaaa1', 'Tokyo')])
        with mock.patch.object(upgradeall, 'start', return_value=(True, 'started')) as st:
            text = jobs.tg_command('/upgrade')
        st.assert_called_once()
        self.assertIn('1 台子服务器', text)
        self.assertIn('主服务器先升', text)

    def test_telegram_up_to_date(self):
        upgrade.save(latest=VERSION, tag='v' + VERSION)
        self.assertIn(VERSION, jobs.tg_command('/upgrade'))

    def test_auto_upgrade_counts_joined_servers(self):
        s = {'auto_upgrade': True, 'servers': [_srv('aaaaaaa1', 'Tokyo', version='0.0.1')]}
        self.assertTrue(upgrade.auto_due(s, {'latest': VERSION}, 3, 3))
        self.assertFalse(upgrade.auto_due(dict(s, servers=[]), {'latest': VERSION}, 3, 3))
        self.assertFalse(upgrade.auto_due(s, {'latest': VERSION, 'all': {'at': 1}}, 3, 3))   # a run is on

    def test_panel_status_has_the_run(self):
        from vps2vpn import web
        upgrade.save(all={'to': NEXT, 'at': 1, 'ended': 2, 'ok': True, 'results': []})
        v = web.upgrade_view(tu.db.settings())
        self.assertTrue(v['all']['run']['ok'])
        json.dumps(v)


class TelegramOneTap(tu.Base):
    """#458 walk-through: Telegram pairing is one tap (t.me/<bot>?start=<code> sends "/start <code>")."""

    def test_start_carries_the_code(self):
        from vps2vpn import notify
        code = 'ab' * 16
        msg = {'text': '/start ' + code, 'chat': {'id': 42, 'type': 'private', 'first_name': 'Me'}, 'from': {'id': 42}}
        self.assertEqual(notify._bind_message(msg), (code, '42', 'Me'))
        self.assertIsNone(notify._bind_message(dict(msg, chat={'id': -5, 'type': 'group'})))
        self.assertIsNone(notify._bind_message(dict(msg, text='/start')))

    def test_bot_name(self):
        from vps2vpn import notify
        with mock.patch.object(notify, '_call', return_value={'ok': True, 'result': {'username': 'my_v2v_bot'}}):
            self.assertEqual(notify.bot_name('1:x'), 'my_v2v_bot')
        with mock.patch.object(notify, '_call', return_value={'ok': True, 'result': {'username': 'evil/../x'}}):
            self.assertEqual(notify.bot_name('1:x'), '')
