"""The end-to-end test of docs/specs/decision-matrix.md part G5 for the consumers moved onto the resolver.

A temporary data root holds `host.md` (three standard installs and one extra Codex install, synthetic names), a quota
cache and a `decision-matrix.json` the test places itself. Changing one cell (the first candidate of `review.code` at
level 3, separately of `implement.fix` at level 4, and separately of `advisor` at level 3) is reflected, with no other
edit, by `route_pick.py pick` (also `--kind advisor`), `review_route.py`'s row, the rank `ledger.py start` records and
the doctor grid (`decision_matrix.py show` and `checkup.py --grid`). Synthetic data only: no real install name, no
network, no environment read or printed.
"""
import contextlib
from copy import deepcopy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account
from tests.decision_matrix_fixture import ROOT, machine, reach, rc, rp, rr, section, stamp

dm = rr.dm  # the resolver the consumers import
qp = rr.quota_probe
PICK = ROOT / "skills/delegate/scripts/route_pick.py"
LEDGER = ROOT / "skills/delegate/scripts/ledger.py"
CHECKUP = ROOT / "skills/setup/scripts/checkup.py"
PROGRESS = ROOT / "skills/setup/scripts/project_progress.py"
RESOLVER = ROOT / "skills/delegate/scripts/decision_matrix.py"
WRITER = ROOT / "skills/setup/scripts/matrix_setup.py"


def C(install, model, effort):
    return {"install": install, "model": model, "effort": effort}


EXTRA = C("codexalt", "gpt-6.2-sol", "medium")  # the extra Codex install, out of quota in the cache
REVIEW_3 = [C("antigravity", "gemini-4-carbon", "medium"), C("codex", "gpt-6.2-sol", "medium"), EXTRA]
FIX_4 = [C("claude", "claude-opus-5-5", "high"), C("codex", "gpt-6.2-astra", "medium")]
ADVISOR_3 = [C("codex", "gpt-6.2-astra", "medium"), C("antigravity", "gemini-4-neon", "medium")]


def matrix(text, review_3=REVIEW_3, fix_4=FIX_4, advisor_3=ADVISOR_3):
    """A confirmed file for this host: converted from its section (state `matrix`), with the two cells under test."""
    review_other = [C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-carbon", "medium")]
    return {"schema": 1, "consent": "2026-12-07",
            "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-08"},
            "installs": {name: {"levels": [1, 5]} for name in ("claude", "codex", "codexalt", "antigravity")},
            "rows": {"review.code": {"1-2": review_other, "3": review_3, "4-5": review_other},
                     "implement.fix": {"1-3": [C("claude", "claude-sonnet-5-5", "medium"), C("codex", "gpt-6.2-sol", "medium")],
                                       "4": fix_4,
                                       "5": {"plan": True, "run": FIX_4}},
                     "advisor": {"1-2": ADVISOR_3, "3": advisor_3, "4-5": ADVISOR_3}}}


class ShortWindowFirst(unittest.TestCase):
    NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = account(self, Path(folder.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        (self.root / "state/quota").mkdir(parents=True, mode=0o700)
        for path in (self.home / ".finolabs", self.root, self.root / "state"):
            path.chmod(0o700)
        self.enterContext(mock.patch.object(qp, "now", return_value=self.NOW))
        self.enterContext(mock.patch.object(qp, "read_family", side_effect=AssertionError("started a quota reading")))
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True))
        self.host()
        self.quota()

    def write(self, name, value):
        path = self.root / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        path.chmod(0o600)
        return path

    def host(self, lines=("codex: levels 1-5", "codexalt: levels 1-5"), changed=-60, family="codex"):
        executable = f"/opt/synthetic/{family}"
        primary = self.home / (".codex" if family == "codex" else ".claude")
        entry = "Codex home" if family == "codex" else "Claude config"
        self.text = machine() + reach() + section(lines) + (
            f"## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-14\n- Agents: {family}\n"
            f"- Executable {family}: {executable}\n- Resolved {family}: {executable}\n"
            f"- Resolved digest {family}: {hashlib.sha256(executable.encode()).hexdigest()}\n"
            f"- {entry}: default: {primary}\n- {entry}: alt: /opt/synthetic/alternate\n"
            f"- Weekly floor: {family}/alt=30\n")
        path = self.write("host.md", self.text)
        changed_at = (self.NOW + timedelta(minutes=changed)).timestamp()
        os.utime(path, (changed_at, changed_at))

    def quota(self, *, short=(None, 0.1), weekly=(0.8, 0.8), age=(5, 5), errors=("", ""), delay=30,
              family="codex"):
        cache, backoffs = {}, {}
        week_name, short_name = ("codex", "codex") if family == "codex" else ("week-all", "session")
        for label, five, week, minutes, error in zip(("default", "alt"), short, weekly, age, errors):
            if minutes is None:
                continue
            groups = [qp.group(week_name, "weekly", week, stamp(self.NOW + timedelta(days=2)))]
            if five is not None:
                groups.append(qp.group(short_name, "5h", five, stamp(self.NOW + timedelta(hours=2))))
            cache[label] = {"measured": stamp(self.NOW - timedelta(minutes=minutes)), "source": qp.SOURCES[family],
                            "groups": groups}
            backoffs[label] = {"retry_after": stamp(self.NOW + timedelta(minutes=delay)), "error": error}
        self.write("state/quota/quota.json", {family: cache})
        self.write("state/quota/backoff.json", {family: backoffs})

    def matrix(self, **changes):
        first = C("codex", "gpt-6.2-sol", "medium")
        second = C("codexalt", "gpt-6.2-sol", "medium")
        data = matrix(self.text, review_3=[dict(first, pin="default"), dict(second, pin="default")],
                      fix_4=[first, second])
        for install in ("antigravity", "claude"):
            del data["installs"][install]
        del data["rows"]["advisor"]
        for band in ("1-2", "4-5"):
            data["rows"]["review.code"][band] = [dict(first, pin="default")]
        data["rows"]["implement.fix"]["1-3"] = [first]
        data["rows"]["implement.fix"]["5"] = {"plan": True, "run": [first]}
        if "second" in changes:
            second.update(changes["second"])
        if "levels" in changes:
            data["installs"]["codexalt"]["levels"] = changes["levels"]
        if changes.get("pool"):
            data["pools"] = {"alternate": ["codexalt", "codexthird"]}
            data["installs"]["codexthird"] = {"levels": [1, 5]}
        if changes.get("review_pin"):
            del data["rows"]["review.code"]["3"][0]["pin"]
        self.write("decision-matrix.json", data)
        self.assertEqual(dm.load_source(dm.host_text()).state, "matrix")

    def pick(self, kind="implement.fix", level=4, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(rp.main(["pick", "--kind", kind, "--level", str(level), *args]), 0)
        return output.getvalue().splitlines()

    def assert_winner(self, lines, winner, *, promoted=False):
        self.assertEqual(lines[0].split()[0], winner, lines)
        self.assertEqual(",5h-window-first" in lines[0], promoted, lines)

    def test_equal_installs_promote_at_or_above_the_threshold_and_keep_the_drop_reason(self):
        self.matrix()
        for short in (0.1, 0.099, 0.05):
            with self.subTest(short=short):
                self.quota(short=(None, short))
                lines = self.pick()
                self.assert_winner(lines, "codexalt", promoted=True)
                self.assertIn("drop codex: earlier eligible install of the same family", lines)

    def test_matrix_order_when_capabilities_differ(self):
        for changes in ({"second": {"model": "gpt-6.2-astra"}}, {"second": {"effort": "low"}},
                        {"levels": [2, 5]}, {"pool": True}):
            with self.subTest(changes=changes):
                self.matrix(**changes)
                self.assert_winner(self.pick(), "codex")

    def test_gateway_does_not_displace_the_familys_own_program(self):
        self.host(("claude: levels 1-5", "claudealt: levels 1-5"), family="claude")
        self.quota(family="claude")
        first = C("claude", "claude-opus-5-5", "medium")
        second = C("claudealt", "claude-opus-5-5", "medium")
        data = matrix(self.text)
        data["installs"] = {"claude": {"levels": [1, 5]},
                            "claudealt": {"levels": [1, 5], "gateway": ["claude-opus-5-5"]}}
        data["rows"] = {"implement.fix": {"1-4": [first, second], "5": {"plan": True, "run": [first]}}}
        self.write("decision-matrix.json", data)
        self.assertEqual(dm.load_source(dm.host_text()).state, "matrix")
        lines = self.pick()
        self.assertEqual([line.split()[0] for line in lines], ["claude", "claudealt"])
        self.assertFalse(any(",5h-window-first" in line for line in lines))

    def test_no_plan_limits_keeps_matrix_order(self):
        self.host(("claude: levels 1-5", "claudealt: levels 1-5"), family="claude")
        self.quota(family="claude", errors=("no-limits", ""), delay=7 * 24 * 60)  # a reply from just now
        lines, _ = rp.routing_evidence(dm.host_text())
        self.assertIn("Quota claude/default: no plan limits (no reading)", lines)
        self.assert_winner(self.pick("implement", 4), "claude")

    def test_no_plan_limits_keeps_its_slot_in_a_legacy_row(self):
        self.host(("claude: levels 1-5", "codex: levels 1-5"), family="claude")
        lines = ["Quota claude/default: no plan limits (no reading)",
                 f"Quota codex/default: measured {stamp(self.NOW)}; "
                 f"codex 5h: 80% remaining, resets {stamp(self.NOW + timedelta(hours=1))}"]
        _, entries, _ = dm.legacy_pick(self.text, "implement", 4, lines=lines)
        self.assertEqual([entry.install for entry in entries], ["claude", "codex"])

    def test_claude_weekly_only_is_unknown_for_short_window_preference(self):
        self.host(("claude: levels 1-5", "claudealt: levels 1-5"), family="claude")
        self.quota(family="claude")
        evidence, _ = rp.routing_evidence(dm.host_text())
        self.assertIsNone(qp.short_window_state(evidence, "claude", ("default",)))
        self.assertIs(qp.short_window_state(evidence, "claude", ("alt",)), True)
        self.assert_winner(self.pick("implement", 4), "claude")

    def test_matrix_order_without_two_usable_readings_and_only_one_short_window(self):
        self.matrix()
        for reading in ({"age": (16, 5)}, {"age": (5, 16)}, {"short": (0.8, 0.1)},
                        {"short": (None, None)}, {"weekly": (0.8, 0.2)}, {"short": (None, 0.049)},
                        {"errors": ("timeout", "")}, {"errors": ("", "unfinished")},
                        {"errors": ("", "timeout"), "delay": -1}):
            with self.subTest(reading=reading):
                self.quota(**reading)
                self.assert_winner(self.pick(), "codex")
        for age in ((-1, 5), (5, -1), (None, 5), (5, None)):
            with self.subTest(age=age):
                self.quota(age=age)
                with mock.patch.dict(os.environ, {"FNL_QUOTA_PROBE": "off"}):
                    self.assert_winner(self.pick(), "codex")
                with mock.patch.object(qp, "read_family") as read_family:
                    lines = self.pick()
                read_family.assert_called_once_with("codex", 30)
                unread, winner = ("codexalt", "codex") if age[0] == 5 else ("codex", "codexalt")
                self.assert_winner(lines, winner)
                self.assertIn(f"drop {unread}: quota unread", lines)
        self.quota()
        self.host(changed=-5)
        self.assert_winner(self.pick(), "codex")

    def test_the_next_install_takes_over_when_the_short_window_runs_out(self):
        self.matrix()
        self.assert_winner(self.pick(), "codexalt", promoted=True)
        self.quota(short=(None, 0.0))
        lines = self.pick()
        self.assert_winner(lines, "codex")
        self.assertIn("drop codexalt: out of quota", lines)

    def test_a_recorded_quota_outcome_still_makes_the_short_window_install_ineligible(self):
        self.matrix()
        self.assert_winner(self.pick(), "codexalt", promoted=True)
        start = {"id": "short", "event": "start", "agent": "codex", "install": "codexalt", "model": "gpt-6.2-sol",
                 "ts": stamp(self.NOW - timedelta(minutes=3))}
        finish = {"id": "short", "event": "finish", "outcome": "quota", "ts": stamp(self.NOW - timedelta(minutes=1))}
        self.write("ledger.jsonl", "\n".join(json.dumps(item) for item in (start, finish)) + "\n")
        lines = self.pick()
        self.assert_winner(lines, "codex")
        self.assertTrue(any(line.startswith("drop codexalt: ") and "recorded" in line for line in lines))

    def test_base_merge_uses_the_short_window_only_for_equal_installs(self):
        args = ("base-merge", 1, "--author", "codex")
        self.assert_winner(self.pick(*args), "codexalt", promoted=True)
        self.host(("codex: levels 1-5", "codexalt: levels 2-5"))
        self.assert_winner(self.pick(*args), "codex")

    def test_review_uses_the_short_window_and_honors_the_explicit_pin(self):
        self.matrix()
        self.assert_winner(self.pick("review.code", 3, "--author", "claude"), "codexalt", promoted=True)
        self.matrix(review_pin=True)
        self.assert_winner(self.pick("review.code", 3, "--author", "claude"), "codex")
        (self.root / "decision-matrix.json").unlink()
        self.host(("codex: levels 1-5; roles code-review", "codexalt: levels 1-5"))
        self.assert_winner(self.pick("review.code", 3, "--author", "claude"), "codexalt", promoted=True)
        text = dm.host_text()
        lines, labels = rp.routing_evidence(text)
        runs = rc.runs(text, lines, "code-review", 3, configured=labels)
        self.assertEqual(runs[0].agent, "codexalt")
        self.host(("codex: levels 1-5; models gpt-6.2-sol for code-review; roles code-review",
                   "codexalt: levels 1-5; models gpt-6.2-sol for code-review"))
        self.assert_winner(self.pick("review.code", 3), "codex")

    def test_plan_role_yields_to_an_equal_short_window_only_without_a_pin(self):
        # Put the role holder last in the legacy matrix to exercise role order before the preference.
        self.host(("codexalt: levels 1-5", "codex: levels 1-5; roles plan"))
        self.quota(short=(None, None))
        self.assert_winner(self.pick("plan", 4), "codex")
        self.quota()
        self.assert_winner(self.pick("plan", 4), "codexalt", promoted=True)
        self.host(("codexalt: levels 1-5; models gpt-6.2-sol for plan",
                   "codex: levels 1-5; models gpt-6.2-sol for plan; roles plan"))
        self.assert_winner(self.pick("plan", 4), "codex")

    def test_confirmed_plan_pin_stays_in_place_in_the_plan_and_split_rows(self):
        self.matrix()
        data = json.loads((self.root / "decision-matrix.json").read_text())
        first, second = data["rows"]["implement.fix"]["4"]
        first, second = dict(first, pin="default"), dict(second, pin="default")
        data["rows"]["plan"] = {"1-3": {"default": True}, "4-5": [first, second]}
        self.write("decision-matrix.json", data)
        for kind, level in (("plan", 4), ("implement.fix", 5)):
            self.assert_winner(self.pick(kind, level), "codexalt", promoted=True)
        del first["pin"]
        self.write("decision-matrix.json", data)
        for kind, level in (("plan", 4), ("implement.fix", 5)):
            self.assert_winner(self.pick(kind, level), "codex")

    def test_self_follows_the_exact_coordinator_install(self):
        args = ("implement", 4, "--coordinator", "codex")
        lines = self.pick(*args)
        self.assert_winner(lines, "codexalt", promoted=True)
        self.assertNotIn(" self", lines[0])
        self.assertTrue(self.pick(*args, "--coordinator-install", "codexalt")[0].endswith(" self"))
        self.quota(short=(None, None))
        self.assertTrue(self.pick(*args)[0].endswith(" self"))


class OneCellEveryConsumer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = account(self, Path(folder.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        (self.root / "state/quota").mkdir(parents=True)
        for path in (self.home / ".finolabs", self.root, self.root / "state", self.root / "state/quota"):
            path.chmod(0o700)
        # Three standard installs and one extra Codex install (`codexalt`), recorded in the legacy section the file
        # was converted from, so the digest matches and the source is the file.
        self.text = machine() + reach() + section(["claude: levels 1-5", "codex: levels 1-5", "codexalt: levels 1-5",
                                                   "antigravity: levels 1-5"])
        self.write("host.md", self.text.encode())
        self.quota()
        self.place()

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        path.chmod(0o600)

    def quota(self, default=0.8, alt=0.0):
        """A fresh cache: the default Codex login has quota, the extra install is out."""
        now = datetime.now(timezone.utc)
        def entry(fraction):
            return {"measured": stamp(now - timedelta(minutes=5)), "source": qp.SOURCES["codex"],
                    "groups": [{"name": "codex", "window": "5h", "remaining_fraction": fraction,
                                "reset_time": stamp(now + timedelta(hours=2))}]}
        self.write("state/quota/quota.json",
                   json.dumps({"codex": {"default": entry(default), "alt": entry(alt)}}).encode())

    def place(self, **cells):
        self.write("decision-matrix.json", json.dumps(matrix(self.text, **cells)).encode())

    def run_script(self, *argv, cwd=None):
        """A script run from a folder outside any repository (or `cwd`), with only the synthetic home in its
        environment."""
        return subprocess.run([sys.executable, "-I", *map(str, argv)], capture_output=True, text=True,
                              env={"HOME": str(self.home)}, cwd=cwd or self.home, timeout=60)

    def script(self, *argv, cwd=None):
        done = self.run_script(*argv, cwd=cwd)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def starts(self):
        ledger = self.root / "ledger.jsonl"
        return ledger.read_text().splitlines() if ledger.exists() else []

    def ledger_rank(self, install, model, effort, checkout=None):
        """The rank `ledger.py start` records for an `implement.fix` level-4 dispatch of this tuple."""
        self.script(LEDGER, "start", "--project", "e2e", "--task", "fix", "--kind", "implement", "--grade", "hard",
                 "--level", "4", "--shape", "fix", "--agent", install, "--model", model, "--effort", effort,
                 "--budget", "30", "--coordinator", "antigravity", *(("--checkout", checkout) if checkout else ()))
        last = (self.root / "ledger.jsonl").read_text().splitlines()[-1]
        record = json.loads(last)
        return record["row"], record["row_rank"]

    def advisor_pick(self, level):
        return self.script(PICK, "pick", "--kind", "advisor", "--level", str(level), "--coordinator", "claude").splitlines()

    def doctor_grid(self, row, level):
        return [line for line in self.script(CHECKUP, "--grid").splitlines() if line.startswith(f"| {row} | {level} |")]

    def consumers(self, kind, level, author="claude", review=("code",)):
        """What each consumer answers now, read from the data root alone."""
        done = subprocess.run([sys.executable, "-I", str(PICK), "pick", "--kind", kind, "--level", str(level),
                               "--author", author], capture_output=True, text=True, env={"HOME": str(self.home)},
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        text = dm.host_text()
        source = dm.load_source(text)
        self.assertEqual(source.state, "matrix")
        rows = rr.route(author, text, qp.status_lines(), kinds=review, level=level, source=source)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dm.main(["show"]), 0)
        grid = [line for line in out.getvalue().splitlines() if line.startswith(f"| {self.row(kind)} | {level} |")]
        self.assertEqual(self.doctor_grid(self.row(kind), level), grid)  # checkup.py --grid renders the same grid
        return {"pick": done.stdout.splitlines(), "review_route": rows, "grid": grid}

    @staticmethod
    def row(kind):
        return "review.code" if kind == "review.code" else "implement.fix"

    def test_review_code_level_3(self):
        before = self.consumers("review.code", 3)
        self.assertTrue(before["pick"][0].startswith("antigravity gemini-4-carbon-medium effort=medium "), before)
        self.assertEqual(before["review_route"], [("antigravity", "headless", "assigned")])
        self.assertEqual(before["grid"], ["| review.code | 3 | antigravity gemini-4-carbon-medium medium > "
                                          "codex gpt-6.2-sol medium > codexalt gpt-6.2-sol medium |"])
        self.assertIn("drop codexalt: out of quota", before["pick"])  # the quota cache is read
        self.place(review_3=[C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-carbon", "medium"), EXTRA])
        after = self.consumers("review.code", 3)
        self.assertTrue(after["pick"][0].startswith("codex gpt-6.2-sol effort=medium "), after)
        self.assertEqual(after["review_route"], [("codex", "headless", "assigned")])
        self.assertEqual(after["grid"], ["| review.code | 3 | codex gpt-6.2-sol medium > "
                                         "antigravity gemini-4-carbon-medium medium > codexalt gpt-6.2-sol medium |"])
        # Level 2 is another cell: unchanged.
        self.assertEqual(self.consumers("review.code", 2)["review_route"], [("codex", "headless", "assigned")])

    def test_implement_fix_level_4(self):
        before = self.consumers("implement.fix", 4, author="antigravity")
        self.assertTrue(before["pick"][0].startswith("claude claude-opus-5-5 effort=high "), before)
        self.assertEqual(before["grid"], ["| implement.fix | 4 | claude claude-opus-5-5 high > codex gpt-6.2-astra medium |"])
        self.place(fix_4=[C("codex", "gpt-6.2-astra", "medium"), C("claude", "claude-opus-5-5", "high")])
        after = self.consumers("implement.fix", 4, author="antigravity")
        self.assertTrue(after["pick"][0].startswith("codex gpt-6.2-astra effort=medium "), after)
        self.assertEqual(after["grid"], ["| implement.fix | 4 | codex gpt-6.2-astra medium > claude claude-opus-5-5 high |"])
        # Review routing does not read implementation rows: its row is the same before and after.
        self.assertEqual(after["review_route"], before["review_route"])

    def test_implement_fix_level_4_ledger_rank(self):
        self.assertEqual(self.ledger_rank("claude", "claude-opus-5-5", "high"), ("implement.fix", 1))
        self.place(fix_4=[C("codex", "gpt-6.2-astra", "medium"), C("claude", "claude-opus-5-5", "high")])
        self.assertEqual(self.ledger_rank("claude", "claude-opus-5-5", "high"), ("implement.fix", 2))

    def test_a_single_cells_file_moves_a_converted_install_to_a_gateway(self):
        install = "claudealt"
        self.text = machine() + reach() + section([
            "claudealt: levels 1-2; models claude-sonnet-5-5 for implement, plan; roles plan",
            "codexalt: levels 1-5; roles code-review",
            "codex: levels 1-5",
        ])
        self.write("host.md", self.text.encode())
        self.quota(alt=0.8)
        path = self.root / "decision-matrix.json"
        path.unlink()
        preview = self.script(WRITER, "convert")
        self.script(WRITER, "convert", "--yes", preview.split("Token: ")[1].split()[0])
        before = json.loads(path.read_text())

        fast, plan = "auto/fast-coder", "auto/planner"
        installs = deepcopy(before["installs"])
        installs[install]["gateway"] = [fast, plan]
        rows = deepcopy(before["rows"])
        for row, cells in rows.items():
            for cell in cells.values():
                run = cell.get("run", cell) if isinstance(cell, dict) else cell
                lists = run.get("types", {}).values() if isinstance(run, dict) else [run] if isinstance(run, list) else []
                for candidates in lists:
                    for index in reversed(range(len(candidates))):
                        item = candidates[index]
                        if item.get("install") != install:
                            continue
                        if row.startswith("review."):
                            del candidates[index]
                        elif row.startswith("implement.") or row == "plan":
                            candidates[index] = C(install, plan if row == "plan" else fast, item["effort"])
        self.assertNotEqual(rows["review.code"], before["rows"]["review.code"])
        self.assertTrue(any(item.get("pin") == "default" for cell in rows["review.code"].values() for item in cell))
        cells = self.home / "cells.json"
        cells.write_text(json.dumps({"installs": installs, "rows": {row: cell for row, cell in rows.items()
                                                                   if cell != before["rows"][row]}}))
        preview = self.script(WRITER, "preview", "--cells", cells)
        self.assertEqual(json.loads(path.read_text()), before)
        self.script(WRITER, "apply", "--cells", cells, "--yes", preview.split("Token: ")[1].split()[0])
        after = json.loads(path.read_text())
        self.assertEqual(after["rows"], rows)
        self.assertEqual(after["installs"], installs)

        key = "gw-claudealt-" + hashlib.sha256(fast.encode()).hexdigest()[:12]
        for level in (1, 2):
            with self.subTest(level=level):
                first = self.script(PICK, "pick", "--shape", "fix", "--level", str(level),
                                    "--coordinator", "antigravity").splitlines()[0].split()
                self.assertEqual(first[:2], [install, fast])
                effort = first[2].removeprefix("effort=")
                done = self.start_tuple(install, fast, effort, "--shape", "fix", level=level)
                self.assertEqual(done.returncode, 0, done.stderr)
                record = json.loads(self.starts()[-1])
                self.assertEqual((record["model"], record["family"], record["gateway"]), (key, "unknown", True))
                self.assertNotIn(fast, self.starts()[-1])
                self.script(LEDGER, "finish", record["id"], "--outcome", "cancelled")

    def review_start(self, agent, model, level=3):
        return self.run_script(LEDGER, "start", "--project", "e2e", "--task", "review", "--kind", "review",
                               "--review-kind", "code", "--grade", "medium", "--level", str(level), "--agent", agent,
                               "--model", model, "--effort", "medium", "--author", "claude", "--budget", "30",
                               "--coordinator", "claude")

    def test_review_start_follows_the_row_the_router_prints(self):
        """Code B1: `ledger.py start` reads the same resolver source as `review_route.py`."""
        done = self.review_start("antigravity", "gemini-4-carbon-medium")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(self.starts()[-1])["row"], "review.code")
        self.place(review_3=[C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-carbon", "medium"), EXTRA])
        refused = self.review_start("antigravity", "gemini-4-carbon-medium")
        self.assertIn("assigned this review to codex", refused.stderr)
        done = self.review_start("codex", "gpt-6.2-sol")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_rejected_file_without_a_section_starts_nothing(self):
        """Code B2: part E7's no route refuses before anything is written."""
        self.write("host.md", (machine() + reach()).encode())
        self.write("decision-matrix.json", b'{"schema": 1, "bogus": 1}')
        done = self.run_script(LEDGER, "start", "--project", "e2e", "--task", "fix", "--kind", "implement",
                               "--grade", "hard", "--level", "4", "--shape", "fix", "--agent", "codex", "--model",
                               "gpt-6.2-sol", "--budget", "30")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ledger: refused: no route", done.stderr)
        self.assertEqual(self.starts(), [])

    def test_an_effort_other_than_the_routed_one_is_refused(self):
        """Code B2: in a confirmed matrix the effort is part of the routed tuple."""
        done = self.run_script(LEDGER, "start", "--project", "e2e", "--task", "fix", "--kind", "implement",
                               "--grade", "hard", "--level", "4", "--shape", "fix", "--agent", "claude", "--model",
                               "claude-opus-5-5", "--effort", "low", "--budget", "30", "--coordinator", "antigravity")
        self.assertIn("effort not listed for claude", done.stderr)
        self.assertEqual(self.starts(), [])

    def test_an_approved_project_override_reaches_pick_and_start(self):
        """Decision B24 end to end through the shipped setup writer (code B4): `project_progress.py settings --set
        decision-matrix=<JSON>` approves the override, and the picker, the recorded rank and the doctor read it."""
        import project_store as store
        repo = Path(os.path.realpath(self.home)) / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        override = json.dumps({"rows": {"implement.fix": {"4": list(reversed(FIX_4))}}})
        out = self.script(PROGRESS, "settings", "--set", "decision-matrix=" + override, cwd=repo)
        self.assertIn("decision-matrix changed", out)
        self.assertEqual(store.settings_state(repo)[0], "approved")
        self.assertIn("project override in force", self.script(CHECKUP, "--full", cwd=repo))
        picked = self.script(PICK, "pick", "--kind", "implement.fix", "--level", "4", "--author", "antigravity",
                             cwd=repo).splitlines()
        self.assertTrue(picked[0].startswith("codex gpt-6.2-astra effort=medium "), picked)
        outside = self.script(PICK, "pick", "--kind", "implement.fix", "--level", "4", "--author", "antigravity")
        self.assertTrue(outside.startswith("claude claude-opus-5-5 effort=high "), outside)
        self.assertEqual(self.ledger_rank("claude", "claude-opus-5-5", "high", checkout=repo), ("implement.fix", 2))
        self.assertEqual(self.ledger_rank("claude", "claude-opus-5-5", "high"), ("implement.fix", 1))
        # The same writer clears it, and the repository routes by the user's matrix again.
        self.assertIn("decision-matrix changed",
                      self.script(PROGRESS, "settings", "--clear", "decision-matrix", cwd=repo))
        again = self.script(PICK, "pick", "--kind", "implement.fix", "--level", "4", "--author", "antigravity",
                            cwd=repo)
        self.assertTrue(again.startswith("claude claude-opus-5-5 effort=high "), again)

    def review_row(self, kind="code", author="claude"):
        text = dm.host_text()
        return rr.route(author, text, qp.status_lines(), kinds=(kind,), level=3, source=dm.load_source(text))

    def test_a_confirmed_review_falls_back_in_the_row_order(self):
        """Code B3 (decision B22): with the first candidate out, the row's next candidate reviews, not the next family
        in the global order (Codex through its extra install)."""
        self.quota(default=0.0, alt=0.8)
        self.place(review_3=[C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-carbon", "medium"), EXTRA])
        self.assertEqual(self.review_row(), [("antigravity", "headless", "capability")])
        self.place(review_3=[C("codex", "gpt-6.2-sol", "medium"), EXTRA, C("antigravity", "gemini-4-carbon", "medium")])
        self.assertEqual(self.review_row(), [("codex", "headless", "assigned")])

    def test_a_docs_owner_running_an_author_model_routes_as_code(self):
        """Code B3: the docs owner reviews only through a seat whose model family is not an author's (part E8): an
        Antigravity install running a Claude model is no independent reviewer of a Claude change."""
        data = matrix(self.text, review_3=[C("codex", "gpt-6.2-sol", "medium"),
                                           C("antigravity", "gemini-4-carbon", "medium")])
        data["rows"]["review.docs"] = {"1-5": [C("antigravity", "claude-opus-5-5", "medium"),
                                               C("codex", "gpt-6.2-sol", "medium")]}
        self.write("decision-matrix.json", json.dumps(data).encode())
        self.assertEqual(self.review_row("docs"), [("codex", "headless", "assigned")])
        self.assertEqual(self.review_row("docs", author="codex"), [("antigravity", "headless", "assigned")])

    def resolve(self, *argv):
        """`decision_matrix.py resolve` lines: (head line, [(install, model, {field: value})] of its runnable lines)."""
        lines = self.script(RESOLVER, "resolve", *argv).splitlines()
        entries = []
        for line in lines[1:]:
            words = line.split()
            if len(words) > 2 and words[2].startswith("effort="):
                entries.append((words[0], words[1], dict(w.split("=", 1) for w in words[2:] if "=" in w)))
        return lines[0], entries

    def start_tuple(self, install, model, effort, *more, kind="implement", level=4, coordinator="antigravity"):
        family = dm.family_of(install)
        agent = ("--agent", family) + (("--install", install) if install != family else ())
        return self.run_script(LEDGER, "start", "--project", "e2e", "--task", "t", "--kind", kind, "--grade", "hard",
                               "--level", str(level), *agent, "--model", model, "--effort", effort, "--budget", "30",
                               "--coordinator", coordinator, *more)

    def test_a_start_binds_the_phase_and_step_of_its_entry(self):
        """Code B2 of round 2: a level-5 plan and run are separate entries; each start records its own phase and step,
        and a step that names another entry is refused before anything is written."""
        _, entries = self.resolve("--row", "implement.fix", "--level", "5", "--coordinator", "antigravity")
        self.assertEqual({fields["step"].split(".")[0] for _, _, fields in entries}, {"plan", "run"})
        for install, model, fields in entries:
            with self.subTest(step=fields["step"]):
                done = self.start_tuple(install, model, fields["effort"], "--shape", "fix", "--step", fields["step"],
                                        level=5)
                self.assertEqual(done.returncode, 0, done.stderr)
                record = json.loads(self.starts()[-1])
                self.assertEqual((record["phase"], record["step"]), (fields["step"].split(".")[0], fields["step"]))
        one, other = next((a, b) for a in entries for b in entries
                          if (a[0], a[1], a[2]["effort"]) != (b[0], b[1], b[2]["effort"]))
        before = len(self.starts())
        done = self.start_tuple(one[0], one[1], one[2]["effort"], "--shape", "fix", "--step", other[2]["step"], level=5)
        self.assertIn("step or seat not in the routing answer", done.stderr)
        self.assertEqual(len(self.starts()), before)

    def test_a_retry_start_is_the_step_resolve_printed(self):
        """Code B2 of round 2: `resolve --retry-from` output reaches start through the same values."""
        head, entries = self.resolve("--row", "implement.fix", "--level", "4", "--coordinator", "antigravity")
        origin = head.split("origin=", 1)[1].split()[0]
        failed = entries[0]
        retry = (origin, failed[2]["step"], failed[0], failed[1], failed[2]["effort"])
        _, following = self.resolve("--row", "implement.fix", "--level", "4", "--coordinator", "antigravity",
                                    "--retry-from", *retry)
        self.assertEqual(len(following), 1, following)
        install, model, fields = following[0]
        done = self.start_tuple(install, model, fields["effort"], "--shape", "fix", "--retry-from", *retry)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(self.starts()[-1])["step"], fields["step"])
        before = len(self.starts())
        again = self.start_tuple(failed[0], failed[1], failed[2]["effort"], "--shape", "fix", "--retry-from", *retry)
        self.assertNotEqual(again.returncode, 0)
        plain = self.start_tuple(install, model, fields["effort"], "--shape", "fix", "--retry")
        self.assertIn("resolve --retry-from", plain.stderr)
        self.assertEqual(len(self.starts()), before)

    def test_committee_and_choose_starts_follow_their_own_rows(self):
        """Code B8 of round 2: a committee member is checked against its seat, and choose-mode advice against the
        `advisor.choose` row, not the ordinary advice pick (which drops the coordinator's family)."""
        _, seats = self.resolve("--row", "committee", "--level", "3", "--coordinator", "claude")
        mine = next(entry for entry in seats if entry[2].get("seat") == "coordinator")
        done = self.start_tuple(mine[0], mine[1], mine[2]["effort"], "--seat", "coordinator", kind="committee",
                                level=3, coordinator="claude")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(self.starts()[-1])["seat"], "coordinator")
        hosts = ("--lease-hosts", "codex,antigravity")
        _, chosen = self.resolve("--row", "advisor.choose", "--level", "3", "--coordinator", "claude", *hosts)
        install, model, fields = chosen[0]
        done = self.start_tuple(install, model, fields["effort"], "--pick-kind", "advisor.choose", *hosts,
                                kind="advise", level=3, coordinator="claude")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(self.starts()[-1])["row"], "advisor.choose")

    def test_advisor_level_3(self):
        before = self.advisor_pick(3)
        self.assertTrue(before[0].startswith("codex gpt-6.2-astra effort=medium "), before)
        self.assertEqual(self.doctor_grid("advisor", 3),
                         ["| advisor | 3 | codex gpt-6.2-astra medium > antigravity gemini-4-neon-medium medium |"])
        self.place(advisor_3=[C("antigravity", "gemini-4-neon", "medium"), C("codex", "gpt-6.2-astra", "medium")])
        after = self.advisor_pick(3)
        self.assertTrue(after[0].startswith("antigravity gemini-4-neon-medium effort=medium "), after)
        self.assertEqual(self.doctor_grid("advisor", 3),
                         ["| advisor | 3 | antigravity gemini-4-neon-medium medium > codex gpt-6.2-astra medium |"])
        # Level 2 is another cell: unchanged.
        self.assertTrue(self.advisor_pick(2)[0].startswith("codex gpt-6.2-astra effort=medium "))


if __name__ == "__main__":
    unittest.main()
