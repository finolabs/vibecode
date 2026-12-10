"""Tests for skills/setup/scripts/uptodate_doctor.py with synthetic `gh api` answers; nothing reaches the network."""

import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/setup/scripts/uptodate_doctor.py"
spec = importlib.util.spec_from_file_location("uptodate_doctor", SCRIPT)
doctor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doctor)

REPO, BRANCH = "example-org/sample-repo", "main"
RULES = f"repos/{REPO}/rules/branches/{BRANCH}?per_page=100"
CLASSIC = f"repos/{REPO}/branches/{BRANCH}/protection/required_status_checks"
PULLS = f"repos/{REPO}/pulls?state=open&base={BRANCH}&per_page=100&page=1"
NOT_PROTECTED = (1, json.dumps({"message": "Branch not protected"}), "gh: Branch not protected (HTTP 404)")
DENIED = (1, json.dumps({"message": "Not Found"}), "gh: Not Found (HTTP 404)")
FORBIDDEN = (1, json.dumps({"message": "Resource not accessible by integration"}),
             "gh: Resource not accessible by integration (HTTP 403)")


def status_rule(strict, ruleset_id=7, source_type="Repository", source=REPO):
    return {"type": "required_status_checks", "ruleset_id": ruleset_id, "ruleset_source_type": source_type,
            "ruleset_source": source, "parameters": {"strict_required_status_checks_policy": strict,
                                                     "required_status_checks": [{"context": "validate"}]}}


def ok(body):
    return 0, json.dumps(body), ""


class FakeGh:
    """Answers by endpoint and records every call's arguments."""

    def __init__(self, rules, classic, pulls=None):
        self.answers = {RULES: rules, CLASSIC: classic, PULLS: pulls or ok([])}
        if not rules[0]:
            try:
                self.answers[RULES] = ok([json.loads(rules[1])])
            except ValueError:
                pass
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self.answers[args[0]]


class UpToDateDoctorTest(unittest.TestCase):
    def diagnose(self, rules, classic, pulls=None):
        fake = FakeGh(rules, classic, pulls)
        verdict, lines = doctor.diagnose(REPO, BRANCH, fake)
        # Read-only: only GET endpoints, no method override, field or input.
        self.assertEqual(fake.calls, [
            (RULES, "--paginate", "--slurp"), (CLASSIC,),
            (PULLS, "--jq", "map({number, state, base: .base.ref})"),
        ])
        return verdict, lines

    def test_an_effective_ruleset_that_is_strict_names_its_policy(self):
        rules = ok([{"type": "deletion", "ruleset_id": 3}, status_rule(True, 42, "Organization", "example-org")])
        verdict, lines = self.diagnose(rules, NOT_PROTECTED)
        self.assertEqual(verdict, "on")
        self.assertIn("ruleset 42 from Organization example-org", "\n".join(lines))

    def test_classic_strict_protection(self):
        verdict, lines = self.diagnose(ok([status_rule(False)]), ok({"strict": True, "contexts": ["validate"]}))
        self.assertEqual(verdict, "on")
        self.assertIn("  classic: on: classic branch protection", lines)

    def test_strict_wins_even_when_the_other_source_is_unreadable(self):
        self.assertEqual(self.diagnose(ok([status_rule(True)]), DENIED)[0], "on")

    def test_no_strict_rule_in_either_source(self):
        verdict, lines = self.diagnose(ok([status_rule(False)]), NOT_PROTECTED)
        self.assertEqual(verdict, "off")
        self.assertEqual(self.diagnose(ok([]), ok({"strict": False, "contexts": []}))[0], "off")
        self.assertEqual(self.diagnose(ok([]), (1, json.dumps({"message": "Required status checks not enabled"}),
                                                "gh: Required status checks not enabled (HTTP 404)"))[0], "off")
        self.assertTrue(any("does not prove a strict rule" in line for line in lines))

    def test_permission_denied_or_unreadable_answers_are_unknown(self):
        cases = (
            (ok([]), DENIED),
            (ok([]), FORBIDDEN),
            (DENIED, NOT_PROTECTED),
            (ok({"not": "a list"}), NOT_PROTECTED),
            ((0, "not json", ""), NOT_PROTECTED),
            (ok([]), (0, "not json", "")),
            (ok([{"type": "required_status_checks", "parameters": {}}]), NOT_PROTECTED),
            (ok([{"unrecognized": True}]), NOT_PROTECTED),
            (ok([]), (1, "", "OSError")),
        )
        for rules, classic in cases:
            with self.subTest(rules=rules[1][:40], classic=classic[1][:40]):
                self.assertEqual(self.diagnose(rules, classic)[0], "unknown")

    def test_overlap_reports_each_strict_controller_including_later_pages(self):
        fake = FakeGh(ok([]), ok({"strict": True}))
        fake.answers[RULES] = ok([[status_rule(True, 3)], [status_rule(True, 8, "Organization", "example-org")]])
        policy = doctor.read_policy(REPO, BRANCH, fake)
        self.assertEqual(policy.classification, "strict")
        self.assertIn("ruleset 3", policy.rulesets.detail)
        self.assertIn("ruleset 8 from Organization example-org", policy.rulesets.detail)
        self.assertEqual(policy.classic.state, "on")

    def test_partial_and_unknown_distinguish_one_missing_source_from_two(self):
        for rules, classic, expected in ((ok([]), FORBIDDEN, "partial"), (DENIED, FORBIDDEN, "unknown"),
                                         (ok([]), NOT_PROTECTED, "disabled")):
            with self.subTest(expected=expected):
                self.assertIn(f"  classification: {expected}", self.diagnose(rules, classic)[1])

    def test_open_count_matches_only_this_base_across_pages(self):
        rows = [[{"number": 7, "state": "open", "base": BRANCH}, {"number": 8, "state": "open", "base": "other"}],
                [{"number": 9, "state": "closed", "base": BRANCH}, {"number": 10, "state": "open", "base": BRANCH},
                 {"number": 7, "state": "open", "base": BRANCH}]]
        fake = FakeGh(ok([]), NOT_PROTECTED, ok(rows[0] * 50))
        second_page = PULLS.removesuffix("1") + "2"
        fake.answers[second_page] = ok(rows[1])
        verdict, lines = doctor.diagnose(REPO, BRANCH, fake)
        self.assertEqual(fake.calls[-1][0], second_page)
        self.assertEqual(verdict, "off")
        self.assertIn("  open PRs targeting main: 2", lines)
        self.assertIn("  open PRs targeting main: 0", self.diagnose(ok([]), NOT_PROTECTED)[1])

    def test_count_failure_does_not_hide_strict_policy_or_imply_zero(self):
        for pulls in (FORBIDDEN, ok([{}]), ok(None)):
            with self.subTest(pulls=pulls):
                verdict, lines = self.diagnose(ok([status_rule(True)]), NOT_PROTECTED, pulls)
                self.assertEqual(verdict, "on")
                self.assertTrue(any("open PRs targeting main: unknown" in line for line in lines))

    def test_the_branch_is_encoded_into_one_path_segment(self):
        fake = mock.Mock(return_value=ok([]))
        doctor.diagnose(REPO, "release/1.0", fake)
        self.assertIn(f"repos/{REPO}/rules/branches/release%2F1.0?per_page=100", [c.args[0] for c in fake.call_args_list])

    def test_run_gh_calls_only_gh_api_get(self):
        with mock.patch.object(doctor.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="[]", stderr="")
            doctor.run_gh(RULES)
        argv = run.call_args.args[0]
        self.assertEqual(argv, ["gh", "api", RULES])

    def test_cli_prints_the_verdict_and_refuses_bad_arguments(self):
        with mock.patch.object(doctor, "run_gh", FakeGh(ok([status_rule(True)]), NOT_PROTECTED)), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(doctor.main([REPO, "--branch", BRANCH]), 0)
        self.assertTrue(out.getvalue().startswith(f"strict: on ({REPO} {BRANCH})"))
        with self.assertRaises(SystemExit) as raised, mock.patch("sys.stderr", io.StringIO()):
            doctor.main(["not-a-repo", "--branch", BRANCH])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
