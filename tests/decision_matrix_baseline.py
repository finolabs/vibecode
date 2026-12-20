"""The pinned parity baseline of docs/specs/decision-matrix.md part J3, answered in an interpreter of its own.

Run as `python3 -I tests/decision_matrix_baseline.py <folder>`, where the folder holds the `*.py.baseline` byte copies
of the scripts at the commit spec pull request 2 starts from (re-pinned 09/12/2026; `tests/test_decision_matrix.py`
checks their git blob ids).
It loads only those copies, never the checkout's modules, so a later pull request that changes `route_pick.py` or
`run_choice.py` cannot move the baseline. It reads JSON cases on stdin, one per line, and writes one JSON answer per
line with the complete observable answer:

- `pick`: `route_pick.pick` and the lines `route_pick.lines` prints (with its line bound and `self` marker). Each
  author family (the resolver's `--authors`) is applied with its own author model by `route_pick.pick`'s own author
  rule; with at most one author family the composed answer is checked against `route_pick.pick` itself.
- `advice`: the procedure the `advisor` references describe at that commit, composed from `route_pick.pick`,
  `run_choice` and the matrix role read: `SKILL.md` "Picking the advisor" (`advisor`), `references/choose.md`
  "Picking the advisor" with part J2's choose tuple and eligibility rule (`advisor.choose`), and
  `references/committee.md` "Composition" (`committee`).

It runs no other program, opens no network connection and reads no file outside the folder it is given.
"""
import fnmatch
import json
import shutil
import sys
import tempfile
from pathlib import Path

NAMES = ("route_pick", "run_choice", "assignments", "review_config", "quota_probe", "review_route", "data_root",
         "git_metadata", "review_limits", "review_pr")
# `delegate` references/models.md at the baseline: "Tiers" (strong and frontier per family) and the order the
# families are listed in, which the contrast rule follows.
# Re-pinned 19/12/2026 (decision-matrix spec decision 44): Helium is the family's strong default, Hydrogen stays
# strong and served, so a pinned Hydrogen cell keeps its tier.
STRONG = {"claude": ("claude-sonnet-5-5",), "codex": ("gpt-6.2-sol", "gpt-6.1-sol"),
          "antigravity": ("gemini-helium", "gemini-4-hydrogen")}
FRONTIER = {"claude": ("claude-opus-5-5", "claude-fable-5-2", "claude-mythos-5-2"), "codex": ("gpt-6.3-astra", "gpt-6.2-astra"),
            "antigravity": ("gemini-4-neon", "gemini-4-carbon")}
FAST = {"claude": ("claude-haiku-5-5",), "codex": ("gpt-6.1-terra", "gpt-6-luna"), "antigravity": ()}
TIER = {model: tier for tier, table in (("strong", STRONG), ("frontier", FRONTIER), ("fast", FAST))
        for models in table.values() for model in models}
LISTED = ("claude", "codex", "antigravity", "zcode")
# Re-pinned 09/12/2026 for the owner decision of that date (decision-matrix spec decision 41): Astra and Fable run at
# `medium` wherever the defaults pick them, so the level-5 choose tuple and the committee's frontier seat take it.
# Re-pinned 12/12/2026 (decision 43): GPT-6.3 Astra comes first in the Codex frontier tier.
DEFAULT_EFFORT = {"gpt-6.3-astra": "medium", "gpt-6.2-astra": "medium", "claude-fable-5-2": "medium"}
DISPLAY = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


def load(folder):
    work = tempfile.mkdtemp(prefix="parity-baseline-")
    for name in NAMES:
        shutil.copyfile(Path(folder) / f"{name}.py.baseline", Path(work) / f"{name}.py")
    sys.dont_write_bytecode = True
    sys.path.insert(0, work)
    return work


def pick(rp, rc, case):
    """`route_pick.pick` with the author rule applied to every author family, as `route_pick.pick` applies it to one."""
    text, kind, level, work_type = case["text"], case["kind"], case["level"], case["type"]
    authors = case["authors"] or {}
    matrix = rp.am.parse(text)
    state = "absent" if matrix.state == "absent" else "valid" if rp.config.usable(matrix) else "invalid"
    result = rp.Pick(state, work_type, level, kind)
    result.retry = case["retry"]
    author = next(iter(authors), None) if kind == "base-merge" else None
    if state == "valid":
        review = kind.endswith("-review")
        families = set()
        runs = rc.runs(text, case["quota"], kind, level, work_type, case["coordinator"], case["retry"], author=author)
        if review:
            runs.sort(key=lambda run: run.state == "reserve")
        for run in runs:
            reserve = review and run.state == "reserve"
            if reserve:
                run.drop = None
            if kind != "base-merge" and run.drop is None and run.family in authors and (
                    reserve or not rp.reviews_own_family(run.agent, kind, run.model, authors[run.family])):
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
    if len(authors) <= 1:
        first = next(iter(authors), None)
        plain = rp.pick(text, work_type, level, author=first, quota_lines=case["quota"], dispatcher=case["coordinator"],
                        kind=kind, retry=case["retry"], author_model=authors.get(first))
        if (plain.survivors, plain.drops, plain.emitted, plain.fallbacks, plain.state) != (
                result.survivors, result.drops, result.emitted, result.fallbacks, result.state):
            raise AssertionError("composed pick differs from route_pick.pick")
    survivors = [[agent] + list(result.emitted[agent][:3]) + [bool(result.emitted[agent][3]),
                                                             agent in result.fallbacks]
                 for agent, _ in result.survivors]
    # `route_pick.py pick` marks the coordinator family's default install `self` when no label is given.
    return {"state": result.state, "survivors": survivors, "drops": [list(d) for d in result.drops],
            "lines": rp.lines(result, case.get("coordinator_install") or case["coordinator"])}


def allowed(text, config):
    """{family: [patterns] or None} from `## Agents on this machine`'s confirmed column."""
    found = {}
    for line in config.section(text, "Agents on this machine", 30) or []:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0] in DISPLAY:
            items = [item.strip() for item in cells[3].split(",")]
            found[DISPLAY[cells[0]]] = None if cells[3] in ("", "unverified") else items
    return found


def model_family(family, model):
    """choose.md: a Claude model served through another host counts as Claude (and a GPT model as Codex)."""
    if model in (None, "app", "default") or family == "zcode":
        return "unknown" if family != "zcode" else "zcode"
    if model.startswith("claude-"):
        return "claude"
    if model.startswith("gpt-"):
        return "codex"
    return family


def advice(rp, rc, case):
    am, config = rp.am, rp.config
    text, row, level, own = case["text"], case["row"], case["level"], case["coordinator"]
    lines, retry = case["quota"], case["retry"]
    lease = None if case["lease"] is None else set(case["lease"])
    matrix = am.parse(text)
    usable = config.usable(matrix)
    holder = matrix.roles.get("advisor") if usable else None
    _, unreached = rc.unreachable(text, own)
    present = config.machine_families(text)[1]
    contrast = [family for family in LISTED if family in present and family != own]
    served = allowed(text, config)
    choose = row == "advisor.choose"

    def pin(install):
        entry = matrix.agents.get(install) if usable else None
        return am.choose_model(entry, "advisor", None, level)[0] if entry else None

    def quota(install, model):
        try:
            state = rc.model_state(lines, config.family_of(install), model, labels=rc.install_labels(install))
        except (ValueError, TypeError):
            state = "unknown"
        return {"out": "out of quota", "reserve": "below weekly floor"}.get(state)

    def serves(family, model):
        patterns = served.get(family)
        return patterns is None or any(fnmatch.fnmatchcase(model, p) for p in patterns)

    def choose_tuple(install):
        """Part J2: the family's ordinary advisor default at the level at medium (level 5: its frontier at high);
        the holder's pin when its line pins one. Then the one eligibility rule."""
        family = config.family_of(install)
        cell = rc.cell(family, "advisor", None, level)
        if cell is None:
            return "below strong"
        model, effort = cell[0], (DEFAULT_EFFORT.get(cell[0], "high") if level == 5 else "medium")
        listed = pin(install) if install == holder else None
        if listed:
            model = rc.SUFFIX.sub("", listed) if family == "antigravity" else listed
        tier = TIER.get(model)
        if tier is None:
            return "below strong"  # a model no tier lists (the desktop app, `default`, an excluded id)
        if tier == "fast":
            strong = [m for m in STRONG.get(family, ()) if serves(family, m)]
            if not strong:
                return "below strong"
            model, tier = strong[0], "strong"
        if not (level == 5 and tier == "frontier" and effort == "high"):
            effort = "medium"
        shown = f"{model}-{effort}" if family == "antigravity" else model
        return shown, effort, effort == "high" or bool(rc.FRONTIER.search(shown.lower()))

    order = ([("named", case["named"])] if case["named"] else []) + ([("holder", holder)] if holder else [])
    picked = {}
    if not choose and usable:
        plain = pick(rp, rc, {"text": text, "kind": "advisor", "level": level, "type": None, "authors": None,
                              "quota": lines, "coordinator": own, "retry": retry, "counts": case["counts"]})
        for agent, model, effort, _, reason, _ in plain["survivors"]:
            picked[agent] = (model, effort, reason, None)
        # The first candidate line of another family; a `drop` line names no one, so it is reported, not tried.
        order += [("pick", s[0]) for s in plain["survivors"]] + [("pick-drop", tuple(d)) for d in plain["drops"]]
    order += [("contrast", family) for family in contrast]
    seen, entries, drops = set(), [], []
    for how, install in order:
        if how == "pick-drop":
            drops.append(list(install))
            continue
        if install in seen:
            continue
        seen.add(install)
        family = config.family_of(install)
        if choose:
            found = choose_tuple(install)
            if isinstance(found, str):
                drops.append([install, found])
                continue
            model, effort, reason = found
            drop = None
            if family in unreached:
                drop = f"unreachable from {own}"
            elif lease is not None and not ({family, model_family(family, model)} - {"unknown"}) <= lease:
                drop = "not in lease hosts"
            elif own in (family, model_family(family, model)):
                drop = "coordinator family"
            else:
                drop = quota(install, model)
        elif how == "pick":
            model, effort, reason, drop = picked[install]
            if drop is None and family == own:
                drop = "coordinator family"
        else:
            model, effort, _, reason = rc.choice(install, pin(install), "advisor", level, None, retry)
            drop = None
            if family in unreached:
                drop = f"unreachable from {own}"
            elif family == own and how != "named":
                drop = "coordinator family"
            else:
                drop = quota(install, model)
        if drop:
            drops.append([install, drop])
            continue
        entries.append([install, model, effort, bool(reason)])
    if row != "committee":
        return {"entries": entries, "drops": drops}
    seats = []
    if own in FRONTIER and own in STRONG:
        model, effort = ((FRONTIER[own][0], DEFAULT_EFFORT.get(FRONTIER[own][0], "high")) if level >= 4
                         else (STRONG[own][0], "medium"))
        shown = f"{model}-{effort}" if own == "antigravity" else model
        seats.append([own, shown, effort, effort == "high" or bool(rc.FRONTIER.search(shown.lower())), "coordinator"])
    other = next((entry for entry in entries if config.family_of(entry[0]) != own), None)
    if other:
        seats.append(other + ["other"])
    if case["third"] and other:
        taken = {config.family_of(seat[0]) for seat in seats}
        for family in contrast:
            if family in taken:
                continue
            model, effort, _, reason = rc.choice(family, None, "advisor", level, None, retry)
            if family in unreached or quota(family, model):
                continue
            seats.append([family, model, effort, bool(reason), "third"])
            break
    return {"entries": seats, "drops": drops, "unavailable": other is None}


def main():
    work = load(sys.argv[1])
    try:
        import route_pick as rp
        import run_choice as rc
        texts = []
        for raw in sys.stdin:
            case = json.loads(raw)
            if case["op"] == "texts":  # host texts sent once; later cases name one by its index
                texts = case["texts"]
                continue
            if isinstance(case["text"], int):
                case["text"] = texts[case["text"]]
            answer = pick(rp, rc, case) if case["op"] == "pick" else advice(rp, rc, case)
            sys.stdout.write(json.dumps(answer) + "\n")
        checkout = Path(__file__).resolve().parents[1]
        for module in list(sys.modules.values()):
            where = getattr(module, "__file__", None)
            if where and Path(where).resolve() != Path(__file__).resolve() and checkout in Path(where).resolve().parents:
                raise AssertionError("the baseline loaded a module of the checkout")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
