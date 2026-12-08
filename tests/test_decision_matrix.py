"""Tests for the dark resolver `decision_matrix.py` (docs/specs/decision-matrix.md, pull request 1 of part L).

Synthetic hosts, files and quota readings only: no program runs, no network, no environment is read or printed.
"""
import contextlib
import copy
import io
import json
import random
import re
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.decision_matrix_fixture import (ROOT, am, baseline_pick, dm, generated, host, legacy_answer, machine, rc,
                                           reach, reading, stamp)

TODAY = date(2026, 12, 8)
BARE = machine() + reach()  # a host config with no `## Assignment matrix`
EXAMPLE = ROOT / "tests/fixtures/decision-matrix-example.json"
KIND_ROW = {"implement": "implement.feature", "code-review": "review.code", "security-review": "review.security",
            "docs-review": "review.docs", "ui-review": "review.ui", "plan": "plan", "navigator": "advisor.goal",
            "mechanical": "mechanical"}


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


class Defaults(unittest.TestCase):
    """`matrix_defaults.json` was generated once from today's `MATRIX` and constants (part E6)."""

    def test_rows_equal_run_choice_matrix(self):
        for kind, families in rc.MATRIX.items():
            table = dm.D["kinds"][dm.D["kind_alias"].get(kind, kind)]
            for family, rows in families.items():
                for level in range(1, 6):
                    with self.subTest(kind=kind, family=family, level=level):
                        self.assertEqual(tuple(table[family][level - 1]), tuple(rows[level]))

    def test_constants_equal_run_choice(self):
        self.assertEqual(dm.UNAVAILABLE.pattern, rc.EXCLUDED.pattern)
        self.assertEqual(dm.FRONTIER.pattern, rc.FRONTIER.pattern)
        self.assertEqual(dm.SUFFIX.pattern, rc.SUFFIX.pattern)
        self.assertEqual(dm.LEVEL_FLOOR, rc.LEVEL_FLOOR)
        self.assertEqual(dm.TOP, rc.TOP)
        self.assertEqual(dm.SCALE, rc.EFFORTS)
        self.assertEqual(tuple(dm.VISUAL["types"]), rc.VISUAL_TYPES)
        for level in range(1, 6):
            self.assertEqual(dm.D["ceiling"][str(level)], "medium" if level <= 3 else "high")

    def test_catalog_ladders_equal_review_route(self):
        from tests.decision_matrix_fixture import rr
        for family, ranks in rr.MODEL_RANKS.items():
            self.assertEqual(dm.FAM[family]["ranks"], ranks)

    def test_codex_effort_words_have_no_light(self):
        self.assertNotIn("light", dm.FAM["codex"]["words"])
        self.assertIn("ultra", dm.FAM["codex"]["never"])

    def test_defaults_command_prints_the_table(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dm.main(["defaults"]), 0)
        text = out.getvalue()
        self.assertTrue(text.startswith(f"defaults version {dm.D['version']}"))
        self.assertIn("implement.feature 3: claude claude-sonnet-5-5 medium | codex gpt-6.2-sol medium", text)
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
        too_many = [C("claude", "claude-sonnet-5-5", "medium")] * 9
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
            "too many candidates": self.mutated(lambda d: fix(d).update({"1-4": too_many})),
        }

    def test_one_refusal_per_class(self):
        cases = self.cases()
        for cls, data in cases.items():
            with self.subTest(cls=cls):
                self.assertEqual(self.refused(data), cls)
        unsafe = dm.source_state(BARE, None, TODAY, unsafe=True)
        self.assertEqual((unsafe.state, unsafe.cls), ("invalid", "unsafe file"))
        self.assertEqual(set(cases) | {"unsafe file"}, set(dm.CLASSES))

    def test_when_across_installs_is_misplaced(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"][1]["when"] = "then"
        self.assertEqual(self.refused(data), "when misplaced")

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
        self.assertEqual(lines[1:], [dm.NO_PREFERENCE])

    def test_legacy(self):
        source = dm.source_state(self.LEGACY, None, TODAY)
        self.assertEqual((source.state, source.legacy), ("legacy", True))
        lines = dm.resolve_lines(dm.Context(self.LEGACY, None, "legacy"), source, "implement.feature", 3)
        self.assertEqual(tuples(lines), [("claude", "claude-sonnet-5-5", "medium"), ("codex", "gpt-6.2-sol", "medium")])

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
        self.assertEqual(tuples(lines)[0], ("claude", "claude-sonnet-5-5", "medium"))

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
        self.assertNotIn(dm.NO_PREFERENCE, lines)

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
        self.assertEqual(found[0], ("claude", "claude-sonnet-5-5", "medium"))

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
        self.assertEqual((default3[0][1], default3[0][2]["effort"]), ("claude-opus-5-5", "medium"))
        default2 = runnable(answer(data, "implement.feature", 2, ui=True))
        self.assertEqual(default2[0][1], "claude-sonnet-5-5")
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
                             outs=[("dispatch", "claude", "claude-haiku-5-5")])
        self.assertEqual(blocked[1:], ["no eligible candidate", "drop claude: out of quota (dispatch)"])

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
        self.assertEqual(len(nxt), 1)
        self.assertNotIn(nxt[0], [("codex", "gpt-6.2-sol", "high"), ("codex", "gpt-6.2-sol", "medium")])
        self.assertEqual(nxt[0][2], "medium")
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
                                                                                 "claude-sonnet-5-5", "medium"))
        self.assertEqual(tuples(lines)[0], ("claude", "claude-sonnet-5-5", "high"))
        baseline = rc.choice("claude", None, "implement", 3, None, True)
        self.assertEqual(baseline[:2], ("claude-sonnet-5-5", "high"))


class OutAtDispatch(unittest.TestCase):
    """Part D5, candidate out at dispatch: both sources survive a later resolve through the caller's list."""

    def test_dispatch_and_reading_exclusions(self):
        data = base()
        data["rows"]["review.code"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium"),
                                               C("antigravity", "gemini-4-neon", "medium"),
                                               C("claude", "claude-opus-5-5", "medium")]}
        first = tuples(answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"}))
        self.assertEqual(first[0], ("codex", "gpt-6.2-sol", "medium"))
        again = answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"},
                       outs=[("dispatch", "codex", "gpt-6.2-sol")])
        self.assertIn("drop codex: out of quota (dispatch)", again)
        self.assertEqual(tuples(again)[0][0], "antigravity")
        later = answer(data, "review.code", 3, authors={"claude": "claude-opus-5-5"},
                       outs=[("dispatch", "codex", "gpt-6.2-sol"), ("reading", "antigravity", "gemini-4-neon")])
        self.assertIn("drop antigravity: out of quota (reading)", later)
        self.assertIn("drop claude: author family", later)
        self.assertEqual(tuples(later), [])
        self.assertFalse(any("needs-yes" in line for line in again))

    def test_reading_exclusion_refused_off_review_rows(self):
        out = io.StringIO()
        with mock.patch.object(dm, "host_text", return_value=BARE), \
                mock.patch.object(dm, "read_file", return_value=(raw(base()), False)), \
                contextlib.redirect_stdout(out):
            code = dm.main(["resolve", "--row", "implement.fix", "--level", "2", "--out",
                            "reading:codex:gpt-6.2-sol"], today=TODAY)
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue().strip(), "--out reading applies to review rows only")

    def test_higher_tier_next_candidate_needs_yes_outside_a_lease(self):
        data = base()
        data["rows"]["implement.fix"]["1-4"] = [C("codex", "gpt-6.2-sol", "medium"),
                                                C("claude", "claude-opus-5-5", "medium")]
        found = runnable(answer(data, "implement.fix", 3, outs=[("dispatch", "codex", "gpt-6.2-sol")]))
        self.assertIn("needs-yes", found[0][2]["flags"])
        leased = runnable(answer(data, "implement.fix", 3, outs=[("dispatch", "codex", "gpt-6.2-sol")],
                                 lease_hosts={"claude", "codex"}))
        self.assertNotIn("needs-yes", leased[0][2]["flags"])


class Families(unittest.TestCase):
    """Part E8 fields on resolved candidates."""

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
        self.assertEqual(tuples(lines), [("antigravity", "gemini-4-carbon-medium", "medium"),
                                         ("claude", "claude-opus-5-5", "medium")])
        code, lines = run_main(["configured", "--models"], BARE, data)
        self.assertIn("gpt-6.2-astra", lines)
        self.assertIn("claude-fable-5-2", lines)  # a retry's model step
        code, lines = run_main(["potential", "--row", "review.ui"], BARE, data)
        self.assertIn("antigravity pool=- model=gemini-4-carbon-medium quota=antigravity", lines)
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

    def test_no_program_and_no_network(self):
        source = (ROOT / "scripts/decision_matrix.py").read_text()
        for word in ("subprocess", "socket", "urllib", "http.client", "os.system", "os.environ"):
            self.assertNotIn(word, source)

    def test_copies_match(self):
        for name in ("decision_matrix.py", "matrix_defaults.json"):
            first = (ROOT / "scripts" / name).read_bytes()
            for folder in ("skills/delegate/scripts", "skills/review-gate/scripts"):
                self.assertEqual((ROOT / folder / name).read_bytes(), first, f"{folder}/{name}")


class OverrideRules(unittest.TestCase):
    """Part E2a: a project override only reorders or removes the user's own implementation and plan tuples."""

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

    def test_override_reorders(self):
        data = base()
        ctx, source = ctx_of(data)
        ctx.override = {"rows": {"implement.fix": {"1-4": list(reversed(data["rows"]["implement.fix"]["1-4"]))}}}
        lines = dm.resolve_lines(ctx, source, "implement.fix", 2)
        self.assertEqual(tuples(lines)[0], ("codex", "gpt-6.2-sol", "medium"))


# ---------------------------------------------------------------------------------------------------------------
# Part J3: both parity proofs against the pinned baseline (the scripts at the `origin/main` commit this branch
# starts from, which this pull request does not edit).
# ---------------------------------------------------------------------------------------------------------------

def legacy_runs_view(text, quota, kind, level, work_type=None):
    return [(r.agent, r.listed, r.model, r.effort, r.drop, r.fell_back)
            for r in dm.legacy_runs(text, list(quota), kind, level, work_type)]


def baseline_runs_view(text, quota, kind, level, work_type=None):
    return [(r.agent, r.listed, r.model, r.effort, r.drop, r.fell_back)
            for r in rc.runs(text, list(quota), kind, level, work_type)]


class LegacyParity(unittest.TestCase):
    """J3 proof 1: the resolver in state `legacy` answers exactly as the baseline scripts do."""

    def same(self, text, quota=(), authors=None, coordinator="claude", counts=None, levels=range(1, 6),
             types=(None, "frontend", "transcription")):
        for kind, row in KIND_ROW.items():
            for level in levels:
                for work_type in types:
                    for retry in (False, True):
                        expected = baseline_pick(text, kind, level, work_type, authors, quota, coordinator, retry,
                                                 counts or {})
                        note, entries, drops = legacy_answer(text, row, level, work_type, authors, quota, coordinator,
                                                             retry, counts or {})
                        with self.subTest(kind=kind, level=level, work_type=work_type, retry=retry):
                            self.assertEqual((entries, drops), expected[1:])
                            self.assertEqual(note, "matrix invalid" if expected[0] == "invalid" else None)

    def test_generated_hosts(self):
        rng = random.Random(20261208)
        count = 0
        for text, installs, quota, coordinator, authors, counts in generated(1500, 20261208):
            count += 1
            kind = rng.choice(list(KIND_ROW))
            for level in range(1, 6):
                work_type = rng.choice([None, None, "frontend", "transcription"])
                retry = rng.random() < .3
                expected = baseline_pick(text, kind, level, work_type, authors, quota, coordinator, retry, counts)
                note, entries, drops = legacy_answer(text, KIND_ROW[kind], level, work_type, authors, quota,
                                                     coordinator, retry, counts)
                if (entries, drops) != expected[1:]:
                    self.fail(f"host {count} kind {kind} level {level}: {(entries, drops)} != {expected[1:]}")
        self.assertGreaterEqual(count, 1500)

    def test_domain_selectors(self):
        self.same(host(["claude: levels 1-5; works on frontend; models claude-opus-5-5 for implement, frontend"
                        " | claude-sonnet-5-5 for implement", "codex: levels 1-5"]))

    def test_pin_provenance(self):
        self.same(host(["claude: levels 1-5", "codex: levels 1-3; roles code-review",
                        "antigravity: levels 1-5; model gemini-4-neon; roles security-review"]),
                  authors={"claude": "claude-sonnet-5-5"})

    def test_line_order_absent_levels_and_invalid(self):
        self.same(host(["codex: levels 2-4", "claude: levels 3-5", "antigravity: levels 1-1"]))
        self.same(host(["claude: levels 6-7"]))
        self.same(machine() + reach())

    def test_quota_floors_and_two_author_families(self):
        text = host(["claude: levels 1-5", "claudealt: levels 1-5", "codex: levels 1-5", "codexalt: levels 1-5"])
        for quota in ([reading("claude", "default", five=3)], [reading("codex", "default", week=15, floor=20)],
                      [reading("claude", "default", five=40), reading("claude", "alt", five=95)]):
            self.same(text, quota=quota, authors={"claude": "claude-sonnet-5-5", "codex": None}, levels=(3, 5),
                      types=(None,))

    THEN = host(["antigravity: levels 1-5; models gemini-4-neon then claude-opus-5-5 for code-review",
                 "codex: levels 1-5"])

    def then_case(self, primary, alternative):
        """Quota lines with the primary (gemini pool) and alternative (claude-gpt pool) in the given states."""
        now = datetime.now(timezone.utc)
        soon, later = stamp(now + timedelta(hours=2)), stamp(now + timedelta(days=3))
        parts = []
        for pool, state in (("gemini", primary), ("claude-gpt", alternative)):
            five = 0 if state == "out" else 80
            week = 10 if state == "reserve" else 80
            parts += [f"{pool} 5h: {five}% remaining, resets {soon}", f"{pool} weekly: {week}% remaining, resets {later}"]
        return [f"Quota agy/default: measured {stamp(now - timedelta(minutes=5))}; " + "; ".join(parts)
                + "; weekly floor 20%"]

    def test_then_transitions(self):
        # Antigravity reads the effort from the model id only, so the suffixless `then` pin gets the routed suffix
        # (`run_choice.choice`, "suffix-added").
        cases = {("ready", "ready"): ("gemini-4-neon-medium", None),
                 ("out", "ready"): ("claude-opus-5-5-medium", None),
                 ("reserve", "ready"): ("claude-opus-5-5-medium", None),
                 ("reserve", "reserve"): ("gemini-4-neon-medium", "below weekly floor"),
                 ("out", "out"): ("gemini-4-neon-medium", "out of quota"),
                 ("out", "reserve"): ("claude-opus-5-5-medium", "out of quota"),
                 ("reserve", "out"): ("gemini-4-neon-medium", "out of quota")}
        for (primary, alternative), (model, drop) in cases.items():
            quota = self.then_case(primary, alternative)
            states = [dm.quota_of(quota, "antigravity", m) for m in ("gemini-4-neon-medium", "claude-opus-5-5")]
            self.assertEqual(states, [{"ready": "ok"}.get(s, s) for s in (primary, alternative)])
            with self.subTest(primary=primary, alternative=alternative):
                found = legacy_runs_view(self.THEN, quota, "code-review", 3)
                self.assertEqual(found, baseline_runs_view(self.THEN, quota, "code-review", 3))
                agy = next(item for item in found if item[0] == "antigravity")
                self.assertEqual((agy[2], agy[4]), (model, drop))
                self.same(self.THEN, quota=quota, levels=(3,), types=(None,))


# The legacy side of the advisor cases is the procedure the `advisor` references describe at the baseline: a named
# agent, the `advisor` role holder of another family, then `route_pick.py pick --kind advisor`'s first other-family
# line (ordinary advice only), then contrast; choose mode takes the choose tuple and the strong-tier floor.

ADVICE_HOST = host(["claude: levels 1-5", "antigravity: levels 1-5", "codex: levels 1-5; roles advisor"])


def first_advice(text, row, level, coordinator="claude", lease=None, named=None, quota=(), data=None):
    source = dm.source_state(text, None if data is None else raw(data), TODAY)
    ctx = dm.Context(text, source.data, source.state, coordinator, list(quota), lease_hosts=lease, named=named)
    lines = dm.resolve_lines(ctx, source, row, level)
    return tuples(lines), lines


class AdvisorParity(unittest.TestCase):
    """J3 named cases for the `advisor` role holder in advice, choose mode and the committee, in both states."""

    def converted(self, text):
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        return data

    def both(self, text, row, level, **kwargs):
        legacy, _ = first_advice(text, row, level, **kwargs)
        matrix, _ = first_advice(text, row, level, data=self.converted(text), **kwargs)
        return legacy, matrix

    def test_holder_not_first_line(self):
        for row, expected in (("advisor", ("codex", "gpt-6.2-sol", "medium")),
                              ("advisor.choose", ("codex", "gpt-6.2-sol", "medium"))):
            legacy, matrix = self.both(ADVICE_HOST, row, 3)
            self.assertEqual(legacy[0], expected)
            self.assertEqual(matrix[0], expected)
        baseline = rc.choice("codex", None, "advisor", 3)
        self.assertEqual(baseline[:2], ("gpt-6.2-sol", "medium"))

    def test_holder_ineligible_by_family_lease_and_quota(self):
        own = host(["claude: levels 1-5; roles advisor", "antigravity: levels 1-5", "codex: levels 1-5"])
        legacy, matrix = self.both(own, "advisor", 3)
        result = rc.runs(own, [], "advisor", 3, None, "claude")
        first_other = next(r for r in result if r.family != "claude" and r.drop is None)
        self.assertEqual(legacy[0][:2], (first_other.agent, first_other.model))
        self.assertEqual(matrix[0][0], legacy[0][0])
        legacy, matrix = self.both(ADVICE_HOST, "advisor.choose", 3, lease={"antigravity"})
        self.assertEqual(legacy[0], ("antigravity", "gemini-4-neon-medium", "medium"))
        self.assertEqual(matrix[0], legacy[0])
        out = [reading("codex", "default", five=0)]
        legacy, matrix = self.both(ADVICE_HOST, "advisor", 3, quota=out)
        self.assertEqual(legacy[0][0], "antigravity")
        self.assertEqual(matrix[0][0], "antigravity")

    def test_choose_mode_takes_contrast_not_the_pick_order(self):
        text = host(["claude: levels 1-5", "antigravity: levels 1-5", "codex: levels 1-5", "zcode: levels 1-5; "
                     "roles advisor"], present=("claude", "codex", "antigravity", "zcode"))
        for state in ("legacy", "matrix"):
            data = self.converted(text) if state == "matrix" else None
            choose, lines = first_advice(text, "advisor.choose", 3, lease={"codex", "antigravity"}, data=data)
            self.assertEqual(choose[0], ("codex", "gpt-6.2-sol", "medium"), (state, lines))
        ordinary = rc.runs(text, [], "advisor", 3, None, "claude")
        pick_first = next(r.agent for r in ordinary if r.family not in ("claude", "zcode") and r.drop is None)
        self.assertEqual(pick_first, "antigravity")

    def test_low_level_codex_contrast(self):
        text = host(["claude: levels 1-5; roles advisor", "codex: levels 1-5"], present=("claude", "codex"))
        for state in ("legacy", "matrix"):
            data = self.converted(text) if state == "matrix" else None
            choose, lines = first_advice(text, "advisor.choose", 1, data=data)
            self.assertEqual(choose, [("codex", "gpt-6.2-sol", "medium")], (state, lines))

    def test_named_agent(self):
        for state in ("legacy", "matrix"):
            data = self.converted(ADVICE_HOST) if state == "matrix" else None
            named, _ = first_advice(ADVICE_HOST, "advisor", 3, named="antigravity", data=data)
            self.assertEqual(named[0], ("antigravity", "gemini-4-neon-medium", "medium"), state)
            choose, _ = first_advice(ADVICE_HOST, "advisor.choose", 3, named="antigravity", data=data)
            self.assertEqual(choose[0], ("antigravity", "gemini-4-neon-medium", "medium"), state)
            own, lines = first_advice(ADVICE_HOST, "advisor.choose", 3, named="claude", data=data)
            self.assertIn("drop claude: coordinator family", lines, state)
            self.assertEqual(own[0][0], "codex", state)

    def test_named_install_absent_from_the_converted_row(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; roles advisor"], present=("claude", "codex",
                                                                                         "antigravity"))
        data = self.converted(text)
        self.assertNotIn("antigravity", json.dumps(data["rows"]["advisor.choose"]))
        for state, file in (("legacy", None), ("matrix", data)):
            choose, _ = first_advice(text, "advisor.choose", 3, named="antigravity", data=file)
            self.assertEqual(choose[0], ("antigravity", "gemini-4-neon-medium", "medium"), state)

    def test_level5_holder_pinned_to_sol(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; model gpt-6.2-sol; roles advisor"],
                    present=("claude", "codex"))
        for state in ("legacy", "matrix"):
            data = self.converted(text) if state == "matrix" else None
            choose, lines = first_advice(text, "advisor.choose", 5, data=data)
            self.assertEqual(choose[0], ("codex", "gpt-6.2-sol", "medium"), (state, lines))

    def test_missing_choose_row_in_a_confirmed_matrix(self):
        data = base()
        text = machine(present=("claude", "codex")) + reach()
        data["installs"] = {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]}}
        data["pools"] = {}
        data["rows"]["implement.fix"]["5"]["run"][1] = C("codex", "gpt-6.2-astra", "medium")
        choose, lines = first_advice(text, "advisor.choose", 1, data=data)
        self.assertEqual(choose, [("codex", "gpt-6.2-sol", "medium")], lines)

    def test_committee(self):
        for state in ("legacy", "matrix"):
            data = self.converted(ADVICE_HOST) if state == "matrix" else None
            _, lines = first_advice(ADVICE_HOST, "committee", 3, data=data)
            seats = [(line.split()[0], re.search(r"seat=(\w+)", line)[1]) for line in lines if " seat=" in line]
            self.assertEqual(seats[0], ("claude", "coordinator"), state)
            self.assertEqual(seats[1], ("codex", "other"), state)
        alone = host(["claude: levels 1-5"], present=("claude",))
        _, lines = first_advice(alone, "committee", 3)
        self.assertIn("committee unavailable: one family", lines)


class ConversionParity(unittest.TestCase):
    """J3 proof 2: the converted file, resolved in state `matrix`, differs from the legacy reader only in the classes
    J2 lists."""

    def pair(self, text, row, level, work_type=None, quota=(), authors=None):
        data, problems = dm.convert_legacy(text, TODAY)
        if data is None:
            return None
        source = dm.source_state(text, raw(data), TODAY)
        self.assertEqual(source.state, "matrix")
        legacy_source = dm.source_state(text, None, TODAY)
        ctx = dm.Context(text, None, "legacy", "claude", list(quota), authors=authors)
        legacy = tuples(dm.resolve_lines(ctx, legacy_source, row, level, work_type))
        ctx = dm.Context(text, data, "matrix", "claude", list(quota), authors=authors)
        matrix = tuples(dm.resolve_lines(ctx, source, row, level, work_type))
        return legacy, matrix

    def classify(self, text, row, level):
        """The J2 class a (row, level) may differ by, or None when it must be equal."""
        matrix = am.parse(text)
        kind = dm.LEGACY_KIND.get(row)
        holder = matrix.roles.get(kind) if kind and (kind == "plan" or kind.endswith("-review")) else None
        if row.startswith("implement.") and level == 5:
            return "level-5 plan"
        if row in dm.VOLUME:
            return "volume cap"
        if holder and row.startswith("review."):
            return "review holder"
        if row == "plan" and holder:
            return "review holder"
        return None

    def test_generated_hosts_differ_only_by_class(self):
        rows = ["implement.feature", "implement.migrate", "review.code", "review.security", "plan"]
        checked = differed = 0
        rng = random.Random(7)
        for text, installs, quota, coordinator, authors, counts in generated(400, 20261209):
            row = rng.choice(rows)
            for level in range(1, 6):
                found = self.pair(text, row, level)
                if found is None:
                    break
                checked += 1
                legacy, matrix = found
                if legacy != matrix:
                    differed += 1
                    self.assertIsNotNone(self.classify(text, row, level), (text, row, level, legacy, matrix))
        self.assertGreater(checked, 500)

    def test_then_slot_switches_with_quota_after_conversion(self):
        parity = LegacyParity()
        for primary, alternative in (("ready", "ready"), ("out", "ready"), ("reserve", "ready"),
                                     ("reserve", "reserve"), ("out", "out"), ("out", "reserve"), ("reserve", "out")):
            quota = parity.then_case(primary, alternative)
            legacy, matrix = self.pair(LegacyParity.THEN, "review.code", 3, quota=quota)
            with self.subTest(primary=primary, alternative=alternative):
                self.assertEqual(matrix, legacy)

    def test_expected_change_review_holder_at_every_level(self):
        text = host(["claude: levels 1-5", "codex: levels 3-5; roles code-review"])
        legacy, matrix = self.pair(text, "review.code", 1, authors={"claude": None})
        self.assertNotIn("codex", [t[0] for t in legacy])
        self.assertEqual(matrix[0][0], "codex")

    def test_expected_change_level5_plans_first(self):
        text = host(["claude: levels 1-5; model claude-opus-5-5", "codex: levels 1-5"])
        legacy, matrix = self.pair(text, "implement.feature", 5)
        self.assertGreater(len(matrix), len(legacy))

    def test_conversion_writes_no_extra_candidate_and_passes_check(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5; model gpt-6.2-sol; roles code-review"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        self.assertEqual(data["source"]["legacy_digest"], dm.legacy_digest(text))
        dm.check(raw(data), text, TODAY)
        # The pinned holder keeps its capped effort per level (part J2), so cells split where the effort changes.
        covered = []
        for key, cell in data["rows"]["review.code"].items():
            low, _, high = key.partition("-")
            levels = range(int(low), int(high or low) + 1)
            covered += levels
            self.assertEqual([c["install"] for c in cell], ["codex", "claude"], key)
            self.assertNotIn("pin", cell[0])
            self.assertEqual(cell[1].get("pin"), "default")
            for level in levels:
                self.assertEqual((cell[0]["model"], cell[0]["effort"]),
                                 rc.choice("codex", "gpt-6.2-sol", "code-review", level)[:2], (key, level))
        self.assertEqual(sorted(covered), [1, 2, 3, 4, 5])


if __name__ == "__main__":
    unittest.main()
