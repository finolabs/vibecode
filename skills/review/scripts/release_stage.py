#!/usr/bin/env python3
"""Report the current release stage from effective settings, pull requests and test evidence."""
import argparse
from itertools import combinations
import json
import os
from pathlib import Path
import re
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root
import merge_check as gate
from merge_check import test_fix_unit
from project_progress import RELEASE_STAGE_FOLDER, RELEASE_STAGE_NEXT, unit_review
import project_store
from review_limits import pr_size_limit
import select_tests
import test_summary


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


def plan_value(pr, label, default=None):
    body = pr.get("body")
    rows = re.findall(rf"^{label}:([^\r\n]*)", body, re.MULTILINE) if isinstance(body, str) else []
    if not rows:
        return default
    return rows[0].strip() if len(rows) == 1 else None


def plan_count(pr, label, default=None):
    value = plan_value(pr, label, default)
    return int(value) if value is not None and re.fullmatch(r"[0-9]{1,9}", value) else None


def unit_diff(git, unit):
    """The changed lines and paths from the unit's own merge base."""
    base, head = gate.unit_merge_base(git, unit)
    raw = git.run("diff-tree", "-r", "-z", "--numstat", "--no-commit-id", "--find-renames",
                  "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", base, head)[1]
    rows = iter(raw.split(b"\0")[:-1])
    size, paths = 0, set()
    for row in rows:
        added, removed, path = row.split(b"\t", 2)
        names = (path,) if path else (next(rows), next(rows))
        paths.update(os.fsdecode(name) for name in names)
        size += sum(int(count) for count in (added, removed) if count != b"-")
    return size, paths, base, head


def excess_tests(root, git, unit, paths, merge_base, head):
    planned = plan_count(unit, "Planned test modules")
    required = plan_count(unit, "Repository-required extra modules", "0")
    if planned is None or required is None:
        return None
    optional = planned - required
    if optional < 5:
        return None
    base = plan_value(unit, "Test plan base", merge_base)
    if base != merge_base:
        if (not base or not gate.SHA.fullmatch(base) or base == head
                or not git.is_ancestor(merge_base, base) or not git.is_ancestor(base, head)):
            return None
        paths = git.changed(base, head)
    selected = len(select_tests.selected_at(root, head, paths)[0])
    if optional - selected >= 5 and optional > 2 * selected:
        return f"#{unit['number']} plans {optional} test modules after required extras ({selected} selected)."
    return None


def planned_unit_count(release, units):
    if release is not None:
        return plan_count(release, "Planned units")
    # The release PR usually opens at version-test. Use an agreed count from the open units until then.
    counts = {plan_count(unit, "Planned units") for unit in units} - {None}
    return counts.pop() if len(counts) == 1 else None


def proportion(root, release, units, base, head, over):
    """Append advisory signals using local objects and the already-read pull requests."""
    from review_carry import Unreadable

    small = []
    try:
        limit = pr_size_limit()
        with gate.release_objects(root) as git:
            planned_units = planned_unit_count(release, units)
            if planned_units is not None:
                try:
                    # This workflow lands units with GitHub merge commits. Skip unknown merge subjects.
                    subjects = git.run("log", "--first-parent", "--merges", "-z", "--format=%s", f"{base}..{head}")[1]
                    landed = set(re.findall(rb"(?:^|\x00)Merge pull request #([1-9][0-9]*) from ", subjects))
                    count = len(landed | {str(unit["number"]).encode() for unit in units})
                except Unreadable:
                    count = len(units)
                if count > planned_units:
                    over.append(f"release has at least {count} units ({planned_units} planned).")
            for unit in sorted(units, key=lambda pr: pr["number"]):
                try:
                    size, paths, merge_base, unit_head = unit_diff(git, unit)
                except (gate.Unknown, Unreadable, ValueError):
                    continue
                number = unit["number"]
                if size > limit:
                    over.append(f"#{number} changes {size} lines (PR size limit {limit}).")
                else:
                    areas = {path[:path.rfind("/") + 1] or path for path in paths}
                    small.append((number, size, areas))
                planned = plan_count(unit, "Planned changed lines")
                if planned is not None and size > planned:
                    over.append(f"#{number} changes {size} lines ({planned} planned).")
                try:
                    warning = excess_tests(root, git, unit, paths, merge_base, unit_head)
                except (gate.Unknown, Unreadable, OSError, ValueError):
                    continue
                if warning:
                    over.append(warning)
    except (gate.Unknown, OSError, ValueError):
        pass
    for (first, size, areas), (second, other_size, other_areas) in combinations(small, 2):
        if size + other_size <= limit and not areas.isdisjoint(other_areas):
            over.append(f"#{first} and #{second} touch the same area. Consider joining them.")
            break


def inspect(root, repo, settings, report, over=None):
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
        return dict(pr, number=item["number"])

    release = read(releases[0]) if releases else None
    units = [read(pr) for pr in pulls if pr["baseRefName"] == branch]
    for unit in units:
        gate.release_refs(unit)
    report["counts"]["units"] = len(units)
    pr = release
    if pr is None:
        try:
            head = gate.gh("api", f"repos/{repo}/git/ref/heads/{branch}", "--jq", ".object.sha").strip()
        except (gate.Unknown, OSError):
            head = ""
        if not gate.SHA.fullmatch(head):
            return "unknown", "the hosted release branch head could not be read", None
        pr = dict(headRefOid=head, baseRefOid=refs.get(default), headRefName=branch, statusCheckRollup=[])
    try:
        base, head = gate.release_refs(pr)
    except gate.Unknown as error:
        return "unknown", str(error), None
    report["head"] = head
    if over is not None and project_store.read_release_scale(root) is not None:
        warnings = []
        try:
            proportion(root, release, units, base, head, warnings)
        except Exception:
            # A broken advisory must leave the release stage and its report intact.
            pass
        else:
            over.extend(warnings)
    can_write = gate.writer_check(repo, gate.permission)
    history = gate.ledger_walk(repo)
    missing_part, rework = None, False
    if release:
        gate.check_review_pages(pr.get("comments"), pr.get("reviews"))
        missing_part, rework = gate.security_progress(pr, can_write, root, history)
    fix_units = [unit for unit in units if gate.security_fix_unit(unit, branch)]
    with gate.release_objects(root) as git:
        for oid in (base, head):
            if git.run("cat-file", "-t", oid, codes=(0, 128)) != (0, b"commit\n"):
                return "unknown", "the local release commits could not be read", None
        if rework and fix_units:
            return "security-fix", "open fix pull requests", "Finish and merge the fix pull requests."
        if any(test_fix_unit(unit, branch) for unit in units):
            return "test-fix", "open fix pull requests", "Finish and merge the fix pull requests."
        if units and not (missing_part and len(fix_units) == len(units)):
            if any(unit["isDraft"] for unit in units):
                return "build", "draft unit pull requests", None
            light = unit_review(root)[0] == "light"
            levels = [gate.unit_level(git, unit) if light else None for unit in units]
            for unit, level in zip(units, levels):
                if level and gate.unit_open_reviews(unit, can_write, history):
                    return "unit-review", "open unit review findings", None
                if level == "Tiny" and not gate.added_kinds(unit["body"]):
                    continue
                approved, _ = gate.unit_reviews(unit, repo, root, git, can_write, history=history, level=level)
                if not approved:
                    return "unit-review", "required unit reviews", None
            for unit, level in zip(units, levels):
                if level is None:
                    if not gate.unit_checks(unit)[0]:
                        return "unit-merge", "passing hosted checks", "Get passing hosted checks on the reviewed units."
                    continue
                files, merge_base = ([], None) if level == "Tiny" else gate.local_compare(git, unit)
                if not gate.light_unit_checks(unit, repo, root, level, files, merge_base, gate.local_receipt)[0]:
                    missing = ("passing build or syntax check at the unit head" if level == "Tiny"
                               else "passing checks or a receipt at the unit head")
                    return "unit-merge", missing, None
            action = "Run the merge check on the ready units." if any(levels) else None
            return "unit-merge", "unit merges", action
        files, merge_base = gate.local_compare(git, pr)

    hosted = settings["hosted-ci"][0] == "on"
    tests, detail = gate.version_tests(root, hosted, pr, files, merge_base)
    if tests == "unknown":
        return "unknown", "the full test result could not be read", None
    if tests == "failed":
        return "test-fix", "a clean full test run", None
    if tests == "missing":
        if hosted and detail == "hosted checks are still running":
            return "version-test", detail, "Wait for hosted checks to finish."
        try:
            with data_root.data_folder(f"{test_summary.BATCHES}/{test_summary.checkout_code(str(root))}", private=True):
                pass
        except FileNotFoundError:
            return ("unknown", "the batch receipt folder is missing",
                    "Run `heavy_run.py run --batch` with the full test module list at this head.")
        return "version-test", "a clean full test run at this head", None
    if release is None:
        return "version-security", "a release pull request", "Open the release pull request and request security."

    if missing_part:
        return "version-security", missing_part, None if pr["isDraft"] else "Request the remaining security review."
    with gate.release_objects(root) as git:
        uncovered, _ = gate.version_coverage(git, root, repo, pr, can_write, history=history)
        static_diagrams = gate.changes_diagrams(files) and gate.diagram_policy_at(pr["baseRefOid"], git=git)
        file_kinds, _ = gate.local_floor(git, files, static_diagrams=static_diagrams)
    report["counts"]["uncovered"] = len(uncovered)
    kinds = gate.review_kinds(pr, gate.version_floor(file_kinds, uncovered), True, version=True)
    missing_kinds = [kind for kind in gate.KIND_ORDER if kind in kinds and not gate.evaluate_reviews(
        pr, can_write, {kind}, history=history, version_root=root)[0]]
    if "security" in missing_kinds and rework:
        return "security-fix", "rulings on the open security findings", None
    if missing_kinds:
        action = None if pr["isDraft"] else "Request the remaining reviews at this head."
        return "version-security", f"counted approvals for {', '.join(missing_kinds)}", action
    if pr["isDraft"]:
        return "version-security", "a ready release pull request", None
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
    code, over = None, []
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
            stage, missing, action = inspect(root, repo, settings, report, over)
    except (gate.Unknown, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    report["stage"] = stage
    if code is not None:
        try:
            with data_root.data_folder(RELEASE_STAGE_FOLDER, private=True, create=True) as folder:
                data_root.atomic_write(folder, f"{code}.json", json.dumps(report).encode())
        except (OSError, ValueError):
            report["stage"] = stage = "unknown"
            missing, action = "the private stage record could not be saved", None
    lines = {"stage": stage, "next": action or RELEASE_STAGE_NEXT[stage], "missing": missing}
    if args.json:
        if over:
            lines["over"] = over
        print(json.dumps(report | lines))
    else:
        for name, value in lines.items():
            print(f"{name}: {value}")
        for warning in over:
            print(f"over: {warning}")
    return 2 if stage == "unknown" else 0


if __name__ == "__main__":
    raise SystemExit(main())
