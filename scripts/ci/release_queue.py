"""Report open release PRs separately from versions already owed by main."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path


def api(path, *options):
    return json.loads(subprocess.check_output(
        ["gh", "api", "--method", "GET", *options, path], text=True,
    ))


def report(repo, base):
    if not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("expected checked-out main commit")
    pages = api(f"repos/{repo}/pulls?state=open&base=main&per_page=100", "--paginate", "--slurp")
    rows = []
    for page in pages:
        for pr in page:
            labels = {label["name"] for label in pr["labels"]}
            if "release" not in labels:
                continue
            number, head = pr["number"], pr["head"]["sha"]
            if type(number) is not int or number < 1 or not re.fullmatch("[0-9a-f]{40}", head):
                raise ValueError("invalid release candidate")
            comparison = api(f"repos/{repo}/compare/{base}...{head}?per_page=1")
            behind = comparison["behind_by"]
            if type(behind) is not int or behind < 0 or type(pr["draft"]) is not bool:
                raise ValueError("missing release comparison or draft status")
            reasons = []
            if behind:
                reasons.append(f"{behind} behind main")
            if pr["draft"]:
                reasons.append("draft")
            if "hold" in labels:
                reasons.append("on hold")
            status = ", ".join(reasons) or "current base, review and checks still required"
            if reasons:
                print(f"::warning::Release PR #{number} is {status}. Check its release plan before merging.")
            rows.append(f"- [#{number}](https://github.com/{repo}/pull/{number}) at `{head[:12]}` — {status}")
    return "\n".join([
        f"## Open release candidates against `{base[:12]}`",
        "",
        *(rows or ["No open release PRs targeting main."]),
        "",
        "Only a merged artifact change can publish. Rebuild stale candidates on current main and obtain a fresh review.",
        "",
    ])


if __name__ == "__main__":
    main = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    summary = report(os.environ["GITHUB_REPOSITORY"], main)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as output:
        output.write(summary)
