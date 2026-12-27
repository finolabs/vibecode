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
from dataclasses import dataclass
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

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
# Literal names accepted by git check-ref-format --branch, without invoking Git.
BRANCH = re.compile(r"(?![-/.]|HEAD\Z)(?!.*(?:\.\.|@\{|//|/\.|\.lock/))[^\x00-\x20\x7f~^:?*\[\\]+(?<![/.])(?<!\.lock)")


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


def checkout(cwd, *, file_target=False):
    """Resolve the nearest checkout without Git or reading a file-tool target's content.

    Read at most 1 KiB each from the linked .git file, commondir and HEAD. A detached
    checkout has no ref. A missing or unsafe checkout returns None.
    """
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
        return Checkout(root, Path(git_dir), Path(common), ref)
    except (OSError, ValueError, TypeError):
        return None


@dataclass(frozen=True)
class Checkout:
    root: Path
    git: Path
    common: Path
    ref: Optional[str]  # not `str | None`: Python 3.9 evaluates it

    @property
    def identity(self):
        return digest(self.root)

    def branch(self, name=None):
        ref = self.ref if name is None else "refs/heads/" + name
        return digest(self.common)[:12] + "-" + digest(ref)[:12] if ref else None


def locate(cwd, *, file_target=False):
    found = checkout(cwd, file_target=file_target)
    return (str(found.common), found.ref) if found else None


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


def start_allowed(key):
    """The last 0.4.0-compatible decision opens starts for fourteen days."""
    try:
        with dr.data_folder("state/auto-gate", private=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_SH)
            return current(read_state(folder, key), "decided", datetime.now(timezone.utc))
    except FileNotFoundError:
        return False


ROLE_FOLDER = "state/host-role-gate"
CODE = re.compile(r"[0-9a-f]{12}")
HASH = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
DIGEST = re.compile(r"[0-9a-f]{64}")
RECORD_NAME = re.compile(r"(turn|bash|file|question|code|run)-[0-9a-f]{64}\.json")
RECORD_LIMIT = 512 * 1024
RECORD_CAP = 256  # per record type
RUN_LIFETIME_US = 24 * 60 * 60 * 1_000_000
CODE_SECONDS = 15 * 60
OBSERVED_CHECKOUTS = 4
OBSERVED_FILES = 600
AGENT_PAUSES = 16


def digest(value):
    return hashlib.sha256(os.fsencode(value)).hexdigest()


def clock():
    return time.time_ns() // 1000


@contextmanager
def role_state(*, create=False):
    """Serialize read-modify-write operations on the private, separate role store."""
    with dr.data_folder(ROLE_FOLDER, create=create, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)
        yield folder


def record_name(kind, key):
    name = f"{kind}-{key}.json"
    if not RECORD_NAME.fullmatch(name):
        raise ValueError("invalid role state key")
    return name


def matches(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def valid_branch(value):
    return isinstance(value, str) and bool(KEY.fullmatch(value + ".json"))


def ticks(value):
    return type(value) is int and 0 <= value < 2**63


def digest_list(value, limit):
    return isinstance(value, list) and len(value) <= limit and all(matches(DIGEST, item) for item in value)


def valid_exception(exception):
    if (not isinstance(exception, dict) or set(exception) not in ({"branch", "granted"}, {"branch", "granted", "start"})
            or not ticks(exception["granted"])):
        return False
    branch = exception["branch"]
    if "start" not in exception:
        return branch in ("", "ended") or valid_branch(branch)
    start = exception["start"]
    return (valid_branch(branch) and isinstance(start, list) and len(start) == 3
            and (start[2] is None or matches(DIGEST, start[2]))
            and isinstance(start[0], str) and 0 < len(start[0]) <= 4096 and os.path.isabs(start[0])
            and "\0" not in start[0] and matches(BRANCH, start[1])
            and digest("refs/heads/" + start[1])[:12] == branch[13:])


def valid_role(kind, state):
    """Refuse unsafe state without mistaking it for a denial or a grant."""
    if not isinstance(state, dict) or not state:
        return False
    if kind == "question":
        return set(state) == {"ready"} and state["ready"] is True
    if kind == "file":
        return (set(state) == {"turn", "time"} and matches(DIGEST, state["turn"])
                and ticks(state["time"]))
    if kind == "code":
        status = state.get("status")
        fields = {"branch", "issued", "status"}
        return (valid_branch(state.get("branch")) and ticks(state.get("issued"))
                and ((status in ("ready", "used") and set(state) == fields)
                     or (status in ("afk", "used") and set(state) == fields | {"lease"}
                         and matches(DIGEST, state["lease"]))))
    if kind == "run":
        return len(state) <= RECORD_CAP and all(
            matches(DIGEST, key) and isinstance(run, dict) and
            set(run) in ({"branch", "checkout", "agent", "opened"}, {"branch", "checkout", "agent", "opened", "closed"})
            and valid_branch(run["branch"]) and matches(DIGEST, run["checkout"])
            and run["agent"] in ("subagent", "delegate") and ticks(run["opened"])
            and ("closed" not in run or ticks(run["closed"]))
            for key, run in state.items())
    if kind == "bash":
        fields = {"checkouts", "prepaid", "time"}
        return (fields <= set(state) <= fields | {"markdown_open", "markdown_transfer"} and ticks(state["time"])
                and type(state.get("markdown_open", False)) is bool
                and digest_list(state.get("markdown_transfer", []), 2)
                and digest_list(state["prepaid"], OBSERVED_FILES * OBSERVED_CHECKOUTS)
                and isinstance(state["checkouts"], dict) and 0 < len(state["checkouts"]) <= OBSERVED_CHECKOUTS
                and all(matches(DIGEST, key) and valid_observation(item) for key, item in state["checkouts"].items()))
    if kind != "turn" or set(state) - {"exception", "minor", "markdown_chars", "made", "pause", "agent_pauses"}:
        return False
    exception, minor = state.get("exception"), state.get("minor")
    agents = state.get("agent_pauses", {})
    return (
        ("exception" not in state or valid_exception(exception))
        and ("minor" not in state or
             (isinstance(minor, list) and len(minor) == 2 and matches(DIGEST, minor[0])
              and type(minor[1]) is int and minor[1] in (1, 2)))
        and ("markdown_chars" not in state or ticks(state["markdown_chars"]))
        and ("made" not in state or digest_list(state["made"], OBSERVED_FILES))
        and ("pause" not in state or valid_pause(state["pause"]))
        and isinstance(agents, dict) and len(agents) <= AGENT_PAUSES
        and all(matches(DIGEST, actor) and valid_pause(pause) for actor, pause in agents.items())
    )


def valid_pause(pause):
    return (isinstance(pause, dict) and set(pause) == {"count", "since", "branches"}
            and type(pause["count"]) is int and 0 <= pause["count"] <= MAX_DENIALS and ticks(pause["since"])
            and isinstance(pause["branches"], list) and 0 < len(pause["branches"]) <= OBSERVED_CHECKOUTS
            and all(valid_branch(item) for item in pause["branches"]))


def valid_observation(item):
    return (isinstance(item, dict) and set(item) == {"head", "branch", "files"} and valid_branch(item["branch"])
            and (item["head"] == "" or matches(HASH, item["head"]))
            and isinstance(item["files"], dict) and len(item["files"]) <= OBSERVED_FILES
            and all(matches(DIGEST, token) and isinstance(meta, list) and len(meta) in (4, 5)
                    and (meta[0] == "" or matches(DIGEST, meta[0])) and type(meta[1]) is bool
                    and meta[2] in ("allow", "document", "hold", "markdown", "instruction")
                    and type(meta[3]) is bool and (len(meta) == 4 or ticks(meta[4]))
                    for token, meta in item["files"].items()))


def read_role(folder, kind, key):
    try:
        raw, info = dr.read_file_stat(folder, record_name(kind, key), RECORD_LIMIT)
    except FileNotFoundError:
        return {}
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1 or len(raw) > RECORD_LIMIT):
        raise ValueError("unsafe role state")
    data = json.loads(raw)
    if not valid_role(kind, data):
        raise ValueError("invalid role state")
    return data


def erase_role(folder, kind, key):
    try:
        os.unlink(record_name(kind, key), dir_fd=folder)
    except FileNotFoundError:
        pass


def save_role(folder, kind, key, data):
    name = record_name(kind, key)
    if not valid_role(kind, data):
        raise ValueError("invalid role state")
    raw = json.dumps(data, separators=(",", ":")).encode()
    if len(raw) > RECORD_LIMIT:
        raise ValueError("role state too large")
    if not read_role(folder, kind, key):
        others = []
        for item in os.listdir(folder):
            if item.startswith(kind + "-") and RECORD_NAME.fullmatch(item):
                info = os.stat(item, dir_fd=folder, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise ValueError("unsafe role state")
                others.append((info.st_mtime_ns, item))
        for _, item in sorted(others)[:max(0, len(others) - RECORD_CAP + 1)]:
            os.unlink(item, dir_fd=folder)
    dr.atomic_write(folder, name, raw)


def issue_code(branch):
    if not KEY.fullmatch(branch + ".json"):
        raise ValueError("invalid code branch")
    with role_state(create=True) as folder:
        code = os.urandom(6).hex()
        key = digest(code)
        if read_role(folder, "code", key):
            raise ValueError("duplicate code")
        save_role(folder, "code", key, {"branch": branch, "issued": clock(), "status": "ready"})
    return code


def live_code(folder, code, repository, status, now):
    if not isinstance(code, str) or not CODE.fullmatch(code):
        return {}
    state = read_role(folder, "code", digest(code))
    if (state and state["status"] == status and state["branch"].split("-")[0] == repository
            and 0 <= now - state["issued"] < CODE_SECONDS * 1000000):
        return state
    return {}


@contextmanager
def afk_code(code, location, lease):
    """Reserve a current code while afk records its decision. Publish only after it succeeds."""
    found = checkout(location)
    if not found or not found.ref:
        yield False
        return
    try:
        with role_state() as folder:
            state = live_code(folder, code, digest(found.common)[:12], "ready", clock())
            yield bool(state)
            if state:
                state.update(status="afk", lease=digest(lease))
                save_role(folder, "code", digest(code), state)
    except FileNotFoundError:
        # A code cannot be used before its private role folder exists.
        raise ValueError("host role code unavailable") from None


RUNS = digest("implementation dispatches")


def is_run_open(run, now, *, since=None):
    """Within its lifetime, a run that closed during an observed call still covers the call."""
    return (0 <= now - run["opened"] < RUN_LIFETIME_US
            and ("closed" not in run or (since is not None and run["closed"] >= since)))


def open_run(ident, branch, checkout_id, subagent):
    if not valid_branch(branch) or not matches(DIGEST, checkout_id):
        raise ValueError("invalid implementation dispatch")
    with role_state(create=True) as folder:
        runs = read_role(folder, "run", RUNS)
        now = clock()
        if len(runs) >= RECORD_CAP:
            closed = [(run.get("closed", run["opened"]), key) for key, run in runs.items()
                      if not is_run_open(run, now)]
            if not closed:
                raise ValueError("implementation dispatch state is full")
            del runs[min(closed)[1]]
        runs[digest(ident)] = {"branch": branch, "checkout": checkout_id, "opened": now,
                               "agent": "subagent" if subagent else "delegate"}
        save_role(folder, "run", RUNS, runs)


def close_run(ident):
    with role_state() as folder:
        runs = read_role(folder, "run", RUNS)
        run = runs.get(digest(ident))
        if run and "closed" not in run:
            run["closed"] = clock()
            save_role(folder, "run", RUNS, runs)


def run_records(folder):
    return read_role(folder, "run", RUNS).values()


def handoff_after(runs, branch, since):
    return any(run["branch"] == branch and run["opened"] > since for run in runs)


def subagent_open(runs, branch, *, since=None):
    now = clock()
    return any(run["branch"] == branch and run["agent"] == "subagent" and is_run_open(run, now, since=since)
               for run in runs)


def run_open(runs, checkout_id, *, since=None, agent=None):
    now = clock()
    return any(run["checkout"] == checkout_id and (agent is None or run["agent"] == agent)
               and is_run_open(run, now, since=since) for run in runs)
