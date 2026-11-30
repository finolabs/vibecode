#!/usr/bin/env python3
"""Answer the routing query from the assignment matrix and local state only.

`pick [--kind <kind>] [--type <type>] --level <1-5> [--author <family>] [--coordinator <family>]` prints at most five
lines: each surviving agent as `<agent> <model or default> effort=<level>[ reason-required][ quota-fallback]` in
preference order, then one
`drop <agent>: <reason>` line per dropped agent. `--kind` (default `implement`) never filters candidates: it only
chooses, through the line's `models` rules, the model each candidate would use; without `--type` every line is a
candidate.
With no survivor, or no usable matrix, the first line is `no preference: use the strength table`.
The effort is `medium` for levels 1-3 and `high` for 4-5 (`delegate` "Decision matrix"); a model id that carries its
own effort suffix (`-low`, `-medium`, `-high`, as Antigravity's do) runs at that suffix. `reason-required` marks an
effort above `medium` or a frontier-tier model: the dispatch line and the ledger label must say why (owner decision,
30/11/2026).
It reads the canonical host config and the cached quota status, runs no program, reads no repository,
makes no network call and prints no path. A preference never blocks and never grants anything.
"""
import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
import review_config as config

NO_PREFERENCE = "no preference: use the strength table"
# `delegate` references/models.md "Tiers": the frontier-tier model names (Claude Opus and Fable, Codex Astra).
FRONTIER = re.compile(r"(?:^|[-_.])(?:opus|fable|astra)(?:$|[-_.])")
SUFFIX = re.compile(r"-(low|medium|high|xhigh|max)$")
MAX_LINES = 5
DISPLAY = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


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


def family(agent):
    """An extra Claude Code command (`claude<suffix>`) belongs to the claude family."""
    return agent if agent in config.FAMILIES else "claude"


def coordinator(text):
    lines = config.section(text, "Agents on this machine", 30) or []
    for line in lines:
        match = re.fullmatch(r"Coordinator: (.+?)\s*", line)
        if match:
            name = match[1]
            return DISPLAY.get(name, name if name in config.FAMILIES else None)
    return None


def unreachable(text, own=None):
    """Families the `## Coordinators and reach` row of this coordinator marks `no`; anything else excludes nothing.

    The dispatching coordinator wins when known; the one recorded on this machine is the fallback."""
    own = own or coordinator(text)
    lines = config.section(text, "Coordinators and reach", 30)
    if own is None or lines is None:
        return own, set()
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines if line.strip().startswith("|")]
    if not rows or rows[0][:1] != ["Coordinator"]:
        return own, set()
    columns = [DISPLAY.get(c) for c in rows[0]]
    blocked = set()
    for cells in rows[1:]:
        if DISPLAY.get(cells[0]) != own or len(cells) != len(columns):
            continue
        for name, cell in zip(columns[1:], cells[1:]):
            if name and re.match(r"no\b", cell.lower()):
                blocked.add(name)
    return own, blocked


def install_lines(lines, agent):
    """The status lines that speak for one install: a Claude install reads only its own label, plus markers."""
    if family(agent) != "claude":
        return list(lines)
    labels = ("default", "claude") if agent == "claude" else (agent[len("claude"):], agent)
    return [line for line in lines if "rate-limit marker" in line
            or any(line.startswith(f"Quota claude/{label}:") for label in labels)]


def chosen_model(lines, agent, entry, kind, work_type, level):
    """(model, fell_back) for this dispatch, or None when the model it would use is out of quota."""
    import review_route
    try:
        return review_route.model_for(install_lines(lines, agent), family(agent), entry, kind, work_type, level)
    except (ValueError, TypeError):
        return am.choose_model(entry, kind, work_type, level)[0], False


def out_of_quota(lines, agent):
    """Reuse review routing's reading of the cached status; an unreadable status excludes nothing.

    Each Claude install has its own quota: `claude` reads the label `default` or `claude`, and `claude<suffix>` the
    label `<suffix>` or the full name. A family-wide rate-limit marker covers all of them; an install with no
    reading is unverified, never excluded by another install's quota."""
    import review_route
    try:
        return family(agent) in review_route.blocked_families(install_lines(lines, agent))
    except (ValueError, TypeError):
        return False


def pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement"):
    if kind not in am.KINDS:
        raise ValueError("kind")
    matrix = am.parse(text)
    state = "absent" if matrix.state == "absent" else "valid" if config.usable(matrix) else "invalid"
    result = Pick(state, work_type, level, kind)
    if state != "valid":
        return result
    own, unreached = unreachable(text, dispatcher)
    for agent, entry in matrix.agents.items():
        if work_type is not None and work_type not in entry["works"]:
            continue
        result.listed.append(agent)
        low, high = entry["levels"]
        if not low <= level <= high:
            reason = f"level {level} outside {low}-{high}"
        elif family(agent) in unreached:
            reason = f"unreachable from {own}"
        elif (chosen := chosen_model(quota_lines, agent, entry, kind, work_type, level)) is None:
            reason = "out of quota"
        elif author is not None and family(agent) == author:
            reason = "author family"
        else:
            result.survivors.append((agent, chosen[0]))
            if chosen[1]:
                result.fallbacks.add(agent)
            continue
        result.drops.append((agent, reason))
    return result


def effort(model, level):
    """(effort, reason required) for one candidate: the model's own suffix wins over the level's default."""
    suffix = SUFFIX.search(model or "")
    level_effort = suffix.group(1) if suffix else "medium" if level <= 3 else "high"
    return level_effort, level_effort not in ("low", "medium") or bool(FRONTIER.search((model or "").lower()))


def lines(result):
    answer = []
    for agent, model in result.survivors:
        level_effort, reason = effort(model, result.level)
        answer.append(f"{agent} {model or 'default'} effort={level_effort}" + (" reason-required" if reason else "")
                      + (" quota-fallback" if agent in result.fallbacks else ""))
    answer = answer or [NO_PREFERENCE]
    if result.state == "invalid":
        answer.append("matrix invalid")
    answer += [f"drop {agent}: {reason}" for agent, reason in result.drops]
    return answer[:MAX_LINES]


def rank(result, name, model):
    """(1-based rank, None) for a survivor, (0, reason) outside the set, None when there is no preference."""
    if not result.survivors:
        return None
    for position, (agent, listed) in enumerate(result.survivors, 1):
        if agent == name:
            if listed is None or listed == model:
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


def answer(work_type, level, author=None, dispatcher=None, kind="implement"):
    return pick(host_text(), work_type, level, author=author, quota_lines=quota_lines(), dispatcher=dispatcher,
                kind=kind)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="ordered candidates for one task", allow_abbrev=False)
    p.add_argument("--kind", default="implement", choices=am.KINDS,
                   help="the kind of work; chooses the model through `models` rules, never the candidates")
    p.add_argument("--type", choices=am.TYPES, help="the work type; default: every agent line is a candidate")
    p.add_argument("--level", required=True, type=int, choices=range(1, 6))
    p.add_argument("--author", choices=config.FAMILIES)
    p.add_argument("--coordinator", choices=config.FAMILIES, help="the agent dispatching; default: the one recorded on this machine")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    for line in lines(answer(args.type, args.level, args.author, args.coordinator, args.kind)):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
