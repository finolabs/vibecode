#!/usr/bin/env python3
"""Answer the routing query from the assignment matrix and local state only.

`pick [--kind <kind>] [--type <type>] --level <1-5> [--author <family>] [--coordinator <family>]` prints at most five
lines: each surviving agent as `<agent> <model> effort=<level> why=<reason>[ reason-required][ quota-fallback]` in
preference order, then one `drop <agent>: <reason>` line per dropped agent. `--kind` (default `implement`) never
filters candidates: it chooses the model and effort each candidate would use, and `--kind plan` puts the agent
holding the `plan` role first (docs/specs/plan-kind.md); without `--type` every line is a candidate.
With no survivor, or no usable matrix, the first line is `no preference: use the strength table`.
Model and effort are chosen per dispatch from the work, never inherited from the coordinator's session (owner
decisions, 30/11/2026 and 01/12/2026): both come from `MATRIX`, the owner's table in `delegate` references/models.md
"Matrix", by kind, level and family. A model the assignment matrix pins stays unless it is excluded or the work is
below its level (on a Claude install, Fable from 4, Mythos from 5; `why=` then says `below-level-pin`), and its effort still comes from the cell; a model id that carries its own effort suffix (`-low` ... `-xhigh`) runs at that suffix,
and Antigravity's app model at `app`. `why=` names where both came from; `reason-required` marks an effort above
`medium` or a frontier-tier model, whose dispatch line and ledger label must say why.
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
# The owner's model and effort matrix (owner decision, 01/12/2026; `delegate` references/models.md "Matrix", which
# this table must match): kind -> family -> the (model, effort) of each level 1-5. Claude ids are full ids;
# Antigravity's take the effort as a suffix at print time, except the orchestrators, which set it themselves.
CLAUDE = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"}
TERRA, SOL, ASTRA, LUNA = "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6-luna"
HYDROGEN, NEON, CARBON = "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"
ORCHESTRATOR_NEON, ORCHESTRATOR_CARBON = "gemini-pro-orchestrator-neon", "gemini-pro-orchestrator"


def _row(*cells):
    return dict(enumerate(cells, 1))


H, S, O = CLAUDE["haiku"], CLAUDE["sonnet"], CLAUDE["opus"]
MATRIX = {
    "implement": {
        "claude": _row((H, "low"), (S, "medium"), (S, "medium"), (O, "medium"), (O, "high")),
        "codex": _row((TERRA, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high"), (ASTRA, "high")),
        "antigravity": _row((HYDROGEN, "low"), (HYDROGEN, "medium"), (HYDROGEN, "medium"),
                            (ORCHESTRATOR_NEON, None), (ORCHESTRATOR_CARBON, None)),
    },
    "code-review": {
        "claude": _row((S, "low"), (S, "low"), (S, "medium"), (O, "medium"), (O, "high")),
        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SOL, "high"), (ASTRA, "high")),
        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (NEON, "high"),
                            (CARBON, "high")),
    },
    "security-review": {
        "claude": _row((S, "medium"), (S, "medium"), (S, "medium"), (O, "medium"), (O, "high")),
        "codex": _row((SOL, "medium"), (SOL, "medium"), (SOL, "medium"), (SOL, "high"), (ASTRA, "high")),
        "antigravity": _row((NEON, "medium"), (NEON, "medium"), (NEON, "medium"), (CARBON, "medium"), (CARBON, "high")),
    },
    "docs-review": {
        "claude": _row((H, "low"), (H, "low"), (S, "medium"), (S, "medium"), (S, "high")),
        "codex": _row((TERRA, "low"), (TERRA, "low"), (SOL, "medium"), (SOL, "medium"), (SOL, "high")),
        "antigravity": _row((HYDROGEN, "low"), (HYDROGEN, "low"), (HYDROGEN, "medium"), (HYDROGEN, "high"),
                            (NEON, "high")),
    },
    "ui-review": {
        "claude": _row((S, "medium"), (S, "medium"), (O, "medium"), (O, "high"), (O, "high")),
        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (TERRA, "medium"), (SOL, "high"), (SOL, "high")),
        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (CARBON, "high"),
                            (CARBON, "high")),
    },
    "advisor": {
        "claude": _row((S, "low"), (S, "low"), (S, "medium"), (S, "medium"), (O, "high")),
        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SOL, "medium"), (ASTRA, "high")),
        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (NEON, "high"),
                            (CARBON, "high")),
    },
    # Planning (owner decision, 01/12/2026): Opus from level 3, because a spec error compounds into every later step
    # and planning is mostly input tokens.
    "plan": {
        "claude": _row((S, "medium"), (S, "medium"), (O, "medium"), (O, "medium"), (O, "high")),
        "codex": _row((SOL, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high"), (ASTRA, "high")),
        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (NEON, "high"),
                            (CARBON, "high")),
    },
    # Re-posts and mechanical chores; never escalated past these rows (level 5 reads as 4).
    "mechanical": {
        "claude": _row((H, "low"), (H, "low"), (S, "low"), (S, "low"), (S, "low")),
        "codex": _row((LUNA, "low"), (LUNA, "low"), (TERRA, "low"), (TERRA, "low"), (TERRA, "low")),
        "antigravity": _row((HYDROGEN, "low"), (HYDROGEN, "low"), (HYDROGEN, "medium"), (HYDROGEN, "medium"),
                            (HYDROGEN, "medium")),
    },
}
MATRIX["navigator"] = MATRIX["advisor"]
# Graphics, frontend, video and 3D work on Claude Code takes Opus at medium from level 3 (the owner's work preference).
VISUAL_TYPES = ("frontend", "design", "video", "three-d")
# Models never routed: removed by the provider, not selectable, not a diff reviewer, or dominated (models.md
# "Exclusions"); Luna only for mechanical work. A matrix pin of one of these is replaced by the table.
EXCLUDED = re.compile(r"^(?:gemini-4-argon(?:-|$)|gemini-3\.8-flash(?:-|$)|gpt-oss(?:-|$)|gemini-pro-orchestrator-argon$"
                      r"|codex-auto-review$|gpt-reserve$|gpt-6-sol$|gpt-5\.|gpt-6-astra$)")
FRONTIER = re.compile(r"(?:^|[-_.])(?:opus|fable|mythos|astra|neon|carbon|orchestrator)(?:$|[-_.])")
SUFFIX = re.compile(r"-(low|medium|high|xhigh|max)$")
# Effort ceiling (owner direction, 01/12/2026): a first dispatch runs at most `medium` up to level 3 and `high` at levels
# 4-5; `--retry` (the run at the printed effort fell short) steps one level up, and `xhigh` only after `high`.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TOP = {"claude": "xhigh", "codex": "xhigh", "antigravity": "xhigh"}
EXTRA_KINDS = ("mechanical",)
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
        self.retry = False
        self.emitted = {}  # agent -> (model, effort, why, reason required), the line each survivor prints


def family(agent):
    """An extra command (`claude<suffix>`, `codex<suffix>`, `zcode<suffix>`) belongs to its prefix's family."""
    return config.family_of(agent)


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


def install_labels(agent):
    """The quota labels that speak for one install (`review_route.install_labels`: one key per Codex install)."""
    import review_route
    return review_route.install_labels(agent)


def chosen_model(lines, agent, entry, kind, work_type, level, retry=False):
    """((listed model, emitted choice, fell_back), None) for this dispatch, or (None, reason) when the model it would
    emit is out of quota or held back by its weekly floor (`quota_probe.quota_state`, the one quota decision).

    Quota is judged on the model the line prints (after an excluded pin is replaced and the cell's default chosen);
    a rule's `then` is tried on Antigravity only."""
    import review_route
    name = family(agent)
    if entry.get("models"):
        first, fallback, _ = am.choose_model(entry, kind, work_type, level)
    else:
        first, fallback = entry.get("model"), None
    options = [(first, False)] + ([(fallback, True)] if fallback and name == "antigravity" else [])
    reason = None
    for listed, fell_back in options:
        emitted = choice(agent, listed, kind, level, work_type, retry)
        try:
            state = review_route.model_state(lines, name, emitted[0], labels=install_labels(agent))
        except (ValueError, TypeError):
            state = "unknown"
        if state == "out":
            reason = "out of quota"
        elif state == "reserve":
            reason = reason or "below weekly floor"
        else:
            return (listed, emitted, fell_back), None
    return None, reason


def out_of_quota(lines, agent):
    """Whether the install is out of quota as a whole; an unreadable status excludes nothing.

    A family-wide rate-limit marker covers every Claude install; an install with no reading is unverified, never
    excluded by another install's quota."""
    import review_route
    try:
        return review_route.model_state(lines, family(agent), None, labels=install_labels(agent)) == "out"
    except (ValueError, TypeError):
        return False


def reviews_own_family(agent, kind, model, author_model):
    """A review by a model that ranks above the named author model of its family counts
    (docs/specs/higher-model-reviews.md)."""
    import review_route
    name = family(agent)
    rank = review_route.model_rank(name, author_model)
    return kind.endswith("-review") and rank is not None and review_route.higher_model(name, model, {name: (rank, True)})


def pick(text, work_type, level, author=None, quota_lines=(), dispatcher=None, kind="implement", retry=False,
         author_model=None):
    if kind not in am.KINDS + EXTRA_KINDS:
        raise ValueError("kind")
    matrix = am.parse(text)
    state = "absent" if matrix.state == "absent" else "valid" if config.usable(matrix) else "invalid"
    result = Pick(state, work_type, level, kind)
    result.retry = retry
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
        elif (picked := chosen_model(quota_lines, agent, entry, kind, work_type, level, retry))[0] is None:
            reason = picked[1]
        elif author is not None and family(agent) == author and not reviews_own_family(
                agent, kind, picked[0][1][0], author_model):
            reason = "author family"
        else:
            chosen = picked[0]
            result.survivors.append((agent, chosen[0]))
            result.emitted[agent] = chosen[1]
            if chosen[2]:
                result.fallbacks.add(agent)
            continue
        result.drops.append((agent, reason))
    holder = matrix.roles.get("plan") if kind == "plan" else None
    result.survivors.sort(key=lambda survivor: survivor[0] != holder)  # stable: the rest keep line order
    return result


def cell(name, kind, work_type, level):
    """(model, effort) of the matrix cell, or None for a family the matrix does not cover (ZCode)."""
    rows = MATRIX.get(kind, MATRIX["implement"]).get(name)
    if rows is None:
        return None
    model, effort = rows[level]
    if name == "claude" and kind == "implement" and work_type in VISUAL_TYPES and level == 3:
        model, effort = O, "medium"
    if name == "codex" and kind == "implement" and work_type == "transcription":
        model, effort = (TERRA, "low") if level <= 3 else (SOL, "medium")
    return model, effort


def capped(effort, level, retry, top):
    """The effort a dispatch may run at: the first run is held to the ceiling, a retry steps one level up."""
    first = EFFORTS[min(EFFORTS.index(effort), EFFORTS.index("medium" if level <= 3 else "high"))]
    if not retry:
        return first
    return EFFORTS[min(EFFORTS.index(first) + 1, EFFORTS.index(top))]


def choice(agent, model, kind, level, work_type=None, retry=False):
    """(model, effort, why, reason required) for one candidate: a matrix pin keeps its model, the cell gives the effort."""
    name = "zcode" if agent.startswith("zcode") else family(agent)
    if model == "app":
        return "app", "app", "matrix-model,app-effort", False
    if model == "default" and name == "antigravity":
        # The host's own default model: no model id to suffix, and its quota is judged like `app` (every pool).
        return "default", "none", "matrix-model,no-effort-flag", False
    import review_route
    easy = name == "claude" and review_route.below_floor(model, level)
    excluded = easy or bool(model) and bool(EXCLUDED.search(model) or (model == LUNA and kind != "mechanical"))
    found = cell(name, kind, work_type, level)
    if found is None:
        if excluded:
            return "default", "none", "excluded-pin,no-effort-flag", False
        return model or "default", "none", ("matrix-model," if model else "") + "no-effort-flag", False
    table_model, effort = found
    if model and not excluded:
        suffix = SUFFIX.search(model)
        source = "matrix-model"
    else:
        model, suffix = table_model, None
        source = f"{'below-level' if easy else 'excluded'}-pin,matrix-{kind}-{level}" if excluded else f"matrix-{kind}-{level}"
    if suffix:
        effort = suffix.group(1)
    if effort is None and "orchestrator" not in model:
        # A pinned non-orchestrator model in a cell that names an orchestrator runs at the level's ceiling.
        effort = "medium" if level <= 3 else "high"
    if effort is None:
        effort, notes = "planner", f"level-{level}"
    else:
        wanted = effort
        if kind == "mechanical":
            retry = False  # mechanical work is never escalated
        top = "high" if CARBON in model else TOP.get(name, "xhigh")
        effort = capped(effort, level, retry, top)
        notes = "model-suffix" if suffix else f"level-{level}"
        if EFFORTS.index(effort) < EFFORTS.index(wanted):
            notes += ",capped"
        if retry:
            notes += ",retry"
        if suffix:
            model = model[:suffix.start()] + f"-{effort}"
        elif name == "antigravity" and "orchestrator" not in model:
            # Antigravity reads the effort from the model id only, so a suffixless pin gets the routed suffix.
            model = f"{model}-{effort}"
            if source == "matrix-model":
                notes += ",suffix-added"
    why = f"{source},{notes}"
    return model, effort, why, effort in ("high", "xhigh", "max") or bool(FRONTIER.search(model.lower()))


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
    return answer[:MAX_LINES]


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
                kind=kind, retry=retry, author_model=author_model)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="ordered candidates for one task", allow_abbrev=False)
    p.add_argument("--kind", default="implement", choices=am.KINDS + EXTRA_KINDS,
                   help="the kind of work; chooses the model and effort, never the candidates; plan lists the plan role holder first")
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
