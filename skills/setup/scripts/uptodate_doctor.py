#!/usr/bin/env python3
"""Read-only up-to-date doctor: does a branch require pull requests to be up to date before merging?

Run only on the user's explicit request (docs/specs/review-merge-throughput.md part G). It reads, with the user's own
`gh api` login and GET requests only, the effective active rules for the branch (inherited rules included) and the
classic branch protection's required status checks. It also counts open PRs on that base.

Usage: uptodate_doctor.py <owner/name> --branch <branch>
Prints one verdict line, `strict: on`, `strict: off` or `strict: unknown`, then one line per source; exits 0, or 2 on
bad arguments.
"""

import argparse
import json
import re
import subprocess
import sys
from typing import NamedTuple
from urllib.parse import quote

sys.dont_write_bytecode = True

TIMEOUT = 30
PAGE = 100
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
# GitHub's 404 messages that mean "no classic protection", as opposed to a 404 that hides a missing permission.
CLASSIC_NONE = ("Branch not protected", "Required status checks not enabled")


def run_gh(*args):
    """(returncode, stdout, stderr) of one `gh api` GET; never a write method or a field."""
    try:
        done = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, "", type(error).__name__
    return done.returncode, done.stdout, done.stderr


def valid_target(repo, branch):
    # Both arguments select API resources. Refuse path traversal, gh placeholders and invalid Git refs.
    return (REPO.fullmatch(repo) and not any(part in {".", ".."} for part in repo.split("/"))
            and branch and not branch.startswith(("-", "/")) and not branch.endswith((".", "/"))
            and not any(part.startswith(".") or part.endswith(".lock") or not part for part in branch.split("/"))
            and branch != "@" and ".." not in branch and "@{" not in branch
            and not any(ord(c) < 33 or ord(c) == 127 or c in "~^:?*[\\" for c in branch))


class Source(NamedTuple):
    state: str
    detail: str
    data: object = None
    complete: bool = True


class Policy(NamedTuple):
    rulesets: Source
    classic: Source

    @property
    def classification(self):
        if any(source.state == "on" for source in self):
            return "strict"
        if all(source.complete for source in self):
            return "disabled"
        return "partial" if any(source.complete for source in self) else "unknown"


def unknown(reason):
    return Source("unknown", reason, complete=False)


def failure(err):
    status = re.search(r"HTTP (\d{3})", err)
    return "HTTP " + status[1] if status else "request failed"


def parsed(out):
    try:
        return json.loads(out)
    except ValueError:
        return None


def ruleset_source(repo, branch, call):
    """Effective active rules include inherited sources. Keep their settings for a later scoped comparison."""
    endpoint = f"repos/{repo}/rules/branches/{quote(branch, safe='')}?per_page={PAGE}"
    code, out, err = call(endpoint, "--paginate", "--slurp")
    if code != 0:
        return unknown(f"rules not readable: {failure(err)}")
    pages = parsed(out)
    if not isinstance(pages, list) or not pages or not all(isinstance(page, list) for page in pages):
        return unknown("unreadable rules page")
    rules = [rule for page in pages for rule in page]
    strict = []
    missing = False
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("type"), str) or not rule["type"]:
            missing = True
            continue
        if rule["type"] != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if not isinstance(parameters, dict) or not isinstance(
                parameters.get("strict_required_status_checks_policy"), bool):
            missing = True
        elif parameters["strict_required_status_checks_policy"]:
            strict.append(f"ruleset {rule.get('ruleset_id', '(ID unknown)')} from "
                          f"{rule.get('ruleset_source_type', '(type unknown)')} "
                          f"{rule.get('ruleset_source', '(source unknown)')}")
            missing |= not all(rule.get(key) for key in ("ruleset_id", "ruleset_source_type", "ruleset_source"))
    if strict:
        detail = ", ".join(strict)
        if missing:
            detail += " (incomplete rule evidence)"
        return Source("on", detail, rules, not missing)
    if missing:
        return unknown("an active rule or its strict setting is unreadable")
    return Source("off", f"{len(rules)} active rule(s), none requires an up-to-date branch", rules)


def classic_source(repo, branch, call):
    """Account for explicit absence separately from permission-masked 404 responses."""
    code, out, err = call(f"repos/{repo}/branches/{quote(branch, safe='')}/protection/required_status_checks")
    body = parsed(out)
    if code != 0:
        detail = body.get("message") if isinstance(body, dict) else None
        if failure(err) == "HTTP 404" and detail in CLASSIC_NONE:
            return Source("off", detail)
        return unknown(f"branch protection not readable: {failure(err)}")
    if not isinstance(body, dict) or not isinstance(body.get("strict"), bool):
        return unknown("branch protection answer has no strict setting")
    if body["strict"]:
        return Source("on", "classic branch protection", body)
    return Source("off", "classic required checks are not strict", body)


def read_policy(repo, branch, call=run_gh):
    if not valid_target(repo, branch):
        raise ValueError("invalid repository or branch")
    return Policy(ruleset_source(repo, branch, call), classic_source(repo, branch, call))


def open_pull_count(repo, branch, call):
    endpoint = f"repos/{repo}/pulls?state=open&base={quote(branch, safe='')}&per_page={PAGE}"
    numbers = set()
    page = 1
    while True:
        code, out, err = call(f"{endpoint}&page={page}", "--jq", "map({number, state, base: .base.ref})")
        if code:
            return None, failure(err)
        rows = parsed(out)
        if not isinstance(rows, list):
            return None, "unreadable pull request list"
        for pr in rows:
            if (not isinstance(pr, dict) or type(pr.get("number")) is not int or pr["number"] < 1
                    or not isinstance(pr.get("base"), str) or not pr["base"] or pr.get("state") not in ("open", "closed")):
                return None, "unreadable pull request metadata"
            if pr["state"] == "open" and pr["base"] == branch:
                numbers.add(pr["number"])
        if len(rows) < PAGE:
            return len(numbers), ""
        page += 1


def diagnose(repo, branch, call=None):
    """Retain the original CLI verdict. read_policy().classification is the plain observation for other consumers."""
    call = call or run_gh
    policy = read_policy(repo, branch, call)
    verdict = {"strict": "on", "disabled": "off"}.get(policy.classification, "unknown")
    count, reason = open_pull_count(repo, branch, call)
    lines = [f"strict: {verdict} ({repo} {branch})", f"  classification: {policy.classification}"]
    for name, source in zip(("rulesets", "classic"), policy):
        lines.append(f"  {name}: {source.state}: {source.detail}")
    lines.append(f"  open PRs targeting {branch}: " + (str(count) if count is not None else f"unknown ({reason})"))
    lines.append("  limits: only what this gh login can read; rules and PRs may change between reads; "
                 "a BEHIND pull request alone does not prove a strict rule")
    return verdict, lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only: does a branch require up-to-date pull requests?")
    parser.add_argument("repo", help="owner/name")
    parser.add_argument("--branch", required=True, help="the base branch")
    args = parser.parse_args(argv)
    if not valid_target(args.repo, args.branch):
        parser.error("give the repository as owner/name and a branch name")
    print("\n".join(diagnose(args.repo, args.branch)[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
