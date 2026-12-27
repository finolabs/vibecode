"""Tests for skills/review-gate/scripts/merge_check.py: block reasons and usage events."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import HEAD, OLD, SCRIPT, WRITERS, comment, fam, marker, mc, pr, reviewed


class GateReasonsTest(unittest.TestCase):
    """`gate_reasons` maps BLOCK lines by prefix to the closed reasons (docs/specs/dashboard-metrics.md, metric 3)."""

    def test_each_prefix_and_an_unknown_line(self):
        table = {
            "BLOCK code review: no counted verdict for this head": "no-review",
            "BLOCK security review: took the low-risk lane, which no longer applies; post a full security review": "no-review",
            "BLOCK docs review: latest verdict is REWORK (owner)": "rework-verdict",
            "BLOCK independent code review: same family as the pull request author": "independence",
            "BLOCK independent reviews: the author families or the posting records cannot be determined": "independence",
            "BLOCK same-family review: not granted": "fallback",
            "BLOCK router marker: missing": "router-marker",
            "BLOCK author lacks write access and no owner approved this head": "write-access",
            "BLOCK checks: validate FAILURE": "checks",
            "BLOCK merge state: BEHIND": "merge-state",
            "BLOCK something new": "unknown",
        }
        for line, reason in table.items():
            with self.subTest(line=line):
                self.assertEqual(mc.gate_reasons([f"head {HEAD}", "ok    checks: all passed", line]), [reason])

    def test_distinct_reasons_in_block_reasons_order(self):
        lines = ["BLOCK merge state: DIRTY", "BLOCK checks: x", "BLOCK code review: no counted verdict for this head",
                 "BLOCK security review: no counted verdict for this head", "MERGE BLOCKED"]
        self.assertEqual(mc.gate_reasons(lines), ["no-review", "checks", "merge-state"])
        self.assertEqual(mc.gate_reasons(["ok    code review: APPROVE (owner)"]), [])

    def test_order_matches_the_schema(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import fnl_metrics
        self.assertEqual(mc.GATE_REASONS, fnl_metrics.BLOCK_REASONS)
        self.assertEqual(mc.KIND_ORDER, fnl_metrics.MERGE_KINDS)


class GateEventTest(unittest.TestCase):
    """One `merge_gate` usage event per verdict run, with consent, from a checkout bound to --repo."""

    def setUp(self):
        from unittest import mock
        from tests.data_root_fixture import account
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.home = account(self, base / "home")
        self.addCleanup(mock.patch.stopall)
        sys.path.insert(0, str(SCRIPT.parent))
        import auto_merge
        import fnl_metrics
        self.fm = fnl_metrics
        mock.patch.dict(os.environ, {}, clear=True).start()
        self.fm.write_consent(90)
        self.state = self.home / ".finolabs/vibecode/state"
        self.cwd = base / "checkout"
        self.cwd.mkdir()
        mock.patch("os.getcwd", return_value=str(self.cwd)).start()
        self.binding = mock.patch.object(auto_merge, "merge_binding", return_value=True).start()

    def main(self, data, *extra, required=("code", "security"), adopted=False, write=True,
             families=fam("claude", posted={"codex"}), fallback=None):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        patches = [patch.object(mc, "gh", return_value=json.dumps(data)),
                   patch.object(mc, "adoption_at", return_value=(adopted, False)),
                   patch.object(mc, "permission", side_effect=lambda repo, who: write and who in WRITERS),
                   patch.object(mc, "local_receipt", lambda head, repo, *, base: None),
                   patch.object(mc, "auto_merge_setting", return_value=("off", "user")),
                   patch.object(mc, "compare", return_value=([{"filename": "x.py", "status": "modified"}], OLD)),
                   patch.object(mc, "required_kinds", return_value=(set(required), [])),
                   patch.object(mc, "independent_families", return_value=families),
                   patch.object(mc, "away_receipt", return_value=False),
                   patch("sys.stdout", out)]
        if fallback is not None:
            patches.append(patch.object(mc, "fallback", return_value=fallback))
        for item in patches:
            item.start()
        try:
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        finally:
            for item in reversed(patches):
                item.stop()
        return code, out.getvalue()

    def events(self):
        found = []
        for path in sorted(self.state.glob("events-*.jsonl")):
            found += [json.loads(line) for line in path.read_text().splitlines()]
        return [e for e in found if e["event"] == "merge_gate"]

    def one(self, *args, **kwargs):
        code, out = self.main(*args, **kwargs)
        events = self.events()
        self.assertEqual(len(events), 1, out)
        self.assertTrue(self.fm.valid_event(events[0]))
        return code, out, events[0]

    def test_a_passing_run_records_passed_kinds_and_mode(self):
        code, out, event = self.one(pr())
        self.assertEqual(code, 0, out)
        self.assertEqual({k: event[k] for k in ("pr", "passed", "reasons", "kinds", "mode", "sid", "rounds")},
                         {"pr": 7, "passed": True, "reasons": [], "kinds": ["code", "security"], "mode": "plain",
                          "sid": "cli", "rounds": 0})
        self.assertEqual(event["repo"], self.fm.repo_code(self.cwd))  # the code a review event from here gets
        self.binding.assert_called_once_with("acme/demo", str(self.cwd))

    def test_rounds_count_distinct_eligible_rework_heads(self):
        comments = reviewed("codex") + [
            comment(marker("code", "REWORK", OLD), who="bot-reviewer"),
            comment(marker("security", "REWORK", OLD)),
            comment(marker("docs", "REWORK")),
            comment(marker("ui", "REWORK", "c" * 40), edited=True),
            comment(marker("code", "REWORK", "d" * 40), who="reader"),
            comment(marker("code", "APPROVE", "e" * 40)),
        ]
        code, out, event = self.one(pr(comments=comments))
        self.assertEqual(code, 0, out)
        self.assertEqual(event["rounds"], 2)

    def test_recorded_rounds_are_capped_at_twenty(self):
        comments = reviewed("codex") + [comment(marker("code", "REWORK", f"{i:040x}")) for i in range(21)]
        _, _, event = self.one(pr(comments=comments))
        self.assertEqual(event["rounds"], 20)

    def test_modes_and_auto_merge_no_is_still_passed(self):
        code, out, event = self.one(pr(), "--independent")
        self.assertEqual((code, event["mode"], event["passed"]), (0, "independent", True), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(), "--auto-merge")
        self.assertIn("AUTO-MERGE NO", out)
        self.assertEqual((code, event["mode"], event["passed"], event["reasons"]), (1, "auto-merge", True, []))

    def test_kinds_in_order_with_docs_dropped_beside_code(self):
        _, _, event = self.one(pr(), required=("ui", "docs", "security", "code"))
        self.assertEqual(event["kinds"], ["code", "security", "ui"])
        self.assertFalse(event["passed"])
        self.assertEqual(event["reasons"], ["no-review"])

    def test_each_review_line_records_its_reason(self):
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        rework = [comment(marker("code", "APPROVE")), comment(marker("security", "REWORK"))]
        for comments, reason in (([], "no-review"), (lane, "no-review"), (rework, "rework-verdict")):
            with self.subTest(reason=reason, comments=len(comments)):
                for path in self.state.glob("events-*.jsonl"):
                    path.unlink()
                code, out, event = self.one(pr(comments=comments))
                self.assertEqual(code, 1, out)
                self.assertEqual(event["reasons"], [reason])

    def test_independence_and_fallback_producers(self):
        code, out, event = self.one(pr(), "--independent", families=fam("codex", posted={"codex"}))
        self.assertEqual((code, event["reasons"]), (1, ["independence"]), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(), "--independent", "--fallback-family", "codex",
                                    families=fam("codex", posted={"codex"}), fallback=(False, "not granted"))
        self.assertIn("BLOCK same-family review", out)
        self.assertEqual((code, event["reasons"]), (1, ["independence", "fallback"]))

    def test_router_marker_only_when_needed(self):
        code, out, event = self.one(pr(body=""), adopted=True)
        self.assertEqual((code, event["reasons"]), (1, ["router-marker"]), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(body=""), adopted=False)  # no marker needed: no reason
        self.assertEqual((code, event["reasons"]), (0, []), out)

    def test_checks_merge_state_and_write_access(self):
        failing = [{"name": "validate", "conclusion": "FAILURE"}]
        cases = ((dict(checks=failing), {}, ["checks"]), (dict(merge_state="BEHIND"), {}, ["merge-state"]),
                 (dict(checks=failing, merge_state="DIRTY"), {}, ["checks", "merge-state"]),
                 (dict(comments=[], checks=failing), {}, ["no-review", "checks"]))
        for data, extra, reasons in cases:
            with self.subTest(reasons=reasons):
                for path in self.state.glob("events-*.jsonl"):
                    path.unlink()
                code, out, event = self.one(pr(**data), **extra)
                self.assertEqual((code, event["reasons"], event["passed"]), (1, reasons, False), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(), write=False)
        self.assertEqual(code, 1, out)
        self.assertIn("write-access", event["reasons"])

    def test_unknown_after_the_request_is_a_blocked_run(self):
        comments = reviewed("codex") + [comment(marker("code", "REWORK", OLD))]
        code, out, event = self.one(dict(pr(comments=comments), state="CLOSED"))
        self.assertEqual(code, 2, out)
        self.assertIn("UNKNOWN", out)
        self.assertEqual((event["passed"], event["reasons"], event["kinds"], event["rounds"]),
                         (False, ["unknown"], [], 1))

    def test_nothing_for_usage_errors_listing_runs_and_ci(self):
        for argv in (["x", "--repo", "acme/demo"], ["7", "--repo", "acme/demo", "--fallback-family", "claude"]):
            with patch("sys.stdout", __import__("io").StringIO()):
                self.assertEqual(mc.main(argv), 2)
        for extra in (["--kinds"], ["--lane"], ["--ci-context", "merge-check"]):
            self.main(pr(), *extra)
        self.main(dict(pr(), state="CLOSED"), "--kinds")
        self.assertEqual(self.events(), [])
        self.binding.assert_not_called()

    def test_nothing_without_consent_or_binding_and_no_binding_without_consent(self):
        (self.state / "consent.json").unlink()
        with patch.object(mc, "metric_rework_rounds") as rounds:
            baseline = self.main(pr())
        rounds.assert_not_called()
        self.assertEqual(self.events(), [])
        self.binding.assert_not_called()
        self.fm.write_consent(90)
        with patch.dict(os.environ, {"FNL_METRICS": "OFF"}):
            self.assertEqual(self.main(pr()), baseline)
        self.binding.assert_not_called()
        self.binding.return_value = False
        self.assertEqual(self.main(pr()), baseline)
        self.assertEqual(self.events(), [])

    def test_session_id_is_cli_and_the_write_goes_through_record_command(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-123"}), \
                patch.object(self.fm, "record", side_effect=AssertionError("record")), \
                patch.object(self.fm, "append", side_effect=AssertionError("append")):
            _, _, event = self.one(pr())
        self.assertEqual(event["sid"], "cli")

    def test_failures_and_unsafe_month_files_change_nothing(self):
        import time
        (self.state / "consent.json").unlink()
        baseline = self.main(pr(comments=[]))
        self.fm.write_consent(90)
        with patch.object(self.fm, "record_command", side_effect=RuntimeError("boom")):
            self.assertEqual(self.main(pr(comments=[])), baseline)
        month = self.state / ("events-%s.jsonl" % self.fm.now().strftime("%Y-%m"))
        os.mkfifo(month, 0o600)
        started = time.monotonic()
        self.assertEqual(self.main(pr(comments=[])), baseline)
        self.assertLess(time.monotonic() - started, 5)
        month.unlink()
        month.write_text("")
        os.chmod(month, 0o644)
        self.assertEqual(self.main(pr(comments=[])), baseline)
        self.assertEqual(month.read_text(), "")


class RecordGateBytecodeTest(unittest.TestCase):
    """Round-1 review of PR 423: a fresh process with metrics off writes no bytecode cache beside the scripts."""

    def test_record_gate_writes_no_bytecode_cache_without_consent(self):
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            shutil.copytree(SCRIPT.parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import merge_check; "
                    "merge_check.record_gate('acme/demo', 7, True, [], ['code'], 'gate', {}, lambda _: False)")
            env = {"PATH": os.environ.get("PATH", ""), "HOME": tmp, "FNL_METRICS": "off"}
            result = subprocess.run([sys.executable, "-I", "-c", code, str(scripts)], env=env, cwd=tmp,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(any(p.name == "fnl_metrics" or "fnl_metrics" in p.name
                                 for p in scripts.rglob("*.pyc")))


if __name__ == "__main__":
    unittest.main()
