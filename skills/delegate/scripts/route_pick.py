#!/usr/bin/env python3
"""Answer the routing query from the assignment matrix and local state only.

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
Without a usable matrix the first line is `no preference: use the strength table`, except that base merges need a
matrix to route. A valid query with no survivor says so.
Only the exact coordinator install gets trailing `self`. Without an explicit label, this is the coordinator family's
default install, as named by `--coordinator` or the existing host config. No environment variable identifies the install.
Model and effort are chosen per dispatch from the work, never inherited from the coordinator's session (owner
decisions, 30/11/2026 and 01/12/2026): both come from `MATRIX`, the owner's table in `delegate` references/models.md
"Matrix", by kind, level and family. Outside base merges, a model the assignment matrix pins stays unless it is excluded or the work is
below its level (on a Claude install, Fable from 4, Mythos from 5; `why=` then says `below-level-pin`), and its effort still comes from the cell; a model id that carries its own effort suffix (`-low` ... `-xhigh`) runs at that suffix,
and Antigravity's app model at `app`. `why=` names where both came from; `reason-required` marks an effort above
`medium` or a frontier-tier model, whose dispatch line and ledger label must say why.
Only the first eligible install of each family survives (owner decision, 08/12/2026). Both routers use matrix order
from `run_choice.runs`, after role precedence. Known quota can exclude an install, but balances and open runs do not
rank installs. `ledger.py start` enforces the returned install and model set.
`--kind` also takes the resolver's row keys (`implement.<shape>`, `review.code`, `review.security`, `review.docs`,
`review.ui`, `advisor.goal`, besides `plan`, `advisor`, `mechanical` and `base-merge`); the older words stay as
aliases (proposal P7). `--shape` names the `implement` row's shape. `--ui` selects the `ui` modifier where the source
is a confirmed matrix; the legacy reader keeps today's answers, where `--type` alone selects the visual rule.
"""
import argparse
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

NO_PREFERENCE = dm.NO_PREFERENCE
NO_SURVIVORS = dm.NO_SURVIVORS
MAX_LINES = dm.PICK_LINES
# The resolver's row keys a pick can name (proposal P7); the older kind words stay as aliases.
ROW_KINDS = tuple(row for row in dm.ROWS if row not in ("advisor.choose", "committee", "image", "judge"))
KIND_WORDS = am.KINDS + EXTRA_KINDS + tuple(row for row in ROW_KINDS if row not in am.KINDS + EXTRA_KINDS)


def legacy_kind(kind, shape=None):
    """The kind word the legacy reader routes on, from an old word or a row key."""
    if kind not in KIND_WORDS:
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
        self.retry = False
        self.emitted = {}  # agent -> (model, effort, why, reason required), the line each survivor prints


def family(agent):
    """An extra command (`claude<suffix>`, `codex<suffix>`, `zcode<suffix>`) belongs to its prefix's family."""
    return config.family_of(agent)


def pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement", retry=False,
         author_model=None, configured=None, shape=None):
    """The resolver's legacy reader (`decision_matrix.legacy_pick`) in today's `Pick` shape."""
    kind = legacy_kind(kind, shape)
    if kind == "base-merge" and author not in config.FAMILIES:
        raise ValueError("base-merge requires --author")
    # `author` is one family or every author family of the change (`ledger.py start` with a repeated --author); the
    # one `author_model` ranks each of them, as before.
    authors = {family: author_model for family in ([author] if isinstance(author, str) else author or ())}
    state, entries, drops = dm.legacy_pick(text, kind, level, work_type, authors, quota_lines, dispatcher, retry,
                                           author=author if kind == "base-merge" else None, configured=configured)
    result = Pick(state, work_type, level, kind)
    result.coordinator = dispatcher or coordinator(text)
    result.retry = retry
    for entry in entries:
        result.survivors.append((entry.install, entry.listed))
        result.emitted[entry.install] = (entry.model, entry.effort, entry.why, entry.reason)
        if entry.fell_back:
            result.fallbacks.add(entry.install)
    result.drops = list(drops)
    return result


def lines(result, coordinator_install=None):
    answer = []
    for agent, listed in result.survivors:
        model, effort, why, reason = result.emitted.get(agent) or choice(
            agent, listed, result.kind, result.level, result.work_type, result.retry)
        answer.append(f"{agent} {model} effort={effort} why={why}" + (" reason-required" if reason else "")
                      + (" quota-fallback" if agent in result.fallbacks else "")
                      + (" self" if agent == coordinator_install else ""))
    answer = answer or [NO_SURVIVORS if result.state == "valid" or result.kind == "base-merge" else NO_PREFERENCE]
    if result.state == "invalid":
        answer.append("matrix invalid")
    answer += [f"drop {agent}: {reason}" for agent, reason in result.drops]
    return answer if result.kind == "base-merge" else answer[:MAX_LINES]


def rank(result, name, model):
    """(1-based rank, None) for a survivor, (0, reason) outside the set, None when there is no preference."""
    if result.state != "valid":
        return None
    for position, (agent, listed) in enumerate(result.survivors, 1):
        if agent == name:
            emitted = result.emitted.get(agent) or choice(agent, listed, result.kind, result.level, result.work_type,
                                                          result.retry)
            if model == emitted[0]:
                return position, None
            return 0, f"model not listed for {name}"
    for agent, reason in result.drops:
        if agent == name:
            return 0, f"{name}: {reason}"
    return 0, f"{name} not listed for {result.work_type or result.kind}"


def quota_lines():
    import quota_probe
    return quota_probe.status_lines()


def answer(work_type, level, author=None, dispatcher=None, kind="implement", retry=False, author_model=None,
           shape=None):
    return pick(host_text(), work_type, level, author=author, quota_lines=quota_lines(), dispatcher=dispatcher,
                kind=kind, retry=retry, author_model=author_model, shape=shape)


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
    p.add_argument("--author", choices=config.FAMILIES)
    p.add_argument("--author-model", help="the highest model of that family that wrote the change, by full id; a higher "
                                          "one of the same family then stays in a review's list")
    p.add_argument("--coordinator", choices=config.FAMILIES, help="the agent dispatching; default: the one recorded on this machine")
    p.add_argument("--coordinator-install", metavar="LABEL",
                   help="exact install to mark self; default: the coordinator family's default install")
    p.add_argument("--retry", action="store_true",
                   help="the run at the printed effort fell short: one effort step up, xhigh only after high")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.kind == "base-merge" and not args.author:
        parser.error("base-merge requires --author")
    if args.shape and args.kind not in ("implement", f"implement.{args.shape}"):
        parser.error("--shape applies to implement only")
    try:
        result = answer(args.type, args.level, args.author, args.coordinator, args.kind, args.retry, args.author_model,
                        args.shape)
    except (OSError, ValueError):
        print("route_pick: routing query failed", file=sys.stderr)
        return 1
    for line in lines(result, args.coordinator_install or result.coordinator):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
