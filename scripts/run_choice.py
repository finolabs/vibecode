#!/usr/bin/env python3
"""The one answer to "what would this install really run": model, effort, quota pool and quota state per assignment line.

`route_pick.py` prints `runs`, `review_route.py` routes reviews on it and `merge_check.py`'s fallback evidence reads its
quota pools, so none of them predicts another (docs/specs/higher-model-reviews.md part F).
It uses only the host text and cached quota status lines it is given.
"""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
import quota_probe
import review_config as config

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
EXTRA_KINDS = ("mechanical", "base-merge")
DISPLAY = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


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


def quota_pool(family, model):
    """The Antigravity pool a model spends, or None when it is unknown (the `app`, unset or `default` model)."""
    if family != "antigravity" or model in (None, "app", "default"):
        return None
    return am.pool(model)


def model_state(lines, family, model=None, current=None, labels=None, configured=None):
    """`quota_probe.quota_state` for one family's run of `model`: the one quota decision (routing-resolver.md)."""
    return quota_probe.quota_state(lines, family, pool=quota_pool(family, model), labels=labels,
                                   configured=configured, current=current)


# The lowest work level Claude's strongest models run at (owner decision, 03/12/2026; docs/specs/higher-model-reviews.md).
LEVEL_FLOOR = {"fable": 4, "mythos": 5}


def below_floor(model, level):
    """Whether the work is too easy for this model of a Claude install, however the pin spells it."""
    words = re.findall(r"[a-z]+", model.lower()) if isinstance(model, str) else ()
    return any(level < LEVEL_FLOOR[word] for word in words if word in LEVEL_FLOOR)


def install_labels(agent):
    """The quota labels that speak for one install, or None for the whole family. A Claude install reads only its own
    label (`claude`: `default` or `claude`; `claude<suffix>`: `<suffix>` or the full name). A Codex install has one
    key (codex-installs.md): `codex` reads `default`, `codex<suffix>` reads `<suffix>` (`codexdefault` is reserved)."""
    name = config.family_of(agent)
    if name == "codex":
        return ("default",) if agent == "codex" else (agent[len("codex"):],)
    if name != "claude":
        return None
    return ("default", "claude") if agent == "claude" else (agent[len("claude"):], agent)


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
    name = config.family_of(agent)
    if model == "app":
        return "app", "app", "matrix-model,app-effort", False
    if model == "default" and name == "antigravity":
        # The host's own default model: no model id to suffix, and its quota is judged like `app` (every pool).
        return "default", "none", "matrix-model,no-effort-flag", False
    easy = name == "claude" and below_floor(model, level)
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


class Run:
    """One assignment line's answer for one piece of work. `drop` is why it cannot take the work, or None; `state` is the
    quota state of the model below. An install the level or reachability rules out has no model."""

    def __init__(self, agent):
        self.agent, self.family = agent, config.family_of(agent)
        self.listed = self.model = self.effort = self.why = self.pool = self.state = self.drop = None
        self.reason_required = self.fell_back = self.pinned = False


def options(agent, entry, kind, level, work_type=None, retry=False):
    """The runs one line offers, in order: its rule's or line's model, then a rule's `then` (Antigravity only). With no
    level no level-bound rule matches and a cell reads as level 3; no family's pool depends on a cell's level."""
    if kind == "base-merge":
        # Base merges take the lowest mechanical cell, never an assignment pin or a retry escalation.
        kind, level = "mechanical", entry["levels"][0]
        if cell(config.family_of(agent), kind, work_type, level) is None:
            return []
        first, fallback = None, None
    elif entry.get("models"):
        first, fallback, _ = am.choose_model(entry, kind, work_type, level)
    else:
        first, fallback = entry.get("model"), None
    found = []
    for listed, fell_back in [(first, False)] + ([(fallback, True)] if fallback else []):
        run = Run(agent)
        if fell_back and run.family != "antigravity":
            continue
        run.listed, run.fell_back = listed, fell_back
        run.model, run.effort, run.why, run.reason_required = choice(agent, listed, kind, level or 3, work_type, retry)
        run.pinned = run.why.startswith("matrix-model,")
        run.pool = quota_pool(run.family, run.model)
        found.append(run)
    return found


def option_state(lines, run, configured=None):
    """The quota state of one run on its own install; an unreadable status excludes nothing."""
    try:
        return model_state(lines, run.family, run.model, labels=install_labels(run.agent), configured=configured)
    except (ValueError, TypeError):
        return "unknown"


def line_of(entry):
    """A matrix line without its roles: two installs of one family with the same line take the same work."""
    return json.dumps({key: value for key, value in entry.items() if key != "roles"}, sort_keys=True)


def runs(text, lines, kind, level, work_type=None, dispatcher=None, retry=False, configured=None, *, author=None):
    """Return assignment lines in matrix order, with the runnable plan holder or pinned review holder first.
    A holder out of quota or below its weekly floor hands off to the first eligible matching line of its family.
    Remaining quota above the cutoff and open-run counts never reorder installs (owner decision, 08/12/2026)."""
    base_merge = kind == "base-merge"
    if base_merge and author not in config.FAMILIES:
        raise ValueError("base-merge requires --author")
    matrix = am.parse(text)
    if not config.usable(matrix):
        return []
    own, unreached = unreachable(text, dispatcher)
    found = []
    for agent, entry in matrix.agents.items():
        run, (low, high) = Run(agent), entry["levels"]
        if base_merge and run.family != author:
            run.drop = "not the author family"
        elif work_type is not None and work_type not in entry["works"]:
            continue
        elif not base_merge and not low <= level <= high:
            run.drop = f"level {level} outside {low}-{high}"
        elif run.family in unreached:
            run.drop = f"unreachable from {own}"
        else:
            # Quota is judged on the model the run would print, after an excluded pin is replaced and the cell chosen.
            offered = options(agent, entry, kind, level, work_type, retry)
            if not offered:
                run.drop = "no mechanical matrix cell"
                found.append(run)
                continue
            for option in offered:
                option.state = option_state(lines, option, (configured or {}).get(option.family))
            left = [option for option in offered if option.state not in ("out", "reserve")]
            held = [option for option in offered if option.state == "reserve"]
            run = (left or held or offered)[0]
            if not left:
                run.drop = "out of quota" if any(o.state == "out" for o in offered) else "below weekly floor"
        found.append(run)
    holder = matrix.roles.get(kind) if kind == "plan" or kind.endswith("-review") else None
    found.sort(key=lambda run: not (run.agent == holder and run.drop is None and (kind == "plan" or run.pinned)))
    if any(run.agent == holder and run.drop in ("out of quota", "below weekly floor") for run in found):
        twin = next((run for run in found if run.drop is None and run.family == config.family_of(holder)
                     and line_of(matrix.agents[run.agent]) == line_of(matrix.agents[holder])
                     and (kind == "plan" or run.pinned)), None)
        if twin is not None:
            found.remove(twin)
            found.insert(0, twin)
    return found
