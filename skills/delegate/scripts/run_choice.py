#!/usr/bin/env python3
"""The one answer to "what would this install really run": model, effort, quota pool and quota state per assignment line.

`route_pick.py` prints `runs`, `review_route.py` routes reviews on it and `merge_check.py`'s fallback evidence reads its
quota pools, so none of them predicts another (docs/specs/higher-model-reviews.md part F). Pure apart from
`ledger_counts`: it works on the host text, the cached quota status lines and the ledger counts it is given, reads no
other file, runs no program and makes no network call.
"""
import json
import re
import sys
from datetime import datetime, timezone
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
EXTRA_KINDS = ("mechanical",)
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
        self.reason_required = self.fell_back = self.pinned = self.handed = False


def options(agent, entry, kind, level, work_type=None, retry=False):
    """The runs one line offers, in order: its rule's or line's model, then a rule's `then` (Antigravity only). With no
    level no level-bound rule matches and a cell reads as level 3; no family's pool depends on a cell's level."""
    if entry.get("models"):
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


def five_hours_left(lines, agent):
    """The lowest 5-hour remaining percent in this install's own fresh cached reading, or None when unknown."""
    labels, name = install_labels(agent), config.family_of(agent)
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


# The ledger's agent names (`ledger.py` AGENTS) and the install each counts for when a start names none.
LEDGER_INSTALL = {"claude": "claude", "claude-session": "claude", "subagent": "claude", "codex": "codex",
                  "antigravity": "antigravity", "zcode": "zcode"}


def stale_start(record, now):
    """A start older than its hard cap (budget plus a third, at least 10 minutes); unknown stays counted. The same rule
    as `parallel_slots._stale`, copied here so that every copy of this file stands alone."""
    budget, started = record.get("budget_min"), record.get("ts")
    if type(budget) is not int or budget <= 0 or not isinstance(started, str):
        return False
    try:
        begun = datetime.fromisoformat(started)
    except ValueError:
        return False
    if begun.tzinfo is None:
        return False
    return (now - begun).total_seconds() / 60 > max(budget * 4 / 3, budget + 10)


def open_counts(raw, now=None):
    """Open dispatches per install across every project (an install's quota is shared by all of them) in the ledger's
    text or bytes: the start's `install`, else its agent's family name; a stale start is left out. {} when unreadable."""
    now = now or datetime.now(timezone.utc)
    starts, finished = {}, set()
    try:
        for line in (raw.decode("utf-8") if isinstance(raw, bytes) else raw).split("\n"):
            if not line.strip():
                continue
            record = json.loads(line)
            event = record.get("event")
            if event == "finish":
                finished.add(record["id"])
            elif event == "start":
                install = record.get("install") or LEDGER_INSTALL[record["agent"]]
                if not stale_start(record, now):
                    starts[record["id"]] = install
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}
    counts = {}
    for identity, install in starts.items():
        if identity not in finished:
            counts[install] = counts.get(install, 0) + 1
    return counts


# The ledger bound every routing count reads (`parallel_slots.LEDGER_LIMIT`, copied so every copy of this file stands
# alone): the picker and review routing must see the same counts, or tied twins split differently (PR 470).
LEDGER_LIMIT = 4 * 1024 * 1024


def ledger_counts():
    """`open_counts` of the canonical ledger, read once up to `LEDGER_LIMIT`; {} when it is missing, too large or cannot
    be read, so every install ties on this key. The one routing-count reader of `route_pick.py` and `review_route.py`."""
    try:
        import data_root as dr
        return open_counts(dr.read_data("ledger.jsonl", LEDGER_LIMIT))
    except (OSError, ValueError):
        return {}

def spread(found, matrix, kind, lines, open_runs):
    """Reorder twins (same family, same line apart from roles) among the slots they already hold: most 5-hour quota
    left first, unknown after known, then fewer open dispatches (`open_runs()`, read only when needed), then line
    order. The first run stays when it is the role's holder that `runs` moved up; when that holder is out of quota or
    below its weekly floor, its first twin that could hold the role moves up instead and is marked `handed`. The
    dropped runs follow the others in line order."""
    order = list(matrix.agents)
    holder = matrix.roles.get(kind) if kind == "plan" or kind.endswith("-review") else None
    left_runs = [run for run in found if run.drop is None]
    names = [run.agent for run in left_runs]
    groups = {}
    for agent in names:
        groups.setdefault((config.family_of(agent), line_of(matrix.agents[agent])), []).append(agent)
    out = any(run.agent == holder and run.drop in ("out of quota", "below weekly floor") for run in found)
    if not names or (not out and not any(len(group) > 1 for group in groups.values())):
        return found  # nothing to spread: the ledger is not read
    counts = open_runs() or {}
    left = {agent: five_hours_left(lines, agent) for agent in names}

    def key(agent):
        return left[agent] is None, -(left[agent] or 0), counts.get(agent, 0), order.index(agent)

    by_agent = {run.agent: run for run in left_runs}
    fixed = names[0] if names[0] == holder and (kind == "plan" or by_agent[holder].pinned) else None
    ordered = list(names)
    for group in groups.values():
        members = [agent for agent in group if agent != fixed]
        slots = [index for index, agent in enumerate(names) if agent in members]
        for index, agent in zip(slots, sorted(members, key=key)):
            ordered[index] = agent
    if out:
        twins = [agent for agent in ordered if config.family_of(agent) == config.family_of(holder)
                 and line_of(matrix.agents[agent]) == line_of(matrix.agents[holder])
                 and (kind == "plan" or by_agent[agent].pinned)]
        if twins:
            ordered.remove(twins[0])
            ordered.insert(0, twins[0])
            by_agent[twins[0]].handed = True
    return [by_agent[agent] for agent in ordered] + [run for run in found if run.drop is not None]


def runs(text, lines, kind, level, work_type=None, dispatcher=None, retry=False, configured=None, open_runs=dict):
    """One `Run` per assignment line (those that list `work_type`, when given), in preference order: the order of the
    lines, except that the holder of the `plan` role goes first for `plan`, and the holder of a review role goes first
    for that review when its line pins the model the review runs; installs of one family whose lines match apart from
    their roles then share the work, and an out holder hands its role to a twin (`spread`; owner decision, 07/12/2026).
    When it reorders, the runs that cannot take the work follow the others. `open_runs` returns the open dispatches per install
    (`open_counts`). The picker and review routing both read this order. [] without a usable matrix."""
    matrix = am.parse(text)
    if not config.usable(matrix):
        return []
    own, unreached = unreachable(text, dispatcher)
    found = []
    for agent, entry in matrix.agents.items():
        if work_type is not None and work_type not in entry["works"]:
            continue
        run, (low, high) = Run(agent), entry["levels"]
        if not low <= level <= high:
            run.drop = f"level {level} outside {low}-{high}"
        elif run.family in unreached:
            run.drop = f"unreachable from {own}"
        else:
            # Quota is judged on the model the run would print, after an excluded pin is replaced and the cell chosen.
            offered = options(agent, entry, kind, level, work_type, retry)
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
    return spread(found, matrix, kind, lines, open_runs)
