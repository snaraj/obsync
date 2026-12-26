"""Hostile tests for the release contract.

The contract's job is to REFUSE, so most of this suite builds real git
histories and real GitHub REST records that are wrong in one specific way and
requires each one to deny. The seven locks, the two-verdict classifier, the
publication state machines, and the governance receipt are each exercised from
the outside, through the same functions CI calls.

Every history here is built with `git` in a temporary directory, because the
classifier's whole argument rests on what git reports about a range -- a fake
that returned lists of paths would be testing the test.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_contract as contract  # noqa: E402
from workflow_runs import strip_comment  # noqa: E402

SENTINEL = contract.CHART_DIGEST_SENTINEL
IMAGE_DIGEST = "sha256:" + "1" * 64
CHART_DIGEST = "sha256:" + "2" * 64
PLUGIN_DIGEST = "sha256:" + "3" * 64
REPOSITORY = contract.EXPECTED_REPOSITORY
IMAGE = contract.EXPECTED_IMAGE
CHART = contract.EXPECTED_CHART


def workflow(name: str) -> dict:
    """One `.github/workflows` file, resolved structurally by `miniyaml`.

    Never a line match: the whole point of reading the workflow here is that a
    job the publisher authorizes against must be a job GitHub will actually
    run, and a reader that refuses what it cannot model is the only way to say
    that about YAML.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import miniyaml  # noqa: PLC0415

    root = Path(__file__).resolve().parents[2]
    return miniyaml.load_one((root / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def locks(version: str, history: list[str] | None = None) -> dict[str, str]:
    """One consistent snapshot of all six lock files at `version`."""
    entries = [version] + list(history or [])
    changelog = "# Changelog\n\n" + "".join(
        f"## {entry} - {'Unreleased' if entry == version else '2026-01-01'}\n\n"
        f"### Added\n\n- Entry for {entry}.\n\n"
        for entry in entries
    )
    return {
        "VERSION": f"{version}\n",
        "Cargo.toml": (
            "[workspace]\nresolver = \"3\"\nmembers = []\n\n"
            f"[workspace.package]\nversion = \"{version}\"\nedition = \"2024\"\n"
        ),
        "chart/Chart.yaml": (
            f"apiVersion: v2\nname: obsync\nversion: {version}\nappVersion: \"{version}\"\n"
        ),
        "chart/values.yaml": (
            "image:\n  repository: ghcr.io/snaraj/obsync\n"
            f"  tag: v{version}\n  digest: {SENTINEL}\n"
        ),
        "manifest.json": json.dumps({
            "id": "obsync" if tuple(map(int, version.split("."))) <= (0, 1, 11) else "obsync-private-sync",
            "version": version,
        }) + "\n",
        "CHANGELOG.md": changelog,
    }


class Repository:
    """A real git repository with a real, linear, first-parent history."""

    ENVIRONMENT = {
        "GIT_AUTHOR_NAME": "Samuel Naranjo",
        "GIT_AUTHOR_EMAIL": "39077795+snaraj@users.noreply.github.com",
        "GIT_COMMITTER_NAME": "Samuel Naranjo",
        "GIT_COMMITTER_EMAIL": "39077795+snaraj@users.noreply.github.com",
        "GIT_AUTHOR_DATE": "2026-09-07T00:00:00+00:00",
        "GIT_COMMITTER_DATE": "2026-09-07T00:00:00+00:00",
        "PATH": os.environ["PATH"],
    }

    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        completed = subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
            env={**self.ENVIRONMENT, "HOME": str(self.root)},
        )
        return completed.stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def commit(self, files: dict[str, str], message: str = "commit") -> str:
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"{message}\n\n- Opus5")
        return self.git("rev-parse", "HEAD")


class GitFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.repository = Repository(Path(self._directory.name))
        self.root = self.repository.root
        self.base = self.repository.commit(
            {**locks("0.1.0"), "README.md": "readme\n", "src.rs": "fn main() {}\n"},
            "base",
        )

    def classify(self, base: str, head: str, first_parent: bool = False) -> dict:
        return contract.classify_transition(
            self.root, base, head, first_parent=first_parent
        )


class TheSevenLocks(unittest.TestCase):
    def test_a_consistent_snapshot_resolves_its_version(self):
        intent = contract.validate_snapshot(locks("0.1.4"))
        self.assertEqual(str(intent.version), "0.1.4")
        self.assertEqual(intent.tag, "v0.1.4")

    def test_each_lock_disagreeing_alone_is_refused(self):
        mutations = {
            "VERSION": {"VERSION": "0.1.5\n"},
            "Cargo.toml": {
                "Cargo.toml": "[workspace]\nmembers = []\n\n[workspace.package]\nversion = \"0.1.5\"\n"
            },
            "chart version": {
                "chart/Chart.yaml": "apiVersion: v2\nname: obsync\nversion: 0.1.5\nappVersion: \"0.1.4\"\n"
            },
            "chart appVersion": {
                "chart/Chart.yaml": "apiVersion: v2\nname: obsync\nversion: 0.1.4\nappVersion: \"0.1.5\"\n"
            },
            "image tag prefix": {
                "chart/values.yaml": (
                    "image:\n  repository: ghcr.io/snaraj/obsync\n"
                    f"  tag: x0.1.4\n  digest: {SENTINEL}\n"
                )
            },
            "image tag": {
                "chart/values.yaml": (
                    "image:\n  repository: ghcr.io/snaraj/obsync\n"
                    f"  tag: v0.1.5\n  digest: {SENTINEL}\n"
                )
            },
            "plugin manifest": {"manifest.json": '{"id": "obsync", "version": "0.1.5"}\n'},
            "changelog": {"CHANGELOG.md": "# Changelog\n\n## 0.1.5 - Unreleased\n\n- x\n"},
        }
        for lock, mutation in mutations.items():
            with self.subTest(lock=lock):
                with self.assertRaises(contract.ContractError):
                    contract.validate_snapshot({**locks("0.1.4"), **mutation})

    def test_a_missing_lock_file_is_refused(self):
        for missing in contract.RELEASE_LOCK_PATHS:
            with self.subTest(missing=missing):
                snapshot = locks("0.1.4")
                del snapshot[missing]
                with self.assertRaises(contract.ContractError):
                    contract.validate_snapshot(snapshot)

    def test_a_malformed_lock_file_is_refused_rather_than_ignored(self):
        for mutation in (
            {"Cargo.toml": "this is not toml ==="},
            {"Cargo.toml": "[workspace]\nmembers = []\n"},
            {"manifest.json": "{not json"},
            {"manifest.json": '{"id": "obsync"}'},
            {"chart/values.yaml": "image:\n  tag: v0.1.4\nimage:\n  tag: v0.1.4\n"},
        ):
            with self.subTest(mutation=sorted(mutation)):
                with self.assertRaises(contract.ContractError):
                    contract.validate_snapshot({**locks("0.1.4"), **mutation})


class TheReleaseStepBackstop(unittest.TestCase):
    """A backstop the range walk reaches only after the mainline check passes.

    `_monotonic_transitions` refuses a skipped step first, so this guard is
    never the one that reddens a real range -- which is exactly why it is
    exercised directly here. A backstop nothing can turn red is decoration, and
    decoration next to real checks teaches a reader to trust the wrong thing.
    """

    def test_exactly_one_semver_step_is_accepted(self):
        base = contract.Version.parse("0.1.4")
        for head in ("0.1.5", "0.2.0", "1.0.0"):
            with self.subTest(accepted=head):
                contract.require_release_step(base, contract.Version.parse(head))
        # Standing still, every skip, every reversion, and every "step" that
        # leaves a field below the advanced one non-zero.
        for head in ("0.1.4", "0.1.6", "0.1.3", "0.2.1", "0.3.0", "1.0.1", "1.1.0", "2.0.0"):
            with self.subTest(denied=head):
                with self.assertRaises(contract.ContractError):
                    contract.require_release_step(base, contract.Version.parse(head))

    def test_the_refusal_names_every_admissible_version(self):
        # An author who reads "must be exact next patch 0.1.19" changes the
        # version; an author who reads all three learns 1.0.0 is reachable.
        with self.assertRaises(contract.ContractError) as refusal:
            contract.require_release_step(
                contract.Version.parse("0.1.18"), contract.Version.parse("0.3.0")
            )
        for admissible in ("0.1.19", "0.2.0", "1.0.0"):
            self.assertIn(admissible, str(refusal.exception))

    def test_versions_order_by_precedence_not_by_string(self):
        self.assertLess(contract.Version.parse("0.1.9"), contract.Version.parse("0.1.10"))
        self.assertLess(contract.Version.parse("0.9.0"), contract.Version.parse("0.10.0"))


class TheChangelogLadder(unittest.TestCase):
    def test_a_descending_ladder_resolves(self):
        headings = contract.parse_changelog(locks("0.1.4", ["0.1.3", "0.1.2"])["CHANGELOG.md"])
        self.assertEqual([str(version) for version, _stamp in headings], ["0.1.4", "0.1.3", "0.1.2"])

    def test_an_out_of_order_or_duplicated_ladder_is_refused(self):
        for changelog in (
            "## 0.1.2 - 2026-01-01\n\n## 0.1.4 - 2026-01-02\n",
            "## 0.1.4 - 2026-01-01\n\n## 0.1.4 - 2026-01-02\n",
        ):
            with self.subTest(changelog=changelog.splitlines()[0]):
                with self.assertRaises(contract.ContractError):
                    contract.parse_changelog(changelog)

    def test_a_bad_heading_or_date_is_refused(self):
        for changelog in (
            "## v0.1.4 - 2026-01-01\n",
            "## 0.1.4 - Sometime\n",
            "## 0.1.4 - 2026-13-45\n",
            "# Changelog\n\nno headings here\n",
        ):
            with self.subTest(changelog=changelog.splitlines()[-1]):
                with self.assertRaises(contract.ContractError):
                    contract.parse_changelog(changelog)

    def test_released_history_is_append_only(self):
        base = locks("0.1.3", ["0.1.2"])["CHANGELOG.md"]
        kept = locks("0.1.4", ["0.1.3", "0.1.2"])["CHANGELOG.md"]
        dropped = locks("0.1.4", ["0.1.3"])["CHANGELOG.md"]
        contract.require_appended_changelog(base, kept)
        with self.assertRaises(contract.ContractError):
            contract.require_appended_changelog(base, dropped)


class TheClassifier(GitFixture):
    def test_a_documentation_only_range_classifies_no_artifact(self):
        head = self.repository.commit(
            {"README.md": "changed\n", "docs/design.md": "notes\n", ".gitignore": "/target/\n"},
            "docs",
        )
        verdict = self.classify(self.base, head)
        self.assertEqual(verdict["class"], "no-artifact")
        self.assertEqual(verdict["version"], "0.1.0")
        self.assertEqual(verdict["commits"], 1)

    def test_a_code_change_with_one_exact_patch_classifies_artifact(self):
        head = self.repository.commit(
            {**locks("0.1.1", ["0.1.0"]), "src.rs": "fn main() { }\n"}, "feature"
        )
        verdict = self.classify(self.base, head)
        self.assertEqual(verdict["class"], "artifact")
        self.assertEqual(verdict["tag"], "v0.1.1")

    def test_a_code_change_with_an_unchanged_version_denies(self):
        head = self.repository.commit({"src.rs": "fn main() { /* edited */ }\n"}, "unversioned")
        with self.assertRaises(contract.ContractError):
            self.classify(self.base, head)

    def test_a_documentation_range_that_touches_a_lock_denies(self):
        # CHANGELOG.md and VERSION sit OUTSIDE the documentation allowlist
        # precisely so a no-release range can never claim one.
        head = self.repository.commit({"CHANGELOG.md": "# Changelog\n\n## 0.1.0 - Unreleased\n"}, "x")
        with self.assertRaises(contract.ContractError):
            self.classify(self.base, head)

    def test_a_non_markdown_file_under_docs_is_not_documentation(self):
        head = self.repository.commit({"docs/diagram.svg": "<svg/>\n"}, "asset")
        with self.assertRaises(contract.ContractError):
            self.classify(self.base, head)
        self.assertFalse(contract.is_documentation_path("docs/diagram.svg"))
        self.assertFalse(contract.is_documentation_path("nested/AGENTS.md"))
        self.assertTrue(contract.is_documentation_path("docs/nested/deep.md"))

    def test_a_workflow_contract_or_test_only_range_classifies_no_artifact(self):
        # Requirement 10: nothing shipped is built from these paths, so a range
        # confined to them is no release of byte-identical product.
        head = self.repository.commit({
            "Makefile": "check:\n",
            ".github/workflows/pr-gate.yml": "name: gate\n",
            "scripts/ci/test_x.py": "pass\n",
            "scripts/validation/run.sh": "true\n",
            "plugin/test/fake.mjs": "export {};\n",
            "crates/obsyncd/tests/api.rs": "#[test] fn t() {}\n",
        }, "ci")
        verdict = self.classify(self.base, head)
        self.assertEqual((verdict["class"], verdict["version"]), ("no-artifact", "0.1.0"))
        self.assertTrue(contract.docs_only(self.root, self.base, self.base) is True)
        self.assertFalse(contract.docs_only(self.root, self.base, head),
                         "a workflow change still runs every end-to-end job")
        self.assertFalse(contract.is_documentation_path("Makefile"), "and so does a Makefile change")

    def test_a_shipped_input_without_a_release_step_still_denies(self):
        # The Dockerfile, the lockfiles, the toolchain pin and the product
        # source are what the bytes are built from; and a name that merely
        # STARTS like a no-artifact tree is not inside it.
        for path in ("Dockerfile", "Cargo.lock", "plugin/package-lock.json", "rust-toolchain.toml",
                     ".dockerignore", "plugin/src/main.ts", "plugin/tests/x.mjs", ".githubx/a.yml",
                     "scripts/cix/a.py", "crates/obsyncd/src/tests/a.rs", "chart/templates/x.yaml",
                     "Makefile.in", "plugin/Makefile", "GNUmakefile"):
            with self.subTest(path=path):
                self.assertFalse(contract.is_no_artifact_path(path))
        head = self.repository.commit({"Dockerfile": "FROM scratch\n"}, "image")
        with self.assertRaisesRegex(contract.ContractError, "without one exact release step: Dockerfile"):
            self.classify(self.base, head)

    # These two are what earns the Makefile its place in NO_ARTIFACT_FILES. A
    # change that has CI build with it, or lets an image stage read it, takes it
    # out again.
    def test_ci_asks_the_makefile_for_nothing_but_help(self):
        root = Path(__file__).resolve().parents[2]
        for path in (path for folder in (".github/workflows", "scripts/ci", "cli")
                     for path in sorted((root / folder).iterdir())):
            if path.is_dir() or path.suffix == ".md" or path.name.startswith("test_"):
                continue
            code = "\n".join(map(strip_comment, path.read_text(encoding="utf-8").splitlines()))
            # In a shell any word can be the command ("could not make" is prose);
            # a program has to name it in a string.
            shell = path.suffix in (".yml", ".sh", ".ps1")
            with self.subTest(path=path.name):
                self.assertNotRegex(code, r"(?<!not )\bg?make\b(?! (-f \S+ )?help\b)" if shell else r"[\"'`]g?make\b")

    def test_no_image_stage_can_read_the_makefile(self):
        root = Path(__file__).resolve().parents[2]
        dockerfile = (root / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")
        self.assertNotIn("--mount", dockerfile, "a mount can read the context without a COPY")
        copies = [line.split() for line in re.findall(r"(?im)^\s*(?:COPY|ADD)\s(.*)", dockerfile)]
        sources = [word for words in copies if not any(word.startswith("--from=") for word in words)
                   for word in words[:-1] if not word.startswith("--")]
        self.assertTrue(sources, "the Dockerfile copies nothing, so this checks nothing")
        for source in sources:
            with self.subTest(source=source):
                self.assertTrue((root / source).exists(), "a pattern could match the Makefile, so name the path")
                self.assertNotIn((root / source).resolve(), (root / "Makefile", root))

    def test_no_release_lock_is_a_no_artifact_path(self):
        for path in (*contract.RELEASE_LOCK_PATHS, "plugin/manifest.json"):
            with self.subTest(lock=path):
                self.assertFalse(contract.is_no_artifact_path(path))

    def test_documentation_alone_is_docs_only(self):
        head = self.repository.commit({"docs/x.md": "notes\n", "AGENTS.md": "contract\n"}, "docs")
        self.assertTrue(contract.docs_only(self.root, self.base, head))
        mixed = self.repository.commit({"plugin/test/a.mjs": "export {};\n"}, "test")
        self.assertFalse(contract.docs_only(self.root, self.base, mixed))
        with self.assertRaises(contract.ContractError):
            contract.docs_only(self.root, "0" * 40, head)

    def test_a_skipped_or_reverted_patch_denies(self):
        skipped = self.repository.commit({**locks("0.1.3", ["0.1.0"]), "src.rs": "x\n"}, "skip")
        with self.assertRaises(contract.ContractError):
            self.classify(self.base, skipped)

    def test_two_release_boundaries_in_one_range_deny(self):
        first = self.repository.commit({**locks("0.1.1", ["0.1.0"]), "src.rs": "a\n"}, "one")
        second = self.repository.commit(
            {**locks("0.1.2", ["0.1.1", "0.1.0"]), "src.rs": "b\n"}, "two"
        )
        self.assertEqual(self.classify(self.base, first)["tag"], "v0.1.1")
        with self.assertRaises(contract.ContractError) as refusal:
            self.classify(self.base, second)
        # The message matters, and not for tidiness: "exactly one release
        # boundary" tells an author their RANGE spans two releases, where the
        # release-step backstop underneath would only say the head version is
        # wrong -- and would send them to change the version rather than to
        # re-cut the branch.
        self.assertIn("exactly one release boundary", str(refusal.exception))

    def test_a_multi_commit_rebase_range_is_one_release(self):
        # A squash merge is one commit; an allowed rebase merge installs
        # several. The final tree is one release intent either way.
        self.repository.commit({"src.rs": "step one\n", **locks("0.1.1", ["0.1.0"])}, "bump")
        head = self.repository.commit({"src.rs": "step two\n"}, "follow-up")
        verdict = self.classify(self.base, head)
        self.assertEqual((verdict["class"], verdict["tag"]), ("artifact", "v0.1.1"))

    def test_an_unresolvable_or_reversed_range_denies(self):
        head = self.repository.commit({"README.md": "x\n"}, "docs")
        for base, target in ((head, self.base), ("0" * 40, head), (self.base, "z" * 40)):
            with self.subTest(base=base[:8]):
                with self.assertRaises(contract.ContractError):
                    self.classify(base, target)

    def test_the_release_window_recovers_the_last_boundary(self):
        head = self.repository.commit({**locks("0.1.1", ["0.1.0"]), "src.rs": "a\n"}, "bump")
        window = contract.discover_transition_window(self.root, head)
        self.assertEqual(window.base_sha, self.base)
        self.assertEqual(window.intent.tag, "v0.1.1")

    def test_first_parent_cross_checks_the_whole_mainline_not_only_the_range(self):
        # A range can look perfect while the history UNDER it is broken. Here
        # 0.1.0 -> 0.1.2 skips a patch outside the measured range; the range
        # 0.1.2 -> 0.1.3 is itself one clean boundary. Without the mainline
        # cross-check that publishes; with it, the push denies.
        skipped = self.repository.commit({**locks("0.1.2", ["0.1.0"]), "src.rs": "a\n"}, "skip")
        head = self.repository.commit(
            {**locks("0.1.3", ["0.1.2", "0.1.0"]), "src.rs": "b\n"}, "next"
        )
        self.assertEqual(self.classify(skipped, head)["tag"], "v0.1.3")
        with self.assertRaises(contract.ContractError):
            self.classify(skipped, head, first_parent=True)

    def test_first_parent_accepts_a_range_whose_mainline_is_sound(self):
        first = self.repository.commit({**locks("0.1.1", ["0.1.0"]), "src.rs": "a\n"}, "one")
        second = self.repository.commit(
            {**locks("0.1.2", ["0.1.1", "0.1.0"]), "src.rs": "b\n"}, "two"
        )
        self.assertEqual(self.classify(first, second, first_parent=True)["tag"], "v0.1.2")


class TheReleaseLedger(GitFixture):
    """`owed`: every version main advanced to, and how far its delivery got."""

    def setUp(self) -> None:
        super().setUp()
        # The base carries 0.1.0 from its first commit, so the ledger starts
        # at the first version main ADVANCED to.
        self.boundaries = {"0.1.0": self.base}
        self.chain("0.1.1", "0.1.2")

    def chain(self, *versions: str) -> None:
        history = [str(v) for v in sorted(map(contract.Version.parse, self.boundaries), reverse=True)]
        for version in versions:
            self.boundaries[version] = self.repository.commit(
                {**locks(version, history), "src.rs": version}, version)
            history.insert(0, version)

    def release(self, tag: str, **overrides: object) -> dict:
        return {"tag_name": tag, "draft": False, "prerelease": False, "immutable": True,
                "assets": [{"name": f"obsync-{tag}-release-manifest.json"}], **overrides}

    def ledger(self, releases: list) -> dict[str, str]:
        return {entry["version"]: entry["state"]
                for entry in contract.release_ledger(self.root, "HEAD", releases)}

    def test_each_version_takes_the_state_its_delivery_reached(self):
        self.assertEqual(self.ledger([]), {"0.1.1": "owed", "0.1.2": "owed"})
        self.repository.git("tag", "v0.1.1", self.boundaries["0.1.1"])
        self.repository.git("tag", "v0.1.2", self.boundaries["0.1.2"])
        self.assertEqual(self.ledger([self.release("v0.1.1"), self.release("v0.1.2", immutable=False)]),
                         {"0.1.1": "verified", "0.1.2": "published"})
        self.assertEqual(self.ledger([self.release("v0.1.1", draft=True)]), {"0.1.1": "tagged", "0.1.2": "tagged"})
        for flaw in ({"assets": []}, {"prerelease": True}):
            with self.subTest(flaw=sorted(flaw)):
                self.assertEqual(self.ledger([self.release("v0.1.1", **flaw)])["0.1.1"], "published")

    def test_an_untagged_version_is_owed_and_refused_from_the_threshold_on(self):
        # 0.1.1 to 0.1.10 sit below OWED_FROM and are reported, never refused;
        # 0.1.11 is the first version an untagged merge makes a failure.
        self.chain("0.1.3", "0.1.4", "0.1.5", "0.1.6", "0.1.7", "0.1.8", "0.1.9", "0.1.10")
        ledger = contract.release_ledger(self.root, "HEAD", [])
        self.assertEqual({entry["state"] for entry in ledger}, {"owed"})
        self.assertEqual(contract.owed_versions(ledger), [])
        self.chain("0.1.11")
        ledger = contract.release_ledger(self.root, "HEAD", [])
        self.assertEqual(contract.owed_versions(ledger), ["0.1.11"])
        self.assertEqual(ledger[-1]["commit"], self.boundaries["0.1.11"])
        self.repository.git("tag", "0.1.11", self.boundaries["0.1.11"])
        self.assertEqual(contract.owed_versions(contract.release_ledger(self.root, "HEAD", [])), [])

    def test_the_command_prints_the_ledger_and_fails_on_an_owed_version(self):
        self.chain("0.1.3", "0.1.4", "0.1.5", "0.1.6", "0.1.7", "0.1.8", "0.1.9", "0.1.10", "0.1.11")
        pages = self.root / "releases.json"  # untracked: the ledger reads history, not the tree
        pages.write_text(json.dumps([[self.release("v0.1.1")], []]), encoding="utf-8")
        self.repository.git("tag", "v0.1.1", self.boundaries["0.1.1"])
        argv = ["owed", "--repository", str(self.root), "--head", "main", "--releases-json", str(pages)]
        printed, refused = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(refused):
            self.assertEqual(contract.main(argv), 1)
        self.assertIn(f"verified  v0.1.1   {self.boundaries['0.1.1']}", printed.getvalue())
        self.assertIn("DENY: owed versions with no tag: 0.1.11", refused.getvalue())
        self.repository.git("tag", "0.1.11", self.boundaries["0.1.11"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(contract.main(argv), 0)

    def test_a_tag_off_main_or_at_another_version_is_refused(self):
        # Off main but AT the version, so only the mainline guard can refuse it.
        tree = self.repository.git("rev-parse", f"{self.boundaries['0.1.1']}^{{tree}}")
        side = self.repository.git("commit-tree", "-p", self.base, "-m", "side", tree)
        self.repository.git("tag", "v0.1.1", side)
        with self.assertRaisesRegex(contract.ContractError, "does not name a main commit"):
            contract.release_ledger(self.root, "HEAD", [])
        self.repository.git("tag", "-f", "v0.1.1", self.base)
        with self.assertRaisesRegex(contract.ContractError, "does not name a main commit"):
            contract.release_ledger(self.root, "HEAD", [])

    def test_a_repeated_or_nameless_release_is_refused(self):
        for listing in ([self.release("v0.1.0"), self.release("v0.1.0")], [{"draft": False}]):
            with self.subTest(listing=len(listing)):
                with self.assertRaises(contract.ContractError):
                    contract.release_ledger(self.root, "HEAD", listing)


class TheReleaseStepRanges(unittest.TestCase):
    """Minor and major steps through the very walk a patch step takes.

    The base is this repository's real shape when the rule was generalised --
    0.1.18, past the `Version.legacy` tag threshold -- so the tags these ranges
    claim are the bare ones Obsidian's installer requires rather than the
    `v`-prefixed names releases through 0.1.10 keep. The root commit carries
    all seven locks, so the whole mainline is one boundary per range and every
    assertion below can be taken with `--first-parent`, the way the push and
    the publisher take it.
    """

    LADDER = [f"0.1.{patch}" for patch in range(17, 10, -1)]

    def setUp(self) -> None:
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.repository = Repository(Path(self._directory.name))
        self.root = self.repository.root
        self.base = self.repository.commit(
            {**locks("0.1.18", self.LADDER), "src.rs": "fn main() {}\n"}, "base"
        )

    def head(self, version: str) -> str:
        return self.repository.commit(
            {**locks(version, ["0.1.18", *self.LADDER]), "src.rs": f"// {version}\n"},
            f"release {version}",
        )

    def classify(self, head: str) -> dict:
        return contract.classify_transition(self.root, self.base, head, first_parent=True)

    def test_a_patch_step_classifies_artifact(self):
        verdict = self.classify(self.head("0.1.19"))
        self.assertEqual((verdict["class"], verdict["tag"]), ("artifact", "0.1.19"))

    def test_a_minor_step_classifies_artifact(self):
        verdict = self.classify(self.head("0.2.0"))
        self.assertEqual((verdict["class"], verdict["version"], verdict["tag"]),
                         ("artifact", "0.2.0", "0.2.0"))

    def test_a_major_step_reaches_1_0_0_with_the_names_the_installer_reads(self):
        # The whole point of the generalisation: 1.0.0 must be reachable, and
        # the three names a release is published under must be the 1.0.0 ones.
        head = self.head("1.0.0")
        verdict = self.classify(head)
        self.assertEqual((verdict["class"], verdict["version"], verdict["tag"]),
                         ("artifact", "1.0.0", "1.0.0"))
        one = contract.Version.parse("1.0.0")
        self.assertEqual((one.plugin_id, one.image_tag), ("obsync-private-sync", "v1.0.0"))
        window = contract.discover_transition_window(self.root, head)
        self.assertEqual((window.base_sha, window.intent.tag), (self.base, "1.0.0"))

    def test_a_skip_or_an_incomplete_step_denies(self):
        # 0.1.21 and 0.3.0 skip; 2.0.0 skips a major; 1.1.0, 1.0.1 and 0.2.1
        # advance a field without zeroing the fields below it, which is the
        # mutant a "compare only the advanced field" rule would let through.
        for version in ("0.1.21", "0.3.0", "2.0.0", "1.1.0", "1.0.1", "0.2.1"):
            with self.subTest(version=version):
                head = self.head(version)
                with self.assertRaises(contract.ContractError):
                    self.classify(head)
                self.repository.git("reset", "-q", "--hard", self.base)
                self.repository.git("clean", "-qfd")

    def test_two_release_boundaries_in_one_range_still_deny(self):
        # A minor step and a major step in one range is still two releases.
        first = self.head("0.2.0")
        second = self.repository.commit(
            {**locks("1.0.0", ["0.2.0", "0.1.18", *self.LADDER]), "src.rs": "// two\n"}, "major"
        )
        self.assertEqual(self.classify(first)["tag"], "0.2.0")
        with self.assertRaises(contract.ContractError) as refusal:
            self.classify(second)
        self.assertIn("exactly one release boundary", str(refusal.exception))


class GenesisFixture(unittest.TestCase):
    """A repository born the way GitHub creates one: README.md and LICENSE."""

    def setUp(self) -> None:
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.repository = Repository(Path(self._directory.name))
        self.root = self.repository.root
        self.base = self.repository.commit(
            {"README.md": "# obsync\n", "LICENSE": "MIT\n"}, "Initial commit"
        )

    def classify(self, head: str, first_parent: bool = False) -> dict:
        return contract.classify_transition(
            self.root, self.base, head, first_parent=first_parent
        )


class TheGenesisRange(GenesisFixture):
    def test_the_root_commit_carries_no_release_lock(self):
        # The premise. If this ever stops holding the rule below is dead code.
        self.assertEqual(contract._locks_present(self.root, self.base), set())

    def test_a_complete_first_release_classifies_artifact(self):
        head = self.repository.commit(
            {**locks("0.1.0"), "crates/obsyncd/src/main.rs": "fn main() {}\n"}, "bootstrap"
        )
        verdict = self.classify(head)
        self.assertEqual(verdict["class"], "artifact")
        self.assertEqual(verdict["tag"], "v0.1.0")
        self.assertEqual(verdict["base_sha"], self.base)
        self.assertEqual(verdict["source_sha"], head)

    def test_the_post_merge_classification_agrees(self):
        # release-after-main re-derives with --first-parent, so v0.1.0 only
        # gets its Release if the genesis rule survives that path too.
        head = self.repository.commit({**locks("0.1.0"), "src.rs": "fn main() {}\n"}, "bootstrap")
        self.assertEqual(self.classify(head, first_parent=True)["tag"], "v0.1.0")

    def test_the_publisher_can_recover_the_genesis_window(self):
        # `release-window` binds the version and tag the publisher tags with.
        # Without a genesis boundary in the mainline it denies v0.1.0 forever.
        head = self.repository.commit({**locks("0.1.0"), "src.rs": "x\n"}, "bootstrap")
        window = contract.discover_transition_window(self.root, head)
        self.assertEqual(window.base_sha, self.base)
        self.assertEqual(window.intent.tag, "v0.1.0")

    def test_a_linear_multi_commit_genesis_range_is_one_release(self):
        # The composed train is a linear chain, so the locks arrive across
        # several commits rather than all at once.
        self.repository.commit({"Cargo.toml": locks("0.1.0")["Cargo.toml"]}, "workspace")
        self.repository.commit(
            {"chart/Chart.yaml": locks("0.1.0")["chart/Chart.yaml"]}, "chart"
        )
        head = self.repository.commit({**locks("0.1.0"), "src.rs": "x\n"}, "the rest")
        self.assertEqual(self.classify(head, first_parent=True)["tag"], "v0.1.0")
        self.assertEqual(
            contract.discover_transition_window(self.root, head).intent.tag, "v0.1.0"
        )

    def test_one_lock_missing_at_head_denies_by_name(self):
        for absent in contract.RELEASE_LOCK_PATHS:
            with self.subTest(absent=absent):
                snapshot = {key: value for key, value in locks("0.1.0").items() if key != absent}
                head = self.repository.commit({**snapshot, "src.rs": "x\n"}, "partial")
                with self.assertRaises(contract.ContractError) as refusal:
                    self.classify(head)
                self.assertIn("genesis range", str(refusal.exception))
                self.assertIn(absent, str(refusal.exception))
                self.repository.git("reset", "-q", "--hard", self.base)
                self.repository.git("clean", "-qfd")

    def test_locks_disagreeing_at_head_deny(self):
        snapshot = {**locks("0.1.0"), "manifest.json": locks("0.1.1")["manifest.json"]}
        head = self.repository.commit({**snapshot, "src.rs": "x\n"}, "disagreeing")
        with self.assertRaises(contract.ContractError):
            self.classify(head)

    def test_a_lock_edited_after_it_was_introduced_denies(self):
        # The per-commit walk only ever looks at INTRODUCTIONS, so a lock
        # introduced correctly and then edited later in the range is invisible
        # to it. Only the head snapshot sees that, which is why genesis runs
        # the same validate_snapshot every other range runs rather than
        # trusting its own walk.
        self.repository.commit({**locks("0.1.0"), "src.rs": "a\n"}, "all seven at 0.1.0")
        head = self.repository.commit(
            {"manifest.json": locks("0.1.1")["manifest.json"]}, "edit one lock"
        )
        with self.assertRaises(contract.ContractError):
            self.classify(head)

    def test_a_middle_commit_introducing_a_lock_at_another_version_denies(self):
        # The head is perfectly consistent; only the INTRODUCTION disagrees.
        # Without the per-commit check this range would classify artifact.
        self.repository.commit({"VERSION": "0.9.9\n"}, "wrong version first")
        head = self.repository.commit({**locks("0.1.0"), "src.rs": "x\n"}, "reconciled at the tip")
        with self.assertRaises(contract.ContractError) as refusal:
            self.classify(head)
        self.assertIn("genesis range", str(refusal.exception))
        self.assertIn("0.9.9", str(refusal.exception))

    def test_removing_a_lock_inside_the_range_denies(self):
        # A removal is how an author could otherwise dodge the introduction
        # check: introduce at the wrong version, delete, re-introduce.
        self.repository.commit({"VERSION": "0.1.0\n"}, "introduce")
        self.repository.git("rm", "-q", "VERSION")
        self.repository.git("commit", "-q", "-m", "remove\n\n- Opus5")
        head = self.repository.commit({**locks("0.1.0"), "src.rs": "x\n"}, "re-introduce")
        with self.assertRaises(contract.ContractError) as refusal:
            self.classify(head)
        self.assertIn("removes release lock", str(refusal.exception))

    def test_a_documentation_only_range_from_a_lock_less_base_denies(self):
        # Deliberate: a no-artifact verdict here would retain a version that
        # does not exist yet.
        head = self.repository.commit({"docs/design.md": "notes\n"}, "docs")
        with self.assertRaises(contract.ContractError) as refusal:
            self.classify(head)
        self.assertIn("genesis range", str(refusal.exception))

    def test_a_base_carrying_one_lock_takes_the_ordinary_rules(self):
        # Genesis is unreachable the moment main carries a lock. A base with
        # only VERSION is NOT genesis, so it denies exactly as it does today --
        # and the message must be the ordinary one, not the genesis one.
        base = self.repository.commit({"VERSION": "0.1.0\n"}, "only VERSION")
        head = self.repository.commit({"src.rs": "fn main() {}\n"}, "code, no bump")
        with self.assertRaises(contract.ContractError) as refusal:
            contract.classify_transition(self.root, base, head, first_parent=False)
        self.assertNotIn("genesis", str(refusal.exception))
        self.assertIn("without one exact release step", str(refusal.exception))

    def test_the_second_release_uses_the_ordinary_rules_again(self):
        # The lock-less root is still in the mainline forever, so the genesis
        # boundary must not keep winning: 0.1.1 has to advance from 0.1.0.
        first = self.repository.commit({**locks("0.1.0"), "src.rs": "a\n"}, "bootstrap")
        second = self.repository.commit(
            {**locks("0.1.1", ["0.1.0"]), "src.rs": "b\n"}, "next"
        )
        verdict = contract.classify_transition(
            self.root, first, second, first_parent=True
        )
        self.assertEqual(verdict["tag"], "v0.1.1")
        window = contract.discover_transition_window(self.root, second)
        self.assertEqual((window.base_sha, window.intent.tag), (first, "v0.1.1"))

    def test_a_skipped_patch_after_genesis_still_denies(self):
        self.repository.commit({**locks("0.1.0"), "src.rs": "a\n"}, "bootstrap")
        skipped = self.repository.commit({**locks("0.1.2", ["0.1.0"]), "src.rs": "b\n"}, "skip")
        with self.assertRaises(contract.ContractError):
            contract.discover_transition_window(self.root, skipped)

    def test_walk_genesis_refuses_a_base_that_carries_a_lock(self):
        # Called directly it must not accept what the classifier would never
        # route to it; a helper that trusts its caller is a helper waiting to
        # be called by a second one.
        base = self.repository.commit({"VERSION": "0.1.0\n"}, "only VERSION")
        head = self.repository.commit({**locks("0.1.0"), "src.rs": "x\n"}, "rest")
        with self.assertRaises(contract.ContractError):
            contract.walk_genesis(self.root, base, head, [head])


class ChartDigestSubstitution(unittest.TestCase):
    VALUES = locks("0.1.0")["chart/values.yaml"]

    def test_the_committed_sentinel_is_substituted_exactly_once(self):
        embedded = contract.embed_chart_image_digest(self.VALUES, IMAGE_DIGEST)
        self.assertIn(f"digest: {IMAGE_DIGEST}", embedded)
        self.assertNotIn(SENTINEL, embedded)
        contract.assert_chart_image_digest(embedded, IMAGE_DIGEST)

    def test_substituting_a_second_time_is_refused(self):
        embedded = contract.embed_chart_image_digest(self.VALUES, IMAGE_DIGEST)
        with self.assertRaises(contract.ContractError):
            contract.embed_chart_image_digest(embedded, CHART_DIGEST)

    def test_the_sentinel_can_never_be_the_published_digest(self):
        for digest in (SENTINEL, "sha256:abc", "SHA256:" + "1" * 64, ""):
            with self.subTest(digest=digest[:16]):
                with self.assertRaises(contract.ContractError):
                    contract.embed_chart_image_digest(self.VALUES, digest)

    def test_an_unsubstituted_or_wrong_digest_fails_the_assertion(self):
        with self.assertRaises(contract.ContractError):
            contract.assert_chart_image_digest(self.VALUES, IMAGE_DIGEST)
        embedded = contract.embed_chart_image_digest(self.VALUES, IMAGE_DIGEST)
        with self.assertRaises(contract.ContractError):
            contract.assert_chart_image_digest(embedded, CHART_DIGEST)


def workflow_run_event(**overrides: object) -> dict:
    run = {
        "name": contract.EXPECTED_WORKFLOW,
        "path": contract.EXPECTED_WORKFLOW_PATH,
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "head_branch": "main",
        "head_sha": "a" * 40,
        "head_repository": {"full_name": REPOSITORY},
    }
    run.update(overrides)
    return {"repository": {"full_name": REPOSITORY}, "workflow_run": run}


def main_run_record(**overrides: object) -> dict:
    record = {
        "id": 42,
        "name": contract.EXPECTED_WORKFLOW,
        "path": contract.EXPECTED_WORKFLOW_PATH,
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "head_branch": "main",
        "head_sha": "a" * 40,
        "repository": {"full_name": REPOSITORY},
        "head_repository": {"full_name": REPOSITORY},
    }
    record.update(overrides)
    return record


def jobs_record(expected: dict, run_id: int = 42, source_sha: str = "a" * 40) -> dict:
    jobs = [
        {
            "id": index + 1,
            "run_id": run_id,
            "head_sha": source_sha,
            "name": name,
            "status": "completed",
            "conclusion": conclusion,
        }
        for index, (name, conclusion) in enumerate(sorted(expected.items()))
    ]
    return {"total_count": len(jobs), "jobs": jobs}


class EventAndRunRecords(unittest.TestCase):
    def test_the_exact_successful_main_event_resolves_its_head(self):
        self.assertEqual(
            contract.plan_workflow_run(workflow_run_event(), REPOSITORY), "a" * 40
        )

    def test_every_foreign_event_field_denies(self):
        for override in (
            {"conclusion": "failure"},
            {"event": "pull_request"},
            {"head_branch": "topic"},
            {"status": "in_progress"},
            {"name": "Other"},
            {"path": ".github/workflows/other.yml"},
            {"head_repository": {"full_name": "someone/else"}},
            {"head_sha": "not-a-sha"},
        ):
            with self.subTest(override=sorted(override)):
                with self.assertRaises(contract.ContractError):
                    contract.plan_workflow_run(workflow_run_event(**override), REPOSITORY)

    def test_a_foreign_repository_denies(self):
        with self.assertRaises(contract.ContractError):
            contract.plan_workflow_run(workflow_run_event(), "someone/else")

    def test_the_main_run_record_binds_run_id_and_source(self):
        self.assertEqual(
            contract.validate_main_run_record(
                main_run_record(),
                expected_repository=REPOSITORY,
                expected_run_id=42,
                expected_source_sha="a" * 40,
            ),
            "a" * 40,
        )
        for override, run_id in (
            ({}, 43),
            ({"id": 43}, 42),
            ({"conclusion": "cancelled"}, 42),
            ({"head_sha": "b" * 40}, 42),
            ({"repository": {"full_name": "someone/else"}}, 42),
        ):
            with self.subTest(override=sorted(override), run_id=run_id):
                with self.assertRaises(contract.ContractError):
                    contract.validate_main_run_record(
                        main_run_record(**override),
                        expected_repository=REPOSITORY,
                        expected_run_id=run_id,
                        expected_source_sha="a" * 40,
                    )

    def test_the_job_inventory_is_exact_in_both_directions(self):
        expected = contract.EXPECTED_MAIN_JOBS
        self.assertEqual(
            contract.validate_main_jobs_record(
                jobs_record(expected), expected_run_id=42, expected_source_sha="a" * 40
            ),
            "a" * 40,
        )
        missing = dict(expected)
        missing.pop("gate")
        extra = {**expected, "surprise": "success"}
        wrong = {**expected, "gate": "skipped"}
        # A RENAMED job keeps the count identical, so only the per-job foreign
        # name refusal can catch it -- and a rename is the realistic way a job
        # leaves the inventory the publisher authorizes against.
        renamed = dict(expected)
        renamed["aggregate"] = renamed.pop("gate")
        for label, inventory in (
            ("missing", missing),
            ("extra", extra),
            ("wrong", wrong),
            ("renamed", renamed),
        ):
            with self.subTest(inventory=label):
                with self.assertRaises(contract.ContractError):
                    contract.validate_main_jobs_record(
                        jobs_record(inventory),
                        expected_run_id=42,
                        expected_source_sha="a" * 40,
                    )

    def test_a_job_from_another_run_or_sha_denies(self):
        for record in (
            jobs_record(contract.EXPECTED_MAIN_JOBS, run_id=99),
            jobs_record(contract.EXPECTED_MAIN_JOBS, source_sha="b" * 40),
        ):
            with self.subTest():
                with self.assertRaises(contract.ContractError):
                    contract.validate_main_jobs_record(
                        record, expected_run_id=42, expected_source_sha="a" * 40
                    )

    def test_a_lying_total_count_denies(self):
        record = jobs_record(contract.EXPECTED_MAIN_JOBS)
        record["total_count"] = 99
        with self.assertRaises(contract.ContractError):
            contract.validate_main_jobs_record(
                record, expected_run_id=42, expected_source_sha="a" * 40
            )

    def test_codeql_runs_resolve_pending_success_and_denial(self):
        def runs(**overrides: object) -> dict:
            run = {
                "id": 7,
                "name": contract.EXPECTED_CODEQL_WORKFLOW,
                "path": contract.EXPECTED_CODEQL_WORKFLOW_PATH,
                "event": "push",
                "head_branch": "main",
                "head_sha": "a" * 40,
                "status": "completed",
                "conclusion": "success",
                "repository": {"full_name": REPOSITORY},
                "head_repository": {"full_name": REPOSITORY},
            }
            run.update(overrides)
            return {"total_count": 1, "workflow_runs": [run]}

        resolve = lambda record: contract.classify_codeql_run_record(  # noqa: E731
            record, expected_repository=REPOSITORY, expected_source_sha="a" * 40
        )
        self.assertEqual(resolve(runs()), 7)
        self.assertIsNone(resolve({"total_count": 0, "workflow_runs": []}))
        self.assertIsNone(resolve(runs(status="in_progress", conclusion=None)))
        for override in (
            {"conclusion": "cancelled"},
            {"conclusion": "failure"},
            {"head_sha": "b" * 40},
            {"event": "schedule"},
            {"status": "queued"},
        ):
            with self.subTest(override=sorted(override)):
                with self.assertRaises(contract.ContractError):
                    resolve(runs(**override))

    def test_every_codeql_job_is_required(self):
        self.assertEqual(
            contract.validate_codeql_jobs_record(
                jobs_record(contract.EXPECTED_CODEQL_JOBS, run_id=7),
                expected_run_id=7,
                expected_source_sha="a" * 40,
            ),
            "a" * 40,
        )
        # Each job dropped in turn: an analysis leg that did not run, and the
        # `dispositions` job that decides whether the alerts those legs
        # produced are covered. A release cut from either is unauthorized.
        for absent in contract.EXPECTED_CODEQL_JOBS:
            with self.subTest(absent=absent):
                remaining = {
                    name: conclusion
                    for name, conclusion in contract.EXPECTED_CODEQL_JOBS.items()
                    if name != absent
                }
                with self.assertRaises(contract.ContractError):
                    contract.validate_codeql_jobs_record(
                        jobs_record(remaining, run_id=7),
                        expected_run_id=7,
                        expected_source_sha="a" * 40,
                    )


class PublisherAuthority(GitFixture):
    def setUp(self):
        super().setUp()
        self.base = self.repository.commit(locks("0.1.11", ["0.1.0"]), "native publication locks")

    def arguments(self, **overrides: str) -> dict:
        base = {
            "source_sha": self.base,
            "checkout_sha": self.base,
            "workflow_sha": self.base,
            "ref": "refs/heads/main",
            "event_name": "workflow_dispatch",
            "repository": REPOSITORY,
            "workflow_ref": f"{REPOSITORY}/{contract.EXPECTED_PUBLISHER_PATH}@refs/heads/main",
            "image": IMAGE,
            "chart": CHART,
        }
        base.update(overrides)
        return base

    def test_the_authorized_publisher_resolves_its_intent(self):
        intent = contract.validate_publisher(self.root, **self.arguments())
        self.assertEqual((intent.source_sha, intent.tag), (self.base, "0.1.11"))

    def test_publisher_refuses_duplicate_and_dangling_legacy_manifests(self):
        legacy = self.root / "plugin/manifest.json"
        legacy.parent.mkdir(exist_ok=True)
        legacy.write_text((self.root / "manifest.json").read_text())
        with self.assertRaisesRegex(contract.ContractError, "canonical root"):
            contract.validate_publisher(self.root, **self.arguments())
        legacy.unlink()
        legacy.symlink_to("missing-manifest.json")
        with self.assertRaisesRegex(contract.ContractError, "canonical root"):
            contract.validate_publisher(self.root, **self.arguments())

    def test_migrated_publisher_cannot_republish_legacy_versions(self):
        self.base = self.repository.commit(locks("0.1.10", ["0.1.0"]))
        with self.assertRaisesRegex(contract.ContractError, "cannot publish a legacy"):
            contract.validate_publisher(self.root, **self.arguments())

    def test_every_unauthorized_shape_denies(self):
        for override in (
            {"event_name": "push"},
            {"ref": "refs/heads/topic"},
            {"workflow_ref": f"{REPOSITORY}/.github/workflows/other.yml@refs/heads/main"},
            {"workflow_ref": f"{REPOSITORY}/{contract.EXPECTED_PUBLISHER_PATH}@refs/heads/topic"},
            {"repository": "someone/else"},
            {"image": "ghcr.io/someone/else"},
            {"chart": "ghcr.io/someone/charts/else"},
            {"checkout_sha": "b" * 40},
            {"workflow_sha": "b" * 40},
            {"workflow_sha": "not-a-sha"},
            {"source_sha": "not-a-sha"},
        ):
            with self.subTest(override=sorted(override)):
                with self.assertRaises(contract.ContractError):
                    contract.validate_publisher(self.root, **self.arguments(**override))


def manifest_arguments(**overrides: object) -> dict:
    arguments = {
        "repository": REPOSITORY,
        "source_sha": "a" * 40,
        "main_run_id": 42,
        "version": "0.1.4",
        "image": IMAGE,
        "image_digest": IMAGE_DIGEST,
        "chart": CHART,
        "chart_digest": CHART_DIGEST,
        "plugin_digest": PLUGIN_DIGEST,
    }
    arguments.update(overrides)
    return arguments


def node(value: object) -> dict:
    """Narrow one manifest branch, refusing anything that is not a mapping."""
    assert isinstance(value, dict), value
    return value


class TheEvidenceManifest(unittest.TestCase):
    def test_the_manifest_is_deterministic_and_complete(self):
        first = contract.build_release_manifest(**manifest_arguments())
        second = contract.build_release_manifest(**manifest_arguments())
        self.assertEqual(first, second)
        self.assertEqual(first["release"], {"version": "0.1.4", "tag": "v0.1.4"})
        artifacts = node(first["artifacts"])
        image = node(artifacts["image"])
        bundle = node(artifacts["plugin_bundle"])
        self.assertEqual(image["platforms"], ["linux/amd64", "linux/arm64"])
        self.assertEqual(bundle["name"], "obsync-plugin-v0.1.4.zip")
        self.assertEqual(bundle["digest"], PLUGIN_DIGEST)
        self.assertEqual(bundle["contents"], ["main.js", "manifest.json", "styles.css"])
        self.assertEqual(
            image["signature_identity"],
            f"https://github.com/{REPOSITORY}/{contract.EXPECTED_PUBLISHER_PATH}@refs/heads/main",
        )

    def test_a_sentinel_or_malformed_digest_never_reaches_the_manifest(self):
        for override in (
            {"image_digest": SENTINEL},
            {"chart_digest": SENTINEL},
            {"image_digest": "sha256:short"},
            {"plugin_digest": "nope"},
            {"main_run_id": 0},
            {"version": "v0.1.4"},
            {"repository": "someone/else"},
        ):
            with self.subTest(override=sorted(override)):
                with self.assertRaises(contract.ContractError):
                    contract.build_release_manifest(**manifest_arguments(**override))

    def test_the_record_validator_refuses_any_drift(self):
        manifest = contract.build_release_manifest(**manifest_arguments())
        contract.validate_release_manifest_record(manifest, **manifest_arguments())
        drifted = json.loads(json.dumps(manifest))
        node(node(drifted["artifacts"])["image"])["digest"] = CHART_DIGEST
        with self.assertRaises(contract.ContractError):
            contract.validate_release_manifest_record(drifted, **manifest_arguments())

    def test_the_notes_name_every_artifact_by_digest(self):
        notes = contract.build_release_notes(
            contract.build_release_manifest(**manifest_arguments())
        )
        for expected in (
            "## obsync v0.1.4",
            f"{IMAGE}:v0.1.4@{IMAGE_DIGEST}",
            f"{CHART}:0.1.4@{CHART_DIGEST}",
            "obsync-plugin-v0.1.4.zip",
            "obsync-v0.1.4-release-manifest.json",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, notes)

    def test_legacy_notes_ignore_a_changelog_they_are_handed(self):
        """A published body is immutable and the audit re-derives it, so a
        caller that always passes a changelog cannot change one. The shape
        AFTER 1.0.0 is pinned in test_community_release, where a native
        manifest's plugin bundle lives."""
        manifest = contract.build_release_manifest(**manifest_arguments())
        notes = contract.build_release_notes(manifest)
        self.assertIn("See CHANGELOG.md for human-readable changes.", notes)
        self.assertNotIn("### What changed", notes)
        self.assertEqual(notes, contract.build_release_notes(manifest, locks("0.1.4")["CHANGELOG.md"]))


def release_record(state: str = "exact", assets: list | None = None, **overrides: object) -> dict:
    record = {
        "author": {"login": "github-actions[bot]", "id": 41898282},
        "tag_name": "v0.1.4",
        "name": "obsync v0.1.4",
        "body": "notes",
        "prerelease": False,
        "draft": state != "exact",
        "immutable": state == "exact",
        "assets": [] if assets is None else assets,
    }
    record.update(overrides)
    return record


def assets(manifest: bytes) -> list[dict]:
    import hashlib

    return [
        {
            "uploader": {"login": "github-actions[bot]", "id": 41898282},
            "name": "obsync-v0.1.4-release-manifest.json",
            "content_type": "application/json",
            "state": "uploaded",
            "size": len(manifest),
            "digest": "sha256:" + hashlib.sha256(manifest).hexdigest(),
        },
        {
            "uploader": {"login": "github-actions[bot]", "id": 41898282},
            "name": "obsync-plugin-v0.1.4.zip",
            "content_type": "application/zip",
            "state": "uploaded",
            "digest": PLUGIN_DIGEST,
        },
    ]


class ThePublicationStateMachines(unittest.TestCase):
    MANIFEST = b'{"schema":"x"}\n'

    def release_arguments(self) -> dict:
        return {
            "tag": "v0.1.4",
            "title": "obsync v0.1.4",
            "body": "notes",
            "manifest": self.MANIFEST,
            "plugin_digest": PLUGIN_DIGEST,
        }

    def test_the_release_states_classify_absent_prepared_staged_and_exact(self):
        arguments = self.release_arguments()
        self.assertEqual(contract.classify_release_state(404, None, **arguments), "absent")
        self.assertEqual(
            contract.classify_release_state(200, release_record("staged"), **arguments), "prepared"
        )
        self.assertEqual(
            contract.classify_release_state(
                200, release_record("staged", assets(self.MANIFEST)), **arguments
            ),
            "staged",
        )
        self.assertEqual(
            contract.classify_release_state(
                200, release_record("exact", assets(self.MANIFEST)), **arguments
            ),
            "exact",
        )

    def test_a_published_release_must_report_immutable_and_both_assets(self):
        arguments = self.release_arguments()
        for record in (
            release_record("exact", assets(self.MANIFEST), immutable=False),
            release_record("exact", assets(self.MANIFEST)[:1]),
            release_record("exact", assets(self.MANIFEST), prerelease=True),
            release_record("exact", assets(self.MANIFEST), body="different"),
            release_record("exact", assets(self.MANIFEST), tag_name="v0.1.5"),
            release_record(
                "exact", assets(self.MANIFEST), author={"login": "someone", "id": 1}
            ),
        ):
            with self.subTest():
                with self.assertRaises(contract.ContractError):
                    contract.classify_release_state(200, record, **arguments)

    def test_the_terminal_record_check_refuses_a_still_mutable_release(self):
        # The publisher and the audit both call `release-record` DIRECTLY, on
        # a Release they expect to be published. Reached that way there is no
        # classifier upstream to have derived the state, so this is the only
        # thing standing between "we published" and "a draft still sitting
        # there, editable, that we called immutable".
        for record in (
            release_record("staged", assets(self.MANIFEST)),
            release_record("exact", assets(self.MANIFEST), immutable=False),
            release_record("exact", assets(self.MANIFEST), draft=True),
        ):
            with self.subTest():
                with self.assertRaises(contract.ContractError):
                    contract.validate_release_record(record, **self.release_arguments())

    def test_a_replaced_asset_is_refused_by_its_digest(self):
        forged = assets(self.MANIFEST)
        forged[1]["digest"] = "sha256:" + "9" * 64
        with self.assertRaises(contract.ContractError):
            contract.classify_release_state(200, release_record("exact", forged), **self.release_arguments())

    def test_an_unexpected_http_status_denies_rather_than_defaulting(self):
        for status in (403, 500, 302):
            with self.subTest(status=status):
                with self.assertRaises(contract.ContractError):
                    contract.classify_release_state(status, None, **self.release_arguments())
                with self.assertRaises(contract.ContractError):
                    contract.classify_registry_response(status)

    def test_registry_states_are_present_or_absent_only(self):
        self.assertEqual(contract.classify_registry_response(200), "present")
        self.assertEqual(contract.classify_registry_response(404), "absent")

    def test_the_tag_state_requires_an_annotated_tag_at_the_exact_source(self):
        expected = {
            "tag": "v0.1.4",
            "source_sha": "a" * 40,
            "message": "Release v0.1.4 from " + "a" * 40,
            "tagger_name": "github-actions[bot]",
            "tagger_email": "41898282+github-actions[bot]@users.noreply.github.com",
            "tagger_date": "2026-09-07T00:00:00Z",
        }
        ref = {"ref": "refs/tags/v0.1.4", "object": {"type": "tag", "sha": "c" * 40}}
        tag = {
            "sha": "c" * 40,
            "tag": "v0.1.4",
            "message": expected["message"],
            "object": {"type": "commit", "sha": "a" * 40},
            "tagger": {
                "name": expected["tagger_name"],
                "email": expected["tagger_email"],
                "date": "2026-09-07T00:00:00+00:00",
            },
        }
        self.assertEqual(contract.classify_tag_state(404, None, None, **expected), "absent")
        self.assertEqual(contract.classify_tag_state(200, ref, tag, **expected), "exact")
        for label, bad_ref, bad_tag in (
            ("lightweight", {**ref, "object": {"type": "commit", "sha": "c" * 40}}, tag),
            ("wrong target", ref, {**tag, "object": {"type": "commit", "sha": "b" * 40}}),
            ("wrong message", ref, {**tag, "message": "Release v0.1.4"}),
            ("foreign tagger", ref, {**tag, "tagger": {**tag["tagger"], "name": "someone"}}),
            ("drifted date", ref, {**tag, "tagger": {**tag["tagger"], "date": "2026-09-08T00:00:00Z"}}),
        ):
            with self.subTest(label=label):
                with self.assertRaises(contract.ContractError):
                    contract.classify_tag_state(200, bad_ref, bad_tag, **expected)

    def test_the_required_state_assertion_is_exact(self):
        self.assertEqual(contract.require_publication_state("exact", "exact"), "exact")
        for actual, required in (("absent", "exact"), ("exact", "absent"), ("exact", "nonsense")):
            with self.subTest(actual=actual, required=required):
                with self.assertRaises(contract.ContractError):
                    contract.require_publication_state(actual, required)

    def test_an_alias_is_reused_only_when_source_and_signature_both_match(self):
        self.assertEqual(
            contract.classify_artifact(present=False, source_match=False, signature_match=False),
            "absent",
        )
        self.assertEqual(
            contract.classify_artifact(present=True, source_match=True, signature_match=True),
            "complete",
        )
        for source_match, signature_match in ((True, False), (False, True), (False, False)):
            with self.subTest(source=source_match, signature=signature_match):
                self.assertEqual(
                    contract.classify_artifact(
                        present=True, source_match=source_match, signature_match=signature_match
                    ),
                    "burned",
                )
        with self.assertRaises(contract.ContractError):
            contract.classify_artifact(present=False, source_match=True, signature_match=False)


class TheGovernanceReceipt(unittest.TestCase):
    """docs/release.md, "Governance receipt" -- the owner-activated settings."""

    def receipt(self, **overrides: object) -> dict:
        record = {
            "repository": REPOSITORY,
            "branch": "main",
            "immutable_releases": True,
            "default_workflow_permissions": "read",
            "merge_methods": ["rebase", "squash"],
            "required_status_checks": [
                {"context": context, "integration_id": contract.GITHUB_ACTIONS_INTEGRATION_ID}
                for context in contract.REQUIRED_STATUS_CHECKS
            ],
            "strict_status_checks": True,
            "require_pull_request": True,
            "require_linear_history": True,
            "require_signed_commits": True,
            "restrict_creations": True,
            "allow_deletions": False,
            "allow_force_pushes": False,
            "secret_scanning": True,
            "secret_scanning_push_protection": True,
        }
        record.update(overrides)
        return record

    def test_the_exact_receipt_is_accepted(self):
        contract.validate_settings_receipt(self.receipt(), REPOSITORY)

    def test_every_weakened_setting_denies(self):
        for override in (
            {"immutable_releases": False},
            {"strict_status_checks": False},
            {"require_signed_commits": False},
            {"require_linear_history": False},
            {"allow_force_pushes": True},
            {"allow_deletions": True},
            {"secret_scanning_push_protection": False},
            {"default_workflow_permissions": "write"},
            {"merge_methods": ["merge", "squash", "rebase"]},
            {"required_status_checks": []},
        ):
            with self.subTest(override=sorted(override)):
                with self.assertRaises(contract.ContractError):
                    contract.validate_settings_receipt(self.receipt(**override), REPOSITORY)

    def test_a_required_check_bound_to_a_foreign_app_denies(self):
        checks = [
            {"context": context, "integration_id": 999}
            for context in contract.REQUIRED_STATUS_CHECKS
        ]
        with self.assertRaises(contract.ContractError):
            contract.validate_settings_receipt(
                self.receipt(required_status_checks=checks), REPOSITORY
            )

    def test_a_missing_or_foreign_field_denies(self):
        short = self.receipt()
        short.pop("immutable_releases")
        with self.assertRaises(contract.ContractError):
            contract.validate_settings_receipt(short, REPOSITORY)
        with self.assertRaises(contract.ContractError):
            contract.validate_settings_receipt(self.receipt(surprise=True), REPOSITORY)

    def test_a_foreign_repository_or_branch_denies(self):
        with self.assertRaises(contract.ContractError):
            contract.validate_settings_receipt(self.receipt(), "someone/else")
        with self.assertRaises(contract.ContractError):
            contract.validate_settings_receipt(self.receipt(branch="topic"), REPOSITORY)


def core_rules(*, without: tuple[str, ...] = ()) -> list[dict]:
    """The rules main's protection carries, shaped as GitHub returns them."""
    rules = [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "creation"},
        {"type": "required_linear_history"},
        {"type": "pull_request", "parameters": {
            "required_approving_review_count": 0, "allowed_merge_methods": ["squash", "rebase"],
        }},
        {"type": "code_quality", "parameters": {"severity": "errors"}},
        {"type": "required_signatures"},
        {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": True,
            "do_not_enforce_on_create": False,
            "required_status_checks": [
                {"context": context, "integration_id": contract.GITHUB_ACTIONS_INTEGRATION_ID}
                for context in contract.REQUIRED_STATUS_CHECKS
            ],
        }},
    ]
    return [rule for rule in rules if rule["type"] not in without]


def ruleset(
    ruleset_id: int,
    *,
    target: str = "branch",
    enforcement: str = "active",
    include: tuple[str, ...] = ("refs/heads/main",),
    exclude: tuple[str, ...] = (),
    rules: list[dict] | None = None,
    bypass: tuple[dict, ...] = (),
    can_bypass: str = "never",
) -> dict:
    return {
        "id": ruleset_id,
        "target": target,
        "enforcement": enforcement,
        "conditions": {"ref_name": {"include": list(include), "exclude": list(exclude)}},
        "rules": core_rules() if rules is None else rules,
        "bypass_actors": list(bypass),
        "current_user_can_bypass": can_bypass,
    }


def protect_main(**overrides: object) -> dict:
    return ruleset(11, **overrides)


ADMIN_BYPASS = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}


def owner_updates() -> dict:
    """The owner-only update restriction: main again, bypassable by the owner."""
    return ruleset(
        22,
        include=("~DEFAULT_BRANCH",),
        rules=[{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
        bypass=(ADMIN_BYPASS,),
        can_bypass="always",
    )


def release_tags() -> dict:
    return ruleset(
        33,
        target="tag",
        include=("refs/tags/v*.*.*", "refs/tags/*.*.*"),
        rules=[{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
    )


class FakeGitHub:
    """The GET endpoints the observer reads, and nothing else: an unexpected
    endpoint fails the test instead of returning something plausible."""

    def __init__(self, *rulesets: dict, default_branch: str = "main", listing: list | None = None):
        prefix = f"repos/{REPOSITORY}"
        self.records: dict[str, object] = {
            prefix: {
                "default_branch": default_branch,
                "security_and_analysis": {
                    "secret_scanning": {"status": "enabled"},
                    "secret_scanning_push_protection": {"status": "enabled"},
                },
            },
            f"{prefix}/immutable-releases": {"enabled": True, "enforced_by_owner": False},
            f"{prefix}/actions/permissions/workflow": {"default_workflow_permissions": "read"},
            f"{prefix}/rulesets": listing if listing is not None else [
                {field: record[field] for field in ("id", "target", "enforcement")}
                for record in rulesets
            ],
        }
        for record in rulesets:
            self.records[f"{prefix}/rulesets/{record['id']}"] = record

    def __call__(self, endpoint: str, *, paginate: bool = False) -> object:
        if endpoint not in self.records:
            raise AssertionError(f"the observer read an unexpected endpoint: {endpoint}")
        if paginate != endpoint.endswith("/rulesets"):
            raise AssertionError(f"only the ruleset listing is paginated: {endpoint}")
        return json.loads(json.dumps(self.records[endpoint]))


class TheLiveSettingsObserver(unittest.TestCase):
    """`settings-preflight` (#43): layered rulesets are a stronger setup, not an
    absent one, and only a ruleset that truly protects main speaks for it."""

    def observe(self, *rulesets: dict, **github: object) -> dict:
        return contract.observe_live_settings(REPOSITORY, get=FakeGitHub(*rulesets, **github))

    def refuses(self, reason: str, *rulesets: dict, **github: object) -> None:
        # A refusal is a named ContractError, which the CLI prints as DENY; a
        # crash is a traceback nobody reads as a reason, so it fails here.
        try:
            receipt = self.observe(*rulesets, **github)
        except contract.ContractError as refusal:
            self.assertRegex(str(refusal), reason)
        except Exception as crash:  # noqa: BLE001 - the point is to catch it
            self.fail(f"refused by a crash, not a reason: {crash!r}")
        else:
            self.fail(f"observed a receipt instead of refusing ({reason}): {receipt}")

    def accepts(self, *rulesets: dict, **github: object) -> None:
        # The receipt must validate unmodified; a refusal of a protected main
        # is the #43 defect, reported as a failure rather than an error.
        try:
            contract.validate_settings_receipt(self.observe(*rulesets, **github), REPOSITORY)
        except contract.ContractError as refusal:
            self.fail(f"a protected main was refused: {refusal}")

    def test_the_layered_protections_yield_a_receipt_that_validates(self):
        # The #42 configuration: the core ruleset, an owner-only update
        # restriction with its bypass, and immutable release tags. The old
        # observer refused it for holding more than one active ruleset.
        self.accepts(protect_main(), owner_updates(), release_tags())

    def test_main_named_by_the_default_branch_or_all_branches_is_named_exactly(self):
        for include in (("~DEFAULT_BRANCH",), ("~ALL",), ("refs/heads/release/*", "refs/heads/main")):
            with self.subTest(include=include):
                self.accepts(protect_main(include=include), owner_updates())

    def test_an_exclusion_that_cannot_be_main_leaves_the_core_standing(self):
        self.accepts(protect_main(include=("~ALL",), exclude=("refs/heads/dev",)))

    def test_core_rules_split_across_bypass_free_rulesets_are_one_protection(self):
        signatures = ruleset(44, rules=[{"type": "required_signatures"}])
        self.accepts(protect_main(rules=core_rules(without=("required_signatures",))), signatures)

    def test_absent_core_protection_refuses(self):
        for rulesets in ((), (release_tags(),), (owner_updates(), release_tags())):
            with self.subTest(rulesets=[record["id"] for record in rulesets]):
                self.refuses("no active branch ruleset names main", *rulesets)

    def test_a_ruleset_that_is_not_an_active_branch_ruleset_never_stands_in(self):
        for record in (
            protect_main(target="tag"),
            protect_main(target="push"),
            protect_main(enforcement="evaluate"),
            protect_main(enforcement="disabled"),
        ):
            with self.subTest(target=record["target"], enforcement=record["enforcement"]):
                self.refuses("no active branch ruleset names main", record, release_tags())

    def test_wrong_ref_core_protection_refuses(self):
        for include in (
            ("refs/heads/master",),
            ("main",),
            ("refs/heads/*",),
            ("refs/heads/ma*",),
            ("refs/tags/main",),
            (),
        ):
            with self.subTest(include=include):
                self.refuses("no active branch ruleset names main", protect_main(include=include))

    def test_excluded_core_protection_refuses(self):
        for pattern in (
            "refs/heads/main",
            "refs/heads/MAIN",
            "~DEFAULT_BRANCH",
            "~ALL",
            "refs/heads/ma*",
            "refs/heads/mai?",
            "refs/heads/[m]ain",
            "refs/heads/{main,dev}",
            "refs/heads/ma\\in",
        ):
            with self.subTest(pattern=pattern):
                self.refuses(
                    "no active branch ruleset names main",
                    protect_main(include=("~ALL",), exclude=(pattern,)),
                )

    def test_a_core_bypass_refuses(self):
        for record in (
            protect_main(bypass=(ADMIN_BYPASS,), can_bypass="always"),
            protect_main(bypass=(ADMIN_BYPASS,), can_bypass="never"),
            protect_main(can_bypass="always"),
            protect_main(can_bypass="pull_requests_only"),
            protect_main(can_bypass="exempt"),
        ):
            with self.subTest(bypass=record["bypass_actors"], state=record["current_user_can_bypass"]):
                self.refuses("no active branch ruleset names main", record, owner_updates())

    def test_an_unreadable_bypass_inventory_refuses(self):
        # A caller without admin read gets no `bypass_actors`: unknown is not
        # "nobody", on the core ruleset or on a supplemental one.
        for records in (
            (protect_main(),),
            (protect_main(), owner_updates()),
        ):
            with self.subTest(hidden=records[-1]["id"]):
                del records[-1]["bypass_actors"]
                self.refuses("bypass actors must be a JSON array", *records)

    def test_invalid_condition_shapes_refuse(self):
        # On the core ruleset, and on one that names only other branches: a
        # shape this reader does not model is one whose reach it cannot judge.
        for label, conditions in (
            ("absent", None),
            ("a second condition", {"ref_name": {"include": ["refs/heads/main"], "exclude": []},
                                    "repository_name": {"include": ["obsync"], "exclude": []}}),
            ("no exclude", {"ref_name": {"include": ["refs/heads/main"]}}),
            ("a foreign key", {"ref_name": {"include": ["refs/heads/main"], "exclude": [], "x": []}}),
            ("a pattern that is not a string", {"ref_name": {"include": [["refs/heads/main"]], "exclude": []}}),
            ("an exclusion that is not a string", {"ref_name": {"include": ["~ALL"], "exclude": [7]}}),
        ):
            for victim, name in enumerate(("core", "feature branches")):
                with self.subTest(shape=label, ruleset=name):
                    records = [
                        protect_main(),
                        ruleset(55, include=("refs/heads/feature/*",), rules=[{"type": "deletion"}]),
                    ]
                    records[victim]["conditions"] = conditions
                    self.refuses("ruleset (conditions|ref_name)", *records)

    def test_ambiguous_core_parameters_refuse(self):
        for rule_type in contract.PARAMETERIZED_CORE_RULES:
            with self.subTest(rule=rule_type):
                second = ruleset(66, rules=[rule for rule in core_rules() if rule["type"] == rule_type])
                self.refuses(f"main's {rule_type} rule is set more than once", protect_main(), second)

    def test_supplemental_and_tag_rules_never_stand_in_for_main(self):
        # The core lacks deletion and signatures; the bypassable owner-update
        # ruleset and the tag ruleset carry them. The receipt reports what
        # main's core enforces, so the validator refuses it.
        supplemental = owner_updates()
        supplemental["rules"].append({"type": "required_signatures"})
        tags = release_tags()
        tags["rules"].append({"type": "required_signatures"})
        receipt = self.observe(
            protect_main(rules=core_rules(without=("deletion", "required_signatures"))),
            supplemental,
            tags,
        )
        self.assertIs(receipt["allow_deletions"], True)
        self.assertIs(receipt["require_signed_commits"], False)
        with self.assertRaises(contract.ContractError):
            contract.validate_settings_receipt(receipt, REPOSITORY)

    def test_an_incomplete_or_inconsistent_inventory_refuses(self):
        listed = {"id": 11, "target": "branch", "enforcement": "active"}
        for label, listing in (
            ("a repeated id", [listed, dict(listed)]),
            ("a missing id", [{**listed, "id": None}]),
            ("a boolean id", [{**listed, "id": True}]),
            ("a textual id", [{**listed, "id": "11"}]),
        ):
            with self.subTest(listing=label):
                self.refuses("ruleset inventory is incomplete", protect_main(), listing=listing)
        for field, value in (("id", 12), ("target", "tag"), ("enforcement", "evaluate")):
            with self.subTest(changed=field):
                github = FakeGitHub(protect_main())
                github.records[f"repos/{REPOSITORY}/rulesets/11"][field] = value
                with self.assertRaisesRegex(contract.ContractError, "changed between the listing"):
                    contract.observe_live_settings(REPOSITORY, get=github)

    def test_a_default_branch_other_than_main_refuses(self):
        self.refuses("default branch is not main", protect_main(), default_branch="trunk")


class TheRequiredCheckSetMatchesTheWorkflows(unittest.TestCase):
    """Required root checks and reusable leaves all bind publication."""

    def test_every_expected_main_job_is_a_required_check(self):
        for job in contract.EXPECTED_GATE_JOBS:
            with self.subTest(job=job):
                self.assertIn(job, contract.REQUIRED_STATUS_CHECKS)

    def test_every_codeql_matrix_job_is_a_required_check(self):
        for job in contract.EXPECTED_CODEQL_JOBS:
            with self.subTest(job=job):
                self.assertIn(job, contract.REQUIRED_STATUS_CHECKS)

    def test_the_required_set_names_nothing_else(self):
        self.assertEqual(
            set(contract.REQUIRED_STATUS_CHECKS),
            set(contract.EXPECTED_GATE_JOBS) | set(contract.EXPECTED_CODEQL_JOBS),
        )

    def rendered(self, job_id: str, job: dict) -> list[str]:
        """The check names GitHub gives one job's legs."""
        matrix = job.get("strategy", {}).get("matrix", {})
        self.assertLessEqual(len(matrix), 1, "the inventory needs a single-axis matrix")
        if not matrix:
            return [job.get("name", job_id)]
        axis, values = next(iter(matrix.items()))
        self.assertIsInstance(values, list)
        names = []
        for value in values:
            if isinstance(value, dict):
                self.assertIn("name", job, "an object matrix needs an explicit job name")
                name = job["name"]
                for key, field in value.items():
                    name = name.replace("${{ matrix." + axis + "." + key + " }}", str(field))
            else:
                name = job.get("name", f"{job_id} ({value})").replace("${{ matrix." + axis + " }}", value)
            self.assertNotIn("${{", name)
            names.append(name)
        return names

    def test_the_expected_main_jobs_are_the_workflow_jobs(self):
        # The publisher authorizes against this inventory, so a job renamed or
        # added in pr-gate.yml or in a workflow it calls, without updating the
        # contract, must fail HERE rather than at the next release.
        rendered = []
        for caller, job in workflow("pr-gate.yml")["jobs"].items():
            if "uses" not in job:
                rendered.extend(self.rendered(caller, job))
                continue
            for job_id, called in workflow(Path(job["uses"]).name)["jobs"].items():
                rendered.extend(f"{job.get('name', caller)} / {name}" for name in self.rendered(job_id, called))
        self.assertCountEqual(rendered, contract.EXPECTED_MAIN_JOBS.keys())
        self.assertEqual(set(contract.EXPECTED_MAIN_JOBS.values()), {"success"})
        self.assertEqual(len(contract.EXPECTED_MAIN_JOBS), len(contract.EXPECTED_GATE_JOBS)
                         + len(contract.EXPECTED_CUSTODY_JOBS) + len(contract.EXPECTED_AGGREGATED_JOBS))

    def test_the_codeql_matrix_names_the_expected_jobs(self):
        matrix = workflow("codeql.yml")["jobs"]["analyze"]["strategy"]["matrix"]["include"]
        rendered = {
            f"analyze ({entry['language']}, {entry['build-mode']})" for entry in matrix
        }
        self.assertEqual(rendered, set(contract.EXPECTED_CODEQL_MATRIX_JOBS))

    def test_the_codeql_inventory_is_the_matrix_plus_every_other_codeql_job(self):
        # Derived from the workflow rather than from a second hardcoded list: a
        # job added to codeql.yml is in the inventory the publisher authorizes
        # against, or this refuses -- which is the only reason the strict
        # `_validate_job_inventory` count check cannot be broken by an
        # unrelated addition nobody connected to the release chain.
        jobs = set(workflow("codeql.yml")["jobs"]) - {"analyze"}
        self.assertEqual(
            set(contract.EXPECTED_CODEQL_JOBS),
            set(contract.EXPECTED_CODEQL_MATRIX_JOBS) | jobs,
        )


class TheDesktopCustodyIsARequiredGateJob(unittest.TestCase):
    def test_custody_calls_this_commits_desktop_workflow_without_bypass(self):
        gate = workflow("pr-gate.yml")
        self.assertEqual(gate["on"], {
            "pull_request": None, "push": {"branches": ["main"]}, "workflow_dispatch": None,
        })
        self.assertIn("custody", gate["jobs"], "custody must be declared")
        self.assertEqual(gate["jobs"]["custody"], {
            "name": "custody", "needs": "container", "uses": "./.github/workflows/desktop-native.yml",
            "with": {"image-amd64": "${{ needs.container.outputs.image }}"},
            "permissions": {"contents": "read"},
        }, "custody must call the exact-commit workflow without skips or extra authority")
        desktop = workflow("desktop-native.yml")
        self.assertEqual(set(desktop["on"]), {"workflow_call"})
        self.assertEqual(desktop["on"]["workflow_call"], {"inputs": {"image-amd64": {
            "description": "ID of the image pr-gate's container job built and proved",
            "type": "string", "required": True}}},
            "custody takes the proved image's ID and nothing else: no bypass input, no secret")
        self.assertEqual(set(desktop["jobs"]), {
            "obsidian-linux", "obsidian-macos", "static-binary", "obsidian-windows",
        })
        plugin = workflow("desktop-plugin.yml")
        self.assertEqual(plugin["on"], {"workflow_call": None})
        self.assertEqual(set(plugin["jobs"]), {"plugin-tests"})
        for matrix in (desktop, plugin):
            self.assertEqual(matrix["permissions"], {})
            for job in matrix["jobs"].values():
                self.assertNotIn("if", job)
                self.assertNotIn("continue-on-error", job)
                self.assertEqual(job["permissions"], {"contents": "read"})

    def test_standalone_and_gate_call_the_same_two_desktop_workflows(self):
        gate = workflow("pr-gate.yml")
        standalone = workflow("desktop-matrix.yml")
        self.assertEqual(standalone["on"], {
            "workflow_call": workflow("desktop-native.yml")["on"]["workflow_call"],
            "schedule": [{"cron": "53 4 * * 1"}], "workflow_dispatch": None,
        })
        self.assertEqual(standalone["permissions"], {})
        native = gate["jobs"]["custody"]
        plugin = gate["jobs"]["desktop-plugin"]
        self.assertEqual(plugin, {
            "name": "custody", "uses": "./.github/workflows/desktop-plugin.yml",
            "permissions": {"contents": "read"},
        }, "plugin checks must start without an image, an extra dependency or a skip")
        self.assertEqual(standalone["jobs"], {
            "custody": {"uses": native["uses"], "with": {"image-amd64": "${{ inputs.image-amd64 }}"},
                        "permissions": {"contents": "read"}},
            "desktop-plugin": {"uses": plugin["uses"], "permissions": {"contents": "read"}},
        })
        callers = [gate, standalone, workflow("desktop-native.yml"), workflow("desktop-plugin.yml")]
        self.assertEqual(len({w["concurrency"]["group"] for w in callers}), len(callers),
                         "a caller or sibling must not cancel another workflow in this run")

    def test_plugin_suite_runs_on_both_desktops(self):
        job = workflow("desktop-plugin.yml")["jobs"]["plugin-tests"]
        self.assertEqual(job["strategy"], {"fail-fast": False, "matrix": {"runner": ["windows-2025", "macos-15"]}})
        self.assertEqual(job["runs-on"], "${{ matrix.runner }}")
        self.assertEqual(job["defaults"]["run"], {"shell": "bash", "working-directory": "plugin"})
        steps = job["steps"]
        checkout, = [s for s in steps if s.get("uses", "").startswith("actions/checkout@")]
        setup, = [s for s in steps if s.get("uses", "").startswith("actions/setup-node@")]
        suite, = [s for s in steps if "npm test" in s.get("run", "")]
        self.assertEqual(checkout["with"], {"persist-credentials": False})
        self.assertLess(steps.index(checkout), steps.index(setup))
        self.assertLess(steps.index(setup), steps.index(suite))
        for step in (checkout, setup, suite):
            self.assertNotIn("if", step)
            self.assertNotIn("continue-on-error", step)
        version = setup["with"]["node-version"]
        self.assertEqual([line.lstrip() for line in suite["run"].splitlines()], [
            "set -euo pipefail", f'test "$(node --version)" = "v{version}"',
            "npm ci --ignore-scripts --no-audit --no-fund", "npm run build", "npm test",
        ])

    def test_each_native_entry_runs_and_keeps_its_custody_mode(self):
        jobs = workflow("desktop-native.yml")["jobs"]
        self.assertEqual(jobs["obsidian-linux"]["strategy"]["matrix"]["keyring"], ["none", "gnome-keyring"])
        self.assertEqual(jobs["obsidian-linux"]["env"]["OBSYNC_E2E_KEYRING"], "${{ matrix.keyring }}")
        for job_id, command, mode in (
            ("obsidian-linux", 'scripts/ci/proxy-e2e.sh "obsync-desktop-e2e:${GITHUB_SHA}" caddy --then scripts/ci/obsidian-e2e.sh', None),
            ("obsidian-macos", 'scripts/ci/obsidian-host.sh "${GITHUB_WORKSPACE}/target/release/obsyncd"', "macos"),
            ("obsidian-windows", 'scripts/ci/obsidian-host.sh "${RUNNER_TEMP}/binary/obsyncd"', "windows"),
        ):
            with self.subTest(job=job_id):
                job = jobs[job_id]
                native = [step for step in job["steps"] if "scripts/ci/obsidian-" in step.get("run", "")]
                self.assertEqual(len(native), 1, "exactly one native journey must execute")
                step, = native
                self.assertEqual(step["run"], command, "native command must not be neutralized")
                self.assertNotIn("if", step)
                self.assertNotIn("continue-on-error", step)
                for key in ("OBSYNC_E2E_SECRET_STORE", "OBSYNC_E2E_KEYRING"):
                    self.assertNotIn(key, step.get("env", {}))
                if mode:
                    self.assertEqual(job["env"]["OBSYNC_E2E_SECRET_STORE"], mode)

    def test_actual_aggregate_shell_refuses_each_unsuccessful_dependency(self):
        gate = workflow("pr-gate.yml")["jobs"]["gate"]
        self.assertEqual(gate.get("if"), "always()")
        step, = gate["steps"]
        self.assertNotIn("if", step)
        self.assertNotIn("continue-on-error", step)
        variables = {}
        for job in gate["needs"]:
            expression = "${{ needs." + job + ".result }}"
            names = [name for name, value in step["env"].items() if value == expression]
            self.assertEqual(len(names), 1)
            variables[job] = names[0]
        self.assertIn("custody", variables, "aggregate must consume custody result")
        self.assertIn("desktop-plugin", variables, "aggregate must consume both plugin checks")
        env = {"PATH": "/usr/bin:/bin", **{name: "success" for name in variables.values()}}
        def execute(values):
            return subprocess.run(["/bin/bash", "-c", step["run"]], env=values,
                                  capture_output=True, text=True, timeout=5).returncode
        self.assertEqual(execute(env), 0, "all-success aggregate must pass")
        for job, name in variables.items():
            for result in ("failure", "cancelled", "skipped", ""):
                with self.subTest(job=job, result=result):
                    self.assertNotEqual(execute({**env, name: result}), 0,
                                        "aggregate must refuse every non-success result")
            missing = dict(env); del missing[name]
            self.assertNotEqual(execute(missing), 0, "aggregate must refuse missing result")

    def test_publisher_refuses_each_missing_or_unsuccessful_custody_leaf(self):
        for job in contract.EXPECTED_CUSTODY_JOBS:
            for result in (None, "failure", "cancelled", "skipped"):
                with self.subTest(job=job, result=result):
                    inventory = dict(contract.EXPECTED_MAIN_JOBS)
                    if result is None:
                        del inventory[job]
                    else:
                        inventory[job] = result
                    with self.assertRaises(contract.ContractError):
                        contract.validate_main_jobs_record(jobs_record(inventory),
                            expected_run_id=42, expected_source_sha="a" * 40)


class TheCalledEndToEndWorkflowsTakeTheGateImages(unittest.TestCase):
    """Image consumers take only the proved images. Plugin checks take no inputs."""

    SKIPPABLE = {"image-arm64", "arch", "proxy", "compose", "helm"}

    def test_each_call_passes_only_the_proved_image_ids_and_has_no_bypass(self):
        jobs = workflow("pr-gate.yml")["jobs"]
        sources = {"image-amd64": "${{ needs.container.outputs.image }}",
                   "image-arm64": "${{ needs.image-arm64.outputs.image }}"}
        called = {caller: job for caller, job in jobs.items() if "uses" in job}
        self.assertEqual(set(called), {"custody", "desktop-plugin", "arch", "proxy", "compose", "helm"})
        for caller, job in called.items():
            with self.subTest(caller=caller):
                self.assertEqual(job["permissions"], {"contents": "read"})
                self.assertNotIn("secrets", job)
                inputs = workflow(Path(job["uses"]).name)["on"]["workflow_call"]
                if caller == "desktop-plugin":
                    self.assertIsNone(inputs)
                    self.assertNotIn("with", job)
                else:
                    self.assertEqual(set(inputs), {"inputs"}, "no secrets reach a called workflow")
                    self.assertEqual(job["with"], {name: sources[name] for name in inputs["inputs"]})
                    for spec in inputs["inputs"].values():
                        self.assertEqual((spec["type"], spec["required"]), ("string", True))
                for job_id, leaf in workflow(Path(job["uses"]).name)["jobs"].items():
                    self.assertNotIn("if", leaf, f"{caller} / {job_id} can be conditioned out")
                    self.assertNotIn("continue-on-error", leaf)

    def test_only_the_image_exercising_jobs_skip_and_only_on_documentation(self):
        jobs = workflow("pr-gate.yml")["jobs"]
        for name, job in jobs.items():
            with self.subTest(job=name):
                if name in self.SKIPPABLE:
                    self.assertEqual(job["if"], "needs.changes.outputs.docs-only != 'true'")
                    self.assertIn("changes", job["needs"])
                elif name != "gate":
                    self.assertNotIn("if", job)

    def test_the_aggregate_accepts_skipped_only_for_those_jobs_and_only_on_documentation(self):
        gate = workflow("pr-gate.yml")["jobs"]["gate"]
        step, = gate["steps"]
        self.assertEqual(step["env"]["DOCS_ONLY"], "${{ needs.changes.outputs.docs-only }}")
        variables = {job: name for name, value in step["env"].items() for job in gate["needs"]
                     if value == "${{ needs." + job + ".result }}"}
        success = {"PATH": "/usr/bin:/bin", **{name: "success" for name in variables.values()}}

        def execute(values):
            return subprocess.run(["/bin/bash", "-c", step["run"]], env=values,
                                  capture_output=True, text=True, timeout=5).returncode

        for job, name in variables.items():
            for docs_only in ("true", "false", None):
                with self.subTest(job=job, docs_only=docs_only):
                    values = {**success, name: "skipped"}
                    if docs_only is not None:
                        values["DOCS_ONLY"] = docs_only
                    accepted = job in self.SKIPPABLE and docs_only == "true"
                    self.assertEqual(execute(values) == 0, accepted)
        self.assertEqual(execute({**success, "DOCS_ONLY": "true"}), 0)


class TheImageBuildIsARequiredGateJob(unittest.TestCase):
    """`container` builds the released image on every PR, and cannot be lost quietly.

    The gate used to prove everything about this repository EXCEPT the artifact
    it ships: nothing ran `docker build`, so a stage that could not build at
    all -- or an in-image test that reached the network -- was discovered by
    hand, or at release time, long after the merge that broke it.

    There are three separate ways to lose that coverage again and each has its
    own refusal below: the job deleted from the workflow, the job still running
    but no longer required by the aggregate `gate` context, or the job dropped
    from the inventory the publisher authorizes a release against. The set
    equality in `TheRequiredCheckSetMatchesTheWorkflows` catches neither of the
    last two, and catches the first only while the inventory still names it --
    delete the job from BOTH and that assertion goes green on an empty
    promise.
    """

    JOB = "container"

    @staticmethod
    def gate_jobs() -> dict:
        return workflow("pr-gate.yml")["jobs"]

    def test_the_workflow_declares_the_container_job(self):
        self.assertIn(self.JOB, self.gate_jobs())

    def test_the_container_job_is_in_the_publisher_inventory(self):
        # `REQUIRED_STATUS_CHECKS` follows from the inventory by the set
        # equality above, so naming the inventory here names both.
        self.assertEqual(contract.EXPECTED_MAIN_JOBS.get(self.JOB), "success")

    def test_the_aggregate_gate_requires_every_job_it_does_not_run(self):
        # Derived from the workflow, not from a second hardcoded list: a job
        # added later is required by the aggregate context or it is not a gate
        # at all, and this refuses the second case without needing an edit.
        jobs = self.gate_jobs()
        self.assertEqual(set(jobs["gate"]["needs"]), set(jobs) - {"gate"})

    def test_the_gate_step_asserts_the_result_of_every_job_it_needs(self):
        # `needs` alone only orders the jobs. The gate's own comment says each
        # result is asserted explicitly, because a skipped dependency leaves
        # this job skipped and a skipped required check can satisfy a ruleset.
        # So every needed job must reach the loop through its own variable.
        gate = self.gate_jobs()["gate"]
        step = gate["steps"][0]
        for job in gate["needs"]:
            with self.subTest(job=job):
                expression = "${{ needs." + job + ".result }}"
                variables = [
                    name for name, value in step["env"].items() if value == expression
                ]
                self.assertEqual(len(variables), 1, f"{job} has no result variable")
                self.assertIn(f'"{job}=${{{variables[0]}}}"', step["run"])

    def test_the_container_job_builds_the_image_and_pushes_nothing(self):
        # Vacuity: the three refusals above are equally satisfied by a job that
        # runs `true`. This one pins what the job is FOR -- both builds, the
        # release stage and the whole image -- and that it stays secretless:
        # no push, no registry login, no builder that could emulate a foreign
        # architecture, and a token that could not push if a step tried.
        job = self.gate_jobs()[self.JOB]
        body = "\n".join(
            step["run"] for step in job["steps"] if isinstance(step.get("run"), str)
        )
        self.assertIn("docker build --target server --tag", body)
        self.assertIn("docker build --tag", body)
        for forbidden in ("docker push", "docker login", "--platform", "buildx"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)
        self.assertEqual(job["permissions"], {"contents": "read"})


if __name__ == "__main__":
    unittest.main()
