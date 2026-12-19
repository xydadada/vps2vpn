"""Reliability and housekeeping (2026-12-06): service units that never give up restarting, a smaller panel
heap, and daily database housekeeping."""
import os
import re
import time
from unittest import mock

from tests import test_unit as tu          # sets VPS2VPN_ROOT / dev mode first
from vps2vpn import db

INSTALL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'install.sh')


def _units():
    """{unit file name: its text} as install_units writes them."""
    with open(INSTALL, encoding='utf-8') as f:
        text = f.read()
    return dict(re.findall(r"cat > /etc/systemd/system/(vps2vpn[\w-]*\.service) <<EOF\n(.*?)\nEOF\n", text, re.S))


class ServiceUnits(tu.unittest.TestCase):
    def test_every_service_keeps_restarting_after_a_burst_of_crashes(self):
        units = _units()
        self.assertEqual(sorted(units), ['vps2vpn-hysteria.service', 'vps2vpn-tuic.service',
                                         'vps2vpn-xray.service', 'vps2vpn.service'])
        for name, text in units.items():
            unit = text.split('[Service]')[0]
            self.assertIn('\nStartLimitIntervalSec=0\n', unit, name)       # a [Unit] setting, not [Service]
            self.assertIn('\nRestart=always\n', text, name)

    def test_panel_limits_malloc_arenas(self):
        self.assertIn('\nEnvironment=MALLOC_ARENA_MAX=2\n', _units()['vps2vpn.service'])


class DailyHousekeeping(tu.Base):
    def test_history_counts_panel_dates_including_today_and_ignores_future_rows(self):
        uid, other = db.add_user('ann'), db.add_user('ben')
        db.set_settings(time_zone='UTC+8')
        now = 1709224200  # 2024-02-29 16:30 UTC, already March 1 in the panel
        for offset in (-30, -29, -1, 0, 1):
            db.add_traffic(uid, 1, 2, now=now + offset * 86400)
        db.add_traffic(other, 3, 4, now=now)
        with mock.patch('time.time', return_value=now):
            self.assertEqual(db.local_day(), '2024-03-01')
            expected = ['2024-02-01', '2024-02-29', '2024-03-01']
            self.assertEqual([r['day'] for r in db.user_traffic(uid, 30)], expected)
            self.assertEqual([r['day'] for r in db.traffic_days(30)], expected)
            self.assertEqual(db.traffic_by_user(30), {uid: (3, 6), other: (3, 4)})
            self.assertEqual(db.traffic_days(1), [{'day': '2024-03-01', 'up': 4, 'down': 6}])
            self.assertEqual(db.traffic_by_user(1), {uid: (1, 2), other: (3, 4)})
            self.assertEqual(len(db.user_traffic(uid, 1)), 1)
        self.assertEqual(db.user(uid)['used_down'], 10)

    def test_old_daily_traffic_goes_and_recent_stays(self):
        uid = db.add_user('ann')
        now = time.time()
        old = now - (db.TRAFFIC_KEEP_DAYS + 5) * 86400
        recent = now - 400 * 86400                  # the longest chart the panel shows
        db.add_traffic_many([(uid, 1, 2)], now=old)
        db.add_traffic_many([(uid, 3, 4)], now=recent)
        db.add_traffic_many([(uid, 5, 6)], now=now)
        self.assertEqual(db.maintain(now=now), 1)
        days = [r['day'] for r in db.user_traffic(uid, days=db.TRAFFIC_KEEP_DAYS + 30)]
        self.assertEqual(days, [db.local_day(recent), db.local_day(now)])
        self.assertEqual(db.maintain(now=now), 0)
        u = db.user(uid)
        self.assertEqual((u['used_up'], u['used_down']), (9, 12))    # the account's totals are not touched

    def test_many_old_rows_go_in_batches(self):
        uids = [db.add_user('u%d' % i) for i in range(7)]
        now = time.time()
        for d in range(3):
            db.add_traffic_many([(uid, 1, 1) for uid in uids], now=now - (db.TRAFFIC_KEEP_DAYS + 10 + d) * 86400)
        with mock.patch.object(db, 'MAINTAIN_BATCH', 4):
            self.assertEqual(db.maintain(now=now), 21)
        self.assertEqual(db.q('SELECT COUNT(*) n FROM traffic')[0]['n'], 0)


if __name__ == '__main__':
    tu.unittest.main()
