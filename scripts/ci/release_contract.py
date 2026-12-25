#!/usr/bin/env python3
"""Fail-closed release identity, classification, and publication policy.

Requirement 10 and `docs/release.md`, made executable. Standard library only
(requirement 5): CI and the hostile suite in `test_release_contract.py` call
the same functions, so a release decision cannot drift into prose.

THE SEVEN LOCKSTEP LOCKS. `VERSION`, the workspace `version` in `Cargo.toml`,
`chart/Chart.yaml` `version` and `appVersion`, `chart/values.yaml` `image.tag`
(`vX.Y.Z`), root `manifest.json` `version`, and the `CHANGELOG.md` `X.Y.Z`
heading. Six files, seven facts, one number.

THE CLASSIFIER HAS TWO VERDICTS AND NO FLAG. A range whose every commit is
confined to root `AGENTS.md`, `README.md`, `.gitignore`, `Makefile`, Markdown
under `docs/`, and the CI and test trees no shipped artifact is built from
(`NO_ARTIFACT_TREES`) is `no-artifact` and must advance nothing. Anything else
is `artifact` and must advance every lock exactly ONE SEMVER STEP from its
protected base -- one patch, one minor, or one major, and nothing else. A path
outside both with an unchanged version denies; there is no third path and no
environment variable that reaches one.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import gzip
import hashlib
import io
import json
import re
import stat
import subprocess
import sys
import tarfile
import tomllib
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping
if __package__:
    from .cli_package_contract import CLI_MAX_BYTES, CLI_RUNTIME, CLI_PLATFORMS, cli_archive_record
else:
    from cli_package_contract import CLI_MAX_BYTES, CLI_RUNTIME, CLI_PLATFORMS, cli_archive_record

SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DIGEST_RE = re.compile(r"^sha256:([0-9a-f]{64})$")

EXPECTED_REPOSITORY = "snaraj/obsync"
EXPECTED_IMAGE = "ghcr.io/snaraj/obsync"
EXPECTED_CHART = "ghcr.io/snaraj/charts/obsync"

EXPECTED_WORKFLOW = "PR gate"
EXPECTED_WORKFLOW_PATH = ".github/workflows/pr-gate.yml"
EXPECTED_CODEQL_WORKFLOW = "CodeQL"
EXPECTED_CODEQL_WORKFLOW_PATH = ".github/workflows/codeql.yml"
EXPECTED_CLI_WORKFLOW = "CLI native acceptance"
EXPECTED_CLI_WORKFLOW_PATH = ".github/workflows/cli-native.yml"
EXPECTED_CLI_JOBS = {f"native ({os})": "success" for os in
                     ("ubuntu-24.04", "ubuntu-24.04-arm", "windows-2025", "macos-15")}
EXPECTED_PUBLISHER_PATH = ".github/workflows/release-publisher.yml"

GITHUB_ACTIONS_BOT_LOGIN = "github-actions[bot]"
GITHUB_ACTIONS_BOT_ID = 41898282
GITHUB_ACTIONS_INTEGRATION_ID = 15368
GITHUB_API_VERSION = "2026-03-10"

# The closed inventory of a protected-main gate run, exact in both directions.
# obsync's gate has no pull-request-only job, so every entry is `success`: a
# `skipped` here would mean a job stopped running on main and nobody
# re-anchored the surface the publisher authorizes against.
EXPECTED_GATE_JOBS = {
    "application": "success",
    "chart": "success",
    "container": "success",
    "gate": "success",
    "security": "success",
}
# Reusable desktop jobs appear in the caller run with the caller-name prefix.
# The publisher requires every leaf, not an invented wrapper check or just the
# aggregate result. The required branch contexts remain the existing gate set.
EXPECTED_CUSTODY_JOBS = {
    "custody / obsidian-linux (none)": "success",
    "custody / obsidian-linux (gnome-keyring)": "success",
    "custody / obsidian-macos (simultaneous)": "success",
    "custody / obsidian-macos (serialized)": "success",
    "custody / static-binary": "success",
    "custody / obsidian-windows": "success",
    "custody / plugin-tests (windows-2025)": "success",
    "custody / plugin-tests (macos-15)": "success",
}
# Every other job the aggregate `gate` requires and the ruleset does not name:
# the image's arm64 build and the end-to-end workflows pr-gate calls with the
# images it built. On main every one runs; only a documentation-only range,
# which never publishes, skips the image-exercising ones.
EXPECTED_AGGREGATED_JOBS = {
    "changes": "success",
    "mobile-harness": "success",
    "image-arm64": "success",
    "arch / native (amd64)": "success",
    "arch / native (arm64)": "success",
    "proxy / proxy (caddy)": "success",
    "proxy / proxy (nginx)": "success",
    "proxy / proxy (traefik)": "success",
    "proxy / proxy (haproxy)": "success",
    "proxy / proxy-arm64": "success",
    "compose / compose (amd64)": "success",
    "compose / compose (arm64)": "success",
    "helm / helm": "success",
}
EXPECTED_MAIN_JOBS = {**EXPECTED_GATE_JOBS, **EXPECTED_CUSTODY_JOBS, **EXPECTED_AGGREGATED_JOBS}
EXPECTED_CODEQL_MATRIX_JOBS = {
    "analyze (javascript-typescript, none)": "success",
    "analyze (rust, none)": "success",
}
# The matrix legs PLUS `dispositions`, which decides whether the alerts those
# legs produced are all covered by a reviewed entry in
# security/codeql-dispositions.json and, on main, dismisses the covered ones
# and requires main to hold none. It is part of the CodeQL inventory the
# publisher authorizes against for the same reason the legs are: a release cut
# from a SHA whose alerts were never judged is a release nobody checked.
EXPECTED_CODEQL_JOBS = {**EXPECTED_CODEQL_MATRIX_JOBS, "dispositions": "success"}
REQUIRED_STATUS_CHECKS = (
    "analyze (javascript-typescript, none)",
    "analyze (rust, none)",
    "application",
    "chart",
    "container",
    "dispositions",
    "gate",
    "security",
)

RELEASE_MANIFEST_SCHEMA = "https://github.com/snaraj/obsync/schemas/release-manifest/v1"
COMMUNITY_MANIFEST_SCHEMA = "https://github.com/snaraj/obsync/schemas/release-manifest/v2"
PLUGIN_FILES = {"main.js": "application/javascript", "manifest.json": "application/json", "styles.css": "text/css"}
# A plugin bundle is executable code, not vault content. Bound untrusted
# archive reads during the read-only release audit; never extract paths.
PLUGIN_BUNDLE_MAX_BYTES = 16 * 1024 * 1024
RELEASE_MANIFEST_WORKFLOW = EXPECTED_PUBLISHER_PATH
RELEASE_MANIFEST_PLATFORMS = ["linux/amd64", "linux/arm64"]
# The static server, one tarball per production platform, from 1.1.4 on. Every
# earlier Release is immutable and keeps its five-file inventory, so the
# boundary is a version, never the presence of a file. The ELF machine is what
# binds each archive to its platform: a swapped export directory would
# otherwise ship an arm64 binary under the amd64 name, correctly signed.
SERVER_ARCHIVES_FROM = (1, 1, 4)
SERVER_ARCHIVE_MACHINES = {"linux/amd64": 62, "linux/arm64": 183}
SERVER_ARCHIVE_MAX_BYTES = 64 * 1024 * 1024
SERVER_ARCHIVE_MAX_ENTRIES = 4096
SERVER_ARCHIVE_FILES = ("LICENSE", "dashboard/index.html", "obsyncd", "obsyncd.service",
                        "plugin/main.js", "plugin/manifest.json", "plugin/styles.css")
# 1980-01-01T00:00:00Z, the timestamp the plugin bundle's entries carry.
SERVER_ARCHIVE_MTIME = 315532800
TRIVY_VERSION = "0.72.0"
TRIVY_SEVERITIES = ["HIGH", "CRITICAL"]

CHART_DIGEST_SENTINEL = "sha256:" + "0" * 64
CHART_DIGEST_LINE_RE = re.compile(r"^  digest: .*$", re.MULTILINE)

DOCUMENTATION_FILES = frozenset({"AGENTS.md", "README.md", ".gitignore"})
DOCUMENTATION_TREE = "docs/"
# Trees nothing shipped is built from, so a change confined to them -- a
# workflow, a contract suite, a test -- needs no release of byte-identical
# product. Each is outside the image's build context (`.dockerignore` drops
# `.github`, `scripts`, `dashboard/test`, `cli/test`), or inside it only as a
# test the build runs and never copies out: the plugin bundle is `tsc` over
# `plugin/src` (tsconfig `include`), the binary is `cargo build --release -p
# obsyncd`, which compiles no `tests/` target and nothing in `mutants/`; the
# chart is `helm package chart`; the CLI package is LICENSE, cli/README.md,
# VERSION and the release binary. The Dockerfile, the lockfiles, the base
# images and every toolchain pin stay artifact surfaces.
NO_ARTIFACT_TREES = (
    ".github/",
    "scripts/ci/",
    "scripts/validation/",
    "plugin/test/",
    "dashboard/test/",
    "cli/test/",
    "crates/obsync-cli/tests/",
    "crates/obsyncd/tests/",
    "crates/obsyncd/mutants/",
)
# The local gate's recipes. CI runs `make` only for `make help`, in
# makefile-invariants.sh, and no image stage can read the Makefile, so changing
# which command `make check` runs changes no artifact. test_release_contract.py
# holds both facts to the files themselves.
NO_ARTIFACT_FILES = frozenset({"Makefile"})
# Versions merged before the publisher existed in its present form. v0.1.6 and
# v0.1.7 reached main untagged and immutable successors superseded them, so
# publishing either now would ship a stale build; `owed` reports them and
# fails only from this version on.
OWED_FROM = (0, 1, 11)
RELEASE_LOCK_PATHS = (
    "VERSION",
    "Cargo.toml",
    "chart/Chart.yaml",
    "chart/values.yaml",
    "manifest.json",
    "CHANGELOG.md",
)
_DIFF_MODES = frozenset({"000000", "100644", "100755"})
_DIFF_STATUSES = frozenset({"A", "D", "M"})


class ContractError(ValueError):
    """Every refusal in this module. Never caught to continue."""


# `order=True` so the changelog ladder can be compared directly; the field
# order below IS semver precedence.
@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, raw: str) -> "Version":
        match = SEMVER_RE.fullmatch(raw.strip())
        if not match:
            raise ContractError(f"invalid semantic version: {raw!r}")
        return cls(*(int(part) for part in match.groups()))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @property
    def tag(self) -> str:
        # Existing immutable releases retain their exact names and evidence.
        # New releases must match Obsidian's manifest version without a prefix.
        return self.image_tag if self.legacy else str(self)

    @property
    def image_tag(self) -> str:
        return f"v{self}"

    @property
    def legacy(self) -> bool:
        return (self.major, self.minor, self.patch) <= (0, 1, 10)

    @property
    def server_archives(self) -> bool:
        return (self.major, self.minor, self.patch) >= SERVER_ARCHIVES_FROM

    @property
    def cli_archives(self) -> bool:
        return (self.major, self.minor, self.patch) >= (1, 1, 6)

    @property
    def plugin_id(self) -> str:
        # The first native release remains immutable. Later releases use the
        # distinct directory identity; downloaded metadata cannot select it.
        return "obsync" if (self.major, self.minor, self.patch) <= (0, 1, 11) else "obsync-private-sync"


@dataclass(frozen=True)
class ReleaseIntent:
    source_sha: str
    version: Version

    @property
    def tag(self) -> str:
        return self.version.tag


@dataclass(frozen=True)
class TransitionWindow:
    base_sha: str
    intent: ReleaseIntent


def require_sha(raw: object, field: str) -> str:
    if not isinstance(raw, str) or not SHA_RE.fullmatch(raw):
        raise ContractError(f"{field} must be one lowercase 40-hex commit SHA")
    return raw


def release_steps(base: Version) -> tuple[Version, Version, Version]:
    """The three versions exactly one SemVer step above `base`.

    ONE STEP, NEVER A SKIP, is the rule the release path actually needs; "one
    patch" was an over-narrow spelling of it that no 1.0.0 could ever satisfy.
    A step zeroes every field below the one it advances, so `X.Y+1.1` and
    `X+1.0.1` are not steps and deny beside `X.Y.Z+2`.
    """
    return (
        Version(base.major, base.minor, base.patch + 1),
        Version(base.major, base.minor + 1, 0),
        Version(base.major + 1, 0, 0),
    )


def require_release_step(base: Version, head: Version) -> None:
    admissible = release_steps(base)
    if head not in admissible:
        rendered = ", ".join(str(version) for version in admissible)
        raise ContractError(
            f"head version {head} must be exactly one release step from {base}: {rendered}"
        )


def _object(value: object, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ContractError(f"{field} must be a JSON object")
    return value


def _array(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise ContractError(f"{field} must be a JSON array")
    return value


def _top_level_scalar(text: str, key: str) -> str:
    """Read one unindented `key: value` from a small YAML document."""
    values = [
        line.split(":", 1)[1].strip().strip("\"'")
        for line in text.splitlines()
        if line == line.lstrip() and line.startswith(f"{key}:")
    ]
    if len(values) != 1 or not values[0]:
        raise ContractError(f"expected exactly one non-empty top-level {key!r} scalar")
    return values[0]


def _direct_child_scalar(text: str, parent: str, key: str) -> str:
    """Read one `  key: value` directly under an unindented `parent:` mapping."""
    lines = text.splitlines()
    parents = [index for index, line in enumerate(lines) if line.rstrip() == f"{parent}:"]
    if len(parents) != 1:
        raise ContractError(f"expected exactly one top-level {parent!r} mapping")
    values: list[str] = []
    for line in lines[parents[0] + 1 :]:
        if line and not line[0].isspace() and not line.lstrip().startswith("#"):
            break
        if line.startswith(f"  {key}:"):
            values.append(line.split(":", 1)[1].strip().strip("\"'"))
    if len(values) != 1 or not values[0]:
        raise ContractError(f"expected exactly one non-empty {parent}.{key} scalar")
    return values[0]


# --------------------------------------------------------------------------
# The seven locks
# --------------------------------------------------------------------------

_CHANGELOG_HEADING_RE = re.compile(r"^## (?P<version>\S+) - (?P<date>.+)$", re.MULTILINE)


def parse_changelog(text: str) -> list[tuple[Version, str]]:
    """Return every `## X.Y.Z - <date|Unreleased>` heading, in file order.

    The ladder is the released ledger. It is read whole rather than only at
    its top, because a snapshot that carries a perfectly well-formed current
    heading can still have had three older ones deleted underneath it.
    """
    headings: list[tuple[Version, str]] = []
    for match in _CHANGELOG_HEADING_RE.finditer(text):
        raw_version = match.group("version")
        if not SEMVER_RE.fullmatch(raw_version):
            raise ContractError(f"changelog heading {raw_version!r} is not a bare X.Y.Z version")
        stamp = match.group("date").strip()
        if stamp != "Unreleased":
            try:
                dt.date.fromisoformat(stamp)
            except ValueError as exc:
                raise ContractError(
                    f"changelog {raw_version} date {stamp!r} is neither an ISO date nor Unreleased"
                ) from exc
        headings.append((Version.parse(raw_version), stamp))
    if not headings:
        raise ContractError("changelog carries no `## X.Y.Z - <date>` heading")
    for (newer, _newer_stamp), (older, _older_stamp) in zip(headings, headings[1:]):
        if newer <= older:
            raise ContractError(
                f"changelog heading {newer} must be strictly newer than the {older} below it"
            )
    return headings


def require_appended_changelog(base_text: str, head_text: str) -> None:
    """Released history is append-only: every base heading survives at head."""
    base_headings = {version for version, _stamp in parse_changelog(base_text)}
    head_headings = {version for version, _stamp in parse_changelog(head_text)}
    missing = sorted(str(version) for version in base_headings - head_headings)
    if missing:
        raise ContractError(f"changelog dropped released heading(s): {', '.join(missing)}")


def _lock_version(path: str, text: str) -> Version:
    """The version ONE lock file declares, read the way that file declares it.

    Factored out of `validate_snapshot` because the genesis walk needs to ask
    the same question of a lock file in isolation -- at the commit that
    introduced it, before its six siblings necessarily exist.
    """
    if path == "VERSION":
        return Version.parse(text)

    if path == "Cargo.toml":
        try:
            cargo = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ContractError("Cargo.toml is not valid TOML") from exc
        workspace = cargo.get("workspace")
        package = workspace.get("package") if isinstance(workspace, dict) else None
        if not isinstance(package, dict) or not isinstance(package.get("version"), str):
            raise ContractError("Cargo.toml has no [workspace.package] version string")
        return Version.parse(package["version"])

    if path == "chart/Chart.yaml":
        # Two of the seven locks live in this one file, so their agreement is
        # this file's own business and is checked here rather than twice
        # against VERSION.
        version = Version.parse(_top_level_scalar(text, "version"))
        if Version.parse(_top_level_scalar(text, "appVersion")) != version:
            raise ContractError("chart appVersion does not equal chart version")
        return version

    if path == "chart/values.yaml":
        tag = _direct_child_scalar(text, "image", "tag")
        if not tag.startswith("v"):
            raise ContractError("chart image tag must be vX.Y.Z")
        return Version.parse(tag[1:])

    if path == "manifest.json":
        try:
            manifest = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ContractError("manifest.json is not valid JSON") from exc
        if not isinstance(manifest, dict) or not isinstance(manifest.get("version"), str):
            raise ContractError("manifest.json has no version string")
        version = Version.parse(manifest["version"])
        if manifest.get("id") != version.plugin_id:
            raise ContractError("plugin manifest identity does not match the release version")
        return version

    if path == "CHANGELOG.md":
        return parse_changelog(text)[0][0]

    raise ContractError(f"{path} is not a release lock")


def validate_snapshot(files: Mapping[str, str]) -> ReleaseIntent:
    """Prove all seven locks agree on one version, in one committed tree."""
    missing = sorted(set(RELEASE_LOCK_PATHS).difference(files))
    if missing:
        raise ContractError(f"release snapshot is missing: {', '.join(missing)}")
    if "plugin/manifest.json" in files:
        raise ContractError("release snapshot must have one canonical root manifest")

    version = Version.parse(files["VERSION"])
    for path in RELEASE_LOCK_PATHS:
        observed = _lock_version(path, files[path])
        if observed != version:
            raise ContractError(f"{path} declares {observed}, not VERSION {version}")

    # No separate "exactly one heading for this version" check: `_lock_version`
    # reads the TOPMOST heading and the loop above requires it to equal
    # VERSION, so zero is unrepresentable; and `parse_changelog` requires the
    # ladder to descend strictly, so a second heading for the same version --
    # adjacent or not -- breaks the descent somewhere and is unrepresentable
    # too. A check no input can fail is decoration, and decoration beside real
    # checks teaches a reader to trust the wrong thing.
    return ReleaseIntent(source_sha="", version=version)


# --------------------------------------------------------------------------
# Chart digest substitution
# --------------------------------------------------------------------------


def _require_digest(raw: object, field: str) -> str:
    if not isinstance(raw, str) or not DIGEST_RE.fullmatch(raw):
        raise ContractError(f"{field} must be sha256:<64 lowercase hex>")
    return raw


def require_publishable_digest(raw: object, field: str) -> str:
    """Well formed AND not the fail-closed sentinel; neither implies the other."""
    digest = _require_digest(raw, field)
    if digest == CHART_DIGEST_SENTINEL:
        raise ContractError(f"{field} is the all-zeros fail-closed sentinel, not a resolved digest")
    return digest


def assert_chart_image_digest(values: str, digest: str) -> None:
    """Read-only, and usable against a PACKAGED chart, not only the work tree."""
    expected = require_publishable_digest(digest, "expected image digest")
    if CHART_DIGEST_SENTINEL in values:
        raise ContractError("chart values still carry the all-zeros fail-closed digest sentinel")
    observed = _direct_child_scalar(values, "image", "digest")
    if observed != expected:
        raise ContractError(f"chart image digest {observed!r} is not the resolved {expected!r}")


def embed_chart_image_digest(values: str, digest: str) -> str:
    """Replace the committed sentinel with the resolved digest, exactly once."""
    expected = require_publishable_digest(digest, "embedded image digest")
    observed = _direct_child_scalar(values, "image", "digest")
    if observed != CHART_DIGEST_SENTINEL:
        raise ContractError(
            f"chart image digest is {observed!r}; the committed chart must carry the "
            "all-zeros fail-closed sentinel before substitution"
        )
    embedded, count = CHART_DIGEST_LINE_RE.subn(lambda _m: f"  digest: {expected}", values)
    if count != 1:
        raise ContractError(f"expected exactly one substitutable digest line, found {count}")
    assert_chart_image_digest(embedded, expected)
    return embedded


# --------------------------------------------------------------------------
# Git walk
# --------------------------------------------------------------------------


def _git(repository: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repository), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if completed.returncode != 0:
        raise ContractError(f"git {' '.join(args)} failed")
    return completed.stdout.strip()


def _git_file(repository: Path, revision: str, path: str) -> str:
    if path == "manifest.json":
        present = set(_git(repository, "ls-tree", "-r", "--name-only", revision,
                           "--", "manifest.json", "plugin/manifest.json").splitlines())
        if len(present) > 1:
            raise ContractError("committed tree has duplicate plugin manifests")
        if present == {"plugin/manifest.json"}:
            version = _version_at(repository, revision)
            if version is None or not version.legacy:
                raise ContractError("new release requires the root plugin manifest")
            path = "plugin/manifest.json"
    completed = subprocess.run(
        ["git", "-C", str(repository), "show", f"{revision}:{path}"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if completed.returncode != 0:
        raise ContractError(f"{path} is absent at {revision}")
    return completed.stdout


def _version_at(repository: Path, revision: str) -> Version | None:
    completed = subprocess.run(
        ["git", "-C", str(repository), "show", f"{revision}:VERSION"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if completed.returncode != 0:
        return None
    return Version.parse(completed.stdout)


def _locks_present(repository: Path, revision: str) -> set[str]:
    """Which of the release locks exist at one revision."""
    listed = _git(
        repository, "ls-tree", "-r", "--name-only", revision, "--", *RELEASE_LOCK_PATHS,
        "plugin/manifest.json"
    )
    present = set(listed.splitlines())
    if "plugin/manifest.json" in present:
        if "manifest.json" in present:
            raise ContractError("committed tree has duplicate plugin manifests")
        present.remove("plugin/manifest.json")
        present.add("manifest.json")
    return present & set(RELEASE_LOCK_PATHS)


def _linear_commits(repository: Path, base_sha: str, head_sha: str) -> list[str]:
    """Every commit in one contiguous, merge-free base..head range."""
    _git(repository, "merge-base", "--is-ancestor", base_sha, head_sha)
    raw = _git(repository, "rev-list", "--first-parent", "--reverse", f"{base_sha}..{head_sha}")
    commits = raw.splitlines() if raw else []
    if not commits or commits[-1] != head_sha:
        raise ContractError("release range is empty or does not end at the exact head")
    previous = base_sha
    for commit in commits:
        fields = _git(repository, "rev-list", "--parents", "-n", "1", commit).split()
        if len(fields) != 2 or fields[0] != commit or fields[1] != previous:
            raise ContractError("release range must be one contiguous linear commit chain")
        previous = commit
    return commits


def _first_parent_history(repository: Path, head_sha: str) -> list[str]:
    raw = _git(repository, "rev-list", "--first-parent", "--reverse", head_sha)
    commits = raw.splitlines() if raw else []
    if not commits or commits[-1] != head_sha:
        raise ContractError("release history is empty or does not end at the exact head")
    previous: str | None = None
    for commit in commits:
        fields = _git(repository, "rev-list", "--parents", "-n", "1", commit).split()
        if fields[0] != commit:
            raise ContractError("release history commit identity is not exact")
        if previous is None:
            if len(fields) != 1:
                raise ContractError("release history root must have no parent")
        elif len(fields) < 2 or fields[1] != previous:
            raise ContractError("release history first-parent chain is not contiguous")
        previous = commit
    return commits


def _monotonic_transitions(
    repository: Path, base_sha: str, commits: list[str]
) -> list[tuple[str, str, Version]]:
    """Classify every release boundary; refuse skip, reversion, deletion."""
    current = _version_at(repository, base_sha)
    if current is None:
        raise ContractError("release transition base must contain VERSION")
    previous = base_sha
    transitions: list[tuple[str, str, Version]] = []
    for commit in commits:
        observed = _version_at(repository, commit)
        if observed == current:
            previous = commit
            continue
        step = next(
            (candidate for candidate in release_steps(current) if candidate == observed), None
        )
        if step is None:
            rendered = "absent" if observed is None else str(observed)
            admissible = ", ".join(str(version) for version in release_steps(current))
            raise ContractError(
                f"commit {commit} version {rendered} must remain at {current} "
                f"or advance exactly one release step to one of: {admissible}"
            )
        transitions.append((previous, commit, step))
        current = step
        previous = commit
    return transitions


def walk_genesis(
    repository: Path, base_sha: str, head_sha: str, commits: list[str]
) -> Version:
    """THE ONE RANGE whose base predates every release lock.

    A repository born from GitHub's own root commit carries README.md and
    LICENSE and nothing else, so `_monotonic_transitions` -- which needs a
    VERSION at the base to advance from -- can never classify the first range
    and the first release could never happen. This is the narrow answer, and
    every clause of it is a refusal:

      * the head must carry ALL seven locks, agreeing on one version, through
        the same `validate_snapshot` every other range uses;
      * every commit that INTRODUCES a lock must introduce it at that same
        version, so a range cannot assemble the locks out of disagreeing
        pieces and only reconcile them at the tip;
      * no commit may REMOVE a lock, so a lock cannot be deleted and re-added
        to dodge the introduction check.

    Anything else from a lock-less base denies -- including a documentation
    range, which is deliberate: the first merge into a fresh repository is the
    one that creates the release machinery, and a no-artifact verdict there
    would retain a version that does not exist yet.

    This rule is UNREACHABLE the moment `main` carries a single lock, so it
    governs exactly one range in the life of the repository and cannot be
    reached again by deleting locks (that is the removal refusal above,
    applied to a base that already has them by the ordinary rules).
    """
    head_locks = _locks_present(repository, head_sha)
    missing = sorted(set(RELEASE_LOCK_PATHS) - head_locks)
    if missing:
        raise ContractError(
            "genesis range (the base carries no release lock): the head must introduce "
            f"all seven locks; absent at head: {', '.join(missing)}"
        )
    version = validate_snapshot(
        {path: _git_file(repository, head_sha, path) for path in RELEASE_LOCK_PATHS}
    ).version

    present = _locks_present(repository, base_sha)
    if present:
        raise ContractError("genesis range base carries release locks; this is not genesis")
    for commit in commits:
        observed = _locks_present(repository, commit)
        removed = sorted(present - observed)
        if removed:
            raise ContractError(
                f"genesis range: commit {commit} removes release lock(s) {', '.join(removed)}"
            )
        for path in sorted(observed - present):
            introduced = _lock_version(path, _git_file(repository, commit, path))
            if introduced != version:
                raise ContractError(
                    f"genesis range: commit {commit} introduces {path} at {introduced}, "
                    f"but the range releases {version}"
                )
        present = observed
    return version


def _validated_history_transitions(
    repository: Path, head_sha: str
) -> list[tuple[str, str, Version]]:
    """Prove every publisher-visible VERSION state on the whole mainline."""
    history = _first_parent_history(repository, head_sha)
    baseline_index = next(
        (index for index, commit in enumerate(history) if _version_at(repository, commit)),
        None,
    )
    if baseline_index is None:
        raise ContractError("release history contains no VERSION baseline")
    transitions = _monotonic_transitions(
        repository, history[baseline_index], history[baseline_index + 1 :]
    )
    # The genesis boundary, prepended when the mainline still carries the
    # lock-less prefix the repository was born with. Without it the first
    # release has no boundary to recover and `release-window` -- which the
    # orchestrator calls to bind the version and tag -- would deny v0.1.0
    # forever. It is bounded to the prefix BEFORE VERSION first appears, so it
    # adds nothing once ordinary boundaries exist and cannot be re-entered.
    lockless = [
        index
        for index in range(baseline_index)
        if not _locks_present(repository, history[index])
    ]
    if lockless:
        genesis_version = _version_at(repository, history[baseline_index])
        if genesis_version is None:  # pragma: no cover - baseline_index selected on this
            raise ContractError("release history baseline lost its VERSION")
        return [(history[lockless[-1]], history[baseline_index], genesis_version)] + transitions
    return transitions


def is_documentation_path(path: str) -> bool:
    """The closed documentation allowlist: what a docs-only range may touch."""
    if path in DOCUMENTATION_FILES:
        return True
    return path.startswith(DOCUMENTATION_TREE) and path.endswith(".md")


def is_no_artifact_path(path: str) -> bool:
    """Documentation, or a path no shipped artifact is built from."""
    return (is_documentation_path(path) or path in NO_ARTIFACT_FILES
            or path.startswith(NO_ARTIFACT_TREES))


def _diff_entries(repository: Path, base: str, commit: str) -> list[tuple[str, str, str, str]]:
    completed = subprocess.run(
        [
            "git", "-C", str(repository), "diff", "--raw", "-z",
            "--no-renames", "--no-color", base, commit,
        ],
        check=False,
        capture_output=True,
    )
    if completed.returncode != 0:
        raise ContractError(f"git diff walk failed between {base} and {commit}")
    try:
        raw = completed.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError(f"diff between {base} and {commit} carries undecodable paths") from exc
    fields = raw.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 2 != 0:
        raise ContractError(f"diff between {base} and {commit} is not meta/path paired")
    entries: list[tuple[str, str, str, str]] = []
    for meta, path in zip(fields[0::2], fields[1::2]):
        if not re.fullmatch(
            r":[0-7]{6} [0-7]{6} [0-9a-f]{7,64} [0-9a-f]{7,64} [ACDMTUX]", meta
        ) or not path:
            raise ContractError(f"diff entry between {base} and {commit} is malformed")
        parts = meta.split(" ")
        entries.append((parts[0][1:], parts[1], parts[4], path))
    return entries


def _paths_outside(
    repository: Path, base: str, commit: str, allowed: Callable[[str], bool]
) -> list[str]:
    offending: list[str] = []
    for src_mode, dst_mode, status, path in _diff_entries(repository, base, commit):
        if status not in _DIFF_STATUSES:
            offending.append(path)
        elif src_mode not in _DIFF_MODES or dst_mode not in _DIFF_MODES:
            offending.append(path)
        elif not allowed(path):
            offending.append(path)
    return offending


def docs_only(repository: Path, base_sha: str, head_sha: str) -> bool:
    """Whether every path `base..head` changes is documentation.

    The PR gate skips the end-to-end jobs that only exercise the image for
    such a range. A symlink, a mode change or an unresolvable range is not
    documentation, and an error here fails the gate rather than skipping.
    """
    base_sha = require_sha(base_sha, "base SHA")
    head_sha = require_sha(head_sha, "head SHA")
    for sha in (base_sha, head_sha):
        if _git(repository, "rev-parse", f"{sha}^{{commit}}") != sha:
            raise ContractError("docs-only range does not resolve exactly")
    return not _paths_outside(repository, base_sha, head_sha, is_documentation_path)


def classify_transition(
    repository: Path, base_sha: str, head_sha: str, *, first_parent: bool
) -> dict[str, object]:
    """Classify one protected range as artifact or no-artifact, fail closed."""
    base_sha = require_sha(base_sha, "base SHA")
    head_sha = require_sha(head_sha, "head SHA")
    if _git(repository, "rev-parse", f"{base_sha}^{{commit}}") != base_sha:
        raise ContractError("base SHA did not resolve exactly")
    if _git(repository, "rev-parse", f"{head_sha}^{{commit}}") != head_sha:
        raise ContractError("head SHA did not resolve exactly")
    commits = _linear_commits(repository, base_sha, head_sha)
    # GENESIS, and only genesis: a base carrying NONE of the seven locks is the
    # one state the ordinary rules cannot classify, because they advance a
    # version the base does not have. A base carrying ANY lock takes the
    # unchanged path below.
    if not _locks_present(repository, base_sha):
        # `first_parent` is deliberately not consulted here, and this is why:
        # the ordinary path uses it to cross-check the range's boundary against
        # the whole mainline, because a range can sit anywhere in a long
        # history. A genesis range cannot. Its base carries no lock, so every
        # lock in existence was introduced inside the range and `walk_genesis`
        # has already checked each one at the commit that introduced it. A
        # cross-check here could never fail, and a guard that cannot fail is
        # decoration standing next to guards that can.
        version = walk_genesis(repository, base_sha, head_sha, commits)
        return {
            "class": "artifact",
            "base_sha": base_sha,
            "source_sha": head_sha,
            "version": str(version),
            "tag": version.tag,
        }
    offending: list[str] = []
    previous = base_sha
    for commit in commits:
        offending.extend(_paths_outside(repository, previous, commit, is_no_artifact_path))
        previous = commit
    if offending:
        if not _monotonic_transitions(repository, base_sha, commits):
            raise ContractError(
                "artifact-surface paths changed without one exact release step: "
                + ", ".join(sorted(set(offending))[:8])
            )
        intent = validate_transition(repository, base_sha, head_sha, first_parent=first_parent)
        return {
            "class": "artifact",
            "base_sha": base_sha,
            "source_sha": intent.source_sha,
            "version": str(intent.version),
            "tag": intent.tag,
        }
    # STRUCTURAL BACKSTOPS, and deliberately kept. Neither of the two checks
    # below can fail today: no release lock is a no-artifact path, so a range
    # that touched one already left `offending` non-empty and took the
    # artifact path above. They exist for the day somebody widens
    # `is_no_artifact_path` -- the one edit that would make a lock change look
    # like documentation -- so that widening fails loudly here instead of
    # silently retiring the release. They are backstops, not live guards, and
    # should not be scored as either passing or decorative checks.
    boundaries = _monotonic_transitions(repository, base_sha, commits)
    if boundaries:
        raise ContractError(
            "no-artifact range must contain exactly 0 release boundaries; "
            f"found {len(boundaries)}"
        )
    for path in RELEASE_LOCK_PATHS:
        if _git_file(repository, base_sha, path) != _git_file(repository, head_sha, path):
            raise ContractError(f"no-artifact range mutated release lock {path}")
    retained = validate_snapshot(
        {path: _git_file(repository, head_sha, path) for path in RELEASE_LOCK_PATHS}
    )
    return {
        "class": "no-artifact",
        "base_sha": base_sha,
        "source_sha": head_sha,
        "version": str(retained.version),
        "tag": retained.tag,
        "commits": len(commits),
    }


def validate_transition(
    repository: Path, base_sha: str, head_sha: str, *, first_parent: bool
) -> ReleaseIntent:
    base_sha = require_sha(base_sha, "base SHA")
    head_sha = require_sha(head_sha, "head SHA")
    commits = _linear_commits(repository, base_sha, head_sha)
    transitions = _monotonic_transitions(repository, base_sha, commits)
    if len(transitions) != 1:
        raise ContractError("release range must contain exactly one release boundary")
    if first_parent:
        history = _validated_history_transitions(repository, head_sha)
        if not history or history[-1] != transitions[0]:
            raise ContractError("release range boundary is not the publisher-visible boundary")
    base_version = Version.parse(_git_file(repository, base_sha, "VERSION"))
    head_files = {path: _git_file(repository, head_sha, path) for path in RELEASE_LOCK_PATHS}
    head = validate_snapshot(head_files)
    require_appended_changelog(
        _git_file(repository, base_sha, "CHANGELOG.md"), head_files["CHANGELOG.md"]
    )
    require_release_step(base_version, head.version)
    return ReleaseIntent(source_sha=head_sha, version=head.version)


def discover_transition_window(repository: Path, head_sha: str) -> TransitionWindow:
    """Recover the last boundary from the exhaustively validated mainline."""
    head_sha = require_sha(head_sha, "head SHA")
    if _git(repository, "rev-parse", f"{head_sha}^{{commit}}") != head_sha:
        raise ContractError("head SHA did not resolve exactly")
    transitions = _validated_history_transitions(repository, head_sha)
    if not transitions:
        raise ContractError("release history contains no release boundary")
    head = validate_snapshot(
        {path: _git_file(repository, head_sha, path) for path in RELEASE_LOCK_PATHS}
    )
    base_sha, _commit, transition_version = transitions[-1]
    if transition_version != head.version:
        raise ContractError("release head does not retain the last release boundary")
    return TransitionWindow(
        base_sha=base_sha, intent=ReleaseIntent(source_sha=head_sha, version=head.version)
    )


def release_ledger(
    repository: Path, head: str, releases: list[object]
) -> list[dict[str, str]]:
    """What every version main has advanced to still owes, oldest first.

    The orchestrator dispatches the publisher once per merge and keeps nothing,
    so a failed dispatch leaves a version on main that nobody is asked to
    deliver. This walks the same validated transitions `release-window` does
    and gives each version one state:

      owed       no tag names a main commit at this version
      tagged     tagged, and no published Release
      published  a published Release that is not yet the immutable one
                 carrying its sealed evidence manifest
      verified   immutable, final, and carrying `obsync-<tag>-release-manifest.json`;
                 the weekly audit re-proves the newest one in depth

    A tag on a commit outside main's first-parent history, or at another
    version, is refused rather than counted.
    """
    head_sha = _git(repository, "rev-parse", "--verify", f"{head}^{{commit}}")
    transitions = _validated_history_transitions(repository, head_sha)
    mainline = set(_first_parent_history(repository, head_sha))
    published: dict[str, Mapping[str, object]] = {}
    for raw in releases:
        record = _object(raw, "Release listing entry")
        tag = record.get("tag_name")
        if not isinstance(tag, str) or tag in published:
            raise ContractError("Release listing has a missing or repeated tag_name")
        if record.get("draft") is False:
            published[tag] = record
    ledger: list[dict[str, str]] = []
    for _base, boundary, version in transitions:
        tag = version.tag
        resolved = subprocess.run(
            ["git", "-C", str(repository), "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"],
            check=False, capture_output=True, text=True,
        )
        record = published.get(tag)
        if resolved.returncode != 0:
            state = "owed"
        elif resolved.stdout.strip() not in mainline or _version_at(repository, resolved.stdout.strip()) != version:
            raise ContractError(f"tag {tag} does not name a main commit at {version}")
        elif record is None:
            state = "tagged"
        elif (
            record.get("immutable") is True
            and record.get("prerelease") is False
            and f"obsync-{tag}-release-manifest.json"
            in {asset.get("name") for asset in _array(record.get("assets"), "Release assets") if isinstance(asset, Mapping)}
        ):
            state = "verified"
        else:
            state = "published"
        ledger.append({"version": str(version), "tag": tag, "commit": boundary, "state": state})
    return ledger


def owed_versions(ledger: list[dict[str, str]]) -> list[str]:
    """The owed versions the audit refuses: every one from `OWED_FROM` on."""
    return [
        entry["version"] for entry in ledger
        if entry["state"] == "owed" and Version.parse(entry["version"]) >= Version(*OWED_FROM)
    ]


# --------------------------------------------------------------------------
# GitHub event and run records
# --------------------------------------------------------------------------


def plan_workflow_run(event: Mapping[str, object], expected_repository: str) -> str:
    repository = event.get("repository")
    run = event.get("workflow_run")
    if not isinstance(repository, Mapping) or repository.get("full_name") != expected_repository:
        raise ContractError("workflow_run repository identity mismatch")
    if not isinstance(run, Mapping):
        raise ContractError("workflow_run payload is absent")
    for key, expected in {
        "name": EXPECTED_WORKFLOW,
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "head_branch": "main",
    }.items():
        if run.get(key) != expected:
            raise ContractError(f"workflow_run {key} must equal {expected!r}")
    path = run.get("path")
    if not isinstance(path, str) or path.split("@", 1)[0] != EXPECTED_WORKFLOW_PATH:
        raise ContractError("workflow_run path is not the protected PR gate")
    head_repository = run.get("head_repository")
    if (
        not isinstance(head_repository, Mapping)
        or head_repository.get("full_name") != expected_repository
    ):
        raise ContractError("workflow_run head repository identity mismatch")
    return require_sha(run.get("head_sha"), "workflow_run head SHA")


def validate_main_run_record(
    run: Mapping[str, object],
    *,
    expected_repository: str,
    expected_run_id: int,
    expected_source_sha: str,
) -> str:
    if (
        isinstance(expected_run_id, bool)
        or not isinstance(expected_run_id, int)
        or expected_run_id <= 0
        or run.get("id") != expected_run_id
    ):
        raise ContractError("Actions run ID is not the exact positive requested run ID")
    for field in ("repository", "head_repository"):
        record = _object(run.get(field), f"Actions run {field}")
        if record.get("full_name") != expected_repository:
            raise ContractError(f"Actions run {field} identity mismatch")
    for key, expected in {
        "name": EXPECTED_WORKFLOW,
        "path": EXPECTED_WORKFLOW_PATH,
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "head_branch": "main",
    }.items():
        if run.get(key) != expected:
            raise ContractError(f"Actions run {key} must equal {expected!r}")
    source_sha = require_sha(expected_source_sha, "publisher source SHA")
    if require_sha(run.get("head_sha"), "Actions run head SHA") != source_sha:
        raise ContractError("successful main run does not bind the requested source SHA")
    return source_sha


def _validate_job_inventory(
    record: Mapping[str, object],
    *,
    expected: Mapping[str, str],
    expected_run_id: int,
    expected_source_sha: str,
    label: str,
) -> str:
    if isinstance(expected_run_id, bool) or not isinstance(expected_run_id, int) or expected_run_id <= 0:
        raise ContractError(f"{label} jobs run ID must be positive")
    source_sha = require_sha(expected_source_sha, f"{label} jobs source SHA")
    jobs = _array(record.get("jobs"), f"{label} jobs")
    total_count = record.get("total_count")
    if isinstance(total_count, bool) or total_count != len(jobs):
        raise ContractError(f"{label} jobs total_count does not equal the returned job count")
    if len(jobs) != len(expected):
        raise ContractError(f"{label} run does not contain the exact job count")
    observed: dict[str, str] = {}
    job_ids: set[int] = set()
    for raw_job in jobs:
        job = _object(raw_job, f"{label} job")
        job_id = job.get("id")
        if isinstance(job_id, bool) or not isinstance(job_id, int) or job_id <= 0:
            raise ContractError(f"{label} job ID must be a positive integer")
        if job_id in job_ids:
            raise ContractError(f"{label} jobs contain a duplicate job ID")
        job_ids.add(job_id)
        if job.get("run_id") != expected_run_id:
            raise ContractError(f"{label} job belongs to a different run")
        if require_sha(job.get("head_sha"), f"{label} job head SHA") != source_sha:
            raise ContractError(f"{label} job belongs to a different source SHA")
        name = job.get("name")
        if not isinstance(name, str) or name not in expected:
            raise ContractError(f"{label} jobs contain a missing or foreign job name")
        if name in observed:
            raise ContractError(f"{label} jobs contain a duplicate job name")
        if job.get("status") != "completed":
            raise ContractError(f"{label} job {name!r} is not completed")
        if job.get("conclusion") != expected[name]:
            raise ContractError(f"{label} job {name!r} conclusion must equal {expected[name]!r}")
        observed[name] = expected[name]
    # No closing `observed == expected` comparison: the exact length check
    # above, plus the per-job refusals of a foreign or duplicated name, already
    # force it. An assertion no input can fail is decorative, and a decorative
    # check next to real ones teaches a reader to trust the wrong thing.
    return source_sha


def validate_main_jobs_record(
    record: Mapping[str, object], *, expected_run_id: int, expected_source_sha: str
) -> str:
    return _validate_job_inventory(
        record,
        expected=EXPECTED_MAIN_JOBS,
        expected_run_id=expected_run_id,
        expected_source_sha=expected_source_sha,
        label="Actions",
    )


def validate_codeql_jobs_record(
    record: Mapping[str, object], *, expected_run_id: int, expected_source_sha: str
) -> str:
    return _validate_job_inventory(
        record,
        expected=EXPECTED_CODEQL_JOBS,
        expected_run_id=expected_run_id,
        expected_source_sha=expected_source_sha,
        label="CodeQL",
    )


def _classify_auxiliary_run_record(
    record: Mapping[str, object], *, expected_repository: str, expected_source_sha: str,
    workflow: str, path: str, label: str
) -> int | None:
    """Resolve exactly one required auxiliary push run for the authorized main SHA."""
    source_sha = require_sha(expected_source_sha, f"{label} source SHA")
    runs = _array(record.get("workflow_runs"), f"{label} workflow runs")
    total_count = record.get("total_count")
    if isinstance(total_count, bool) or total_count != len(runs):
        raise ContractError(f"{label} run total_count does not equal the returned run count")
    if not runs:
        return None
    if len(runs) != 1:
        raise ContractError(f"{label} exact-SHA query returned duplicate or foreign runs")
    run = _object(runs[0], f"{label} workflow run")
    run_id = run.get("id")
    if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id <= 0:
        raise ContractError(f"{label} run ID must be a positive integer")
    for field in ("repository", "head_repository"):
        record_field = _object(run.get(field), f"{label} run {field}")
        if record_field.get("full_name") != expected_repository:
            raise ContractError(f"{label} run {field} identity mismatch")
    for key, expected in {
        "name": workflow,
        "path": path,
        "event": "push",
        "head_branch": "main",
        "head_sha": source_sha,
    }.items():
        if run.get(key) != expected:
            raise ContractError(f"{label} run {key} must equal {expected!r}")
    status = run.get("status")
    if status in {"queued", "in_progress", "waiting", "requested", "pending"}:
        if run.get("conclusion") is not None:
            raise ContractError(f"incomplete {label} run already has a conclusion")
        return None
    if status != "completed" or run.get("conclusion") != "success":
        raise ContractError(f"exact-SHA {label} run is not completed successfully")
    return run_id


def classify_codeql_run_record(record: Mapping[str, object], *, expected_repository: str, expected_source_sha: str) -> int | None:
    return _classify_auxiliary_run_record(record, expected_repository=expected_repository,
        expected_source_sha=expected_source_sha, workflow=EXPECTED_CODEQL_WORKFLOW,
        path=EXPECTED_CODEQL_WORKFLOW_PATH, label="CodeQL")


def classify_cli_run_record(record: Mapping[str, object], *, expected_repository: str, expected_source_sha: str) -> int | None:
    return _classify_auxiliary_run_record(record, expected_repository=expected_repository,
        expected_source_sha=expected_source_sha, workflow=EXPECTED_CLI_WORKFLOW,
        path=EXPECTED_CLI_WORKFLOW_PATH, label="CLI native")


def validate_cli_jobs_record(record: Mapping[str, object], *, expected_run_id: int, expected_source_sha: str) -> str:
    return _validate_job_inventory(record, expected=EXPECTED_CLI_JOBS,
        expected_run_id=expected_run_id, expected_source_sha=expected_source_sha, label="CLI native")


def validate_release_destinations(repository: str, image: str, chart: str) -> None:
    if repository != EXPECTED_REPOSITORY:
        raise ContractError("release repository identity is not exact")
    if image != EXPECTED_IMAGE:
        raise ContractError("release image package identity is not exact")
    if chart != EXPECTED_CHART:
        raise ContractError("release chart package identity is not exact")


def validate_publisher(
    root: Path,
    source_sha: str,
    checkout_sha: str,
    workflow_sha: str,
    ref: str,
    event_name: str,
    repository: str,
    workflow_ref: str,
    image: str,
    chart: str,
) -> ReleaseIntent:
    """Bind protected workflow, authorized checkout, and committed locks."""
    source_sha = require_sha(source_sha, "publisher source SHA")
    checkout_sha = require_sha(checkout_sha, "publisher checkout SHA")
    if event_name != "workflow_dispatch":
        raise ContractError("publisher accepts only explicit workflow_dispatch")
    if ref != "refs/heads/main":
        raise ContractError("publisher workflow must be selected from protected main")
    if workflow_ref != f"{repository}/{EXPECTED_PUBLISHER_PATH}@refs/heads/main":
        raise ContractError("publisher workflow identity is not protected main")
    validate_release_destinations(repository, image, chart)
    if source_sha != workflow_sha:
        raise ContractError("publisher workflow SHA does not equal the authorized source")
    if source_sha != checkout_sha:
        raise ContractError("publisher source SHA does not equal the authorized checkout")
    if (root / "plugin/manifest.json").exists() or (root / "plugin/manifest.json").is_symlink():
        raise ContractError("publisher requires one canonical root plugin manifest")
    files = {path: (root / path).read_text(encoding="utf-8") for path in RELEASE_LOCK_PATHS}
    version = validate_snapshot(files).version
    if version.legacy:
        raise ContractError("migrated publisher cannot publish a legacy release")
    return ReleaseIntent(source_sha=source_sha, version=version)


# --------------------------------------------------------------------------
# Tag, Release, and evidence records
# --------------------------------------------------------------------------


def _canonical_json(record: Mapping[str, object]) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"


def _same_instant(actual: object, expected: str, field: str) -> None:
    if not isinstance(actual, str):
        raise ContractError(f"{field} must be an ISO-8601 timestamp")
    try:
        actual_time = dt.datetime.fromisoformat(actual.replace("Z", "+00:00"))
        expected_time = dt.datetime.fromisoformat(expected.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"{field} must be an ISO-8601 timestamp") from exc
    if actual_time.tzinfo is None or expected_time.tzinfo is None or actual_time != expected_time:
        raise ContractError(f"{field} does not equal the deterministic source-commit instant")


def validate_tag_record(
    ref_record: Mapping[str, object],
    tag_record: Mapping[str, object],
    *,
    tag: str,
    source_sha: str,
    message: str,
    tagger_name: str,
    tagger_email: str,
    tagger_date: str,
) -> None:
    source_sha = require_sha(source_sha, "tag source SHA")
    if ref_record.get("ref") != f"refs/tags/{tag}":
        raise ContractError("tag ref name is not exact")
    ref_object = _object(ref_record.get("object"), "tag ref object")
    if ref_object.get("type") != "tag":
        raise ContractError("release tag must be annotated, never lightweight")
    if require_sha(ref_object.get("sha"), "tag object SHA") != tag_record.get("sha"):
        raise ContractError("tag ref and tag object disagree")
    if tag_record.get("tag") != tag:
        raise ContractError("tag object name is not exact")
    if tag_record.get("message") != message:
        raise ContractError("tag object message is not exact")
    tagged = _object(tag_record.get("object"), "tag target")
    if tagged.get("type") != "commit" or require_sha(tagged.get("sha"), "tag target SHA") != source_sha:
        raise ContractError("tag does not point at the exact authorized source commit")
    tagger = _object(tag_record.get("tagger"), "tag tagger")
    if tagger.get("name") != tagger_name or tagger.get("email") != tagger_email:
        raise ContractError("tag tagger identity is not exact")
    _same_instant(tagger.get("date"), tagger_date, "tag tagger date")


def classify_tag_state(
    http_status: int,
    ref_record: Mapping[str, object] | None,
    tag_record: Mapping[str, object] | None,
    **expected: str,
) -> str:
    if http_status == 404:
        if ref_record is not None or tag_record is not None:
            raise ContractError("absent tag state cannot carry tag records")
        return "absent"
    if http_status != 200:
        raise ContractError(f"tag ref probe returned unexpected HTTP {http_status}")
    if ref_record is None or tag_record is None:
        raise ContractError("present tag state requires both REST tag records")
    validate_tag_record(ref_record, tag_record, **expected)
    return "exact"


def release_version(tag: str) -> Version:
    parsed = Version.parse(tag[1:] if tag.startswith("v") else tag)
    if parsed.tag != tag:
        raise ContractError("release tag does not match the version's publication format")
    return parsed


def release_manifest_asset_name(tag: str) -> str:
    release_version(tag)
    return f"obsync-{tag}-release-manifest.json"


def plugin_bundle_asset_name(tag: str) -> str:
    release_version(tag)
    return f"obsync-plugin-{tag}.zip"


def plugin_asset_records(bundle: bytes | None, version: Version, digest: str) -> dict:
    """Bind the native install files to the exact, bounded three-file archive."""
    if bundle is None or not 0 < len(bundle) <= PLUGIN_BUNDLE_MAX_BYTES:
        raise ContractError("native plugin release requires a bounded plugin bundle")
    if "sha256:" + hashlib.sha256(bundle).hexdigest() != digest:
        raise ContractError("plugin bundle bytes do not match the expected digest")
    try:
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            members = archive.infolist()
            if sorted(item.filename for item in members) != sorted(PLUGIN_FILES):
                raise ContractError("plugin bundle must contain exactly the three native files")
            if sum(item.file_size for item in members) > PLUGIN_BUNDLE_MAX_BYTES:
                raise ContractError("expanded plugin bundle exceeds the audit budget")
            records = {}
            for item in members:
                # Directory spelling is also excluded by the closed inventory;
                # keep this backstop if that inventory is ever extended.
                if (item.flag_bits & 1 or item.is_dir() or
                        stat.S_IFMT(item.external_attr >> 16) not in {0, stat.S_IFREG}):
                    raise ContractError("plugin bundle members must be ordinary unencrypted files")
                content = archive.read(item)
                if not content:
                    raise ContractError("native plugin files must be nonempty")
                records[item.filename] = {
                    "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
                    "size": len(content),
                    "content_type": PLUGIN_FILES[item.filename],
                }
                if item.filename == "manifest.json":
                    manifest = _object(json.loads(content), "plugin manifest")
                    if manifest.get("id") != version.plugin_id or manifest.get("version") != str(version):
                        raise ContractError("plugin manifest identity/version does not match the release")
            return records
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, UnicodeDecodeError,
            json.JSONDecodeError) as exc:
        raise ContractError("plugin bundle is unreadable") from exc


def server_archive_asset_name(tag: str, platform: str) -> str:
    release_version(tag)
    if platform not in SERVER_ARCHIVE_MACHINES:
        raise ContractError("server archive platform is not a production platform")
    return f"obsync-server-{tag}-{platform.replace('/', '-')}.tar.gz"


def build_server_archive(source: Path, tag: str, platform: str) -> bytes:
    """Pack one exported `server-dist` tree into its deterministic tarball.

    Sorted entries, one fixed timestamp, owner root, fixed modes, ustar (no
    extended headers), gzip with no name and no time: the same tree always
    packs to the same bytes, so a re-run cannot classify its own Release
    asset as foreign. Root owns every entry because the unpacked program must
    not be writable by the unprivileged user that runs it.
    """
    top = server_archive_asset_name(tag, platform).removesuffix(".tar.gz")
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for path in [source, *sorted(source.rglob("*"))]:
            relative = path.relative_to(source).as_posix()
            info = tarfile.TarInfo(top if relative == "." else f"{top}/{relative}")
            info.mtime, info.uid, info.gid, info.uname, info.gname = (
                SERVER_ARCHIVE_MTIME, 0, 0, "root", "root")
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ContractError("server export holds something other than files and directories")
            if path.is_dir():
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                archive.addfile(info)
            else:
                data = path.read_bytes()
                info.size, info.mode = len(data), 0o755 if relative == "obsyncd" else 0o644
                archive.addfile(info, io.BytesIO(data))
    packed = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=packed, mtime=0, compresslevel=9) as stream:
        stream.write(raw.getvalue())
    return packed.getvalue()


def server_archive_records(
    archives: Mapping[str, bytes] | None, version: Version, plugin_files: Mapping[str, object]
) -> dict:
    """Bind each platform's tarball to its name, bytes, binary and plugin files.

    Read as untrusted input, because the read-only audit downloads it: bounded
    before and after decompression, every entry a plain file or directory
    under the one top directory, and nothing extracted to disk.
    """
    if archives is None or set(archives) != set(RELEASE_MANIFEST_PLATFORMS):
        raise ContractError("server release requires one archive per production platform")
    records = {}
    for platform in RELEASE_MANIFEST_PLATFORMS:
        data = archives[platform]
        if not 0 < len(data) <= SERVER_ARCHIVE_MAX_BYTES:
            raise ContractError("server archive is empty or exceeds its budget")
        name = server_archive_asset_name(version.tag, platform)
        top = name.removesuffix(".tar.gz")
        files: dict[str, bytes] = {}
        seen: set[str] = set()
        try:
            # INFLATED WHOLE, AND BOUNDED, BEFORE TAR PARSES A BYTE (review of
            # c4668d4). Counting the files tar handed back left tar's own
            # parsing unbounded: an extended header is metadata read in full
            # ahead of its member, and 64 KiB of gzip carried a 64 MiB one.
            # One gzip member and nothing after it, because an extractor reads
            # on into what follows and this audit would not.
            inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
            raw = inflater.decompress(data, SERVER_ARCHIVE_MAX_BYTES + 1)
            if len(raw) > SERVER_ARCHIVE_MAX_BYTES:
                raise ContractError("server archive exceeds its budget once decompressed")
            if not inflater.eof or inflater.unused_data:
                raise ContractError("server archive is unreadable")
            # THE PUBLISHER WRITES ONE USTAR HEADER BLOCK PER ENTRY, BACK TO
            # BACK FROM BYTE ZERO, THEN ZEROS (reviews of c4668d4 and 510a7af).
            # Tar skips what it does not report -- an extension header, an
            # empty global one -- and stops at its first end marker, and an
            # extractor may read on. So every entry's data starts one header
            # block after the entry before it ended (tar reads no header
            # sooner, so nothing lies between), a directory holds no data, and
            # nothing but zeros follows the last entry. Every header says
            # POSIX USTAR, as the publisher's do: tar also reads V7 and GNU
            # headers, which the claim does not cover. And the archive ends as
            # the publisher's `close` ends it, two zero blocks and zeros to a
            # whole record: a shorter end is a truncated archive to an
            # extractor, whatever this reader made of it (review of 0f783ba).
            expected = 0
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
                for item in archive:
                    header = expected + 257
                    if (item.offset_data != expected + tarfile.BLOCKSIZE or (item.isdir() and item.size)
                            or raw[header:header + len(tarfile.POSIX_MAGIC)] != tarfile.POSIX_MAGIC):
                        raise ContractError("server archive entry is not plain USTAR")
                    expected = item.offset_data + -(-item.size // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE
                    parts = item.name.split("/")
                    inner = "/".join(parts[1:])
                    if (parts[0] != top or item.name in seen or len(seen) >= SERVER_ARCHIVE_MAX_ENTRIES
                            or any(part in {"", ".", ".."} for part in parts)):
                        raise ContractError("server archive entry is outside its directory or repeated")
                    # Unpacked by root, an entry keeps its owner and mode: the
                    # program must stay unwritable by the user that runs it.
                    if item.uid or item.gid or item.mode & 0o7022 or (
                            inner == "obsyncd" and item.mode & 0o777 != 0o755):
                        raise ContractError("server archive entry owner or mode is not the release's")
                    seen.add(item.name)
                    if item.isdir():
                        continue
                    # A plain file's bytes are all inside `raw`; a sparse one
                    # would be read back at a size it never stored.
                    if (item.type != tarfile.REGTYPE or
                            (inner not in SERVER_ARCHIVE_FILES and not inner.startswith("dashboard/"))):
                        raise ContractError("server archive carries a foreign, linked or sparse entry")
                    stream = archive.extractfile(item)
                    files[inner] = stream.read() if stream else b""
            if raw[expected:].strip(b"\0"):
                raise ContractError("server archive carries bytes after its entries")
            if len(raw) - expected < 2 * tarfile.BLOCKSIZE or len(raw) % tarfile.RECORDSIZE:
                raise ContractError("server archive does not end in two zero blocks and whole records")
        except (tarfile.TarError, OSError, EOFError, zlib.error) as exc:
            raise ContractError("server archive is unreadable") from exc
        if any(not files.get(member) for member in SERVER_ARCHIVE_FILES):
            raise ContractError("server archive lacks a required file")
        binary = files["obsyncd"]
        machine = int.from_bytes(binary[18:20], "little")
        if binary[:5] != b"\x7fELF\x02" or machine != SERVER_ARCHIVE_MACHINES[platform]:
            raise ContractError("server archive binary is not a 64-bit executable for its platform")
        for member, record in plugin_files.items():
            if "sha256:" + hashlib.sha256(files["plugin/" + member]).hexdigest() != _object(
                    record, "native plugin asset").get("digest"):
                raise ContractError("server archive plugin files differ from the released plugin")
        records[platform] = {
            "name": name,
            "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
    return records


def build_release_manifest(
    *,
    repository: str,
    source_sha: str,
    main_run_id: int,
    version: str,
    image: str,
    image_digest: str,
    chart: str,
    chart_digest: str,
    plugin_digest: str,
    plugin_bundle: bytes | None = None,
    server_archives: Mapping[str, bytes] | None = None,
    cli_archives: Mapping[str, bytes] | None = None,
) -> dict[str, object]:
    """The one canonical, deterministic publication evidence asset."""
    validate_release_destinations(repository, image, chart)
    source_sha = require_sha(source_sha, "release manifest source SHA")
    if isinstance(main_run_id, bool) or not isinstance(main_run_id, int) or main_run_id <= 0:
        raise ContractError("release manifest main run ID must be positive")
    parsed = Version.parse(version)
    image_digest = require_publishable_digest(image_digest, "release manifest image digest")
    chart_digest = require_publishable_digest(chart_digest, "release manifest chart digest")
    plugin_digest = _require_digest(plugin_digest, "release manifest plugin bundle digest")
    files = None
    if not parsed.legacy or plugin_bundle is not None:
        files = plugin_asset_records(plugin_bundle, parsed, plugin_digest)
    identity = f"https://github.com/{repository}/{RELEASE_MANIFEST_WORKFLOW}@refs/heads/main"
    policy = {
        "scanner": "trivy",
        "scanner_version": TRIVY_VERSION,
        "severities": list(TRIVY_SEVERITIES),
        "ignore_unfixed": False,
        "result": "pass",
    }
    manifest = {
        "schema": RELEASE_MANIFEST_SCHEMA if parsed.legacy else COMMUNITY_MANIFEST_SCHEMA,
        "repository": repository,
        "source_sha": source_sha,
        "main_run_id": main_run_id,
        "release": {"version": str(parsed), "tag": parsed.tag},
        "publisher": {"workflow": RELEASE_MANIFEST_WORKFLOW, "ref": "refs/heads/main"},
        "artifacts": {
            "image": {
                "repository": image,
                "tag": parsed.image_tag,
                "digest": image_digest,
                "platforms": list(RELEASE_MANIFEST_PLATFORMS),
                "signature_identity": identity,
            },
            "chart": {
                "repository": chart,
                "tag": str(parsed),
                "digest": chart_digest,
                "signature_identity": identity,
            },
            "plugin_bundle": {
                "name": plugin_bundle_asset_name(parsed.tag),
                "digest": plugin_digest,
                "contents": ["main.js", "manifest.json", "styles.css"],
            },
        },
        "vulnerability_scans": {
            "source": {**copy.deepcopy(policy), "target": source_sha, "main_run_id": main_run_id},
            "image": {**copy.deepcopy(policy), "target": f"{image}@{image_digest}"},
        },
    }
    if not parsed.legacy:
        manifest["artifacts"]["plugin_files"] = files
    if parsed.server_archives:
        manifest["artifacts"]["server_archives"] = server_archive_records(
            server_archives, parsed, files)
    elif server_archives is not None:
        raise ContractError(f"release {parsed} predates the server archives")
    if parsed.cli_archives:
        try:
            if not isinstance(cli_archives, Mapping) or set(cli_archives) != set(CLI_PLATFORMS):
                raise ValueError("one native CLI archive per supported platform is required")
            manifest["artifacts"]["cli_archives"] = {
                platform: cli_archive_record(cli_archives[platform], str(parsed), source_sha, platform)
                for platform in CLI_PLATFORMS
            }
        except (ValueError, TypeError, KeyError, zipfile.BadZipFile) as error:
            raise ContractError(f"CLI package refused: {error}") from error
    elif cli_archives is not None:
        raise ContractError(f"release {parsed} predates the CLI bundle")
    return manifest


def validate_release_manifest_record(
    manifest: Mapping[str, object],
    *,
    repository: str,
    source_sha: str,
    main_run_id: int,
    version: str,
    image: str,
    image_digest: str,
    chart: str,
    chart_digest: str,
    plugin_digest: str,
    plugin_bundle: bytes | None = None,
    server_archives: Mapping[str, bytes] | None = None,
    cli_archives: Mapping[str, bytes] | None = None,
) -> None:
    expected = build_release_manifest(
        repository=repository,
        source_sha=source_sha,
        main_run_id=main_run_id,
        version=version,
        image=image,
        image_digest=image_digest,
        chart=chart,
        chart_digest=chart_digest,
        plugin_digest=plugin_digest,
        plugin_bundle=plugin_bundle,
        server_archives=server_archives,
        cli_archives=cli_archives,
    )
    if manifest != expected:
        raise ContractError("release manifest is not the exact canonical evidence record")


def changelog_entry(text: str, version: Version) -> str:
    """One `## X.Y.Z` section's body, exactly as that release's commit wrote it.

    The Release page is read by people who install the plugin from Obsidian's
    directory and will never open this repository, so the notes lead with what
    changed rather than with digests. The section is read from the SOURCE
    COMMIT's changelog by the caller: a later commit may edit an entry under an
    already immutable release, and notes that moved with it would make the
    read-only audit fail against a body nobody can change.
    """
    headings = list(_CHANGELOG_HEADING_RE.finditer(text))
    for index, match in enumerate(headings):
        if Version.parse(match.group("version")) != version:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[match.end() : end].strip("\n")
        if not body.strip():
            raise ContractError(f"changelog entry for {version} is empty")
        return body
    raise ContractError(f"changelog carries no entry for {version}")


def build_release_notes(manifest: Mapping[str, object], changelog: str | None = None) -> str:
    release = _object(manifest.get("release"), "release manifest release")
    artifacts = _object(manifest.get("artifacts"), "release manifest artifacts")
    image = _object(artifacts.get("image"), "release manifest image")
    chart = _object(artifacts.get("chart"), "release manifest chart")
    plugin = _object(artifacts.get("plugin_bundle"), "release manifest plugin bundle")
    tag = str(release.get("tag"))
    version = release_version(tag)
    asset_name = release_manifest_asset_name(tag)
    asset_digest = "sha256:" + hashlib.sha256(_canonical_json(manifest)).hexdigest()
    servers = ""
    cli = ""
    provenance = ""
    if version.server_archives:
        archives = _object(artifacts.get("server_archives"), "release manifest server archives")
        for platform in RELEASE_MANIFEST_PLATFORMS:
            archive = _object(archives.get(platform), "release manifest server archive")
            servers += f"| Server ({platform}) | `{archive.get('name')}` (`{archive.get('digest')}`) |\n"
        provenance = ("The plugin files and server archives carry this workflow's build "
                      "provenance (`gh attestation verify`).\n")
    if version.cli_archives:
        clients = _object(artifacts.get("cli_archives"), "release manifest CLI archives")
        for platform in CLI_PLATFORMS:
            client = _object(clients.get(platform), "release manifest CLI archive")
            cli += f"| Native CLI ({platform}) | `{client.get('name')}` (`{client.get('digest')}`) |\n"
        provenance = "The plugin files, server archives and native CLI archives carry this workflow's build provenance (`gh attestation verify`).\n"

    evidence = (
        "| Artifact | Reference |\n| --- | --- |\n"
        f"| Image | `{image.get('repository')}:{image.get('tag')}@{image.get('digest')}` |\n"
        f"| Chart | `{chart.get('repository')}:{chart.get('tag')}@{chart.get('digest')}` |\n"
        f"| Plugin | `{plugin.get('name')}` (`{plugin.get('digest')}`) |\n"
        f"{servers}"
        f"{cli}"
        "\nImage and chart are signed with keyless Cosign by this workflow identity.\n"
        f"{provenance}"
        f"\nPublication evidence: `{asset_name}` (`{asset_digest}`).\n"
    )
    # EVERY RELEASE THROUGH 1.0.0 KEEPS ITS EXACT NOTES. Those bodies are
    # published and immutable, and the read-only audit re-derives the notes and
    # compares them byte for byte: a format change that reached backwards would
    # make the audit fail against releases nobody can edit. The boundary is the
    # same shape as the legacy tag and evidence boundaries above it.
    if version <= Version(1, 0, 0):
        return (
            f"## obsync {tag}\n\n"
            "Immutable artifacts (deploy by digest, never by tag):\n\n"
            f"{evidence}"
            "\nSee CHANGELOG.md for human-readable changes.\n"
        )
    if changelog is None:
        raise ContractError(f"release notes for {version} require the source commit's changelog")
    return (
        f"## obsync {tag}\n\n"
        "### What changed\n\n"
        f"{changelog_entry(changelog, version)}\n\n"
        "### Install or update\n\n"
        "In Obsidian: Settings -> Community plugins -> Browse -> Self Hosted Private Sync,\n"
        "or Check for updates if it is already installed. Obsidian takes the plugin\n"
        "files from this Release.\n\n"
        "The server is a separate upgrade and nothing forces it: deploy the image below\n"
        "BY DIGEST, keeping both volumes, and the journal replays into the new binary.\n\n"
        "<details>\n<summary>Supply-chain evidence</summary>\n\n"
        f"{evidence}"
        "\n</details>\n"
    )


def _validate_release_actor(value: object, field: str) -> None:
    actor = _object(value, field)
    actor_id = actor.get("id")
    if (
        actor.get("login") != GITHUB_ACTIONS_BOT_LOGIN
        or isinstance(actor_id, bool)
        or actor_id != GITHUB_ACTIONS_BOT_ID
    ):
        raise ContractError(f"{field} is not the workflow bot")


def _validate_release_assets(
    assets: object, *, tag: str, manifest: bytes, plugin_digest: str
) -> None:
    records = _array(assets, "GitHub Release assets")
    version = release_version(tag)
    expected = {
        release_manifest_asset_name(tag): {
            "content_type": "application/json",
            "state": "uploaded",
            "size": len(manifest),
            "digest": "sha256:" + hashlib.sha256(manifest).hexdigest(),
        },
        plugin_bundle_asset_name(tag): {
            "content_type": "application/zip",
            "state": "uploaded",
            "digest": _require_digest(plugin_digest, "plugin bundle digest"),
        },
    }
    if not version.legacy:
        evidence = _object(json.loads(manifest), "release evidence")
        if evidence.get("schema") != COMMUNITY_MANIFEST_SCHEMA:
            raise ContractError("native plugin release requires the v2 evidence schema")
        artifacts = _object(evidence.get("artifacts"), "release artifacts")
        files = _object(artifacts.get("plugin_files"), "native plugin assets")
        if set(files) != set(PLUGIN_FILES):
            raise ContractError("release evidence requires exactly the three native plugin files")
        for name, content_type in PLUGIN_FILES.items():
            record = _object(files[name], "native plugin asset")
            size = record.get("size")
            if (isinstance(size, bool) or not isinstance(size, int) or
                    not 0 < size <= PLUGIN_BUNDLE_MAX_BYTES or
                    record.get("content_type") != content_type):
                raise ContractError("native plugin asset size or content type is invalid")
            expected[name] = {
                "digest": _require_digest(record.get("digest"), "native plugin asset digest"),
                "size": size, "content_type": content_type, "state": "uploaded",
            }
    if version.server_archives:
        # Non-legacy by construction, so `artifacts` is the evidence read above.
        archives = _object(artifacts.get("server_archives"), "server archive assets")
        if set(archives) != set(RELEASE_MANIFEST_PLATFORMS):
            raise ContractError("release evidence requires one server archive per production platform")
        for platform in RELEASE_MANIFEST_PLATFORMS:
            record = _object(archives[platform], "server archive asset")
            name, size = server_archive_asset_name(tag, platform), record.get("size")
            if (record.get("name") != name or isinstance(size, bool) or not isinstance(size, int)
                    or not 0 < size <= SERVER_ARCHIVE_MAX_BYTES):
                raise ContractError("server archive asset name or size is invalid")
            expected[name] = {
                "digest": _require_digest(record.get("digest"), "server archive asset digest"),
                "size": size, "content_type": "application/gzip", "state": "uploaded",
            }
    if version.cli_archives:
        archives = _object(artifacts.get("cli_archives"), "CLI archives")
        if set(archives) != set(CLI_PLATFORMS):
            raise ContractError("release evidence requires every native CLI platform")
        for platform in CLI_PLATFORMS:
            record = _object(archives[platform], "CLI archive asset")
            name, size = f"obsync-cli-{version}-{platform}.zip", record.get("size")
            digest = record.get("manifest_sha256")
            if (set(record) != {"name", "digest", "size", "content_type", "runtime", "manifest_sha256"} or
                    record.get("name") != name or record.get("content_type") != "application/zip" or
                    record.get("runtime") != CLI_RUNTIME or isinstance(size, bool) or
                    not isinstance(size, int) or not 0 < size <= CLI_MAX_BYTES or
                    not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or digest == "0" * 64):
                raise ContractError("CLI asset declaration is invalid")
            expected[name] = {"digest": require_publishable_digest(record.get("digest"), "CLI asset digest"),
                              "size": size, "content_type": "application/zip", "state": "uploaded"}
    elif not version.legacy and "cli_archives" in artifacts:
        raise ContractError("release predates the CLI bundle")
    if len(records) != len(expected):
        raise ContractError("GitHub Release must carry the exact versioned asset inventory")
    seen: set[str] = set()
    for raw in records:
        asset = _object(raw, "GitHub Release asset")
        _validate_release_actor(asset.get("uploader"), "GitHub Release asset uploader")
        name = asset.get("name")
        if not isinstance(name, str) or name not in expected or name in seen:
            raise ContractError("GitHub Release asset name is missing, foreign, or duplicated")
        seen.add(name)
        for field, value in expected[name].items():
            if asset.get(field) != value:
                raise ContractError(f"GitHub Release asset {name} {field} is not exact")


def validate_release_record(
    release_record: Mapping[str, object],
    *,
    tag: str,
    title: str,
    body: str,
    manifest: bytes,
    plugin_digest: str,
    state: str = "exact",
) -> None:
    _validate_release_actor(release_record.get("author"), "GitHub Release author")
    if release_record.get("tag_name") != tag or release_record.get("name") != title:
        raise ContractError("GitHub Release tag or title is not exact")
    actual_body = release_record.get("body")
    if not isinstance(actual_body, str) or actual_body.rstrip("\r\n") != body.rstrip("\r\n"):
        raise ContractError("GitHub Release notes are not exact")
    if release_record.get("prerelease") is not False:
        raise ContractError("GitHub Release must be non-prerelease")
    if state in {"prepared", "staged"}:
        if release_record.get("draft") is not True or release_record.get("immutable") is not False:
            raise ContractError("prepared/staged GitHub Release must be mutable draft state")
    elif state == "exact":
        if release_record.get("draft") is not False or release_record.get("immutable") is not True:
            raise ContractError("published GitHub Release must report immutable state")
    else:
        raise ContractError("unknown GitHub Release validation state")
    if state == "prepared":
        if release_record.get("assets") != []:
            raise ContractError("prepared GitHub Release asset inventory must be exactly empty")
        return
    _validate_release_assets(
        release_record.get("assets"), tag=tag, manifest=manifest, plugin_digest=plugin_digest
    )


def classify_release_state(
    http_status: int,
    release_record: Mapping[str, object] | None,
    *,
    tag: str,
    title: str,
    body: str,
    manifest: bytes,
    plugin_digest: str,
) -> str:
    if http_status == 404:
        if release_record is not None:
            raise ContractError("absent GitHub Release state cannot carry a record")
        return "absent"
    if http_status != 200:
        raise ContractError(f"GitHub Release probe returned unexpected HTTP {http_status}")
    if release_record is None:
        raise ContractError("present GitHub Release state requires its REST record")
    if release_record.get("draft") is True and release_record.get("immutable") is False:
        state = "prepared" if release_record.get("assets") == [] else "staged"
    elif release_record.get("draft") is False and release_record.get("immutable") is True:
        state = "exact"
    else:
        raise ContractError("present GitHub Release is neither exact staged nor immutable state")
    validate_release_record(
        release_record,
        tag=tag,
        title=title,
        body=body,
        manifest=manifest,
        plugin_digest=plugin_digest,
        state=state,
    )
    return state


def require_publication_state(actual: str, required: str) -> str:
    if required not in {"absent", "prepared", "staged", "exact"} or actual != required:
        raise ContractError(f"publication state {actual!r} does not equal required {required!r}")
    return actual


def classify_artifact(
    *, present: bool, source_match: bool, signature_match: bool
) -> str:
    """absent, complete, or burned. A burned alias never re-publishes silently."""
    if not present:
        if source_match or signature_match:
            raise ContractError("absent artifact cannot carry positive evidence")
        return "absent"
    return "complete" if source_match and signature_match else "burned"


def classify_registry_response(http_status: int) -> str:
    if http_status == 200:
        return "present"
    if http_status == 404:
        return "absent"
    raise ContractError(f"registry manifest probe returned unexpected HTTP {http_status}")


# --------------------------------------------------------------------------
# Governance receipt (docs/release.md, "Governance receipt")
# --------------------------------------------------------------------------

SETTINGS_RECEIPT_FIELDS = (
    "allow_deletions",
    "allow_force_pushes",
    "branch",
    "default_workflow_permissions",
    "immutable_releases",
    "merge_methods",
    "repository",
    "require_linear_history",
    "require_pull_request",
    "require_signed_commits",
    "required_status_checks",
    "restrict_creations",
    "secret_scanning",
    "secret_scanning_push_protection",
    "strict_status_checks",
)


def _status_check_set(value: object) -> set[tuple[str, int]]:
    checks: set[tuple[str, int]] = set()
    for raw in _array(value, "required status checks"):
        check = _object(raw, "required status check")
        context = check.get("context")
        integration = check.get("integration_id")
        if not isinstance(context, str) or isinstance(integration, bool) or not isinstance(integration, int):
            raise ContractError("required status check is not a bound context/integration pair")
        checks.add((context, integration))
    return checks


def validate_settings_receipt(receipt: Mapping[str, object], repository: str) -> None:
    """The closed, value-only release-readiness receipt the owner activates."""
    if set(receipt) != set(SETTINGS_RECEIPT_FIELDS):
        raise ContractError("settings receipt fields are missing or foreign")
    if receipt.get("repository") != repository or receipt.get("branch") != "main":
        raise ContractError("settings receipt repository or branch is not exact")
    methods = {str(method) for method in _array(receipt.get("merge_methods"), "merge methods")}
    if methods != {"rebase", "squash"}:
        raise ContractError("only squash and rebase merge methods may be enabled")
    expected_checks = {
        (context, GITHUB_ACTIONS_INTEGRATION_ID) for context in REQUIRED_STATUS_CHECKS
    }
    if _status_check_set(receipt.get("required_status_checks")) != expected_checks:
        raise ContractError("required GitHub Actions checks are missing, foreign, or unbound")
    if receipt.get("default_workflow_permissions") != "read":
        raise ContractError("default workflow token permissions must be read-only")
    for field, expected in (
        ("immutable_releases", True),
        ("strict_status_checks", True),
        ("require_pull_request", True),
        ("require_linear_history", True),
        ("require_signed_commits", True),
        ("restrict_creations", True),
        ("secret_scanning", True),
        ("secret_scanning_push_protection", True),
        ("allow_force_pushes", False),
        ("allow_deletions", False),
    ):
        if receipt.get(field) is not expected:
            raise ContractError(f"settings receipt {field} must be {expected}")


def _github_api_get(endpoint: str, *, paginate: bool = False) -> object:
    command = [
        "gh", "api", "--method", "GET",
        "--header", "Accept: application/vnd.github+json",
        "--header", f"X-GitHub-Api-Version: {GITHUB_API_VERSION}",
    ]
    if paginate:
        command.extend(("--paginate", "--slurp"))
    command.append(endpoint)
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    if completed.returncode != 0:
        raise ContractError("read-only GitHub settings query failed")
    try:
        value = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ContractError("read-only GitHub settings query returned malformed JSON") from exc
    if not paginate:
        return value
    flattened: list[object] = []
    for page in _array(value, "paginated GitHub settings response"):
        flattened.extend(_array(page, "paginated GitHub settings page"))
    return flattened


def _rule(rules: list[object], rule_type: str) -> Mapping[str, object] | None:
    for raw in rules:
        rule = _object(raw, "ruleset rule")
        if rule.get("type") == rule_type:
            return rule
    return None


def _rule_parameters(rules: list[object], rule_type: str) -> Mapping[str, object]:
    rule = _rule(rules, rule_type)
    if rule is None:
        return {}
    return _object(rule.get("parameters", {}), f"{rule_type} parameters")


# Rulesets LAYER: GitHub enforces every applicable ruleset's rules at once, and
# a bypass actor escapes only the ruleset that lists it. So main's protection
# is observed as the union of the CORE rulesets -- active, targeting branches,
# naming main exactly, excluding nothing that could be main, and bypassable by
# nobody. Anything else (an owner-only `update` restriction with its bypass,
# the release-tag ruleset, a ruleset reaching main only through a glob) can add
# rules GitHub enforces but never stands in for one the receipt claims.
MAIN_REF = "refs/heads/main"
MAIN_TARGETS = frozenset({MAIN_REF, "~DEFAULT_BRANCH", "~ALL"})
# The rules whose PARAMETERS the receipt reads. Two core rulesets setting one
# leave its effective parameters to GitHub's merge, which is not a receipt.
PARAMETERIZED_CORE_RULES = ("pull_request", "required_status_checks")


def _names_main(ruleset: Mapping[str, object]) -> bool:
    """Whether a branch ruleset's conditions name main exactly, never by a glob.

    An exclusion is judged the other way: any `~` token, any spelling of main,
    and any glob could be main, so it disqualifies the ruleset as core.
    """
    conditions = _object(ruleset.get("conditions"), "ruleset conditions")
    ref_name = _object(conditions.get("ref_name"), "ruleset ref_name condition")
    if set(conditions) != {"ref_name"} or set(ref_name) != {"include", "exclude"}:
        raise ContractError("ruleset conditions are not one ref_name include/exclude pair")
    include = _array(ref_name["include"], "ruleset ref_name include")
    exclude = _array(ref_name["exclude"], "ruleset ref_name exclude")
    if not all(isinstance(pattern, str) for pattern in include + exclude):
        raise ContractError("ruleset ref_name patterns must be strings")
    return bool(MAIN_TARGETS.intersection(include)) and not any(
        pattern.startswith("~")
        or pattern.casefold() == MAIN_REF
        or any(character in pattern for character in "*?[{\\")
        for pattern in exclude
    )


def _bypassed_by_nobody(ruleset: Mapping[str, object]) -> bool:
    # A missing actor list is what a caller without admin read sees: an
    # incomplete inventory, refused rather than read as "nobody".
    actors = _array(ruleset.get("bypass_actors"), "ruleset bypass actors")
    return not actors and ruleset.get("current_user_can_bypass") == "never"


def observe_live_settings(
    repository: str, get: Callable[..., object] = _github_api_get
) -> dict[str, object]:
    """Query only GET endpoints; emit the receipt `settings-receipt` validates."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ContractError("repository must be an exact owner/name pair")
    repository_record = _object(get(f"repos/{repository}"), "repository settings")
    if repository_record.get("default_branch") != "main":
        raise ContractError("the default branch is not main")
    immutable = _object(get(f"repos/{repository}/immutable-releases"), "immutable-release settings")
    workflow_permissions = _object(
        get(f"repos/{repository}/actions/permissions/workflow"),
        "default workflow permission settings",
    )
    summaries = [
        _object(summary, "ruleset summary")
        for summary in _array(get(f"repos/{repository}/rulesets", paginate=True), "rulesets")
    ]
    ids = [summary.get("id") for summary in summaries]
    if not all(
        isinstance(ruleset_id, int) and not isinstance(ruleset_id, bool) for ruleset_id in ids
    ) or len(set(ids)) != len(ids):
        raise ContractError("the ruleset inventory is incomplete: ids are missing or repeated")
    core = []
    for summary in summaries:
        if summary.get("target") != "branch" or summary.get("enforcement") != "active":
            continue
        ruleset = _object(get(f"repos/{repository}/rulesets/{summary['id']}"), "branch ruleset")
        if any(ruleset.get(field) != summary[field] for field in ("id", "target", "enforcement")):
            raise ContractError("a branch ruleset changed between the listing and its read")
        if _names_main(ruleset) and _bypassed_by_nobody(ruleset):
            core.append(ruleset)
    if not core:
        raise ContractError(
            "no active branch ruleset names main exactly, excludes nothing that could be "
            "main, and has no bypass actor"
        )
    rules = [rule for ruleset in core for rule in _array(ruleset.get("rules"), "ruleset rules")]
    types = [_object(rule, "ruleset rule").get("type") for rule in rules]
    for rule_type in PARAMETERIZED_CORE_RULES:
        if types.count(rule_type) > 1:
            raise ContractError(f"main's {rule_type} rule is set more than once: ambiguous")
    security = _object(
        repository_record.get("security_and_analysis", {}), "security and analysis settings"
    )

    def _security(feature: str) -> bool:
        return _object(security.get(feature, {}), feature).get("status") == "enabled"

    allowed = _rule_parameters(rules, "pull_request").get("allowed_merge_methods")
    return {
        "repository": repository,
        "branch": "main",
        "immutable_releases": immutable.get("enabled"),
        "default_workflow_permissions": workflow_permissions.get("default_workflow_permissions"),
        "merge_methods": sorted(str(method) for method in _array(allowed or [], "merge methods")),
        "required_status_checks": [
            {
                "context": _object(check, "status check").get("context"),
                "integration_id": _object(check, "status check").get("integration_id"),
            }
            for check in _array(
                _rule_parameters(rules, "required_status_checks").get("required_status_checks", []),
                "required status checks",
            )
        ],
        "strict_status_checks": _rule_parameters(rules, "required_status_checks").get(
            "strict_required_status_checks_policy"
        ),
        "require_pull_request": "pull_request" in types,
        "require_linear_history": "required_linear_history" in types,
        "require_signed_commits": "required_signatures" in types,
        "restrict_creations": "creation" in types,
        "allow_deletions": "deletion" not in types,
        "allow_force_pushes": "non_fast_forward" not in types,
        "secret_scanning": _security("secret_scanning"),
        "secret_scanning_push_protection": _security("secret_scanning_push_protection"),
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _read_object(path: Path) -> Mapping[str, object]:
    return _object(json.loads(path.read_text(encoding="utf-8")), str(path))


def _emit(intent: ReleaseIntent) -> None:
    print(
        json.dumps(
            {
                "source_sha": intent.source_sha,
                "version": str(intent.version),
                "tag": intent.tag,
            },
            sort_keys=True,
        )
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands = parser.add_subparsers(dest="command", required=True)

    transition = commands.add_parser("transition")
    transition.add_argument("--repository", type=Path, required=True)
    transition.add_argument("--base", required=True)
    transition.add_argument("--head", required=True)
    transition.add_argument("--first-parent", action="store_true")

    window = commands.add_parser("release-window")
    window.add_argument("--repository", type=Path, required=True)
    window.add_argument("--head", required=True)

    documentation = commands.add_parser("docs-only")
    documentation.add_argument("--repository", type=Path, required=True)
    documentation.add_argument("--base", required=True)
    documentation.add_argument("--head", required=True)

    owed = commands.add_parser("owed")
    owed.add_argument("--repository", type=Path, required=True)
    owed.add_argument("--head", required=True)
    owed.add_argument("--releases-json", type=Path, required=True,
                      help="`gh api --paginate --slurp repos/OWNER/REPO/releases` output")

    event = commands.add_parser("workflow-run")
    event.add_argument("--event", type=Path, required=True)
    event.add_argument("--repository", required=True)

    main_run = commands.add_parser("main-run-record")
    main_run.add_argument("--run-json", type=Path, required=True)
    main_run.add_argument("--run-id", type=int, required=True)
    main_run.add_argument("--repository", required=True)
    main_run.add_argument("--source-sha", required=True)

    main_jobs = commands.add_parser("main-jobs-record")
    main_jobs.add_argument("--jobs-json", type=Path, required=True)
    main_jobs.add_argument("--run-id", type=int, required=True)
    main_jobs.add_argument("--source-sha", required=True)

    codeql_run = commands.add_parser("codeql-run-record")
    codeql_run.add_argument("--runs-json", type=Path, required=True)
    codeql_run.add_argument("--repository", required=True)
    codeql_run.add_argument("--source-sha", required=True)

    codeql_jobs = commands.add_parser("codeql-jobs-record")
    codeql_jobs.add_argument("--jobs-json", type=Path, required=True)
    codeql_jobs.add_argument("--run-id", type=int, required=True)
    codeql_jobs.add_argument("--source-sha", required=True)

    cli_run = commands.add_parser("cli-run-record")
    cli_run.add_argument("--runs-json", type=Path, required=True)
    cli_run.add_argument("--repository", required=True)
    cli_run.add_argument("--source-sha", required=True)

    cli_jobs = commands.add_parser("cli-jobs-record")
    cli_jobs.add_argument("--jobs-json", type=Path, required=True)
    cli_jobs.add_argument("--run-id", type=int, required=True)
    cli_jobs.add_argument("--source-sha", required=True)

    publisher = commands.add_parser("publisher")
    publisher.add_argument("--root", type=Path, required=True)
    publisher.add_argument("--source-sha", required=True)
    publisher.add_argument("--checkout-sha", required=True)
    publisher.add_argument("--workflow-sha", required=True)
    publisher.add_argument("--ref", required=True)
    publisher.add_argument("--event-name", required=True)
    publisher.add_argument("--repository", required=True)
    publisher.add_argument("--workflow-ref", required=True)
    publisher.add_argument("--image", required=True)
    publisher.add_argument("--chart", required=True)

    settings_receipt = commands.add_parser("settings-receipt")
    settings_receipt.add_argument("--receipt", type=Path, required=True)
    settings_receipt.add_argument("--repository", required=True)

    settings_preflight = commands.add_parser("settings-preflight")
    settings_preflight.add_argument("--repository", required=True)

    tag_record = commands.add_parser("tag-record")
    tag_state = commands.add_parser("tag-state")
    tag_state.add_argument("--http-status", type=int, required=True)
    tag_state.add_argument("--require", choices=("absent", "exact"))
    tag_state.add_argument("--ref-json", type=Path)
    tag_state.add_argument("--tag-json", type=Path)
    tag_record.add_argument("--ref-json", type=Path, required=True)
    tag_record.add_argument("--tag-json", type=Path, required=True)
    for command in (tag_record, tag_state):
        command.add_argument("--tag", required=True)
        command.add_argument("--source-sha", required=True)
        command.add_argument("--message", required=True)
        command.add_argument("--tagger-name", required=True)
        command.add_argument("--tagger-email", required=True)
        command.add_argument("--tagger-date", required=True)

    release_record = commands.add_parser("release-record")
    release_record.add_argument("--release-json", type=Path, required=True)
    release_state = commands.add_parser("release-state")
    release_state.add_argument("--http-status", type=int, required=True)
    release_state.add_argument("--require", choices=("absent", "prepared", "staged", "exact"))
    release_state.add_argument("--release-json", type=Path)
    for command in (release_record, release_state):
        command.add_argument("--tag", required=True)
        command.add_argument("--title", required=True)
        command.add_argument("--body", type=Path, required=True)
        command.add_argument("--manifest", type=Path, required=True)
        command.add_argument("--plugin-digest", required=True)

    manifest = commands.add_parser("release-manifest")
    manifest.add_argument("--output", type=Path, required=True)
    manifest_record = commands.add_parser("manifest-record")
    manifest_record.add_argument("--manifest", type=Path, required=True)
    notes = commands.add_parser("release-notes")
    notes.add_argument("--manifest", type=Path, required=True)
    notes.add_argument("--output", type=Path, required=True)
    # The changelog the notes lead with, as the SOURCE COMMIT wrote it. The
    # publisher passes its own checkout; the audit passes `git show
    # <source_sha>:CHANGELOG.md`, because its checkout is `main` and a later
    # commit may have edited the entry under an immutable release.
    notes.add_argument("--changelog", type=Path)
    for command in (manifest, manifest_record, notes):
        command.add_argument("--repository", required=True)
        command.add_argument("--source-sha", required=True)
        command.add_argument("--main-run-id", type=int, required=True)
        command.add_argument("--version", required=True)
        command.add_argument("--image", required=True)
        command.add_argument("--image-digest", required=True)
        command.add_argument("--chart", required=True)
        command.add_argument("--chart-digest", required=True)
        command.add_argument("--plugin-digest", required=True)
        command.add_argument("--plugin-bundle", type=Path)
        command.add_argument("--cli-archives", type=Path)
        # PLATFORM=PATH, once per production platform, from 1.1.4 on.
        command.add_argument("--server-archive", action="append", default=[])

    server_archive = commands.add_parser("server-archive")
    server_archive.add_argument("--source", type=Path, required=True)
    server_archive.add_argument("--tag", required=True)
    server_archive.add_argument("--platform", required=True)
    server_archive.add_argument("--output", type=Path, required=True)

    artifact = commands.add_parser("artifact-state")
    artifact.add_argument("--present", choices=("true", "false"), required=True)
    artifact.add_argument("--source-match", choices=("true", "false"), required=True)
    artifact.add_argument("--signature-match", choices=("true", "false"), required=True)

    registry = commands.add_parser("registry-state")
    registry.add_argument("--http-status", type=int, required=True)

    embed = commands.add_parser("chart-digest-embed")
    assert_digest = commands.add_parser("chart-digest-assert")
    for command in (embed, assert_digest):
        command.add_argument("--values", type=Path, required=True)
        command.add_argument("--digest", required=True)
    return parser


def _manifest_arguments(args: argparse.Namespace) -> dict:
    cli_archives = None
    if getattr(args, "cli_archives", None):
        names = {f"obsync-cli-{args.version}-{p}.zip": p for p in CLI_PLATFORMS}
        if {p.name for p in args.cli_archives.iterdir()} != set(names):
            raise ContractError("CLI archive directory requires its exact platform inventory")
        cli_archives = {}
        for name, platform in names.items():
            path = args.cli_archives / name
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ContractError("CLI archive input must be a single-link regular file")
            with path.open("rb") as stream:
                cli_archives[platform] = stream.read(CLI_MAX_BYTES + 1)
    plugin_bundle = None
    if args.plugin_bundle:
        with args.plugin_bundle.open("rb") as stream:
            # Read one extra byte so an oversized file cannot be accepted as
            # a valid prefix, without allocating the rest of the input first.
            plugin_bundle = stream.read(PLUGIN_BUNDLE_MAX_BYTES + 1)
    server_archives = None
    for entry in getattr(args, "server_archive", []):
        platform, _, path = entry.partition("=")
        server_archives = server_archives or {}
        if not path or platform in server_archives:
            raise ContractError("--server-archive takes PLATFORM=PATH once per platform")
        with Path(path).open("rb") as stream:
            server_archives[platform] = stream.read(SERVER_ARCHIVE_MAX_BYTES + 1)
    return {
        "repository": args.repository,
        "source_sha": args.source_sha,
        "main_run_id": args.main_run_id,
        "version": args.version,
        "image": args.image,
        "image_digest": args.image_digest,
        "chart": args.chart,
        "chart_digest": args.chart_digest,
        "plugin_digest": args.plugin_digest,
        "plugin_bundle": plugin_bundle,
        "server_archives": server_archives,
        "cli_archives": cli_archives,
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "transition":
            print(
                json.dumps(
                    classify_transition(
                        args.repository, args.base, args.head, first_parent=args.first_parent
                    ),
                    sort_keys=True,
                )
            )
        elif args.command == "release-window":
            window = discover_transition_window(args.repository, args.head)
            print(
                json.dumps(
                    {
                        "base_sha": window.base_sha,
                        "source_sha": window.intent.source_sha,
                        "version": str(window.intent.version),
                        "tag": window.intent.tag,
                    },
                    sort_keys=True,
                )
            )
        elif args.command == "docs-only":
            print(str(docs_only(args.repository, args.base, args.head)).lower())
        elif args.command == "owed":
            pages = json.loads(args.releases_json.read_text(encoding="utf-8"))
            releases = [entry for page in _array(pages, "Release pages") for entry in _array(page, "Release page")]
            ledger = release_ledger(args.repository, args.head, releases)
            for entry in ledger:
                print(f"{entry['state']:<9} {entry['tag']:<8} {entry['commit']}")
            owed = owed_versions(ledger)
            if owed:
                print(f"DENY: owed versions with no tag: {', '.join(owed)}", file=sys.stderr)
                return 1
        elif args.command == "workflow-run":
            print(
                plan_workflow_run(
                    json.loads(args.event.read_text(encoding="utf-8")), args.repository
                )
            )
        elif args.command == "main-run-record":
            print(
                validate_main_run_record(
                    _read_object(args.run_json),
                    expected_repository=args.repository,
                    expected_run_id=args.run_id,
                    expected_source_sha=args.source_sha,
                )
            )
        elif args.command == "main-jobs-record":
            print(
                validate_main_jobs_record(
                    _read_object(args.jobs_json),
                    expected_run_id=args.run_id,
                    expected_source_sha=args.source_sha,
                )
            )
        elif args.command == "codeql-run-record":
            run_id = classify_codeql_run_record(
                _read_object(args.runs_json),
                expected_repository=args.repository,
                expected_source_sha=args.source_sha,
            )
            print("pending" if run_id is None else run_id)
        elif args.command == "codeql-jobs-record":
            print(
                validate_codeql_jobs_record(
                    _read_object(args.jobs_json),
                    expected_run_id=args.run_id,
                    expected_source_sha=args.source_sha,
                )
            )
        elif args.command == "cli-run-record":
            run_id = classify_cli_run_record(_read_object(args.runs_json),
                expected_repository=args.repository, expected_source_sha=args.source_sha)
            print("pending" if run_id is None else run_id)
        elif args.command == "cli-jobs-record":
            print(validate_cli_jobs_record(_read_object(args.jobs_json),
                expected_run_id=args.run_id, expected_source_sha=args.source_sha))
        elif args.command == "publisher":
            _emit(
                validate_publisher(
                    args.root,
                    args.source_sha,
                    args.checkout_sha,
                    args.workflow_sha,
                    args.ref,
                    args.event_name,
                    args.repository,
                    args.workflow_ref,
                    args.image,
                    args.chart,
                )
            )
        elif args.command == "settings-receipt":
            validate_settings_receipt(_read_object(args.receipt), args.repository)
            print("exact")
        elif args.command == "settings-preflight":
            print(json.dumps(observe_live_settings(args.repository), indent=2, sort_keys=True))
        elif args.command in {"tag-record", "tag-state"}:
            expected = {
                "tag": args.tag,
                "source_sha": args.source_sha,
                "message": args.message,
                "tagger_name": args.tagger_name,
                "tagger_email": args.tagger_email,
                "tagger_date": args.tagger_date,
            }
            if args.command == "tag-record":
                validate_tag_record(
                    _read_object(args.ref_json), _read_object(args.tag_json), **expected
                )
                print("exact")
            else:
                state = classify_tag_state(
                    args.http_status,
                    _read_object(args.ref_json) if args.ref_json else None,
                    _read_object(args.tag_json) if args.tag_json else None,
                    **expected,
                )
                print(require_publication_state(state, args.require) if args.require else state)
        elif args.command in {"release-record", "release-state"}:
            expected = {
                "tag": args.tag,
                "title": args.title,
                "body": args.body.read_text(encoding="utf-8"),
                "manifest": args.manifest.read_bytes(),
                "plugin_digest": args.plugin_digest,
            }
            if args.command == "release-record":
                validate_release_record(_read_object(args.release_json), **expected)
                print("exact")
            else:
                state = classify_release_state(
                    args.http_status,
                    _read_object(args.release_json) if args.release_json else None,
                    **expected,
                )
                print(require_publication_state(state, args.require) if args.require else state)
        elif args.command in {"release-manifest", "manifest-record", "release-notes"}:
            expected_manifest = build_release_manifest(**_manifest_arguments(args))
            if args.command == "release-manifest":
                args.output.write_bytes(_canonical_json(expected_manifest))
            else:
                validate_release_manifest_record(
                    _read_object(args.manifest), **_manifest_arguments(args)
                )
                if args.command == "release-notes":
                    changelog = (
                        args.changelog.read_text(encoding="utf-8") if args.changelog else None
                    )
                    args.output.write_text(
                        build_release_notes(expected_manifest, changelog), encoding="utf-8"
                    )
                else:
                    print("exact")
        elif args.command == "server-archive":
            args.output.write_bytes(build_server_archive(args.source, args.tag, args.platform))
            print("sha256:" + hashlib.sha256(args.output.read_bytes()).hexdigest())
        elif args.command == "artifact-state":
            state = classify_artifact(
                present=args.present == "true",
                source_match=args.source_match == "true",
                signature_match=args.signature_match == "true",
            )
            print(state)
            if state == "burned":
                return 1
        elif args.command == "registry-state":
            print(classify_registry_response(args.http_status))
        elif args.command == "chart-digest-embed":
            args.values.write_text(
                embed_chart_image_digest(args.values.read_text(encoding="utf-8"), args.digest),
                encoding="utf-8",
            )
            print("embedded")
        elif args.command == "chart-digest-assert":
            assert_chart_image_digest(args.values.read_text(encoding="utf-8"), args.digest)
            print("exact")
        else:  # pragma: no cover - argparse owns this path
            raise ContractError("unknown command")
    except (ContractError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"DENY: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
