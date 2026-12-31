#!/usr/bin/env python3
"""List the linked worktrees of the current repository and the git commands that remove the safe ones.

  worktree_sweep.py [list] [--full]    read-only; always exits 0

Large reports omit some eligible worktrees and their commands. Use --full for all.

It deletes nothing: git does the removal, with its own checks, when the agent runs the printed commands.

For each linked worktree (never the main checkout), in the order `git worktree list --porcelain` gives,
it prints the path with backslashes, control and non-ASCII characters escaped, its branch, its size on disk (a bounded walk that follows
no symlink), clean or dirty (`git status --porcelain`, untracked files included), unpushed commits,
merged and whether it is a candidate. Git runs without the user's home, so the user's global ignore
file (`core.excludesFile`, else `$XDG_CONFIG_HOME/git/ignore` or `~/.config/git/ignore`) is resolved once
and passed to `git status` alone; no other global setting reaches git. Without it, a folder only that
file ignores (such as `.claude/`) would make every worktree dirty:

- unpushed: zero when the head is an ancestor of the remote base, else commits ahead of the branch's upstream; with no upstream, or one deleted on the forge,
  commits that no remote-tracking branch holds, marked "(no upstream)". When the forge merged a pull
  request at exactly the branch's current head, that head was pushed, so the count is 0.
- merged: yes when the branch head is an ancestor of `origin/<default>` as known locally, or when
  `gh pr list --head <branch> --state merged --json number,headRefOid` (a read) finds a merged pull
  request whose head commit is the branch's current head; no when gh finds no merged pull request;
  unknown when neither can tell, for example without gh, or when the merged pull requests had another head.
- candidate: yes only when it is merged, clean, has nothing unpushed, is not locked, not detached, not
  the working folder or a parent of it, and neither holds nor lies inside another registered worktree
  (linked worktrees inside the main checkout are the usual layout and stay eligible). Paths are compared
  as written, resolved and case-folded, so another spelling of a path counts as the same path. Otherwise
  it prints "candidate=no" with the first reason.

Under each candidate it prints the two commands to run, each name quoted for a POSIX shell:
`git worktree remove -- <path>` (never forced; git refuses a dirty worktree) and
`git branch -d -- <branch>` (git refuses an unmerged branch). `git worktree remove` also deletes the files
git ignores inside that worktree. A change made after the listing is for git's own checks to catch.
It stores nothing and makes no network call of its own; gh, when present, reads the forge.
"""

import argparse
import functools
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_output import bounded_lines

MAX_ENTRIES = 200000  # the size walk stops here and reports a lower bound
GH_TIMEOUT = 20


class OwnError(Exception):
    """An error of this script itself, as opposed to a worktree it reports."""


def child_environment():
    """Keep credentials and home or config overrides out of git."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
    env.setdefault("PATH", os.defpath)
    return env


def git(checkout, *args, config=()):
    settings = [word for item in config for word in ("-c", item)]
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                           "-c", "core.untrackedCache=false", *settings, "-C", str(checkout), *args],
                          capture_output=True, text=True, encoding="utf-8", timeout=60,
                          env={**child_environment(), "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""})


def git_out(checkout, *args, config=()):
    """stdout of a git command that succeeded, else None."""
    try:
        done = git(checkout, *args, config=config)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def run_gh(args, cwd):
    """gh reads the repository from the worktree's own remote: an inherited GH_REPO, GIT_DIR or other GIT_*
    override never points it at another repository or configuration."""
    env = {k: v for k, v in os.environ.items() if k != "GH_REPO" and not k.startswith("GIT_")}
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=GH_TIMEOUT, cwd=cwd, env=env)


def worktrees(checkout):
    """[info] from `git worktree list --porcelain -z`; the first entry is the main checkout.

    NUL-separated, so a path or branch holding a newline cannot forge another entry."""
    try:
        done = git(checkout, "worktree", "list", "--porcelain", "-z")
    except (OSError, subprocess.SubprocessError) as error:
        raise OwnError("git could not run: " + type(error).__name__)
    if done.returncode != 0:
        raise OwnError("not inside a git repository")
    entries, current = [], None
    for line in done.stdout.split("\0"):
        if line.startswith("worktree "):
            current = {"path": line[len("worktree "):]}
            entries.append(current)
        elif current is not None and line:
            key, _, value = line.partition(" ")
            current[key] = value
    if not entries:
        raise OwnError("git listed no worktree")
    return entries


def size_on_disk(root):
    """(bytes, complete) for a folder, counting allocated blocks, never following a symlink."""
    total, seen, stack = 0, 0, [str(root)]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen > MAX_ENTRIES:
                        return total, False
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                    except OSError:
                        continue
                    total += getattr(info, "st_blocks", 0) * 512 or info.st_size
        except OSError:
            continue
    return total, True


def human(size):
    amount, complete = size
    for unit in ("B", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            text = f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
            return text if complete else "over " + text
        amount /= 1024
    return str(amount)


@functools.lru_cache(maxsize=1)
def excludes_file():
    """The user's global ignore file as an absolute path to a regular file, else None.

    Only this lookup sees HOME and XDG_CONFIG_HOME; it reads one key and runs nothing else."""
    env = child_environment()
    env.update({k: os.environ[k] for k in ("HOME", "XDG_CONFIG_HOME") if k in os.environ})
    try:
        done = subprocess.run(["git", "config", "--global", "--null", "--path", "--get", "core.excludesFile"],
                              capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
        # Only the NUL terminator is removed: a value with spaces or a newline stays as configured.
        value = done.stdout[:-1] if done.returncode == 0 and done.stdout.endswith("\0") else ""
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    if not value:
        base = env.get("XDG_CONFIG_HOME") or (os.path.join(env["HOME"], ".config") if env.get("HOME") else "")
        value = os.path.join(base, "git", "ignore") if os.path.isabs(base) else ""
    if not os.path.isabs(value) or any(ord(c) < 32 or ord(c) == 127 for c in value) or not os.path.isfile(value):
        return None
    return value


def state(path):
    excludes = excludes_file()
    config = (f"core.excludesFile={excludes}",) if excludes else ()
    out = git_out(path, "status", "--porcelain", "--untracked-files=normal", config=config)
    return "unknown" if out is None else ("clean" if out == "" else "dirty")


def spellings(path):
    """The path as written, resolved, and both case-folded, each absolute and normalized."""
    written = os.path.normpath(os.path.abspath(path))
    try:
        resolved = os.path.realpath(path)
    except (OSError, ValueError):
        resolved = written
    return {Path(p) for p in (written, resolved, written.casefold(), resolved.casefold())}


def within(inner, outer):
    """True when some spelling of `inner` is `outer` itself or lies below some spelling of `outer`."""
    return any(i == o or o in i.parents for i in inner for o in outer)


def nesting(path, main_path, linked):
    """Why a worktree is not a candidate because of where it lies among the registered worktrees, or None."""
    mine = spellings(path)
    for other in (main_path, *linked):
        theirs = spellings(other)
        if theirs != mine and within(theirs, mine) and not within(mine, theirs):
            return "it holds another worktree"
    for other in linked:
        theirs = spellings(other)
        if theirs != mine and within(mine, theirs) and not within(theirs, mine):
            return "it lies inside another worktree"
    return None


def unpushed(path):
    """(count or None, has upstream)."""
    if git_out(path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"):
        count = git_out(path, "rev-list", "--count", "@{upstream}..HEAD")
        return (int(count) if count and count.isdigit() else None), True
    count = git_out(path, "rev-list", "--count", "HEAD", "--not", "--remotes")
    return (int(count) if count and count.isdigit() else None), False


def default_ref(main):
    ref = git_out(main, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    return ref if ref and ref.startswith("refs/remotes/origin/") else None


def local_ancestor(path, head, default):
    if default and head:
        try:
            result = git(path, "merge-base", "--is-ancestor", head, default)
            if result.returncode in (0, 1):
                return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def merged(path, head, branch, default, forge=True):
    """("yes", "no" or "unknown", "ancestor", "forge" or None for what proved a yes).

    The forge counts only for a merged pull request whose head commit is the branch's current head: a
    branch name reused, or pushed to after its pull request merged, proves nothing.
    """
    if local_ancestor(path, head, default):
        return "yes", "ancestor"
    if not branch or not head or not forge:
        return "unknown", None
    try:
        done = run_gh(["pr", "list", "--head", branch, "--state", "merged", "--json", "number,headRefOid"],
                      str(path))
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        found = None
    if not isinstance(found, list):
        return "unknown", None
    if not found:
        return "no", None
    for pull in found:
        if isinstance(pull, dict) and isinstance(pull.get("headRefOid"), str) \
                and pull["headRefOid"].lower() == head.lower():
            return "yes", "forge"
    return "unknown", None


def describe(entry, default, forge=True):
    path = entry["path"]
    branch = entry.get("branch", "")
    branch = branch[len("refs/heads/"):] if branch.startswith("refs/heads/") else ""
    info = {"path": path, "branch": branch, "head": entry.get("HEAD"), "locked": "locked" in entry,
            "forge_head": False, "missing": "prunable" in entry or not os.path.isdir(path)}
    if info["missing"]:
        info.update(size=(0, True), state="unknown", unpushed=(None, False), merged="unknown")
        return info
    info["size"] = size_on_disk(path)
    info["state"] = state(path)
    info["unpushed"] = unpushed(path)
    info["merged"], proof = merged(path, info["head"], branch, default, forge)
    count, upstream = info["unpushed"]
    if proof == "ancestor":
        info["unpushed"] = (0, upstream)
    elif proof == "forge" and not upstream and count:
        # The forge merged a pull request at exactly this head, so every commit of it was pushed; the
        # remote-tracking refs no longer hold them only because the branch was deleted after a squash.
        info["unpushed"] = (0, False)
        info["forge_head"] = True
    return info


def reason_not_candidate(info, place, cwd):
    if any(ord(c) < 32 or ord(c) == 127 for c in info["path"] + (info["branch"] or "")):
        return "control character in the path or branch"
    if info["missing"]:
        return "its folder is missing"
    if info["locked"]:
        return "locked"
    if not info["branch"]:
        return "detached HEAD"
    if within(cwd, spellings(info["path"])):
        return "it is the working folder or a parent of it"
    if place:
        return place
    if info["state"] != "clean":
        return "dirty" if info["state"] == "dirty" else "status unknown"
    count, _ = info["unpushed"]
    if count is None:
        return "unpushed=unknown"
    if count:
        return f"unpushed={count}"
    if info["merged"] != "yes":
        return f"merged={info['merged']}"
    return None


def report(info, reason):
    count, upstream = info["unpushed"]
    pushed = ("unknown" if count is None else str(count)) + ("" if upstream else " (no upstream)")
    if info["forge_head"]:
        pushed = "0 (no upstream; the forge merged this head)"
    text = (f"{info['path'].encode('unicode_escape').decode('ascii')}  branch={info['branch'] or '(detached)'}  size={human(info['size'])}  "
            f"{info['state']}  unpushed={pushed}  merged={info['merged']}  ")
    if reason:
        return [text + f"candidate=no ({reason})"]
    return [text + "candidate=yes",
            "  git worktree remove -- " + shlex.quote(info["path"]),
            "  git branch -d -- " + shlex.quote(info["branch"])]


def local_list(entries, default):
    """Local evidence for setup doctor, without a size walk or any forge call."""
    if default and git_out(entries[0]["path"], "rev-parse", "--verify", default + "^{commit}") is None:
        raise OwnError("default branch could not be read")
    linked = []
    for entry in entries[1:]:
        if "branch" not in entry:
            continue
        linked.append({"path": entry["path"], "branch": entry["branch"],
                       "merged": local_ancestor(entries[0]["path"], entry.get("HEAD"), default)})
    return {"main": entries[0]["path"], "default": default, "linked": linked}


def main(argv=None):
    parser = argparse.ArgumentParser(description="List linked worktrees and the git commands that remove the safe ones.")
    parser.add_argument("command", nargs="?", choices=["list"], default="list")
    parser.add_argument("--full", action="store_true", help="print every worktree and its commands")
    parser.add_argument("--local", action="store_true", help="print JSON with local ancestry evidence only")
    args = parser.parse_args(argv)
    items, error_text = [], ""
    try:
        entries = worktrees(".")
        main_checkout = entries[0]["path"]
        default = default_ref(main_checkout)
        if args.local:
            print(json.dumps(local_list(entries, default)))
            return 0
        linked = [entry["path"] for entry in entries[1:]]
        cwd = spellings(os.getcwd())
        items.append((f"worktree_sweep: {len(linked)} linked worktree(s)", True))
        for entry in entries[1:]:
            info = describe(entry, default)
            reason = reason_not_candidate(info, nesting(info["path"], main_checkout, linked), cwd)
            items.append(("\n".join(report(info, reason)), reason is not None))
    except OwnError as error:
        error_text = "worktree_sweep: " + str(error)
    except Exception as error:
        error_text = "worktree_sweep: failed: " + type(error).__name__
    if args.local:
        print(error_text, file=sys.stderr)
        return 2
    if error_text and not args.full:
        print(error_text, file=sys.stderr)
    reserved = len(error_text.encode()) + 1 if error_text else 0
    for line in bounded_lines(items, full=args.full, reserved=reserved):
        print(line)
    if error_text and args.full:
        print(error_text, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
