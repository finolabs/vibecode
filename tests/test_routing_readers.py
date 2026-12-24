"""Reader tests of docs/specs/decision-matrix.md part G2 for the routing consumers moved onto the resolver in spec pull
request 2: `route_pick.py pick`, the `run_choice.py` wrappers, `review_route.py`, `review_config.py`,
`session_start.py`, and the adapter boundary of part G4 item 2 (synthetic hosts, files and installs only)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account
from tests.decision_matrix_fixture import ROOT, host, load, machine, reach, rc, reading, rp, rr

dm = rp.dm  # the module the consumers import (the fixture's `dm` is a separate load of the same file)

TODAY = date(2026, 12, 9)


def setUpModule():
    # Synthetic routing cases supply their own model evidence, independent of the local CLI cache.
    unittest.enterModuleContext(mock.patch.object(dm.quota_probe, "offered_models", return_value=None))


def printed(text, kind="implement", level=3, **kwargs):
    return rp.lines(rp.pick(text, kwargs.pop("work_type", None), level, kind=kind, **kwargs), "claude")


class ResolverIsTheAuthority(unittest.TestCase):
    def test_pick_calls_the_resolver(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5"])
        with mock.patch.object(dm, "legacy_pick", wraps=dm.legacy_pick) as spy:
            found = rp.pick(text, None, 3, kind="code-review", author="claude", author_model="claude-sonnet-5-5")
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(spy.call_args.args[4], {"claude": "claude-sonnet-5-5"})
        self.assertEqual([agent for agent, _ in found.survivors], ["codex"])

    def test_run_choice_wrappers_are_the_resolvers(self):
        self.assertIs(rc.choice, dm.legacy_choice)
        self.assertIs(rc.cell, dm.legacy_cell)
        self.assertIs(rc.install_labels, dm.install_labels)
        self.assertIs(rp.install_labels, dm.install_labels)
        text = host(["claude: levels 1-5", "antigravity: levels 1-5; model gemini-4-neon"])
        with mock.patch.object(dm, "legacy_runs", wraps=dm.legacy_runs) as spy:
            runs = rc.runs(text, [], "code-review", 3)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual([(r.agent, r.pool) for r in runs], [("claude", None), ("antigravity", "gemini")])
        self.assertEqual(rp.MATRIX["implement"]["claude"][3], ("claude-sonnet-5-6", "medium"))

    def test_row_keys_are_aliases_of_the_old_words(self):
        text = host(["claude: levels 1-5", "codex: levels 1-5"])
        self.assertEqual(printed(text, "review.code"), printed(text, "code-review"))
        self.assertEqual(printed(text, "implement.fix"), printed(text, "implement"))
        self.assertEqual(printed(text, "implement", shape="migrate"), printed(text, "implement"))
        self.assertEqual(printed(text, "advisor.goal"), printed(text, "advisor"))
        # The navigator kind word was retired into advisor goal (a27f3d74).
        with self.assertRaises(ValueError):
            rp.legacy_kind("navigator")
        with self.assertRaises(ValueError):
            rp.pick(text, None, 3, kind="review.code", shape="fix")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            rp.main(["pick", "--kind", "review.code", "--shape", "fix", "--level", "3"])


NONE = ["claude claude-sonnet-5-6 effort=medium why=default-row,level-3 self",
        "codex gpt-6.2-sol effort=medium why=default-row,level-3",
        "antigravity gemini-helium-medium effort=medium why=default-row,level-3"]  # part E7: the default rows


class SourceStates(unittest.TestCase):
    def test_none_answers_from_the_default_rows(self):
        self.assertEqual(printed(machine() + reach()), NONE)

    def test_legacy(self):
        text = host(["codex: levels 1-5", "claude: levels 1-5"])
        lines = printed(text)
        self.assertEqual(lines[0].split()[:3], ["codex", "gpt-6.2-sol", "effort=medium"])
        self.assertTrue(lines[1].endswith(" self"))

    def test_invalid_section(self):
        self.assertEqual(printed(host(["claude: levels 6-7"])), [rp.LEGACY_INVALID])

    def test_valid_section_with_no_survivor(self):
        text = host(["claude: levels 4-5"])
        self.assertEqual(printed(text, level=2), [rp.NO_SURVIVORS, "drop claude: level 2 outside 4-5"])


class IneligibleCandidates(unittest.TestCase):
    def test_below_level_floor_and_unavailable_pins_take_the_table(self):
        text = host(["claude: levels 1-5; model claude-fable-5-2", "codex: levels 1-5; model gpt-6-sol"])
        lines = printed(text)
        self.assertIn("claude claude-sonnet-5-6 effort=medium why=below-level-pin,matrix-implement-3,level-3", lines[0])
        self.assertIn("codex gpt-6.2-sol effort=medium why=excluded-pin,matrix-implement-3,level-3", lines[1])

    def test_out_of_quota_and_one_install_per_family(self):
        text = host(["claude: levels 1-5", "claudealt: levels 1-5", "codex: levels 1-5"])
        lines = printed(text, quota_lines=[reading("codex", "default", five=0)])
        self.assertEqual(lines, ["claude claude-sonnet-5-6 effort=medium why=matrix-implement-3,level-3 self",
                                 "drop claudealt: earlier eligible install of the same family",
                                 "drop codex: out of quota"])


class ReviewHolderEveryLevel(unittest.TestCase):
    """AC4 (decision B14): a review role holder whose implementation levels are 3-5 is offered for level-1 and level-2
    reviews once the matrix is confirmed; the legacy reader keeps today's line levels (part J3)."""

    def test_holder_reviews_levels_one_and_two(self):
        text = host(["claude: levels 1-5", "codex: levels 3-5; roles code-review"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        source = dm.source_state(text, json.dumps(data).encode(), TODAY)
        self.assertEqual(source.state, "matrix")
        for level in (1, 2):
            ctx = dm.Context(text, data, "matrix", "claude", [], authors={"claude": "claude-sonnet-5-5"})
            lines = dm.resolve_lines(ctx, source, "review.code", level)
            with self.subTest(level=level):
                self.assertTrue(lines[1].startswith("codex gpt-6.1-terra effort=medium "), lines)
            self.assertIn("drop codex: level %d outside 3-5" % level, printed(text, "code-review", level))


# ---------------------------------------------------------------------------------------------------------------
# Source states of part E7 for every reader (coordinator decisions 09/12/2026, points 1, 2 and 5).
# ---------------------------------------------------------------------------------------------------------------

import review_config as config  # noqa: E402  the copy route_pick and review_route import

BARE = machine() + reach()  # no `## Assignment matrix`
SECTION = host(["codex: levels 1-5; roles code-review, security-review, docs-review", "claude: levels 1-5"])


def C(install, model, effort):
    return {"install": install, "model": model, "effort": effort}


def matrix(rows, installs=("claude", "codex", "antigravity")):
    return {"schema": 1, "consent": "2026-12-07", "source": {"legacy_digest": None, "converted": None},
            "installs": {name: {"levels": [1, 5]} for name in installs}, "rows": rows}


def source(text, data=None, raw=None):
    """The resolver's source for a host text and a test-placed file (None: no file)."""
    blob = raw if raw is not None else None if data is None else json.dumps(data).encode()
    return dm.source_state(text, blob, TODAY)


CODE_FIRST = {"review.code": {"1-5": [C("antigravity", "gemini-4-carbon", "medium"), C("codex", "gpt-6.2-sol", "medium")]},
              "review.security": {"1-5": [C("codex", "gpt-6.2-sol", "medium"), C("claude", "claude-sonnet-5-5", "medium")]},
              "review.docs": {"1-5": [C("antigravity", "gemini-4-neon", "medium")]},
              "advisor.choose": {"1-5": [C("antigravity", "gemini-4-neon", "medium"),
                                         C("codex", "gpt-6.2-sol", "medium")]},
              "implement.feature": {"1-4": [C("codex", "gpt-6.2-sol", "medium"), C("claude", "claude-sonnet-5-5", "medium")],
                                    "5": {"plan": True, "run": [C("codex", "gpt-6.2-astra", "medium"),
                                                                C("claude", "claude-opus-5-5", "high")]}}}
NEWER = json.dumps(dict(matrix(CODE_FIRST), schema=99)).encode()
BROKEN = b"{"


class SourceStateMatrix(unittest.TestCase):
    """Each reader per source state: `none`, `legacy`, `legacy-newer`, `matrix`, `invalid` and `unsupported`, each with and
    without a usable legacy section where E7 distinguishes them."""

    def files(self):
        stale = dict(matrix(CODE_FIRST), source={"legacy_digest": "0" * 64, "converted": None})
        return dict.fromkeys(("none", "legacy")) | {
            "matrix": json.dumps(matrix(CODE_FIRST)).encode(),
            "invalid": BROKEN, "invalid+legacy": BROKEN,
            "unsupported": NEWER, "unsupported+legacy": NEWER,
            "legacy-newer": json.dumps(stale).encode(),
        }

    def states(self):
        return {name: source(self.text(name), raw=raw) for name, raw in self.files().items()}

    def text(self, name):
        return SECTION if name.endswith("legacy") or name == "legacy-newer" else BARE

    def test_states_are_the_ones_named(self):
        for name, found in self.states().items():
            self.assertEqual(found.state, name.split("+")[0], name)

    def test_route_pick(self):
        legacy = printed(SECTION)
        for name, found in self.states().items():
            lines = printed(self.text(name), source=found)
            with self.subTest(state=name):
                if name == "none":
                    self.assertEqual(lines, NONE)
                elif name == "legacy":
                    self.assertEqual(lines, legacy)
                elif name == "matrix":
                    self.assertEqual(lines[0], "codex gpt-6.2-sol effort=medium why=matrix-row,level-3")
                elif name in ("invalid", "unsupported"):
                    self.assertEqual(lines, [found.note])
                    self.assertIn("no route", found.note) if name == "invalid" else self.assertIn("update", found.note)
                else:  # the legacy reader routes, and the resolver's note says the file was set aside
                    self.assertEqual(lines, legacy[:len(lines) - 1] + [found.note])

    def test_route_pick_matrix_lists_plan_lines_first_at_level_5(self):
        found = source(BARE, matrix(CODE_FIRST))
        lines = printed(BARE, level=5, source=found)
        resolved = dm.resolve_lines(dm.Context(BARE, found.data, found.state, "claude"), found, "implement.feature", 5)
        steps = [line for line in resolved[1:] if " step=" in line]
        self.assertTrue(steps[0].split(" step=")[1].startswith("plan."), resolved)
        self.assertEqual([line.split()[:3] for line in lines if " effort=" in line],
                         [line.split()[:3] for line in steps])

    def test_route_pick_retry_in_a_matrix_points_to_retry_from(self):
        self.assertEqual(printed(BARE, retry=True, source=source(BARE, matrix(CODE_FIRST))), [rp.RETRY_FROM])

    def test_volume_pick_passes_only_the_eligible_capped_tuple_to_the_budget_command(self):
        row = [C("codex", "gpt-6-sol", "medium"), C("claude", "claude-fable-5-2", "medium"),
               C("antigravity", "gemini-4-neon", "high")]
        found = source(BARE, matrix({"implement.migrate": {
            "1-4": row, "5": {"plan": True, "run": row}}}))
        lines = printed(BARE, "implement.migrate", level=3, source=found)
        chosen = [line.split()[:3] for line in lines if " effort=" in line]
        self.assertEqual(chosen, [["antigravity", "gemini-4-neon-medium", "effort=medium"]])
        self.assertIn("drop codex: model unavailable", lines)
        self.assertIn("drop claude: below level floor", lines)
        install, model, effort = chosen[0]
        tier = dm.tier_of(dm.family_of(install), model)
        self.assertEqual(tier, "frontier")
        route_task = load(ROOT / "scripts/route_task.py", "routing_budget_command")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(route_task.main(["--kind", "implement", "--grade", "hard", "--tier", tier,
                                              "--effort", effort.removeprefix("effort=")]), 0)
        self.assertEqual(output.getvalue(), "route kind=implement grade=hard tier=frontier effort=medium "
                                            "budget-min=60-90 runs-as=headless reason=required model=coordinator\n")

    def test_review_route(self):
        legacy = rr.route("claude", SECTION, [], kinds=("code", "security"), level=3)
        for name, found in self.states().items():
            text = self.text(name)
            with self.subTest(state=name):
                if name in ("invalid", "unsupported"):
                    with self.assertRaisesRegex(ValueError, "unset"):
                        rr.route("claude", text, [], kinds=("code", "security"), level=3, source=found)
                    continue
                rows = rr.route("claude", text, [], kinds=("code", "security"), level=3, source=found)
                if name == "none":
                    self.assertEqual([row[:3] for row in rows], [("codex", "headless", "capability-one-run-two-comments")] * 2)
                elif name == "matrix":
                    self.assertEqual([row[:3] for row in rows], [("antigravity", "headless", "assigned"),
                                                                 ("codex", "headless", "assigned")])
                else:
                    self.assertEqual(rows, legacy)

    def test_review_config(self):
        expected = {"none": ("absent", None, {"judge": "host"}),
                    "legacy": ("valid", 2, {"judge": "host", "code review": "codex", "security review": "codex",
                                            "docs review": "codex"}),
                    "invalid": ("unset", None, {"judge": "host"}), "unsupported": ("unset", None, {"judge": "host"})}
        for name, found in self.states().items():
            text = self.text(name)
            with self.subTest(state=name):
                got = (config.matrix_state(text, found), config.matrix_agents(text, found), config.read_roles(text, found))
                if name == "matrix":
                    self.assertEqual(got[:2], ("valid", 3))
                    self.assertEqual(got[2]["code review"], "antigravity")
                    self.assertEqual(got[2]["security review"], "codex")
                    self.assertEqual(config.review_families(text, found), {"claude", "codex", "antigravity"})
                else:
                    self.assertEqual(got, expected["legacy" if found.legacy else name])
        # Without a source the host text alone decides: today's answers, no file read.
        self.assertEqual(config.read_roles(SECTION), expected["legacy"][2])
        self.assertEqual(config.review_families(SECTION), {"claude", "codex"})
        self.assertEqual(config.matrix_state(BARE), "absent")

    def test_review_metadata_uses_the_effective_source(self):
        for name, found in self.states().items():
            text = self.text(name)
            with self.subTest(state=name):
                pools = rr.review_pools(text, "antigravity", "docs", 3, source=found)
                states = rr.review_states(text, [], "docs-review", 3, source=found)
                kind = rr.effective_kind(text, [], "docs", ["claude"], 3, source=found)
                self.assertEqual(pools, ["gemini"] if name == "matrix" else [None])
                self.assertEqual(states["claude"], "out" if name == "matrix" else "unknown")
                self.assertEqual(kind, "docs" if name == "matrix" or found.legacy else "code")

    def test_doctor_reports_no_route_for_rejected_sources_without_legacy(self):
        with mock.patch.object(sys, "path", sys.path[:]):
            doctor = load(ROOT / "skills/setup/scripts/checkup.py", "routing_source_doctor")
        files = self.files()
        for name in ("invalid", "unsupported"):
            raw = files[name]
            with self.subTest(state=name), mock.patch.object(dm, "read_file", return_value=(raw, None)), \
                    mock.patch.dict(sys.modules, {"decision_matrix": dm}):
                row = doctor.decision_matrix_evidence("ok", BARE)
                self.assertEqual(row["status"], "missing")
                self.assertIn(f"source={name}", row["reason"])
                self.assertIn("no route", row["reason"])

    def test_choose_command_respects_one_or_zero_lease_hosts(self):
        for name, found in self.states().items():
            for lease in ("codex", ""):
                stdout = io.StringIO()
                with self.subTest(state=name, lease=lease), contextlib.redirect_stdout(stdout), \
                        mock.patch.object(dm, "host_text", return_value=self.text(name)), \
                        mock.patch.object(dm, "load_source", return_value=found), \
                        mock.patch.object(dm, "quota_lines", return_value=[]):
                    self.assertEqual(dm.main(["resolve", "--row", "advisor.choose", "--level", "3",
                                              "--coordinator", "claude", "--lease-hosts", lease]), 0)
                    lines = stdout.getvalue().splitlines()
                    routes = [line.split()[:3] for line in lines if " effort=" in line]
                    if name in ("invalid", "unsupported"):
                        self.assertEqual(lines, [f"runnable source={name}", found.note])
                    elif lease:
                        self.assertEqual(routes, [["codex", "gpt-6.2-sol", "effort=medium"]])
                    else:
                        self.assertEqual(routes, [])
                        self.assertIn("no eligible candidate", lines)

    def test_advisor_goal_and_committee_keep_routes_only_from_a_usable_source(self):
        for name, found in self.states().items():
            if name in ("legacy", "matrix"):  # The advisor parity tests cover these two sources.
                continue
            for row in ("advisor", "advisor.goal", "committee"):
                with self.subTest(state=name, row=row):
                    ctx = dm.Context(self.text(name), found.data, found.state, "claude")
                    lines = dm.resolve_lines(ctx, found, row, 3)
                    if name in ("invalid", "unsupported"):
                        self.assertEqual(lines, [f"runnable source={name}", found.note])
                        continue
                    if found.note:
                        self.assertIn(found.note, lines)
                    routes = [line for line in lines if " effort=" in line]
                    if row == "committee":
                        coordinator, other = routes
                        self.assertEqual(coordinator.split()[:3], ["claude", "claude-sonnet-5-6", "effort=medium"])
                        self.assertIn("seat=coordinator", coordinator)
                        self.assertIn("seat=other", other)
                    else:
                        other = routes[0]
                    self.assertEqual(other.split()[:3], ["codex", "gpt-6.2-sol", "effort=medium"])

    def test_summary_closed_facts(self):
        def summary(text, found):
            return dm.summary_lines(dm.Context(text, found.data, found.state), found)
        legacy = summary(SECTION, source(SECTION))
        self.assertIn("agents 2", legacy)
        self.assertIn("lined claude,codex", legacy)
        self.assertIn("role review.code codex", legacy)
        self.assertIn("judge host", legacy)
        confirmed = summary(BARE, source(BARE, matrix(CODE_FIRST)))
        self.assertIn("agents 3", confirmed)
        self.assertIn("role review.code antigravity", confirmed)
        self.assertIn("agents none", summary(BARE, source(BARE)))

    def test_session_start(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        import session_start
        for name, found in self.states().items():
            text = self.text(name)
            with self.subTest(state=name), mock.patch.object(config, "host_text", return_value=text), \
                    mock.patch.object(dm, "load_source", return_value=found), \
                    mock.patch.dict(sys.modules, {"decision_matrix": dm, "review_config": config}):
                line, words = session_start.assignments_line(), session_start.roles_words()
                if name == "matrix":
                    self.assertEqual(line, "Assignments: 3 agents set; dispatch with route_pick.py's model and effort\n")
                    self.assertIn("code review antigravity", words)
                elif found.legacy:
                    self.assertEqual(line, "Assignments: 2 agents set; dispatch with route_pick.py's model and effort\n")
                    self.assertIn("code review codex", words)
                else:
                    self.assertEqual(line, "")
                    self.assertIn("code review unassigned", words)


class ReviewRouteMatrix(unittest.TestCase):
    """AC4 (decision B14) and the first-explicit-pin rule (decision B21, `CLAUDE.md` "Reviews") through `review_route`."""

    def test_holder_reviews_levels_one_and_two_in_a_matrix_only(self):
        text = host(["claude: levels 1-5", "codex: levels 3-5; roles code-review"])
        data, problems = dm.convert_legacy(text, TODAY)
        self.assertEqual(problems, [])
        confirmed = source(text, data)
        self.assertEqual(confirmed.state, "matrix")
        for level in (1, 2):
            with self.subTest(level=level):
                self.assertEqual(rr.route("claude", text, [], kinds=("code",), level=level, source=confirmed)[0][:3],
                                 ("codex", "headless", "assigned"))
                # The legacy reader keeps the line's levels (decision B11): no codex line covers the level, so codex
                # serves only by borrowing its nearest approved level (21f8c389, review-merge-throughput.md B).
                borrowed = rr.route("claude", text, [], kinds=("code",), level=level)[0]
                self.assertEqual(borrowed[:3], ("codex", "headless", "independence-level-band"))
                self.assertIn("selected-level=3", borrowed)

    def route(self, row, lines=(), **kwargs):
        found = source(BARE, matrix({"review.code": {"1-5": row}}))
        return rr.route("claude", BARE, list(lines), kinds=("code",), level=3, ranks={"claude": (2, True)}, source=found,
                        **kwargs)

    def test_only_the_first_explicit_pin_of_a_family_keeps_a_same_family_review(self):
        sonnet, opus = C("claude", "claude-sonnet-5-5", "medium"), C("claude", "claude-opus-5-5", "medium")
        codex = C("codex", "gpt-6.2-sol", "medium")
        self.assertEqual(self.route([opus, sonnet, codex], [reading("codex", "default", five=0)]),
                         [("claude", "agent", "assigned-higher-model", "claude", "claude-opus-5-5", "effort=medium")])
        # A later explicit candidate of the family never keeps it, even when it ranks higher.
        self.assertEqual(self.route([sonnet, opus, codex]), [("codex", "headless", "capability")])

    def test_the_pin_is_tested_after_selection(self):
        # The pin keeps the review only when it is what its family would run: out of quota, it does not.
        found = source(BARE, matrix({"review.code": {"1-5": [C("codex", "gpt-6.2-astra", "medium"),
                                                             C("claude", "claude-sonnet-5-5", "medium")]}}))
        for lines, want in (([reading("claude", "default", week=0)],
                             ("codex", "headless", "assigned-higher-model", "codex", "gpt-6.2-astra", "effort=medium")),
                            ([reading("codex", "default", five=0)], ("claude", "agent", "capability"))):
            with self.subTest(lines=lines):
                self.assertEqual(rr.route("codex", BARE, lines, kinds=("code",), level=3, ranks={"codex": (3, True)},
                                          source=found), [want])

    def test_a_default_candidate_never_keeps_a_same_family_review(self):
        found = source(BARE, matrix({}))  # every row from the defaults: `pin=default`
        rows = rr.route("claude", BARE, [], kinds=("code",), level=3, ranks={"claude": (1, True)}, source=found)
        self.assertNotEqual(rows[0][2], "assigned-higher-model")


# ---------------------------------------------------------------------------------------------------------------
# Part G4 item 2: a resolved line's install, model and effort in each family's documented headless command form
# (`delegate` references/agents/*.md) pass `delegate_env.py` with the model and effort where the form puts them, and a
# model the line did not name is refused. It proves placement only, never that a host ran that model (part E8).
# ---------------------------------------------------------------------------------------------------------------

DISPATCH = "d20261209-101500-abcd"


def headless(family, executable, model, effort):
    if family == "claude":
        return [executable, "-p", "brief", "--model", model, "--effort", effort, "--output-format", "json"]
    if family == "codex":
        return [executable, "exec", "-m", model, "-c", f"model_reasoning_effort={effort}", "-s", "workspace-write",
                "-C", "worktree", "-o", "last-message", "brief"]
    # Antigravity: the effort travels as the model's suffix, as the resolver prints the model.
    return [executable, "-p", "brief", "--model", model, "--mode", "accept-edits", "--output-format", "json",
            "--print-timeout", "5m"]


class ArgvPlacement(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = account(self, self.base / "home")
        self.ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.ledger.parent.mkdir(parents=True, mode=0o700)
        self.home.joinpath(".finolabs").chmod(0o700)
        import delegate_env
        import log_scan
        self.delegate_env, self.log_scan = delegate_env, log_scan

    def resolved(self):
        """{family: (install, model, effort)} from the resolver's lines for one test-placed row."""
        row = [C("claude", "claude-sonnet-5-5", "medium"), C("codex", "gpt-6.2-sol", "medium"),
               C("antigravity", "gemini-4-hydrogen", "medium")]
        found = source(BARE, matrix({"implement.feature": {"1-4": row, "5": {"plan": True, "run": row}}}))
        lines = dm.resolve_lines(dm.Context(BARE, found.data, found.state), found, "implement.feature", 3)
        tuples = {}
        for line in lines[1:]:
            words = line.split()
            effort = next(w.split("=", 1)[1] for w in words if w.startswith("effort="))
            tuples[dm.family_of(words[0])] = (words[0], words[1], effort)
        return tuples

    def launch(self, family, install, model, effort, recorded):
        name = "agy" if family == "antigravity" else install
        executable = self.base / name
        seen = self.base / f"{name}.argv"
        executable.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{seen}'\nexit 3\n")
        executable.chmod(0o700)
        start = {"event": "start", "id": DISPATCH, "agent": family, "install": install, "model": recorded}
        self.ledger.write_text(json.dumps(start) + "\n")
        self.ledger.chmod(0o600)
        argv = headless(family, str(executable), model, effort)
        env = {"PATH": os.defpath, "HOME": str(self.home), "LANG": "C", "TMPDIR": str(self.base),
               "FNL_DISPATCH_ID": DISPATCH}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sys, "argv", ["delegate_env.py", "--family", family, "--", *argv]), \
                mock.patch.object(self.log_scan, "run_log_folder", return_value=self.base / "logs"):
            code = self.delegate_env.main()
        return code, argv[1:], seen.read_text().splitlines() if seen.exists() else None

    def test_each_family_takes_the_resolved_model_and_effort(self):
        found = self.resolved()
        self.assertEqual(set(found), {"claude", "codex", "antigravity"})
        for family, (install, model, effort) in found.items():
            with self.subTest(family=family):
                code, argv, seen = self.launch(family, install, model, effort, model)
                self.assertEqual(code, 3)  # the child ran
                self.assertEqual(seen, argv)
                if family == "claude":
                    self.assertEqual(seen[seen.index("--model") + 1], model)
                    self.assertEqual(seen[seen.index("--effort") + 1], effort)
                elif family == "codex":
                    self.assertEqual(seen[seen.index("-m") + 1], model)
                    self.assertEqual(seen[seen.index("-m") + 2:seen.index("-m") + 4],
                                     ["-c", f"model_reasoning_effort={effort}"])
                else:
                    self.assertEqual(seen[seen.index("--model") + 1], model)
                    self.assertTrue(model.endswith(f"-{effort}"), model)

    def test_a_model_the_line_did_not_name_is_refused(self):
        others = {"claude": "claude-opus-5-5", "codex": "gpt-6.2-astra", "antigravity": "gemini-4-neon-medium"}
        for family, (install, model, effort) in self.resolved().items():
            with self.subTest(family=family):
                code, _, seen = self.launch(family, install, others[family], effort, model)
                self.assertEqual(code, 125)
                self.assertIsNone(seen)


if __name__ == "__main__":
    unittest.main()
