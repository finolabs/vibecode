"""Tests for the dark resolver `decision_matrix.py` (docs/specs/decision-matrix.md, pull request 1 of part L).

Synthetic hosts, files and quota readings only: no program runs, no network, no environment is read or printed.
"""
import contextlib
import copy
import hashlib
import io
import json
import os
import random
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from itertools import product
from pathlib import Path
from unittest import mock

from tests import quota_fixture
from tests.data_root_fixture import account
from tests.decision_matrix_fixture import (BASELINE_BLOBS, BASELINE_COMMIT, BASELINE_DIR, REPINNED, ROOT, advice_case,
                                           am, dm, generated, host, machine, pick_case, rc, reach, reading, resolver_advice,
                                           resolver_pick, run_baseline, section, stamp)

TODAY = date(2026, 12, 8)
BARE = machine() + reach()  # a host config with no `## Assignment matrix`
EXAMPLE = ROOT / "tests/fixtures/decision-matrix-example.json"
KIND_ROW = {"implement": "implement.feature", "code-review": "review.code", "security-review": "review.security",
            "docs-review": "review.docs", "ui-review": "review.ui", "plan": "plan", "mechanical": "mechanical"}
# `advisor.goal` routes as `advisor` (part C.3 of docs/specs/advisor-goal-and-verify.md), never as a plain `pick`;
# `AdvisorParity.test_goal_row_selects_as_advisor` covers it.


def setUpModule():
    # Synthetic routing cases supply their own model evidence, independent of the local CLI cache.
    unittest.enterModuleContext(mock.patch.object(dm.quota_probe, "offered_models", lambda: None))


def C(install, model, effort, **extra):
    return dict({"install": install, "model": model, "effort": effort}, **extra)


def P(pool, model, effort):
    return {"pool": pool, "model": model, "effort": effort}


def base():
    return {"schema": 1, "consent": "2026-12-07", "source": {"legacy_digest": None, "converted": None},
            "installs": {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]}, "codexalt": {"levels": [1, 5]},
                         "antigravity": {"levels": [1, 5]}},
            "pools": {"codex-accounts": ["codex", "codexalt"]},
            "rows": {"implement.fix": {
                "1-4": [C("claude", "claude-sonnet-5-5", "medium"), C("codex", "gpt-6.2-sol", "medium")],
                "5": {"plan": True, "run": [C("claude", "claude-opus-5-5", "high"),
                                            P("codex-accounts", "gpt-6.2-astra", "medium")]}}}}


def raw(data):
    return json.dumps(data).encode()


def source_of(data, text=BARE):
    return dm.source_state(text, raw(data), TODAY)


def ctx_of(data, text=BARE, **kwargs):
    source = source_of(data, text)
    return dm.Context(text, source.data, source.state, **kwargs), source


def answer(data, row, level, text=BARE, work_type=None, ui=False, retry_from=None, **kwargs):
    ctx, source = ctx_of(data, text, **kwargs)
    return dm.resolve_lines(ctx, source, row, level, work_type, ui, retry_from)


def runnable(lines):
    """[(install, model, fields)] of the candidate lines of an answer."""
    found = []
    for line in lines:
        if " effort=" not in line:
            continue
        words = line.split()
        fields = {w.split("=", 1)[0]: w.split("=", 1)[1] for w in words[2:] if "=" in w}
        fields["flags"] = [w for w in words[2:] if "=" not in w]
        found.append((words[0], words[1], fields))
    return found


def origin(lines):
    return re.search(r"origin=(\S+)", lines[0])[1]


def tuples(lines):
    return [(install, model, fields["effort"]) for install, model, fields in runnable(lines)]


def baseline_constants():
    """`run_choice`'s table and constants at the pinned baseline (part J3), read from its byte copy in an interpreter of
    its own, so the defaults file is compared with the code it was generated from, never with a view of itself."""
    import shutil
    import subprocess
    import sys
    import tempfile
    script = ("import json, sys; sys.path.insert(0, sys.argv[1]); import run_choice as rc; "
              "print(json.dumps({'matrix': {k: {f: {str(l): list(c) for l, c in r.items()} for f, r in v.items()} "
              "for k, v in rc.MATRIX.items()}, 'excluded': rc.EXCLUDED.pattern, 'frontier': rc.FRONTIER.pattern, "
              "'suffix': rc.SUFFIX.pattern, 'floor': rc.LEVEL_FLOOR, 'top': rc.TOP, 'efforts': list(rc.EFFORTS), "
              "'visual': list(rc.VISUAL_TYPES)}))")
    with tempfile.TemporaryDirectory() as work:
        for name in ("run_choice", "assignments", "quota_probe", "review_config", "review_limits", "data_root"):
            shutil.copyfile(BASELINE_DIR / f"{name}.py.baseline", f"{work}/{name}.py")
        done = subprocess.run([sys.executable, "-I", "-B", "-c", script, work], capture_output=True, text=True, env={},
                              cwd=work, timeout=60, check=True)
    return json.loads(done.stdout)


class Defaults(unittest.TestCase):
    """`matrix_defaults.json` was generated once from the pinned baseline's `MATRIX` and constants (part E6); it is
    compared with that baseline copy, not with `run_choice`, which now reads the defaults file itself."""

    @classmethod
    def setUpClass(cls):
        cls.base = baseline_constants()

    def test_rows_equal_the_baseline_matrix(self):
        # The pinned baseline still carries `MATRIX["navigator"] = MATRIX["advisor"]`; 0.4.0 retired the navigator
        # role and reads it as `advisor` (advisor-goal-and-verify.md AC3), so the defaults hold no navigator kind.
        alias = {**dm.D["kind_alias"], "navigator": "advisor"}
        for kind, families in self.base["matrix"].items():
            table = dm.D["kinds"][alias.get(kind, kind)]
            for family, rows in families.items():
                for level in range(1, 6):
                    with self.subTest(kind=kind, family=family, level=level):
                        self.assertEqual(list(table[family][level - 1]), rows[str(level)])
        self.assertEqual({alias.get(k, k) for k in self.base["matrix"]}, set(dm.D["kinds"]))

    def test_constants_equal_the_baseline(self):
        self.assertEqual(dm.UNAVAILABLE.pattern, self.base["excluded"])
        self.assertEqual(dm.FRONTIER.pattern, self.base["frontier"])
        self.assertEqual(dm.SUFFIX.pattern, self.base["suffix"])
        self.assertEqual(dm.LEVEL_FLOOR, self.base["floor"])
        self.assertEqual(dm.TOP, self.base["top"])
        self.assertEqual(list(dm.SCALE), self.base["efforts"])
        self.assertEqual(dm.VISUAL["types"], self.base["visual"])
        for level in range(1, 6):
            self.assertEqual(dm.D["ceiling"][str(level)], "medium" if level <= 3 else "high")

    def test_review_route_ranks_through_the_catalog(self):
        """Code B7: review routing keeps no ladder of its own; a catalog rank is what it reads."""
        from tests.decision_matrix_fixture import rr
        self.assertFalse(hasattr(rr, "MODEL_RANKS"))
        with mock.patch.dict(rr.dm.FAM["codex"]["ranks"], {"sol": 9}):
            self.assertEqual(rr.model_rank("codex", "gpt-6.2-sol"), 9)
            self.assertEqual(rr.named_rank("codex", "Codex (sol)"), 9)
            self.assertTrue(rr.higher_model("codex", "gpt-6.2-sol", {"codex": (4, True)}))

    def test_owner_approved_defaults(self):
        cases = (
            ("implement.feature", "codex", 2, "gpt-6.1-terra", "medium"),
            ("review.security", "codex", 5, "gpt-6.2-sol", "high"),
            ("mechanical", "codex", 1, "gpt-6-luna", "medium"),
            ("mechanical", "codex", 2, "gpt-6-luna", "medium"),
            ("implement.feature", "antigravity", 1, "gemini-helium-medium", "medium"),
            ("review.docs", "antigravity", 1, "gemini-helium-medium", "medium"),
            ("review.docs", "antigravity", 2, "gemini-helium-medium", "medium"),
            ("mechanical", "antigravity", 1, "gemini-helium-medium", "medium"),
            ("mechanical", "antigravity", 2, "gemini-helium-medium", "medium"),
        )
        for row, family, level, model, effort in cases:
            with self.subTest(row=row, family=family, level=level):
                source = dm.source_state(BARE, None, TODAY)
                ctx = dm.Context(BARE, source.data, source.state)
                candidates = {install: (picked, value) for install, picked, value
                              in tuples(dm.resolve_lines(ctx, source, row, level))}
                self.assertEqual(candidates.get(family), (model, effort))

    def test_codex_effort_words_have_no_light(self):
        self.assertNotIn("light", dm.FAM["codex"]["words"])
        self.assertIn("ultra", dm.FAM["codex"]["never"])

    def test_helium_is_a_served_strong_antigravity_model(self):
        # Owner decision, 19/12/2026: agy 1.6.1 offers Gemini Helium; the catalog knows it as a served id.
        for suffix in ("", "-low", "-medium", "-high", "-xhigh"):
            with self.subTest(model=f"gemini-helium{suffix}"):
                self.assertEqual(dm.model_rank("antigravity", f"gemini-helium{suffix}"), 1)
                self.assertEqual(dm.tier_of("antigravity", f"gemini-helium{suffix}"), "strong")
                self.assertEqual(dm.catalog_family("antigravity", f"gemini-helium{suffix}"), "antigravity")

    def test_helium_ranks_level_with_hydrogen_below_neon_and_carbon(self):
        ranks = dm.FAM["antigravity"]["ranks"]
        self.assertEqual(ranks["helium"], ranks["hydrogen"])
        self.assertLess(ranks["helium"], ranks["neon"])
        self.assertLess(ranks["neon"], ranks["carbon"])
        # The higher-model rule: neither of the tied pair outranks the other; a rank above theirs qualifies.
        for model in ("gemini-helium", "gemini-4-hydrogen"):
            self.assertFalse(dm.higher_model("antigravity", model, {"antigravity": (1, True)}), model)
            self.assertTrue(dm.higher_model("antigravity", model, {"antigravity": (0, True)}), model)

    def test_claude_5_6_is_served_alongside_5_5(self):
        for name, tier in (("sonnet", "strong"), ("opus", "frontier")):
            for version in ("5-5", "5-6"):
                model = f"claude-{name}-{version}"
                with self.subTest(model=model):
                    self.assertEqual(dm.catalog_family("claude", model), "claude")
                    self.assertEqual(dm.tier_of("claude", model), tier)
                    self.assertEqual(dm.FAM["claude"]["models"][model]["top"], "xhigh")

    def test_claude_higher_model_rule_compares_classes_across_versions(self):
        groups = (
            ("claude-sonnet-5-5", "claude-sonnet-5-6"),
            ("claude-opus-5-5", "claude-opus-5-6"),
            ("claude-fable-5-2", "claude-mythos-5-2"),
        )
        for reviewer_class, reviewers in enumerate(groups):
            for author_class, authors in enumerate(groups):
                for author in authors:
                    ranks = {"claude": (dm.model_rank("claude", author), True)}
                    for reviewer in reviewers:
                        with self.subTest(reviewer=reviewer, author=author):
                            self.assertEqual(dm.higher_model("claude", reviewer, ranks),
                                             reviewer_class > author_class)

    def test_defaults_command_prints_the_table(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dm.main(["defaults"]), 0)
        text = out.getvalue()
        self.assertTrue(text.startswith(f"defaults version {dm.D['version']}"))
        self.assertIn("implement.feature 3: claude claude-sonnet-5-6 medium | codex gpt-6.2-sol medium", text)
        self.assertIn("image all: codex default medium", text)


class SchemaRefusals(unittest.TestCase):
    """One refusal per class of part E7; the class never repeats the rejected text."""

    def refused(self, data_or_bytes, text=BARE):
        blob = data_or_bytes if isinstance(data_or_bytes, bytes) else raw(data_or_bytes)
        with self.assertRaises(dm.Refused) as caught:
            dm.check(blob, text, TODAY)
        return caught.exception.args[0]

    def mutated(self, change):
        data = base()
        change(data)
        return data

    def cases(self):
        fix = lambda d: d["rows"]["implement.fix"]  # noqa: E731
        return {
            "too large": b" " * (dm.SIZE_CAP + 1),
            "invalid json": b"{",
            "repeated key": b'{"schema": 1, "schema": 1}',
            "bad schema": self.mutated(lambda d: d.update(schema="1")),
            "old schema": self.mutated(lambda d: d.update(schema=0)),
            "unknown key": self.mutated(lambda d: d.update(extra=1)),
            "bad consent": self.mutated(lambda d: d.update(consent="2027-01-01")),
            "bad source": self.mutated(lambda d: d["source"].update(legacy_digest="abc")),
            "bad install": self.mutated(lambda d: d["installs"]["claude"].update(levels=[3, 2])),
            "bad pool": self.mutated(lambda d: d.update(pools={"codex": ["codex", "codexalt"]})),
            "pool mixed": self.mutated(lambda d: d["pools"].update(mixed=["claude", "antigravity"])),
            "bad modifier": self.mutated(lambda d: d.update(modifiers={"media": {}})),
            "unknown row": self.mutated(lambda d: d["rows"].update({"implement.prose": {"1-5": []}})),
            "level gap": self.mutated(lambda d: d["rows"].update({"implement.fix": {
                "1-3": [C("claude", "claude-sonnet-5-5", "medium")], "5": fix(d)["5"]}})),
            "level overlap": self.mutated(lambda d: fix(d).update({"4": [C("claude", "claude-sonnet-5-5", "medium")]})),
            "bad cell": self.mutated(lambda d: fix(d).update({"1-4": "claude"})),
            "alias chain": self.mutated(lambda d: d["rows"].update({
                "implement.feature": {"1-4": {"as": "implement.design"}, "5": copy.deepcopy(fix(d)["5"])},
                "implement.design": {"1-4": {"as": "implement.fix"}, "5": copy.deepcopy(fix(d)["5"])}})),
            "alias cycle": self.mutated(lambda d: d["rows"].update({
                "implement.design": {"1-4": {"as": "implement.design"}, "5": copy.deepcopy(fix(d)["5"])}})),
            "alias target": self.mutated(lambda d: d["rows"].update({
                "implement.design": {"1-4": {"as": "plan"}, "5": copy.deepcopy(fix(d)["5"])}})),
            "level5 not plan": self.mutated(lambda d: fix(d).update({"5": [C("claude", "claude-opus-5-5", "high")]})),
            "inline planner": self.mutated(lambda d: fix(d).update({"5": {"plan": [C("claude", "claude-opus-5-5",
                                                                                      "high")],
                                                                          "run": [C("claude", "claude-opus-5-5",
                                                                                    "high")]}})),
            "bad candidate": self.mutated(lambda d: fix(d)["1-4"].append(
                {"install": "claude", "pool": "codex-accounts", "model": "claude-opus-5-5", "effort": "medium"})),
            "unknown install": self.mutated(lambda d: fix(d)["1-4"].append(C("codexother", "gpt-6.2-sol", "medium"))),
            "unknown pool": self.mutated(lambda d: fix(d)["1-4"].append(P("nope", "gpt-6.2-sol", "medium"))),
            "model not served": self.mutated(lambda d: fix(d)["1-4"].append(C("codex", "claude-opus-5-5", "medium"))),
            "unknown effort": self.mutated(lambda d: fix(d)["1-4"].append(C("claude", "claude-opus-5-5", "ultracode"))),
            "committee family": self.mutated(lambda d: d["rows"].update({"committee": {"all": {
                "coordinator": {"claude": C("codex", "gpt-6.2-sol", "medium")},
                "seats": [C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-neon", "medium")]}}})),
            "judge row": self.mutated(lambda d: d["rows"].update({"judge": {"all": [C("claude", "claude-haiku-5-5",
                                                                                     "low")]}})),
            "when misplaced": self.mutated(lambda d: fix(d)["1-4"][0].update(when="then")),
            "unknown type": self.mutated(lambda d: fix(d).update({"1-4": {"types": {"cobol": [
                C("claude", "claude-sonnet-5-5", "medium")]}}})),
        }

    def test_one_refusal_per_class(self):
        cases = self.cases()
        for cls, data in cases.items():
            with self.subTest(cls=cls):
                self.assertEqual(self.refused(data), cls)
        unsafe = dm.source_state(BARE, None, TODAY, unsafe=True)
        self.assertEqual((unsafe.state, unsafe.cls), ("invalid", "unsafe file"))
        self.assertEqual(set(cases) | {"unsafe file"}, set(dm.CLASSES))

    def test_a_user_file_cannot_set_the_owner_review_pin(self):
        # Spec decision 37: the mark is a key of the defaults file only.
        data = base()
        data["review_pins"] = {"code-review": {"codex": {"5": "gpt-6.2-astra"}}}
        self.assertEqual(self.refused(data), "unknown key")
        for pin in ("explicit", "review"):
            data = base()
            data["rows"]["review.code"] = {"1-5": [C("codex", "gpt-6.2-astra", "medium", pin=pin),
                                                   C("claude", "claude-opus-5-5", "medium")]}
            self.assertEqual(self.refused(data), "bad candidate")

    def test_when_across_installs_is_misplaced(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"][1]["when"] = "then"
        self.assertEqual(self.refused(data), "when misplaced")

    def test_holder_requires_a_converted_advice_row(self):
        for row in ("advisor", "advisor.choose"):
            for holder in ("codexalt", None):
                data = base()
                data["rows"][row] = {"holder": holder, "1-5": {"default": True}}
                with self.subTest(row=row, holder=holder):
                    self.assertEqual(self.refused(data), "bad source")

    def test_newer_schema_is_unsupported_not_invalid(self):
        data = base()
        data["schema"] = 2
        self.assertEqual(self.refused(data), "unsupported")

    def test_alias_into_a_level5_plan_cell_is_refused(self):
        data = base()
        data["rows"]["implement.design"] = {"1-4": {"as": "implement.fix"},
                                            "5": {"as": "implement.fix"}}
        self.assertEqual(self.refused(data), "level5 not plan")

    def test_gateway_ids_only_on_claude_suffix_installs(self):
        data = base()
        data["installs"]["codexgw"] = {"levels": [1, 5], "gateway": ["vendor-large-1"]}
        self.assertEqual(self.refused(data), "bad install")
        data = base()
        data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": ["vendor-large-1"]}
        data["rows"]["implement.fix"]["1-4"].append(C("claudegw", "claude-opus-5-5", "medium"))
        self.assertEqual(self.refused(data), "model not served")
        data["rows"]["implement.fix"]["1-4"][-1]["model"] = "vendor-large-1"
        dm.check(raw(data), BARE, TODAY)

    def test_local_is_an_optional_boolean_on_gateways_only(self):
        data = base()
        entry = data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": ["vendor-large-1"]}
        for value in (True, False):
            with self.subTest(value=value):
                entry["local"] = value
                checked, _ = dm.check(raw(data), BARE, TODAY)
                self.assertIs(checked["installs"]["claudegw"]["local"], value)
        for value in (1, "true", None):
            with self.subTest(value=value):
                entry["local"] = value
                self.assertEqual(self.refused(data), "bad install")
        del entry["gateway"]
        entry["local"] = True
        self.assertEqual(self.refused(data), "bad install")

    def test_example_of_part_k2_passes_check(self):
        data, thin = dm.check(EXAMPLE.read_bytes(), BARE, TODAY)
        self.assertEqual(thin, [])
        self.assertEqual(set(data["rows"]), set(dm.ROWS) - {"judge"})

    def test_refused_text_is_never_printed(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"].append(C("codexsecretname", "gpt-6.2-sol", "medium"))
        source = source_of(data, host(["codex: levels 1-5"]))
        self.assertEqual(source.note, "matrix invalid: unknown install")
        self.assertNotIn("secretname", source.note)


class SourceStates(unittest.TestCase):
    """Part E7: every source state, and that an invalid or newer file never reaches the strength table."""

    LEGACY = host(["claude: levels 1-5", "codex: levels 1-5"])

    def test_none(self):
        source = dm.source_state(BARE, None, TODAY)
        self.assertEqual(source.state, "none")
        lines = dm.resolve_lines(dm.Context(BARE, None, "none"), source, "implement.feature", 3)
        self.assertTrue(lines[0].startswith("runnable source=none origin=implement.feature:3:"))
        self.assertEqual(tuples(lines), [("claude", "claude-sonnet-5-6", "medium"), ("codex", "gpt-6.2-sol", "medium"),
                                         ("antigravity", "gemini-helium-medium", "medium")])  # part E7: the default rows

    def test_legacy(self):
        source = dm.source_state(self.LEGACY, None, TODAY)
        self.assertEqual((source.state, source.legacy), ("legacy", True))
        lines = dm.resolve_lines(dm.Context(self.LEGACY, None, "legacy"), source, "implement.feature", 3)
        self.assertEqual(tuples(lines), [("claude", "claude-sonnet-5-6", "medium"), ("codex", "gpt-6.2-sol", "medium")])

    def test_matrix_without_section_and_with_matching_digest(self):
        self.assertEqual(source_of(base()).state, "matrix")
        data = base()
        data["source"]["legacy_digest"] = dm.legacy_digest(self.LEGACY)
        self.assertEqual(source_of(data, self.LEGACY).state, "matrix")

    def test_legacy_newer(self):
        data = base()
        data["source"]["legacy_digest"] = "0" * 64
        source = source_of(data, self.LEGACY)
        self.assertEqual((source.state, source.legacy), ("legacy-newer", True))
        lines = dm.resolve_lines(dm.Context(self.LEGACY, None, source.state), source, "implement.feature", 3)
        self.assertEqual(lines[1], "matrix stale: the assignment matrix changed after conversion")
        self.assertEqual(tuples(lines)[0], ("claude", "claude-sonnet-5-6", "medium"))

    def test_digest_ignores_blank_lines_and_trailing_space(self):
        spaced = self.LEGACY.replace("- claude: levels 1-5\n", "- claude: levels 1-5   \n\n")
        self.assertEqual(dm.legacy_digest(spaced), dm.legacy_digest(self.LEGACY))
        self.assertNotEqual(dm.legacy_digest(host(["claude: levels 1-4"])), dm.legacy_digest(self.LEGACY))
        self.assertIsNone(dm.legacy_digest(BARE))

    def test_invalid_with_and_without_section(self):
        data = base()
        data["extra"] = 1
        with_section = source_of(data, self.LEGACY)
        self.assertEqual((with_section.state, with_section.legacy), ("invalid", True))
        lines = dm.resolve_lines(dm.Context(self.LEGACY, None, "invalid"), with_section, "implement.feature", 3)
        self.assertEqual(lines[1], "matrix invalid: unknown key")
        self.assertEqual(len(tuples(lines)), 2)
        alone = source_of(data)
        lines = dm.resolve_lines(dm.Context(BARE, None, "invalid"), alone, "implement.feature", 3)
        self.assertEqual(lines, ["runnable source=invalid", "matrix invalid: unknown key; no route, run /setup delegation"])
        self.assertFalse(any("strength table" in line for line in lines))

    def test_unsupported_with_and_without_section(self):
        data = base()
        data["schema"] = 2
        with_section = source_of(data, self.LEGACY)
        self.assertEqual((with_section.state, with_section.legacy), ("unsupported", True))
        lines = dm.resolve_lines(dm.Context(self.LEGACY, None, "unsupported"), with_section, "implement.feature", 3)
        self.assertEqual(lines[1], "matrix written by a newer version")
        self.assertEqual(len(tuples(lines)), 2)
        alone = source_of(data)
        lines = dm.resolve_lines(dm.Context(BARE, None, "unsupported"), alone, "implement.feature", 3)
        self.assertEqual(lines, ["runnable source=unsupported",
                                 "matrix written by a newer version; update the plugin"])

    def test_judge_is_host_managed_in_every_state(self):
        for text, data in ((BARE, None), (self.LEGACY, None), (BARE, base())):
            source = dm.source_state(text, None if data is None else raw(data), TODAY)
            lines = dm.resolve_lines(dm.Context(text, source.data, source.state), source, "judge", None)
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("host-managed source="))


class EffortNormalization(unittest.TestCase):
    """Part D4: the family's own word for the command, the common word for the ledger."""

    def test_family_words_and_common_scale(self):
        data = base()
        data["rows"]["review.code"] = {"1-5": [C("antigravity", "gemini-4-neon", "medium"),
                                               C("codex", "gpt-6.2-sol", "high")]}
        data["rows"]["image"] = {"all": [C("antigravity", "app", "app"), C("codex", "default", "medium")]}
        found = runnable(answer(data, "review.code", 4))
        self.assertEqual(found[0][:2], ("antigravity", "gemini-4-neon-medium"))
        self.assertEqual((found[0][2]["effort"], found[0][2]["scale"], found[0][2]["family"]),
                         ("medium", "medium", "antigravity"))
        self.assertEqual((found[1][2]["effort"], found[1][2]["scale"]), ("high", "high"))
        self.assertIn("reason-required", found[1][2]["flags"])
        image = runnable(answer(data, "image", None))
        self.assertEqual((image[0][1], image[0][2]["effort"], image[0][2]["scale"], image[0][2]["transport"],
                          image[0][2]["family"]), ("app", "app", "none", "desktop", "unknown"))

    def test_never_routed_effort_is_dropped(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"].append(C("codex", "gpt-6.2-sol", "ultra"))
        lines = answer(data, "implement.fix", 2)
        self.assertIn("drop codex: effort never routed", lines)

    def test_orchestrator_takes_planner(self):
        data = base()
        data["rows"]["plan"] = {"1-5": [C("antigravity", "gemini-pro-orchestrator-neon", "planner"),
                                        C("claude", "claude-opus-5-5", "medium")]}
        found = runnable(answer(data, "plan", 3))
        self.assertEqual((found[0][1], found[0][2]["effort"], found[0][2]["scale"]),
                         ("gemini-pro-orchestrator-neon", "planner", "none"))
        data["rows"]["plan"]["1-5"][0]["effort"] = "medium"
        self.assertEqual(source_of(data).cls, "unknown effort")


class Expansion(unittest.TestCase):
    """Part D6 on every entry path: default, explicit, alias, modifier, pool, retry."""

    def test_default_cell_volume_cap_and_level5_plan(self):
        lines = answer(base(), "implement.migrate", 4)
        found = {install: fields for install, _, fields in runnable(lines)}
        self.assertEqual(found["claude"]["effort"], "medium")
        self.assertEqual(found["codex"]["effort"], "medium")
        self.assertIn("capped", found["codex"]["why"])
        self.assertIn("volume", found["codex"]["flags"])
        five = runnable(answer(base(), "implement.migrate", 5))
        self.assertTrue(five[0][2]["step"].startswith("plan."))
        self.assertTrue(any(f["step"].startswith("run.") for _, _, f in five))
        self.assertTrue(all(f["pin"] == "default" for _, _, f in five))

    def test_explicit_cell_rules(self):
        data = base()
        data["rows"]["implement.migrate"] = {"1-4": [C("claude", "claude-sonnet-5-5", "high"),
                                                     C("codex", "gpt-6.2-sol", "medium")],
                                             "5": {"plan": True, "run": [C("claude", "claude-sonnet-5-5", "medium"),
                                                                         C("codex", "gpt-6.2-sol", "medium")]}}
        data["rows"]["implement.fix"]["1-4"] += [C("claude", "claude-fable-5-2", "medium"),
                                                 C("codex", "gpt-6.2-astra", "xhigh")]
        migrate = runnable(answer(data, "implement.migrate", 2))
        self.assertEqual((migrate[0][2]["effort"], migrate[0][2]["pin"]), ("medium", "explicit"))
        self.assertIn("volume", migrate[0][2]["flags"])
        lines = answer(data, "implement.fix", 3)
        self.assertIn("drop claude: below level floor", lines)
        self.assertIn("drop codex: first-pick effort", lines)
        self.assertEqual(runnable(answer(data, "implement.fix", 4))[0][2]["effort"], "medium")
        explicit_high = base()
        explicit_high["rows"]["implement.fix"]["1-4"][0]["effort"] = "high"
        first = runnable(answer(explicit_high, "implement.fix", 2))[0]
        self.assertEqual(first[2]["effort"], "high")  # Q2: a confirmed cell bypasses the default ceiling
        self.assertIn("reason-required", first[2]["flags"])

    def test_alias_keeps_the_rules_of_its_own_row(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"][0] = C("claude", "claude-opus-5-5", "high")
        data["rows"]["implement.migrate"] = {"1-4": {"as": "implement.fix"},
                                             "5": copy.deepcopy(data["rows"]["implement.fix"]["5"])}
        found = runnable(answer(data, "implement.migrate", 3))
        self.assertEqual((found[0][1], found[0][2]["effort"], found[0][2]["pin"]),
                         ("claude-opus-5-5", "medium", "fallback"))
        self.assertIn("alias-implement.fix", found[0][2]["why"])
        self.assertIn("volume", found[0][2]["flags"])

    def test_alias_to_a_missing_row_takes_its_defaults(self):
        data = base()
        data["rows"]["implement.design"] = {"1-4": {"as": "implement.feature"},
                                            "5": copy.deepcopy(data["rows"]["implement.fix"]["5"])}
        found = tuples(answer(data, "implement.design", 3))
        self.assertEqual(found[0], ("claude", "claude-sonnet-5-6", "medium"))

    def test_user_modifier_before_product_rules(self):
        data = base()
        data["modifiers"] = {"ui": {"claude": {"from": "claude-sonnet-5-5", "to": "claude-opus-5-5"}, "levels": "1-5"}}
        data["rows"]["implement.migrate"] = {"1-4": [C("claude", "claude-sonnet-5-5", "high"),
                                                     C("codex", "gpt-6.2-sol", "medium")],
                                             "5": copy.deepcopy(data["rows"]["implement.fix"]["5"])}
        plain = runnable(answer(data, "implement.fix", 2))
        self.assertEqual(plain[0][1], "claude-sonnet-5-5")
        ui = runnable(answer(data, "implement.fix", 2, ui=True))
        self.assertEqual(ui[0][1], "claude-opus-5-5")
        self.assertIn("ui-modifier", ui[0][2]["why"])
        migrate = runnable(answer(data, "implement.migrate", 2, ui=True))
        self.assertEqual((migrate[0][1], migrate[0][2]["effort"]), ("claude-opus-5-5", "medium"))
        self.assertIn("volume", migrate[0][2]["flags"])

    def test_default_modifier_is_todays_visual_rule(self):
        data = base()
        default3 = runnable(answer(data, "implement.feature", 3, ui=True))
        self.assertEqual((default3[0][1], default3[0][2]["effort"]), ("claude-opus-5-6", "medium"))
        default2 = runnable(answer(data, "implement.feature", 2, ui=True))
        self.assertEqual(default2[0][1], "claude-sonnet-5-6")
        explicit3 = runnable(answer(data, "implement.fix", 3, ui=True))
        self.assertEqual(explicit3[0][1], "claude-sonnet-5-5")

    def test_modifier_not_served(self):
        allowed = {"Claude Code": "claude-sonnet-*, claude-haiku-*", "Codex": "gpt-*",
                   "Antigravity": "gemini-*", "ZCode": "unverified"}
        text = machine(allowed=allowed) + reach()
        data = base()
        data["rows"]["implement.fix"]["5"]["run"][0] = C("claude", "claude-sonnet-5-5", "high")
        data["modifiers"] = {"ui": {"claude": {"from": "claude-sonnet-5-5", "to": "claude-opus-5-5"}, "levels": "1-5"}}
        data["rows"]["plan"] = {"1-5": [C("claude", "claude-sonnet-5-5", "medium"), C("codex", "gpt-6.2-sol", "medium")]}
        found = runnable(answer(data, "implement.fix", 2, text=text, ui=True))
        self.assertEqual(found[0][1], "claude-sonnet-5-5")
        self.assertIn("ui-not-served", found[0][2]["why"])

    def test_metered_quota_precedes_no_limits(self):
        data = base()
        data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": ["vendor-large-1"]}
        data["rows"]["implement.fix"]["1-4"] = [C("claudegw", "vendor-large-1", "medium"),
                                                C("codex", "gpt-6.2-sol", "medium")]
        unlimited = "Quota claude/gw: no plan limits (no reading)"
        for left, expected in ((80, ["codex", "claudegw"]), (3, ["claudegw"])):
            with self.subTest(left=left):
                metered = reading("codex", "default", five=left)
                lines = answer(data, "implement.fix", 2, lines=[unlimited, metered])
                self.assertEqual([install for install, _, _ in runnable(lines)], expected)
                if left == 80:
                    ctx, _ = ctx_of(data, lines=[unlimited, metered])
                    phase, candidates, _ = dm.configured_phases(ctx, "implement.fix", 2, None, False)[0]
                    step, _, model, effort, _, _ = dm.sequence(ctx, "implement.fix", 2, phase, candidates)[-1]
                    cursor = (origin(lines), step, "codex", model, effort)
                    retry = answer(data, "implement.fix", 2, lines=[unlimited, metered], retry_from=cursor)
                    self.assertEqual([install for install, _, _ in runnable(retry)], ["claudegw"])

    def test_route_pick_skips_only_a_local_gateway_used_by_another_project(self):
        import route_pick
        data = base()
        data['installs']['claudegw'] = {'levels': [1, 5], 'gateway': ['vendor-test']}
        data['rows']['implement.fix']['1-4'].insert(0, C('claudegw', 'vendor-test', 'medium'))
        start = {'event': 'start', 'id': 'fixture-1', 'agent': 'claude', 'install': 'claudegw',
                 'project': 'another-project', 'budget_min': 30}

        def pick(*rows):
            counts = dm.open_counts('\n'.join(json.dumps(row) for row in rows))
            return route_pick.pick(BARE, None, 2, shape='fix', source=source_of(data), open_runs=lambda: counts)

        self.assertEqual(pick(start).survivors[0][0], 'claudegw')
        data['installs']['claudegw']['local'] = True
        self.assertEqual(pick().survivors[0][0], 'claudegw')
        occupied = pick(start)
        self.assertEqual(occupied.survivors[0][0], 'claude')
        self.assertIn(('claudegw', 'local gateway machine slot is in use'), occupied.drops)
        self.assertEqual(pick(start, {'event': 'finish', 'id': 'fixture-1'}).survivors[0][0], 'claudegw')
        stale = dict(start, ts=(datetime.now(timezone.utc) - timedelta(hours=2)).isoformat())
        self.assertEqual(pick(stale).survivors[0][0], 'claudegw')

    def test_no_limits_ordinary_claude_install_keeps_the_row_order(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"] = [C("codex", "gpt-6.2-sol", "medium"),
                                                C("claude", "claude-sonnet-5-5", "medium"),
                                                C("antigravity", "gemini-4-carbon", "medium")]
        lines = ["Quota claude/default: no plan limits (no reading)", reading("codex", "default", five=80),
                 reading("antigravity", "default", five=80, pool="gemini")]
        found = runnable(answer(data, "implement.fix", 2, lines=lines))
        self.assertEqual([install for install, _, _ in found], ["codex", "claude", "antigravity"])

    def test_pool_member_must_serve_the_model(self):
        data = base()
        data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": ["vendor-large-1"]}
        data["installs"]["claudegx"] = {"levels": [1, 5], "gateway": ["vendor-large-1", "vendor-small-1"]}
        data["pools"]["gateways"] = ["claudegw", "claudegx"]
        data["rows"]["implement.fix"]["1-4"].append(P("gateways", "vendor-small-1", "medium"))
        self.assertEqual(source_of(data).cls, "model not served")
        data["rows"]["implement.fix"]["1-4"][-1]["model"] = "vendor-large-1"
        found = runnable(answer(data, "implement.fix", 2))
        gw = [item for item in found if item[0].startswith("claudeg")]
        self.assertEqual([item[0] for item in gw], ["claudegw", "claudegx"])
        self.assertTrue(all(item[2]["family"] == "unknown" for item in gw))

    def test_pool_validation(self):
        data = base()
        data["pools"]["more"] = ["codexalt", "antigravity"]
        self.assertEqual(source_of(data).cls, "bad pool")  # one install in two pools
        data = base()
        data["pools"] = {"codex-accounts": ["codex"]}
        self.assertEqual(source_of(data).cls, "bad pool")  # fewer than two members
        data = base()
        data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": ["vendor-large-1"]}
        data["pools"]["mixed"] = ["claude", "claudegw"]
        self.assertEqual(source_of(data).cls, "pool mixed")  # gateway and non-gateway

    def test_pool_spread_by_five_hour_quota_then_pool_order(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"].insert(0, P("codex-accounts", "gpt-6.2-sol", "medium"))
        tight = [reading("codex", "default", five=40), reading("codex", "alt", five=95)]
        found = runnable(answer(data, "implement.fix", 2, lines=tight))
        self.assertEqual([i for i, _, _ in found[:2]], ["codexalt", "codex"])
        self.assertIn("pool-spread", found[0][2]["why"])
        even = runnable(answer(data, "implement.fix", 2))
        self.assertEqual([i for i, _, _ in even[:2]], ["codex", "codexalt"])
        busy = runnable(answer(data, "implement.fix", 2, open_runs=lambda: {"codex": 2}))
        self.assertEqual([i for i, _, _ in busy[:2]], ["codexalt", "codex"])

    def test_type_fallback(self):
        data = base()
        data["installs"]["claude"]["works_on"] = ["frontend"]
        typed = tuples(answer(data, "implement.fix", 2, work_type="frontend"))
        self.assertEqual(typed, [("claude", "claude-sonnet-5-5", "medium")])
        fallback = runnable(answer(data, "implement.fix", 2, work_type="video"))
        self.assertEqual(len(fallback), 2)
        self.assertIn("type-fallback", fallback[0][2]["why"])

    def test_choose_rule_on_every_path(self):
        data = base()
        data["rows"]["advisor.choose"] = {"1-5": [C("codex", "gpt-6.1-terra", "high"),
                                                  C("antigravity", "gemini-4-hydrogen", "low")]}
        found = runnable(answer(data, "advisor.choose", 2, coordinator="claude"))
        self.assertEqual(found[0][:2], ("codex", "gpt-6.2-sol"))
        self.assertEqual(found[0][2]["effort"], "medium")
        self.assertIn("choose-strong", found[0][2]["why"])
        self.assertIn("choose-effort", found[0][2]["why"])
        self.assertEqual((found[1][1], found[1][2]["effort"]), ("gemini-4-hydrogen-medium", "medium"))

    def test_level5_plan_with_advisor_check(self):
        data = json.loads(EXAMPLE.read_text())
        lines = answer(data, "implement.design", 5, coordinator="claude")
        steps = [fields["step"] for _, _, fields in runnable(lines)]
        self.assertTrue(steps[0].startswith("plan."))
        phases = [step.split(".")[0] for step in steps]
        self.assertEqual(phases, sorted(phases, key=["plan", "check", "run"].index))
        self.assertIn("check", phases)
        self.assertIn("run", phases)


class Retry(unittest.TestCase):
    """Part D5: the sequence, its origin and its outcomes."""

    def first(self, data, row, level, **kwargs):
        return answer(data, row, level, **kwargs)

    def retry(self, data, row, level, origin_value, step, install, model, effort, **kwargs):
        return answer(data, row, level, retry_from=(origin_value, step, install, model, effort), **kwargs)

    def test_effort_steps_then_model_step_then_next_candidate(self):
        data = base()
        ctx, _ = ctx_of(data)
        phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, "implement.fix", 3, None, False))
        seq = [(s[0], s[1].install or s[1].pool, s[2], s[3], s[4]) for s in
               dm.sequence(ctx, "implement.fix", 3, "run", phases["run"])]
        self.assertEqual(seq[:4], [("run.c1.m0.e0", "claude", "claude-sonnet-5-5", "medium", False),
                                   ("run.c1.m0.e1", "claude", "claude-sonnet-5-5", "high", False),
                                   ("run.c1.m0.e2", "claude", "claude-sonnet-5-5", "xhigh", False),
                                   ("run.c1.m1.e0", "claude", "claude-opus-5-5", "medium", True)])
        self.assertEqual(seq[4][:4], ("run.c2.m0.e0", "codex", "gpt-6.2-sol", "medium"))
        self.assertNotIn("max", [s[3] for s in seq])
        lines = self.first(data, "implement.fix", 3)
        again = self.retry(data, "implement.fix", 3, origin(lines), "run.c1.m0.e0", "claude", "claude-sonnet-5-5",
                           "medium")
        found = runnable(again)
        self.assertEqual(found[0][:2], ("claude", "claude-sonnet-5-5"))
        self.assertEqual((found[0][2]["effort"], found[0][2]["step"]), ("high", "run.c1.m0.e1"))
        tier = self.retry(data, "implement.fix", 3, origin(lines), "run.c1.m0.e2", "claude", "claude-sonnet-5-5",
                          "xhigh")
        self.assertIn("needs-yes", runnable(tier)[0][2]["flags"])

    def test_capped_volume_shape(self):
        data = base()
        data["rows"]["implement.mechanical"] = {"1-4": [C("claude", "claude-sonnet-5-5", "medium"),
                                                        C("codex", "gpt-6.1-terra", "low")],
                                                "5": copy.deepcopy(data["rows"]["implement.fix"]["5"])}
        lines = self.first(data, "implement.mechanical", 2)
        again = runnable(self.retry(data, "implement.mechanical", 2, origin(lines), "run.c1.m0.e0", "claude",
                                    "claude-sonnet-5-5", "medium"))
        self.assertEqual((again[0][1], again[0][2]["effort"], again[0][2]["step"]),
                         ("claude-opus-5-5", "medium", "run.c1.m1.e0"))
        self.assertIn("volume", again[0][2]["flags"])
        ctx, _ = ctx_of(data)
        phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, "implement.mechanical", 2, None, False))
        efforts = [s[3] for s in dm.sequence(ctx, "implement.mechanical", 2, "run", phases["run"])]
        self.assertTrue(set(efforts) <= {"low", "medium"})

    def test_exhausted_and_no_eligible(self):
        data = base()
        data["rows"]["mechanical"] = {"1-4": [C("codex", "gpt-6.1-terra", "low"), C("claude", "claude-haiku-5-5", "low")]}
        lines = self.first(data, "mechanical", 2)
        last = self.retry(data, "mechanical", 2, origin(lines), "run.c2.m0.e0", "claude", "claude-haiku-5-5", "low")
        self.assertEqual(last[1:], ["retry exhausted"])
        blocked = self.retry(data, "mechanical", 2, origin(lines), "run.c1.m0.e0", "codex", "gpt-6.1-terra", "low",
                             outs=[("claude", "claude-haiku-5-5", "login")])
        self.assertEqual(blocked[1:], ["no eligible candidate", "drop claude: failed at dispatch (login)"])

    def test_origin_changed_builds_fresh_without_the_failed_tuple(self):
        data = base()
        stale = self.retry(data, "implement.fix", 3, "implement.fix:3:000000000000", "run.c1.m0.e0", "claude",
                           "claude-sonnet-5-5", "medium")
        self.assertEqual(stale[1], "retry origin changed")
        found = runnable(stale)
        self.assertEqual((found[0][0], found[0][1], found[0][2]["effort"]), ("claude", "claude-sonnet-5-5", "high"))
        self.assertIn("retry-fresh", found[0][2]["why"])
        lines = self.first(data, "implement.fix", 3)
        edited = base()
        edited["rows"]["implement.fix"]["1-4"][1]["effort"] = "low"
        moved = self.retry(edited, "implement.fix", 3, origin(lines), "run.c1.m0.e0", "claude", "claude-sonnet-5-5",
                           "medium")
        self.assertEqual(moved[1], "retry origin changed")
        wrong_tuple = self.retry(data, "implement.fix", 3, origin(lines), "run.c1.m0.e0", "claude", "claude-opus-5-5",
                                 "medium")
        self.assertEqual(wrong_tuple[1], "retry origin changed")

    def test_origin_depends_on_every_routing_input(self):
        data = base()
        plain = origin(self.first(data, "implement.fix", 3))
        self.assertEqual(plain, origin(self.first(data, "implement.fix", 3)))
        self.assertTrue(plain.startswith("implement.fix:3:"))
        others = {origin(self.first(data, "implement.fix", 4)), origin(self.first(data, "implement.fix", 3, ui=True)),
                  origin(self.first(data, "implement.fix", 3, work_type="frontend")),
                  origin(self.first(data, "implement.fix", 3, coordinator="codex")),
                  origin(self.first(data, "implement.fix", 3, lease_hosts={"codex"})),
                  origin(self.first(data, "implement.fix", 3, named="codex")),
                  origin(self.first(data, "implement.fix", 3, authors={"claude": None})),
                  origin(self.first(data, "implement.fix", 3, third=True))}
        edited = base()
        edited["rows"]["implement.fix"]["1-4"][1]["effort"] = "low"
        others.add(origin(self.first(edited, "implement.fix", 3)))
        self.assertNotIn(plain, others)
        self.assertEqual(len(others), 9)
        quota = origin(self.first(data, "implement.fix", 3, lines=[reading("claude", "default", five=3)]))
        self.assertEqual(quota, plain)  # quota is not an input

    def test_restart_when_the_phase_is_gone(self):
        data = base()
        lines = self.first(data, "implement.fix", 3)
        gone = self.retry(data, "implement.fix", 3, origin(lines), "plan.c1.m0.e0", "claude", "claude-opus-5-5", "high")
        self.assertEqual(gone[1:], ["retry origin changed; restart"])
        bogus = self.retry(data, "implement.fix", 3, origin(lines), "bogus", "claude", "claude-opus-5-5", "high")
        self.assertEqual(bogus[1:], ["retry origin changed; restart"])

    def test_repeated_install_never_runs_a_tuple_twice(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"] = [C("claude", "claude-sonnet-5-5", "medium"),
                                                C("claude", "claude-sonnet-5-5", "high"),
                                                C("codex", "gpt-6.2-sol", "medium")]
        ctx, _ = ctx_of(data)
        phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, "implement.fix", 3, None, False))
        seq = dm.sequence(ctx, "implement.fix", 3, "run", phases["run"])
        keys = [(s[1].install, s[2], s[3]) for s in seq]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse(any(s[0].startswith("run.c2.") and s[2] == "claude-sonnet-5-5" for s in seq))

    def test_pool_reorder_never_changes_the_sequence(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"].insert(0, P("codex-accounts", "gpt-6.2-sol", "medium"))
        seqs = []
        for lines in ([], [reading("codex", "default", five=40), reading("codex", "alt", five=95)]):
            ctx, _ = ctx_of(data, lines=lines)
            phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, "implement.fix", 2, None, False))
            seqs.append([(s[0], s[2], s[3]) for s in dm.sequence(ctx, "implement.fix", 2, "run", phases["run"])])
        self.assertEqual(seqs[0], seqs[1])
        tight = [reading("codex", "default", five=40), reading("codex", "alt", five=95)]
        lines = self.first(data, "implement.fix", 2, lines=tight)
        self.assertEqual(runnable(lines)[0][0], "codexalt")
        again = runnable(self.retry(data, "implement.fix", 2, origin(lines), "run.c1.m0.e0", "codexalt", "gpt-6.2-sol",
                                    "medium", lines=tight))
        self.assertEqual((again[0][0], again[0][2]["effort"], again[0][2]["step"]), ("codexalt", "high", "run.c1.m0.e1"))

    def level5(self):
        data = base()
        data["rows"]["plan"] = {"1-4": {"default": True},
                                "5": [C("claude", "claude-opus-5-5", "high"), C("codex", "gpt-6.2-sol", "medium")]}
        data["rows"]["implement.fix"]["5"]["run"] = [C("claude", "claude-opus-5-5", "high"),
                                                     C("codex", "gpt-6.2-astra", "medium")]
        return data

    def test_level5_plan_and_run_retry_in_their_own_phase(self):
        data = self.level5()
        lines = self.first(data, "implement.fix", 5)
        steps = [f["step"] for _, _, f in runnable(lines)]
        self.assertTrue(steps[0].startswith("plan.c1."))
        self.assertIn("run.c1.m0.e0", steps)
        plan = runnable(self.retry(data, "implement.fix", 5, origin(lines), "plan.c1.m0.e0", "claude",
                                   "claude-opus-5-5", "high"))
        self.assertTrue(plan[0][2]["step"].startswith("plan."))
        run = runnable(self.retry(data, "implement.fix", 5, origin(lines), "run.c1.m0.e0", "claude",
                                  "claude-opus-5-5", "high"))
        self.assertTrue(run[0][2]["step"].startswith("run."))
        self.assertEqual((run[0][1], run[0][2]["effort"]), ("claude-opus-5-5", "xhigh"))

    def test_stale_execution_cursor_never_returns_a_planner(self):
        data = self.level5()
        stale = self.retry(data, "implement.fix", 5, "implement.fix:5:000000000000", "run.c1.m0.e0", "claude",
                           "claude-opus-5-5", "high")
        self.assertEqual(stale[1], "retry origin changed")
        found = runnable(stale)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0][2]["step"].startswith("run."))
        self.assertNotEqual((found[0][0], found[0][1], found[0][2]["effort"]), ("claude", "claude-opus-5-5", "high"))
        lower = base()
        lower["rows"]["implement.fix"]["5"] = {"plan": True, "run": [C("claude", "claude-opus-5-5", "high"),
                                                                     C("codex", "gpt-6.2-sol", "medium")]}
        lower["rows"]["implement.fix"]["1-4"] = [C("claude", "claude-opus-5-5", "high"),
                                                 C("codex", "gpt-6.2-sol", "medium")]
        gone = self.retry(lower, "implement.fix", 4, "implement.fix:4:000000000000", "plan.c1.m0.e0", "claude",
                          "claude-opus-5-5", "high")
        self.assertEqual(gone[1:], ["retry origin changed; restart"])

    def test_choose_mode_retry_after_sol_medium(self):
        data = base()
        data["rows"]["advisor.choose"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium"),
                                                  C("antigravity", "gemini-4-neon", "medium")]}
        lines = self.first(data, "advisor.choose", 4, coordinator="claude")
        self.assertEqual(tuples(lines)[0], ("codex", "gpt-6.2-sol", "medium"))
        nxt = tuples(self.retry(data, "advisor.choose", 4, origin(lines), "run.c1.m0.e0", "codex", "gpt-6.2-sol",
                                "medium", coordinator="claude"))
        # The next distinct eligible tuple: Sol's effort steps normalize back to Sol at `medium` and are skipped, so
        # the model step on the same install comes next (never Sol at `high`, never Sol at `medium` again).
        self.assertEqual(nxt, [("codex", "gpt-6.3-astra", "medium")])
        # Codex serves only Sol here, so no model step exists; the file states no other row, because every model a
        # row names must be served (a stated Astra or Terra would make the file invalid).
        only = base()
        only["installs"] = {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]}}
        only["pools"] = {}
        only["rows"] = {"advisor.choose": {"1-5": [C("codex", "gpt-6.2-sol", "medium"),
                                                   C("codex", "gpt-6.2-sol", "high")]}}
        text = machine(allowed={"Claude Code": "claude-*", "Codex": "gpt-6.2-sol", "Antigravity": "gemini-*",
                                "ZCode": "unverified"}, present=("claude", "codex")) + reach()
        first = self.first(only, "advisor.choose", 4, text=text, coordinator="claude")
        self.assertEqual(tuples(first), [("codex", "gpt-6.2-sol", "medium")])
        done = self.retry(only, "advisor.choose", 4, origin(first), "run.c1.m0.e0", "codex", "gpt-6.2-sol", "medium",
                          text=text, coordinator="claude")
        self.assertEqual(done[1:], ["retry exhausted"])

    def test_mechanical_row_is_never_escalated(self):
        data = base()
        data["rows"]["mechanical"] = {"1-4": [C("codex", "gpt-6.1-terra", "low"), C("claude", "claude-haiku-5-5", "low")]}
        ctx, _ = ctx_of(data)
        phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, "mechanical", 3, None, False))
        seq = dm.sequence(ctx, "mechanical", 3, "run", phases["run"])
        self.assertEqual([(s[0], s[3]) for s in seq], [("run.c1.m0.e0", "low"), ("run.c2.m0.e0", "low")])

    def test_legacy_state_keeps_the_single_effort_step(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5"])
        source = dm.source_state(text, None, TODAY)
        ctx = dm.Context(text, None, source.state)
        lines = dm.resolve_lines(ctx, source, "implement.feature", 3, retry_from=("x", "run.c1.m0.e0", "claude",
                                                                                 "claude-sonnet-5-6", "medium"))
        self.assertEqual(tuples(lines)[0], ("claude", "claude-sonnet-5-6", "high"))
        baseline = rc.choice("claude", None, "implement", 3, None, True)
        self.assertEqual(baseline[:2], ("claude-sonnet-5-6", "high"))


class OutAtDispatch(unittest.TestCase):
    """Part D5, candidate out at dispatch: the exclusion survives a later resolve through the caller's list."""

    def test_failed_dispatch_exclusions(self):
        data = base()
        data["rows"]["review.code"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium"),
                                               C("antigravity", "gemini-4-neon", "medium"),
                                               C("claude", "claude-opus-5-5", "medium")]}
        first = tuples(answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"}))
        self.assertEqual(first[0], ("codex", "gpt-6.2-sol", "medium"))
        again = answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"},
                       outs=[("codex", "gpt-6.2-sol", "sandbox")])
        self.assertIn("drop codex: failed at dispatch (sandbox)", again)
        self.assertEqual(tuples(again)[0][0], "antigravity")
        later = answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"},
                       outs=[("codex", "gpt-6.2-sol", "sandbox"), ("antigravity", "gemini-4-neon", "unreachable")])
        self.assertIn("drop antigravity: failed at dispatch (unreachable)", later)
        self.assertIn("drop claude: author family", later)
        self.assertEqual(tuples(later), [])
        self.assertFalse(any("needs-yes" in line for line in again))

    def test_a_quota_verdict_is_no_exclusion(self):
        install = "codex:gpt-6.2-sol"
        for value in (f"reading:{install}", f"dispatch:{install}", f"dispatch:{install}:login", f"failed:{install}",
                      f"failed:{install}:quota", f"failed:{install}:rate-limit", f"failed:{install}:refused",
                      f"failed:{install}:other"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()) as error, \
                    self.assertRaises(SystemExit) as refused:
                dm.main(["resolve", "--row", "review.code", "--level", "2", "--out", value], today=TODAY)
            self.assertEqual(refused.exception.code, 2)
            last = error.getvalue().splitlines()[-1]
            self.assertIn("failed:<install>:<model>:<cause>", last)
            self.assertIn("without --out", last)
        for cause in dm.FAILED_CAUSES:
            self.assertEqual(dm.parse_out(f"failed:{install}:{cause}"), ("codex", "gpt-6.2-sol", cause))

    def test_higher_tier_next_candidate_needs_yes_outside_a_lease(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"] = [C("codex", "gpt-6.2-sol", "medium"),
                                                C("claude", "claude-opus-5-5", "medium")]
        found = runnable(answer(data, "implement.fix", 3, outs=[("codex", "gpt-6.2-sol", "launch")]))
        self.assertIn("needs-yes", found[0][2]["flags"])
        leased = runnable(answer(data, "implement.fix", 3, outs=[("codex", "gpt-6.2-sol", "launch")],
                                 lease_hosts={"claude", "codex"}))
        self.assertNotIn("needs-yes", leased[0][2]["flags"])


class Families(unittest.TestCase):
    """Part E8 fields on resolved candidates."""

    def test_review_keeps_a_no_limits_ordinary_role_holder_first(self):
        data = base()
        data["rows"]["review.docs"] = {"1-5": [C("claude", "claude-sonnet-5-5", "medium"),
                                              C("codex", "gpt-6.2-sol", "medium")]}
        no_limits = "Quota claude/default: no plan limits (no reading)"
        for left, expected in ((80, "claude"), (0, "claude")):
            with self.subTest(left=left):
                ctx, source = ctx_of(data, authors={"antigravity": None},
                                     lines=[no_limits, reading("codex", "default", five=left)])
                cell = dm.independent_review(ctx, source, "review.docs", 2)
                self.assertEqual(cell.entry.install, expected)

    def test_review_uses_configured_quota_labels_before_dropping_a_matrix_cell(self):
        data = base()
        own = [C("claude", "claude-opus-5-5", "medium")]
        data["rows"]["review.code"] = {"1-2": own, "3": [C("antigravity", "gemini-4-neon", "medium")], "4-5": own}
        for labels, donor in (({"default"}, None), ({"default", "alt"}, "antigravity")):
            ctx, source = ctx_of(data, authors={"claude": None}, configured={"antigravity": labels},
                                 lines=[reading("antigravity", "default", five=0, pool="gemini")])
            cell = dm.independent_review(ctx, source, "review.code", 2)
            self.assertEqual(cell.entry.install if cell else None, donor)

    def test_borrowed_review_uses_only_independent_models_in_the_matrix_row(self):
        data = base()
        own = [C("claude", "claude-opus-5-5", "medium")]
        data["rows"]["review.code"] = {"1-2": own, "3": [C("antigravity", "claude-opus-5-5", "medium")],
                                      "4": [C("codexalt", "gpt-6.2-sol", "high")], "5": own}
        for lines, expected in (([], ("codexalt", "gpt-6.2-sol", "high")), ([reading("codex", "alt", five=0)], None)):
            with self.subTest(depleted=bool(lines)):
                ctx, source = ctx_of(data, authors={"claude": None}, lines=lines)
                self.assertEqual(source.state, "matrix")
                cell = dm.independent_review(ctx, source, "review.code", 2)
                self.assertEqual(cell.entry.tuple() if cell else None, expected)
                if cell:
                    self.assertEqual((cell.requested, cell.selected), (2, 4))

    def test_borrowed_row_keeps_confirmed_fallback_order(self):
        data = base()
        own = [C("claude", "claude-sonnet-5-5", "low")]
        first = C("codex", "gpt-6.2-sol", "medium")
        alt = C("codexalt", "gpt-6.2-sol", "medium")
        agy = C("antigravity", "gemini-4-carbon", "medium")
        for donor_row, install in (([first, agy, alt], "antigravity"), ([first, alt, agy], "codexalt")):
            with self.subTest(install=install):
                data["rows"]["review.code"] = {"1-2": own, "3": donor_row, "4-5": own}
                ctx, source = ctx_of(data, authors={"claude": None}, lines=[reading("codex", "default", five=0)])
                cell = dm.independent_review(ctx, source, "review.code", 2)
                self.assertEqual((cell.requested, cell.selected, cell.entry.install), (2, 3, install))

    def test_fields_and_review_independence(self):
        data = json.loads(EXAMPLE.read_text())
        lines = answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"})
        found = runnable(lines)
        self.assertEqual([(i, f["quota"], f["family"], f["transport"], f["pin"]) for i, _, f in found],
                         [("codex", "codex", "codex", "headless", "explicit"),
                          ("antigravity", "antigravity", "antigravity", "headless", "explicit")])
        self.assertIn("drop claude: author family", lines)

    def test_first_explicit_pin_of_a_higher_model_keeps_a_same_family_review(self):
        data = json.loads(EXAMPLE.read_text())
        lines = answer(data, "review.code", 4, authors={"claude": "claude-sonnet-5-5", "codex": "gpt-6.2-sol"})
        self.assertEqual([i for i, _, _ in runnable(lines)], ["codex", "antigravity", "claude"])
        unknown = answer(data, "review.code", 4, authors={"codex": None})
        self.assertIn("drop codex: author family", unknown)

    def test_an_owner_marked_default_is_the_only_default_pin(self):
        # Decision 46 keeps only the level-5 Codex code-review default marked as an explicit pin.
        self.assertEqual(dm.D["review_pins"], {"code-review": {"codex": {"5": "gpt-6.3-astra"}}})
        for kind, families in dm.D["review_pins"].items():
            for family, levels in families.items():
                for level, model in levels.items():
                    self.assertEqual(dm.D["kinds"][kind][family][int(level) - 1][0], model)
        data = base()
        for row in ("review.code", "review.security", "review.ui", "review.docs"):
            for level in (4, 5):
                with self.subTest(row=row, level=level):
                    pins = {i: f["pin"] for i, _, f in runnable(answer(data, row, level))}
                    marked = level == 5 and row == "review.code"
                    self.assertEqual(pins.get("codex", pins.get("codex-accounts")), "explicit" if marked else "default")
                    self.assertEqual({i: p for i, p in pins.items() if not i.startswith("codex")},
                                     {"claude": "default", "antigravity": "default"})
        kept = answer(data, "review.code", 5, authors={"codex": "gpt-6.2-sol"})
        self.assertNotIn("drop codex: author family", kept)
        dropped = answer(data, "review.code", 4, authors={"codex": "gpt-6.1-terra"})
        self.assertIn("drop codex: author family", dropped)

    def test_saved_default_pin_uses_the_owner_mark_for_the_same_cell(self):
        for selector in ({"install": "codex"}, {"pool": "codex-accounts"}):
            for row, level, model, expected in (
                ("review.code", 5, "gpt-6.3-astra", "explicit"),
                ("review.code", 4, "gpt-6.3-astra", "default"),
                ("review.code", 5, "gpt-6.2-sol", "default"),
                ("review.security", 5, "gpt-6.3-astra", "default"),
            ):
                with self.subTest(selector=selector, row=row, level=level, model=model):
                    data = base()
                    data["rows"][row] = {"1-5": [dict(selector, model=model, effort="medium", pin="default")]}
                    self.assertEqual({fields["pin"] for _, _, fields in runnable(answer(data, row, level))},
                                     {expected})

    def test_gateway_review_never_counts(self):
        data = base()
        data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": ["claude-opus-5-5"]}
        data["rows"]["review.code"] = {"1-5": [C("claudegw", "claude-opus-5-5", "medium"),
                                               C("codex", "gpt-6.2-sol", "medium")]}
        lines = answer(data, "review.code", 3, authors={"claude": "claude-sonnet-5-5"})
        self.assertIn("drop claudegw: family unknown", lines)
        bare = runnable(answer(data, "review.code", 3))
        self.assertEqual((bare[0][0], bare[0][2]["family"]), ("claudegw", "unknown"))
        self.assertNotIn("claudegw", [i for i, _, _ in runnable(answer(data, "implement.fix", 3))])

    def test_antigravity_serving_claude_counts_as_claude(self):
        data = base()
        data["rows"]["review.code"] = {"1-5": [C("antigravity", "claude-opus-5-5", "medium"),
                                               C("codex", "gpt-6.2-sol", "medium")]}
        found = runnable(answer(data, "review.code", 3))
        self.assertEqual((found[0][2]["quota"], found[0][2]["family"]), ("antigravity", "claude"))
        lines = answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"})
        self.assertIn("drop antigravity: author family", lines)


class ThinRows(unittest.TestCase):
    """Part E10: a list below two candidates is a warning, not a refusal."""

    def test_thin_rows_are_reported(self):
        data = base()
        data["rows"]["review.docs"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium")]}
        _, thin = dm.check(raw(data), BARE, TODAY)
        self.assertIn("review.docs 1-5", thin)
        self.assertEqual(source_of(data).state, "matrix")

    def test_a_then_slot_counts_as_two(self):
        data = base()
        data["rows"]["review.ui"] = {"1-5": [C("antigravity", "gemini-4-neon", "medium"),
                                             C("antigravity", "gemini-4-carbon", "medium", when="then")]}
        _, thin = dm.check(raw(data), BARE, TODAY)
        self.assertNotIn("review.ui 1-5", thin)


def run_main(argv, text, data=None, quota=()):
    out = io.StringIO()
    file = (None, False) if data is None else (raw(data) if isinstance(data, dict) else data, False)
    with mock.patch.object(dm, "host_text", return_value=text), mock.patch.object(dm, "read_file", return_value=file), \
            mock.patch.object(dm, "quota_lines", return_value=list(quota)), \
            mock.patch.object(dm, "ledger_counts", return_value={}), contextlib.redirect_stdout(out):
        code = dm.main(argv, today=TODAY)
    return code, out.getvalue().splitlines()


class Commands(unittest.TestCase):
    """Part G1's commands answer their typed kinds; the module runs no program and opens no socket."""

    def test_check(self):
        self.assertEqual(run_main(["check"], BARE), (0, ["check source=none: no matrix file"]))
        data = base()
        data["rows"]["review.docs"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium")]}
        code, lines = run_main(["check"], BARE, data)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "check ok source=matrix")
        self.assertIn("thin row review.docs 1-5", lines)
        data["extra"] = 1
        self.assertEqual(run_main(["check"], BARE, data), (1, ["matrix invalid: unknown key"]))

    def test_resolve_summary_show_configured_potential_rank(self):
        data = json.loads(EXAMPLE.read_text())
        code, lines = run_main(["resolve", "--row", "implement.fix", "--level", "4"], BARE, data)
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("runnable source=matrix origin=implement.fix:4:"))
        self.assertEqual(tuples(lines), [("claude", "claude-opus-5-5", "high"), ("codex", "gpt-6.2-astra", "medium")])
        self.assertEqual(run_main(["resolve", "--row", "implement.fix"], BARE, data)[0], 2)
        code, lines = run_main(["summary"], BARE, data)
        self.assertEqual(lines[0], "source=matrix")
        self.assertIn("families claude,codex,antigravity", lines)
        self.assertIn("first review.ui antigravity,antigravity,antigravity,antigravity,antigravity", lines)
        self.assertIn("thin 0", lines)
        code, lines = run_main(["show"], BARE, data)
        self.assertIn("| review.docs | 3 | codex gpt-6.2-sol medium > claude claude-sonnet-5-5 medium |", lines)
        self.assertIn("| judge | all | host-managed |", lines)
        code, lines = run_main(["configured", "--row", "review.ui", "--level", "2"], BARE, data)
        self.assertEqual(lines[0], "configured source=matrix")
        self.assertEqual(tuples(lines), [("antigravity", "gemini-4-neon-high", "high"), ("codex", "gpt-6.2-sol", "medium"),
                                         ("claude", "claude-opus-5-5", "medium")])
        code, lines = run_main(["configured", "--models"], BARE, data)
        self.assertIn("gpt-6.2-astra", lines)
        self.assertIn("claude-fable-5-2", lines)  # a retry's model step
        code, lines = run_main(["potential", "--row", "review.ui"], BARE, data)
        self.assertIn("antigravity pool=- model=gemini-4-neon-high quota=antigravity", lines)
        self.assertIn("codex pool=- model=gpt-6.2-sol quota=codex", lines)  # the code route
        code, lines = run_main(["rank", "--row", "implement.fix", "--level", "4", "--install", "codex", "--model",
                                "gpt-6.2-astra", "--effort", "medium"], BARE, data)
        self.assertEqual(lines, ["rank source=matrix 2"])
        code, lines = run_main(["rank", "--row", "implement.fix", "--level", "4", "--install", "codex", "--model",
                                "gpt-6.2-sol", "--effort", "medium"], BARE, data)
        self.assertEqual(lines, ["rank source=matrix 0 model not listed for codex"])

    def test_legacy_state_commands(self):
        text = host(["claude: levels 1-5", "codex: levels 1-4; roles code-review"])
        code, lines = run_main(["summary"], text)
        self.assertEqual(lines[0], "source=legacy")
        code, lines = run_main(["rank", "--row", "implement.feature", "--level", "3", "--install", "codex",
                                "--model", "gpt-6.2-sol", "--effort", "medium"], text)
        self.assertEqual(lines, ["rank source=legacy 2"])
        code, lines = run_main(["potential", "--row", "review.code"], text)
        self.assertIn("codex pool=- model=gpt-6.2-sol quota=codex", lines)

    def test_named_must_be_a_recorded_install(self):
        text = host(["claude: levels 1-5", "codexalt: levels 1-5"], present=("claude", "codex"))
        for named in ("codexalt", "codex"):
            code, lines = run_main(["resolve", "--row", "advisor", "--level", "3", "--named", named], text)
            self.assertEqual(code, 0, (named, lines))
        self.assertEqual(run_main(["resolve", "--row", "advisor", "--level", "3", "--named", "codexbeta"], text),
                         (2, ["--named names an install this machine has not recorded"]))

    def test_no_program_and_no_network(self):
        source = (ROOT / "scripts/decision_matrix.py").read_text()
        for word in ("subprocess", "socket", "urllib", "http.client", "os.system", "os.environ"):
            self.assertNotIn(word, source)

    def test_copies_match(self):
        for name in ("decision_matrix.py", "matrix_defaults.json"):
            first = (ROOT / "scripts" / name).read_bytes()
            for folder in ("skills/delegate/scripts", "skills/review-gate/scripts"):
                self.assertEqual((ROOT / folder / name).read_bytes(), first, f"{folder}/{name}")


class Cursors(unittest.TestCase):
    """Part D5: every printed step id is the tuple's place in the one sequence S, so a cursor the resolver printed is
    found again on unchanged inputs, and the next answer is S's next step (review rework, code finding 3)."""

    def walk(self, data, row, level, **kwargs):
        ctx, _ = ctx_of(data, **kwargs)
        phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, row, level, None, False))
        return [(s[0], s[1], s[2], s[3]) for s in dm.sequence(ctx, row, level, "run", phases["run"])]

    def test_repeated_install_steps_come_from_the_sequence(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"] = [C("claude", "claude-sonnet-5-5", "medium"),
                                                C("claude", "claude-sonnet-5-5", "high"),
                                                C("codex", "gpt-6.2-sol", "medium")]
        lines = answer(data, "implement.fix", 3)
        found = [(i, m, f["effort"], f["step"]) for i, m, f in runnable(lines)]
        self.assertEqual(found, [("claude", "claude-sonnet-5-5", "medium", "run.c1.m0.e0"),
                                 ("claude", "claude-sonnet-5-5", "high", "run.c1.m0.e1"),
                                 ("codex", "gpt-6.2-sol", "medium", "run.c3.m0.e0")])
        steps = self.walk(data, "implement.fix", 3)
        ids = [s[0] for s in steps]
        for install, model, effort, step in found:
            again = self.retry(data, "implement.fix", 3, origin(lines), step, install, model, effort)
            self.assertNotIn("retry origin changed", again)
            nxt = steps[ids.index(step) + 1]
            self.assertEqual(tuples(again), [(nxt[1].install, nxt[2], nxt[3])], (step, again))
            self.assertEqual(runnable(again)[0][2]["step"], nxt[0])

    @staticmethod
    def retry(data, row, level, origin_value, step, install, model, effort, **kwargs):
        return answer(data, row, level, retry_from=(origin_value, step, install, model, effort), **kwargs)

    def test_pool_candidate_takes_its_model_step_on_the_member(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"] = [P("codex-accounts", "gpt-6.2-sol", "medium"),
                                                C("claude", "claude-sonnet-5-5", "medium")]
        steps = self.walk(data, "implement.fix", 3)
        pool = [(s[0], s[2], s[3]) for s in steps if s[1].pool == "codex-accounts"]
        self.assertEqual(pool[-1], ("run.c1.m1.e0", "gpt-6.3-astra", "medium"))
        tight = [reading("codex", "default", five=40), reading("codex", "alt", five=95)]
        lines = answer(data, "implement.fix", 3, lines=tight)
        self.assertEqual(runnable(lines)[0][0], "codexalt")
        last_effort = pool[-2]
        again = self.retry(data, "implement.fix", 3, origin(lines), last_effort[0], "codexalt", "gpt-6.2-sol",
                           last_effort[2], lines=tight)
        self.assertEqual(tuples(again), [("codexalt", "gpt-6.3-astra", "medium")])
        self.assertEqual(runnable(again)[0][2]["step"], "run.c1.m1.e0")

    def test_choose_mode_retry_names_the_next_tuple(self):
        data = base()
        data["rows"]["advisor.choose"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium"),
                                                  C("antigravity", "gemini-4-neon", "medium")]}
        lines = answer(data, "advisor.choose", 4, coordinator="claude")
        self.assertEqual(tuples(lines)[0], ("codex", "gpt-6.2-sol", "medium"))
        nxt = self.retry(data, "advisor.choose", 4, origin(lines), "run.c1.m0.e0", "codex", "gpt-6.2-sol", "medium",
                         coordinator="claude")
        self.assertEqual(tuples(nxt), [("codex", "gpt-6.3-astra", "medium")])
        self.assertEqual(runnable(nxt)[0][2]["step"], "run.c1.m1.e0")
        then = self.retry(data, "advisor.choose", 4, origin(lines), "run.c1.m1.e0", "codex", "gpt-6.3-astra",
                          "medium", coordinator="claude")
        self.assertEqual(tuples(then), [("antigravity", "gemini-4-neon-medium", "medium")])


class CommitteeSeats(unittest.TestCase):
    """Part E3a: one other seat, the first candidate that passes the filters; a third of a family neither seated
    member has (review rework, code finding 5)."""

    def test_only_the_first_eligible_other_is_seated(self):
        data = json.loads(EXAMPLE.read_text())
        data["rows"]["committee"]["all"]["third"] = [C("codex", "gpt-6.2-sol", "medium"),
                                                     C("antigravity", "gemini-4-neon", "medium")]
        lines = answer(data, "committee", 3, coordinator="claude", third=True)
        seats = [(i, f["seat"]) for i, _, f in runnable(lines)]
        self.assertEqual(seats, [("claude", "coordinator"), ("codex", "other"), ("antigravity", "third")])
        plain = answer(data, "committee", 3, coordinator="claude")
        self.assertEqual([(i, f["seat"]) for i, _, f in runnable(plain)], [("claude", "coordinator"),
                                                                           ("codex", "other")])

    def test_the_next_candidate_takes_a_filtered_seat(self):
        data = json.loads(EXAMPLE.read_text())
        lines = answer(data, "committee", 3, coordinator="claude", outs=[("codex", "gpt-6.2-astra", "launch")])
        self.assertEqual([(i, f["seat"]) for i, _, f in runnable(lines)], [("claude", "coordinator"),
                                                                           ("antigravity", "other")])
        self.assertIn("drop codex: failed at dispatch (launch)", lines)


class OverrideRules(unittest.TestCase):
    """Part E2a: the approved project settings reader carries a `decision-matrix` object, which the resolver checks
    against the user's own matrix (end to end in `tests/test_matrix_writer.py`)."""

    def test_override_classes(self):
        data = base()
        own = data["rows"]["implement.fix"]["1-4"]
        dm.check_override(data, {"rows": {"implement.fix": {"1-4": list(reversed(own))}}}, BARE)
        with self.assertRaises(dm.Refused) as caught:
            dm.check_override(data, {"rows": {"review.code": {"1-5": own}}}, BARE)
        self.assertEqual(caught.exception.args[0], "forbidden row")
        with self.assertRaises(dm.Refused) as caught:
            dm.check_override(data, {"rows": {"implement.fix": {"1-4": own + [C("antigravity", "gemini-4-neon",
                                                                                 "medium")]}}}, BARE)
        self.assertEqual(caught.exception.args[0], "added candidate")
        with self.assertRaises(dm.Refused) as caught:
            dm.check_override(data, {"rows": {}, "extra": 1}, BARE)
        self.assertEqual(caught.exception.args[0], "bad override")

    def test_a_level5_reorder_keeps_the_plan_phase(self):
        data = base()
        override = {"rows": {"implement.fix": {"5": list(reversed(data["rows"]["implement.fix"]["5"]["run"]))}}}
        dm.check_override(data, override, BARE)
        ctx, _ = ctx_of(data)
        ctx.override = override
        phases = dm.configured_phases(ctx, "implement.fix", 5, None, False)
        self.assertEqual([p for p, _, _ in phases], ["plan", "run"])
        self.assertEqual([c.pool or c.install for c in phases[1][1]], ["codex-accounts", "claude"])

    def test_the_approved_reader_carries_an_override_object_only(self):
        import project_store
        settings = json.dumps({"version": 1, "ledger": "x", "decision-matrix": {"rows": {}, "extra": 1}}).encode()
        self.assertEqual(project_store.parse_settings(settings)["decision-matrix"], {"rows": {}, "extra": 1})
        with self.assertRaises(ValueError):
            project_store.parse_settings(json.dumps({"version": 1, "decision-matrix": "rows"}).encode())


class LiveQuota(unittest.TestCase):
    """Both routers decide on the replies their own command received, never on stored state or an earlier run."""
    GEMINI = "gemini-4-neon"

    def setUp(self):
        import data_root as dr
        import review_route
        import route_pick

        folder = self.enterContext(tempfile.TemporaryDirectory())
        # FNL_WORKTREE_CLEAN=manual keeps start from spawning a detached cleaner that races the temporary home.
        self.enterContext(mock.patch.object(os, "environ", {"FNL_WORKTREE_CLEAN": "manual"}))
        self.home = account(self, Path(folder))
        self.now = datetime.now(timezone.utc)
        self.dr, self.review, self.pick, self.qp = dr, review_route, route_pick, dm.quota_probe
        self.enterContext(mock.patch.object(self.pick, "repository", return_value=None))
        self.enterContext(mock.patch.object(self.review, "author_evidence", return_value=({"claude"}, {})))
        self.host()
        data = base()
        data["rows"]["review.code"] = {"1-5": [C("antigravity", self.GEMINI, "medium"),
                                               C("codexalt", "gpt-6.2-sol", "medium")]}
        dr.write_data("decision-matrix.json", raw(data))
        self.fresh = quota_fixture.use(self, self.home)
        self.good = {agent: quota_fixture.groups(agent.split("/")[0], five=.9, week=.9)
                     for agent in ("agy/default", "codex/default", "codex/alt", "claude/default")}
        self.replies()

    def host(self, floor=""):
        quota = "\n## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-01\n- Agents: agy, codex, claude\n"
        for agent in ("agy", "codex", "claude"):
            program = str(self.home / agent)
            quota += (f"- Executable {agent}: {program}\n- Resolved {agent}: {program}\n"
                      f"- Resolved digest {agent}: {hashlib.sha256(program.encode()).hexdigest()}\n")
        quota += (f"- Codex home: default: {self.home / '.codex'}\n- Codex home: alt: {self.home / 'alt'}\n"
                  f"- Claude config: default: {self.home / '.claude'}\n{floor}")
        self.dr.write_data("host.md", (BARE + quota).encode())

    def replies(self, **changed):
        quota_fixture.replies(self.home, {**self.good, **{key.replace("_", "/"): value for key, value in changed.items()}})

    def cli(self, router, author=("claude",)):
        self.fresh()
        if router is self.pick:
            argv = ["pick", "--kind", "code-review", "--level", "3"]
            for family in author:
                argv += ["--author", family]
        else:
            argv = ["--base", "a" * 40, "--kind", "code", "--level", "3"]
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as error:
            code = router.main(argv)
        return code, output.getvalue().splitlines(), error.getvalue()

    def finish(self, agent, model, outcome, *, install=None, **extra):
        rows = [{"event": "start", "id": "old", "agent": agent, "model": model, "ts": stamp(self.now - timedelta(minutes=9)),
                 **({"install": install} if install else {})},
                {"event": "finish", "id": "old", "outcome": outcome, "ts": stamp(self.now - timedelta(minutes=2)), **extra}]
        self.dr.write_data("ledger.jsonl", "\n".join(map(json.dumps, rows)).encode())

    def old_state(self, *, spent):
        """Every record that earlier versions trusted, each saying the opposite of the live reply."""
        entry = {"measured": stamp(self.now - timedelta(minutes=1)), "source": "agy-usage",
                 "groups": quota_fixture.groups("agy", five=0.0 if spent else 1.0, week=0.0 if spent else 1.0)}
        with self.qp.state_folder(create=True) as folder:
            self.qp.write_json(folder, "quota.json", {"agy": {"default": entry}})
            self.qp.write_json(folder, "backoff.json", {"agy": {"default": {
                "error": "execution" if spent else "", "retry_after": stamp(self.now + timedelta(hours=4))}}})
            self.qp.write_json(folder, "limits.json", {"claude": stamp(self.now - timedelta(minutes=1))} if spent else {})
        self.finish("antigravity", self.GEMINI, "quota" if spent else "accepted")

    def test_the_live_reply_beats_old_state_in_both_directions(self):
        for spent in (True, False):
            self.old_state(spent=spent)
            self.replies(**({} if spent else {"agy_default": quota_fixture.groups("agy", five=.02, week=.9)}))
            for router in (self.pick, self.review):
                with self.subTest(old_state_spent=spent, router=router.__name__):
                    code, lines, error = self.cli(router)
                    self.assertEqual((code, error), (0, ""))
                    self.assertIn("antigravity" if spent else "codexalt", " ".join(lines[0].split()[:4]))
                    if router is self.pick:
                        self.assertEqual("drop antigravity: out of quota" in lines, not spent)
                    self.assertFalse(any("until" in line or "recorded" in line for line in lines))

    def test_a_failed_reading_drops_the_install_with_its_reason(self):
        self.replies(agy_default="timeout")
        for router in (self.pick, self.review):
            with self.subTest(router=router.__name__):
                code, lines, _ = self.cli(router)
                self.assertEqual(code, 0)
                self.assertIn("codexalt", lines[0])
                self.assertIn("drop antigravity: quota unread (timeout)", lines)

    def resolve(self, *argv):
        self.fresh()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(dm.main(["resolve", "--level", "3", "--coordinator", "claude", *argv]), 0)
        return output.getvalue().splitlines()

    def start(self, install, *argv):
        """`ledger.py start` in this process: None, or its refusal."""
        import ledger
        self.fresh()
        args = ledger.build_parser().parse_args([
            "start", "--project", "demo", "--task", "synthetic", "--grade", "medium", "--budget", "40", "--level", "3",
            "--coordinator", "claude", "--install", install, *argv])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                args.func(args)
            except SystemExit as refusal:
                return str(refusal)

    def test_a_reviewer_out_in_an_earlier_resolve_is_offered_when_its_live_reply_shows_quota(self):
        row = ("--row", "review.code", "--authors", "claude=claude-opus-5-5")
        self.replies(agy_default=quota_fixture.groups("agy", five=0, week=.9))
        spent = self.resolve(*row)
        self.assertIn("drop antigravity: out of quota", spent)
        self.assertEqual(runnable(spent)[0][0], "codexalt")
        self.replies()
        self.assertEqual(runnable(self.resolve(*row))[0][0], "antigravity")
        failed = self.resolve(*row, "--out", f"failed:antigravity:{self.GEMINI}:sandbox")
        self.assertIn("drop antigravity: failed at dispatch (sandbox)", failed)
        self.assertEqual(runnable(failed)[0][0], "codexalt")

    def test_a_named_advisor_with_a_recent_block_is_asked_for_quota(self):
        spent = quota_fixture.groups("agy", five=0, week=.9)
        for cause in dm.BLOCK_CAUSES:
            self.finish("antigravity", self.GEMINI, "blocked", blocked_by=cause)
            for row in ("advisor", "advisor.goal", "advisor.choose"):
                for reply, drop in ((self.good["agy/default"], None), (spent, "out of quota"),
                                    ("timeout", "quota unread (timeout)")):
                    with self.subTest(cause=cause, row=row, drop=drop):
                        self.replies(agy_default=reply)
                        quota_fixture.calls(self.home)
                        lines = self.resolve("--row", row, "--named", "antigravity")
                        self.assertIn("agy/default", quota_fixture.calls(self.home))
                        offered = [entry[0] for entry in runnable(lines)]
                        if drop:
                            self.assertNotIn("antigravity", offered)
                            self.assertIn(f"drop antigravity: {drop}", lines)
                        else:
                            self.assertEqual(offered[0], "antigravity")
        refusal = self.start("antigravity", "--kind", "advise", "--agent", "antigravity", "--model",
                             "gemini-4-neon-medium", "--effort", "medium", "--named", "antigravity")
        self.assertIn("antigravity: quota unread (timeout)", refusal)

    def test_a_reset_that_passes_while_a_slower_install_answers_is_a_failed_reading(self):
        week = {f"{agent}_{label}": quota_fixture.groups(agent, week=.9)
                for agent, label in (("codex", "default"), ("codex", "alt"), ("claude", "default"))}
        drop = "antigravity: quota unread (reset passed)"

        def passing():
            return quota_fixture.reset_passes(self.qp, ("agy", "default"), ("codex", "alt"))
        for left in (.9, 0):
            self.replies(**week, agy_default=quota_fixture.groups("agy", five=left, week=.9))
            for router in (self.pick, self.review):
                with self.subTest(left=left, router=router.__name__), passing():
                    code, lines, _ = self.cli(router)
                    self.assertEqual(code, 0)
                    self.assertIn("codexalt", lines[0])
                    self.assertIn(f"drop {drop}", lines)
            with self.subTest(left=left, router="resolve"), passing():
                self.assertIn(f"drop {drop}", self.resolve("--row", "review.code", "--authors", "claude=unknown"))
            with self.subTest(left=left, router="ledger start"), passing():
                self.assertIn(drop, self.start("antigravity", "--kind", "review", "--review-kind", "code", "--agent",
                                               "antigravity", "--author", "claude", "--model", "gemini-4-neon-medium"))

    def test_a_reset_after_the_last_reply_changes_no_later_check(self):
        review = ("--kind", "review", "--review-kind", "code", "--agent", "antigravity", "--author", "claude",
                  "--model", "gemini-4-neon-medium")
        for left, drop in ((.9, None), (0, "antigravity: out of quota")):
            self.replies(agy_default=quota_fixture.groups("agy", five=left, week=.9))
            commands = {"pick": lambda: self.cli(self.pick)[1], "review": lambda: self.cli(self.review)[1],
                        "resolve": lambda: self.resolve("--row", "review.code", "--authors", "claude=unknown")}
            for name, command in commands.items():
                with self.subTest(left=left, router=name), quota_fixture.resets_pass_after_replies(self.qp):
                    lines = command()
                    first = next(line for line in lines if "antigravity" in line or "codexalt" in line)
                    self.assertIn("codexalt" if drop else "antigravity", first)
                    self.assertFalse(any("quota unread" in line for line in lines), lines)
                    if drop and name != "review":
                        self.assertIn(f"drop {drop}", lines)
            with self.subTest(left=left, router="ledger start"), \
                    quota_fixture.resets_pass_after_replies(self.qp):
                refusal = self.start("antigravity", *review)
                self.assertNotIn("quota unread", refusal or "")
                self.assertEqual(refusal is None, drop is None, refusal)

    def test_an_expired_reply_under_one_label_keeps_the_install(self):
        (self.home / "second").mkdir(mode=0o700)
        self.host(f"- Claude config: claude: {self.home / 'second'}\n")
        kept = quota_fixture.groups("claude", week=.9)
        start = ("--kind", "implement", "--shape", "mechanical", "--agent", "claude",
                 "--model", "claude-sonnet-5-6", "--effort", "medium")
        for reply, drop in ((kept, None), ("timeout", "claude: quota unread (reset passed)")):
            self.replies(claude_claude=reply)

            def passing():
                return quota_fixture.reset_passes(self.qp, ("claude", "default"), ("claude", "claude"))
            with self.subTest(drop=drop, router="resolve"), passing():
                lines = self.resolve("--row", "implement.mechanical")
                self.assertEqual("claude" in [entry[0] for entry in runnable(lines)], not drop, lines)
                self.assertEqual(f"drop {drop}" in lines, bool(drop))
            with self.subTest(drop=drop, router="ledger start"), passing():
                refusal = self.start("claude", *start)
                self.assertIn(drop, refusal) if drop else self.assertIsNone(refusal)

    def test_a_review_route_and_a_pick_in_one_process_share_one_reply_per_install(self):
        self.cli(self.review)
        with contextlib.redirect_stdout(io.StringIO()):
            self.pick.main(["pick", "--kind", "code-review", "--level", "3", "--author", "claude"])
        asked = quota_fixture.calls(self.home)
        self.assertIn("agy/default", asked)
        self.assertEqual(len(asked), len(set(asked)))

    def test_the_weekly_floor_applies_to_live_replies(self):
        self.replies(codex_default=quota_fixture.groups("codex", five=.9, week=.15))
        for floor, state in (("", "ok"), ("- Weekly floor: codex/default=20\n", "out")):
            self.host(floor)
            self.fresh()
            lines, _ = dm.live_quota(["codex"])
            self.assertEqual(dm.quota_of(lines, "codex", "gpt-6.2-sol"), state)

    def test_damaged_ledger_lines_never_hide_a_recent_block(self):
        self.finish("codex", "gpt-6.2-sol", "blocked", install="codexalt", blocked_by="login")
        self.assertIn("drop codexalt: recent run blocked (login)", self.cli(self.pick)[1])
        # A real ledger holds a torn line, an id started twice and, within weeks, more than 4 MiB.
        found = self.dr.read_data("ledger.jsonl")
        note = json.dumps({"event": "note", "id": "x" * 1000}).encode()
        self.dr.write_data("ledger.jsonl", b"\n".join([found, b"{broken", b"[]", found.split(b"\n")[0], *[note] * 4300]) + b"\n")
        self.assertIn("drop codexalt: recent run blocked (login)", self.cli(self.pick)[1])
        with mock.patch.object(dm, "LEDGER_LIMIT", 1024), mock.patch.object(self.pick.dm, "LEDGER_LIMIT", 1024):
            self.assertFalse(any("recent run blocked" in line for line in self.cli(self.pick)[1]))


class RetryFirstPin(unittest.TestCase):
    """Part E8, decision B21, on both paths: only the first explicit candidate of a family may keep a same-family
    review, on a retry as on the first dispatch (review rework, security finding 2)."""

    def test_retry_never_keeps_a_later_explicit_same_family_reviewer(self):
        data = base()
        data["installs"]["claudealt"] = {"levels": [1, 5]}
        data["rows"]["review.code"] = {"1-5": [C("claude", "claude-opus-5-5", "medium"),
                                               C("claudealt", "claude-opus-5-5", "medium")]}
        authors = {"claude": "claude-sonnet-5-5"}
        first = answer(data, "review.code", 3, authors=authors)
        self.assertEqual(tuples(first), [("claude", "claude-opus-5-5", "medium")])
        self.assertIn("drop claudealt: author family", first)
        ctx, _ = ctx_of(data, authors=authors)
        phases = dict((p, c) for p, c, _ in dm.configured_phases(ctx, "review.code", 3, None, False))
        steps = dm.sequence(ctx, "review.code", 3, "run", phases["run"])
        last = [s for s in steps if s[1].install == "claude"][-1]
        again = answer(data, "review.code", 3, authors=authors,
                       retry_from=(origin(first), last[0], "claude", last[2], last[3]))
        self.assertEqual(tuples(again), [])
        self.assertIn("drop claudealt: author family", again)


class FinalTuples(unittest.TestCase):
    """Every offered tuple, default, normalized or retried, is one the install serves under the host's confirmed
    models; choose mode counts the model's family against the lease (review rework, security finding 3)."""

    SONNET_ONLY = machine(allowed={"Claude Code": "claude-sonnet-*, claude-haiku-*", "Codex": "gpt-*",
                                   "Antigravity": "gemini-*, claude-*, app, default", "ZCode": "unverified"}) + reach()

    def test_a_default_cell_never_offers_an_unconfirmed_model(self):
        data = base()
        data["rows"]["implement.fix"]["5"]["run"].pop(0)  # no explicit Opus cell: the file stays valid on this host
        lines = answer(data, "implement.feature", 4, text=self.SONNET_ONLY)
        self.assertTrue(lines[0].startswith("runnable source=matrix "), lines)
        self.assertNotIn("claude", [i for i, _, _ in runnable(lines)])
        self.assertIn("drop claude: model not served", lines)
        self.assertEqual(tuples(lines)[0], ("codex", "gpt-6.2-sol", "high"), lines)

    def test_an_explicit_unconfirmed_model_makes_the_matrix_invalid(self):
        lines = answer(base(), "implement.feature", 4, text=self.SONNET_ONLY)
        self.assertEqual(lines, ["runnable source=invalid",
                                 "matrix invalid: model not served; no route, run /setup delegation"])

    def test_choose_never_raises_to_an_unserved_model(self):
        text = machine(allowed={"Claude Code": "claude-*", "Codex": "gpt-6.1-terra, gpt-6.2-astra",
                                "Antigravity": "gemini-*", "ZCode": "unverified"}) + reach()
        data = base()
        data["installs"] = {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]}}
        data["pools"] = {}
        data["rows"] = {"advisor.choose": {"1-5": [C("codex", "gpt-6.1-terra", "medium"),
                                                   C("claude", "claude-opus-5-5", "medium")]}}
        lines = answer(data, "advisor.choose", 2, text=text, coordinator="antigravity")
        self.assertIn("drop codex: below strong", lines)
        self.assertEqual(tuples(lines), [("claude", "claude-opus-5-5", "medium")])

    def test_choose_lease_counts_the_model_family(self):
        data = base()
        data["rows"]["advisor.choose"] = {"1-5": [C("antigravity", "claude-opus-5-5", "medium"),
                                                  C("codex", "gpt-6.2-sol", "medium")]}
        lines = answer(data, "advisor.choose", 3, coordinator="codex", lease_hosts={"antigravity", "codex"})
        self.assertIn("drop antigravity: not in lease hosts", lines)
        both = answer(data, "advisor.choose", 3, coordinator="codex", lease_hosts={"antigravity", "claude"})
        self.assertEqual(tuples(both)[0], ("antigravity", "claude-opus-5-5-medium", "medium"))


class RejectedMatrix(unittest.TestCase):
    """Part E7: after an invalid or newer file, the answer is the legacy reader's routes or an explicit no-route,
    never the strength table (review rework, security finding 4)."""

    def test_unusable_section_is_no_route(self):
        broken = machine() + reach() + section(["claude: levels 6-7"])
        for data, word in ((dict(base(), extra=1), "matrix invalid: unknown key; no route, run /setup delegation"),
                           (dict(base(), schema=2), "matrix written by a newer version; update the plugin")):
            source = dm.source_state(broken, raw(data), TODAY)
            lines = dm.resolve_lines(dm.Context(broken, None, source.state), source, "implement.feature", 3)
            self.assertEqual(lines[1:], [word])

    def test_usable_section_with_no_candidate_is_no_eligible_candidate(self):
        text = host(["claude: levels 1-2", "codex: levels 1-2"])
        for data in (dict(base(), extra=1), dict(base(), schema=2)):
            source = dm.source_state(text, raw(data), TODAY)
            lines = dm.resolve_lines(dm.Context(text, None, source.state), source, "implement.feature", 4)
            self.assertFalse(any("strength table" in line for line in lines))
            self.assertIn("no eligible candidate", lines)
            self.assertIn("drop claude: level 4 outside 1-2", lines)


class Snapshot(unittest.TestCase):
    """One bounded read of real files, and a total set of refusal classes (review rework, security finding 5)."""

    def folder(self):
        import os
        import tempfile
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        fd = os.open(made.name, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        return made.name, fd

    def write(self, where, data, mode=0o600):
        import os
        path = f"{where}/{dm.MATRIX_FILE}"
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, mode)
        return path

    def test_real_files(self):
        import os
        where, fd = self.folder()
        self.assertEqual(dm.read_snapshot(fd), (None, None))
        self.write(where, raw(base()))
        self.assertEqual(dm.read_snapshot(fd), (raw(base()), None))
        self.write(where, b" " * (dm.SIZE_CAP + 1))
        self.assertEqual(dm.read_snapshot(fd), (None, "too large"))
        source = dm.source_state(BARE, None, TODAY, refused="too large")
        self.assertEqual((source.state, source.cls), ("invalid", "too large"))
        self.write(where, raw(base()), mode=0o620)
        self.assertEqual(dm.read_snapshot(fd), (None, "unsafe file"))
        os.remove(f"{where}/{dm.MATRIX_FILE}")
        target = f"{where}/elsewhere.json"
        with open(target, "wb") as handle:
            handle.write(raw(base()))
        os.chmod(target, 0o600)
        os.symlink(target, f"{where}/{dm.MATRIX_FILE}")
        self.assertEqual(dm.read_snapshot(fd), (None, "unsafe file"))

    def test_check_reads_the_file_once(self):
        reader = mock.Mock(return_value=(raw(base()), None))
        out = io.StringIO()
        with mock.patch.object(dm, "host_text", return_value=BARE), mock.patch.object(dm, "read_file", reader), \
                contextlib.redirect_stdout(out):
            self.assertEqual(dm.main(["check"], today=TODAY), 0)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(out.getvalue().splitlines()[0], "check ok source=matrix")

    def test_wrong_value_types_are_one_refusal_class(self):
        odd = ([], {}, 1, None, "x", [[1]], [{}], {"a": []}, True)

        def paths(value, prefix=()):
            yield prefix
            if isinstance(value, dict):
                for key, item in value.items():
                    yield from paths(item, prefix + (key,))
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    yield from paths(item, prefix + (index,))

        def sample():
            data = base()
            data["modifiers"] = {"ui": {"claude": {"from": "claude-sonnet-5-5", "to": "claude-opus-5-5"}, "levels": "1-5"}}
            data["rows"]["committee"] = {"all": {"coordinator": {"claude": C("claude", "claude-opus-5-5", "medium")},
                                                 "seats": [C("codex", "gpt-6.2-sol", "medium"),
                                                           C("antigravity", "gemini-4-neon", "medium")]}}
            return data

        every = [p for p in paths(sample()) if p]
        tried = 0
        for path in every:
            for value in odd:
                data = sample()
                holder = data
                for key in path[:-1]:
                    holder = holder[key]
                holder[path[-1]] = copy.deepcopy(value)
                try:
                    dm.check(raw(data), BARE, TODAY)
                except dm.Refused as refused:
                    self.assertIn(refused.args[0], dm.CLASSES + ("unsupported",), path)
                tried += 1
        self.assertGreater(tried, 400)


# ---------------------------------------------------------------------------------------------------------------
# Part J3: both parity proofs against the pinned baseline. The baseline is the byte copies under
# `tests/fixtures/parity-baseline/` of the scripts at the `main` commit this pull request starts from, checked by git
# blob id and run in an interpreter of their own (`tests/decision_matrix_baseline.py`), so a later pull request that
# changes the checkout's `route_pick.py` or `run_choice.py` cannot move what the resolver is compared with.
# ---------------------------------------------------------------------------------------------------------------

def git_blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class PinnedBaseline(unittest.TestCase):
    def test_copies_match_the_pinned_baseline_blobs(self):
        self.assertEqual(sorted(path.name for path in BASELINE_DIR.iterdir()),
                         sorted(f"{name}.py.baseline" for name in BASELINE_BLOBS))
        for name, blob in BASELINE_BLOBS.items():
            text = (BASELINE_DIR / f"{name}.py.baseline").read_text()
            # The owner's recorded parity break (09/12/2026): each re-pinned text occurs once and reverses to the pin.
            for pinned, repinned in REPINNED.get(name, ()):
                self.assertEqual(text.count(repinned), 1, (name, repinned))
                text = text.replace(repinned, pinned)
            self.assertEqual(git_blob(text.encode()), blob, name)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{40}", BASELINE_COMMIT))

    def test_runner_answers_from_the_copies_only(self):
        # The runner fails when any module of the checkout was loaded; this answer proves it loaded none.
        answer = run_baseline([pick_case(host(["claude: levels 1-5"]), "implement", 3, None, None, [], "claude",
                                         False, {})])
        self.assertEqual(answer[0]["survivors"][0][:3], ["claude", "claude-sonnet-5-6", "medium"])


CACHE = {}
SEED = 20261208


INVALID_HOSTS = (host(["claude: levels 6-7"]),)
BASELINE_NO_PREFERENCE = "no preference: use the strength table"  # the pinned baseline's word; the resolver no longer says it


def outcome(found, expected):
    """The baseline answer with its outcome words mapped to the resolver's (part E7), the baseline itself unchanged:
    an unusable section's `no preference` and `matrix invalid` lines are the one no-route line, and with no section
    the lines are the default rows' answer (state `none`, checked by `tests/test_decision_outcome.py`), so only the
    state, survivors and drops are compared there. Every answer with a survivor keeps exact parity (B11)."""
    if expected["lines"][:2] == [BASELINE_NO_PREFERENCE, "matrix invalid"]:
        return dict(expected, lines=[dm.LEGACY_INVALID])
    if expected["state"] == "absent" and expected["lines"] == [BASELINE_NO_PREFERENCE]:
        lines = found["lines"]
        owned = lines and " effort=" in lines[0] or lines[:1] == [dm.NO_SURVIVORS]
        return dict(expected, lines=lines) if owned and not any("strength table" in line for line in lines) else expected
    return expected


class Mismatches:
    """Every mismatch of a generated loop, kept as one witness per distinct key and reported in one failure."""

    def __init__(self):
        self.found, self.total = {}, 0

    def add(self, key, witness):
        self.total += 1
        self.found.setdefault(key, [0, witness])[0] += 1

    def check(self, test):
        if self.found:
            report = "\n".join(f"{key}: {count} case(s); witness {witness}"
                               for key, (count, witness) in self.found.items())
            test.fail(f"{self.total} mismatches, {len(self.found)} distinct:\n{report}")


def differing(found, expected):
    """The names of the fields two answers (dicts or tuples of named parts) disagree on."""
    if isinstance(expected, dict) and isinstance(found, dict):
        return tuple(sorted(k for k in set(found) | set(expected) if found.get(k) != expected.get(k)))
    return ("value",)


def legacy_generated():
    """1,500 generated hosts, every kind at every level (a random work type and retry flag per case)."""
    if "legacy" not in CACHE:
        rng = random.Random(SEED)
        texts, cases = [], []
        for text, _, quota, coordinator, authors, counts in generated(1500, SEED):
            texts.append(text)
            for kind, row in KIND_ROW.items():
                for level in range(1, 6):
                    work_type = rng.choice([None, None, "frontend", "transcription"])
                    retry = rng.random() < .3
                    cases.append((row, pick_case(len(texts) - 1, kind, level, work_type, authors, quota, coordinator,
                                                 retry, counts)))
        # Invalid sections are injected on purpose: random generation alone may produce none (J3 lists the
        # invalid-matrix answers as required coverage). The named case of `test_line_order_absent_levels_and_invalid`.
        for text in INVALID_HOSTS:
            texts.append(text)
            for kind, row in KIND_ROW.items():
                for level in range(1, 6):
                    cases.append((row, pick_case(len(texts) - 1, kind, level, None, None, [], "claude", False, None)))
        answers = run_baseline([{"op": "texts", "texts": texts}] + [case for _, case in cases])
        CACHE["legacy"] = texts, cases, answers
    return CACHE["legacy"]


class LegacyParity(unittest.TestCase):
    """J3 proof 1: the resolver in state `legacy` gives the baseline's complete observable answer: the state, every
    survivor's install, model, effort, `why`, `reason-required` and `quota-fallback`, the drops in order, and the lines
    `route_pick.py pick` prints with its line bound."""

    def same(self, text, quota=(), authors=None, coordinator="claude", counts=None, levels=range(1, 6),
             types=(None, "frontend", "transcription"), kinds=None):
        cases = [(row, pick_case(text, kind, level, work_type, authors, quota, coordinator, retry, counts))
                 for kind, row in KIND_ROW.items() if kinds is None or kind in kinds
                 for level in levels for work_type in types for retry in (False, True)]
        answers = run_baseline([case for _, case in cases])
        for (row, case), expected in zip(cases, answers):
            found = resolver_pick(text, row, case["level"], case["type"], authors, quota, coordinator, case["retry"],
                                  counts)
            with self.subTest(kind=case["kind"], level=case["level"], work_type=case["type"], retry=case["retry"]):
                self.assertEqual(found, outcome(found, expected))
        return answers

    def test_generated_hosts_every_kind_and_level(self):
        texts, cases, answers = legacy_generated()
        self.assertGreaterEqual(len(texts), 1500)
        self.assertEqual(len(answers), len(cases))
        seen = {"invalid": 0, "fallback": 0, "author": 0, "bound": 0, "level": 0, "retry": 0}
        mismatches = Mismatches()
        for (row, case), expected in zip(cases, answers):
            found = resolver_pick(texts[case["text"]], row, case["level"], case["type"], case["authors"],
                                  case["quota"], case["coordinator"], case["retry"], case["counts"])
            if found != outcome(found, expected):
                mismatches.add((case["kind"], case["level"], differing(found, expected)),
                               f"host {case['text']}: {found} != {expected}")
            seen["invalid"] += expected["state"] == "invalid"
            seen["fallback"] += any(s[5] for s in expected["survivors"])
            seen["author"] += any(d[1] == "author family" for d in expected["drops"])
            seen["bound"] += len(expected["survivors"]) + len(expected["drops"]) > 5
            seen["level"] += any(d[1].startswith("level ") for d in expected["drops"])
            seen["retry"] += case["retry"]
        mismatches.check(self)
        self.assertTrue(all(seen.values()), seen)  # every observable feature occurs in the generated set
        invalid = [a for (_, case), a in zip(cases, answers) if texts[case["text"]] in INVALID_HOSTS]
        self.assertTrue(invalid and all(a["state"] == "invalid" and a["lines"][:2] == [BASELINE_NO_PREFERENCE,
                                                                                        "matrix invalid"]
                                        for a in invalid))

    def test_domain_selectors(self):
        self.same(host(["claude: levels 1-5; works on frontend; models claude-opus-5-5 for implement, frontend"
                        " | claude-sonnet-5-5 for implement", "codex: levels 1-5"]))

    def test_pin_provenance(self):
        self.same(host(["claude: levels 1-5", "codex: levels 1-3; roles code-review",
                        "antigravity: levels 1-5; model gemini-4-neon; roles security-review"]),
                  authors={"claude": "claude-sonnet-5-5"})

    def test_line_order_absent_levels_and_invalid(self):
        self.same(host(["codex: levels 2-4", "claude: levels 3-5", "antigravity: levels 1-1"]))
        answers = self.same(host(["claude: levels 6-7"]))
        self.assertTrue(all(a["state"] == "invalid" and a["lines"][:2] == [BASELINE_NO_PREFERENCE, "matrix invalid"]
                            for a in answers))
        self.same(machine() + reach())

    def test_line_bound(self):
        # A pinned review holder on the seventh line moves ahead of six installs: `route_pick` still prints five lines,
        # and only the first install of each family survives (owner decision, 08/12/2026).
        text = host(["claude: levels 1-5", "claudealt: levels 1-5", "claudebeta: levels 1-5", "codex: levels 1-5",
                     "codexalt: levels 1-5", "codexbeta: levels 1-5",
                     "antigravity: levels 1-5; model gemini-4-neon; roles code-review"])
        answers = self.same(text, levels=(3,), types=(None,), kinds=("code-review", "implement"))
        review = next(a for a in answers if a["survivors"] and a["survivors"][0][0] == "antigravity")
        self.assertEqual(len(review["lines"]), 5)
        self.assertEqual([s[0] for s in review["survivors"]], ["antigravity", "claude", "codex"])
        self.assertIn(["claudealt", "earlier eligible install of the same family"], review["drops"])
        self.assertTrue(all(len(a["lines"]) == 5 for a in answers))

    def test_base_merge_and_self(self):
        # Part F: a base merge takes the author family's lowest mechanical cell, ignoring pins, retries and level bands;
        # `self` marks only the exact coordinator install.
        text = host(["claude: levels 3-5; model claude-opus-5-5", "claudealt: levels 1-5", "codex: levels 1-5"])
        for retry in (False, True):
            case = pick_case(text, "base-merge", 5, None, {"claude": None}, [], "claude", retry, {})
            expected = run_baseline([case])[0]
            source = dm.source_state(text, None)
            ctx = dm.Context(text, None, source.state, "claude", [], authors={"claude": None})
            self.assertEqual(dm.pick_lines(ctx, "base-merge", 5, None, retry), expected["lines"])
        self.assertEqual(expected["lines"][0].split()[:3], ["claude", "claude-sonnet-5-6", "effort=low"])
        self.assertTrue(expected["lines"][0].endswith(" self"))
        self.assertIn("drop codex: not the author family", expected["lines"])

    def test_quota_floors_and_two_author_families(self):
        text = host(["claude: levels 1-5", "claudealt: levels 1-5", "codex: levels 1-5", "codexalt: levels 1-5"])
        for quota in ([reading("claude", "default", five=3)], [reading("codex", "default", week=15, floor=20)],
                      [reading("claude", "default", five=40), reading("claude", "alt", five=95)]):
            self.same(text, quota=quota, authors={"claude": "claude-sonnet-5-5", "codex": None}, levels=(3, 5),
                      types=(None,), counts={"claudealt": 1})

    def test_machine_threshold_and_weekly_floor(self):
        text = host(["codex: levels 1-5", "claude: levels 1-5"])
        for remaining, floor, threshold, dropped in (
            (7, None, "", False), (7, 5, "", False), (7, None, "; threshold 10%", True),
            (4, 5, "", True), (15, 20, "", True),
        ):
            with self.subTest(remaining=remaining, floor=floor, threshold=threshold):
                answers = self.same(text, quota=[reading("codex", "default", week=remaining, floor=floor) + threshold],
                                    levels=(3,), types=(None,), kinds=("implement", "code-review"))
                for answer in answers:
                    self.assertEqual(any(install == "codex" for install, _ in answer["drops"]), dropped)

    THEN = host(["antigravity: levels 1-5; models gemini-4-neon then claude-opus-5-5 for code-review, implement",
                 "codex: levels 1-5"])
    THEN_CASES = {("ready", "ready"): ("gemini-4-neon-medium", None, False),
                  ("out", "ready"): ("claude-opus-5-5-medium", None, True),
                  ("below floor", "ready"): ("claude-opus-5-5-medium", None, True),
                  ("below floor", "below floor"): ("gemini-4-neon-medium", "below weekly floor", None),
                  ("out", "out"): ("gemini-4-neon-medium", "out of quota", None),
                  ("out", "below floor"): ("gemini-4-neon-medium", "out of quota", None),
                  ("below floor", "out"): ("gemini-4-neon-medium", "out of quota", None)}
    @staticmethod
    def then_case(primary, alternative):
        """Quota lines with the primary (gemini pool) and alternative (claude-gpt pool) in the given states."""
        now = datetime.now(timezone.utc)
        soon, later = stamp(now + timedelta(hours=2)), stamp(now + timedelta(days=3))
        parts = []
        for pool, state in (("gemini", primary), ("claude-gpt", alternative)):
            five = 0 if state == "out" else 80
            week = 10 if state == "below floor" else 80
            parts += [f"{pool} 5h: {five}% remaining, resets {soon}", f"{pool} weekly: {week}% remaining, resets {later}"]
        return [f"Quota agy/default: measured {stamp(now - timedelta(minutes=5))}; " + "; ".join(parts)
                + "; weekly floor 20%"]

    def test_then_transitions(self):
        # Each case asserts the representative option, its drop reason and the routing outcome against the baseline.
        for kind, table in (("implement", self.THEN_CASES), ("code-review", self.THEN_CASES)):
            for (primary, alternative), (model, drop, fell_back) in table.items():
                quota = self.then_case(primary, alternative)
                with self.subTest(kind=kind, primary=primary, alternative=alternative):
                    answers = self.same(self.THEN, quota=quota, levels=(3,), types=(None,), kinds=(kind,))
                    expected = answers[0]
                    agy = next((s for s in expected["survivors"] if s[0] == "antigravity"), None)
                    if drop is None:
                        self.assertEqual((agy[1], agy[5]), (model, fell_back))
                    else:
                        self.assertIsNone(agy)
                        self.assertIn(["antigravity", drop], expected["drops"])
                        shown = [r.model for r in dm.legacy_runs(self.THEN, quota, kind, 3)
                                 if r.agent == "antigravity"]
                        self.assertEqual(shown, [model])  # the representative option


# The advisor procedures at the baseline, composed in the runner from `route_pick.pick`, `run_choice` and the role
# read (part J3 "the legacy side of the advisor cases").

ADVICE_HOST = host(["claude: levels 1-5", "antigravity: levels 1-5", "codex: levels 1-5; roles advisor"])


class AdvisorParity(unittest.TestCase):
    """J3 named cases for the `advisor` role holder in advice, choose mode and the committee: the baseline procedure,
    the resolver in state `legacy` and the converted file in state `matrix` give the same dispatched install, model
    and effort (and the same drops)."""

    def converted(self, text):
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        return data

    def three(self, text, row, level, expected=None, **kwargs):
        """(baseline, legacy, matrix) entries; all three equal, and the first equal to `expected` when given."""
        base = run_baseline([advice_case(text, row, level, **kwargs)])[0]
        legacy, legacy_drops, _ = resolver_advice(text, row, level, **kwargs)
        matrix, matrix_drops, lines = resolver_advice(text, row, level, data=self.converted(text), today=TODAY,
                                                      **kwargs)
        self.assertEqual(legacy, base["entries"], ("legacy", row, level, kwargs))
        self.assertEqual(legacy_drops, base["drops"], ("legacy drops", row, level, kwargs))
        self.assertEqual(matrix, base["entries"], ("matrix", row, level, kwargs, lines))
        self.assertEqual(matrix_drops, base["drops"], ("matrix drops", row, level, kwargs, lines))
        if expected is not None:
            self.assertEqual(tuple(base["entries"][0][:3]), expected)
        return base

    def test_goal_row_selects_as_advisor(self):
        # The holder first, the coordinator's family dropped, a named install first, in both the legacy and the
        # confirmed-matrix paths; only the origin line names the row.
        own = host(["claude: levels 1-5; roles advisor", "antigravity: levels 1-5", "codex: levels 1-5"])
        for text in (ADVICE_HOST, own):
            for data in (None, self.converted(text)):
                for named in (None, "antigravity"):
                    kwargs = dict(data=data, today=TODAY if data else None, named=named)
                    advisor = resolver_advice(text, "advisor", 3, **kwargs)
                    goal = resolver_advice(text, "advisor.goal", 3, **kwargs)
                    with self.subTest(holder=text is ADVICE_HOST, matrix=data is not None, named=named):
                        self.assertEqual(goal[:2], advisor[:2])
                        self.assertEqual(goal[2][1:], advisor[2][1:])
                        self.assertIn("origin=advisor.goal:", goal[2][0])
        self.assertEqual(resolver_advice(ADVICE_HOST, "advisor.goal", 3)[0][0][0], "codex")
        self.assertIn(["claude", "coordinator family"], resolver_advice(own, "advisor.goal", 3)[1])

    def test_explicit_goal_cell_is_honored(self):
        # A confirmed matrix that states its own `advisor.goal` cell routes the goal from that cell, not the advisor
        # holder's, still under the advisor rules (the coordinator's family dropped, a named install first); levels
        # the goal row leaves at the default still select as `advisor`.
        data = self.converted(ADVICE_HOST)
        self.assertNotIn("advisor.goal", data["rows"])
        data["rows"]["advisor.goal"] = {"1-2": {"default": True},
                                        "3-5": [C("claude", "claude-opus-5-5", "high"),
                                                C("antigravity", "gemini-4-neon", "medium")]}
        kwargs = dict(data=data, today=TODAY)
        advisor = resolver_advice(ADVICE_HOST, "advisor", 3, **kwargs)
        goal = resolver_advice(ADVICE_HOST, "advisor.goal", 3, **kwargs)
        self.assertEqual(advisor[0][0][0], "codex")
        self.assertTrue(goal[2][0].startswith("runnable source=matrix origin=advisor.goal:"), goal[2])
        # The resolver prints an Antigravity model with its effort suffix (`printed`), as every other answer does.
        self.assertEqual(tuple(goal[0][0][:3]), ("antigravity", "gemini-4-neon-medium", "medium"))
        self.assertIn(["claude", "coordinator family"], goal[1])
        named = resolver_advice(ADVICE_HOST, "advisor.goal", 3, named="codex", **kwargs)
        self.assertEqual(named[0][0][0], "codex")
        low_goal = resolver_advice(ADVICE_HOST, "advisor.goal", 2, **kwargs)
        low_advisor = resolver_advice(ADVICE_HOST, "advisor", 2, **kwargs)
        self.assertEqual(low_goal[:2], low_advisor[:2])

    def test_goal_cell_aliasing_advisor_selects_as_advisor(self):
        # A goal cell `{"as": "advisor"}` over an advisor candidate list resolves in one bounded step to the advisor
        # row (code review B1, round 2): no recursion, and the same answer as `advisor` at that level.
        data = self.converted(ADVICE_HOST)
        advisor_row = dict(data["rows"]["advisor"])
        for key in [key for key in advisor_row if key != "holder"]:
            del advisor_row[key]
        advisor_row["1-5"] = [C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-neon", "medium")]
        data["rows"]["advisor"] = advisor_row
        data["rows"]["advisor.goal"] = {"1-5": {"as": "advisor"}}
        kwargs = dict(data=data, today=TODAY)
        for level in (2, 3):
            goal = resolver_advice(ADVICE_HOST, "advisor.goal", level, **kwargs)
            advisor = resolver_advice(ADVICE_HOST, "advisor", level, **kwargs)
            self.assertEqual(goal[:2], advisor[:2])

    def test_holder_not_first_line(self):
        for row in ("advisor", "advisor.choose"):
            self.three(ADVICE_HOST, row, 3, ("codex", "gpt-6.2-sol", "medium"))

    def test_advice_after_removing_the_legacy_section(self):
        for role in ("; roles advisor", ""):
            text = host(["claude: levels 1-5", "codex: levels 2-2; model gpt-6.2-sol",
                         "antigravity: levels 1-5" + role, "claudealt: levels 1-4"])
            converted = self.converted(text)
            without_section = text.split("## Assignment matrix")[0]
            for row in ("advisor", "advisor.choose", "committee"):
                self.assertEqual(converted["rows"]["advisor" if row == "committee" else row]["holder"],
                                 "antigravity" if role else None)
                for quota in ([], [reading("antigravity", "default", five=0)]):
                    kwargs = dict(named="claudealt", lease={"codex"}, third=True, quota=quota)
                    expected_entries, expected_drops, _ = resolver_advice(text, row, 1, **kwargs)
                    with mock.patch.object(am, "parse", side_effect=AssertionError("read legacy assignments")):
                        entries, drops, lines = resolver_advice(without_section, row, 1, data=converted, today=TODAY,
                                                               **kwargs)
                    with self.subTest(row=row, holder=bool(role), out=bool(quota)):
                        self.assertTrue(lines[0].startswith("runnable source=matrix "), lines)
                        self.assertEqual(entries, expected_entries)
                        self.assertEqual(drops, expected_drops)
                        if row == "advisor":
                            self.assertIn(["codex", "gpt-6.2-sol", "medium", False], entries)

    def test_holder_ineligible_by_family_lease_and_quota(self):
        own = host(["claude: levels 1-5; roles advisor", "antigravity: levels 1-5", "codex: levels 1-5"])
        base = self.three(own, "advisor", 3, ("antigravity", "gemini-4-neon-medium", "medium"))
        self.assertIn(["claude", "coordinator family"], base["drops"])
        self.three(ADVICE_HOST, "advisor.choose", 3, ("antigravity", "gemini-4-neon-medium", "medium"),
                   lease={"antigravity"})
        out = [reading("codex", "default", five=0)]
        base = self.three(ADVICE_HOST, "advisor", 3, ("antigravity", "gemini-4-neon-medium", "medium"), quota=out)
        self.assertIn(["codex", "out of quota"], base["drops"])

    def test_choose_mode_takes_contrast_not_the_pick_order(self):
        text = host(["claude: levels 1-5", "antigravity: levels 1-5", "codex: levels 1-5", "zcode: levels 1-5; "
                     "roles advisor"], present=("claude", "codex", "antigravity", "zcode"))
        self.three(text, "advisor.choose", 3, ("codex", "gpt-6.2-sol", "medium"), lease={"codex", "antigravity"})
        ordinary = self.three(text, "advisor", 3, lease={"codex", "antigravity"})
        first_other = next(e for e in ordinary["entries"] if e[0] not in ("zcode",))
        self.assertEqual(first_other[0], "antigravity")  # the ordinary pick order would take another family

    def test_low_level_codex_contrast(self):
        text = host(["claude: levels 1-5; roles advisor", "codex: levels 1-5"], present=("claude", "codex"))
        base = self.three(text, "advisor.choose", 1, ("codex", "gpt-6.2-sol", "medium"))
        self.assertEqual(base["entries"], [["codex", "gpt-6.2-sol", "medium", False]])

    def test_named_agent(self):
        self.three(ADVICE_HOST, "advisor", 3, ("antigravity", "gemini-4-neon-medium", "medium"), named="antigravity")
        self.three(ADVICE_HOST, "advisor.choose", 3, ("antigravity", "gemini-4-neon-medium", "medium"),
                   named="antigravity")
        base = self.three(ADVICE_HOST, "advisor.choose", 3, ("codex", "gpt-6.2-sol", "medium"), named="claude")
        self.assertIn(["claude", "coordinator family"], base["drops"])
        lease = self.three(ADVICE_HOST, "advisor.choose", 3, ("codex", "gpt-6.2-sol", "medium"), named="antigravity",
                           lease={"codex"})
        self.assertIn(["antigravity", "not in lease hosts"], lease["drops"])

    def test_a_recent_block_skips_advice_and_committee_seats_but_not_a_named_agent(self):
        listed = self.converted(ADVICE_HOST)
        for row in ("advisor", "advisor.choose"):  # a row with its own cells instead of a holder
            listed["rows"][row] = {"1-5": [C("codex", "gpt-6.2-sol", "medium"),
                                           C("antigravity", "gemini-4-neon", "medium")]}
        sources = {"legacy": (ADVICE_HOST, {}),
                   "none": (ADVICE_HOST.split("## Assignment matrix")[0], {}),
                   "matrix": (ADVICE_HOST, dict(data=self.converted(ADVICE_HOST), today=TODAY)),
                   "matrix cells": (ADVICE_HOST, dict(data=listed, today=TODAY))}

        def seats(source, row, install, cause="login", quota=(), **kwargs):
            text, state = sources[source]
            entries, drops, lines = resolver_advice(
                text, row, 3, quota=[*quota, f"{dm.RECORDED_BLOCK} {install} {cause}"], **state, **kwargs)
            self.assertIn(f"source={source.split()[0]} ", lines[0])
            return [entry[0] for entry in entries], drops
        for source in sources:
            for cause in dm.BLOCK_CAUSES:
                blocked = f"recent run blocked ({cause})"
                for row in ("advisor", "advisor.goal", "advisor.choose", "committee"):
                    for install in ("codex", "antigravity"):
                        with self.subTest(source=source, row=row, install=install, cause=cause):
                            found, drops = seats(source, row, install, cause)
                            self.assertNotIn(install, found)
                            self.assertIn([install, blocked], drops)
                for row in ("advisor", "advisor.goal", "advisor.choose"):
                    with self.subTest(source=source, named=row, cause=cause):
                        self.assertEqual(seats(source, row, "antigravity", cause, named="antigravity")[0][:1],
                                         ["antigravity"])
                        # Naming one agent does not keep another.
                        found, drops = seats(source, row, "codex", cause, named="antigravity")
                        self.assertNotIn("codex", found)
                        self.assertIn(["codex", blocked], drops)
            with self.subTest(source=source, named="other reasons"):
                self.assertNotIn("antigravity", seats(source, "committee", "antigravity", third=True)[0])
                if source != "legacy":
                    found, drops = seats(source, "committee", "antigravity", named="antigravity")
                    self.assertNotIn("antigravity", found)
                    self.assertIn(["antigravity", "recent run blocked (login)"], drops)
                out = [reading("antigravity", "default", five=0)]
                self.assertNotIn("antigravity", seats(source, "advisor", "antigravity", quota=out,
                                                      named="antigravity")[0])
                self.assertIn(["antigravity", "not in lease hosts"],
                              seats(source, "advisor.choose", "antigravity", named="antigravity", lease={"codex"})[1])
                self.assertIn(["claude", "coordinator family"],
                              seats(source, "advisor.choose", "claude", named="claude")[1])

    def test_matrix_committee_third_skips_a_recent_block(self):
        data = base()
        data["rows"]["committee"] = {"all": {"coordinator": {"claude": C("claude", "claude-opus-5-5", "medium")},
                                             "seats": [C("codex", "gpt-6.2-sol", "medium")]}}
        def seats(lines):
            return [(install, fields["seat"]) for install, _, fields in
                    runnable(answer(data, "committee", 3, coordinator="claude", third=True, lines=lines))]
        self.assertIn(("antigravity", "third"), seats([]))
        self.assertNotIn(("antigravity", "third"), seats([f"{dm.RECORDED_BLOCK} antigravity sandbox"]))

    def test_named_coordinator_family_install(self):
        # Owner decision 08/12/2026 (spec answer 33): a named install of the coordinator's family wins in ordinary
        # advice, and is dropped in choose mode and from the committee's other seat.
        text = host(["claude: levels 1-5", "antigravity: levels 1-5", "codex: levels 1-5"], coordinator="Codex")
        advice = self.three(text, "advisor", 3, ("codex", "gpt-6.2-sol", "medium"), coordinator="codex",
                            named="codex")
        self.assertNotIn(["codex", "coordinator family"], advice["drops"])
        choose = self.three(text, "advisor.choose", 3, coordinator="codex", named="codex")
        self.assertIn(["codex", "coordinator family"], choose["drops"])
        self.assertNotIn("codex", [e[0] for e in choose["entries"]])
        committee = self.three(text, "committee", 3, coordinator="codex", named="codex")
        self.assertEqual([(e[0], e[4]) for e in committee["entries"]][0], ("codex", "coordinator"))
        other = [e for e in committee["entries"] if e[4] == "other"]
        self.assertEqual(len(other), 1, committee)
        self.assertNotEqual(other[0][0], "codex")

    def test_named_install_absent_from_the_converted_row(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; roles advisor"], present=("claude", "codex",
                                                                                         "antigravity"))
        self.assertNotIn("antigravity", json.dumps(self.converted(text)["rows"]["advisor.choose"]))
        self.three(text, "advisor.choose", 3, ("antigravity", "gemini-4-neon-medium", "medium"), named="antigravity")

    def test_level5_holder_pinned_to_sol(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; model gpt-6.2-sol; roles advisor"],
                    present=("claude", "codex"))
        self.three(text, "advisor.choose", 5, ("codex", "gpt-6.2-sol", "medium"))

    def test_missing_choose_row_in_a_confirmed_matrix(self):
        data = base()
        text = machine(present=("claude", "codex")) + reach()
        data["installs"] = {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]}}
        data["pools"] = {}
        data["rows"]["implement.fix"]["5"]["run"][1] = C("codex", "gpt-6.2-astra", "medium")
        entries, _, lines = resolver_advice(text, "advisor.choose", 1, data=data, today=TODAY)
        self.assertEqual(entries, [["codex", "gpt-6.2-sol", "medium", False]], lines)

    def test_replacing_a_converted_choose_row_restores_configured_order(self):
        data = self.converted(ADVICE_HOST)
        data["rows"]["advisor.choose"] = {"1-5": [C("claude", "claude-sonnet-5-5", "medium"),
                                                  C("antigravity", "gemini-4-neon", "medium"),
                                                  C("codex", "gpt-6.2-sol", "medium")]}
        entries, drops, _ = resolver_advice(ADVICE_HOST, "advisor.choose", 3, data=data, today=TODAY)
        self.assertEqual([entry[0] for entry in entries], ["antigravity", "codex"])
        self.assertEqual(drops, [["claude", "coordinator family"]])

    def test_committee(self):
        base = self.three(ADVICE_HOST, "committee", 3)
        self.assertEqual([e[4] for e in base["entries"]], ["coordinator", "other"])
        self.assertEqual(base["entries"][1][0], "codex")
        third = self.three(ADVICE_HOST, "committee", 3, third=True)
        self.assertEqual([(e[0], e[4]) for e in third["entries"]],
                         [("claude", "coordinator"), ("codex", "other"), ("antigravity", "third")])
        alone = host(["claude: levels 1-5"], present=("claude",))
        _, _, lines = resolver_advice(alone, "committee", 3)
        self.assertIn("committee unavailable: one family", lines)
        self.assertTrue(run_baseline([advice_case(alone, "committee", 3)])[0]["unavailable"])

    def test_generated_advice_in_both_states(self):
        rng = random.Random(SEED + 1)
        cases, hosts = [], []
        for text, installs, quota, coordinator, _, counts in generated(300, SEED + 1):
            row = rng.choice(["advisor", "advisor.choose", "committee"])
            level = rng.randint(1, 5)
            lease = rng.choice([None, {"codex"}, {"codex", "antigravity"}, {"claude", "antigravity"}])
            named = rng.choice([None, None, rng.choice(installs)])
            cases.append(advice_case(text, row, level, coordinator, lease, named, quota, rng.random() < .3))
        answers = run_baseline(cases)
        converted = 0
        mismatches = Mismatches()
        for case, expected in zip(cases, answers):
            kwargs = {k: case[k] for k in ("coordinator", "named", "quota", "third")}
            kwargs["lease"] = None if case["lease"] is None else set(case["lease"])
            legacy, drops, lines = resolver_advice(case["text"], case["row"], case["level"], **kwargs)
            for part, found, want in (("entries", legacy, expected["entries"]), ("drops", drops, expected["drops"])):
                if found != want:
                    mismatches.add(("legacy", case["row"], part), f"{case}, {lines}: {found} != {want}")
            data, _ = dm.convert_legacy(case["text"], TODAY)
            if data is None:
                continue
            converted += 1
            matrix, matrix_drops, lines = resolver_advice(case["text"], case["row"], case["level"], data=data,
                                                          today=TODAY, **kwargs)
            for part, found, want in (("entries", matrix, expected["entries"]),
                                      ("drops", matrix_drops, expected["drops"])):
                if found != want:
                    mismatches.add(("matrix", case["row"], part), f"{case}, {lines}: {found} != {want}")
        mismatches.check(self)
        self.assertGreater(converted, 150)


# Conversion parity (J3 proof 2). The expected matrix answer is the baseline's answer with exactly the J2 deltas of
# its (row, level) applied, each computed from the baseline itself:
#   class 1 (review holders at every level): the baseline on the host whose holder line covers levels 1-5;
#   class 2 (a review holder's place no longer depends on its pin; keeping a same-family review still does, part E8):
#     the holder moved first, and with author families only the first `pin=explicit` candidate of a family that
#     ranks above the author's model keeps a same-family review (an `unknown` model family never does);
#   class 3 (level-5 `implement.*` plans first): the baseline `plan` answer at level 5, then the run answer;
#   class 4 (volume shapes capped at `medium`): every effort above `medium` lowered, the model's suffix with it;
#   class 5 (`--retry` follows part D5) is checked by the generated retry comparison below;
#   class 6 (`image`) has not activated.
# Part E1's type fallback is today's `route.md` step 2 made a resolver rule: when no line of the type is in levels,
# the baseline side is `pick` run again without `--type`. Outcome words map one to one: the baseline's `no preference:
# use the strength table` after a valid section with no survivor is `no eligible candidate` in state `matrix`.

CONVERT_ROWS = ("implement.feature", "implement.fix", "implement.migrate", "implement.mechanical", "implement.design",
                "plan", "review.code", "review.security", "review.docs", "review.ui", "mechanical")
# Part J2 "What cannot convert" names each class; `mechanical level 5` is answer 34's (owner decision 08/12/2026).
REFUSALS = {"not converted: pool order", "not converted: role twin order", "not converted: suffix pin",
            "not converted: mechanical level 5"}


def twins_of(text, holder):
    """The other lines of the holder's family that match its line apart from roles, in assignment order."""
    lines = dict(re.findall(r"^- ([a-z0-9]+): (levels .*|works on .*|model.*)$", text, flags=re.M))
    bare = {name: re.sub(r"(^|; )roles [^;]*", "", line) for name, line in lines.items()}
    return [name for name in lines if name != holder and dm.family_of(name) == dm.family_of(holder)
            and bare[name] == bare.get(holder)]


def widened(text, install):
    """The host text with one line's levels set to 1-5 (J2 class 1) and that line moved first in the section, its
    twins directly after it (J2 class 2: the holder's place no longer depends on its pin, so it takes its family's
    one install before any earlier line of that family), computed on the baseline."""
    twins = twins_of(text, install)
    text = re.sub(rf"^(- {re.escape(install)}: )levels [1-5]-[1-5]", r"\g<1>levels 1-5", text, flags=re.M)
    moved = ""
    for name in [install, *twins]:
        line = re.search(rf"^- {re.escape(name)}: .*\n", text, flags=re.M)[0]
        text = text.replace(line, "", 1)
        moved += line
    return text.replace("- Judge: host\n", "- Judge: host\n" + moved, 1)


def model_family_of(install, model):
    family = dm.family_of(install)
    if model in ("app", "default") or family == "zcode":
        return "unknown"
    return "claude" if model.startswith("claude-") else "codex" if model.startswith("gpt-") else family


def higher(family, model, author_model):
    from tests.decision_matrix_fixture import rr
    ranks = rr.dm.FAM.get(family, {}).get("ranks") or {}
    word = lambda m: next((w for w in ranks if m and re.search(rf"\b{w}\b", m)), None)  # noqa: E731
    mine = ranks.get(word(model))
    if mine is None:
        return False
    # `review_route.higher_model` at the baseline: an author model the family's ladder cannot rank leaves the evidence
    # incomplete, as an unrecorded one does, so only Claude Fable and Mythos count (spec E8 "Higher model. Unchanged").
    theirs = ranks.get(word(author_model))
    if theirs is None:
        return family == "claude" and mine == ranks.get("fable")
    return mine > theirs


class ConversionParity(unittest.TestCase):
    """J3 proof 2: the converted file in state `matrix` against the baseline, over the same 1,500 generated hosts with
    their quota, coordinator, author families and open dispatches, differing only by the J2 deltas listed above."""

    @staticmethod
    def matrix_answer(text, data, row, level, work_type, quota, coordinator, authors, counts, *, source=None):
        if source is None:
            source = dm.source_state(text, json.dumps(data).encode(), TODAY)
        assert source.state == "matrix", source.note
        ctx = dm.Context(text, data, "matrix", coordinator, list(quota), lambda: dict(counts or {}), authors=authors)
        lines = dm.resolve_lines(ctx, source, row, level, work_type)
        phases, drops, outcome = {}, [], []
        for line in lines[1:]:
            if line.startswith("drop "):
                install, _, reason = line[5:].partition(": ")
                drops.append([install, reason])
            elif " effort=" in line:
                words = line.split()
                fields = dict(w.split("=", 1) for w in words[2:] if "=" in w)
                phases.setdefault(fields["step"].split(".")[0], []).append(
                    [words[0], words[1], fields["effort"], "reason-required" in words, "quota-fallback" in words])
            else:
                outcome.append(line)
        return phases, drops, outcome, lines

    @staticmethod
    def survivors(answer):
        return [[s[0], s[1], s[2], s[4], s[5]] for s in answer["survivors"]]

    @staticmethod
    def capped(entries, frontier):
        found = []
        for install, model, effort, reason, fell_back in entries:
            if effort in ("high", "xhigh", "max"):
                if model.endswith(f"-{effort}"):
                    model = model[:-len(effort)] + "medium"
                effort = "medium"
                reason = bool(re.search(frontier, model.lower()))
            found.append([install, model, effort, reason, fell_back])
        return found

    def e8(self, agents, twins, kind, level, holder, entries, drops, authors, quota=(), default_cell=False):
        """Class 2's keep rule, with each candidate's pin read from the original host (never from the converter). It
        also decides the installs `route_pick` dropped as `author family`: its author rule keeps no same-family review
        whose author model it cannot rank, where part E8 (unchanged from `review_route.higher_model`) keeps Claude
        Fable and Mythos; such an install comes back in its line place, the holder first (J2 class 2)."""
        kept, dropped = [], []
        first = [holder, *twins] if holder else []
        order = first + [name for name in agents if name not in first]
        for install, reason in drops:
            options = rc.options(install, agents[install], kind, level) if install in agents else []
            if reason != "author family" or len(options) != 1:
                dropped.append([install, reason])
                continue
            run = options[0]
            family, mfamily = dm.family_of(install), model_family_of(install, run.model)
            if family == mfamily and \
                    self.first_pin(agents, twins, kind, level, holder, mfamily, install, run.model, default_cell) and \
                    higher(mfamily, run.model, authors.get(mfamily)) and \
                    dm.quota_of(list(quota), install, run.model) != "out":
                entry = [install, run.model, run.effort, run.reason_required, False]
                later = [i for i, e in enumerate(entries) if e[0] in order and
                         order.index(e[0]) > order.index(install)]
                entries = entries[:later[0]] + [entry] + entries[later[0]:] if later else entries + [entry]
            else:
                dropped.append([install, reason])
        for entry in entries:
            install, model = entry[0], entry[1]
            family, mfamily = dm.family_of(install), model_family_of(install, model)
            if mfamily == "unknown":
                dropped.append([install, "family unknown"])
            elif {family, mfamily} & set(authors):
                first = self.first_pin(agents, twins, kind, level, holder, mfamily, install, model, default_cell)
                if family == mfamily and first and higher(mfamily, model, authors.get(mfamily)):
                    kept.append(entry)
                else:
                    dropped.append([install, "author family"])
            else:
                kept.append(entry)
        # One install per family (owner decision, 08/12/2026): an install `route_pick` dropped behind an earlier one
        # of its family takes the family's place when part E8 dropped that earlier one, under the same keep rule.
        held = {dm.family_of(entry[0]) for entry in kept}
        for position, (install, reason) in enumerate(list(dropped)):
            family = dm.family_of(install)
            if reason != "earlier eligible install of the same family":
                continue
            run = rc.options(install, agents[install], kind, level)[0]
            mfamily = model_family_of(install, run.model)
            if mfamily == "unknown":
                dropped[position] = [install, "family unknown"]
            elif {family, mfamily} & set(authors) and not (
                    family == mfamily and self.first_pin(agents, twins, kind, level, holder, mfamily, install, run.model,
                                                         default_cell)
                    and higher(mfamily, run.model, authors.get(mfamily))
                    and dm.quota_of(list(quota), install, run.model) != "out"):
                dropped[position] = [install, "author family"]
            elif family in held:
                continue
            else:
                held.add(family)
                dropped[position] = None
                entry = [install, run.model, run.effort, run.reason_required, False]
                later = [i for i, e in enumerate(kept) if order.index(e[0]) > order.index(install)]
                kept = kept[:later[0]] + [entry] + kept[later[0]:] if later else kept + [entry]
        return kept, [drop for drop in dropped if drop]

    def first_pin(self, agents, twins, kind, level, holder, mfamily, install, model, default_cell):
        """Find the first explicit pin or matching product mark from the original host's review options."""
        marked = dm.D["review_pins"].get(kind, {}).get(mfamily, {}).get(str(level))
        if default_cell and marked == model:
            return install == next((name for name, entry in agents.items() if dm.family_of(name) == mfamily
                                    and entry["levels"][0] <= level <= entry["levels"][1]), None)
        preferred = [holder, *twins] if holder else []
        order = preferred + [name for name in agents if name not in preferred]
        for name in order:
            entry = agents[name]
            if name != holder and not entry["levels"][0] <= level <= entry["levels"][1]:
                continue
            first = rc.options(name, entry, kind, level)[0]
            if model_family_of(name, first.model) != mfamily:
                continue
            if (first.pinned and name not in twins) or (dm.family_of(name) == mfamily and first.model == marked):
                return name == install
        return False

    def test_generated_hosts_differ_only_by_class(self):
        rng = random.Random(SEED + 2)
        frontier = dm.FRONTIER.pattern  # equal to the baseline's pattern (Defaults)
        texts, cases, hosts = {}, [], []
        refused = {}
        for index, (text, _, quota, coordinator, authors, counts) in enumerate(generated(1500, SEED)):
            data, problems = dm.convert_legacy(text, TODAY)
            if data is None:
                for problem in problems:
                    category = problem.partition(" (")[0]
                    refused[category] = refused.get(category, 0) + 1
                continue
            parsed = am.parse(text)
            source = dm.source_state(text, json.dumps(data).encode(), TODAY)
            # Plan, untyped, and multiple matrix rows can ask the baseline the same question.
            # The host's quota, coordinator, authors and counts are constant within this index.
            queries = {}

            def baseline_index(base_text, kind, level, work_type, review=False):
                text_index = texts.setdefault(base_text, len(texts))
                key = text_index, kind, level, work_type, review
                if key not in queries:
                    queries[key] = len(cases)
                    cases.append(pick_case(text_index, kind, level, work_type, authors if review else None,
                                           quota, coordinator, False, counts))
                return queries[key]

            plan = baseline_index(text, "plan", 5, None)
            comparisons = []
            for row in CONVERT_ROWS:
                kind = dm.LEGACY_KIND[row]
                review = row.startswith("review.")
                holder = parsed.roles.get(kind) if review else None
                twins = twins_of(text, holder) if holder else ()
                base_text = widened(text, holder) if holder else text
                for level in range(1, 6):
                    work_type = rng.choice([None, "frontend", "transcription"]) if row.startswith("implement.") else None
                    typed = baseline_index(base_text, kind, level, work_type, review)
                    untyped = baseline_index(base_text, kind, level, None, review)
                    comparisons.append((row, level, work_type, authors if review else None, holder, twins,
                                        typed, untyped))
            hosts.append((index, text, parsed.agents, source, data, quota, coordinator, counts, plan, comparisons))
        self.assertTrue(set(refused) <= REFUSALS, refused)
        answers = run_baseline([{"op": "texts", "texts": list(texts)}] + cases)
        checked = differed = 0
        by_class = {}
        mismatches = Mismatches()
        for index, text, agents, source, data, quota, coordinator, counts, plan_index, comparisons in hosts:
            order = list(agents)
            plan = answers[plan_index]
            for row, level, work_type, asked, holder, twins, typed_index, untyped_index in comparisons:
                typed, untyped = answers[typed_index], answers[untyped_index]
                expected = typed
                classes = []
                only_levels = all(d[1].startswith("level ") for d in typed["drops"])
                if work_type is not None and typed["state"] == "valid" and not typed["survivors"] and only_levels:
                    expected = untyped
                entries, drops = self.survivors(expected), [list(d) for d in expected["drops"]]
                # An inherited cell takes its pin in install order. A saved cell uses its own order.
                default = dm.row_cell(data, row, level)[1] in (None, {"default": True})
                if holder:
                    # Class 2 is computed by `widened`, which moves the holder's line first on the baseline side.
                    classes += [1, 2] if order.index(holder) else [1]
                if asked:
                    entries, drops = self.e8(agents, twins, dm.LEGACY_KIND[row], level, holder, entries, drops, asked,
                                             quota, default)
                if row in dm.VOLUME:
                    capped = self.capped(entries, frontier)
                    if capped != entries:
                        classes.append(4)
                    entries = capped
                want = {"run": entries}
                if row.startswith("implement.") and level == 5:
                    classes.append(3)
                    want = {"plan": self.survivors(plan), "run": entries}
                    drops = [list(d) for d in plan["drops"]] + drops
                seen, unique = set(), []
                for drop in drops:
                    if tuple(drop) not in seen:
                        seen.add(tuple(drop))
                        unique.append(drop)
                unique.sort(key=lambda drop: order.index(drop[0]) if drop[0] in order else len(order))
                phases, found_drops, outcome, lines = self.matrix_answer(text, data, row, level, work_type, quota,
                                                                         coordinator, asked, counts, source=source)
                got = {phase: phases.get(phase, []) for phase in want}
                context = (index, row, level, work_type, asked, lines)
                for part, found, expected in (("entries", got, want), ("drops", found_drops, unique),
                                              ("outcome", outcome.count("no eligible candidate"),
                                               sum(1 for v in want.values() if not v))):
                    if found != expected:
                        mismatches.add((row, level, part), f"{context}: {found} != {expected}")
                checked += 1
                if classes:
                    differed += 1
                    for item in classes:
                        by_class[item] = by_class.get(item, 0) + 1
        mismatches.check(self)
        self.assertGreater(checked, 30000)
        self.assertTrue({1, 3, 4} <= set(by_class), by_class)

    @staticmethod
    def expected_retry(ctx, row, level, candidates, failed):
        """Walk D5 from the failed tuple, independently of the resolver's sequence and cursor code.

        Legacy conversion writes individual installs. Reuse the catalog's limits and dispatch filters.
        """
        firsts = dm.first_explicits(candidates)
        seen = set()
        passed = False
        remaining = False
        for candidate in candidates:
            if candidate.drop:
                continue
            install, = candidate.members
            model, effort = candidate.model, candidate.effort
            options = [(model, effort)]
            if row != "mechanical" and effort in dm.SCALE:
                family = dm.family_of(install)
                top, _ = dm.model_cap(family, model, row in dm.VOLUME)
                options.extend((model, word) for word in dm.SCALE[dm.SCALE.index(effort) + 1:dm.SCALE.index(top) + 1])
                next_model = dm.next_model(ctx, [install], model, level)
                if next_model:
                    top, _ = dm.model_cap(family, next_model, row in dm.VOLUME)
                    options.append((next_model, min((effort, top), key=dm.SCALE.index)))
            for model, effort in options:
                entry = install, dm.printed(install, model, effort), effort
                if entry in seen:
                    continue
                seen.add(entry)
                if not passed:
                    passed = entry == failed
                    continue
                remaining = True
                probe = candidate.clone(model=model, effort=effort)
                explicit = dm.is_first_explicit(firsts, candidate, install, model, effort)
                if not dm.member_drop(ctx, row, probe, install, explicit, quota=True):
                    return entry
        assert passed, failed
        return "no eligible candidate" if remaining else "retry exhausted"

    def test_generated_retries_follow_d5_after_conversion(self):
        samples, queries = [], []
        rng = random.Random(SEED + 3)
        for index, (text, _, quota, coordinator, authors, counts) in enumerate(generated(1500, SEED)):
            data, _ = dm.convert_legacy(text, TODAY)
            if data is None:
                continue
            row = CONVERT_ROWS[index % len(CONVERT_ROWS)]
            level = 1 + (index // len(CONVERT_ROWS)) % 5
            work_type = rng.choice((None, "frontend", "transcription")) if row.startswith("implement.") else None
            authors = authors if row.startswith("review.") else None
            query = pick_case(text, dm.LEGACY_KIND[row], level, work_type, authors, quota, coordinator, True, counts)
            queries.append(query)
            samples.append((index, data, row))
        baseline = run_baseline(queries)
        self.assertEqual(len(baseline), len(samples))
        compared = set()
        same = changed = 0
        mismatches = Mismatches()
        for (index, data, row), query, pinned in zip(samples, queries, baseline):
            text, level, work_type = query["text"], query["level"], query["type"]
            quota, coordinator, authors, counts = (query[k] for k in ("quota", "coordinator", "authors", "counts"))
            legacy = resolver_pick(text, row, level, work_type, authors, quota, coordinator, True, counts)
            if legacy != outcome(legacy, pinned):
                mismatches.add((row, level, "legacy retry"), f"host {index}: {legacy} != {pinned}")
            source = dm.source_state(text, json.dumps(data).encode(), TODAY)
            ctx = dm.Context(text, source.data, source.state, coordinator, quota, lambda: dict(counts), authors=authors)
            initial = dm.resolve_lines(ctx, source, row, level, work_type)
            first = {}
            for install, model, fields in runnable(initial):
                first.setdefault(fields["step"].split(".")[0], (fields["step"], install, model, fields["effort"]))
            for phase, candidates, _ in dm.configured_phases(ctx, row, level, work_type, False):
                if phase not in first:
                    continue
                cursor = first[phase]
                expected = self.expected_retry(ctx, row, level, candidates, cursor[1:])
                retried = dm.resolve_lines(ctx, source, row, level, work_type, retry_from=(origin(initial), *cursor))
                found = runnable(retried)
                if isinstance(expected, tuple):
                    answer = [(i, m, f["effort"], f["step"].split(".")[0]) for i, m, f in found]
                    want = [(*expected, phase)]
                else:
                    answer = [line for line in retried[1:] if not line.startswith("drop ")]
                    want = [expected]
                if answer != want or "retry origin changed" in retried or (isinstance(expected, str) and found):
                    mismatches.add((row, level, "matrix retry"), f"host {index}, {cursor}: {retried} != {want}")
                if phase == "run" and pinned["survivors"]:
                    legacy_tuple = tuple(pinned["survivors"][0][:3])
                    compared.add(row)
                    same += expected == legacy_tuple
                    changed += expected != legacy_tuple
        mismatches.check(self)
        self.assertEqual(compared, set(CONVERT_ROWS))
        self.assertGreater(same, 0)
        self.assertGreater(changed, 0)

    def test_then_slot_switches_with_quota_after_conversion(self):
        data, problems = dm.convert_legacy(LegacyParity.THEN, TODAY)
        self.assertEqual(problems, [])
        for (primary, alternative), (model, drop, fell_back) in LegacyParity.THEN_CASES.items():
            quota = LegacyParity.then_case(primary, alternative)
            expected = run_baseline([pick_case(LegacyParity.THEN, "code-review", 3, None, None, quota, "claude", False,
                                               {})])[0]
            phases, drops, _, lines = self.matrix_answer(LegacyParity.THEN, data, "review.code", 3, None, quota,
                                                         "claude", None, {})
            with self.subTest(primary=primary, alternative=alternative):
                self.assertEqual(phases.get("run", []), self.survivors(expected), lines)
                self.assertEqual(drops, expected["drops"], lines)
                agy = next((e for e in phases.get("run", []) if e[0] == "antigravity"), None)
                if drop is None:
                    self.assertEqual((agy[1], agy[4]), (model, fell_back))
                else:
                    self.assertIsNone(agy)
                    self.assertIn(["antigravity", drop], drops)

    def test_expected_change_review_holder_at_every_level(self):
        text = host(["claude: levels 1-5", "codex: levels 3-5; roles code-review"])
        legacy = run_baseline([pick_case(text, "code-review", 1, None, None, [], "claude", False, {})])[0]
        self.assertIn(["codex", "level 1 outside 3-5"], legacy["drops"])
        data, _ = dm.convert_legacy(text, TODAY)
        phases, _, _, _ = self.matrix_answer(text, data, "review.code", 1, None, [], "claude", None, {})
        # The level-1 code-review default is Terra (Sol is the security-review default).
        self.assertEqual(phases["run"][0][:3], ["codex", "gpt-6.1-terra", "medium"])

    def test_expected_change_level5_plans_first(self):
        text = host(["claude: levels 1-5; model claude-opus-5-5", "codex: levels 1-5"])
        data, _ = dm.convert_legacy(text, TODAY)
        phases, _, _, lines = self.matrix_answer(text, data, "implement.feature", 5, None, [], "claude", None, {})
        self.assertEqual(list(phases), ["plan", "run"], lines)
        legacy = run_baseline([pick_case(text, "implement", 5, None, None, [], "claude", False, {})])[0]
        self.assertEqual(phases["run"], self.survivors(legacy))

    def mechanical_five(self, text):
        """The converted file's `mechanical` answer at level 5 against the baseline's (owner decision 08/12/2026,
        spec answer 34: the level-4 cell's models and efforts, install levels checked against the real level 5)."""
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        legacy = run_baseline([pick_case(text, "mechanical", 5, None, None, [], "claude", False, {})])[0]
        phases, drops, _, lines = self.matrix_answer(text, data, "mechanical", 5, None, [], "claude", None, {})
        self.assertEqual(phases.get("run", []), self.survivors(legacy), lines)
        self.assertEqual(drops, legacy["drops"], lines)
        return phases, drops

    def test_mechanical_level5_drops_a_level4_only_install(self):
        text = host(["claude: levels 1-4; model claude-sonnet-5-5", "codex: levels 1-5"])
        phases, drops = self.mechanical_five(text)
        self.assertEqual([e[:3] for e in phases["run"]], [["codex", "gpt-6.1-terra", "low"]])
        self.assertEqual(drops, [["claude", "level 5 outside 1-4"]])

    def test_mechanical_level5_explicit_cell_filters_by_the_real_level(self):
        data = base()
        data["installs"]["claude"]["levels"] = [1, 4]
        data["rows"]["mechanical"] = {"1-4": [C("claude", "claude-sonnet-5-5", "low"), C("codex", "gpt-6.1-terra",
                                                                                         "low")]}
        lines = answer(data, "mechanical", 5)
        self.assertEqual(tuples(lines), [("codex", "gpt-6.1-terra", "low")], lines)
        self.assertIn("drop claude: level 5 outside 1-4", lines)
        self.assertEqual(tuples(answer(data, "mechanical", 4))[0], ("claude", "claude-sonnet-5-5", "low"))

    def test_mechanical_level5_only_install_is_not_converted(self):
        text = host(["claude: levels 1-5; model claude-sonnet-5-5", "codex: levels 5-5"])
        self.assertEqual(dm.convert_legacy(text, TODAY), (None, ["not converted: mechanical level 5"]))

    def test_mechanical_line_pin_converts_at_level5(self):
        # `mechanical` is no `models` selector (`assignments.KINDS`), so a section pins it only with a line's `model`,
        # the same at every level: answer 34's "pin that changes at level 5" has no legacy form today, and a pin that
        # holds at levels 4 and 5 converts.
        bad = host(["claude: levels 1-5; models claude-haiku-5-5 for mechanical", "codex: levels 1-5"])
        self.assertEqual(dm.convert_legacy(bad, TODAY), (None, ["not converted: unusable"]))
        same = host(["claude: levels 1-5; model claude-haiku-5-5", "codex: levels 1-5"])
        phases, _ = self.mechanical_five(same)
        self.assertEqual(phases["run"][0][:2], ["claude", "claude-haiku-5-5"])

    def test_plan_holder_keeps_its_line_levels(self):
        # J2 lists no class that lets a `plan` holder reach levels its line does not cover.
        text = host(["claude: levels 1-5", "codex: levels 3-5; roles plan"])
        data, _ = dm.convert_legacy(text, TODAY)
        for level in (1, 4):
            legacy = run_baseline([pick_case(text, "plan", level, None, None, [], "claude", False, {})])[0]
            phases, drops, _, lines = self.matrix_answer(text, data, "plan", level, None, [], "claude", None, {})
            self.assertEqual(phases["run"], self.survivors(legacy), lines)
            self.assertEqual(drops, legacy["drops"], lines)

    def test_role_twins_switch_with_quota_after_conversion(self):
        fields = "levels 3-5; model gpt-6.2-sol"
        text = host([f"codex: {fields}; roles plan, code-review, security-review, docs-review, ui-review",
                     f"codexalt: {fields}", "claude: levels 1-5"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        self.assertEqual(data["pools"], {})
        states = ((80, 80), (80, 12), (3, 80))   # ready, below the weekly floor, below the machine threshold
        cases, queries = [], []
        for row in ("plan", "review.code", "review.security", "review.docs", "review.ui"):
            for level in range(3, 6):
                for holder, twin in product(states, repeat=2):
                    quota = [reading("codex", "default", *holder, floor=20),
                             reading("codex", "alt", *twin, floor=20)]
                    cases.append(pick_case(text, dm.LEGACY_KIND[row], level, None, None, quota, "claude", False, {}))
                    queries.append((row, level, holder, twin, quota))
        for (row, level, holder, twin, quota), expected in zip(queries, run_baseline(cases)):
            with self.subTest(row=row, level=level, holder=holder, twin=twin):
                phases, drops, _, lines = self.matrix_answer(text, data, row, level, None, quota, "claude", None, {})
                self.assertEqual(phases.get("run", []), self.survivors(expected), lines)
                self.assertEqual(drops, expected["drops"], lines)

    def test_role_twins_convert_behind_another_family(self):
        # Another family's line above the holder is no twin order problem: real hosts list the coordinator first.
        fields = "levels 3-5; model gpt-6.2-sol"
        text = host(["claudealt: levels 1-5; roles plan", f"codex: {fields}; roles code-review, security-review",
                     f"codexalt: {fields}", "antigravity: levels 1-5"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        cases, queries = [], []
        for row, level in product(("review.code", "review.security"), range(3, 6)):
            for holder, twin in product(((80, 80), (80, 12), (3, 80)), repeat=2):
                quota = [reading("codex", "default", *holder, floor=20), reading("codex", "alt", *twin, floor=20)]
                cases.append(pick_case(text, dm.LEGACY_KIND[row], level, None, None, quota, "claude", False, {}))
                queries.append((row, level, holder, twin, quota))
        for (row, level, holder, twin, quota), expected in zip(queries, run_baseline(cases)):
            with self.subTest(row=row, level=level, holder=holder, twin=twin):
                phases, _, _, lines = self.matrix_answer(text, data, row, level, None, quota, "claude", None, {})
                codex = [run for run in phases.get("run", []) if run[0].startswith("codex")]
                self.assertEqual(codex, [run for run in self.survivors(expected) if run[0].startswith("codex")], lines)

    def test_plan_twins_follow_the_holder_in_assignment_order(self):
        fields = "levels 3-5; model gpt-6.2-sol"
        text = host(["claude: levels 1-5", f"codexthird: {fields}", f"codex: {fields}; roles plan",
                     f"codexalt: {fields}"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        _, cell = dm.row_cell(data, "plan", 4)
        self.assertEqual([item["install"] for item in cell], ["codex", "codexthird", "codexalt", "claude"])
        quota = [reading("codex", "default", five=3), reading("codex", "third", five=20),
                 reading("codex", "alt", five=90)]
        expected = run_baseline([pick_case(text, "plan", 4, None, None, quota, "claude", False, {})])[0]
        phases, drops, _, lines = self.matrix_answer(text, data, "plan", 4, None, quota, "claude", None, {})
        self.assertEqual(phases["run"], self.survivors(expected), lines)
        self.assertEqual(drops, expected["drops"], lines)

    def test_review_twin_cannot_inherit_the_holders_explicit_pin(self):
        fields = "levels 3-5; model gpt-6.2-sol"
        text = host([f"codex: {fields}; roles code-review", f"codexalt: {fields}", "claude: levels 1-5"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        _, cell = dm.row_cell(data, "review.code", 3)
        self.assertEqual(cell[:2], [C("codex", "gpt-6.2-sol", "medium"),
                                   C("codexalt", "gpt-6.2-sol", "medium", pin="default")])
        authors = {"codex": "gpt-6.1-terra"}
        phases, _, _, lines = self.matrix_answer(text, data, "review.code", 3, None, [], "claude", authors, {})
        self.assertEqual([run[0] for run in phases["run"]], ["codex", "claude"], lines)
        quota = [reading("codex", "default", five=3)]
        phases, drops, _, lines = self.matrix_answer(text, data, "review.code", 3, None, quota, "claude", authors, {})
        self.assertEqual([run[0] for run in phases["run"]], ["claude"], lines)
        self.assertIn(["codexalt", "author family"], drops)

    def test_reversed_pinned_review_twins_convert_and_drop_below_floor(self):
        fields = "levels 3-5; model gpt-6.2-sol"
        text = host([f"codexalt: {fields}", f"codex: {fields}; roles code-review"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        for quota in ([], [reading("codex", label, week=12, floor=20) for label in ("default", "alt")]):
            expected = run_baseline([pick_case(text, "code-review", 3, None, None, quota, "claude", False, {})])[0]
            phases, drops, _, lines = self.matrix_answer(text, data, "review.code", 3, None, quota,
                                                         "claude", None, {})
            self.assertEqual(phases.get("run", []), self.survivors(expected), lines)
            self.assertCountEqual(drops, expected["drops"], lines)

    def test_typed_call_with_no_line_of_the_type_is_routes_step_2(self):
        # Finding 2 of the code review, answered with the spec: part E1 makes `route.md` step 2 (run `pick` again
        # without `--type` when no line lists the type) a resolver rule. The baseline side composes that step.
        text = host(["claude: levels 1-5; model claude-opus-5-5", "codex: levels 1-5"])
        data, _ = dm.convert_legacy(text, TODAY)
        typed, untyped = run_baseline([pick_case(text, "implement", 3, "video", None, [], "claude", False, {}),
                                       pick_case(text, "implement", 3, None, None, [], "claude", False, {})])
        self.assertEqual(typed["lines"], [dm.NO_SURVIVORS])
        phases, _, _, lines = self.matrix_answer(text, data, "implement.feature", 3, "video", [], "claude", None, {})
        self.assertEqual(phases["run"], self.survivors(untyped))
        self.assertTrue(all("type-fallback" in line for line in lines if " effort=" in line))

    def test_conversion_writes_no_extra_candidate_and_passes_check(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; model gpt-6.2-sol; roles code-review"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        self.assertEqual(data["source"]["legacy_digest"], dm.legacy_digest(text))
        dm.check(raw(data), text, TODAY)
        choices = run_baseline([pick_case(text, "code-review", level, None, None, [], "claude", False, {})
                                for level in range(1, 6)])
        covered = []
        for key, cell in data["rows"]["review.code"].items():
            low, _, high = key.partition("-")
            levels = range(int(low), int(high or low) + 1)
            covered += levels
            self.assertEqual([c["install"] for c in cell], ["codex", "claude"], key)
            self.assertNotIn("pin", cell[0])
            self.assertEqual(cell[1].get("pin"), "default")
            for level in levels:
                codex = next(s for s in choices[level - 1]["survivors"] if s[0] == "codex")
                self.assertEqual((cell[0]["model"], cell[0]["effort"]), tuple(codex[1:3]), (key, level))
        self.assertEqual(sorted(covered), [1, 2, 3, 4, 5])


if __name__ == "__main__":
    unittest.main()
