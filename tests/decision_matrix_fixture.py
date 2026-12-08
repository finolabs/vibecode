"""Synthetic hosts, quota readings and loaders shared by the decision matrix tests (no real install names)."""
import importlib.util
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DELEGATE = ROOT / "skills/delegate/scripts"
sys.path.insert(0, str(DELEGATE))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dm = load(DELEGATE / "decision_matrix.py", "decision_matrix_under_test")
import assignments as am  # noqa: E402
import route_pick as rp  # noqa: E402
import run_choice as rc  # noqa: E402
import review_route as rr  # noqa: E402

ALLOWED = {"Claude Code": "claude-*", "Codex": "gpt-*, codex-auto-review", "Antigravity": "gemini-*, claude-*, app, default",
           "ZCode": "unverified"}
NAMES = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Antigravity", "zcode": "ZCode"}


def machine(coordinator="Claude Code", present=("claude", "codex", "antigravity"), allowed=None):
    rows = []
    for family, display in NAMES.items():
        rows.append(f"| {display} | {'yes' if family in present else 'no'} | 1 | {(allowed or ALLOWED)[display]} | 2026-11-09 |")
    return ("## Agents on this machine\n\nCoordinator: " + coordinator + "\n\n"
            "| Agent | Present | Version | Allowed models (confirmed by user) | Checked |\n| --- | --- | --- | --- | --- |\n"
            + "\n".join(rows) + "\n\n")


def reach(blocked=()):
    cells = {family: ("no: blocked" if family in blocked else "yes") for family in ("codex", "antigravity", "zcode")}
    return ("## Coordinators and reach\n\n| Coordinator | Claude Code | Codex | Antigravity | ZCode |\n"
            "| --- | --- | --- | --- | --- |\n"
            f"| Claude Code | — | {cells['codex']} | {cells['antigravity']} | {cells['zcode']} |\n"
            "| Codex | yes | — | yes | yes |\n| Antigravity | yes | yes | — | yes |\n\n")


def section(lines, consent="yes (2026-11-09)"):
    return "## Assignment matrix\n\n- Consent: " + consent + "\n- Judge: host\n" + "".join(f"- {line}\n" for line in lines) + "\n"


def host(lines, coordinator="Claude Code", present=("claude", "codex", "antigravity"), blocked=(), allowed=None):
    return machine(coordinator, present, allowed) + reach(blocked) + section(lines)


def stamp(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def reading(family, label, five=None, week=None, floor=None, pool=None):
    """One cached status line: `five` and `week` are remaining percents (None leaves the window out)."""
    now = datetime.now(timezone.utc)
    agent = "agy" if family == "antigravity" else family
    soon, later = stamp(now + timedelta(hours=2)), stamp(now + timedelta(days=3))
    parts = []
    if family == "claude":
        if five is not None:
            parts.append(f"5h 5h: {five}% remaining, resets {soon}")
        if week is not None:
            parts.append(f"week-all weekly: {week}% remaining, resets {later}")
    elif family == "codex":
        if five is not None:
            parts.append(f"5h 5h: {five}% remaining, resets {soon}")
        if week is not None:
            parts.append(f"weekly weekly: {week}% remaining, resets {later}")
    else:
        for name in ([pool] if pool else ["gemini", "claude-gpt"]):
            if five is not None:
                parts.append(f"{name} 5h: {five}% remaining, resets {soon}")
            if week is not None:
                parts.append(f"{name} weekly: {week}% remaining, resets {later}")
    if not parts:
        parts.append(f"5h 5h: 80% remaining, resets {soon}")
    body = "; ".join(parts) + (f"; weekly floor {floor}%" if floor else "")
    return f"Quota {agent}/{label}: measured {stamp(now - timedelta(minutes=5))}; {body}"


def label_of(install):
    family = dm.family_of(install)
    if family == "codex":
        return "default" if install == "codex" else install[len("codex"):]
    if family == "claude":
        return "default" if install == "claude" else install[len("claude"):]
    return "default"


PINS = {
    "claude": [None, "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2", "claude-mythos-5-2"],
    "codex": [None, "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-6-sol"],
    "antigravity": [None, "gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen-high", "app", "default",
                    "gemini-4-argon-low", "claude-opus-5-5"],
    "zcode": [None],
}
INSTALLS = ["claude", "claudealt", "codex", "codexalt", "antigravity", "zcode"]
KIND_WORDS = ["implement", "code-review", "security-review", "docs-review", "ui-review", "advisor", "plan"]


def random_rule(rng, family):
    model = rng.choice([m for m in PINS[family] if m] or ["default"])
    then = rng.choice([m for m in PINS["antigravity"] if m and m != model]) if family == "antigravity" and rng.random() < .5 else None
    selectors = []
    if rng.random() < .6:
        selectors.append(rng.choice(KIND_WORDS))
    if rng.random() < .3:
        selectors.append(rng.choice(am.TYPES))
    if rng.random() < .4:
        low = rng.randint(1, 5)
        selectors.append(f"levels {low}-{rng.randint(low, 5)}")
    if not selectors:
        selectors.append("implement")
    return model + (f" then {then}" if then else "") + " for " + ", ".join(selectors)


def random_host(rng, twins=None):
    """(host text, installs, quota lines, coordinator family, authors) for one generated case."""
    count = rng.randint(1, 6)
    installs = rng.sample(INSTALLS, count)
    roles = {}
    for role in am.ROLES:
        if rng.random() < .3:
            roles.setdefault(rng.choice(installs), []).append(role)
    lines, fields = [], {}
    for install in installs:
        family = dm.family_of(install)
        low = rng.randint(1, 5)
        high = rng.randint(low, 5)
        parts = [f"levels {low}-{high}"]
        if rng.random() < .4:
            parts.append("works on " + ", ".join(rng.sample(am.TYPES, rng.randint(1, 2))))
        if rng.random() < .3:
            pin = rng.choice([m for m in PINS[family] if m] or [None])
            if pin:
                parts.append("model " + pin)
        if rng.random() < .25:
            parts.append("models " + " | ".join(random_rule(rng, family) for _ in range(rng.randint(1, 2))))
        fields[install] = parts
    if (twins if twins is not None else rng.random() < .25) and "claude" in fields and "claudealt" in fields:
        fields["claudealt"] = list(fields["claude"])
    for install in installs:
        parts = list(fields[install])
        if roles.get(install):
            parts.append("roles " + ", ".join(roles[install]))
        lines.append(f"{install}: " + "; ".join(parts))
    coordinator = rng.choice(["Claude Code", "Codex", "Antigravity"])
    present = tuple(f for f in ("claude", "codex", "antigravity", "zcode") if rng.random() < .85)
    blocked = tuple(f for f in ("codex", "antigravity") if rng.random() < .1)
    text = host(lines, coordinator, present, blocked)
    quota = []
    for install in installs:
        family = dm.family_of(install)
        if family == "zcode" or rng.random() < .3:
            continue
        five = rng.choice([3, 40, 70, 95, None])
        week = rng.choice([5, 15, 60, None])
        floor = rng.choice([None, 20])
        pool = rng.choice([None, "gemini", "claude-gpt"]) if family == "antigravity" else None
        quota.append(reading(family, label_of(install), five, week, floor, pool))
    authors = None
    pick = rng.random()
    if pick < .3:
        family = rng.choice(["claude", "codex", "antigravity"])
        authors = {family: rng.choice([None, "claude-sonnet-5-5", "claude-opus-5-5", "gpt-6.2-sol", "gemini-4-neon"])}
    elif pick < .4:
        authors = {"claude": rng.choice([None, "claude-sonnet-5-5"]), "codex": rng.choice([None, "gpt-6.1-terra"])}
    counts = {install: rng.randint(0, 2) for install in installs if rng.random() < .5}
    family = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity"}[coordinator]
    return text, installs, quota, family, authors, counts


def baseline_pick(text, kind, level, work_type, authors, quota, coordinator, retry, counts):
    """The baseline answer: `route_pick.pick` at the pinned commit, with a second author family applied the same way."""
    first = next(iter(authors)) if authors else None
    result = rp.pick(text, work_type, level, author=first, quota_lines=list(quota), dispatcher=coordinator, kind=kind,
                     retry=retry, author_model=(authors or {}).get(first), open_runs=lambda: dict(counts))
    survivors, drops = [], list(result.drops)
    for agent, listed in result.survivors:
        model, effort, why, reason = result.emitted[agent]
        extra = [f for f in (authors or {}) if f != first and dm.family_of(agent) == f]
        if extra and not rp.reviews_own_family(agent, kind, model, authors[extra[0]]):
            drops.append((agent, "author family"))
            continue
        survivors.append((agent, model, effort, why, reason, agent in result.fallbacks))
    order = list(am.parse(text).agents)
    drops.sort(key=lambda drop: order.index(drop[0]))
    return result.state, survivors, drops


def legacy_answer(text, kind_row, level, work_type, authors, quota, coordinator, retry, counts):
    source = dm.source_state(text, None)
    ctx = dm.Context(text, None, source.state, coordinator, quota, lambda: dict(counts), authors=authors)
    entries, drops, note = dm.legacy_entries(ctx, kind_row, level, work_type, retry=retry)
    return note, [(e.install, e.model, e.effort, e.why, e.reason, e.fell_back) for e in entries], drops


def generated(count, seed):
    rng = random.Random(seed)
    for _ in range(count):
        yield random_host(rng)
