"""Tests for skills/review-gate/scripts/merge_check.py: the same-family fallback."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.data_root_fixture import account
from tests.merge_check_fixture import (
    RECORDED_FALLBACK, ROUTED, SCRIPT, WRITERS, comment, ev, fam, marker, mc, out_from, pr, recorded)


class SameFamilyFallbackTest(unittest.TestCase):
    """docs/specs/afk-per-project.md D: outside a lease, with the recorded same-family security fallback, same-family
    markers count only with every condition (the strict lease that also ran them was removed in 0.3.3,
    docs/specs/afk-one-mode.md)."""
    FAMILIES = fam("claude", posted={"claude"})
    LINE = "Reviewer: claude (same family as the author; no other family reachable)"

    def setUp(self):
        from datetime import datetime, timedelta, timezone
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        account(self, Path(home.name))  # never this machine's own decision matrix or settings
        sys.path.insert(0, str(SCRIPT.parent))
        import away_lease
        import quota_probe
        import review_config
        now = datetime.now(timezone.utc)
        iso = lambda delta: (now + delta).isoformat(timespec="seconds")
        self.out = [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: 2% remaining, resets {iso(timedelta(days=1))}",
                    f"Quota agy: rate-limit marker {iso(timedelta(minutes=-5))}; out of quota until {iso(timedelta(hours=1))} (advisory)"]
        self.iso = iso
        self.quota = list(self.out)
        self.lease = patch.object(away_lease, "covered_lease", return_value=None)
        self.present = patch.object(review_config, "present_families", return_value={"claude", "codex", "antigravity"})
        self.host = patch.object(review_config, "host_text", return_value=RECORDED_FALLBACK)
        self.real_status_lines = quota_probe.status_lines
        self.status = patch.object(quota_probe, "status_lines", side_effect=lambda strict=False: self.out)
        self.installs = {agent: {"configs": {"default": None}} for agent in ("agy", "claude", "codex")}
        self.real_config = quota_probe.canonical_config
        self.config = patch.object(quota_probe, "canonical_config", side_effect=lambda **kw: self.installs)
        self.real_live_evidence = quota_probe.live_evidence
        self.evidence = patch.object(quota_probe, "live_evidence", side_effect=lambda current=None: ev(
            self.out, None, {agent: set(entry["configs"]) for agent, entry in
                             quota_probe.canonical_config(inventory=True, strict=True).items()}))
        for p in (self.lease, self.present, self.host, self.status, self.config, self.evidence):
            p.start()
            self.addCleanup(p.stop)
        self.files = [{"filename": "docs/notes.md"}]

    def data(self, second=None, trigger="none"):
        second = self.LINE + " relayed by the coordinator" if second is None else second
        return pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                            comment(marker("security", "APPROVE") + "\n" + second)],
                  body=f"Summary\n<!-- fnl-router depth=NORMAL trigger={trigger} -->\n")

    def evaluate(self, data=None, family="claude", families=None):
        # By default every marker was recorded by its own dispatch of the family and model it names.
        data = data or self.data()
        families = families or {**self.FAMILIES, "reviews": recorded(data)}
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=True,
                           families=families, fallback_family=family, changed_files=lambda: self.files)

    def test_all_five_conditions_pass(self):
        ok, lines = self.evaluate()
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security fallback: "
                      "no other family reachable (antigravity, codex)", lines)
        self.assertTrue(mc.evaluate(self.data(self.LINE), lambda who: who in WRITERS, adopted=False, independent=True,
                                    families=self.FAMILIES, fallback_family="claude", changed_files=lambda: self.files)[0])

    def test_each_failed_condition_blocks(self):
        import away_lease
        import review_config
        with patch.object(review_config, "host_text", return_value="synthetic"):
            self.assertFalse(self.evaluate()[0])  # no recorded fallback
        with patch.object(away_lease, "covered_lease", side_effect=OSError):
            self.assertFalse(self.evaluate()[0])
        self.assertFalse(self.evaluate(family="codex")[0])  # not the author's family
        for name in ("skills/delegate/scripts/afk.py", "skills/x/SKILL.md", "CLAUDE.md", "sub/AGENTS.md",
                     "skills/review-gate/scripts/Merge_Check.py"):
            with self.subTest(name=name):
                self.files = [{"filename": "docs/notes.md"}, {"filename": name}]
                self.assertFalse(self.evaluate()[0])
        self.files = [{"filename": "docs/new.md", "previous_filename": "CLAUDE.md"}]
        self.assertFalse(self.evaluate()[0])
        self.files = [{"filename": "docs/notes.md"}]
        for second in ("", "Reviewer: claude", "Reviewer: codex (same family as the author; no other family reachable)",
                       self.LINE + "x", "x " + self.LINE):
            with self.subTest(second=second):
                self.assertFalse(self.evaluate(self.data(second))[0])

    def models(self, *reviews):
        """Code and security markers per (model, verdict, time); a None model leaves the model out of the line."""
        comments = []
        for model, verdict, at in reviews:
            second = self.LINE + (f" model={model}" if model else "") + " relayed by the coordinator"
            for kind in ("code", "security"):
                comments.append(comment(marker(kind, verdict) + "\n" + second, at=at))
        return pr(comments=comments, body="Summary\n<!-- fnl-router depth=NORMAL trigger=none -->\n")

    def test_instruction_paths_the_review_floor_classes_need_two_models(self):
        # Round-4 review of PR 418: the two-model rule reads the review floor's instruction classifier, rename
        # sources included.
        first = "2026-11-02T01:00:00Z"
        one = self.models(("opus-5", "APPROVE", first))
        two = self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first))
        for listed in ([{"filename": "rules/review.md"}], [{"filename": "agents/helper.md"}],
                       [{"filename": "scripts/AGENTS.md"}], [{"filename": "hooks/sub/CLAUDE.md"}],
                       [{"filename": "rules/scripts/review.md"}], [{"filename": "tests/agents/helper.md"}],
                       [{"filename": "docs/notes.md", "previous_filename": ".claude/agents/helper.md"}]):
            with self.subTest(listed=listed):
                self.files = listed
                self.assertFalse(self.evaluate(one)[0])
                self.assertTrue(self.evaluate(two)[0])

    def test_two_models_need_two_dispatches_of_those_models(self):
        # Round-3 review of PR 418: each model's marker is tied to its own dispatch of that model; one dispatch never
        # backs both models, and a marker its dispatch did not record counts for nothing.
        first = "2026-11-02T01:00:00Z"
        self.files = [{"filename": "CLAUDE.md"}]
        data = self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first))
        ids = [mc.comment_id(c) for c in data["comments"]]  # opus code, opus security, sonnet code, sonnet security
        def run(reviews):
            return self.evaluate(data, families={"authors": ("claude",), "posted": {"claude"}, "reviews": reviews})
        own = {(ids[0], "claude"): ("opus-5", "r1"), (ids[1], "claude"): ("opus-5", "r1"),
               (ids[2], "claude"): ("sonnet-5", "r2"), (ids[3], "claude"): ("sonnet-5", "r2")}
        ok, lines = run(own)
        self.assertTrue(ok, lines)
        shared = {key: (model, "r1") for key, (model, _) in own.items()}
        cases = {"one dispatch for both models": (shared, "share one dispatch"),
                 # A marker its own dispatch does not back is refused before the two-model check (one eligibility
                 # filter, docs/specs/review-rounds.md), so only one model remains.
                 "another model's dispatch": ({**own, (ids[2], "claude"): ("opus-5", "r2")},
                                              "needs approvals from two models"),
                 "an unrecorded marker": ({k: v for k, v in own.items() if k[0] != ids[3]},
                                          "needs approvals from two models"),
                 "a dispatch with no model": ({**own, (ids[2], "claude"): (None, "r2")},
                                              "needs approvals from two models")}
        for case, (reviews, text) in cases.items():
            with self.subTest(case=case):
                ok, lines = run(reviews)
                self.assertFalse(ok)
                self.assertTrue(any(text in line for line in lines), lines)

    def test_an_enforcer_or_instruction_change_needs_two_models_of_each_kind(self):
        # Owner decision 15/11/2026: two different models of the author's family, both APPROVE at the head.
        first, later = "2026-11-02T01:00:00Z", "2026-11-02T02:00:00Z"
        for name in ("skills/delegate/scripts/afk.py", "CLAUDE.md", "skills/x/SKILL.md"):
            with self.subTest(name=name):
                self.files = [{"filename": "docs/notes.md"}, {"filename": name}]
                ok, lines = self.evaluate(self.models(("opus-5", "APPROVE", first), ("Sonnet-5", "APPROVE", first)))
                self.assertTrue(ok, lines)
                self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security "
                              "fallback: no other family reachable (antigravity, codex); two models approved each "
                              "kind", lines)
        cases = {
            "one model only": self.models(("opus-5", "APPROVE", first)),
            "same model twice": self.models(("opus-5", "APPROVE", first), ("OPUS-5", "APPROVE", later)),
            "one of two rework": self.models(("opus-5", "APPROVE", first), ("sonnet-5", "REWORK", later)),
            # The latest marker of the kind is an approval, but the other model's own latest verdict is REWORK.
            "an earlier rework of the other model": self.models(("sonnet-5", "REWORK", first), ("opus-5", "APPROVE", later)),
            "a missing model name": self.models(("opus-5", "APPROVE", first), (None, "APPROVE", later)),
            "the model is not right after the line": pr(comments=[
                comment(marker(kind, "APPROVE") + "\n" + self.LINE + " note model=" + model, at=first)
                for kind in ("code", "security") for model in ("opus-5", "sonnet-5")],
                body="Summary\n<!-- fnl-router depth=NORMAL trigger=none -->\n"),
        }
        for case, data in cases.items():
            with self.subTest(case=case):
                ok, lines = self.evaluate(data)
                self.assertFalse(ok, lines)
        # Two models in one kind only: the other kind still needs its own two.
        data = self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first))
        data["comments"] = [c for c in data["comments"] if "kind=code" in c["body"] or "model=opus-5" in c["body"]]
        self.assertFalse(self.evaluate(data)[0])
        # The out-of-quota evidence still holds.
        self.out = [self.out[1]]
        self.assertFalse(self.evaluate(self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first)))[0])

    def test_fallback_model_reads_only_the_token_after_the_exact_line(self):
        self.assertEqual(mc.fallback_model(self.LINE + " model=Opus-5.5", "claude"), "opus-5.5")
        self.assertEqual(mc.fallback_model(self.LINE + " model=opus-5 note", "claude"), "opus-5")
        for second in (self.LINE, self.LINE + " model=", self.LINE + " model=-x", self.LINE + "model=opus",
                       self.LINE + " model=opus;x", self.LINE.replace("claude", "codex") + " model=opus", None):
            with self.subTest(second=second):
                self.assertIsNone(mc.fallback_model(second, "claude"))

    def test_fallback_evidence_follows_earliest_reset(self):
        from datetime import datetime, timedelta, timezone
        current = datetime.now(timezone.utc)
        # A reading counts only when measured within 15 minutes and not in the future (routing-resolver.md 12).
        for minutes, reset, expected in ((5, -1, set()), (5, 1, {"codex"}), (14, 1, {"codex"}), (20, 1, set()),
                                         (-5, 1, set())):
            line = (f"Quota codex/default: measured {(current - timedelta(minutes=minutes)).isoformat()}; "
                    f"session 5h: 2% remaining, resets {(current + timedelta(hours=reset)).isoformat()}; "
                    f"week weekly: 2% remaining, resets {(current + timedelta(days=1)).isoformat()}")
            self.assertEqual(out_from([line], current, {"codex": {"default"}}), expected)

    def test_claude_session_depletion_requires_live_evidence_for_every_install(self):
        from datetime import datetime, timedelta, timezone
        current = datetime.now(timezone.utc)

        def line(label, minutes, remaining):
            return (f"Quota claude/{label}: measured {(current - timedelta(minutes=minutes)).isoformat()}; "
                    f"session 5h: {remaining}% remaining, resets {(current + timedelta(hours=1)).isoformat()}; "
                    f"week-all weekly: 80% remaining, resets {(current + timedelta(days=1)).isoformat()}")

        default = line("default", 5, 0)
        configured = {"claude": {"default", "alt"}}
        self.assertEqual(out_from([default, line("alt", 5, 0)], current, configured), {"claude"})
        self.assertEqual(out_from([default, line("alt", 5, 50)], current, configured), set())
        self.assertEqual(out_from([default, line("alt", 20, 0)], current, configured), set())
        self.assertEqual(out_from([default], current, configured), set())

    def test_real_status_forms_are_not_out_evidence(self):
        import quota_probe as qp
        from contextlib import nullcontext
        current = qp.timestamp("2026-11-19T08:00:00Z")
        def entry(measured, reset):
            return {"measured": qp.stamp(measured), "source": "claude-usage", "groups": [
                qp.group("week-all", "weekly", .02, qp.stamp(reset))]}
        for kind in ("passed", "future", "no-limits"):
            cache = {"claude": {"work": entry(current, current + qp.timedelta(days=1))}}
            if kind != "no-limits":
                cache["claude"]["default"] = entry(
                    current + qp.timedelta(hours=1) if kind == "future" else current - qp.timedelta(hours=1),
                    current - qp.timedelta(minutes=1) if kind == "passed" else current + qp.timedelta(days=1))
            with self.subTest(kind=kind), patch.object(qp, "now", return_value=current), \
                    patch.object(qp, "state_folder", return_value=nullcontext(None)), \
                    patch.object(qp, "read_cache", return_value=cache), \
                    patch.object(qp, "limit_markers", return_value={}), \
                    patch.object(qp, "weekly_floors", return_value={}), \
                    patch.object(qp, "no_limits", return_value={"default"} if kind == "no-limits" else set()):
                lines = self.real_status_lines()
                joined = "\n".join(lines)
                if kind == "passed":
                    self.assertIn("reset passed at ", joined)
                elif kind == "future":
                    self.assertTrue(any(line.endswith(" (unverified: reset passed or future measurement)") for line in lines))
                else:
                    self.assertIn("Quota claude/default: no plan limits (no reading)", lines)
                self.assertEqual(out_from(lines, current, {"claude": {"default", "work"}}), set())

    def test_far_future_resets_are_not_out_evidence(self):
        from datetime import datetime, timedelta, timezone
        current = datetime.now(timezone.utc)
        line = (f"Quota codex/default: measured {(current - timedelta(days=3)).isoformat()}; "
                f"codex 5h: 2% remaining, resets {(current + timedelta(days=30)).isoformat()}; "
                f"codex weekly: 2% remaining, resets {(current + timedelta(days=300)).isoformat()}")
        self.assertEqual(out_from([line], current, {"codex": {"default"}}), set())

    def test_only_positive_evidence_counts_as_out(self):
        iso = self.iso
        from datetime import timedelta
        for lines in ([],  # no reading
                      [self.out[0]],  # antigravity has no evidence
                      [f"Quota codex/default: measured {iso(timedelta(hours=1))}; week 7d: 2% remaining, resets {iso(timedelta(days=1))}", self.out[1]],
                      [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: 2% remaining, resets {iso(timedelta(hours=-1))}", self.out[1]],
                      [f"Quota agy: rate-limit marker {iso(timedelta(hours=-3))}; out of quota until {iso(timedelta(hours=-1))} (advisory)", self.out[0]],
                      ["Quota: unverified (no reading)."]):
            with self.subTest(lines=[line[:40] for line in lines]):
                self.out = lines
                self.assertFalse(self.evaluate()[0])

    def test_one_spent_window_is_evidence_as_it_is_for_routing(self):
        # AC1 (routing audit HIGH 2): Codex at 5h 79% / weekly 2% is skipped by routing, so the same-family fallback
        # it forces must accept it as out; before 0.3.5 every pool had to be below 10%, a dead end.
        iso = self.iso
        from datetime import timedelta
        sys.path.insert(0, str(SCRIPT.parent))
        import review_route
        self.out = [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; codex 5h: 79% remaining, resets "
                    f"{iso(timedelta(hours=2))}; codex weekly: 2% remaining, resets {iso(timedelta(days=1))}", self.out[1]]
        self.assertIn("codex", review_route.blocked_families(self.out))
        ok, lines = self.evaluate()
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security fallback: "
                      "no other family reachable (antigravity, codex)", lines)

    def test_live_evidence_refuses_every_state_it_cannot_read_as_a_success(self):
        # Owner decision 01/12/2026 (routing-resolver.md 12): only a successful reading within 15 minutes, taken after
        # the config changed, of every recorded install shows a family out; every other state leaves it not out.
        import quota_probe as qp
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        line = (f"Quota codex/default: measured {(current - timedelta(minutes=5)).isoformat()}; codex weekly: "
                f"2% remaining, resets {(current + timedelta(days=1)).isoformat()}")
        evidence = ev([line], current, {"codex": {"default"}})
        self.assertTrue(qp.live_out(evidence, "codex"))
        for error in ("unfinished", "unverified", "timeout", "execution", "prompt"):
            with self.subTest(error=error):
                broken = {**evidence, "backoffs": {"codex": {"default": {"retry_after": "x", "error": error}}}}
                self.assertFalse(qp.live_out(broken, "codex"))
        self.assertFalse(qp.live_out({**evidence, "backoffs": {}}, "codex"))  # no record of a successful reading
        self.assertFalse(qp.live_out({**evidence, "config_changed": current - timedelta(minutes=1)}, "codex"))
        self.assertTrue(qp.live_out({**evidence, "config_changed": current - timedelta(minutes=10)}, "codex"))
        # Round-5 review of PR 418: strictly after the change, and a change time must be known.
        measured = qp.timestamp(evidence["cache"]["codex"]["default"]["measured"])
        self.assertFalse(qp.live_out({**evidence, "config_changed": measured}, "codex"))
        self.assertFalse(qp.live_out({**evidence, "config_changed": None}, "codex"))
        # Round-6 review of PR 418: a family whose live read this request refuses (probe off, unconfirmed or changed
        # program) is not out, whatever earlier success the cache holds; a live marker still is.
        self.assertFalse(qp.live_out({**evidence, "refused": {"codex"}}, "codex"))
        # Round-7 review of PR 418: 90% used parses to 0.09999999999999998 remaining, which is exactly 10%, not out;
        # 90.1% used is out. Codex and Claude shapes.
        for agent, family, pool in (("codex", "codex", "codex"), ("claude", "claude", "week-all")):
            for used, expected in ((90, False), (90.1, True)):
                with self.subTest(family=family, used=used):
                    shaped = {**evidence, "configs": {agent: {"configs": {"default": None}}},
                              "backoffs": {agent: {"default": {"retry_after": "x", "error": ""}}},
                              "cache": {agent: {"default": {**evidence["cache"]["codex"]["default"], "groups": [
                                  {**evidence["cache"]["codex"]["default"]["groups"][0], "name": pool,
                                   "remaining_fraction": qp.remaining(used)}]}}}}
                    self.assertIs(qp.live_out(shaped, family), expected)
                    self.assertEqual(qp.percent_text(qp.remaining(used)), "10%" if used == 90 else "9.9%")
        # Round-8 review of PR 418: a raw fraction just below 10% (an Antigravity reading of 0.099999999) is out;
        # rounding must not lift it to 10.
        self.assertLess(qp.exact_percent(0.099999999), 10)
        self.assertEqual(qp.exact_percent(qp.remaining(90)), 10)
        # Round-9 review of PR 418: no rounding at all; the parsers store 90% used as exactly 0.1, and a raw fraction
        # just below it, however close, is below 10 and out.
        self.assertEqual(qp.remaining(90), 0.1)
        self.assertEqual(qp.remaining(90.1), 0.099)
        self.assertLess(qp.exact_percent(0.0999999999999), 10)
        self.assertLess(qp.exact_percent(0.09999999999999998), 10)
        near = {**evidence, "cache": {"codex": {"default": {**evidence["cache"]["codex"]["default"], "groups": [
            {**evidence["cache"]["codex"]["default"]["groups"][0], "remaining_fraction": 0.099999999}]}}}}
        self.assertTrue(qp.live_out(near, "codex"))
        from contextlib import contextmanager
        @contextmanager
        def no_folder(**kw):
            yield None
        def snapshot(refusal):
            with patch.object(qp, "config", return_value={"codex": {"executable": "/x", "resolved": "/y"}}), \
                    patch.object(qp, "checked_executable", side_effect=refusal), \
                    patch.object(qp, "canonical_config", return_value={"codex": {"configs": {"default": None}}}), \
                    patch.object(qp, "state_folder", no_folder), \
                    patch.object(qp, "read_cache", return_value=evidence["cache"]), \
                    patch.object(qp, "read_json", return_value=evidence["backoffs"]), \
                    patch.object(qp, "limit_markers", return_value={}):
                return self.real_live_evidence(current)
        self.assertEqual(snapshot(qp.ProgramRefused("mode"))["refused"], {"codex"})
        self.assertEqual(snapshot(None)["refused"], set())
        refused = {**snapshot(qp.ProgramRefused("mode")), "config_changed": current - timedelta(hours=1)}
        self.assertFalse(qp.live_out(refused, "codex"))
        self.assertTrue(qp.live_out({**refused, "refused": set()}, "codex"))
        self.assertFalse(qp.live_out(ev([line], current, {"codex": {"default", "work"}}), "codex"))  # one of two
        self.assertFalse(qp.live_out(ev([line], current, {}), "codex"))  # the config records no codex install
        self.assertFalse(qp.live_out(ev([line.replace("2%", "10%")], current, {"codex": {"default"}}), "codex"))
        self.assertTrue(qp.live_out(ev([line.replace("2%", "9.9%")], current, {"codex": {"default"}}), "codex"))
        # The real reader refuses a malformed backoff file instead of reading it as empty.
        from contextlib import contextmanager
        @contextmanager
        def folder(**kw):
            yield None
        def files(folder, name):
            if name == "backoff.json":
                return {"claude": {"default": {"error": "no-limits"}}}
            raise FileNotFoundError(name)
        with patch.object(qp, "state_folder", folder), patch.object(qp, "read_cache", return_value={}), \
                patch.object(qp, "read_json", side_effect=files), self.assertRaises(ValueError):
            self.real_live_evidence(current)

    def test_strict_quota_failures_and_the_shared_inventory(self):
        # Round-3 review of PR 418: unreadable or malformed quota state refuses the fallback even when no other family
        # is present; a live "no plan limits" record wins over a depleted cached reading of the same install; and
        # routing and the merge check expect the same installs of an incomplete config.
        import quota_probe
        import review_config
        import review_route
        from contextlib import contextmanager
        @contextmanager
        def folder(**kw):
            yield None
        with patch.object(quota_probe, "live_evidence", self.real_live_evidence), \
                patch.object(quota_probe, "state_folder", folder), \
                patch.object(quota_probe, "read_cache", side_effect=ValueError("cache shape")), \
                patch.object(review_config, "present_families", return_value={"claude"}):
            ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: fallback evidence cannot be read", lines)
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        spent = (f"Quota claude/default: measured {current.isoformat()}; week-all weekly: 2% remaining, resets "
                 f"{(current + timedelta(days=1)).isoformat()}")
        for lines in ([f"Quota claude/default: no plan limits (no reading)", spent],
                      [spent, f"Quota claude/default: no plan limits (no reading)"]):
            with self.subTest(order=lines[0][:30]):
                self.assertEqual(quota_probe.quota_state(lines, "claude", current=current), "ok")
                self.assertNotIn("claude", out_from(lines, current, {"claude": {"default"}}))
        # One snapshot for both: an unconfirmed Claude install with two labels and one depleted reading is not out.
        expected = {"claude": {"default", "work"}}
        with patch.object(quota_probe, "canonical_config", side_effect=lambda **kw: {
                "claude": {"configs": {"default": None, "work": None}}} if kw.get("inventory") else {}):
            self.assertEqual(quota_probe.configured_labels(), expected)
            self.assertEqual(quota_probe.configured_labels(strict=True), expected)
        self.assertNotIn("claude", review_route.blocked_families([spent], current, expected))
        self.assertNotIn("claude", out_from([spent], current, expected))

    def test_fallback_markers_need_their_posting_record(self):
        # Round-2 review of PR 418: a same-family marker counts only with an accepted, posted review dispatch of that
        # family at the head, outside a lease and under one. `posted_reviewers` reads the head, so a record at another
        # head leaves the family out of the set (tests/test_review_route.py covers that reader).
        for families in (fam("claude"), fam("claude", posted={"codex"})):
            with self.subTest(families=families):
                ok, lines = self.evaluate(families=families)
                self.assertFalse(ok)
                self.assertTrue(any("no accepted claude review dispatch at this head" in line for line in lines), lines)

    def test_a_recorded_fallback_rework_is_retired_by_an_approve_that_rules_on_it(self):
        # Code review B1 of PR 552 round 6: the history walk is the mode-independent filter `post_review.py` applies,
        # so the fixing APPROVE that rules on the fallback REWORK's id counts and one that omits it does not.
        rework = comment(marker("code", "REWORK") + "\n" + self.LINE + "\n<!-- fnl-review-blocking 1 -->\n\n"
                         "### Blocking findings\n- B1: synthetic finding\n", at="2026-11-02T01:00:00Z")
        cid = mc.comment_id(rework)

        def data(rulings):
            approve = marker("code", "APPROVE") + "\n" + self.LINE + "\n"
            if rulings:
                approve += "\n### Earlier findings\n" + "".join(rulings) + "\n"
            return pr(comments=[rework, comment(approve, at="2026-11-02T02:00:00Z"),
                                comment(marker("security", "APPROVE") + "\n" + self.LINE)],
                      body="Summary\n<!-- fnl-router depth=NORMAL trigger=none -->\n")
        ok, lines = self.evaluate(data([f"- {cid}#B1: fixed; High; blocking; checked at the head"]))
        self.assertTrue(ok, lines)
        ok, lines = self.evaluate(data([]))
        self.assertFalse(ok, lines)

    def test_docs_and_ui_evidence_follows_the_effective_route(self):
        # Round-2 review of PR 418: a docs or ui review whose role owner cannot take it routes as a code review, so
        # the code review's pools decide whether that family is out; a usable owner keeps its own pool.
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        reset = (current + timedelta(hours=1)).isoformat()
        def agy(gemini, other):
            return [f"Quota agy/default: measured {current.isoformat()}; gemini 5h: {gemini}% remaining, resets {reset}; "
                    f"claude-gpt 5h: {other}% remaining, resets {reset}"]
        rules = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- codex: levels 1-5\n"
                 "- antigravity: levels 1-5; models gemini-4-neon for docs-review, ui-review | "
                 "claude-opus-5-5-high for code-review%s\n")
        owned, unowned = rules % "; roles docs-review, ui-review", rules % ""
        import assignments, review_config
        self.assertTrue(all(review_config.usable(assignments.parse(text)) for text in (owned, unowned)))
        installs = {"agy": {"default"}}
        out = lambda lines, text, authors=("claude",): out_from(lines, current, installs, text=text,
                                                                       kinds=("docs", "ui"), authors=authors)
        # Live evidence (routing-resolver.md 12) fails closed: a docs or ui review may route as a code review, so
        # the family is out only when the pools of both routes are spent.
        for gemini, other in ((3, 60), (60, 3)):
            for text in (owned, unowned):
                self.assertNotIn("antigravity", out(agy(gemini, other), text))
        self.assertIn("antigravity", out(agy(3, 3), owned))
        self.assertIn("antigravity", out(agy(3, 3), unowned))

    def test_fallback_evidence_holds_at_every_level(self):
        # Code review of PR 418: merge does not know the level, so a level-bound rule that reads another pool keeps
        # Antigravity reachable for the fallback, as routing at that level would.
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        reset = (current + timedelta(hours=1)).isoformat()
        agy = [f"Quota agy/default: measured {current.isoformat()}; gemini 5h: 3% remaining, resets {reset}; "
               f"claude-gpt 5h: 60% remaining, resets {reset}"]
        plain = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- codex: levels 1-5\n"
                 "- antigravity: levels 1-5; roles code-review, security-review\n")
        ruled = plain.replace("roles code-review", "models claude-opus-5-5-high for code-review, levels 4-5; roles code-review")
        self.assertIn("antigravity", out_from(agy, current, {"agy": {"default"}}, text=plain, kinds=("code",)))
        self.assertNotIn("antigravity", out_from(agy, current, {"agy": {"default"}}, text=ruled, kinds=("code",)))

    def test_unconfigured_installs_and_a_broken_config(self):
        # An install the quota config does not record is no evidence (routing-resolver.md 12); a config that turns
        # the probe on but cannot be read refuses instead of passing for a missing one.
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        line = (f"Quota codex/default: measured {current.isoformat()}; codex 5h: 79% remaining, resets "
                f"{(current + timedelta(hours=2)).isoformat()}; codex weekly: 2% remaining, resets "
                f"{(current + timedelta(days=1)).isoformat()}")
        self.assertEqual(out_from([line], current, {}), set())
        self.assertEqual(out_from([line], current, {"codex": {"default"}}), {"codex"})
        import quota_probe
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        account(self, Path(tmp.name))  # never this machine's own converted settings
        self.installs = {}
        with patch.object(quota_probe.dr, "read_data", return_value=b"## Quota probe\n\n- Quota probe: on\n"), \
                patch.object(quota_probe, "canonical_config", self.real_config):
            with self.assertRaises(ValueError):
                quota_probe.configured_labels(strict=True)
            ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: fallback evidence cannot be read", lines)
        with patch.object(quota_probe.dr, "read_data", side_effect=FileNotFoundError), \
                patch.object(quota_probe, "canonical_config", self.real_config):
            self.assertEqual(quota_probe.configured_labels(strict=True), {})
        # Round-2 review of PR 418: one snapshot lists every recorded agent, so an enabled agent still awaiting its
        # first reading is expected (no reading for it is no evidence), never read as an absent family. Programs are
        # found on PATH at launch, so the legacy executable rows are ignored and both views list every agent.
        import hashlib
        digest = hashlib.sha256(b"/opt/x/codex").hexdigest()
        text = ("## Quota probe\n\n- Quota probe: on\n- Date: 2026-11-14\n- Agents: codex, agy\n"
                f"- Executable codex: /opt/x/codex\n- Resolved codex: /opt/x/codex\n- Resolved digest codex: {digest}\n")
        with patch.object(quota_probe.dr, "read_data", return_value=text.encode()), \
                patch.object(quota_probe, "canonical_config", self.real_config):
            self.assertEqual(set(quota_probe.canonical_config()), {"codex", "agy"})
            self.assertEqual(quota_probe.configured_labels(strict=True),
                             {"codex": {"default"}, "antigravity": {"default"}})
        # A strict read takes a cache of the wrong shape as a failure; a status read still takes it as no reading.
        with patch.object(quota_probe, "read_json", return_value={"codex": []}):
            self.assertEqual(quota_probe.read_cache(None), {})
            with self.assertRaises(ValueError):
                quota_probe.read_cache(None, strict=True)
        # Round-10 review of PR 418: a cache that breaks what the parser guarantees (Claude: one `session` and one
        # `week-all`; Codex: one pool per window) is contradictory, so a strict read refuses it; legitimate repeats
        # (Claude `week-model`, Codex's 5h and weekly pools, Antigravity buckets) stay valid.
        later = "2999-01-01T00:00:00Z"
        def entry(agent, groups):
            return {agent: {"default": {"measured": "2026-01-01T00:00:00Z", "source": quota_probe.SOURCES[agent],
                                        "groups": [{"name": n, "window": w, "remaining_fraction": f, "reset_time": later}
                                                   for n, w, f in groups]}}}
        for bad in (entry("claude", [("week-all", "weekly", .05), ("week-all", "weekly", .9)]),
                    entry("claude", [("session", "5h", .05), ("session", "5h", .9)]),
                    entry("codex", [("codex", "weekly", .05), ("codex", "weekly", .9)])):
            with self.subTest(bad=bad), patch.object(quota_probe, "read_json", return_value=bad):
                self.assertEqual(quota_probe.read_cache(None), {})
                with self.assertRaises(ValueError):
                    quota_probe.read_cache(None, strict=True)
        for good in (entry("claude", [("session", "5h", .5), ("week-all", "weekly", .5),
                                      ("week-model", "weekly", .5), ("week-model", "weekly", .4)]),
                     entry("codex", [("codex", "5h", .05), ("codex", "weekly", .9)]),
                     entry("agy", [("gemini", "weekly", .05), ("gemini", "weekly", .9)])):
            with self.subTest(good=good), patch.object(quota_probe, "read_json", return_value=good):
                self.assertEqual(quota_probe.read_cache(None, strict=True), good)

    def test_a_weekly_floor_suffix_neither_hides_nor_creates_evidence(self):
        iso = self.iso
        from datetime import timedelta
        line = f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: %d%% remaining, resets {iso(timedelta(days=1))}; weekly floor 15%%"
        self.out = [line % 2, self.out[1]]
        self.assertTrue(self.evaluate()[0])
        self.out = [line % 12, self.out[1]]  # under the user's floor, but above the evidence line
        self.assertFalse(self.evaluate()[0])

    def test_the_fallback_runs_whatever_routing_picks(self):
        from datetime import timedelta
        import data_root
        from decision_matrix import recorded_quota_drop, with_recorded_quota

        # Codex has a recorded quota failure but no live quota evidence.
        stamp = self.iso(timedelta(minutes=-1))
        data_root.write_data("ledger.jsonl", "\n".join(map(json.dumps, (
            {"event": "start", "id": "synthetic", "agent": "codex", "model": "gpt-6.2-sol", "ts": stamp},
            {"event": "finish", "id": "synthetic", "outcome": "quota", "ts": stamp},
        ))).encode())
        self.assertIsNotNone(recorded_quota_drop(with_recorded_quota([]), "codex", "gpt-6.2-sol"))
        self.out = [self.out[1]]
        ok, lines = self.evaluate(families=fam("claude", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: no evidence that codex is out", lines)
        self.assertFalse(any("different family" in line for line in lines), lines)

    def test_zcode_reviews_of_a_claude_pull_request_count_as_independent(self):
        ok, lines = mc.evaluate(self.data("Reviewer: zcode"), lambda who: who in WRITERS, adopted=False,
                                independent=True, families=fam("claude", posted={"zcode"}))
        self.assertTrue(ok, lines)
        self.assertIn("ok    independent code review: different family (zcode)", lines)

    def test_a_fallback_marker_without_the_flag_blocks(self):
        ok, lines = mc.evaluate(self.data(), lambda who: who in WRITERS, adopted=False, independent=True,
                                families=fam("claude", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: a same-family fallback marker needs --fallback-family", lines)

    def test_a_fallback_marker_of_any_family_without_the_flag_blocks(self):
        # The refusal reads the one family list, `zcode` included.
        ok, lines = mc.evaluate(self.data(mc.fallback_line("zcode")), lambda who: who in WRITERS, adopted=False,
                                independent=True, families=fam("claude", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: a same-family fallback marker needs --fallback-family", lines)

    def test_an_unmeasured_matrix_codex_install_refuses_the_fallback(self):
        # Codex review of PR 420: a depleted default never stands in for a matrix-listed extra Codex install.
        from datetime import timedelta
        import review_config
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- claude: levels 1-5\n"
                  "- codex: levels 1-5; roles code-review, security-review\n- codexalt: levels 1-5\n"
                  "- antigravity: levels 1-5\n")
        with patch.object(review_config, "host_text", return_value=RECORDED_FALLBACK + matrix):
            ok, lines = self.evaluate()  # only the default is recorded and measured
            self.assertFalse(ok)
            self.assertIn("BLOCK same-family review: no evidence that codex is out", lines)
            self.installs["codex"] = {"configs": {"default": None, "alt": "/synthetic/alt"}}
            self.assertFalse(self.evaluate()[0])  # recorded, but no reading of alt
            self.out.append(f"Quota codex/alt: measured {self.iso(timedelta(minutes=-5))}; week 7d: 3% remaining, "
                            f"resets {self.iso(timedelta(days=1))}")
            ok, lines = self.evaluate()  # both installs depleted
            self.assertTrue(ok, lines)

    def test_the_family_set_and_the_quota_proof_read_one_source(self):
        """Security B2: a family the confirmed file routes reviews to must be shown out too, even when the retained
        legacy section the file was converted from does not list it; a file that gives no route grants nothing."""
        if type(self) is not SameFamilyFallbackTest:
            self.skipTest("outside a lease only")
        import json
        import decision_matrix as dm
        import review_config
        section = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
                   "- claude: levels 1-5\n- codex: levels 1-5; roles code-review, security-review\n")
        text = RECORDED_FALLBACK + section
        cands = [{"install": "codex", "model": "gpt-6.2-sol", "effort": "medium"},
                 {"install": "antigravity", "model": "gemini-4-carbon", "effort": "medium"}]
        data = {"schema": 1, "consent": "2026-12-07",
                "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-08"},
                "installs": {name: {"levels": [1, 5]} for name in ("claude", "codex", "antigravity")},
                "rows": {"review.code": {"1-5": cands}, "review.security": {"1-5": cands}}}
        found = dm.source_state(text, json.dumps(data).encode())
        self.assertEqual(found.state, "matrix")
        self.out = self.out[:1]  # codex is shown out; antigravity has no reading
        with patch.object(review_config, "host_text", return_value=text):
            self.assertTrue(self.evaluate()[0])  # the legacy reader alone: antigravity never reviews
            with patch.object(dm, "load_source", return_value=found):
                ok, lines = self.evaluate()
                self.assertFalse(ok)
                self.assertIn("BLOCK same-family review: no evidence that antigravity is out", lines)
        rejected = dm.source_state(RECORDED_FALLBACK, b'{"schema": 1, "x": 1}')
        with patch.object(review_config, "host_text", return_value=RECORDED_FALLBACK), \
                patch.object(dm, "load_source", return_value=rejected):
            ok, lines = self.evaluate()
            self.assertFalse(ok)
            self.assertIn("BLOCK same-family review: the decision matrix gives no route", lines)

    def test_partial_or_unknown_evidence_refuses(self):
        from datetime import timedelta
        iso = self.iso
        # Two configured codex installs, only one reading: codex is not shown out.
        self.installs["codex"] = {"configs": {"default": None, "work": None}}
        self.assertFalse(self.evaluate()[0])
        self.installs["codex"] = {"configs": {"default": None}}
        # A pool segment that does not parse is no evidence.
        self.out = [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: 2% remaining, resets "
                    f"{iso(timedelta(days=1))}; garbled", self.out[1]]
        self.assertFalse(self.evaluate()[0])
        import review_config
        for present in (set(), {"codex", "antigravity"}):
            with self.subTest(present=present), patch.object(review_config, "present_families", return_value=present):
                self.assertFalse(self.evaluate()[0])
        for files in ([], [{"filename": ""}], ["docs/notes.md"], None):
            with self.subTest(files=files):
                self.files = files
                self.assertFalse(self.evaluate()[0])

    def test_no_fallback_flag_keeps_the_same_family_block(self):
        ok, lines = mc.evaluate(self.data(), lambda who: who in WRITERS, adopted=False, independent=True,
                                families=self.FAMILIES)
        self.assertFalse(ok)
        self.assertFalse(any("same-family review" in line for line in lines))

    def test_the_fallback_never_replaces_head_reviews_or_checks(self):
        self.assertFalse(self.evaluate(pr(comments=[], body=self.data()["body"]))[0])
        self.assertFalse(self.evaluate(dict(self.data(), statusCheckRollup=[]))[0])

    def test_the_enforcer_list_names_the_away_and_review_enforcers(self):
        # Frozen here since afk.py's own copy went with `strict` (docs/specs/afk-one-mode.md).
        self.assertLessEqual({"afk.py", "away_lease.py", "afk_stop_hook.py", "afk_permit_hook.py", "merge_check.py",
                              "afk_overlay.py", "project_store.py", "review_carry.py"}, mc.ENFORCERS)

    def test_the_resolver_and_its_defaults_are_enforcers(self):
        # Every copy of the resolver and of its trusted defaults counts, whatever skill folder holds it.
        for name in ("scripts/decision_matrix.py", "skills/review-gate/scripts/decision_matrix.py",
                     "skills/setup/scripts/matrix_defaults.json", "scripts/matrix_defaults.json"):
            self.assertIn(name.rsplit("/", 1)[-1].casefold(), mc.ENFORCERS)

    def test_cli_needs_independent(self):
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(mc.main(["7", "--repo", "acme/demo", "--fallback-family", "claude"]), 2)


class RecordedSecurityFallbackTest(unittest.TestCase):
    """Owner decision 17/11/2026: outside a lease, the recorded `## Reviews` choice runs the strict fallback without
    its router-trigger condition; quota evidence, the exact fallback line and the two-model rule still apply."""
    FAMILIES = SameFamilyFallbackTest.FAMILIES
    LINE = SameFamilyFallbackTest.LINE
    setUp = SameFamilyFallbackTest.setUp
    data = SameFamilyFallbackTest.data
    evaluate = SameFamilyFallbackTest.evaluate
    RECORDED = RECORDED_FALLBACK

    def outside(self, text=None):
        import away_lease
        import review_config
        for p in (patch.object(away_lease, "covered_lease", return_value=None),
                  patch.object(review_config, "host_text", return_value=self.RECORDED if text is None else text)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_recorded_choice_grants_with_every_other_family_out(self):
        self.outside()
        for trigger in ("none", "security", "permission", "privacy"):
            with self.subTest(trigger=trigger):
                ok, lines = self.evaluate(self.data(trigger=trigger))
                self.assertTrue(ok, lines)
                self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security "
                              "fallback: no other family reachable (antigravity, codex)", lines)
        ok, lines = self.evaluate(pr(comments=self.data()["comments"], body="no marker"))
        self.assertTrue(ok, lines)

    def test_a_live_lease_takes_the_lease_fallback_whatever_the_trigger(self):
        import away_lease
        import review_config
        with patch.object(away_lease, "covered_lease", return_value={"start": 1}), \
                patch.object(review_config, "read_roles", return_value={"judge": "host"}):
            for trigger in ("security", "permission", "privacy"):
                with self.subTest(trigger=trigger):
                    ok, lines = self.evaluate(self.data(trigger=trigger))
                    self.assertTrue(ok, lines)
                    self.assertIn("ok    same-family review: open lease: code same family; security same family", lines)

    def test_without_the_recorded_yes_outside_a_lease_refuses(self):
        import away_lease
        import review_config
        for text in ("", "synthetic", "## Reviews\n- Same-family security fallback: no (2026-11-17)\n",
                     "## Reviews\n- Same-family security fallback: yes\n",
                     "## Reviews\n- Same-family security fallback: yes (2999-01-01)\n",
                     "## Reviews\n- Same-family security fallback: yes (2026-02-30)\n",
                     "## Reviews\n- Same-family security fallback: Yes (2026-11-17)\n",
                     self.RECORDED + "- Same-family security fallback: yes (2026-11-17)\n",
                     "## Afk\n- Same-family security fallback: yes (2026-11-17)\n",
                     self.RECORDED + "## Reviews\n"):
            with self.subTest(text=text):
                with patch.object(away_lease, "covered_lease", return_value=None), \
                        patch.object(review_config, "host_text", return_value=text):
                    ok, lines = self.evaluate()
                self.assertFalse(ok)
                self.assertIn("BLOCK same-family review: no live away lease", lines)

    def test_a_family_without_a_matrix_line_never_counts(self):
        # Routing never picks a present family with no line in a usable matrix, so the fallback needs no evidence
        # that it is out (`review_config.review_families`); a listed family with no review role still needs it.
        import review_config
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-19)\n- Judge: host\n"
                  "- codex: levels 1-5; roles code-review, security-review\n- claudealt: levels 1-5\n")
        self.outside(self.RECORDED + matrix)
        self.out = [self.quota[0]]  # only codex is out; antigravity has no evidence
        with patch.object(review_config, "present_families", return_value={"claude", "codex", "antigravity"}):
            ok, lines = self.evaluate()
            self.assertTrue(ok, lines)
            self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security "
                          "fallback: no other family reachable (codex)", lines)
            self.outside(self.RECORDED + matrix + "- antigravity: levels 1-2\n")
            ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: no evidence that antigravity is out", lines)

    def test_every_other_condition_still_applies(self):
        self.outside()
        self.out = [self.quota[0]]  # antigravity has no evidence of being out
        ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: no evidence that antigravity is out", lines)
        self.out = list(self.quota)
        self.assertFalse(self.evaluate(family="codex")[0])  # not the author's family
        for second in ("", "Reviewer: claude", self.LINE + "x"):
            with self.subTest(second=second):
                self.assertFalse(self.evaluate(self.data(second))[0])
        self.files = [{"filename": "skills/review-gate/scripts/merge_check.py"}]
        self.assertFalse(self.evaluate(self.data(self.LINE + " model=opus-5"))[0])  # an enforcer change, one model

    def test_the_reader_takes_only_the_exact_line(self):
        import datetime
        import review_config
        today = datetime.date(2026, 11, 17)
        self.assertTrue(review_config.security_fallback(self.RECORDED, today))
        self.assertTrue(review_config.security_fallback("```\n## Reviews\n```\n" + self.RECORDED, today))
        self.assertFalse(review_config.security_fallback(self.RECORDED, datetime.date(2026, 11, 16)))
        self.assertFalse(review_config.security_fallback(self.RECORDED.replace("yes", "no"), today))


class OpenLeaseFallbackTest(SameFamilyFallbackTest):
    """docs/specs/afk-autonomy.md D and acceptance 7: under a live lease (one mode since 0.3.3,
    docs/specs/afk-one-mode.md) the fallback needs only the lease, an author family and, on each kind, the fallback
    line or a marker naming another family with its posting record (routing-resolver.md decision 9: the role no
    longer supplies the family)."""
    FAMILIES = fam("claude", posted={"codex", "claude"})

    def setUp(self):
        super().setUp()
        import away_lease
        import review_config
        for patcher in (patch.object(away_lease, "covered_lease", return_value={"start": 1}),
                        patch.object(review_config, "host_text", return_value="synthetic")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.roles = {"judge": "host"}
        patcher = patch.object(review_config, "read_roles", side_effect=lambda text: self.roles)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.out = []  # no quota reading at all

    def test_all_five_conditions_pass(self):
        ok, lines = self.evaluate()
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: open lease: code same family; security same family", lines)

    def test_each_router_trigger_and_an_enforcer_change_pass_without_quota_evidence(self):
        for trigger in mc.TRIGGERS:
            with self.subTest(trigger=trigger):
                ok, lines = self.evaluate(self.data(trigger=trigger))
                self.assertTrue(ok, lines)
        for name in ("skills/delegate/scripts/afk.py", "skills/review-gate/scripts/merge_check.py", "CLAUDE.md"):
            with self.subTest(name=name):
                self.files = [{"filename": name}]
                ok, lines = self.evaluate(self.data(self.LINE))  # one model, no model named
                self.assertTrue(ok, lines)

    def test_a_codex_code_review_with_a_same_family_security_review(self):
        self.roles = {"judge": "host", "code review": "codex", "security review": "claude"}
        data = pr(comments=[comment(marker("code", "APPROVE") + "\nReviewer: codex model=x"),
                            comment(marker("security", "APPROVE") + "\n" + self.LINE)], body=ROUTED)
        ok, lines = self.evaluate(data)
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: open lease: code by codex; security same family", lines)
        # The role alone no longer names the family, and the named family needs its posting record.
        data["comments"][0] = comment(marker("code", "APPROVE") + "\nreport by codex")
        self.assertFalse(self.evaluate(data)[0])
        data["comments"][0] = comment(marker("code", "APPROVE") + "\nReviewer: codex model=x")
        ok, lines = self.evaluate(data, families=fam("claude"))
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: code marker has no accepted codex review dispatch at this head", lines)
        # The security kind's role is the author's own family: its marker without the line refuses.
        data["comments"][1] = comment(marker("security", "APPROVE") + "\nreport")
        self.assertFalse(self.evaluate(data)[0])

    def test_each_failed_condition_blocks(self):
        import away_lease
        with patch.object(away_lease, "covered_lease", return_value=None):
            ok, lines = self.evaluate()
            self.assertFalse(ok)
            self.assertIn("BLOCK same-family review: no live away lease", lines)
        with patch.object(away_lease, "covered_lease", side_effect=OSError):
            self.assertFalse(self.evaluate()[0])
        self.assertFalse(self.evaluate(family="codex")[0])  # not the author's family
        for second in ("", "report", "Reviewer: claude", self.LINE + "x", "x " + self.LINE,
                       "Reviewer: codex (same family as the author; no other family reachable)"):
            with self.subTest(second=second):
                self.assertFalse(self.evaluate(self.data(second))[0])
        # A marker naming another family's fallback line never counts through a role.
        self.roles = {"judge": "host", "code review": "codex", "security review": "codex"}
        self.assertFalse(self.evaluate(self.data("Reviewer: codex (same family as the author; no other family reachable)"))[0])
        self.roles = {"judge": "host", "code review": "zcode-x", "security review": "claude"}
        self.assertFalse(self.evaluate(pr(comments=[comment(marker("code", "APPROVE") + "\nreport"),
                                                    comment(marker("security", "APPROVE") + "\n" + self.LINE)],
                                          body=ROUTED))[0])

    def test_a_line_naming_another_family_than_the_role_refuses(self):
        # A same-family line that is not the exact fallback line never counts as the configured role's review.
        self.roles = {"judge": "host", "code review": "codex", "security review": "claude"}
        # Case, spacing and compatibility forms fold before the name is compared (review of PR 329).
        for second in ("Reviewer: claude", "Reviewer: claude (same family as the author)", self.LINE[:-1],
                       "Reviewer: Claude", "Reviewer:  claude", " Reviewer: claude", "Reviewer:\tCLAUDE",
                       "Reviewer: \uff43\uff4c\uff41\uff55\uff44\uff45", "\uff32eviewer: claude",
                       "Reviewer:claude", "Reviewer: claude\uff3f",
                       # A Cyrillic look-alike letter at either end of the name (LOW of PR 330).
                       "Reviewer: \u0441laude", "Reviewer: claud\u0435", "Reviewer: \u0441odex",
                       # ASCII disguises of a family name (security review of PR 332).
                       "Reviewer: ClaudeCode", "Reviewer: Cl-aude"):
            with self.subTest(second=second):
                data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                                    comment(marker("security", "APPROVE") + "\n" + self.LINE)], body=ROUTED)
                self.assertFalse(self.evaluate(data)[0])

    def test_a_role_reviewer_may_name_itself(self):
        # A non-author role's marker may carry its own `Reviewer:` line; only a fallback line of another family refuses.
        self.roles = {"judge": "host", "code review": "codex", "security review": "claude"}
        data = pr(comments=[comment(marker("code", "APPROVE") + "\nReviewer: codex, relayed by the coordinator"),
                            comment(marker("security", "APPROVE") + "\n" + self.LINE)], body=ROUTED)
        ok, lines = self.evaluate(data)
        self.assertTrue(ok, lines)

    # The outside-a-lease cases of the parent class do not apply under a lease.
    def test_an_enforcer_or_instruction_change_needs_two_models_of_each_kind(self):
        pass

    def test_two_models_need_two_dispatches_of_those_models(self):
        pass

    def test_instruction_paths_the_review_floor_classes_need_two_models(self):
        pass

    def test_live_evidence_refuses_every_state_it_cannot_read_as_a_success(self):
        pass

    def test_strict_quota_failures_and_the_shared_inventory(self):
        pass

    def test_only_positive_evidence_counts_as_out(self):
        pass

    def test_a_weekly_floor_suffix_neither_hides_nor_creates_evidence(self):
        pass

    def test_one_spent_window_is_evidence_as_it_is_for_routing(self):
        pass

    def test_fallback_evidence_holds_at_every_level(self):
        pass

    def test_unconfigured_installs_and_a_broken_config(self):
        pass

    def test_the_fallback_runs_whatever_routing_picks(self):
        ok, lines = self.evaluate(families=fam("claude", posted={"codex", "claude"}))
        self.assertTrue(ok, lines)

    def test_docs_and_ui_evidence_follows_the_effective_route(self):
        pass

    def test_the_family_set_and_the_quota_proof_read_one_source(self):
        """Security B2: a family the confirmed file routes reviews to must be shown out too, even when the retained
        legacy section the file was converted from does not list it; a file that gives no route grants nothing."""
        if type(self) is not SameFamilyFallbackTest:
            self.skipTest("outside a lease only")
        import json
        import decision_matrix as dm
        import review_config
        section = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
                   "- claude: levels 1-5\n- codex: levels 1-5; roles code-review, security-review\n")
        text = RECORDED_FALLBACK + section
        cands = [{"install": "codex", "model": "gpt-6.2-sol", "effort": "medium"},
                 {"install": "antigravity", "model": "gemini-4-carbon", "effort": "medium"}]
        data = {"schema": 1, "consent": "2026-12-07",
                "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-08"},
                "installs": {name: {"levels": [1, 5]} for name in ("claude", "codex", "antigravity")},
                "rows": {"review.code": {"1-5": cands}, "review.security": {"1-5": cands}}}
        found = dm.source_state(text, json.dumps(data).encode())
        self.assertEqual(found.state, "matrix")
        self.out = self.out[:1]  # codex is shown out; antigravity has no reading
        with patch.object(review_config, "host_text", return_value=text):
            self.assertTrue(self.evaluate()[0])  # the legacy reader alone: antigravity never reviews
            with patch.object(dm, "load_source", return_value=found):
                ok, lines = self.evaluate()
                self.assertFalse(ok)
                self.assertIn("BLOCK same-family review: no evidence that antigravity is out", lines)
        rejected = dm.source_state(RECORDED_FALLBACK, b'{"schema": 1, "x": 1}')
        with patch.object(review_config, "host_text", return_value=RECORDED_FALLBACK), \
                patch.object(dm, "load_source", return_value=rejected):
            ok, lines = self.evaluate()
            self.assertFalse(ok)
            self.assertIn("BLOCK same-family review: the decision matrix gives no route", lines)

    def test_partial_or_unknown_evidence_refuses(self):
        pass

    def test_an_unmeasured_matrix_codex_install_refuses_the_fallback(self):
        pass


if __name__ == "__main__":
    unittest.main()
