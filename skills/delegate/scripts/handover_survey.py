"""Bounded, read-only repository metadata for handoff. No handover text or forge calls."""
from datetime import datetime, timezone
from itertools import islice
import json
import os
import re
import selectors
import signal
import subprocess
import time

import data_root as dr
import ledger
import project_store as store
from record import child_environment
import repo_registry
from report_output import LIMIT as REPORT_LIMIT, bounded_lines
import run_env
from run_env import DISPATCH_ID

REPOSITORY_SECONDS = 5
MAX_WORKTREES = 64
MAX_STATE_ENTRIES = 4096
MAX_GIT_BYTES = 64 * 1024
MAX_COMMITS = 10000
MAX_LEDGER_RECORDS = 50000
MAX_OPEN_RUNS = 100
GIT_ERRORS = (OSError, ValueError, subprocess.SubprocessError)
OFFLINE = {
    "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
    "GIT_NO_REPLACE_OBJECTS": "1",
}
OBJECT_ID = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}")
FILTER_KEYS = r"^filter\..*\.(clean|process)$"


def git(deadline, checkout, *args, allowed=(0,)):
    """Run git locally with one shared deadline for this repository and a cap on each output."""
    if time.monotonic() >= deadline:
        raise TimeoutError()
    argv = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "-c", "core.untrackedCache=false", "-C", checkout, *args]
    env = run_env.environment(source=child_environment())
    env.update(OFFLINE)
    process = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    output = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError()
                chunk = os.read(process.stdout.fileno(), min(65536, MAX_GIT_BYTES + 1 - len(output)))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > MAX_GIT_BYTES:
                    raise ValueError("git output exceeds the survey bound")
        code = process.wait(timeout=max(0, deadline - time.monotonic()))
        if code not in allowed:
            raise ValueError("git could not read repository evidence")
        return bytes(output)
    finally:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.stdout.close()
        process.wait()


def worktree_heads(output):
    """Checkout paths and detached heads from Git's NUL-delimited porcelain."""
    paths, detached = [], []
    for block in output.split(b"\0\0"):
        fields = block.split(b"\0")
        if not fields[0].startswith(b"worktree "):
            continue
        paths.append(os.fsdecode(fields[0][len(b"worktree "):]))
        if b"detached" in fields and len(fields) > 1:
            head = fields[1].removeprefix(b"HEAD ")
            if not OBJECT_ID.fullmatch(head):
                raise ValueError("invalid detached worktree head")
            detached.append(head.decode("ascii"))
    if not paths:
        raise ValueError("empty worktree list")
    return paths, detached


def matching_worktree(path, main):
    found, ident = store.identity(path)
    return found == "found" and str(ident.checkout) == path and str(ident.main) == main


def worktree_state(deadline, path):
    try:
        # Even status can launch a clean filter. Leave dirtiness unknown when one is configured.
        filters = git(deadline, path, "config", "--name-only", "--get-regexp", FILTER_KEYS, allowed=(0, 1))
        dirty = None if filters else bool(git(deadline, path, "status", "--porcelain=v1", "-z",
                                             "--no-renames", "--untracked-files=normal", "--ignore-submodules=all"))
    except GIT_ERRORS:
        dirty = None
    try:
        # An unborn branch has no commits to push. Compare against local refs only.
        head = git(deadline, path, "rev-parse", "--verify", "--quiet", "HEAD", allowed=(0, 1))
        upstream = git(deadline, path, "rev-parse", "--verify", "--quiet", "@{upstream}", allowed=(0, 1, 128))
        refs = ["@{upstream}..HEAD"] if upstream else ["HEAD", "--not", "--remotes"]
        unpushed = bool(head and git(deadline, path, "rev-list", "--max-count=1", *refs))
    except GIT_ERRORS:
        unpushed = None
    return dirty, unpushed


def git_evidence(checkout, stamp):
    deadline = time.monotonic() + REPOSITORY_SECONDS
    try:
        paths, detached = worktree_heads(git(deadline, checkout, "worktree", "list", "--porcelain", "-z"))
    except GIT_ERRORS:
        return None, None, None
    commits = None
    if stamp is not None:
        try:
            output = git(deadline, checkout, "rev-list", "--count", f"--max-count={MAX_COMMITS + 1}",
                         f"--since-as-filter=@{int(stamp) + 1}", "--branches", *detached)
            counted = int(output)
            commits = counted if counted <= MAX_COMMITS else None
        except GIT_ERRORS:
            pass
    validated = {path for path in paths if matching_worktree(path, checkout)}
    states = [worktree_state(deadline, path) if index < MAX_WORKTREES and path in validated else (None, None)
              for index, path in enumerate(paths)]
    dirty, unpushed = zip(*states)
    summary = {"total": len(paths), "dirty": None if None in dirty else sum(dirty),
               "unpushed": None if None in unpushed else sum(unpushed),
               "unknown": sum(None in state for state in states)}
    return validated, commits, summary


def ledger_event(record):
    if not isinstance(record, dict) or not isinstance(record.get("event"), str):
        return None
    event, run = record["event"], record.get("id")
    required = ledger.REQUIRED.get(event, ledger.BIND if event == "bind" else ledger.ENDED)
    if (event not in {"start", "finish", "ended", "bind"} or not required <= record.keys()
            or (event != "bind" and (not isinstance(run, str) or not DISPATCH_ID.fullmatch(run)))
            or (event == "ended" and not ledger.valid_ended(record))):
        return None
    stamp = datetime.fromisoformat(record["ts"])
    if stamp.tzinfo is None:
        return None
    checkout, project = record.get("checkout_id"), record.get("project")
    return (event, run, checkout if isinstance(checkout, str) else None,
            project if isinstance(project, str) else None, stamp.timestamp())


def ledger_snapshot():
    """Read the existing journal once and keep only the fields needed for the survey."""
    try:
        lines = ledger.read_lines()
        if len(lines) > MAX_LEDGER_RECORDS:
            return None
    except (OSError, ValueError):
        return None
    records = []
    for line in lines:
        try:
            event = ledger_event(json.loads(line))
        except (TypeError, ValueError, OverflowError, OSError, RecursionError):
            continue  # the ledger skips malformed lines too
        if event is not None:
            records.append(event)
    return records


def ledger_evidence(records, checkout_ids, project, stamp):
    if records is None:
        return None, None
    runs = {run for event, run, checkout, label, _ in records if event == "start"
            and (checkout in checkout_ids or (checkout is None and project is not None and label == project))}
    finished = {run for event, run, _, _, _ in records if event == "finish"}
    recent = None if stamp is None else sum(
        when > stamp and (run in runs if event != "bind" else checkout in checkout_ids)
        for event, run, checkout, _, when in records)
    open_runs = runs - finished
    return recent, sorted(open_runs) if len(open_runs) <= MAX_OPEN_RUNS else None


def holder_and_handover(key, current, entries, read_holder, handovers, lifetime):
    try:
        with dr.data_folder("state/handover", private=True) as folder:
            try:
                holder = read_holder(folder, key)
            except (OSError, ValueError, RecursionError):
                holder = {"unknown": True}
            if entries is None:
                return holder, {"unknown": True}, None
            try:
                newest = max(handovers(folder, repo=key, names=entries), default=None)
                if newest is None:
                    return holder, None, None
                modified, _, _, host = newest
                stamp = modified / 10**9
                age = current - stamp
                if age < 0:
                    raise ValueError("handover timestamp is in the future")
                saved = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
                return holder, {"host": host, "saved_at": saved, "age_seconds": int(age),
                                "available": age < lifetime}, stamp
            except (OSError, ValueError, OverflowError):
                return holder, {"unknown": True}, None
    except FileNotFoundError:
        return None, None, None
    except (OSError, ValueError):
        return {"unknown": True}, {"unknown": True}, None


def handover_entries():
    try:
        with dr.data_folder("state/handover", private=True) as folder, os.scandir(folder) as entries:
            names = [entry.name for entry in islice(entries, MAX_STATE_ENTRIES + 1)]
        return names if len(names) <= MAX_STATE_ENTRIES else None
    except (OSError, ValueError):
        return None


def priority(row):
    worktrees = row["worktrees"] or {}
    dirty = worktrees.get("dirty") or 0
    unpushed = worktrees.get("unpushed") or 0
    missing = not (row["handover"] or {}).get("available")
    activity = (row["commits_after_handover"] or 0) + (row["ledger_records_after_handover"] or 0)
    blocked = row["checkout_state"] != "ready" or not worktrees or bool(worktrees.get("unknown"))
    return (not (dirty or unpushed), not blocked, not missing, not bool(row["open_runs"]),
            -activity, row["name"].casefold(), row["checkout"])


def survey(handovers, read_holder, lifetime):
    registry = repo_registry.snapshot()
    if not registry:
        return []
    records, entries = ledger_snapshot(), handover_entries()
    projects = {key: ledger.this_project(entry["checkout"]) for key, entry in registry.items()}
    current = time.time()
    rows = []
    for key, entry in registry.items():
        checkout = entry["checkout"]
        state = repo_registry.checkout_state(key, checkout)
        holder, handover, stamp = holder_and_handover(key, current, entries, read_holder, handovers, lifetime)
        paths, commits, trees = git_evidence(checkout, stamp) if state == "ready" else (None, None, None)
        if paths is None:
            recent, open_runs = None, None
        else:
            checkout_ids = {store.identity_digest(path) for path in (checkout, *paths) if repo_registry.display_text(path)}
            project = projects[key]
            if project is not None and list(projects.values()).count(project) != 1:
                project = None
            recent, open_runs = ledger_evidence(records, checkout_ids, project, stamp)
        coord = entry["coordinator"]
        coordinator = None if coord is None else {"host": coord["host"], "install": coord["install"]}
        rows.append(dict(name=entry["name"], checkout=checkout, checkout_state=state, holder=holder,
                         coordinator=coordinator, handover=handover, commits_after_handover=commits,
                         ledger_records_after_handover=recent,
                         open_runs=open_runs, worktrees=trees))
    return sorted(rows, key=priority)


def render(rows, as_json, *, full=False):
    if as_json:
        return json.dumps(rows, ensure_ascii=False) + "\n"

    def count(value):
        return "unknown" if value is None else str(value)

    items = []
    for row in rows:
        holder = row["holder"] or {}
        holder_text = holder.get("host", "unknown" if holder else "none")
        if "session" in holder:
            holder_text += " " + holder["session"][:12]
        coord = row["coordinator"]
        coord_text = "none" if coord is None else f"{coord['host']} ({coord['install'] or 'unknown install'})"
        handover = row["handover"] or {}
        saved = handover.get("saved_at", "unknown" if handover else "missing")
        if "age_seconds" in handover:
            saved += f" ({handover['age_seconds'] // 60}m ago)"
        runs = row["open_runs"]
        run_text = "unknown" if runs is None else (", ".join(runs) or "none")
        trees = row["worktrees"] or {}
        line = (f"{row['checkout']} | {row['checkout_state']} | holder {holder_text} | "
                f"coordinator {coord_text} | handover {saved} | "
                f"later commits {count(row['commits_after_handover'])} | "
                f"later ledger records {count(row['ledger_records_after_handover'])} | "
                f"open runs {run_text} | "
                f"worktrees {count(trees.get('total'))}, dirty {count(trees.get('dirty'))}, "
                f"unpushed {count(trees.get('unpushed'))}, incomplete {count(trees.get('unknown'))}")
        blocked = (row["checkout_state"] != "ready" or holder.get("unknown") or not handover.get("available")
                   or runs is None or row["commits_after_handover"] is None
                   or row["ledger_records_after_handover"] is None
                   or any(trees.get(key) != 0 for key in ("dirty", "unpushed", "unknown")))
        items.append((line, bool(blocked)))
    if not full and sum(len(line.encode()) + 1 for line, _ in items) > REPORT_LIMIT:
        items.insert(0, (f"handover survey: {len(rows)} repositories", True))
    return "".join(line + "\n" for line in bounded_lines(items, full=full))
