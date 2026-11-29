"""Account reminders use the panel calendar; actual account expiry remains an epoch timestamp."""
import datetime as dt
from unittest import mock

from tests import test_unit as tu
from vps2vpn import clock, db, jobs, notify


def utc(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).timestamp()


class ExpiryCalendar(tu.Base):
    def test_today_and_tomorrow_are_the_panel_days(self):
        for zone, now, expiry, expected in (
            ('UTC+8', '2026-11-30T16:30:00', '2026-12-01T15:59:59', 0),
            ('UTC-8', '2026-12-01T00:30:00', '2026-12-02T07:59:59', 1),
            ('UTC+14', '2026-12-31T10:30:00', '2027-01-01T09:59:59', 0),
            ('UTC', '2028-02-28T12:00:00', '2028-02-29T23:59:59', 1),
        ):
            with self.subTest(zone=zone):
                db.set_settings(time_zone=zone)
                self.assertEqual(jobs._days_until(utc(expiry), utc(now)), expected)

    def test_dst_uses_dates_without_dividing_epoch_seconds(self):
        try:
            zone = clock.parse('America/New_York')
        except ValueError:
            self.skipTest('IANA time zone database is unavailable')
        for start, end in (('2026-03-07T23:30:00', '2026-03-09T00:30:00'),
                           ('2026-10-31T23:30:00', '2026-11-02T00:30:00')):
            now = dt.datetime.fromisoformat(start).replace(tzinfo=zone).timestamp()
            expiry = dt.datetime.fromisoformat(end).replace(tzinfo=zone).timestamp()
            self.assertEqual(jobs._days_until(expiry, now, zone), 2)

    def test_message_time_and_dedup_key_share_one_panel_zone(self):
        db.set_settings(time_zone='UTC+8')
        now, expiry = utc('2026-11-30T16:30:00'), int(utc('2026-12-01T15:59:59'))
        uid = db.add_user('synthetic-member', 5, expire_at=expiry)
        with mock.patch.object(notify, 'send') as send:
            self.assertEqual(jobs.expiry_reminders(now), [('synthetic-member', 1)])
        text = send.call_args.args[0]
        self.assertIn('expires today (2026-12-01 23:59)', text)
        self.assertIn('今天到期（2026-12-01 23:59）', text)
        self.assertEqual(send.call_args.kwargs['key'], 'uexp1-%d-%d' % (uid, expiry))
        self.assertEqual(db.user(uid)['expire_at'], expiry)

    def test_zone_is_captured_once_even_if_settings_change_during_the_pass(self):
        db.add_user('synthetic-member', 5, expire_at=int(utc('2026-12-01T15:59:59')))
        with mock.patch.object(clock, 'zone', side_effect=[clock.parse('UTC+8'), clock.parse('UTC-8')]) as zone, \
                mock.patch.object(notify, 'send') as send:
            jobs.expiry_reminders(utc('2026-11-30T16:30:00'))
        zone.assert_called_once_with()
        self.assertIn('expires today', send.call_args.args[0])
