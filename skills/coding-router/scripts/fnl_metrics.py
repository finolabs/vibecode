"""Shared core of the usage metrics: where events live, what an event may hold, how one is written.

Metadata only. An event carries a time, a session id, a short repository code and a few
enum or name fields; no prompt, code, command text, file path or review text. Nothing is
written until the user has consented (consent.json) and FNL_METRICS is not "off".

This file is copied byte for byte into the skills that use it. A test keeps the copies equal.
"""

import hashlib
import json
import os
import re
import stat
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr

HOSTS = ("claude", "codex", "antigravity", "other")
SOURCES = ("startup", "resume", "clear", "compact")
DEPTHS = ("MIN", "NORMAL", "DEEP")
TRIGGERS = ("none", "contract", "security", "privacy", "permission", "migration", "dependency",
            "uncertainty", "consumers", "irreversible", "calculation", "prediction", "input")
KINDS = ("code", "security")
VERDICTS = ("APPROVE", "REWORK")
BLOCK_REASONS = ("no-review", "rework-verdict", "independence", "fallback", "router-marker",
                 "checks", "write-access", "merge-state", "unknown")
MERGE_KINDS = ("code", "security", "docs", "ui")
GATE_MODES = ("plain", "independent", "auto-merge")
MERGE_VIA = ("auto", "owner")
HEAVY_OUTCOMES = ("ran", "gave-up-memory", "gave-up-timeout", "denied")
HEAVY_RESULTS = ("ok", "failed", "stopped", "start-failed", "detached", "paused", "unsafe-lock", "gate", "none")
HEAVY_WAITS = ("none", "lock", "load", "memory", "orphan", "cap")
RECEIPT_PROOFS = ("head", "merge-tree", "none")
BUDGET_STATES = ("checked", "stale", "refused", "passed")
SLOT_WAIT_CAUSES = ("none", "family-cap", "global-cap", "load", "priority", "unknown")
MAX_REVIEW_ATTEMPTS = 99
# Events that scripts write through record_command, never the metrics hook: no session, one fixed session id.
COMMAND_EVENTS = ("merge_gate", "merge", "heavy_job")
COMMAND_SID = "cli"
NEUTRAL_REPO = "00000000"  # the repository code of a heavy-job gate denial; names no repository
TICKET = re.compile(r"[1-9][0-9]{0,6}", re.ASCII)
MAX_PID = 4194304
TICKET_PURGE_BOUND = 10000
CANONICAL_PURGE_BOUND = 10000
PRUNE_READ_LIMIT = 64 * 1024 * 1024  # a larger canonical month file is left for the next prune
CANONICAL_FILES = ("errors.count", "errors.last", "data.js", "dashboard.html", "dashboard.js")
KEPT_REASONS = ("needs-context", "brief-costs-more", "hard-grade", "no-delegate", "never-delegated", "user-choice")
ROUTE_BY = ("table", "judge", "user")
JUDGE_SITES = ("route", "depth", "activity", "instruction")
JUDGE_GRADERS = ("judge", "agent")
JUDGE_RESULTS = ("validated", "unverified")
JUDGE_FOLLOWED = ("yes", "no", "na")
FAMILIES = ("claude", "codex", "antigravity", "zcode")  # review_config.FAMILIES
# The record that authorized a relay (agent-roles.md part D): the standing code-review relay, a live away
# lease's security-review relay, or the owner's yes for that one pull request.
RELAY_AUTHORITIES = ("standing-code", "lease-security", "owner-pr")
RETENTIONS = (30, 90, 365)
MARKER_DAYS = 7
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

ID = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
TASK_ID = re.compile(r"^T[0-9]{1,4}\Z")
NAME = re.compile(r"^fnl-[a-z][a-z-]{0,39}\Z")  # skill names stored before 0.2.5, agent names stored before 0.3.2
# The plugin's skill names: a closed set, so a name from another plugin is never recorded.
# An older `fnl-` name (an alias until 0.3.2), typed or in a stored line, is recorded under the name here.
SKILLS = ("advisor", "afk", "brief-review", "coding-router",
          "commit-messages", "delegate", "handoff", "help", "open-source-review",
          "plugin-packaging",
          "review-gate", "security-review-gate", "setup", "shape", "status", "tidy",
          "ui-review-gate", "update", "verify", "versioning")
# Skills renamed in 0.2.5 after the prefix drop (and the verification alias removed in 0.3.1), and `checks`, renamed `verify` in 0.4.0:
# the older name, typed, called or in a stored line, counts as the new one.
RENAMED = {"autopilot": "afk", "session-hygiene": "tidy", "verification": "verify", "checks": "verify"}
# Skills and aliases removed in 0.4.0: a new line never holds one; a line stored before then keeps its own name.
RETIRED = ("ask", "brb", "gtg", "pause", "restore-point")
# The plugin's agent names: a closed set. They lost the `fnl-` prefix in 0.3.2; a stored older name counts as the new one.
AGENTS = ("reviewer", "security-reviewer")
# Agents retired in 0.4.0 (navigator, folded into `/advisor goal`): a new line never holds one; a stored line keeps it.
RETIRED_AGENTS = ("navigator",)
REPO = re.compile(r"^[0-9a-f]{8}\Z")
TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}\+00:00\Z")
EVENT_FILE = re.compile(r"^events-(\d{4})-(\d{2})\.jsonl\Z")


def valid_id(v):
    return isinstance(v, str) and ID.match(v) is not None


def _name(v):
    return isinstance(v, str) and NAME.match(v) is not None


def skill_name(v):
    """The current name of one of the plugin's skills, given that name, a renamed one or its older `fnl-` name; else None."""
    if not isinstance(v, str):
        return None
    name = v[len("fnl-"):] if v.startswith("fnl-") else v
    name = RENAMED.get(name, name)
    return name if name in SKILLS else None


def stored_skill_name(v):
    """The name a stored skill line counts under: `skill_name`, or a retired name under its own label; else None."""
    name = v[len("fnl-"):] if isinstance(v, str) and v.startswith("fnl-") else v
    return name if isinstance(name, str) and name in RETIRED else skill_name(v)


def agent_name(v):
    """The current name of one of the plugin's agents, given that name or its older `fnl-` name; else None."""
    if not isinstance(v, str):
        return None
    name = v[len("fnl-"):] if v.startswith("fnl-") else v
    return name if name in AGENTS else None


def _agent(v):
    # A current agent name, a retired one in a line stored before 0.4.0, or an older `fnl-` name stored before 0.3.2.
    return agent_name(v) == v or v in RETIRED_AGENTS or _name(v)


def _skill(v):
    # A current name, a renamed one, or an `fnl-` name in a line stored before 0.2.5 (shown under its current name).
    return stored_skill_name(v) == v or v in RENAMED or _name(v)


def _tasks(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 < v < 1000


def _pr(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 < v < 10**8


def _bool(v):
    return v is True or v is False


def _count(v, high):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= high


def _ordered_subset(values, allowed, high):
    return (isinstance(values, list) and len(values) <= high
            and all(isinstance(value, str) for value in values)
            and values == [value for value in allowed if value in values])


# Field name -> check, per event. New events hold exactly these fields beside the common ones.
SCHEMA = {
    "session_start": {"host": lambda v: v in HOSTS, "dispatch": lambda v: v is None or valid_id(v),
                      "source": lambda v: v in SOURCES},
    "skill": {"name": _skill},
    "agent": {"name": _agent},
    "first_edit": {},
    "commit": {},
    "review": {"kind": lambda v: v in KINDS, "verdict": lambda v: v in VERDICTS, "pr": _pr,
               "slot_wait_s": lambda v: _count(v, 86400), "slot_wait_cause": lambda v: v in SLOT_WAIT_CAUSES,
               "review_attempt": lambda v: _count(v, MAX_REVIEW_ATTEMPTS) and v > 0,
               "review_tokens": lambda v: _count(v, 100_000_000)},
    "merge_gate": {"pr": _pr, "passed": _bool,
                   "reasons": lambda v: _ordered_subset(v, BLOCK_REASONS, 9),
                   "kinds": lambda v: _ordered_subset(v, MERGE_KINDS, 4),
                   "mode": lambda v: v in GATE_MODES, "rounds": lambda v: _count(v, 20),
                   "splits": lambda v: isinstance(v, dict) and 0 < len(v) <= len(MERGE_KINDS)
                   and all(kind in MERGE_KINDS and _count(count, 20) for kind, count in v.items()),
                   "receipt_proof": lambda v: v in RECEIPT_PROOFS,
                   "budget_state": lambda v: v in BUDGET_STATES, "budget_s": lambda v: _count(v, 86400),
                   "strict_base": lambda v: v in ("strict", "disabled"), "behind": _bool},
    "merge": {"pr": _pr, "via": lambda v: v in MERGE_VIA,
              "review_attempts": lambda v: _count(v, MAX_REVIEW_ATTEMPTS) and v > 0},
    "heavy_job": {"outcome": lambda v: v in HEAVY_OUTCOMES, "result": lambda v: v in HEAVY_RESULTS,
                  "last_wait": lambda v: v in HEAVY_WAITS, "wait_s": lambda v: _count(v, 86400),
                  "run_s": lambda v: v is None or _count(v, 86400),
                  "queue": lambda v: v is None or _count(v, 99), "pr": _pr},
    "task": {"id": lambda v: isinstance(v, str) and TASK_ID.fullmatch(v) is not None},
    "router": {"depth": lambda v: v in DEPTHS, "trigger": lambda v: v in TRIGGERS},
    "judge": {"site": lambda v: v in JUDGE_SITES, "grader": lambda v: v in JUDGE_GRADERS,
              "result": lambda v: v in JUDGE_RESULTS, "followed": lambda v: v in JUDGE_FOLLOWED},
    "relay": {"reviewer": lambda v: v in FAMILIES, "kind": lambda v: v in KINDS,
              "by": lambda v: v in FAMILIES, "authority": lambda v: v in RELAY_AUTHORITIES},
    "kept": {"tasks": _tasks, "reason": lambda v: v in KEPT_REASONS, "route_by": lambda v: v in ROUTE_BY},
}

# Part F extends existing lines, not their producers. Missing fields mean unknown, not zero.
OPTIONAL_FIELDS = {
    "review": {"slot_wait_s", "slot_wait_cause", "review_attempt", "review_tokens"},
    "merge_gate": {"splits", "receipt_proof", "budget_state", "budget_s", "strict_base", "behind"},
    "merge": {"review_attempts"},
    "heavy_job": {"pr"},
}


def event_schema(event, fields, stored=False):
    schema = SCHEMA.get(event)
    if schema is None:
        return None
    optional = OPTIONAL_FIELDS.get(event, set())
    if stored and event == "merge_gate":
        optional = optional | {"rounds"}  # pre-rounds lines still read
    return {key: check for key, check in schema.items() if key not in optional or key in fields}


def valid_throughput_pairs(event, fields):
    if event == "review":
        return (("slot_wait_s" in fields) == ("slot_wait_cause" in fields)
                and ("review_tokens" not in fields or "review_attempt" in fields))
    if event == "merge_gate":
        return ("budget_state" in fields) == ("budget_s" in fields)
    return True


def valid_judge_pairs(fields):
    """Cross-field constraints, in addition to the closed enumerations."""
    return ((fields["grader"] != "agent" or fields["result"] == "validated")
            and (fields["followed"] == "na" or
                 fields["grader"] == "judge" and fields["result"] == "validated"))


def valid_relay_pairs(fields):
    """A relay is posted by another family, and each standing record covers one review kind."""
    return (fields["reviewer"] != fields["by"]
            and (fields["authority"] != "standing-code" or fields["kind"] == "code")
            and (fields["authority"] != "lease-security" or fields["kind"] == "security"))


def valid_gate_pairs(fields):
    return fields["passed"] == (not fields["reasons"])


def valid_heavy_pairs(fields):
    outcome = fields["outcome"]
    result = fields["result"]
    last_wait = fields["last_wait"]
    run_s = fields["run_s"]
    if outcome == "ran":
        return (result in ("ok", "failed", "stopped", "start-failed") and run_s is not None
                and (result != "start-failed" or run_s == 0))
    if run_s is not None:
        return False
    if outcome == "denied":
        return (result == "paused" or
                result in ("detached", "unsafe-lock", "gate") and fields["wait_s"] == 0 and last_wait == "none")
    return (result == "none" and last_wait != "none"
            and (outcome == "gave-up-memory") == (last_wait == "memory"))


def valid_command_binding(event, sid, repo, fields):
    """Command events carry the session id COMMAND_SID; a gate denial, and only it, the neutral code and no queue."""
    if event not in COMMAND_EVENTS:
        return True
    if sid != COMMAND_SID:
        return False
    if event != "heavy_job":
        return True
    if fields["result"] == "gate":
        return repo == NEUTRAL_REPO and fields["queue"] is None and "pr" not in fields
    return repo != NEUTRAL_REPO


def command_writes_off(env=None):
    """The one off rule for command writes: FNL_METRICS is off (any case), or FNL_STATE_DIR is present at all."""
    env = os.environ if env is None else env
    return env.get("FNL_METRICS", "").lower() == "off" or "FNL_STATE_DIR" in env


def state_dir():
    """FNL_STATE_DIR when it is an absolute path, else the resolved data root state folder.

    A relative override is ignored, as is a relative XDG_STATE_HOME. A machine that already
    keeps its state in the older folder (${XDG_STATE_HOME:-~/.local/state}/finolabs-vibecode)
    and has none in the new one keeps using the older folder; nothing is moved.
    """
    override = os.environ.get("FNL_STATE_DIR")
    if override and os.path.isabs(override):
        return Path(override)
    root, source = dr.data_root()
    new = root / "state"
    xdg = os.environ.get("XDG_STATE_HOME")
    old = Path(xdg if xdg and os.path.isabs(xdg) else dr.account_home() / ".local/state") / "finolabs-vibecode"
    return old if source != "relocated" and old.is_dir() and not new.exists() else new


def now():
    return datetime.now(timezone.utc)


def atomic_write(path, data):
    """Write str or bytes to path through a temporary file in the same folder, mode 0600."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def ensure_dir(path, follow=False):
    """Create path with mode 0700 and return it. Only a folder created here has its mode set.

    Refuses something that is not a folder, and a symlink unless follow is True (the state
    folder may be a link the user made; the folders inside it must be real).
    """
    if path.is_symlink():
        if not follow or not path.is_dir():
            raise ValueError("refusing a symlink or a non-folder: " + path.name)
    elif path.exists():
        if not path.is_dir():
            raise ValueError("not a folder: " + path.name)
    else:
        missing, folder = [], path
        while not folder.exists() and folder != folder.parent:
            missing.append(folder)
            folder = folder.parent
        for new in reversed(missing):  # every folder made here, ~/.finolabs included, is private
            try:
                new.mkdir(mode=0o700)
                os.chmod(new, 0o700)
            except FileExistsError:  # another hook made it first
                if not new.is_dir() or new.is_symlink():
                    raise ValueError("not a folder: " + new.name)
    return path


def read_consent():
    """The consent record, or None when missing or not valid."""
    try:
        if dr.consent_root() is None:
            return None
        data = json.loads(dr.read_data("state/consent.json", 4096))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and data.get("retention_days") in RETENTIONS and isinstance(data.get("date"), str):
        return data
    return None


def write_consent(retention_days):
    if retention_days not in RETENTIONS:
        raise ValueError("retention must be one of %s days" % (RETENTIONS,))
    dr.write_data("state/consent.json",
                  (json.dumps({"date": now().date().isoformat(), "retention_days": retention_days}) + "\n").encode())


def enabled():
    return os.environ.get("FNL_METRICS", "").lower() != "off" and read_consent() is not None


def read_small(path):
    """The first 4 KB of a regular file as text; never blocks on a pipe and never follows a symlink."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        return os.read(fd, 4096).decode("utf-8", "replace")
    finally:
        os.close(fd)


def repo_root(cwd):
    """The main repository root: the folder holding .git, or for a linked worktree the root of the repository it belongs to."""
    start = Path(cwd).resolve()
    for folder in (start, *start.parents):
        git = folder / ".git"
        if git.is_dir():
            return folder
        if git.is_file():
            try:
                text = read_small(git).strip()  # never a symlink's target, never a pipe
                if text.startswith("gitdir:"):
                    gitdir = (folder / text[len("gitdir:"):].strip()).resolve()
                    common = (gitdir / read_small(gitdir / "commondir").strip()).resolve()
                    return common.parent if common.name == ".git" else common
            except (OSError, ValueError):
                pass
            return folder
    return start


def repo_code(cwd):
    """First 8 hex characters of SHA-256 of the repository root path."""
    return hashlib.sha256(str(repo_root(cwd)).encode("utf-8")).hexdigest()[:8]


def build_event(event, sid, repo, fields):
    """A checked event dict. Raises ValueError for an unknown event, field or value."""
    schema = event_schema(event, fields)
    if schema is None:
        raise ValueError("unknown event")
    if set(fields) != set(schema):
        raise ValueError("fields do not match the event")
    if not valid_id(sid) or not isinstance(repo, str) or not REPO.match(repo):
        raise ValueError("bad session id or repository code")
    if event == "skill":
        # A new line holds the current name of one of the plugin's skills; an older `fnl-` name maps to it.
        name = skill_name(fields["name"])
        if name is None:
            raise ValueError("bad value for name")
        fields = {**fields, "name": name}
    if event == "agent":
        # A new line holds the current name of one of the plugin's agents.
        name = agent_name(fields["name"])
        if name is None:
            raise ValueError("bad value for name")
        fields = {**fields, "name": name}
    for key, check in schema.items():
        if not check(fields[key]):
            raise ValueError("bad value for " + key)
    if event == "judge" and not valid_judge_pairs(fields):
        raise ValueError("invalid judge field pair")
    if event == "relay" and not valid_relay_pairs(fields):
        raise ValueError("invalid relay field pair")
    if event == "merge_gate" and not valid_gate_pairs(fields):
        raise ValueError("invalid merge gate field pair")
    if event == "heavy_job" and not valid_heavy_pairs(fields):
        raise ValueError("invalid heavy job field pair")
    if not valid_throughput_pairs(event, fields):
        raise ValueError("invalid throughput field pair")
    if not valid_command_binding(event, sid, repo, fields):
        raise ValueError("invalid command event session id or repository code")
    return {"ts": now().isoformat(timespec="milliseconds"), "sid": sid, "repo": repo, "event": event, **fields}


def valid_event(item):
    """True for a stored line with the allowed fields and values, including older merge gates without rounds."""
    schema = event_schema(item.get("event"), item, stored=True) if isinstance(item, dict) else None
    if schema is None or set(item) != {"ts", "sid", "repo", "event", *schema}:
        return False
    if not (isinstance(item["ts"], str) and TS.match(item["ts"]) and valid_id(item["sid"])
            and isinstance(item["repo"], str) and REPO.match(item["repo"])):
        return False
    try:
        datetime.fromisoformat(item["ts"])  # the pattern allows 2026-13-45; a real date is needed
    except ValueError:
        return False
    return (all(check(item[key]) for key, check in schema.items())
            and (item["event"] != "judge" or valid_judge_pairs(item))
            and (item["event"] != "relay" or valid_relay_pairs(item))
            and (item["event"] != "merge_gate" or valid_gate_pairs(item))
            and (item["event"] != "heavy_job" or valid_heavy_pairs(item))
            and valid_throughput_pairs(item["event"], item)
            and valid_command_binding(item["event"], item["sid"], item["repo"], item))


def bump_errors(error=None):
    """Count one writer failure as one appended byte in errors.count, and keep the class name of the latest one in errors.last.

    Only when metrics are enabled; never raises. Only the exception's class name is kept, never its message.
    """
    try:
        if not enabled():
            return
        folder = ensure_dir(state_dir(), follow=True)
        fd = os.open(folder / "errors.count", os.O_WRONLY | os.O_APPEND | os.O_CREAT | NOFOLLOW, 0o600)
        try:
            os.write(fd, b"x")
        finally:
            os.close(fd)
        if error is not None and re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,60}\Z", type(error).__name__):
            atomic_write(folder / "errors.last", "%s %s\n" % (now().isoformat(timespec="seconds"), type(error).__name__))
    except Exception:
        pass


def errors_last():
    """The time and exception class of the latest writer failure, or None."""
    try:
        text = (state_dir() / "errors.last").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return text if re.match(r"^\d{4}-\d{2}-\d{2}T[\d:+]+ [A-Za-z_][A-Za-z0-9_]{0,60}\Z", text) else None


def errors_count():
    try:
        return (state_dir() / "errors.count").stat().st_size
    except OSError:
        return 0


def append(event_dict):
    folder = ensure_dir(state_dir(), follow=True)
    path = folder / ("events-%s.jsonl" % event_dict["ts"][:7])
    data = (json.dumps(event_dict, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def record(event, sid, cwd, **fields):
    """Write one event. True when written. Never raises: a failure is counted and swallowed.

    Command events and the command session id are refused here: record_command is their only writer.
    """
    if event in COMMAND_EVENTS or sid == COMMAND_SID:
        return False
    try:
        if not enabled():
            return False
        append(build_event(event, sid, repo_code(cwd), fields))
        return True
    except Exception as error:
        bump_errors(error)
        return False


def record_command(event, cwd, **fields):
    """Append one command event to the existing canonical state folder. True when written; never raises.

    Follows no state override and writes no error file. The month's file must be a regular file of
    the user's, with one link and mode 0600, opened no-follow and nonblocking; anything else is left
    unwritten. cwd None (the heavy-job gate) gives the neutral repository code and reads no checkout.
    """
    try:
        if event not in COMMAND_EVENTS or command_writes_off():
            return False
        if read_consent() is None:
            return False
        repo = NEUTRAL_REPO if cwd is None else repo_code(cwd)
        line = build_event(event, COMMAND_SID, repo, fields)
        data = (json.dumps(line, separators=(",", ":")) + "\n").encode("utf-8")
        flags = (os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
                 | getattr(os, "O_CLOEXEC", 0))
        with dr.data_folder("state") as folder:
            fd = os.open("events-%s.jsonl" % line["ts"][:7], flags, 0o600, dir_fd=folder)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                        or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                    return False
                return os.write(fd, data) == len(data)
            finally:
                os.close(fd)
    except Exception:
        return False


def record_gate_denial():
    """The heavy-job gate's one fixed denial event, through record_command. Returns nothing, raises nothing."""
    try:
        record_command("heavy_job", None, outcome="denied", result="gate", last_wait="none",
                       wait_s=0, run_s=None, queue=None)
    except Exception:
        pass


def first_edit(sid):
    """True the first time it is called for a session (a marker file per session), else False."""
    if not valid_id(sid):
        raise ValueError("bad session id")
    folder = ensure_dir(ensure_dir(state_dir(), follow=True) / "markers")
    try:
        os.close(os.open(folder / sid, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600))
        return True
    except FileExistsError:
        return False


def _line_ts(line):
    try:
        item = json.loads(line)
    except ValueError:
        return None
    return item.get("ts") if isinstance(item, dict) and isinstance(item.get("ts"), str) else None


def _regular_files(folder):
    """The regular files directly in folder, never following a symlink (the folder itself must be a real folder)."""
    if folder.is_symlink() or not folder.is_dir():
        return []
    with os.scandir(folder) as entries:
        return [Path(e.path) for e in entries if e.is_file(follow_symlinks=False)]


def _prune_event_files(folder, cutoff, keep_from):
    """The event-file pass of prune over the opened canonical folder (a descriptor): every name is taken
    relative to it, files are read no-follow, and only regular files are removed or rewritten."""
    with os.scandir(folder) as entries:
        names = [entry.name for entry in entries if EVENT_FILE.match(entry.name)]
    for name in names:
        found = EVENT_FILE.match(name)
        try:
            year, month = int(found.group(1)), int(found.group(2))
            start = datetime(year, month, 1, tzinfo=timezone.utc)
            end = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=timezone.utc)
            if end <= cutoff:
                if stat.S_ISREG(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode):
                    os.unlink(name, dir_fd=folder)
            elif start < cutoff:
                lines = dr.read_file(folder, name, PRUNE_READ_LIMIT).decode("utf-8", "replace").splitlines()
                kept = [line for line in lines if (_line_ts(line) or keep_from) >= keep_from]
                if len(kept) != len(lines):
                    dr.atomic_write(folder, name, "".join(line + "\n" for line in kept).encode("utf-8"))
        except (ValueError, OSError):
            continue


def prune(retention_days, at=None):
    """Drop events older than the retention: whole files past it, and old lines in the file it cuts through. Drop old marker files.

    When FNL_STATE_DIR points elsewhere, the canonical state folder (where command events live) goes
    first, in its own try, so an error there changes nothing the override pass does. When state_dir()
    is the canonical folder (by any spelling), both passes run only through its checked descriptor.
    """
    at = at or now()
    cutoff = at - timedelta(days=retention_days)
    keep_from = cutoff.isoformat(timespec="milliseconds")
    stale = at.timestamp() - MARKER_DAYS * 86400
    try:
        if canonical_extra() is not None:
            with dr.data_folder("state") as canonical:
                _prune_event_files(canonical, cutoff, keep_from)
    except Exception:
        pass
    try:
        same = _store_state() == "same"
    except Exception:
        return  # which folder state_dir() names is unknown: touch nothing more
    if same:  # the canonical folder is the active store: only through its checked descriptor
        try:
            with dr.data_folder("state") as canonical:
                _prune_event_files(canonical, cutoff, keep_from)
                _marker_pass(canonical, lambda info: info.st_mtime < stale, CANONICAL_PURGE_BOUND, [0])
        except Exception:
            pass
        return
    folder = _open_store()  # the override store, also only through its own checked descriptor; a refusal raises
    if folder is None:
        return
    try:
        _prune_event_files(folder, cutoff, keep_from)
        _marker_pass(folder, lambda info: info.st_mtime < stale, CANONICAL_PURGE_BOUND, [0])
    finally:
        os.close(folder)


def _open_store():
    """A descriptor of state_dir() opened no-follow and owner-checked, or None when it is absent.
    A symlinked or unsafe folder raises ValueError. The caller closes it."""
    try:
        fd = os.open(state_dir(), os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as error:  # a link gives ELOOP or ENOTDIR by platform: refused, never followed
        raise ValueError("store folder refused") from error
    try:
        dr._directory(fd)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_events():
    """(events, skipped): every well-formed event line, oldest first, and the count of lines ignored."""
    events, skipped = [], 0
    for path in sorted(state_dir().glob("events-*.jsonl")):
        if not EVENT_FILE.match(path.name):
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                skipped += 1
                continue
            if valid_event(item):
                events.append(item)
            else:
                skipped += 1
    return events, skipped


def _store_state():
    """Whether state_dir() names the canonical <data root>/state: "same" (equal paths, or the same device
    and inode by a no-follow stat of each), "other", or "absent" (no canonical folder, or no data root).
    Raises on any other error. Creates nothing. The one test of which store is active, for every pass."""
    try:
        canonical = dr.data_root()[0] / "state"
    except Exception:
        return "absent"
    try:
        mine = os.stat(canonical, follow_symlinks=False)
    except FileNotFoundError:
        return "absent"
    current = state_dir()
    if current == canonical:
        return "same"
    try:
        theirs = os.stat(current, follow_symlinks=False)
    except FileNotFoundError:
        return "other"
    return "same" if (theirs.st_dev, theirs.st_ino) == (mine.st_dev, mine.st_ino) else "other"


def purge_store():
    """Delete the recorded events, the marker files, the error record and the dashboard files. Keeps
    consent.json. Returns files removed.

    When state_dir() names the canonical folder by any spelling, everything is removed relative to its
    checked descriptor; a symlinked or unsafe canonical folder, or the entry bound reached, raises
    ValueError so the purge reports itself incomplete.
    """
    counter = [0]
    if _store_state() == "same":
        try:
            with dr.data_folder("state") as folder:  # opened once, owner-checked; a link or unsafe folder raises
                complete = _purge_folder(folder, counter)
        except OSError as error:  # a link gives ELOOP or ENOTDIR by platform: refused, never followed
            raise ValueError("canonical folder refused") from error
        if not complete:
            raise ValueError("canonical purge incomplete")
        return counter[0]
    folder = _open_store()  # the override store: opened no-follow and owner-checked; a link or unsafe folder raises
    if folder is None:
        return 0
    try:
        complete = _purge_folder(folder, counter)
    finally:
        os.close(folder)
    if not complete:
        raise ValueError("store purge incomplete")
    return counter[0]


def canonical_extra():
    """The canonical <data root>/state when state_dir() is another folder, else None. Creates nothing.

    None when both name one folder (equal paths, or the same device and inode by a no-follow stat)
    or the canonical folder is absent. Any other error gives the canonical path (fail closed).
    """
    try:
        canonical = dr.data_root()[0] / "state"
    except Exception:
        return None
    try:
        return canonical if _store_state() == "other" else None
    except Exception:
        return canonical


def _unlink_regular(folder, wanted, bound, counter, when=None):
    """Unlink, relative to folder, each regular file whose name wanted() accepts (and whose lstat when()
    accepts, if given). False once bound entries were examined."""
    examined = 0
    with os.scandir(folder) as entries:
        for entry in entries:
            if examined >= bound:
                return False
            examined += 1
            if not wanted(entry.name):
                continue
            info = os.stat(entry.name, dir_fd=folder, follow_symlinks=False)
            if stat.S_ISREG(info.st_mode) and (when is None or when(info)):
                os.unlink(entry.name, dir_fd=folder)
                counter[0] += 1
    return True


def _marker_pass(folder, when, bound, counter):
    """Unlink the regular files of folder's markers folder that when() accepts (all when None). The
    markers folder is opened no-follow and owner-checked: a link or an unsafe folder raises. True when complete."""
    try:
        markers = os.open("markers", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
    except FileNotFoundError:
        return True
    except OSError as error:  # a link gives ELOOP or ENOTDIR by platform: refused, never followed
        raise ValueError("markers folder refused") from error
    try:
        dr._directory(markers)
        return _unlink_regular(markers, lambda name: True, bound, counter, when)
    finally:
        os.close(markers)


def _purge_folder(folder, counter):
    """Remove the purge set relative to the opened state folder: event files, CANONICAL_FILES and the
    marker files; never consent.json, projects.json or another name. True when complete."""
    complete = _unlink_regular(folder, lambda name: EVENT_FILE.match(name) is not None
                               or name in CANONICAL_FILES, CANONICAL_PURGE_BOUND, counter)
    return _marker_pass(folder, None, CANONICAL_PURGE_BOUND, counter) and complete


def purge_canonical():
    """Also purge the canonical state folder when state_dir() is another folder. Returns (removed, complete).

    Removes what purge_store removes from state_dir(): event files, the error record, the dashboard
    files and the marker files; never consent.json, projects.json or another name.
    """
    counter = [0]
    try:
        if canonical_extra() is None:
            return 0, True
        with dr.data_folder("state") as folder:
            complete = _purge_folder(folder, counter)
        return counter[0], complete
    except Exception:
        return counter[0], False


TEST_RUN_FOLDERS = ("test-batches", "test-baselines")


def _remove_entries(folder):
    """Remove everything under an opened folder, descending no-follow (a link is removed, never followed); returns
    the files and links removed."""
    count = 0
    with os.scandir(folder) as entries:
        names = [(entry.name, entry.is_dir(follow_symlinks=False)) for entry in entries]
    for name, is_dir in names:
        if is_dir:
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            try:
                count += _remove_entries(child)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=folder)
        else:
            os.unlink(name, dir_fd=folder)
            count += 1
    return count


def purge_test_runs():
    """Remove the kept test batches and cached test baselines under <data root>/state (docs/specs/review-scope.md
    I4). Returns (files removed, complete). A linked, foreign or unsafe folder is refused, never followed."""
    removed, complete = 0, True
    try:
        with dr.data_folder("state") as state:
            for name in TEST_RUN_FOLDERS:
                try:
                    info = os.stat(name, dir_fd=state, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                    complete = False
                    continue
                counter = [0]
                try:
                    folder = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=state)
                    try:
                        counter[0] = _remove_entries(folder)
                    finally:
                        os.close(folder)
                    os.rmdir(name, dir_fd=state)
                except OSError:
                    complete = False
                removed += counter[0]
    except FileNotFoundError:
        return removed, complete
    except (OSError, ValueError):
        return removed, False
    return removed, complete


def _ticket_name(name):
    return TICKET.fullmatch(name) is not None and int(name) <= MAX_PID


def _ticket_file(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size == 0)


def purge_tickets():
    """Remove every heavy-job queue ticket, live or dead, then the folder when empty. Returns (removed, complete).

    Walks the folder to its end within TICKET_PURGE_BOUND entries; touches only full pid names that
    are empty 0600 regular files of the user's, each after a device and inode recheck.
    """
    removed = 0
    try:
        with dr.anchor_folder() as anchor:
            try:
                folder = os.open("heavy-waiting", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=anchor)
            except FileNotFoundError:
                return 0, True
            try:
                info = os.fstat(folder)
                if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o700):
                    return 0, False
                complete, examined = True, 0
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if examined >= TICKET_PURGE_BOUND:
                            complete = False
                            break
                        examined += 1
                        if not _ticket_name(entry.name):
                            continue
                        try:
                            first = os.stat(entry.name, dir_fd=folder, follow_symlinks=False)
                            if not _ticket_file(first):
                                continue
                            again = os.stat(entry.name, dir_fd=folder, follow_symlinks=False)
                            if (again.st_dev, again.st_ino) == (first.st_dev, first.st_ino):
                                os.unlink(entry.name, dir_fd=folder)
                                removed += 1
                            else:  # replaced meanwhile: left in place, so the purge is not complete
                                complete = False
                        except FileNotFoundError:  # its wrapper removed it meanwhile
                            continue
            finally:
                os.close(folder)
            try:
                os.rmdir("heavy-waiting", dir_fd=anchor)  # only an empty folder goes
            except OSError:
                pass
            return removed, complete
    except FileNotFoundError:
        return removed, True
    except Exception:
        return removed, False
