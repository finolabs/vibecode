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
  auto_merge.py merged --repo owner/name --pr <n>
                                              after a merge on the owner's go: with metrics consent, from a
                                              checkout of that repository, record one `merge` usage event
  auto_merge.py log [--repo owner/name]       the records, oldest first

The record (state/auto-merge/merges.jsonl in the data root's private state, at most 500) keeps the time, a
16-hex hash of the repository, the pull request number, the head, the merge commit GitHub reports and the review
kinds counted, nothing else. It is never sent anywhere.

With metrics consent, `record` (via auto) and `merged` (via owner) also append one `merge` usage event (the pull
request number and how it merged, under the checkout's repository code) through `fnl_metrics.record_command`, only
when the working folder is a checkout whose origin is `--repo` (`merge_binding`, docs/specs/dashboard-metrics.md
metric 3). `merged` makes no network call; nothing verifies the merge it reports.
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
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr  # noqa: E402
import project_store as store  # noqa: E402
import settings  # noqa: E402

KINDS = ("code", "security", "docs", "ui")
SHA = re.compile(r"[0-9a-f]{40}")
REPO = re.compile(r"([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})")
FOLDER = "state/auto-merge"
LOG = "merges.jsonl"
LIMIT = 500
LOG_CAP = 256 * 1024
TIMEOUT = 60
FIELDS = ("time", "repo", "pr", "head", "merge", "kinds")
PR_NUMBER = re.compile(r"[0-9]{1,9}")
# The merge binding (docs/specs/dashboard-metrics.md, "Repository binding").
GIT_DARWIN = "/Library/Developer/CommandLineTools/usr/bin/git"  # never /usr/bin/git there: an xcrun launcher
GIT_OTHER = "/usr/bin/git"
TRUSTED_OWNERS = frozenset((0,))
BINDING_PATH = "/usr/bin:/bin"
BINDING_TIMEOUT = 10
SCOPE_VARIABLES = ("XDG_CONFIG_HOME", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")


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
        snap = settings.load(canonical_only=True)
        return ("on" if settings.auto_merge(snap) else "off"), "user"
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


def git_candidate():
    """The one fixed Git executable of this platform; never found through PATH, the environment or the checkout."""
    return GIT_DARWIN if sys.platform == "darwin" else GIT_OTHER


def trusted_git():
    """The platform's fixed Git executable when it and every folder above it are owned by root, not symlinks and not
    group- or world-writable, and it is a regular executable file; None otherwise. There is no fallback."""
    try:
        path = Path(git_candidate())
        if not path.is_absolute():
            return None
        chain = [*reversed(path.parents), path]
        for index, item in enumerate(chain):
            info = os.lstat(item)
            if stat.S_ISLNK(info.st_mode) or info.st_uid not in TRUSTED_OWNERS or info.st_mode & 0o022:
                return None
            if index < len(chain) - 1 and not stat.S_ISDIR(info.st_mode):
                return None
        if not stat.S_ISREG(info.st_mode) or not info.st_mode & 0o111:
            return None
        return str(path)
    except Exception:  # noqa: BLE001 - any doubt runs no Git
        return None


def binding_origin(root, git):
    """(owner, name) in lower case of the checkout's effective `origin` for a fetch and for a push, read by the fixed
    Git with only PATH, HOME and Trace2 switched off in its environment; None on any failure or disagreement."""
    try:
        import merge_check
        home = os.environ.get("HOME")
        if not home or not os.path.isabs(home):
            return None
        env = {"PATH": BINDING_PATH, "HOME": home, "GIT_TRACE2": "0", "GIT_TRACE2_EVENT": "0", "GIT_TRACE2_PERF": "0"}
        found = set()
        for mode in ([], ["--push"]):
            done = subprocess.run([git, '-c', 'core.fsmonitor=false', '-C', str(root), 'remote', 'get-url', *mode,
                                   '--all', 'origin'], capture_output=True, text=True, encoding="utf-8",
                                  timeout=BINDING_TIMEOUT, check=False, env=env, stdin=subprocess.DEVNULL)
            urls = done.stdout.splitlines()
            if done.returncode != 0 or len(urls) != 1:
                return None
            parsed = merge_check.origin_repository(urls[0].strip())
            if parsed is None:
                return None
            found.add(parsed)
        return found.pop() if len(found) == 1 else None
    except Exception:  # noqa: BLE001 - any failure is no binding
        return None


def merge_binding(repo, cwd):
    """True only when `cwd` is a checkout whose origin is `repo` (owner/name) for both the local-config reader and
    the effective `git remote get-url`; false on any doubt (docs/specs/dashboard-metrics.md, "Repository binding")."""
    try:
        if any(name.startswith("GIT_CONFIG") or name in SCOPE_VARIABLES for name in os.environ):
            return False
        github = target(repo)
        if github is None:
            return False
        found, ident = store.identity(cwd)
        if found != "found":
            return False
        fetch = store.origin_target(ident)
        if fetch is None or fetch != store.push_target(ident) or fetch != github:
            return False
        git = trusted_git()
        if git is None:
            return False
        import project_progress
        root = project_progress.find_root(cwd)
        if root is None:
            return False
        origin = binding_origin(root, git)
        return origin is not None and "/".join(("github.com", *origin)).casefold() == github
    except Exception:  # noqa: BLE001 - any doubt records nothing
        return False


def record_merge(repo, number, via):
    """With metrics consent, from a checkout of `repo`, append one `merge` usage event; True when written. Never
    raises and prints nothing."""
    try:
        import fnl_metrics
        if not fnl_metrics.enabled() or fnl_metrics.command_writes_off():
            return False
        cwd = os.getcwd()
        if not merge_binding(repo, cwd):
            return False
        return fnl_metrics.record_command("merge", cwd, pr=number, via=via) is True
    except Exception:  # noqa: BLE001 - a recording failure changes nothing
        return False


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
    record_merge(repo, number, "auto")
    return "Auto-merged #%d at %s as %s (reviews: %s)." % (number, head[:12], merge[:12], ", ".join(kinds))


def parse_kinds(text):
    parts = text.split(",") if isinstance(text, str) else []
    if not parts or len(set(parts)) != len(parts) or not set(parts) <= set(KINDS):
        return None
    return [k for k in KINDS if k in parts]


def main(argv=None):
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("state", "record", "merged", "log"))
    parser.add_argument("--repo")
    parser.add_argument("--pr")
    parser.add_argument("--head")
    parser.add_argument("--kinds", help="comma-separated list of review kinds (code, security, docs, ui)")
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
    if args.command == "merged":
        if (target(args.repo) is None or not PR_NUMBER.fullmatch(args.pr or "") or int(args.pr) < 1
                or args.head is not None or args.kinds is not None):
            print("expected --repo owner/name --pr <number>")
            return 2
        if record_merge(args.repo, int(args.pr), "owner"):
            print("Recorded the merge of #%d." % int(args.pr))
        else:
            print("Not recorded: metrics are off or this checkout is not %s." % args.repo)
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
