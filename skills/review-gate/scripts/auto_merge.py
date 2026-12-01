#!/usr/bin/env python3
"""Auto-merge: read the standing merge authority and record each merge made under it (docs/specs/auto-merge.md).

The setting is off unless setup recorded it: at user scope one line `- Auto-merge: on (YYYY-MM-DD)` under
`## Reviews` of the canonical host config, at project scope the key `"auto-merge": "on"` or `"off"` in this
repository's approved project settings file, which overrides user scope only for pull requests of the repository
its `origin` fetches from and pushes to, the one its approval bound at setup. The check must run from a checkout
of that repository, so its project value can be read; anywhere else, and on any doubt, it reads as off. The setting
is advisory: `merge_check.py --auto-merge` prints whether the host may merge without asking, and nothing here blocks
or runs a merge.

Usage:
  auto_merge.py state --repo owner/name       the effective value and its source, read from the working folder
  auto_merge.py record --repo owner/name --pr <n> --head <sha> --kinds <kinds>
                                              after a merge: check it with gh, keep one metadata record, print the
                                              chat line
  auto_merge.py log [--repo owner/name]       the records, oldest first

The record (state/auto-merge/merges.jsonl in the data root's private state, at most 500) keeps the time, a
16-hex hash of the repository, the pull request number, the head, the merge commit GitHub reports and the review
kinds counted, nothing else. It is never sent anywhere.
"""

import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr  # noqa: E402
import project_store as store  # noqa: E402
import review_config  # noqa: E402

KINDS = ("code", "security", "docs", "ui")
SHA = re.compile(r"[0-9a-f]{40}")
REPO = re.compile(r"([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})")
FOLDER = "state/auto-merge"
LOG = "merges.jsonl"
LIMIT = 500
LOG_CAP = 256 * 1024
TIMEOUT = 60
FIELDS = ("time", "repo", "pr", "head", "merge", "kinds")


def target(repo):
    """`github.com/<owner>/<name>` casefolded for an `owner/name` argument; None for anything else."""
    match = REPO.fullmatch(repo) if isinstance(repo, str) else None
    return store.repository_target("github.com", match[1], match[2]) if match else None


def project_value(github, cwd):
    """(value, 'project') for an approved, bound project key; None when the checkout is `github` and sets no key, so
    user scope decides; ('off', <reason>) otherwise.

    Project scope overrides user scope, so it must be readable: the working folder must be a checkout whose origin
    fetches from and pushes to `github`. Anywhere else (no checkout, another repository, an unreadable or split
    origin) is off, never user scope. A set key also needs origin to be the repository its approval bound."""
    elsewhere = "off", "run it from a checkout of that repository"
    found, ident = store.identity(cwd)
    if found == "absent":
        return elsewhere
    if found != "found":
        return "off", "unknown"
    state, values, _, record = store.autopilot_binding(ident)
    if state != "unset" and (state != "approved" or not store.bound(record, ident)):
        return "off", "project settings need setup again"
    fetch = store.origin_target(ident)
    split = fetch is None or store.push_target(ident) != fetch
    if "auto-merge" in values and (split or record.get("target") != fetch):
        return "off", "auto-merge needs setup again for this origin"
    if split or fetch != github:
        return elsewhere
    return (values["auto-merge"], "project") if "auto-merge" in values else None


def effective(repo, cwd=None):
    """('on' | 'off', source) for pull requests of `repo` (owner/name) merged from `cwd`; any error is off."""
    try:
        github = target(repo)
        if github is None:
            return "off", "unknown"
        project = project_value(github, cwd if cwd is not None else os.getcwd())
        if project is not None:
            return project
        return ("on" if review_config.auto_merge(review_config.host_text()) else "off"), "user"
    except Exception:  # noqa: BLE001 - every failure is off, never on
        return "off", "unknown"


def gh(*args):
    done = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=TIMEOUT)
    if done.returncode != 0:
        raise ValueError("gh failed")
    return done.stdout


def valid_entry(entry):
    return (isinstance(entry, dict) and tuple(entry) == FIELDS and isinstance(entry["time"], str)
            and isinstance(entry["repo"], str) and re.fullmatch(r"[0-9a-f]{16}", entry["repo"])
            and type(entry["pr"]) is int and entry["pr"] > 0
            and all(isinstance(entry[k], str) and SHA.fullmatch(entry[k]) for k in ("head", "merge"))
            and isinstance(entry["kinds"], list) and entry["kinds"]
            and entry["kinds"] == [k for k in KINDS if k in entry["kinds"]])


def read_entries(folder):
    try:
        raw = dr.read_file(folder, LOG, LOG_CAP)
    except FileNotFoundError:
        return []
    entries = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    if len(entries) > LIMIT or not all(valid_entry(entry) for entry in entries):
        raise ValueError("invalid auto-merge log")
    return entries


def repo_hash(repo):
    return hashlib.sha256(repo.casefold().encode()).hexdigest()[:16]


def record(repo, number, head, kinds):
    """Check the merge with gh, append one record and return the chat line; raises when it cannot be shown."""
    answer = json.loads(gh("pr", "view", str(number), "--repo", repo, "--json", "state,headRefOid,mergeCommit"))
    merge = (answer.get("mergeCommit") or {}).get("oid") if isinstance(answer, dict) else None
    if answer.get("state") != "MERGED" or answer.get("headRefOid") != head or not (
            isinstance(merge, str) and SHA.fullmatch(merge)):
        raise LookupError("no merge of that head")
    entry = dict(time=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), repo=repo_hash(repo), pr=number,
                 head=head, merge=merge, kinds=kinds)
    with dr.data_folder(FOLDER, create=True, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)
        entries = (read_entries(folder) + [entry])[-LIMIT:]
        dr.atomic_write(folder, LOG, "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in entries).encode())
    return "Auto-merged #%d at %s as %s (reviews: %s)." % (number, head[:12], merge[:12], ", ".join(kinds))


def parse_kinds(text):
    parts = text.split(",") if isinstance(text, str) else []
    if not parts or len(set(parts)) != len(parts) or not set(parts) <= set(KINDS):
        return None
    return [k for k in KINDS if k in parts]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("state", "record", "log"))
    parser.add_argument("--repo")
    parser.add_argument("--pr")
    parser.add_argument("--head")
    parser.add_argument("--kinds")
    args = parser.parse_args(argv)
    if args.command == "state":
        value, source = effective(args.repo or "")
        print("auto-merge: %s (%s)" % (value, source))
        return 0
    if args.command == "log":
        if args.repo is not None and target(args.repo) is None:
            print("expected --repo owner/name")
            return 2
        try:
            with dr.data_folder(FOLDER) as folder:
                entries = read_entries(folder)
        except FileNotFoundError:
            entries = []
        except (OSError, ValueError, UnicodeError):
            print("the auto-merge log cannot be read")
            return 1
        wanted = repo_hash(args.repo) if args.repo is not None else None
        for e in entries:
            if wanted is None or e["repo"] == wanted:
                print("%s #%d at %s as %s (reviews: %s)" % (e["time"], e["pr"], e["head"][:12], e["merge"][:12],
                                                            ", ".join(e["kinds"])))
        return 0
    kinds = parse_kinds(args.kinds)
    if (target(args.repo) is None or not (args.pr or "").isdigit() or int(args.pr) < 1
            or not SHA.fullmatch(args.head or "") or kinds is None):
        print("expected --repo owner/name --pr <number> --head <full SHA> --kinds <code,security,docs,ui>")
        return 2
    try:
        print(record(args.repo, int(args.pr), args.head, kinds))
    except LookupError:
        print("not recorded: GitHub does not show pull request #%s merged at that head" % args.pr)
        return 1
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError, AttributeError, TypeError):
        print("not recorded: the merge or the auto-merge log could not be read or written")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
