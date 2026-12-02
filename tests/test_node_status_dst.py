"""Maintenance end times across daylight saving and through panel edits (#339, #340)."""
import datetime as dt
import os
import re
import time
import unittest
from unittest import mock

from tests import test_unit  # noqa: F401  (sets VPS2VPN_ROOT before vps2vpn is imported)
from vps2vpn import clock, nodestatus

UTC8 = dt.timezone(dt.timedelta(hours=8))
APP = os.path.join(os.path.dirname(__file__), '..', 'vps2vpn', 'static', 'app.js')


def new_york():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo('America/New_York')
    except Exception:
        return None


class UntilAcrossDST(unittest.TestCase):
    def setUp(self):
        self.zone = new_york()
        if self.zone is None:
            self.skipTest('IANA time zones unavailable')
        p = mock.patch.object(clock, 'zone', return_value=self.zone)
        p.start()
        self.addCleanup(p.stop)

    def test_skipped_wall_time_is_refused(self):
        with self.assertRaisesRegex(ValueError, '^until: that local time does not exist'):
            nodestatus.until_of('2027-03-14T02:30')
        now = int(dt.datetime(2027, 3, 1, tzinfo=self.zone).timestamp())
        with self.assertRaises(ValueError):
            nodestatus.clean({'state': 'maintenance', 'until_local': '2027-03-14T02:30'}, now)

    def test_repeated_wall_time_is_its_first_occurrence(self):
        first = int(dt.datetime(2027, 11, 7, 1, 30, tzinfo=self.zone, fold=0).timestamp())
        self.assertEqual(nodestatus.until_of('2027-11-07T01:30'), first)

    def test_normal_times_around_the_changes_still_work(self):
        for parts in ((2027, 3, 14, 1, 59), (2027, 3, 14, 3, 0), (2027, 11, 7, 2, 30), (2027, 11, 7, 0, 30)):
            expected = int(dt.datetime(*parts, tzinfo=self.zone).timestamp())
            self.assertEqual(nodestatus.until_of('%04d-%02d-%02dT%02d:%02d' % parts), expected)

    def test_stored_second_occurrence_survives_a_note_edit(self):
        second = int(dt.datetime(2027, 11, 7, 1, 30, tzinfo=self.zone, fold=1).timestamp())
        now = second - 86400
        # what the panel sends now when only the note changed
        st = nodestatus.clean({'state': 'maintenance', 'note': 'new note', 'until_local': '', 'until': second}, now)
        self.assertEqual(st['until'], second)


class ServerClockDST(unittest.TestCase):
    @unittest.skipUnless(hasattr(time, 'tzset'), 'needs time.tzset')
    def test_server_clock_mode_refuses_skipped_time(self):
        old = os.environ.get('TZ')
        os.environ['TZ'] = 'EST5EDT,M3.2.0,M11.1.0'
        time.tzset()
        try:
            with mock.patch.object(clock, 'zone', return_value=None):
                with self.assertRaises(ValueError):
                    nodestatus.until_of('2027-03-14T02:30')
                first = int(dt.datetime(2027, 11, 7, 1, 30, fold=0).timestamp())
                self.assertEqual(nodestatus.until_of('2027-11-07T01:30'), first)
                self.assertEqual(nodestatus.until_of('2027-01-02T10:00'),
                                 int(dt.datetime(2027, 1, 2, 10, 0).timestamp()))
        finally:
            if old is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old
            time.tzset()


class NoteOnlyEdit(unittest.TestCase):
    def test_seconds_are_kept_when_the_timestamp_comes_back(self):
        with mock.patch.object(clock, 'zone', return_value=UTC8):
            until = int(dt.datetime(2027, 1, 2, 23, 30, 45, tzinfo=UTC8).timestamp())
            view = nodestatus.view({'state': 'maintenance', 'note': 'old', 'until': until})
            self.assertEqual(view['until_local'], '2027-01-02T23:30')
            st = nodestatus.clean({'state': 'maintenance', 'note': 'new', 'until_local': '', 'until': view['until']},
                                  until - 3600)
            self.assertEqual(st, {'state': 'maintenance', 'note': 'new', 'until': until})

    def test_panel_sends_the_stored_timestamp_for_an_unchanged_end(self):
        with open(APP, encoding='utf-8') as f:
            src = f.read()
        self.assertRegex(src, re.escape("kept = st.value !== 'ok' && x.until && until.value === (x.until_local || '')"))
        self.assertIn("until_local: kept || st.value === 'ok' ? '' : until.value, until: kept ? x.until : 0", src)


if __name__ == '__main__':
    unittest.main()
