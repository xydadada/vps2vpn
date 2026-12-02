"""An empty interface sample must not turn old counters into new monthly traffic."""
import unittest
from unittest import mock

from tests import test_unit as tu
from vps2vpn import db, jobs, system


class EmptyNetworkSample(tu.Base):
    T0 = 1773144000  # 2026-03-10 12:00 UTC

    def setUp(self):
        super().setUp()
        db.set_settings(time_zone='UTC', server_reset_day=1)
        self.enter_patch(mock.patch.object(jobs, 'log'))
        self.enter_patch(mock.patch.object(jobs.notify, 'send'))
        # The same regression also runs against #273, which adds boot detection.
        self.enter_patch(mock.patch.object(system, 'boot_id', return_value='boot-a', create=True))

    def enter_patch(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def sample(ifaces):
        return {'rx_total': sum(v[0] for v in ifaces.values()),
                'tx_total': sum(v[1] for v in ifaces.values()), 'net_ifaces': ifaces}

    def test_empty_sample_keeps_the_last_usable_month_baseline(self):
        jobs.server_month(db.settings(), self.sample({'eth0': [1000, 2000]}), self.T0)
        jobs.server_month(db.settings(), self.sample({}), self.T0 + 60)
        rec = jobs.server_month(db.settings(), self.sample({'eth0': [1300, 2500]}), self.T0 + 120)
        self.assertEqual((rec['rx'], rec['tx']), (300, 500))

    def test_first_empty_sample_does_not_bill_history_on_first_valid_sample(self):
        jobs.server_month(db.settings(), self.sample({}), self.T0)
        rec = jobs.server_month(db.settings(), self.sample({'eth0': [1300, 2500]}), self.T0 + 60)
        self.assertEqual((rec['rx'], rec['tx']), (0, 0))

    def test_empty_sample_preserves_an_old_summed_backup_baseline(self):
        jobs.server_month(db.settings(), {'rx_total': 1000, 'tx_total': 2000}, self.T0)
        jobs.server_month(db.settings(), self.sample({}), self.T0 + 60)
        rec = jobs.server_month(db.settings(), self.sample({'eth0': [1300, 2500]}), self.T0 + 120)
        self.assertEqual((rec['rx'], rec['tx']), (300, 500))


if __name__ == '__main__':
    unittest.main()
