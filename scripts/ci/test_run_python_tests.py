"""The suite runner passes a whole, green suite and refuses everything else.

Every case is a real run of `run_python_tests.py` over a throwaway suite. The
first is the control: the same runner accepts a suite that is whole and green,
so no refusal below can be passing for the wrong reason. These tests are
normally run BY that runner, so `makefile-invariants.sh` also asks from
outside, in another CI job, whether it runs every test and can fail.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import miniyaml  # noqa: E402
import run_python_tests  # noqa: E402

RUNNER = Path(run_python_tests.__file__).resolve()


class TheSuiteRunner(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.record = self.root / "record"

    def command(self, body, *options):
        """The runner over one file whose class `Sample` holds `body`."""
        (self.root / "test_sample.py").write_text(
            "import atexit, os, shutil, signal, subprocess, sys, tempfile, time, unittest\n"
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
                 "    @unittest.expectedFailure\n    def test_l(self): self.fail('sentinel')\n"
                 # git from its own folder, not macOS's launcher for it.
                 "    def test_m(self):\n"
                 "        own = subprocess.run(['git', '--exec-path'], capture_output=True, text=True).stdout.strip()\n"
                 "        self.assertEqual(os.path.dirname(shutil.which('git')), own)\n")
        result = self.run_suite(body, "--workers", "4")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"\ARan 13 of 13 tests in [0-9.]+s in 4 processes, 1 skipped\nOK\n\Z")
        self.assertFalse((self.root / "__pycache__").exists(), "a worker left bytecode beside the suites")
        shares = {}
        for line in self.record.read_text().splitlines():
            process, name = line.split()
            shares.setdefault(process, []).append(name)
        # By position, so one tree always splits the same way.
        self.assertEqual(sorted(shares.values()), [names[index::4] for index in range(4)])

    def test_fewer_tests_than_workers_and_a_named_listing_are_fine(self):
        only = "    def test_only(self): pass\n"
        result = self.run_suite(only, "--workers", "4", "--verbose")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_only (test_sample.Sample.test_only) ... ok", result.stdout)
        self.assertIn("Slowest test durations", result.stdout)
        # Unasked, one worker for each processor, and never more than four.
        self.assertIn(f" in {min(4, os.cpu_count())} processes", self.run_suite(only).stdout)
        self.assertEqual(self.run_suite(only, "--workers", "5").returncode, 2)

    def test_it_finds_every_contract_test_that_unittest_finds(self):
        # The census compares two answers of one `discover`, so it cannot see a
        # test that both miss. unittest's own count of the real suites can.
        suites = unittest.TestLoader().discover(str(RUNNER.parent), pattern="test_*.py")
        self.assertEqual(len(run_python_tests.discover(RUNNER.parent)), suites.countTestCases())

    def test_everything_but_a_whole_green_suite_is_refused(self):
        green = "    def test_a(self): self.note()\n    def test_b(self): self.note()\n"
        for case, body, *said in (
            # The log holds a byte that is not text, and is printed all the same.
            ("a failure", green + "    def test_c(self):\n        os.write(2, b'\\xff')\n"
             "        self.fail('sentinel-failure')\n", "sentinel-failure"),
            ("an error", green + "    def test_c(self): raise OSError('sentinel-error')\n", "sentinel-error"),
            ("an unexpected success", green + "    @unittest.expectedFailure\n    def test_c(self): pass\n",
             "unexpected success"),
            # Every test ran and passed: only the exit status can refuse it.
            ("a worker killed after its report",
             green + "if '--share' in sys.argv: atexit.register(os.kill, os.getpid(), signal.SIGKILL)\n",
             "DENY: worker 1 of 2 exited -9"),
            # Exit 0 and no report: only the list of what ran can refuse it.
            ("a worker that leaves early", green + "    def test_c(self):\n"
             "        print('sentinel-exit', flush=True)\n        os._exit(0)\n",
             "sentinel-exit\nRan 1 of 3 tests",
             "DENY: 2 test(s) not reported as run, the first test_sample.Sample.test_a, test_sample.Sample.test_c"),
            # The combined count alone cannot tell either of these from a good run.
            ("a worker that leaves before reporting an empty share",
             "    def test_a(self): pass\nif '--share 1 ' in ' '.join(sys.argv): os._exit(0)\n",
             "DENY: worker 2 of 2 did not report"),
            ("a worker that misses a test assigned to another worker",
             green + "if '--share 0 ' in ' '.join(sys.argv): del Sample.test_b\n",
             "DENY: worker 1 of 2 discovered a different suite"),
            ("a class that skips in its set-up", green + "    @classmethod\n"
             "    def setUpClass(cls): raise unittest.SkipTest('sentinel')\n",
             "DENY: 2 test(s) not reported as run, the first test_sample.Sample.test_a, test_sample.Sample.test_b"),
            ("a worker that finds fewer tests", green + "if '--share' in sys.argv: del Sample.test_b\n",
             "DENY: 1 test(s) not reported as run, the first test_sample.Sample.test_b"),
            ("a worker that finds another test", green + "if '--share' in sys.argv: Sample.test_c = Sample.test_a\n",
             "DENY: 1 test(s) run but not expected, the first test_sample.Sample.test_c"),
            # The second worker finds 0, a, aa, b and so runs a, which is the first's, and b.
            ("a test that two workers run",
             green + "if '--share 1 ' in ' '.join(sys.argv): Sample.test_0 = Sample.test_aa = Sample.test_a\n",
             "DENY: 1 test(s) run but not expected, the first test_sample.Sample.test_a"),
            ("a file that does not import", green + "raise ImportError('sentinel-import')\n", "sentinel-import"),
            ("one test found twice", green + "class Again(Sample): pass\nAgain.__qualname__ = 'Sample'\n",
             "found these twice: ['test_sample.Sample.test_a', 'test_sample.Sample.test_b']"),
            ("no test at all", "", "found no test"),
        ):
            with self.subTest(case=case):
                result = self.run_suite(body, "--workers", "2")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                for words in said:
                    self.assertIn(words, result.stdout + result.stderr)
                self.assertNotEqual(result.stdout.splitlines()[-1:], ["OK"])

    def test_a_hang_is_refused_at_the_budget_with_the_line_it_hangs_on(self):
        result = self.run_suite("    def test_hangs(self):\n        time.sleep(300)\n", "--budget", "2")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r'test_sample\.py", line \d+ in test_hangs')

    def test_a_runner_told_to_stop_takes_its_workers_and_folder_with_it(self):
        scratch = self.root / "scratch"
        scratch.mkdir()
        # The worker is slow to stop, so a runner that did not wait for it would be gone first.
        runner = subprocess.Popen(
            self.command("    def test_waits(self):\n"
                         "        signal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.5), os._exit(0)))\n"
                         "        tempfile.mkdtemp()\n        self.note()\n        time.sleep(300)\n"),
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

    def test_make_and_the_gate_run_it_and_keep_its_verdict(self):
        # makefile-invariants.sh finds the command in both files. It would also
        # find one whose failure is ignored, so here the whole line is compared.
        root, command = RUNNER.parents[2], "python3 -B scripts/ci/run_python_tests.py"
        recipe = re.search(r"(?m)^contracts:.*\n((?:\t.*\n)*)", (root / "Makefile").read_text(encoding="utf-8"))
        self.assertEqual(recipe[1], f"\t{command}\n")
        job = miniyaml.load_one((root / ".github/workflows/pr-gate.yml").read_text(encoding="utf-8"))["jobs"]["security"]
        self.assertFalse({"if", "continue-on-error"} & set(job))
        self.assertEqual([{key: step[key] for key in step if key != "name"} for step in job["steps"]
                          if "run_python_tests" in step.get("run", "")],
                         [{"if": "${{ !cancelled() }}", "run": f"{command} --verbose"}])
        # A hang is reported before the job is cancelled with nothing to read.
        self.assertLess(run_python_tests.BUDGET_SECONDS, job["timeout-minutes"] * 60)


if __name__ == "__main__":
    unittest.main()
