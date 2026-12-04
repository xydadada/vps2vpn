"""Run the offline tests with one process per test module, several modules at a time.

    python tools/run_tests.py            # all of tests/test_*.py
    python tools/run_tests.py -v         # unittest -v output for every module
    python tools/run_tests.py test_admin test_ops
    V2V_TEST_JOBS=1 python tools/run_tests.py   # one module at a time (same as unittest discover, but per module)

Most of the suite's time is spent waiting (real HTTPS servers, sockets, timeouts), not computing, so modules
run side by side finish several times sooner. Each module already works in its own temporary VPS2VPN_ROOT
(tests/test_unit.py makes one per process), so they don't share files. The number of modules at a time is
twice the CPU count unless -j or V2V_TEST_JOBS says otherwise. Bigger files start first: they hold the most
tests and decide when the run ends. A file with a line `RUN_ALONE = True` (one that measures real timing)
runs after the others, with nothing beside it.
"""
import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, 'tests')


def modules(names):
    if names:
        return [n[:-3] if n.endswith('.py') else n for n in (os.path.basename(n) for n in names)]
    found = [f[:-3] for f in os.listdir(TESTS) if f.startswith('test_') and f.endswith('.py')]
    return sorted(found, key=lambda m: (-os.path.getsize(os.path.join(TESTS, m + '.py')), m))


def runs_alone(module):
    with open(os.path.join(TESTS, module + '.py'), encoding='utf-8') as f:
        return any(line.startswith('RUN_ALONE = True') for line in f)


def default_jobs():
    raw = os.environ.get('V2V_TEST_JOBS', '').strip()
    if raw:
        return max(1, int(raw))
    return max(2, 2 * (os.cpu_count() or 1))


def run(module, verbose):
    cmd = [sys.executable, '-m', 'unittest'] + (['-v'] if verbose else []) + ['tests.' + module]
    start = time.monotonic()
    p = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return module, p.returncode, p.stdout.decode('utf-8', 'replace'), time.monotonic() - start


def summary(out):
    ran = re.search(r'^Ran (\d+) tests? in ', out, re.M)
    skipped = re.search(r'skipped=(\d+)', out.rsplit('\nRan ', 1)[-1])
    return int(ran.group(1)) if ran else 0, int(skipped.group(1)) if skipped else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('-j', '--jobs', type=int, default=None, help='modules at a time (default: 2 x CPUs)')
    ap.add_argument('-v', '--verbose', action='store_true', help='unittest -v output for every module')
    ap.add_argument('module', nargs='*', help='test modules (default: every tests/test_*.py)')
    args = ap.parse_args()
    mods = modules(args.module)
    jobs = max(1, min(args.jobs or default_jobs(), len(mods)))
    group = os.environ.get('GITHUB_ACTIONS') == 'true'
    print('%d test modules, %d at a time' % (len(mods), jobs), flush=True)

    alone = [m for m in mods if runs_alone(m)]
    together = [m for m in mods if m not in alone]
    start = time.monotonic()
    failed, total, skipped, times = [], 0, 0, []

    def results():
        with ThreadPoolExecutor(jobs) as pool:
            for fut in as_completed([pool.submit(run, m, args.verbose) for m in together]):
                yield fut.result()
        for m in alone:
            yield run(m, args.verbose)

    for module, code, out, secs in results():
        ran, skip = summary(out)
        total, skipped = total + ran, skipped + skip
        times.append((secs, module))
        ok = code == 0 or code == 5 and 'NO TESTS RAN' in out    # 5: a module with nothing to run here
        title = '%s %s: %d tests in %.1fs' % ('ok  ' if ok else 'FAIL', module, ran, secs)
        if not ok:
            failed.append((module, out))
            print(title, flush=True)
        elif group:
            print('::group::' + title)
            print(out.rstrip())
            print('::endgroup::', flush=True)
        else:
            print(title, flush=True)
            if args.verbose:
                print(out.rstrip(), flush=True)

    for module, out in failed:
        print('\n' + '=' * 70 + '\n%s\n' % module + '=' * 70)
        print(out.rstrip(), flush=True)
    slowest = ', '.join('%s %.0fs' % (m, s) for s, m in sorted(times, reverse=True)[:5])
    print('\nRan %d tests (%d skipped) in %d modules: %.1fs wall, %.1fs summed. Slowest: %s'
          % (total, skipped, len(mods), time.monotonic() - start, sum(s for s, _ in times), slowest))
    if failed:
        print('FAILED modules: ' + ' '.join(m for m, _ in failed))
        return 1
    print('OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
