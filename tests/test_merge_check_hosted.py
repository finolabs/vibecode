"""Tests for skills/review-gate/scripts/merge_check.py: local receipts and the hosted status."""

import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import HEAD, OLD, WRITERS, mc, pr, run


class LocalReceiptTest(unittest.TestCase):
    """The local receipt stands in for hosted checks only when the mode is on and repository, head and digest match."""

    def setUp(self):
        from tests.data_root_fixture import account
        root = Path(__file__).resolve().parent.parent
        scratch = root / ".finolabs/tmp"  # git-ignored; keeps test files inside the checkout
        scratch.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = account(self, base / "home")
        env = patch.dict(os.environ, {"HOME": str(self.home)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.host = self.home / ".finolabs/vibecode/host.md"
        self.host.parent.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.repo = self.init(base / "repo", "https://github.com/acme/demo.git")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        scripts = root / "skills/review-gate/scripts"
        for name in ("checks_list", "project_progress"):
            loaded = importlib.util.spec_from_file_location(name + "_for_receipt", scripts / (name + ".py"))
            module = importlib.util.module_from_spec(loaded)
            loaded.loader.exec_module(module)
            setattr(self, {"checks_list": "cl", "project_progress": "project"}[name], module)
        self.code = self.project.repository_code(self.repo)
        self.checks = [("lint", ["make", "lint"]), ("test", ["make", "test"])]
        self.store(self.checks, receipt=True)

    def git(self, folder, *argv):
        env = {"HOME": str(self.home), "PATH": os.defpath + ":/usr/local/bin:/opt/homebrew/bin",
               "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", *argv], cwd=folder, env=env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def init(self, folder, origin=None):
        folder.mkdir(parents=True)
        self.git(folder, "init", "-q", "-b", "main")
        self.git(folder, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.com",
                 "commit", "-q", "--allow-empty", "-m", "Start")
        if origin:
            self.git(folder, "remote", "add", "origin", origin)
        return folder

    def store(self, checks, receipt):
        self.store_file(checks, receipt)

    def receipt(self, head=HEAD, checks=None, code=None):
        record = self.cl.write_receipt(self.code, head, self.cl.list_digest(checks or self.checks))
        if code:
            path = self.home / ".finolabs/vibecode/state/checks-receipts" / self.code / (head + ".json")
            path.write_text(json.dumps(dict(record, code=code)))

    def evaluate(self, data, repo="acme/demo"):
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, local_receipt=mc.local_receipt, repo=repo)

    def checks_line(self, lines):
        return next(line for line in lines if "checks:" in line)

    def test_a_matching_receipt_stands_in_for_missing_or_failing_hosted_checks(self):
        self.receipt()
        for rollup in ([], [{"name": "validate", "conclusion": "FAILURE"}]):
            with self.subTest(rollup=rollup):
                ok, lines = self.evaluate(pr(checks=rollup))
                self.assertTrue(ok, lines)
                self.assertEqual(self.checks_line(lines), f"ok    checks: local receipt ({HEAD[:12]})")

    def test_a_receipt_at_another_head_does_not_count(self):
        self.receipt(head=OLD)
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported; local receipt: no local receipt")

    def test_each_mismatch_blocks_as_today_and_says_which(self):
        cases = {
            "another check list": dict(checks=[("lint", ["make", "lint"])]),
            "another repository": dict(code="0" * 8 if self.code != "0" * 8 else "1" * 8),
        }
        for reason, args in cases.items():
            with self.subTest(reason):
                self.receipt(**args)
                ok, lines = self.evaluate(pr(checks=[]))
                self.assertFalse(ok)
                self.assertEqual(self.checks_line(lines),
                                 f"BLOCK checks: none reported; local receipt: local receipt is for {reason}")

    def test_no_or_an_invalid_receipt_blocks(self):
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported; local receipt: no local receipt")
        self.receipt()
        path = self.home / ".finolabs/vibecode/state/checks-receipts" / self.code / (HEAD + ".json")
        path.write_text('{"kind": "checks"}')
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertIn("local receipt unreadable or invalid", self.checks_line(lines))

    def test_with_the_mode_off_nothing_changes(self):
        self.receipt()
        self.store(self.checks, receipt=False)
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")
        self.assertEqual(lines, run(pr(checks=[]))[1])

    def test_an_invalid_project_file_is_mode_off(self):
        import hashlib
        self.receipt()
        raw = json.dumps({"version": 1, "checks": [{"name": "test", "argv": ["sh", "-c", "x"]}],
                          "local_receipt": True}).encode()
        (self.repo / ".finolabs/vibecode/checks.json").write_bytes(raw)
        self.cl.write_approved(self.code, hashlib.sha256(raw).hexdigest(),
                                  self.cl.store.identity_digest(self.cl.layout(self.repo)[0]))
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")

    def store_file(self, checks, receipt, approve=True):
        import hashlib
        raw = self.cl.render_project([[name, argv] for name, argv in checks], receipt)
        folder = self.repo / ".finolabs/vibecode"
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        (folder / "checks.json").write_bytes(raw)
        os.chmod(folder / "checks.json", 0o600)
        if approve:
            self.cl.write_approved(self.code, hashlib.sha256(raw).hexdigest(),
                                  self.cl.store.identity_digest(self.cl.layout(self.repo)[0]))

    def test_a_legacy_section_never_turns_the_mode_on(self):
        (self.repo / ".finolabs/vibecode/checks.json").unlink()
        self.cl.remove_approved(self.code)
        lines = "".join("- %s: %s = %s\n" % (self.code, name, json.dumps(argv, separators=(",", ":")))
                        for name, argv in self.checks)
        self.host.write_text("# Host\n\n## Checks\n\n" + lines + "- %s: local-receipt = on\n" % self.code)
        self.receipt()
        self.assertFalse(self.cl.receipt_mode(self.code, root=self.repo))
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")

    def test_an_unapproved_project_file_is_mode_off(self):
        self.store_file(self.checks, receipt=True, approve=False)
        self.cl.remove_approved(self.code)
        self.receipt()
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")

    def test_passing_hosted_checks_never_replace_a_required_receipt(self):
        """Throughput C3: with the mode on, a green hosted rollup cannot make absent or mismatched proof pass."""
        ok, lines = self.evaluate(pr())
        self.assertFalse(ok, lines)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: all passed; local receipt: no local receipt")
        self.receipt(checks=[("lint", ["make", "lint"])])
        ok, lines = self.evaluate(pr())
        self.assertFalse(ok, lines)
        self.assertIn("local receipt is for another check list", self.checks_line(lines))
        self.receipt()
        ok, lines = self.evaluate(pr())
        self.assertTrue(ok, lines)
        self.assertEqual(self.checks_line(lines), f"ok    checks: all passed; local receipt ({HEAD[:12]})")

    def test_running_hosted_checks_are_never_replaced_by_the_receipt(self):
        self.receipt()
        def never(head, repo):
            raise AssertionError("receipt read while hosted checks are running")
        for check in ({"name": "validate", "status": "IN_PROGRESS", "conclusion": None},
                      {"name": "validate", "status": "QUEUED", "conclusion": ""},
                      {"context": "legacy", "state": "PENDING"}):
            with self.subTest(check=check):
                ok, lines = mc.evaluate(pr(checks=[check]), lambda who: who in WRITERS, adopted=False,
                                        local_receipt=never, repo="acme/demo")
                self.assertFalse(ok)
                self.assertTrue(self.checks_line(lines).startswith("BLOCK checks: "), lines)
                self.assertTrue(self.checks_line(lines).endswith(
                    "; local receipt: not used while hosted checks are still running"), lines)

    def test_outside_a_repository_the_mode_is_off(self):
        os.chdir(self.home)
        self.receipt()
        self.assertIsNone(mc.local_receipt(HEAD, "acme/demo"))

    # The receipt is bound to the repository the merge check targets

    def test_another_repository_sharing_the_head_is_not_satisfied_by_this_receipt(self):
        other = self.init(self.base / "other", "https://github.com/acme/other.git")
        self.assertNotEqual(self.project.repository_code(other), self.code)
        self.receipt()  # mode on, list and receipt for repository A (acme/demo) only
        ok, lines = self.evaluate(pr(checks=[]), repo="acme/other")  # run from A against B
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")
        # A's mode is not B's: a green pull request of B is not blocked for want of A's receipt.
        ok, lines = self.evaluate(pr(), repo="acme/other")
        self.assertEqual(self.checks_line(lines), "ok    checks: all passed")

    def test_a_linked_worktree_of_the_same_repository_matches(self):
        linked = self.base / "linked"
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
        self.assertEqual(self.project.repository_code(linked), self.code)
        self.receipt()
        os.chdir(linked)
        ok, lines = self.evaluate(pr(checks=[]), repo="ACME/Demo")
        self.assertTrue(ok, lines)
        self.assertEqual(self.checks_line(lines), f"ok    checks: local receipt ({HEAD[:12]})")

    def test_each_github_remote_form_is_parsed(self):
        forms = ("https://github.com/acme/demo", "https://github.com/acme/demo.git", "https://github.com/acme/demo/",
                 "git" "@github.com:acme/demo.git", "git" "@github.com:acme/demo", "ssh://git" "@github.com/acme/demo.git",
                 "https://GitHub.com/Acme/Demo.git")
        for url in forms:
            with self.subTest(url):
                self.assertEqual(mc.origin_repository(url), ("acme", "demo"))
        for url in ("https://gitlab.com/acme/demo.git", "https://github.com.evil.example/acme/demo",
                    "https://github.com/acme/demo/extra", "file:///tmp/acme/demo", "git" "@github.com:acme",
                    "https://user" "@github.com/acme/demo", "", "https://github.com/acme/..", "https://github.com/acme/.git"):
            with self.subTest(url):
                self.assertIsNone(mc.origin_repository(url))

    def test_a_missing_odd_or_ambiguous_origin_is_not_consulted(self):
        self.receipt()
        cases = {
            "missing": lambda: self.git(self.repo, "remote", "remove", "origin"),
            "not github": lambda: self.git(self.repo, "remote", "set-url", "origin", "https://gitlab.com/acme/demo.git"),
            "two urls": lambda: self.git(self.repo, "config", "--add", "remote.origin.url", "git" "@github.com:acme/fork.git"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                try:
                    change()
                    ok, lines = self.evaluate(pr(checks=[]))
                    self.assertFalse(ok)
                    self.assertEqual(self.checks_line(lines),
                                     "BLOCK checks: none reported; local receipt: checkout is not acme/demo")
                finally:
                    subprocess.run(["git", "-C", str(self.repo), "remote", "remove", "origin"], capture_output=True)
                    self.git(self.repo, "remote", "add", "origin", "https://github.com/acme/demo.git")

    def test_the_effective_origin_decides_not_the_raw_config_value(self):
        self.receipt()
        fork = "https://github.com/acme/fork.git"
        included = self.base / "included.gitconfig"
        included.write_text('[remote "origin"]\n\turl = ' + fork + "\n")

        def worktree_url():
            linked = self.base / "wt-config"
            self.git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
            self.git(self.repo, "config", "extensions.worktreeConfig", "true")
            self.git(linked, "config", "--worktree", "remote.origin.url", fork)
            os.chdir(linked)
        cases = {
            "insteadOf to a fork": lambda: self.git(self.repo, "config", "url." + fork + ".insteadOf",
                                                    "https://github.com/acme/demo.git"),
            "push url differs": lambda: self.git(self.repo, "config", "remote.origin.pushurl", fork),
            "second url from an include": lambda: self.git(self.repo, "config", "include.path", str(included)),
            "worktree-specific url": worktree_url,
        }
        # A fork that both the fetch and push URLs resolve to is another repository: the receipt is not consulted and
        # hosted checks decide; a split or doubled origin is ambiguous and blocks naming it.
        expected = {"insteadOf to a fork": "BLOCK checks: none reported"}
        for name, change in cases.items():
            with self.subTest(name):
                try:
                    change()
                    ok, lines = self.evaluate(pr(checks=[]))
                    self.assertFalse(ok)
                    self.assertEqual(self.checks_line(lines), expected.get(
                        name, "BLOCK checks: none reported; local receipt: checkout is not acme/demo"))
                finally:
                    os.chdir(self.repo)
                    for key in ("url." + fork + ".insteadOf", "remote.origin.pushurl", "include.path",
                                "extensions.worktreeConfig"):
                        subprocess.run(["git", "-C", str(self.repo), "config", "--unset-all", key], capture_output=True)
                    subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", "--force",
                                    str(self.base / "wt-config")], capture_output=True)

    def test_matching_fetch_and_push_urls_in_other_forms_match(self):
        self.receipt()
        self.git(self.repo, "remote", "set-url", "origin", "git" "@github.com:Acme/Demo.git")
        self.git(self.repo, "config", "remote.origin.pushurl", "ssh://git" "@github.com/acme/demo.git")
        ok, lines = self.evaluate(pr(checks=[]), repo="acme/DEMO")
        self.assertTrue(ok, lines)

    def test_main_binds_the_receipt_to_the_repo_argument(self):
        seen = []

        def spy(head, repo):
            seen.append((head, repo))
            return False, "spied"
        data = dict(pr(checks=[]), baseRefOid=OLD)
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", spy), \
                patch("sys.stdout", new_callable=__import__("io").StringIO):
            self.assertEqual(mc.main(["7", "--repo", "acme/other"]), 1)
        self.assertEqual(seen, [(HEAD, "acme/other")])


class CiContextTest(unittest.TestCase):
    """--ci-context: the hosted merge-check status ignores itself, accepts BLOCKED, waits with exit 3."""

    def main(self, data, *extra):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        receipts = []
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", lambda head, repo: receipts.append(head) or (True, "x")), \
                patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        return code, out.getvalue(), receipts

    def test_own_failing_status_is_ignored_and_blocked_state_accepted(self):
        checks = [{"name": "validate", "conclusion": "SUCCESS"}, {"context": "merge-check", "state": "FAILURE"}]
        code, out, _ = self.main(pr(checks=checks, merge_state="BLOCKED"), "--ci-context", "merge-check")
        self.assertEqual(code, 0, out)
        self.assertIn("MERGE OK", out)
        code, out, _ = self.main(pr(checks=checks, merge_state="BLOCKED"))
        self.assertEqual(code, 1, out)

    def test_other_running_check_is_pending_and_failures_still_block(self):
        running = [{"name": "validate", "status": "IN_PROGRESS"}, {"context": "merge-check", "state": "PENDING"}]
        code, out, _ = self.main(pr(checks=running, merge_state="BLOCKED"), "--ci-context", "merge-check")
        self.assertEqual(code, 3, out)
        self.assertIn("MERGE PENDING", out)
        failed = [{"name": "validate", "conclusion": "FAILURE"}]
        self.assertEqual(self.main(pr(checks=failed), "--ci-context", "merge-check")[0], 1)
        code, out, _ = self.main(pr(comments=[], checks=[{"name": "validate", "conclusion": "SUCCESS"}]),
                                 "--ci-context", "merge-check")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.main(pr(merge_state="BEHIND"), "--ci-context", "merge-check")[0], 1)

    def test_no_local_receipt_and_bad_flags_refuse(self):
        code, out, receipts = self.main(pr(checks=[]), "--ci-context", "merge-check")
        self.assertEqual((code, receipts), (1, []), out)
        for extra in (["--ci-context", "Merge Check"], ["--ci-context", "merge-check", "--lane"],
                      ["--ci-context", "merge-check", "--independent"]):
            self.assertEqual(self.main(pr(), *extra)[0], 2, extra)


if __name__ == "__main__":
    unittest.main()
