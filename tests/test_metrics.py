"""Tests for scripts/fnl_metrics.py: consent gating, event validation, retention and the shared copies."""

import importlib.util
import itertools
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tests.data_root_fixture import account
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "scripts/fnl_metrics.py"
COPIES = [ROOT / "skills" / skill / "scripts/fnl_metrics.py"
          for skill in ("coding-router", "status", "update", "review-gate", "verify", "delegate")]

spec = importlib.util.spec_from_file_location("fnl_metrics", CORE)
m = importlib.util.module_from_spec(spec)
sys.modules["fnl_metrics"] = m
spec.loader.exec_module(m)

SID = "sess-1"


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = account(self, Path(self.tmp.name) / "home")
        self.dir = self.home / ".finolabs/vibecode/state"
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / ".git").mkdir(parents=True)
        patcher = mock.patch.dict(os.environ, {"FNL_STATE_DIR": str(self.dir)})
        patcher.start()
        os.environ.pop("FNL_METRICS", None)
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def consent(self, days=90):
        m.write_consent(days)

    def events(self):
        return [json.loads(line) for path in sorted(self.dir.glob("events-*.jsonl")) for line in path.read_text().splitlines()]

    def record(self, event="skill", **fields):
        fields = fields or {"name": "coding-router"}
        return m.record(event, SID, self.repo, **fields)

    def test_nothing_is_written_without_consent(self):
        self.assertFalse(self.record())
        self.assertFalse(self.dir.exists())

    def test_the_off_switch_wins_over_consent(self):
        self.consent()
        with mock.patch.dict(os.environ, {"FNL_METRICS": "off"}):
            self.assertFalse(self.record())
        self.assertEqual(self.events(), [])

    def test_a_consented_event_is_appended_with_private_modes(self):
        self.consent()
        self.assertTrue(self.record())
        [event] = self.events()
        self.assertEqual({k: event[k] for k in ("sid", "event", "name")}, {"sid": SID, "event": "skill", "name": "coding-router"})
        self.assertRegex(event["repo"], r"^[0-9a-f]{8}$")
        self.assertEqual(stat.S_IMODE(self.dir.stat().st_mode), 0o700)
        [path] = self.dir.glob("events-*.jsonl")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_an_older_fnl_skill_name_is_recorded_under_its_current_name(self):
        self.consent()
        for name in ("fnl-setup", "setup"):
            self.assertTrue(self.record(name=name))
        self.assertEqual([e["name"] for e in self.events()], ["setup", "setup"])
        for name in ("fnl-x", "grilling", "fnl-reviewer", "Setup", "fnl-fnl-setup"):
            with self.subTest(name=name):
                self.assertFalse(self.record(name=name))
        self.assertEqual(len(self.events()), 2)

    def test_a_skill_line_stored_before_the_rename_stays_valid(self):
        self.consent()
        self.record()
        good = json.loads(next(self.dir.glob("events-*.jsonl")).read_text().splitlines()[0])
        self.assertTrue(m.valid_event({**good, "name": "fnl-coding-router"}))
        self.assertFalse(m.valid_event({**good, "name": "grilling"}))
        self.assertEqual((m.skill_name("fnl-status"), m.skill_name("status"), m.skill_name("fnl-x")),
                         ("status", "status", None))

    def test_lines_stored_under_autopilot_or_session_hygiene_read_as_afk_and_tidy(self):
        self.consent()
        self.record()
        good = json.loads(next(self.dir.glob("events-*.jsonl")).read_text().splitlines()[0])
        for old, new in (("autopilot", "afk"), ("session-hygiene", "tidy"),
                         ("fnl-autopilot", "afk"), ("fnl-session-hygiene", "tidy"),
                         ("checks", "verify"), ("fnl-checks", "verify"), ("verification", "verify")):
            with self.subTest(old=old):
                self.assertTrue(m.valid_event({**good, "name": old}))
                self.assertEqual(m.skill_name(old), new)
        self.assertNotIn("autopilot", m.SKILLS)
        self.assertNotIn("session-hygiene", m.SKILLS)
        # `checks` was renamed `verify` in 0.4.0: a stored line keeps its value and counts as verify.
        self.assertNotIn("checks", m.SKILLS)
        self.assertIn("verify", m.SKILLS)
        # Every current skill folder counts; an alias or a renamed folder does not.
        folders = {d.name for d in (ROOT / "skills").iterdir() if (d / "SKILL.md").is_file() and not d.name.startswith("fnl-")}
        self.assertEqual(set(m.SKILLS), folders - set(m.RENAMED))
        self.assertIn("shape", m.SKILLS)
        # A skill or alias removed in 0.4.0 has no folder; a new line never holds it, an old line keeps its own name.
        self.assertFalse(set(m.RETIRED) & folders)
        self.assertEqual(set(m.RETIRED), {"ask", "brb", "gtg", "pause", "restore-point"})
        self.assertFalse(set(m.RETIRED) & set(m.RENAMED))
        for gone in m.RETIRED:
            with self.subTest(gone=gone):
                self.assertIsNone(m.skill_name(gone))
                self.assertIsNone(m.skill_name("fnl-" + gone))
                self.assertEqual(m.stored_skill_name(gone), gone)
                self.assertTrue(m.valid_event({**good, "name": gone}))
                self.assertFalse(self.record(name=gone))
        # A new line holds the current name.
        self.assertTrue(self.record(name="session-hygiene"))
        self.assertEqual(self.events()[-1]["name"], "tidy")
        self.assertTrue(self.record(name="checks"))
        self.assertEqual(self.events()[-1]["name"], "verify")

    def test_an_invalid_event_is_dropped_and_counted(self):
        self.consent()
        bad = [("skill", {"name": "other-skill"}), ("skill", {"name": "fnl-x", "extra": 1}), ("skill", {}),
               ("router", {"depth": "HUGE", "trigger": "none"}), ("review", {"kind": "code", "verdict": "APPROVE", "pr": True}),
               ("nope", {})]
        for event, fields in bad:
            with self.subTest(event=event, fields=fields):
                self.assertFalse(m.record(event, SID, self.repo, **fields))
        self.assertEqual(self.events(), [])
        self.assertEqual(m.errors_count(), len(bad))

    def test_task_accepts_only_a_bounded_id_and_exact_fields(self):
        self.assertEqual(set(m.SCHEMA.get("task", {})), {"id"})
        for task_id in ("T0", "T1", "T012", "T9999"):
            event = m.build_event("task", SID, "12345678", {"id": task_id})
            self.assertTrue(m.valid_event(event))
            self.assertEqual(set(event), {"ts", "sid", "repo", "event", "id"})
        bad = [{"id": value} for value in
               ("T", "T12345", "task text", "t12", "T１２", "T12\n", " T12", "T12 extra", None, 12, True)]
        bad += [{}, {"id": "T012", "text": "private"}]
        for fields in bad:
            with self.subTest(fields=fields):
                with self.assertRaises(ValueError):
                    m.build_event("task", SID, "12345678", fields)
                self.assertFalse(m.valid_event(dict(ts=m.now().isoformat(timespec="milliseconds"),
                                                   sid=SID, repo="12345678", event="task", **fields)))

    def test_a_bad_session_id_cannot_become_a_path(self):
        self.consent()
        self.assertFalse(m.record("skill", "../escape", self.repo, name="fnl-x"))
        with self.assertRaises(ValueError):
            m.first_edit("../escape")

    def test_judge_enumerations_pairs_and_exact_fields(self):
        self.consent()
        self.assertEqual(set(m.SCHEMA.get("judge", {})), {"site", "grader", "result", "followed"})
        accepted = 0
        for site, grader, result, followed in itertools.product(
                ("route", "depth", "activity", "instruction"), ("judge", "agent"),
                ("validated", "unverified"), ("yes", "no", "na")):
            fields = dict(site=site, grader=grader, result=result, followed=followed)
            valid = (grader == "judge" and (result == "validated" or followed == "na")
                     or grader == "agent" and result == "validated" and followed == "na")
            raw = dict(ts=m.now().isoformat(timespec="milliseconds"), sid=SID, repo="12345678", event="judge", **fields)
            with self.subTest(**fields):
                self.assertEqual(m.valid_event(raw), valid)
                self.assertEqual(m.record("judge", SID, self.repo, **fields), valid)
            accepted += valid
        self.assertEqual(len(self.events()), accepted)
        good = dict(site="route", grader="judge", result="validated", followed="yes")
        bad = [{**good, key: "free text"} for key in good]
        bad += [{**good, key: "private"} for key in ("question", "answer", "cost", "file", "path", "repository")]
        bad += [{k: v for k, v in good.items() if k != key} for key in good]
        for fields in bad:
            raw = dict(ts=m.now().isoformat(timespec="milliseconds"), sid=SID, repo="12345678", event="judge", **fields)
            self.assertFalse(m.valid_event(raw))
            self.assertFalse(m.record("judge", SID, self.repo, **fields))
        self.assertEqual(len(self.events()), accepted)
        self.assertEqual(set(self.events()[0]), {"ts", "sid", "repo", "event", *good})

    def test_an_agent_is_recorded_under_its_current_name(self):
        # The agents lost the fnl- prefix in 0.3.2; an older name maps, any other name is refused.
        self.consent()
        for name in ("fnl-security-reviewer", "security-reviewer"):
            self.assertTrue(m.record("agent", SID, self.repo, name=name))
        self.assertEqual([e["name"] for e in self.events()], ["security-reviewer", "security-reviewer"])
        # The navigator agent was retired in 0.4.0: a new line refuses it, and a line stored before still reads.
        for name in ("navigator", "fnl-navigator"):
            self.assertFalse(m.record("agent", SID, self.repo, name=name))
        self.assertNotIn("navigator", m.AGENTS)
        self.assertTrue(m.SCHEMA["agent"]["name"]("navigator"))
        for name in ("Explore", "fnl-x", "fnl-fnl-reviewer", "Reviewer"):
            with self.subTest(name=name):
                self.assertFalse(m.record("agent", SID, self.repo, name=name))
        self.assertTrue(m.valid_event({"ts": "2026-11-01T00:00:00.000+00:00", "sid": SID, "repo": "0123abcd",
                                       "event": "agent", "name": "fnl-reviewer"}))

    def test_every_event_kind_validates(self):
        self.consent()
        cases = [("session_start", {"host": "claude", "dispatch": None, "source": "startup"}),
                 ("session_start", {"host": "codex", "dispatch": "abc123", "source": "resume"}),
                 ("agent", {"name": "reviewer"}), ("agent", {"name": "fnl-reviewer"}), ("first_edit", {}), ("commit", {}),
                 ("review", {"kind": "security", "verdict": "REWORK", "pr": 31}),
                 ("router", {"depth": "DEEP", "trigger": "security"})]
        for event, fields in cases:
            with self.subTest(event=event):
                self.assertTrue(m.record(event, SID, self.repo, **fields))
        self.assertEqual(len(self.events()), len(cases))

    def test_host_values_stay_within_the_documented_schema(self):
        # Nothing emits a ZCode session start, so the schema does not list it.
        self.consent()
        self.assertEqual(m.HOSTS, ("claude", "codex", "antigravity", "other"))
        self.assertFalse(m.record("session_start", SID, self.repo, host="zcode", dispatch=None, source="startup"))
        self.assertEqual(self.events(), [])

    def assert_event_validation(self, event, fields, valid):
        repo = m.NEUTRAL_REPO if fields.get("result") == "gate" else "12345678"
        raw = dict(ts="2026-12-01T00:00:00.000+00:00", sid="cli", repo=repo, event=event, **fields)
        with self.subTest(event=event, valid=valid, **fields):
            if valid:
                self.assertTrue(m.valid_event(m.build_event(event, "cli", repo, fields)))
            else:
                with self.assertRaises(ValueError):
                    m.build_event(event, "cli", repo, fields)
            self.assertEqual(m.valid_event(raw), valid)

    def assert_both_paths_refuse(self, event, sid, repo, fields):
        raw = dict(ts="2026-12-01T00:00:00.000+00:00", sid=sid, repo=repo, event=event, **fields)
        with self.subTest(event=event, sid=sid, repo=repo, **fields):
            with self.assertRaises(ValueError):
                m.build_event(event, sid, repo, fields)
            self.assertFalse(m.valid_event(raw))

    GATE = dict(outcome="denied", result="gate", last_wait="none", wait_s=0, run_s=None, queue=None)
    COMMAND_CASES = (("merge_gate", dict(pr=31, passed=True, reasons=[], kinds=["code"], mode="plain", rounds=0)),
                     ("merge", dict(pr=31, via="owner")),
                     ("heavy_job", dict(outcome="ran", result="ok", last_wait="none", wait_s=1, run_s=2, queue=0)))

    def test_command_events_refuse_any_session_id_but_cli(self):
        for event, fields in self.COMMAND_CASES:
            self.assertTrue(m.valid_event(m.build_event(event, "cli", "12345678", fields)))
            for sid in ("abc-123", SID, "CLI"):
                self.assert_both_paths_refuse(event, sid, "12345678", fields)

    def test_the_neutral_code_binds_to_gate_denials_both_ways(self):
        self.assertEqual(m.NEUTRAL_REPO, "00000000")
        self.assertTrue(m.valid_event(m.build_event("heavy_job", "cli", m.NEUTRAL_REPO, self.GATE)))
        self.assert_both_paths_refuse("heavy_job", "cli", "12345678", self.GATE)
        self.assert_both_paths_refuse("heavy_job", "cli", m.NEUTRAL_REPO, {**self.GATE, "queue": 0})
        ran = self.COMMAND_CASES[2][1]
        self.assert_both_paths_refuse("heavy_job", "cli", m.NEUTRAL_REPO, ran)
        self.assert_both_paths_refuse("heavy_job", "cli", m.NEUTRAL_REPO, {**self.GATE, "result": "detached"})

    def test_merge_gate_checks_closed_ordered_lists_and_verdict(self):
        reasons = ["no-review", "rework-verdict", "independence", "fallback", "router-marker",
                   "checks", "write-access", "merge-state", "unknown"]
        kinds = ["code", "security", "docs", "ui"]
        blocked = dict(pr=31, passed=False, reasons=reasons, kinds=kinds, mode="plain", rounds=0)
        for mode in ("plain", "independent", "auto-merge"):
            self.assert_event_validation("merge_gate", {**blocked, "mode": mode}, True)
        self.assert_event_validation("merge_gate", {**blocked, "reasons": ["unknown"], "kinds": []}, True)
        self.assert_event_validation("merge_gate", {**blocked, "passed": True, "reasons": [], "kinds": []}, True)
        for field, values in (("reasons", reasons), ("kinds", kinds)):
            for invalid in ([values[0], values[0]], values[::-1], tuple(values), values[0],
                            values + [values[0]], ["foreign"], [["nested"]]):
                self.assert_event_validation("merge_gate", {**blocked, field: invalid}, False)
        for changes in ({"passed": True}, {"reasons": []}, {"passed": 0}, {"mode": "foreign"},
                        {"title": "free text"}):
            self.assert_event_validation("merge_gate", {**blocked, **changes}, False)

    def test_merge_gate_rounds_are_closed_with_legacy_read_support(self):
        fields = self.COMMAND_CASES[0][1]
        for rounds in (0, 1, 20, -1, 21, True, 1.0, "1", None):
            with self.subTest(rounds=rounds):
                self.assert_event_validation("merge_gate", {**fields, "rounds": rounds},
                                             type(rounds) is int and 0 <= rounds <= 20)
        legacy = m.build_event("merge_gate", "cli", "12345678", fields)
        del legacy["rounds"]
        self.assertTrue(m.valid_event(legacy))
        with self.assertRaises(ValueError):
            m.build_event("merge_gate", "cli", "12345678", {k: legacy[k] for k in fields if k != "rounds"})

    def test_merge_checks_via_and_pr(self):
        for via in ("auto", "owner", "foreign"):
            self.assert_event_validation("merge", dict(pr=31, via=via), via != "foreign")
        self.assert_event_validation("merge", dict(pr=True, via="auto"), False)

    def test_throughput_observations_are_optional_bounded_and_paired(self):
        gate = self.COMMAND_CASES[0][1]
        good = dict(splits={"code": 0, "security": 2}, receipt_proof="head", budget_state="stale", budget_s=0,
                    strict_base="disabled", behind=False)
        self.assert_event_validation("merge_gate", {**gate, **good}, True)
        for changes in (dict(splits={"code": 21}), dict(splits={"other": 1}), dict(splits={}), dict(receipt_proof="unknown"),
                        dict(budget_state="error"), dict(budget_s=True), dict(strict_base="partial"), dict(behind=0),
                        dict(finding="unlisted")):
            self.assert_event_validation("merge_gate", {**gate, **good, **changes}, False)
        for field in ("budget_state", "budget_s"):
            self.assert_event_validation("merge_gate", {**gate, **{k: v for k, v in good.items() if k != field}}, False)
        self.assert_event_validation("heavy_job", dict(self.COMMAND_CASES[2][1], pr=31), True)
        self.assert_event_validation("heavy_job", dict(self.GATE, pr=31), False)
        self.assert_event_validation("merge", dict(self.COMMAND_CASES[1][1], review_attempts=0), False)
        review = dict(kind="code", verdict="REWORK", pr=31, slot_wait_s=0, slot_wait_cause="none",
                      review_attempt=1, review_tokens=0)
        self.assertTrue(m.valid_event(m.build_event("review", SID, "12345678", review)))
        for changes in (dict(slot_wait_cause="other"), dict(slot_wait_s=-1), dict(review_tokens=True),
                        dict(review_tokens=100_000_001), dict(review_attempt=0)):
            self.assert_both_paths_refuse("review", SID, "12345678", {**review, **changes})
        for field in ("slot_wait_s", "slot_wait_cause", "review_attempt"):
            self.assert_both_paths_refuse("review", SID, "12345678", {k: v for k, v in review.items() if k != field})

    def test_heavy_job_checks_outcome_result_and_wait_pairs(self):
        cases = (
            ("ran", ("ok", "failed", "stopped", "start-failed"), "memory", 1, 0),
            ("denied", ("detached", "paused", "unsafe-lock", "gate"), "none", 0, None),
            ("gave-up-memory", ("none",), "memory", 1, None),
            ("gave-up-timeout", ("none",), "load", 1, None),
        )
        results = ("ok", "failed", "stopped", "start-failed", "detached", "paused", "unsafe-lock",
                   "gate", "none", "foreign")
        for outcome, valid_results, last_wait, wait_s, run_s in cases:
            fields = dict(outcome=outcome, result=valid_results[0], last_wait=last_wait,
                          wait_s=wait_s, run_s=run_s, queue=None)
            for result in results:
                self.assert_event_validation("heavy_job", {**fields, "result": result}, result in valid_results)
            self.assert_event_validation("heavy_job", {**fields, "run_s": 0 if run_s is None else None}, False)
            for wait in ("none", "lock", "load", "memory", "orphan", "cap", "foreign"):
                self.assert_event_validation("heavy_job", {**fields, "last_wait": wait},
                                             wait != "foreign" and (
                                                 outcome == "ran" or outcome == "denied" and wait == "none"
                                                 or outcome == "gave-up-memory" and wait == "memory"
                                                 or outcome == "gave-up-timeout" and wait not in ("none", "memory")))
        denied = dict(outcome="denied", result="paused", last_wait="none", wait_s=0, run_s=None, queue=0)
        for wait in ("none", "lock", "load", "memory", "orphan", "cap"):
            self.assert_event_validation("heavy_job", {**denied, "last_wait": wait, "wait_s": 1}, True)
        for result in ("detached", "unsafe-lock", "gate"):
            for changes in ({"wait_s": 1}, {"last_wait": "memory"}):
                self.assert_event_validation("heavy_job", {**denied, "result": result, **changes}, False)
        self.assert_event_validation("heavy_job", dict(outcome="ran", result="start-failed",
                                                      last_wait="none", wait_s=0, run_s=1, queue=None), False)
        self.assert_event_validation("heavy_job", {**denied, "outcome": "foreign"}, False)
        self.assert_event_validation("heavy_job", {**denied, "command": "free text"}, False)

    def test_heavy_job_counts_are_bounded_integers(self):
        ran = dict(outcome="ran", result="ok", last_wait="lock", wait_s=0, run_s=0, queue=0)
        for field, high in (("wait_s", 86400), ("run_s", 86400), ("queue", 99)):
            for value in (0, high):
                self.assert_event_validation("heavy_job", {**ran, field: value}, True)
            for value in (-1, high + 1, True, False, 1.0, "1"):
                self.assert_event_validation("heavy_job", {**ran, field: value}, False)
        self.assert_event_validation("heavy_job", {**ran, "wait_s": None}, False)

    def test_command_sid_is_fixed(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "sess-1"}):
            self.assertEqual(m.COMMAND_SID, "cli")

    def test_gate_denial_writes_one_fixed_event_without_reading_the_checkout(self):
        self.consent()
        self.repo.joinpath(".git").rmdir()
        git = self.repo / ".git"
        git.touch(mode=0)
        at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        env = {"CLAUDE_CODE_SESSION_ID": "sess-1", "XDG_STATE_HOME": str(self.repo)}
        cwd = Path.cwd()
        try:
            os.chdir(self.repo)
            with mock.patch.dict(os.environ, env), mock.patch.object(m, "now", return_value=at), \
                    mock.patch.object(m, "repo_code", side_effect=PermissionError) as repo_code:
                os.environ.pop("FNL_STATE_DIR")
                m.record_gate_denial()
        finally:
            os.chdir(cwd)
        repo_code.assert_not_called()
        path = self.dir / "events-2026-12.jsonl"
        [line] = path.read_bytes().splitlines(keepends=True)
        self.assertTrue(line.endswith(b"\n"))
        event = json.loads(line)
        self.assertTrue(m.valid_event(event))
        self.assertEqual(event, dict(ts="2026-12-01T00:00:00.000+00:00", sid="cli", repo="00000000",
                                     event="heavy_job", outcome="denied", result="gate", last_wait="none",
                                     wait_s=0, run_s=None, queue=None))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"consent.json", path.name})

    def test_gate_denial_requires_valid_consent(self):
        os.environ.pop("FNL_STATE_DIR")
        self.dir.mkdir(mode=0o700, parents=True)
        m.record_gate_denial()
        self.assertEqual(list(self.dir.iterdir()), [])
        consent = self.dir / "consent.json"
        consent.write_text("{}")
        m.record_gate_denial()
        self.assertEqual(list(self.dir.iterdir()), [consent])

    def test_gate_denial_respects_the_off_switch_and_refuses_state_overrides(self):
        self.consent()
        os.environ.pop("FNL_STATE_DIR")
        with mock.patch.dict(os.environ, {"FNL_METRICS": "off"}):
            m.record_gate_denial()
        override = self.repo / "state"
        for value in (str(override), "relative", ""):
            with mock.patch.dict(os.environ, {"FNL_STATE_DIR": value}):
                m.record_gate_denial()
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"consent.json"})
        self.assertFalse(override.exists())

    def test_gate_denial_does_not_create_a_missing_state_folder(self):
        os.environ.pop("FNL_STATE_DIR")
        self.consent()
        (self.dir / "consent.json").unlink()
        self.dir.rmdir()
        with mock.patch.object(m, "read_consent", return_value={"retention_days": 90}):
            m.record_gate_denial()
        self.assertFalse(self.dir.exists())

    def test_gate_denial_swallows_append_failure_without_writing_errors(self):
        self.consent()
        os.environ.pop("FNL_STATE_DIR")
        at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        path = self.dir / "events-2026-12.jsonl"
        path.touch(mode=0o600)
        with mock.patch.object(m, "now", return_value=at), \
                mock.patch.object(os, "write", side_effect=OSError) as write:
            m.record_gate_denial()
        write.assert_called_once()
        self.assertEqual(path.read_bytes(), b"")
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"consent.json", path.name})

    AT = datetime(2026, 12, 1, tzinfo=timezone.utc)
    LATER = datetime(2026, 12, 15, tzinfo=timezone.utc)  # 30-day cutoff on 15/11: January goes, November is cut

    def canonical_store(self):
        """Consent in the canonical <data root>/state with no override, as record_command needs."""
        os.environ.pop("FNL_STATE_DIR")
        self.consent()
        return self.dir / "events-2026-12.jsonl"

    def command(self, event, cwd, fields):
        with mock.patch.object(m, "now", return_value=self.AT):
            return m.record_command(event, cwd, **fields)

    def gate(self):
        with mock.patch.object(m, "now", return_value=self.AT):
            m.record_gate_denial()

    def test_record_command_writes_each_command_event_under_consent(self):
        path = self.canonical_store()
        for event, fields in self.COMMAND_CASES:
            self.assertTrue(self.command(event, self.repo, fields))
        self.assertTrue(self.command("heavy_job", None, self.GATE))
        lines = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual([e["event"] for e in lines], ["merge_gate", "merge", "heavy_job", "heavy_job"])
        self.assertTrue(all(m.valid_event(e) and e["sid"] == "cli" for e in lines))
        self.assertEqual([e["repo"] for e in lines], [m.repo_code(self.repo)] * 3 + ["00000000"])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_record_command_refuses_other_events_and_bad_fields(self):
        path = self.canonical_store()
        self.assertFalse(self.command("skill", self.repo, {"name": "coding-router"}))
        self.assertFalse(self.command("merge", self.repo, {"pr": 31, "via": "owner", "title": "x"}))
        self.assertFalse(self.command("heavy_job", self.repo, self.GATE))  # a gate denial names no repository
        self.assertFalse(path.exists())

    def test_the_legacy_writer_never_writes_a_command_event(self):
        self.consent()
        for event, fields in (*self.COMMAND_CASES, ("heavy_job", self.GATE)):
            for sid in ("cli", SID):
                with self.subTest(event=event, sid=sid):
                    self.assertFalse(m.record(event, sid, None if fields is self.GATE else self.repo, **fields))
        self.assertFalse(m.record("skill", "cli", self.repo, name="coding-router"))
        self.assertEqual(self.events(), [])
        self.assertFalse((self.dir / "errors.count").exists())

    def test_a_symlinked_dot_git_file_is_never_read(self):
        main = Path(self.tmp.name).resolve() / "main"
        admin = main / ".git/worktrees/w"
        admin.mkdir(parents=True)
        (admin / "commondir").write_text("../..\n")
        pointer = Path(self.tmp.name).resolve() / "pointer"
        pointer.write_text("gitdir: %s\n" % admin)
        linked = Path(self.tmp.name).resolve() / "linked"
        linked.mkdir()
        (linked / ".git").write_text("gitdir: %s\n" % admin)
        self.assertEqual(m.repo_root(linked), main)  # a linked worktree keeps its main repository's code
        self.assertEqual(m.repo_code(linked), m.repo_code(main))
        redirected = Path(self.tmp.name).resolve() / "redirected"
        redirected.mkdir()
        (redirected / ".git").symlink_to(pointer)
        self.assertEqual(m.repo_root(redirected), redirected)

    def test_record_command_and_the_gate_write_nothing_when_off_or_without_consent(self):
        path = self.canonical_store()
        override = Path(self.tmp.name) / "override"
        for env in ({"FNL_METRICS": "off"}, {"FNL_METRICS": "OFF"}, {"FNL_METRICS": "Off"},
                    {"FNL_STATE_DIR": ""}, {"FNL_STATE_DIR": "relative"}, {"FNL_STATE_DIR": str(override)}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assertFalse(self.command("merge", self.repo, {"pr": 31, "via": "owner"}))
                self.gate()
        (self.dir / "consent.json").unlink()
        self.assertFalse(self.command("merge", self.repo, {"pr": 31, "via": "owner"}))
        self.gate()
        self.assertFalse(path.exists())
        self.assertFalse(override.exists())

    def test_throughput_observations_write_nothing_without_consent_or_when_off(self):
        gate = dict(self.COMMAND_CASES[0][1], receipt_proof="none", budget_state="checked", budget_s=2)
        review = dict(kind="code", verdict="REWORK", pr=31, slot_wait_s=12, slot_wait_cause="family-cap")
        # Use only the fixture account and a synthetic environment.
        with mock.patch.object(os, "environ", {}):
            self.assertFalse(m.record_command("merge_gate", self.repo, **gate))
            self.assertFalse(m.record("review", SID, self.repo, **review))
            m.write_consent(90)
            with mock.patch.dict(os.environ, {"FNL_METRICS": "off"}):
                self.assertFalse(m.record_command("merge_gate", self.repo, **gate))
                self.assertFalse(m.record("review", SID, self.repo, **review))
        self.assertEqual(list(self.dir.glob("events-*.jsonl")), [])

    def test_command_writes_off_is_the_one_rule(self):
        for env, off in (({}, False), ({"FNL_METRICS": "on"}, False), ({"FNL_METRICS": ""}, False),
                         ({"FNL_METRICS": "off"}, True), ({"FNL_METRICS": "OFF"}, True), ({"FNL_METRICS": "Off"}, True),
                         ({"FNL_STATE_DIR": ""}, True), ({"FNL_STATE_DIR": "/x"}, True),
                         ({"FNL_METRICS": "on", "FNL_STATE_DIR": ""}, True)):
            with self.subTest(env=env):
                self.assertEqual(m.command_writes_off(env), off)

    def unsafe_targets(self, path):
        """Yield (name, make) for each month file record_command must leave unwritten."""
        outside = Path(self.tmp.name) / "outside"

        def symlink():
            outside.write_bytes(b"")
            path.symlink_to(outside)

        def fifo():
            os.mkfifo(path, 0o600)

        def hard_link():
            outside.write_bytes(b"")
            outside.chmod(0o600)
            os.link(outside, path)

        def mode(bits):
            def make():
                path.write_bytes(b"")
                path.chmod(bits)
            return make

        return (("symlink", symlink), ("fifo", fifo), ("hard link", hard_link),
                ("0644", mode(0o644)), ("0400", mode(0o400)))

    def clear(self, path):
        outside = Path(self.tmp.name) / "outside"
        for item in (path, outside):
            if item.is_symlink() or item.exists():
                item.chmod(0o600) if item.is_file() and not item.is_symlink() else None
                item.unlink()

    def test_an_unsafe_month_file_is_left_unwritten_promptly(self):
        path = self.canonical_store()
        for name, make in self.unsafe_targets(path):
            with self.subTest(target=name):
                make()
                started = time.monotonic()
                self.assertFalse(self.command("merge", self.repo, {"pr": 31, "via": "owner"}))
                self.gate()
                self.assertLess(time.monotonic() - started, 2)
                if not stat.S_ISFIFO(path.lstat().st_mode):
                    self.assertEqual(path.read_bytes() if not path.is_symlink() else
                                     (Path(self.tmp.name) / "outside").read_bytes(), b"")
                self.assertFalse((self.dir / "errors.count").exists())
                self.assertFalse((self.dir / "errors.last").exists())
                self.clear(path)

    def test_a_month_file_of_another_owner_is_left_unwritten(self):
        if os.geteuid() != 0:
            self.skipTest("needs root to create a file of another owner")
        path = self.canonical_store()
        path.write_bytes(b"")
        path.chmod(0o600)
        os.chown(path, 1, 1)
        self.assertFalse(self.command("merge", self.repo, {"pr": 31, "via": "owner"}))
        self.assertEqual(path.read_bytes(), b"")

    def test_an_unsafe_target_never_changes_a_commands_output_or_exit(self):
        path = self.canonical_store()
        stub = Path(self.tmp.name) / "stub.py"
        stub.write_text("import sys\nsys.path.insert(0, %r)\nimport fnl_metrics\n"
                        "from datetime import datetime, timezone\n"
                        "fnl_metrics.now = lambda: datetime(2026, 12, 1, tzinfo=timezone.utc)\n"
                        "fnl_metrics.record_command('merge', %r, pr=31, via='owner')\n"
                        "print('stub done')\nsys.exit(3)\n" % (str(ROOT / "scripts"), str(self.repo)))
        env = {k: v for k, v in os.environ.items() if k not in ("FNL_STATE_DIR", "FNL_METRICS")}
        for name, make in (("safe", lambda: None), *self.unsafe_targets(path)):
            with self.subTest(target=name):
                make()
                result = subprocess.run([sys.executable, "-I", str(stub)], capture_output=True, text=True,
                                        env=env, timeout=20)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (3, "stub done\n", ""))
                self.clear(path)

    def ticket_folder(self, mode=0o700):
        folder = self.home / ".finolabs/vibecode/heavy-waiting"
        folder.mkdir(parents=True)
        folder.chmod(mode)
        return folder

    def ticket(self, folder, name, data=b"", mode=0o600):
        path = folder / name
        path.write_bytes(data)
        path.chmod(mode)
        return path

    def test_purge_tickets_removes_tickets_and_leaves_everything_else(self):
        folder = self.ticket_folder()
        self.ticket(folder, str(os.getpid()))
        self.ticket(folder, "4194304")
        kept = [self.ticket(folder, "notes"), self.ticket(folder, "123\n"), self.ticket(folder, "222", b"x"),
                self.ticket(folder, "333", mode=0o644), self.ticket(folder, "4194305"), self.ticket(folder, "0123")]
        (folder / "444").symlink_to(self.ticket(Path(self.tmp.name), "target"))
        kept.append(folder / "444")
        self.assertEqual(m.purge_tickets(), (2, True))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(p.name for p in kept))
        self.assertTrue((Path(self.tmp.name) / "target").exists())
        for path in kept:
            path.unlink()
        self.ticket(folder, "77")
        self.assertEqual(m.purge_tickets(), (1, True))
        self.assertFalse(folder.exists())

    def test_purge_tickets_with_no_folder_is_complete_and_creates_nothing(self):
        self.assertEqual(m.purge_tickets(), (0, True))
        self.assertFalse((self.home / ".finolabs/vibecode/heavy-waiting").exists())

    def test_purge_tickets_refuses_a_symlinked_or_unsafe_folder(self):
        real = Path(self.tmp.name) / "real"
        real.mkdir(mode=0o700)
        self.ticket(real, "77")
        (self.home / ".finolabs/vibecode").mkdir(parents=True)
        (self.home / ".finolabs/vibecode/heavy-waiting").symlink_to(real)
        self.assertEqual(m.purge_tickets(), (0, False))
        self.assertTrue((real / "77").exists())
        (self.home / ".finolabs/vibecode/heavy-waiting").unlink()
        folder = self.ticket_folder(0o755)
        self.ticket(folder, "77")
        self.assertEqual(m.purge_tickets(), (0, False))
        self.assertTrue((folder / "77").exists())

    def test_purge_tickets_walks_past_ineligible_entries_within_its_bound(self):
        folder = self.ticket_folder()
        for index in range(250):
            self.ticket(folder, "x%d" % index)
        self.ticket(folder, "77")
        self.assertEqual(m.purge_tickets(), (1, True))
        self.assertFalse((folder / "77").exists())

    def test_purge_tickets_reports_an_incomplete_walk_and_a_rerun_finishes(self):
        folder = self.ticket_folder()
        self.ticket(folder, "notes")
        self.ticket(folder, "77")
        self.ticket(folder, "78")
        with mock.patch.object(m, "TICKET_PURGE_BOUND", 2):
            removed, complete = m.purge_tickets()
            self.assertFalse(complete)
            self.assertGreaterEqual(removed, 1)
            self.assertTrue(set(p.name for p in folder.iterdir()) & {"77", "78"})
            self.assertEqual(m.purge_tickets()[1], True)
        self.assertEqual([p.name for p in folder.iterdir()], ["notes"])

    def test_a_ticket_replaced_before_unlink_is_left_and_the_purge_is_incomplete(self):
        folder = self.ticket_folder()
        self.ticket(folder, "77")
        real = os.stat
        calls = []

        def swapped(name, *args, **kwargs):
            info = real(name, *args, **kwargs)
            if name == "77" and kwargs.get("dir_fd") is not None:
                calls.append(1)
                if len(calls) == 2:  # the recheck sees another inode
                    return os.stat_result((info.st_mode, info.st_ino + 1, *tuple(info)[2:]))
            return info

        with mock.patch.object(m.os, "stat", side_effect=swapped):
            self.assertEqual(m.purge_tickets(), (0, False))
        self.assertTrue((folder / "77").exists())

    def test_purge_test_runs_removes_batches_and_baselines_and_never_follows_a_link(self):
        self.assertEqual(m.purge_test_runs(), (0, True))
        state = self.home / ".finolabs/vibecode/state"
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "keep").write_text("x")
        batch = state / "test-batches" / "abcd1234" / "20261211T000000Z-000000"
        batch.mkdir(parents=True, mode=0o700)
        (batch / "0.out").write_text("x")
        (batch / "link").symlink_to(outside)
        self.assertEqual(m.purge_test_runs(), (2, True))
        self.assertFalse((state / "test-batches").exists())
        self.assertTrue((outside / "keep").exists())
        (state / "test-baselines").symlink_to(outside)
        self.assertEqual(m.purge_test_runs(), (0, False))
        self.assertTrue((outside / "keep").exists())

    def test_purge_store_still_deletes_events_when_the_ticket_folder_is_refused(self):
        self.consent()
        self.record()
        self.ticket(self.ticket_folder(0o755), "77")
        self.assertEqual(m.purge_tickets(), (0, False))
        self.assertEqual(m.purge_store(), 1)
        self.assertEqual(m.read_events(), ([], 0))

    def split_store(self):
        """Events in the canonical folder and in an override folder; returns the override."""
        path = self.canonical_store()
        path.write_text("{}\n")
        path.chmod(0o600)
        override = Path(self.tmp.name) / "override"
        override.mkdir(mode=0o700)
        os.environ["FNL_STATE_DIR"] = str(override)
        return override

    def test_canonical_extra_names_the_canonical_folder_only_when_the_store_is_split(self):
        os.environ.pop("FNL_STATE_DIR")
        self.assertIsNone(m.canonical_extra())
        self.assertFalse(self.dir.exists())  # creates nothing
        self.consent()
        self.assertIsNone(m.canonical_extra())
        os.environ["FNL_STATE_DIR"] = str(self.dir)
        self.assertIsNone(m.canonical_extra())
        link = Path(self.tmp.name) / "link"
        link.symlink_to(self.dir.parent)
        os.environ["FNL_STATE_DIR"] = str(link / "state")
        self.assertIsNone(m.canonical_extra())
        self.split_store()
        self.assertEqual(m.canonical_extra(), self.dir)

    def old_months(self, folder):
        old = folder / "events-2026-01.jsonl"
        old.write_text("{}\n")
        cut = folder / "events-2026-11.jsonl"
        cut.write_text('{"ts": "2026-11-01T00:00:00.000+00:00"}\n{"ts": "2026-11-30T00:00:00.000+00:00"}\n')
        return old, cut

    def test_prune_with_an_override_also_trims_the_canonical_folder(self):
        override = self.split_store()
        for folder in (self.dir, override):
            old, cut = self.old_months(folder)
        self.assertIsNone(m.prune(30, at=self.LATER))
        for folder in (self.dir, override):
            with self.subTest(folder=folder.name):
                self.assertFalse((folder / "events-2026-01.jsonl").exists())
                self.assertEqual(len((folder / "events-2026-11.jsonl").read_text().splitlines()), 1)

    def test_the_canonical_prune_stays_on_the_folder_it_opened(self):
        self.split_store()
        self.old_months(self.dir)
        decoy = Path(self.tmp.name) / "decoy"
        decoy.mkdir()
        self.old_months(decoy)
        with m.dr.data_folder("state") as folder:
            moved = self.dir.with_name("moved")
            self.dir.rename(moved)
            self.dir.symlink_to(decoy)  # the path now names another folder; the descriptor does not
            m._prune_event_files(folder, self.LATER - timedelta(days=30),
                                 (self.LATER - timedelta(days=30)).isoformat(timespec="milliseconds"))
        self.assertFalse((moved / "events-2026-01.jsonl").exists())
        self.assertEqual(len((moved / "events-2026-11.jsonl").read_text().splitlines()), 1)
        self.assertTrue((decoy / "events-2026-01.jsonl").exists())
        self.assertEqual(len((decoy / "events-2026-11.jsonl").read_text().splitlines()), 2)

    def test_the_canonical_prune_never_follows_an_event_named_link(self):
        self.split_store()
        outside = Path(self.tmp.name) / "outside"
        outside.write_text('{"ts": "2026-11-01T00:00:00.000+00:00"}\n')
        for name in ("events-2026-01.jsonl", "events-2026-11.jsonl"):
            (self.dir / name).symlink_to(outside)
        m.prune(30, at=self.LATER)
        self.assertEqual(outside.read_text(), '{"ts": "2026-11-01T00:00:00.000+00:00"}\n')
        self.assertTrue((self.dir / "events-2026-01.jsonl").is_symlink())

    def test_purge_store_refuses_a_symlinked_canonical_folder_with_no_override(self):
        os.environ.pop("FNL_STATE_DIR")
        real = Path(self.tmp.name) / "real-state"
        (real / "markers").mkdir(parents=True, mode=0o700)
        for name in ("events-2026-11.jsonl", "errors.count", "markers/sess-1"):
            (real / name).write_text("x")
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        self.dir.symlink_to(real)
        alias = Path(self.tmp.name) / "alias"
        alias.symlink_to(self.dir.parent)
        for override in (None, str(alias / "state")):  # the canonical path, and the same link spelled another way
            with self.subTest(override=override):
                if override:
                    os.environ["FNL_STATE_DIR"] = override
                self.assertEqual(m._store_state(), "same")
                self.assertEqual(m.purge_canonical(), (0, True))
                with self.assertRaises(ValueError):
                    m.purge_store()
                m.prune(30, at=datetime(2027, 6, 1, tzinfo=timezone.utc))
                self.assertEqual(sorted(p.name for p in real.iterdir()), ["errors.count", "events-2026-11.jsonl", "markers"])
                self.assertTrue((real / "markers/sess-1").exists())

    def test_an_override_link_to_a_refused_canonical_store_touches_nothing(self):
        real = Path(self.tmp.name) / "real-state"
        (real / "markers").mkdir(parents=True, mode=0o700)
        for name in ("events-2026-01.jsonl", "errors.count", "markers/sess-1"):
            (real / name).write_text("x")
            os.utime(real / name, (0, 0))
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        self.dir.symlink_to(real)  # the canonical store is a link, so it is refused
        other = Path(self.tmp.name) / "other-link"
        other.symlink_to(real)  # a distinct link: the no-follow identities differ
        os.environ["FNL_STATE_DIR"] = str(other)
        self.assertEqual(m._store_state(), "other")
        with self.assertRaises(ValueError):  # refused, never followed
            m.prune(30, at=datetime(2027, 6, 1, tzinfo=timezone.utc))
        with self.assertRaises(ValueError):  # refused, so the purge reports itself incomplete
            m.purge_store()
        self.assertEqual(sorted(p.name for p in real.iterdir()), ["errors.count", "events-2026-01.jsonl", "markers"])
        self.assertTrue((real / "markers/sess-1").exists())

    def test_prune_runs_one_pass_for_one_store(self):
        self.consent()
        with mock.patch.object(m, "_prune_event_files") as extra:
            m.prune(30, at=self.AT)
        extra.assert_called_once()  # the active canonical store, through its descriptor

    def test_prune_of_the_active_canonical_store_never_descends_a_linked_markers_folder(self):
        os.environ.pop("FNL_STATE_DIR")
        self.consent()
        old, cut = self.old_months(self.dir)
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "sess-1").write_text("")
        os.utime(outside / "sess-1", (0, 0))
        (self.dir / "markers").symlink_to(outside)
        m.prune(30, at=self.LATER)
        self.assertFalse(old.exists())
        self.assertEqual(len(cut.read_text().splitlines()), 1)
        self.assertTrue((outside / "sess-1").exists())

    def test_prune_of_the_active_canonical_store_drops_stale_markers_only(self):
        os.environ.pop("FNL_STATE_DIR")
        self.consent()
        (self.dir / "markers").mkdir(mode=0o700)
        for name in ("stale", "fresh"):
            (self.dir / "markers" / name).write_text("")
        os.utime(self.dir / "markers" / "stale", (0, 0))
        os.utime(self.dir / "markers" / "fresh", (self.LATER.timestamp(),) * 2)
        m.prune(30, at=self.LATER)
        self.assertEqual([p.name for p in (self.dir / "markers").iterdir()], ["fresh"])

    def test_a_failing_canonical_pass_leaves_the_override_pass_in_place(self):
        override = self.split_store()
        self.old_months(override)
        real, calls = m._prune_event_files, []
        def canonical_fails(*args):  # the canonical pass runs first; only it fails, the override pass is real
            calls.append(args)
            if len(calls) == 1:
                raise PermissionError
            return real(*args)
        with mock.patch.object(m, "_prune_event_files", side_effect=canonical_fails):
            m.prune(30, at=self.LATER)
        self.assertEqual(len(calls), 2)
        self.assertFalse((override / "events-2026-01.jsonl").exists())
        self.assertEqual(len((override / "events-2026-11.jsonl").read_text().splitlines()), 1)

    def test_an_unreadable_override_still_lets_the_canonical_pass_run_first(self):
        self.split_store()
        self.old_months(self.dir)
        with mock.patch.object(m, "_open_store", side_effect=PermissionError), self.assertRaises(PermissionError):
            m.prune(30, at=self.LATER)
        self.assertFalse((self.dir / "events-2026-01.jsonl").exists())

    def test_purge_canonical_removes_only_the_purge_set_from_a_split_store(self):
        self.split_store()
        for name in ("errors.count", "errors.last", "data.js", "dashboard.html", "dashboard.js", "projects.json", "other"):
            (self.dir / name).write_text("x")
        (self.dir / "markers").mkdir(mode=0o700)
        (self.dir / "markers" / "sess-1").write_text("")
        self.assertEqual(m.purge_canonical(), (7, True))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         ["consent.json", "markers", "other", "projects.json"])
        self.assertEqual(list((self.dir / "markers").iterdir()), [])

    def test_purge_canonical_does_nothing_for_one_store(self):
        self.consent()
        self.record()
        self.assertEqual(m.purge_canonical(), (0, True))
        self.assertTrue(list(self.dir.glob("events-*.jsonl")))

    def test_an_unwritable_state_dir_never_raises(self):
        self.consent()
        self.dir.chmod(0o500)
        self.addCleanup(self.dir.chmod, 0o700)
        self.assertTrue(m.enabled())
        self.assertFalse(m.record("skill", SID, self.repo, name="fnl-x"))
        m.bump_errors()
        self.assertEqual(list(self.dir.glob("events-*")), [])

    def home_env(self, **extra):
        home = (Path(self.tmp.name) / "home").resolve()
        home.mkdir(exist_ok=True)
        account(self, home)
        env = {"HOME": str(home), **extra}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("FNL_STATE_DIR", None)
        if "XDG_STATE_HOME" not in extra:
            os.environ.pop("XDG_STATE_HOME", None)
        return home

    def test_the_default_state_folder_is_under_the_finolabs_home(self):
        home = self.home_env()
        self.assertEqual(m.state_dir(), home / ".finolabs/vibecode/state")

    def test_a_relative_override_or_relative_xdg_state_home_is_ignored(self):
        home = self.home_env(FNL_STATE_DIR=".fnl", XDG_STATE_HOME="rel")
        self.assertEqual(m.state_dir(), home / ".finolabs/vibecode/state")

    def test_a_machine_with_only_the_older_state_folder_keeps_using_it_and_the_new_one_wins_once_it_exists(self):
        home = self.home_env(XDG_STATE_HOME=str(Path(self.tmp.name) / "xdg"))
        old = Path(self.tmp.name) / "xdg" / "finolabs-vibecode"
        old.mkdir(parents=True)
        self.assertEqual(m.state_dir(), old)
        (home / ".finolabs/vibecode/state").mkdir(parents=True)
        self.assertEqual(m.state_dir(), home / ".finolabs/vibecode/state")

    def test_folders_made_for_the_state_are_private_including_the_finolabs_home(self):
        home = self.home_env()
        m.ensure_dir(m.state_dir())
        for folder in (home / ".finolabs", home / ".finolabs/vibecode", home / ".finolabs/vibecode/state"):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700, folder)

    def test_a_failed_write_keeps_the_error_class_but_never_its_message(self):
        self.consent()
        m.bump_errors(ValueError("secret text in /var/private/note"))
        self.assertEqual(m.errors_count(), 1)
        last = m.errors_last()
        self.assertTrue(last.endswith(" ValueError"), last)
        self.assertNotIn("secret", (self.dir / "errors.last").read_text())
        m.purge_store()
        self.assertIsNone(m.errors_last())
        self.assertEqual(m.errors_count(), 0)

    def test_a_record_that_fails_leaves_its_class_in_errors_last(self):
        self.consent()
        self.assertFalse(m.record("skill", SID, self.repo, name="not-an-fnl-name"))
        self.assertIn("ValueError", m.errors_last())

    def test_a_commondir_that_is_a_pipe_does_not_hang_the_lookup(self):
        folder = Path(self.tmp.name) / "tree"
        gitdir = Path(self.tmp.name) / "gitdir"
        folder.mkdir()
        gitdir.mkdir()
        os.mkfifo(gitdir / "commondir")
        (folder / ".git").write_text("gitdir: %s\n" % gitdir)
        self.assertEqual(m.repo_root(folder), folder.resolve())

    def test_nothing_is_created_when_metrics_are_off_or_not_consented(self):
        m.bump_errors()
        self.assertFalse(self.dir.exists())
        self.consent()
        shutil_rmtree = __import__("shutil").rmtree
        shutil_rmtree(self.dir)
        with mock.patch.dict(os.environ, {"FNL_METRICS": "off"}):
            m.bump_errors()
        self.assertFalse(self.dir.exists())

    def test_the_error_counter_counts_by_appending(self):
        self.consent()
        for _ in range(3):
            m.bump_errors()
        self.assertEqual(m.errors_count(), 3)

    def test_a_symlinked_markers_folder_is_refused_and_never_followed(self):
        self.consent()
        victim = Path(self.tmp.name) / "victim"
        victim.mkdir()
        old = victim / "old.txt"
        old.write_text("keep me")
        os.utime(old, (0, 0))
        (self.dir / "markers").symlink_to(victim)
        with self.assertRaises(ValueError):
            m.first_edit(SID)
        m.prune(30)
        with self.assertRaises(ValueError):  # refused, so the purge reports itself incomplete
            m.purge_store()
        self.assertTrue(old.exists())
        self.assertEqual(sorted(p.name for p in victim.iterdir()), ["old.txt"])

    def test_prune_trims_old_lines_inside_the_month_the_cutoff_cuts_through(self):
        self.consent(30)
        keep, drop = "2026-10-31T12:00:00.000+00:00", "2026-10-01T12:00:00.000+00:00"
        line = '{"ts":"%s","sid":"s","repo":"aaaaaaaa","event":"commit"}\n'
        (self.dir / "events-2026-10.jsonl").write_text(line % drop + line % keep)
        m.prune(30, at=datetime(2026, 11, 30, tzinfo=timezone.utc))
        text = (self.dir / "events-2026-10.jsonl").read_text()
        self.assertIn(keep, text)
        self.assertNotIn(drop, text)

    def test_a_linked_worktree_has_the_same_repository_code_as_its_main_checkout(self):
        main = Path(self.tmp.name) / "main"
        (main / ".git" / "worktrees" / "wt1").mkdir(parents=True)
        (main / ".git" / "worktrees" / "wt1" / "commondir").write_text("../..\n")
        tree = Path(self.tmp.name) / "wt1"
        tree.mkdir()
        (tree / ".git").write_text("gitdir: %s\n" % (main / ".git" / "worktrees" / "wt1"))
        nested = tree / "nested"
        nested.mkdir()
        self.assertEqual(m.repo_code(tree), m.repo_code(main))
        self.assertEqual(m.repo_code(nested), m.repo_code(main))

    def test_first_edit_is_true_once_per_session(self):
        self.assertTrue(m.first_edit(SID))
        self.assertFalse(m.first_edit(SID))
        self.assertTrue(m.first_edit("sess-2"))

    def test_the_repository_code_follows_the_git_root_not_the_subfolder(self):
        sub = self.repo / "a" / "b"
        sub.mkdir(parents=True)
        self.assertEqual(m.repo_code(self.repo), m.repo_code(sub))
        other = Path(self.tmp.name) / "other"
        (other / ".git").mkdir(parents=True)
        self.assertNotEqual(m.repo_code(self.repo), m.repo_code(other))

    def test_invalid_consent_is_ignored(self):
        self.dir.mkdir(parents=True)
        for text in ('{"date": "2026-11-03", "retention_days": 7}', "not json", "[]"):
            (self.dir / "consent.json").write_text(text)
            self.assertIsNone(m.read_consent())
        with self.assertRaises(ValueError):
            m.write_consent(7)

    def test_prune_drops_months_past_retention_and_old_markers(self):
        self.consent(30)
        for name in ("events-2026-07.jsonl", "events-2026-10.jsonl", "events-2026-11.jsonl", "notes.txt"):
            (self.dir / name).write_text("{}\n")
        m.first_edit("old")
        marker = self.dir / "markers" / "old"
        os.utime(marker, (0, 0))
        m.first_edit("fresh")
        m.prune(30, at=datetime(2026, 11, 3, tzinfo=timezone.utc))
        left = sorted(p.name for p in self.dir.iterdir() if p.is_file())
        self.assertEqual(left, ["consent.json", "events-2026-10.jsonl", "events-2026-11.jsonl", "notes.txt"])
        self.assertEqual(sorted(p.name for p in (self.dir / "markers").iterdir()), ["fresh"])

    def test_read_events_skips_bad_lines(self):
        self.consent()
        self.record()
        with open(next(self.dir.glob("events-*.jsonl")), "a") as handle:
            handle.write("garbage\n{\"event\": \"unknown\"}\n")
        events, skipped = m.read_events()
        self.assertEqual((len(events), skipped), (1, 2))

    def test_a_tampered_line_is_not_read_back(self):
        self.consent()
        self.record()
        good = json.loads(next(self.dir.glob("events-*.jsonl")).read_text().splitlines()[0])
        tampered = [{**good, "name": "</script><img src=x>"}, {**good, "extra": "x"}, {**good, "sid": "../x"},
                    {**good, "ts": "yesterday"}, {k: v for k, v in good.items() if k != "repo"}]
        with open(next(self.dir.glob("events-*.jsonl")), "a") as handle:
            handle.write("".join(json.dumps(line) + "\n" for line in tampered))
        events, skipped = m.read_events()
        self.assertEqual((len(events), skipped), (1, len(tampered)))

    def test_purge_removes_the_store_but_keeps_consent(self):
        self.consent()
        self.record()
        m.first_edit(SID)
        m.bump_errors()
        self.assertEqual(m.purge_store(), 3)
        self.assertIsNotNone(m.read_consent())
        self.assertEqual(m.read_events(), ([], 0))

    def test_a_damaged_or_oddly_named_event_file_does_not_stop_the_pruning(self):
        self.consent(30)
        (self.dir / "events-2026-10.jsonl").write_bytes(b"\xff\xfe not utf8\n")
        for name in ("events-2026-13.jsonl", "events-0000-01.jsonl", "events-2026-06.jsonl"):
            (self.dir / name).write_text("{}\n")
        m.first_edit("old")
        os.utime(self.dir / "markers" / "old", (0, 0))
        m.prune(30, at=datetime(2026, 11, 3, tzinfo=timezone.utc))
        self.assertFalse((self.dir / "events-2026-06.jsonl").exists())
        self.assertFalse((self.dir / "markers" / "old").exists())
        self.assertEqual(m.read_events()[0], [])

    def test_an_impossible_date_or_a_trailing_newline_is_not_valid(self):
        self.consent()
        self.record()
        good = json.loads(next(self.dir.glob("events-*.jsonl")).read_text().splitlines()[0])
        self.assertTrue(m.valid_event(good))
        self.assertFalse(m.valid_event({**good, "ts": "2026-13-45T00:00:00.000+00:00"}))
        self.assertFalse(m.valid_event({**good, "ts": "2026-11-03T00:00:00Z"}))
        self.assertFalse(m.valid_id("abc\n"))
        self.assertIsNone(m.NAME.match("fnl-x\n"))
        self.assertFalse(m.valid_event({**good, "sid": "s1\n"}))

    def test_two_threads_creating_the_same_folder_both_succeed(self):
        import threading
        target = self.dir / "a" / "b"
        gate, errors = threading.Barrier(8), []

        def make():
            gate.wait()
            try:
                m.ensure_dir(target)
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=make) for _ in range(8)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual(errors, [])
        self.assertTrue(target.is_dir())

    def test_judge_privacy_and_spec_pin_the_exact_field_list(self):
        expected = {"site", "grader", "result", "followed"}
        for path in ("PRIVACY.md", "docs/specs/usage-metrics.md"):
            text = (ROOT / path).read_text()
            fields = re.search(r"Judge receipts hold only (.*?);", text).group(1)
            self.assertEqual(set(re.findall(r"`([^`]+)`", fields)), expected)
            self.assertIn("never hold a question, an answer, a cost, a file name or a path", text)
        spec = (ROOT / "docs/specs/usage-metrics.md").read_text()
        row = next(line for line in spec.splitlines() if line.startswith("| `judge` |"))
        self.assertEqual(set(re.findall(r"`([^`]+)` \(", row.split("|")[2])), expected)
        self.assertEqual(set(m.SCHEMA["judge"]), expected)

    def test_relay_families_equal_the_review_families(self):
        spec = importlib.util.spec_from_file_location("review_config_for_families", ROOT / "scripts/review_config.py")
        config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(config)
        self.assertEqual(m.FAMILIES, config.FAMILIES)

    def test_relay_privacy_and_spec_pin_the_exact_field_list_and_pairs(self):
        expected = {"reviewer", "kind", "by", "authority"}
        for path in ("PRIVACY.md", "docs/specs/usage-metrics.md"):
            fields = re.search(r"Relay receipts hold only (.*?);", (ROOT / path).read_text()).group(1)
            self.assertEqual(set(re.findall(r"`([^`]+)`", fields)), expected)
        row = next(line for line in (ROOT / "docs/specs/usage-metrics.md").read_text().splitlines()
                   if line.startswith("| `relay` |"))
        self.assertEqual(set(re.findall(r"`([^`]+)` \(", row.split("|")[2])), expected)
        self.assertEqual(set(m.SCHEMA["relay"]), expected)
        good = dict(reviewer="codex", kind="code", by="claude", authority="standing-code")
        self.assertEqual(m.build_event("relay", "s1", "0" * 8, good)["authority"], "standing-code")
        for bad in (dict(good, by="codex"), dict(good, kind="security"), dict(good, authority="lease-security"),
                    dict(good, authority="owner"), dict(good, reviewer="gpt"), dict(good, pr=31)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                m.build_event("relay", "s1", "0" * 8, bad)
        self.assertTrue(m.build_event("relay", "s1", "0" * 8, dict(good, kind="security", authority="owner-pr")))

    def test_metrics_copy_list_covers_all_copies_and_ci(self):
        self.assertEqual(set(COPIES), set(ROOT.glob("skills/*/scripts/fnl_metrics.py")))
        ci = (ROOT / ".github/workflows/validate.yml").read_text()
        for path in [CORE, *COPIES]:
            self.assertIn(str(path.relative_to(ROOT)), ci)

    def test_shared_copies_equal_their_source(self):
        groups = [
            (CORE, COPIES),
            (ROOT / "skills/help/references/plain-language.md",
             [ROOT / "skills/setup/references/plain-language.md"]),
        ]
        for source, copies in groups:
            for copy in copies:
                with self.subTest(copy=str(copy.relative_to(ROOT))):
                    self.assertTrue(copy.exists(), "missing copy")
                    self.assertEqual(copy.read_bytes(), source.read_bytes())

    def test_update_check_copy_equals_core(self):
        self.assertEqual((ROOT / "scripts/update_check.py").read_bytes(),
                         (ROOT / "skills/update/scripts/update_check.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
