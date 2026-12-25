"""The suite runner passes a whole, green suite and refuses everything else.

Every case is a real run of `run_python_tests.py` over a throwaway suite. The
first is the control: the same runner accepts a suite that is whole and green,
so no refusal below can be passing for the wrong reason. These tests are
normally run BY that runner, so `makefile-invariants.sh` also asks from
outside, in another CI job, whether it runs every test and can fail.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parent / "run_python_tests.py"


class TheSuiteRunner(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.record = self.root / "record"

    def command(self, body, *options):
        """The runner over one file whose class `Sample` holds `body`."""
        (self.root / "test_sample.py").write_text(
            "import os, sys, tempfile, time, unittest\n"
            "class Sample(unittest.TestCase):\n"
            "    def note(self):\n"
            f"        with open({str(self.record)!r}, 'a') as record:\n"
            "            record.write(f'{os.getpid()} {self._testMethodName}\\n')\n"
            + body)
        return [sys.executable, "-B", str(RUNNER), "--start", str(self.root), *options]

    def run_suite(self, body, *options):
        return subprocess.run(self.command(body, *options), capture_output=True, text=True, timeout=60)

    def test_a_green_suite_runs_every_test_once_across_the_workers(self):
        names = [f"test_{letter}" for letter in "abcdefghij"]
        body = "".join(f"    def {name}(self): self.note()\n" for name in names)
        body += ("    @unittest.skip('sentinel')\n    def test_k(self): pass\n"
                 "    @unittest.expectedFailure\n    def test_l(self): self.fail('sentinel')\n")
        result = self.run_suite(body, "--workers", "4")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"\ARan 12 of 12 tests in [0-9.]+s in 4 processes, 1 skipped\nOK\n\Z")
        shares = {}
        for line in self.record.read_text().splitlines():
            process, name = line.split()
            shares.setdefault(process, []).append(name)
        # By position, so one tree always splits the same way.
        self.assertEqual(sorted(shares.values()), [names[index::4] for index in range(4)])

    def test_fewer_tests_than_workers_and_a_named_listing_are_fine(self):
        result = self.run_suite("    def test_only(self): pass\n", "--workers", "4", "--verbose")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_only (test_sample.Sample.test_only) ... ok", result.stdout)

    def test_everything_but_a_whole_green_suite_is_refused(self):
        green = "    def test_a(self): self.note()\n    def test_b(self): self.note()\n"
        for case, body, said in (
            ("a failure", green + "    def test_c(self): self.fail('sentinel-failure')\n", "sentinel-failure"),
            ("an error", green + "    def test_c(self): raise OSError('sentinel-error')\n", "sentinel-error"),
            ("an unexpected success", green + "    @unittest.expectedFailure\n    def test_c(self): pass\n",
             "unexpected success"),
            # Exit 0 and no report: only the list of what ran can refuse it.
            ("a worker that leaves early", green + "    def test_c(self):\n"
             "        print('sentinel-exit', flush=True)\n        os._exit(0)\n", "sentinel-exit"),
            ("a class that skips in its set-up", green + "    @classmethod\n"
             "    def setUpClass(cls): raise unittest.SkipTest('sentinel')\n",
             "DENY: 2 test(s) not reported as run, the first test_sample.Sample.test_a, test_sample.Sample.test_b"),
            ("a worker that finds fewer tests", green + "if '--share' in sys.argv: del Sample.test_b\n",
             "DENY: 1 test(s) not reported as run, the first test_sample.Sample.test_b"),
            ("a worker that finds another test", green + "if '--share' in sys.argv: Sample.test_c = Sample.test_a\n",
             "DENY: 1 test(s) run but not expected, the first test_sample.Sample.test_c"),
            ("a file that does not import", green + "raise ImportError('sentinel-import')\n", "sentinel-import"),
            ("one test found twice", green + "class Again(Sample): pass\nAgain.__qualname__ = 'Sample'\n",
             "found these twice: ['test_sample.Sample.test_a', 'test_sample.Sample.test_b']"),
            ("no test at all", "", "found no test"),
        ):
            with self.subTest(case=case):
                result = self.run_suite(body, "--workers", "2")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(said, result.stdout + result.stderr)
                self.assertNotIn("\nOK\n", result.stdout)

    def test_a_hang_is_refused_at_the_budget_with_the_line_it_hangs_on(self):
        result = self.run_suite("    def test_hangs(self):\n        time.sleep(300)\n", "--budget", "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r'test_sample\.py", line \d+ in test_hangs')

    def test_a_runner_told_to_stop_takes_its_workers_and_folder_with_it(self):
        scratch = self.root / "scratch"
        scratch.mkdir()
        runner = subprocess.Popen(
            self.command("    def test_waits(self):\n        tempfile.mkdtemp()\n        self.note()\n        time.sleep(300)\n"),
            env={**os.environ, "TMPDIR": str(scratch)})
        try:
            deadline = time.monotonic() + 30
            while not self.record.exists() or not self.record.read_text().endswith("\n"):
                self.assertLess(time.monotonic(), deadline, "the worker never started")
                time.sleep(0.02)
            runner.send_signal(signal.SIGTERM)
            self.assertEqual(runner.wait(timeout=30), 143)
        finally:
            runner.kill()
            runner.wait()
        with self.assertRaises(ProcessLookupError):
            os.kill(int(self.record.read_text().split()[0]), 0)
        self.assertEqual(list(scratch.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
