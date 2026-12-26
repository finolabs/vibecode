"""Synthetic hosts, quota readings and loaders shared by the decision matrix tests (no real install names)."""
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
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


# Part J3's pinned baseline: byte copies of the scripts at the `main` commit spec pull request 2 starts from (re-pinned
# 09/12/2026 from the commit pull request 1 started from, so the legacy reader keeps today's routing, decision B11;
# coordinator decision under B11, the owner may override), checked by their git blob ids (no git needed at test time),
# and run only in an interpreter of their own.
BASELINE_COMMIT = "ca32290ff1dbb143b74643c9e0b94a31f2afdd97"
BASELINE_DIR = ROOT / "tests/fixtures/parity-baseline"
# Quota-related blobs are re-pinned for the 18/12/2026 threshold decision.
BASELINE_BLOBS = {
    "assignments": "866b675bf998d0d74b2f4736092927d13c1c7f19",
    "data_root": "9330e004a76ee97cdbc7fd1edaf387e75c0dd366",
    "git_metadata": "62388de963d8a10d322c2bd476214fd2c2dc3f4a",
    "quota_probe": "79991a7b7b4884ebdeedbda7ba56e65d29fe48c6",
    "review_config": "75d63eefed34b97151f3d453b221c61b17c1be15",
    "review_limits": "1982b7a4f242939c9568f40825a8668229d14f5c",
    "review_pr": "d58a5b48c42bbc695781538f30389b6cea5cbfbf",
    "review_route": "ed33d3f3e2101a9f180fd9e0d46b06e47e1e5279",
    "route_pick": "94309f75615f20aab0bd35d48fe028af1a7b965d",
    "run_choice": "e68249698bfe8f3ca513e7b75aa4e69d8f79cd8e",
}
# Owner decision 09/12/2026 (decision-matrix spec decisions 37 to 40, parts J2 and J3): the owner's yes to break
# parity for the review rows, the Astra and Fable efforts and the desktop review transport only. These are the only
# edits made to the pinned copies, each a (pinned text, re-pinned text) pair; `PinnedBaseline` reverses them and checks
# the pinned blob, so every other row keeps exact parity.
# Owner decision 19/12/2026 (decision-matrix spec decision 44): Gemini Helium replaces Hydrogen in the family's
# strong default and in every product default cell that named it, at the same effort; Hydrogen stays served.
REPINNED = {
    "run_choice": (
        # Decision 46 (26/12/2026): reverse these cell changes before the earlier decisions.
        ('        "codex": _row((TERRA, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high"), (ASTRA, "medium")),\n',
         '        "codex": _row((TERRA, "low"), (TERRA, "medium"), (SOL, "medium"), (SOL, "high"), (ASTRA, "medium")),\n'),
        ('        "antigravity": _row((HELIUM, "low"), (HELIUM, "medium"), (HELIUM, "medium"),\n',
         '        "antigravity": _row((HELIUM, "medium"), (HELIUM, "medium"), (HELIUM, "medium"),\n'),
        ('    "security-review": {\n'
         '        "claude": _row((S, "medium"), (S, "medium"), (S, "medium"), (F, "medium"), (F, "medium")),\n'
         '        "codex": _row((SOL, "medium"), (SOL, "medium"), (SOL, "medium"), (SOL, "high"), (ASTRA, "medium")),\n',
         '    "security-review": {\n'
         '        "claude": _row((S, "medium"), (S, "medium"), (S, "medium"), (F, "medium"), (F, "medium")),\n'
         '        "codex": _row((SOL, "medium"), (SOL, "medium"), (SOL, "medium"), (SOL, "high"), (SOL, "high")),\n'),
        ('        "antigravity": _row((HELIUM, "low"), (HELIUM, "low"), (HELIUM, "medium"), (HELIUM, "high"),\n',
         '        "antigravity": _row((HELIUM, "medium"), (HELIUM, "medium"), (HELIUM, "medium"), (HELIUM, "high"),\n'),
        ('        "codex": _row((LUNA, "low"), (LUNA, "low"), (TERRA, "low"), (TERRA, "low"), (TERRA, "low")),\n',
         '        "codex": _row((LUNA, "medium"), (LUNA, "medium"), (TERRA, "low"), (TERRA, "low"), (TERRA, "low")),\n'),
        ('        "antigravity": _row((HELIUM, "low"), (HELIUM, "low"), (HELIUM, "medium"), (HELIUM, "medium"),\n',
         '        "antigravity": _row((HELIUM, "medium"), (HELIUM, "medium"), (HELIUM, "medium"), (HELIUM, "medium"),\n'),
        # Decision 45 (23/12/2026): S and O name the 5.6 defaults in the Claude rows and visual path.
        ('CLAUDE = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"'
         ', "opus": "claude-opus-5-5"}\n',
         'CLAUDE = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-6"'
         ', "opus": "claude-opus-5-6"}\n'),
        # Owner decision 12/12/2026 (decision 43): GPT-6.3 Astra replaces 6.2 in every default Astra cell.
        ('TERRA, SOL, ASTRA, LUNA = "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6-luna"\n',
         'TERRA, SOL, ASTRA, LUNA = "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra", "gpt-6-luna"\n'),
        ('H, S, O = CLAUDE["haiku"], CLAUDE["sonnet"], CLAUDE["opus"]\n',
         'H, S, O, F = CLAUDE["haiku"], CLAUDE["sonnet"], CLAUDE["opus"], "claude-fable-5-'
         '2"\n'),
        ('        "codex": _row((TERRA, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high'
         '"), (ASTRA, "high")),\n',
         '        "codex": _row((TERRA, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high'
         '"), (ASTRA, "medium")),\n'),
        ('        "claude": _row((S, "low"), (S, "low"), (S, "medium"), (O, "medium"), (O,'
         ' "high")),\n'
         '        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SO'
         'L, "high"), (ASTRA, "high")),\n',
         '        "claude": _row((S, "low"), (S, "low"), (S, "medium"), (F, "medium"), (F,'
         ' "medium")),\n'
         '        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SO'
         'L, "high"), (ASTRA, "medium")),\n'),
        ('        "claude": _row((S, "medium"), (S, "medium"), (S, "medium"), (O, "medium"'
         '), (O, "high")),\n'
         '        "codex": _row((SOL, "medium"), (SOL, "medium"), (SOL, "medium"), (SOL, "'
         'high"), (ASTRA, "high")),\n',
         '        "claude": _row((S, "medium"), (S, "medium"), (S, "medium"), (F, "medium"'
         '), (F, "medium")),\n'
         '        "codex": _row((SOL, "medium"), (SOL, "medium"), (SOL, "medium"), (SOL, "'
         'high"), (ASTRA, "medium")),\n'),
        ('        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (TERRA, "medium"), ('
         'SOL, "high"), (SOL, "high")),\n'
         '        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "'
         'medium"), (CARBON, "high"),\n'
         '                            (CARBON, "high")),\n',
         '        "codex": _row((SOL, "medium"), (SOL, "medium"), (SOL, "medium"), (SOL, "'
         'high"), (ASTRA, "medium")),\n'
         '        "antigravity": _row((NEON, "medium"), (NEON, "medium"), (NEON, "medium")'
         ', (NEON, "high"),\n'
         '                            (NEON, "high")),\n'),
        ('        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SO'
         'L, "medium"), (ASTRA, "high")),\n',
         '        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SO'
         'L, "medium"), (ASTRA, "medium")),\n'),
        ('        "codex": _row((SOL, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high")'
         ', (ASTRA, "high")),\n',
         '        "codex": _row((SOL, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high")'
         ', (ASTRA, "medium")),\n'),
        ('    if model == "app":\n',
         '    if model == "app" and not kind.endswith("-review"):\n'),
        ('    excluded = easy or bool(model) and bool(EXCLUDED.search(model) or (model == '
         'LUNA and kind != "mechanical"))\n',
         '    excluded = easy or bool(model) and bool(EXCLUDED.search(model) or (model == '
         'LUNA and kind != "mechanical")\n'
         '                                            or model == "app")\n'),
        # Decision 44 (19/12/2026): every default cell that named Hydrogen names Helium at the same effort. The
        # identical review-shaped rows of code-review, advisor and plan carry their codex line for uniqueness.
        ('HYDROGEN, NEON, CARBON = "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"\n',
         'HELIUM, HYDROGEN, NEON, CARBON = "gemini-helium", "gemini-4-hydrogen", "gemini-4-neon", '
         '"gemini-4-carbon"\n'),
        ('        "antigravity": _row((HYDROGEN, "low"), (HYDROGEN, "medium"), (HYDROGEN, "medium"),\n'
         '                            (ORCHESTRATOR_NEON, None), (ORCHESTRATOR_CARBON, None)),\n',
         '        "antigravity": _row((HELIUM, "low"), (HELIUM, "medium"), (HELIUM, "medium"),\n'
         '                            (ORCHESTRATOR_NEON, None), (ORCHESTRATOR_CARBON, None)),\n'),
        ('        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SOL, "high"), '
         '(ASTRA, "high")),\n'
         '        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (NEON, "high"),\n'
         '                            (CARBON, "high")),\n',
         '        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SOL, "high"), '
         '(ASTRA, "high")),\n'
         '        "antigravity": _row((HELIUM, "medium"), (HELIUM, "medium"), (NEON, "medium"), (NEON, "high"),\n'
         '                            (CARBON, "high")),\n'),
        ('        "antigravity": _row((HYDROGEN, "low"), (HYDROGEN, "low"), (HYDROGEN, "medium"), '
         '(HYDROGEN, "high"),\n'
         '                            (NEON, "high")),\n',
         '        "antigravity": _row((HELIUM, "low"), (HELIUM, "low"), (HELIUM, "medium"), (HELIUM, "high"),\n'
         '                            (NEON, "high")),\n'),
        ('        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SOL, "medium"), '
         '(ASTRA, "high")),\n'
         '        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (NEON, "high"),\n'
         '                            (CARBON, "high")),\n',
         '        "codex": _row((TERRA, "medium"), (TERRA, "medium"), (SOL, "medium"), (SOL, "medium"), '
         '(ASTRA, "high")),\n'
         '        "antigravity": _row((HELIUM, "medium"), (HELIUM, "medium"), (NEON, "medium"), (NEON, "high"),\n'
         '                            (CARBON, "high")),\n'),
        ('        "codex": _row((SOL, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high"), (ASTRA, "high")),\n'
         '        "antigravity": _row((HYDROGEN, "medium"), (HYDROGEN, "medium"), (NEON, "medium"), (NEON, "high"),\n'
         '                            (CARBON, "high")),\n',
         '        "codex": _row((SOL, "low"), (SOL, "low"), (SOL, "medium"), (SOL, "high"), (ASTRA, "high")),\n'
         '        "antigravity": _row((HELIUM, "medium"), (HELIUM, "medium"), (NEON, "medium"), (NEON, "high"),\n'
         '                            (CARBON, "high")),\n'),
        ('        "antigravity": _row((HYDROGEN, "low"), (HYDROGEN, "low"), (HYDROGEN, "medium"), '
         '(HYDROGEN, "medium"),\n'
         '                            (HYDROGEN, "medium")),\n',
         '        "antigravity": _row((HELIUM, "low"), (HELIUM, "low"), (HELIUM, "medium"), (HELIUM, "medium"),\n'
         '                            (HELIUM, "medium")),\n'),
    ),
}


def run_baseline(cases):
    """The baseline's answers to JSON cases, from `tests/decision_matrix_baseline.py` in a fresh isolated interpreter
    with an empty environment and a neutral working folder."""
    payload = "".join(json.dumps(case) + "\n" for case in cases)
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run([sys.executable, "-I", str(ROOT / "tests/decision_matrix_baseline.py"), str(BASELINE_DIR)],
                              input=payload, capture_output=True, text=True, env={}, cwd=folder, timeout=900,
                              check=False)
    if done.returncode != 0:
        raise AssertionError("baseline runner failed: " + done.stderr[-2000:])
    return [json.loads(line) for line in done.stdout.splitlines()]


def pick_case(text, kind, level, work_type, authors, quota, coordinator, retry, counts):
    return {"op": "pick", "text": text, "kind": kind, "level": level, "type": work_type, "authors": authors,
            "quota": list(quota), "coordinator": coordinator, "retry": retry, "counts": dict(counts or {})}


def advice_case(text, row, level, coordinator="claude", lease=None, named=None, quota=(), third=False, retry=False,
                counts=None):
    return {"op": "advice", "text": text, "row": row, "level": level, "coordinator": coordinator,
            "lease": None if lease is None else sorted(lease), "named": named, "quota": list(quota), "third": third,
            "retry": retry, "counts": dict(counts or {})}


def resolver_pick(text, row, level, work_type, authors, quota, coordinator, retry, counts):
    """The resolver's legacy reader on the same case, in the baseline's shape."""
    source = dm.source_state(text, None)
    ctx = dm.Context(text, None, source.state, coordinator, quota, lambda: dict(counts or {}), authors=authors)
    state, entries, drops = dm.legacy_pick(text, dm.LEGACY_KIND[row], level, work_type, authors, ctx.lines,
                                           coordinator, retry)
    survivors = [[e.install, e.model, e.effort, e.why, bool(e.reason), e.fell_back] for e in entries]
    return {"state": state, "survivors": survivors, "drops": [list(d) for d in drops],
            "lines": dm.pick_lines(ctx, row, level, work_type, retry)}


def parse_answer(lines, seats=False):
    """(entries [install, model, effort, reason(, seat)], drops, outcome lines) of a printed `resolve` answer."""
    entries, drops, outcome = [], [], []
    for line in lines[1:]:
        if line.startswith("drop "):
            install, _, reason = line[5:].partition(": ")
            drops.append([install, reason])
        elif " effort=" in line:
            words = line.split()
            fields = dict(w.split("=", 1) for w in words[2:] if "=" in w)
            entry = [words[0], words[1], fields["effort"], "reason-required" in words]
            if seats:
                entry.append(fields.get("seat"))
            entries.append(entry)
        else:
            outcome.append(line)
    return entries, drops, outcome


def resolver_advice(text, row, level, coordinator="claude", lease=None, named=None, quota=(), third=False, data=None,
                    today=None):
    """(entries, drops, all lines) of `resolve` on an advice row in the state the inputs give."""
    source = dm.source_state(text, None if data is None else json.dumps(data).encode(), today)
    ctx = dm.Context(text, source.data, source.state, coordinator, list(quota), lease_hosts=lease, named=named,
                     third=third)
    lines = dm.resolve_lines(ctx, source, row, level)
    entries, drops, _ = parse_answer(lines, seats=row == "committee")
    return entries, drops, lines


def generated(count, seed):
    rng = random.Random(seed)
    for _ in range(count):
        yield random_host(rng)
