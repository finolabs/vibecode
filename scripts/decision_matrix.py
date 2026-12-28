#!/usr/bin/env python3
"""The one resolver of helper, model and effort choices (docs/specs/decision-matrix.md).

Dark in this version: no consumer calls it yet (pull request 1 of part L). It answers from one of the source states
of part E7: `decision-matrix.json` in the data root (state `matrix`), today's `## Assignment matrix` read exactly as
`run_choice.runs` and `route_pick.pick` read it (state `legacy`), or neither (state `none`). The built-in table and
the catalog come from `matrix_defaults.json` beside this file, generated once from `run_choice.MATRIX`.

Pure apart from reading its inputs: the canonical host config, the matrix file, the defaults file, the cached quota
status, the ledger's open dispatches and, with `--repo`, the repository's approved project settings. It runs no
program, makes no network call, writes nothing and never prints a path or the text of a rejected file.
"""
import argparse
import copy
import fnmatch
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assignments as am  # noqa: E402  the legacy reader keeps today's parser
import quota_probe  # noqa: E402
import review_config as config  # noqa: E402

DEFAULTS_FILE = "matrix_defaults.json"
MATRIX_FILE = "decision-matrix.json"
SIZE_CAP = 65536
SCHEMA = 1
NO_ELIGIBLE = "no eligible candidate"
LEGACY_INVALID = "matrix invalid; no route, run /setup delegation"


def load_defaults(path=None):
    with open(path or HERE / DEFAULTS_FILE, encoding="utf-8") as handle:
        return json.load(handle)


D = load_defaults()
FAM = D["families"]
SCALE = tuple(D["scale"])
UNAVAILABLE = re.compile(D["unavailable"])
FRONTIER = re.compile(D["frontier_pattern"])
SUFFIX = re.compile(D["suffix_pattern"])
LEVEL_FLOOR = D["level_floor"]
TOP = D["top"]
VISUAL = D["visual"]
TRANSCRIPTION = D["transcription"]
CARBON = next(m for m, i in FAM["antigravity"]["models"].items() if m.startswith("gemini-") and i.get("top") == "high")
LUNA = next(m for m, i in FAM["codex"]["models"].items() if i.get("mechanical_only"))
TIERS = ("fast", "strong", "frontier")
FAMILY_ORDER = tuple(D["contrast_order"])

# Part E1: the row vocabulary. The value is the level axis, None for a row without one.
SHAPES = ("mechanical", "feature", "fix", "migrate", "design")
ROWS = {f"implement.{shape}": (1, 5) for shape in SHAPES}
ROWS.update({"plan": (1, 5), "review.code": (1, 5), "review.security": (1, 5), "review.docs": (1, 5),
             "review.ui": (1, 5), "advisor": (1, 5), "advisor.goal": (1, 5), "advisor.choose": (1, 5),
             "committee": None, "mechanical": (1, 4), "image": None, "judge": None})
VOLUME = ("implement.mechanical", "implement.migrate", "mechanical")
LEGACY_KIND = {f"implement.{shape}": "implement" for shape in SHAPES}
LEGACY_KIND.update({"plan": "plan", "review.code": "code-review", "review.security": "security-review",
                    "review.docs": "docs-review", "review.ui": "ui-review", "advisor": "advisor",
                    "advisor.goal": "advisor", "advisor.choose": "advisor", "committee": "advisor",
                    "mechanical": "mechanical"})
ADVICE = ("advisor", "advisor.choose")
TYPES = am.TYPES

# Part E7: the refusal classes `check` answers with. Fixed words; none repeats the rejected text.
CLASSES = ("unsafe file", "too large", "invalid json", "repeated key", "bad schema", "old schema", "unknown key",
           "bad consent", "bad source", "bad install", "bad pool", "pool mixed", "bad modifier", "unknown row",
           "level gap", "level overlap", "bad cell", "alias chain", "alias cycle", "alias target", "level5 not plan",
           "inline planner", "bad candidate", "unknown install", "unknown pool", "model not served", "unknown effort",
           "committee family", "judge row", "when misplaced", "unknown type")
OVERRIDE_CLASSES = ("bad override", "forbidden row", "added candidate")
POOL_NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")
GATEWAY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}")  # Proposed P8, argv only
DIGEST = re.compile(r"[0-9a-f]{64}")
ALLOWED_ITEM = re.compile(r"[A-Za-z0-9*?.\[\]_-]+")


class Refused(Exception):
    """A file `check` refuses; `args[0]` is one of `CLASSES`."""


def family_of(install):
    return config.family_of(install)


def scale(effort):
    return effort if effort in SCALE else "none"


def tier_of(family, model):
    info = FAM.get(family, {}).get("models", {}).get(base_model(family, model))
    return info.get("tier") if info else None


def base_model(family, model):
    """The catalog id of a printed model: Antigravity's effort suffix removed."""
    if family == "antigravity" and isinstance(model, str):
        match = SUFFIX.search(model)
        if match and model[:match.start()] in FAM["antigravity"]["models"]:
            return model[:match.start()]
    return model


def model_family(quota, model, gateway=False):
    """Part E8: the family of the model that runs; `unknown` for `app`, `default`, ZCode and gateway ids."""
    if gateway or quota == "zcode" or model in (None, "app", "default"):
        return "unknown"
    info = FAM.get(quota, {}).get("models", {}).get(base_model(quota, model))
    if info:
        return info.get("family", quota)
    for family in ("claude", "codex", "antigravity"):
        if model_rank(family, model) is not None:
            return family
    return "unknown"


def catalog_family(quota, model):
    """Part E8 on the credit path: the family the catalog lists for `model` on an install of `quota`, else `unknown`.
    Only a catalog entry is evidence; an id that merely fits a family's id grammar is not (security review B2 of PR 529)."""
    info = FAM.get(quota, {}).get("models", {}).get(base_model(quota, model)) if isinstance(model, str) else None
    return info.get("family", quota) if info else "unknown"


def model_rank(family, model):
    """The rank of a full model id inside its family on the catalog's ladder, or None; `review_route` ranks through
    this function and keeps no ladder of its own."""
    info = FAM.get(family, {})
    pattern = info.get("id")
    match = re.fullmatch(pattern, model) if pattern and isinstance(model, str) else None
    return info["ranks"].get(match[1]) if match else None


def higher_model(family, model, ranks=None):
    """`review_route.higher_model` over the catalog ladder: ranks above every author model, with complete evidence, or
    Claude Fable and Mythos without it."""
    rank = model_rank(family, model)
    top, complete = (ranks or {}).get(family, (0, False))
    if rank is None or rank <= top:
        return False
    return complete or (family == "claude" and rank == FAM["claude"]["ranks"]["fable"])


def below_floor(model, level):
    words = re.findall(r"[a-z]+", model.lower()) if isinstance(model, str) else ()
    return any(level < LEVEL_FLOOR[word] for word in words if word in LEVEL_FLOOR)


def reason_required(model, effort):
    return effort in ("high", "xhigh", "max") or bool(FRONTIER.search(str(model).lower()))


# ---------------------------------------------------------------------------------------------------------------
# The legacy reader (part J1): today's answers exactly, from the defaults file and today's parser.
# ---------------------------------------------------------------------------------------------------------------

def legacy_cell(name, kind, work_type, level):
    """`run_choice.cell`: (model, effort) of the built-in table, or None for a family it does not cover (ZCode)."""
    table = D["kinds"].get(D["kind_alias"].get(kind, kind)) or D["kinds"]["implement"]
    rows = table.get(name)
    if rows is None:
        return None
    model, effort = rows[level - 1]
    if name == VISUAL["family"] and kind == VISUAL["kind"] and work_type in VISUAL["types"] and level in VISUAL["levels"]:
        model, effort = VISUAL["model"], VISUAL["effort"]
    if name == TRANSCRIPTION["family"] and kind == TRANSCRIPTION["kind"] and work_type == TRANSCRIPTION["type"]:
        for low, high, cell_model, cell_effort in TRANSCRIPTION["cells"]:
            if low <= level <= high:
                model, effort = cell_model, cell_effort
    return model, effort


def capped(effort, level, retry, top):
    first = SCALE[min(SCALE.index(effort), SCALE.index(D["ceiling"][str(min(level, 5))]))]
    if not retry:
        return first
    return SCALE[min(SCALE.index(first) + 1, SCALE.index(top))]


def legacy_choice(agent, model, kind, level, work_type=None, retry=False):
    """`run_choice.choice`: (model, effort, why, reason required) for one candidate."""
    name = family_of(agent)
    # No review runs on the desktop transport (owner decision 09/12/2026, spec decision 39): an `app` pin on a review
    # kind is replaced by the table's model, which the headless command line names.
    review = kind.endswith("-review")
    if model == "app" and not review:
        return "app", "app", "matrix-model,app-effort", False
    if model == "default" and name == "antigravity":
        return "default", "none", "matrix-model,no-effort-flag", False
    easy = name == "claude" and below_floor(model, level)
    excluded = easy or bool(model) and bool(UNAVAILABLE.search(model) or (model == LUNA and kind != "mechanical")
                                            or model == "app")
    found = legacy_cell(name, kind, work_type, level)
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
        effort = "medium" if level <= 3 else "high"
    if effort is None:
        effort, notes = "planner", f"level-{level}"
    else:
        wanted = effort
        if kind == "mechanical":
            retry = False
        top = "high" if CARBON in model else TOP.get(name, "xhigh")
        effort = capped(effort, level, retry, top)
        notes = "model-suffix" if suffix else f"level-{level}"
        if SCALE.index(effort) < SCALE.index(wanted):
            notes += ",capped"
        if retry:
            notes += ",retry"
        if suffix:
            model = model[:suffix.start()] + f"-{effort}"
        elif name == "antigravity" and "orchestrator" not in model:
            model = f"{model}-{effort}"
            if source == "matrix-model":
                notes += ",suffix-added"
    return model, effort, f"{source},{notes}", reason_required(model, effort)


class Run:
    """One assignment line's answer (`run_choice.Run`)."""

    def __init__(self, agent):
        self.agent, self.family = agent, family_of(agent)
        self.listed = self.model = self.effort = self.why = self.pool = self.state = self.drop = None
        self.reason_required = self.fell_back = self.pinned = False


def legacy_options(agent, entry, kind, level, work_type=None, retry=False):
    """`run_choice.options`: the runs one line offers, in order."""
    if kind == "base-merge":
        # Part F: a base merge takes the lowest mechanical cell the install serves, never a pin or a retry step.
        kind, level = "mechanical", entry["levels"][0]
        if legacy_cell(family_of(agent), kind, work_type, level) is None:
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
        run.model, run.effort, run.why, run.reason_required = legacy_choice(agent, listed, kind, level or 3, work_type,
                                                                            retry)
        run.pinned = run.why.startswith("matrix-model,")
        found.append(run)
    return found


def install_labels(agent):
    name = family_of(agent)
    if name == "codex":
        return ("default",) if agent == "codex" else (agent[len("codex"):],)
    if name != "claude":
        return None
    return ("default", "claude") if agent == "claude" else (agent[len("claude"):], agent)


def quota_pool(family, model):
    if family != "antigravity" or model in (None, "app", "default"):
        return None
    return am.pool(model)


def quota_of(lines, install, model, configured=None, *, quota_exception=None):
    return install_quota(lines, install, model, configured, quota_exception=quota_exception)[0]


def install_quota(lines, install, model, configured=None, *, quota_exception=None):
    """The state and drop reason for one install's run of the model."""
    family = family_of(install)
    excepted = install == quota_exception
    labels = install_labels(install)
    if excepted and family == "antigravity":
        labels = ("default",)
    try:
        return quota_probe.quota_decision(lines, family, pool=quota_pool(family, model), labels=labels,
                                          configured=configured, quota_exception=excepted)
    except (ValueError, TypeError):
        return "unknown", None


DISPLAY = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


def host_coordinator(text):
    return config.settings.coordinator(config.settings.snapshot_for(text))


def unreachable(text, own=None):
    return config.settings.reach(config.settings.snapshot_for(text), own)


def line_of(entry):
    return json.dumps({key: value for key, value in entry.items() if key != "roles"}, sort_keys=True)


def five_hours_left(lines, agent):
    labels, name = install_labels(agent), family_of(agent)
    if labels is None:
        return None
    found = None
    for line in lines:
        match = quota_probe.READING.fullmatch(line)
        if not match or match[1] != quota_probe._agent(name) or match[2] not in labels:
            continue
        if quota_probe.install_state(match[4], match[3], name) == "unknown":
            continue
        for part in match[4].split("; "):
            pool = quota_probe.POOL.fullmatch(part)
            if pool and pool[2] == "5h":
                found = float(pool[3]) if found is None else min(found, float(pool[3]))
    return found


LEDGER_INSTALL = {"claude": "claude", "claude-session": "claude", "subagent": "claude", "codex": "codex",
                  "antigravity": "antigravity", "zcode": "zcode"}
LEDGER_LIMIT = 16 * 1024 * 1024  # as parallel_slots.py: a coordinator's ledger passes 4 MiB within weeks


def stale_start(record, now):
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


def ledger_counts():
    try:
        import data_root as dr
        return open_counts(dr.read_data("ledger.jsonl", LEDGER_LIMIT))
    except (OSError, ValueError):
        return {}


RECORDED_BLOCK = "Recorded block"
RECENT_BLOCK_DROP = "recent run blocked ("
BLOCK_CAUSES = ("login", "sandbox")
RECORDED_QUOTA = "Recorded quota"
RECORDED_DROP = "out of quota until "
RECORDED_SUFFIX = " (recorded run)"


def quota_outcomes(raw, current, latest=None):
    """Latest quota outcomes by install and pool, and optionally the latest finish by install.

    An accepted or rejected run says what it met when it ended, not when it was accepted: its `ended` line gives that
    time, and one that ended on quota (`ledger.py finish --ended-on-quota`) counts as a quota outcome."""
    starts, ended, outcomes = {}, {}, {}
    for line in raw.decode("utf-8").split("\n"):
        try:
            record = json.loads(line, object_pairs_hook=quota_probe.unique_keys)
            if record["event"] == "start":
                starts.setdefault(record["id"], record)
                continue
            if record["event"] == "ended":
                ended[record["id"]] = quota_probe.timestamp(record["ts"])
                continue
            outcome = record["outcome"] if record["event"] == "finish" else None
            if not isinstance(outcome, str):
                continue
            start = starts[record["id"]]
            family = LEDGER_INSTALL[start["agent"]]
            install = family if start.get("install") is None else start["install"]
            if not am.NAME.fullmatch(install) or family_of(install) != family or start.get("quota") not in (None, family):
                continue
            finished = quota_probe.timestamp(record["ts"])
            started = quota_probe.timestamp(start["ts"])
            if not started <= finished <= current:
                continue
            if latest is not None and (install not in latest or finished >= latest[install][0]):
                cause = record.get("blocked_by") if outcome == "blocked" else None
                latest[install] = finished, cause
            if outcome not in ("quota", "accepted", "rejected"):
                continue
            pool = quota_pool(family, record.get("actual_model") or start.get("model"))
            if family == "antigravity" and pool is None:
                continue
            if outcome != "quota":
                if started <= ended.get(record["id"], finished) <= finished:
                    finished = ended.get(record["id"], finished)
                if record.get("ended_on_quota") is True:
                    outcome = "quota"
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            continue
        key = install, pool
        if key not in outcomes or finished >= outcomes[key][0]:
            outcomes[key] = finished, outcome
    return outcomes


def recorded_until(readings, family, pool, finished, current):
    """Use the earliest limiting reset after the finish, or five hours from the finish."""
    resets = []
    for match in readings:
        measured = quota_probe.timestamp(match[3])
        if measured > current:
            continue
        body = match[4].removesuffix(" (unverified: reset passed or future measurement)")
        if measured > finished and quota_probe.install_state(body, match[3], family, pool, measured) == "ok":
            return None
        groups, threshold, floor = quota_probe.reading_thresholds(body)
        for part in groups.split("; "):
            group = quota_probe.POOL.fullmatch(part)
            if not group or (family == "antigravity" and group[1] != pool) or (
                    family == "claude" and group[1] not in quota_probe.CLAUDE_POOLS):
                continue
            limit = quota_probe.routing_limit(group[2], threshold, floor)
            reset = quota_probe.timestamp(group[4])
            if float(group[3]) < limit and reset > max(measured, finished) and quota_probe.reset_within_window(
                    {"window": group[2], "reset_time": group[4]}, measured):
                resets.append(reset)
    return min(resets, default=finished + timedelta(hours=5))


def passed_block_check(install, cause, finished, current):
    """A later pass of the same Claude install, read only from the private check records."""
    if family_of(install) != "claude":
        return False
    import data_root as dr

    label = "default"
    if install != "claude":
        try:
            configured = quota_probe.canonical_config(inventory=True).get("claude", {}).get("configs", {})
            candidates = [name for name in install_labels(install)
                          if name != "default" and configured.get(name)]
            if len(candidates) != 1:
                return False
            label = candidates[0]
        except (OSError, ValueError, TypeError, KeyError):
            return False
    if not quota_probe.LABEL.fullmatch(label):
        return False
    for suffix in (("json", "login") if cause == "login" else ("json",)):
        try:
            with dr.data_folder("state/sandbox-self-test", private=True) as folder:
                raw = dr.read_file(folder, f"{label}.{suffix}", 4096)
            check = json.loads(raw, object_pairs_hook=quota_probe.unique_keys)
            if check["install"] != label or check["passed"] is not True or type(check["time"]) not in (int, float):
                continue
            checked = check["time"]
            # Old finish lines had whole seconds. A check in that same second cannot establish order.
            if finished.microsecond == 0:
                checked = int(checked)
            if finished.timestamp() < checked <= current.timestamp() and check["time"] <= current.timestamp():
                return True
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            continue
    return False


def with_recorded_quota(lines):
    """Add routing-only facts to the snapshot. Quota status and the merge proof read their own inputs."""
    import data_root as dr
    try:
        current = quota_probe.now()
        latest = {}
        outcomes = quota_outcomes(dr.read_data("ledger.jsonl", LEDGER_LIMIT), current, latest)
        blocks = [f"{RECORDED_BLOCK} {install} {cause}" for install, (finished, cause) in latest.items()
                  if cause in BLOCK_CAUSES and current - finished < timedelta(minutes=60)
                  and not passed_block_check(install, cause, finished, current)]
        if not outcomes:
            return [*lines, *blocks] if blocks else lines
        readings = [match for line in lines if (match := quota_probe.READING.fullmatch(line))]
        recorded = []
        for (install, pool), (finished, outcome) in outcomes.items():
            if outcome != "quota":
                continue
            family = family_of(install)
            labels = install_labels(install) or ("default",)
            selected = [match for match in readings if match[1] == quota_probe._agent(family) and match[2] in labels]
            end = recorded_until(selected, family, pool, finished, current)
            if end is not None and end > current:
                recorded.append(f"{RECORDED_QUOTA} {install} {pool or '-'} {quota_probe.stamp(end)}")
        return [*lines, *blocks, *recorded]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return lines


QUOTA_UNREAD = "quota unread"
QUOTA_UNREAD_PREFIX = "Unread quota install "
MODEL_NOT_OFFERED = "model not offered"


def unread_quota(lines, installs):
    """Installs that still need a fresh reading, and the probe family for each."""
    current = quota_probe.now()
    cutoff = current - timedelta(minutes=QUOTA_AGE_MINUTES)
    fresh = {(match[1], match[2]) for line in lines
             if (match := quota_probe.READING.fullmatch(line)) and "unverified" not in match[4]
             and cutoff <= quota_probe.timestamp(match[3]) <= current}
    fresh.update(("claude", match[1]) for line in lines if (match := quota_probe.UNLIMITED.fullmatch(line)))
    return {install: agent for install in installs
            if not recent_block_drop(lines, install)
            and (agent := quota_probe._agent(family_of(install))) in quota_probe.SOURCES
            and all((agent, label) not in fresh for label in install_labels(install) or ("default",))}


def offered_model_drop(install, model):
    if family_of(install) == "antigravity" and model not in (None, "app", "default"):
        offered = quota_probe.offered_models()
        if offered and model not in offered:
            return MODEL_NOT_OFFERED
    return None


def recent_block_drop(lines, install):
    prefix = f"{RECORDED_BLOCK} {install} "
    for line in reversed(lines):
        if line.startswith(RECORDED_QUOTA):
            continue
        if not line.startswith(RECORDED_BLOCK + " "):
            break
        if line.startswith(prefix) and line[len(prefix):] in BLOCK_CAUSES:
            return f"{RECENT_BLOCK_DROP}{line[len(prefix):]})"
    return None


def blocked_quota_drop(lines, install, model):
    if QUOTA_UNREAD_PREFIX + install in lines:
        return QUOTA_UNREAD
    return recorded_quota_drop(lines, install, model)


def recorded_quota_drop(lines, install, model):
    if not isinstance(lines, (list, tuple)) or not lines or not lines[-1].startswith(RECORDED_QUOTA):
        return None
    pool = quota_pool(family_of(install), model)
    prefix = f"{RECORDED_QUOTA} {install} {pool or '-'} "
    for line in reversed(lines):
        if not line.startswith(RECORDED_QUOTA):
            break
        if line.startswith(prefix):
            return f"{RECORDED_DROP}{line[len(prefix):]}{RECORDED_SUFFIX}"
    return None


def recorded_wait(drops):
    times = [reason[len(RECORDED_DROP):-len(RECORDED_SUFFIX)] for _, reason in drops
             if reason.endswith(RECORDED_SUFFIX)]
    if times:
        return f"wait until {min(times, key=quota_probe.timestamp)}"
    return None


def spread_key(lines, counts, order):
    left = {}

    def key(agent):
        if agent not in left:
            left[agent] = five_hours_left(lines, agent)
        return left[agent] is None, -(left[agent] or 0), counts.get(agent, 0), order.index(agent)
    return key


def legacy_runs(text, lines, kind, level, work_type=None, dispatcher=None, retry=False, configured=None,
                reach=True, author=None, quota_exception=None, model_drops=None):
    """Assignment order with plan and pinned review role precedence, quota handoff and the 5-hour preference.
    `reach=False` skips the reachability rule (for `configured`)."""
    base_merge = kind == "base-merge"
    if base_merge and author not in config.FAMILIES:
        raise ValueError("base-merge requires --author")
    matrix = am.parse(text)
    if not config.usable(matrix):
        return []
    own, unreached = unreachable(text, dispatcher) if reach else (None, set())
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
            offered = legacy_options(agent, entry, kind, level, work_type, retry)
            if not offered:
                run.drop = "no mechanical matrix cell"
                found.append(run)
                continue
            for option in offered:
                option.drop = (recent_block_drop(lines, agent) or offered_model_drop(agent, option.model)
                               if reach else None)
                if option.drop and model_drops is not None:
                    model_drops.append((agent, option.drop))
                option.drop = option.drop or blocked_quota_drop(lines, agent, option.model)
                if option.drop:
                    option.state = "out"
                else:
                    option.state, option.drop = install_quota(lines, agent, option.model,
                        (configured or {}).get(option.family), quota_exception=quota_exception)
            left = [option for option in offered if option.drop is None]
            run = (left or offered)[0]
            if left and offered[0].drop == MODEL_NOT_OFFERED:
                run.fell_back = False
            if not left:
                waits = [option.drop for option in offered if option.drop.endswith(RECORDED_SUFFIX)]
                run.drop = min(waits) if waits else quota_slot_drop(option.drop for option in offered)
        found.append(run)
    holder = matrix.roles.get(kind) if kind == "plan" or kind.endswith("-review") else None
    found.sort(key=lambda run: not (run.agent == holder and run.drop is None and (kind == "plan" or run.pinned)))
    if any(run.agent == holder and run.drop and
           (run.drop.startswith("out of quota") or run.drop == "below weekly floor") for run in found):
        twin = next((run for run in found if run.drop is None and run.family == family_of(holder)
                     and line_of(matrix.agents[run.agent]) == line_of(matrix.agents[holder])
                     and (kind == "plan" or run.pinned)), None)
        if twin is not None:
            found.remove(twin)
            found.insert(0, twin)

    def describe(run):
        if run.drop is None:
            return (run.agent, False, run.model, run.effort, matrix.agents[run.agent]["levels"],
                    run.agent == holder and run.pinned)
        return None

    found, promoted = prefer_short_window(found, lines, describe)
    for index in promoted:
        found[index].why += ",5h-window-first"
    return found


def legacy_review_installs(text, kind, level=None):
    """The legacy reader's review installs per family for `review_route.review_states` (part J1, line levels kept,
    decision B11): {family: [(install, model or None)]}. Antigravity's line gives each model its options offer for
    `kind` at `level`; a Claude or Codex family gives its lines that fit the level (all lines without one), judged on
    the install, so a family whose lines none fit is listed with none; any other family is absent."""
    matrix = am.parse(text)
    entries = matrix.agents if config.usable(matrix) else {}
    found = {}
    if "antigravity" in entries:
        found["antigravity"] = [("antigravity", option.model)
                                for option in legacy_options("antigravity", entries["antigravity"], kind, level)]
    for family in ("claude", "codex"):
        lines = [agent for agent in entries if family_of(agent) == family]
        if lines:
            found[family] = [(agent, None) for agent in lines
                             if level is None or entries[agent]["levels"][0] <= level <= entries[agent]["levels"][1]]
    return found


class Entry:
    """One printed candidate: the tuple, where it came from and the fields of part E8."""

    def __init__(self, install, model, effort, why, reason=False, pin="default", phase="run", fell_back=False):
        self.install, self.model, self.effort, self.why = install, model, effort, why
        self.reason, self.pin, self.phase, self.fell_back = reason, pin, phase, fell_back
        self.step = self.seat = None
        self.needs_yes = False
        self.capped = None
        self.gateway = False
        self.listed = None  # the legacy line's own model, before the cell and the rules (`route_pick` survivors)
        self.dispatcher = None  # the coordinator `answer` resolved this entry for

    @property
    def quota(self):
        return family_of(self.install)

    @property
    def family(self):
        return model_family(self.quota, self.model, self.gateway)

    @property
    def transport(self):
        if self.quota == "antigravity" and self.model == "app":
            return "desktop"
        return "agent" if self.install == "claude" else "headless"

    def tuple(self):
        return self.install, self.model, self.effort


def legacy_author_drop(run_family, model, kind, authors):
    """route_pick's author rule for each author family: dropped unless a higher model of that family."""
    for family, author_model in (authors or {}).items():
        if run_family != family:
            continue
        rank = model_rank(family, author_model)
        if not (kind.endswith("-review") and rank is not None and higher_model(family, model, {family: (rank, True)})):
            return True
    return False


def legacy_pick(text, kind, level, work_type=None, authors=None, lines=(), dispatcher=None, retry=False,
                reach=True, author=None, configured=None, independent=False, quota_exception=None):
    """`route_pick.pick` on legacy rows: (state, entries, drops). The first eligible install per family survives."""
    matrix = am.parse(text)
    state = "absent" if matrix.state == "absent" else "valid" if config.usable(matrix) else "invalid"
    if state != "valid":
        return state, [], []
    entries, drops, families = [], [], set()
    runs = legacy_runs(text, list(lines), kind, level, work_type, dispatcher, retry, configured, reach=reach,
                       author=author, quota_exception=quota_exception, model_drops=drops)
    allowed = host_allowed(text) if independent else None
    for run in runs:
        if kind != "base-merge" and run.drop is None and legacy_author_drop(run.family, run.model, kind, authors):
            run.drop = "author family"
        if independent and run.drop is None:
            model = base_model(run.family, run.model)
            if model_family(run.family, run.model) in set(authors) | {"unknown"}:
                run.drop = "no independent model family"
            elif not serves(None, run.agent, model, run.effort, allowed) or not effort_ok(run.agent, model, run.effort):
                run.drop = "model not served"
        if run.drop is None and run.family in families:
            run.drop = "earlier eligible install of the same family"
        if run.drop is not None:
            drops.append((run.agent, run.drop))
            continue
        families.add(run.family)
        entries.append(Entry(run.agent, run.model, run.effort, run.why, run.reason_required,
                             "explicit" if run.pinned else "default", fell_back=run.fell_back))
        entries[-1].listed = run.listed
    order = list(matrix.agents)
    drops.sort(key=lambda drop: order.index(drop[0]))
    return state, entries, dedupe_drops(drops)


PICK_LINES = 5  # `route_pick.py pick` prints at most five lines, except for base merges
NO_SURVIVORS = "no eligible runner"


def pick_lines(ctx, row, level, work_type=None, retry=False, coordinator_install=None):
    """The lines `route_pick.py pick` prints for a row in the legacy reader, with its line bound and the `self` marker
    on the exact coordinator install (by default the coordinator family's default install)."""
    kind = "base-merge" if row == "base-merge" else LEGACY_KIND[row]
    me = coordinator_install or ctx.coordinator
    if ctx.state == "none" and kind != "base-merge":
        return none_pick_lines(ctx, row, level, work_type, me)
    author = next(iter(ctx.authors or {}), None) if kind == "base-merge" else None
    state, entries, drops = legacy_pick(ctx.text, kind, level, work_type, ctx.authors, ctx.lines, ctx.coordinator,
                                        retry, author=author)
    answer = [f"{e.install} {e.model} effort={e.effort} why={e.why}" + (" reason-required" if e.reason else "")
              + (" quota-fallback" if e.fell_back else "") + (" self" if e.install == me else "") for e in entries]
    if state == "invalid":
        return [LEGACY_INVALID]
    answer = answer or [NO_SURVIVORS]
    answer += [f"drop {install}: {reason}" for install, reason in drops]
    return answer if kind == "base-merge" else answer[:PICK_LINES]


def none_pick_lines(ctx, row, level, work_type, me):
    """Part E7 state `none` in `route_pick.py pick`'s shape: the default rows' first answer (`resolve`), each install
    once, then the drops, within the line bound."""
    if ctx.data is None:
        ctx.data = default_data(ctx.text)
    phases, drops = matrix_answer(ctx, row, level, work_type)
    answer = [f"{e.install} {e.model} effort={e.effort} why={e.why}" + (" reason-required" if e.reason else "")
              + (" quota-fallback" if e.fell_back else "") + (" self" if e.install == me else "")
              for _, entries, _ in phases for e in entries]
    answer = (answer or [NO_SURVIVORS]) + [f"drop {install}: {reason}" for install, reason in drops]
    return answer[:PICK_LINES]


def present(text):
    return config.machine_families(text)[1]


def contrast_installs(text, coordinator):
    """The advisor procedure's last step: the present families other than the coordinator's, in the catalog order."""
    families = present(text)
    return [family for family in FAMILY_ORDER if family in families and family != coordinator]


def choose_tuple(family, level):
    """Part J2: the family's ordinary `advisor` default at the level at `medium`, at level 5 its frontier at `high`,
    or at the model's own default effort where the catalog states one (Astra and Fable, spec decision 41)."""
    found = legacy_cell(family, "advisor", None, level)
    if found is None:
        return "default", "none"
    return (found[0], default_effort(family, found[0], "high")) if level == 5 else (found[0], "medium")


def default_effort(family, model, otherwise):
    """The catalog's default effort for a model wherever the product defaults pick it, else `otherwise`."""
    return FAM.get(family, {}).get("models", {}).get(model, {}).get("default_effort", otherwise)


def choose_eligible(install, model, effort, level, served=None):
    """Part J2's choose-mode eligibility rule on a final tuple: (model, effort, why notes) or a drop reason (str).
    `served(model)` says whether the install serves a model; a raise goes only to a strong model it serves."""
    family = family_of(install)
    base = base_model(family, model)
    tier = tier_of(family, base)
    notes = []
    if tier is None:
        return "below strong"  # no tier is known (the desktop app, `default`, an unlisted id)
    if tier == "fast":
        info = FAM.get(family, {})
        strong = [info["strong"]] if info.get("strong") else []
        strong += [m for m, i in info.get("models", {}).items() if i.get("tier") == "strong" and m not in strong]
        strong = [m for m in strong if served is None or served(m)]
        if not strong:
            return "below strong"
        base, tier = strong[0], "strong"
        notes.append("choose-strong")
    if not (level == 5 and tier == "frontier" and effort == "high"):
        if effort != "medium":
            notes.append("choose-effort")
        effort = "medium"
    return base, effort, notes


def printed(install, model, effort):
    family = family_of(install)
    info = FAM["antigravity"]["models"].get(model, {})
    if family == "antigravity" and model not in ("app", "default") and not info.get("orchestrator"):
        return f"{model}-{effort}"
    return model


# ---------------------------------------------------------------------------------------------------------------
# Reading the matrix file and `check` (parts E2 to E7, E10).
# ---------------------------------------------------------------------------------------------------------------

def _pairs(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise Refused("repeated key")
    return dict(pairs)


def _constant(value):
    raise Refused("invalid json")


def parse_bytes(raw):
    if len(raw) > SIZE_CAP:
        raise Refused("too large")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except Refused:
        raise
    except (ValueError, UnicodeError, RecursionError):
        raise Refused("invalid json") from None


def real_date(text, today):
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return False
    try:
        return date.fromisoformat(text) <= today
    except ValueError:
        return False


def parse_range(key, axis):
    if axis is None:
        return (0, 0) if key == "all" else None
    match = re.fullmatch(r"([1-5])(?:-([1-5]))?", key) if isinstance(key, str) else None
    if not match:
        return None
    low, high = int(match[1]), int(match[2] or match[1])
    return (low, high) if axis[0] <= low <= high <= axis[1] else None


def host_allowed(text):
    """{family: [patterns] or None}: the confirmed allowed models per family; None when not recorded as patterns."""
    snap = config.settings.snapshot_for(text)
    patterns = config.settings.model_cells(snap)
    found = {}
    for family, cell in patterns.items():
        items = [item.strip() for item in cell.split(",")]
        found[family] = items if cell not in ("", "unverified") and all(
            ALLOWED_ITEM.fullmatch(item) for item in items) else None
    return found


def known_model(family, model):
    if model in FAM[family]["special"] or model in FAM[family]["models"]:
        return True
    return bool(UNAVAILABLE.search(model)) and model_family(family, model) in (family, "unknown") and family != "zcode"


def serves(data, install, model, effort, allowed):
    """Whether an install serves a model: one of its gateway ids, or a catalog model the host config allows."""
    entry = (data or {}).get("installs", {}).get(install, {})
    if "gateway" in entry:
        return model in entry["gateway"]
    family = family_of(install)
    if not isinstance(model, str):
        return False
    if family == "zcode":
        patterns = (allowed or {}).get("zcode")
        return model == "default" or bool(patterns) and any(fnmatch.fnmatchcase(model, p) for p in patterns)
    if not known_model(family, model):
        return False
    patterns = (allowed or {}).get(family)
    if patterns is None or model in FAM[family]["special"]:
        return True
    forms = {model, printed(install, model, effort)}
    return any(fnmatch.fnmatchcase(form, p) for form in forms for p in patterns)


def effort_ok(install, model, effort):
    family = family_of(install)
    info = FAM.get(family, {}).get("models", {}).get(model, {})
    if family == "antigravity":
        if model == "app":
            return effort == "app"
        if model == "default":
            return effort == "none"
        if info.get("orchestrator"):
            return effort == "planner"
    if model == "app":
        return False
    return effort in FAM[family]["words"]


class Checker:
    """Part E7's `check` over one parsed file. Raises Refused with the first class found; collects thin lists."""

    def __init__(self, data, text, today):
        self.data, self.text, self.today = data, text if text is not None else "", today
        self.allowed = host_allowed(self.text)

    def run(self):
        data = self.data
        if not isinstance(data, dict) or type(data.get("schema")) is not int:
            raise Refused("bad schema")
        if data["schema"] < SCHEMA:
            raise Refused("old schema")
        if not set(data) <= {"schema", "consent", "source", "installs", "pools", "modifiers", "rows"}:
            raise Refused("unknown key")
        if not {"consent", "installs", "rows"} <= set(data):
            raise Refused("bad schema")
        if not real_date(data["consent"], self.today):
            raise Refused("bad consent")
        self.source(data.get("source"))
        self.installs(data["installs"])
        self.pools(data.get("pools", {}))
        self.modifiers(data.get("modifiers", {}))
        rows = data["rows"]
        if not isinstance(rows, dict):
            raise Refused("bad cell")
        for row in rows:
            if row == "judge":
                raise Refused("judge row")
            if row not in ROWS:
                raise Refused("unknown row")
        for row, cells in rows.items():
            self.row(row, cells)
        for row, cells in rows.items():
            self.aliases(row, cells)

    def source(self, source):
        if source is None:
            return
        if not isinstance(source, dict) or set(source) != {"legacy_digest", "converted"}:
            raise Refused("bad source")
        digest, converted = source["legacy_digest"], source["converted"]
        if digest is not None and not (isinstance(digest, str) and DIGEST.fullmatch(digest)):
            raise Refused("bad source")
        if converted is not None and not real_date(converted, self.today):
            raise Refused("bad source")

    def installs(self, installs):
        if not isinstance(installs, dict) or not installs:
            raise Refused("bad install")
        for name, entry in installs.items():
            if not isinstance(name, str) or not am.NAME.fullmatch(name):
                raise Refused("bad install")
            if not isinstance(entry, dict):
                raise Refused("bad install")
            if not set(entry) <= {"levels", "works_on", "gateway", "local"}:
                raise Refused("unknown key")
            if "local" in entry and ("gateway" not in entry or type(entry["local"]) is not bool):
                raise Refused("bad install")
            levels = entry.get("levels")
            if (not isinstance(levels, list) or len(levels) != 2 or any(type(n) is not int for n in levels)
                    or not 1 <= levels[0] <= levels[1] <= 5):
                raise Refused("bad install")
            works = entry.get("works_on", [])
            if (not isinstance(works, list) or len(works) > 4 or any(not isinstance(w, str) for w in works)
                    or len(set(works)) != len(works) or any(w not in TYPES for w in works)):
                raise Refused("bad install")
            if "gateway" in entry:
                ids = entry["gateway"]
                if (not re.fullmatch(r"claude[a-z0-9]{1,24}", name) or not isinstance(ids, list)
                        or not 1 <= len(ids) <= 8 or any(not isinstance(i, str) or not GATEWAY_ID.fullmatch(i)
                                                         for i in ids)):
                    raise Refused("bad install")

    def pools(self, pools):
        if not isinstance(pools, dict):
            raise Refused("bad pool")
        seen = set()
        for name, members in pools.items():
            if not isinstance(name, str) or not POOL_NAME.fullmatch(name) or name in self.data["installs"]:
                raise Refused("bad pool")
            if (not isinstance(members, list) or not 2 <= len(members) <= 4 or any(not isinstance(m, str) for m in members)
                    or len(set(members)) != len(members)
                    or any(m not in self.data["installs"] or m in seen for m in members)):
                raise Refused("bad pool")
            seen.update(members)
            if (len({family_of(m) for m in members}) != 1
                    or len({"gateway" in self.data["installs"][m] for m in members}) != 1):
                raise Refused("pool mixed")

    def modifiers(self, modifiers):
        if not isinstance(modifiers, dict) or not set(modifiers) <= {"ui"}:
            raise Refused("bad modifier")
        for rule in modifiers.values():
            if not isinstance(rule, dict) or "levels" not in rule or parse_range(rule["levels"], (1, 5)) is None:
                raise Refused("bad modifier")
            for family, swap in rule.items():
                if family == "levels":
                    continue
                if (family not in FAM or not isinstance(swap, dict) or set(swap) != {"from", "to"}
                        or any(not isinstance(swap[k], str) or swap[k] not in FAM[family]["models"]
                               for k in ("from", "to"))):
                    raise Refused("bad modifier")

    def row(self, row, cells):
        axis = ROWS[row]
        if not isinstance(cells, dict) or not cells:
            raise Refused("bad cell")
        covered = []
        for key, cell in cells.items():
            if key == "holder" and row in ADVICE:
                source = self.data.get("source") or {}
                if not source.get("converted") or not source.get("legacy_digest"):
                    raise Refused("bad source")
                if cell is not None and (not isinstance(cell, str) or cell not in self.data["installs"]):
                    raise Refused("unknown install")
                continue
            span = parse_range(key, axis)
            if span is None:
                raise Refused("level gap")
            covered.append(span)
            self.cell(row, span, cell)
        if axis is not None:
            levels = sorted(level for low, high in covered for level in range(low, high + 1))
            if len(levels) != len(set(levels)):
                raise Refused("level overlap")
            if levels != list(range(axis[0], axis[1] + 1)):
                raise Refused("level gap")

    def cell(self, row, span, cell, inner=False):
        implement = row.startswith("implement.")
        if row == "committee":
            return self.committee(cell)
        if isinstance(cell, list):
            if implement and span[1] == 5 and not inner:
                raise Refused("level5 not plan")
            return self.candidates(cell)
        if not isinstance(cell, dict):
            raise Refused("bad cell")
        if "plan" in cell:
            if not implement or inner:
                raise Refused("bad cell")
            if cell["plan"] is not True:
                raise Refused("inline planner")
            if not set(cell) <= {"plan", "advisor", "run"} or "run" not in cell or cell.get("advisor", True) is not True:
                raise Refused("unknown key")
            return self.cell(row, span, cell["run"], inner=True)
        if implement and span[1] == 5 and not inner:
            raise Refused("level5 not plan")
        if set(cell) == {"default"}:
            if cell["default"] is not True:
                raise Refused("bad cell")
            return None
        if set(cell) == {"as"}:
            if inner or not isinstance(cell["as"], str):
                raise Refused("bad cell")
            return None
        if set(cell) == {"types"}:
            if not implement or not isinstance(cell["types"], dict) or not cell["types"]:
                raise Refused("bad cell")
            for key, items in cell["types"].items():
                if key != "*" and key not in TYPES:
                    raise Refused("unknown type")
                self.candidates(items)
            return None
        raise Refused("unknown key")

    def candidates(self, items, allow_empty=False):
        if not isinstance(items, list) or (not items and not allow_empty):
            raise Refused("bad cell")
        previous = None
        for item in items:
            self.candidate(item)
            if "when" in item and (previous is None or "install" not in item or previous.get("install") != item["install"]):
                raise Refused("when misplaced")
            previous = item

    def candidate(self, item):
        if not isinstance(item, dict):
            raise Refused("bad candidate")
        if not set(item) <= {"install", "pool", "model", "effort", "when", "pin"}:
            raise Refused("unknown key")
        if ("install" in item) == ("pool" in item) or not {"model", "effort"} <= set(item):
            raise Refused("bad candidate")
        if "when" in item and item["when"] != "then" or "pin" in item and item["pin"] != "default":
            raise Refused("bad candidate")
        if not isinstance(item["model"], str) or not isinstance(item["effort"], str) \
                or not isinstance(item.get("install", item.get("pool")), str):
            raise Refused("bad candidate")
        if "install" in item:
            members = [item["install"]]
            if item["install"] not in self.data["installs"]:
                raise Refused("unknown install")
        else:
            members = self.data.get("pools", {}).get(item["pool"])
            if members is None:
                raise Refused("unknown pool")
        for member in members:
            if not serves(self.data, member, item["model"], item["effort"], self.allowed):
                raise Refused("model not served")
            if not effort_ok(member, item["model"], item["effort"]):
                raise Refused("unknown effort")

    def committee(self, cell):
        if not isinstance(cell, dict) or not {"coordinator", "seats"} <= set(cell):
            raise Refused("bad cell")
        if not set(cell) <= {"coordinator", "seats", "third"}:
            raise Refused("unknown key")
        coordinator = cell["coordinator"]
        if not isinstance(coordinator, dict) or not coordinator:
            raise Refused("bad cell")
        for family, item in coordinator.items():
            self.candidate(item)
            installs = [item["install"]] if "install" in item else self.data["pools"][item["pool"]]
            if family not in FAM or any(family_of(i) != family for i in installs):
                raise Refused("committee family")
        self.candidates(cell["seats"])
        if "third" in cell:
            self.candidates(cell["third"])

    def aliases(self, row, cells):
        for key, cell in cells.items():
            if not (isinstance(cell, dict) and set(cell) == {"as"}):
                continue
            target = cell["as"]
            if target == row:
                raise Refused("alias cycle")
            if target in ("judge", "plan", "committee", "image") or target not in ROWS or ROWS[target] != ROWS[row] \
                    and not (ROWS[target] and ROWS[row]):
                raise Refused("alias target")
            low, high = parse_range(key, ROWS[row])
            for level in range(low, high + 1):
                if ROWS[target] and not ROWS[target][0] <= level <= ROWS[target][1]:
                    raise Refused("alias target")
                _, other = row_cell(self.data, target, level)
                if isinstance(other, dict) and "as" in other:
                    raise Refused("alias cycle" if other["as"] == row else "alias chain")
                if isinstance(other, dict) and "plan" in other:
                    raise Refused("alias target")


def row_cell(data, row, level):
    """(range key, cell) of the file's row at a level, or (None, None) when the file does not state it."""
    cells = (data or {}).get("rows", {}).get(row)
    if not cells:
        return None, None
    for key, cell in cells.items():
        span = parse_range(key, ROWS[row])
        if span and (ROWS[row] is None or span[0] <= level <= span[1]):
            return key, cell
    return None, None


def check(raw, text, today=None):
    """(data, thin list) for valid bytes; raises Refused(class) and nothing else: a value of a type the schema does
    not expect, wherever it sits, is the class `bad schema`."""
    data = parse_bytes(raw)
    if isinstance(data, dict) and type(data.get("schema")) is int and data["schema"] > SCHEMA:
        raise Refused("unsupported")
    try:
        Checker(data, text, today or date.today()).run()
        return data, thin_rows(data, text)
    except Refused:
        raise
    except (TypeError, KeyError, AttributeError, ValueError, IndexError, RecursionError):
        raise Refused("bad schema") from None


def thin_rows(data, text):
    """Part E10: every stated list with fewer than 2 configured candidates, as `<row> <levels>` (a warning)."""
    found = []
    ctx = Context(text, data, "matrix")
    for row, cells in data["rows"].items():
        axis = ROWS[row]
        for key in cells:
            if key == "holder":
                continue
            low, high = parse_range(key, axis)
            levels = [None] if axis is None else range(low, high + 1)
            thin = False
            for level in levels:
                if row == "committee":
                    cell = cells[key]
                    thin = thin or len(cell["seats"]) < 2
                    continue
                types = [None] + list(TYPES) if row.startswith("implement.") else [None]
                for work_type in types:
                    for phase, items, _ in configured_phases(ctx, row, level or 1, work_type, ui=False):
                        live = [c.key() for c in items if not c.drop]
                        if len(set(live) if converted_advice(ctx, row) else live) < 2:
                            thin = True
            if thin:
                found.append(f"{row} {key}")
    return found


def legacy_digest(text):
    """SHA-256 of the normalized `## Assignment matrix` section (its non-blank lines, right-stripped), or None."""
    found, unclosed = am.headings(text or "")
    indexes = [i for i, (_, title) in enumerate(found) if title == am.HEADING]
    if len(indexes) != 1 or unclosed:
        return None if not indexes else hashlib.sha256(b"ambiguous").hexdigest()
    index = indexes[0]
    end = found[index + 1][0] if index + 1 < len(found) else len(text)
    lines = [line.rstrip() for line in text[found[index][0]:end].splitlines() if line.strip()]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


class Source:
    """The source state of part E7 and what the resolver reads; `legacy` when the legacy reader routes."""

    def __init__(self, state, data=None, raw=b"", note=None, cls=None, legacy=False, thin=()):
        self.state, self.data, self.raw, self.note, self.cls = state, data, raw, note, cls
        self.legacy = legacy or state in ("legacy", "legacy-newer")
        self.thin = list(thin)


def default_data(text):
    """Part E7 state `none`: the default rows over the present families' own programs at levels 1-5, every work type
    allowed (no section filters by type), in the catalog's family order."""
    families = present(text)
    return {"schema": SCHEMA, "installs": {family: {"levels": [1, 5], "works_on": list(am.TYPES)}
                                           for family in FAMILY_ORDER if family in families}, "pools": {}, "rows": {}}


def source_state(text, raw, today=None, unsafe=False, refused=None):
    """Part E7 over one snapshot. `raw` is the file's bytes or None when there is no file; `refused` the class
    `read_snapshot` gave a file it would not read (`unsafe` is `refused="unsafe file"`)."""
    refused = refused or ("unsafe file" if unsafe else None)
    if raw is None and not refused:
        return Source("legacy" if am.parse(text or "").state != "absent" else "none")
    # Part E7: a rejected file falls back only to a legacy section the legacy reader can route from; anything else is
    # an explicit no-route, never the strength table.
    try:
        if refused:
            raise Refused(refused)
        data, thin = check(raw, text, today)
    except Refused as refused:
        section = config.usable(am.parse(text or ""))
        cls = refused.args[0]
        if cls == "unsupported":
            note = "matrix written by a newer version" if section else \
                "matrix written by a newer version; update the plugin"
            return Source("unsupported", note=note, legacy=section)
        note = f"matrix invalid: {cls}" if section else f"matrix invalid: {cls}; no route, run /setup delegation"
        return Source("invalid", note=note, cls=cls, legacy=section)
    digest = legacy_digest(text)
    if digest is not None and (data.get("source") or {}).get("legacy_digest") != digest:
        return Source("legacy-newer", note="matrix stale: the assignment matrix changed after conversion", thin=thin)
    return Source("matrix", data, raw, thin=thin)


def read_snapshot(folder):
    """(bytes or None, refusal class or None): the one bounded read of the matrix file in an open data root folder.

    Opened once without following a symlink; refused as `unsafe file` unless a regular file owned by the user and not
    group- or world-writable, and as `too large` past the size cap, whatever its size said when it was opened. The
    bytes returned are the only ones every later step reads."""
    import os
    import stat
    try:
        fd = os.open(MATRIX_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, "unsafe file"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            return None, "unsafe file"
        chunks, size = [], 0
        while size <= SIZE_CAP:
            chunk = os.read(fd, min(65536, SIZE_CAP + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        return (None, "too large") if size > SIZE_CAP else (b"".join(chunks), None)
    except OSError:
        return None, "unsafe file"
    finally:
        os.close(fd)


def read_file():
    """(bytes or None, refusal class or None) of the data root's matrix file."""
    import data_root as dr
    try:
        with dr.data_folder() as folder:
            return read_snapshot(folder)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError):
        return None, "unsafe file"


# ---------------------------------------------------------------------------------------------------------------
# Expansion (part D6) and the candidates of a confirmed matrix.
# ---------------------------------------------------------------------------------------------------------------

class Cand:
    """One configured candidate of a confirmed matrix (an install or a pool)."""

    def __init__(self, install=None, pool=None, model=None, effort=None, pin="explicit", when=None, members=None):
        self.install, self.pool, self.model, self.effort = install, pool, model, effort
        self.pin, self.when = pin, when
        self.members = members or ([install] if install else [])
        self.why, self.drop, self.capped, self.flags = [], None, None, []
        self.reason = False

    def key(self):
        return self.install or self.pool, self.model, self.effort

    def clone(self, **changes):
        other = Cand(self.install, self.pool, self.model, self.effort, self.pin, self.when, list(self.members))
        other.why, other.capped, other.flags = list(self.why), self.capped, list(self.flags)
        for name, value in changes.items():
            setattr(other, name, value)
        return other


class Context:
    """What one resolution reads: the host text, the source, the dispatch inputs."""

    def __init__(self, text, data, state, coordinator=None, lines=(), open_runs=dict, lease_hosts=None, authors=None,
                 named=None, third=False, outs=(), override=None, configured=None, quota_exception=None):
        self.text, self.data, self.state = text if text is not None else "", data, state
        self.own, self.unreached = unreachable(self.text, coordinator)
        self.coordinator = coordinator or self.own
        self.lines, self.open_runs = list(lines), open_runs
        self.lease_hosts, self.authors, self.named, self.third = lease_hosts, authors, named, third
        self.outs = list(outs)
        self.allowed = host_allowed(self.text)
        self.override = override
        self.configured = configured or {}
        self.quota_exception = quota_exception
        self._counts = None

    def counts(self):
        if self._counts is None:
            self._counts = self.open_runs() or {}
        return self._counts


def gateway(data, install):
    return "gateway" in (data or {}).get("installs", {}).get(install, {})


def local_gateway(data, install):
    entry = (data or {}).get("installs", {}).get(install, {})
    return "gateway" in entry and entry.get("local") is True


def pool_of(data, install):
    for name, members in (data or {}).get("pools", {}).items():
        if install in members:
            return name
    return None


def default_cands(ctx, row, level, work_type):
    """Part E6: the default cell of a row at a level for this file's installs, and level drops."""
    data, drops, found, pools_seen = ctx.data, [], [], set()
    installs = data["installs"]
    implement = row.startswith("implement.")
    if row == "image":
        for install in installs:
            if family_of(install) == "codex" and not gateway(data, install):
                found.append(Cand(install, model=D["image"]["codex"][0], effort=D["image"]["codex"][1], pin="default"))
        return found, drops
    kind = LEGACY_KIND[row]
    for install, entry in installs.items():
        if gateway(data, install):
            continue
        if work_type is not None and implement and work_type not in entry.get("works_on", []):
            continue
        low, high = entry["levels"]
        if not low <= level <= high:
            drops.append((install, f"level {level} outside {low}-{high}"))
            continue
        family = family_of(install)
        if row == "advisor.choose":
            model, effort = choose_tuple(family, level)
        else:
            cell = legacy_cell(family, kind, work_type if implement else None, level)
            model, effort = cell if cell else ("default", "none")
            if effort is None:
                effort = "planner"
        # A default cell the owner marked as a review pin counts as `pin=explicit` for the role-pin rule (owner
        # decision 10/12/2026, spec decision 37, part E8). The mark lives only in the defaults file, never in `check`'s
        # schema, so a user's own file cannot forge it.
        marked = D["review_pins"].get(kind, {}).get(family, {}).get(str(level)) == model
        pin = "explicit" if marked else "default"
        pool = pool_of(data, install)
        if pool:
            if pool in pools_seen:
                continue
            pools_seen.add(pool)
            members = [m for m in data["pools"][pool] if installs[m]["levels"][0] <= level <= installs[m]["levels"][1]
                       and (work_type is None or not implement or work_type in installs[m].get("works_on", []))]
            found.append(Cand(pool=pool, model=model, effort=effort, pin=pin, members=members))
        else:
            found.append(Cand(install, model=model, effort=effort, pin=pin))
    return found, drops


def build_cands(ctx, items, row=None, level=None):
    found = []
    marks = D["review_pins"].get(LEGACY_KIND.get(row), {})
    for item in items:
        pool = item.get("pool")
        members = list(ctx.data["pools"][pool]) if pool else [item["install"]]
        marked = marks.get(family_of(members[0]), {}).get(str(level)) == item["model"]
        pin = "default" if item.get("pin") == "default" and not marked else "explicit"
        found.append(Cand(item.get("install"), pool=pool, model=item["model"], effort=item["effort"],
                          pin=pin, when=item.get("when"), members=members))
    return found


def cell_list(ctx, row, level, work_type, cell):
    """Steps 1 and the type choice: the candidates a list, types, alias or default cell gives, with why notes."""
    notes = []
    if isinstance(cell, dict) and "as" in cell:
        target = cell["as"]
        _, other = row_cell(ctx.data, target, level)
        notes.append(f"alias-{target}")
        if other is None or isinstance(other, dict) and "default" in other:
            cands, drops = default_cands(ctx, target, level, work_type)
        else:
            cands, drops = cell_list(ctx, target, level, work_type, other)[:2]
        for cand in cands:
            cand.pin = "fallback" if cand.pin == "explicit" else cand.pin
        return cands, drops, notes
    if cell is None or isinstance(cell, dict) and "default" in cell:
        cands, drops = default_cands(ctx, row, level, work_type)
        return cands, drops, notes + ["default-row"]
    if isinstance(cell, dict) and "types" in cell:
        items = cell["types"].get(work_type) if work_type in cell["types"] else cell["types"].get("*", [])
        cands = build_cands(ctx, items or [])
        return cands, outside_levels(ctx, row, level, work_type, cands), notes + ["matrix-row"]
    cands = build_cands(ctx, cell, row, level)
    return cands, outside_levels(ctx, row, level, work_type, cands), notes + ["matrix-row"]


def within_level(ctx, level, cands, drops):
    """Filter each candidate's members at the requested pick level, including members of explicit cells."""
    kept, drops = [], list(drops)
    for cand in cands:
        members = []
        for member in cand.members:
            low, high = ctx.data["installs"][member]["levels"]
            if low <= level <= high:
                members.append(member)
            elif (member, f"level {level} outside {low}-{high}") not in drops:
                drops.append((member, f"level {level} outside {low}-{high}"))
        if members:
            cand.members = members
            kept.append(cand)
    return kept, drops


def outside_levels(ctx, row, level, work_type, cands):
    """The `level <n> outside <low>-<high>` lines of the installs a stated cell does not name and whose default levels
    exclude this level, as the legacy reader and the default cells print them (information only: such an install is
    not a candidate of the cell either way)."""
    if ROWS[row] is None:
        return []
    named = {member for cand in cands for member in cand.members}
    found = []
    for install, entry in ctx.data["installs"].items():
        if install in named or gateway(ctx.data, install):
            continue
        if work_type is not None and row.startswith("implement.") and work_type not in entry.get("works_on", []):
            continue
        low, high = entry["levels"]
        if not low <= level <= high:
            found.append((install, f"level {level} outside {low}-{high}"))
    return found


def install_order(ctx, drops):
    """Drop lines in the order of the file's `installs` (pools after them), as the legacy reader sorts by line."""
    order = list((ctx.data or {}).get("installs", {})) + list((ctx.data or {}).get("pools", {}))
    return sorted(drops, key=lambda drop: order.index(drop[0]) if drop[0] in order else len(order))


def apply_override(ctx, row, level, cell):
    """Part E2a: an approved project override reorders or removes the user's own tuples for `implement.*` and `plan`."""
    rows = (ctx.override or {}).get("rows", {})
    if row not in rows:
        return cell
    _, items = row_cell({"rows": {row: rows[row]}}, row, level)
    if items is None:
        return cell
    if isinstance(cell, dict) and "plan" in cell:
        return dict(cell, run=items)  # the override reorders the run list; the plan phase stays (part E4)
    return items


def modify(ctx, row, level, cand, ui, work_type):
    """Step 3: the `ui` modifier. A user rule applies to every candidate; the default one (today's visual rule) only
    to default candidates."""
    if not (ui or work_type in VISUAL["types"]) or not (row.startswith("implement.") or row == "plan"):
        return
    user = (ctx.data.get("modifiers") or {}).get("ui")
    rule = user or D["modifiers"]["ui"]
    if not user and (cand.pin != "default" or not row.startswith("implement.")):
        return
    low, high = parse_range(rule["levels"], (1, 5))
    swap = rule.get(family_of(cand.members[0])) if cand.members else None
    if not low <= level <= high or not swap or cand.model != swap["from"]:
        return
    if all(serves(ctx.data, m, swap["to"], cand.effort, ctx.allowed) for m in cand.members):
        cand.model = swap["to"]
        cand.why.append("ui-modifier")
        if cand.pin == "explicit":
            cand.pin = "default"
    else:
        cand.why.append("ui-not-served")


def product_rules(ctx, row, level, cand, first=True):
    """Step 5: the product rules of part F on one candidate; sets `drop`, lowers a volume effort."""
    family = family_of(cand.members[0]) if cand.members else None
    model = cand.model
    if family is None:
        cand.drop = "pool empty"
        return
    if UNAVAILABLE.search(model) and model not in FAM[family]["models"]:
        cand.drop = "model unavailable"
    elif model == LUNA and row != "mechanical":
        cand.drop = "luna mechanical only"
    elif family == "claude" and below_floor(model, level) and not any(gateway(ctx.data, m) for m in cand.members):
        cand.drop = "below level floor"
    elif cand.effort in FAM[family].get("never", []):
        cand.drop = "effort never routed"
    elif model == "app" and row.startswith("review."):
        cand.drop = "no desktop review"  # owner decision 09/12/2026, spec decision 39
    if cand.drop:
        return
    if row in VOLUME and cand.effort in SCALE and SCALE.index(cand.effort) > SCALE.index("medium"):
        cand.effort, cand.capped = "medium", "volume"
        cand.why.append("capped")
    if cand.pin == "default" and cand.effort in SCALE:
        ceiling = D["ceiling"][str(level)]
        if SCALE.index(cand.effort) > SCALE.index(ceiling):
            cand.effort = ceiling
            cand.why.append("capped")
    elif first and cand.effort in ("xhigh", "max"):
        cand.drop = "first-pick effort"


def choose_rule(ctx, cand, level):
    if cand.drop:
        return
    member = cand.members[0]
    found = choose_eligible(member, cand.model, cand.effort, level,
                            lambda m: all(serves(ctx.data, i, m, "medium", ctx.allowed) for i in cand.members))
    if isinstance(found, str):
        cand.drop = found
        return
    cand.model, cand.effort, notes = found
    cand.why += notes


def pool_members(ctx, cand):
    """Step 4: each pool member checked against the candidate's model and effort before any quota ordering."""
    drops = []
    if cand.pool is None:
        return drops
    kept = []
    for member in cand.members:
        if serves(ctx.data, member, cand.model, cand.effort, ctx.allowed) and effort_ok(member, cand.model, cand.effort):
            kept.append(member)
        else:
            drops.append((member, "model not served"))
    cand.members = kept
    if not kept:
        cand.drop = "pool empty"
    return drops


def tail(ctx, row, level, cands):
    """The advisor procedure's last step (contrast): present families' base installs the list does not hold."""
    have = {member for cand in cands for member in cand.members}
    found = []
    for family in contrast_installs(ctx.text, ctx.coordinator):
        if family in have:
            continue
        model, effort = choose_tuple(family, level) if row == "advisor.choose" else \
            (legacy_cell(family, "advisor", None, level) or ("default", "none"))
        cand = Cand(family, model=model, effort=effort, pin="default")
        cand.why.append("contrast")
        found.append(cand)
    return found


def named_first(ctx, row, level, cands):
    named = ctx.named
    if not named:
        return cands
    mine = [cand for cand in cands if cand.install == named]
    if not mine:
        family = family_of(named)
        model, effort = choose_tuple(family, level) if row == "advisor.choose" else \
            (legacy_cell(family, "advisor", None, level) or ("default", "none"))
        mine = [Cand(named, model=model, effort=effort, pin="default")]
    for cand in mine:
        cand.why.append("named")
    return mine + [cand for cand in cands if cand.install != named]


def converted_advice(ctx, row):
    return row in ADVICE and "holder" in ctx.data["rows"].get(row, {})


def converted_advice_list(ctx, row, level, cands, drops):
    """Build the configured stages from the converted cell, before reachability, quota or lease filters."""
    holder = ctx.data["rows"][row]["holder"]
    choose = row == "advisor.choose"
    primary = {m: cand for cand in cands if not cand.when for m in cand.members}

    def direct(install, stage):
        cand = primary.get(install)
        if cand is not None:
            cand = cand.clone(install=install, pool=None, members=[install])
        else:
            family = family_of(install)
            model, effort = choose_tuple(family, level) if choose else (
                legacy_cell(family, "advisor", None, level) or ("default", "none"))
            cand = Cand(install, model=model, effort=effort, pin="default")
        cand.why.append(stage)
        return cand

    before = [direct(ctx.named, "named")] if ctx.named else []
    if holder and holder != ctx.named:
        before.append(direct(holder, "holder"))
    contrast = [direct(family, "contrast") for family in contrast_installs(ctx.text, ctx.coordinator)
                if family not in (holder, ctx.named)]
    if choose:
        return before + contrast, []
    picks, drops = within_level(ctx, level, cands, drops)
    order = list(ctx.data["installs"])
    picks.sort(key=lambda cand: order.index(cand.members[0]))
    for cand in picks:
        cand.why.append("pick")
    return before + picks + contrast, drops


def expand_list(ctx, row, level, work_type, ui, cell=False, first=True):
    """Steps 1 and 3 to 5 for one list: (candidates with product-rule drops set, level drops, type fallback)."""
    if cell is False:
        _, cell = row_cell(ctx.data, row, level)
        if row.startswith("implement.") or row == "plan":
            cell = apply_override(ctx, row, level, cell)
    cands, drops, notes = cell_list(ctx, row, level, work_type, cell)
    if row == "mechanical" and level > ROWS[row][1]:
        cands, drops = within_level(ctx, level, cands, drops)
    fallback = False
    if work_type is not None and row.startswith("implement."):
        works = ctx.data["installs"]
        kept = []
        for cand in cands:
            cand.members = [m for m in cand.members if work_type in works.get(m, {}).get("works_on", [])]
            if cand.members:
                kept.append(cand)
        cands = kept
        if not cands:
            cands, drops, notes = cell_list(ctx, row, level, None, cell)
            fallback = True
    if converted_advice(ctx, row):
        cands, drops = converted_advice_list(ctx, row, level, cands, drops)
    elif row in ADVICE:
        cands = named_first(ctx, row, level, cands)
        cands = cands + tail(ctx, row, level, cands)
    for cand in cands:
        cand.why = notes + cand.why + [f"level-{level}"] + (["type-fallback"] if fallback else [])
        # The fallback is today's untyped retry (`route.md` step 2): `pick` without `--type`, so a visual work type
        # no longer selects the default `ui` modifier (part E1; J3 parity).
        modify(ctx, row, level, cand, ui, None if fallback else work_type)
        drops += pool_members(ctx, cand)
        product_rules(ctx, row, level, cand, first)
        if row == "advisor.choose":
            choose_rule(ctx, cand, level)
        cand.reason = not cand.drop and reason_required(printed(cand.members[0], cand.model, cand.effort), cand.effort)
    return cands, drops


def configured_phases(ctx, row, level, work_type, ui):
    """[(phase, candidates, level drops)] after part D6 steps 1 to 5: a plan split prints the plan row first."""
    # `mechanical` has levels 1-4 (5 reads as 4); the built-in table's level 5 equals its level 4.
    _, cell = row_cell(ctx.data, row, min(level, 4) if row == "mechanical" else level)
    if row.startswith("implement.") or row == "plan":
        cell = apply_override(ctx, row, level, cell)
    implement = row.startswith("implement.")
    plan_cell = isinstance(cell, dict) and "plan" in cell
    if implement and (plan_cell or level == 5 and (cell is None or "default" in (cell or {}))):
        phases = [("plan",) + expand_list(ctx, "plan", level, work_type, ui)]
        if plan_cell and cell.get("advisor"):
            phases.append(("check",) + expand_list(ctx, "advisor", level, None, False))
        run_cell = cell["run"] if plan_cell else cell
        phases.append(("run",) + expand_list(ctx, row, level, work_type, ui, cell=run_cell))
        return phases
    return [("run",) + expand_list(ctx, row, level, work_type, ui, cell=cell)]


# ---------------------------------------------------------------------------------------------------------------
# Dispatch filters (step 6) and the printed lines.
# ---------------------------------------------------------------------------------------------------------------

def author_ranks(authors):
    ranks = {}
    for family, model in (authors or {}).items():
        rank = model_rank(family, model) if model else None
        ranks[family] = (rank or 0, rank is not None)
    return ranks


def out_reason(ctx, install, model, effort):
    for source, out_install, out_model in ctx.outs:
        if out_install == install and out_model in (model, printed(install, model, effort)):
            return f"out of quota ({source})"
    return None


def member_drop(ctx, row, cand, member, first_explicit, quota=False, authors=True):
    """The filters of step 6 for one member: a drop reason or None. Quota is read only with `quota`, and before the
    author rule: `run_choice.runs` sets quota drops before `route_pick` applies the author rule to the runs left, so an
    install both out of quota and of an author family is dropped for quota (J1, J3). `authors=False` leaves the author
    rule to the caller (a `then` slot applies it to the option its quota picked)."""
    if quota and local_gateway(ctx.data, member) and ctx.counts().get(member, 0):
        return "local gateway machine slot is in use"
    # An advisor the user names is kept through a recent login or sandbox block, as `quota_drop(named=True)` does.
    if quota and not (row in ADVICE and "named" in cand.why) and (blocked := recent_block_drop(ctx.lines, member)):
        return blocked
    family = family_of(member)
    shown = printed(member, cand.model, cand.effort)
    mfamily = model_family(family, shown, gateway(ctx.data, member))
    reason = offered_model_drop(member, shown) or out_reason(ctx, member, cand.model, cand.effort)
    if reason:
        return reason
    if not serves(ctx.data, member, cand.model, cand.effort, ctx.allowed):
        return "model not served"
    if family in ctx.unreached:
        return f"unreachable from {ctx.own}"
    if row == "advisor.choose":
        if lease_drop(ctx.lease_hosts, family, mfamily):
            return "not in lease hosts"
        if ctx.coordinator in (family, mfamily):
            return "coordinator family"
    elif row in ADVICE or row == "committee":
        # Ordinary advice: an install the user names wins even in the coordinator's family (`SKILL.md`; owner
        # decision 08/12/2026, answer 33). The committee's other seat still needs another family.
        named = row == "advisor" and "named" in cand.why
        if ctx.coordinator and family == ctx.coordinator and not named:
            return "coordinator family"
    if quota:
        recorded = blocked_quota_drop(ctx.lines, member, shown)
        if recorded:
            return recorded
        _, reason = install_quota(ctx.lines, member, shown, ctx.configured.get(family),
                                  quota_exception=ctx.quota_exception)
        if reason:
            return reason
    return author_drop(ctx, row, cand, member, first_explicit) if authors else None


def author_drop(ctx, row, cand, member, first_explicit):
    """The author rule of part E8 for one member: `family unknown`, `author family` or None."""
    family = family_of(member)
    shown = printed(member, cand.model, cand.effort)
    mfamily = model_family(family, shown, gateway(ctx.data, member))
    if row and row.startswith("review.") and ctx.authors:
        if mfamily == "unknown":
            # An opaque model (`app`, `default`, ZCode) on an install of an author family keeps today's reason, as
            # `route_pick` gives it (J3); a gateway, which the legacy section cannot express, stays `family unknown`.
            if family in ctx.authors and not gateway(ctx.data, member):
                return "author family"
            return "family unknown"
        hit = {family, mfamily} & set(ctx.authors)
        if hit:
            ranks = author_ranks(ctx.authors)
            if family != mfamily or not first_explicit or not higher_model(mfamily, shown, ranks):
                return "author family"
    return None


def first_explicits(cands):
    """Part E8 (decision B21): the first `pin=explicit` candidate of each model family in the row's configured list.
    First dispatch and retry both read this one map, so a later explicit candidate never keeps a same-family review."""
    firsts = {}
    for cand in cands:
        if cand.drop is None and cand.pin == "explicit" and cand.members:
            member = cand.members[0]
            family = model_family(family_of(member), printed(member, cand.model, cand.effort), gateway(None, member))
            firsts.setdefault(family, cand)
    return firsts


def is_first_explicit(firsts, cand, member, model, effort):
    return firsts.get(model_family(family_of(member), printed(member, model, effort))) is cand


def quota_slot_drop(reasons):
    """Prefer a generic quota drop when one option fails on a window without a weekly floor."""
    return min(reasons, key=lambda reason: reason != "out of quota")


QUOTA_AGE_MINUTES = 30


def prefer_metered(runnable, lines, describe, configured=None, data=None):
    """In a row, put usable fresh readings ahead of no-limits gateway installs in their existing slots."""
    unlimited = {match[1] for line in lines if (match := quota_probe.UNLIMITED.fullmatch(line))}
    if not unlimited:
        return runnable
    current = quota_probe.now()
    cutoff = current - timedelta(minutes=QUOTA_AGE_MINUTES)
    fresh = []
    for line in lines:
        if match := quota_probe.READING.fullmatch(line):
            try:
                measured = quota_probe.timestamp(match[3])
            except ValueError:
                continue
            if cutoff <= measured <= current:
                fresh.append(line)
    ordered, positions, metered, no_limits = list(runnable), [], [], []
    for index, item in enumerate(runnable):
        run = describe(item)
        if run is None:
            continue
        member, model = run
        if family_of(member) == "claude" and unlimited.intersection(install_labels(member)):
            if not gateway(data, member):
                continue
            no_limits.append(item)
        elif quota_of(fresh, member, model, (configured or {}).get(family_of(member))) == "ok":
            metered.append(item)
        else:
            continue
        positions.append(index)
    for index, item in zip(positions, metered + no_limits):
        ordered[index] = item
    return ordered


def prefer_short_window(runnable, lines, describe):
    """Keep the family's slot and use a later, equal install if cached readings favor its 5-hour window."""
    if not any(quota_probe.FRESH_CACHED.fullmatch(line) for line in lines):
        return runnable, set()
    ordered, first, promoted = list(runnable), {}, set()
    for index, item in enumerate(runnable):
        candidate = describe(item)
        if candidate is None:
            continue
        member, is_gateway, model, effort, band, protected = candidate
        family = family_of(member)
        signature = (model, effort, band) if not protected else None
        at, incumbent, original = first.setdefault((family, is_gateway), (index, member, signature))
        if incumbent == member or signature is None or signature != original or at in promoted:
            continue
        pool = quota_pool(family, model)
        if (quota_probe.short_window_state(lines, family, install_labels(member), pool) is True
                and quota_probe.short_window_state(lines, family, install_labels(incumbent), pool) is False):
            ordered[at], ordered[index] = ordered[index], ordered[at]
            promoted.add(at)
    return ordered, promoted


def first_per_family(ctx, row, runnable, cands):
    """Part F: new runs use the first eligible install of each family; an install of a family an earlier candidate
    already holds is dropped (owner decision, 08/12/2026). A repeated install is not another install, the members of
    one pool candidate stay in their spread order, and gateway installs count apart from the family's own program.
    A fresh 5-hour window can move an equally eligible install into the family's first slot (16/12/2026)."""
    data = ctx.data
    pins = first_explicits(cands) if row and row.startswith("review.") else {}

    def describe(item):
        cand, member, _ = item
        pinned = row == "plan" and cand.pin == "explicit" or is_first_explicit(
            pins, cand, member, cand.model, cand.effort)
        return (member, gateway(data, member), printed(member, cand.model, cand.effort), cand.effort,
                data["installs"][member]["levels"], pinned or cand.pool or pool_of(data, member))

    runnable, promoted = prefer_short_window(runnable, ctx.lines, describe)
    kept, drops, first = [], [], {}
    for index, item in enumerate(runnable):
        cand, member = item[0], item[1]
        holder = first.setdefault((family_of(member), gateway(data, member)), (cand, member))
        if holder[1] != member and not (cand.pool and holder[0] is cand):
            drops.append((member, "earlier eligible install of the same family"))
            continue
        if index in promoted:
            cand.why.append("5h-window-first")
        kept.append(item)
    return kept, drops


def dispatch(ctx, row, cands):
    """Step 6 over one list: (runnable (cand, member, fell_back) in order, drops)."""
    runnable, drops = [], []
    firsts = first_explicits(cands)
    index = 0
    while index < len(cands):
        cand = cands[index]
        slot = [cand]
        if index + 1 < len(cands) and cands[index + 1].when == "then":
            slot.append(cands[index + 1])
        index += len(slot)
        live = [c for c in slot if c.drop is None]
        for c in slot:
            if c.drop:
                reason = c.drop
                if row == "advisor.choose" and reason == "below level floor" and c.members:
                    # `choose.md` checks reach, the lease's hosts and the coordinator's family before any level rule,
                    # so one of those names the drop first (J3 parity); the floor still drops the candidate.
                    reason = member_drop(ctx, row, c, c.members[0], False, authors=False) or reason
                drops.append((c.install or c.pool, reason))
        if not live:
            continue
        if len(slot) == 2 and len(live) == 2:
            # A legacy `then` slot (part E3) uses the first otherwise eligible option.
            member = cand.install
            explicit = [firsts.get(model_family(family_of(member), printed(member, c.model, c.effort))) is c
                        for c in slot]
            reasons = [member_drop(ctx, row, c, member, e, quota=True, authors=False)
                       for c, e in zip(slot, explicit)]
            recorded = [(member, reason) for reason in reasons if reason and
                        (reason == MODEL_NOT_OFFERED or reason.endswith(RECORDED_SUFFIX)
                         or reason.startswith(RECENT_BLOCK_DROP))]
            drops.extend(recorded)
            ready = [i for i, reason in enumerate(reasons) if reason is None]
            if ready:
                reason = author_drop(ctx, row, slot[ready[0]], member, explicit[ready[0]])
                if reason:
                    drops.append((member, reason))
                else:
                    runnable.append((slot[ready[0]], member, ready[0] == 1 and reasons[0] != MODEL_NOT_OFFERED))
                continue
            if not recorded:
                quota_reasons = [reason for reason in reasons
                                 if reason.startswith("out of quota") or reason == "below weekly floor"]
                drops.append((member, quota_slot_drop(quota_reasons) if quota_reasons else reasons[0]))
            continue
        cand = live[0]
        ready = []
        for member in cand.members:
            first_explicit = firsts.get(model_family(family_of(member), printed(member, cand.model, cand.effort))) is cand
            reason = member_drop(ctx, row, cand, member, first_explicit, quota=True)
            if reason:
                drops.append((member, reason))
            else:
                ready.append(member)
        if cand.pool and len(ready) > 1:
            key = spread_key(ctx.lines, ctx.counts(), list(ctx.data["pools"][cand.pool]))
            ready.sort(key=key)
            cand.why.append("pool-spread")
        for member in ready:
            runnable.append((cand, member, False))
    return runnable, drops


def dispatch_advice(ctx, row, cands, level_drops):
    """J2: preserve each stage's drops, including a pick drop for an install already tried directly."""
    if row == "advisor.choose":
        return dispatch(ctx, row, cands)
    before = [cand for cand in cands if "named" in cand.why or "holder" in cand.why]
    seen = {cand.install for cand in before}
    runnable, drops = dispatch(ctx, row, before)
    picks = [cand for cand in cands if "pick" in cand.why]
    # The independent pick sees levels, reach and quota. Only its surviving lines enter the advice family filter.
    picked, pick_drops = dispatch(ctx, None, picks)
    picked, family_drops = first_per_family(ctx, None, picked, picks)
    pick_drops += family_drops
    for cand, member, fell_back in picked:
        if member in seen:
            continue
        seen.add(member)
        if family_of(member) == ctx.coordinator:
            drops.append((member, "coordinator family"))
        else:
            runnable.append((cand, member, fell_back))
    drops += install_order(ctx, level_drops + pick_drops)
    contrast = [cand for cand in cands if "contrast" in cand.why and cand.install not in seen]
    more, contrast_drops = dispatch(ctx, row, contrast)
    return runnable + more, drops + contrast_drops


def entry_of(cand, member, phase, step, fell_back=False, data=None):
    model = printed(member, cand.model, cand.effort)
    entry = Entry(member, model, cand.effort, ",".join(cand.why), cand.reason, cand.pin, phase, fell_back)
    entry.step, entry.capped = step, cand.capped
    entry.gateway = gateway(data, member)
    return entry


def format_entry(entry):
    parts = [entry.install, entry.model, f"effort={entry.effort}", f"scale={scale(entry.effort)}",
             f"transport={entry.transport}", f"quota={entry.quota}", f"family={entry.family}", f"pin={entry.pin}"]
    if entry.step:
        parts.append(f"step={entry.step}")
    if entry.seat:
        parts.append(f"seat={entry.seat}")
    parts.append(f"why={entry.why}")
    if entry.reason:
        parts.append("reason-required")
    if entry.needs_yes:
        parts.append("needs-yes")
    if entry.capped:
        parts.append(f"capped {entry.capped}")
    if entry.fell_back:
        parts.append("quota-fallback")
    return " ".join(parts)


def dedupe_drops(drops):
    seen, found = set(), []
    for install, reason in drops:
        if (install, reason) not in seen:
            seen.add((install, reason))
            found.append((install, reason))
    return found


# ---------------------------------------------------------------------------------------------------------------
# Retry (part D5).
# ---------------------------------------------------------------------------------------------------------------

def model_cap(family, model, volume):
    """(the highest effort a retry may reach on this model, the rule that caps it): never `max` on a retry."""
    info = FAM.get(family, {}).get("models", {}).get(model, {})
    top = info.get("top", TOP.get(family, "xhigh"))
    if volume and SCALE.index(top) > SCALE.index("medium"):
        return "medium", "volume"
    return top, "top"


def next_model(ctx, members, model, level):
    """The next model up the family's ladder that every member of the candidate serves (one install, or a pool's
    members after step 4), so a pool's step does not depend on which member quota put first."""
    family = family_of(members[0])
    if any(gateway(ctx.data, m) for m in members) or family not in ("claude", "codex", "antigravity"):
        return None
    ladder = FAM[family]["ladder"]
    rank = model_rank(family, printed(members[0], model, "medium")) if family == "antigravity" else \
        model_rank(family, model)
    if rank is None:
        return None
    for other in ladder:
        other_rank = model_rank(family, printed(members[0], other, "medium") if family == "antigravity" else other)
        if other_rank is None or other_rank <= rank:
            continue
        if UNAVAILABLE.search(other) or (family == "claude" and below_floor(other, level)):
            continue
        if not all(serves(ctx.data, m, other, "medium", ctx.allowed) for m in members):
            continue
        return other
    return None


def sequence(ctx, row, level, phase, cands):
    """S for one phase: [(step id, cand, model, effort, needs_yes, cap rule)] with repeated tuples skipped."""
    steps, seen = [], set()
    volume = row in VOLUME
    live = [cand for cand in cands if cand.drop is None]
    for i, cand in enumerate(live, 1):
        family = family_of(cand.members[0])
        generated = []
        if row == "mechanical" or cand.effort not in SCALE:
            generated.append((0, 0, cand.model, cand.effort, False))
            rule = "mechanical" if row == "mechanical" else None
        else:
            top, rule = model_cap(family, cand.model, volume)
            start = SCALE.index(cand.effort)
            for k, effort in enumerate(SCALE[start:SCALE.index(top) + 1] if start <= SCALE.index(top) else SCALE[start:start + 1]):
                generated.append((0, k, cand.model, effort, False))
            nxt = next_model(ctx, cand.members, cand.model, level)
            if nxt:
                ntop, _ = model_cap(family, nxt, volume)
                effort = SCALE[min(SCALE.index(cand.effort), SCALE.index(ntop))]
                raises = TIERS.index(tier_of(family, nxt) or "fast") > TIERS.index(tier_of(family, cand.model) or "fast")
                generated.append((1, 0, nxt, effort, raises))
        for m, k, model, effort, needs in generated:
            if row == "advisor.choose":
                found = choose_eligible(cand.members[0], model, effort, level, lambda m: all(
                    serves(ctx.data, i, m, "medium", ctx.allowed) for i in cand.members))
                if isinstance(found, str):
                    continue
                model, effort, _ = found
            key = (cand.install or cand.pool, model, effort)
            if key in seen:
                continue
            seen.add(key)
            steps.append((f"{phase}.c{i}.m{m}.e{k}", cand, model, effort, needs, rule))
    return steps


def step_ids(ctx, row, level, phase, cands):
    """{(install or pool, model, effort): step id} of the phase's sequence S, the first step holding each tuple."""
    found = {}
    for step, cand, model, effort, _, _ in sequence(ctx, row, level, phase, cands):
        found.setdefault((cand.install or cand.pool, model, effort), step)
    return found


def step_entry(ctx, row, phase_step, member, level):
    step, cand, model, effort, needs, _ = phase_step
    other = cand.clone(model=model, effort=effort)
    other.why = [w for w in cand.why if w != "capped"] + ["retry"]
    other.reason = reason_required(printed(member, model, effort), effort)
    entry = entry_of(other, member, step.split(".")[0], step, data=ctx.data)
    entry.needs_yes = needs
    return entry


def retry_answer(ctx, row, level, work_type, ui, origin_now, retry_from):
    """The printed lines of `resolve --retry-from` (part D5), from `retry_result`."""
    notes, entry, drops = retry_result(ctx, row, level, work_type, ui, origin_now, retry_from)
    body = [format_entry(entry)] if entry else []
    return notes + body + ([f"drop {i}: {r}" for i, r in dedupe_drops(drops)] if drops is not None else [])


def retry_result(ctx, row, level, work_type, ui, origin_now, retry_from):
    """(note lines, the next step's Entry or None, drops or None when no drop line prints) of `--retry-from`: the one
    retry answer `resolve` prints and `ledger.py start --retry-from` accepts."""
    origin, step, install, model, effort = retry_from
    phase = step.split(".")[0] if re.fullmatch(r"(plan|run|check)\.c\d+\.m\d+\.e\d+", step) else None
    phases = {name: cands for name, cands, _ in configured_phases(ctx, row, level, work_type, ui)}
    if phase is None or phase not in phases:
        return ["retry origin changed; restart"], None, None
    steps = sequence(ctx, row, level, phase, phases[phase])
    steps = prefer_metered(steps, ctx.lines, lambda item: (item[1].members[0], item[1].model), ctx.configured,
                           ctx.data)
    lines = []
    position = None
    if origin == origin_now:
        for index, item in enumerate(steps):
            if item[0] == step and install in item[1].members and item[3] == effort \
                    and model in (item[2], printed(install, item[2], item[3])):
                position = index
    if position is None:
        lines.append("retry origin changed")
        remaining = [item for item in steps if not (install in item[1].members and item[3] == effort
                                                     and model in (item[2], printed(install, item[2], item[3])))]
        fresh = True
    else:
        remaining = steps[position + 1:]
        fresh = False
    if not remaining:
        return lines + ["retry exhausted"], None, None
    drops = []
    failed = steps[position] if position is not None else None
    firsts = first_explicits(phases[phase])
    for item in remaining:
        cand = item[1]
        members = [install] if cand.pool and install in cand.members and failed and failed[1] is cand else cand.members
        for member in members:
            probe = cand.clone(model=item[2], effort=item[3])
            reason = member_drop(ctx, row, probe, member, is_first_explicit(firsts, cand, member, item[2], item[3]),
                                 quota=True)
            if reason:
                drops.append((member, reason))
                continue
            entry = step_entry(ctx, row, item, member, level)
            if fresh:
                entry.why += ",retry-fresh"
            if failed and failed[5] and (failed[1], failed[2]) != (cand, item[2]):
                family = family_of(member)
                cap = model_cap(family, failed[2], row in VOLUME)[0] if failed[3] in SCALE else failed[3]
                if failed[3] == cap or failed[5] == "mechanical":
                    entry.capped = failed[5]
            return lines, entry, drops
    return lines + ["no eligible candidate"], None, drops


# ---------------------------------------------------------------------------------------------------------------
# Resolution per state.
# ---------------------------------------------------------------------------------------------------------------

def origin_of(row, level, ui, work_type, ctx, source, defaults_version):
    payload = [row, level, bool(ui), work_type, ctx.coordinator, sorted(ctx.lease_hosts or []) or None, ctx.named,
               sorted((ctx.authors or {}).items()) or None, bool(ctx.third),
               hashlib.sha256(source.raw).hexdigest() if source.state == "matrix" else legacy_digest(ctx.text),
               defaults_version]
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]
    return f"{row}:{level}:{digest}"


def legacy_entries(ctx, row, level, work_type, retry=False, reach=True):
    """The legacy reader's (entries, drops, state note) for one row."""
    text = ctx.text
    if row in ("advisor", "advisor.choose", "committee"):
        return legacy_advice(ctx, row, level, retry, reach)
    if row == "image":
        matrix = am.parse(text)
        if not config.usable(matrix):
            return [], [], None if matrix.state == "absent" else "matrix invalid"
        entries = [Entry(agent, D["image"]["codex"][0], D["image"]["codex"][1], "default-image", False)
                   for agent in matrix.agents if family_of(agent) == "codex"]
        return entries, [], None
    kind = LEGACY_KIND[row]
    state, entries, drops = legacy_pick(text, kind, level, work_type, ctx.authors, ctx.lines, ctx.coordinator,
                                        retry, reach)
    return entries, drops, "matrix invalid" if state == "invalid" else None


def quota_drop(lines, install, model, *, quota_exception=None, named=False):
    """`named`: the user named this agent, so a recent login or sandbox block does not drop it."""
    recorded = ((None if named else recent_block_drop(lines, install)) or offered_model_drop(install, model)
                or blocked_quota_drop(lines, install, model))
    if recorded:
        return recorded
    return install_quota(lines, install, model, quota_exception=quota_exception)[1]


def lease_drop(lease_hosts, family, mfamily):
    """`choose.md`: the family must be among the lease's Hosts; a Claude model served through another host counts as
    Claude, so the transport family and the model family must both be there."""
    if lease_hosts is None:
        return None
    return None if {family, mfamily} - {"unknown"} <= set(lease_hosts) else "not in lease hosts"


def choose_pick(ctx, install, listed, level):
    """Part J2 for one choose-mode pick: (printed model, effort, why notes, reason) or a drop reason (str)."""
    family = family_of(install)
    model, effort = choose_tuple(family, level)
    if listed:
        model = base_model(family, listed)
    found = choose_eligible(install, model, effort, level, lambda m: serves(None, install, m, "medium", ctx.allowed))
    if isinstance(found, str):
        return found
    model, effort, notes = found
    shown = printed(install, model, effort)
    return shown, effort, notes, reason_required(shown, effort)


def legacy_advice(ctx, row, level, retry=False, reach=True):
    """The `advisor` references' order at the baseline: named, the `advisor` role holder, the candidate lines of
    `pick --kind advisor` (not in choose mode; a `drop` line names no one, so it is reported and not tried), then
    contrast; ineligible picks dropped with their reason. Ordinary advice and the committee compare the install's
    family with the coordinator's (`SKILL.md`); choose mode also the model's (`choose.md`)."""
    text = ctx.text
    matrix = am.parse(text)
    usable = config.usable(matrix)
    coordinator = ctx.coordinator
    choose = row == "advisor.choose"
    holder = matrix.roles.get("advisor") if usable else None
    order = ([("named", ctx.named)] if ctx.named else []) + ([("holder", holder)] if holder else [])
    if not choose and usable:  # choose mode goes from the holder straight to contrast (`choose.md`)
        _, picks, pick_drops = legacy_pick(text, "advisor", level, None, None, ctx.lines, coordinator, retry, reach)
        order += [("pick", entry) for entry in picks] + [("pick-drop", drop) for drop in pick_drops]
    order += [("contrast", family) for family in contrast_installs(text, coordinator)]
    seen, entries, drops = set(), [], []
    own, unreached = (ctx.own, ctx.unreached) if reach else (None, set())
    for how, item in order:
        if how == "pick-drop":
            drops.append(item)
            continue
        install = item.install if how == "pick" else item
        if install in seen:
            continue
        seen.add(install)
        family = family_of(install)
        entry = matrix.agents.get(install) if usable else None
        listed = am.choose_model(entry, "advisor", None, level)[0] if entry else None
        drop = None
        if choose:
            found = choose_pick(ctx, install, listed if install == holder else None, level)
            if isinstance(found, str):
                drops.append((install, found))
                continue
            model, effort, notes, reason = found
            why, pinned = ",".join([how] + notes), install == holder and bool(listed)
            mfamily = model_family(family, model)
            if family in unreached:
                drop = f"unreachable from {own}"
            elif lease_drop(ctx.lease_hosts, family, mfamily):
                drop = "not in lease hosts"
            elif coordinator in (family, mfamily):
                drop = "coordinator family"
            else:
                drop = quota_drop(ctx.lines, install, model, named=how == "named")
        elif how == "pick":
            model, effort, why, reason, pinned = item.model, item.effort, item.why, item.reason, item.pin == "explicit"
            if family == coordinator:
                drop = "coordinator family"
        else:
            model, effort, why, reason = legacy_choice(install, listed, "advisor", level, None, retry)
            why, pinned = f"{how},{why}", why.startswith("matrix-model,")
            if family in unreached:
                drop = f"unreachable from {own}"
            elif family == coordinator and how != "named":  # `SKILL.md`: an agent the user names wins
                drop = "coordinator family"
            else:
                drop = quota_drop(ctx.lines, install, model, named=row in ADVICE and how == "named")
        if drop:
            drops.append((install, drop))
            continue
        entries.append(Entry(install, model, effort, why, reason, "explicit" if pinned else "default"))
    note = "matrix invalid" if matrix.state != "absent" and not usable else None
    if row == "committee":
        return default_seats(ctx, level, entries, retry), drops, note
    return entries, drops, note


def coordinator_seat(family, level):
    seat = "frontier" if level >= D["committee"]["frontier_from"] else "strong"
    model = FAM.get(family, {}).get(seat)
    if not model:
        return None
    return model, default_effort(family, model, "high") if seat == "frontier" else "medium"


def default_seats(ctx, level, others, retry=False):
    """`committee.md` "Composition": the coordinator's-family seat, the first eligible other-family pick of the advisor
    order (the next one takes the seat when it is filtered), and with `--third` one contrast family neither seated
    member has. Only seated members are printed (part E3a)."""
    coordinator = ctx.coordinator
    entries = []
    seat = coordinator_seat(coordinator, level) if coordinator else None
    if seat:
        install = coordinator
        entry = Entry(install, printed(install, *seat), seat[1], "coordinator-seat", reason_required(
            printed(install, *seat), seat[1]))
        entry.seat = "coordinator"
        entries.append(entry)
    other = next((entry for entry in others if family_of(entry.install) != coordinator), None)
    if other:
        other.seat = "other"
        entries.append(other)
    if ctx.third and other:
        taken = {family_of(e.install) for e in entries}
        for family in contrast_installs(ctx.text, coordinator):
            if family in taken:
                continue
            model, effort, why, reason = legacy_choice(family, None, "advisor", level, None, retry)
            if family in ctx.unreached or quota_drop(ctx.lines, family, model, quota_exception=ctx.quota_exception):
                continue
            if ctx.state in ("matrix", "none"):
                base = base_model(family, model)
                if out_reason(ctx, family, base, effort) or not serves(ctx.data, family, base, effort, ctx.allowed):
                    continue
            entry = Entry(family, model, effort, f"third,contrast,{why}", reason)
            entry.seat = "third"
            entries.append(entry)
            break
    return entries


def matrix_committee(ctx, level):
    _, cell = row_cell(ctx.data, "committee", 0)
    if cell is None and converted_advice(ctx, "advisor"):
        phases, drops = matrix_answer(ctx, "advisor", level)
        # Naming keeps an advisor through a recent block, not a committee seat.
        blocked = [(e.install, recent_block_drop(ctx.lines, e.install)) for e in phases[0][1]]
        blocked = [(install, reason) for install, reason in blocked if reason]
        drops = blocked + drops
        entries = default_seats(ctx, level, [e for e in phases[0][1] if e.install not in dict(blocked)])
        for entry in entries:
            if entry.seat == "coordinator":
                entry.step = "run.c0.m0.e0"
                entry.why = "default-row,coordinator-seat"
        return entries, drops
    coordinator = ctx.coordinator
    entries, drops = [], []
    if cell is None:
        seat = coordinator_seat(coordinator, level) if coordinator else None
        if seat:
            entry = Entry(coordinator, printed(coordinator, *seat), seat[1], "default-row,coordinator-seat",
                          reason_required(printed(coordinator, *seat), seat[1]))
            entry.seat, entry.step = "coordinator", "run.c0.m0.e0"
            entries.append(entry)
        phases = configured_phases(ctx, "advisor", level, None, False)
        others = phases[0][1]
    else:
        item = cell["coordinator"].get(coordinator)
        if item:
            cand = build_cands(ctx, [item])[0]
            product_rules(ctx, "committee", level, cand)
            if cand.drop is None:
                entry = entry_of(cand, cand.members[0], "run", "run.c0.m0.e0", data=ctx.data)
                entry.why = "matrix-row,coordinator-seat"
                entry.seat = "coordinator"
                entries.append(entry)
        others = build_cands(ctx, cell["seats"])
        others += tail(ctx, "advisor", level, others)
        for cand in others:
            cand.why = ["matrix-row"] + cand.why
            product_rules(ctx, "committee", level, cand)
            cand.reason = not cand.drop and reason_required(printed(cand.members[0], cand.model, cand.effort), cand.effort)
    runnable, more = dispatch(ctx, "committee", others)
    drops += more
    live = [c for c in others if c.drop is None]
    # Part E3a: the first candidate that passes the filters takes the other seat; the rest are not seated.
    other = runnable[0] if runnable else None
    if other:
        cand, member, fell_back = other
        entry = entry_of(cand, member, "run", f"run.c{live.index(cand) + 1}.m0.e0", fell_back, data=ctx.data)
        entry.seat = "other"
        entries.append(entry)
    if ctx.third and other:
        # A family neither seated member has: the transport family and the model family of both seats.
        taken = {e.quota for e in entries} | {e.family for e in entries} - {"unknown"}
        if cell is not None and cell.get("third"):
            thirds = build_cands(ctx, cell["third"])
            for cand in thirds:
                product_rules(ctx, "committee", level, cand)
                cand.reason = not cand.drop and reason_required(printed(cand.members[0], cand.model, cand.effort),
                                                                cand.effort)
            found, more = dispatch(ctx, "committee", thirds)
            drops += more
        else:
            found = []
            for family in contrast_installs(ctx.text, coordinator):
                model, effort, why, reason = legacy_choice(family, None, "advisor", level)
                cand = Cand(family, model=base_model(family, model), effort=effort, pin="default")
                cand.why, cand.reason = ["third", "contrast"], reason
                if member_drop(ctx, "committee", cand, family, False) is None and \
                        quota_drop(ctx.lines, family, model, quota_exception=ctx.quota_exception) is None:
                    found.append((cand, family, False))
        for cand, member, fell_back in found:
            entry = entry_of(cand, member, "run", None, fell_back, data=ctx.data)
            if entry.quota in taken or entry.family in taken:
                continue
            entry.seat = "third"
            entries.append(entry)
            break
    return entries, dedupe_drops(drops)


def selection_row(ctx, source, row, level):
    """(context, row) to select with. `advisor.goal` is an advisor run (`docs/specs/advisor-goal-and-verify.md` C.3):
    it selects exactly as `advisor` does (named install, the advisor holder, the legacy path and the coordinator-family
    filter). A confirmed matrix that states its own non-default `advisor.goal` cell at the level keeps that cell
    (`docs/specs/decision-matrix.md` B3, B10): the row's cells stand in for the advisor row's, with no holder, so the
    named install and the coordinator-family filter still apply. A goal cell that aliases `advisor` resolves in this one
    step to the advisor row itself, so the substitution never makes the advisor row alias itself."""
    if row != "advisor.goal":
        return ctx, row
    cell = None
    if source.state == "matrix" and level is not None:
        _, cell = row_cell(ctx.data, row, level)
    if cell is not None and cell != {"default": True} and cell != {"as": "advisor"}:
        stated = {key: value for key, value in ctx.data["rows"][row].items() if key != "holder"}
        ctx = copy.copy(ctx)
        ctx.data = dict(ctx.data, rows=dict(ctx.data["rows"], advisor=stated))
    return ctx, "advisor"


def resolve_lines(ctx, source, row, level, work_type=None, ui=False, retry_from=None):
    """The printed answer of `resolve` (part G1)."""
    if row == "judge":
        return [f"host-managed source={source.state} judge: the host's small model sets the model and effort"]
    if source.state == "none" and ctx.data is None:
        ctx.data = default_data(ctx.text)  # part E7: the default rows take the strength table's place
    if source.state in ("invalid", "unsupported") and not source.legacy:
        return [f"runnable source={source.state}", source.note]
    origin = origin_of(row, level, ui, work_type, ctx, source, D["version"])
    head = [f"runnable source={source.state} origin={origin}"]
    ctx, row = selection_row(ctx, source, row, level)
    if source.note:
        head.append(source.note)
    if source.state not in ("matrix", "none"):
        entries, drops, note = legacy_entries(ctx, row, level, work_type, retry=retry_from is not None)
        for index, entry in enumerate(entries, 1):
            entry.step = entry.step or f"run.c{index}.m0.e{1 if retry_from else 0}"
        body = [format_entry(entry) for entry in entries]
        if row == "committee" and not any(e.seat == "other" for e in entries):
            body = ["committee unavailable: one family"] + body
        # An empty answer is an explicit no-route, never the strength table, which would drop a rejected file's
        # exclusions and gateway constraints (part E7); an unusable section is one no-route line.
        if note == "matrix invalid" and not body:
            return head + [LEGACY_INVALID]
        body = body or [NO_ELIGIBLE]
        if note:
            body.append(note)
        return head + body + [f"drop {install}: {reason}" for install, reason in drops]
    if row == "committee":
        entries, drops = answer(ctx, source, row, level, work_type, ui)
        if not any(e.seat == "other" for e in entries):
            return head + ["committee unavailable: one family"] + [format_entry(e) for e in entries] + \
                [f"drop {i}: {r}" for i, r in drops]
        return head + [format_entry(e) for e in entries] + [f"drop {i}: {r}" for i, r in drops]
    if row != "image" and ROWS[row] is not None and level is None:
        raise ValueError("level")
    level = level or 1
    if retry_from:
        return head[:1] + retry_answer(ctx, row, level, work_type, ui, origin, retry_from)
    body = []
    phases, drops = matrix_answer(ctx, row, level, work_type, ui)
    for phase, entries, _ in phases:
        if not entries and phase != "check":
            body.append("no eligible candidate")
        body += [format_entry(entry) for entry in entries]
    return head + body + [f"drop {install}: {reason}" for install, reason in drops]


def matrix_answer(ctx, row, level, work_type=None, ui=False):
    """A confirmed matrix's first answer: ([(phase, runnable entries, drops)], all drops), every rule of part D6
    applied."""
    body, drops = [], []
    under_lease = ctx.lease_hosts is not None
    out_tiers = [tier_of(family_of(i), m) for _, i, m in ctx.outs]
    staged = False
    for phase, cands, level_drops in configured_phases(ctx, row, level, work_type, ui):
        phase_row = "advisor" if phase == "check" else row
        if converted_advice(ctx, phase_row):
            runnable, phase_drops = dispatch_advice(ctx, phase_row, cands, level_drops)
            staged = True
        else:
            runnable, more = dispatch(ctx, row, cands)
            if row not in ADVICE:
                runnable, family_drops = first_per_family(ctx, "plan" if phase == "plan" else row, runnable, cands)
                more += family_drops
            phase_drops = install_order(ctx, dedupe_drops(level_drops + more))
        drops += phase_drops
        runnable = prefer_metered(runnable, ctx.lines, lambda item: (item[1], item[0].model), ctx.configured,
                                  ctx.data)
        steps = step_ids(ctx, row, level, phase, cands)
        entries, seen = [], {}
        for cand, member, fell_back in runnable:
            # Every printed step id names that tuple's place in the one sequence S of part D5, so a cursor the
            # resolver printed is always found again on unchanged inputs. A tuple S holds under an earlier candidate
            # (a repeated install, an `advisor.choose` candidate the eligibility rule normalized onto an earlier one)
            # is offered once, under that earlier step. A pool's members are one candidate and all stay.
            key = (cand.install or cand.pool, cand.model, cand.effort)
            step = steps.get(key)
            if step is None or seen.setdefault(step, cand) is not cand:
                continue
            entry = entry_of(cand, member, phase, step, fell_back, data=ctx.data)
            if ctx.outs and not row.startswith("review.") and not under_lease:
                tier = tier_of(family_of(member), cand.model)
                if tier and any(t and TIERS.index(tier) > TIERS.index(t) for t in out_tiers):
                    entry.needs_yes = True
            entries.append(entry)
        body.append((phase, entries, phase_drops))
    return body, drops if staged else install_order(ctx, dedupe_drops(drops))


def answer(ctx, source, row, level, work_type=None, ui=False, retry_from=None):
    """The one routing answer of a confirmed matrix or the default rows (states `matrix` and `none`, part G1): (every
    runnable Entry in printed order, drops). Each entry carries its install, model, effort, phase, step (the resolver
    step: the first answer's, or with `retry_from` the next step of part D5), committee seat and `dispatcher`, the
    coordinator it was resolved for. `resolve` prints it, and `route_pick.pick`, `review_route.route` and
    `ledger.py start` read it, so no consumer derives a tuple of its own."""
    if row == "committee":
        entries, drops = matrix_committee(ctx, level)
        # The coordinator seat normally skips dispatch filtering; an exception still needs the hard limits.
        for entry in entries:
            if entry.seat == "coordinator" and entry.install == ctx.quota_exception:
                reason = quota_drop(ctx.lines, entry.install, entry.model, quota_exception=ctx.quota_exception)
                if reason:
                    entries.remove(entry)
                    drops.append((entry.install, reason))
                break
    elif retry_from:
        origin = origin_of(row, level, ui, work_type, ctx, source, D["version"])
        _, entry, drops = retry_result(ctx, row, level or 1, work_type, ui, origin, retry_from)
        entries, drops = [entry] if entry else [], list(drops or ())
    else:
        phases, drops = matrix_answer(ctx, row, level, work_type, ui)
        entries = [entry for _, found, _ in phases for entry in found]
    for entry in entries:
        entry.dispatcher = ctx.coordinator
    return entries, drops


def configured_entries(ctx, source, row, level, work_type=None, ui=False):
    """`configured`: (entries, drops) before the dispatch filters."""
    ctx, row = selection_row(ctx, source, row, level)
    if source.state == "matrix":
        configured_row = row
        if row == "committee":
            _, cell = row_cell(ctx.data, row, 0)
            if cell is None:
                configured_row = "advisor"
        if configured_row == "committee":
            phases = [("run", build_cands(ctx, cell["seats"]), [])]
        else:
            phases = configured_phases(ctx, configured_row, level, work_type, ui)
        entries, drops = [], []
        for phase, cands, level_drops in phases:
            staged = converted_advice(ctx, "advisor" if phase == "check" else configured_row)
            seen = set()
            drops += level_drops
            live = [c for c in cands if c.drop is None]
            steps = step_ids(ctx, row, level, phase, cands) if row != "committee" else {}
            for cand in cands:
                if cand.drop:
                    drops.append((cand.install or cand.pool, cand.drop))
                    continue
                step = steps.get((cand.install or cand.pool, cand.model, cand.effort),
                                 f"{phase}.c{live.index(cand) + 1}.m0.e0")
                for member in cand.members:
                    if staged:
                        key = (member, cand.model, cand.effort)
                        if key in seen:
                            continue
                        seen.add(key)
                    entries.append(entry_of(cand, member, phase, step, data=ctx.data))
        return entries, dedupe_drops(drops)
    plain = Context(ctx.text, None, source.state, ctx.coordinator, (), dict, ctx.lease_hosts, None, ctx.named,
                    ctx.third)
    entries, drops, _ = legacy_entries(plain, row, level, work_type, reach=False)
    return entries, drops


def all_levels(row):
    axis = ROWS[row]
    return [1] if axis is None else list(range(axis[0], axis[1] + 1))


def model_state(lines, family, model=None, current=None, labels=None, configured=None):
    """`quota_probe.quota_state` for one family's run of `model`: the one quota decision (routing-resolver.md)."""
    return quota_probe.quota_state(lines, family, pool=quota_pool(family, model), labels=labels,
                                   configured=configured, current=current)


def review_candidates(text, source, kind, level=None):
    """A confirmed matrix's configured candidates of `review.<kind>` (`code`, `security`, ...) at `level`, or at every
    level without one (`decision_matrix.py configured`): the entries, each with its install, model, effort, `quota`,
    `family` and `pin` (part E8)."""
    ctx = Context(text, source.data, source.state)
    found = []
    for at in [level] if level else all_levels(f"review.{kind}"):
        found += configured_entries(ctx, source, f"review.{kind}", at)[0]
    return found


def role_family(text, source, kind, level=None):
    """The family holding a review kind's role: in a confirmed matrix the install family of the row's first candidate
    at `level` (a review role holder reviews at every level, decision B14), else the legacy role holder's family."""
    if source.state != "matrix":
        return config.read_roles(text, source).get(kind + " review")
    found = review_candidates(text, source, kind, level or 1)
    return found[0].quota if found else None


def review_states(text, lines, kind, level=None, current=None, configured=None, source=None, recorded_drops=None,
                  *, ignore_recent_blocks=False):
    """{family: state} for one review kind (`code-review`, `security-review`, ...) for routing.

    In a confirmed matrix a family reviews only through its candidates in the resolver's review row at `level` (every
    level without one): it is the best state of those installs and models, and out without one. In the legacy reader,
    Antigravity is judged on the model its review would print for that kind at `level` (its line's rule, else `then`,
    else the matrix cell); every other case is the whole-family reading."""
    configured = configured or {}
    source = source or source_state(text, None)

    def state(family, install, model):
        reason = (None if ignore_recent_blocks else recent_block_drop(lines, install or family))
        if reason is None and install is not None:
            reason = offered_model_drop(install, model) or blocked_quota_drop(lines, install, model)
        if reason is None and QUOTA_UNREAD_PREFIX + (install or family) in lines:
            reason = QUOTA_UNREAD
        if reason == QUOTA_UNREAD and ignore_recent_blocks:
            return "unknown"  # A dispatch drop supplies no evidence of depletion.
        if reason:
            if recorded_drops is not None:
                recorded_drops.append((install or family, reason))
            return "out"
        return model_state(lines, family, model, current, labels=install_labels(install) if install else None,
                           configured=configured.get(family))

    if source.state == "matrix":
        found = {}
        for entry in review_candidates(text, source, ROLE_ROWS[kind].split(".", 1)[1], level):
            found.setdefault(entry.quota, []).append(state(entry.quota, entry.install, entry.model))
        return {family: min(found[family], key=quota_probe.STATES.index) if family in found else "out"
                for family in config.FAMILIES}
    lined = legacy_review_installs(text, kind, level)
    states = {}
    for family in config.FAMILIES:
        if family in lined:
            # With a matrix in force a family reviews only through its own matrix lines the resolver lists for the
            # level: none fits, it is out; else it is the best state of those installs (an unassigned default install
            # never makes the family available). Codex-installs review round 3.
            found = [state(family, install, model) for install, model in lined[family]]
            states[family] = min(found, key=quota_probe.STATES.index) if found else "out"
        else:
            states[family] = state(family, None, None)
    if source.state == "none" and isinstance(lines, (list, tuple)) and lines and lines[-1].startswith(RECORDED_QUOTA):
        defaults = Source("matrix", default_data(text))
        row = ROLE_ROWS[kind].split(".", 1)[1]
        candidates = {}
        for entry in review_candidates(text, defaults, row, level):
            candidates.setdefault(entry.quota, set()).add((entry.install, entry.model))
        for family, entries in candidates.items():
            reasons = [(install, recorded_quota_drop(lines, install, model)) for install, model in sorted(entries)]
            if recorded_drops is not None:
                recorded_drops.extend((install, reason) for install, reason in reasons if reason)
            if all(reason for _, reason in reasons):
                states[family] = "out"
    return states


def matrix_review_entries(ctx, row, level):
    """The first runnable seat of each quota family, in confirmed row order (B22).
    With `ctx.authors` the resolver applies the author rule of part E8 while it selects among each family's entries."""
    phases, drops = matrix_answer(ctx, row, level)
    seats = {}
    for entry in phases[0][1]:
        seats.setdefault(entry.quota, entry)
    return seats, drops


def effective_kind(text, lines, kind, authors, level=None, current=None, configured=None, source=None, *,
                   dispatcher=None, open_runs=dict):
    """The kind whose route a review of `kind` takes (routing-resolver.md decision 6): a ui or docs review goes to its
    role's owner when that family is present, none of `authors` and eligible for that kind, else it is
    routed as a code review. Routing and the merge check's fallback evidence both read this."""
    if kind not in ("ui", "docs"):
        return kind
    source = source or source_state(text, None)
    owner = role_family(text, source, kind, level)
    if owner is None or owner in authors or owner not in config.review_families(text, source):
        return "code"
    if review_states(text, lines, kind + "-review", level, current, configured, source).get(owner) == "out":
        return "code"
    if source.state == "matrix" and level is not None:
        ctx = Context(text, source.data, source.state, dispatcher, lines, open_runs, authors=dict.fromkeys(authors),
                      configured=configured)
        seats, _ = matrix_review_entries(ctx, "review." + kind, level)
        seat = seats.get(owner)
        if seat is None or seat.family in set(authors) | {"unknown"}:
            return "code"
    return kind


class ReviewCell:
    """A runnable independent review of the effective row at one approved level."""

    def __init__(self, row, requested, selected, entry, reason, drops):
        self.row, self.requested, self.selected = row, requested, selected
        self.entry, self.reason, self.drops = entry, reason, drops

    @property
    def borrowed(self):
        return self.selected != self.requested


def independent_review(ctx, source, row, level, *, retry=False, recorded_drops=None, same_level=False):
    """Resolve the actual row first, then each distance in turn unless testing a competing role pin."""
    authors = set(ctx.authors or ())
    if not row.startswith("review.") or row not in ROWS or not authors or authors - set(config.FAMILIES):
        raise ValueError("invalid review query")
    if not (source.state == "matrix" or source.legacy or (same_level and source.state == "none" and ctx.data)):
        return None
    kind = LEGACY_KIND[row]
    legacy = am.parse(ctx.text) if source.legacy else None
    if legacy and (not config.usable(legacy) or kind not in legacy.roles):
        return None
    present_families = config.present_families(ctx.text)
    posting = config.read_posting(ctx.text)
    # A rejected file may leave a usable legacy section. Preserve its in-level route only.
    radius = 0 if same_level or source.state in ("invalid", "unsupported") else max(level - 1, 5 - level)
    for distance in range(radius + 1):
        for at in all_levels(row):
            if abs(at - level) != distance:
                continue
            choices = []
            if source.legacy:
                _, entries, drops = legacy_pick(ctx.text, kind, at, authors=ctx.authors, lines=ctx.lines,
                                                dispatcher=ctx.coordinator, retry=retry, configured=ctx.configured,
                                                independent=same_level or bool(distance))
                holder = family_of(legacy.roles[kind])
            else:
                if retry:
                    return None  # A confirmed matrix retry requires its step cursor.
                # The resolver applies the author rule while it selects each family's seat (part E8).
                seats, drops = matrix_review_entries(ctx, row, at)
                entries = seats.values()
                listed = configured_entries(ctx, source, row, at)[0] if source.state == "matrix" else []
                holder = listed[0].quota if listed else None
            if recorded_drops is not None:
                recorded_drops.extend(drop for drop in drops
                                      if drop[1] == MODEL_NOT_OFFERED or drop[1].endswith(RECORDED_SUFFIX)
                                      or drop[1].startswith(RECENT_BLOCK_DROP)
                                      or (drop[1] == QUOTA_UNREAD and family_of(drop[0]) not in authors))
            for entry in entries:
                if entry.quota not in present_families or entry.quota in authors:
                    continue
                # The legacy in-level review has always used the install family. A borrowed cell, like a
                # confirmed matrix cell, needs a known independent model family as well.
                if (distance or not source.legacy) and entry.family in authors | {"unknown"}:
                    continue
                state = quota_of(ctx.lines, entry.install, entry.model, ctx.configured.get(entry.quota))
                if state == "out":
                    continue
                reason = "assigned" if entry.quota == holder else "capability"
                order = ()
                # Confirmed rows already encode role and fallback order. A docs/UI owner keeps its
                # effective row. Legacy roles and their in-level posting tie-break remain explicit.
                if source.legacy or kind in ("docs-review", "ui-review"):
                    order += (entry.quota != holder,)
                if source.legacy and not distance:
                    order += (posting.get(entry.quota) != "yes", config.FAMILIES.index(entry.quota))
                choices.append((order, ReviewCell(row, level, at, entry, reason, drops)))
            if choices:
                ordered = [cell for _, cell in sorted(choices, key=lambda choice: choice[0])]
                return prefer_metered(ordered, ctx.lines, lambda cell: (cell.entry.install, cell.entry.model),
                                      ctx.configured, ctx.data)[0]
    return None


def review_gaps(text, source, lines, configured=None, open_runs=dict):
    """Preview independent routes for each possible single author; the doctor has no diff or author-model evidence."""
    gaps = []
    for author in sorted(config.review_families(text, source)):
        ctx = Context(text, source.data, source.state, lines=lines, open_runs=open_runs, authors={author: None},
                      configured=configured)
        for level in range(1, 6):
            kinds = {}
            for kind in ("code", "security", "docs", "ui"):
                effective = effective_kind(text, lines, kind, {author}, level, configured=configured, source=source,
                                           open_runs=open_runs)
                kinds.setdefault(effective, []).append(kind)
            for effective, requested in kinds.items():
                cell = independent_review(ctx, source, "review." + effective, level)
                if cell is None or cell.borrowed:
                    route = "no independent cell" if cell is None else (
                        f"L{cell.selected} {cell.entry.install} {cell.entry.model} effort={cell.entry.effort}")
                    gaps.append(f"author={author} {'/'.join(requested)} L{level} -> {route}")
    return gaps


def review_alternatives_out(ctx, source, row, families, configured=None):
    """Quota drops for every alternative candidate. An empty row or a reach drop supplies no quota evidence."""
    if not families:
        return True
    models = {family: set() for family in families}
    for at in all_levels(row):
        if source.state == "matrix":
            entries, _ = configured_entries(ctx, source, row, at)
            for entry in entries:
                if entry.quota in models:
                    models[entry.quota].add((entry.install, entry.model))
        else:
            for install, line in am.parse(ctx.text).agents.items():
                family = family_of(install)
                if family in models and line["levels"][0] <= at <= line["levels"][1]:
                    models[family].update((install, run.model) for run in
                                          legacy_options(install, line, LEGACY_KIND[row], at))
    return all(entries and all(recorded_quota_drop(ctx.lines, install, model) or
                               quota_of(ctx.lines, install, model, (configured or {}).get(family)) == "out"
                               for install, model in entries) for family, entries in models.items())


def configured_models(ctx, source):
    """Every model id any row or default can print, retries included."""
    models = set()
    for row in ROWS:
        if row == "judge":
            continue
        for level in all_levels(row):
            for work_type in [None] + list(TYPES):
                for ui in (False, True):
                    entries, _ = configured_entries(ctx, source, row, level, work_type, ui)
                    models.update(e.model for e in entries)
                    if source.state == "matrix" and row != "committee":
                        for phase, cands, _ in configured_phases(ctx, row, level, work_type, ui):
                            for item in sequence(ctx, row, level, phase, cands):
                                for member in item[1].members:
                                    models.add(printed(member, item[2], item[3]))
                    elif source.state != "matrix":
                        plain = Context(ctx.text, None, source.state, ctx.coordinator)
                        retried, _, _ = legacy_entries(plain, row, level, work_type, retry=True, reach=False)
                        models.update(e.model for e in retried)
    return sorted(models)


def potential(ctx, source, row):
    """Every (install, pool, model) a review row could route at any level, docs and ui with their code route."""
    rows = [row] + (["review.code"] if row in ("review.docs", "review.ui") else [])
    found = []
    for name in rows:
        for level in all_levels(name):
            entries, _ = configured_entries(ctx, source, name, level)
            for entry in entries:
                pool = pool_of(ctx.data, entry.install) if source.state == "matrix" else None
                key = (entry.install, pool or "-", entry.model)
                if key not in found:
                    found.append(key)
    return found


def rank_of(ctx, source, row, level, install, model, effort):
    entries, drops = configured_entries(ctx, source, row, level)
    for position, entry in enumerate(entries, 1):
        if entry.install == install:
            if entry.model == model and (source.state != "matrix" or entry.effort == effort):
                return position, None
    for position, entry in enumerate(entries, 1):
        if entry.install == install:
            return 0, f"model not listed for {install}"
    for name, reason in drops:
        if name == install:
            return 0, f"{install}: {reason}"
    return 0, f"{install} not listed for {row}"


# The legacy role words and the row each one holds (part J1); `read_roles` keys them by the word with a space.
ROLE_ROWS = {"code-review": "review.code", "security-review": "review.security", "ui-review": "review.ui",
             "docs-review": "review.docs", "navigator": "advisor.goal", "advisor": "advisor", "plan": "plan"}


def closed_facts(ctx, source):
    """The closed facts `summary` gives the review-config and session-start readers (part G1; coordinator decision
    09/12/2026): `routes` (whether the source routes at all: a confirmed file or a usable legacy section), `agents`
    (the number of agent lines, or of the file's installs; None when nothing routes), `lined` (the families with such
    a line or install), `roles` (row -> the install family of its first candidate; in the legacy reader the role
    holder's family, only for a role a line holds) and `judge` (the legacy section's word, else `host`)."""
    facts = {"routes": False, "agents": None, "lined": set(), "roles": {}, "judge": "host"}
    if source.state == "matrix":
        installs = list(source.data["installs"])
        facts.update(routes=True, agents=len(installs), lined={family_of(i) for i in installs})
        for row in ROLE_ROWS.values():
            entries, _ = configured_entries(ctx, source, row, 1)
            if entries:
                facts["roles"][row] = entries[0].quota
        return facts
    matrix = am.parse(ctx.text)
    if source.legacy and config.usable(matrix):
        facts.update(routes=True, agents=len(matrix.agents), lined={family_of(a) for a in matrix.agents},
                     judge=matrix.judge)
        facts["roles"] = {ROLE_ROWS[role]: family_of(agent) for role, agent in matrix.roles.items()}
    return facts


def summary_lines(ctx, source):
    lines = [f"source={source.state}"]
    if source.note:
        lines.append(source.note)
    facts = closed_facts(ctx, source)
    lines.append(f"agents {facts['agents'] if facts['routes'] else 'none'}")
    lines.append("lined " + (",".join(f for f in config.FAMILIES if f in facts["lined"]) or "none"))
    lines += [f"role {row} {facts['roles'][row]}" for row in ROLE_ROWS.values() if row in facts["roles"]]
    lines.append(f"judge {facts['judge']}")
    families = set()
    firsts = []
    for row in ROWS:
        if row in ("judge",):
            continue
        for level in all_levels(row):
            entries, _ = configured_entries(ctx, source, row, level)
            families.update(e.family for e in entries if e.family != "unknown")
            families.update(e.quota for e in entries)
        if row.startswith("review.") or row.startswith("advisor"):
            per = []
            for level in all_levels(row):
                entries, _ = configured_entries(ctx, source, row, level)
                per.append(entries[0].family if entries else "none")
            firsts.append(f"first {row} {','.join(per)}")
    lines.append("families " + (",".join(f for f in FAMILY_ORDER if f in families) or "none"))
    lines += firsts
    if source.state == "matrix":
        thin = thin_rows(source.data, ctx.text)
        lines.append(f"thin {len(thin)}")
    return lines


def show_lines(ctx, source):
    lines = [f"source={source.state}", "| Row | Level | Candidates |", "| --- | --- | --- |"]
    for row in ROWS:
        if row == "judge":
            lines.append("| judge | all | host-managed |")
            continue
        for level in all_levels(row):
            entries, _ = configured_entries(ctx, source, row, level)
            text = " > ".join(f"{e.install} {e.model} {e.effort}" for e in entries) or "none"
            lines.append(f"| {row} | {level if ROWS[row] else 'all'} | {text} |")
    return lines


def defaults_lines():
    lines = [f"defaults version {D['version']}"]
    for row in ROWS:
        if row in ("judge", "committee", "image", "advisor.choose"):
            continue
        kind = LEGACY_KIND[row]
        for level in all_levels(row):
            cells = []
            for family in FAMILY_ORDER:
                cell = legacy_cell(family, kind, None, level)
                if cell:
                    cells.append(f"{family} {cell[0]} {cell[1] or 'planner'}")
            lines.append(f"{row} {level}: " + " | ".join(cells))
    lines.append(f"image all: codex {D['image']['codex'][0]} {D['image']['codex'][1]}")
    return lines


# Part G3: the generated block of `delegate` `references/models.md`, between these two fixed lines.
MODELS_BEGIN = "<!-- BEGIN render-models: generated by decision_matrix.py render-models; do not edit by hand -->"
MODELS_END = "<!-- END render-models -->"
ENCODING = {"flag": "`--effort <word>`", "config": "`-c model_reasoning_effort=<word>`",
            "suffix": "the model id's suffix `-<word>`", "none": "no effort setting"}


def render_models():
    """The generated part of `models.md` (part G3): lineups, tiers, efforts and the built-in default cells, from the
    catalog of `matrix_defaults.json`. The prose around it says to run `resolve` and use what it prints."""
    def code(items):
        return ", ".join(f"`{item}`" for item in items) or "none"
    headings = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Antigravity", "zcode": "ZCode"}
    out = [MODELS_BEGIN, "", "### Tiers", "",
           "| Tier | " + " | ".join(headings[f] for f in FAMILY_ORDER) + " |",
           "| --- | " + " | ".join("---" for _ in FAMILY_ORDER) + " |"]
    for tier in reversed(TIERS):
        cells = []
        for family in FAMILY_ORDER:
            info = FAM[family]
            own = [m for m, i in info["models"].items() if i.get("tier") == tier and not i.get("family")
                   and not i.get("orchestrator")]
            # The family's named model of the tier first, mechanical-only models last, else catalog order.
            own.sort(key=lambda m: (m != info.get(tier), bool(info["models"][m].get("mechanical_only"))))
            wild = "-*" if info["encoding"] == "suffix" else ""
            cells.append(", ".join(f"`{m}{wild}`" for m in own) or ("unverified" if not info["models"] else "none"))
        out.append(f"| {tier} | " + " | ".join(cells) + " |")
    out += ["", "| Model | Served by | Notes |", "| --- | --- | --- |"]
    for family in FAMILY_ORDER:
        for model, info in FAM[family]["models"].items():
            notes = [f"{info['family']} model family, {info['tier']} tier" if info.get("family") else None,
                     f"orchestrator, {info['tier']} tier, sets its own effort" if info.get("orchestrator") else None,
                     "mechanical work only" if info.get("mechanical_only") else None,
                     f"top effort `{info['top']}`" if info.get("top") and info["top"] != TOP.get(family) else None]
            notes = [note for note in notes if note]
            if notes:
                out.append(f"| `{model}` | {family} | {'; '.join(notes)} |")
    def ladder_words(family):
        # The rank code's reading: members of one rank are a tie (` = `), never an order.
        parts, previous = [], None
        for model in FAM[family]["ladder"]:
            rank = model_rank(family, model)
            parts.append("" if not parts else " = " if rank == previous and rank is not None else " < ")
            parts.append(f"`{model}`")
            previous = rank
        return "".join(parts)

    out += ["", "Ladders, low to high (the higher-model rule of `review-gate`): " +
            "; ".join(f"{family} {ladder_words(family)}" for family in FAMILY_ORDER
                      if FAM[family]["ladder"]) + ".", "",
            "Special model words: " + "; ".join(f"{family} {code(FAM[family]['special'])}"
                                                for family in FAMILY_ORDER if FAM[family]["special"]) + ".", ""]
    out += ["### Efforts", "", "| Family | Words (common scale) | Passed as | Never routed |",
            "| --- | --- | --- | --- |"]
    for family in FAMILY_ORDER:
        words = ", ".join(f"`{word}`" + (f" ({scale})" if scale and scale != word else "")
                          for word, scale in FAM[family]["words"].items() if scale)
        out.append(f"| {family} | {words or 'none'} | {ENCODING[FAM[family]['encoding']]} | "
                   f"{code(FAM[family]['never'])} |")
    out += ["", f"Common scale: {code(SCALE)}. First-dispatch ceiling of default cells, by level: " +
            ", ".join(f"{level} `{effort}`" for level, effort in sorted(D["ceiling"].items())) + ".", "",
            "Level floors on Claude installs: " +
            ", ".join(f"`{model}` from level {LEVEL_FLOOR[name]}" for name in LEVEL_FLOOR
                      for model in FAM["claude"]["ladder"] if f"-{name}-" in model) + ".", "",
            f"Unavailable (never routed): ids matching `{D['unavailable']}`.", ""]
    out += ["### Built-in default cells", "",
            "Model and effort per family where no matrix states a row, before the ceiling and the product rules "
            "that `resolve` applies.", "", "| Row | Level | " + " | ".join(FAMILY_ORDER[:3]) + " |",
            "| --- | --- | " + " | ".join("---" for _ in FAMILY_ORDER[:3]) + " |"]
    for row in ROWS:
        if row in ("judge", "committee", "image", "advisor.choose"):
            continue
        for level in all_levels(row):
            cells = []
            for family in FAMILY_ORDER[:3]:
                cell = legacy_cell(family, LEGACY_KIND[row], None, level)
                cells.append(f"`{cell[0]}` {cell[1] or 'planner'}" if cell else "none")
            out.append(f"| {row} | {level} | " + " | ".join(cells) + " |")
    image = D["image"]["codex"]
    out += ["", f"`image`: codex `{image[0]}` {image[1]}. Visual work types ({', '.join(VISUAL['types'])}) on "
            f"{VISUAL['family']} at level {', '.join(map(str, VISUAL['levels']))}: `{VISUAL['model']}` "
            f"{VISUAL['effort']}. Transcription on {TRANSCRIPTION['family']}: " +
            "; ".join(f"levels {low}-{high} `{model}` {effort}" for low, high, model, effort in TRANSCRIPTION["cells"])
            + ".", "", MODELS_END]
    return out


# ---------------------------------------------------------------------------------------------------------------
# Conversion of the legacy section (part J2), compiled without live quota. Used by the parity proof; the writer
# (`matrix_setup.py convert`) lands later.
# ---------------------------------------------------------------------------------------------------------------

def candidate_of(run, pin_default):
    family = run.family
    model = base_model(family, run.model)
    item = {"install": run.agent, "model": model, "effort": run.effort}
    if run.fell_back:
        item["when"] = "then"
    if pin_default:
        item["pin"] = "default"
    return item


def convert_legacy(text, today=None, *, filed_installs=None):
    """(data, problems): the file conversion would write, or None with `not converted: <class>` problems."""
    matrix = am.parse(text)
    if not config.usable(matrix):
        return None, ["not converted: unusable"]
    today = today or date.today()
    problems = []
    names = list(matrix.agents)
    filed_installs = filed_installs or {}
    installs = {}
    for name, entry in matrix.agents.items():
        installs[name] = {"levels": list(entry["levels"])}
        if entry["works"]:
            installs[name]["works_on"] = list(entry["works"])
        filed = filed_installs.get(name, {})
        installs[name].update({key: filed[key] for key in ("gateway", "local") if key in filed})
    # Part E2: a pool only where today's picker spreads installs, which it does nowhere since the owner decision of
    # 08/12/2026 (first eligible install per family), so conversion writes no pool (coordinator decision 09/12/2026
    # under B11; the owner may override).
    pools = {}
    roles = {kind: agent for kind, agent in matrix.roles.items() if kind == "plan" or kind.endswith("-review")}
    twins = {holder: [name for name in names if name != holder and family_of(name) == family_of(holder)
                      and line_of(matrix.agents[name]) == line_of(matrix.agents[holder])]
             for holder in set(roles.values())}
    for entry in matrix.agents.values():
        for model in [entry["model"]] + [m for r in entry.get("models", []) for m in (r["model"], r["then"])]:
            if model and SUFFIX.search(model) and not model.startswith("gemini-"):
                problems.append("not converted: suffix pin")

    member_pool = {member: name for name, members in pools.items() for member in members}

    def within(entry, level):
        return entry["levels"][0] <= level <= entry["levels"][1]

    def compiled(kind, level, work_type, holder):
        items, seen_pools = [], set()
        followers = twins.get(holder, ()) if kind in roles else ()
        preferred = [holder, *followers] if holder else []
        order = preferred + [n for n in names if n not in preferred]
        for name in order:
            entry = matrix.agents[name]
            if name != holder:
                if work_type is not None and work_type not in entry["works"]:
                    continue
                # Direct ordinary advice reads the primary pin even outside the line's pick levels.
                if not within(entry, level) and not (kind == "advisor" and
                                                      am.choose_model(entry, kind, work_type, level)[0]):
                    continue
            pool = member_pool.get(name)
            if pool in seen_pools:
                continue
            options = legacy_options(name, entry, kind, level, work_type)
            if kind == "advisor" and not within(entry, level):
                options = options[:1]  # Only direct attempts can reach this line, and they take its primary.
            for run in options:
                item = candidate_of(run, not run.pinned or (kind.endswith("-review") and name in followers))
                # Legacy rows can generate native models that a filed gateway does not serve.
                if "gateway" in installs[name] and item["model"] not in installs[name]["gateway"]:
                    continue
                if pool:
                    seen_pools.add(pool)
                    del item["install"]
                    item = dict({"pool": pool}, **item)
                items.append(item)
        return items

    def check_review_twin_order(row, holder, items):
        allowed = host_allowed(text)
        # Only the holder and its twins: the holder's place among the other installs is an expected change (part J2).
        group = [holder, *twins[holder]]
        order = list(dict.fromkeys(item["install"] for item in items if item.get("install") in group
                                   and serves(None, item["install"], item["model"], item["effort"], allowed)))
        original = [name for name in names if name in order]
        # An unpinned review keeps assignment order among eligible twins.
        if items[0].get("pin") == "default" and order != original:
            problems.append(f"not converted: role twin order ({', '.join(group)}) for {row}. "
                            "Put the holder first and its twins directly after it in the assignment matrix.")

    def pinned(kind, level, work_type=None):
        for name, entry in matrix.agents.items():
            if kind != "advisor" and not within(entry, level):
                continue
            if work_type is not None and work_type not in entry["works"]:
                continue
            first, _, matched = am.choose_model(entry, kind, work_type, level)
            if first:
                return True
        return False

    rows = {}
    for row, axis in ROWS.items():
        # `advisor.goal` selects as `advisor` (part C.3 of docs/specs/advisor-goal-and-verify.md), so conversion
        # states no cell of its own for it: only a user's own `advisor.goal` cell differs from the advisor row.
        if axis is None or row in ("advisor.choose", "advisor.goal"):
            continue
        kind = LEGACY_KIND[row]
        holder = roles.get(kind) if kind == "plan" or kind.endswith("-review") else None
        if row == "advisor":
            holder = matrix.roles.get("advisor")
        cells = {}
        for level in range(axis[0], axis[1] + 1):
            implement = row.startswith("implement.")
            typed = implement and any(pinned(kind, level, t) for t in TYPES)
            # Review holders review at every level (J2 class 1). Every other holder keeps its line's levels: no other
            # J2 class lets a holder reach levels its line does not cover.
            here = holder if holder and (row.startswith("review.") or row == "advisor"
                                         or within(matrix.agents[holder], level)) else None
            if here or pinned(kind, level) or typed:
                if implement:
                    cell = {"types": {"*": compiled(kind, level, None, None)}}
                    for work_type in TYPES:
                        items = compiled(kind, level, work_type, None)
                        if items:
                            cell["types"][work_type] = items
                    if not cell["types"]["*"]:
                        del cell["types"]["*"]
                else:
                    cell = compiled(kind, level, None, here)
                    if cell and row.startswith("review.") and twins.get(here) and within(matrix.agents[here], level):
                        check_review_twin_order(row, here, cell)
                if not cell or isinstance(cell, dict) and not cell["types"]:
                    cell = {"default": True}
            else:
                cell = {"default": True}
            if implement and level == 5:
                cell = {"plan": True, "run": cell}
            cells[level] = cell
        if row != "advisor" and all(cell == {"default": True} for cell in cells.values()):
            continue
        merged, start = {}, None
        levels = sorted(cells)
        for level in levels:
            if start is None:
                start = level
            last = level == levels[-1] or cells[level + 1] != cells[level]
            if last:
                merged[str(start) if start == level else f"{start}-{level}"] = cells[level]
                start = None
        rows[row] = merged
        if row == "advisor":
            merged["holder"] = holder
    # Part J2, owner decision 08/12/2026 (answer 34): the resolver answers `mechanical` level 5 from the level-4 cell
    # filtered by the installs' real levels; a section whose level-5 answer that does not reproduce is not converted.
    # With no pin at level 4 the level-4 cell is the default one, which the resolver reads at the real level 5; only a
    # pin that appears at level 5 then changes the answer. With a level-4 list, the baseline's level-5 list (every
    # install covering level 5, pinned or not) must equal that list filtered by level-5 eligibility.
    if pinned("mechanical", 4):
        four = [item for item in compiled("mechanical", 4, None, None)
                if any(within(matrix.agents[m], 5) for m in (pools[item["pool"]] if "pool" in item
                                                             else [item["install"]]))]
        changed = four != compiled("mechanical", 5, None, None)
    else:
        changed = pinned("mechanical", 5)
    if changed:
        problems.append("not converted: mechanical level 5")
    holder = matrix.roles.get("advisor")
    choose = {"holder": holder}
    for level in range(1, 6):
        items = []
        order = ([holder] if holder else []) + [family for family in FAMILY_ORDER
                                                if family in names and family != holder]
        for name in order:
            family = family_of(name)
            model, effort = choose_tuple(family, level)
            pin = True
            if name == holder:
                listed = am.choose_model(matrix.agents[name], "advisor", None, level)[0]
                if listed:
                    model, pin = base_model(family, listed), False
                    if family == "antigravity" and model in ("app", "default"):
                        effort = "app" if model == "app" else "none"
            item = {"install": name, "model": model, "effort": effort}
            if "gateway" in installs[name] and model not in installs[name]["gateway"]:
                continue
            if pin:
                item["pin"] = "default"
            items.append(item)
        choose[str(level)] = items or {"default": True}
    rows["advisor.choose"] = choose
    data = {"schema": SCHEMA, "consent": matrix.date, "source": {"legacy_digest": legacy_digest(text),
                                                                   "converted": today.isoformat()},
            "installs": installs, "pools": pools, "rows": rows}
    try:
        raw = json.dumps(data).encode()
        check(raw, text, today)
    except Refused as refused:
        problems.append(f"not converted: {refused.args[0]}")
    if problems:
        return None, sorted(set(problems))
    return data, []


# ---------------------------------------------------------------------------------------------------------------
# Project override (part E2a).
# ---------------------------------------------------------------------------------------------------------------

def check_override(data, override, text):
    """Raise Refused(<override class>) unless the override only reorders or removes the user's own tuples."""
    if not isinstance(override, dict) or set(override) != {"rows"} or not isinstance(override["rows"], dict):
        raise Refused("bad override")
    ctx = Context(text, data, "matrix")
    for row, cells in override["rows"].items():
        if not (row.startswith("implement.") or row == "plan") or row not in ROWS:
            raise Refused("forbidden row")
        if not isinstance(cells, dict):
            raise Refused("bad override")
        for key, items in cells.items():
            span = parse_range(key, ROWS[row])
            if span is None or not isinstance(items, list) or not items:
                raise Refused("bad override")
            for level in range(span[0], span[1] + 1):
                _, cell = row_cell(data, row, level)
                own = cell["run"] if isinstance(cell, dict) and "plan" in cell else cell
                if not isinstance(own, list):
                    raise Refused("added candidate")
                mine = [json.dumps(item, sort_keys=True) for item in own]
                theirs = [json.dumps(item, sort_keys=True) for item in items]
                if len(set(theirs)) != len(theirs) or any(item not in mine for item in theirs):
                    raise Refused("added candidate")
    del ctx


def read_override(repo, data, text):
    """(override or None, note or None) from the repository's approved project settings."""
    if repo is None:
        return None, None
    try:
        import project_store
        state, values = project_store.settings_state(Path(repo))
    except (ImportError, OSError, ValueError):
        return None, None
    if state != "approved" or "decision-matrix" not in values:
        return None, None
    override = values["decision-matrix"]
    try:
        check_override(data, override, text)
    except Refused as refused:
        return None, f"project override invalid: {refused.args[0]}"
    return override, None


# ---------------------------------------------------------------------------------------------------------------
# Command line.
# ---------------------------------------------------------------------------------------------------------------

def host_text():
    return config.host_text()


def snapshot_floors(text):
    """The weekly floors recorded in the canonical host config's `## Quota probe`, read whatever the process
    environment says: an off switch for the probe stops readings, while cached readings still use the configured floors."""
    return config.settings.weekly_floors(config.settings.snapshot_for(text), environment=False)


def quota_lines(text=""):
    """Read cached evidence for a stable binding, using the canonical weekly floors. Only a `RoutingText` carries
    its snapshot here; plain text (or none) reads this machine's own canonical settings, as the CLI caller wants."""
    snap = config.settings.snapshot_for(text) if isinstance(text, config.settings.RoutingText) else None
    lines, _ = quota_probe.routing_evidence(environment=False, snap=snap, include_expired=True)
    lines = with_recorded_quota(lines)
    return [] if lines == ["Quota: unverified (no reading)."] else lines


def load_source(text, today=None):
    raw, refused = read_file()
    return source_state(text, raw, today, refused=refused)


def parse_authors(value):
    authors = {}
    if not value:
        return None
    for item in value.split(","):
        family, sep, model = item.partition("=")
        if not sep or family not in config.FAMILIES or not model or family in authors:
            raise argparse.ArgumentTypeError("authors")
        authors[family] = None if model == "unknown" else model
    return authors


def parse_out(value):
    match = re.fullmatch(r"(dispatch|reading):([a-z0-9]+):([A-Za-z0-9][A-Za-z0-9._:/-]{0,95})", value)
    if not match:
        raise argparse.ArgumentTypeError("out")
    return match[1], match[2], match[3]


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("resolve", allow_abbrev=False)
    p.add_argument("--row", required=True, choices=list(ROWS))
    p.add_argument("--level", type=int, choices=range(1, 6))
    p.add_argument("--ui", action="store_true")
    p.add_argument("--type", choices=TYPES)
    p.add_argument("--repo")
    p.add_argument("--authors", type=parse_authors)
    p.add_argument("--coordinator", choices=config.FAMILIES)
    p.add_argument("--lease-hosts")
    p.add_argument("--named")
    p.add_argument("--third", action="store_true")
    p.add_argument("--retry-from", nargs=5, metavar=("ORIGIN", "STEP", "INSTALL", "MODEL", "EFFORT"))
    p.add_argument("--out", action="append", type=parse_out, default=[])
    c = sub.add_parser("configured", allow_abbrev=False)
    group = c.add_mutually_exclusive_group(required=True)
    group.add_argument("--row", choices=list(ROWS))
    group.add_argument("--models", action="store_true")
    c.add_argument("--level", type=int, choices=range(1, 6))
    p = sub.add_parser("potential", allow_abbrev=False)
    p.add_argument("--row", required=True, choices=[row for row in ROWS if row.startswith("review.")])
    p = sub.add_parser("rank", allow_abbrev=False)
    p.add_argument("--row", required=True, choices=list(ROWS))
    p.add_argument("--level", required=True, type=int, choices=range(1, 6))
    p.add_argument("--install", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--effort", required=True)
    sub.add_parser("summary", allow_abbrev=False)
    sub.add_parser("check", allow_abbrev=False)
    p = sub.add_parser("show", allow_abbrev=False)
    p.add_argument("--repo")
    sub.add_parser("defaults", allow_abbrev=False)
    sub.add_parser("render-models", allow_abbrev=False)
    return parser


def recorded_installs(text, source):
    """The installs `host.md` records: the matrix file's columns, the legacy section's lines and the present families'
    own programs."""
    found = set(present(text))
    matrix = am.parse(text)
    if config.usable(matrix):
        found.update(matrix.agents)
    if source.state == "matrix":
        found.update(source.data["installs"])
    return found


def main(argv=None, today=None):
    args = build_parser().parse_args(argv)
    if args.cmd == "defaults":
        print("\n".join(defaults_lines()))
        return 0
    if args.cmd == "render-models":
        print("\n".join(render_models()))
        return 0
    text = host_text()
    source = load_source(text, today)
    if args.cmd == "check":
        if source.state in ("none", "legacy"):
            print(f"check source={source.state}: no matrix file")
            return 0
        if source.state in ("invalid", "unsupported"):
            print(source.note.split(";")[0])
            return 1
        print(f"check ok source={source.state}")
        for item in source.thin:
            print(f"thin row {item}")
        if source.note:
            print(source.note)
        return 0
    ctx = Context(text, source.data, source.state)
    if args.cmd == "summary":
        print("\n".join(summary_lines(ctx, source)))
        return 0
    if args.cmd == "show":
        if args.repo and source.state == "matrix":
            ctx.override, note = read_override(args.repo, source.data, text)
            if note:
                print(note)
        print("\n".join(show_lines(ctx, source)))
        return 0
    if args.cmd == "configured":
        if args.models:
            print("configured models")
            print("\n".join(configured_models(ctx, source)))
            return 0
        entries, drops = configured_entries(ctx, source, args.row, args.level or 1)
        print(f"configured source={source.state}")
        print("\n".join(format_entry(e) for e in entries))
        print("\n".join(f"drop {i}: {r}" for i, r in drops))
        return 0
    if args.cmd == "potential":
        print(f"configured source={source.state}")
        for install, pool, model in potential(ctx, source, args.row):
            print(f"{install} pool={pool} model={model} quota={family_of(install)}")
        return 0
    if args.cmd == "rank":
        position, reason = rank_of(ctx, source, args.row, args.level, args.install, args.model, args.effort)
        print(f"rank source={source.state} {position}" + (f" {reason}" if reason else ""))
        return 0
    if any(source_kind == "reading" for source_kind, _, _ in args.out) and not args.row.startswith("review."):
        print("--out reading applies to review rows only")
        return 2
    if ROWS[args.row] is not None and args.level is None and args.row != "judge":
        print("--level is required for this row")
        return 2
    if args.named and args.named not in recorded_installs(text, source):
        print("--named names an install this machine has not recorded")
        return 2
    hosts = None if args.lease_hosts is None else {h for h in args.lease_hosts.split(",") if h}
    ctx = Context(text, source.data, source.state, args.coordinator, quota_lines(text), ledger_counts, hosts,
                  args.authors, args.named, args.third, args.out)
    if args.repo and source.state == "matrix":
        ctx.override, note = read_override(args.repo, source.data, text)
        if note:
            source.note = (source.note + "; " if source.note else "") + note
    level = args.level if args.level is not None else 1
    for line in resolve_lines(ctx, source, args.row, level, args.type, args.ui, args.retry_from):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
