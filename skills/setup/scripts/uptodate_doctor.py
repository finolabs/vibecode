#!/usr/bin/env python3
"""Read-only up-to-date doctor: does a branch require pull requests to be up to date before merging?

Run only on the user's explicit request (docs/specs/review-merge-throughput.md part G). It reads, with the user's own
`gh api` login and GET requests only, the effective active rules for the branch (inherited rules included) and the
classic branch protection's required status checks. It writes nothing and changes no setting.

Usage: uptodate_doctor.py <owner/name> --branch <branch>
Prints one verdict line, `strict: on`, `strict: off` or `strict: unknown`, then one line per source; exits 0, or 2 on
bad arguments.
"""

import argparse
import json
import re
import subprocess
import sys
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


def message(stdout, stderr):
    try:
        text = json.loads(stdout).get("message")
    except (ValueError, AttributeError):
        text = None
    return text if isinstance(text, str) else stderr.strip()[:200]


def ruleset_source(repo, branch, call):
    """("on", policy) | ("off", detail) | ("unknown", reason) from the branch's effective active rules."""
    code, out, err = call(f"repos/{repo}/rules/branches/{quote(branch, safe='')}?per_page={PAGE}")
    if code != 0:
        return "unknown", f"rules not readable: {message(out, err)}"
    try:
        rules = json.loads(out)
    except ValueError:
        return "unknown", "rules answer is not JSON"
    if not isinstance(rules, list):
        return "unknown", "rules answer is not a list"
    if len(rules) >= PAGE:
        return "unknown", f"{PAGE} or more rules; only the first page was read"
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if not isinstance(parameters, dict) or not isinstance(
                parameters.get("strict_required_status_checks_policy"), bool):
            return "unknown", "a required status checks rule has no readable strict setting"
        if parameters["strict_required_status_checks_policy"]:
            return "on", (f"ruleset {rule.get('ruleset_id')} from {rule.get('ruleset_source_type')} "
                          f"{rule.get('ruleset_source')}")
    return "off", f"{len(rules)} active rule(s), none requires an up-to-date branch"


def classic_source(repo, branch, call):
    """("on", policy) | ("off", detail) | ("unknown", reason) from classic branch protection."""
    code, out, err = call(f"repos/{repo}/branches/{quote(branch, safe='')}/protection/required_status_checks")
    if code != 0:
        text = message(out, err)
        if "404" in err and text in CLASSIC_NONE:
            return "off", text
        return "unknown", f"branch protection not readable: {text}"
    try:
        strict = json.loads(out).get("strict")
    except (ValueError, AttributeError):
        strict = None
    if not isinstance(strict, bool):
        return "unknown", "branch protection answer has no strict setting"
    return ("on", "classic branch protection") if strict else ("off", "classic required checks are not strict")


def diagnose(repo, branch, call=None):
    """(verdict, lines). Strict is `on` when any source enforces it, `off` only when both sources were read."""
    call = call or run_gh
    sources = [("rulesets", ruleset_source(repo, branch, call)), ("classic", classic_source(repo, branch, call))]
    states = {state for _, (state, _) in sources}
    verdict = "on" if "on" in states else "off" if states == {"off"} else "unknown"
    lines = [f"strict: {verdict} ({repo} {branch})"]
    lines += [f"  {name}: {state}: {detail}" for name, (state, detail) in sources]
    lines.append("  limits: only what this gh login can read; a BEHIND pull request alone does not prove a strict rule")
    return verdict, lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only: does a branch require up-to-date pull requests?")
    parser.add_argument("repo", help="owner/name")
    parser.add_argument("--branch", required=True, help="the base branch")
    args = parser.parse_args(argv)
    if not REPO.fullmatch(args.repo) or not args.branch.strip():
        parser.error("give the repository as owner/name and a branch name")
    print("\n".join(diagnose(args.repo, args.branch)[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
