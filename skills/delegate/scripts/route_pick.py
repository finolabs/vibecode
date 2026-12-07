#!/usr/bin/env python3
"""Answer the routing query from the assignment matrix and local state only.

`pick [--kind <kind>] [--type <type>] --level <1-5> [--author <family>] [--coordinator <family>]` prints at most five
lines (six when a review role's holder moved up from beyond the fifth): each surviving agent as `<agent> <model> effort=<level> why=<reason>[ reason-required][ quota-fallback]` in
preference order (`run_choice.runs`, which review routing reads too), then one `drop <agent>: <reason>` line per
dropped agent. `--kind` (default `implement`) never filters candidates: it chooses the model and effort each candidate would use, and `--kind plan` puts the agent
holding the `plan` role first (docs/specs/plan-kind.md), and a review kind the holder of that review role when its
line pins the model the review runs (docs/specs/higher-model-reviews.md part F); without `--type` every line is a candidate.
With no survivor, or no usable matrix, the first line is `no preference: use the strength table`.
Model and effort are chosen per dispatch from the work, never inherited from the coordinator's session (owner
decisions, 30/11/2026 and 01/12/2026): both come from `MATRIX`, the owner's table in `delegate` references/models.md
"Matrix", by kind, level and family. A model the assignment matrix pins stays unless it is excluded or the work is
below its level (on a Claude install, Fable from 4, Mythos from 5; `why=` then says `below-level-pin`), and its effort still comes from the cell; a model id that carries its own effort suffix (`-low` ... `-xhigh`) runs at that suffix,
and Antigravity's app model at `app`. `why=` names where both came from; `reason-required` marks an effort above
`medium` or a frontier-tier model, whose dispatch line and ledger label must say why.
Installs of one family whose matrix lines match apart from their roles share new runs (owner decision, 07/12/2026,
replacing the decision of 03/12/2026): among them, the install with the most 5-hour quota left in its fresh cached
reading goes first, then the one with fewer open dispatches in the ledger, then line order; a missing or stale
reading sorts after known ones. A role's holder stays first for its role until it is out of quota (or below its weekly
floor); then the first of those twins takes its place.
It reads the canonical host config, the cached quota status and the canonical ledger, runs no program, reads no
repository, makes no network call and prints no path. A preference never blocks and never grants anything.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
import review_config as config
import run_choice
from run_choice import (EXTRA_KINDS, MATRIX, ORCHESTRATOR_CARBON, ORCHESTRATOR_NEON, SUFFIX, capped, cell, choice,  # noqa: F401
                        coordinator, install_labels, unreachable)

NO_PREFERENCE = "no preference: use the strength table"
MAX_LINES = 5


class Pick:
    def __init__(self, state, work_type, level, kind="implement"):
        self.state = state
        self.work_type = work_type
        self.level = level
        self.kind = kind
        self.listed = []
        self.survivors = []
        self.fallbacks = set()  # survivors whose model is a rule's `then`, chosen because the first was out of quota
        self.drops = []
        self.retry = False
        self.limit = MAX_LINES  # one more when a review role's holder moved ahead of a full list
        self.emitted = {}  # agent -> (model, effort, why, reason required), the line each survivor prints
        self.pinned = set()  # survivors whose line pins the model this work runs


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


def line_of(entry):
    """A matrix line without its roles: two installs of one family with the same line take the same work."""
    return json.dumps({key: value for key, value in entry.items() if key != "roles"}, sort_keys=True)


def five_hours_left(lines, agent):
    """The lowest 5-hour remaining percent in this install's own fresh cached reading, or None when unknown."""
    import quota_probe
    labels, name = install_labels(agent), family(agent)
    if labels is None:
        return None
    found = None
    for line in lines:
        match = quota_probe.READING.fullmatch(line)
        if not match or match[1] != quota_probe._agent(name) or match[2] not in labels:
            continue
        if quota_probe.install_state(match[4], match[3], name) == "unknown":
            continue  # stale, from the future or unparsable
        for part in match[4].split("; "):
            pool = quota_probe.POOL.fullmatch(part)
            if pool and pool[2] == "5h":
                found = float(pool[3]) if found is None else min(found, float(pool[3]))
    return found


def spread(result, matrix, quota_lines, open_runs):
    """Reorder twins (same family, same line apart from roles) among the slots they already hold: most 5-hour quota
    left first, unknown after known, then fewer open dispatches, then line order. The first survivor stays when it is
    a role's holder that `run_choice.runs` moved up; when that holder is out, its first twin moves up instead."""
    order = list(matrix.agents)
    holder = matrix.roles.get(result.kind) if result.kind == "plan" or result.kind.endswith("-review") else None
    names = [agent for agent, _ in result.survivors]
    groups = {}
    for agent in names:
        groups.setdefault((family(agent), line_of(matrix.agents[agent])), []).append(agent)
    dropped = dict(result.drops)
    out = dropped.get(holder) in ("out of quota", "below weekly floor")
    if not out and not any(len(group) > 1 for group in groups.values()):
        return False  # nothing to spread: the ledger is not read
    counts = open_runs() or {}
    left = {agent: five_hours_left(quota_lines, agent) for agent in names}

    def key(agent):
        return left[agent] is None, -(left[agent] or 0), counts.get(agent, 0), order.index(agent)

    fixed = names[0] if names[0] == holder and (result.kind == "plan" or names[0] in result.pinned) else None
    by_agent = dict(result.survivors)
    ordered = list(names)
    for group in groups.values():
        members = [agent for agent in group if agent != fixed]
        slots = [index for index, agent in enumerate(names) if agent in members]
        for index, agent in zip(slots, sorted(members, key=key)):
            ordered[index] = agent
    handed = False
    if out:
        twins = [agent for agent in ordered if family(agent) == family(holder)
                 and line_of(matrix.agents[agent]) == line_of(matrix.agents[holder])
                 and (result.kind == "plan" or agent in result.pinned)]
        if twins:
            ordered.remove(twins[0])
            ordered.insert(0, twins[0])
            handed = True
    result.survivors = [(agent, by_agent[agent]) for agent in ordered]
    return handed


def open_counts(raw, now=None):
    """Open dispatches per install across every project (an install's quota is shared by all of them): the start's
    `install`, else its agent's family name; a stale start (`parallel_slots._stale`) is left out. {} when unreadable."""
    import parallel_slots as slots
    now = now or datetime.now(timezone.utc)
    starts, finished = {}, set()
    try:
        for line in raw.decode("utf-8").split("\n"):
            if not line.strip():
                continue
            record = json.loads(line)
            event = record.get("event")
            if event == "finish":
                finished.add(record["id"])
            elif event == "start":
                install = record.get("install") or slots.AGENTS[record["agent"]]
                if not slots._stale(record, now):
                    starts[record["id"]] = install
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}
    counts = {}
    for identity, install in starts.items():
        if identity not in finished:
            counts[install] = counts.get(install, 0) + 1
    return counts


def ledger_counts():
    """`open_counts` of the canonical ledger; {} when it cannot be read, so every install ties on this key."""
    try:
        import data_root as dr
        import parallel_slots as slots
        return open_counts(dr.read_data("ledger.jsonl", slots.LEDGER_LIMIT))
    except (OSError, ValueError):
        return {}


def pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement", retry=False,
         author_model=None, open_runs=dict):
    if kind not in am.KINDS + EXTRA_KINDS:
        raise ValueError("kind")
    matrix = am.parse(text)
    state = "absent" if matrix.state == "absent" else "valid" if config.usable(matrix) else "invalid"
    result = Pick(state, work_type, level, kind)
    result.retry = retry
    if state != "valid":
        return result
    for run in run_choice.runs(text, quota_lines, kind, level, work_type, dispatcher, retry):
        result.listed.append(run.agent)
        if run.drop is None and run.family == author and not reviews_own_family(run.agent, kind, run.model, author_model):
            run.drop = "author family"
        if run.drop is not None:
            result.drops.append((run.agent, run.drop))
            continue
        result.survivors.append((run.agent, run.listed))
        result.emitted[run.agent] = (run.model, run.effort, run.why, run.reason_required)
        if run.pinned:
            result.pinned.add(run.agent)
        if run.fell_back:
            result.fallbacks.add(run.agent)
    handed = bool(result.survivors) and spread(result, matrix, quota_lines, open_runs)
    order = list(matrix.agents)
    agents = sorted((agent for agent, _ in result.survivors), key=order.index)
    if (kind.endswith("-review") or handed) and agents and agents.index(result.survivors[0][0]) >= MAX_LINES:
        result.limit += 1  # the holder takes no line from an install that was listed before it moved
    result.drops.sort(key=lambda drop: order.index(drop[0]))
    return result


def lines(result):
    answer = []
    for agent, listed in result.survivors:
        model, effort, why, reason = result.emitted.get(agent) or choice(
            agent, listed, result.kind, result.level, result.work_type, result.retry)
        answer.append(f"{agent} {model} effort={effort} why={why}" + (" reason-required" if reason else "")
                      + (" quota-fallback" if agent in result.fallbacks else ""))
    answer = answer or [NO_PREFERENCE]
    if result.state == "invalid":
        answer.append("matrix invalid")
    answer += [f"drop {agent}: {reason}" for agent, reason in result.drops]
    return answer[:result.limit]


def rank(result, name, model):
    """(1-based rank, None) for a survivor, (0, reason) outside the set, None when there is no preference."""
    if not result.survivors:
        return None
    for position, (agent, listed) in enumerate(result.survivors, 1):
        if agent == name:
            emitted = result.emitted.get(agent) or choice(agent, listed, result.kind, result.level, result.work_type,
                                                          result.retry)
            if listed is None or model == emitted[0]:
                return position, None
            return 0, f"model not listed for {name}"
    for agent, reason in result.drops:
        if agent == name:
            return 0, f"{name}: {reason}"
    return 0, f"{name} not listed for {result.work_type or result.kind}"


def host_text():
    return config.host_text()


def quota_lines():
    import quota_probe
    return quota_probe.status_lines()


def answer(work_type, level, author=None, dispatcher=None, kind="implement", retry=False, author_model=None):
    return pick(host_text(), work_type, level, author=author, quota_lines=quota_lines(), dispatcher=dispatcher,
                kind=kind, retry=retry, author_model=author_model, open_runs=ledger_counts)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="ordered candidates for one task", allow_abbrev=False)
    p.add_argument("--kind", default="implement", choices=am.KINDS + EXTRA_KINDS,
                   help="the kind of work; chooses the model and effort, never the candidates; plan lists the plan role holder first, a review "
                        "kind the holder of that role when its line pins the model the review runs")
    p.add_argument("--type", choices=am.TYPES, help="the work type; default: every agent line is a candidate")
    p.add_argument("--level", required=True, type=int, choices=range(1, 6))
    p.add_argument("--author", choices=config.FAMILIES)
    p.add_argument("--author-model", help="the highest model of that family that wrote the change, by full id; a higher "
                                          "one of the same family then stays in a review's list")
    p.add_argument("--coordinator", choices=config.FAMILIES, help="the agent dispatching; default: the one recorded on this machine")
    p.add_argument("--retry", action="store_true",
                   help="the run at the printed effort fell short: one effort step up, xhigh only after high")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    for line in lines(answer(args.type, args.level, args.author, args.coordinator, args.kind, args.retry,
                             args.author_model)):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
