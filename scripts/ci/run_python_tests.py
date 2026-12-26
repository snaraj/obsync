#!/usr/bin/env python3
"""Run every contract suite test exactly once, split over up to four processes.

    python3 -B scripts/ci/run_python_tests.py

The tests are the ones `python3 -B -m unittest discover -s scripts/ci -p
'test_*.py'` finds and runs one after another. Splitting them adds one way to
be wrong: a green run that left a test out. So each worker is a fresh
interpreter that discovers the suites itself, takes every Nth test and records
each one as it starts. The run passes only if every worker exits 0 and the
tests they recorded are, one for one, the tests THIS process discovered. A
worker that crashes, exits early, hangs or finds a different suite is refused.

The split is by position, so one tree always gives a worker the same tests in
the same order. A test is never divided, so the longest one bounds the run.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_WORKERS = 4
# Below the gate job's 20 minutes, so a hang is reported from here, with the
# line it hangs on, before the job is cancelled with nothing to read.
BUDGET_SECONDS = 900


class Census(unittest.TextTestResult):
    """A result that records every test as it starts."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.started: list[str] = []

    def startTest(self, test):
        self.started.append(test.id())
        super().startTest(test)


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def discover(start: Path) -> list[unittest.TestCase]:
    """Every test under `start`, in unittest's own order, each found once.

    unittest finds a file that does not import as one test that fails, so that
    file fails the run without a rule of its own.
    """
    tests = list(flatten(unittest.TestLoader().discover(str(start), pattern="test_*.py")))
    twice = [name for name, count in Counter(test.id() for test in tests).items() if count > 1]
    if twice or not tests:
        sys.exit(f"DENY: discovery found no test, or found these twice: {twice}")
    return tests


def work(args: argparse.Namespace) -> int:
    """One worker: run every Nth test, then report which ones started."""
    # Past its budget it prints where every thread stands and exits 1.
    faulthandler.dump_traceback_later(args.budget, exit=True)
    index, count = args.share
    # The slowest tests by name (Python 3.12), because one of them bounds the run.
    options = {"verbosity": 2, "durations": 10} if args.verbose else {}
    runner = unittest.TextTestRunner(warnings="default", resultclass=Census, **options)
    tests = discover(args.start)
    inventory = [test.id() for test in tests]
    result = runner.run(unittest.TestSuite(tests[index::count]))
    args.report.write_text(json.dumps([inventory, result.started, len(result.skipped)]), encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


def run(args: argparse.Namespace, scratch: Path) -> int:
    begun = time.monotonic()
    # git from its own folder. macOS's /usr/bin/git is a launcher that looks git
    # up again on each of the suites' 3,600 calls, which doubles what they cost.
    # The launcher can leave xcrun_db in TMPDIR. Keep that inside this run too.
    environment = {**os.environ, "TMPDIR": str(scratch)}
    git = subprocess.run(["git", "--exec-path"], env=environment, capture_output=True,
                         text=True, check=True).stdout.strip()
    environment["PATH"] = f"{git}{os.pathsep}{os.environ['PATH']}"
    workers, ran, skipped, refusals = [], Counter(), 0, []
    try:
        for index in range(args.workers):
            with (scratch / f"{index}.log").open("wb") as log:
                workers.append(subprocess.Popen(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "--start", str(args.start),
                     "--budget", str(args.budget), "--share", str(index), str(args.workers),
                     "--report", str(scratch / f"{index}.json"), *["--verbose"] * args.verbose],
                    stdout=log, stderr=subprocess.STDOUT, env=environment))
        inventory = [test.id() for test in discover(args.start)]
        expected = Counter(inventory)
        for index, worker in enumerate(workers):
            code, report = worker.wait(), scratch / f"{index}.json"
            if args.verbose or code or not report.exists():
                sys.stdout.write((scratch / f"{index}.log").read_text(encoding="utf-8", errors="replace"))
            if code:
                refusals.append(f"worker {index + 1} of {args.workers} exited {code}")
            if not report.exists():
                refusals.append(f"worker {index + 1} of {args.workers} did not report")
                continue
            found, started, skips = json.loads(report.read_text(encoding="utf-8"))
            if found != inventory:
                refusals.append(f"worker {index + 1} of {args.workers} discovered a different suite")
            ran.update(started)
            skipped += skips
    finally:
        for worker in workers:
            worker.terminate()  # does nothing to one that has already exited
            worker.wait()
    for fault, tests in (("not reported as run", expected - ran), ("run but not expected", ran - expected)):
        if tests:
            refusals.append(f"{tests.total()} test(s) {fault}, the first {', '.join(sorted(tests)[:5])}")
    print(f"Ran {ran.total()} of {expected.total()} tests in {time.monotonic() - begun:.1f}s "
          f"in {args.workers} processes, {skipped} skipped")
    print("\n".join(f"DENY: {refusal}" for refusal in refusals) or "OK")
    return 1 if refusals else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", type=Path, default=HERE, help="the folder holding the test_*.py files")
    parser.add_argument("--workers", type=int, choices=range(1, MAX_WORKERS + 1),
                        default=min(MAX_WORKERS, os.cpu_count() or 1))
    parser.add_argument("--verbose", action="store_true", help="print every test's name and outcome")
    parser.add_argument("--budget", type=float, default=BUDGET_SECONDS, help="seconds a worker may take")
    parser.add_argument("--share", type=int, nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--report", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.share:
        return work(args)
    # Told to stop, it unwinds, so its workers and its folder go with it.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    with tempfile.TemporaryDirectory(prefix="contract-suites-") as scratch:
        return run(args, Path(scratch))


if __name__ == "__main__":
    raise SystemExit(main())
