#!/usr/bin/env python3
"""Append-only dispatch ledger for the delegation skills.

Each dispatch writes a `start` line and later a `finish` line to a JSONL file
in the resolved data root. Environment variables cannot redirect the ledger.
"""

import argparse
import codecs
from contextlib import ExitStack, contextmanager, nullcontext, redirect_stderr
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import stat
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
from run_names import run_label, run_slug

KINDS = ["implement", "review", "advise", "committee"]
GRADES = ["easy", "medium", "hard", "very-hard", "ultra-hard"]
AGENTS = ["claude", "claude-session", "codex", "antigravity", "zcode", "subagent"]
COORDINATORS = ["claude", "codex", "antigravity", "zcode"]
ROUTE_BY = ["table", "judge", "user"]
REASONS = ["routing", "fallback-quota", "fallback-failure", "user-choice"]
OUTCOMES = [
    "accepted", "rejected", "timeout", "stalled", "error",
    "blocked", "needs-permission", "quota", "cancelled",
    # Not run yet: an agybird desktop `blocked` envelope sent nothing (docs/specs/antigravity-desktop.md).
    "deferred",
]
TESTS = ["passed", "failed", "not-run"]
# Closed lists of docs/specs/ledger-evidence.md: why a run was accepted without a receipt, and why one failed.
UNVERIFIED_CAUSES = ("nothing-to-test", "checks-elsewhere", "cannot-run-here", "receipt-refused")
CAUSES = ("login", "sandbox", "permission", "launch", "brief", "wrong-result", "tests-failed", "out-of-scope",
          "environment", "other")
CAUSE_OUTCOMES = ("blocked", "error", "rejected", "needs-permission")
BLOCKED_BY = ("login", "sandbox")  # the two causes that keep a blocked install out of routing for a while
# Same closed lists as the assignment matrix (assignments.py); local ledger only.
WORK_TYPES = ["frontend", "design", "video", "three-d", "image-generation", "transcription"]
INSTALL = re.compile(r"claude|codex|antigravity|zcode|claude[a-z0-9]{1,24}|codex(?!default$)[a-z0-9]{1,20}|zcode[a-z0-9]{1,24}")
# Keys open and summary read from each kind of line.
REQUIRED = {
    "start": {"id", "ts", "project", "task", "kind", "grade", "agent", "model", "reason"},
    "finish": {"id", "ts", "outcome", "rework_rounds"},
}
# The dispatch wrapper's `ended` line: the run's process exited with this code. It is not a finish.
ENDED = {"id", "ts", "exit"}
# A `bind-head` line: a session bound the head it committed to its family (docs/specs/routing-resolver.md decision 7).
# It is no dispatch: load() skips it, and review_route.author_families reads it.
BIND = {"ts", "head", "agent"}
# A `keep` line: an allowed `record.py keep` (docs/specs/route-evidence.md part B). It is no dispatch: load() skips it.
KEEP = {"ts", "project", "kind", "level", "tasks", "reason", "route_by", "head", "branch"}
# The routing kinds `--pick-kind` names (route_pick.py `--kind`), and the defaults per ledger kind.
PICK_KINDS = ["implement", "code-review", "security-review", "docs-review", "ui-review", "advisor", "plan",
              "mechanical", "base-merge", "advisor.choose"]
PICK_DEFAULT = {"implement": "implement", "advise": "advisor", "committee": "advisor", "review": "code-review"}
FAMILIES = ["claude", "codex", "antigravity", "zcode"]
# A posted review comment, checked by pattern only and never fetched.
REVIEW_URL = re.compile(r"https://github\.com/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/pull/[1-9][0-9]{0,9}"
                        r"#issuecomment-[1-9][0-9]{0,19}")
# Away-decision lines (docs/specs/away-decisions.md): load() skips them silently, load_away() returns them.
AWAY_EVENTS = {
    "decision": {"id", "ts", "lease_start", "rung", "settled"},
    "question_denied": {"ts", "lease_start"},
    "decision_review": {"id", "ts", "verdict"},
}
# The effort a dispatch ran at: the third word of the route_pick.py pick line (docs/specs/dashboard-metrics.md).
EFFORTS = ("low", "medium", "high", "xhigh", "max", "planner", "app", "none")
EFFORT_RANK = {"low": 1, "medium": 2, "high": 3, "xhigh": 4, "max": 5}
# docs/specs/decision-matrix.md part E1: the implementation shapes, and the row key each other pick kind maps to.
SHAPES = ("mechanical", "feature", "fix", "migrate", "design")
PICK_ROWS = {"code-review": "review.code", "security-review": "review.security", "docs-review": "review.docs",
             "ui-review": "review.ui", "advisor": "advisor", "plan": "plan",
             "mechanical": "mechanical", "advisor.choose": "advisor.choose"}
# A resolver step id as `resolve` prints it (`step=<phase>.c<i>.m<j>.e<k>`, part D5), and the committee seats.
STEP = re.compile(r"(?:plan|run|check)\.c[0-9]{1,3}\.m[0-9]{1,3}\.e[0-9]{1,3}")
SEATS = ("coordinator", "other", "third")
# Part E9: the bounded id type of every evidence surface, and the wider gateway id that travels only as an argument.
EVIDENCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
GATEWAY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}")


def ledger_path():
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    return root / "ledger.jsonl"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def append(record):
    with dr.data_folder(create=True) as folder:
        fd = os.open("ledger.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=folder)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            import stat
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise ValueError("unsafe ledger")
            if info.st_mode & 0o077:  # a legacy ledger others can read never receives private quota readings
                record = {k: v for k, v in record.items() if k not in ("quota_start", "quota_finish")}
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    if record.get("event") == "finish":
        try:
            from auto_gate import close_run
            close_run(record["id"])
        except Exception:
            pass  # the finish line is authoritative for the ledger


FINISH_LOCK = "state/ledger-finish"
LOCK_WAIT = 30  # seconds a finish waits for another writer before it gives up without recording


@contextmanager
def finish_lock():
    """Every finish writer holds this lock from its open-state check to its append, so two writers never both close one record."""
    with dr.data_folder(FINISH_LOCK, create=True, private=True) as folder:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    sys.exit("ledger: another finish is still writing; nothing recorded, retry")
                time.sleep(0.1)
        yield


def read_lines():
    # Records are written with ensure_ascii=False, so a label may hold U+2028 or U+0085: split on "\n" only.
    try:
        text = dr.read_data("ledger.jsonl", 16 * 1024 * 1024).decode("utf-8")
    except FileNotFoundError:
        return []
    return [line for line in text.split("\n") if line]


def load_away():
    """The decision, question_denied and decision_review lines, in file order; anything else is skipped silently."""
    records = []
    for line in read_lines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        required = AWAY_EVENTS.get(rec.get("event")) if isinstance(rec, dict) else None
        if required and required <= rec.keys():
            records.append(rec)
    return records


def valid_ended(rec):
    code = rec.get("exit")
    valid_exit = code in ("load_guard", "hard_cap") or (type(code) is int and -255 <= code <= 255)
    return ENDED <= rec.keys() and isinstance(rec["id"], str) and valid_exit


def load(ended=None):
    """The `start` and `finish` maps by id; `ended` lines fill the `ended` dict when one is passed, else are skipped."""
    lines = read_lines()
    starts, finishes = {}, {}
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            rec = None
        if isinstance(rec, dict) and rec.get("event") in AWAY_EVENTS:
            continue  # away lines are read by load_away(), never reported as malformed
        if isinstance(rec, dict) and rec.get("event") == "bind" and BIND <= rec.keys():
            continue  # a head binding, read by review routing; it opens and closes nothing
        if isinstance(rec, dict) and rec.get("event") == "keep" and KEEP <= rec.keys():
            continue  # a keep line, read by the merge check's route evidence note; it opens and closes nothing
        if isinstance(rec, dict) and rec.get("event") == "ended" and valid_ended(rec):
            if ended is not None:
                ended[rec["id"]] = rec
            continue  # the run's process exited; its outcome is still open
        required = REQUIRED.get(rec.get("event")) if isinstance(rec, dict) else None
        if not required or not required <= rec.keys():
            print(f"ledger: skipping malformed line {n}", file=sys.stderr)
            continue
        target = starts if rec["event"] == "start" else finishes
        target[rec.get("id")] = rec
    return starts, finishes


def run_log_stem(checkout, dispatch_id, slug):
    """`<main checkout>/.finolabs/logs/<id>-<slug>`, or None when no main checkout resolves.

    A checkout that does not exist yet (a handoff can precede `git worktree add`) resolves from its nearest existing
    parent folder, only when that folder belongs to the repository this command runs in."""
    try:
        from log_scan import main_run_log_folder
        base = Path(os.path.abspath(checkout))
        future = not os.path.lexists(base)
        while not os.path.lexists(base):
            base = base.parent
        folder = main_run_log_folder(base)
        if future and folder != main_run_log_folder():
            return None
    except Exception:
        return None
    return None if folder is None else folder / f"{dispatch_id}-{slug}"


def prepared_log_stem(stem):
    """(`stem` or None, its folder or None, a warning or None). The folder is created when absent and must pass the
    wrapper's checks. One that is open to other users keeps its mode, and stays named so that the launch works after
    the printed command."""
    if stem is not None:
        import log_scan
        try:
            with log_scan.folder_descriptor(stem.parent):
                return stem, stem.parent, None
        except log_scan.FolderRefused:
            from shlex import quote
            return None, stem.parent, ("ledger: the run-log folder is open to other users, so --save-log "
                                       "refuses it; before the launch run: chmod 700 " + quote(str(stem.parent)))
        except Exception:
            pass
    return None, None, ("ledger: no private run-log folder for this checkout (it needs this repository's main "
                        "checkout); launch this run without --save-log")


def run_log_names_migrated():
    """True when the canonical host config records `- Run log names: migrated (YYYY-MM-DD)` under `## Dispatch marker`."""
    try:
        text = dr.read_data("host.md").decode("utf-8")
    except Exception:
        return False
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        elif section == "Dispatch marker" and re.fullmatch(
                r"- Run log names: migrated \([0-9]{4}-[0-9]{2}-[0-9]{2}\)", line.strip()):
            return True
    return False


def install_name(value):
    if not INSTALL.fullmatch(value):
        raise argparse.ArgumentTypeError("invalid install name")
    return value


def model_id(value):
    if not EVIDENCE_ID.fullmatch(value):
        raise argparse.ArgumentTypeError("invalid model id")
    return value


def step_id(value):
    if not STEP.fullmatch(value):
        raise argparse.ArgumentTypeError("invalid step id")
    return value


def wide_model_id(value):
    """A model id as the coordinator passes it: a gateway id may be wider (part E9); it is never stored as given."""
    if not GATEWAY_ID.fullmatch(value):
        raise argparse.ArgumentTypeError("invalid model id")
    return value


def opaque_model(install, model):
    """Part E9: the stable key that stands for a gateway id on every evidence surface; it ranks as unknown."""
    return f"gw-{install}-{hashlib.sha256(model.encode()).hexdigest()[:12]}"


def row_key(pick_kind, ledger_kind, shape):
    """The decision-matrix row a dispatch ran for, or None for a pick kind without one (base-merge)."""
    if pick_kind == "implement":
        return f"implement.{shape or 'feature'}"
    if ledger_kind == "committee" and pick_kind == "advisor":
        return "committee"
    return PICK_ROWS.get(pick_kind)


def resolver_fields(args, pick_kind, runner, text, source, repo=None, selected=None):
    """(fields, stored model) from the resolver (docs/specs/decision-matrix.md part G2): the row key, the shape, the
    rank of (install, model, effort) in the row's configured list (`decision_matrix.py rank`), the quota family and
    the family of the requested model (part E8); a gateway install's id is stored as its opaque key (part E9). The
    requested model is never evidence of what ran: `finish` fixes that. `text` and `source` are the snapshot the
    routing answer came from, so the rank is taken on the same rows (and the same project override)."""
    import decision_matrix as dm
    gateway = source.state == "matrix" and dm.gateway(source.data, runner)
    model = args.model
    if not gateway and not EVIDENCE_ID.fullmatch(model):
        sys.exit("ledger: refused: invalid model id")
    quota = dm.family_of(runner)
    fields = {"quota": quota, "family": dm.model_family(quota, model, gateway)}
    if gateway:
        fields["gateway"] = True
        if dm.local_gateway(source.data, runner):
            fields["local"] = True
    if args.shape is not None and pick_kind != "implement":
        sys.exit("ledger: refused: --shape applies to implementation picks only")
    if pick_kind == "implement":
        fields["shape"] = args.shape or "feature"
    row = row_key(pick_kind, args.kind, args.shape)
    if row is not None:
        ctx = dm.Context(text, source.data, source.state, args.coordinator)
        if repo is not None and source.state == "matrix":
            ctx.override, _ = dm.read_override(repo, source.data, text)
        # A review borrowed from the nearest approved level ranks at the level it selected.
        position, _ = dm.rank_of(ctx, source, row, selected or args.level, runner, model, args.effort or "")
        fields.update(row=row, row_rank=position)
    return fields, opaque_model(runner, model) if gateway else model


def comment_number(value):
    if not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise argparse.ArgumentTypeError("a positive number")
    return int(value)


def repository_name(value):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", value):
        raise argparse.ArgumentTypeError("owner/name")
    return value


def author_list(value):
    families = value.split(",")
    if not all(family in FAMILIES for family in families):
        raise argparse.ArgumentTypeError("a comma-separated list of " + ", ".join(FAMILIES))
    return families


def review_kind_arg(value):
    """`--review-kind`: one kind, `both` or a comma list (`review_pr.review_kinds`), kept as given."""
    import review_pr
    try:
        review_pr.review_kinds(value)
    except ValueError:
        raise argparse.ArgumentTypeError("one of code, security, docs or ui, both, or a comma list of code, "
                                         "security and docs") from None
    return value


def review_pick(args, family, runner, text, source, repo, open_runs, lines, configured):
    """Resolve the requested review first, then rank the install for its effective kind, every step on the one
    resolver source the standalone router reads (`text`, `source`) and this start's one set of quota replies."""
    import review_route
    import route_pick
    import review_pr
    requested = args.review_kind
    kinds = review_pr.review_kinds(requested)
    authors = args.author
    # --author-model ranks the author family whose model id it is; another author family's rank stays unknown.
    ranks = {author: (rank, True) for author in authors
             if (rank := review_route.model_rank(author, args.author_model))}
    if args.exception is not None:
        # An owner exception replaces the route for its kind, head and family only (docs/specs/review-scope.md D1).
        exception_check(args, family, requested)
        excluded = [author for author in authors if author != family]
        if len(authors) == 1:
            excluded = excluded[0] if excluded else None
        return route_pick.pick(text, None, args.level, author=excluded, quota_lines=lines, dispatcher=args.coordinator,
                               kind=requested + "-review", retry=args.retry, author_model=args.author_model,
                               configured=configured, source=source, open_runs=open_runs, repo=repo), None
    if source.state == "matrix" and args.retry:
        sys.exit("ledger: refused: " + route_pick.RETRY_FROM)
    # The router's one answer for this dispatcher: the family, the kind whose route it took and the level it selected
    # (code review B1 of PR 529; review-merge-throughput.md B); nothing below derives them again, and the pick below
    # resolves that kind at that level for the same dispatcher.
    answer = {}
    rows = review_route.resolve_reviews(authors, text, lines, kinds=kinds, level=args.level, ranks=ranks,
                                        dispatcher=args.coordinator, configured=configured, source=source,
                                        open_runs=open_runs, answer=answer, retry=args.retry)
    # One dispatch carries several kinds only where the route shares it (docs/specs/review-scope.md I6); it runs and is
    # recorded against the lead kind's route.
    lead = review_route.lead_kind(kinds)
    assignment = rows[kinds.index(lead)]
    if len(kinds) > 1 and not all(row.group == kinds for row in rows):
        sys.exit("ledger: refused: " + " and ".join(kinds) + " need separate review dispatches")
    if (args.agent == "subagent") != (assignment.reason == review_route.HOST_SUBAGENT):
        sys.exit("ledger: refused: dispatch the transport assigned by review_route.py")
    if assignment.family != family:
        sys.exit(f"ledger: refused: review_route.py assigned this review to {assignment.family}")
    kind = answer["effective"][lead] + "-review"
    if args.pick_kind and args.pick_kind != kind:
        sys.exit(f"ledger: refused: the routed pick kind is {kind}")
    if (args.selected_level or args.level) != assignment.selected:
        sys.exit("ledger: refused: use the current --selected-level from review_route.py")
    if assignment.run:
        if (runner, args.model) != (assignment.run.agent, assignment.run.model):
            which = "higher-model " if assignment.reason == "assigned-higher-model" else ""
            sys.exit(f"ledger: refused: install or model differs from the assigned {which}review; "
                     f"rerun ledger.py start with --install {assignment.run.agent} --model {assignment.run.model}")
        if args.effort is not None and args.effort != assignment.run.effort:
            sys.exit(f"ledger: refused: effort not listed for {runner}")
        args.effort = assignment.run.effort
    if args.agent == "subagent":
        return None, assignment
    # Only the review router can authorize an author's own family. An independent cell keeps every author excluded;
    # the resolver has already checked the exact selected entry.
    excluded = list(authors) if assignment.cell else [author for author in authors if author != family]
    if len(authors) == 1:
        excluded = excluded[0] if excluded else None
    result = route_pick.pick(text, None, assignment.selected, author=excluded, quota_lines=lines,
                             dispatcher=args.coordinator, kind=kind, retry=args.retry, author_model=args.author_model,
                             configured=configured, source=source, open_runs=open_runs, repo=repo,
                             retry_from=args.retry_from, independent=assignment.borrowed)
    if assignment.cell:
        result = route_pick.review_result(assignment, result)
    return result, assignment

def answer_entry(args, result, runner):
    """(the entry of the resolver's one answer this start dispatches, None) or (None, refusal), in a confirmed matrix
    (code review B2 and B8 of PR 529): the tuple must equal one entry of `result.entries` (`decision_matrix.answer`:
    the first answer, or with `--retry-from` its next step), with the effort it printed, and the `--step` and `--seat`
    given. A tuple that several entries of different steps or seats hold (a level-5 plan and run on one tuple, two
    committee seats) needs `--step` or `--seat` to say which."""
    same = [e for e in result.entries if (e.install, e.model) == (runner, args.model)]
    if args.effort is None:
        return None, "a confirmed matrix needs the printed --effort"
    found = [e for e in same if e.effort == args.effort]
    if not found:
        return None, f"effort not listed for {runner}"
    found = [e for e in found if (args.step is None or e.step == args.step)
             and (args.seat is None or e.seat == args.seat)]
    if not found:
        return None, "step or seat not in the routing answer"
    if len({(e.step, e.seat) for e in found}) > 1:
        return None, "the tuple is several entries of the routing answer; give --step or --seat"
    return found[0], None


def exception_check(args, family, requested):
    """Refuse unless comment `args.exception` is a counted owner exception on the pull request (written by the login the
    user's own host CLI reports) for this review kind, the pull request's current head and this family,
    an author family included (Q7, owner decision 10/12/2026; docs/specs/review-scope.md D1 rules 2 and 3)."""
    import review_pr
    try:
        pr = review_pr.read_pull_request(str(args.pr), args.repo, "comments,headRefOid", review_pr.gh)
        review_pr.check_review_pages(pr.get("comments"))
        granted = review_pr.counted_exceptions(pr.get("comments")).get(args.exception)
        head = pr.get("headRefOid")
    except (review_pr.Unknown, ValueError, TypeError, AttributeError):
        sys.exit("ledger: refused: the pull request or the host CLI's login could not be read")
    if granted is None:
        sys.exit(f"ledger: refused: comment {args.exception} is no owner exception by the host CLI's login")
    kind, at, named = granted
    if kind != requested or at != head or named != family:
        sys.exit(f"ledger: refused: exception {args.exception} names kind {kind}, head {at[:12]} and family {named}")


def start_family(args):
    if args.agent == "subagent" and args.kind == "review":
        return args.coordinator
    return "claude" if args.agent in ("claude-session", "subagent") else args.agent


def pick_fields(args):
    """Enforce the routing answer before writing a start (routing-resolver.md decision 11)."""
    fields = {"level": args.level}
    fields.update({k: v for k, v in (("install", args.install), ("work_type", args.work_type)) if v is not None})
    kind = args.pick_kind or PICK_DEFAULT[args.kind]
    # One value per author family, de-duplicated, in family order; a single --author keeps today's string field.
    args.author = [f for f in FAMILIES if f in (args.author or ())]
    if kind == "base-merge":
        if args.kind != "implement":
            sys.exit("ledger: refused: base-merge requires --kind implement")
        if not args.author:
            sys.exit("ledger: refused: base-merge requires --author")
        if len(args.author) != 1:
            sys.exit("ledger: refused: base-merge requires a single author family")
    if args.exception is not None and (args.kind != "review" or args.review_kind is None or "," in args.review_kind
                                       or args.review_kind == "both"
                                       or args.pr is None or args.repo is None):
        sys.exit("ledger: refused: --exception needs --kind review, one --review-kind, --pr and --repo")
    if (args.pr is not None or args.repo is not None) and args.exception is None:
        sys.exit("ledger: refused: --pr and --repo go with --exception")
    if args.kind == "review":
        if not args.author:
            sys.exit("ledger: refused: a review requires --author")
        if args.work_type:
            sys.exit("ledger: refused: --work-type does not apply to reviews")
        if not args.review_kind:
            sys.exit("ledger: refused: a review requires --review-kind (code, security, docs, ui, both or a list)")
        # The kinds this dispatch was routed for: post_review.py and merge_check.py count its markers for these only
        # (docs/specs/review-scope.md I6).
        import review_pr
        fields["review_kinds"] = list(review_pr.review_kinds(args.review_kind))
    elif args.selected_level is not None:
        sys.exit("ledger: refused: --selected-level requires --kind review")
    elif args.review_kind:
        sys.exit("ledger: refused: --review-kind requires --kind review")
    family = start_family(args)
    runner = args.install or family
    quota_exception = getattr(args, "quota_exception", None)
    if quota_exception is not None:
        import route_pick
        if quota_exception != runner:
            sys.exit("ledger: refused: --quota-exception must name this dispatch's install")
        if args.route_by != "user" or args.reason != "user-choice":
            sys.exit("ledger: refused: --quota-exception needs --route-by user --reason user-choice")
        if args.kind == "review":
            sys.exit("ledger: refused: --quota-exception does not apply to reviews")
        try:
            route_pick.validate_quota_exception(quota_exception, route_pick.legacy_kind(kind))
        except route_pick.QuotaExceptionRefused as error:
            sys.exit(f"ledger: refused: {error}")
    author = args.author[0] if args.author else None
    query = {"kind": kind, "work_type": args.work_type, "level": args.level, "author": author,
             **({"authors": args.author} if len(args.author) > 1 else {}),
             "coordinator": args.coordinator, "retry": bool(args.retry or args.retry_from),
             **({"author_model": args.author_model} if args.author_model else {})}
    # The resolver row this start is checked against: a committee seat is the `committee` row's, and advice in choose
    # mode the `advisor.choose` row's (code review B8 of PR 529); the legacy reader answers both as `advisor`.
    routed = "committee" if args.kind == "committee" and kind == "advisor" else kind
    if args.seat is not None and routed != "committee":
        sys.exit("ledger: refused: --seat applies to committee starts only")
    first = selected = None
    try:
        from functools import cache
        import decision_matrix as dm
        import route_pick
        # One resolver snapshot for the routing answer, the review route and the recorded rank (part G2).
        text = route_pick.host_text()
        source = dm.load_source(text)
        repo = route_pick.repository(args.checkout)
        authors = author if len(args.author) == 1 else args.author or None
        if args.kind == "review":
            import review_route
            installs = review_route.quota_installs(text, source)
        elif args.retry_from:
            installs = dm.recorded_installs(text, source)
        else:
            installs = route_pick.quota_candidates(text, args.work_type, args.level, dict(
                kind=routed, shape=args.shape if kind == "implement" else None, source=source, author=authors,
                retry=bool(args.retry), dispatcher=args.coordinator, repo=repo, ui=False))
        # The coordinator's own installs are asked beside them for the low-quota notice.
        lines, configured = dm.live_quota([runner, *installs], (args.coordinator or "claude",), args.named)
        unread = dm.unread_drop(lines, runner)
        if unread:
            sys.exit(f"ledger: refused: {runner}: {unread}; start again to ask again")
        local = dm.local_gateway(source.data, runner)

        @cache
        def open_runs():
            counts = dm.ledger_counts()
            # Check this install's slot under the writer lock, with the same ledger read used for the append.
            if local:
                counts.pop(runner, None)
            return counts

        if args.kind == "review":
            result, assignment = review_pick(args, family, runner, text, source, repo, open_runs, lines,
                                             configured)
            if args.agent == "subagent":
                query.update(kind=assignment.effective + "-review", review_kind=args.review_kind,
                             requested_level=args.level, selected_level=assignment.selected, nearest_level=False,
                             route_reason=assignment.reason, selected_effort=assignment.run.effort)
                return {**fields, "pick_query": query, "install": runner, "quota": family, "family": family,
                        **({"gateway": True} if dm.gateway(source.data, runner) else {}),
                        **({"local": True} if local else {})}, None
            query.update(kind=result.kind, review_kind=args.review_kind)
            if assignment is not None:
                selected = assignment.selected
                query.update(requested_level=args.level, selected_level=selected, nearest_level=assignment.borrowed,
                             route_reason=assignment.reason)
                if assignment.run:
                    query["selected_effort"] = assignment.run.effort
        else:
            result = route_pick.pick(text, args.work_type, args.level, author=authors,
                                     quota_lines=lines, configured=configured, dispatcher=args.coordinator, kind=routed,
                                     retry=bool(args.retry), author_model=args.author_model,
                                     shape=args.shape if kind == "implement" else None, source=source,
                                     open_runs=open_runs, repo=repo, retry_from=args.retry_from,
                                     lease_hosts=None if args.lease_hosts is None else
                                     {h for h in args.lease_hosts.split(",") if h}, named=args.named, third=args.third,
                                     quota_exception=quota_exception)
        if result.state == "invalid":
            sys.exit("ledger: refused: invalid assignment matrix; repair it through setup")
        # Part E7: with neither file nor section, the start keeps today's behavior (decision B11): the defaults
        # answer the router, and nothing is enforced here. Base merges keep the legacy reader in every state.
        unenforced = source.state == "none" and kind != "base-merge" and quota_exception is None
        if result.state == "noroute" and not unenforced:
            sys.exit(f"ledger: refused: no route; {result.note}")
        if kind == "base-merge" and result.state == "absent":
            sys.exit("ledger: refused: base-merge requires an assignment matrix")
        first = route_pick.lines(result)[0]
        if result.survivors:
            first = " ".join(first.split()[:2])
        # Under an owner exception the named family reviews whatever its quota reading says.
        ranked = None if unenforced or args.exception is not None else route_pick.rank(result, runner, args.model)
        fields["pick_result"] = [agent for agent, _ in result.survivors][:route_pick.MAX_LINES]
        same_family = route_pick.family(runner) == family
    except Exception:
        router = "review_route.py" if args.kind == "review" else "route_pick.py"
        retry = f"route: {first}" if first else f"rerun {router} before dispatching"
        sys.exit(f"ledger: refused: routing query failed; {retry}")
    if not same_family:
        sys.exit(f"ledger: refused: install belongs to a different agent family; route: {first}")
    fields["pick_query"] = query
    try:
        found, stored = resolver_fields(args, query["kind"], runner, text, source, repo, selected=selected)
    except Exception:
        sys.exit(f"ledger: refused: decision matrix query failed; route: {first}")
    fields.update(found)
    if args.exception is not None:
        fields["exception"] = args.exception
    if ranked is None:
        args.model = stored
        return fields, None
    rank, reason = ranked
    if rank == 0:
        sys.exit(f"ledger: refused: {reason}; route: {first}")
    # The effort is checked against the routed tuple where the resolver states it: base merges, and a confirmed
    # matrix's line (its effort is part of the cell); the legacy reader keeps today's answers (decision B11). In a
    # confirmed matrix the whole tuple must be one entry of the resolver's answer, whose phase, step and seat the
    # start records (code review B2 and B8 of PR 529).
    if kind == "base-merge" and args.effort is not None and args.effort != result.emitted[runner][1]:
        sys.exit(f"ledger: refused: effort not listed for {runner}; route: {first}")
    if source.state == "matrix" and kind != "base-merge":
        entry, refusal = answer_entry(args, result, runner)
        if refusal:
            sys.exit(f"ledger: refused: {refusal}; route: {first}")
        fields.update({"phase": entry.phase, "step": entry.step, **({"seat": entry.seat} if entry.seat else {})})
    # The routing answer uses the raw gateway id. Store the opaque key only after matching the tuple.
    args.model = stored
    fields["pick_rank"] = rank
    return fields, f"off the preferred order: rank {rank}" if rank > 1 else None


ID_TRIES = 64


def new_id(starts):
    """A dispatch id no start line holds yet. The format stays `d<date>-<time>-<4 hex>`, which checks, record and
    afk validate; the check against the ledger, under the finish lock, is what makes it unique."""
    for _ in range(ID_TRIES):
        candidate = datetime.now().strftime("d%Y%m%d-%H%M%S-") + secrets.token_hex(2)
        if candidate not in starts:
            return candidate
    raise ValueError("could not pick an unused dispatch id; retry")


def label_warnings(args):
    """Warn when the label differs from the project that status resolves."""
    warnings = []
    project = this_project(args.checkout)
    if project is not None and args.project != project:
        warnings.append(f"ledger: warning: project label differs from this repository's ledger project ({project})")
    return warnings


def cmd_start(args):
    if getattr(args, "quota_exception", None) is not None:
        with finish_lock():
            start_dispatch(args, quota_exception=args.quota_exception)
    else:
        start_dispatch(args)


def default_checkout(args):
    """The current folder when `--checkout` is absent. With `--branch` it must be on that branch: the start binds the
    receipt to this checkout, and work on another branch happens in another one."""
    if args.kind == "implement" and args.branch is not None:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from auto_gate import checkout
            found = checkout(".")
        except ImportError:
            found = None
        if found is not None and found.ref != "refs/heads/" + args.branch:
            sys.exit("ledger: refused: the current checkout is not on the branch --branch names; add --checkout <path> "
                     "with the worktree of this dispatch (it may not exist yet), or --checkout . for this one")
    return "."


def check_local_gateway_slot(install, starts, finishes):
    from parallel_slots import _stale
    current = datetime.now(timezone.utc)
    for ident, start in starts.items():
        if start.get("install") == install and ident not in finishes and not _stale(start, current):
            dispatch = ident if isinstance(ident, str) and SAFE_ID.fullmatch(ident) else "unknown"
            sys.exit(f"ledger: refused: local gateway install {install} has an open dispatch {dispatch}")


USUAL_RUNS, USUAL_DAYS = 20, 30


def usual_time(starts, finishes, ended, kind, level, budget):
    """The line that sets a budget beside the measured time of accepted runs of this kind and level, from start to
    `ended` in the last 30 days, or None with fewer than 20 of them. It never changes or refuses the budget."""
    oldest = datetime.now(timezone.utc) - timedelta(days=USUAL_DAYS)
    times = []
    for ident, end in ended.items():
        start, done = starts.get(ident), finishes.get(ident)
        if (start is None or done is None or done.get("outcome") != "accepted" or start.get("kind") != kind
                or start.get("level") != level):
            continue
        begun, stopped = utc_time(start.get("ts")), utc_time(end.get("ts"))
        if begun is not None and stopped is not None and oldest <= begun <= stopped:
            times.append((stopped - begun).total_seconds() / 60)
    if len(times) < USUAL_RUNS:
        return None
    median, high = statistics.median(times), statistics.quantiles(times, n=10, method="inclusive")[-1]
    note = ("; the budget is below the median" if budget < median else
            "; the budget is more than twice the 90% time" if budget > 2 * high else "")
    return (f"usual time for {kind} level {level}: median {median:.0f} min, 90% within {high:.0f} min "
            f"({len(times)} accepted runs, {USUAL_DAYS} days){note}")


def future_worktree(checkout, branch):
    """Bind a named future path to this repository without claiming a worktree instance."""
    from git_metadata import checkout_dirs

    _, _, common = checkout_dirs(Path.cwd().resolve())
    if not checkout.parent.is_dir():
        parent = checkout.parent
        while not os.path.lexists(parent):
            parent = parent.parent
        if checkout_dirs(parent)[2] != common:
            raise ValueError("future checkout is outside this repository")
    return {"branch": branch, "repository_id": hashlib.sha256(os.fsencode(common)).hexdigest()}


def start_dispatch(args, *, quota_exception=None):
    if args.checkout is None:
        args.checkout = default_checkout(args)
    if args.agent == "subagent":
        if args.kind == "implement":
            sys.exit("ledger: refused: a subagent cannot dispatch implementation")
        if args.kind == "review" and (args.coordinator is None or args.exception is not None):
            sys.exit("ledger: refused: a subagent review needs --coordinator and its own route")
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session):
        session = ""  # unknown or unusable ids are recorded as null, never echoed
    coord_session = hashlib.sha256(session.encode("utf-8")).hexdigest()[:12] if session else None
    try:
        from mode import effective
        manual = effective(keys=("delegation_mode",), gate_opt_in=True)["delegation_mode"] == "manual"
    except Exception:
        manual = False
    family = start_family(args)
    if manual and family != (args.coordinator or "claude") and args.route_by != "user":
        sys.exit("Delegation mode is manual: another agent family needs --route-by user")
    picked, notice = pick_fields(args)
    warnings = label_warnings(args)
    snapshot = quota_snapshot(family, args.install, args.model)  # never raises; None leaves the key out
    # Flagged starts already hold the lock, including during their quota check, to serialize with quota finishes.
    with finish_lock() if quota_exception is None else nullcontext():
        # The identity is read under the lock: a cleanup claims and renames a worktree under this same lock, so
        # this start only takes cleanup ownership of a checkout it observed before a claim.
        future_checkout = False
        future_binding = None
        try:
            from record import checkout_identity
            checkout = Path(args.checkout)
            if not os.path.lexists(checkout) and (args.branch is not None or checkout.parent.is_dir()):
                checkout = checkout.resolve()
                if args.branch is not None:
                    future_binding = future_worktree(checkout, args.branch)
                checkout_id = hashlib.sha256(os.fsencode(checkout)).hexdigest()
                future_checkout = True
            else:
                checkout_id = checkout_identity(args.checkout)
        except (ImportError, OSError, ValueError, subprocess.SubprocessError):
            checkout_id = None  # non-code tasks can still end through the explicit escape hatch
        instance = None
        if checkout_id is not None and not future_checkout:
            from record import git as record_git
            try:
                top = record_git(args.checkout, "rev-parse", "--show-toplevel")
            except (OSError, ValueError, subprocess.SubprocessError):
                top = ""
            if retiring_name(top):  # renamed by a cleanup that claimed it
                sys.exit("ledger: refused: this checkout is being removed because its branch merged; "
                         "cut a new worktree for new work")
            instance = checkout_instance(top) if top else None
        ended = {}
        starts, finishes = load(ended)
        if picked.get("local") is True:
            check_local_gateway_slot(picked["install"], starts, finishes)
        dispatch_id = new_id(starts)
        slug = run_slug(args.task)
        stem, log_folder, log_warning = prepared_log_stem(run_log_stem(args.checkout, dispatch_id, slug))
        if log_warning is not None:
            warnings.append(log_warning)
        from log_scan import run_log_folder_key
        head0 = checkout_head(args.checkout)
        record = {
            "checkout_id": checkout_id,
            "checkout_instance": instance,
            **({"future_checkout": future_binding} if future_binding is not None else {}),
            "coord_session": coord_session,
            "event": "start", "id": dispatch_id, "ts": now(),
            "project": args.project, "task": args.task, "kind": args.kind,
            "grade": args.grade, "coordinator": args.coordinator or "claude", "agent": args.agent,
            "model": args.model, "reason": args.reason, "route_by": args.route_by,
            "budget_min": args.budget, "slug": slug, "head0": head0,
            # True only for a --details stem that passed the folder check: the gate then names that folder.
            "log": bool(args.details) and stem is not None and run_log_names_migrated(), **picked,
            **({"log_stem": run_log_folder_key(log_folder)} if log_folder is not None else {}),
            **({"effort": args.effort} if args.effort is not None else {}),
            **({"quota_start": snapshot} if snapshot is not None else {}),
        }
        if quota_exception is None:
            append(record)
        else:
            from route_pick import QuotaExceptionRefused, quota_authority
            try:
                with quota_authority(quota_exception, args.checkout, starts) as authority:
                    append({**record, **authority})
            except QuotaExceptionRefused as error:
                sys.exit(f"ledger: refused: {error}")
        if args.kind == "implement":
            try:
                sys.dont_write_bytecode = True
                sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
                import settings
                from auto_gate import enabled, bucket, open_run, write_decision
                canonical = settings.load(canonical_only=True)
                if enabled(lambda **options: settings.delegation(canonical, **options)):
                    # Before the worktree exists, the start gate uses the coordinator's repository.
                    key = bucket("." if future_checkout and args.branch else args.checkout, args.branch)
                    if key:
                        try:
                            write_decision(key, "handoff")
                        finally:
                            if checkout_id:
                                open_run(dispatch_id, key, checkout_id, args.agent == "subagent")
            except Exception:
                pass  # the gate must not change the ledger command's output or exit
    print(dispatch_id)
    if args.details:
        print("label: " + run_label(family, args.model, args.project, args.task, record.get("install"),
                                    gateway=record.get("gateway") is True))
        print("slug: " + slug)
        if stem is not None:
            print(f"log: {stem}")
    if notice:
        print(notice, file=sys.stderr)
    print("label: " + run_label(family, args.model, args.project, args.task, record.get("install"),
                                gateway=record.get("gateway") is True), file=sys.stderr)
    for warning in warnings:
        print(warning, file=sys.stderr)
    unfinished = sum(ident not in finishes and starts.get(ident, {}).get("project") == args.project for ident in ended)
    if unfinished:
        from shlex import quote
        print(f"ledger: {unfinished} run{'s' if unfinished > 1 else ''} of {args.project} ended without a finish record; "
              f"list them: python3 -I {quote(str(Path(__file__).resolve()))} open --project {quote(args.project)}",
              file=sys.stderr)
    usual = usual_time(starts, finishes, ended, args.kind, args.level, args.budget)
    if usual:
        print(usual, file=sys.stderr)
    coordinator = args.coordinator or "claude"
    if low_coordinator_quota(coordinator):
        from shlex import quote
        script = quote(str(Path(__file__).resolve().with_name("handover_state.py")))
        print(f"Coordinator quota is low. Save the handover now: python3 -I {script} "
              f"write --repo . --session '<session-id>' --host {coordinator} < '<handover-file>'", file=sys.stderr)
    spawn_cleanup(args.checkout)


def checkout_head(checkout):
    """The checkout's 40-hex head commit, read with the bounded readers `bind-head` uses, or None. Never raises."""
    try:
        import git_metadata
        import review_route
        _root, git_dir, common = git_metadata.checkout_dirs(checkout)
        try:
            head = review_route.resolve_ref(git_dir, common, "HEAD")
        except ValueError:
            head = branch_head(review_route, git_dir, common)
        return head if isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head) else None
    except Exception:
        return None


def branch_head(review_route, git_dir, common):
    """The commit of the branch `HEAD` names when the branch is one the auto gate accepts but `resolve_ref` does not
    (non-ASCII and other characters), read with the same bounded, owner-checked readers. Raises otherwise."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from auto_gate import BRANCH
    text = review_route.bounded(git_dir / "HEAD", 4096).decode("utf-8").strip()
    if not text.startswith("ref: refs/heads/") or not BRANCH.fullmatch(text[len("ref: refs/heads/"):]):
        raise ValueError("not a branch the gate accepts")
    ref = text[len("ref: "):]
    for directory in (git_dir, common):
        try:
            value = review_route.bounded(directory / ref, 4096).decode("ascii").strip()
        except FileNotFoundError:
            continue
        if re.fullmatch(r"[0-9a-f]{40}", value):
            return value
        raise ValueError("invalid ref")
    try:
        for line in review_route.bounded(common / "packed-refs").decode("utf-8").split("\n"):
            if line[40:] == " " + ref and re.fullmatch(r"[0-9a-f]{40}", line[:40]):
                return line[:40]
    except FileNotFoundError:
        pass
    raise ValueError("unknown ref")


def branch_name(value):
    """A branch name git could store, checked as the auto gate checks it; only its digest is ever stored."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from auto_gate import BRANCH
    except ImportError:
        raise argparse.ArgumentTypeError("--branch needs auto_gate.py beside this script")
    if not BRANCH.fullmatch(value):
        raise argparse.ArgumentTypeError("--branch must be a branch name")
    return value


def cmd_bind_head(args):
    """Bind the checkout's current head to the agent's family, for review routing and the merge check.

    The head and the checkout root are read with the bounded Git metadata and object readers review routing uses;
    no git process is started."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    coord_session = (hashlib.sha256(session.encode("utf-8")).hexdigest()[:12]
                     if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session) else None)
    try:
        import git_metadata
        import review_route
        root, git_dir, common = git_metadata.checkout_dirs(args.checkout)
        head = review_route.resolve_ref(git_dir, common, "HEAD")
        kind, body = review_route.git_object(common, head)
        if kind != "commit":
            raise ValueError("not a commit")
        review_route.commit_parents(body)  # a malformed commit header is never bound (round 18 of PR 418)
        checkout_id = hashlib.sha256(os.fsencode(Path(root).resolve())).hexdigest()
    except Exception:
        sys.exit("ledger: bind-head refused: --checkout must be a git checkout whose HEAD is a commit")
    if args.model is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}", args.model):
        sys.exit("ledger: bind-head refused: --model must be a model id")
    with finish_lock():
        append({"event": "bind", "ts": now(), "head": head, "agent": args.agent, "checkout_id": checkout_id,
                "coord_session": coord_session, **({"model": args.model} if args.model else {})})
    family = "claude" if args.agent in ("claude-session", "subagent") else args.agent
    print(f"bound {head[:12]} to {family}")


LOG_REFUSED = ("ledger: log refused: --log-path must name a regular file you own, not a link, directly inside "
               ".finolabs/logs of this checkout, of the --checkout checkout or of the main checkout")


def rework_limit():
    """Effective Rework limit under Reviews in the canonical host config."""
    try:
        import review_limits
        return review_limits.rework_limit()
    except Exception:
        return 2


def validate_finish(args):
    """Field checks that need no ledger read; each refusal writes nothing."""
    if args.review_url is not None and args.head is None:
        # merge_check.py counts a posted review only at its recorded head, and a finish line is never corrected.
        sys.exit("ledger: --review-url needs --head <reviewed head>")
    if args.rework_rounds < 0:
        sys.exit("ledger: --rework-rounds cannot be negative")
    limit = rework_limit()
    if args.rework_rounds > limit and args.reason is None:
        sys.exit(f"ledger: --rework-rounds above {limit} needs a --reason")
    if args.outcome == "accepted" and args.tests == "failed":
        sys.exit("ledger: an accepted run cannot have --tests failed; record rejected, or rerun the tests")


CODEX_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# The `codex exec` header line, or a `--json` stream's whole `thread.started` line; only in the log's first lines.
CODEX_SESSION = re.compile(r"^(?:session id: (" + CODEX_UUID + r")|\{\"type\": ?\"thread\.started\", ?\"thread_id\": ?\"("
                           + CODEX_UUID + r")\"\})\r?$", re.MULTILINE)
CODEX_HEAD_LINES = 40


def thread_digest(session):
    """The first 16 hex digits of the SHA-256 of a Codex session id; the id itself is never stored."""
    return hashlib.sha256(session.encode()).hexdigest()[:16]


def codex_thread(text):
    """The digest of the one Codex session id a run log names (its header or `thread.started`), else None."""
    if not text:
        return None
    head = "\n".join(text.splitlines()[:CODEX_HEAD_LINES])
    found = {a or b for a, b in CODEX_SESSION.findall(head)}
    return thread_digest(found.pop()) if len(found) == 1 else None


def log_models(start, text):
    """[(raw id, model id)] of the models a Claude Code result log reports, or [] for any other log.

    The final result's `modelUsage` maps each model id to an object, usually with a `canonicalModel`. A login retry
    marks where the final attempt's output begins. The requested model, command and answer text are never read for one."""
    if not text or start.get("agent") != "claude":
        return []
    from log_scan import CLAUDE_RETRY_BOUNDARY
    from parallel_slots import _unique_keys
    try:
        first, boundary, last = text.partition(CLAUDE_RETRY_BOUNDARY)
        result = json.loads(last if boundary else first, object_pairs_hook=_unique_keys)
        if isinstance(result, list):
            result = next(row for row in reversed(result) if isinstance(row, dict) and row.get('type') == 'result')
        usage = result.get("modelUsage")
        named = [(key, value.get("canonicalModel")) for key, value in usage.items()]
        return [(key, name if isinstance(name, str) and name else key) for key, name in named]
    except (ValueError, AttributeError, RecursionError, StopIteration):
        return []


def observed_model(start, given, text):
    """The model this finish records: `--actual-model`, which must not contradict the log, else the one model the log
    reports, else None (`unknown`)."""
    reported = log_models(start, text)
    if given is not None:
        if reported and not any(given in pair for pair in reported):
            sys.exit("ledger: --actual-model differs from the model the log reports; nothing recorded")
        return given
    # A gateway's opaque key is made from the id the run was given, so its canonical name would never match.
    names = {pair[0 if start.get("gateway") is True else 1] for pair in reported}
    grammar = GATEWAY_ID if start.get("gateway") is True else EVIDENCE_ID
    name = names.pop() if len(names) == 1 else None
    return name if isinstance(name, str) and grammar.fullmatch(name) else None


def failure_cause(args, ended):
    """The word that says why a failed run failed, or None for an outcome that takes none: `--cause`, `--blocked-by`,
    else the word `delegate_env.py` wrote on the `ended` line of a run it refused itself."""
    given = args.cause or args.blocked_by
    if args.outcome not in CAUSE_OUTCOMES:
        if args.cause is not None:
            sys.exit("ledger: --cause goes only with --outcome " + ", ".join(CAUSE_OUTCOMES))
        return None
    if args.blocked_by is not None and given != args.blocked_by:
        sys.exit("ledger: --cause and --blocked-by name different causes")
    recorded = (ended or {}).get("cause")
    cause = given or (recorded if recorded in CAUSES else None)
    if cause is None:
        sys.exit(f"ledger: --outcome {args.outcome} needs --cause with one of: " + ", ".join(CAUSES))
    return cause


def cmd_finish(args):
    # Scan before ledger reads can warn or anything about the run is stored.
    status, thread, text = "not_scanned", None, None
    validate_finish(args)
    if args.log_path is not None:
        try:
            import log_scan
            result = log_scan.scan(args.log_path, log_scan.log_root(args.log_path, args.checkout))
            status, text = result["status"], result.get("text")
            thread = codex_thread(text)
        except (ImportError, OSError, ValueError) as error:
            # Only fixed messages are shown, never a path.
            folder = getattr(sys.modules.get("log_scan"), "FolderRefused", None)
            if folder is not None and isinstance(error, folder):
                sys.exit("ledger: log refused; " + str(error))
            sys.exit(LOG_REFUSED)
    if not args.retro:
        starts, finishes = reader_load()[:2]
        if args.id in starts and args.id not in finishes:
            finish_snapshot(starts[args.id])  # asked before the lock; the finish reuses this process's reply
    with finish_lock():
        finish_locked(args, status, thread, text)
    spawn_cleanup(args.checkout)


def finish_snapshot(start):
    from review_route import dispatch_family
    return quota_snapshot(dispatch_family(start), start.get("install"), start.get("model"))


def verified_head(dispatch, checkout, start, head=None):
    """The head a matching verification receipt proves, else ValueError (review-merge-throughput part C3).

    Seam with release-0.4.0 Pillar F2: the receipt is the one the delegate's single run writes through `record.py`
    (`checks.py run --dispatch` over the approved list, or `verify_claim.py` over the brief's tests), read with
    `record.read_verification`. Only evidence for this dispatch, this clean checkout and its current committed head,
    with passing tests and mechanical checks, counts; missing, stale, mismatched, dirty or failing evidence refuses."""
    from record import checkout_identity, current_head, git, read_verification
    receipt = read_verification(dispatch)
    identity = checkout_identity(checkout)
    # The tracked tree must still be what passed: an edit after the run changes nothing in HEAD.
    if git(checkout, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("checkout changed since the receipt")
    if (start.get("checkout_id") != identity or receipt["checkout_id"] != identity
            or receipt["head"] != current_head(checkout)
            or (head is not None and receipt["head"] != head)
            or receipt["mechanical"] != "passed" or receipt["tests"] != "passed"):
        raise ValueError("verification mismatch")
    if "future_checkout" in start:
        from git_metadata import checkout_dirs

        _, _, common = checkout_dirs(Path(checkout).resolve())
        repository_id = hashlib.sha256(os.fsencode(common)).hexdigest()
        branch = git(checkout, "symbolic-ref", "--quiet", "HEAD").removeprefix("refs/heads/")
        if start["future_checkout"] != {"branch": branch, "repository_id": repository_id}:
            raise ValueError("future checkout mismatch")
    return receipt["head"]


def finish_locked(args, status, thread=None, text=None):
    ended = {}
    starts, finishes = load(ended)
    if args.id not in starts:
        sys.exit(f"ledger: no start line for {args.id}")
    if args.id in finishes:
        sys.exit(f"ledger: {args.id} already has a finish line")
    start = starts[args.id]
    kind = start["kind"]
    if args.head is not None and kind not in ("implement", "review"):
        sys.exit("ledger: only implementation and review dispatches can bind a head")
    if args.head is not None and not re.fullmatch(r"[0-9a-f]{40}", args.head):
        sys.exit("ledger: invalid head")
    if args.review_url is not None:
        if kind != "review" or args.outcome != "accepted":
            sys.exit("ledger: --review-url goes only with an accepted review dispatch")
        if len(args.review_url) > 8 or any(not REVIEW_URL.fullmatch(url) for url in args.review_url):
            sys.exit("ledger: invalid review URL")
        import review_pr
        routed = review_pr.routed_kinds(start) or frozenset()
        # A code comment can serve the docs kind (review_pr.routed_for), so docs beside code needs none of its own.
        needed = len(routed - {"docs"} if "code" in routed else routed)
        missing = needed - len({int(url.rsplit("-", 1)[1]) for url in args.review_url})
        if missing > 0:
            sys.exit(f"ledger: {missing} more --review-url needed: the run was routed for "
                     f"{', '.join(k for k in review_pr.SHARED_KINDS if k in routed)}; pass one --review-url per "
                     "comment; nothing recorded")
    extra = {}
    if args.blocked_by is not None and args.outcome != "blocked":
        sys.exit("ledger: --blocked-by requires --outcome blocked")
    cause = failure_cause(args, ended.get(args.id))
    if cause is not None:
        extra["cause"] = cause
        if args.outcome == "blocked" and cause in BLOCKED_BY:
            extra["blocked_by"] = cause
    if args.ended_on_quota and args.outcome not in ("accepted", "rejected"):
        sys.exit("ledger: --ended-on-quota goes only with --outcome accepted or rejected; else use --outcome quota")
    if args.accept_unverified and args.outcome != "accepted":
        sys.exit("ledger: --accept-unverified requires accepted")
    if args.unverified_cause is not None and not args.accept_unverified:
        sys.exit("ledger: --unverified-cause goes only with --accept-unverified")
    if args.reason is not None and (not args.reason.strip() or len(args.reason) > 4096):
        sys.exit("ledger: --reason must be nonempty and at most 4096 characters")
    actual = observed_model(start, args.actual_model, text)
    if args.outcome == "accepted":
        if kind == "review" and actual is None and not args.accept_unverified:
            sys.exit("ledger: accepted review needs --actual-model or a log that reports one model; nothing recorded")
        if args.accept_unverified:
            if args.reason is None:
                sys.exit("ledger: --accept-unverified requires a bounded nonempty --reason")
            if args.unverified_cause is None:
                sys.exit("ledger: --accept-unverified needs --unverified-cause with one of: "
                         + ", ".join(UNVERIFIED_CAUSES))
            extra = {"accept_unverified": True, "unverified_cause": args.unverified_cause}
            if kind == "review" and args.review_url is not None:
                # The posted review is recorded whatever the receipt path, so merge_check.py can count it.
                extra.update({"review_posted": True, "review_comments": sorted(
                    {int(url.rsplit("-", 1)[1]) for url in args.review_url})})
            # P5 (owner, 15/11/2026): accepted anyway, but said out loud each time.
            print("ledger: warning: accepted without a verify receipt; run verify_claim.py with --ledger-id " + args.id
                  + " over the brief's tests on the run's head to record one next time", file=sys.stderr)
        elif kind == "review":
            # A review produces a posted review, not a test receipt; the URL is checked by pattern and only the
            # comment's number is kept, so merge_check.py can tie each counted marker to this dispatch.
            extra = {"review_posted": True, "review_comments": sorted(
                {int(url.rsplit("-", 1)[1]) for url in args.review_url})} if args.review_url is not None else {}
            if args.review_url is None:
                print("ledger: warning: review accepted without --review-url; the posted review is not recorded",
                      file=sys.stderr)
        else:
            try:
                extra = {"verified_head": verified_head(args.id, args.checkout, starts[args.id], args.head),
                         "accept_unverified": False}
            except (ImportError, OSError, ValueError, TypeError, subprocess.SubprocessError):
                sys.exit("ledger: acceptance refused: current checkout head needs a passing verify receipt; "
                         "or use --accept-unverified --unverified-cause <word> --reason <text>")
    if args.reason is not None:
        # Free text is never persisted. The digest identifies the coordinator's report.
        extra["reason_id"] = hashlib.sha256(args.reason.encode()).hexdigest()
    # Only an implementation head binds authorship for review routing; a review records the head it reviewed.
    if args.head is None:
        bound = {}
    elif kind == "implement":
        bound = {"head": args.head, "agent": starts[args.id]["agent"]}
    else:
        bound = {"reviewed_head": args.head}
    # A --retro finish is written after the fact, so a reading says nothing about the run's end.
    evidence = finish_evidence(start, actual)
    snapshot = None if args.retro else finish_snapshot(start)
    append({
        **extra,
        **bound,
        "event": "finish", "id": args.id,
        "ts": datetime.now(timezone.utc).isoformat() if "blocked_by" in extra else now(), "outcome": args.outcome,
        "rework_rounds": args.rework_rounds, "tests": args.tests, "note": args.note,
        "log_scan": status, **({"retro": True} if args.retro else {}),
        **({"ended_on_quota": True} if args.ended_on_quota else {}),
        **({"codex_thread": thread} if thread and starts[args.id].get("agent") == "codex" else {}),
        **({"quota_finish": snapshot} if snapshot is not None else {}),
        **evidence,
    })
    if status != "no_findings":
        print("ledger: recorded; log_scan: " + status, file=sys.stderr)


def finish_evidence(start, actual):
    """The dispatch's evidence model and family (docs/specs/decision-matrix.md part E8), fixed at finish by
    `review_route.derive_evidence`, the function every reader derives them with again: an observed model
    (`--actual-model`, the model the host reported) is the evidence whatever was requested, with the family its
    catalog lists; without one the evidence model is `unknown`."""
    import review_route as rr
    install = rr.start_install(start)[0]
    if not isinstance(install, str):
        sys.exit("ledger: refused: the start record names no known agent")
    gateway = start.get("gateway") is True
    model = None
    if actual is not None:
        if not gateway and not EVIDENCE_ID.fullmatch(actual):
            sys.exit("ledger: invalid --actual-model")
        model = opaque_model(install, actual) if gateway else actual
    derived = rr.derive_evidence(start, model)
    if derived is None:
        sys.exit("ledger: invalid --actual-model")
    family, evidence = derived
    return {**({"actual_model": model} if model is not None else {}), "evidence_model": evidence,
            "evidence_family": family}


def cmd_authors(args):
    """Print the `--authors` value of a commit range (part G2) from `review_route.author_evidence`, the one author
    evidence the merge gate and review routing read: one `<family>=<model or unknown>` per author family, the catalog
    ladder's model of the highest rank found when every binding of that family names a ranked model, else `unknown`
    (an implementation dispatch with unknown evidence keeps it `unknown`, security review B1 of PR 529)."""
    import review_route as rr
    import decision_matrix as dm
    base, sep, head = args.range.partition("..")
    if not sep or not base or not head:
        sys.exit("ledger: authors refused: give a range as <base>..<head>")
    try:
        families, ranks = rr.author_evidence(args.checkout, rr.read_ledger(), base=base, head=head)
    except ValueError as error:
        # `author_evidence` raises fixed refusal texts only (an unbound or malformed binding, a trailer, the range).
        sys.exit(f"ledger: authors refused: {error}")
    except Exception:
        sys.exit("ledger: authors refused: the range or the ledger cannot be read")
    parts = []
    for family in families:
        top, complete = ranks.get(family, (0, False))
        model = next((m for m in dm.FAM.get(family, {}).get("ladder", ()) if dm.model_rank(family, m) == top), None)
        parts.append(f"{family}={model if complete and top else 'unknown'}")
    print(",".join(parts))


def minutes(start, finish):
    delta = datetime.fromisoformat(finish["ts"]) - datetime.fromisoformat(start["ts"])
    return delta.total_seconds() / 60


def print_report(items, verdict, full, errors=""):
    from report_output import LIMIT as REPORT_LIMIT, bounded_lines

    reserved = len(errors.encode())
    if (not full and (not items or items[0][0] != verdict)
            and reserved + sum(len(line.encode()) + 1 for line, _ in items) > REPORT_LIMIT):
        items.insert(0, (verdict, True))
    if errors:
        sys.stderr.write(errors)
    for line in bounded_lines(items, full=full, reserved=reserved):
        print(line)


def cmd_open(args):
    ended = {}
    errors = io.StringIO()
    with redirect_stderr(errors):
        starts, finishes = load(ended)
    current = datetime.now(timezone.utc)
    items = []
    for dispatch_id, s in starts.items():
        if args.project is not None and s["project"] != args.project:
            continue
        if dispatch_id not in finishes:
            age = (current - datetime.fromisoformat(s["ts"])).total_seconds() / 60
            mark = f"  ended exit={ended[dispatch_id]['exit']}" if dispatch_id in ended else ""
            budget = s.get("budget_min")
            line = (f"{dispatch_id}  {s['ts']}  age {age:.0f}/{s.get('budget_min', '?')} min  "
                    f"{s['agent']}/{s['model']}  {s['project']}: {s['task']}{mark}")
            items.append((line, bool(mark) or (type(budget) is int and age > budget)))
    print_report(items, f"ledger: {len(items)} open dispatches", args.full, errors.getvalue())


STALE_STATE = "state/ledger-stale"
CLOSED_LATE = "closed late by ledger stale: "
NO_VERDICT = "run ended exit 0; no verdict recorded"
STALE_EXPIRY = 3600
STALE_OUTCOMES = ("stalled", "error", "cancelled")
LOG_TAIL = 64
SAFE_ID = re.compile(r"[A-Za-z0-9-]{1,40}")  # the ids `start` writes; anything else never names a log file
EXIT_LINE = re.compile(rb"exit=(-?[0-9]{1,3})")


STALE_FLOOR = 24 * 60  # minutes: by default nothing younger than a day is stale
MAX_HOURS = 8760


def stale_hours(value):
    """A whole number of hours from 1 to 8760 for --older-than-hours."""
    if not re.fullmatch(r"[0-9]{1,4}", value) or not 1 <= int(value) <= MAX_HOURS:
        raise argparse.ArgumentTypeError("a whole number of hours from 1 to 8760")
    return int(value)


def past_threshold(start, current, hours=None, ended=False):
    """Age in minutes when the record is stale, else None.

    By default stale means past twice a positive budget and at least 24 hours (24 hours without a usable budget);
    `hours` replaces that threshold, but a record still inside a positive budget is never stale. A record whose run
    has an `ended` line no longer waits on its budget: 24 hours, or `hours` when given."""
    budget = start.get("budget_min")
    if type(budget) is not int or budget <= 0:
        budget = None
    if ended:
        limit = STALE_FLOOR if hours is None else hours * 60
    elif hours is None:
        limit = max(2 * budget, STALE_FLOOR) if budget else STALE_FLOOR
    else:
        limit = max(hours * 60, budget or 0)
    try:
        age = (current - datetime.fromisoformat(start["ts"])).total_seconds() / 60
    except (TypeError, ValueError):
        return None
    return age if age > limit else None


def log_facts(ident, current):
    """None when no log is named for the id, else (last-write age in minutes, exit code or None).

    Reads only the last 64 bytes; the content never leaves this function."""
    import log_scan
    root = log_scan.run_log_folder()
    try:
        os.lstat(root)
    except FileNotFoundError:
        return None  # a preview never creates the run-log folder
    with log_scan.folder_descriptor(root) as folder:
        # Logs are named `<id>-<slug>` (tidy "Titles"); the bare `<id>.log` is accepted too.
        names = sorted(n for n in os.listdir(folder)
                       if n == ident + ".log" or (n.startswith(ident + "-") and n.endswith(".log")))
        if not names:
            return None
        try:
            fd = os.open(names[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        except FileNotFoundError:
            return None
        try:
            info = log_scan.check_file(fd)
            offset = max(0, info.st_size - LOG_TAIL)
            os.lseek(fd, offset, os.SEEK_SET)
            tail = os.read(fd, LOG_TAIL)
        finally:
            os.close(fd)
    lines = tail.splitlines()
    if offset and lines:
        lines = lines[1:]  # the first line of a cut tail is partial
    codes = [m for m in (EXIT_LINE.fullmatch(line.strip()) for line in lines) if m]
    return (max(0.0, current.timestamp() - info.st_mtime) / 60, int(codes[-1][1]) if codes else None)


def stale_label(start):
    """The record's short `<project>: <task>` label, on one line and capped; the ledger holds labels only."""
    text = " ".join(f"{start.get('project')}: {start.get('task')}".split())
    return text if len(text) <= 80 else text[:77] + "..."


MAX_PROJECT = 200  # characters of a project name a stale preview binds


def this_project(cwd=None):
    """This repository's ledger project as `status` resolves it, or None.

    The approved `ledger` entry of the repository's project settings, else the main checkout's folder name, so every
    worktree of a repository shares one project; None outside a repository or when approved settings broke (status then reports the join as unknown)."""
    try:
        import project_store as store
        found, ident = store.identity(os.getcwd() if cwd is None else cwd)
        if found != "found":
            return None
        state, values = store.settings_state(ident.checkout)
    except Exception:
        return None
    if state == "broken":
        return None
    name = values.get("ledger", ident.main.name)
    return name if isinstance(name, str) and 0 < len(name) <= MAX_PROJECT else None


ALL_PROJECTS_WARNING = ("ledger: warning: --all-projects lists every project's records; "
                        "other projects' runs cannot be judged from this checkout")


def stale_rows(hours=None, project=None):
    """Stale open records of `project` (every project when None): (id, age, budget, label, end, outcome, note)."""
    import log_scan
    ended = {}
    starts, finishes = load(ended)
    current = datetime.now(timezone.utc)
    rows = []
    for ident, start in starts.items():
        if ident in finishes:
            continue
        if project is not None and start.get("project") != project:
            continue
        age = past_threshold(start, current, hours, ident in ended)
        if age is None:
            continue
        budget, label = start.get("budget_min"), stale_label(start)
        if not isinstance(ident, str) or not SAFE_ID.fullmatch(ident):
            rows.append(("(invalid id)", age, budget, label, "unchecked", None, ""))
            continue
        if ident in ended:
            # The wrapper recorded the exit; the log is not read.
            code = ended[ident]["exit"]
            reason = f"run ended exit={code}" if code else NO_VERDICT
            rows.append((ident, age, budget, label, f"ended exit={code}", "error" if code else "cancelled",
                         CLOSED_LATE + reason))
            continue
        try:
            facts = log_facts(ident, current)
        except log_scan.FolderRefused:
            raise
        except (OSError, ValueError):
            rows.append((ident, age, budget, label, "no end recorded, log: refused", None, ""))
            continue
        if facts is None:
            described, outcome, reason = "no end recorded, log: none", "cancelled", "no log"
        else:
            log_age, code = facts
            exit_text = "no exit line" if code is None else f"exit={code}"
            described = f"{'no end recorded, ' if code is None else 'ended, '}log: age {log_age:.0f} min, {exit_text}"
            outcome = "stalled" if code is None else "error" if code else "cancelled"
            reason = "log " + exit_text
            if code == 0:
                rows.append((ident, age, budget, label, described, outcome, CLOSED_LATE + NO_VERDICT))
                continue
        rows.append((ident, age, budget, label, described, outcome,
                     f"{CLOSED_LATE}past the stale threshold, {reason}"))
    return rows


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def stale_preview(hours=None, all_projects=False):
    if all_projects:
        project = None
        print(ALL_PROJECTS_WARNING)
    else:
        project = this_project()
        if project is None:
            raise ValueError("stale refused: no ledger project resolved for this checkout; run it inside the "
                             "repository, or pass --all-projects to preview every project")
    rows = stale_rows(hours, project)
    if not rows:
        print("ledger: no open records past the stale threshold")
        return
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    for ident, age, budget, label, described, outcome, note in rows:
        shown = budget if type(budget) is int and budget > 0 else "?"
        verdict = (f", no verdict; first try: ledger.py finish {ident} --outcome <verdict>"
                   if note == CLOSED_LATE + NO_VERDICT else "")
        print(f"{ident}  age {age:.0f}/{shown} min  {label}  {described}  -> {outcome or 'left open'}{verdict}")
    records = [{"id": row[0], "outcome": row[5], "note": row[6]} for row in rows if row[5]]
    if not records:
        print("ledger: nothing to close; ledger unchanged")
        return
    plan = {"root": str(root), "created": time.time(), "older_than_hours": hours, "project": project,
            "records": records}
    value = plan_digest(plan)
    with dr.data_folder(STALE_STATE, create=True, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        dr.atomic_write(state, "preview.json", json.dumps({"plan": plan, "digest": value}).encode())
    print(f"Closes {len(records)} of {len(rows)} listed records; none is marked accepted.")
    print("Digest: " + value)
    print("Close with: ledger.py stale --close " + ("--all-projects " if all_projects else "")
          + "--digest <at least 12 hex digits of the digest>")
    print("Preview expires in 60 minutes; ledger unchanged.")


def valid_plan(plan):
    if not isinstance(plan, dict) or set(plan) != {"root", "created", "older_than_hours", "project", "records"}:
        return False
    if type(plan["created"]) not in (int, float) or not isinstance(plan["records"], list):
        return False
    scope = plan["project"]
    if scope is not None and (not isinstance(scope, str) or not 0 < len(scope) <= MAX_PROJECT):
        return False
    hours = plan["older_than_hours"]
    if hours is not None and (type(hours) is not int or not 1 <= hours <= MAX_HOURS):
        return False
    return all(isinstance(r, dict) and set(r) == {"id", "outcome", "note"} and isinstance(r["id"], str)
               and SAFE_ID.fullmatch(r["id"]) and r["outcome"] in STALE_OUTCOMES
               and isinstance(r["note"], str) and len(r["note"]) <= 200 for r in plan["records"])


def stale_close(value, all_projects=False):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{12,64}", value):
        raise ValueError("at least 12 hex digits of the preview digest required")
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    with dr.data_folder(STALE_STATE, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        import stat
        raw = dr.read_file(state, "preview.json", 1024 * 1024)
        if stat.S_IMODE(os.stat("preview.json", dir_fd=state, follow_symlinks=False).st_mode) != 0o600:
            raise ValueError("preview must be private (0600)")
        saved = json.loads(raw)
        if not isinstance(saved, dict) or set(saved) != {"plan", "digest"} or not valid_plan(saved["plan"]):
            raise ValueError("invalid preview; preview again")
        plan = saved["plan"]
        digest = plan_digest(plan)
        if saved["digest"] != digest or not digest.startswith(value):
            raise ValueError("digest mismatch; preview again")
        if plan["root"] != str(root):
            raise ValueError("data root changed; preview again")
        if not 0 <= time.time() - plan["created"] <= STALE_EXPIRY:
            raise ValueError("preview expired; preview again")
        # The digest binds the scope too: a one-project preview closes only from that project's checkout.
        scope = plan["project"]
        if scope is None and not all_projects:
            raise ValueError("the preview covered every project; close it with --all-projects")
        if scope is not None and all_projects:
            raise ValueError("the preview covered one project; close it without --all-projects")
        if scope is not None and this_project() != scope:
            raise ValueError("ledger project changed since the preview; preview again")
        with finish_lock():  # the open-state check and the appends happen under the finish writers' lock
            ended = {}
            starts, finishes = load(ended)
            current = datetime.now(timezone.utc)
            closed = 0
            for item in plan["records"]:
                start = starts.get(item["id"])
                if (start is None or item["id"] in finishes
                        or (scope is not None and start.get("project") != scope)
                        or past_threshold(start, current, plan["older_than_hours"], item["id"] in ended) is None):
                    continue  # finished since the preview, or not past the preview's threshold: never closed here
                cause = ended.get(item["id"], {}).get("cause")
                append({"event": "finish", "id": item["id"], "ts": now(), "outcome": item["outcome"],
                        "rework_rounds": 0, "tests": "not-run", "note": item["note"], "log_scan": "not_scanned",
                        **({"cause": cause} if item["outcome"] == "error" and cause in CAUSES else {})})
                closed += 1
        os.unlink("preview.json", dir_fd=state)
        os.fsync(state)
    print(f"ledger: closed {closed} of {len(plan['records'])} previewed records")


def cmd_stale(args):
    import log_scan
    if args.close and args.digest is None:
        sys.exit("ledger: --close needs --digest from the preview")
    if args.digest is not None and not args.close:
        sys.exit("ledger: --digest only goes with --close")
    if args.close and args.older_than_hours is not None:
        sys.exit("ledger: --older-than-hours goes with the preview; --close uses the preview's threshold")
    try:
        if args.close:
            stale_close(args.digest, args.all_projects)
        else:
            stale_preview(args.older_than_hours, args.all_projects)
    except log_scan.FolderRefused as error:
        sys.exit("ledger: " + str(error))
    except FileNotFoundError:
        sys.exit("ledger: stale refused: no preview; preview again")
    except BlockingIOError:
        sys.exit("ledger: stale refused: another stale command is running")
    except (OSError, json.JSONDecodeError, UnicodeError):
        sys.exit("ledger: stale refused: unsafe or unreadable state; preview again")


ROLLOUT = re.compile(r"rollout-[0-9T:-]{1,40}-(" + CODEX_UUID + r")\.jsonl(?:\.zst)?")


def codex_home():
    """`CODEX_HOME` when set to an absolute path, else `.codex` in the account home."""
    value = os.environ.get("CODEX_HOME", "")
    return Path(value) if os.path.isabs(value) else dr.account_home() / ".codex"


def saved_sessions(day_from, day_to):
    """{digest: id} of the saved Codex sessions named in `sessions/YYYY/MM/DD` between two dates (names only)."""
    from datetime import timedelta
    import stat
    found, day, root = {}, day_from, codex_home() / "sessions"
    while day <= day_to:
        folder = root / day.strftime("%Y/%m/%d")
        try:
            for part in (root, root / day.strftime("%Y"), root / day.strftime("%Y/%m"), folder):
                if not stat.S_ISDIR(os.lstat(part).st_mode):
                    raise OSError("not a plain folder")  # a linked sessions, year, month or day folder is skipped
            with os.scandir(folder) as entries:
                for entry in entries:
                    match = ROLLOUT.fullmatch(entry.name)
                    if match and entry.is_file(follow_symlinks=False):
                        found[thread_digest(match[1])] = match[1]
        except OSError:
            pass  # a missing or unreadable day holds nothing to archive
        day += timedelta(days=1)
    return found


def cmd_codex_threads(args):
    """Print `codex archive <id>` for this repository's accepted Codex dispatches whose saved session still exists."""
    from datetime import timedelta
    project = this_project()
    if project is None:
        sys.exit("ledger: codex-threads refused: no ledger project resolves for this checkout")
    starts, finishes = load()
    wanted = []
    for ident, start in starts.items():
        done = finishes.get(ident)
        if (start.get("project") != project or start.get("agent") != "codex" or not done
                or done.get("outcome") != "accepted" or not isinstance(done.get("codex_thread"), str)):
            continue
        if args.dispatch and ident not in args.dispatch:
            continue
        wanted.append((ident, start, done))
    for ident in args.dispatch or ():
        if ident not in {w[0] for w in wanted}:
            sys.exit(f"ledger: no accepted Codex dispatch {ident} in this project")
    if not wanted:
        print("No accepted Codex dispatch with a recorded session")
        return
    missing = 0
    for ident, start, done in wanted:
        try:
            first = datetime.fromisoformat(start["ts"]).date() - timedelta(days=1)
            last = datetime.fromisoformat(done["ts"]).date() + timedelta(days=1)
        except (TypeError, ValueError):
            missing += 1
            continue
        session = saved_sessions(first, last).get(done["codex_thread"])
        if session is None:
            missing += 1
        else:
            print(f"codex archive {session}  # {ident} {stale_label(start)}")
    if missing:
        noun = "dispatch has" if missing == 1 else "dispatches have"
        print(f"{missing} accepted Codex {noun} no saved session to archive")


SUMMARY_KEYS = ("agent", "model", "kind", "grade")
SUMMARY_GROUP_KEYS = (*SUMMARY_KEYS, "route_by")


def summary_rows(keys=SUMMARY_KEYS, since=None, project=None):
    """One dict per group of finished dispatches: the key fields, the counts and the rates."""
    if not keys or any(k not in SUMMARY_GROUP_KEYS for k in keys):
        raise ValueError("invalid summary key")
    starts, finishes = load()
    groups = defaultdict(list)
    for dispatch_id, s in starts.items():
        if since and s["ts"][:10] < since:
            continue
        if project and s["project"] != project:
            continue
        f = finishes.get(dispatch_id)
        if f is None:
            continue
        if "route_by" in keys and s.get("route_by") not in ROUTE_BY:
            continue  # older or malformed lines have no known routing source
        groups[tuple(s[k] for k in keys)].append((s, f))
    rows = []
    for key, every in sorted(groups.items()):
        # Records closed late as cancelled say nothing about the run: they stay out of the rates and medians.
        # Deferred runs never started (a desktop `blocked`): no failure, quality or quota data (owner, 28/11/2026).
        pairs = [(s, f) for s, f in every if not closed_late(f) and f["outcome"] != "deferred"]
        late = sum(closed_late(f) for _, f in every)
        n = len(pairs)
        if not n:
            continue
        accepted = [f for _, f in pairs if f["outcome"] == "accepted"]
        timed = [minutes(s, f) for s, f in pairs if f.get("retro") is not True]
        rows.append({
            **dict(zip(keys, key)), "n": n,
            "first_pass": len([f for f in accepted if f["rework_rounds"] == 0]) / n,
            "accepted": len(accepted) / n,
            "accepted_unverified": sum(f.get("accept_unverified") is True for f in accepted),
            "timeout": len([f for _, f in pairs if f["outcome"] in ("timeout", "stalled")]),
            "fallback": len([s for s, _ in pairs if s["reason"].startswith("fallback")]),
            "quota": len([f for _, f in pairs if f["outcome"] == "quota"]),
            "error": len([f for _, f in pairs if f["outcome"] == "error"]),
            "cancelled": len([f for _, f in pairs if f["outcome"] == "cancelled"]),
            "closed_late": late,
            "retro": len(pairs) - len(timed),
            "accepted_findings": sum(f.get("log_scan") == "findings" for f in accepted),
            "review_unposted": sum(s["kind"] == "review" and f.get("review_posted") is not True
                                   for s, f in pairs if f["outcome"] == "accepted"),
            "median_min": statistics.median(timed) if timed else None,
            "rework": statistics.mean(f["rework_rounds"] for _, f in pairs),
        })
    return rows


def unverified_lines(starts, finishes, since=None, project=None):
    """One line per project that accepted an implementation without a receipt: its share, and the most common cause
    (`unknown` before 0.4.4). Most such runs first. It only reports; nothing is blocked by the share."""
    counts = defaultdict(lambda: [0, defaultdict(int)])
    for ident, start in starts.items():
        done = finishes.get(ident)
        if (done is None or done.get("outcome") != "accepted" or start.get("kind") != "implement"
                or (since and start["ts"][:10] < since) or (project and start["project"] != project)):
            continue
        row = counts[start["project"]]
        row[0] += 1
        if done.get("accept_unverified") is True:
            cause = done.get("unverified_cause")
            row[1][cause if cause in UNVERIFIED_CAUSES else "unknown"] += 1
    rows = [(sum(causes.values()), name, total, max(causes, key=lambda word: (causes[word], word != "unknown")))
            for name, (total, causes) in counts.items() if causes]
    return [f"accepted without a receipt in {name}: {count} of {total} implementations ({count / total:.0%}), "
            f"most often {cause}" for count, name, total, cause in sorted(rows, key=lambda row: (-row[0], str(row[1])))]


def closed_late(finish):
    """A cancelled record closed after the fact by `stale --close` or a coordinator: no verdict on the run."""
    note = finish.get("note")
    return (finish.get("outcome") == "cancelled" and isinstance(note, str)
            and note.startswith(("closed late by ledger stale", "closed late by the coordinator")))


def late_count(since=None, project=None):
    starts, finishes = load()
    return sum(1 for ident, s in starts.items() if ident in finishes and closed_late(finishes[ident])
               and not (since and s["ts"][:10] < since) and not (project and s["project"] != project))


def pick_rows(since=None, project=None):
    """Per install (else agent): dispatches with a pick_rank at rank 1, lower and outside, and how many had none."""
    starts, _ = load()
    counts = {}
    for s in starts.values():
        if since and s["ts"][:10] < since:
            continue
        if project and s["project"] != project:
            continue
        name = s.get("install") or s["agent"]
        row = counts.setdefault(name, {"agent": name, "ranked": 0, "first": 0, "lower": 0, "outside": 0, "left_out": 0})
        rank = s.get("pick_rank")
        if type(rank) is not int or rank < 0:
            row["left_out"] += 1  # older or unpicked dispatches never count as outside the set
            continue
        row["ranked"] += 1
        row["first" if rank == 1 else "lower" if rank > 1 else "outside"] += 1
    if not any(row["ranked"] for row in counts.values()):
        return []
    return [counts[name] for name in sorted(counts)]


def print_pick_rows(rows, emit):
    emit("")
    emit("preferred order (shares over dispatches with a pick rank)")
    emit(f"{'agent':<16}{'ranked':>8}{'rank 1':>8}{'lower':>8}{'outside':>9}{'left out':>10}")
    for r in rows:
        n = r["ranked"]
        shares = [f"{r[k] / n:.0%}" if n else "-" for k in ("first", "lower", "outside")]
        emit(f"{r['agent']:<16}{n:>8}{shares[0]:>8}{shares[1]:>8}{shares[2]:>9}{r['left_out']:>10}")


def away_rows(since=None, project=None):
    """Per lease: decisions by deciding rung, advisor attempts by agent and model, the table spread, parked, denied, reversed."""
    leases = defaultdict(lambda: {"attempts": defaultdict(list), "denied": 0})
    reviews, lease_of = {}, {}
    for rec in load_away():
        if since and str(rec["ts"])[:10] < since:
            continue
        if rec["event"] == "decision_review":
            reviews[rec["id"]] = rec["verdict"]  # a later review of the same id replaces the earlier one
            continue
        if not isinstance(rec["lease_start"], (int, float)) or isinstance(rec["lease_start"], bool):
            continue
        if rec["event"] == "question_denied":
            leases[rec["lease_start"]]["denied"] += 1
        elif not project or rec.get("project") == project:
            leases[rec["lease_start"]]["attempts"][rec["id"]].append(rec)
            lease_of[rec["id"]] = rec["lease_start"]
    rows = []
    for start in sorted(leases):
        attempts, by_rung, by_advisor, probabilities = leases[start]["attempts"], defaultdict(int), defaultdict(int), []
        parked = no_precedent = reviewed = reversed_ = 0
        for decision_id, tries in attempts.items():
            # A table weighs the options and never decides, so it is no deciding rung.
            settled = [t for t in tries if t["settled"] == "yes" and t["rung"] != "table"]
            if settled:
                by_rung[settled[-1]["rung"]] += 1
                parked += settled[-1]["rung"] == "park"
            if all(t.get("precedents") == 0 for t in tries):
                no_precedent += 1
            for t in tries:
                if t["rung"] == "advisor" and t.get("by"):
                    by_advisor[f"{t['by']} {t.get('model') or '-'}"] += 1
                # Leases before 0.3.0 logged the top probability under rung `jev`; it is the same number.
                if t["rung"] in ("table", "jev") and isinstance(t.get("probability"), (int, float)):
                    probabilities.append(float(t["probability"]))
            if decision_id in reviews:
                reviewed += 1
                reversed_ += reviews[decision_id] == "reversed"
        spread = ({"n": len(probabilities), "min": min(probabilities), "median": statistics.median(probabilities),
                   "max": max(probabilities)} if probabilities else {"n": 0})
        rows.append({"lease_start": start, "decisions": len(attempts), "by_rung": dict(sorted(by_rung.items())),
                     "by_advisor": dict(sorted(by_advisor.items())), "table_p": spread, "parked": parked,
                     "denied": leases[start]["denied"], "no_precedent": no_precedent,
                     "reviewed": reviewed, "reversed": reversed_})
    return rows


def print_away_rows(rows, emit):
    emit("")
    emit("away decisions per lease (no question or option text is kept)")
    for r in rows:
        started = datetime.fromtimestamp(r["lease_start"], timezone.utc).isoformat(timespec="minutes")
        rungs = ", ".join(f"{k} {v}" for k, v in r["by_rung"].items()) or "none settled"
        advisors = ", ".join(f"{k} {v}" for k, v in r["by_advisor"].items()) or "none"
        p = r["table_p"]
        spread = f"n {p['n']}, min {p['min']:.2f}, median {p['median']:.2f}, max {p['max']:.2f}" if p["n"] else "n 0"
        share = f"reversed {r['reversed']} of {r['reviewed']} reviewed" if r["reviewed"] else "none reviewed yet"
        emit(f"lease {started}: {r['decisions']} decisions ({r['no_precedent']} without precedent); by rung: {rungs}; "
              f"advisors: {advisors}; table top p: {spread}; parked {r['parked']}; denied questions {r['denied']}; {share}",
             required=bool(r["denied"]))


# Metrics 1 and 2 of docs/specs/dashboard-metrics.md: the effort scorecard and the quota a dispatch spent. The two
# readers below use reader_load() and reader_record(), never load(), and never raise on a malformed line.

DISPLAY_MODEL = re.compile(r"[a-z0-9][a-z0-9.\[\]-]{0,63}")
QUOTA_FAMILY = {"claude": "claude", "claude-session": "claude", "subagent": "claude", "codex": "codex",
                "antigravity": "agy", "zcode": "zcode"}
QUOTA_WINDOWS = {"5h": timedelta(hours=5), "weekly": timedelta(days=7)}
QUOTA_SLACK = timedelta(minutes=15)  # how far a reset may lie past one window
QUOTA_START_AGE = timedelta(minutes=30)  # a start reading older than this says nothing about the start
RESET_TOLERANCE = 120  # seconds two readings of one pool's reset may differ and still be one window
MAX_REWORK_READ = 999
UNMEASURED = ("no_snapshot", "no_later_reading", "stale", "window_reset", "overlap")
ESCALATION_WINDOW = timedelta(days=7)


def display_model(model):
    """The catalog's model id a stored model names (one routed effort suffix removed), `app`, `default` or `other`;
    a model named only in the user's matrix (a gateway key included) is `other`, and that file is never read."""
    try:
        if not isinstance(model, str) or not DISPLAY_MODEL.fullmatch(model):
            return "other"
        if model in ("app", "default"):
            return model
        import decision_matrix as dm
        known = {m for family in dm.FAM.values() for m in family["models"]}  # the catalog's model list (part G2)
        canonical = dm.SUFFIX.sub("", model, count=1)
        return canonical if canonical in known else "other"
    except Exception:
        return "other"


def display_runner(start):
    """The start's agent word, never its install, whose suffix can hold a label."""
    try:
        agent = start.get("agent")
        return agent if isinstance(agent, str) and agent in AGENTS else "other"
    except Exception:
        return "other"


def reader_load():
    """`(starts, finishes, unreadable)` for the metrics readers: raw dicts by string id, and the count of lines
    whose JSON, `event` or `id` cannot be trusted. `ended`, `bind` and away lines are skipped as load() skips them.
    Never raises."""
    starts, finishes, unreadable = {}, {}, 0
    try:
        lines = read_lines()
    except Exception:
        return {}, {}, 0
    for line in lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            event = rec.get("event") if isinstance(rec, dict) else None
            if not isinstance(event, str):
                unreadable += 1
            elif (event == "ended" or event in AWAY_EVENTS or (event == "bind" and BIND <= rec.keys())
                  or (event == "keep" and KEEP <= rec.keys())):
                continue
            elif event not in ("start", "finish") or not isinstance(rec.get("id"), str):
                unreadable += 1
            else:
                (starts if event == "start" else finishes)[rec["id"]] = rec
        except Exception:
            unreadable += 1
    return starts, finishes, unreadable


def utc_time(value):
    """The time a ledger `ts` holds when it parses with a zero UTC offset, else None."""
    try:
        if not isinstance(value, str):
            return None
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0) else None
    except Exception:
        return None


def reader_record(rec):
    """The parsed `ts` of a start or finish that passes the reader boundary, else None. A finish's order after its
    start is checked by valid_pair()."""
    try:
        if not isinstance(rec, dict) or not isinstance(rec.get("id"), str):
            return None
        ts = utc_time(rec.get("ts"))
        if ts is None:
            return None
        if rec.get("event") == "start":
            level, install, effort = rec.get("level"), rec.get("install", None), rec.get("effort", None)
            ok = (rec.get("kind") in KINDS and rec.get("agent") in AGENTS
                  and ("install" not in rec or (isinstance(install, str) and INSTALL.fullmatch(install)))
                  and ((type(level) is int and 1 <= level <= 5) or rec.get("grade") in GRADES)
                  and all(isinstance(rec.get(k), str) for k in ("model", "project", "task"))
                  and ("effort" not in rec or isinstance(effort, str)))
        elif rec.get("event") == "finish":
            rounds = rec.get("rework_rounds")
            ok = rec.get("outcome") in OUTCOMES and type(rounds) is int and 0 <= rounds <= MAX_REWORK_READ
        else:
            ok = False
        return ts if ok else None
    except Exception:
        return None


def valid_pair(start, finish):
    """`(start ts, finish ts)` when both records pass the reader boundary and the finish is not before the start."""
    begun, ended = reader_record(start), reader_record(finish)
    if begun is None or ended is None or start.get("event") != "start" or finish.get("event") != "finish" \
            or ended < begun:
        return None
    return begun, ended


def kept_pairs(starts, finishes, since=None, project=None):
    """Finished dispatches with summary_rows' exclusions (closed late, deferred) that pass the reader boundary."""
    kept = []
    for ident, s in starts.items():
        f = finishes.get(ident)
        times = valid_pair(s, f) if f is not None else None
        if times is None:
            continue
        if since and s["ts"][:10] < since:
            continue
        if project and s["project"] != project:
            continue
        if closed_late(f) or f["outcome"] == "deferred":
            continue
        kept.append((ident, s, f, times))
    return kept


def effort_of(start):
    effort = start.get("effort")
    return effort if isinstance(effort, str) and effort in EFFORTS else "unset"


def start_level(start):
    level = start.get("level")
    return level if type(level) is int and 1 <= level <= 5 else GRADES.index(start["grade"]) + 1


def escalated(start, begun, candidates):
    """A later valid start of the same project, task and kind within 7 days, at a higher ranked effort or another
    model. `candidates` maps (project, task, kind) to the valid starts and their times."""
    for other, other_ts in candidates.get((start["project"], start["task"], start["kind"]), ()):
        # The elapsed time, never `begun + window`, which overflows for a start within 7 days of datetime.max.
        if other is start or not timedelta(0) < other_ts - begun <= ESCALATION_WINDOW:
            continue
        mine, theirs = EFFORT_RANK.get(start.get("effort")), EFFORT_RANK.get(other.get("effort"))
        if (mine is not None and theirs is not None and theirs > mine) or other["model"] != start["model"]:
            return True
    return False


def scorecard_rows(since=None, project=None, model_key=None, runner_key=None, by_row=False):
    """One row per kind, level, runner, model and effort of finished dispatches (metric 1). With `by_row`, also per
    decision-matrix row key and requested model family that `start` recorded (`-` on older records)."""
    starts, finishes, _ = reader_load()
    candidates = defaultdict(list)
    for s in starts.values():
        begun = reader_record(s)
        if begun is not None and s.get("event") == "start":
            candidates[(s["project"], s["task"], s["kind"])].append((s, begun))
    groups = defaultdict(list)
    for _, s, f, (begun, _) in kept_pairs(starts, finishes, since, project):
        runner = runner_key(s) if runner_key else (s.get("install") or s["agent"])
        model = model_key(s["model"]) if model_key else s["model"]
        extra = (recorded_word(s, "row"), recorded_word(s, "family")) if by_row else ()
        groups[(s["kind"], start_level(s), runner, model, effort_of(s), *extra)].append((s, f, begun))
    rows = []
    for (kind, level, runner, model, effort, *extra), pairs in groups.items():
        runs = len(pairs)
        rows.append({
            "kind": kind, "level": level, "runner": runner, "model": model, "effort": effort, "runs": runs,
            "first_pass": round(sum(f["outcome"] == "accepted" and f["rework_rounds"] == 0 for _, f, _ in pairs)
                                / runs, 3),
            "rework": round(statistics.mean(f["rework_rounds"] for _, f, _ in pairs), 1),
            "escalations": sum(escalated(s, begun, candidates) for s, _, begun in pairs),
            "small": runs < 5,
            **(dict(zip(("row", "family"), extra)) if by_row else {}),
        })
    rows.sort(key=lambda r: (KINDS.index(r["kind"]), r["level"], -r["runs"], str(r["runner"]), str(r["model"]),
                             r["effort"], r.get("row", ""), r.get("family", "")))
    return rows


def recorded_word(start, key):
    """A row key or family word `start` recorded, else `-` (older records, or a value that is not a short word)."""
    value = start.get(key)
    return value if isinstance(value, str) and re.fullmatch(r"[a-z][a-z.]{0,31}", value) else "-"


def quota_account(family, install):
    """The install a dispatch spent: `claude` for the default Claude account, the install name for a labelled one,
    `default` for the default Codex install and Antigravity, the install name for a named Codex install."""
    if family == "codex":
        return "default" if install is None or install == "codex" else install
    if family != "claude":
        return "default"
    return "claude" if install is None or install == "claude" else install


def quota_labels(family, account):
    """The quota config labels one account may be recorded under, in lookup order. A named Codex install reads only its
    own key, never the default login's (`review_route.install_labels`, codex-installs.md)."""
    if family == "codex":
        if account == "default":
            return ("default",)
        if (isinstance(account, str) and account.startswith("codex") and len(account) > len("codex")
                and account != "codexdefault"):
            return (account[len("codex"):],)
        return ()
    if family != "claude":
        return ("default",)
    if account == "claude":
        return ("default", "claude")
    if isinstance(account, str) and account.startswith("claude") and len(account) > len("claude"):
        return (account[len("claude"):], account)
    return ()


def claude_label_owners(label):
    """Every Claude install whose lookup labels include `label` (the inverse of `quota_labels`)."""
    owners = {"claude" + label}
    if label in ("default", "claude"):
        owners.add("claude")
    if label.startswith("claude") and len(label) > len("claude"):
        owners.add(label)
    return owners


def claude_label_owned(account, labels, known):
    """True when the one label a Claude account found binds to that account alone. A label can be two installs'
    alias (`claudealt` is install `claudealt`'s full name and install `claudeclaudealt`'s short one): it is
    ambiguous when this account's other label, or another owner's other label, is recorded in the quota config.
    The default account's labels (`default`, `claude`) bind only to it: install `claudedefault` never
    reads the default login's reading."""
    label = next(item for item in labels if item in known)
    if account != "claude" and label in quota_labels("claude", "claude"):
        return False  # the default account always exists, so its own labels never bind another install
    if any(other in known for other in labels if other != label):
        return False
    for owner in claude_label_owners(label) - {account}:
        if any(other in known for other in quota_labels("claude", quota_account("claude", owner)) if other != label):
            return False
    return True


def low_coordinator_quota(coordinator):
    """Whether a live reading of the coordinator family's installs is below a limit."""
    agent = QUOTA_FAMILY.get(coordinator)
    try:
        import quota_probe as qp
        labels = qp.config().get(agent, {}).get("configs", ())
        threshold, floors = qp.machine_settings.quota_threshold(), qp.weekly_floors()
        return any(qp.exact_percent(pool["remaining_fraction"])
                   < qp.routing_limit(pool["window"], threshold, floors.get(f"{agent}/{label}"))
                   for (_, label), reply in qp.read_installs((agent, label) for label in labels).items()
                   for pool in reply.groups)
    except Exception:
        return False


def quota_snapshot(agent, install, model):
    """The live reading of the install a dispatch spends, for the record only: `{"measured", "pools"}` with each `5h`
    or `weekly` pool's remaining fraction and reset time, re-serialized. None when there is no single recorded install
    for the account, no reading, and on any error. A config that cannot be read leaves it out."""
    try:
        family = QUOTA_FAMILY.get(agent)
        if family is None:
            return None
        import quota_probe as qp
        account = quota_account(family, install)
        labels = quota_labels(family, account)
        recorded = qp.canonical_config(inventory=True, strict=True).get(family, {}).get("configs", {})
        found = [label for label in labels if label in recorded]
        if len(found) != 1:
            return None  # none, or two labels of one account with no way to tell which is current
        if family == "claude" and not claude_label_owned(account, labels, set(recorded)):
            return None
        reply = qp.read_installs([(family, found[0])])[family, found[0]]
        best = {}
        for item in reply.groups:
            window, fraction = item["window"], item["remaining_fraction"]
            if window not in QUOTA_WINDOWS or item["name"] not in qp.NAMES[family]:
                continue
            if type(fraction) not in (int, float) or not math.isfinite(fraction) or not 0 <= fraction <= 1:
                continue
            reset = qp.timestamp(item["reset_time"])
            key = f"{item['name']}/{window}"
            if key not in best or (fraction, reset) < best[key][:2]:
                best[key] = (fraction, reset)
        if not best:
            return None
        return {"measured": qp.stamp(qp.timestamp(reply.measured).replace(microsecond=0)),  # as `ts`, which follows it
                "pools": {key: {"remaining": fraction, "reset": qp.stamp(reset)}
                          for key, (fraction, reset) in sorted(best.items())}}
    except Exception:
        return None


def restamped(value):
    """True for a time string equal to its own quota_probe re-serialization (UTC, `Z`)."""
    try:
        import quota_probe as qp
        return isinstance(value, str) and qp.stamp(qp.timestamp(value)) == value
    except Exception:
        return False


def valid_snapshot(value, family):
    """True only for a stored snapshot of exactly the shape quota_snapshot() writes for this family."""
    try:
        import quota_probe as qp
        if not isinstance(value, dict) or set(value) != {"measured", "pools"} or not restamped(value["measured"]):
            return False
        pools = value["pools"]
        if not isinstance(pools, dict) or not 1 <= len(pools) <= 8:
            return False
        for key, pool in pools.items():
            name, sep, window = key.partition("/") if isinstance(key, str) else ("", "", "")
            if not sep or name not in qp.NAMES[family] or window not in QUOTA_WINDOWS:
                return False
            if not isinstance(pool, dict) or set(pool) != {"remaining", "reset"}:
                return False
            fraction = pool["remaining"]
            if type(fraction) not in (int, float) or not math.isfinite(fraction) or not 0 <= fraction <= 1:
                return False
            if not restamped(pool["reset"]):
                return False
        return True
    except Exception:
        return False


def primary_pool(family, model, pools):
    if family == "claude":
        return "session/5h"
    if family == "codex":
        return "codex/5h"
    import decision_matrix as dm
    name = dm.quota_pool("antigravity", model) or "other"  # the catalog's pool rule, through the resolver
    return f"{name}/5h" if f"{name}/5h" in pools else f"{name}/weekly"


def reading_time(value):
    import quota_probe as qp
    return qp.timestamp(value)


def current(snapshot, key, at):
    """A reading's pool is live at `at`: its reset is after `at` and the reading, and within one window of it."""
    measured, reset = reading_time(snapshot["measured"]), reading_time(snapshot["pools"][key]["reset"])
    window = QUOTA_WINDOWS[key.rsplit("/", 1)[1]]
    return reset > at and reset > measured and reset <= measured + window + QUOTA_SLACK


def quota_family(start):
    if start.get("agent") == "subagent" and start.get("kind") == "review":
        return QUOTA_FAMILY.get(start.get("coordinator", "claude"))
    return QUOTA_FAMILY.get(start.get("agent"))


def overlap_spans(starts, finishes):
    """For every start, valid or not: `(family, account, ts, end)`; family None counts for every family and account,
    ts None for every time, end None for a start still open (fail closed on whatever cannot be read)."""
    spans = []
    for ident, s in starts.items():
        try:
            begun = utc_time(s.get("ts"))
            agent, install = s.get("agent"), s.get("install", None)
            if agent not in AGENTS or ("install" in s and not (isinstance(install, str) and INSTALL.fullmatch(install))):
                family = account = None
            else:
                family = quota_family(s)
                account = quota_account(family, install)
            f = finishes.get(ident)
            end = None
            if f is not None and begun is not None:
                ended = reader_record(f)
                if ended is not None and f.get("event") == "finish" and ended >= begun:
                    end = ended
            spans.append((ident, family, account, begun, end))
        except Exception:
            spans.append((ident, None, None, None, None))
    return spans


def unmeasured_reason(ident, s, f, times, spans, unreadable):
    """The first reason a dispatch is not measured, or `(None, key, drop)` for a measured one."""
    begun, ended = times
    family = quota_family(s)
    if family is None:
        return "no_snapshot", None, None
    first, last = s.get("quota_start"), f.get("quota_finish")
    if not valid_snapshot(first, family) or not valid_snapshot(last, family):
        return "no_snapshot", None, None
    key = primary_pool(family, s["model"], first["pools"])
    if key not in first["pools"] or key not in last["pools"]:
        return "no_snapshot", None, None
    start_measured, finish_measured = reading_time(first["measured"]), reading_time(last["measured"])
    if not begun < finish_measured <= ended:
        return "no_later_reading", None, None
    if (start_measured > begun or start_measured < begun - QUOTA_START_AGE or not current(first, key, begun)
            or not current(last, key, finish_measured)):
        return "stale", None, None
    start_reset = reading_time(first["pools"][key]["reset"])
    finish_reset = reading_time(last["pools"][key]["reset"])
    if abs((start_reset - finish_reset).total_seconds()) > RESET_TOLERANCE:
        return "window_reset", None, None
    if unreadable:
        return "overlap", None, None
    account = quota_account(family, s.get("install", None))
    for other, other_family, other_account, other_ts, other_end in spans:
        if other == ident:
            continue
        if other_family is not None and (other_family, other_account) != (family, account):
            continue
        if other_ts is None or (other_ts < finish_measured and (other_end is None or other_end > start_measured)):
            return "overlap", None, None
    drop = round((first["pools"][key]["remaining"] - last["pools"][key]["remaining"]) * 100, 1)
    return None, key, drop


def quota_rows(since=None, project=None, model_key=None):
    """Median percentage points of the primary pool one measured dispatch spent, per family, pool, model and effort,
    with the count of every unmeasured reason (metric 2)."""
    starts, finishes, unreadable = reader_load()
    spans = overlap_spans(starts, finishes)
    unmeasured = dict.fromkeys(UNMEASURED, 0)
    groups = defaultdict(list)
    for ident, s, f, times in kept_pairs(starts, finishes, since, project):
        try:
            reason, key, drop = unmeasured_reason(ident, s, f, times, spans, unreadable)
        except Exception:
            reason = "no_snapshot"
        if reason is not None:
            unmeasured[reason] += 1
            continue
        model = model_key(s["model"]) if model_key else s["model"]
        groups[(quota_family(s), key, model, effort_of(s))].append(drop)
    rows = [{"family": family, "pool": pool, "model": model, "effort": effort, "pairs": len(drops),
             "median_pp": round(statistics.median(drops), 1), "small": len(drops) < 5}
            for (family, pool, model, effort), drops in groups.items()]
    rows.sort(key=lambda r: (-r["pairs"], r["family"], r["pool"], str(r["model"]), r["effort"]))
    return {"rows": rows, "measured": sum(r["pairs"] for r in rows), "unmeasured": unmeasured,
            "unreadable": unreadable}


def print_scorecard_rows(rows, emit):
    if not rows:
        emit("ledger: no finished dispatches match")
        return
    emit(f"{'kind':<10}{'level':>6}  {'row':<22}{'runner':<16}{'model':<28}{'family':<12}{'effort':<9}{'runs':>5}"
          f"{'1st-pass':>10}{'rework':>8}{'escalated':>11}")
    for r in rows:
        rate = "n<5" if r["small"] else f"{r['first_pass']:.0%}"
        emit(f"{r['kind']:<10}{r['level']:>6}  {r.get('row', '-'):<22}{r['runner']:<16}{r['model']:<28}"
              f"{r.get('family', '-'):<12}{r['effort']:<9}{r['runs']:>5}{rate:>10}{r['rework']:>8.1f}"
              f"{r['escalations']:>11}")
    emit("escalated: a later run of the same project, task and kind within 7 days at more effort or another model")


def print_quota_rows(result, emit):
    total = result["measured"] + sum(result["unmeasured"].values())
    emit(f"measured {result['measured']} of {total} finished runs")
    if result["rows"]:
        emit(f"{'family':<8}{'pool':<18}{'model':<28}{'effort':<9}{'pairs':>6}{'median pp':>11}")
        for r in result["rows"]:
            median = f"{r['median_pp']:.1f}" + (" n<5" if r["small"] else "")
            emit(f"{r['family']:<8}{r['pool']:<18}{r['model']:<28}{r['effort']:<9}{r['pairs']:>6}{median:>11}")
    emit("unmeasured: " + ", ".join(f"{k} {v}" for k, v in result["unmeasured"].items()))
    if result["unreadable"]:
        emit(f"{result['unreadable']} unreadable ledger lines: no run measured", required=True)
    emit("a drop includes any interactive use of that install during the run")


def cmd_summary(args):
    items = []

    def emit(line, *, required=False):
        items.append((line, required))

    if args.scorecard or args.quota:
        reader, printer = (scorecard_rows, print_scorecard_rows) if args.scorecard else (quota_rows, print_quota_rows)
        result = reader(since=args.since, project=args.project, **({"by_row": True} if args.scorecard else {}))
        if args.json:
            print(json.dumps(result))
        else:
            printer(result, emit)
            if args.quota:
                verdict = items[0][0]
                items[0] = (verdict, True)
            else:
                count = sum(row["runs"] for row in result)
                verdict = f"ledger: {count} finished dispatches" if count else items[0][0]
            print_report(items, verdict, args.full)
        return
    if args.json:
        print(json.dumps(summary_rows(since=args.since, project=args.project)))
        return
    errors = io.StringIO()
    with redirect_stderr(errors):
        rows = summary_rows(since=args.since, project=args.project)
        picks = pick_rows(since=args.since, project=args.project)
        away = away_rows(since=args.since, project=args.project)
        late = late_count(since=args.since, project=args.project)
        unverified = unverified_lines(*load(), since=args.since, project=args.project)
    verdict = f"ledger: {sum(row['n'] for row in rows)} finished dispatches"
    if not rows:
        emit("ledger: no finished dispatches match", required=True)
        if late:
            emit(f"closed late as cancelled, left out of the rates and medians: {late}", required=True)
        if picks:
            print_pick_rows(picks, emit)
        if away:
            print_away_rows(away, emit)
        print_report(items, items[0][0], args.full, errors.getvalue())
        return
    header = (f"{'agent':<16}{'model':<24}{'kind':<10}{'grade':<10}{'n':>4}{'1st-pass':>10}{'accepted':>10}"
              f"{'timeout':>9}{'fallback':>10}{'median min':>12}{'unverified':>12}{'quota':>7}{'error':>7}{'cancelled':>11}")
    emit(header, required=True)
    for r in rows:
        median = "-" if r["median_min"] is None else f"{r['median_min']:.0f}"
        emit(f"{r['agent']:<16}{r['model']:<24}{r['kind']:<10}{r['grade']:<10}{r['n']:>4}{r['first_pass']:>10.0%}{r['accepted']:>10.0%}"
              f"{r['timeout']:>9}{r['fallback']:>10}{median:>12}{r['accepted_unverified']:>12}"
              f"{r['quota']:>7}{r['error']:>7}{r['cancelled']:>11}", required=r["accepted"] < 1.0)
    if late:
        emit(f"closed late as cancelled, left out of the rates and medians: {late}", required=True)
    retro = sum(r["retro"] for r in rows)
    if retro:
        emit(f"retroactive records, left out of the medians: {retro}")
    for index, line in enumerate(unverified):
        emit(line, required=index < 5)
    findings = sum(r["accepted_findings"] for r in rows)
    if findings:
        emit(f"flag: {findings} accepted runs had log scan findings; check them for leaked secrets or false positives", required=True)
    unposted = sum(r["review_unposted"] for r in rows)
    if unposted:
        emit(f"flag: {unposted} review acceptances have no --review-url; the posted review is unrecorded", required=True)
    if picks:
        print_pick_rows(picks, emit)
    if away:
        print_away_rows(away, emit)
    print_report(items, verdict, args.full, errors.getvalue())


CLEAN_DEADLINE = 300  # seconds for one cleanup run
CLEAN_LOCK_WAIT = 10  # seconds a hand run waits for another cleanup to finish
RETIRING = ".fnl-retiring-"  # a claimed worktree is renamed to <same parent>/.fnl-retiring-<random> before removal


def retiring_name(path):
    """True when the folder name carries the reserved prefix in any case: a case-insensitive filesystem lets a
    case-only rename keep the cleaner's path pointing at the same checkout."""
    return os.path.basename(path).casefold().startswith(RETIRING)


def cleanup_mode():
    """`on` (start, finish and the merge notice start a background run), `manual` (only clean-worktrees by hand)
    or `off`, from FNL_WORKTREE_CLEAN."""
    value = os.environ.get("FNL_WORKTREE_CLEAN", "").lower()
    if value in {"off", "0", "false", "no"}:
        return "off"
    return "manual" if value == "manual" else "on"


def lease_live():
    """True when an away lease is live or cannot be read (then nothing is removed)."""
    try:
        import away_lease
        return away_lease.live_lease(time.time()) is not None
    except Exception:
        return True


def open_checkouts():
    starts, finishes = load()
    return ({s.get("checkout_id") for i, s in starts.items() if i in finishes} - {None},
            {s.get("checkout_id") for i, s in starts.items() if i not in finishes} - {None})


def finished_instances():
    """{checkout_id: {checkout_instance of each finished dispatch}}; a start line without an instance owns nothing."""
    starts, finishes = load()
    found = defaultdict(set)
    for dispatch_id, start in starts.items():
        if dispatch_id in finishes and start.get("checkout_id") and isinstance(start.get("checkout_instance"), str):
            found[start["checkout_id"]].add(start["checkout_instance"])
    return found


def checkout_instance(path):
    """A digest that tells this worktree apart from any other ever registered at the same path: the device and
    inode of its folder and the birth (else change) time of its git admin folder's `commondir` file, which
    `git worktree add` writes once. A rename keeps all three. None when they cannot be read (no linked worktree)."""
    from record import git as record_git
    try:
        admin = record_git(path, "rev-parse", "--absolute-git-dir")
        root = os.stat(path)
        made = os.stat(os.path.join(admin, "commondir"), follow_symlinks=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    birth = getattr(made, "st_birthtime", None) or made.st_ctime
    return hashlib.sha256(f"{root.st_dev}:{root.st_ino}:{birth!r}".encode()).hexdigest()


CLAIM = "worktree-claim-"  # + the sha256 of the path a claim renamed a worktree to, in the private state folder


def claim_name(moved):
    return CLAIM + hashlib.sha256(os.fsencode(moved)).hexdigest()


def write_claim(moved, instance, archive_name=None):
    with dr.data_folder("state", create=True, private=True) as state:
        fd = os.open(claim_name(moved), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600, dir_fd=state)
        try:
            payload = instance.encode("ascii")
            if archive_name is not None:
                payload += b"\n" + os.fsencode(archive_name)
            os.write(fd, payload)
        finally:
            os.close(fd)


def drop_claim(moved):
    try:
        with dr.data_folder("state", create=True, private=True) as state:
            os.unlink(claim_name(moved), dir_fd=state)
    except FileNotFoundError:
        pass


def read_claim(moved):
    """The claimed instance and original folder name. Older claims only record the instance."""
    with dr.data_folder("state", create=True, private=True) as state:
        try:
            fd = os.open(claim_name(moved), os.O_RDONLY | os.O_NOFOLLOW, dir_fd=state)
        except FileNotFoundError:
            return None, None
        try:
            raw, _, name = os.read(fd, 512).partition(b"\n")
            return raw.decode("ascii", "replace"), os.fsdecode(name) or None
        finally:
            os.close(fd)


def has_claim(moved):
    """The claimed instance when it still occupies this path."""
    instance = checkout_instance(moved)
    claimed, _ = read_claim(moved) if instance else (None, None)
    return instance if instance == claimed else None


@contextmanager
def cleaner_lock(wait):
    """One cleanup at a time on the machine, by hand or in the background. Yields False when another holds it
    (a background run gives up at once; a hand run waits up to `wait` seconds)."""
    with dr.data_folder("state", create=True, private=True) as state:
        fd = os.open("worktree-clean.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=state)
        try:
            deadline = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        yield False
                        return
                    time.sleep(0.1)
            yield True
        finally:
            os.close(fd)


def on_remote_base(sweep, path, head, ref):
    """Require an exact remote-tracking ref and check ancestry using the repository's commits."""
    base = sweep.git_out(path, "show-ref", "--verify", "--hash", ref) if ref else None
    return bool(base and sweep.git(path, "--no-replace-objects", "merge-base", "--is-ancestor",
                                   head, base).returncode == 0)


def merge_status(sweep, path, head, bases, forge):
    for ref in bases:
        if on_remote_base(sweep, path, head, ref):
            return "yes", ref
    if not forge:
        return "unknown", None
    import project_store
    _, ident = project_store.identity(path)
    target = project_store.origin_target(ident)
    if not target:
        return "unknown", None
    repo = target.removeprefix("github.com/")
    try:
        result = sweep.run_gh(
            ["api", "--hostname", "github.com", f"repos/{repo}/commits/{head}/pulls", "--paginate", "--jq",
             ".[] | select(.merged_at != null) | [.head.sha, .base.ref, .base.repo.full_name] | @json"], path)
        if result.returncode:
            return "unknown", None
        for line in result.stdout.splitlines():
            oid, branch, owner_repo = json.loads(line)
            if (oid == head and isinstance(owner_repo, str) and owner_repo.casefold() == repo
                    and isinstance(branch, str) and branch):
                ref = f"refs/remotes/origin/{branch}"
                if on_remote_base(sweep, path, head, ref):
                    return "yes", ref
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return "unknown", None
    return "no", None


def inspect(sweep, entry, default, forge):
    """The sweep's facts for one worktree, read from the worktree now; the disk size is left for later."""
    path = entry["path"]
    head = sweep.git_out(path, "rev-parse", "--verify", "HEAD^{commit}")
    ref = sweep.git_out(path, "symbolic-ref", "--quiet", "HEAD") or ""
    info = {"path": path, "branch": ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else "",
            "head": head, "locked": "locked" in entry, "size": (0, True),
            "missing": "prunable" in entry or not os.path.isdir(path), "state": "unknown",
            "unpushed": (None, False), "merged": "unknown"}
    if info["missing"] or not head:
        return info
    info["state"] = sweep.state(path)
    if info["state"] != "clean":
        return info
    info["unpushed"] = sweep.unpushed(path)
    bases = default if isinstance(default, tuple) else (default,)
    info["merged"], info["merge_ref"] = merge_status(sweep, path, head, bases, forge)
    if info["merged"] == "yes":
        info["unpushed"] = (0, info["unpushed"][1])
    return info


def keep_reason(sweep, info, place, cwd):
    # The read-only sweep's manual commands require a branch to delete. Here a
    # detached review checkout goes through the same checks, with no branch deletion.
    return sweep.reason_not_candidate(
        info if info["branch"] else {**info, "branch": "(detached)"}, place, cwd)


@contextmanager
def lease_lock():
    """afk's own state lock, so no lease starts between the lease check and the claim."""
    import afk
    with afk.private_folder():
        yield


def place_now(sweep, path, main_checkout):
    """Where `path` lies among the worktrees registered right now (a worktree registered inside it later counts)."""
    entries = sweep.worktrees(main_checkout)
    return sweep.nesting(path, main_checkout, [entry["path"] for entry in entries[1:]])


def unchanged(sweep, info, path, main_checkout, cwd):
    """None when the worktree at `path` still has the head, branch and state that proved it a candidate, and no
    worktree registered since lies inside it or around it."""
    place = place_now(sweep, path, main_checkout)
    if place:
        return place
    fresh = inspect(sweep, {"path": path, **({"locked": ""} if info["locked"] else {})},
                    info.get("merge_ref"), forge=False)
    if fresh["head"] != info["head"] or fresh["branch"] != info["branch"]:
        return "its HEAD moved"
    return keep_reason(sweep, fresh, place, cwd)


def claim(sweep, info, cwd, main_checkout):
    """(None, moved path) when the worktree was claimed, else (the reason it stays, None).

    Under the ledger finish lock and afk's state lock: the lease and the open dispatches are read again, the
    worktree must still have the head, branch and state that made it a candidate, and it is then renamed with
    `git worktree move` to `<same parent>/.fnl-retiring-<random>`. From then on its old path holds no checkout, so
    a `start` there in any spelling finds nothing to record, and a worktree cut there later is a new checkout."""
    from record import checkout_identity
    path = info["path"]
    resumed = retiring_name(path)
    reason = unchanged(sweep, info, path, main_checkout, cwd)  # the slow reads, before any lock
    if reason:
        return reason, None
    with finish_lock():
        with lease_lock():
            if lease_live():
                return "an away lease started", None
            _, running = open_checkouts()
            if checkout_identity(path) in running:
                return "a dispatch started on it", None
            if resumed:
                claimed = has_claim(path)
                if claimed is None:
                    return "no claim of this cleanup names it", None
                info["instance"] = claimed  # the instance the claim names, never a fresh read
                recorded, name = read_claim(path)
                info["archive_name"] = name if recorded == claimed else None
                return None, path  # renamed by an earlier run that stopped before removing it
            if sweep.git_out(path, "rev-parse", "--verify", "HEAD^{commit}") != info["head"]:
                return "its HEAD moved", None
            instance = checkout_instance(path)  # ownership read again under the lock
            if instance is None or instance != info.get("instance", instance):
                return "it is not the worktree inspected for removal", None
            if not info.get("named") and instance not in finished_instances().get(checkout_identity(path), ()):
                return "it is not the worktree a finished dispatch named", None
            target = os.path.join(os.path.dirname(path), RETIRING + secrets.token_hex(6))
            info["archive_name"] = os.path.basename(path)
            write_claim(target, instance, info["archive_name"])
            try:
                moved = sweep.git(main_checkout, "worktree", "move", "--", path, target).returncode == 0
            except Exception:
                moved = False
    # Outside the locks from here: recording worktrees that moved along and any undo are git calls that may be slow.
    if moved:
        try:
            moved = follow(sweep, main_checkout, path, target)
        except Exception:
            moved = False  # a worktree inside may have moved along unrecorded: go back
    if not moved:
        try:
            restored = undo_move(sweep, main_checkout, path, target, instance)
        except Exception:
            restored = False
        if restored:
            drop_claim(target)
            return "git refused to move it", None
        # The folder was renamed and cannot go back: the claim record stays, so a later run can finish it.
        escaped = target.encode("unicode_escape").decode("ascii")
        return f"git refused to move it; it could not be moved back and stays at {escaped}", None
    info["instance"] = instance
    return None, target


def undo_move(sweep, main_checkout, original, target, instance):
    """After a failed `git worktree move`: True when nothing was renamed or the folder is back where it was and
    registered there. A folder at `target` that is not the claimed instance is never touched. When the old path
    is taken, the renamed folder is registered at `target`, so the kept claim lets a later run find it."""
    if not os.path.isdir(target):
        return True
    if checkout_instance(target) != instance:
        return False
    try:
        if os.path.lexists(original):
            sweep.git(main_checkout, "worktree", "repair", "--", target)
            follow(sweep, main_checkout, original, target)  # worktrees inside moved along with it
            return False
        os.rename(target, original)
        repaired = sweep.git(main_checkout, "worktree", "repair", "--", original).returncode == 0
        try:
            follow(sweep, main_checkout, target, original)  # best effort: the disk walk guards any removal
        except Exception:
            pass
        return repaired
    except Exception:
        return False


@contextmanager
def result_folder(parent, parts, *, create=False, private=None):
    fd = os.dup(parent)
    try:
        for part in parts:
            if part in {"", ".", ".."} or "/" in part:
                raise ValueError("unsafe result folder")
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            if private is not None:
                info = os.fstat(fd)
                forbidden = 0o077 if private else 0o022
                if info.st_uid != os.getuid() or info.st_mode & forbidden:
                    raise ValueError("unsafe retirement folder")
        yield fd
    finally:
        os.close(fd)


def result_version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def copy_result(source, dest, name, dry_run):
    """Publish a complete private copy exclusively. A retry can reuse an identical copy."""
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, dir_fd=source), "rb") as data:
        before = os.fstat(data.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("result changed during retirement")
        try:
            existing = os.open(name, flags, dir_fd=dest)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            with os.fdopen(existing, "rb") as saved:
                info = os.fstat(saved.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != before.st_size):
                    raise ValueError("result already exists")
                for chunk in iter(lambda: data.read(65536), b""):
                    if chunk != saved.read(len(chunk)):
                        raise ValueError("result already exists")
        elif not dry_run:
            temp = ".fnl-copy-" + secrets.token_hex(12)
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dest)
            try:
                with os.fdopen(fd, "wb") as saved:
                    shutil.copyfileobj(data, saved)
                    saved.flush()
                    os.fsync(saved.fileno())
                if result_version(os.fstat(data.fileno())) != result_version(before):
                    raise ValueError("result changed during retirement")
                os.link(temp, name, src_dir_fd=dest, dst_dir_fd=dest, follow_symlinks=False)
            finally:
                os.unlink(temp, dir_fd=dest)
            os.fsync(dest)
        if result_version(os.fstat(data.fileno())) != result_version(before):
            raise ValueError("result changed during retirement")


def preserve_results(sweep, path, main_checkout, archive_name, instance, *, dry_run=False):
    """Save only Git-ignored regular files in the two result folders, without following links."""
    from git_metadata import opened
    excludes = sweep.excludes_file()
    settings = (f"core.excludesFile={excludes}",) if excludes else ()
    result = sweep.git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--",
                       ".finolabs/", "evals/results/", config=settings)
    if result.returncode != 0:
        raise ValueError("ignored results are unreadable")
    files = result.stdout.split("\0")[:-1]
    if not files:
        return False
    with ExitStack() as stack, opened(path, directory=True) as src, opened(main_checkout, directory=True) as main:
        archive = None
        for file in files:
            *parts, name = file.split("/")
            with result_folder(src, parts) as source:
                if not stat.S_ISREG(os.stat(name, dir_fd=source, follow_symlinks=False).st_mode):
                    continue
                # A pre-upgrade claim cannot tell us where to archive these results.
                if not archive_name or archive_name in {".", ".."} or "/" in archive_name or not instance:
                    raise ValueError("original worktree name or instance is unavailable")
                try:
                    if archive is None:
                        storage = stack.enter_context(result_folder(main, [".finolabs"], create=not dry_run,
                                                                    private=False))
                        retired = stack.enter_context(result_folder(storage, ["retired"], create=not dry_run,
                                                                    private=True))
                        try:
                            os.stat(archive_name, dir_fd=retired, follow_symlinks=False)
                        except FileNotFoundError:
                            folder = archive_name
                        else:
                            # The cleanup lock serializes archive selection. A stable suffix also lets a retry
                            # reuse its own private copies.
                            folder = "worktree-" + instance
                        archive = stack.enter_context(result_folder(retired, [folder], create=not dry_run,
                                                                    private=True))
                    with result_folder(archive, parts, create=not dry_run, private=True) as dest:
                        copy_result(source, dest, name, dry_run)
                except FileNotFoundError:
                    if not dry_run:
                        raise
    return True


def clean_worktrees(checkout=".", forge=True, deadline=CLEAN_DEADLINE, *, worktrees=(), dry_run=False):
    """Retire merged linked worktrees named by finished dispatches or explicitly selected.

    Local ancestry is checked first. The forge lookup can prove a merge into another remote base.
    The removal path claims the instance, preserves ignored results, then rechecks it before asking
    Git to remove it. A dry run follows the read path without taking a claim or writing results."""
    if cleanup_mode() == "off":
        return [], False
    away = lease_live()
    if away and not dry_run:
        return ["ledger: worktree cleanup skipped under an away lease; the afk merge gate removes them"], False
    lines, failed, removed = [], False, 0
    try:
        import random
        import worktree_sweep as sweep
        from record import checkout_identity
        from project_store import read_settings, RELEASE_BASE
        entries = sweep.worktrees(checkout)
        main_checkout = entries[0]["path"]
        if away:
            return ([f"ledger: kept worktree {ascii(entry['path'])[1:-1]} (away lease is live)"
                     for entry in entries[1:]] +
                    [f"ledger: worktree cleanup: 0 would remove, {len(entries) - 1} kept"], False)
        _, running = open_checkouts()
        finished = finished_instances()
        default = sweep.default_ref(main_checkout), read_settings(main_checkout).get(RELEASE_BASE)
        linked = [entry["path"] for entry in entries[1:]]
        cwd = sweep.spellings(os.getcwd())
    except Exception as error:
        return ["ledger: worktree cleanup failed: " + type(error).__name__], True
    end = time.monotonic() + deadline
    named = set()
    registered = {os.path.realpath(path): path for path in linked}
    for path in worktrees:
        match = registered.get(os.path.realpath(path))
        if match is None:
            shown = path.encode("unicode_escape").decode("ascii")
            lines.append(f"ledger: kept worktree {shown} (not a linked worktree of this repository)")
            failed = True
        else:
            named.add(match)

    local, forge_needed = [], []
    for entry in entries[1:]:
        path = entry["path"]
        shown = path.encode("unicode_escape").decode("ascii")
        try:
            reason = None
            instance = None
            if not os.path.isdir(path):
                reason = "its folder is missing"
            else:
                identity = checkout_identity(path)
                if identity in running:
                    reason = "open dispatch"
                elif retiring_name(path):
                    instance = has_claim(path)
                    if not instance:
                        reason = "no claim of this cleanup names it"
                else:
                    instance = checkout_instance(path)
                    if path not in named and instance not in finished.get(identity, ()):
                        reason = "no finished dispatch names this worktree instance"
                if reason is None:
                    common = sweep.git_out(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
                    if not common or os.path.realpath(common) != os.path.realpath(os.path.join(main_checkout, ".git")):
                        reason = "not a linked worktree of this repository"
            if reason:
                if dry_run or path in named or reason == "open dispatch":
                    lines.append(f"ledger: kept worktree {shown} ({reason})")
                continue
            info = inspect(sweep, entry, default, forge=False)
            info.update(instance=instance, named=path in named)
            place = sweep.nesting(info["path"], main_checkout, linked)
            reason = keep_reason(sweep, info, place, cwd)
            if forge and reason == "merged=unknown":
                forge_needed.append((info, shown, place))
            elif reason:
                lines.append(f"ledger: kept worktree {shown} ({reason})")
            else:
                local.append((info, shown))
        except Exception as error:
            failed = True
            lines.append(f"ledger: worktree cleanup failed at {shown}: {type(error).__name__}")
    random.shuffle(forge_needed)

    def candidates():
        yield from local
        for info, shown, place in forge_needed:
            if time.monotonic() > end:
                lines.append(f"ledger: kept worktree {shown} (cleanup reached its time limit)")
                continue
            info["merged"], info["merge_ref"] = merge_status(sweep, info["path"], info["head"], (), forge=True)
            reason = keep_reason(sweep, info, place, cwd)
            if reason:
                lines.append(f"ledger: kept worktree {shown} ({reason})")
                continue
            yield info, shown

    try:
        for info, shown in candidates():
            if time.monotonic() > end:
                lines.append(f"ledger: kept worktree {shown} (cleanup reached its time limit)")
                continue
            reason = process_cwd_reason(sweep, info["path"], end)
            if reason:
                lines.append(f"ledger: kept worktree {shown} ({reason})")
                continue
            if dry_run:
                path = info["path"]
                reason = holds_checkout(path)
                if reason is None:
                    name = read_claim(path)[1] if retiring_name(path) else os.path.basename(path)
                    try:
                        preserve_results(sweep, path, main_checkout, name, info["instance"], dry_run=True)
                    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
                        reason = "could not preserve ignored results"
                if reason is None:
                    lines.append(f"ledger: would remove worktree {shown}")
                    removed += 1
                else:
                    lines.append(f"ledger: kept worktree {shown} ({reason})")
                continue
            try:
                reason, moved = claim(sweep, info, cwd, main_checkout)
            except SystemExit:
                failed = True
                lines.append(f"ledger: kept worktree {shown} (the ledger stayed busy)")
                continue
            except BlockingIOError:
                failed = True
                lines.append(f"ledger: kept worktree {shown} (the afk state was busy)")
                continue
            if reason:
                failed = failed or reason.startswith("git refused to move it")  # a failed move, undone or not
                lines.append(f"ledger: kept worktree {shown} ({reason})")
                continue
            replaced = "the worktree at its retiring path is not the one claimed"
            try:
                size = sweep.human(sweep.size_on_disk(moved))  # the slow walks first, so every check follows them
                inner = holds_checkout(moved)
                # The last checks before the removal: the claimed instance is still the one at this path, and its
                # HEAD, branch, state and the worktrees around it are what made it a candidate.
                reason = replaced if checkout_instance(moved) != info.get("instance") else inner
                if reason is None:
                    try:
                        if preserve_results(sweep, moved, main_checkout, info["archive_name"], info["instance"]):
                            reason = holds_checkout(moved)  # the copy may have taken time
                    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
                        reason = "could not preserve ignored results"
                if reason is None:
                    reason = unchanged(sweep, info, moved, main_checkout, cwd)
                if reason is None and checkout_instance(moved) != info["instance"]:
                    reason = replaced
                failed = failed or reason is not None
                if reason is None:
                    reason = process_cwd_reason(sweep, moved, end)
                if reason is None:
                    done = sweep.git(main_checkout, "worktree", "remove", "--", moved)
                    if done.returncode != 0:
                        reason = "git refused the removal"
                        failed = True
            except Exception as error:
                failed = True
                reason = "the removal failed: " + type(error).__name__
            if reason == replaced:
                drop_claim(moved)  # never remove or move another worktree
                lines.append(f"ledger: kept worktree {shown} ({reason})")
                continue
            if reason and checkout_instance(moved) != info.get("instance"):
                drop_claim(moved)  # swapped in during the checks: never move another worktree
                failed = True
                lines.append(f"ledger: kept worktree {shown} ({replaced})")
                continue
            if reason:
                line, restored = put_back(sweep, main_checkout, info["path"], moved, shown, reason, info.get("instance"))
                lines.append(line)
                if restored:
                    drop_claim(moved)
                else:
                    failed = True  # stranded at its retiring path: the claim stays so a later run can finish it
                continue
            drop_claim(moved)
            removed += 1
            branch = info["branch"].encode("unicode_escape").decode("ascii")
            suffix = f", branch {branch}" if branch else ", detached HEAD"
            lines.append(f"ledger: removed worktree {shown} ({size}){suffix}")
            if branch:
                try:
                    if sweep.git(main_checkout, "branch", "-d", "--", info["branch"]).returncode != 0:
                        lines.append(f"ledger: git kept branch {branch}")
                except Exception as error:
                    failed = True
                    lines.append(f"ledger: branch deletion failed for {branch}: {type(error).__name__}")
    except Exception as error:
        failed = True
        lines.append("ledger: worktree cleanup failed: " + type(error).__name__)
    kept = sum(line.startswith("ledger: kept worktree ") for line in lines)
    summary = f"{removed} would remove" if dry_run else f"{removed} removed"
    lines.append(f"ledger: worktree cleanup: {summary}, {kept} kept")
    return lines, failed


def put_back(sweep, main_checkout, original, moved, shown, reason, instance):
    """(report line, restored): move a claimed worktree that may not be removed back to its old path, when that path is free."""
    if original == moved:
        return f"ledger: kept worktree {shown} ({reason})", False
    if not os.path.lexists(original):
        try:
            if sweep.git(main_checkout, "worktree", "move", "--", moved, original).returncode == 0:
                if follow(sweep, main_checkout, moved, original):
                    return f"ledger: kept worktree {shown} ({reason})", True
                return (f"ledger: kept worktree {shown} ({reason}); a worktree inside it could not be recorded "
                        "at its new place"), False
        except Exception:
            pass
        # The reverse move may have renamed the folder before it failed: register it where it now is.
        if os.path.isdir(original) and not os.path.lexists(moved) and checkout_instance(original) == instance:
            try:
                if sweep.git(main_checkout, "worktree", "repair", "--", original).returncode == 0 and \
                        follow(sweep, main_checkout, moved, original):
                    return f"ledger: kept worktree {shown} ({reason})", True
            except Exception:
                pass
            escaped = original.encode("unicode_escape").decode("ascii")
            return f"ledger: kept worktree {shown} ({reason}); it is back at {escaped} but git could not record it", False
    escaped = moved.encode("unicode_escape").decode("ascii")
    return f"ledger: kept worktree {shown} ({reason}); it could not be moved back and stays at {escaped}", False


def process_cwd_reason(sweep, path, end):
    """Read only working directories. Keep the worktree if lsof cannot give a reliable reading."""
    unknown = "process working folders could not be checked"
    lsof = shutil.which("lsof", path="/usr/bin:/usr/sbin:/bin:/sbin")
    remaining = min(2, end - time.monotonic())
    roots = sweep.spellings(path)
    if not lsof or remaining <= 0 or any(re.search(r"[\x00-\x1f\x7f]", str(root)) for root in roots):
        return unknown
    try:
        done = subprocess.run([lsof, "-nP", "-d", "cwd", "-F0n"], env={"LC_ALL": "C"},
                              capture_output=True, timeout=remaining)
        if done.returncode not in (0, 1):
            return unknown
        folders = [codecs.escape_decode(field[1:])[0] for field in done.stdout.split(b"\0")
                   if field.startswith(b"n")]
    except (OSError, ValueError, subprocess.SubprocessError):
        return unknown
    if not folders or any(not folder.startswith(b"/") for folder in folders):
        return unknown
    for folder in folders:
        cwd = os.fsdecode(folder)
        if sweep.within({Path(cwd), Path(cwd.casefold())}, roots):
            return "a live process has its working folder inside it"
    return None


def holds_checkout(root):
    """Why the folder at `root` may hold another checkout, read from the disk, not from git's records: any `.git`
    below its own top-level one, or a folder the walk could not read. None when the whole tree was read and holds
    none. Records can be stale after a move; this reading is what the removal relies on."""
    top = str(root)
    stack = [top]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    # Compared without case: on a case-insensitive file system `.GIT` makes a checkout too.
                    if entry.name.casefold() == ".git" and folder != top:
                        return "it holds another checkout"
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
        except OSError:
            return "a folder inside it could not be read"
    return None


def nested_in(sweep, main_checkout, folder):
    """The registered worktrees that lie inside `folder` (git keeps their paths; a move of `folder` breaks them)."""
    mine = sweep.spellings(folder)
    return [entry["path"] for entry in sweep.worktrees(main_checkout)[1:]
            if sweep.spellings(entry["path"]) != mine and sweep.within(sweep.spellings(entry["path"]), mine)]


def follow(sweep, main_checkout, old, new):
    """After a folder moved from `old` to `new`: record at its new path every worktree git still lists under `old`
    whose folder now lies under `new` (read after the move, so one registered during it is included). One whose
    folder did not move along is left alone. True when every repair succeeded."""
    ok = True
    for path in nested_in(sweep, main_checkout, old):
        moved = os.path.join(new, os.path.relpath(path, old))
        if not os.path.isdir(moved) or os.path.isdir(path):
            continue  # it did not move with the folder
        try:
            ok = sweep.git(main_checkout, "worktree", "repair", "--", moved).returncode == 0 and ok
        except Exception:
            ok = False
    return ok


def spawn_cleanup(checkout="."):
    """Start one detached `clean-worktrees --background` run; the caller never waits for it."""
    if cleanup_mode() != "on":
        return
    try:
        target = str(Path(checkout).resolve())
        child = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "clean-worktrees",
                                  "--background", "--checkout", target], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                 close_fds=True)
        child.returncode = 0  # detached on purpose and never waited for: no "still running" warning on exit
    except Exception:
        pass  # a background cleanup never changes the caller's output or exit code


def cmd_clean_worktrees(args):
    if cleanup_mode() == "off":
        return
    if args.checkout != ".":
        import worktree_sweep as sweep
        here = sweep.git_out(".", "rev-parse", "--path-format=absolute", "--git-common-dir")
        there = sweep.git_out(args.checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if not here or not there or os.path.realpath(here) != os.path.realpath(there):
            if not args.background:
                sys.exit("ledger: --checkout must belong to the current repository")
            return
    if args.background:
        if args.dry_run or args.worktree:
            sys.exit("ledger: --background cannot be used with --dry-run or --worktree")
        try:
            with open(os.devnull, "w") as quiet:
                sys.stderr = quiet  # silent even when the ledger has malformed lines
                with cleaner_lock(0) as held:
                    if held:
                        clean_worktrees(args.checkout)
        except Exception:
            pass
        finally:
            sys.stderr = sys.__stderr__
        return
    if args.dry_run:
        lines, failed = clean_worktrees(args.checkout, worktrees=args.worktree, dry_run=True)
    else:
        with cleaner_lock(CLEAN_LOCK_WAIT) as held:
            if not held:
                print("ledger: another worktree cleanup is running; try again shortly", file=sys.stderr)
                sys.exit(1)
            lines, failed = clean_worktrees(args.checkout, worktrees=args.worktree)
    for line in lines:
        print(line, file=sys.stderr)
    if failed:
        sys.exit(1)


def build_parser(*, full_start_help=False):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("start", help="record a dispatch; prints its id")
    s.add_argument("--project", required=True)
    s.add_argument("--task", required=True, help="short label, no task data or secrets")
    s.add_argument("--kind", required=True, choices=KINDS)
    s.add_argument("--grade", required=True, choices=GRADES)
    s.add_argument("--coordinator", choices=COORDINATORS,
                   help="the dispatching agent, as passed to route_pick.py; recorded as claude when omitted, while the "
                        "rank query then uses route_pick.py's own default (the one recorded on this machine)")
    s.add_argument("--agent", required=True, choices=AGENTS)
    s.add_argument("--model", default="default", type=wide_model_id,
                   help="the model the pick line names; a gateway install's id is stored as its opaque key")
    s.add_argument("--shape", choices=SHAPES,
                   help="the implementation shape (decision-matrix row implement.<shape>); default feature")
    s.add_argument("--reason", default="routing", choices=REASONS)
    s.add_argument("--route-by", default="table", choices=ROUTE_BY)
    s.add_argument("--quota-exception", type=install_name, metavar="INSTALL",
                   help="use the typed or afk quota exception for this install")
    s.add_argument("--budget", type=budget_minutes, required=True, help="time budget in minutes (1 to 240)")
    s.add_argument("--checkout", help="delegated checkout, default the current folder (refused with --branch when "
                                      "it is on another branch); only its hash is stored")
    s.add_argument("--details", action="store_true",
                   help="after the id, print the run's label:, slug: and log: (stem of its log files) lines")
    s.add_argument("--branch", type=branch_name,
                   help="with --kind implement: the branch the dispatch will create, so the auto gate records the "
                        "decision for it before it exists; default: the branch of --checkout; never stored")
    s.add_argument("--install", type=install_name, help="install compared with the matrix in place of --agent")
    s.add_argument("--work-type", choices=WORK_TYPES)
    s.add_argument("--level", required=True, type=int, choices=range(1, 6), help="numeric level of the grade, 1 to 5")
    s.add_argument("--selected-level", type=int, choices=range(1, 6),
                   help="check the review router's selected level against the current assignment")
    s.add_argument("--pick-kind", choices=PICK_KINDS,
                   help="the route_pick.py --kind this dispatch was routed with; default implement for --kind implement, "
                        "advisor for advise and committee, code-review for review")
    s.add_argument("--review-kind", type=review_kind_arg,
                   help="the review requested, before routing fallbacks: code, security, docs or ui, both (code and "
                        "security), or a comma list of code, security and docs that one dispatch carries "
                        "(review_route.py's `dispatch` line); required for a review")
    s.add_argument("--author", choices=FAMILIES, action="append",
                   help="an author family used for routing, repeated once per family that wrote the change; "
                        "required on review and base-merge starts")
    s.add_argument("--authors", dest="author", action="extend", type=author_list, metavar="FAMILIES",
                   help="the same families as one comma-separated list")
    s.add_argument("--author-model", type=model_id,
                   help="the route_pick.py --author-model this dispatch was routed with; with several --author "
                        "families it ranks the one whose model id it is")
    s.add_argument("--retry", action="store_true", help="the dispatch was routed with route_pick.py --retry")
    s.add_argument("--retry-from", nargs=5, metavar=("ORIGIN", "STEP", "INSTALL", "MODEL", "EFFORT"),
                   help="a confirmed matrix's retry: the decision_matrix.py resolve --retry-from values this dispatch "
                        "was routed with; the start must be the step it printed")
    s.add_argument("--effort", choices=EFFORTS, help="the effort word of the route_pick.py pick line (effort=<value>)")
    s.add_argument("--step", type=step_id,
                   help="the step=<id> of the resolver line this dispatch runs (a confirmed matrix's plan or run)")
    s.add_argument("--seat", choices=SEATS, help="the seat=<seat> of the committee line this member runs")
    s.add_argument("--lease-hosts", help="the resolve --lease-hosts value advice in choose mode was routed with")
    s.add_argument("--named", type=install_name, help="the resolve --named install advice was routed with")
    s.add_argument("--third", action="store_true", help="the committee was resolved with --third")
    s.add_argument("--exception", type=comment_number,
                   help="the comment id of the owner exception this review runs under (docs/specs/review-scope.md D); "
                        "only the number is stored")
    s.add_argument("--pr", type=comment_number, help="with --exception: the pull request number")
    s.add_argument("--repo", type=repository_name, help="with --exception: owner/name of the pull request's repository")
    s.add_argument("--full", action="store_true", help="show the full start help with --help")
    if not full_start_help:
        omitted = 0
        for action in s._actions:
            if "--help" not in action.option_strings and "--full" not in action.option_strings:
                if action.help:
                    action.help = None
                    omitted += 1
                if action.choices:
                    action.metavar = action.dest.upper()
        s.description = "Record a dispatch. See the delegate skill's ledger reference."
        s.epilog = f"{omitted} option descriptions omitted; use --full."
    s.set_defaults(func=cmd_start)

    b = sub.add_parser("bind-head", help="bind the checkout's current head to the agent that committed it")
    b.add_argument("--agent", required=True, choices=AGENTS)
    b.add_argument("--model", help="the full id of the highest model that wrote the change, as the run reported it; "
                                   "a higher model of the same family may then review it")
    b.add_argument("--checkout", default=".", help="the checkout whose HEAD to bind; only its hash is stored")
    b.set_defaults(func=cmd_bind_head)

    f = sub.add_parser("finish", help="record how a dispatch ended")
    f.add_argument("id")
    f.add_argument("--log-path", help="regular file inside the private run-log folder")
    f.add_argument("--head", help="exact implementation head for trusted review routing, or the head a review "
                                  "dispatch reviewed")
    f.add_argument("--review-url", action="append",
                   help="each review comment an accepted review dispatch posted (repeat for a code and a security "
                        "comment); pattern-checked, never fetched; only the comment number is stored")
    f.add_argument("--outcome", required=True, choices=OUTCOMES)
    f.add_argument("--cause", choices=CAUSES,
                   help="why the run failed; required for blocked, error, rejected and needs-permission unless "
                        "delegate_env.py recorded why it refused the run")
    f.add_argument("--blocked-by", choices=BLOCKED_BY,
                   help="with --outcome blocked, the same as --cause; routing keeps the install out for a while")
    f.add_argument("--ended-on-quota", action="store_true",
                   help="the accepted or rejected run also hit its quota; a record only, routing never reads it")
    f.add_argument("--rework-rounds", type=int, default=0)
    f.add_argument("--tests", default="not-run", choices=TESTS)
    f.add_argument("--note", default="")
    f.add_argument("--checkout", default=".", help="the checkout named at dispatch")
    f.add_argument("--accept-unverified", action="store_true",
                   help="accept without a receipt; needs --unverified-cause and --reason")
    f.add_argument("--unverified-cause", choices=UNVERIFIED_CAUSES, help="why the run has no receipt")
    f.add_argument("--reason", help="reason for any outcome, retained only as a digest; keep text in the "
                                    "coordinator report")
    f.add_argument("--actual-model", type=wide_model_id,
                   help="the model the host reported as the one that answered (Codex's session log); read from the "
                        "--log-path of a Claude Code run that names exactly one; required for an accepted review "
                        "unless --accept-unverified is used")
    f.add_argument("--retro", action="store_true", help="a record written after the fact; its duration is left "
                                                        "out of summary medians")
    f.set_defaults(func=cmd_finish)

    a = sub.add_parser("authors", help="print the --authors value of a commit range from the ledger's bindings")
    a.add_argument("range", help="<base>..<head>")
    a.add_argument("--checkout", default=".", help="the checkout whose objects the range names")
    a.set_defaults(func=cmd_authors)

    o = sub.add_parser("open", help="list dispatches with no finish line")
    o.add_argument("--project", help="only dispatches of this exact project name")
    o.add_argument("--full", action="store_true", help="print every dispatch")
    o.set_defaults(func=cmd_open)

    st = sub.add_parser("stale", help="preview this repository's open records past twice their budget and 24 "
                                      "hours; close them with --close --digest")
    st.add_argument("--all-projects", action="store_true",
                    help="every project's records, with a warning; a close of such a preview repeats this flag")
    st.add_argument("--older-than-hours", type=stale_hours,
                    help="preview threshold in hours (1 to 8760); a record inside its budget is never stale")
    st.add_argument("--close", action="store_true", help="close the records the preview listed")
    st.add_argument("--digest", help="at least 12 hex digits of the preview digest")
    st.set_defaults(func=cmd_stale)

    m = sub.add_parser("summary",help="acceptance and timing per agent, model, kind and grade")
    m.add_argument("--since", help="YYYY-MM-DD")
    m.add_argument("--project")
    m.add_argument("--json", action="store_true", help="print the rows as JSON")
    m.add_argument("--full", action="store_true", help="print every summary row")
    view = m.add_mutually_exclusive_group()
    view.add_argument("--scorecard", action="store_true",
                      help="first-pass rate, rework and escalations per kind, level, runner, model and effort")
    view.add_argument("--quota", action="store_true",
                      help="median quota points one dispatch spent per family, pool, model and effort")
    m.set_defaults(func=cmd_summary)

    t = sub.add_parser("codex-threads", help="print `codex archive <id>` for this repository's accepted Codex "
                                             "dispatches whose saved session still exists; reads file names only")
    t.add_argument("--dispatch", action="append", help="only this dispatch id (repeatable)")
    t.set_defaults(func=cmd_codex_threads)

    c = sub.add_parser("clean-worktrees", help="remove merged, clean linked worktrees of finished dispatches "
                                               "(start and finish also start it in the background; "
                                               "FNL_WORKTREE_CLEAN=manual or off)")
    c.add_argument("--checkout", default=".", help="a checkout of the current repository")
    c.add_argument("--worktree", action="append", default=[], help="also consider this linked worktree (repeatable)")
    c.add_argument("--dry-run", action="store_true", help="report would-remove and kept worktrees without changes")
    c.add_argument("--background", action="store_true", help="a detached run: one at a time, prints nothing")
    c.set_defaults(func=cmd_clean_worktrees)
    return p


def budget_minutes(value):
    try:
        minutes = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("budget must be between 1 and 240 minutes")
    if not 1 <= minutes <= 240:
        raise argparse.ArgumentTypeError("budget must be between 1 and 240 minutes")
    return minutes


def main():
    argv = sys.argv[1:]
    args = build_parser(full_start_help=argv[:1] == ["start"] and "--full" in argv[1:]).parse_args(argv)
    if args.func in (cmd_start, cmd_finish, cmd_bind_head):
        from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
        refuse_in_worker_mode()
    try:
        args.func(args)
    except ValueError as error:
        sys.exit("ledger: " + str(error).splitlines()[0])


if __name__ == "__main__":
    main()
