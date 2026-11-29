"""Deterministic, synthetic TUIC counters: malformed input and non-atomic observations."""
import copy
import random
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import cores


def reading(total, direct, down=None, cid='active', uid=7):
    return {'uploadTotal': total, 'downloadTotal': total if down is None else down,
            'connections': [{'id': cid, 'chains': ['u%d' % uid], 'upload': direct, 'download': direct}]}


class TuicAccounting(unittest.TestCase):
    def test_invalid_totals_and_container_do_not_mutate_any_meter_state(self):
        meter = cores.TuicMeter()
        meter.sample({}, data=reading(100, 40), users={7})
        before = copy.deepcopy({k: v for k, v in meter.__dict__.items() if k != 'lock'})
        for field in ('uploadTotal', 'downloadTotal'):
            for value in (None, True, False, -1, 1.5, '110', 'bad', 1 << 60):
                with self.subTest(field=field, value=value):
                    data = reading(110, 50)
                    data[field] = value
                    self.assertFalse(meter.sample({}, data=data, users={7}))
                    self.assertEqual({k: v for k, v in meter.__dict__.items() if k != 'lock'}, before)
        for value in (None, {}, 'bad', 0):
            data = reading(110, 50)
            data['connections'] = value
            self.assertFalse(meter.sample({}, data=data, users={7}))
        self.assertTrue(meter.sample({}, data=reading(120, 60), users={7}))
        self.assertEqual(meter.acc, {7: (20, 20)})

    def test_duplicate_ids_do_not_advance_baseline(self):
        meter = cores.TuicMeter()
        meter.sample({}, data=reading(100, 100), users={7})
        data = reading(110, 110)
        data['connections'] *= 2
        self.assertFalse(meter.sample({}, data=data, users={7}))
        self.assertEqual(meter.total, (100, 100))
        meter.sample({}, data=reading(120, 120), users={7})
        self.assertEqual(meter.acc, {7: (20, 20)})

    def test_invalid_connection_count_keeps_its_last_trusted_baseline(self):
        meter = cores.TuicMeter()
        meter.sample({}, data=reading(100, 100), users={7})
        meter.sample({}, data=reading(110, None), users={7})
        self.assertEqual(meter.conns['active'], (7, 100, 100))
        meter.sample({}, data=reading(120, 120), users={7})
        self.assertEqual(meter.acc, {7: (20, 20)})

    def test_non_atomic_direct_read_never_spends_unobserved_global_bytes(self):
        meter = cores.TuicMeter()
        meter.sample({}, data=reading(100, 100), users={7})
        meter.sample({}, data=reading(110, 120), users={7})
        self.assertEqual(meter.acc, {7: (10, 10)})
        self.assertEqual(meter.unconfirmed, {7: [10, 10]})
        meter.sample({}, data=reading(130, 130), users={7})
        self.assertEqual(meter.acc, {7: (30, 30)})
        self.assertEqual(meter.unconfirmed, {})

    def test_collect_cannot_hide_an_intermediate_overcharge(self):
        meter = cores.TuicMeter()
        meter.sample({}, data=reading(100, 100), users={7})
        with mock.patch.object(meter, 'poll', side_effect=[reading(110, 120), reading(130, 130)]):
            self.assertEqual(meter.collect({}, users={7}), {7: (10, 10)})
            self.assertEqual(meter.collect({}, users={7}), {7: (20, 20)})

    def test_restart_clears_pending_and_unconfirmed_without_erasing_confirmed_bytes(self):
        meter = cores.TuicMeter()
        meter.sample({}, data=reading(100, 100), users={7})
        meter.sample({}, data=reading(110, 130), users={7})
        meter.sample({}, data=reading(0, 0, cid='new'), users={7})
        self.assertEqual(meter.unconfirmed, {})
        self.assertEqual(meter.pending, [0, 0])
        self.assertEqual(meter.acc, {7: (10, 10)})
        meter.sample({}, data=reading(5, 5, cid='new'), users={7})
        self.assertEqual(meter.acc, {7: (15, 15)})

    def test_random_non_atomic_sequences_obey_each_direction_budget(self):
        for seed in range(20):
            rng = random.Random(seed)
            meter = cores.TuicMeter()
            meter.sample({}, data=reading(0, 0), users={7})
            total, direct = 0, 0
            for _ in range(100):
                total += rng.randrange(0, 100)
                direct = max(direct, total + rng.randrange(0, 50))
                meter.sample({}, data=reading(total, direct), users={7})
                paid = meter.acc.get(7, (0, 0))
                self.assertLessEqual(paid[0], total)
                self.assertLessEqual(paid[1], total)
            final = max(total, direct)
            meter.sample({}, data=reading(final, final), users={7})
            self.assertEqual(meter.acc, {7: (final, final)})
            self.assertEqual(meter.unconfirmed, {})
