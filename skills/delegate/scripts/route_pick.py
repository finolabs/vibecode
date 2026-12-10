#!/usr/bin/env python3
"""Answer the routing query from the assignment matrix and local state only.

`pick [--kind <kind>] [--type <type>] --level <1-5> [--author <family>] [--coordinator <family>]
[--coordinator-install <label>]` prints each surviving agent as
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
"""
import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
from review_limits import routing_host_text as host_text
import review_config as config
import run_choice
from run_choice import (EXTRA_KINDS, MATRIX, ORCHESTRATOR_CARBON, ORCHESTRATOR_NEON, SUFFIX, capped, cell, choice,  # noqa: F401
                        coordinator, install_labels, unreachable)

NO_PREFERENCE = "no preference: use the strength table"
NO_SURVIVORS = "no eligible runner"
MAX_LINES = 5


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


def reviews_own_family(agent, kind, model, author_model):
    """A review by a model that ranks above the named author model of its family counts
    (docs/specs/higher-model-reviews.md)."""
    import review_route
    name = family(agent)
    rank = review_route.model_rank(name, author_model)
    return kind.endswith("-review") and rank is not None and review_route.higher_model(name, model, {name: (rank, True)})


def pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement", retry=False,
         author_model=None, configured=None):
    if kind not in am.KINDS + EXTRA_KINDS:
        raise ValueError("kind")
    if kind == "base-merge" and author not in config.FAMILIES:
        raise ValueError("base-merge requires --author")
    matrix = am.parse(text)
    state = "absent" if matrix.state == "absent" else "valid" if config.usable(matrix) else "invalid"
    result = Pick(state, work_type, level, kind)
    result.coordinator = dispatcher or coordinator(text)
    result.retry = retry
    if state != "valid":
        return result
    review = kind.endswith("-review")
    # `author` is one family or every author family of the change (`ledger.py start` with a repeated --author).
    authors = {author} if isinstance(author, str) else set(author or ())
    families = set()
    runs = run_choice.runs(text, quota_lines, kind, level, work_type, dispatcher, retry, configured, author=author)
    if review:
        # Review routing spends the weekly reserve only when it has no ordinary install of that family.
        runs.sort(key=lambda run: run.state == "reserve")
    for run in runs:
        reserve = review and run.state == "reserve"
        if reserve:
            run.drop = None
        if kind != "base-merge" and run.drop is None and run.family in authors and (
                reserve or not reviews_own_family(run.agent, kind, run.model, author_model)):
            run.drop = "author family"
        if run.drop is None and run.family in families:
            run.drop = "earlier eligible install of the same family"
        if run.drop is not None:
            result.drops.append((run.agent, run.drop))
            continue
        families.add(run.family)
        result.survivors.append((run.agent, run.listed))
        result.emitted[run.agent] = (run.model, run.effort, run.why, run.reason_required)
        if run.fell_back:
            result.fallbacks.add(run.agent)
    order = list(matrix.agents)
    result.drops.sort(key=lambda drop: order.index(drop[0]))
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


def answer(work_type, level, author=None, dispatcher=None, kind="implement", retry=False, author_model=None):
    return pick(host_text(), work_type, level, author=author, quota_lines=quota_lines(), dispatcher=dispatcher,
                kind=kind, retry=retry, author_model=author_model)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="ordered candidates for one task", allow_abbrev=False)
    p.add_argument("--kind", default="implement", choices=am.KINDS + EXTRA_KINDS,
                   help="the kind of work; plan lists the plan role holder first, a review kind the holder of that role "
                        "when its line pins the model the review runs, and base-merge only the author family")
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
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.kind == "base-merge" and not args.author:
        parser.error("base-merge requires --author")
    try:
        result = answer(args.type, args.level, args.author, args.coordinator, args.kind, args.retry, args.author_model)
    except (OSError, ValueError):
        print("route_pick: routing query failed", file=sys.stderr)
        return 1
    for line in lines(result, args.coordinator_install or result.coordinator):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
