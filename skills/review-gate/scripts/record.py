#!/usr/bin/env python3
"""Print a metadata receipt or persist delegated verification.

When the user has turned usage metrics on, the plugin's hook reads this command
after it runs and records only the receipt's metadata with the session.

The verify command writes private local metadata, never a usage event; so do the test receipts heavy_run.py writes
through append_test_run in a delegated run (docs/specs/worker-mode.md).
write_relay, called by post_review.py after it observed a relayed review, leaves one
pending relay receipt for the metrics hook, only when the user consented to metrics.
For keep, the command first answers the routing query in process (route_pick, cached quota only): a keep
that overrides another install's top candidate needs reason needs-context, never-delegated or user-choice
with --route-by user, else it is refused with exit 2 (docs/specs/auto-gate-start-of-work.md). When the
auto gate is enabled, an allowed keep also writes its local repository decision file. A routing error or a
failed decision write never changes the receipt or exit code. Under Delegation mode auto, when that route
picks another install, a keep of more than one task is refused with exit 2 unless the reason is user-choice with
--route-by user (owner decision, 08/12/2026). Only the delegate copy holds route_pick.py and mode.py, so only it
routes a keep; another copy prints the receipt and a warning. The router receipt is followed, only under
Delegation mode auto, by one fixed line that sends the agent to the keep-or-hand-off step before it reads code.
The auto gate decision is for the branch of the working checkout, or for --branch before it exists. An allowed keep
of the delegate copy also appends one keep line to the local ledger (docs/specs/route-evidence.md part B), in every
Delegation mode; needs-context requires --missing with a fixed word. A level 1 keep of one task may give
brief-costs-more against any route when the new host role gate does not require handoff for that kind.
Under the host role gate, four keep reasons no longer open an implementation or plan start.
An exception receipt checks routing itself and prints a one-use code for the owner or a live afk decision.
"""

import argparse
from contextlib import contextmanager
import hashlib
import json
import subprocess
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # receipts never write import caches
sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I

DEPTHS = ("MIN", "NORMAL", "DEEP")
TRIGGERS = ("none", "contract", "security", "privacy", "permission", "migration", "dependency",
            "uncertainty", "consumers", "irreversible", "calculation", "prediction", "input")
REASONS = ("needs-context", "brief-costs-more", "hard-grade", "no-delegate", "never-delegated", "user-choice")
ROUTE_BY = ("table", "judge", "user")
OVERRIDE_REASONS = ("needs-context", "never-delegated", "user-choice")
# What a needs-context keep lacks and why a brief cannot carry it (docs/specs/route-evidence.md part D).
MISSING = ("live-state", "user-turns", "observed-only", "too-large")
# A copy of route_pick.py's kinds (assignments.KINDS + run_choice.EXTRA_KINDS); a test keeps them equal.
KEEP_KINDS = ("implement", "code-review", "security-review", "advisor", "ui-review", "docs-review", "plan",
              "mechanical", "base-merge")
AUTO_ROUTER_LINE = ("Delegation mode auto: run delegate keep-or-hand-off now, before reading code; "
                    "context you build by reading is not a reason to keep.")


JUDGE_SITES = ("route", "depth", "activity", "instruction")
JUDGE_GRADERS = ("judge", "agent")
JUDGE_RESULTS = ("validated", "unverified")
JUDGE_FOLLOWED = ("yes", "no", "na")


def task_count(value):
    count = int(value)
    if not 1 <= count <= 999:
        raise argparse.ArgumentTypeError("a keep receipt holds 1 to 999 tasks")
    return count


def task_id(value):
    if re.fullmatch(r"T[0-9]{1,4}", value) is None:
        raise argparse.ArgumentTypeError("task id must match T[0-9]{1,4}")
    return value



def dispatch_id(value):
    if re.fullmatch(r"d[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", value) is None:
        raise ValueError("invalid dispatch id")
    return value


def child_environment():
    """Keep coordinator credentials and home/config overrides out of children."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
    env.setdefault("PATH", os.defpath)
    return env


def git(checkout, *args):
    done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                           "-c", "core.untrackedCache=false", "-C", str(checkout), *args],
                          capture_output=True, text=True, encoding="utf-8", timeout=15,
                          check=True, env=child_environment())
    return done.stdout.strip()


def checkout_identity(checkout):
    root = git(checkout, "rev-parse", "--show-toplevel")
    return hashlib.sha256(os.fsencode(Path(root).resolve())).hexdigest()


def current_head(checkout):
    return git(checkout, "rev-parse", "--verify", "HEAD^{commit}")


def validate_verification(rec):
    if (not isinstance(rec, dict) or set(rec) - {"brief_digest"} !=
            {"kind", "id", "head", "checkout_id", "tests", "mechanical", "criteria", "evidence_id"}
            or rec["kind"] != "verify" or dispatch_id(rec["id"]) != rec["id"]
            or not isinstance(rec["head"], str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", rec["head"])
            or not isinstance(rec["checkout_id"], str) or not re.fullmatch(r"[0-9a-f]{64}", rec["checkout_id"])
            or (rec["evidence_id"] is not None and (not isinstance(rec["evidence_id"], str) or not re.fullmatch(r"[0-9a-f]{64}", rec["evidence_id"])))
            or ("brief_digest" in rec and (not isinstance(rec["brief_digest"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", rec["brief_digest"])))
            or rec["tests"] not in ("passed", "failed", "not-run")
            or rec["mechanical"] not in ("passed", "failed")
            or not isinstance(rec["criteria"], list) or len(rec["criteria"]) > 150):
        raise ValueError("invalid verification receipt")
    seen = set()
    for item in rec["criteria"]:
        if (not isinstance(item, dict) or set(item) != {"id", "answer", "source", "fallback"}
                or not isinstance(item["id"], str) or not re.fullmatch(r"C[0-9]{1,4}(?:\.[12])?", item["id"])
                or item["id"] in seen or item["answer"] not in ("yes", "no", "insufficient")
                or item["source"] not in ("jev", "host") or type(item["fallback"]) is not bool
                or (item["fallback"] and item["source"] != "host")):
            raise ValueError("invalid criterion metadata")
        seen.add(item["id"])
    return rec


def write_verification(dispatch, head, tests, mechanical, criteria, checkout, evidence_id=None, *, brief_digest=None):
    import data_root as dr
    rec = dict(kind="verify", id=dispatch, head=head, tests=tests, mechanical=mechanical,
               criteria=criteria, evidence_id=evidence_id, checkout_id=checkout_identity(checkout))
    if brief_digest is not None:
        rec["brief_digest"] = brief_digest
    validate_verification(rec)
    if current_head(checkout) != head:
        raise ValueError("checkout head changed")
    with dr.data_folder("state/verification", create=True, private=True) as folder:
        try:
            dr.atomic_write(folder, dispatch + ".json", json.dumps(rec).encode())
        except PermissionError:
            # Inside the shared sandbox a run may write its own receipt file but not rename into the folder.
            write_own_file(folder, dispatch + ".json", json.dumps(rec).encode())
    return rec


def write_own_file(folder, name, data):
    """Write `name` in place: no link followed, a regular owner-only file with one link, truncated first."""
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("unsafe receipt file")
        os.ftruncate(fd, 0)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)


def read_verification(dispatch):
    import data_root as dr
    dispatch_id(dispatch)
    with dr.data_folder("state/verification", private=True) as folder:
        raw = dr.read_file(folder, dispatch + ".json", 65536)
    if not raw:
        # The shared sandbox's wrapper makes the run's receipt empty before launch, and a retired one is emptied
        # where it cannot be unlinked: an empty file is no receipt.
        raise FileNotFoundError("no verification receipt")
    rec = validate_verification(json.loads(raw))
    if rec["id"] != dispatch:
        raise ValueError("receipt belongs to another dispatch")
    return rec

# Test receipts `heavy_run.py` writes for a worker's plain unittest runs (docs/specs/worker-mode.md A4).
TEST_RECEIPTS = "state/test-receipts"
TEST_RUN_KEYS = {"head", "checkout_id", "at_top", "extra_env", "clean_before", "clean_after", "modules", "exit", "passed",
                 "failed", "skipped", "time"}
TEST_RUNS = 32
TEST_MODULE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", re.ASCII)


def bounded_count(value, high=10 ** 7):
    return type(value) is int and 0 <= value <= high


def validate_test_receipt(rec):
    """Metadata only: the dispatch, then per run the head, checkout identity, whether it ran at the checkout's top level
    and with extra environment names, clean state, modules, exit code, counts and time."""
    if (not isinstance(rec, dict) or set(rec) != {"v", "writer", "id", "runs"} or rec["v"] != 1
            or rec["writer"] != "heavy_run" or not isinstance(rec["id"], str) or dispatch_id(rec["id"]) != rec["id"]
            or not isinstance(rec["runs"], list) or not 1 <= len(rec["runs"]) <= TEST_RUNS):
        raise ValueError("invalid test receipt")
    for run in rec["runs"]:
        if (not isinstance(run, dict) or set(run) != TEST_RUN_KEYS
                or not isinstance(run["head"], str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", run["head"])
                or not isinstance(run["checkout_id"], str) or not re.fullmatch(r"[0-9a-f]{64}", run["checkout_id"])
                or type(run["at_top"]) is not bool or type(run["extra_env"]) is not bool
                or type(run["clean_before"]) is not bool or type(run["clean_after"]) is not bool
                or not isinstance(run["modules"], list) or not 1 <= len(run["modules"]) <= 50
                or not all(isinstance(m, str) and len(m) <= 200 and TEST_MODULE.fullmatch(m) for m in run["modules"])
                or type(run["exit"]) is not int or not -255 <= run["exit"] <= 255
                or not all(bounded_count(run[key]) for key in ("passed", "failed", "skipped"))
                or not bounded_count(run["time"], 2 ** 40)):
            raise ValueError("invalid test run")
    return rec


def append_test_run(dispatch, run):
    """Add one run to the dispatch's test receipt (newest 32 kept): private folder, folder lock, atomic replace."""
    import fcntl
    import data_root as dr
    dispatch_id(dispatch)
    with dr.data_folder(TEST_RECEIPTS, create=True, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)  # released when the folder descriptor closes
        try:
            old = validate_test_receipt(json.loads(dr.read_file(folder, dispatch + ".json", 65536)))
            # A receipt that names another dispatch is never carried forward under this one (worker-mode.md A4).
            runs = old["runs"] if old["id"] == dispatch else []
        except (FileNotFoundError, ValueError):
            runs = []  # a missing or invalid receipt starts again; an unsafe one fails the write below
        rec = validate_test_receipt(dict(v=1, writer="heavy_run", id=dispatch, runs=[*runs, run][-TEST_RUNS:]))
        dr.atomic_write(folder, dispatch + ".json", json.dumps(rec).encode())
    return rec


def read_test_receipt(dispatch):
    import data_root as dr
    dispatch_id(dispatch)
    with dr.data_folder(TEST_RECEIPTS, private=True) as folder:
        rec = validate_test_receipt(json.loads(dr.read_file(folder, dispatch + ".json", 65536)))
    if rec["id"] != dispatch:
        raise ValueError("receipt belongs to another dispatch")
    return rec


PASS_FOLDER = "test-passes"
PASS_RUN = re.compile(r"fnl-run-[0-9a-f]{16}")
PASS_FILE = "runs.json"
BATCH_MODULE_PASS = ("batch-module",)
PASS_LIMIT = 512
PASS_BYTES = 360 * PASS_LIMIT
PASS_AGE = 14 * 24 * 60 * 60
HEX = re.compile(r"[0-9a-f]{64}")


def digest_argv(argv):
    return hashlib.sha256(json.dumps(argv).encode()).hexdigest()


def pass_checkout(checkout):
    """Identity of a clean working directory, or None when it cannot be established."""
    try:
        head = current_head(checkout)
        if git(checkout, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
            return None
        common = git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
        repository = hashlib.sha256(os.fsencode(Path(common).resolve())).hexdigest()
        # Relative arguments can resolve differently in a subdirectory of the same checkout.
        directory = hashlib.sha256(os.fsencode(Path(checkout).resolve())).hexdigest()
        return repository, directory, head
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def pass_key(state, argv, context=()):
    return (*state, digest_argv(argv), digest_argv(context))


def read_passes(folder, now):
    import data_root as dr
    raw, info = dr.read_file_stat(folder, PASS_FILE, PASS_BYTES)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or len(raw) > PASS_BYTES):
        raise ValueError("unsafe test pass record")
    entries = json.loads(raw)
    if not isinstance(entries, list) or len(entries) > PASS_LIMIT:
        raise ValueError("invalid test pass record")
    active = []
    for entry in entries:
        if (not isinstance(entry, list) or len(entry) not in (1, 6)
                or not bounded_count(entry[-1], 2 ** 40)):
            raise ValueError("invalid test pass entry")
        if len(entry) == 6:
            if (not all(isinstance(value, str) for value in entry[:-1])
                    or not all(HEX.fullmatch(entry[index]) for index in (0, 1, 3, 4))
                    or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", entry[2])):
                raise ValueError("invalid test pass identity")
        if now - PASS_AGE < entry[-1] <= now:
            active.append(entry)
    return active


@contextmanager
def pass_folder(*, create=False):
    import data_root as dr
    from run_env import worker_mode

    if "FNL_SHARED_SANDBOX_RUN" not in os.environ or not worker_mode():
        with dr.data_folder("state/" + PASS_FOLDER, create=create, private=True) as folder:
            yield folder
        return

    from git_metadata import opened

    run = Path(os.environ.get("TMPDIR", ""))
    if not run.is_absolute() or ".." in run.parts or not PASS_RUN.fullmatch(run.name):
        raise ValueError("invalid run folder")
    with opened(run, directory=True) as parent:
        if stat.S_IMODE(os.fstat(parent).st_mode) != 0o700:
            raise ValueError("unsafe run folder")
        with dr.descend(parent, PASS_FOLDER, create=create, private=True) as folder:
            yield folder


def recorded_passes():
    try:
        with pass_folder() as folder:
            return {tuple(entry[:-1]): entry[-1] for entry in read_passes(folder, int(time.time()))
                    if len(entry) == 6}
    except (OSError, ValueError, RecursionError):
        return {}


def keep_passes(passes, override=None):
    """Publish successful runs and an optional override time. Return whether storage succeeded."""
    if not passes and override is None:
        return True
    import fcntl
    import data_root as dr
    try:
        with pass_folder(create=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_EX)
            now = int(time.time())
            try:
                entries = read_passes(folder, now)
            except (FileNotFoundError, ValueError, RecursionError):
                entries = []
            previous = {tuple(entry[:-1]): entry[-1] for entry in entries if len(entry) == 6}
            for key, timestamp in passes.items():
                previous[key] = max(timestamp, previous.get(key, 0))
            events = [entry for entry in entries if len(entry) == 1]
            if override is not None:
                events.append([override])
            events.extend([*key, timestamp] for key, timestamp in previous.items())
            events = sorted((entry for entry in events if now - PASS_AGE < entry[-1] <= now),
                            key=lambda entry: entry[-1])
            dr.atomic_write(folder, PASS_FILE, json.dumps(events[-PASS_LIMIT:], separators=(",", ":")).encode())
    except (OSError, ValueError):
        return False
    return True


def write_relay(run, reviewer, kind, by, authority):
    """Leave one pending relay receipt (four enum fields) for the metrics hook; True when written.

    `run` is the 32-hex id of the posting run (its body is post-<run>/body.md), so only the hook of the
    session whose command named that body claims it. Nothing is written without metrics consent. The
    hook turns it into one `relay` event of that session and deletes it; an unclaimed receipt goes with
    the markers after seven days. Raises ValueError for a run id, field or pair outside the schema.
    """
    import fnl_metrics as fm
    fields = {"reviewer": reviewer, "kind": kind, "by": by, "authority": authority}
    if (not isinstance(run, str) or re.fullmatch(r"[0-9a-f]{32}", run) is None
            or not all(check(fields[key]) for key, check in fm.SCHEMA["relay"].items())
            or not fm.valid_relay_pairs(fields)):
        raise ValueError("invalid relay receipt")
    if not fm.enabled():
        return False
    folder = fm.ensure_dir(fm.ensure_dir(fm.state_dir(), follow=True) / "markers")
    fm.atomic_write(folder / (run + ".relay"), json.dumps(fields))
    return True


def keep_route(args):
    """(agent, model, own install) of the top usable candidate, or (None, None, True) when there is none.

    Own means the coordinator's exact install, the one route_pick marks self: --coordinator-install, else the
    coordinator family's default install. Raises on any routing error, including an unknown coordinator family."""
    import route_pick
    result = route_pick.answer(None, args.level, dispatcher=args.coordinator, kind=args.kind)
    if result.state != "valid" or not result.survivors:
        return None, None, True
    agent, _listed = result.survivors[0]
    model = result.emitted[agent][0]
    own = result.coordinator
    if own is None:
        raise ValueError("coordinator")
    return agent, model, agent == (args.coordinator_install or own)


def exception_route(args):
    """Take one routing snapshot. Retest quota exclusions with fresh readings; ledger blocks still apply."""
    from collections import Counter
    from functools import cache
    import quota_probe
    import route_pick

    route_pick.legacy_kind(args.kind)  # validate the kind before reading routing state
    text = route_pick.host_text()
    quota, configured = route_pick.routing_evidence(text)
    source = route_pick.dm.load_source(text)
    repository = route_pick.repository(".")
    open_runs = cache(route_pick.dm.ledger_counts)

    def pick(lines):
        return route_pick.routed_pick(text, None, args.level, quota_lines=lines, configured=configured,
                                      kind=args.kind, source=source, open_runs=open_runs,
                                      repo=repository)

    result = pick(quota)
    if result.state != "valid":
        raise ValueError("routing unavailable")
    if result.survivors:
        agent = result.survivors[0][0]
        return agent, result.emitted[agent][0], (), ()

    now = quota_probe.now()
    fresh = []
    for line in quota:
        measured = quota_probe.READING.fullmatch(line)
        if not measured or now - quota_probe.timestamp(measured[3]) <= quota_probe.FRESH_EVIDENCE:
            fresh.append(line)
    stale = ()
    if len(fresh) != len(quota):
        def quota_drops(answer):
            return Counter(agent for agent, reason in answer.drops
                           if reason in ("out of quota", "below weekly floor"))

        current = pick(fresh)
        if current.state != "valid":
            raise ValueError("routing unavailable")
        stale = sorted({quota_probe._agent(route_pick.family(agent))
                        for agent in quota_drops(result) - quota_drops(current)})
    return None, None, result.drops, stale


def plugin_root():
    script = Path(__file__).resolve()
    return script.parents[3] if script.parents[2].name == "skills" else script.parents[1]


GATE_OWNER = ("A yes in chat does not open the gate. If the owner wants the host to do it, "
              "the owner types /delegate host and the task.")


def gate_handoff(kind):
    flags = {"implement": " --kind implement", "plan": " --kind implement --pick-kind plan"}.get(kind, "")
    return (f"Record the handoff with ledger.py start{flags} using the routed options "
            "(see ledger.py start --help for required fields), then give the delegate the work.")


def exception_command(parser, args):
    try:
        delegate = plugin_root() / "skills/delegate/scripts"
        if not (delegate / "route_pick.py").is_file():
            raise ValueError("route script missing")
        sys.path.insert(0, str(delegate))
        from auto_gate import BRANCH, bucket, issue_code
        if not gate_enabled() or not BRANCH.fullmatch(args.branch):
            raise ValueError("invalid gate or branch")
        branch = bucket(".", args.branch, symbolic=True)
        if branch is None:
            raise ValueError("invalid checkout")
        agent, model, drops, stale = exception_route(args)
        if agent:
            parser.exit(2, f"record: exception refused: the route picks {agent} {model}. "
                           f"{gate_handoff(args.kind)} {GATE_OWNER}\n")
        if stale:
            commands = "".join(f"quota_probe.py read --family {family}\n" for family in stale)
            parser.exit(2, "record: exception refused: refresh quota evidence and route again\n" + commands)
        code = issue_code(branch)
    except Exception:
        parser.exit(2, "record: exception refused: the checkout, gate or route is unavailable. "
                       "Run from the target checkout on a named branch with the auto gate enabled and a valid route.\n")
    print(code)
    for agent, reason in drops:
        print(f"drop {agent}: {reason}")


def delegation_mode():
    """The effective Delegation mode from mode.py beside this script; raises when it cannot be read."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
    from mode import effective
    return effective(keys=["delegation_mode"])["delegation_mode"]


def gate_enabled():
    """Whether the auto gate is on for the canonical mode, as auto_gate.py beside this script reads it.

    False when the installed gate or settings cannot be resolved."""
    try:
        sys.dont_write_bytecode = True
        import settings
        try:
            from auto_gate import enabled
        except ImportError:
            sys.path.insert(0, str(plugin_root() / "scripts"))
            from auto_gate import enabled
        snapshot = settings.load(canonical_only=True)
        return enabled(lambda **options: settings.delegation(snapshot, **options))
    except Exception:
        return False


def append_keep(args):
    """Append one keep line to the local ledger under its lock (delegate copy only; ImportError elsewhere)."""
    import ledger
    from auto_gate import bucket
    key = bucket(".", args.branch)
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    try:
        checkout_id = checkout_identity(".")
    except (OSError, ValueError, subprocess.SubprocessError):
        checkout_id = None
    record = {"event": "keep", "ts": ledger.now(), "project": ledger.this_project(), "kind": args.kind,
              "level": args.level, "tasks": args.tasks, "reason": args.reason, "route_by": args.route_by,
              **({"missing": args.missing} if args.missing else {}),
              "head": ledger.checkout_head("."), "branch": key.split("-")[1] if key else None,
              "checkout_id": checkout_id,
              "coord_session": (hashlib.sha256(session.encode("utf-8")).hexdigest()[:12]
                                if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session) else None)}
    if len(json.dumps(record, ensure_ascii=False).encode("utf-8")) >= 1024:
        raise ValueError("keep line too long")
    with ledger.finish_lock():
        ledger.append(record)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    router = sub.add_parser("router", help="print the depth receipt")
    router.add_argument("--depth", required=True, choices=DEPTHS)
    router.add_argument("--trigger", required=True, choices=TRIGGERS)
    task = sub.add_parser("task", help="print the task receipt", allow_abbrev=False)
    task.add_argument("--id", required=True, type=task_id)
    keep = sub.add_parser("keep", help="print the keep receipt", allow_abbrev=False)  # the hook reads full flag names
    keep.add_argument("--tasks", required=True, type=task_count, help="how many tasks you kept for this reason")
    keep.add_argument("--reason", required=True, choices=REASONS)
    keep.add_argument("--route-by", default="table", choices=ROUTE_BY)
    keep.add_argument("--kind", default="implement", choices=KEEP_KINDS, help="the route_pick.py kind of the kept work")
    keep.add_argument("--level", required=True, type=int, choices=range(1, 6), help="the work's level, as for route_pick.py")
    keep.add_argument("--coordinator", help="your family; default: the one recorded on this machine")
    keep.add_argument("--coordinator-install", metavar="LABEL",
                      help="your exact install, as for route_pick.py; default: your family's default install")
    keep.add_argument("--missing", choices=MISSING,
                      help="with needs-context only: what is missing and why a brief cannot carry it")
    keep.add_argument("--branch", help="the branch the kept work will create; default: the branch of this checkout; "
                                       "only its digest is stored")
    exception = sub.add_parser("exception", help="check the route before asking for a host role exception",
                               allow_abbrev=False)
    exception.add_argument("--branch", required=True)
    exception.add_argument("--kind", required=True)
    exception.add_argument("--level", required=True, type=int, choices=range(1, 6))
    judge = sub.add_parser("judge", help="print the judge receipt", allow_abbrev=False)
    judge.add_argument("--site", required=True, choices=JUDGE_SITES)
    judge.add_argument("--grader", required=True, choices=JUDGE_GRADERS)
    judge.add_argument("--result", required=True, choices=JUDGE_RESULTS)
    judge.add_argument("--followed", required=True, choices=JUDGE_FOLLOWED)
    verify = sub.add_parser("verify", help="write a local verification receipt", allow_abbrev=False)
    verify.add_argument("--id", required=True)
    verify.add_argument("--head", required=True)
    verify.add_argument("--tests", required=True, choices=("passed", "failed", "not-run"))
    verify.add_argument("--mechanical", required=True, choices=("passed", "failed"))
    verify.add_argument("--criteria-file", required=True, help="JSON metadata, never criterion text")
    verify.add_argument("--checkout", default=".")
    verify.add_argument("--evidence-id", help="optional SHA-256 of the private host request packet")
    args = parser.parse_args()
    if args.command == "verify":
        try:
            with open(args.criteria_file, "rb") as stream:
                raw = stream.read(65537)
            if len(raw) > 65536:
                raise ValueError("criteria too large")
            write_verification(args.id, args.head, args.tests, args.mechanical,
                               json.loads(raw), args.checkout, args.evidence_id)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            parser.exit(2, "record: verification refused\n")
        print("verify receipt: recorded")
        return
    if args.command == "router":
        print("router receipt: depth=%s trigger=%s" % (args.depth, args.trigger))
        try:
            auto = delegation_mode() == "auto"
        except Exception:
            auto = False  # the receipt line alone, as before
        if auto:
            print(AUTO_ROUTER_LINE)
        return
    if args.command == "task":
        print("task receipt: id=%s" % args.id)
        return
    if args.command == "judge":
        if ((args.grader == "agent" and args.result != "validated")
                or (args.followed != "na" and (args.grader != "judge" or args.result != "validated"))):
            parser.error("invalid judge field pair")
        print("judge receipt: site=%s grader=%s result=%s followed=%s" %
              (args.site, args.grader, args.result, args.followed))
        return
    if args.command == "exception":
        exception_command(parser, args)
        return
    gate_on = gate_enabled()
    if (gate_on and args.kind in ("implement", "plan")
            and args.reason in ("needs-context", "brief-costs-more", "hard-grade", "no-delegate")):
        parser.exit(2, f"record: keep refused: {gate_handoff(args.kind)} If no agent is usable, run record.py exception "
                       f"with --branch, --kind and --level. {GATE_OWNER}\n")
    if (args.reason == "needs-context") != (args.missing is not None):
        parser.exit(2, "record: keep refused: --reason needs-context requires --missing %s, and --missing needs "
                       "that reason\n" % "|".join(MISSING))
    try:
        from auto_gate import BRANCH
    except ImportError:
        BRANCH = None
    if args.branch is not None and BRANCH is not None and not BRANCH.fullmatch(args.branch):
        parser.exit(2, "record: keep refused: --branch must be a branch name\n")
    try:
        route = keep_route(args)
    except Exception:
        route = None
        print("record: keep route unavailable; recorded without the route check", file=sys.stderr)
    if route is not None:
        agent, model, own = route
        small = args.reason == "brief-costs-more" and args.tasks == 1 and args.level == 1  # decision D3
        if (agent and not own and args.reason not in OVERRIDE_REASONS and not small) or (
                agent and not own and args.reason == "user-choice" and args.route_by != "user"):
            if gate_on and args.kind in ("implement", "plan"):
                parser.exit(2, f"record: keep refused: the route picks {agent} {model}. "
                               f"{gate_handoff(args.kind)} {GATE_OWNER}\n")
            parser.exit(2, "record: keep refused: the route picks %s %s; hand off, or keep with needs-context, "
                           "never-delegated or user-choice --route-by user\n" % (agent, model))
        if agent and not own and args.tasks > 1 and not (args.reason == "user-choice" and args.route_by == "user"):
            try:
                auto = gate_on or delegation_mode() == "auto"
            except Exception:
                auto = gate_on
            if auto:
                if gate_on and args.kind in ("implement", "plan"):
                    parser.exit(2, "record: keep refused: under Delegation mode auto the route picks another install. "
                                   f"Keep at most one task. {gate_handoff(args.kind)} {GATE_OWNER}\n")
                parser.exit(2, "record: keep refused: under Delegation mode auto the route picks another install, "
                               "so keep at most one task; dispatch the others with ledger.py start\n")
        print("keep route: %s %s" % (agent, model) if agent else "keep route: none")
    # The keep line comes first: without it there is no decision and no receipt.
    recorded = False
    try:
        append_keep(args)
        recorded = True
    except ImportError:
        pass  # another copy: the routing warning already said the keep was not routed
    except (Exception, SystemExit):
        parser.exit(1, "record: keep refused: the keep line could not be written to the ledger\n")
    try:
        from auto_gate import bucket, write_decision
        if gate_on and recorded:
            key = bucket(".", args.branch)
            if key:
                write_decision(key, "keep")
    except Exception:
        pass  # gate state must never change this command's output or exit code
    print("keep receipt: tasks=%d reason=%s route_by=%s" % (args.tasks, args.reason, args.route_by))


if __name__ == "__main__":
    main()
