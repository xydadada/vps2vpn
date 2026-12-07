"""Tests for per-run calendar caching in jobs.enforce() and jobs.reset_action():
python -m unittest tests.test_perf_jobs_enforce -v
"""
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import clock, db, jobs


class JobsEnforceCacheTests(tu.Base):
    def test_reset_action_cache_matches_uncached_across_cases(self):
        now = 1768435200  # 2026-01-15 00:00:00 UTC
        cases = [
            {'reset_day': 0, 'last_reset': '', 'created_at': 0},
            {'reset_day': 1, 'last_reset': '2026-01', 'created_at': 0},
            {'reset_day': 1, 'last_reset': '2025-12', 'created_at': 0},
            {'reset_day': 15, 'last_reset': '', 'created_at': now},
            {'reset_day': 15, 'last_reset': '', 'created_at': now - 86400 * 10},
            {'reset_day': 31, 'last_reset': '2025-12', 'created_at': 0},
        ]
        cache = {}
        for u in cases:
            with self.subTest(u=u):
                self.assertEqual(jobs.reset_action(u, now, _cache=cache), jobs.reset_action(u, now))

    def test_enforce_computes_period_start_once_per_reset_day(self):
        with db.transaction():
            for i in range(60):
                uid = db.add_user('u%d' % i, quota_gb=50, reset_day=(i % 3))
                db.update_user(uid, last_reset='2026-01')
        now = 1768435200
        with mock.patch.object(clock, 'period_start', wraps=clock.period_start) as ps, \
                mock.patch.object(clock, 'month', wraps=clock.month) as mo:
            jobs.enforce(now=now)
        # Only reset_day 1 and 2 exist (20 users each); reset_day 0 calls clock.month once
        self.assertEqual(ps.call_count, 2)
        self.assertEqual(mo.call_count, 1)


if __name__ == '__main__':
    unittest.main()
