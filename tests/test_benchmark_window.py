"""Download throughput counts bytes received inside one shared measurement window."""
import unittest
from unittest import mock

from vps2vpn import bench


class DownloadWindow(unittest.TestCase):
    def measure(self, arrivals, cleanup=0):
        clock = [0.0]
        rows = iter(arrivals)

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                clock[0] += cleanup

            def read(self, size):
                at, length = next(rows, (4.0, 0))
                clock[0] = at
                if isinstance(length, Exception):
                    raise length
                return b'x' * length

        diagnostics = {}
        with mock.patch.object(bench, '_opener') as opener, \
             mock.patch.object(bench.time, 'perf_counter', side_effect=lambda: clock[0]):
            opener.return_value.open.return_value = Response()
            rate = bench.download(seconds=2, timeout=1, diagnostics=diagnostics,
                                  url='https://example.com/download')
        return rate, diagnostics

    def test_cross_deadline_chunk_is_not_counted(self):
        rate, diag = self.measure([(0.5, 50000), (1.5, 50000), (2.5, 50000), (3.5, 50000)])
        self.assertEqual(rate, 0.4)
        self.assertEqual(diag['bytes'], 150000)
        self.assertEqual(diag['measured_bytes'], 100000)
        self.assertEqual(diag['measurement_seconds'], 2)
        self.assertTrue(diag['warmup_complete'])

    def test_response_cleanup_does_not_dilute_throughput(self):
        arrivals = [(0.5, 50000), (1.5, 50000), (2.5, 50000), (3.5, 0)]
        self.assertEqual(self.measure(arrivals)[0], self.measure(arrivals, cleanup=20)[0])

    def test_no_bytes_inside_window_is_not_a_successful_sample(self):
        rate, diag = self.measure([(0.5, 50000), (3.5, 50000)])
        self.assertEqual(rate, 0)
        self.assertFalse(diag['warmup_complete'])
        self.assertEqual(diag['measured_bytes'], 0)

    def test_deadline_timeout_does_not_mark_a_completed_window_failed(self):
        rate, diag = self.measure([(1.5, 50000), (3.0, TimeoutError())])
        self.assertEqual(rate, 0.2)
        self.assertEqual(diag['errors'], [])
        self.assertTrue(diag['sample_valid'])

    def test_warmup_boundary_uses_receipt_time(self):
        rate, diag = self.measure([(1.0, 50000), (3.0, 50000)])
        self.assertEqual(rate, 0.2)
        self.assertEqual(diag['measured_bytes'], 50000)

    def test_unfinished_workers_abort_with_one_shared_cleanup_budget(self):
        clock, joins, diagnostics = [0], [], {}

        class BlockedWorker:
            def __init__(self, **kwargs):
                pass

            def start(self):
                pass

            def join(self, timeout):
                joins.append(timeout)
                clock[0] += timeout

            def is_alive(self):
                return True

        with mock.patch.object(bench.threading, 'Thread', BlockedWorker), \
                mock.patch.object(bench.time, 'perf_counter', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(RuntimeError, 'cleanup budget'):
                bench.download(streams=4, seconds=2, timeout=1, diagnostics=diagnostics)
        self.assertEqual(joins, [5, 0, 0, 0])
        self.assertEqual(diagnostics['unfinished_streams'], 4)
        self.assertFalse(diagnostics['sample_valid'])

    def test_invalid_budgets_are_rejected_before_network_io(self):
        for kwargs in ({'seconds': 0}, {'seconds': -1}, {'streams': 0}, {'timeout': 0}):
            with self.subTest(kwargs=kwargs), mock.patch.object(bench, '_opener') as opener:
                with self.assertRaises(ValueError):
                    bench.download(**kwargs)
                opener.assert_not_called()


if __name__ == '__main__':
    unittest.main()
