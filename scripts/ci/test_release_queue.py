"""Release candidates are visible before a version reaches protected main."""

import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import miniyaml
import release_queue


BASE = "a" * 40
HEAD = "b" * 40


def candidate(number, *labels, draft=False):
    return {"number": number, "labels": [{"name": label} for label in labels],
            "draft": draft, "head": {"sha": HEAD}, "title": "::error::untrusted"}


class ReleaseQueue(unittest.TestCase):
    def test_pre_merge_stall_is_visible_without_publishing(self):
        pages = [[candidate(1, "docs")], [candidate(2, "release", "hold", draft=True)]]
        log = io.StringIO()
        with patch.object(release_queue, "api", side_effect=[pages, {"behind_by": 2}]) as api, contextlib.redirect_stdout(log):
            summary = release_queue.report("owner/repo", BASE)
        self.assertEqual(api.call_args_list[0].args, (
            "repos/owner/repo/pulls?state=open&base=main&per_page=100", "--paginate", "--slurp"))
        self.assertEqual(api.call_args_list[1].args, (f"repos/owner/repo/compare/{BASE}...{HEAD}?per_page=1",))
        self.assertIn("::warning::Release PR #2 is 2 behind main, draft, on hold", log.getvalue())
        self.assertIn("2 behind main, draft, on hold", summary)
        self.assertNotIn("::error::", log.getvalue() + summary)
        self.assertNotIn("#1", summary)

    def test_no_false_approval_or_warning_when_current_or_empty(self):
        for pages, message in (([[]], "No open release PRs"), ([[candidate(3, "release")]], "review and checks still required")):
            log = io.StringIO()
            with patch.object(release_queue, "api", side_effect=[pages, {"behind_by": 0}]), contextlib.redirect_stdout(log):
                self.assertIn(message, release_queue.report("owner/repo", BASE))
            self.assertEqual(log.getvalue(), "")

    def test_behind_alone_warns_and_unknown_is_never_current(self):
        pages = [[candidate(4, "release")]]
        log = io.StringIO()
        with patch.object(release_queue, "api", side_effect=[pages, {"behind_by": 1}]), contextlib.redirect_stdout(log):
            release_queue.report("owner/repo", BASE)
        self.assertIn("::warning::Release PR #4 is 1 behind main", log.getvalue())
        for value in (None, False, -1):
            with patch.object(release_queue, "api", side_effect=[pages, {"behind_by": value}]), self.assertRaises(ValueError):
                release_queue.report("owner/repo", BASE)

    def test_audit_invokes_report_with_read_only_access(self):
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/release-audit.yml"
        audit = miniyaml.load_one(workflow.read_text())["jobs"]["audit"]
        self.assertEqual(audit["permissions"]["pull-requests"], "read")
        self.assertEqual(set(audit["permissions"].values()), {"read"})
        self.assertEqual(sum(step.get("run") == "python3 -B scripts/ci/release_queue.py" for step in audit["steps"]), 1)
