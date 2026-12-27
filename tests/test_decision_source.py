"""The decision matrix guard (docs/specs/decision-matrix.md parts G3 and G4).

The resolver decides which install, model and effort a dispatch takes; prose points at it and never restates it.
This lint is the second line behind the resolver's outcome tests: it fails when a model id, an effort tied to a
level, or a routing order appears in a tracked file outside the resolver, its defaults file and a short allowlist.
It also checks the generated block of `delegate` `references/models.md` against `decision_matrix.py render-models`,
the model ladder and level floors of `docs/rules/reviews.md` against the catalog, and repository project settings
(decision B24 / Q1). Hits print as `<path>:<line>: <class>: <at most 60 characters of the sentence>`.
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from decision_matrix_fixture import dm, machine, reach  # noqa: E402

D = dm.D
FAM = D["families"]
MODELS_MD = "skills/delegate/references/models.md"
PREFIXES = ("skills/", "scripts/", "agents/", "hooks/", "rules/", ".github/", "docs/")
EXTRA = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json",
         ".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json")

# Class 1: a model id the catalog lists, or a generic family pattern.
CATALOG_IDS = sorted({m for f in FAM.values() for m in list(f["models"]) + f["ladder"]}, key=len, reverse=True)
MODEL = re.compile(r"(?<![A-Za-z0-9._-])(?:" + "|".join(map(re.escape, CATALOG_IDS)) + r")(?![A-Za-z0-9.])"
                   r"|claude-(?:haiku|sonnet|opus|fable|mythos)-[0-9]|gpt-[0-9]|gemini-[0-9]|gemini-pro-orchestrator")

# Class 2: an effort word used as an effort (in code, after `effort`, after a slash or a middle dot, as a model
# suffix, as a whole table cell, or after `at`) in one sentence or table row with a level or a grade word, or in a row
# of a table that has a level column. A bare English word ("high ambiguity", "low cost") is not an effort.
EFFORT_WORDS = sorted(set(D["scale"]) | {w for f in FAM.values() for w in f["words"]})
_W = "(?:" + "|".join(EFFORT_WORDS) + ")"
EFFORT = re.compile(rf"`{_W}`|\beffort\b[=: ]*`?{_W}\b|\b{_W}`? effort\b|[/·]\s*`?{_W}\b|[a-z0-9]-{_W}\b"
                    rf"|\|\s*`?{_W}`?\s*(?=\|)|\bat `?{_W}\b")
LEVEL = re.compile(r"\b[Ll]evels? [1-5](?:\s*(?:-|–|to|and)\s*[1-5])?\b|\bL[1-5]\b"
                   r"|\b(?:easy|very hard|ultra hard|hard)\b")
LEVEL_HEADER = re.compile(r"^(?:Level|Levels|Grade)$", re.I)


def cells(row):
    """A Markdown table row's cells, without the outer pipes."""
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def level_column(row):
    """The index of a header row's level column, wherever it stands, or None."""
    return next((i for i, cell in enumerate(cells(row)) if LEVEL_HEADER.match(cell)), None)

# Class 3: two or more family or install names joined by then, >, before or an arrow, an ordinal list, or
# `capability order` followed by names.
_N = r"[`*]*(?:Claude Code|Claude|Codex|Antigravity|ZCode|(?:claude|codex|antigravity|zcode)[a-z0-9]*)[`*]*"
ORDER = re.compile(rf"{_N}\s*,?\s*(?:then|>|before|→)\s*{_N}"
                   rf"|(?:\(?1[.)]|\bfirst,?)\s*{_N}.*?(?:\(?2[.)]|\bsecond,?)\s*{_N}"
                   rf"|capability order\b.*?{_N}", re.I)
URL = re.compile(r"https?://[^\s)>\]\"']+")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`*(\[])")


def scanned(paths):
    """The tracked files the lint covers (part G4)."""
    return [p for p in paths if p.startswith(PREFIXES) or p in EXTRA or ("/" not in p and p.endswith(".md"))]


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def units(lines):
    """(line number, unit, the level column's index in a level table or None, whole line): each table row whole,
    every other line split into sentences; an ordinal list is read over the whole line, since its numbers end no
    sentence."""
    level_table = None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("|"):
            if level_table is None and level_column(stripped) is not None:
                level_table = level_column(stripped)
                continue
            yield number, URL.sub("", stripped), level_table, True
            continue
        level_table = None
        text = URL.sub("", line)
        parts = SENTENCE.split(text)
        for index, sentence in enumerate(parts):
            yield number, sentence, None, False
        if len(parts) > 1:
            yield number, text, None, True


def hits_of(lines):
    """[(line number, class, unit, [match spans])] for one file's lines."""
    found = []
    for number, unit, level_table, whole in units(lines):
        table = unit.startswith("|")
        if not whole or table:
            spans = [m.span() for m in MODEL.finditer(unit)]
            if spans:
                found.append((number, "model id", unit, spans))
            # In a table with a level column, the level cell itself is the key, never an effort.
            body = unit
            if level_table is not None and level_table < len(cells(unit)):
                body = "| " + " | ".join(c for i, c in enumerate(cells(unit)) if i != level_table) + " |"
            efforts = [m.span() for m in EFFORT.finditer(body)]
            if efforts and (level_table is not None or LEVEL.search(unit)):
                found.append((number, "effort at level", unit, efforts))
        if whole or SENTENCE.search(unit) is None:
            orders = [m.span() for m in ORDER.finditer(unit)]
            if orders and not any(h[0] == number and h[1] == "routing order" for h in found):
                found.append((number, "routing order", unit, orders))
    return found


# ---------------------------------------------------------------------------------------------------------------
# The allowlist: exactly part G4's entries. Each takes (path, lines, line number, unit, spans) and answers whether
# that hit is allowed, with its reason and class; a new entry is a reviewed change.
# ---------------------------------------------------------------------------------------------------------------

def _resolver(path, lines, number, unit, spans):
    if path in {f"skills/{skill}/scripts/matrix_defaults.json" for skill in ("tidy", "update")}:
        try:
            return (ROOT / path).read_bytes() == (ROOT / "scripts/matrix_defaults.json").read_bytes()
        except OSError:
            return False
    return Path(path).name in ("decision_matrix.py", "matrix_defaults.json") and path in {
        f"{base}/{name}" for base in ("scripts", "skills/delegate/scripts", "skills/review-gate/scripts",
                                      "skills/setup/scripts")
        for name in ("decision_matrix.py", "matrix_defaults.json")}


def _between(lines, number, begin, end):
    """True when line `number` lies strictly between a `begin` line and the next `end` line."""
    inside = False
    for index, line in enumerate(lines, 1):
        if line.strip() == begin:
            inside = True
        elif line.strip() == end:
            inside = False
        elif index == number:
            return inside
    return False


def _generated(path, lines, number, unit, spans):
    return path == MODELS_MD and _between(lines, number, dm.MODELS_BEGIN, dm.MODELS_END)


def _records(path, lines, number, unit, spans):
    return path.startswith(("docs/specs/", "docs/metrics/")) or path == "CHANGELOG.md"


def _reviews(path, lines, number, unit, spans):
    return path == "docs/rules/reviews.md"


def _in_fence(lines, number):
    inside = False
    for index, line in enumerate(lines, 1):
        if index == number:
            return inside
        if line.lstrip().startswith("```"):
            inside = not inside
    return False


def _inside(unit, spans, pattern):
    """True when every span lies inside a match of `pattern` in the unit."""
    areas = [m.span() for m in re.finditer(pattern, unit)]
    return all(any(a <= s and e <= b for a, b in areas) for s, e in spans)


def _command_forms(path, lines, number, unit, spans):
    return (re.fullmatch(r"skills/delegate/references/agents/[a-z-]+\.md", path) is not None
            and (unit.lstrip().startswith("Recheck") or _inside(unit, spans, r"<[^<>]*>")))


def _ledger_examples(path, lines, number, unit, spans):
    return path == "skills/delegate/references/ledger.md" and (
        _in_fence(lines, number) or _inside(unit, spans, r"such as `[^`]*`"))


def _marker_grammar(path, lines, number, unit, spans):
    return path == "skills/review-gate/references/reviewers.md" and _inside(unit, spans, r"`[^`]*Reviewer: [^`]*`")


def _judge_note(path, lines, number, unit, spans):
    return path == ".codex-plugin/plugin.json" and "judge" in unit


def _privacy(path, lines, number, unit, spans):
    return path == "PRIVACY.md"


def _fixtures(path, lines, number, unit, spans):
    return path.startswith(("tests/", "evals/"))


def _upgrades(path, lines, number, unit, spans):
    return path == "skills/update/references/upgrades.json"


FENCE_LEDGER = ["# Ledger", "```bash", "ledger.py start --model gpt-6.1-sol", "```",
                "Reviews take `claude-opus-5-5`."]
MODELS_LINES = ["# Capability map", dm.MODELS_BEGIN, "| strong | `claude-sonnet-5-5` |", dm.MODELS_END,
                "Use `claude-sonnet-5-5` for reviews."]
REVIEW_LINES = ["## Higher-model exception", "Only claude-fable-5-2 at level 4."]

# (name, reason, check, positive fixture, negative fixture); a fixture is (path, lines, line number).
ALLOWLIST = (
    ("resolver", "the one source of models, efforts and orders, and its copies", _resolver,
     ("skills/review-gate/scripts/decision_matrix.py", ["'claude-opus-5-5'"], 1),
     ("scripts/decision_matrix_helper.py", ["'claude-opus-5-5'"], 1)),
    ("generated block", "rendered by `render-models` and checked against it (part G3)", _generated,
     (MODELS_MD, MODELS_LINES, 3), (MODELS_MD, MODELS_LINES, 5)),
    ("dated records", "design and release records keep the facts of their date", _records,
     ("docs/specs/decision-matrix.md", ["`claude-opus-5-5` medium at level 4"], 1),
     ("docs/how-it-compares.md", ["`claude-opus-5-5` medium at level 4"], 1)),
    ("review rules", "owner-approved rule text, checked against the catalog by its own test", _reviews,
     ("docs/rules/reviews.md", REVIEW_LINES, 2), ("CLAUDE.md", REVIEW_LINES, 2)),
    ("command forms", "where each agent's command puts the model and effort, as placeholders and rechecks",
     _command_forms,
     ("skills/delegate/references/agents/codex.md", ["`codex exec -m <gpt-6.x model id> ...`"], 1),
     ("skills/delegate/references/agents/codex.md", ["for example `gpt-6.2-sol`"], 1)),
    ("ledger examples", "example command lines and example values of the ledger's grammar", _ledger_examples,
     ("skills/delegate/references/ledger.md", FENCE_LEDGER, 3),
     ("skills/delegate/references/ledger.md", FENCE_LEDGER, 5)),
    ("marker grammar", "the review marker's `Reviewer:` line names a model as data", _marker_grammar,
     ("skills/review-gate/references/reviewers.md", ["`Reviewer: claude model=claude-opus-5-5`"], 1),
     ("skills/review-gate/references/reviewers.md", ["A review by claude-opus-5-5 counts."], 1)),
    ("judge note", "the Codex manifest states the host-small-only judge rule, not an order", _judge_note,
     (".codex-plugin/plugin.json", ['"The small host model is the only judge; not gpt-6-luna"'], 1),
     (".codex-plugin/plugin.json", ['"Use gpt-6.2-sol for reviews"'], 1)),
    ("privacy", "PRIVACY.md describes the compaction nudge's model id pattern, not a choice", _privacy,
     ("PRIVACY.md", ["the model id, such as claude-opus-5-5"], 1),
     ("PRIVACY.md.orig", ["the model id, such as claude-opus-5-5"], 1)),
    ("fixtures", "tests and evals hold fixtures", _fixtures,
     ("tests/test_route_pick.py", ["'gpt-6.2-sol'"], 1), ("scripts/tests.py", ["'gpt-6.2-sol'"], 1)),
    ("upgrade notes", "dated notes of `update`", _upgrades,
     ("skills/update/references/upgrades.json", ['"Claude claude-fable-5-1 pins"'], 1),
     ("skills/update/references/upgrades.md", ['"Claude claude-fable-5-1 pins"'], 1)),
)


def allowed(path, lines, number, unit, spans):
    return any(check(path, lines, number, unit, spans) for _, _, check, _, _ in ALLOWLIST)


def violations(paths, read):
    """Every hit outside the allowlist, formatted `<path>:<line>: <class>: <text>`."""
    out = []
    for path in paths:
        try:
            lines = read(path).splitlines()
        except (OSError, UnicodeError):
            continue
        for number, cls, unit, spans in hits_of(lines):
            if not allowed(path, lines, number, unit, spans):
                out.append(f"{path}:{number}: {cls}: {unit.strip()[:60]}")
    return out


def read_tracked(path):
    return (ROOT / path).read_text(encoding="utf-8")


class Patterns(unittest.TestCase):
    """The three classes of part G4 on lines they must and must not flag."""

    def classes(self, line):
        return {cls for _, cls, _, _ in hits_of([line])}

    def test_model_ids(self):
        for line in ("Pick `gpt-6.2-sol` here.", "Uses claude-sonnet-5-5.", "Run gemini-4-neon-high.",
                     "a claude-opus-9 model", "gpt-7 or gemini-5", "the gemini-pro-orchestrator models"):
            self.assertIn("model id", self.classes(line), line)
        for line in ("Opus 5.5 reviews.", "see https://antigravity.google/blog/gemini-4-hydrogen-launch",
                     "a gpt-oss model", "claude-code.md"):
            self.assertNotIn("model id", self.classes(line), line)

    def test_effort_at_level(self):
        for line in ("Level 3 runs at `medium`.", "Sonnet / medium at levels 1-2.", "effort=high for L4 work.",
                     "very hard work takes `high`", "| level 4 | Opus | `high` |"):
            self.assertIn("effort at level", self.classes(line), line)
        self.assertIn("effort at level", {c for _, c, _, _ in hits_of(["| Level | C |", "| --- | --- |",
                                                                          "| 4 | high |"])})
        self.assertNotIn("effort at level", {c for _, c, _, _ in hits_of(["| Grade | Budget |", "| --- | --- |",
                                                                             "| medium | 30 minutes |"])})
        # A level column that is not the first one still makes a level table, and its own cell is the key.
        self.assertIn("effort at level", {c for _, c, _, _ in hits_of(["| Work | Level | Effort |",
                                                                          "| --- | --- | --- |",
                                                                          "| fix | 4 | high |"])})
        self.assertNotIn("effort at level", {c for _, c, _, _ in hits_of(["| Work | Grade | Budget |",
                                                                             "| --- | --- | --- |",
                                                                             "| fix | medium | 30 minutes |"])})
        for line in ("Pass `medium` explicitly.", "high ambiguity at level 4", "a medium task that is hard",
                     'GRADES = ("easy", "medium", "hard")', "Level 3. Pass `medium` later."):
            self.assertNotIn("effort at level", self.classes(line), line)

    def test_routing_order(self):
        for line in ("Claude Code, then Codex.", "Codex > Antigravity", "codexwork before claudealt",
                     "1. Claude Code 2. Codex", "Capability order: Claude Code first.", "`claude` → `codex`"):
            self.assertIn("routing order", self.classes(line), line)
        for line in ("Claude Code and Codex both run.", "Codex, Antigravity and ZCode are families.",
                     "then run Codex again"):
            self.assertNotIn("routing order", self.classes(line), line)

    def test_a_hit_prints_path_line_and_class_with_at_most_60_characters(self):
        hit = violations(["docs/note.md"], lambda _: "x\n" + "Claude Code, then Codex. " + "y" * 200)
        self.assertEqual(len(hit), 1)
        self.assertTrue(hit[0].startswith("docs/note.md:2: routing order: "))
        self.assertLessEqual(len(hit[0].split(": ", 2)[2]), 60)


class Allowlist(unittest.TestCase):
    """Part G4: exactly the spec's allowlist, each entry with a positive and a negative fixture."""

    def test_entries(self):
        self.assertEqual([name for name, *_ in ALLOWLIST],
                         ["resolver", "generated block", "dated records", "review rules", "command forms",
                          "ledger examples", "marker grammar", "judge note", "privacy", "fixtures",
                          "upgrade notes"])
        for name, reason, check, positive, negative in ALLOWLIST:
            with self.subTest(name):
                self.assertTrue(reason)
                for (path, lines, number), expect in ((positive, True), (negative, False)):
                    found = [h for h in hits_of(lines) if h[0] == number]
                    self.assertTrue(found, f"{name}: the fixture line must be a hit")
                    self.assertEqual(all(check(path, lines, number, u, s) for _, _, u, s in found), expect)
                    self.assertEqual(all(allowed(path, lines, number, u, s) for _, _, u, s in found), expect)

    def test_new_defaults_copies_require_byte_equality(self):
        for skill in ("tidy", "update"):
            path = f"skills/{skill}/scripts/matrix_defaults.json"
            self.assertTrue(_resolver(path, [], 1, "", []))
            shared = (ROOT / "scripts/matrix_defaults.json").read_bytes()
            with mock.patch.object(Path, "read_bytes", side_effect=[shared + b" ", shared]):
                self.assertFalse(_resolver(path, [], 1, "", []))

    def test_scope(self):
        paths = ["skills/a/SKILL.md", "scripts/x.py", "agents/r.md", "hooks/h.json", "rules/r.md", ".github/w.yml",
                 "docs/d.md", ".codex-plugin/plugin.json", ".agents/plugins/marketplace.json", "README.md",
                 "tests/t.py", "evals/e/prompt.md", "notes/n.md", "LICENSE"]
        self.assertEqual(scanned(paths), paths[:10])


class Lint(unittest.TestCase):
    """Part G4: no tracked file restates a model id, an effort tied to a level or a routing order."""

    def test_no_restated_facts(self):
        found = violations(scanned(tracked()), read_tracked)
        self.assertEqual(found, [], "\n" + "\n".join(found))


class GeneratedBlock(unittest.TestCase):
    """Part G3, AC8: `models.md` carries exactly one generated block, equal to `render-models`."""

    def test_block_equals_render(self):
        lines = read_tracked(MODELS_MD).splitlines()
        self.assertEqual(lines.count(dm.MODELS_BEGIN), 1)
        self.assertEqual(lines.count(dm.MODELS_END), 1)
        start, end = lines.index(dm.MODELS_BEGIN), lines.index(dm.MODELS_END)
        self.assertEqual(lines[start:end + 1], dm.render_models(),
                         "regenerate with `decision_matrix.py render-models`")

    def test_the_command_prints_the_block(self):
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/decision_matrix.py"), "render-models"],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.splitlines(), dm.render_models())

    def test_no_hand_copy_remains(self):
        text = read_tracked(MODELS_MD)
        for heading in ("**Escalation.**", "**Exclusions.**", "## Strength overrides", "this table must match"):
            self.assertNotIn(heading, text)
        # "Matrix" stays as a pointer to the resolver, with no table of its own.
        matrix = text.split("\n## Matrix\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("decision_matrix.py resolve", matrix)
        self.assertFalse([line for line in matrix.splitlines() if line.startswith("|")])

    def test_the_setup_seed_reads_the_generated_tier_table(self):
        sys.path.insert(0, str(ROOT / "skills/setup/scripts"))
        import model_table
        table = model_table.load(ROOT / "skills")
        for family in ("claude", "codex", "antigravity"):
            self.assertTrue(model_table.proposed(table, family), family)


class ReviewsLadder(unittest.TestCase):
    """Part G4: the model ladder of `docs/rules/reviews.md` and the Fable and Mythos levels equal the catalog's."""

    def reviews(self):
        text = read_tracked("docs/rules/reviews.md")
        return text.split("\n## Higher-model exception\n", 1)[1].split("\n## ", 1)[0]

    def test_ladders(self):
        text = self.reviews()
        claude = re.search(r"The ladders, low to high, are ([A-Z][a-z]+(?:, [A-Z][a-z]+)*), then "
                           r"([A-Z][a-z]+) and ([A-Z][a-z]+) tied\.", text)
        self.assertIsNotNone(claude)
        stated = {name.lower(): rank for rank, name in enumerate(claude[1].split(", "), 1)}
        top = len(stated) + 1
        stated.update({claude[2].lower(): top, claude[3].lower(): top})
        self.assertEqual(stated, FAM["claude"]["ranks"])
        for ordinal, family in (("second", "codex"),):
            match = re.search(rf"([A-Z][a-z]+(?:, [A-Z][a-z]+)+) form the {ordinal}\b", text)
            self.assertIsNotNone(match, ordinal)
            names = [n.lower() for n in match[1].split(", ")]
            self.assertEqual({n: r for r, n in enumerate(names, 1)}, FAM[family]["ranks"])
        third = re.search(r"([A-Z][a-z]+) and ([A-Z][a-z]+) tied, then "
                          r"([A-Z][a-z]+(?:, [A-Z][a-z]+)+) form the third\b", text)
        self.assertIsNotNone(third, "third")
        self.assertEqual({third[1].lower(), third[2].lower()},
                         {name for name, rank in FAM["antigravity"]["ranks"].items() if rank == 1})
        rest = {n.lower(): rank for rank, n in enumerate(third[3].split(", "), 2)}
        self.assertEqual(rest, {name: rank for name, rank in FAM["antigravity"]["ranks"].items() if rank > 1})

    def test_the_marked_review_pin_equals_the_defaults(self):
        text = read_tracked("docs/rules/reviews.md")
        self.assertIn("the one case is Codex Astra for code review at level 5, and the security review default at "
                      "level 5 is Codex Sol at high effort, which is no review pin", text)
        self.assertEqual(list(D["review_pins"]), ["code-review"])
        self.assertEqual(list(D["review_pins"]["code-review"]), ["codex"])
        self.assertRegex(D["review_pins"]["code-review"]["codex"]["5"], "astra$")
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/decision_matrix.py"), "defaults"],
                             capture_output=True, text=True, check=True).stdout
        self.assertRegex(out, r"(?m)^review\.security 5: .*\| codex gpt-[\d.]+-sol high \|")

    def test_level_floors(self):
        match = re.search(r"Fable runs only at levels (\d) and (\d) and Mythos only at level (\d)", self.reviews())
        self.assertIsNotNone(match)
        self.assertEqual({"fable": int(match[1]), "mythos": int(match[3])}, D["level_floor"])
        self.assertEqual(int(match[2]), 5)


def project_settings_hits(settings, user_matrix, host_text):
    """Decision B24 / Q1: the approved `decision-matrix` section may only reorder or remove the user's own
    `implement.*` and `plan` tuples (the resolver's own check); the rest of the file restates nothing."""
    found = []
    if "decision-matrix" in settings:
        try:
            dm.check_override(user_matrix, settings["decision-matrix"], host_text)
        except dm.Refused as refused:
            found.append(f"project override invalid: {refused.args[0]}")
    rest = {key: value for key, value in settings.items() if key != "decision-matrix"}
    lines = json.dumps(rest, indent=1, sort_keys=True).splitlines()
    found += [f"settings.json:{n}: {cls}" for n, cls, _, _ in hits_of(lines)]
    return found


class ProjectSettings(unittest.TestCase):
    """Decision B24 / Q1: the guard covers repository approved project settings files."""

    def setUp(self):
        self.data = json.loads((ROOT / "tests/fixtures/decision-matrix-example.json").read_text())
        self.text = machine() + reach()
        self.own = self.data["rows"]["implement.fix"]["1-2"]

    def test_a_reorder_or_removal_passes(self):
        for items in (list(reversed(self.own)), self.own[:1]):
            settings = {"version": 1, "decision-matrix": {"rows": {"implement.fix": {"1-2": items}}}}
            self.assertEqual(project_settings_hits(settings, self.data, self.text), [])

    def test_new_tuples_and_forbidden_rows_fail(self):
        added = self.own + [{"install": "antigravity", "model": "gemini-4-neon", "effort": "medium"}]
        for section, cls in (({"rows": {"implement.fix": {"1-2": added}}}, "added candidate"),
                             ({"rows": {"review.code": {"1-5": self.own}}}, "forbidden row"),
                             ({"rows": {"implement.fix": {"1-2": self.own}}, "image": {}}, "bad override")):
            settings = {"version": 1, "decision-matrix": section}
            self.assertEqual(project_settings_hits(settings, self.data, self.text),
                             [f"project override invalid: {cls}"])

    def test_routing_facts_outside_the_section_fail(self):
        for extra in ({"notes": "use gpt-6.2-sol"}, {"notes": "level 4 runs at `high`"},
                      {"notes": "Claude Code, then Codex"}):
            settings = {"version": 1, **extra}
            self.assertTrue(project_settings_hits(settings, self.data, self.text), extra)

    def test_tracked_project_settings(self):
        """A tracked project settings file restates nothing outside its section; the section itself is checked
        against each user's own matrix by the resolver when it reads the file (part E2a)."""
        for path in tracked():
            if path.endswith(".finolabs/vibecode/settings.json"):
                settings = json.loads(read_tracked(path))
                settings.pop("decision-matrix", None)
                self.assertEqual(project_settings_hits(settings, self.data, self.text), [], path)


if __name__ == "__main__":
    unittest.main()
