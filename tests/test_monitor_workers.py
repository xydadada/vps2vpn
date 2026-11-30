"""Blocked real workers retain bounded process-wide slots until they actually return."""
import copy
import socket
import threading
from unittest import mock

from tests import test_unit as tu
from vps2vpn import monitor


class MonitorWorkers(tu.Base):
    def setUp(self):
        super().setUp()
        self.release = threading.Event()
        self.workers = []
        real_thread = threading.Thread
        def track(*args, **kwargs):
            worker = real_thread(*args, **kwargs)
            self.workers.append(worker)
            return worker
        patches = [mock.patch.object(monitor, '_workers', {}),
                   mock.patch.object(monitor, 'ROUND_SECONDS', 0.03),
                   mock.patch.object(monitor, 'TARGETS', [('fixture', 'Fixture', 'example.com', '/')]),
                   mock.patch.object(monitor, 'has_ipv6', return_value=False),
                   mock.patch.object(monitor, 'speed', return_value={'ok': False, 'at': 1}),
                   mock.patch.object(monitor.threading, 'Thread', side_effect=track)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.release.set()
        for worker in self.workers:
            worker.join(2)
        self.assertTrue(all(not worker.is_alive() for worker in self.workers))
        super().tearDown()

    def test_five_rounds_do_not_duplicate_live_keys_or_late_results(self):
        entered = {socket.AF_INET: threading.Event(), socket.AF_INET6: threading.Event(), 'speed': threading.Event()}
        calls = []
        def blocked(_host, _path, family):
            calls.append(family)
            entered[family].set()
            self.release.wait(5)
            return {'ok': True, 'total': 12}
        def slow_speed():
            calls.append('speed')
            entered['speed'].set()
            self.release.wait(5)
            return {'ok': True, 'mbps': 1, 'at': 1}
        with mock.patch.object(monitor, 'has_ipv6', return_value=True), \
                mock.patch.object(monitor, 'probe', side_effect=blocked), \
                mock.patch.object(monitor, 'speed', side_effect=slow_speed):
            first = monitor.run_once(force_speed=True)
            self.assertTrue(all(event.wait(2) for event in entered.values()))
            original = copy.deepcopy(first)
            for _ in range(4):
                entry = monitor.run_once(force_speed=True)
                self.assertTrue(all(not result['ok'] and 'Busy:' in result['error']
                                    for result in entry['sites'].values()))
                self.assertIn('Busy:', entry['speed']['error'])
            self.assertEqual(len(self.workers), 3)
            self.assertCountEqual(calls, [socket.AF_INET, socket.AF_INET6, 'speed'])
            self.assertEqual(len(monitor._workers), 3)
            self.release.set()
            for worker in self.workers:
                worker.join(2)
            self.assertEqual(monitor._workers, {})
            self.assertEqual(first, original)
            self.assertEqual(monitor.history()[0], original)
            restored = monitor.run_once(force_speed=True)
            self.assertTrue(all(result['ok'] for result in restored['sites'].values()))
            self.assertTrue(restored['speed']['ok'])

    def test_global_probe_cap_also_bounds_different_target_keys(self):
        calls = []
        def blocked(host, *_args):
            calls.append(host)
            self.release.wait(5)
            return {'ok': True, 'total': 1}
        with mock.patch.object(monitor, 'PROBE_WORKERS', 2), \
                mock.patch.object(monitor, 'probe', side_effect=blocked):
            for n in range(5):
                targets = [('target-%d' % (n * 2 + i), 'Fixture', 'example.com', '/') for i in range(2)]
                with mock.patch.object(monitor, 'TARGETS', targets):
                    result = monitor.run_once(force_speed=True)
                self.assertTrue(all(not x['ok'] for x in result['sites'].values()))
                with monitor._worker_lock:
                    self.assertLessEqual(sum(key != monitor._SPEED_WORKER for key in monitor._workers), 2)
            self.assertEqual(len(calls), 2)

    def test_speed_has_an_independent_slot_when_all_probe_slots_are_held(self):
        def blocked(*_args):
            self.release.wait(5)
            return {'ok': True, 'total': 1}
        with mock.patch.object(monitor, 'PROBE_WORKERS', 1), \
                mock.patch.object(monitor, 'probe', side_effect=blocked), \
                mock.patch.object(monitor, 'speed', return_value={'ok': True, 'mbps': 1, 'at': 1}) as speed:
            self.assertTrue(monitor.run_once(force_speed=True)['speed']['ok'])
            self.assertTrue(monitor.run_once(force_speed=True)['speed']['ok'])
            self.assertEqual(speed.call_count, 2)

    def test_start_failure_releases_its_slot_and_is_a_failed_sample(self):
        with mock.patch.object(monitor.threading, 'Thread', side_effect=RuntimeError('synthetic thread limit')):
            result = monitor.run_once(force_speed=True)
        self.assertEqual(monitor._workers, {})
        self.assertIn('WorkerError:', result['sites']['fixture/4']['error'])
        self.assertIn('WorkerError:', result['speed']['error'])
        with mock.patch.object(monitor, 'probe', return_value={'ok': True, 'total': 1}):
            self.assertTrue(monitor.run_once(force_speed=True)['sites']['fixture/4']['ok'])

    def test_worker_exception_releases_capacity_for_the_next_round(self):
        with mock.patch.object(monitor, 'probe', side_effect=[ValueError('synthetic'), {'ok': True, 'total': 1}]):
            first = monitor.run_once(force_speed=True)
            self.assertFalse(first['sites']['fixture/4']['ok'])
            self.assertIn('WorkerError:', first['sites']['fixture/4']['error'])
            self.assertTrue(monitor.run_once(force_speed=True)['sites']['fixture/4']['ok'])
        self.assertEqual(monitor._workers, {})

    def test_all_joins_share_one_budget_without_per_thread_minimum_wait(self):
        clock, joins, workers = [0.0], [], []
        class HeldThread:
            def __init__(self, target, args, daemon):
                self.target, self.args = target, args
                workers.append(self)
            def start(self):
                pass
            def join(self, timeout):
                joins.append(timeout)
                clock[0] += timeout
        try:
            with mock.patch.object(monitor, 'ROUND_SECONDS', 1), \
                    mock.patch.object(monitor, 'has_ipv6', return_value=True), \
                    mock.patch.object(monitor.time, 'monotonic', side_effect=lambda: clock[0]), \
                    mock.patch.object(monitor.threading, 'Thread', HeldThread), \
                    mock.patch.object(monitor, 'probe', return_value={'ok': True, 'total': 1}):
                result = monitor.run_once(force_speed=True)
                self.assertEqual(len(workers), 3)
                self.assertEqual(joins, [1.0])
                self.assertFalse(result['speed']['ok'])
                self.assertTrue(all(not r['ok'] for r in result['sites'].values()))
                for worker in workers:
                    worker.target(*worker.args)
                self.assertEqual(monitor._workers, {})
                self.assertTrue(all(not r['ok'] for r in result['sites'].values()))
        finally:
            # HeldThread has no actual thread/resource; do not retain artificial slots on failed asserts.
            with monitor._worker_lock:
                monitor._workers.clear()
