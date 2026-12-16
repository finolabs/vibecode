#!/usr/bin/env python3
"""Local per-branch state for the opt-in auto gate (stdlib only; docs/specs/route-evidence.md part A).

Invalid state raises: callers must allow silently, not replace unsafe state.
Only a missing file is an empty state. No environment variable selects storage.
"""

try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
try:
    import pwd
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import re
import stat
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr

OFF_VALUES = {"off", "0", "false", "no"}
LIFETIME = timedelta(days=14)
MAX_DENIALS = 3
CAP = 256  # state files per repository key
MAX_BYTES = 4096
SMALL = 1024  # each of `.git`, `commondir` and `HEAD`
KEY = re.compile(r"([0-9a-f]{12})-([0-9a-f]{12})\.json")
# A branch name git could store: no control or space characters, none of ~^:?*[\ and no "..", "@{" or "//".
BRANCH = re.compile(r"(?!-)(?!.*(?:\.\.|@\{|//|/\.|\.lock/))[^\x00-\x20\x7f~^:?*\[\\]+(?<![/.])(?<!\.lock)")


def owned(fd):
    """Refuse an open descriptor not owned by the user or writable by group or others, as git_metadata.py does."""
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("unsafe git metadata")
    return info


def small_text(name, dir_fd=None):
    """One no-follow, owner-checked regular file of at most 1 KiB, as text without control characters but a final
    newline."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    try:
        info = owned(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > SMALL:
            raise ValueError("not a small regular file")
        data = os.read(fd, SMALL)
    finally:
        os.close(fd)
    text = data.decode("utf-8")
    text = text[:-1] if text.endswith("\n") else text
    if not text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("unsafe git file")
    return text


def folder_fd(path):
    """A no-follow, owner-checked descriptor of a folder."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        owned(fd)
    except ValueError:
        os.close(fd)
        raise
    return fd


def locate(cwd, *, file_target=False):
    """(real path of the common Git folder, the ref `HEAD` names or None), or None when no decision can be made.

    It walks up to the nearest `.git` entry and reads only the `.git` file of a linked worktree, that folder's
    `commondir` and `HEAD`, each no-follow, regular and at most 1 KiB; every entry, folder and file it uses must be
    owned by the user and not writable by group or others. Never raises.
    For a file target, use the resolved path's nearest enclosing checkout and skip the fixed local folders.
    The reciprocal `gitdir` file is not read: the approved rule names three reads."""
    try:
        if file_target:
            if not isinstance(cwd, str) or len(cwd) > 4096 or "\0" in cwd or not os.path.isabs(cwd):
                return None
            # Allow a new file or missing parents. Other errors, including a symlink loop, allow silently.
            try:
                os.stat(cwd)
            except FileNotFoundError:
                pass
        root = Path(os.path.realpath(cwd))
        target = root if file_target else None
        if target is not None:
            root = root.parent
        while True:
            dot_git = root / ".git"
            try:
                entry = os.lstat(dot_git)
                break
            except FileNotFoundError:
                if root == root.parent:
                    return None
                root = root.parent
        if target is not None:
            parts = target.relative_to(root).parts
            if len(parts) > 2 and parts[0] == ".finolabs" and parts[1] in ("briefs", "notes", "logs"):
                return None
            if target == dot_git:
                return None  # never open the edited file, even when it is Git metadata
        if stat.S_ISDIR(entry.st_mode):
            git_dir = common = os.path.realpath(dot_git)
        elif stat.S_ISREG(entry.st_mode):
            line = small_text(str(dot_git))
            if not line.startswith("gitdir: "):
                return None
            git_dir = os.path.realpath(root / line[len("gitdir: "):])
            if target == Path(git_dir) / "commondir":
                return None
            folder = folder_fd(git_dir)
            try:
                common = os.path.realpath(os.path.join(git_dir, small_text("commondir", folder)))
            finally:
                os.close(folder)
            # A linked worktree's folder is <common>/worktrees/<name>; any other place is no decision.
            if Path(git_dir).parent.name != "worktrees" or str(Path(git_dir).parent.parent) != common:
                return None
        else:
            return None
        if target == Path(git_dir) / "HEAD":
            return None
        os.close(folder_fd(common))
        folder = folder_fd(git_dir)
        try:
            head = small_text("HEAD", folder)
        finally:
            os.close(folder)
        ref = head[len("ref: "):] if head.startswith("ref: refs/heads/") else None
        if ref is not None and not BRANCH.fullmatch(ref[len("refs/heads/"):]):
            return None
        return common, ref
    except (OSError, ValueError):
        return None


def repository_key(cwd):
    """The first 12 hex of SHA-256 of the real path of the common Git folder, or None."""
    found = locate(cwd)
    return hashlib.sha256(os.fsencode(found[0])).hexdigest()[:12] if found else None


def branch_key(name):
    """The first 12 hex of SHA-256 of `refs/heads/<name>`; raises on a name git could not store."""
    if not isinstance(name, str) or not BRANCH.fullmatch(name):
        raise ValueError("invalid branch name")
    return hashlib.sha256(("refs/heads/" + name).encode("utf-8")).hexdigest()[:12]


def bucket(cwd, branch=None, symbolic=False, *, file_target=False):
    """`<repository key>-<branch key>` for the branch `HEAD` names, or for `branch` when given; None when no decision
    can be made (no repository, a detached or unreadable `HEAD`, an invalid name). With `symbolic` (the hook), a
    detached `HEAD` is no decision also when `branch` is given. With `file_target`, `cwd` is the edited file.
    Never raises."""
    found = locate(cwd, file_target=file_target)
    if not found:
        return None
    common, ref = found
    try:
        if symbolic and ref is None:
            return None
        if branch is not None:
            ref = "refs/heads/" + branch if BRANCH.fullmatch(branch) else None
        if ref is None:
            return None
        return (hashlib.sha256(os.fsencode(common)).hexdigest()[:12] + "-"
                + hashlib.sha256(ref.encode("utf-8")).hexdigest()[:12])
    except (TypeError, ValueError):
        return None


def enabled(effective):
    """Environment can disable, but only host config can opt in."""
    if os.environ.get("FNL_AUTO_GATE", "").lower() in OFF_VALUES:
        return False
    if effective(keys=("auto_gate",), gate_opt_in=True).get("auto_gate") != "on":
        return False
    # Only the canonical host config can set the mode; the environment, which project settings can
    # set, may only turn the gate off (docs/specs/auto-gate-start-of-work.md, repository inputs).
    mode = os.environ.get("FNL_DELEGATION_MODE")
    if mode is not None and mode != "auto":
        return False
    return effective(keys=("delegation_mode",), gate_opt_in=True, environment=False).get("delegation_mode") == "auto"


@contextmanager
def state_folder(*, writer=False):
    with dr.data_folder("state/auto-gate", create=True, private=True) as fd:
        # Serialize merges and stale-file retirement without another state file.
        # The hook waits for the count under its alarm; decision writers keep their bounded retries.
        flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if writer else 0)
        for attempt in range(3 if writer else 1):
            try:
                fcntl.flock(fd, flags)
                break
            except BlockingIOError:
                if not writer or attempt == 2:
                    raise
                time.sleep(0.05)
        yield fd


def filename(key):
    if not isinstance(key, str) or not KEY.fullmatch(key + ".json"):
        raise ValueError("invalid branch key")
    return key + ".json"


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp needs timezone")
    return parsed


def read_state(folder, key):
    try:
        fd = os.open(filename(key), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return {}
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > MAX_BYTES:
            raise ValueError("unsafe state file")
        data = os.read(fd, MAX_BYTES)
        state = json.loads(data)
        if not isinstance(state, dict) or not state or state.keys() - {"decision", "decided", "denied", "denial_count"}:
            raise ValueError("invalid state")
        if "decision" in state or "decided" in state:
            if state.get("decision") not in ("keep", "handoff") or "decided" not in state:
                raise ValueError("invalid decision")
            timestamp(state["decided"])
        if "denied" in state:
            timestamp(state["denied"])
        if "denial_count" in state:
            count = state["denial_count"]
            if "denied" not in state or type(count) is not int or not 1 <= count <= MAX_DENIALS:
                raise ValueError("invalid denial count")
        return state
    finally:
        os.close(fd)


def newest(state):
    return max(timestamp(state[field]) for field in ("decided", "denied") if field in state)


def in_lifetime(state, now=None):
    now = now or datetime.now(timezone.utc)
    return any(current(state, field, now) for field in ("decided", "denied"))


def current(state, field, now):
    return field in state and timedelta(0) <= now - timestamp(state[field]) < LIFETIME


def retire(folder, key):
    """Under the lock: remove this repository's expired files and, beyond CAP - 1 other files, its oldest, so `key`
    has room. Returns how many other files of this repository remain; unsafe files stay and count."""
    now = datetime.now(timezone.utc)
    repository = key.split("-")[0]
    own = filename(key)
    kept = []
    for name in os.listdir(folder):
        match = KEY.fullmatch(name)
        if not match or match.group(1) != repository:
            continue
        try:
            state = read_state(folder, name[:-len(".json")])
            if not state:
                continue
            if in_lifetime(state, now):
                if name != own:
                    kept.append((newest(state), name))
            else:
                os.unlink(name, dir_fd=folder)
        except (OSError, ValueError, TypeError):
            continue
    kept.sort()
    for _, name in kept[:max(0, len(kept) - (CAP - 1))]:
        os.unlink(name, dir_fd=folder)
    return sum(1 for name in os.listdir(folder)
               if name != own and (match := KEY.fullmatch(name)) and match.group(1) == repository)


def write_state(folder, key, state, exclusive=False):
    """Publish a complete merged state, with an exclusive link when the key must be absent."""
    temporary = ".auto-gate-" + os.urandom(12).hex()
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(json.dumps(state).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            try:
                os.link(temporary, filename(key), src_dir_fd=folder, dst_dir_fd=folder,
                        follow_symlinks=False)
            except FileExistsError:
                return False
        else:
            os.replace(temporary, filename(key), src_dir_fd=folder, dst_dir_fd=folder)
        os.fsync(folder)
        return True
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass


def write_decision(key, decision):
    if decision not in ("handoff", "keep"):
        raise ValueError("invalid decision")
    with state_folder(writer=True) as folder:
        try:
            retire(folder, key)
        except Exception:
            pass  # a decision is written even when retirement fails
        read_state(folder, key)  # refuse to replace unsafe state
        write_state(folder, key, {"decision": decision, "decided": datetime.now(timezone.utc).isoformat()})


def claim_denial(key, *, host_write=False):
    """Return 'deny' or 'exhausted', with a '-handoff' suffix for a host write after handoff. None passes silently."""
    with state_folder() as folder:
        state = read_state(folder, key)
        now = datetime.now(timezone.utc)
        decided = current(state, "decided", now)
        after_handoff = decided and state["decision"] == "handoff" and host_write
        if decided and not after_handoff:
            return None
        current_denials = current(state, "denied", now)
        new_bucket = not (decided or current_denials)
        if current_denials:
            count = state.get("denial_count", 1)  # the old format stored only the first denial's timestamp
            if count == MAX_DENIALS:
                return "exhausted-handoff" if after_handoff else "exhausted"
            state["denial_count"] = count + 1
        else:
            if new_bucket:
                try:
                    others = retire(folder, key)  # also removes this key's expired, validated state
                except Exception:
                    return None
                if others >= CAP or read_state(folder, key):
                    return None  # no proven room within CAP files, or state retirement left in place
            state.update(denied=now.isoformat(), denial_count=1)
        if write_state(folder, key, state, exclusive=new_bucket) and read_state(folder, key) == state:
            return "deny-handoff" if after_handoff else "deny"
        return None
