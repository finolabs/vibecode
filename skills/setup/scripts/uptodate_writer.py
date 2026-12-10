#!/usr/bin/env python3
"""Preview or confirm a single GitHub branch protection field. Direct user invocation only."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import NamedTuple
from urllib.parse import quote

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root
import uptodate_doctor as doctor

HOST = "github.com"
STATE = "state/branch-policy"
FIELD = "requiresStrictStatusChecks"
SCOPE = """
query($owner:String!, $name:String!, $ref:String!) {
  viewer { id }
  repository(owner:$owner, name:$name) {
    id nameWithOwner viewerPermission
    ref(qualifiedName:$ref) {
      name prefix branchProtectionRule {
        id pattern requiresStatusChecks requiresStrictStatusChecks
        branchProtectionRuleConflicts(first:1) { totalCount }
        matchingRefs(first:1) { totalCount }
      }
    }
  }
}"""
UPDATE = """
mutation($id:ID!, $strict:Boolean!) {
  updateBranchProtectionRule(input:{branchProtectionRuleId:$id, requiresStrictStatusChecks:$strict}) {
    branchProtectionRule { id requiresStrictStatusChecks }
  }
}"""


class Refusal(ValueError):
    pass


def gh(*args):
    """All reads and the one fixed mutation go to the host displayed on the preview."""
    try:
        done = subprocess.run(["gh", "api", "--hostname", HOST, *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=doctor.TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, "", type(error).__name__
    return done.returncode, done.stdout, done.stderr


def answer(call, *args):
    code, out, err = call(*args)
    if code:
        raise Refusal(f"GitHub request failed ({doctor.failure(err)})")
    body = doctor.parsed(out)
    if not isinstance(body, dict) or "errors" in body:
        raise Refusal("GitHub returned incomplete evidence")
    return body


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


class Observed(NamedTuple):
    repo: str
    branch: str
    repository_id: str
    viewer: str
    rule: str
    strict: bool
    other: str
    protections: tuple


def observe(repo, branch, call):
    policy = doctor.read_policy(repo, branch, call)
    if not all(source.complete for source in policy):
        raise Refusal("incomplete effective rules or classic protection")
    if any(rule["type"] == "required_status_checks" for rule in policy.rulesets.data):
        raise Refusal("a ruleset controls required checks; a rules collection replacement is outside this writer")
    if policy.classic.data is None:
        raise Refusal("no existing classic status-check rule")

    owner, name = repo.split("/")
    body = answer(call, "graphql", "-f", "query=" + SCOPE, "-f", "owner=" + owner, "-f", "name=" + name,
                  "-f", "ref=refs/heads/" + branch)
    try:
        repository = body["data"]["repository"]
        viewer = body["data"]["viewer"]["id"]
        ref = repository["ref"]
        rule = ref["branchProtectionRule"]
        conflicts = rule["branchProtectionRuleConflicts"]["totalCount"]
        matches = rule["matchingRefs"]["totalCount"]
        if repository["viewerPermission"] != "ADMIN":
            raise Refusal("repository administration permission was not established")
        if (repository["nameWithOwner"].casefold() != repo.casefold() or ref["prefix"] != "refs/heads/"
                or ref["name"] != branch or rule["pattern"] != branch or any(c in branch for c in "{}")
                or type(conflicts) is not int or conflicts != 0 or type(matches) is not int or matches != 1):
            raise Refusal("the repository, exact branch rule or its exclusive scope could not be established")
        if not all(isinstance(value, str) and value for value in (viewer, repository["id"], rule["id"])):
            raise Refusal("missing viewer, repository or rule identity")
        strict = policy.classic.data["strict"]
        if rule["requiresStatusChecks"] is not True or rule[FIELD] is not strict:
            raise Refusal("classic and effective status-check evidence disagree")
    except (KeyError, TypeError, AttributeError):
        raise Refusal("unreadable repository, branch or rule identity") from None

    protection = answer(call, f"repos/{repo}/branches/{quote(branch, safe='')}/protection")
    checks = protection.get("required_status_checks")
    if (not isinstance(checks, dict) or checks.get("strict") is not strict
            or not isinstance(checks.get("contexts"), list) or not checks["contexts"]
            or checks["contexts"] != policy.classic.data.get("contexts")
            or ("checks" in checks and "checks" in policy.classic.data
                and checks["checks"] != policy.classic.data["checks"])):
        raise Refusal("full protection does not confirm the same required checks and strict setting")
    # Compare every returned protection, including unknown fields. Only the approved boolean is masked.
    protection["required_status_checks"] = {key: val for key, val in checks.items() if key != "strict"}
    status_checks = {key: val for key, val in policy.classic.data.items() if key != "strict"}
    other = digest([policy.rulesets.data, protection, status_checks])
    protections = sorted(set(protection).difference({"url", "_links"}) | {r["type"] for r in policy.rulesets.data})
    return Observed(repo, branch, repository["id"], viewer, rule["id"], strict, other, tuple(protections))


def backup_record(observed, after):
    return {"host": HOST, "repo": observed.repo, "branch": observed.branch, "repository_id": observed.repository_id,
            "rule": observed.rule, "field": FIELD, "before": observed.strict, "after": after, "other": observed.other}


def latest_name(repo, branch):
    return "latest-" + digest([HOST, repo, branch])


def read_private(folder, name, limit):
    if stat.S_IMODE(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode) != 0o600:
        raise Refusal("branch policy record must be private (0600)")
    return data_root.read_file(folder, name, limit)


def last_verified(folder, observed):
    try:
        raw = read_private(folder, latest_name(observed.repo, observed.branch), 32)
    except FileNotFoundError:
        return None
    if not re.fullmatch(b"[0-9a-f]{32}", raw):
        raise Refusal("invalid branch policy history")
    return raw.decode("ascii")


def rollback_value(folder, backup, observed):
    if not re.fullmatch("[a-f0-9]{32}", backup):
        raise Refusal("invalid backup ID")
    record = json.loads(read_private(folder, backup + ".json", 8192))
    if not isinstance(record, dict) or "previous" not in record:
        raise Refusal("invalid backup")
    previous = record.pop("previous")
    # A write may have reached GitHub before the process stopped. Its backup can still undo the
    # exact resulting state if no newer verified local operation superseded it.
    if last_verified(folder, observed) not in (backup, previous):
        raise Refusal("a newer verified operation superseded this backup")
    # Match both identities, the original field and the entire expected post-write protection fingerprint.
    expected = backup_record(observed._replace(strict=not observed.strict), observed.strict)
    if encoded(record) != encoded(expected):
        raise Refusal("policy drifted from the backup; undo refused")
    return expected["before"]


def desired(observed, setting, backup):
    if backup is not None:
        with data_root.data_folder(STATE, private=True) as folder:
            return rollback_value(folder, backup, observed)
    if type(setting) is not bool or setting == observed.strict:
        raise Refusal("choose a different strict setting")
    return setting


def preview(observed, after, undo):
    direction = "undo " + undo if undo else "apply"
    # Quote forge names as data before presenting them in a terminal or desktop dialog.
    names = ", ".join(json.dumps(item) for item in observed.protections)
    text = "\n".join((
        f"{direction} on {HOST}/{observed.repo} branch {json.dumps(observed.branch)}",
        f"Source: classic branch protection rule {json.dumps(observed.rule)} (exact branch only)",
        f"{FIELD}: {str(observed.strict).lower()} -> {str(after).lower()}",
        f"Preserve required check names and apps, active rules and all other protection settings: {names}.",
        "Relaxing strictness reduces repeated updates. Independently green changes can fail together.",
        "The merged-tree check covers configured budgets only. A later base move or a merge outside the plugin can escape it.",
        "Save the original field and scoped rollback data in owner-only local state before the write.",
    ))
    fingerprint = digest([text, observed._asdict(), after])
    return fingerprint, f"{text}\nPreview SHA-256: {fingerprint}"


DIALOG = '''on run argv
    display dialog (item 1 of argv) with title "Confirm GitHub branch protection change" buttons {"Cancel", "Yes"} default button "Cancel" cancel button "Cancel"
    return button returned of result
end run'''


def user_yes(text):
    """Ask on the user's desktop. No stdin answer, environment switch, CLI assent or headless fallback."""
    if sys.platform == "darwin":
        command = ["/usr/bin/osascript", "-e", DIALOG, "--", text]
    elif sys.platform.startswith("linux"):
        command = ["/usr/bin/zenity", "--question", "--default-cancel", "--no-markup", "--ok-label=Yes",
                   "--cancel-label=Cancel", "--title=Confirm GitHub branch protection change", "--text=" + text]
    else:
        return False
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                timeout=300, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and (sys.platform != "darwin" or result.stdout.strip() == "Yes")


def save_backup(folder, observed, after):
    # Keep each operation, including a reverse change. Publish its ID only after the bytes are durable.
    identifier = os.urandom(16).hex()
    record = {**backup_record(observed, after), "previous": last_verified(folder, observed)}
    fd = os.open(identifier + ".json", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded(record))
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(folder)
    except OSError:
        os.unlink(identifier + ".json", dir_fd=folder)
        raise
    return identifier


def change(call, observed, after):
    body = answer(call, "graphql", "-f", "query=" + UPDATE, "-f", "id=" + observed.rule, "-F",
                  "strict=" + str(after).lower())
    try:
        result = body["data"]["updateBranchProtectionRule"]["branchProtectionRule"]
        if result["id"] != observed.rule or result[FIELD] is not after:
            raise Refusal("mutation response did not confirm the requested field")
    except (KeyError, TypeError):
        raise Refusal("mutation response did not identify the changed rule") from None


def operate(repo, branch, setting, undo, approved_digest, call, confirm):
    repo = repo.lower()
    observed = observe(repo, branch, call)
    after = desired(observed, setting, undo)
    fingerprint, text = preview(observed, after, undo)
    print(text, flush=True)
    if approved_digest is None:
        return 0
    if approved_digest != fingerprint:
        raise Refusal("preview digest does not match this action, target and current policy")
    if not confirm(text):
        raise Refusal("the user did not confirm this preview")
    with data_root.data_folder(STATE, create=True, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if observe(repo, branch, call) != observed:
            raise Refusal("policy or authority changed after preview")
        if undo:
            rollback_value(folder, undo, observed)
        backup = save_backup(folder, observed, after)
        print(f"Backup ID: {backup}", flush=True)
        # A timeout can follow a successful mutation. Always read back, never resend the write.
        response_error = None
        try:
            change(call, observed, after)
        except Refusal as error:
            response_error = str(error)
        try:
            if observe(repo, branch, call) != observed._replace(strict=after):
                raise Refusal("effective strictness or another protection differs")
            if response_error:
                raise Refusal(response_error)
            data_root.atomic_write(folder, latest_name(repo, branch), backup.encode("ascii"))
        except (ValueError, OSError) as error:
            raise Refusal(f"write unverified ({error}); inspect the current policy before using the backup") from None
    print("Verified the effective setting and all observed protections.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", help="explicit github.com owner/name")
    parser.add_argument("--branch", required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--set", choices=("on", "off"))
    action.add_argument("--undo", metavar="BACKUP_ID")
    parser.add_argument("--apply-preview", metavar="SHA256", help="request desktop confirmation of this exact preview")
    args = parser.parse_args(argv)
    if not doctor.valid_target(args.repo, args.branch):
        parser.error("invalid repository or branch")
    if args.undo is not None and not re.fullmatch("[0-9a-f]{32}", args.undo):
        parser.error("invalid backup ID")
    if args.apply_preview is not None and not re.fullmatch("[0-9a-f]{64}", args.apply_preview):
        parser.error("invalid preview digest")
    try:
        return operate(args.repo, args.branch, args.set == "on", args.undo, args.apply_preview, gh, user_yes)
    except (ValueError, OSError) as error:
        print(f"Branch policy change refused: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
