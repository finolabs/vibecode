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

    def __init__(self, rules, classic):
        self.answers = {RULES: rules, CLASSIC: classic}
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self.answers[args[0]]


class UpToDateDoctorTest(unittest.TestCase):
    def diagnose(self, rules, classic):
        fake = FakeGh(rules, classic)
        verdict, lines = doctor.diagnose(REPO, BRANCH, fake)
        # Read-only: only GET endpoints, no method override, field or input.
        self.assertEqual(sorted(call[0] for call in fake.calls), sorted([RULES, CLASSIC]))
        for call in fake.calls:
            self.assertEqual(len(call), 1, call)
        return verdict, lines

    def test_an_effective_ruleset_that_is_strict_names_its_policy(self):
        rules = ok([{"type": "deletion", "ruleset_id": 3}, status_rule(True, 42, "Organization", "example-org")])
        verdict, lines = self.diagnose(rules, NOT_PROTECTED)
        self.assertEqual(verdict, "on")
        self.assertIn("ruleset 42 from Organization example-org", "\n".join(lines))

    def test_classic_strict_protection(self):
        verdict, lines = self.diagnose(ok([status_rule(False)]), ok({"strict": True, "contexts": ["validate"]}))
        self.assertEqual(verdict, "on")
        self.assertIn("classic: on: classic branch protection", lines)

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
            (ok([{"type": "deletion"}] * 100), NOT_PROTECTED),
            (ok([]), (1, "", "OSError")),
        )
        for rules, classic in cases:
            with self.subTest(rules=rules[1][:40], classic=classic[1][:40]):
                self.assertEqual(self.diagnose(rules, classic)[0], "unknown")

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
