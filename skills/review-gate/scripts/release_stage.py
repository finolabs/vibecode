#!/usr/bin/env python3
"""Report the current release stage from effective settings, pull requests and test evidence."""
import argparse
import json
from pathlib import Path
import re
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root
import merge_check as gate
import project_store
import test_summary

NEXT = {
    "build": "Finish the draft units and mark them ready.",
    "unit-review": "Get the required reviews on the ready units.",
    "unit-merge": "Merge the reviewed units under the merge rule.",
    "version-test": "Open the draft release pull request and run the full suite at this head.",
    "test-fix": "Fix the failures in unit pull requests and retest the affected modules.",
    "version-security": "Mark the release pull request ready and request security at this head.",
    "security-fix": "Fix the open security findings and review the fixes and finding IDs.",
    "release": "Merge under the release rule and tag the version.",
    "unknown": "Establish the missing release evidence.",
}


def local_refs(root, default):
    """Read local release refs and the last known default head. No fetch is made."""
    code, raw = project_store.git_query(root, "for-each-ref", "--format=%(refname) %(objectname)",
                                        "refs/heads/dev/v*", "refs/remotes/origin/dev/v*",
                                        f"refs/heads/{default}", f"refs/remotes/origin/{default}")
    if code:
        raise gate.Unknown("the local branch refs could not be read")
    heads, tracking = {}, {}
    for line in raw.splitlines():
        ref, oid = line.split(" ")
        refs, prefix = ((heads, "refs/heads/") if ref.startswith("refs/heads/")
                        else (tracking, "refs/remotes/origin/"))
        branch = ref.removeprefix(prefix)
        if gate.SHA.fullmatch(oid) and (branch == default or gate.RELEASE_BRANCH.fullmatch(branch)):
            refs[branch] = oid
    return heads | tracking


def inspect(root, repo, settings, report):
    """Update the report's binding and counts as they become known. Return the stage, missing item and action."""
    default = gate.default_branch(repo)
    pulls = gate.open_pulls(repo)
    versions = [pr for pr in pulls if pr["baseRefName"] == default and not pr["isCrossRepository"]
                and gate.RELEASE_BRANCH.fullmatch(pr["headRefName"])]
    candidates = ({pr["headRefName"] for pr in versions} |
                  {pr["baseRefName"] for pr in pulls if gate.RELEASE_BRANCH.fullmatch(pr["baseRefName"])})
    refs = local_refs(root, default)
    local = {branch: oid for branch, oid in refs.items() if gate.RELEASE_BRANCH.fullmatch(branch)}
    with gate.release_objects(root) as git:
        # Fully merged local refs are stale and do not keep a version open.
        if default in refs:
            candidates.update(branch for branch, oid in local.items() if not git.is_ancestor(oid, refs[default]))
        elif local.keys() - candidates:
            return "unknown", "the local default branch head is missing", None
    if len(candidates) != 1:
        reason = "more than one release branch is open" if candidates else "no open release branch was found"
        return "unknown", reason, None
    branch = next(iter(candidates))
    report["version"] = version = branch.removeprefix("dev/")
    releases = [pr for pr in versions if pr["headRefName"] == branch]
    if len(releases) > 1:
        return "unknown", "more than one release pull request is open", None

    def read(item):
        pr = gate.read_pull_request(str(item["number"]), repo, gate.FIELDS + gate.PR_SCOPE + ",isDraft", gate.gh)
        if pr.get("state") != "OPEN" or any(pr.get(key) != item[key] for key in ("baseRefName", "headRefName", "isDraft")):
            raise gate.Unknown("an open pull request changed while it was read")
        gate.release_refs(pr)
        return pr

    release = read(releases[0]) if releases else None
    units = [read(pr) for pr in pulls if pr["baseRefName"] == branch]
    report["counts"]["units"] = len(units)
    unit_bases = {pr["baseRefOid"] for pr in units}
    heads = unit_bases | ({release["headRefOid"]} if release else set())
    if len(heads) > 1:
        return "unknown", "the release head differs between pull requests", None
    head = next(iter(heads), local.get(branch))
    pr = release or dict(headRefOid=head, baseRefOid=refs.get(default), headRefName=branch, statusCheckRollup=[])
    base, head = gate.release_refs(pr)
    report["head"] = head
    can_write = gate.writer_check(repo, gate.permission)
    history = gate.ledger_walk(repo)
    missing_part, rework = None, False
    if release:
        gate.check_review_pages(pr.get("comments"), pr.get("reviews"))
        missing_part, rework = gate.security_progress(pr, can_write, root, history)
    fix_units = [unit for unit in units if gate.security_fix_unit(unit, branch)]
    with gate.release_objects(root) as git:
        for oid in (base, head):
            if git.words("cat-file", "-t", oid) != ["commit"]:
                return "unknown", "the local release commits could not be read", None
        if rework and fix_units:
            return "security-fix", "open fix pull requests", "Finish and merge the fix pull requests."
        stem = f"test-fix/{version}"
        if any(unit["headRefName"] == stem or unit["headRefName"].startswith(stem + "/") for unit in units):
            return "test-fix", "open fix pull requests", "Finish and merge the fix pull requests."
        if units and not (missing_part and len(fix_units) == len(units)):
            if any(unit["isDraft"] for unit in units):
                return "build", "draft unit pull requests", None
            for unit in units:
                approved, _ = gate.unit_reviews(unit, repo, root, git, can_write, history=history)
                if not approved:
                    return "unit-review", "required unit reviews", None
            if any(not gate.unit_checks(unit)[0] for unit in units):
                return "unit-merge", "passing hosted checks", "Get passing hosted checks on the reviewed units."
            return "unit-merge", "unit merges", None
        files, merge_base = gate.local_compare(git, pr)

    tests, _ = gate.version_tests(root, settings["hosted-ci"][0] == "on", pr, files, merge_base)
    if tests == "unknown":
        return "unknown", "the full test result could not be read", None
    if tests == "failed":
        return "test-fix", "a clean full test run", None
    if tests == "missing":
        try:
            with data_root.data_folder(f"{test_summary.BATCHES}/{test_summary.checkout_code(str(root))}", private=True):
                pass
        except FileNotFoundError:
            return "unknown", "the batch receipt folder is missing", None
        return "version-test", "a clean full test run at this head", None
    if release is None:
        return "version-security", "a release pull request", "Open the release pull request and request security."

    if missing_part:
        return "version-security", missing_part, None if pr["isDraft"] else "Request the remaining security review."
    with gate.release_objects(root) as git:
        uncovered, _ = gate.version_coverage(git, root, repo, pr, can_write, history=history)
    report["counts"]["uncovered"] = len(uncovered)
    security, _, _, _ = gate.evaluate_reviews(pr, can_write, {"security"}, history=history, version_root=root)
    if not security and rework:
        return "security-fix", "rulings on the open security findings", None
    if uncovered:
        code, _, _, _ = gate.evaluate_reviews(pr, can_write, {"code"}, history=history)
        if not code:
            return "version-security", "code review of uncovered commits", "Request code review for the uncovered commits."
    if not security or pr["isDraft"]:
        return "version-security", "a counted security approval" if not security else "a ready release pull request", None
    return "release", "none", None


def main(argv=None):
    from run_env import refuse_in_worker_mode
    refuse_in_worker_mode()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="owner/name, inferred from the checkout origin when omitted")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.repo is not None and not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        parser.error("--repo needs owner/name")
    report = {"version": None, "head": None, "time": int(time.time()), "counts": {"units": 0, "uncovered": 0}}
    code = None
    stage, missing, action = "unknown", "the checkout origin or project settings could not be read", None
    try:
        root, repo, settings = gate.release_checkout(args.repo)
        value, source = settings["release-branch"]
        code = test_summary.checkout_code(str(root))
        if source in ("unreadable", "unapproved"):
            missing = "the project settings could not be verified"
        elif value != "on":
            missing = "release-branch is off for this repository"
        elif code is None:
            missing = "the checkout code could not be read"
        else:
            missing = "the pull requests, local objects or receipts could not be read"
            stage, missing, action = inspect(root, repo, settings, report)
    except (gate.Unknown, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    report["stage"] = stage
    if code is not None:
        try:
            with data_root.data_folder("state/release-stage", private=True, create=True) as folder:
                data_root.atomic_write(folder, f"{code}.json", json.dumps(report).encode())
        except (OSError, ValueError):
            report["stage"] = stage = "unknown"
            missing, action = "the private stage record could not be saved", None
    lines = {"stage": stage, "next": action or NEXT[stage], "missing": missing}
    if args.json:
        print(json.dumps(report | lines))
    else:
        for name, value in lines.items():
            print(f"{name}: {value}")
    return 2 if stage == "unknown" else 0


if __name__ == "__main__":
    raise SystemExit(main())
