"""Branch policy workflow against synthetic GitHub responses, a fake dialog and a temporary account home."""

import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "skills/setup/scripts/uptodate_writer.py"
spec = importlib.util.spec_from_file_location("uptodate_writer", SCRIPT)
writer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)

REPO = "example-org/sample-repo"
BRANCH = "release/one"
BASE = f"repos/{REPO}/branches/release%2Fone/protection"
RULES = f"repos/{REPO}/rules/branches/release%2Fone?per_page=100"
DENIED = (1, '{"message":"Not Found"}', "gh: Not Found (HTTP 404)")


def ok(body):
    return 0, json.dumps(body), ""


class Forge:
    def __init__(self):
        self.rules = [{"type": "deletion", "ruleset_id": 12, "ruleset_source_type": "Organization"}]
        self.checks = {"strict": True, "contexts": ["build"], "checks": [{"context": "build", "app_id": 72}]}
        self.protection = {"required_status_checks": self.checks, "enforce_admins": {"enabled": True},
                           "required_pull_request_reviews": {"required_approving_review_count": 2},
                           "future_protection": {"mode": "audit"}}
        self.rule = {"id": "classic-7", "pattern": BRANCH, "requiresStatusChecks": True,
                     "branchProtectionRuleConflicts": {"totalCount": 0}, "matchingRefs": {"totalCount": 1}}
        self.ref = {"name": BRANCH, "prefix": "refs/heads/", "branchProtectionRule": self.rule}
        self.repo = {"id": "repo-1", "nameWithOwner": REPO, "ref": self.ref, "viewerPermission": "ADMIN"}
        self.rules_url = RULES
        self.protection_url = BASE
        self.target_branch = BRANCH
        self.calls = []
        self.writes = []
        self.failures = {}
        self.before_write = lambda: None
        self.after_write = lambda: None

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] in self.failures:
            return self.failures[args[0]]
        if args == (self.rules_url, "--paginate", "--slurp"):
            return ok([self.rules])
        if args == (self.protection_url + "/required_status_checks",):
            return ok(self.checks)
        if args == (self.protection_url,):
            return ok(self.protection)
        if args == ("graphql", "-f", "query=" + writer.SCOPE, "-f", "owner=example-org", "-f",
                    "name=sample-repo", "-f", "ref=refs/heads/" + self.target_branch):
            self.rule[writer.FIELD] = self.checks["strict"]
            return ok({"data": {"viewer": {"id": "viewer-1"}, "repository": self.repo}})
        if (args[:5] == ("graphql", "-f", "query=" + writer.UPDATE, "-f", "id=classic-7")
                and args[5:] in (("-F", "strict=true"), ("-F", "strict=false"))):
            self.before_write()
            self.writes.append(args)
            self.checks["strict"] = args[-1] == "strict=true"
            result = {"id": self.rule["id"], writer.FIELD: self.checks["strict"]}
            self.after_write()
            return ok({"data": {"updateBranchProtectionRule": {"branchProtectionRule": result}}})
        raise AssertionError(f"unexpected API arguments: {args}")


class UpToDateWriterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.state = home / ".finolabs/vibecode" / writer.STATE
        self.forge = Forge()
        self.dialog = mock.Mock(return_value=False)
        self.user_yes = writer.user_yes
        for patcher in (mock.patch.object(os, "environ", {"PATH": "/synthetic/bin"}),
                        mock.patch.object(writer.data_root, "account_home", return_value=home),
                        mock.patch.object(writer, "gh", self.forge), mock.patch.object(writer, "user_yes", self.dialog),
                        mock.patch.object(writer.subprocess, "run", side_effect=AssertionError("unexpected child"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def cli(self, *args, branch=BRANCH):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            rc = writer.main([REPO, "--branch", branch, *args])
        return rc, out.getvalue(), err.getvalue()

    def preview(self, *action):
        rc, text, error = self.cli(*action)
        self.assertEqual(rc, 0, error)
        return re.search(r"Preview SHA-256: ([0-9a-f]{64})", text)[1], text

    def apply(self):
        key, _ = self.preview("--set", "off")
        self.dialog.return_value = True
        rc, out, err = self.cli("--set", "off", "--apply-preview", key)
        self.assertEqual(rc, 0, err)
        return re.search(r"Backup ID: ([0-9a-f]{32})", out)[1]

    def test_preview_and_decline_make_no_write_or_backup(self):
        key, text = self.preview("--set", "off")
        for detail in (REPO, BRANCH, "classic-7", "requiresStrictStatusChecks: true -> false",
                       "enforce_admins", "future_protection", "configured budgets"):
            self.assertIn(detail, text)
        self.dialog.assert_not_called()
        rc, _, err = self.cli("--set", "off", "--apply-preview", key)
        self.assertEqual(rc, 1)
        self.assertIn("did not confirm", err)
        self.dialog.assert_called_once_with(text.rstrip("\n"))
        self.assertFalse(self.state.exists())
        self.assertEqual(self.forge.writes, [])

    def test_flag_or_relayed_yes_cannot_supply_confirmation(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.cli("--set", "off", "--yes")
        self.assertEqual(self.forge.calls, [])
        self.assertFalse(self.state.exists())

    def test_stale_digest_and_target_mismatch_make_no_write(self):
        key, _ = self.preview("--set", "off")
        self.forge.protection["enforce_admins"]["enabled"] = False
        self.assertIn("digest", self.cli("--set", "off", "--apply-preview", key)[2])
        self.forge.repo["nameWithOwner"] = "example-org/other-repo"
        self.assertIn("scope", self.cli("--set", "off", "--apply-preview", key)[2])
        self.dialog.assert_not_called()
        self.assertEqual(self.forge.writes, [])

    def test_valid_digest_for_another_branch_cannot_authorize_this_target(self):
        key, _ = self.preview("--set", "off")
        self.forge.target_branch = self.forge.ref["name"] = self.forge.rule["pattern"] = "other"
        self.forge.rules_url = RULES.replace("release%2Fone", "other")
        self.forge.protection_url = BASE.replace("release%2Fone", "other")
        self.forge.rule["id"] = "classic-other"
        rc, _, err = self.cli("--set", "off", "--apply-preview", key, branch="other")
        self.assertEqual(rc, 1)
        self.assertIn("digest", err)
        self.dialog.assert_not_called()
        self.assertEqual(self.forge.writes, [])

    def test_desktop_requires_an_explicit_yes_and_fails_closed_when_unavailable(self):
        with mock.patch.object(writer.sys, "platform", "darwin"), mock.patch.object(writer.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="Cancel")
            self.assertFalse(self.user_yes("exact preview"))
            self.assertIn('default button "Cancel"', run.call_args.args[0][2])
            self.assertEqual(run.call_args.args[0][-1], "exact preview")
            run.return_value.stdout = "Yes"
            self.assertTrue(self.user_yes("exact preview"))
            run.side_effect = OSError("no desktop")
            self.assertFalse(self.user_yes("exact preview"))

    def test_reread_after_yes_refuses_changed_authority_or_policy(self):
        key, _ = self.preview("--set", "off")

        def revoke(_):
            self.forge.repo["viewerPermission"] = "WRITE"
            return True

        self.dialog.side_effect = revoke
        self.assertIn("permission", self.cli("--set", "off", "--apply-preview", key)[2])
        self.forge.repo["viewerPermission"] = "ADMIN"

        def drift(_):
            self.forge.checks["contexts"].append("security")
            return True

        self.dialog.side_effect = drift
        self.assertIn("changed after preview", self.cli("--set", "off", "--apply-preview", key)[2])
        self.assertEqual(self.forge.writes, [])
        self.assertEqual(list(self.state.glob("*.json")), [])

    def test_unreadable_ambiguous_inherited_and_collection_updates_are_refused(self):
        for endpoint in (RULES, BASE, BASE + "/required_status_checks", "graphql"):
            with self.subTest(endpoint=endpoint):
                self.forge.failures = {endpoint: DENIED}
                self.assertEqual(self.cli("--set", "off")[0], 1)
        self.forge.failures.clear()
        for source, strict in (("Organization", True), ("Repository", False), ("Repository", True)):
            rule = {"type": "required_status_checks", "ruleset_id": 8, "ruleset_source_type": source,
                    "ruleset_source": REPO, "parameters": {"strict_required_status_checks_policy": strict}}
            with self.subTest(source=source, strict=strict):
                self.forge.rules = [rule]
                self.assertIn("ruleset", self.cli("--set", "off")[2])
        self.forge.rules.clear()
        self.forge.rule["pattern"] = "release/*"
        self.assertEqual(self.cli("--set", "off")[0], 1)
        self.forge.rule["pattern"] = BRANCH
        self.forge.rule["branchProtectionRuleConflicts"]["totalCount"] = 1
        self.assertEqual(self.cli("--set", "off")[0], 1)
        self.dialog.assert_not_called()
        self.assertEqual(self.forge.writes, [])

    def test_backup_failure_prevents_the_mutation(self):
        key, _ = self.preview("--set", "off")
        self.dialog.return_value = True
        with mock.patch.object(writer.os, "fsync", side_effect=OSError("synthetic disk failure")):
            rc, _, err = self.cli("--set", "off", "--apply-preview", key)
        self.assertEqual(rc, 1)
        self.assertIn("disk failure", err)
        self.assertEqual(self.forge.writes, [])

    def test_confirmed_apply_backs_up_before_writing_one_field_and_verifies(self):
        initial = copy.deepcopy(self.forge.protection)

        def inspect_backup():
            files = list(self.state.glob("*.json"))
            self.assertEqual(len(files), 1)
            self.assertEqual(stat.S_IMODE(files[0].stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
            saved = json.loads(files[0].read_bytes())
            self.assertIs(saved["before"], True)
            self.assertIs(saved["after"], False)
            self.assertEqual(saved["field"], writer.FIELD)
            self.assertEqual(saved["rule"], "classic-7")
            self.assertNotIn("contexts", saved)
            self.assertNotIn("protection", saved)

        self.forge.before_write = inspect_backup
        backup = self.apply()
        self.assertTrue((self.state / (backup + ".json")).is_file())
        initial["required_status_checks"]["strict"] = False
        self.assertEqual(self.forge.protection, initial)
        self.assertEqual(len(self.forge.writes), 1)
        mutation = self.forge.writes[0]
        inputs = re.search(r"input:\s*\{([^}]+)\}", mutation[2])[1].replace(" ", "")
        self.assertEqual(inputs.split(","), ["branchProtectionRuleId:$id", "requiresStrictStatusChecks:$strict"])
        after_write = self.forge.calls[self.forge.calls.index(mutation) + 1:]
        self.assertEqual([args[0] for args in after_write], [RULES, BASE + "/required_status_checks", "graphql", BASE])

    def test_unreadable_verification_or_changed_protection_is_not_success(self):
        def deny():
            self.forge.failures[BASE] = DENIED

        def drift():
            self.forge.protection["future_protection"]["mode"] = "changed"

        def strict_unchanged():
            self.forge.checks["strict"] = True

        for side_effect in (deny, drift, strict_unchanged):
            with self.subTest(effect=side_effect.__name__):
                self.forge.failures.clear()
                self.forge.checks["strict"] = True
                self.forge.after_write = side_effect
                key, _ = self.preview("--set", "off")
                self.dialog.return_value = True
                rc, out, err = self.cli("--set", "off", "--apply-preview", key)
                self.assertEqual(rc, 1)
                self.assertIn("unverified", err)
                self.assertNotIn("Verified the effective", out)
                self.assertIn("Backup ID:", out)

    def test_undo_needs_a_separate_yes_and_restores_only_the_field(self):
        before = copy.deepcopy(self.forge.protection)
        backup = self.apply()
        key, text = self.preview("--undo", backup)
        self.assertIn("false -> true", text)
        self.assertIn(backup, text)
        self.dialog.return_value = False
        self.assertEqual(self.cli("--undo", backup, "--apply-preview", key)[0], 1)
        self.assertEqual(len(self.forge.writes), 1)
        self.dialog.return_value = True
        rc, out, err = self.cli("--undo", backup, "--apply-preview", key)
        self.assertEqual(rc, 0, err)
        self.assertIn("Verified the effective", out)
        self.assertEqual(self.forge.protection, before)
        self.assertEqual(len(self.forge.writes), 2)
        self.dialog.assert_called_with(text.rstrip("\n"))
        self.assertEqual(self.forge.calls[-1], (BASE,))

    def test_stale_undo_refuses_intervening_changes(self):
        backup = self.apply()
        key, _ = self.preview("--undo", backup)
        self.forge.protection["future_protection"]["mode"] = "different"
        self.assertIn("drift", self.cli("--undo", backup, "--apply-preview", key)[2])
        self.assertFalse(self.forge.checks["strict"])
        self.assertEqual(len(self.forge.writes), 1)

    def test_interrupted_verification_can_undo_only_the_expected_state(self):
        key, _ = self.preview("--set", "off")
        self.dialog.return_value = True
        self.forge.after_write = lambda: self.forge.failures.update({BASE: DENIED})
        rc, out, _ = self.cli("--set", "off", "--apply-preview", key)
        self.assertEqual(rc, 1)
        backup = re.search(r"Backup ID: ([0-9a-f]{32})", out)[1]
        self.forge.failures.clear()
        self.forge.after_write = lambda: None
        undo, _ = self.preview("--undo", backup)
        self.assertEqual(self.cli("--undo", backup, "--apply-preview", undo)[0], 0)
        self.assertTrue(self.forge.checks["strict"])


if __name__ == "__main__":
    unittest.main()
