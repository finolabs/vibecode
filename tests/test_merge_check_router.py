"""Tests for skills/review/scripts/merge_check.py: the router marker and gate adoption."""

import importlib.util
import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.merge_check_fixture import (
    ADOPTED, BASE, HEAD, ROUTED, SCRIPT, WRITERS, comment, contents_file, marker, mc, pr, review, run, run_cli)


class RouterMarkerTest(unittest.TestCase):
    """Part K3: the router marker, required only when the base commit adopted the gate."""

    def adopted(self, data, lane_ok=None):
        return mc.evaluate(data, lambda who: who in WRITERS, lane_ok, adopted=True)

    def assertMarkerBlocks(self, result):
        ok, lines = result
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK router marker") for line in lines), lines)

    def test_adopts_reads_only_the_agent_skills_section(self):
        self.assertTrue(mc.adopts(ADOPTED))
        self.assertTrue(mc.adopts("## Agent skills\n- review-gate\n## Other\n"))
        self.assertTrue(mc.adopts("## Agent skills\n```sh\n# a shell comment\n```\nfnl-review-gate\n"))
        for text in ("", "review\n", "## Reviews\nfnl-review-gate\n",
                     "## Agent skills\n## Reviews\nfnl-review-gate\n",
                     "## Agent skills\n# Other\nfnl-review-gate\n",
                     "## Agent skills\nfnl-review-gates\n", "## Agent skills\nmy-fnl-review-gate\n",
                     "### Agent skills\nfnl-review-gate\n", "## Agent skills extra\nfnl-review-gate\n"):
            self.assertFalse(mc.adopts(text), text)

    def test_review_requires_backticks_and_the_plugin_in_one_section(self):
        self.assertTrue(mc.adopts("## Agent skills\nUse `review`.\nUse finolabs-vibecode."))
        for text in ("## Agent skills\nReview changes.", "## Agent skills\nUse `review`.",
                     "## Agent skills\nUse finolabs-vibecode for review.",
                     "# finolabs-vibecode\n## Agent skills\nUse `review`.",
                     "## Agent skills\nUse `review`.\n## Other\nfinolabs-vibecode",
                     "## Agent skills\nUse `review`.\n## Agent skills\nfinolabs-vibecode",
                     "## Agent skills\nUse finolabs-vibecode.\n```md\nUse `review`.\n```"):
            with self.subTest(text=text):
                self.assertFalse(mc.adopts(text))

    def test_ui_adoption_token_remains_legacy_only(self):
        self.assertTrue(mc.adopts("## Agent skills\nui-review-gate", mc.UI_ADOPTION_TOKEN))
        self.assertFalse(mc.adopts(ADOPTED, mc.UI_ADOPTION_TOKEN))

    def test_a_valid_marker_passes_when_adopted(self):
        for depth in mc.DEPTHS:
            for trigger in mc.TRIGGERS:
                body = f"text\r\n<!-- fnl-router depth={depth} trigger={trigger} -->\r\n"
                ok, lines = self.adopted(pr(body=body))
                self.assertTrue(ok, lines)
                self.assertIn(f"ok    router marker: depth={depth} trigger={trigger}", lines)

    def test_the_values_match_the_router_receipt(self):
        path = SCRIPT.parents[2] / "delegate/scripts/record.py"
        record_spec = importlib.util.spec_from_file_location("record_for_merge_check", path)
        record = importlib.util.module_from_spec(record_spec)
        record_spec.loader.exec_module(record)
        self.assertEqual(mc.DEPTHS, record.DEPTHS)
        self.assertEqual(mc.TRIGGERS, record.TRIGGERS)

    def test_a_missing_or_malformed_marker_blocks_when_adopted(self):
        for body in ("", "no marker here",
                     " <!-- fnl-router depth=MIN trigger=none -->",
                     "<!-- fnl-router depth=MIN trigger=none --> trailing",
                     "> <!-- fnl-router depth=MIN trigger=none -->",
                     "<!-- fnl-router depth=min trigger=none -->",
                     "<!-- fnl-router depth=SHALLOW trigger=none -->",
                     "<!-- fnl-router depth=MIN trigger=other -->",
                     "<!-- fnl-router depth=MIN -->",
                     "<!-- fnl-router  depth=MIN trigger=none -->",
                     "<!-- fnl-router depth=MIN trigger=none -->\n<!-- fnl-router depth=MIN trigger=nonee -->",
                     "<!-- fnl-router depth=MIN trigger=none -->\n<!-- fnl-router depth=DEEP trigger=security -->"):
            with self.subTest(body=body):
                self.assertMarkerBlocks(self.adopted(pr(body=body)))

    def test_prose_mentioning_the_marker_name_is_not_malformed(self):
        ok, lines = self.adopted(pr(body="About the fnl-router marker.\n" + ROUTED))
        self.assertTrue(ok, lines)

    def test_block_lines_never_echo_the_body(self):
        body = "<!-- fnl-router depth=MIN trigger=SECRET-TEXT -->"
        ok, lines = self.adopted(pr(body=body))
        self.assertFalse(ok)
        self.assertFalse(any("SECRET-TEXT" in line for line in lines), lines)

    def test_the_marker_is_not_required_without_adoption(self):
        ok, lines = run(pr(body=""))
        self.assertTrue(ok, lines)
        self.assertFalse(any("router marker" in line for line in lines), lines)

    def test_an_unreadable_body_is_unknown_when_adopted(self):
        data = pr()
        for body in (None, 7, ["x"]):
            data["body"] = body
            with self.assertRaises(mc.Unknown):
                self.adopted(data)
        del data["body"]
        with self.assertRaises(mc.Unknown):
            self.adopted(data)

    def test_the_marker_never_relaxes_the_review_markers(self):
        # depth=MIN on a change that hits a security trigger still needs the security marker.
        only_code = [comment(marker("code", "APPROVE"))]
        for body in ("<!-- fnl-router depth=MIN trigger=security -->", "<!-- fnl-router depth=MIN trigger=none -->"):
            ok, lines = self.adopted(pr(comments=only_code, body=body))
            self.assertFalse(ok)
            self.assertIn("BLOCK security review: no counted verdict for this head", lines)
        # Nor the lane: a lane verdict on a pull request outside the lane still blocks.
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        ok, lines = self.adopted(pr(comments=lane, body="<!-- fnl-router depth=MIN trigger=none -->"),
                                 lambda: (False, ["skills/x/SKILL.md: outside the lane"]))
        self.assertFalse(ok)
        self.assertTrue(any("took the low-risk lane" in line for line in lines), lines)
        # Nor an outside author's need for an owner approval.
        self.assertFalse(self.adopted(pr(author="stranger", body=ROUTED))[0])

    def test_a_lane_or_bot_pull_request_still_needs_the_marker(self):
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        docs = lambda data: mc.evaluate(data, lambda who: who in WRITERS, adopted=True, required={"docs"})
        self.assertMarkerBlocks(docs(pr(comments=lane)))
        self.assertTrue(docs(pr(comments=lane, body=ROUTED))[0])
        bot = pr(author="dependabot[bot]", reviews=[review("APPROVED")])
        self.assertMarkerBlocks(self.adopted(bot))
        bot["body"] = ROUTED
        self.assertTrue(self.adopted(bot)[0])

    # The command line: adoption read from the base commit through the contents API.

    def test_cli_adopted_base_blocks_a_missing_marker(self):
        for name in ("CLAUDE.md", "AGENTS.md"):
            with self.subTest(name=name):
                result = run_cli(pr(), base_files={name: ADOPTED})
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("BLOCK router marker: missing", result.stdout)
                result = run_cli(pr(body=ROUTED), base_files={name: ADOPTED})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("ok    router marker: depth=NORMAL trigger=none", result.stdout)

    def test_cli_missing_files_mean_not_adopted(self):
        for files in ({"README.md": "x\n"}, {"CLAUDE.md": "# Demo\n## Reviews\nfnl-review-gate\n"}):
            result = run_cli(pr(), base_files=files)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("router marker", result.stdout)

    def test_cli_a_head_that_adds_or_removes_adoption_does_not_count(self):
        result = run_cli(pr(), base_files={"README.md": "x\n"}, head_files={"CLAUDE.md": ADOPTED})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("router marker", result.stdout)
        for head in ({"CLAUDE.md": None}, {"CLAUDE.md": "# Demo\n"}):
            result = run_cli(pr(), base_files={"CLAUDE.md": ADOPTED}, head_files=head)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("BLOCK router marker: missing", result.stdout)

    def test_cli_unreadable_adoption_or_body_is_unknown(self):
        for base in ("main", "", "d" * 39, "d" * 41, "d" * 39 + "g"):
            with self.subTest(base=base):
                result = run_cli(pr(body=ROUTED), base=base)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("UNKNOWN the pull request has no base commit", result.stdout)
        for entry in ({"type": "dir"}, {"type": "submodule"}, {"type": "other"}, []):
            with self.subTest(entry=entry):
                result = run_cli(pr(body=ROUTED), base_files={"CLAUDE.md": entry})
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("CLAUDE.md at the base commit is not a regular file", result.stdout)
        result = run_cli(pr(body=ROUTED), base_files={"AGENTS.md": b"## Agent skills\n\xff\n"})
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("AGENTS.md at the base commit is not UTF-8", result.stdout)
        for body in (None, 7, ["x"]):
            result = run_cli(pr(body=body))  # unreadable even without adoption
            self.assertEqual(result.returncode, 2, result.stdout)
        data = pr(body=ROUTED)
        del data["body"]
        result = run_cli(data)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("UNKNOWN the pull request body could not be read", result.stdout)

    def test_cli_clean_404_is_absent_but_other_errors_are_unknown(self):
        result = run_cli(pr(), base_files={"CLAUDE.md": {"error": "gh: Not Found (HTTP 404)"}})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("router marker", result.stdout)
        for error in ("gh: Forbidden (HTTP 403)", "gh: Bad Gateway (HTTP 502)", "404 without HTTP status"):
            with self.subTest(error=error):
                # Read both files even when the first already adopts the gate.
                result = run_cli(pr(body=ROUTED), base_files={
                    "CLAUDE.md": ADOPTED, "AGENTS.md": {"error": error}})
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("UNKNOWN AGENTS.md at the base commit could not be read", result.stdout)

    def test_cli_invalid_file_content_is_unknown(self):
        valid = contents_file(ADOPTED)
        for changes in ({"size": 256 * 1024 + 1}, {"size": -1}, {"size": True},
                        {"size": "10"}, {"encoding": "none"}, {"content": "!!!"},
                        {"content": None}, {"size": 0}):
            with self.subTest(changes=changes):
                result = run_cli(pr(body=ROUTED), base_files={"CLAUDE.md": {**valid, **changes}})
                self.assertEqual(result.returncode, 2, result.stdout)
        result = run_cli(pr(body=ROUTED), base_files={"CLAUDE.md": "x" * (256 * 1024)})
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_size_cap_is_checked_before_decoding(self):
        payload = {"type": "file", "size": 256 * 1024 + 1, "encoding": "base64", "content": ""}
        response = subprocess.CompletedProcess([], 0, json.dumps(payload), "")
        with patch.object(mc, "run_gh", return_value=response), patch.object(mc.base64, "b64decode") as decode:
            with self.assertRaises(mc.Unknown):
                mc.adopted_at("acme/demo", BASE)
            decode.assert_not_called()

    def test_cli_a_link_to_the_other_adoption_file_counts_through_its_target(self):
        for name, target in (("CLAUDE.md", "AGENTS.md"), ("AGENTS.md", "CLAUDE.md")):
            with self.subTest(name=name):
                files = {name: {"type": "symlink", "target": target}, target: ADOPTED}
                result = run_cli(pr(body=ROUTED), base_files=files)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = run_cli(pr(), base_files=files)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("BLOCK router marker: missing", result.stdout)

    def test_cli_a_link_to_anything_else_is_unknown(self):
        for target in ("docs/NOTES.md", "./AGENTS.md", "AGENTS.md\n", "CLAUDE.md", None):
            with self.subTest(target=target):
                result = run_cli(pr(body=ROUTED), base_files={
                    "CLAUDE.md": {"type": "symlink", "target": target}, "AGENTS.md": ADOPTED})
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("CLAUDE.md at the base commit is not a regular file", result.stdout)

    def test_cli_runs_from_an_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory() as unrelated:
            for files in ({}, {"CLAUDE.md": ADOPTED}):
                result = run_cli(pr(body=ROUTED), base_files=files, cwd=unrelated)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cli_unadopted_output_is_byte_identical(self):
        result = run_cli(pr(), files="scripts/a.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.encode(), (
            "repo acme/demo pull request #7\n"
            f"head {HEAD}\n"
            "kinds: code security (code: scripts/a.py)\n"
            "ok    code review: APPROVE (2026-11-02T01:00:00Z)\n"
            "ok    security review: APPROVE (2026-11-02T01:00:00Z)\n"
            "ok    author has write access\n"
            "ok    checks: all passed\n"
            "note  route evidence: not checked (missing object)\n"
            "MERGE OK: merge pinned to the head above\n").encode())
        self.assertEqual(result.stderr, "")

    def test_two_identical_marker_lines_block(self):
        body = ROUTED + ROUTED
        self.assertMarkerBlocks(self.adopted(pr(body=body)))
        result = run_cli(pr(body=body), base_files={"CLAUDE.md": ADOPTED})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("BLOCK router marker", result.stdout)

    def test_evaluate_requires_an_explicit_adoption_decision(self):
        with self.assertRaises(TypeError):
            mc.evaluate(pr(), lambda who: True)

    def test_the_lane_check_does_not_read_adoption(self):
        result = run_cli(pr(), "--lane", base_files={"CLAUDE.md": {"error": "gh: Forbidden (HTTP 403)"}})
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
