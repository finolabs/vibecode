"""Quota acceptance uses synthetic account homes and fake programs only."""
import copy
import io
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from tests.hook_fixture import target
import unittest
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from unittest import mock

from tests.test_shared_copies import ci_copy_groups

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import quota_probe as qp
import data_root as dr
from tests.data_root_fixture import account

FIXTURES = ROOT / "tests/fixtures/quota"
COPIES = ["scripts/quota_probe.py", *[f"skills/{name}/scripts/quota_probe.py" for name in
          ("setup", "delegate", "update", "review-gate", "tidy")]]
MEASURED = qp.timestamp("2026-11-05T09:00:00Z")


class ParsersTest(unittest.TestCase):
    def fixture(self, agent):
        return json.loads((FIXTURES / (qp.SOURCES[agent] + ".json")).read_text())

    def test_fixtures_and_exact_fields(self):
        for agent, count in (("agy", 5), ("codex", 1)):
            groups = qp.parse(agent, json.dumps(self.fixture(agent)), MEASURED)
            self.assertEqual(len(groups), count)
            for item in groups:
                self.assertEqual(set(item), {"name", "window", "remaining_fraction", "reset_time"})

    def require_claude_zone(self):
        try:
            ZoneInfo("Asia/Saigon")
        except ZoneInfoNotFoundError:
            self.skipTest("Asia/Saigon is unavailable: no system timezone data or tzdata package")

    def test_claude_fixture_and_exact_fields(self):
        self.require_claude_zone()
        claude = qp.parse("claude", json.dumps(self.fixture("claude")), MEASURED)
        self.assertEqual(len(claude), 3)
        for item in claude:
            self.assertEqual(set(item), {"name", "window", "remaining_fraction", "reset_time"})
        self.assertEqual(claude[0]["reset_time"], "2026-11-05T10:49:00Z")
        self.assertEqual(claude[2]["name"], "week-model")
        self.assertAlmostEqual(claude[0]["remaining_fraction"], .57)

    def test_claude_reset_time_without_minutes_is_read(self):
        # Claude Code prints an on-the-hour reset as `6pm`, not `6:00pm`.
        self.require_claude_zone()
        data = self.fixture("claude")
        data["result"] = "\n".join((
            "You are currently using your subscription to power your Claude Code usage", "",
            "Current session: 37% used \u00b7 resets Nov 5 at 5:59pm (Asia/Saigon)",
            "Current week (all models): 5% used \u00b7 resets Nov 9 at 5:59pm (Asia/Saigon)",
            "Current week (Fable): 0% used \u00b7 resets Nov 9 at 6pm (Asia/Saigon)"))
        groups = qp.parse("claude", json.dumps(data), MEASURED)
        self.assertEqual([item["name"] for item in groups], ["session", "week-all", "week-model"])
        self.assertEqual(groups[2]["reset_time"], "2026-11-09T11:00:00Z")
        self.assertAlmostEqual(groups[2]["remaining_fraction"], 1.0)
        data["result"] = data["result"].replace("at 6pm", "at 6:5pm")
        with self.assertRaises(qp.ShapeError):
            qp.parse("claude", json.dumps(data), MEASURED)

    def test_claude_reset_date_with_year_is_read(self):
        self.require_claude_zone()
        data = self.fixture("claude")
        data["result"] = "\n".join((
            "Current session: 10% used · 1h 57m of 5h · resets Dec 28 at 2:40am (Asia/Saigon)",
            "Current week (all models): 2% used · day 1 of 7 · resets Jan 3, 2027 at 6pm (Asia/Saigon)",
            "Current week (Fable): 0% used · resets Jan 3, 2027 at 6pm (Asia/Saigon)"))
        measured = qp.timestamp("2026-12-27T16:37:00Z")
        groups = qp.parse("claude", json.dumps(data), measured)
        for item, fraction, reset in zip(groups, (.9, .98, 1.0),
                                         ("2026-12-27T19:40:00Z", "2027-01-03T11:00:00Z",
                                          "2027-01-03T11:00:00Z")):
            self.assertAlmostEqual(item["remaining_fraction"], fraction)
            self.assertEqual(item["reset_time"], reset)
        self.assertEqual(len(groups), 3)
        for year in ("2026", "2028", "oops"):
            data_with_wrong_year = dict(data, result=data["result"].replace("2027", year))
            with self.subTest(year=year), self.assertRaises(qp.ShapeError):
                qp.parse("claude", json.dumps(data_with_wrong_year), measured)

    def test_provider_resets_are_bounded_by_window_with_slack(self):
        for window, minutes, hours in (("5h", 300, 5), ("weekly", 10080, 168), ("unknown", 90, 168)):
            for extra, accepted in ((15, True), (16, False)):
                reset = MEASURED + qp.timedelta(hours=hours, minutes=extra)
                codex = self.fixture("codex")
                codex["result"]["rateLimits"]["primary"].update(
                    windowDurationMins=minutes, resetsAt=reset.timestamp())
                payloads = [(qp.parse_codex, codex)]
                if window != "unknown":
                    agy = {"status": "SUCCESS", "command": {"data": {"groups": [{
                        "name": "Gemini Models", "buckets": [{"window": window,
                        "remaining_fraction": .02, "reset_time": qp.stamp(reset)}]}]}}}
                    payloads.append((qp.parse_agy, agy))
                for parser, payload in payloads:
                    with self.subTest(parser=parser.__name__, window=window, extra=extra):
                        if accepted:
                            self.assertTrue(parser(payload, MEASURED))
                        else:
                            with self.assertRaises(qp.ShapeError):
                                parser(payload, MEASURED)
        codex["result"]["rateLimits"]["primary"]["resetsAt"] = 253402300799
        with self.assertRaises(qp.ShapeError):
            qp.parse_codex(codex, MEASURED)

    def test_claude_rejects_resets_beyond_window(self):
        self.require_claude_zone()
        for old, new in (("Nov 5 at 5:49pm", "Nov 6 at 5:49pm"),
                         ("Nov 9 at 3:59pm", "Nov 15 at 3:59pm")):
            data = self.fixture("claude")
            data["result"] = data["result"].replace(old, new)
            with self.subTest(reset=new), self.assertRaises(qp.ShapeError):
                qp.parse_claude(data, MEASURED)

    def test_fresh_rejects_far_future_and_window_overflow(self):
        current = MEASURED
        entry = dict(measured=qp.stamp(current - qp.timedelta(days=3)), groups=[
            qp.group("codex", "5h", .02, qp.stamp(current + qp.timedelta(days=30))),
            qp.group("codex", "weekly", .02, qp.stamp(current + qp.timedelta(days=300)))])
        self.assertFalse(qp.fresh(entry, current))
        for window, hours in (("5h", 5), ("weekly", 168), ("unknown", 168)):
            for minutes, expected in ((15, True), (16, False)):
                entry = dict(measured=qp.stamp(current), groups=[qp.group(
                    "codex", window, .02, qp.stamp(current + qp.timedelta(hours=hours, minutes=minutes)))])
                with self.subTest(window=window, minutes=minutes):
                    self.assertEqual(qp.fresh(entry, current), expected)

    def test_strict_shapes_and_prompt(self):
        for field in ("num_turns", "total_cost_usd"):
            bad = self.fixture("claude")
            bad[field] = 1
            with self.assertRaises(qp.PromptError):
                qp.parse("claude", json.dumps(bad), MEASURED)
        bad = self.fixture("codex")
        del bad["result"]["rateLimits"]["primary"]
        with self.assertRaises(qp.ShapeError):
            qp.parse("codex", json.dumps(bad), MEASURED)

    def test_claude_partial_current_line_is_unverified(self):
        data = self.fixture("claude")
        data["result"] = "Current unknown limits"
        with self.assertRaises(qp.ShapeError) as caught:
            qp.parse("claude", json.dumps(data), MEASURED)
        self.assertNotIsInstance(caught.exception, qp.NoLimitsError)

    def test_fraction_and_unknown_names(self):
        for value in (True, False, float("nan"), float("inf"), -.1, 1.1, "0.2"):
            bad = self.fixture("agy")
            bad["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = value
            with self.assertRaises(qp.ShapeError):
                qp.parse("agy", json.dumps(bad), MEASURED)
        bad = self.fixture("agy")
        bad["response"] = "not parsed"
        bad["command"]["data"]["groups"][0]["name"] = "arbitrary provider text"
        self.assertEqual(qp.parse_agy(bad)[0]["name"], "other")

    def test_a_disabled_bucket_is_skipped(self):
        # agy /usage reports a window that does not apply now as `"disabled": true` with no reset (seen since
        # 28/11/2026): the other buckets still parse, and the disabled one records no pool.
        data = self.fixture("agy")
        buckets = data["command"]["data"]["groups"][0]["buckets"]
        kept = len([b for g in data["command"]["data"]["groups"] for b in g["buckets"]])
        buckets.append({"id": "3p-5h", "window": "5h", "disabled": True, "remaining_fraction": 1})
        groups = qp.parse("agy", json.dumps(data), MEASURED)
        self.assertEqual(len(groups), kept)
        buckets[-1]["disabled"] = False
        with self.assertRaises(qp.ShapeError):
            qp.parse("agy", json.dumps(data), MEASURED)
        only = self.fixture("agy")
        only["command"]["data"]["groups"] = [{"name": "Gemini Models", "buckets": [
            {"id": "3p-5h", "window": "5h", "disabled": True, "remaining_fraction": 1}]}]
        with self.assertRaises(qp.ShapeError):
            qp.parse("agy", json.dumps(only), MEASURED)

    def test_claude_day_counter_and_unused_session_are_read(self):
        # Claude Code 2.1.346 puts `day N of 7` before a weekly reset and prints an unused session with no reset.
        self.require_claude_zone()
        data = self.fixture("claude")
        data["result"] = "\n".join((
            "Current session: 0% used",
            "Current week (all models): 65% used \u00b7 day 5 of 7 \u00b7 resets Nov 9 at 6pm (Asia/Saigon)",
            "Current week (Fable): 0% used \u00b7 resets Nov 9 at 6pm (Asia/Saigon)"))
        groups = qp.parse("claude", json.dumps(data), MEASURED)
        self.assertEqual([item["name"] for item in groups], ["week-all", "week-model"])
        self.assertAlmostEqual(groups[0]["remaining_fraction"], .35)
        self.assertEqual(groups[0]["reset_time"], "2026-11-09T11:00:00Z")
        for old, new in (("session: 0% used", "session: 3% used"), ("day 5 of 7", "day five"),
                         ("(Fable): 0% used \u00b7 resets Nov 9 at 6pm (Asia/Saigon)", "(Fable): 0% used")):
            bad = {**data, "result": data["result"].replace(old, new)}
            with self.subTest(line=new), self.assertRaises(qp.ShapeError):
                qp.parse("claude", json.dumps(bad), MEASURED)

    def test_claude_reply_without_a_session_line_stores_weekly_groups_only(self):
        # Claude Code 2.1.346 can print no `Current session` line: the 5-hour window is then not reported.
        self.require_claude_zone()
        data = self.fixture("claude")
        data["result"] = "\n".join((
            "Current week (all models): 95% used · day 7 of 7 · resets Dec 14 at 4pm (Asia/Saigon)",
            "Current week (Fable): 0% used · resets Dec 14 at 4pm (Asia/Saigon)"))
        measured = qp.timestamp("2026-12-13T05:00:00Z")
        groups = qp.parse("claude", json.dumps(data), measured)
        self.assertEqual([item["name"] for item in groups], ["week-all", "week-model"])
        self.assertAlmostEqual(groups[0]["remaining_fraction"], .05)
        self.assertAlmostEqual(groups[1]["remaining_fraction"], 1.0)
        week = data["result"].splitlines()
        session = "Current session: 37% used · resets Dec 13 at 5pm (Asia/Saigon)"
        refused = {
            "two session lines": [session, "Current session: 0% used"] + week,
            "session beside unused": [session, session] + week,
            "no week-all": week[1:],
            "two week-all": [week[0]] + week,
            "no week-model": week[:1],
            "unmatched line": ["Current extra: soon"] + week}
        for label, lines in refused.items():
            bad = {**data, "result": "\n".join(lines)}
            with self.subTest(case=label), self.assertRaises(qp.ShapeError):
                qp.parse("claude", json.dumps(bad), measured)

    def test_claude_session_line_with_elapsed_time_is_read(self):
        # Claude Code 2.1.346 can add how much of the 5-hour window has passed.
        self.require_claude_zone()
        data = self.fixture("claude")
        week = ("Current week (all models): 2% used · resets Dec 20 at 6pm (Asia/Saigon)",
                "Current week (Fable): 2% used · resets Dec 20 at 6pm (Asia/Saigon)")
        measured = qp.timestamp("2026-12-13T12:05:00Z")
        line = "Current session: 15% used · {} · resets Dec 13 at 11:20pm (Asia/Saigon)"
        for elapsed in ("45m of 5h", "3h of 5h", "1h 20m of 5h", "0m of 5h"):
            data["result"] = "\n".join((line.format(elapsed),) + week)
            with self.subTest(elapsed=elapsed):
                groups = qp.parse("claude", json.dumps(data), measured)
                self.assertEqual([item["name"] for item in groups], ["session", "week-all", "week-model"])
                self.assertAlmostEqual(groups[0]["remaining_fraction"], .85)
                self.assertEqual(groups[0]["reset_time"], "2026-12-13T16:20:00Z")
        for elapsed in ("6h of 5h", "45 of 5h", "of 5h", "45m of 7d"):
            data["result"] = "\n".join((line.format(elapsed),) + week)
            with self.subTest(elapsed=elapsed), self.assertRaises(qp.ShapeError):
                qp.parse("claude", json.dumps(data), measured)

    def test_an_unused_agy_window_without_reset_is_skipped(self):
        data = self.fixture("agy")
        groups = data["command"]["data"]["groups"]
        groups[:] = [pool for pool in groups if pool["name"] == "Gemini Models"]
        expected = qp.parse("agy", json.dumps(data), MEASURED)
        unused = [{"window": window, "remaining_fraction": 1} for window in ("5h", "weekly")]
        groups.append({"name": "Claude and GPT models", "buckets": unused})
        self.assertEqual(qp.parse("agy", json.dumps(data), MEASURED), expected)
        for bucket in unused:
            for fraction in (.9, True):
                with self.subTest(window=bucket["window"], fraction=fraction):
                    bucket["remaining_fraction"] = fraction
                    with self.assertRaises(qp.ShapeError):
                        qp.parse("agy", json.dumps(data), MEASURED)
                    bucket["remaining_fraction"] = 1

    def test_unresolvable_zone_is_unverified(self):
        bad = self.fixture("claude")
        bad["result"] = bad["result"].replace("Asia/Saigon", "Invalid/Zone")
        with self.assertRaisesRegex(qp.ShapeError, "zone"):
            qp.parse("claude", json.dumps(bad), MEASURED)
        with mock.patch.object(qp, "ZoneInfo", side_effect=ZoneInfoNotFoundError("no database")):
            with self.assertRaisesRegex(qp.ShapeError, "zone"):
                qp.parse("claude", json.dumps(self.fixture("claude")), MEASURED)

    def test_zone_and_year_rollover(self):
        self.require_claude_zone()
        data = self.fixture("claude")
        data["result"] = data["result"].replace("Nov 5 at 5:49pm", "Jan 1 at 1am").replace("Nov 9", "Jan 4").replace("Asia/Saigon", "UTC")
        groups = qp.parse_claude(data, qp.timestamp("2026-12-31T23:00:00Z"))
        self.assertTrue(groups[0]["reset_time"].startswith("2027-01-01"))

    def test_codex_windows_and_discarded_account_data(self):
        data = self.fixture("codex")
        limits = data["result"]["rateLimits"]
        limits["account"] = {"id": "synthetic", "email": "not-an-address"}
        for minutes, window in ((300, "5h"), (10080, "weekly"), (90, "unknown")):
            limits["primary"]["windowDurationMins"] = minutes
            result = qp.parse_codex(data)
            self.assertEqual(result[0]["window"], window)
            self.assertNotIn("credits", json.dumps(result))
            self.assertNotIn("synthetic", json.dumps(result))


class QuotaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.home = account(self, self.base / "account")
        self.root = dr.default_root()
        self.config_dir = self.home / ".claude"
        self.config_dir.mkdir(mode=0o700)
        # Test-only permission seam: the system temporary ancestor is writable.
        # Preserve all checks on the synthetic tree, files, ownership and symlinks.
        ancestors = {p.stat().st_ino for p in self.base.parents if p.stat().st_mode & 0o022}
        original = os.fstat
        def fstat(fd):
            info = original(fd)
            if info.st_ino in ancestors and stat.S_ISDIR(info.st_mode):
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info
        patch = mock.patch.object(os, "fstat", side_effect=fstat)
        patch.start()
        self.addCleanup(patch.stop)
        self.bin = self.base / "bin"
        self.bin.mkdir(mode=0o700)
        patch = mock.patch.dict(os.environ, {"PATH": str(self.bin) + os.pathsep + os.defpath})
        patch.start()
        self.addCleanup(patch.stop)
        # The actual interpreter is used only for our fixed synthetic programs.
        self.interpreter = str(Path(sys.executable).resolve())
        # The test runner itself may be installed under a package manager's git
        # tree. Trust only this exact running interpreter in synthetic programs;
        # keep every production check for fake executables and config folders.
        checked_path = qp.checked_path
        def test_path(value, **kwargs):
            if str(value) == self.interpreter and not kwargs.get("directory"):
                return b""
            return checked_path(value, **kwargs)
        patch = mock.patch.object(qp, "checked_path", side_effect=test_path)
        patch.start()
        self.addCleanup(patch.stop)
        excluded = self.real_excluded = qp.excluded
        def test_excluded(path):
            if "downloads" in (part.lower() for part in Path(path).parts):
                return excluded(path)
        patch = mock.patch.object(qp, "excluded", side_effect=test_excluded)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(mock.patch.stopall)

    def fake(self, agent, body=None):
        path = self.bin / agent
        if body is None:
            body = "print(" + repr((FIXTURES / (qp.SOURCES[agent] + ".json")).read_text()) + ")\n"
        path.write_text("#!" + self.interpreter + "\n" + body)
        path.chmod(0o700)
        return {"executable": str(path), "resolved": str(path), "interpreter": self.interpreter,
                "configs": {"default": str(self.config_dir) if agent == "claude" else None}}

    def configure(self, entries):
        lines = ["## Quota probe", "", "- Quota probe: on", "- Date: 2026-11-05",
                 "- Agents: " + ", ".join(entries)]
        for agent, entry in entries.items():
            lines += [f"- Executable {agent}: {entry['executable']}", f"- Interpreter {agent}: {entry['interpreter']}"]
            if "resolved" in entry:
                lines.append(f"- Resolved {agent}: {entry['resolved']}")
                lines.append(f"- Resolved digest {agent}: {qp.hashlib.sha256(entry['resolved'].encode()).hexdigest()}")
            if agent == "claude":
                lines += [f"- Claude config: {label}: {path}" for label, path in entry["configs"].items()]
            if agent == "codex":
                lines += [f"- Codex home: {label}: {path}" for label, path in entry["configs"].items() if path]
        dr.write_data("host.md", ("\n".join(lines) + "\n").encode())
        return entries

    def ready(self):
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "backoff.json", {})

    def test_canonical_opt_in_and_environment_off_only(self):
        decoy = self.base / "host.md"
        decoy.write_text("## Quota probe\n\n- Quota probe: on\n")
        with mock.patch.dict(os.environ, {"HOME": str(self.base), "ORCHESTRATION_HOST_CONFIG": str(decoy),
                                        "FNL_STATE_DIR": str(self.base), "XDG_STATE_HOME": str(self.base),
                                        "XDG_CONFIG_HOME": str(self.base), "FNL_QUOTA_PROBE": "on"}):
            self.assertEqual(qp.config(), {})
            entries = self.configure({"agy": self.fake("agy")})
            self.assertEqual(qp.config(), {name: {"configs": entry["configs"]} for name, entry in entries.items()})
            os.environ["FNL_QUOTA_PROBE"] = "off"
            self.assertEqual(qp.config(), {})
        dr.write_data("root.json", b"broken pointer")
        self.assertEqual(qp.config(), {})

    def test_fences_duplicates_and_missing_date_do_not_opt_in(self):
        self.configure({"agy": self.fake("agy")})
        original = dr.read_data("host.md")
        for body in (b"```\n" + original + b"```\n", original + original,
                     original.replace(b"- Date: 2026-11-05\n", b"")):
            dr.write_data("host.md", body)
            self.assertEqual(qp.config(), {})

    def test_read_throttle_and_age_floor(self):
        self.configure({"agy": self.fake("agy")})
        with mock.patch.object(qp, "command", wraps=qp.command) as command, mock.patch.object(qp, "now", return_value=MEASURED):
            self.assertIn(": read;", qp.read_family("agy", 0)[0])
            self.assertIn(": fresh;", qp.read_family("agy", 0)[0])
            self.assertEqual(command.call_count, 2)
        with mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(minutes=14, seconds=59)), mock.patch.object(qp, "command") as command:
            qp.read_family("agy", 0)
            command.assert_not_called()
        with mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(minutes=15)), mock.patch.object(qp, "command", wraps=qp.command) as command:
            self.assertIn(": read;", qp.read_family("agy", 0)[0])
            self.assertEqual(command.call_count, 1)


    def test_routes_only_models_from_the_installed_agy(self):
        from tests.decision_matrix_fixture import host, rp, rr

        neon = "gemini-4-neon-high"
        hydrogen = "gemini-4-hydrogen-high"
        offered = f"{hydrogen}\tHydrogen\ngemini-4-neon-medium\tNeon\ninvalid-id\tIgnored"
        usage = (FIXTURES / "agy-usage.json").read_text()
        self.configure({"agy": self.fake("agy", f"import sys\n"
            f"print({offered!r} if sys.argv[1:] == ['models'] else {usage!r})\n")})
        qp.read_family("agy")

        def text(model):
            return host(["claude: levels 1-5; roles code-review",
                         f"antigravity: levels 1-5; models {model} for code-review",
                         "codex: levels 1-5"])

        drops = []
        pick = rp.pick(text(neon), None, 4, kind="code-review")
        self.assertIn("drop antigravity: model not offered", rp.lines(pick))
        review, = rr.route("claude", text(neon), [], kinds=("code",), level=4, recorded_drops=drops)
        self.assertEqual(review[0], "codex")
        self.assertIn(("antigravity", "model not offered"), drops)
        pick = rp.pick(text(hydrogen), None, 4, kind="code-review")
        self.assertTrue(any(line.startswith(f"antigravity {hydrogen} ") for line in rp.lines(pick)))
        with mock.patch.object(qp, "read_json", side_effect=OSError):
            pick = rp.pick(text(neon), None, 4, kind="code-review")
            self.assertTrue(any(line.startswith(f"antigravity {neon} ") for line in rp.lines(pick)))

    def test_agy_models_are_reused_until_thirty_minutes(self):
        model = "gemini-helium-medium"
        usage = (FIXTURES / "agy-usage.json").read_text()
        offered = f"{model}\tDisplay name\ninvalid-id\tIgnored"
        self.configure({"agy": self.fake("agy", f"import sys\n"
            f"print({offered!r} if sys.argv[1:] == ['models'] else {usage!r})\n")})
        for minutes, expected in ((0, 1), (15, 0), (30, 1)):
            with self.subTest(minutes=minutes), mock.patch.object(qp, "command", wraps=qp.command) as command, \
                    mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(minutes=minutes)):
                self.assertEqual(qp.offered_models(), [model] if minutes == 15 else None)
                self.assertIn(": read;", qp.read_family("agy")[0])
                self.assertEqual(sum(call.kwargs.get("models", False) for call in command.call_args_list), expected)
                self.assertEqual(qp.offered_models(), [model])

    def test_marker_bound_and_stale_replacement(self):
        self.assertEqual(qp.MARKER_AGE, qp.MAX_INSTALLS * qp.TIMEOUT + 30)
        self.assertEqual(qp.MARKER_AGE, 150)
        with qp.state_folder(create=True) as folder:
            token = qp.claim_marker(folder, MEASURED)
            self.assertIsNone(qp.claim_marker(folder, MEASURED + qp.timedelta(seconds=149)))
            self.assertNotEqual(qp.claim_marker(folder, MEASURED + qp.timedelta(seconds=150)), token)
            started = MEASURED + qp.timedelta(seconds=300)
            token = qp.claim_marker(folder, started, family="claude")
            self.assertIsNone(qp.claim_marker(folder, started + qp.timedelta(seconds=389)))
            self.assertNotEqual(qp.claim_marker(folder, started + qp.timedelta(seconds=390)), token)


    def test_child_exact_environment_empty_cwd_and_planted_path(self):
        body = "import os,json,stat\nprint(json.dumps({'keys':sorted(os.environ),'cwd':os.getcwd(),'files':os.listdir('.'),'mode':stat.S_IMODE(os.stat('.').st_mode)}))\n"
        entry = self.fake("claude", body)
        planted = self.base / "repository"
        planted.mkdir()
        (planted / ".git").mkdir()
        sentinel = planted / "ran"
        (planted / "claude").write_text("#!/bin/sh\ntouch " + str(sentinel))
        (planted / "claude").chmod(0o700)
        decoys = {k: "decoy" for k in ("ANTHROPIC_BASE_URL", "NODE_OPTIONS", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "USER", "HOME")}
        decoys["PATH"] = os.pathsep.join((str(self.bin), str(planted)))
        with mock.patch.dict(os.environ, decoys, clear=True), mock.patch.object(qp.subprocess, "Popen", wraps=subprocess.Popen) as spawn:
            data = json.loads(qp.command("claude", entry, "default"))
        # macOS Python may add its own runtime variables after exec. Pin the
        # exact environment supplied at the process boundary, and parent drops.
        child_keys = set(data["keys"])
        self.assertNotIn("CLAUDE_CONFIG_DIR", child_keys)
        expected_keys = set(qp.environment("claude", [self.interpreter, str(self.bin / "claude")]))
        self.assertEqual(set(spawn.call_args.kwargs["env"]), expected_keys)
        runtime_keys = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
        self.assertLessEqual(child_keys, expected_keys | runtime_keys)
        self.assertGreaterEqual(child_keys, expected_keys)
        for key in ("ANTHROPIC_BASE_URL", "NODE_OPTIONS", "CODEX_HOME"):
            self.assertNotIn(key, child_keys)
        self.assertEqual(data["files"], [])
        self.assertEqual(data["mode"], 0o700)
        self.assertEqual(Path(data["cwd"]).parent, self.root / "tmp")
        self.assertFalse(Path(data["cwd"]).exists())
        self.assertFalse(sentinel.exists())

    def test_child_extra_claude_folder_and_account_environment(self):
        entry = self.fake("claude", "import os,json\nprint(json.dumps(sorted(os.environ)))\n")
        extra = self.home / ".claude-work"
        extra.mkdir(mode=0o700)
        entry["configs"] = {"renamed": str(self.config_dir), "work": str(extra)}
        self.configure({"claude": entry})
        entry = qp.config()["claude"]
        self.assertEqual(entry["configs"]["renamed"], str(self.config_dir))
        with mock.patch.dict(os.environ, {"USER": "decoy", "HOME": "decoy",
                                          "CLAUDE_CONFIG_DIR": "decoy", "PATH": str(self.bin)}, clear=True):
            data = json.loads(qp.command("claude", entry, "work"))
            self.assertGreaterEqual(set(data), {"CLAUDE_CONFIG_DIR", "HOME", "USER"})
            default = json.loads(qp.command("claude", entry, "renamed"))
            self.assertNotIn("CLAUDE_CONFIG_DIR", default)
            for agent in ("agy", "codex", "claude"):
                # A probe runs no model turn, so the afk stop and permission hooks are off in every child.
                env = qp.environment(agent, [self.interpreter, self.fake(agent)["executable"]])
                self.assertEqual((env["FNL_AFK_STOP"], env["FNL_AFK_PERMIT"], env["FNL_PROOF_NUDGE"]), ("off", "off", "off"))
            for agent in ("agy", "codex"):
                keys = set(qp.environment(agent, [self.interpreter, self.fake(agent)["executable"]]))
                self.assertGreaterEqual(keys, {"USER", "HOME"})
                self.assertNotIn("CLAUDE_CONFIG_DIR", keys)

    def test_runtime_changed_mode_owner_and_symlink_refused(self):
        entry = self.fake("agy")
        Path(entry["executable"]).chmod(0o777)
        with self.assertRaises(ValueError):
            qp.checked_executable("agy")
        Path(entry["executable"]).chmod(0o700)
        link = self.bin / "link"
        link.symlink_to(entry["executable"])
        with self.assertRaises(OSError):
            qp.checked_path(link)
        original = os.fstat
        inode = Path(entry["executable"]).stat().st_ino
        def foreign(fd):
            info = original(fd)
            if info.st_ino == inode:
                fields = list(info)
                fields[4] = os.getuid() + 123
                return os.stat_result(fields)
            return info
        with mock.patch.object(os, "fstat", side_effect=foreign):
            with self.assertRaises(ValueError):
                qp.checked_executable("agy")

    def test_config_folder_rejections(self):
        qp.validate_configs({"default": str(self.config_dir)})
        for folders in ({"bad": "relative"}, {"a": str(self.config_dir), "b": str(self.config_dir)},
                        {str(i): str(self.base / str(i)) for i in range(5)}):
            with self.assertRaises((OSError, ValueError)):
                qp.validate_configs(folders)
        symlink = self.base / "linked"
        symlink.symlink_to(self.config_dir)
        with self.assertRaises(OSError):
            qp.validate_configs({"linked": str(symlink)})
        for permissions in (0o770, 0o707):
            self.config_dir.chmod(permissions)
            with self.assertRaises(ValueError):
                qp.validate_configs({"default": str(self.config_dir)})
        self.config_dir.chmod(0o700)
        (self.home / ".git").mkdir()
        with self.assertRaises(ValueError):
            qp.validate_configs({"default": str(self.config_dir)})

    def test_read_cache_fields_labels_permissions_and_backoff(self):
        entry = self.fake("claude")
        second = self.home / "second"
        second.mkdir(mode=0o700)
        entry["configs"]["personal"] = str(second)
        self.configure({"claude": entry})
        self.ready()
        self.assertEqual(qp.dr.account_home(), self.home)
        self.assertEqual(qp.dr.consent_root(), self.root)
        # This test covers read/cache isolation. Real IANA conversion is tested
        # separately; a fixed offset keeps the cache test independent of tzdata.
        with mock.patch.object(qp, "now", return_value=MEASURED), \
             mock.patch.object(qp, "ZoneInfo", return_value=qp.timezone(qp.timedelta(hours=7))):
            qp.read_family("claude")
        with qp.state_folder() as folder:
            cache = qp.read_cache(folder)
            self.assertEqual(set(cache["claude"]), {"default", "personal"})
            self.assertEqual(set(cache["claude"]["default"]), {"measured", "source", "groups"})
            delays = qp.read_json(folder, "backoff.json")
            self.assertEqual(delays["claude"]["default"]["error"], "")
        self.assertEqual(stat.S_IMODE((self.root / "state/quota/quota.json").stat().st_mode), 0o600)
        self.assertNotIn(str(self.home), json.dumps(cache))
        self.assertFalse((self.root / "state/quota/inflight.json").exists())

    def test_failure_backoffs(self):
        entry = self.fake("claude")
        self.configure({"claude": entry})
        self.ready()
        for failure, error, seconds in ((qp.ShapeError(), "shape", 5 * 3600),
                                        (qp.PromptError(), "prompt", 7 * 86400),
                                        (TimeoutError(), "timeout", 1800), (OSError(), "execution", 1800)):
            self.ready()
            with mock.patch.object(qp, "command", side_effect=failure), mock.patch.object(qp, "now", return_value=MEASURED):
                qp.read_family("claude")
            with qp.state_folder() as folder:
                record = qp.read_json(folder, "backoff.json")["claude"]["default"]
            self.assertEqual(record, {"retry_after": qp.stamp(MEASURED + qp.timedelta(seconds=seconds)), "error": error})

    def renewal_program(self, *replies):
        calls = self.base / "calls.jsonl"
        pending = self.base / "usage.json"
        pending.write_text(json.dumps(replies))
        source = f"""import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open({str(calls)!r}, 'a') as stream:
    stream.write(json.dumps([args, sorted(os.environ), os.listdir('.')]) + '\\n')
if '/usage' in args:
    pending = Path({str(pending)!r})
    replies = json.loads(pending.read_text())
    print(replies[0])
    pending.write_text(json.dumps(replies[1:]))
else:
    print('synthetic renewal reply')
"""
        return self.fake("claude", source), calls

    def test_claude_shape_renews_and_reads_again_with_a_persistent_cadence(self):
        usage = (FIXTURES / "claude-usage.json").read_text()
        entry, calls = self.renewal_program("not JSON", usage, "still not JSON", usage)
        self.configure({"claude": entry})
        self.ready()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True), \
                mock.patch.object(qp, "ZoneInfo", return_value=qp.timezone(qp.timedelta(hours=7))):
            with mock.patch.object(qp, "now", return_value=MEASURED):
                self.assertIn(": read;", qp.read_family("claude")[0])
            with qp.state_folder() as folder:
                self.assertEqual(qp.read_json(folder, "backoff.json")["claude"]["default"],
                                 {"error": "", "retry_after": qp.stamp(MEASURED + qp.timedelta(minutes=15)),
                                  "last_renewal": qp.stamp(MEASURED)})
            with mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(minutes=16)):
                reader = multiprocessing.get_context("fork").Process(target=qp.read_family, args=("claude",))
                reader.start()
                try:
                    reader.join(5)
                    self.assertEqual(reader.exitcode, 0)
                finally:
                    if reader.is_alive():
                        reader.kill()
                        reader.join()
                self.assertIn(": backoff;", qp.read_family("claude")[0])
        rows = [json.loads(line) for line in calls.read_text().splitlines()]
        self.assertEqual([row[0][1] for row in rows], ["/usage", "Reply with OK.", "/usage", "/usage"])
        self.assertEqual(rows[1][0], ['-p', 'Reply with OK.', '--model', 'haiku', '--output-format', 'json',
                                      '--max-turns', '1', '--no-session-persistence', '--tools=', '--strict-mcp-config',
                                      '--disable-slash-commands', '--settings',
                                      '{"sandbox":{"enabled":false},"disableAllHooks":true}'])
        self.assertEqual(rows[1][1], rows[0][1])
        self.assertTrue(all(row[2] == [] for row in rows))

    def test_claude_shape_after_renewal_keeps_the_reset_wait(self):
        entry, calls = self.renewal_program("not JSON", "also not JSON")
        self.configure({"claude": entry})
        self.ready()
        reset = MEASURED + qp.timedelta(hours=2)
        with qp.state_folder() as folder:
            qp.write_json(folder, "quota.json", {"claude": {"default": {
                "measured": qp.stamp(MEASURED - qp.timedelta(hours=1)), "source": "claude-usage",
                "groups": [qp.group("session", "5h", .25, qp.stamp(reset))]}}})
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True), \
                mock.patch.object(qp, "now", return_value=MEASURED):
            self.assertTrue(qp.read_family("claude")[0].endswith("; reason parse"))
            self.assertIn(": backoff;", qp.read_family("claude")[0])
        with qp.state_folder() as folder:
            self.assertEqual(qp.read_json(folder, "backoff.json")["claude"]["default"],
                             {"error": "shape", "retry_after": qp.stamp(reset), "last_renewal": qp.stamp(MEASURED)})
        self.assertEqual([json.loads(line)[0][1] for line in calls.read_text().splitlines()],
                         ["/usage", "Reply with OK.", "/usage"])

    def test_no_quota_renewal_when_off_unlimited_or_for_other_families(self):
        self.configure({agent: self.fake(agent) for agent in ("claude", "codex", "agy")})
        self.ready()
        unlimited = dict(type="result", subtype="success", is_error=False, num_turns=0,
                         total_cost_usd=0, result="API billing")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin), "FNL_QUOTA_PROBE": "off"}, clear=True), \
                mock.patch.object(qp, "command") as command:
            self.assertIn(": off;", qp.read_family("claude")[0])
            command.assert_not_called()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True), \
                mock.patch.object(qp, "command", return_value=json.dumps(unlimited)) as command:
            qp.read_family("claude")
            self.assertEqual(command.call_count, 1)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True), \
                mock.patch.object(qp, "command", side_effect=qp.ShapeError("parse")) as command:
            qp.read_family("codex")
            qp.read_family("agy")
            self.assertFalse(any(call.kwargs.get("renew") for call in command.call_args_list))
        with qp.state_folder() as folder:
            delays = qp.read_json(folder, "backoff.json")
        self.assertTrue(all("last_renewal" not in record for family in delays.values() for record in family.values()))

    def test_codex_exit_without_reply_has_execution_backoff(self):
        self.configure({"codex": self.fake("codex", "import sys\nsys.stdin.readline()\n")})
        # The child exits on EOF itself. Isolate classification from platform
        # killpg behavior (covered separately) so cleanup cannot mask the error.
        with mock.patch.object(qp, "now", return_value=MEASURED), mock.patch.object(qp.os, "killpg"):
            qp.read_family("codex")
        with qp.state_folder() as folder:
            self.assertEqual(qp.read_json(folder, "backoff.json")["codex"]["default"],
                             {"retry_after": qp.stamp(MEASURED + qp.timedelta(minutes=30)), "error": "execution"})

    def test_exited_codex_cleanup_preserves_error_and_closes_pipes(self):
        entry = self.fake("codex", "import sys\nsys.stdin.readline()\n")
        processes, popen = [], subprocess.Popen
        def spawn(*args, **kwargs):
            process = popen(*args, **kwargs)
            processes.append(process)
            return process
        def denied_group(*args):
            processes[0].wait(timeout=5)
            raise PermissionError("leader already exited")
        with mock.patch.object(qp.subprocess, "Popen", side_effect=spawn), \
             mock.patch.object(qp.os, "killpg", side_effect=denied_group):
            with self.assertRaisesRegex(OSError, "missing reply"):
                qp.command("codex", entry, "default")
        self.assertEqual(processes[0].returncode, 0)
        self.assertTrue(processes[0].stdin.closed)
        self.assertTrue(processes[0].stdout.closed)

    def test_status_reads_atomic_cache_while_hook_holds_lock(self):
        self.configure({"agy": self.fake("agy")})
        with mock.patch.object(qp, "now", return_value=MEASURED):
            qp.read_family("agy")
            with qp.state_folder() as folder:
                self.assertIn("Quota agy/default: measured", qp.status_lines()[0])

    def test_codex_protocol_ignores_requests_and_kills_group(self):
        reply = (FIXTURES / "codex-rate-limits.json").read_text()
        body = ("import sys,json,time\n"
                "a=json.loads(sys.stdin.readline()); assert a['method']=='initialize'\n"
                "print(json.dumps({'id':99,'method':'execute','params':{}}),flush=True)\n"
                "print(json.dumps({'id':1,'result':{}}),flush=True)\n"
                "assert json.loads(sys.stdin.readline())['method']=='initialized'\n"
                "assert json.loads(sys.stdin.readline())['method']=='account/rateLimits/read'\n"
                "print(" + repr(json.dumps(json.loads(reply))) + ",flush=True)\n"
                "time.sleep(60)\n")
        entry = self.fake("codex", body)
        started = time.monotonic()
        result = qp.command("codex", entry, "default")
        self.assertEqual(len(qp.parse("codex", result)), 1)
        self.assertLess(time.monotonic() - started, 5)

    def test_timeout_and_output_cap(self):
        entry = self.fake("agy", "import time\ntime.sleep(60)\n")
        with mock.patch.object(qp, "TIMEOUT", .1), self.assertRaises(TimeoutError):
            qp.command("agy", entry, "default")
        entry = self.fake("agy", "print('x'*70000)\n")
        with self.assertRaises(OverflowError):
            qp.command("agy", entry, "default")

    def test_unsafe_state_cache_is_never_read(self):
        self.ready()
        cache = self.root / "state/quota/quota.json"
        outside = self.base / "outside"
        outside.write_text('{"not":"trusted"}')
        cache.symlink_to(outside)
        with qp.state_folder() as folder:
            with self.assertRaises((OSError, ValueError)):
                qp.read_cache(folder)
        cache.unlink()
        cache.write_text('{}')
        cache.chmod(0o666)
        with qp.state_folder() as folder:
            with self.assertRaises((OSError, ValueError)):
                qp.read_cache(folder)


    def test_all_manifest_hooks_start_no_process_with_quota_on(self):
        import shlex
        self.configure({"agy": self.fake("agy")})
        self.ready()
        boot = ("import runpy,sys,subprocess,unittest,os; "
                f"sys.path.insert(0,{str(ROOT)!r}); "
                "from tests.data_root_fixture import account; "
                f"account(unittest.TestCase(), {str(self.home)!r}); "
                "subprocess.Popen=lambda *a,**k: print('SPAWN'); "
                "subprocess.run=lambda *a,**k: print('RUN'); "
                "os.system=lambda *a,**k: print('SPAWN'); "
                "os.fork=lambda *a,**k: print('SPAWN'); "
                "os.posix_spawn=lambda *a,**k: print('SPAWN'); "
                "os.posix_spawnp=lambda *a,**k: print('SPAWN'); "
                "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')")
        seen = set()
        # Includes the Antigravity manifest even though it currently has no hooks.
        for manifest in sorted(ROOT.glob(".*-plugin/*.json")):
            hooks = json.loads(manifest.read_text()).get("hooks", {})
            if not isinstance(hooks, dict):
                continue
            for event, entries in hooks.items():
                for entry in entries:
                    for hook in entry["hooks"]:
                        seen.add(target(hook).split("/scripts/")[1].split(".py")[0])
                        python = [sys.executable, "-I", "-c", boot]
                        if "args" in hook:
                            script, *args = hook["args"]
                            command = [*python, script.replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT)), *args]
                        else:
                            command = ["sh", "-c", hook["command"].replace("python3 -I ", shlex.join(python) + " ")]
                        env = {"PATH": os.defpath, "CLAUDE_PLUGIN_ROOT": str(ROOT), "PLUGIN_ROOT": str(ROOT),
                               "FNL_METRICS": "off", "FNL_UPDATE_CHECK": "off"}
                        payload = json.dumps({"hook_event_name": event, "error": "rate_limit", "tool_name": "Write",
                                              "cwd": str(self.base), "session_id": "hook-test",
                                              "prompt_id": "fixture-turn", "prompt": "/delegate fixture task"})
                        with self.subTest(manifest=manifest.name, event=event):
                            result = subprocess.run(command, input=payload, env=env, text=True, capture_output=True, timeout=10)
                            self.assertEqual(result.returncode, 0)
                            self.assertNotIn("SPAWN", result.stdout)
                            self.assertNotIn("RUN", result.stdout)
                            self.assertEqual(result.stderr, "")
        self.assertEqual(seen, {
            "session_start", "metrics_hook", "auto_gate_hook", "away_gate_hook", "update_check", "precompact",
            "quota_limit_hook", "quota_turn_hook", "merge_notice_hook", "open_dispatch_nudge", "output_codex",
            "compact_nudge", "proof_nudge", "afk_stop_hook", "afk_permit_hook", "output_cut_hook", "run_name_gate",
            "session_title_hook",
        })


    def test_metrics_consent_never_starts_a_reading(self):
        module = self.metrics_module()
        self.configure({"agy": self.fake("agy")})
        for metrics in (True, False):
            payload = json.dumps({"hook_event_name": "PostToolUse", "session_id": "test", "cwd": str(self.base)}).encode()
            with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload))), mock.patch.object(qp, "command") as command, \
                 mock.patch.object(module.fm, "enabled", return_value=metrics), mock.patch.object(module.fm, "valid_id", return_value=False):
                module.main()
                command.assert_not_called()


    def metrics_module(self):
        spec = importlib.util.spec_from_file_location("quota_metrics_test", ROOT / "scripts/metrics_hook.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_large_hook_payload_records_without_reading(self):
        module = self.metrics_module()
        module.fm.write_consent(90)
        payload = json.dumps({"hook_event_name": "PostToolUse", "session_id": "large-hook",
                              "cwd": str(self.base), "tool_name": "Skill",
                              "tool_input": {"skill": "setup"}, "tool_response": "x" * 70000}).encode()
        stream = io.BytesIO(payload)
        with mock.patch.object(sys, "stdin", SimpleNamespace(buffer=stream)), \
             mock.patch.object(qp, "command") as command:
            module.main()
        events = [json.loads(line) for path in (self.root / "state").glob("events-*.jsonl")
                  for line in path.read_text().splitlines()]
        self.assertEqual([(e["event"], e["name"]) for e in events], [("skill", "setup")])
        command.assert_not_called()
        self.assertLessEqual(stream.tell(), 65536)

    def test_bounded_payload_copies_only_linear_text(self):
        module = self.metrics_module()
        class CountedText(str):
            copied = 0
            def lstrip(self):
                return self
            def __getitem__(self, key):
                result = super().__getitem__(key)
                if isinstance(key, slice):
                    self.copied += len(result)
                return result
        class Raw(bytes):
            def decode(self, *args):
                return text
        expected = {str(i): i for i in range(500)}
        prefix = json.dumps(expected)[:-1] + ', "tail": "'
        raw = Raw((prefix + 'x' * 65536).encode()[:65536])
        text = CountedText(bytes(raw).decode())
        self.assertEqual(module.bounded_payload(raw), expected)
        self.assertLessEqual(text.copied, 4 * len(raw))

    def test_oversized_tool_input_keeps_edit_metadata(self):
        module = self.metrics_module()
        module.fm.write_consent(90)
        payload = {"hook_event_name": "PostToolUse", "session_id": "large-edit",
                   "cwd": str(self.base), "tool_name": "Write",
                   "tool_input": {"content": "private content " * 7000}}
        raw = json.dumps(payload).encode()[:65536]
        self.assertNotIn("tool_input", module.bounded_payload(raw))
        with mock.patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw))), \
             mock.patch.object(qp, "command"):
            module.main()
        events = [json.loads(line) for path in (self.root / "state").glob("events-*.jsonl")
                  for line in path.read_text().splitlines()]
        self.assertEqual([e["event"] for e in events], ["first_edit"])
        self.assertNotIn("private content", json.dumps(events))

    def test_invalid_cache_content_counts_as_no_reading(self):
        self.ready()
        path = self.root / "state/quota/quota.json"
        path.write_text('{"agy":{"default":{"bad":1}}}')
        path.chmod(0o600)
        with qp.state_folder() as folder:
            self.assertEqual(qp.read_cache(folder), {})

    def test_read_repairs_unsafe_or_corrupt_cache_but_hooks_refuse_it(self):
        self.ready()
        path = self.root / "state/quota/quota.json"
        for content, mode in ((b"{not json", 0o600), (b"{}", 0o666), (b" " * (qp.LIMIT + 1), 0o600)):
            path.write_bytes(content)
            path.chmod(mode)
            with qp.state_folder() as folder:
                with self.assertRaises((OSError, ValueError, OverflowError)):
                    qp.read_cache(folder)
                self.assertEqual(qp.read_cache(folder, repair=True), {})

    def test_capped_cache_is_repaired_once(self):
        self.configure({"agy": self.fake("agy")})
        self.ready()
        path = self.root / "state/quota/quota.json"
        path.write_bytes(b" " * (qp.LIMIT + 1))
        path.chmod(0o600)
        with mock.patch.object(qp, "command", wraps=qp.command) as command, mock.patch.object(qp, "now", return_value=MEASURED):
            self.assertIn(": read;", qp.read_family("agy")[0])
            self.assertIn(": fresh;", qp.read_family("agy")[0])
            self.assertEqual(sum(not call.kwargs.get("models") for call in command.call_args_list), 1)


    def test_corrupt_cache_is_replaced_by_the_next_reading(self):
        entry = self.fake("claude")
        self.configure({"claude": entry})
        self.ready()
        path = self.root / "state/quota/quota.json"
        outside = self.base / "outside-cache"
        outside.write_text("untouched")
        path.symlink_to(outside)
        with mock.patch.object(qp, "now", return_value=MEASURED), \
             mock.patch.object(qp, "ZoneInfo", return_value=qp.timezone(qp.timedelta(hours=7))):
            qp.read_family("claude")
        self.assertFalse(path.is_symlink())
        self.assertEqual(outside.read_text(), "untouched")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        with qp.state_folder() as folder:
            self.assertIn("default", qp.read_cache(folder)["claude"])

    def test_runtime_refuses_downloads_executable(self):
        path = self.home / "Downloads" / "agy"
        path.parent.mkdir()
        path.write_text("synthetic binary")
        path.chmod(0o700)
        with mock.patch.dict(os.environ, {"PATH": str(path.parent)}, clear=True), \
                self.assertRaisesRegex(qp.ProgramRefused, "excluded folder"):
            qp.checked_executable("agy")

    def test_runtime_refuses_excluded_interpreter(self):
        entry = self.fake("agy")
        interpreter = self.home / "Downloads" / Path(self.interpreter).name
        interpreter.parent.mkdir(exist_ok=True)
        interpreter.write_text("synthetic interpreter")
        interpreter.chmod(0o700)
        Path(entry["executable"]).write_text("#!" + str(interpreter) + "\n")
        entry["interpreter"] = str(interpreter)
        with self.assertRaisesRegex(ValueError, "excluded folder"):
            qp.checked_executable("agy")

    def test_config_read_rejects_splitlines_separators_in_folder(self):
        self.configure({"claude": self.fake("claude")})
        host = dr.read_data("host.md").decode()
        for separator in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(separator=repr(separator)):
                dr.write_data("host.md", host.replace(str(self.config_dir), str(self.config_dir) + separator).encode())
                self.assertEqual(qp.config(), {})

    def test_runtime_rejects_line_breaks_in_config_values(self):
        for separator in ("\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            for field in ("label", "path"):
                with self.subTest(separator=repr(separator), field=field):
                    label = "bad" + separator + "label" if field == "label" else "default"
                    path = str(self.config_dir) + separator + "bad" if field == "path" else str(self.config_dir)
                    with mock.patch.object(qp, "checked_path") as check:
                        with self.assertRaises(ValueError):
                            qp.validate_configs({label: path})
                        check.assert_not_called()

    def test_cache_directory_records_execution_retry(self):
        self.configure({"agy": self.fake("agy")})
        self.ready()
        (self.root / "state/quota/quota.json").mkdir()
        with mock.patch.object(qp, "now", return_value=MEASURED), mock.patch.object(
                qp, "command", return_value=(FIXTURES / "agy-usage.json").read_bytes()):
            qp.read_family("agy")
        with qp.state_folder() as folder:
            self.assertEqual(qp.read_json(folder, "backoff.json")["agy"]["default"],
                             {"retry_after": qp.stamp(MEASURED + qp.timedelta(seconds=1800)), "error": "execution"})

    def test_validate_plan_refuses_newlines_in_config_values(self):
        setup = self.setup_module()
        self.fake("claude")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, _ = setup.preview(["claude"])
            for separator in ("\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
                for configs in ({"bad" + separator + "label": str(self.config_dir)},
                                {"default": str(self.config_dir) + separator + "bad"}):
                    plan["configs"] = configs
                    with self.assertRaisesRegex(ValueError, "newline or carriage return"):
                        setup.validate_plan(plan)

    def test_setup_deduplicates_folder_identity_and_refuses_missing(self):
        setup = self.setup_module()
        self.fake("claude")
        alternate = str(self.home / ".CLAUDE")
        real_samefile = os.path.samefile
        def samefile(a, b):
            return real_samefile(str(a).replace(".CLAUDE", ".claude"), str(b).replace(".CLAUDE", ".claude"))
        with mock.patch.object(os.path, "samefile", side_effect=samefile), mock.patch.object(qp, "excluded"), mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            plan, _ = setup.preview(["claude"], {"default": str(self.config_dir), "other": alternate})
            self.assertEqual(len(plan["configs"]), 1)
            with self.assertRaisesRegex(ValueError, "config folder missing"):
                setup.preview(["claude"], {"other": str(self.home / "missing")})

    def versioned(self, agent, recorded, current):
        """A synthetic versioned install: <bin>/<agent> links to versions/<current>; setup confirmed <recorded>."""
        versions = self.bin / "versions"
        versions.mkdir(mode=0o700, exist_ok=True)
        target = versions / current if "/" not in current else Path(current)
        target.write_text("#!" + self.interpreter + "\nprint('unused')\n")
        target.chmod(0o700)
        alias = self.bin / agent
        if alias.is_symlink():
            alias.unlink()
        alias.symlink_to(target)
        return {"executable": str(alias), "resolved": str(versions / recorded), "interpreter": self.interpreter,
                "configs": {"default": str(self.config_dir) if agent == "claude" else None}}

    def test_quota_read_runs_upgraded_program_in_place(self):
        entry = self.versioned("agy", "2.1.318", "2.1.319")
        Path(entry["executable"]).resolve().write_text("#!" + self.interpreter + "\nprint(" +
                                                     repr((FIXTURES / "agy-usage.json").read_text()) + ")\n")
        self.configure({"agy": entry})
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True):
            self.assertIn(": read;", qp.read_family("agy")[0])

    def failed_read(self, **patch):
        self.configure({"claude": self.versioned("claude", "2.1.319", "2.1.319")})
        with mock.patch.object(qp, "command", **patch):
            return qp.read_family("claude")[0]

    def test_failed_read_prints_its_fixed_reason(self):
        bad = json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 0,
                          "total_cost_usd": 0, "result": "Current session: soon"})
        line = self.failed_read(return_value=bad.encode())
        self.assertIn(": unverified; age", line)
        self.assertTrue(line.endswith("; reason line"), line)

    def test_unparsable_reply_reason_is_parse(self):
        self.assertTrue(self.failed_read(return_value=b"not json").endswith("; reason parse"))

    def test_every_fixed_shape_reason_is_printable(self):
        source = Path(qp.__file__).read_text(encoding="utf-8")
        reasons = re.findall(r'ShapeError\("([^"]*)"\)', source)
        self.assertIn("utc required", reasons)
        for reason in reasons:
            self.assertRegex(reason, qp.REASON.pattern + "$")

    def test_execution_reason_carries_no_error_text(self):
        line = self.failed_read(side_effect=OSError("synthetic /private/path"))
        self.assertTrue(line.endswith("; reason execution"), line)
        self.assertNotIn("private", line)

    def test_preview_refuses_line_breaks_in_recorded_values(self):
        setup = self.setup_module()
        for separator in ("\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            for folders in ({"line" + separator + "break": str(self.config_dir)},
                            {"work": str(self.home / ("line" + separator + "break"))}):
                with self.subTest(separator=repr(separator)), \
                        self.assertRaisesRegex(ValueError, "newline or carriage return"):
                    setup.preview(["claude"], folders)

    def test_folder_walk_terminates_and_refuses_writable_ancestor(self):
        parent = self.home / "profiles"
        folder = parent / "work"
        folder.mkdir(parents=True, mode=0o700)
        qp.checked_path(folder, directory=True)
        for mode in (0o770, 0o707):
            parent.chmod(mode)
            with self.assertRaisesRegex(ValueError, "unsafe ancestor"):
                qp.checked_path(folder, directory=True)
        parent.chmod(0o700)
        qp.checked_path(self.bin, directory=True)

    def test_default_install_uses_filesystem_identity(self):
        setup = self.setup_module()
        entry = self.fake("claude", "import os,json\nprint(json.dumps(sorted(os.environ)))\n")
        alternate = str(self.home / ".CLAUDE")
        checked = qp.checked_path
        real_samefile = os.path.samefile
        real_identity = qp.identity
        (self.home / ".claude").mkdir(mode=0o700, exist_ok=True)
        def samefile(a, b):
            return real_samefile(str(a).replace(".CLAUDE", ".claude"),
                                 str(b).replace(".CLAUDE", ".claude"))
        def identity(path):
            return real_identity(str(path).replace(".CLAUDE", ".claude"))
        entry["configs"] = {"personal": alternate}
        # Model case-insensitive lookup on hosts whose temporary volume is case-sensitive.
        with mock.patch.object(os.path, "samefile", side_effect=samefile), \
             mock.patch.object(qp, "identity", side_effect=identity), \
             mock.patch.object(qp, "validate_configs"), mock.patch.object(qp, "excluded"), \
             mock.patch.object(qp, "checked_path", side_effect=lambda value, **kwargs:
                               None if kwargs.get("directory") else checked(value, **kwargs)), \
             mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True):
            plan, _ = setup.preview(["claude"], entry["configs"])
            self.assertEqual(plan["configs"], entry["configs"])
            data = json.loads(qp.command("claude", entry, "personal"))
            self.assertNotIn("CLAUDE_CONFIG_DIR", data)

    def test_route_pick_resumes_after_quota_setup_rebinds_the_captured_install(self):
        from tests.test_route_pick import host, load
        from settings_writer import transact

        setup, picker = self.setup_module(), load()
        old, new = self.home / "old-config", self.home / "new-config"
        for folder in (old, new):
            folder.mkdir(mode=0o700)
        entry = self.fake("claude")
        entry["configs"]["claudealt"] = str(old)
        self.configure({"claude": entry})
        matrix = "## Assignment matrix\n- Consent: yes (2026-11-09)\n- Judge: host\n- claudealt: levels 1-5\n"
        dr.write_data("host.md", host(matrix).encode() + dr.read_data("host.md"))
        transact("convert", token=transact("convert").token)
        current = qp.now()
        cache = {"claude": {"claudealt": {"measured": qp.stamp(current), "source": "claude-usage",
                 "groups": [qp.group("week-all", "weekly", .01, qp.stamp(current + qp.timedelta(days=1)))]}}}
        with qp.state_folder(create=True, writer=True) as state:
            qp.write_json(state, "quota.json", cache)
            qp.write_json(state, "backoff.json", {"claude": {"claudealt": {
                "error": "", "retry_after": qp.stamp(current + qp.timedelta(minutes=30))}}})

        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True), \
                mock.patch.object(qp, "excluded"), mock.patch.object(picker, "repository", return_value=None):
            plan, token = setup.preview(["claude"], {"claudealt": str(new)})
            self.assertIn(("claudealt", "out of quota"), picker.answer(None, 3).drops)
            read = qp.read_cache

            def publish_after_read(*args, **kwargs):
                captured = read(*args, **kwargs)
                setup.apply(plan, token, True)
                return captured

            with mock.patch.object(qp, "read_cache", side_effect=publish_after_read), \
                    mock.patch.object(qp, "read_family") as read_family:
                result = picker.answer(None, 3)
            read_family.assert_called_once_with("claude", 30)
            self.assertIn(("claudealt", "quota unread"), result.drops)
            self.assertEqual(qp.config()["claude"]["configs"]["claudealt"], str(new))
            with qp.state_folder(read_only=True) as state:
                for name in ("quota.json", "backoff.json"):
                    self.assertNotIn("claudealt", qp.read_json(state, name).get("claude", {}))

            def publish_fresh_reading(*_):
                cache["claude"]["claudealt"]["groups"][0]["remaining_fraction"] = .80
                cache["claude"]["claudealt"]["measured"] = qp.stamp(qp.now())
                with qp.state_folder(writer=True) as state:
                    qp.write_json(state, "quota.json", cache)

            with mock.patch.object(qp, "read_family", side_effect=publish_fresh_reading) as read_family:
                result = picker.answer(None, 3)
            read_family.assert_called_once_with("claude", 30)
            self.assertIn("claudealt", [install for install, _ in result.survivors])

    def test_converted_quota_setup_ignores_stale_executable_lines(self):
        from settings_writer import transact

        setup = self.setup_module()
        self.configure({"agy": self.fake("agy")})
        transact("convert", token=transact("convert").token)
        prose = dr.read_data("host.md") + b"\n## Quota probe\n- Executable agy: /synthetic/stale\n"
        dr.write_data("host.md", prose)
        with mock.patch.object(qp, "section", side_effect=AssertionError("parsed stale section")):
            plan, token = setup.preview([], off=True)
            setup.apply(plan, token, True)
        self.assertEqual(qp.config(), {})
        self.assertEqual(dr.read_data("host.md"), prose)

    def test_legacy_record_without_resolved_target_still_reads(self):
        entry = self.fake("agy")
        del entry["resolved"]
        self.configure({"agy": entry})
        self.assertIn(": read;", qp.read_family("agy")[0])

    def test_no_consent_hook_never_reads_stdin_or_writes(self):
        module = self.metrics_module()
        stream = mock.Mock()
        with mock.patch.object(sys, "stdin", stream), mock.patch.object(qp, "command") as command:
            module.main()
        stream.buffer.read.assert_not_called()
        command.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_setup_apply_requires_issued_preview(self):
        setup = self.setup_module()
        entry = self.fake("agy")
        entry.pop("configs")
        plan = {"choice": "on", "date": "2026-11-05", "created": qp.stamp(qp.now()), "root": str(self.root),
                "host_digest": setup.hashlib.sha256(b"").hexdigest(),
                "agents": {"agy": entry}, "configs": {}}
        with mock.patch.object(qp, "excluded"), self.assertRaises((OSError, ValueError)):
            setup.apply(plan, setup.digest(plan), True)
        self.assertFalse(self.root.exists())

    def test_setup_edited_plan_is_not_a_preview(self):
        setup = self.setup_module()
        self.fake("agy")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, value = setup.preview(["agy"])
            plan["date"] = "1999-01-01"
            with self.assertRaises(ValueError):
                setup.apply(plan, setup.digest(plan), True)
        self.assertFalse((self.root / "host.md").exists())

    def setup_module(self):
        spec = importlib.util.spec_from_file_location("quota_setup_test", ROOT / "skills/setup/scripts/quota_setup.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_setup_preview_digest_and_no_second_resolution(self):
        setup = self.setup_module()
        self.fake("agy")
        original = "# Host\n\n## Existing\nkeep these bytes\n"
        dr.write_data("host.md", original.encode())
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, digest = setup.preview(["agy"])
            self.assertEqual(dr.read_data("host.md").decode(), original)
            with self.assertRaises(ValueError):
                setup.apply(plan, digest, False)
            with self.assertRaises(ValueError):
                setup.apply(plan, "0" * 64, True)
            with mock.patch.object(qp.shutil, "which", side_effect=AssertionError("no second resolution")):
                setup.apply(plan, digest, True)
        self.assertTrue(dr.read_data("host.md").decode().startswith(original))
        self.assertEqual(qp.config()["agy"], {"configs": {"default": None}})
        self.assertEqual(stat.S_IMODE((self.root / "host.md").stat().st_mode), 0o600)

    def test_setup_stored_preview_is_private_consumed_and_not_replayable(self):
        setup = self.setup_module()
        self.fake("agy")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, value = setup.preview(["agy"])
            saved = self.root / "state/quota/preview.json"
            self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
            self.assertEqual(json.loads(saved.read_text()), {"plan": plan, "digest": value})
            with self.assertRaises(ValueError):
                setup.apply(None, "0" * 64, True)
            self.assertFalse((self.root / "host.md").exists())
            setup.apply(None, value, True)
            self.assertFalse(saved.exists())
            original = dr.read_data("host.md")
            with self.assertRaises(FileNotFoundError):
                setup.apply(None, value, True)
            self.assertEqual(dr.read_data("host.md"), original)

    def test_setup_refuses_an_edited_plan_and_accepts_a_changed_executable(self):
        setup = self.setup_module()
        self.fake("agy")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, value = setup.preview(["agy"])
            edited = copy.deepcopy(plan)
            edited["date"] = "1999-01-01"
            with qp.state_folder() as folder:
                qp.write_json(folder, "preview.json", {"plan": edited, "digest": value})
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                setup.apply(None, value, True)
            plan, value = setup.preview(["agy"])
            (self.bin / "agy").chmod(0o777)
            setup.apply(None, value, True)
            self.assertIn("- Agents: agy", dr.read_data("host.md").decode())
            self.assertIn("; reason mode", qp.read_family("agy")[0])

    def test_setup_unknown_command_refused_at_apply(self):
        setup = self.setup_module()
        self.fake("agy")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, value = setup.preview(["agy"])
            plan["agents"] = ["other"]
            # Exercise re-validation independently of digest mismatch rejection.
            value = setup.digest(plan)
            with qp.state_folder() as folder:
                qp.write_json(folder, "preview.json", {"plan": plan, "digest": value})
            with self.assertRaisesRegex(ValueError, "agents"):
                setup.apply(None, value, True)
            self.assertFalse((self.root / "host.md").exists())

    def test_runtime_versioned_target_safety_checks(self):
        entry = self.fake("2.1.318", "print('unused')\n")
        target = Path(entry["executable"])
        alias = self.bin / "claude"
        alias.symlink_to(target)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            for unsafe in ("repository", "group-writable", "temporary"):
                with self.subTest(unsafe=unsafe):
                    if unsafe == "repository":
                        (self.bin / ".git").mkdir()
                    elif unsafe == "group-writable":
                        target.chmod(0o720)
                    # The temporary fixture is allowed in general. For the temp
                    # case, apply the production exclusion to its resolved target.
                    def check(path):
                        if unsafe == "temporary" and path == target:
                            self.real_excluded(path)
                    with mock.patch.object(qp, "excluded", side_effect=check), self.assertRaises(ValueError):
                        qp.checked_executable("claude")
                    if unsafe == "repository":
                        (self.bin / ".git").rmdir()
                    target.chmod(0o700)

    def test_runtime_missing_command_is_refused(self):
        entry = self.fake("sh", "print('unused')\n")
        self.configure({"codex": entry})
        with mock.patch.object(qp.subprocess, "Popen", side_effect=AssertionError("must not spawn")) as spawn:
            with self.assertRaisesRegex(ValueError, "command missing"):
                qp.command("codex", qp.config()["codex"], "default")
            spawn.assert_not_called()

    def test_setup_preview_expires_after_sixty_minutes(self):
        setup = self.setup_module()
        for seconds, accepted in ((3600, True), (3601, False)):
            with self.subTest(seconds=seconds):
                with mock.patch.object(qp, "now", return_value=MEASURED):
                    plan, value = setup.preview([], off=True)
                before = setup.read_host()
                with mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(seconds=seconds)):
                    if accepted:
                        setup.apply(None, value, True)
                    else:
                        with self.assertRaisesRegex(ValueError, "expired"):
                            setup.apply(None, value, True)
                        self.assertEqual(setup.read_host(), before)

    def test_setup_unsafe_preview_is_refused(self):
        setup = self.setup_module()
        plan, value = setup.preview([], off=True)
        saved = self.root / "state/quota/preview.json"
        outside = self.base / "outside-preview"
        outside.write_bytes(saved.read_bytes())
        outside.chmod(0o600)
        saved.unlink()
        saved.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            setup.apply(None, value, True)
        saved.unlink()
        saved.write_bytes(outside.read_bytes())
        saved.chmod(0o644)
        with self.assertRaises(ValueError):
            setup.apply(None, value, True)
        self.assertFalse((self.root / "host.md").exists())

    def test_weekly_floor_is_saved_by_setup_and_shown_in_status(self):
        setup = self.setup_module()
        self.fake("agy")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, digest = setup.preview(["agy"], floors={"agy/default": 20})
            setup.apply(plan, digest, True)
        self.assertIn("- Weekly floor: agy/default=20\n", dr.read_data("host.md").decode())
        self.assertIn("agy", qp.config())
        self.assertEqual(qp.weekly_floors(), {"agy/default": 20})
        self.ready()
        with mock.patch.object(qp, "now", return_value=MEASURED):
            qp.read_family("agy")
        with mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(hours=1)):
            line = qp.status_lines()[0]
        self.assertTrue(line.endswith("; weekly floor 20%"), line)
        with mock.patch.dict(os.environ, {"FNL_QUOTA_PROBE": "off"}):
            self.assertEqual(qp.weekly_floors(), {})

    def test_setup_threshold_is_stored_and_used_for_cached_readings(self):
        setup = self.setup_module()
        settings = qp.machine_settings
        self.configure({"agy": self.fake("agy")})
        host = self.root / "host.md"
        stored, text = settings.build_conversion(host.read_bytes(), settings.datetime.date(2026, 12, 8))
        host.write_bytes(text)
        path = self.root / "settings.json"
        path.write_bytes(stored)
        path.chmod(0o600)
        current = qp.now()
        groups = [{"name": "gemini", "window": "5h", "remaining_fraction": .07,
                   "reset_time": qp.stamp(current + qp.timedelta(hours=1))}]
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", {"agy": {"default": {
                "measured": qp.stamp(current), "source": qp.SOURCES["agy"], "groups": groups}}})
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            for value, expected in ((None, "ok"), (10, "out")):
                with self.subTest(threshold=value):
                    setup.apply(*setup.preview(["agy"], threshold=value), True)
                    self.assertEqual(json.loads(path.read_text())["quota_probe"]["reserve"], value or 5)
                    self.assertEqual(qp.quota_state(qp.status_lines(), "antigravity", pool="gemini"), expected)

    def test_settings_state_keeps_the_inventory_executable_and_floor_views(self):
        settings = qp.machine_settings
        self.configure({"agy": self.fake("agy")})
        host = self.root / "host.md"
        host.write_bytes(host.read_bytes().rstrip() + b"\n- Weekly floor: agy/default=20\n")
        legacy = (qp.config(), qp.canonical_config(inventory=True), qp.canonical_config(strict=True),
                  qp.weekly_floors())
        self.assertEqual(legacy[1], {"agy": {"configs": {"default": None}}})
        self.assertEqual(legacy[3], {"agy/default": 20})
        stored, text = settings.build_conversion(host.read_bytes(), settings.datetime.date(2026, 12, 8))
        host.write_bytes(text)
        path = self.root / "settings.json"
        path.write_bytes(stored)
        path.chmod(0o600)
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            self.assertEqual((qp.config(), qp.canonical_config(inventory=True), qp.canonical_config(strict=True),
                              qp.weekly_floors()), legacy)

    def test_weekly_floor_refuses_unknown_installs_and_out_of_range_values(self):
        setup = self.setup_module()
        self.fake("agy")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            for floors in ({"agy/other": 20}, {"agy/default": 4}, {"agy/default": 96}, {"codex/default": 20},
                           {"agy/default": "20"}):
                with self.subTest(floors=floors), self.assertRaises((ValueError, TypeError)):
                    setup.preview(["agy"], floors=floors)
            with self.assertRaises(ValueError):
                setup.preview([], off=True, floors={"agy/default": 20})
        entries = self.configure({"agy": self.fake("agy")})
        self.assertEqual(qp.config(), {name: {"configs": entry["configs"]} for name, entry in entries.items()})
        for value in ("agy/default=4", "agy/default=20, agy/default=30", "agy/x=20", "agy/default=20,codex/default=20"):
            with self.subTest(value=value):
                dr.write_data("host.md", dr.read_data("host.md").replace(b"- Weekly floor", b"- Old floor")
                              .split(b"- Old floor")[0] + f"- Weekly floor: {value}\n".encode())
                self.assertEqual(qp.config(), {})
                self.assertEqual(qp.weekly_floors(), {})

    def test_setup_host_change_and_off(self):
        setup = self.setup_module()
        self.configure({"agy": self.fake("agy")})
        plan, digest = setup.preview([], off=True)
        dr.write_data("host.md", dr.read_data("host.md") + b"\n# changed\n")
        with self.assertRaises(ValueError):
            setup.apply(plan, digest, True)
        plan, digest = setup.preview([], off=True)
        setup.apply(plan, digest, True)
        self.assertEqual(qp.config(), {})
        self.assertIn("- Quota probe: off", dr.read_data("host.md").decode())

    def test_package_opt_still_reports_version_bound_sandbox_tools(self):
        setup = self.setup_module()
        path = self.home / "Cellar/node/1.2.3/bin/node"
        self.assertEqual(setup.package_opt(path), self.home / "opt/node/bin/node")

    def test_setup_default_counts_toward_four(self):
        setup = self.setup_module()
        self.fake("claude")
        folders = {}
        for i in range(4):
            path = self.home / ("install" + str(i))
            path.mkdir(mode=0o700)
            folders["install" + str(i)] = str(path)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            with self.assertRaises(ValueError):
                setup.preview(["claude"], folders)
            folders.pop("install3")
            plan, digest = setup.preview(["claude"], folders)
            self.assertEqual(len(plan["configs"]), 4)
            setup.apply(plan, digest, True)
        self.assertEqual(len(qp.config()["claude"]["configs"]), 4)

    def homes(self, count):
        homes = {}
        for i in range(count):
            path = self.home / ("codexhome" + str(i))
            path.mkdir(mode=0o700)
            homes["alt" + str(i)] = str(path)
        return homes

    def test_setup_codex_homes_count_four_apart_from_claude(self):
        # Owner decision 01/12/2026: at most four Codex installs in all, the default included, apart from Claude's four.
        setup = self.setup_module()
        self.fake("claude")
        self.fake("codex")
        (self.home / ".codex").mkdir(mode=0o700)
        folders = {}
        for i in range(3):
            path = self.home / ("install" + str(i))
            path.mkdir(mode=0o700)
            folders["install" + str(i)] = str(path)
        homes = self.homes(4)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            with self.assertRaisesRegex(ValueError, "more than 4 Codex installs"):
                setup.preview(["claude", "codex"], folders, homes=homes)
            with self.assertRaisesRegex(ValueError, "Codex not selected"):
                setup.preview(["claude"], folders, homes={"alt0": homes["alt0"]})
            homes.pop("alt3")
            plan, digest = setup.preview(["claude", "codex"], folders, homes=homes)
            self.assertEqual((len(plan["configs"]), len(plan["homes"])), (4, 4))
            self.assertEqual(plan["homes"]["default"], str(self.home / ".codex"))
            self.assertIn("- Codex home: alt0: " + homes["alt0"], setup.render(plan))
            setup.apply(plan, digest, True)
        recorded = qp.config()
        self.assertEqual((len(recorded["claude"]["configs"]), len(recorded["codex"]["configs"])), (4, 4))
        self.assertEqual(recorded["codex"]["configs"]["alt1"], homes["alt1"])

    def test_codex_without_homes_keeps_the_default_install(self):
        self.configure({"codex": self.fake("codex")})
        self.assertEqual(qp.config()["codex"]["configs"], {"default": None})

    def test_codex_home_runs_with_codex_home_set_and_default_unset(self):
        entry = self.fake("codex")
        (self.home / ".codex").mkdir(mode=0o700)
        homes = self.homes(1)
        entry["configs"] = {"default": str(self.home / ".codex"), **homes}
        seen = []
        def spawn(argv, **kwargs):
            seen.append((argv[-1], kwargs["env"]))
            raise OSError("stop")
        with mock.patch.object(qp.subprocess, "Popen", side_effect=spawn), \
                mock.patch.dict(os.environ, {"CODEX_HOME": "decoy", "PATH": str(self.bin)}, clear=True):
            for label in ("alt0", "default"):
                with self.assertRaises(OSError):
                    qp.command("codex", entry, label)
            with self.assertRaises(OSError):
                qp.command("codex", dict(entry, configs={"default": None}), "default")
        self.assertEqual([argv for argv, _ in seen], ["app-server"] * 3)
        self.assertEqual(seen[0][1]["CODEX_HOME"], homes["alt0"])
        self.assertNotIn("CODEX_HOME", seen[1][1])
        self.assertNotIn("CODEX_HOME", seen[2][1])
        self.assertNotIn("CLAUDE_CONFIG_DIR", seen[0][1])

    def test_cache_and_floors_accept_codex_labels(self):
        entry = self.fake("codex")
        (self.home / ".codex").mkdir(mode=0o700)
        entry["configs"] = {"default": str(self.home / ".codex"), **self.homes(1)}
        self.configure({"codex": entry})
        body = dr.read_data("host.md").decode()
        dr.write_data("host.md", (body + "- Weekly floor: codex/alt0=20\n").encode())
        self.assertEqual(set(qp.config()["codex"]["configs"]), {"default", "alt0"})
        self.assertEqual(qp.weekly_floors(), {"codex/alt0": 20})
        group = {"name": "codex", "window": "weekly", "remaining_fraction": 0.5, "reset_time": qp.stamp(MEASURED + qp.timedelta(days=1))}
        reading = {"measured": qp.stamp(MEASURED), "source": qp.SOURCES["codex"], "groups": [group]}
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", {"codex": {"default": reading, "alt0": reading}})
            self.assertEqual(set(qp.read_cache(folder)["codex"]), {"default", "alt0"})
            qp.write_json(folder, "quota.json", {"agy": {"other": dict(reading, source=qp.SOURCES["agy"])}})
            self.assertEqual(qp.read_cache(folder), {})

    def codex_server(self):
        """A synthetic `codex app-server` that answers the three fixed messages; it records nothing. Its reply tells
        the homes apart: 90% used under an explicit `CODEX_HOME`, 10% used for the default home (no variable)."""
        body = ("import sys,json,os,time\n"
                "a=json.loads(sys.stdin.readline()); assert a['method']=='initialize'\n"
                "print(json.dumps({'id':1,'result':{}}),flush=True)\n"
                "sys.stdin.readline(); sys.stdin.readline()\n"
                "used=90 if 'CODEX_HOME' in os.environ else 10\n"
                "print(json.dumps({'id':2,'result':{'rateLimits':{'limitId':'codex','primary':{'usedPercent':used,"
                "'windowDurationMins':10080,'resetsAt':int(time.time())+86400},'secondary':None}}}),flush=True)\n")
        entry = self.fake("codex", body)
        (self.home / ".codex").mkdir(mode=0o700, exist_ok=True)
        return entry

    def test_read_family_codex_reads_each_home_under_its_label(self):
        entry = self.codex_server()
        entry["configs"] = {"default": str(self.home / ".codex"), **self.homes(1)}
        self.configure({"codex": entry})
        self.ready()
        lines = qp.read_family("codex")
        self.assertEqual([line.split(":")[0] for line in lines], ["Quota codex/default", "Quota codex/alt0"])
        self.assertTrue(all(": read;" in line for line in lines), lines)
        with qp.state_folder(read_only=True) as folder:
            cache = qp.read_cache(folder)["codex"]
        remaining = {label: round(reading["groups"][0]["remaining_fraction"], 2) for label, reading in cache.items()}
        self.assertEqual(remaining, {"default": 0.9, "alt0": 0.1})

    def test_one_broken_home_does_not_fail_the_others(self):
        entry = self.codex_server()
        homes = self.homes(2)
        Path(homes["alt1"]).chmod(0o777)
        entry["configs"] = {"default": str(self.home / ".codex"), **homes}
        self.configure({"codex": entry})
        self.ready()
        states = {line.split(":")[0]: line.split(": ")[1].split(";")[0] for line in qp.read_family("codex")}
        self.assertEqual(states, {"Quota codex/default": "read", "Quota codex/alt0": "read",
                                  "Quota codex/alt1": "unverified"})
        with qp.state_folder(read_only=True) as folder:
            delays = qp.read_json(folder, "backoff.json")["codex"]
            self.assertEqual(set(qp.read_cache(folder)["codex"]), {"default", "alt0"})
        self.assertEqual({label: value["error"] for label, value in delays.items()},
                         {"default": "", "alt0": "", "alt1": "execution"})
        self.assertGreater(qp.timestamp(delays["alt1"]["retry_after"]), qp.now() + qp.timedelta(minutes=25))

    def test_a_missing_default_home_leaves_the_extras_readable(self):
        entry = self.codex_server()
        homes = self.homes(1)
        entry["configs"] = {"default": str(self.home / ".codex"), **homes}
        self.configure({"codex": entry})
        self.ready()
        (self.home / ".codex").rmdir()
        states = {line.split(":")[0]: line.split(": ")[1].split(";")[0] for line in qp.read_family("codex")}
        self.assertEqual(states, {"Quota codex/default": "unverified", "Quota codex/alt0": "read"})

    def test_a_symlinked_default_or_a_second_spelling_is_refused(self):
        entry = self.codex_server()
        homes = self.homes(1)
        (self.home / ".codex").rmdir()
        (self.home / ".codex").symlink_to(homes["alt0"])
        entry["configs"] = {"default": str(self.home / ".codex"), **homes}
        with self.assertRaises((OSError, ValueError)):
            qp.command("codex", entry, "default")  # the no-follow walk refuses the symlink itself
        with self.assertRaises(ValueError):
            qp.command("codex", entry, "alt0")  # the same folder as the default home, under another label
        (self.home / ".codex").unlink()
        (self.home / ".codex").mkdir(mode=0o700)
        twice = dict(entry, configs={"default": str(self.home / ".codex"), **homes,
                                     "again": homes["alt0"] + "/."})
        with self.assertRaisesRegex(ValueError, "listed twice"):
            qp.command("codex", twice, "again")

    def test_setup_apply_during_a_reading_keeps_the_reservation_and_drops_the_result(self):
        setup = self.setup_module()
        entry = self.codex_server()
        homes = self.homes(1)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            setup.apply(*setup.preview(["codex"], homes=homes), True)
        self.ready()
        moved = self.home / "codexmoved"
        moved.mkdir(mode=0o700)
        original = qp.command
        seen = []
        def command(agent, entry, label, admit=None):
            if not seen:
                # A concurrent setup rebinds alt0 while the first child runs.
                with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
                    setup.apply(*setup.preview(["codex"], homes={"alt0": str(moved)}), True)
                with qp.state_folder(read_only=True) as folder:
                    seen.append(qp.read_json(folder, "inflight.json"))
            return original(agent, entry, label, admit)
        with mock.patch.object(qp, "command", side_effect=command):
            lines = qp.read_family("codex")
        self.assertEqual(set(seen[0]), {"token", "started"})  # the reservation outlived the apply
        self.assertTrue(all(": off;" in line for line in lines), lines)
        with qp.state_folder(read_only=True) as folder:
            self.assertEqual(qp.read_cache(folder), {})
        self.assertFalse(any(line.startswith("Quota codex/") for line in qp.status_lines()))

    def test_a_failed_invalidation_leaves_the_section_unchanged(self):
        setup = self.setup_module()
        self.codex_server()
        homes = self.homes(1)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            setup.apply(*setup.preview(["codex"], homes=homes), True)
            before = dr.read_data("host.md")
            moved = self.home / "codexmoved"
            moved.mkdir(mode=0o700)
            plan = setup.preview(["codex"], homes={"alt0": str(moved)})
            with mock.patch.object(setup, "invalidate", side_effect=OSError("disk")), self.assertRaises(OSError):
                setup.apply(*plan, True)
        self.assertEqual(dr.read_data("host.md"), before)

    def test_a_shared_reader_waits_out_no_writer(self):
        self.ready()
        with qp.state_folder(writer=True):
            with self.assertRaises(BlockingIOError):
                with qp.state_folder(shared=True):
                    pass
        with qp.state_folder(shared=True), qp.state_folder(shared=True):
            pass  # readers share

    def setup_codex(self, homes):
        setup = self.setup_module()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            setup.apply(*setup.preview(["codex"], homes=homes), True)
        return setup

    def apply_during_launch(self, setup, changes):
        """Run read_family("codex") and apply each `changes` homes map from inside the first launch's command call,
        before the launch is admitted. Returns (status lines, number of processes started)."""
        started, original, done = [], qp.command, []
        popen = qp.subprocess.Popen
        def spawn(*args, **kwargs):
            started.append(1)
            return popen(*args, **kwargs)
        def command(agent, entry, label, admit=None):
            if not done:
                done.append(1)
                with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
                    for homes in changes:
                        setup.apply(*setup.preview(["codex"], homes=homes), True)
            return original(agent, entry, label, admit)
        with mock.patch.object(qp, "command", side_effect=command), \
                mock.patch.object(qp.subprocess, "Popen", side_effect=spawn):
            lines = qp.read_family("codex")
        return lines, len(started)

    def test_a_home_withdrawn_before_launch_starts_no_process(self):
        self.codex_server()
        homes = self.homes(1)
        setup = self.setup_codex(homes)
        self.ready()
        lines, started = self.apply_during_launch(setup, [{}])  # alt0 removed: the default home alone
        self.assertEqual(started, 0)
        self.assertTrue(all(": off;" in line for line in lines), lines)
        with qp.state_folder(read_only=True) as folder:
            self.assertNotIn("codex", qp.read_cache(folder))
            self.assertNotIn("alt0", qp.read_json(folder, "backoff.json").get("codex", {}))

    def test_a_change_then_restore_reads_the_restored_home(self):
        self.codex_server()
        homes = self.homes(1)
        setup = self.setup_codex(homes)
        self.ready()
        moved = self.home / "codexmoved"
        moved.mkdir(mode=0o700)
        lines, started = self.apply_during_launch(setup, [{"alt0": str(moved)}, homes])
        self.assertEqual(started, 2)  # the recorded installs equal the reading's again: both homes are read
        with qp.state_folder(read_only=True) as folder:
            self.assertEqual(set(qp.read_cache(folder)["codex"]), {"default", "alt0"})

    def test_a_renamed_home_at_the_cap_keeps_the_other_families(self):
        entry = self.codex_server()
        entry["configs"] = {"default": str(self.home / ".codex"), **self.homes(3)}
        self.configure({"codex": entry, "claude": self.fake("claude")})
        group = {"name": "codex", "window": "weekly", "remaining_fraction": 0.5,
                 "reset_time": qp.stamp(qp.now() + qp.timedelta(days=1))}
        old = {"measured": qp.stamp(qp.now() - qp.timedelta(hours=1)), "source": qp.SOURCES["codex"], "groups": [group]}
        claude = {"measured": qp.stamp(qp.now()), "source": qp.SOURCES["claude"],
                  "groups": [dict(group, name="week-all")]}
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", {"codex": {label: old for label in entry["configs"]},
                                                 "claude": {"default": claude}})
            qp.write_json(folder, "backoff.json", {})
        renamed = dict(entry["configs"])
        renamed["alt9"] = renamed.pop("alt2")
        self.configure({"codex": dict(entry, configs=renamed), "claude": self.fake("claude")})
        qp.read_family("codex")
        with qp.state_folder(read_only=True) as folder:
            cache = qp.read_cache(folder)
            delays = qp.read_json(folder, "backoff.json")
        self.assertEqual(set(cache["codex"]), set(renamed))
        self.assertIn("claude", cache)
        self.assertNotIn("alt2", delays.get("codex", {}))

    def test_status_speaks_only_for_recorded_installs(self):
        entry = self.codex_server()
        entry["configs"] = {"default": str(self.home / ".codex"), **self.homes(1)}
        self.configure({"codex": entry})
        group = {"name": "codex", "window": "weekly", "remaining_fraction": 0.01,
                 "reset_time": qp.stamp(qp.now() + qp.timedelta(days=1))}
        reading = {"measured": qp.stamp(qp.now()), "source": qp.SOURCES["codex"], "groups": [group]}
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", {"codex": {"default": reading, "gone": reading}})
        lines = qp.status_lines()
        configured = qp.configured_labels()
        self.assertEqual(configured["codex"], {"default", "alt0"})
        # The resolver counts only recorded installs: the depleted `gone` reading never decides the family, and the
        # recorded `alt0` with no reading keeps Codex from reading as out.
        self.assertEqual(qp.quota_state(lines, "codex", configured=configured["codex"]), "unknown")
        self.assertEqual(qp.quota_state(lines, "codex", labels=("alt0",), configured=configured["codex"]),
                         "unknown")
        self.assertTrue(any(line.startswith("Quota codex/default: measured") for line in lines), lines)

    def test_codex_default_label_names_exactly_the_default_home(self):
        setup = self.setup_module()
        self.fake("codex")
        (self.home / ".codex").mkdir(mode=0o700)
        other = self.homes(1)["alt0"]
        link = self.home / "codexlink"
        link.symlink_to(self.home / ".codex")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            for homes in ({"default": other}, {"work": str(self.home / ".codex")}, {"work": str(link)}):
                with self.subTest(homes=homes), self.assertRaises(ValueError):
                    setup.preview(["codex"], homes=homes)
        entry = self.fake("codex")
        entry["configs"] = {"default": other, "alt0": str(self.home / ".codex")}
        self.configure({"codex": entry})
        self.assertEqual(qp.config(), {})

    def test_setup_records_an_extra_home_while_the_default_does_not_exist(self):
        setup = self.setup_module()
        self.fake("codex")
        homes = self.homes(1)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            plan, digest = setup.preview(["codex"], homes=homes)
            self.assertEqual(plan["homes"], {"default": str(self.home / ".codex"), **homes})
            setup.apply(plan, digest, True)
        self.assertEqual(qp.config()["codex"]["configs"], {"default": str(self.home / ".codex"), **homes})

    def test_apply_drops_readings_of_removed_or_rebound_labels(self):
        setup = self.setup_module()
        entry = self.fake("codex")
        (self.home / ".codex").mkdir(mode=0o700)
        homes = self.homes(2)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), mock.patch.object(qp, "excluded"):
            setup.apply(*setup.preview(["codex"], homes=homes), True)
            group = {"name": "codex", "window": "weekly", "remaining_fraction": 0.01,
                     "reset_time": qp.stamp(qp.now() + qp.timedelta(days=1))}
            reading = {"measured": qp.stamp(qp.now()), "source": qp.SOURCES["codex"], "groups": [group]}
            retry = {"retry_after": qp.stamp(qp.now()), "error": ""}
            with qp.state_folder(create=True) as folder:
                qp.write_json(folder, "quota.json", {"codex": {label: reading for label in ("default", "alt0", "alt1")}})
                qp.write_json(folder, "backoff.json", {"codex": {label: retry for label in ("default", "alt0", "alt1")}})
                qp.write_json(folder, "inflight.json", {"token": "0" * 48, "started": qp.stamp(qp.now())})
            moved = self.home / "codexmoved"
            moved.mkdir(mode=0o700)
            setup.apply(*setup.preview(["codex"], homes={"alt0": str(moved)}), True)
        with qp.state_folder(read_only=True) as folder:
            self.assertEqual(set(qp.read_cache(folder)["codex"]), {"default"})
            self.assertEqual(set(qp.read_json(folder, "backoff.json")["codex"]), {"default"})
            # A reading in flight keeps its reservation until its child exits; it publishes nothing for alt0.
            self.assertEqual(set(qp.read_json(folder, "inflight.json")), {"token", "started"})
        self.assertIsNotNone(entry)

    def test_setup_fenced_example_is_preserved(self):
        setup = self.setup_module()
        original = "# Host\n\n```markdown\n## Quota probe\nexample\n```\n\n## Other\nkeep\n"
        result = setup.replace_section(original, "## Quota probe\n\n- Quota probe: off\n\n")
        self.assertTrue(result.startswith(original))
        self.assertEqual(qp.section(result).strip(), "- Quota probe: off")


    def test_account_fixture_blocks_real_quota_anchor(self):
        from tests.data_root_fixture import REAL_HOME
        # The assertion must fire before the OS is asked to open either path.
        for path in (REAL_HOME, REAL_HOME / ".finolabs/vibecode/state/quota"):
            with self.subTest(path_kind=path.name), self.assertRaisesRegex(AssertionError, "real account state"):
                os.open(path, os.O_RDONLY)
        self.assertEqual(dr.account_home(), self.home)
        self.ready()
        self.assertEqual(qp.status_lines(), ["Quota: unverified (no reading)."])

    def test_account_fixture_reaches_dashboard_and_nested_subprocess(self):
        import shlex
        from tests.data_root_fixture import REAL_HOME
        leaf = self.base / "dashboard.py"
        leaf.write_text(
            "import os,pwd\n"
            f"assert pwd.getpwuid(os.getuid()).pw_dir == {str(self.home)!r}\n"
            "print('synthetic-home')\n"
            "try:\n"
            f" os.open({str(REAL_HOME / '.finolabs/vibecode/state/quota')!r}, os.O_RDONLY)\n"
            "except AssertionError:\n print('guarded')\n"
            "else:\n raise AssertionError('guard missing')\n")
        parent = self.base / "refresh.py"
        parent.write_text(
            "import subprocess,sys\n"
            f"subprocess.run([sys.executable, '-I', {str(leaf)!r}], check=True)\n")
        commands = ([sys.executable, "-I", str(parent)],
                    ["sh", "-c", "python3 -I " + shlex.quote(str(parent))])
        for command in commands:
            with self.subTest(command=command[0]):
                result = subprocess.run(command, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "synthetic-home\nguarded\n")

    def test_env_shebang_resolves_interpreter_on_path(self):
        entry = self.fake("agy", "print('ok')\n")
        Path(entry["executable"]).write_text("#!/usr/bin/env " + Path(self.interpreter).name + "\nprint('ok')\n")
        (self.bin / Path(self.interpreter).name).symlink_to(self.interpreter)
        self.assertEqual(qp.checked_executable("agy"), [entry["interpreter"], entry["executable"]])
        self.assertEqual(qp.command("agy", entry, "default").strip(), b"ok")
        Path(entry["executable"]).write_text("#!/usr/bin/env -S python3\n")
        with self.assertRaises(ValueError):
            qp.checked_executable("agy")

    def test_timeout_kills_descendants(self):
        sentinel = self.base / "descendant-survived"
        body = ("import os,time\n"
                "if os.fork() == 0:\n"
                " time.sleep(.6)\n"
                f" open({str(sentinel)!r},'w').write('survived')\n"
                " os._exit(0)\n"
                "time.sleep(60)\n")
        entry = self.fake("agy", body)
        with mock.patch.object(qp, "TIMEOUT", .2), self.assertRaises(TimeoutError):
            qp.command("agy", entry, "default")
        time.sleep(.7)
        self.assertFalse(sentinel.exists())

    def test_reset_freshness_and_passed_pool_display(self):
        self.configure({"agy": self.fake("agy")})  # status speaks only for recorded installs
        self.ready()
        for hours, reset_hours, fresh in ((2, -1, False), (2, 0, False), (3, 1, True), (4, 1, True), (-1, 1, False)):
            entry = dict(measured=qp.stamp(MEASURED - qp.timedelta(hours=hours)), source="agy-usage",
                         groups=[qp.group("gemini", "5h", .02, qp.stamp(MEASURED + qp.timedelta(hours=reset_hours))),
                                 qp.group("gemini", "weekly", .02, qp.stamp(MEASURED + qp.timedelta(days=1)))])
            with qp.state_folder() as folder:
                qp.write_json(folder, "quota.json", {"agy": {"default": entry}})
            with mock.patch.object(qp, "now", return_value=MEASURED):
                line = qp.status_lines()[0]
            self.assertEqual("unverified" not in line, fresh)
            if reset_hours <= 0:
                self.assertIn("gemini 5h: reset passed at ", line)
                self.assertNotIn("gemini 5h: 2%", line)

    def test_shape_retry_uses_earliest_future_reset_with_bounds(self):
        self.configure({"agy": self.fake("agy")})
        for resets, minutes in (([-1, 90, 120], 90), ([5, 120], 30), ([0, 90], 90), ([400], 300), ([-1], 300), ([], 300)):
            self.ready()
            if resets:
                with qp.state_folder() as folder:
                    qp.write_json(folder, "quota.json", {"agy": {"default": dict(
                        measured=qp.stamp(MEASURED - qp.timedelta(hours=2)), source="agy-usage",
                        groups=[qp.group("gemini", "5h", .02, qp.stamp(MEASURED + qp.timedelta(minutes=n))) for n in resets])}})
            with mock.patch.object(qp, "now", return_value=MEASURED), mock.patch.object(qp, "command", side_effect=qp.ShapeError()):
                qp.read_family("agy")
            with qp.state_folder() as folder:
                record = qp.read_json(folder, "backoff.json")["agy"]["default"]
            self.assertEqual(record, dict(error="unverified", retry_after=qp.stamp(MEASURED + qp.timedelta(minutes=minutes))))

    def test_no_limits_requires_a_configured_label_and_outlasts_its_deadline(self):
        import review_route
        self.configure({"claude": self.fake("claude")})
        self.ready()
        current = MEASURED
        # A record stays the known state until a reply says otherwise, also past its stored deadline.
        for label, minutes, expected in (("removed", 60, False), ("default", -1, True), ("default", 60, True)):
            with self.subTest(label=label, minutes=minutes):
                with qp.state_folder() as folder:
                    qp.write_json(folder, "backoff.json", {"claude": {label: {
                        "error": "no-limits", "retry_after": qp.stamp(current + qp.timedelta(minutes=minutes))}}})
                    qp.write_json(folder, "quota.json", {"claude": {"default": {
                        "measured": qp.stamp(current), "source": "claude-usage", "groups": [
                            qp.group("week-all", "weekly", .02, qp.stamp(current + qp.timedelta(days=1)))]}}})
                with mock.patch.object(qp, "now", return_value=current):
                    lines = qp.status_lines()
                    self.assertEqual(any("no plan limits" in line for line in lines), expected)
                    self.assertEqual("claude" in review_route.blocked_families(lines, current), not expected)

    def test_valid_claude_without_current_lines_records_no_limits(self):
        self.configure({"claude": self.fake("claude")})
        self.ready()
        with qp.state_folder() as folder:
            qp.write_json(folder, "quota.json", {"claude": {"default": {
                "measured": qp.stamp(MEASURED - qp.timedelta(hours=2)), "source": "claude-usage",
                "groups": [qp.group("week-all", "weekly", .02, qp.stamp(MEASURED - qp.timedelta(minutes=1)))]}}})
        reply = dict(type="result", subtype="success", is_error=False, num_turns=0, total_cost_usd=0, result="API billing")
        with mock.patch.object(qp, "now", return_value=MEASURED), mock.patch.object(qp, "command", return_value=json.dumps(reply)):
            qp.read_family("claude")
            self.assertEqual(qp.status_lines(), ["Quota claude/default: no plan limits (no reading)"])
        with qp.state_folder() as folder:
            self.assertEqual(qp.read_json(folder, "backoff.json")["claude"]["default"],
                             dict(error="no-limits", retry_after=qp.stamp(MEASURED + qp.timedelta(days=7))))
            self.assertEqual(qp.read_cache(folder), {})

    SUBSCRIBED = "You are currently using your subscription to power your Claude Code usage"
    API_BILLED = "/usage is only available for subscription plans."

    def reply_at(self, current, text=None, **options):
        """One on-demand reading at `current`: a valid reply with this text, or the given `command` mock."""
        reply = dict(type="result", subtype="success", is_error=False, num_turns=0, total_cost_usd=0, result=text)
        options = options or {"return_value": json.dumps(reply)}
        with mock.patch.object(qp, "now", return_value=current), mock.patch.object(qp, "command", **options) as command:
            lines = qp.read_family("claude")
            status = qp.status_lines()
        with qp.state_folder() as folder:
            record = qp.read_json(folder, "backoff.json")["claude"]["default"]
            return lines, status, record, qp.read_cache(folder), command.call_count

    def weekly_reading(self, current, reset):
        return {"claude": {"default": {"measured": qp.stamp(current - qp.timedelta(hours=2)), "source": "claude-usage",
                                       "groups": [qp.group("week-all", "weekly", .83, qp.stamp(reset))]}}}

    def test_a_reply_without_usage_lines_is_a_failed_reading_when_plan_limits_are_known(self):
        self.configure({"claude": self.fake("claude")})
        opened = self.weekly_reading(MEASURED, MEASURED + qp.timedelta(days=1))
        for text, cache in ((self.SUBSCRIBED, {}), (self.SUBSCRIBED, opened), ("API billing", opened)):
            with self.subTest(text=text, cached=bool(cache)):
                self.ready()
                with qp.state_folder() as folder:
                    qp.write_json(folder, "quota.json", cache)
                _, status, record, kept, calls = self.reply_at(MEASURED, text)
                self.assertEqual(calls, 1)  # no login renewal, so no model call
                self.assertEqual(record, dict(error="execution",
                                              retry_after=qp.stamp(MEASURED + qp.timedelta(minutes=30))))
                self.assertEqual(kept, cache)
                self.assertFalse(any("no plan limits" in line for line in status), status)
                self.assertEqual(self.reply_at(MEASURED + qp.timedelta(minutes=29), text)[-1], 0)
                self.assertEqual(self.reply_at(MEASURED + qp.timedelta(minutes=30), text)[-1], 1)

    def test_a_reply_without_usage_lines_after_a_renewal_leaves_the_shape_wait(self):
        self.configure({"claude": self.fake("claude")})
        reply = dict(type="result", subtype="success", is_error=False, num_turns=0, total_cost_usd=0)
        for text, cache in ((self.SUBSCRIBED, {}),
                            ("API billing", self.weekly_reading(MEASURED, MEASURED + qp.timedelta(hours=9)))):
            with self.subTest(text=text):
                self.ready()
                with qp.state_folder() as folder:
                    qp.write_json(folder, "quota.json", cache)
                record, kept = self.reply_at(MEASURED, side_effect=[
                    "{}", b"", json.dumps({**reply, "result": text})])[2:4]
                self.assertEqual((record["error"], record["retry_after"]),
                                 ("shape", qp.stamp(MEASURED + qp.timedelta(hours=5))))
                self.assertEqual(kept, cache)

    def test_a_no_limits_record_is_read_again_after_a_day_and_heals(self):
        self.configure({"claude": self.fake("claude")})
        self.ready()
        week, day = qp.timedelta(days=7), qp.timedelta(hours=24)
        start = MEASURED - 2 * day
        record = self.reply_at(start, self.API_BILLED)[2]
        self.assertEqual(record, dict(error="no-limits", retry_after=qp.stamp(start + week)))
        self.assertEqual(self.reply_at(start + day - qp.timedelta(seconds=1), self.API_BILLED)[-1], 0)
        _, status, record, _, calls = self.reply_at(start + day, self.API_BILLED)
        self.assertEqual((calls, record["retry_after"]), (1, qp.stamp(start + day + week)))
        self.assertTrue(any("no plan limits" in line for line in status), status)
        # The next daily reading shows plan limits: the wrong record is gone and the reading counts.
        usage = (FIXTURES / "claude-usage.json").read_text()
        # Some Linux systems have no `Asia/Saigon`, an old name that their time zone package leaves out.
        with mock.patch.object(qp, "ZoneInfo", return_value=qp.timezone(qp.timedelta(hours=7))):
            _, status, record, cache, _ = self.reply_at(MEASURED, return_value=usage)
        self.assertEqual(record["error"], "")
        self.assertIn("default", cache["claude"])
        self.assertFalse(any("no plan limits" in line for line in status), status)

    def test_a_busy_or_failed_daily_reading_keeps_an_api_billed_install_routable(self):
        self.configure({"claude": self.fake("claude")})
        seen = []

        def failing(error):
            def run(*args, **kwargs):
                seen.append(qp.status_lines())  # what another process routes on during the reading
                raise error
            return run

        for error, minutes, days in ((OSError("x"), 30, 1), (TimeoutError(), 30, 1), (qp.ShapeError("result"), 300, 1),
                                     (qp.PromptError("prompt"), 300, 1), (qp.Refused("busy"), 30, 1),
                                     (OSError("x"), 30, 9), (qp.Refused("busy"), 30, 9)):
            due = MEASURED + qp.timedelta(days=days)
            with self.subTest(error=repr(error), days=days):
                self.ready()
                self.reply_at(MEASURED, self.API_BILLED)
                _, status, _, _, calls = self.reply_at(due, side_effect=failing(error))
                self.assertEqual(calls, 1)
                for lines in (seen[-1], status):
                    self.assertIn("Quota claude/default: no plan limits (no reading)", lines)
                before = due + qp.timedelta(minutes=minutes, seconds=-1)
                _, status, _, _, calls = self.reply_at(before, self.API_BILLED)
                self.assertEqual(calls, 0)
                self.assertIn("Quota claude/default: no plan limits (no reading)", status)
                self.assertEqual(self.reply_at(due + qp.timedelta(minutes=minutes), self.API_BILLED)[-1], 1)

    def test_only_a_claude_install_keeps_a_no_limits_record_through_a_failed_reading(self):
        self.configure({"codex": self.fake("codex")})
        self.ready()
        record = {"default": {"error": "no-limits", "retry_after": qp.stamp(MEASURED)}}
        with qp.state_folder() as folder:
            qp.write_json(folder, "backoff.json", {"claude": record, "codex": record})
        with mock.patch.object(qp, "now", return_value=MEASURED), \
                mock.patch.object(qp, "command", side_effect=qp.Refused("busy")):
            qp.read_family("codex")
        with qp.state_folder() as folder:
            saved = qp.read_json(folder, "backoff.json")
        self.assertEqual(saved["codex"]["default"]["error"], "unfinished")
        self.assertEqual(saved["claude"], record)

    def test_a_failed_daily_reading_never_overrides_a_live_rate_limit_marker(self):
        self.configure({"claude": self.fake("claude")})
        due = MEASURED + qp.timedelta(hours=24)
        marked = due - qp.timedelta(seconds=1)
        for error in (OSError("x"), TimeoutError(), OverflowError(), qp.ShapeError("result"), qp.PromptError("prompt"),
                      qp.ProgramRefused("owner"), qp.Refused("busy")):
            with self.subTest(error=repr(error)):
                self.ready()
                self.reply_at(MEASURED, self.API_BILLED)
                record = self.reply_at(due, side_effect=error)[2]
                self.assertEqual(record["error"], "no-limits")
                # The marker lives at most 5 hours; the derived reply time stays before it for good.
                self.assertLess(qp.replied_at(record), due - qp.timedelta(hours=5))
                for minutes in (0, 59):
                    current = due + qp.timedelta(minutes=minutes)
                    self.assertIsNotNone(qp.limited_until("claude", qp.stamp(marked), {}, current,
                                                          {"claude": {"default": record}}))

    def test_a_daily_reading_that_shows_plan_limits_ends_the_no_limits_record(self):
        self.configure({"claude": self.fake("claude")})
        due = MEASURED + qp.timedelta(hours=24)
        unreadable = "Current session: many% used"
        beyond = "Current session: 101% used · resets Jan 1 at 1pm (UTC)"
        for text, error in ((self.SUBSCRIBED, "execution"), (unreadable, "shape"), (beyond, "shape")):
            with self.subTest(text=text):
                self.ready()
                self.reply_at(MEASURED, self.API_BILLED)
                _, status, record, _, calls = self.reply_at(due, text)
                self.assertEqual((calls, record["error"]), (1, error))
                self.assertFalse(any("no plan limits" in line for line in status), status)

    def test_cache_display_safe_and_age(self):
        self.configure({"agy": self.fake("agy")})
        self.ready()
        with mock.patch.object(qp, "now", return_value=MEASURED):
            qp.read_family("agy")
        with mock.patch.object(qp, "now", return_value=MEASURED + qp.timedelta(hours=9)):
            lines = qp.status_lines()
        self.assertIn("measured 2026-11-05T09:00:00Z", lines[0])
        self.assertIn("gemini weekly", lines[0])
        self.assertIn("unverified: reset passed or future measurement", lines[0])
        self.assertNotIn(str(self.home), lines[0])

    def test_scan_and_check_print_cached_measurement_without_probing(self):
        self.configure({"agy": self.fake("agy")})
        self.ready()
        with mock.patch.object(qp, "now", return_value=MEASURED):
            qp.read_family("agy")
        # Empty PATH ensures the scan can never find a real agent executable.
        env = {"HOME": str(self.home), "PATH": ""}
        for script, args in (("setup/scripts/agent_scan.py", ["--host", "codex"]),
                             ("setup/scripts/checkup.py", ["--json"])):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, "-I", str(ROOT / "skills" / script), *args],
                                        cwd=self.base, env=env, text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("measured 2026-11-05T09:00:00Z", result.stdout)
                self.assertIn("gemini weekly", result.stdout)
        self.assertFalse((self.root / "state/quota/inflight.json").exists())

    def test_foreign_config_folder_refused(self):
        original = os.fstat
        inode = self.config_dir.stat().st_ino
        def foreign(fd):
            info = original(fd)
            if info.st_ino == inode:
                fields = list(info)
                fields[4] = os.getuid() + 123
                return os.stat_result(fields)
            return info
        with mock.patch.object(os, "fstat", side_effect=foreign), self.assertRaises(ValueError):
            qp.validate_configs({"default": str(self.config_dir)})

    def test_bad_pointer_and_decoy_cache_never_display(self):
        decoy = self.base / "decoy"
        decoy.mkdir()
        (decoy / "quota.json").write_text('{"identity":"forged"}')
        with mock.patch.dict(os.environ, {"HOME": str(decoy), "FNL_STATE_DIR": str(decoy), "XDG_STATE_HOME": str(decoy)}):
            self.assertEqual(qp.status_lines(), ["Quota: unverified (no reading)."])
        dr.write_data("root.json", b"truncated")
        self.assertEqual(qp.status_lines(), ["Quota: unverified (no reading)."])


    def test_read_lock_contention_is_bounded_but_hook_never_waits(self):
        self.ready()
        with mock.patch.object(qp.fcntl, "flock", side_effect=[BlockingIOError(), None]), mock.patch.object(qp.time, "sleep") as sleep:
            with qp.state_folder(writer=True):
                pass
            sleep.assert_called_once_with(.05)
        with mock.patch.object(qp.fcntl, "flock", side_effect=BlockingIOError()), mock.patch.object(qp.time, "sleep") as sleep:
            with self.assertRaises(BlockingIOError):
                with qp.state_folder():
                    pass
            sleep.assert_not_called()
        with mock.patch.object(qp.fcntl, "flock", side_effect=BlockingIOError()) as flock, mock.patch.object(qp.time, "sleep") as sleep:
            with self.assertRaises(BlockingIOError):
                with qp.state_folder(writer=True):
                    pass
            self.assertEqual(flock.call_count, 3)
            self.assertEqual(sleep.call_args_list, [mock.call(.05), mock.call(.05)])

    def test_codex_malformed_reply_is_shape_error(self):
        entry = self.fake("codex", "import sys,time\nsys.stdin.readline()\nprint('not-json',flush=True)\ntime.sleep(60)\n")
        with self.assertRaises(qp.ShapeError):
            qp.command("codex", entry, "default")

    def test_direct_shebang_resolves_interpreter_symlink(self):
        entry = self.fake("agy")
        alias = self.bin / "python-alias"
        alias.symlink_to(entry["interpreter"])
        Path(entry["executable"]).write_text("#!" + str(alias) + "\nprint('ok')\n")
        self.assertEqual(qp.checked_executable("agy"), [entry["interpreter"], entry["executable"]])


    def test_claude_session_and_weekly_quota_states(self):
        current = MEASURED
        for name, measured_minutes, reset_minutes, session, weekly, floor, expected in (
            ("session depleted", -5, 60, 0, 80, "", "out"),
            ("session reset passed", -120, -1, 0, 80, "", "unknown"),
            ("stale measurement", -315, 1, 0, 80, "", "unknown"),
            ("all-model week depleted", -5, 60, 50, 4, "", "out"),
            ("weekly below floor", -5, 60, 50, 30, "; weekly floor 40%", "out"),
            ("floor does not apply to session", -5, 60, 30, 80, "; weekly floor 40%", "ok"),
        ):
            with self.subTest(name=name):
                measured = qp.stamp(current + qp.timedelta(minutes=measured_minutes))
                session_reset = qp.stamp(current + qp.timedelta(minutes=reset_minutes))
                week_reset = qp.stamp(current + qp.timedelta(days=1))
                line = (f"Quota claude/default: measured {measured}; session 5h: {session}% remaining, "
                        f"resets {session_reset}; week-all weekly: {weekly}% remaining, resets {week_reset}; "
                        f"week-model weekly: 0% remaining, resets {week_reset}{floor}")
                self.assertEqual(qp.quota_state([line], "claude", current=current), expected)

    # 0.3.6 follow-ups of PR 418 (owner decision, 01/12/2026).

    def test_a_newer_no_limits_reply_overrides_the_rate_limit_marker(self):
        # Round-10 security review of PR 418: a Claude marker ten minutes old, then a successful "no plan limits"
        # reply (which clears the cached reading): Claude is reachable, so it is neither out for routing nor
        # fallback evidence. A reply older than the marker leaves the marker in force.
        self.configure({"claude": self.fake("claude")})
        self.ready()
        current = MEASURED
        marked = qp.stamp(current - qp.timedelta(minutes=10))
        for replied, expected in ((5, False), (20, True), (10, True)):
            with self.subTest(replied_minutes_ago=replied):
                retry = qp.stamp(current - qp.timedelta(minutes=replied) + qp.timedelta(days=7))
                backoffs = {"claude": {"default": {"retry_after": retry, "error": "no-limits"}}}
                with qp.state_folder() as folder:
                    qp.write_json(folder, "limits.json", {"claude": marked})
                    qp.write_json(folder, "backoff.json", backoffs)
                    qp.write_json(folder, "quota.json", {})
                with mock.patch.object(qp, "now", return_value=current):
                    lines = qp.status_lines(strict=True)
                self.assertEqual(any("rate-limit marker" in line for line in lines), expected, lines)
                self.assertEqual(qp.quota_state(lines, "claude", current=current) == "out", expected)
                evidence = {"current": current, "configs": {"claude": {"configs": {"default": None}}}, "cache": {},
                            "backoffs": backoffs, "markers": {"claude": marked},
                            "config_changed": current - qp.timedelta(days=1), "refused": set()}
                self.assertIs(qp.live_out(evidence, "claude"), expected)

    def test_codex_windows_the_parser_accepts_the_strict_reader_accepts(self):
        # Round-11 code review of PR 418: two distinct Codex durations (60 and 90 minutes) both store as `unknown`,
        # and the strict reader refused the cache. Sweep every pair of durations: the parser and the strict reader
        # agree, and a repeated known window is refused by both.
        self.ready()
        current = MEASURED
        durations = (1, 60, 90, 300, 1440, 10080, 20000)

        def bucket(minutes, used):
            return {"usedPercent": used, "windowDurationMins": minutes,
                    "resetsAt": int((current + qp.timedelta(minutes=min(minutes, 30))).timestamp())}

        for first in durations:
            for second in (None, *durations):
                with self.subTest(first=first, second=second):
                    reply = {"result": {"rateLimits": {"primary": bucket(first, 98),
                                                       "secondary": bucket(second, 21) if second else None}}}
                    known = [{300: "5h", 10080: "weekly"}.get(m) for m in (first, second) if m]
                    repeated = len([k for k in known if k]) != len({k for k in known if k})
                    try:
                        groups = qp.parse("codex", json.dumps(reply), current)
                    except qp.ShapeError:
                        self.assertTrue(repeated)
                        continue
                    self.assertFalse(repeated)
                    entry = {"measured": qp.stamp(current), "source": "codex-rate-limits", "groups": groups}
                    with qp.state_folder() as folder:
                        qp.write_json(folder, "quota.json", {"codex": {"default": entry}})
                        read = qp.read_cache(folder, strict=True)
                    self.assertEqual(read["codex"]["default"], entry)
                    evidence = {"current": current, "configs": {"codex": {"configs": {"default": None}}}, "cache": read,
                                "backoffs": {"codex": {"default": {"retry_after": qp.stamp(current), "error": ""}}},
                                "markers": {}, "config_changed": current - qp.timedelta(days=1), "refused": set()}
                    self.assertTrue(qp.live_out(evidence, "codex"))  # 2% remaining in the first window
        # Round-1 reviews of PR 440: the parser emits at most two windows, so a cache with a third (here a third
        # `unknown`) is contradictory evidence and the strict reader refuses it.
        reset = qp.stamp(current + qp.timedelta(minutes=30))
        for windows in (("unknown", "unknown", "unknown"), ("unknown", "unknown", "5h"), ("5h", "weekly", "unknown")):
            with self.subTest(windows=windows):
                entry = {"measured": qp.stamp(current), "source": "codex-rate-limits",
                         "groups": [qp.group("codex", w, .02, reset) for w in windows]}
                with qp.state_folder() as folder:
                    qp.write_json(folder, "quota.json", {"codex": {"default": entry}})
                    with self.assertRaises(ValueError):
                        qp.read_cache(folder, strict=True)

    def test_a_no_limits_reply_is_timed_when_recognized_not_when_published(self):
        # Round-1 code review of PR 440: a rate limit recorded after the reply was recognized, but before the record
        # was written under the lock, is newer than the reply and stays in force.
        self.configure({"claude": self.fake("claude")})
        self.ready()
        clock = [MEASURED]
        recognized = MEASURED + qp.timedelta(seconds=10)
        limited = MEASURED + qp.timedelta(seconds=20)
        reply = dict(type="result", subtype="success", is_error=False, num_turns=0, total_cost_usd=0, result="API billing")

        def answer(*args, **kwargs):
            clock[0] = recognized
            return json.dumps(reply)

        original = qp.backoff

        def publish(folder, configs, current):
            if clock[0] == recognized:  # the writer's lock is taken: a StopFailure hook ran in between
                qp.write_json(folder, "limits.json", {"claude": qp.stamp(limited)})
                clock[0] = MEASURED + qp.timedelta(seconds=30)
            return original(folder, configs, current)

        with mock.patch.object(qp, "now", side_effect=lambda: clock[0]), \
                mock.patch.object(qp, "command", side_effect=answer), mock.patch.object(qp, "backoff", side_effect=publish):
            qp.read_family("claude")
            lines = qp.status_lines()
        with qp.state_folder() as folder:
            record = qp.read_json(folder, "backoff.json")["claude"]["default"]
        self.assertEqual(record, dict(error="no-limits", retry_after=qp.stamp(recognized + qp.timedelta(days=7))))
        self.assertTrue(any("rate-limit marker" in line for line in lines), lines)
        self.assertEqual(qp.quota_state(lines, "claude", current=clock[0]), "out")

    def test_a_malformed_backoff_never_breaks_the_advisory_status(self):
        # Round-1 code review of PR 440: with a marker present, a family value that is not a mapping is ignored by the
        # advisory status, which keeps the marker; the strict read still refuses it through `live_evidence`.
        self.configure({"claude": self.fake("claude")})
        self.ready()
        marked = qp.stamp(MEASURED - qp.timedelta(minutes=10))
        for value in (["no-limits"], "no-limits", 7, {"default": ["x"]}):
            with self.subTest(value=value):
                with qp.state_folder() as folder:
                    qp.write_json(folder, "limits.json", {"claude": marked})
                    qp.write_json(folder, "backoff.json", {"claude": value})
                with mock.patch.object(qp, "now", return_value=MEASURED):
                    lines = qp.status_lines()
                self.assertTrue(any("rate-limit marker" in line for line in lines), lines)
                self.assertEqual(qp.no_limits_since({"claude": value}, "claude", MEASURED), [])

    def test_a_no_limits_deadline_before_any_reply_is_refused_not_raised(self):
        # Round-2 code review of PR 440: `retry_after` less than 7 days after the earliest time has no reply time, and
        # the subtraction overflowed out of both readers. The advisory status ignores it and keeps the marker; the
        # strict evidence raises the ValueError the merge check turns into a refusal. Sweep that week and its edges.
        self.configure({"claude": self.fake("claude")})
        self.ready()
        marked = qp.stamp(MEASURED - qp.timedelta(minutes=10))
        first = qp.datetime.min.replace(tzinfo=qp.timezone.utc)
        week = qp.timedelta(days=7)
        second = qp.timedelta(seconds=1)
        for deadline, valid in (*((first + qp.timedelta(hours=h), False) for h in range(0, 168, 6)),
                                (first + week - second, False), (first + week, True), (first + week + second, True)):
            with self.subTest(deadline=deadline):
                record = {"error": "no-limits", "retry_after": deadline.isoformat().replace("+00:00", "Z")}
                with qp.state_folder() as folder:
                    qp.write_json(folder, "limits.json", {"claude": marked})
                    qp.write_json(folder, "backoff.json", {"claude": {"default": record}})
                with mock.patch.object(qp, "now", return_value=MEASURED):
                    self.assertTrue(any("rate-limit marker" in line for line in qp.status_lines()))
                    if valid:
                        self.assertTrue(qp.live_out(qp.live_evidence(MEASURED), "claude"))
                    else:
                        with self.assertRaises(ValueError):
                            qp.live_evidence(MEASURED)

    def test_every_reader_refuses_the_same_malformed_backoff_records(self):
        # Round-3 code review of PR 440: each reader of `backoff.json` checked the record shape its own way, so a
        # `no-limits` record with an extra key suppressed a valid marker. One check (`backoff_record`) now serves all.
        self.configure({"claude": self.fake("claude")})
        self.ready()
        marked = qp.stamp(MEASURED - qp.timedelta(minutes=10))
        good = {"error": "no-limits", "retry_after": qp.stamp(MEASURED - qp.timedelta(minutes=5) + qp.timedelta(days=7))}
        bad = [{**good, "extra": 1}, {"error": "no-limits"}, {"retry_after": good["retry_after"]}, {}, [], None, "x", 7,
               *({**good, "retry_after": value} for value in (None, 7, [], "", "x", "2026-11-12T09:00:00",
                                                              "2026-11-12T09:00:00+07:00", "0001-01-01T00:00:00Z")),
               *({**good, "error": value} for value in (None, 7, [], {}, "other"))]
        for label, record, valid in (("default", good, True), ("bad label!", good, False),
                                     *(("default", record, False) for record in bad)):
            with self.subTest(label=label, record=record):
                backoffs = {"claude": {label: record}}
                with qp.state_folder() as folder:
                    qp.write_json(folder, "limits.json", {"claude": marked})
                    qp.write_json(folder, "backoff.json", backoffs)
                self.assertEqual(bool(qp.no_limits_since(backoffs, "claude", MEASURED)), valid)
                with mock.patch.object(qp, "now", return_value=MEASURED):
                    lines = qp.status_lines()
                    self.assertEqual(any("rate-limit marker" in line for line in lines), not valid, lines)
                    self.assertEqual(any("no plan limits" in line for line in lines), valid, lines)
                    if valid:
                        self.assertFalse(qp.live_out(qp.live_evidence(MEASURED), "claude"))
                    else:
                        with self.assertRaises(ValueError):
                            qp.live_evidence(MEASURED)


class AccountCommandTest(unittest.TestCase):
    def test_bootstrap_never_prefixes_an_absolute_interpreter(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(subprocess, "run") as runner:
            case = unittest.TestCase()
            try:
                account(case, Path(temporary) / "account")
                command = ["sh", "-c", "/synthetic/bin/python3 -I -c 'pass'"]
                subprocess.run(command)
                runner.assert_called_once_with(command)
            finally:
                case.doCleanups()


class CopiesTest(unittest.TestCase):
    def test_all_copies_identical_and_listed(self):
        actual = {str(p.relative_to(ROOT)) for base in (ROOT / "scripts", ROOT / "skills") for p in base.rglob("quota_probe.py")}
        self.assertEqual(actual, set(COPIES))
        self.assertEqual(next(group for group in ci_copy_groups() if "scripts/quota_probe.py" in group), COPIES)
        for name in COPIES:
            self.assertEqual((ROOT / name).read_bytes(), (ROOT / COPIES[0]).read_bytes())

    def test_standalone_tidy_and_update_can_look_up_models(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            env = {"HOME": str(root), "PATH": os.defpath}
            for skill in ("tidy", "update"):
                with self.subTest(skill=skill):
                    folder = root / skill
                    shutil.copytree(ROOT / "skills" / skill, folder)
                    result = subprocess.run(
                        [sys.executable, "-I", "-c",
                         "import sys; sys.path.insert(0, sys.argv[1]); "
                         "from quota_probe import claude_self_test_arguments; claude_self_test_arguments()",
                         str(folder / "scripts")],
                        env=env, cwd=folder, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_fixtures_have_no_identity_or_path(self):
        for path in FIXTURES.glob("*.json"):
            text = path.read_text()
            self.assertNotIn("@", text)
            self.assertNotIn("/" + "Users/", text)
            self.assertNotIn("/" + "home/", text)
            self.assertNotIn('"accountId"', text)


class DocumentationTest(unittest.TestCase):
    def test_routing_enforces_freshness_and_keeps_quota_limits(self):
        text = (ROOT / "skills/delegate/references/route.md").read_text()
        step = text.split("4. **Reachability and quota**", 1)[1].split("5. **Effort**", 1)[0]
        for phrase in ("`route_pick.py pick`", "`ledger.py start`", "older than 30 minutes or missing",
                       "`drop <install>: quota unread`", "no plan limits", "probe off or its settings unresolved",
                       "Below its threshold", "reset time still ahead", "every group reset still ahead", "week-all",
                       "typed `/delegate`", "--quota-exception <install>",
                       "Zero, a live marker and a recorded quota finish still refuse"):
            self.assertIn(phrase, step)

    def test_privacy_sentences(self):
        text = (ROOT / "PRIVACY.md").read_text()
        for phrase in ("For the quota probe, the plugin itself makes no network call.",
                       "The user's own `agy`, `claude` and `codex` programs contact their providers with the user's own accounts; the plugin sends nothing about the user.",
                       "<data root>/state/quota/quota.json", "dated opt-in", "canonical `<data root>/host.md`"):
            self.assertIn(phrase, text)

    def test_setup_consent_and_displays(self):
        text = (ROOT / "skills/setup/references/features/quota.md").read_text()
        self.assertIn("Let this plugin check your AI usage limits before sharing work with helpers?", text)
        self.assertIn("its hooks, plugins and servers run", text)
        self.assertIn("neutral Yes and No", text)
        for file in ("skills/setup/scripts/checkup.py", "skills/setup/scripts/agent_scan.py"):
            self.assertIn("status_lines()", (ROOT / file).read_text())
