"""`vps2vpn version` and `vps2vpn --version` print the installed version:  python -m unittest tests.test_cli_version -v"""
import contextlib
import io
import unittest

from tests import test_unit as tu          # noqa: F401  sets VPS2VPN_ROOT / dev mode first
from vps2vpn import VERSION
from vps2vpn import __main__ as cli


class Version(unittest.TestCase):
    def run_cli(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                cli.main(argv)
            except SystemExit as e:          # argparse's --version exits 0 after printing
                self.assertIn(e.code, (0, None))
        return out.getvalue().strip()

    def test_the_subcommand_prints_the_version(self):
        self.assertEqual(self.run_cli(['version']), 'vps2vpn %s' % VERSION)

    def test_the_flag_prints_the_version(self):
        self.assertEqual(self.run_cli(['--version']), 'vps2vpn %s' % VERSION)


if __name__ == '__main__':
    unittest.main()
