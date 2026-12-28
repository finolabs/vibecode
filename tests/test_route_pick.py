"""Tests for skills/delegate/scripts/route_pick.py: the routing query over the assignment matrix."""

import contextlib
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/delegate/scripts"
SCRIPT = SCRIPTS / "route_pick.py"
with mock.patch.object(sys, "path", [str(SCRIPTS), *sys.path]), mock.patch.object(sys, "dont_write_bytecode", True):
    import quota_probe


def setUpModule():
    # Synthetic routing cases supply their own model evidence, independent of the local CLI cache.
    unittest.enterModuleContext(mock.patch.object(quota_probe, "offered_models", return_value=None))


def load():
    spec = importlib.util.spec_from_file_location("route_pick_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RoutePickTestCase(unittest.TestCase):
    def run(self, result=None):
        with mock.patch.object(sys, "path", [str(SCRIPTS), *sys.path]), mock.patch.object(sys, "dont_write_bytecode", True):
            return super().run(result)


MACHINE = """## Agents on this machine

Coordinator: Claude Code

| Agent | Present | Version | Allowed models (confirmed by user) | Checked |
| --- | --- | --- | --- | --- |
| Claude Code | yes | 1 | m | 2026-11-09 |
| Codex | yes | 1 | m | 2026-11-09 |
| Antigravity | yes | 1 | m | 2026-11-09 |

"""

REACH = """## Coordinators and reach

| Coordinator | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| Claude Code | — | yes | {agy} |
| Codex | yes | — | yes |
| Antigravity | yes | yes | — |

"""

MATRIX = """## Assignment matrix

- Consent: yes (2026-11-09)
- Judge: host
- claude: levels 1-5; works on frontend, design
- claudealt: levels 3-5; works on frontend; model claude-opus-5-5
- codex: levels 1-4; works on image-generation, transcription, frontend
- antigravity: levels 1-3; works on image-generation, transcription

"""

BASE_MERGE_MATRIX = """## Assignment matrix

- Consent: yes (2026-12-09)
- Judge: host
- claude: levels 1-2; model claude-opus-5-5
- claudealt: levels 1-2
- codexalt: levels 3-5; model gpt-6.2-astra

"""


def picked(result):
    """The pick itself (agent, the matrix's model or default, fallback) without the printed model and effort."""
    if result.state == "invalid":
        return ["matrix invalid; no route, run /setup delegation"]
    answer = [f"{agent} {model or 'default'}" + (" quota-fallback" if agent in result.fallbacks else "")
              for agent, model in result.survivors] or ["no eligible runner"]
    return (answer + [f"drop {agent}: {reason}" for agent, reason in result.drops])[:5]


def host(matrix=MATRIX, agy="yes"):
    return MACHINE + REACH.format(agy=agy) + matrix


def stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def depleted(family):
    current = datetime.now(timezone.utc)
    return [f"Quota {family}/default: measured {stamp(current - timedelta(minutes=5))}; "
            f"5h 5h: 3% remaining, resets {stamp(current + timedelta(hours=2))}"]


def synthetic_home(test):
    """Keep this machine's own settings and decision matrix out of in-process command tests."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    account(test, Path(folder.name) / "home")


class PickTest(RoutePickTestCase):
    def test_latest_blocked_install_falls_through_and_expires(self):
        route = load()
        dm = route.dm
        current = datetime(2026, 12, 23, 11, tzinfo=timezone.utc)
        start = dict(event='start', id='first', agent='claude', ts=(current - timedelta(hours=2)).isoformat())
        first = dict(event='finish', id='first', outcome='blocked', blocked_by='login')
        later = [dict(start, id='later'), dict(event='finish', id='later', outcome='accepted', ts=current.isoformat())]
        for minutes, extra, expected in ((10, [], 'claudealt'), (61, [], 'claude'), (10, later, 'claude')):
            with self.subTest(minutes=minutes, accepted=bool(extra)):
                finish = dict(first, ts=(current - timedelta(minutes=minutes)).isoformat())
                raw = '\n'.join(json.dumps(row) for row in [start, finish, *extra]).encode()
                import data_root
                with mock.patch.object(data_root, 'read_data', return_value=raw), \
                        mock.patch.object(dm.quota_probe, 'now', return_value=current):
                    lines = dm.with_recorded_quota([])
                pick = route.pick(MACHINE + MATRIX, 'frontend', 3, quota_lines=lines)
                self.assertEqual(pick.survivors[0][0], expected)
                self.assertEqual(('claude', 'recent run blocked (login)') in pick.drops, expected == 'claudealt')

    def test_only_a_newer_matching_check_clears_the_recorded_block(self):
        import data_root

        dm = self.rp.dm
        current = datetime(2026, 12, 23, 11, tzinfo=timezone.utc)
        finished = current - timedelta(minutes=10)
        start = dict(event="start", id="run", agent="claude", ts=stamp(finished - timedelta(minutes=1)))
        for cause, suffix, label, delta, passed, clears in (
            ("sandbox", "json", "default", 1, True, True),
            ("login", "json", "default", 1, True, True),
            ("login", "login", "default", 1, True, True),
            ("sandbox", "login", "default", 1, True, False),
            ("sandbox", "json", "alt", 1, True, False),
            ("sandbox", "json", "default", -1, True, False),
            ("sandbox", "json", "default", 0, True, False),
            ("sandbox", "json", "default", 1, False, False),
            ("login", "login", "default", 601, True, False),
        ):
            with self.subTest(cause=cause, suffix=suffix, label=label, delta=delta, passed=passed):
                record = dict(install=label, time=finished.timestamp() + delta, passed=passed)
                if suffix == "json":
                    record.update(cli="2.1.1", srt="1.0.0", policy="a" * 64)
                finish = dict(event="finish", id="run", ts=stamp(finished), outcome="blocked", blocked_by=cause)
                with data_root.data_folder(create=True) as folder:
                    ledger = "\n".join(json.dumps(row) for row in (start, finish))
                    data_root.atomic_write(folder, "ledger.jsonl", ledger.encode())
                with data_root.data_folder("state/sandbox-self-test", create=True, private=True) as folder:
                    data_root.atomic_write(folder, f"{label}.{suffix}", json.dumps(record).encode())
                    with mock.patch.object(dm.quota_probe, "now", return_value=current):
                        self.assertEqual(dm.recent_block_drop(dm.with_recorded_quota([]), "claude"),
                                         None if clears else f"recent run blocked ({cause})")
                    os.unlink(f"{label}.{suffix}", dir_fd=folder)

    def setUp(self):
        synthetic_home(self)
        self.rp = load()

    def pick(self, text=None, work_type="frontend", level=3, author=None, quota=()):
        return self.rp.pick(host() if text is None else text, work_type, level, author=author, quota_lines=list(quota))

    def test_ordering_follows_matrix_lines_and_models(self):
        result = self.pick()
        self.assertEqual(result.survivors, [("claude", None), ("codex", None)])
        self.assertEqual(picked(result), ["claude default", "codex default",
                          "drop claudealt: earlier eligible install of the same family"])
        self.assertEqual(self.rp.lines(result), [
            "claude claude-opus-5-6 effort=medium why=matrix-implement-3,level-3 reason-required",
            "codex gpt-6.2-sol effort=medium why=matrix-implement-3,level-3",
            "drop claudealt: earlier eligible install of the same family"])

    def test_only_agents_listing_the_type_are_candidates(self):
        result = self.pick(work_type="image-generation", level=2)
        self.assertEqual([a for a, _ in result.survivors], ["codex", "antigravity"])

    def test_type_filters_out_a_role_holder_so_role_kinds_go_without_it(self):
        matrix = MATRIX.replace("- codex: levels 1-4; works on image-generation, transcription, frontend",
                                "- codex: levels 1-4; works on image-generation; roles plan")
        typed = self.rp.pick(host(matrix), "frontend", 3, quota_lines=[], kind="plan")
        self.assertNotIn("codex", [a for a, _ in typed.survivors])
        untyped = self.rp.pick(host(matrix), None, 3, quota_lines=[], kind="plan")
        self.assertEqual(untyped.survivors[0][0], "codex")
        route = (SCRIPTS.parent / "references/route.md").read_text()
        self.assertIn("Pass `--type` only for the supported implementation work types", route)

    def test_level_outside_range_is_dropped_with_reason(self):
        result = self.pick(level=5)
        self.assertEqual([a for a, _ in result.survivors], ["claude"])
        self.assertIn(("codex", "level 5 outside 1-4"), result.drops)
        self.assertIn("drop codex: level 5 outside 1-4", self.rp.lines(result))

    def test_unreachable_from_coordinator_is_dropped(self):
        result = self.pick(text=host(agy="no: not signed in"), work_type="transcription", level=2)
        self.assertEqual(result.survivors, [("codex", None)])
        self.assertEqual(result.drops, [("antigravity", "unreachable from claude")])

    def test_out_of_quota_is_dropped(self):
        result = self.pick(quota=depleted("codex"))
        self.assertEqual([a for a, _ in result.survivors], ["claude"])
        self.assertIn(("codex", "out of quota"), result.drops)

    def week(self, label, percent):
        reset = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        measured = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return f"Quota claude/{label}: measured {measured}; week-all 7d: {percent}% remaining, resets {reset}"

    def test_a_depleted_install_is_dropped_and_the_healthy_one_stays(self):
        result = self.pick(quota=[self.week("default", 3), self.week("alt", 80)])
        self.assertEqual([a for a, _ in result.survivors], ["claudealt", "codex"])
        self.assertEqual(result.drops, [("claude", "out of quota")])
        self.assertEqual(self.rp.rank(result, "claudealt", "claude-opus-5-5"), (1, None))
        self.assertEqual(self.rp.rank(result, "claude", "default"), (0, "claude: out of quota"))

    def test_a_depleted_claude_session_drops_the_install_before_family_dedupe(self):
        current = datetime.now(timezone.utc)
        reset = stamp(current + timedelta(hours=2))
        quota = [f"{self.week('default', 80)}; session 5h: 0% remaining, resets {reset}"]
        matrix = MATRIX.replace("- claudealt: levels 3-5", "- claudealt: levels 1-2")
        for level, expected in ((2, ["claudealt", "codex"]), (3, ["codex"])):
            with self.subTest(level=level):
                result = self.pick(text=host(matrix), level=level,
                                   quota=quota + [f"{self.week('alt', 80)}; session 5h: 50% remaining, resets {reset}"])
                self.assertEqual([agent for agent, _ in result.survivors], expected)
                self.assertIn("drop claude: out of quota", self.rp.lines(result))

    def test_an_install_with_no_reading_does_not_borrow_another_installs_quota(self):
        result = self.pick(quota=[self.week("alt", 3)])
        self.assertEqual([a for a, _ in result.survivors], ["claude", "codex"])
        self.assertEqual(result.drops, [("claudealt", "out of quota")])

    def test_a_codex_install_reads_only_its_own_label(self):
        matrix = MATRIX.replace("- antigravity:", "- codexalt: levels 1-4; works on frontend\n- antigravity:")
        current = datetime.now(timezone.utc)
        low = [f"Quota codex/alt: measured {stamp(current - timedelta(minutes=5))}; "
               f"5h 5h: 3% remaining, resets {stamp(current + timedelta(hours=2))}"]
        result = self.pick(text=host(matrix=matrix), quota=low)
        self.assertEqual(self.rp.family("codexalt"), "codex")
        self.assertEqual([a for a, _ in result.survivors], ["claude", "codex"])
        self.assertIn(("codexalt", "out of quota"), result.drops)
        result = self.pick(text=host(matrix=matrix), quota=depleted("codex"))
        self.assertEqual([a for a, _ in result.survivors], ["claude", "codexalt"])
        result = self.pick(text=host(matrix=matrix), author="codex")
        self.assertEqual(result.drops[-2:], [("codex", "author family"), ("codexalt", "author family")])

    def test_installs_with_different_lines_keep_the_order_of_their_lines(self):
        matrix = MATRIX.replace("- codex:", "- codexalt: levels 1-4; works on frontend\n- codex:")
        result = self.pick(text=host(matrix=matrix), quota=self.five_hours(default=90, alt=40))
        self.assertEqual([a for a, _ in result.survivors], ["claude", "codexalt"])

    # First eligible install in matrix order (owner decision, 08/12/2026).
    TWIN = MATRIX.replace("- antigravity:", "- codexalt: levels 1-4; works on image-generation, transcription, "
                                            "frontend\n- antigravity:")

    def five_hours(self, stale=(), **left):
        current = datetime.now(timezone.utc)
        return [f"Quota codex/{label}: measured {stamp(current - timedelta(minutes=5))}; "
                f"5h 5h: {percent}% remaining, resets {stamp(current + timedelta(hours=2))}"
                + (" (unverified: reset passed or future measurement)" if label in stale else "")
                for label, percent in left.items()]

    def test_only_the_first_eligible_install_survives_for_each_family(self):
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                  "- codex: levels 1-5\n- codexalt: levels 1-5\n")
        argv = ["pick", "--kind", "implement", "--level", "3", "--coordinator", "claude"]
        for quota, want in [
            (self.five_hours(default=40, alt=90), "codex"),
            (self.five_hours(default=60, alt=60), "codex"),
            (self.five_hours(alt=90), "codex"),
            (self.five_hours(stale=("default",), default=30, alt=90), "codex"),
            (self.five_hours(default=3, alt=90), "codexalt"),
        ]:
            output = io.StringIO()
            with self.subTest(quota=quota, want=want), contextlib.redirect_stdout(output), \
                    mock.patch.object(self.rp, "host_text", return_value=host(matrix)), \
                    mock.patch.object(self.rp, "routing_evidence", return_value=(quota, {})):
                self.assertEqual(self.rp.main(argv), 0)
                offered = [line.split()[0] for line in output.getvalue().splitlines()
                           if line.startswith(("codex ", "codexalt "))]
                self.assertEqual(offered, [want])

    def test_a_role_stays_with_its_holder_until_it_is_out_of_quota(self):
        text = self.TWIN.replace("- codex: levels 1-4; works on image-generation, transcription, frontend",
                                 "- codex: levels 1-4; works on image-generation, transcription, frontend; roles plan")
        for default, first in ((30, "codex"), (3, "codexalt")):
            result = self.rp.pick(host(text), None, 3, kind="plan", quota_lines=self.five_hours(default=default, alt=90))
            self.assertEqual(result.survivors[0][0], first)

    def test_codex_quota_keys_are_unambiguous(self):
        self.assertEqual(self.rp.install_labels("codex"), ("default",))
        self.assertEqual(self.rp.install_labels("codexalt"), ("alt",))
        self.assertEqual(self.rp.install_labels("claude"), ("default", "claude"))
        self.assertEqual(self.rp.install_labels("claudealt"), ("alt", "claudealt"))
        self.assertIsNone(self.rp.install_labels("antigravity"))

    def test_a_rate_limit_marker_covers_every_claude_install(self):
        now = datetime.now(timezone.utc)
        marked = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        until = (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        result = self.pick(quota=[f"Quota claude: rate-limit marker {marked}; out of quota until {until} (advisory)"])
        self.assertEqual(result.survivors, [("codex", None)])
        self.assertEqual(result.drops, [("claude", "out of quota"), ("claudealt", "out of quota")])

    def test_the_dispatching_coordinator_decides_reachability(self):
        for own, kept in (("codex", True), ("claude", False), (None, False)):
            with self.subTest(own=own):
                result = self.rp.pick(host(agy="no"), "transcription", 2, dispatcher=own)
                self.assertEqual("antigravity" in [a for a, _ in result.survivors], kept)

    def test_author_rule_drops_the_author_family(self):
        result = self.pick(author="claude")
        self.assertEqual(result.survivors, [("codex", None)])
        self.assertEqual(result.drops, [("claude", "author family"), ("claudealt", "author family")])

    def test_nothing_survives_on_a_usable_matrix(self):
        result = self.pick(level=5, author="claude")
        self.assertEqual(result.survivors, [])
        output = self.rp.lines(result)
        self.assertEqual(output[0], "no eligible runner")
        self.assertIn("drop codex: level 5 outside 1-4", output)

    def test_no_agent_lists_the_type(self):
        result = self.pick(work_type="video")
        self.assertEqual(self.rp.lines(result), ["no eligible runner"])

    def test_missing_matrix_answers_from_the_default_rows(self):
        # Part E7 state `none`: the default rows, here filtered by the machine's allowed models.
        result = self.pick(text=MACHINE)
        self.assertEqual(result.state, "valid")
        self.assertEqual(self.rp.lines(result), ["no eligible runner", "drop claude: model not served",
                                                  "drop codex: model not served", "drop antigravity: model not served"])

    def test_legacy_agent_levels_without_matrix_answers_from_the_default_rows(self):
        # Retired in 0.3.1: `## Agent levels` sets no levels for routing; only `matrix_setup.py migrate` reads it.
        legacy = "## Agent levels\n\n- Consent: yes (2026-10-01)\n- claudealt: levels 3-5\n- codex: levels 1-4\n"
        result = self.pick(text=MACHINE + REACH.format(agy="yes") + legacy)
        self.assertEqual(result.state, "valid")
        self.assertEqual(result.survivors, [])
        self.assertEqual(self.rp.lines(result), ["no eligible runner", "drop claude: model not served",
                                                  "drop codex: model not served", "drop antigravity: model not served"])

    def test_invalid_matrix_means_no_route(self):
        broken = MATRIX.replace("works on frontend, design", "works on frontend, cooking")
        result = self.pick(text=host(matrix=broken))
        self.assertEqual(result.state, "invalid")
        self.assertEqual(result.survivors, [])
        self.assertEqual(self.rp.lines(result), ["matrix invalid; no route, run /setup delegation"])
        unconsented = MATRIX.replace("yes (2026-11-09)", "no").replace("- claude", "- x-claude")
        self.assertEqual(self.pick(text=host(matrix=unconsented)).state, "invalid")

    def test_at_most_five_lines(self):
        many = "\n".join(["## Assignment matrix", "", "- Consent: yes (2026-11-09)", "- Judge: host"]
                         + [f"- {name}: levels 1-2; works on design" for name in
                            ("claude", "claudea", "claudeb", "claudec", "clauded", "claudee", "codex", "antigravity")]) + "\n"
        result = self.pick(text=MACHINE + many, work_type="design", level=4)
        self.assertEqual(len(result.drops), 8)
        self.assertEqual(len(self.rp.lines(result)), 5)

    def test_rank_compares_install_and_model(self):
        result = self.pick()
        self.assertEqual(self.rp.rank(result, "claude", "claude-opus-5-6"), (1, None))
        self.assertEqual(self.rp.rank(result, "codex", "gpt-6.2-sol"), (2, None))
        self.assertEqual(self.rp.rank(result, "codex", "other-model"), (0, "model not listed for codex"))
        self.assertEqual(self.rp.rank(result, "claudealt", "claude-opus-5-5")[0], 0)
        self.assertEqual(self.rp.rank(result, "antigravity", "m"), (0, "antigravity not listed for frontend"))
        dropped = self.pick(level=5)
        self.assertEqual(self.rp.rank(dropped, "codex", "m"), (0, "codex: level 5 outside 1-4"))
        self.assertEqual(self.rp.rank(self.pick(text=MACHINE), "claude", "m"), (0, "claude: model not served"))

    def test_runs_no_program_and_opens_no_socket(self):
        guard = mock.Mock(side_effect=AssertionError("forbidden"))
        with mock.patch.object(subprocess, "run", guard), mock.patch.object(subprocess, "Popen", guard), \
                mock.patch.object(os, "system", guard), mock.patch.object(socket, "socket", guard), \
                mock.patch.object(self.rp, "host_text", return_value=host()), \
                mock.patch.object(self.rp, "routing_evidence", return_value=([], {})):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = self.rp.main(["pick", "--type", "frontend", "--level", "3"])
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(),
                         "claude claude-opus-5-6 effort=medium why=matrix-implement-3,level-3 reason-required self\n"
                         "codex gpt-6.2-sol effort=medium why=matrix-implement-3,level-3\n"
                         "drop claudealt: earlier eligible install of the same family\n")
        self.assertNotIn("subprocess", SCRIPT.read_text())
        self.assertNotIn("socket", SCRIPT.read_text())

    def test_bad_arguments_exit_two(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (["pick", "--type", "cooking", "--level", "3"], ["pick", "--type", "video", "--level", "6"],
                         ["pick", "--type", "video", "--level", "3", "--author", "someone"]):
                with self.assertRaises(SystemExit) as raised:
                    self.rp.main(argv)
                self.assertEqual(raised.exception.code, 2)


class CommandTest(RoutePickTestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.home = account(self, Path(self.dir.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.root.mkdir(parents=True)
        self.env = {"HOME": str(self.home)}

    def run_pick(self, *args):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "pick", *args],
                              capture_output=True, text=True, env=self.env)

    def test_base_merge_routes_only_to_the_author_even_outside_the_level_band(self):
        (self.root / "host.md").write_text(host(BASE_MERGE_MATRIX))
        for author, level, expected in (
            ("codex", "1", "codexalt gpt-6.1-terra effort=low why=matrix-mechanical-3,level-3\n"
             "drop claude: not the author family\ndrop claudealt: not the author family\n"),
            ("claude", "4", "claude claude-haiku-5-5 effort=low why=matrix-mechanical-1,level-1 self\n"
             "drop claudealt: earlier eligible install of the same family\ndrop codexalt: not the author family\n"),
        ):
            with self.subTest(author=author):
                result = self.run_pick("--kind", "base-merge", "--author", author, "--level", level, "--retry")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_base_merge_requires_an_author(self):
        result = self.run_pick("--kind", "base-merge", "--level", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("base-merge requires --author", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_reads_canonical_host_config_and_prints_no_path(self):
        (self.root / "host.md").write_text(host())
        result = self.run_pick("--type", "frontend", "--level", "5", "--author", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout,
                         "claude claude-opus-5-6 effort=high why=matrix-implement-5,level-5 reason-required self\n"
                         "drop claudealt: earlier eligible install of the same family\n"
                         "drop codex: level 5 outside 1-4\n")
        self.assertNotIn(self.dir.name, result.stdout + result.stderr)

    def test_without_host_config_no_eligible_runner(self):
        # Part E7 state `none` with no present family: the default rows have no install.
        result = self.run_pick("--type", "frontend", "--level", "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "no eligible runner\n")

    def test_only_the_exact_coordinator_install_is_marked(self):
        (self.root / "host.md").write_text(host(PLAN))
        args = ("--kind", "plan", "--level", "4")
        previous_lines = (
            "claudealt claude-opus-5-5 effort=medium why=matrix-model,level-4 reason-required",
            "codex gpt-6.2-sol effort=high why=matrix-plan-4,level-4 reason-required",
            "drop claude: earlier eligible install of the same family",
        )
        for flags, own in (((), None), (("--coordinator-install", "claudealt"), 0),
                           (("--coordinator", "codex"), 1),
                           (("--coordinator", "codex", "--coordinator-install", "codexalt"), None)):
            with self.subTest(flags=flags):
                result = self.run_pick(*args, *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "".join(
                    line + (" self" if i == own else "") + "\n" for i, line in enumerate(previous_lines)))


OWNER_LINE = ("- antigravity: levels 1-5; works on design, video, image-generation, transcription; models "
              "claude-opus-5-5-high then gemini-4-neon-high for security-review | gemini-4-hydrogen-high for design, "
              "video, three-d, image-generation, levels 4-5 | claude-opus-5-5-high for implement, levels 4-5 | "
              "gemini-4-neon-high for code-review | gemini-4-neon-high for levels 3-4; roles security-review, "
              "navigator")
OWNER = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
         "- codex: levels 1-5; model gpt-codex-9; roles code-review\n" + OWNER_LINE + "\n\n")


def agy(**pools):
    """One fresh Antigravity reading; each keyword is a pool and its remaining percent."""
    current = datetime.now(timezone.utc)
    reset = stamp(current + timedelta(hours=2))
    body = "; ".join(f"{name.replace('_', '-')} 5h: {percent}% remaining, resets {reset}" for name, percent in pools.items())
    return [f"Quota agy/default: measured {stamp(current - timedelta(minutes=5))}; {body}"]


class ModelsTest(RoutePickTestCase):
    """docs/specs/matrix-models.md: `--kind`, optional `--type`, the model per dispatch and the quota fallback."""

    def setUp(self):
        synthetic_home(self)
        self.rp = load()

    def lines(self, kind="implement", work_type=None, level=3, quota=(), matrix=OWNER):
        return picked(self.rp.pick(host(matrix), work_type, level, quota_lines=list(quota), kind=kind))

    def test_security_review_falls_back_when_its_first_pool_is_out(self):
        self.assertEqual(self.lines("security-review"), ["antigravity claude-opus-5-5-high", "codex gpt-codex-9"])
        self.assertEqual(self.lines("security-review", quota=agy(claude_gpt=3, gemini=60)),
                         ["antigravity gemini-4-neon-high quota-fallback", "codex gpt-codex-9"])

    def test_a_review_role_holder_goes_first_only_with_its_own_pin(self):
        # docs/specs/higher-model-reviews.md decision 10.
        def order(pin, kind="security-review", level=4):
            text = ("## Assignment matrix\n\n- Consent: yes (2026-12-04)\n- Judge: host\n- claude: levels 1-5\n"
                    f"- claudealt: levels 1-5{pin}; roles security-review\n\n")
            return [agent for agent, _ in self.rp.pick(host(text), None, level, kind=kind).survivors]
        fable = "; models claude-fable-5-2 for security-review, levels 4-5"
        self.assertEqual(order(fable), ["claudealt"])
        self.assertEqual(order("; model claude-opus-5-5"), ["claudealt"])
        for pin, kind, level in (("", "security-review", 4), (fable, "security-review", 3), (fable, "code-review", 4),
                                 (fable, "implement", 4), ("; models claude-fable-5-2 for security-review", "security-review", 3)):
            with self.subTest(pin=pin, kind=kind, level=level):
                self.assertEqual(order(pin, kind, level), ["claude"])

    def test_pinned_review_holder_keeps_precedence_with_many_installs(self):
        def printed(pin, kind="security-review"):
            text = ("## Assignment matrix\n\n- Consent: yes (2026-12-04)\n- Judge: host\n"
                    + "".join(f"- claude{name}: levels 1-5\n" for name in ("", "a", "b", "c"))
                    + f"- antigravity: levels 1-5; roles code-review\n- codex: levels 1-5{pin}; roles security-review\n\n")
            return [agent for agent, _ in self.rp.pick(host(text), None, 4, kind=kind).survivors]
        listed = ["claude", "antigravity", "codex"]
        self.assertEqual(printed(""), listed)
        self.assertEqual(printed("; model gpt-6.2-astra"), ["codex", "claude", "antigravity"])
        self.assertEqual(printed("; model gpt-6.2-astra", "code-review"), listed)

    def test_model_chosen_per_kind_type_and_level(self):
        self.assertIn("antigravity claude-opus-5-5-high", self.lines("implement", level=4))
        self.assertIn("antigravity gemini-4-neon-high", self.lines("code-review", level=2))
        self.assertEqual(self.lines("implement", "design", 4), ["antigravity gemini-4-hydrogen-high"])
        self.assertIn("antigravity default", self.lines("implement", level=2))

    def test_a_literal_default_pin_is_judged_like_the_app_model(self):
        # PR 418 follow-up: a literal `default` Antigravity pin got an effort suffix (`default-medium`), read the
        # `other` pool and was offered with every pool depleted. Sweep every mix of spent pools: the pin is dropped
        # only when every pool is out, and it prints with no suffix.
        import itertools
        matrix = OWNER.replace("transcription; models", "transcription; model default; models")
        for spent in itertools.product((3, 60), repeat=3):
            with self.subTest(spent=spent):
                quota = agy(gemini=spent[0], claude_gpt=spent[1], argon=spent[2])
                result = self.rp.pick(host(matrix), None, 3, quota_lines=quota, kind="advisor")
                if all(percent < 10 for percent in spent):
                    self.assertIn(("antigravity", "out of quota"), result.drops)
                else:
                    self.assertIn("antigravity default effort=none why=matrix-model,no-effort-flag",
                                  self.rp.lines(result))
        self.assertEqual(self.rp.choice("antigravity", "default", "implement", 3),
                         ("default", "none", "matrix-model,no-effort-flag", False))

    def test_kindless_rules_never_pick_for_another_kind(self):
        self.assertIn("antigravity default", self.lines("advisor", level=3))
        self.assertIn("antigravity default", self.lines("advisor", level=4))
        with_model = OWNER.replace("transcription; models", "transcription; model gemini-base; models")
        self.assertIn("antigravity gemini-base", self.lines("advisor", level=3, matrix=with_model))

    def test_kind_never_filters_candidates(self):
        # codex holds code-review, antigravity none: both are printed, in line order.
        self.assertEqual(self.lines("code-review"), ["codex gpt-codex-9", "antigravity gemini-4-neon-high"])
        self.assertEqual(self.lines("advisor"), ["codex gpt-codex-9", "antigravity default"])

    def test_pick_without_type_runs_from_the_command_line(self):
        with mock.patch.object(self.rp, "host_text", return_value=host(OWNER)), \
                mock.patch.object(self.rp, "routing_evidence", return_value=(agy(claude_gpt=3, gemini=60), {})):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = self.rp.main(["pick", "--kind", "security-review", "--level", "3"])
        self.assertEqual(code, 0)
        # The pinned -high suffix is held to the level-3 ceiling and printed at medium.
        self.assertEqual(output.getvalue(), "antigravity gemini-4-neon-medium effort=medium why=matrix-model,model-suffix,capped"
                         " reason-required quota-fallback\n"
                         "codex gpt-codex-9 effort=medium why=matrix-model,level-3\n")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.rp.main(["pick", "--kind", "reviewing", "--level", "3"])

    def test_final_model_out_of_quota_drops_the_agent(self):
        self.assertIn("drop antigravity: out of quota", self.lines("security-review", quota=agy(claude_gpt=3, gemini=2)))
        self.assertIn("drop antigravity: out of quota", self.lines("code-review", quota=agy(claude_gpt=60, gemini=2)))
        self.assertIn("antigravity gemini-4-neon-high", self.lines("code-review", quota=agy(claude_gpt=3, gemini=60)))
        self.assertIn("antigravity claude-opus-5-5-high", self.lines("security-review", quota=agy(claude_gpt=60, gemini=2)))
        # With no rule, quota is judged on the model the line prints (the advisor cell, Neon, in the gemini pool).
        self.assertIn("drop antigravity: out of quota", self.lines("advisor", quota=agy(claude_gpt=60, gemini=2)))
        self.assertIn("antigravity default", self.lines("advisor", quota=agy(claude_gpt=2, gemini=60)))

    def test_rate_limit_marker_drops_whatever_the_pools_say(self):
        now = datetime.now(timezone.utc)
        marker = (f"Quota agy: rate-limit marker {stamp(now - timedelta(minutes=5))}; "
                  f"out of quota until {stamp(now + timedelta(hours=1))} (advisory)")
        self.assertIn("drop antigravity: out of quota", self.lines("security-review", quota=[marker] + agy(claude_gpt=60, gemini=60)))

    def test_then_never_applies_to_other_families(self):
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
                  "- codex: levels 1-5; models gpt-a then gpt-b for code-review\n\n")
        self.assertEqual(self.lines("code-review", matrix=matrix), ["codex gpt-a"])
        self.assertEqual(self.lines("code-review", quota=depleted("codex"), matrix=matrix),
                         ["no eligible runner", "drop codex: out of quota"])

    def test_without_rules_behavior_is_unchanged(self):
        self.assertEqual(picked(self.rp.pick(host(), "frontend", 3, kind="security-review")),
                         ["claude default", "codex default",
                          "drop claudealt: earlier eligible install of the same family"])

    def test_model_and_effort_come_from_the_owner_matrix(self):
        # Owner decision, 01/12/2026 (models.md "Matrix"): the cell of kind, family and level; a pin keeps its model
        # and takes the cell's effort; a removed or excluded pin is replaced by the cell.
        c = self.rp.choice
        self.assertEqual(c("claude", None, "implement", 1), ("claude-haiku-5-5", "low", "matrix-implement-1,level-1", False))
        self.assertEqual(c("claude", None, "implement", 2)[:2], ("claude-sonnet-5-6", "medium"))
        self.assertEqual(c("claude", None, "implement", 3, "frontend")[:2], ("claude-opus-5-6", "medium"))
        self.assertEqual(c("claudealt", "claude-opus-5-5", "implement", 2),
                         ("claude-opus-5-5", "medium", "matrix-model,level-2", True))
        self.assertEqual(c("claude", None, "implement", 5)[:2], ("claude-opus-5-6", "high"))
        self.assertEqual(c("codex", None, "implement", 2), ("gpt-6.1-terra", "medium", "matrix-implement-2,level-2", False))
        self.assertEqual(c("codex", None, "code-review", 4)[:2], ("gpt-6.2-sol", "high"))
        # Astra runs at medium wherever the defaults pick it (spec decision 41, owner decision 09/12/2026).
        self.assertEqual(c("codex", None, "implement", 5)[:2], ("gpt-6.3-astra", "medium"))
        self.assertEqual(c("codex", None, "implement", 2, "transcription")[:2], ("gpt-6.1-terra", "low"))
        self.assertEqual(c("codex", "gpt-6-luna", "code-review", 2)[:3],
                         ("gpt-6.1-terra", "medium", "excluded-pin,matrix-code-review-2,level-2"))
        self.assertEqual(c("codex", None, "mechanical", 1)[:2], ("gpt-6-luna", "medium"))
        self.assertEqual(c("antigravity", None, "implement", 3), ("gemini-helium-medium", "medium", "matrix-implement-3,level-3", False))
        self.assertEqual(c("antigravity", None, "implement", 4)[:2], ("gemini-pro-orchestrator-neon", "planner"))
        self.assertEqual(c("antigravity", None, "security-review", 4)[:2], ("gemini-4-carbon-medium", "medium"))
        self.assertEqual(c("antigravity", "gemini-4-argon-high", "docs-review", 1)[:2], ("gemini-helium-medium", "medium"))
        self.assertEqual(c("antigravity", "gemini-4-hydrogen-medium", "implement", 5),
                         ("gemini-4-hydrogen-medium", "medium", "matrix-model,model-suffix", False))
        self.assertEqual(c("antigravity", "app", "implement", 3), ("app", "app", "matrix-model,app-effort", False))
        self.assertEqual(c("zcode", None, "implement", 3), ("default", "none", "no-effort-flag", False))
        self.assertEqual(c("claude", None, "advisor", 2)[:2], ("claude-sonnet-5-6", "low"))
        # The navigator kind was retired in 0.4.0; its alias row is gone.
        self.assertNotIn("navigator", self.rp.MATRIX)

    def test_first_dispatch_effort_ceiling_and_retry(self):
        # Owner direction, 01/12/2026: medium up to level 3, high at 4-5, xhigh only on a retry after high.
        c = self.rp.choice
        for kind in self.rp.MATRIX:
            for name in ("claude", "codex", "antigravity"):
                for level in range(1, 6):
                    effort = c(name, None, kind, level)[1]
                    allowed = ("low", "medium", "planner") if level <= 3 else ("low", "medium", "high", "planner")
                    self.assertIn(effort, allowed, (kind, name, level))
        self.assertEqual(c("codex", None, "code-review", 4, retry=True)[:3],
                         ("gpt-6.2-sol", "xhigh", "matrix-code-review-4,level-4,retry"))
        self.assertEqual(c("codex", None, "code-review", 3, retry=True)[:2], ("gpt-6.2-sol", "high"))
        self.assertEqual(c("antigravity", None, "code-review", 5, retry=True)[:2], ("gemini-4-carbon-high", "high"))
        self.assertEqual(c("antigravity", None, "code-review", 4, retry=True)[:2], ("gemini-4-neon-xhigh", "xhigh"))
        self.assertEqual(c("codex", None, "mechanical", 2, retry=True)[:2], ("gpt-6-luna", "medium"))
        # A pinned suffix above the ceiling is printed at the ceiling.
        self.assertEqual(c("antigravity", "gemini-4-neon-xhigh", "code-review", 4),
                         ("gemini-4-neon-high", "high", "matrix-model,model-suffix,capped", True))
        self.assertEqual(c("antigravity", "gemini-4-neon-max", "code-review", 2)[:2], ("gemini-4-neon-medium", "medium"))
        # A suffixless pin carries the routed effort in its id, the only place Antigravity reads it.
        self.assertEqual(c("antigravity", "gemini-4-neon", "code-review", 4),
                         ("gemini-4-neon-high", "high", "matrix-model,level-4,suffix-added", True))
        self.assertEqual(c("antigravity", "gemini-4-hydrogen", "implement", 2)[:2], ("gemini-4-hydrogen-medium", "medium"))
        # Implementation levels 4-5 name an orchestrator; a pinned model there still carries the routed effort.
        self.assertEqual(c("antigravity", "gemini-4-hydrogen", "implement", 4),
                         ("gemini-4-hydrogen-high", "high", "matrix-model,level-4,suffix-added", True))
        self.assertEqual(c("antigravity", "gemini-4-hydrogen", "implement", 5)[:2], ("gemini-4-hydrogen-high", "high"))
        self.assertEqual(c("antigravity", "gemini-4-neon-xhigh", "implement", 5)[:2], ("gemini-4-neon-high", "high"))
        self.assertEqual(c("antigravity", "gemini-pro-orchestrator", "implement", 5)[:2], ("gemini-pro-orchestrator", "planner"))

    def test_plan_row_is_the_owner_s(self):
        # Owner decision, 01/12/2026: Opus from level 3 on Claude Code.
        c = self.rp.choice
        self.assertEqual(c("claude", None, "plan", 2)[:2], ("claude-sonnet-5-6", "medium"))
        self.assertEqual(c("claude", None, "plan", 3)[:2], ("claude-opus-5-6", "medium"))
        self.assertEqual(c("codex", None, "plan", 2)[:2], ("gpt-6.2-sol", "low"))
        self.assertEqual(c("codex", None, "plan", 3)[:2], ("gpt-6.2-sol", "medium"))
        self.assertEqual(c("antigravity", None, "plan", 2)[:2], ("gemini-helium-medium", "medium"))
        self.assertEqual(c("antigravity", None, "plan", 3)[:2], ("gemini-4-neon-medium", "medium"))
        self.assertEqual(c("antigravity", None, "plan", 5)[:2], ("gemini-4-carbon-high", "high"))
        lines = self.rp.lines(self.rp.pick(host(PLAN), None, 2, kind="plan"))
        self.assertEqual(lines, ["claude claude-sonnet-5-6 effort=medium why=matrix-plan-2,level-2",
                                 "codex gpt-6.2-sol effort=low why=matrix-plan-2,level-2",
                                 "drop claudealt: level 2 outside 3-5"])
        lines = self.rp.lines(self.rp.pick(host(PLAN), None, 3, kind="plan"))
        self.assertEqual(lines, ["claudealt claude-opus-5-5 effort=medium why=matrix-model,level-3 reason-required",
                                 "codex gpt-6.2-sol effort=medium why=matrix-plan-3,level-3",
                                 "drop claude: earlier eligible install of the same family"])

    def test_mythos_pinned_for_security_review_needs_a_reason(self):
        text = ("## Assignment matrix\n\n- Consent: yes (2026-12-03)\n- Judge: host\n"
                "- claude: levels 1-5; models claude-mythos-5-2 for security-review\n\n")
        # A pin takes its cell's effort; the Claude level-5 security cell is Fable at medium (spec decisions 38, 41).
        lines = self.rp.lines(self.rp.pick(host(text), None, 5, kind="security-review"))
        self.assertEqual(lines, ["claude claude-mythos-5-2 effort=medium why=matrix-model,level-5 reason-required"])
        lines = self.rp.lines(self.rp.pick(host(text), None, 3, kind="code-review"))
        self.assertEqual(lines, ["claude claude-sonnet-5-6 effort=medium why=matrix-code-review-3,level-3"])

    def test_the_author_family_keeps_reviews_by_a_higher_model(self):
        # docs/specs/higher-model-reviews.md
        text = ("## Assignment matrix\n\n- Consent: yes (2026-12-03)\n- Judge: host\n"
                "- claude: levels 1-5; models claude-mythos-5-2 for security-review, levels 5-5 | "
                "claude-fable-5-2 for security-review, code-review, levels 4-5\n\n")
        def lines(kind, level, author_model="claude-opus-5-5"):
            return self.rp.lines(self.rp.pick(host(text), None, level, author="claude", kind=kind, author_model=author_model))
        # Each pin takes its cell's effort, medium at levels 4-5 since spec decisions 38 and 41.
        for kind, level, model, effort in (("security-review", 5, "mythos", "medium"), ("code-review", 5, "fable", "medium"),
                                           ("security-review", 4, "fable", "medium"), ("code-review", 4, "fable", "medium")):
            self.assertEqual(lines(kind, level), [f"claude claude-{model}-5-2 effort={effort} why=matrix-model,"
                                                  f"level-{level} reason-required"])
        for kind, level in (("security-review", 3), ("code-review", 3), ("implement", 4)):
            self.assertIn("drop claude: author family", lines(kind, level))
        for author_model in (None, "fable", "claude-fable-5-2"):
            self.assertIn("drop claude: author family", lines("security-review", 5, author_model))
        opus = text.replace("models claude-mythos-5-2 for security-review, levels 5-5 | "
                            "claude-fable-5-2 for security-review, code-review, levels 4-5", "model claude-opus-5-5")
        for author_model, kept in (("claude-sonnet-5-5", True), ("claude-opus-5-5", False), (None, False)):
            found = self.rp.lines(self.rp.pick(host(opus), None, 2, author="claude", kind="code-review",
                                               author_model=author_model))
            self.assertEqual(found[0].startswith("claude claude-opus-5-5"), kept, found)

    def test_fable_runs_from_level_4_and_mythos_at_5_whatever_the_pin(self):
        c = self.rp.choice
        for model, floor in (("claude-fable-5-2", 4), ("claude-mythos-5-2", 5)):
            for kind in ("implement", "security-review", "plan"):
                for level in range(1, 6):
                    found = c("claudealt", model, kind, level)
                    if level >= floor:
                        self.assertEqual(found[0], model)
                    else:
                        self.assertEqual(found[0], c("claudealt", None, kind, level)[0])
                        self.assertTrue(found[2].startswith(f"below-level-pin,matrix-{kind}-{level}"), found)
        self.assertTrue(c("claude", "fable", "implement", 1)[2].startswith("below-level-pin"))
        # Another family's install keeps the pin, and so its quota pool (round 3 of PR 450).
        self.assertTrue(c("antigravity", "claude-fable-5-2", "implement", 1)[0].startswith("claude-fable-5-2"))
        self.assertEqual(c("claude", "claude-opus-5-5", "implement", 1)[0], "claude-opus-5-5")

    def test_exclusions_cover_every_accepted_alias(self):
        c = self.rp.choice
        for pin in ("gemini-4-argon", "gemini-4-argon-low", "gemini-3.8-flash", "gemini-pro-orchestrator-argon",
                    "gpt-oss-120b-medium"):
            self.assertTrue(c("antigravity", pin, "implement", 2)[2].startswith("excluded-pin"), pin)
        self.assertEqual(c("zcode", "gpt-oss-120b-medium", "implement", 3), ("default", "none", "excluded-pin,no-effort-flag", False))
        self.assertEqual(c("zcode", "glm-5", "implement", 3), ("glm-5", "none", "matrix-model,no-effort-flag", False))

    def test_quota_and_rank_follow_the_printed_model(self):
        argon = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
                 "- antigravity: levels 1-5; model gemini-4-argon-high\n\n")
        # The excluded Argon pin prints Neon, so the gemini pool decides, not the legacy argon pool.
        result = self.rp.pick(host(argon), None, 3, quota_lines=agy(argon=3, gemini=60), kind="security-review")
        self.assertEqual(self.rp.lines(result),
                         ["antigravity gemini-4-neon-medium effort=medium why=excluded-pin,matrix-security-review-3,level-3"
                          " reason-required"])
        self.assertEqual(self.rp.rank(result, "antigravity", "gemini-4-neon-medium"), (1, None))
        self.assertEqual(self.rp.rank(result, "antigravity", "gemini-4-argon-high")[0], 0)
        self.assertIn("drop antigravity: out of quota",
                      self.rp.lines(self.rp.pick(host(argon), None, 3, quota_lines=agy(argon=60, gemini=3),
                                                 kind="security-review")))

    def test_mechanical_kind_runs_from_the_command_line(self):
        with mock.patch.object(self.rp, "host_text", return_value=host(OWNER)), \
                mock.patch.object(self.rp, "routing_evidence", return_value=([], {})):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = self.rp.main(["pick", "--kind", "mechanical", "--level", "1"])
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), "codex gpt-codex-9 effort=medium why=matrix-model,level-1\n"
                         "antigravity gemini-helium-medium effort=medium why=matrix-mechanical-1,level-1\n")

    def test_invalid_rule_means_no_route(self):
        broken = OWNER.replace("for code-review", "for reviewing")
        self.assertEqual(self.lines("code-review", matrix=broken), ["matrix invalid; no route, run /setup delegation"])


PLAN = ("## Assignment matrix\n\n- Consent: yes (2026-11-30)\n- Judge: host\n"
        "- claude: levels 1-5\n"
        "- claudealt: levels 3-5; model claude-opus-5-5; models claude-opus-5-5 then claude-sonnet-5-5 for plan; "
        "roles plan\n"
        "- codex: levels 1-5; roles code-review\n\n")


class IndependentReviewLevelTest(RoutePickTestCase):
    def query(self, lines, quota=(), level=2, author="claude", **options):
        from tests.decision_matrix_fixture import host, rp
        text = host(lines)
        return rp.routed_pick(text, None, level, author=author, quota_lines=quota, kind="review.code", **options)

    def test_both_routers_name_the_same_borrowed_cell(self):
        from tests.decision_matrix_fixture import host, rp, rr
        lines = ["claude: levels 1-5; roles code-review", "codexalt: levels 3-5"]
        result = self.query(lines)
        self.assertEqual(result.survivors, [("codexalt", None)])
        line = rp.lines(result)[0]
        self.assertTrue(line.startswith("codexalt gpt-6.2-sol effort=medium "))
        for word in ("requested-level=2", "selected-level=3", "route=independence-level-band"):
            self.assertIn(word, line.split())
        row, = rr.route("claude", host(lines), [], kinds=("code",), level=2)
        self.assertEqual(row, ("codex", "headless", "independence-level-band", "codexalt", "gpt-6.2-sol",
                               "effort=medium", "requested-level=2", "selected-level=3", "pick-kind=code-review"))

    def test_below_floor_candidate_yields_to_independence_search(self):
        from tests.decision_matrix_fixture import reading
        lines = ["claude: levels 1-5; roles code-review", "codexalt: levels 2-2", "antigravity: levels 3-5"]
        for quota, expected in (([], ("codexalt", 2, False)),
                                ([reading("codex", "alt", week=12, floor=20)], ("antigravity", 3, True))):
            with self.subTest(quota=bool(quota)):
                picked = self.query(lines, quota).assignment
                self.assertEqual((picked.run.agent, picked.selected, picked.borrowed), expected)

    def test_distance_then_lower_eligible_level(self):
        from tests.decision_matrix_fixture import reading
        lines = ["claude: levels 1-5; roles code-review", "codexalt: levels 1-1", "antigravity: levels 3-3"]
        floored = reading("codex", "alt", week=12, floor=20)
        agy_floored = reading("antigravity", "default", week=12, floor=20, pool="gemini")
        for high, quota, expected in ((3, [floored], "antigravity"), (3, [], "codexalt"),
                                      (3, [floored, agy_floored], None), (4, [floored], "antigravity")):
            with self.subTest(high=high, readings=len(quota)):
                picked = self.query([*lines[:2], f"antigravity: levels {high}-{high}"], quota)
                self.assertEqual(picked.assignment.run.agent if picked.assignment else None, expected)

    def test_role_then_matrix_order_and_first_eligible_install(self):
        from tests.decision_matrix_fixture import reading
        lines = ["claude: levels 1-5", "antigravity: levels 3-3", "codexalt: levels 3-3",
                 "codexbeta: levels 3-3; roles code-review"]
        # An unpinned holder prefers its family, whose first eligible install is still codexalt.
        self.assertEqual(self.query(lines).assignment.run.agent, "codexalt")
        depleted = [reading("codex", "alt", five=0)]
        self.assertEqual(self.query(lines, depleted).assignment.run.agent, "codexbeta")
        lines[0] += "; roles code-review"
        lines[-1] = "codexbeta: levels 3-3"
        self.assertEqual(self.query(lines).assignment.run.agent, "antigravity")
        self.assertEqual(self.query([lines[0], lines[2], lines[1], lines[3]]).assignment.run.agent, "codexalt")

    def test_alternative_rechecks_reach_model_and_authors(self):
        from tests.decision_matrix_fixture import ALLOWED, host, rp
        lines = ["claude: levels 1-5; roles code-review", "codexalt: levels 3-3", "antigravity: levels 4-4"]
        for text, authors in ((host(lines, blocked=("codex",)), ["claude"]),
                              (host(lines, allowed={**ALLOWED, "Codex": "gpt-6.2-astra"}), ["claude"]),
                              (host(lines), ["claude", "codex"])):
            result = rp.routed_pick(text, None, 2, author=authors, kind="code-review")
            self.assertEqual((result.assignment.run.agent, result.assignment.selected), ("antigravity", 4))

    def test_docs_owner_model_is_checked_before_borrowing_code(self):
        from tests.decision_matrix_fixture import machine, reach, rp, rr
        text = machine() + reach()
        own = [{"install": "claude", "model": "claude-sonnet-5-5", "effort": "low"}]
        donor = [{"install": "codexalt", "model": "gpt-6.2-sol", "effort": "high"}]
        data = {"schema": 1, "consent": "2026-12-07",
                "installs": {i: {"levels": [1, 5]} for i in ("claude", "codexalt", "antigravity")},
                "rows": {"review.docs": {"1-5": [{"install": "antigravity", "model": "claude-opus-5-5",
                                                  "effort": "medium"}]},
                         "review.code": {"1-2": own, "3": donor, "4-5": own}}}
        source = rp.dm.source_state(text, json.dumps(data).encode())
        self.assertEqual(source.state, "matrix")
        pick = rp.routed_pick(text, None, 2, author="claude", kind="review.docs", source=source)
        row, = rr.route("claude", text, [], kinds=("docs",), level=2, source=source)
        self.assertEqual((pick.kind, pick.assignment.selected, pick.assignment.run.agent),
                         ("code-review", 3, "codexalt"))
        self.assertEqual(row[3:], ("codexalt", "gpt-6.2-sol", "effort=high", "requested-level=2",
                                   "selected-level=3", "pick-kind=code-review"))

    def test_search_requires_known_authors_and_an_approved_matrix(self):
        from tests.decision_matrix_fixture import dm, host, machine, rp
        lines = ["claude: levels 1-5; roles code-review", "codexalt: levels 3-3"]
        with self.assertRaisesRegex(ValueError, "unverified author"):
            self.query(lines, author=["claude", "unknown"])
        for source in (dm.source_state(machine(), b"{"), dm.source_state(host(lines), b"{")):
            result = rp.routed_pick(host(lines), None, 2, source=source, author="claude", kind="code-review")
            self.assertIsNone(result.assignment)
            self.assertNotIn("codexalt", dict(result.survivors))
        self.assertIsNone(rp.routed_pick(machine(), None, 2, author="claude", kind="code-review").assignment)
        self.assertIsNone(self.query(lines, author=None).assignment)

    def test_non_review_picks_stay_at_the_requested_level(self):
        from tests.decision_matrix_fixture import host, rp
        text = host(["claude: levels 1-5", "codexalt: levels 3-5; roles code-review, advisor, plan"])
        for kind in ("implement", "advisor", "plan"):
            with self.subTest(kind=kind):
                result = rp.routed_pick(text, None, 2, author="claude", kind=kind)
                self.assertIsNone(result.assignment)
                self.assertNotIn("codexalt", dict(result.survivors))
                self.assertIn(("codexalt", "level 2 outside 3-5"), result.drops)

    def test_only_review_cli_queries_accumulate_author_exclusions(self):
        from tests.decision_matrix_fixture import rp
        result = rp.Pick("valid", None, 2)
        result.coordinator = "claude"
        for kind, authors in (("review.code", ["claude", "codex"]), ("plan", "codex"), ("base-merge", "codex")):
            with self.subTest(kind=kind), mock.patch.object(rp, "answer", return_value=result) as query:
                with contextlib.redirect_stdout(io.StringIO()):
                    rp.main(["pick", "--level", "2", "--kind", kind, "--author", "claude", "--author", "codex"])
                self.assertEqual(query.call_args.args[2], authors)


class PlanKindTest(RoutePickTestCase):
    """docs/specs/plan-kind.md: `--kind plan` puts the `plan` role holder first; the rest keep line order."""

    def setUp(self):
        synthetic_home(self)
        self.rp = load()

    def lines(self, kind="plan", level=3, quota=(), matrix=PLAN):
        return picked(self.rp.pick(host(matrix), None, level, quota_lines=list(quota), kind=kind))

    def test_holder_goes_first_with_its_plan_model(self):
        self.assertEqual(self.lines(), ["claudealt claude-opus-5-5", "codex default",
                                        "drop claude: earlier eligible install of the same family"])

    def test_other_kinds_keep_line_order(self):
        self.assertEqual(self.lines("implement"), ["claude default", "codex default",
                          "drop claudealt: earlier eligible install of the same family"])
        self.assertEqual(self.lines("code-review"), ["claude default", "codex default",
                          "drop claudealt: earlier eligible install of the same family"])

    def test_holder_dropped_falls_back_to_line_order(self):
        self.assertEqual(self.lines(level=2), ["claude default", "codex default", "drop claudealt: level 2 outside 3-5"])
        current = datetime.now(timezone.utc)
        work = [f"Quota claude/alt: measured {stamp(current - timedelta(minutes=5))}; "
                f"week-all 7d: 3% remaining, resets {stamp(current + timedelta(days=2))}"]
        self.assertEqual(self.lines(quota=work), ["claude default", "codex default", "drop claudealt: out of quota"])

    def test_without_holder_line_order(self):
        self.assertEqual(self.lines(matrix=PLAN.replace("; roles plan", "")),
                         ["claude default", "codex default",
                          "drop claudealt: earlier eligible install of the same family"])

    def test_command_line_accepts_plan(self):
        with mock.patch.object(self.rp, "host_text", return_value=host(PLAN)), \
                mock.patch.object(self.rp, "routing_evidence", return_value=([], {})):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = self.rp.main(["pick", "--kind", "plan", "--level", "4"])
        self.assertEqual((code, output.getvalue()), (0, "claudealt claude-opus-5-5 effort=medium why=matrix-model,level-4 reason-required\n"
                            "codex gpt-6.2-sol effort=high why=matrix-plan-4,level-4 reason-required\n"
                            "drop claude: earlier eligible install of the same family\n"))


if __name__ == "__main__":
    unittest.main()
