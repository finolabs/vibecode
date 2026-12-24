#!/usr/bin/env python3
"""Answer the routing query from the assignment matrix and quota evidence.

A caller of the one resolver, `decision_matrix.py` (docs/specs/decision-matrix.md part G1): every candidate, model,
effort and drop below comes from its reader; this script keeps only the arguments and the output format.

`pick [--kind <kind>] [--shape <shape>] [--ui] [--type <type>] --level <1-5> [--author <family>]
[--coordinator <family>] [--coordinator-install <label>]` prints each surviving agent as
`<agent> <model> effort=<level> why=<reason>[ reason-required][ quota-fallback][ self]` in
preference order (`run_choice.runs`, which review routing reads too), then one `drop <agent>: <reason>` line per
dropped agent, capped at five lines except for base merges. `--kind` (default `implement`) chooses the model and
effort each candidate would use, and `--kind plan` puts the agent
holding the `plan` role first (docs/specs/plan-kind.md), and a review kind the holder of that review role when its
line pins the model the review runs (docs/specs/higher-model-reviews.md part F). `--kind base-merge` requires
`--author` and restricts the candidates to that family without a level-band filter.
It answers in every source state of the resolver (part E7): a confirmed `decision-matrix.json` through `resolve` (a
level-5 `implement.*` row lists its plan lines first, and `--retry` points to `resolve --retry-from`); a rejected file
without a usable legacy section with the resolver's one no-route line; otherwise the legacy reader, followed by the
resolver's note when it set a file aside. With neither file nor section it answers from the resolver's default rows
(part E7, state `none`), except base merges, which always use the legacy reader and say `no eligible runner`. A legacy
section that cannot route prints the one no-route line `matrix invalid; no route, run /setup delegation`. A valid
query with no survivor says so.
Only the exact coordinator install gets trailing `self`. Without an explicit label, this is the coordinator family's
default install, as named by `--coordinator` or the existing host config. No environment variable identifies the install.
Model and effort are chosen per dispatch from the work, never inherited from the coordinator's session (owner
decisions, 30/11/2026 and 01/12/2026): both come from `MATRIX`, the owner's table in `delegate` references/models.md
"Matrix", by kind, level and family. Outside base merges, a model the assignment matrix pins stays unless it is excluded or the work is
below its level (on a Claude install, Fable from 4, Mythos from 5; `why=` then says `below-level-pin`), and its effort still comes from the cell; a model id that carries its own effort suffix (`-low` ... `-xhigh`) runs at that suffix,
and Antigravity's app model at `app`. `why=` names where both came from; `reason-required` marks an effort above
`medium` or a frontier-tier model, whose dispatch line and ledger label must say why.
Only the first eligible install of each family survives after role precedence and any cached 5-hour preference among
equals (`why=...,5h-window-first`, owner decision, 16/12/2026). Known quota can exclude an install. Other balances and
open runs do not rank installs. `ledger.py start` enforces the returned install and model set.
`--kind` also takes the resolver's row keys (`implement.<shape>`, `review.code`, `review.security`, `review.docs`,
`review.ui`, `advisor.goal`, besides `plan`, `advisor`, `mechanical` and `base-merge`); the older words stay as
aliases (proposal P7). `--shape` names the `implement` row's shape. `--ui` selects the `ui` modifier where the source
is a confirmed matrix; the legacy reader keeps today's answers, where `--type` alone selects the visual rule.
"""
import argparse
from datetime import timedelta
from contextlib import ExitStack, contextmanager
from functools import cache
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
import decision_matrix as dm
from review_limits import routing_host_text as host_text
import review_config as config
from run_choice import (EXTRA_KINDS, MATRIX, ORCHESTRATOR_CARBON, ORCHESTRATOR_NEON, SUFFIX, capped, cell, choice,  # noqa: F401
                        coordinator, install_labels, unreachable)

LEGACY_INVALID = dm.LEGACY_INVALID
NO_SURVIVORS = dm.NO_SURVIVORS
RETRY_FROM = "retry in a confirmed matrix: run decision_matrix.py resolve --retry-from with the failed step"
MAX_LINES = dm.PICK_LINES
# The resolver's row keys a pick can name (proposal P7); the older kind words stay as aliases.
ROW_KINDS = tuple(row for row in dm.ROWS if row not in ("advisor.choose", "committee", "image", "judge"))
KIND_WORDS = am.KINDS + EXTRA_KINDS + tuple(row for row in ROW_KINDS if row not in am.KINDS + EXTRA_KINDS)
# Rows `ledger.py start` validates a seat of through `pick` (code review B8 of PR 529); not `--kind` choices here, and
# the legacy reader answers them as `advisor`, as today.
SEAT_KINDS = ("advisor.choose", "committee")


def legacy_kind(kind, shape=None):
    """The kind word the legacy reader routes on, from an old word or a row key."""
    if kind not in KIND_WORDS + SEAT_KINDS:
        raise ValueError("kind")
    if shape is not None and (shape not in dm.SHAPES or kind not in ("implement", f"implement.{shape}")):
        raise ValueError("shape")
    return kind if kind in am.KINDS + EXTRA_KINDS else dm.LEGACY_KIND[kind]


class Pick:
    def __init__(self, state, work_type, level, kind="implement"):
        self.state = state
        self.work_type = work_type
        self.level = level
        self.kind = kind
        self.survivors = []
        self.fallbacks = set()  # survivors whose model is a rule's `then`, chosen because the first was out of quota
        self.drops = []
        self.override = None  # approved override used by this pick and its configured rank
        self.assignment = None
        self.retry = False
        self.emitted = {}  # agent -> (model, effort, why, reason required), the line each survivor prints
        self.rows = []  # a confirmed matrix's printed lines in order: (agent, model, effort, why, reason, fallback)
        self.entries = []  # a confirmed matrix's one routing answer (`decision_matrix.answer`): every Entry, in order
        self.note = None  # the resolver source's note (part E7): a set-aside or rejected file
        self.quota_lines = ()


def family(agent):
    """An extra command (`claude<suffix>`, `codex<suffix>`, `zcode<suffix>`) belongs to its prefix's family."""
    return config.family_of(agent)


def row_of(kind, shape=None):
    """The resolver row a pick names: a row key as given, an old kind word through the resolver's role rows."""
    if kind in dm.ROWS:
        return kind
    if kind == "implement":
        return f"implement.{shape or 'feature'}"
    return dict(dm.ROLE_ROWS, mechanical="mechanical")[kind]


def matrix_pick(source, text, work_type, level, authors, quota_lines, dispatcher, kind, retry, shape, ui, open_runs,
                repo=None, retry_from=None, lease_hosts=None, named=None, third=False,
                configured=None, quota_exception=None):
    """A confirmed matrix (source state `matrix`): the resolver's one answer for the row (`decision_matrix.answer`,
    what `resolve` prints), every rule of part D6 applied, in the `Pick` shape; a level-5 `implement.*` row lists its
    plan lines first, and `retry_from` gives the next step of `resolve --retry-from`. `result.entries` keeps every
    entry with its phase, step and seat. In state `matrix` the approved project override of `repo` applies, as
    `decision_matrix.py resolve --repo` applies it (part E7, B24)."""
    result = Pick("valid", work_type, level, legacy_kind(kind, shape))
    result.quota_lines = quota_lines
    result.coordinator = dispatcher or coordinator(text)
    if retry and not retry_from:
        result.state, result.note = "noroute", RETRY_FROM
        return result
    ctx = dm.Context(text, source.data, source.state, dispatcher, quota_lines, open_runs, lease_hosts,
                     authors=authors or None, named=named, third=third, configured=configured,
                     quota_exception=quota_exception)
    note = source.note
    if repo is not None and source.state == "matrix":
        result.override, found = dm.read_override(repo, source.data, text)
        ctx.override = result.override
        note = "; ".join(n for n in (note, found) if n) or None
    result.entries, drops = dm.answer(ctx, source, row_of(kind, shape), level, work_type, ui, retry_from)
    for entry in result.entries:
        result.rows.append((entry.install, entry.model, entry.effort, entry.why, entry.reason, entry.fell_back))
        if entry.install not in result.emitted:
            result.survivors.append((entry.install, None))
            result.emitted[entry.install] = (entry.model, entry.effort, entry.why, entry.reason)
    result.drops = list(drops)
    result.note = note
    return result


def pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement", retry=False,
         author_model=None, configured=None, shape=None, ui=False, source=None, open_runs=dict, repo=None,
         retry_from=None, lease_hosts=None, named=None, third=False, *, independent=False, quota_exception=None):
    """The resolver's answer in today's `Pick` shape, in every source state of part E7. `source` is the resolver's
    source (`decision_matrix.load_source`); without it the host text alone decides (no file is read). `repo` is the
    repository the work is in, whose approved project override a confirmed matrix applies. A confirmed
    matrix answers through `resolve`; a rejected file without a usable legacy section is an explicit no-route; else
    the legacy reader (`decision_matrix.legacy_pick`), with the source's note when the file was set aside.
    `retry_from`, `lease_hosts`, `named` and `third` are `resolve`'s options of the same names; the legacy reader
    takes none of them (`--retry-from` there is no route)."""
    row_kind = kind
    kind = legacy_kind(kind, shape)
    validate_quota_exception(quota_exception, kind)
    if kind == "base-merge" and author not in config.FAMILIES:
        raise ValueError("base-merge requires --author")
    # `author` is one family or every author family of the change (`ledger.py start` with a repeated --author); the
    # one `author_model` ranks each of them, as before.
    authors = {family: author_model for family in ([author] if isinstance(author, str) else author or ())}
    source = source or dm.source_state(text, None)
    if authors and kind.endswith("-review") and not set(authors) <= set(config.FAMILIES):
        raise ValueError("unverified author")
    if source.state == "none" and kind != "base-merge":
        source = dm.Source("none", dm.default_data(text))  # part E7: the default rows
    if source.state in ("matrix", "none") and kind != "base-merge":
        return matrix_pick(source, text, work_type, level, authors, quota_lines, dispatcher, row_kind, retry, shape,
                           ui, open_runs, repo, retry_from, lease_hosts, named, third,
                           configured=configured, quota_exception=quota_exception)
    if source.state in ("invalid", "unsupported") and not source.legacy or retry_from:
        result = Pick("noroute", work_type, level, kind)
        result.coordinator = dispatcher or coordinator(text)
        result.note = source.note or "no route: --retry-from needs a confirmed matrix; use --retry"
        return result
    state, entries, drops = dm.legacy_pick(text, kind, level, work_type, authors, quota_lines, dispatcher, retry,
                                           author=author if kind == "base-merge" else None, configured=configured,
                                           independent=independent, quota_exception=quota_exception)
    result = Pick(state, work_type, level, kind)
    result.quota_lines = quota_lines
    result.coordinator = dispatcher or coordinator(text)
    result.retry = retry
    for entry in entries:
        result.survivors.append((entry.install, entry.listed))
        result.emitted[entry.install] = (entry.model, entry.effort, entry.why, entry.reason)
        if entry.fell_back:
            result.fallbacks.add(entry.install)
    result.drops = list(drops)
    result.note = source.note if source.state != "none" else None
    return result


def routed_pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement", retry=False,
                author_model=None, configured=None, shape=None, ui=False, source=None, open_runs=dict, repo=None,
                quota_exception=None):
    """Apply the review assignment to the requested-level pick, using the same source in both readers."""
    source = source or dm.source_state(text, None)
    open_runs = cache(open_runs)
    result = pick(text, work_type, level, author=author, quota_lines=quota_lines, dispatcher=dispatcher, kind=kind,
                  retry=retry, author_model=author_model, configured=configured, shape=shape, ui=ui, source=source,
                  open_runs=open_runs, repo=repo, quota_exception=quota_exception)
    if (work_type is not None or not author or not result.kind.endswith("-review") or result.state != "valid"
            or source.state != "matrix" and not (source.legacy and config.usable(am.parse(text)))):
        return result
    import review_route
    authors = [author] if isinstance(author, str) else author
    try:
        assignment, = review_route.resolve_reviews(
            authors, text, quota_lines, kinds=(result.kind.removesuffix("-review"),), level=level,
            ranks={a: (rank, True) for a in authors if (rank := review_route.model_rank(a, author_model))},
            dispatcher=dispatcher, source=source,
            configured=configured, open_runs=open_runs, retry=retry)
    except review_route.UnassignedReview:
        return result  # An unassigned role keeps the ordinary install listing.
    except review_route.NoFallbackFamily:
        result.survivors.clear()
        result.rows.clear()
        result.emitted.clear()
        return result
    if not assignment.cell and assignment.reason != "assigned-higher-model":
        return result
    effective = assignment.effective + "-review"
    if assignment.borrowed or result.kind != effective or assignment.reason == "assigned-higher-model":
        # Project overrides apply only to implementation and plan. Keep the source note from
        # the original pick; the effective review row reads the same matrix and quota snapshot.
        excluded = authors if assignment.cell else [a for a in authors if a != assignment.family]
        selected = pick(text, None, assignment.selected, author=excluded, quota_lines=quota_lines,
                        dispatcher=dispatcher, kind=effective, retry=retry, author_model=author_model,
                        configured=configured, source=source, open_runs=open_runs, independent=assignment.borrowed)
        selected.note = result.note
        selected.drops = dm.dedupe_drops([(install, reason) for install, reason in result.drops
                                          if reason in (dm.QUOTA_UNREAD, dm.MODEL_NOT_OFFERED)
                                          or reason.endswith(dm.RECORDED_SUFFIX)
                                          or reason.startswith(dm.RECENT_BLOCK_DROP)]
                                         + selected.drops)
        result = selected
    return review_result(assignment, result)


def review_result(assignment, result):
    """Label an exact survivor of the selected-level pick. No assignment can add a missing tuple."""
    run = assignment.run
    if result.state != "valid" or result.kind != assignment.effective + "-review" or result.level != assignment.selected:
        raise ValueError("review assignment differs from the selected pick")
    pair = next((pair for pair in result.survivors if pair[0] == run.agent), None)
    emitted = result.emitted.get(run.agent)
    if result.rows:
        row = next((row for row in result.rows if row[:3] == (run.agent, run.model, run.effort)), None)
        if row is None:
            raise ValueError("assigned review is not a routed survivor")
        emitted = row[1:5]
        result.rows = [row] + ([] if assignment.borrowed else [other for other in result.rows if other != row])
    if pair is None or emitted is None or emitted[:2] != (run.model, run.effort):
        raise ValueError("assigned review is not a routed survivor")
    result.level = assignment.level
    result.assignment = assignment
    if assignment.borrowed:
        result.survivors = [pair]
        result.emitted = {run.agent: emitted}
    else:
        result.survivors = [pair] + [other for other in result.survivors if other != pair]
        result.emitted[run.agent] = emitted
    result.drops = [(install, reason) for install, reason in result.drops
                    if install != run.agent or reason == dm.MODEL_NOT_OFFERED or reason.endswith(dm.RECORDED_SUFFIX)
                                          or reason.startswith(dm.RECENT_BLOCK_DROP)]
    return result


def with_workspace_warning(result, install, reason):
    if reason == dm.QUOTA_UNREAD:
        return reason
    warning = dm.quota_probe.workspace_warning(result.quota_lines, family(install), install_labels(install))
    return f"{reason}; {warning}" if warning else reason


def lines(result, coordinator_install=None):
    if result.state == "noroute":
        return [result.note]
    answer = []
    rows = result.rows or [(agent, *(result.emitted.get(agent) or choice(
        agent, listed, result.kind, result.level, result.work_type, result.retry)), agent in result.fallbacks)
        for agent, listed in result.survivors]
    for agent, model, effort, why, reason, fell_back in rows:
        selection = ""
        assignment = result.assignment
        if assignment and (agent, model, effort) == (assignment.run.agent, assignment.run.model, assignment.run.effort):
            selection = (f" requested-level={result.level} selected-level={assignment.selected}"
                         f" route={assignment.reason} pick-kind={result.kind}")
        answer.append(f"{agent} {model} effort={effort} why={why}" + (" reason-required" if reason else "")
                      + (" quota-fallback" if fell_back else "")
                      + selection
                      + (" self" if agent == coordinator_install else ""))
    if result.state == "invalid":
        return [LEGACY_INVALID] + ([result.note] if result.note else [])
    answer = answer or [NO_SURVIVORS]
    if result.note:
        answer.append(result.note)
    answer += [f"drop {agent}: {with_workspace_warning(result, agent, reason)}" for agent, reason in result.drops]
    if result.kind != "base-merge":
        # Keep the ordinary output bound and report every install blocked by the freshness gate.
        answer = answer[:MAX_LINES] + [line for line in answer[MAX_LINES:]
                                      if line.endswith(f": {dm.QUOTA_UNREAD}")]
    if not rows and (wait := dm.recorded_wait(result.drops)):
        answer.append(wait)
    return answer


def rank(result, name, model):
    """(1-based rank, None) for a survivor, (0, reason) outside the set, None when there is no route."""
    if result.state != "valid":
        return None
    for position, (agent, listed) in enumerate(result.survivors, 1):
        if agent == name:
            emitted = result.emitted.get(agent) or choice(agent, listed, result.kind, result.level, result.work_type,
                                                          result.retry)
            # A confirmed matrix may list one install more than once (a plan and a run, a later model): any of its
            # entries is listed (`ledger.py start` then binds the exact entry, its phase and step).
            if model == emitted[0] or any(e.install == name and e.model == model for e in result.entries):
                return position, None
            return 0, with_workspace_warning(result, name, f"model not listed for {name}")
    for agent, reason in result.drops:
        if agent == name:
            return 0, with_workspace_warning(result, name, f"{name}: {reason}")
    return 0, with_workspace_warning(result, name, f"{name} not listed for {result.work_type or result.kind}")


def routing_evidence(text, *, environment=True):
    import quota_probe
    lines, labels = quota_probe.routing_evidence(snap=config.settings.snapshot_for(text), include_expired=True,
                                                 environment=environment)
    return dm.with_recorded_quota(lines), labels


QUOTA_AGE_MINUTES = dm.QUOTA_AGE_MINUTES


def refresh_quota(text, installs, evidence):
    """Read each overdue probe family once, then judge the stored evidence, not the command's status."""
    qp = dm.quota_probe

    def unread(lines):
        current = qp.now()
        cutoff = current - timedelta(minutes=QUOTA_AGE_MINUTES)
        fresh = {(match[1], match[2]) for line in lines
                 if (match := qp.READING.fullmatch(line)) and "unverified" not in match[4]
                 and cutoff <= qp.timestamp(match[3]) <= current}
        fresh.update(("claude", match[1]) for line in lines if (match := qp.UNLIMITED.fullmatch(line)))
        return {install: agent for install in installs
                if not dm.recent_block_drop(lines, install)
                and (agent := qp._agent(family(install))) in qp.SOURCES
                and all((agent, label) not in fresh for label in install_labels(install) or ("default",))}

    attempted = set()
    while True:
        due = unread(evidence[0])
        pending = dict.fromkeys(agent for agent in due.values() if agent not in attempted)
        if not pending:
            return evidence, due
        for agent in pending:
            qp.read_family(agent, QUOTA_AGE_MINUTES)
        attempted.update(pending)
        evidence = routing_evidence(text)


def quota_candidates(text, work_type, level, options):
    """The resolver's candidates before quota and same-family filtering."""
    kind = legacy_kind(options["kind"], options["shape"])
    source = options["source"]
    levels = (level,)
    kinds = (options["kind"],)
    if kind.endswith("-review") and options["author"] and work_type is None:
        # Independent reviews can borrow a nearby level. Docs and UI can use the code row.
        if source.state == "matrix" or source.state in ("legacy", "legacy-newer"):
            levels = range(1, 6)
        if kind in ("docs-review", "ui-review"):
            kinds += ("code-review",)

    if source.state in ("matrix", "none") and kind != "base-merge":
        if options["retry"]:
            return ()  # The confirmed route needs a retry cursor, which pick cannot supply.
        data = source.data if source.state == "matrix" else dm.default_data(text)
        ctx = dm.Context(text, data, source.state, options["dispatcher"])
        if options["repo"] is not None and source.state == "matrix":
            ctx.override, _ = dm.read_override(options["repo"], data, text)
        return dict.fromkeys(member for row_kind in kinds for at in levels
                            for _, cands, _ in dm.configured_phases(
                                ctx, row_of(row_kind, options["shape"]), at, work_type, options["ui"])
                            for cand in cands if not cand.drop
                            for member in cand.members if family(member) not in ctx.unreached)
    if source.state in ("invalid", "unsupported") and not source.legacy:
        return ()
    return dict.fromkeys(run.agent for review_kind in kinds for at in levels
                        for run in dm.legacy_runs(text, (), legacy_kind(review_kind, options["shape"]), at,
                                                  work_type, options["dispatcher"], options["retry"],
                                                  author=options["author"] if kind == "base-merge" else None)
                        if not run.drop or run.drop == dm.MODEL_NOT_OFFERED)


def repository(checkout):
    """The root of the repository holding `checkout`, or None outside one (or when it cannot be read)."""
    try:
        import git_metadata
        return str(git_metadata.checkout_dirs(checkout)[0])
    except Exception:
        return None


class QuotaExceptionRefused(ValueError):
    """An exception request exceeds the authority available for this dispatch."""


def validate_quota_exception(install, kind):
    if install is None:
        return
    if not am.NAME.fullmatch(install):
        raise QuotaExceptionRefused("--quota-exception needs a valid install name")
    if kind.endswith("-review"):
        raise QuotaExceptionRefused("--quota-exception applies to delegation outside reviews")


@contextmanager
def quota_authority(install, checkout, starts=None):
    """Check opt-in and yield the source. An afk start holds its lease lock through the ledger append."""
    import quota_turn
    from quota_probe import config as probe_config

    if not probe_config():
        raise QuotaExceptionRefused("--quota-exception needs the quota probe on")
    with quota_turn.held_mark(os.environ.get("CLAUDE_CODE_SESSION_ID")) as marked:
        if marked:
            yield {"quota_exception": "owner"}
            return
    from afk import held_quota_grant
    with ExitStack() as lease_lock:
        try:
            grant = lease_lock.enter_context(held_quota_grant(install, checkout, starts))
        except (OSError, ValueError, TypeError, RecursionError):
            raise QuotaExceptionRefused("the afk quota grant could not be read") from None
        if grant is None:
            raise QuotaExceptionRefused("--quota-exception needs a typed /delegate this turn or a live afk grant")
        yield {"quota_exception": "afk", "quota_grant": grant}


def answer(work_type, level, author=None, dispatcher=None, kind="implement", retry=False, author_model=None,
           shape=None, ui=False, quota_exception=None):
    kind_word = legacy_kind(kind, shape)
    if quota_exception is not None:
        validate_quota_exception(quota_exception, kind_word)
        with quota_authority(quota_exception, os.getcwd()):
            pass  # A query checks an afk grant without spending it.
    text = host_text()
    options = dict(author=author, dispatcher=dispatcher, kind=kind, retry=retry, author_model=author_model,
                   shape=shape, ui=ui, source=dm.load_source(text), open_runs=cache(dm.ledger_counts),
                   repo=repository("."), quota_exception=quota_exception)
    evidence = routing_evidence(text)
    unread = {}
    if dm.quota_probe.config():
        evidence, unread = refresh_quota(text, quota_candidates(text, work_type, level, options), evidence)
    lines, configured = evidence
    if unread and dm.quota_probe.config():
        missing = [dm.QUOTA_UNREAD_PREFIX + install for install in unread if install != quota_exception]
        lines = missing + list(lines)
    return routed_pick(text, work_type, level, quota_lines=lines, configured=configured, **options)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="ordered candidates for one task", allow_abbrev=False)
    p.add_argument("--kind", default="implement", choices=KIND_WORDS,
                   help="the kind of work or the resolver's row key; plan lists the plan role holder first, a review "
                        "kind the holder of that role when its line pins the model the review runs, and base-merge "
                        "only the author family")
    p.add_argument("--shape", choices=dm.SHAPES, help="the implement row's shape (implement only)")
    p.add_argument("--ui", action="store_true", help="UI work: the matrix's ui modifier (the legacy reader keeps "
                                                      "today's visual rule, selected by --type)")
    p.add_argument("--type", choices=am.TYPES, help="the work type; default: every agent line is a candidate")
    p.add_argument("--level", required=True, type=int, choices=range(1, 6))
    p.add_argument("--author", action="append", choices=config.FAMILIES, help="repeat for each author family")
    p.add_argument("--author-model", help="the highest model of that family that wrote the change, by full id; a higher "
                                          "one of the same family then stays in a review's list")
    p.add_argument("--coordinator", choices=config.FAMILIES, help="the agent dispatching; default: the one recorded on this machine")
    p.add_argument("--coordinator-install", metavar="LABEL",
                   help="exact install to mark self; default: the coordinator family's default install")
    p.add_argument("--retry", action="store_true",
                   help="the run at the printed effort fell short: one effort step up, xhigh only after high")
    p.add_argument("--quota-exception", metavar="INSTALL", help="use the typed or afk quota exception for this install")
    return parser


def main(argv=None):
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.kind == "base-merge" and not args.author:
        parser.error("base-merge requires --author")
    if args.author and (len(args.author) == 1 or not legacy_kind(args.kind).endswith("-review")):
        args.author = args.author[-1]
    if args.shape and args.kind not in ("implement", f"implement.{args.shape}"):
        parser.error("--shape applies to implement only")
    try:
        result = answer(args.type, args.level, args.author, args.coordinator, args.kind, args.retry, args.author_model,
                        args.shape, args.ui, **({"quota_exception": args.quota_exception}
                                               if args.quota_exception is not None else {}))
    except QuotaExceptionRefused as error:
        print(f"route_pick: refused: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("route_pick: routing query failed", file=sys.stderr)
        return 1
    for line in lines(result, args.coordinator_install or result.coordinator):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
