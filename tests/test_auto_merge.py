"""Tests for skills/review-gate/scripts/auto_merge.py and the user-scope line in review_config.py."""

import datetime
import hashlib
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/review-gate/scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

HEAD = "a" * 40
MERGE = "e" * 40
TODAY = datetime.date(2026, 11, 30)


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


import review_config  # noqa: E402  (the copy merge_check.py and auto_merge.py import)


class UserLineTest(unittest.TestCase):
    """`- Auto-merge: on (YYYY-MM-DD)` under `## Reviews`, read strictly; anything else is off."""

    def test_on_only_for_one_exact_line_with_a_real_past_date(self):
        on = "## Reviews\n- Rework limit: 3\n- Auto-merge: on (2026-11-30)\n"
        self.assertTrue(review_config.auto_merge(on, today=TODAY))
        for text in ("", "synthetic", "## Reviews\n- Auto-merge: off (2026-11-30)\n",
                     "## Reviews\n- Auto-merge: on\n", "## Reviews\n- Auto-merge: On (2026-11-30)\n",
                     "## Reviews\n- Auto-merge: on (2999-01-01)\n", "## Reviews\n- Auto-merge: on (2026-02-30)\n",
                     on + "- Auto-merge: on (2026-11-29)\n", "## afk\n- Auto-merge: on (2026-11-30)\n",
                     "## Reviews\n- Auto-merge: on (2026-11-30) extra\n",
                     "## Reviews\n```\n- Auto-merge: on (2026-11-30)\n```\n"):
            with self.subTest(text=text):
                self.assertFalse(review_config.auto_merge(text, today=TODAY))

    def test_delegate_and_root_copies_match(self):
        for path in (ROOT / "scripts/review_config.py", ROOT / "skills/delegate/scripts/review_config.py"):
            self.assertEqual(path.read_bytes(), (SCRIPTS / "review_config.py").read_bytes(), path)


class EffectiveTest(unittest.TestCase):
    """Project scope (approved, bound, origin equals --repo) wins over user scope; any doubt is off."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.home = account(self, base / "home")
        self.data = self.home / ".finolabs/vibecode"
        self.data.mkdir(parents=True)
        self.addCleanup(mock.patch.stopall)
        self.am = module("auto_merge_test", SCRIPTS / "auto_merge.py")
        self.pp = module("project_progress_auto_merge", SCRIPTS / "project_progress.py")
        self.repo = base / "demo"
        (self.repo / ".git/info").mkdir(parents=True)
        self.origin("https://github.com/Acme/Demo.git")
        self.user = ""

    def origin(self, url, push=None):
        (self.repo / ".git/config").write_text('[core]\n\tbare = false\n[remote "origin"]\n\turl = %s\n%s'
                                               '\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
                                               % (url, '\tpushurl = %s\n' % push if push else ''))

    def effective(self, repo="acme/demo", cwd=None):
        with mock.patch.object(self.am.review_config, "host_text", return_value=self.user):
            return self.am.effective(repo, cwd=cwd or self.repo)

    def test_off_by_default_and_user_line_turns_it_on(self):
        self.assertEqual(self.effective(), ("off", "user"))
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        self.assertEqual(self.effective(), ("on", "user"))

    def test_project_overrides_user_both_ways(self):
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "off"))
        self.assertEqual(self.effective(), ("off", "project"))
        self.user = ""
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "on"))
        self.assertEqual(self.effective(), ("on", "project"))
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", None))
        self.assertEqual(self.effective(), ("off", "user"))

    def test_project_value_counts_only_for_the_origin_repository(self):
        elsewhere = ("off", "run it from a checkout of that repository")
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        self.assertEqual(self.effective("acme/other"), elsewhere)  # its project value cannot be read from here
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "off"))
        self.assertEqual(self.effective("acme/other"), elsewhere)
        self.assertEqual(self.effective("ACME/Demo"), ("off", "project"))

    def test_project_grant_is_bound_to_the_consented_repository(self):
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "off"))
        again = ("off", "auto-merge needs setup again for this origin")
        # A repointed checkout keeps no grant and never falls back to user scope, for --repo old or new.
        self.origin("https://github.com/acme/fork.git")
        self.assertEqual(self.effective("acme/fork"), again)
        self.assertEqual(self.effective(), again)
        # Fetch and push must name the one bound repository; an unreadable origin is off too.
        self.origin("https://github.com/acme/demo.git", push="https://github.com/acme/fork.git")
        self.assertEqual(self.effective(), again)
        self.origin("https://example.com/acme/demo.git")
        self.assertEqual(self.effective(), again)
        (self.repo / ".git/config").write_text('[core]\n\tbare = false\n')
        self.assertEqual(self.effective(), again)

    def test_setup_refuses_an_origin_that_pushes_elsewhere_or_cannot_be_read(self):
        self.origin("https://github.com/acme/demo.git", push="https://github.com/acme/fork.git")
        with self.assertRaises(ValueError):
            self.pp.set_setting(self.repo, "auto-merge", "on")
        self.origin("https://example.com/acme/demo.git")
        with self.assertRaises(ValueError):
            self.pp.set_setting(self.repo, "auto-merge", "on")
        self.origin("https://github.com/acme/demo.git")
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "on"))
        self.assertEqual(self.am.store.read_record(self.am.store.code_of(self.repo))["target"], "github.com/acme/demo")
        # Another key keeps the binding; only a new auto-merge consent binds the new origin.
        self.origin("https://github.com/acme/fork.git")
        self.assertTrue(self.pp.set_setting(self.repo, "parallel", "2"))
        self.assertEqual(self.am.store.read_record(self.am.store.code_of(self.repo))["target"], "github.com/acme/demo")
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "on"))
        self.assertEqual(self.am.store.read_record(self.am.store.code_of(self.repo))["target"], "github.com/acme/fork")
        self.assertEqual(self.effective("acme/fork"), ("on", "project"))

    def test_a_new_origin_never_moves_the_away_settings_binding(self):
        store = self.am.store
        ident = store.identity(self.repo)[1]
        self.assertTrue(store.write_setting(ident.checkout, "autopilot", {"mode": "open"}, ident=ident))
        self.origin("https://github.com/acme/fork.git")
        with self.assertRaises(ValueError):
            self.pp.set_setting(self.repo, "auto-merge", "on")
        self.origin("https://github.com/acme/demo.git")
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "on"))
        self.origin("https://github.com/acme/fork.git")
        with self.assertRaises(ValueError):
            store.write_setting(ident.checkout, "autopilot", {"mode": "strict"}, ident=ident)

    def test_missing_or_unreadable_user_config_is_off(self):
        self.user = ""
        self.assertEqual(self.effective(), ("off", "user"))
        with mock.patch.object(self.am.review_config.dr, "read_data", side_effect=OSError("unreadable")), \
                mock.patch.object(self.am.review_config.dr, "consent_root", return_value=self.data):
            self.assertEqual(self.am.effective("acme/demo", cwd=self.repo), ("off", "user"))

    def test_unapproved_or_broken_project_file_never_turns_it_on(self):
        folder = self.repo / ".finolabs/vibecode"
        folder.mkdir(parents=True)
        (folder / "settings.json").write_text(json.dumps({"version": 1, "auto-merge": "on"}) + "\n")
        os.chmod(folder / "settings.json", 0o600)
        self.assertEqual(self.effective(), ("off", "user"))  # shipped by the repository: never approved
        (folder / "settings.json").unlink()
        self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "on"))
        (folder / "settings.json").write_text(json.dumps({"version": 1, "auto-merge": "on"}, indent=1) + "\n")
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        self.assertEqual(self.effective(), ("off", "project settings need setup again"))

    def test_outside_its_checkout_it_is_off_even_with_user_scope_on(self):
        outside = Path(self.tmp.name).resolve() / "plain"
        outside.mkdir()
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(outside.parent)}):
            self.assertEqual(self.effective(cwd=outside), ("off", "run it from a checkout of that repository"))
        self.origin("https://github.com/acme/demo.git", push="https://github.com/acme/fork.git")
        self.assertEqual(self.effective(), ("off", "run it from a checkout of that repository"))
        self.origin("https://github.com/acme/demo.git")
        self.assertEqual(self.effective(), ("on", "user"))
        with mock.patch.object(self.am.store, "identity", side_effect=RuntimeError("boom")):
            self.assertEqual(self.effective(), ("off", "unknown"))
        for repo in ("", "acme", "acme/demo/x", "../x"):
            self.assertEqual(self.effective(repo), ("off", "unknown"), repo)

    def test_state_command_prints_the_value_and_source(self):
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        out = io.StringIO()
        with mock.patch.object(self.am.review_config, "host_text", return_value=self.user), \
                mock.patch("os.getcwd", return_value=str(self.repo)), mock.patch("sys.stdout", out):
            self.assertEqual(self.am.main(["state", "--repo", "acme/demo"]), 0)
        self.assertEqual(out.getvalue(), "auto-merge: on (user)\n")


class RecordTest(unittest.TestCase):
    """One metadata-only record per observed merge, in the private state folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name).resolve() / "home")
        self.data = self.home / ".finolabs/vibecode"
        self.data.mkdir(parents=True)
        self.addCleanup(mock.patch.stopall)
        self.am = module("auto_merge_record", SCRIPTS / "auto_merge.py")
        self.log = self.data / "state/auto-merge/merges.jsonl"

    def record(self, answer, *extra, repo="acme/demo", head=HEAD, kinds="code,security"):
        out = io.StringIO()
        with mock.patch.object(self.am, "gh", return_value=json.dumps(answer)) as gh, mock.patch("sys.stdout", out):
            code = self.am.main(["record", "--repo", repo, "--pr", "7", "--head", head, "--kinds", kinds, *extra])
        return code, out.getvalue(), gh

    def merged(self, head=HEAD, merge=MERGE, state="MERGED"):
        return {"state": state, "headRefOid": head, "mergeCommit": {"oid": merge} if merge else None}

    def test_records_the_observed_merge_with_a_hashed_repository(self):
        code, out, gh = self.record(self.merged(), kinds="security,code")
        self.assertEqual(code, 0, out)
        self.assertEqual(out, "Auto-merged #7 at %s as %s (reviews: code, security).\n" % (HEAD[:12], MERGE[:12]))
        args = gh.call_args[0]
        self.assertEqual(args[:5], ("pr", "view", "7", "--repo", "acme/demo"))
        [line] = self.log.read_text().splitlines()
        entry = json.loads(line)
        self.assertEqual(set(entry), {"time", "repo", "pr", "head", "merge", "kinds"})
        self.assertEqual(entry["repo"], hashlib.sha256(b"acme/demo").hexdigest()[:16])
        self.assertEqual((entry["pr"], entry["head"], entry["merge"], entry["kinds"]),
                         (7, HEAD, MERGE, ["code", "security"]))
        self.assertNotIn("acme", self.log.read_text())
        self.assertEqual(stat.S_IMODE(self.log.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.log.parent.stat().st_mode), 0o700)

    def test_refuses_without_an_observed_merge_of_that_head(self):
        for answer in (self.merged(state="OPEN"), self.merged(head="b" * 40), self.merged(merge=None),
                       self.merged(merge="xyz"), {"state": "MERGED"}):
            with self.subTest(answer=answer):
                code, out, _ = self.record(answer)
                self.assertEqual(code, 1, out)
                self.assertFalse(self.log.exists())

    def test_refuses_bad_arguments_before_calling_gh(self):
        for extra in ({"kinds": ""}, {"kinds": "code,lint"}, {"kinds": "code,code"}, {"head": "A" * 40},
                      {"head": "a" * 39}, {"repo": "acme"}, {"repo": "acme/demo/x"}):
            with self.subTest(extra=extra):
                code, _, gh = self.record(self.merged(), **extra)
                self.assertEqual(code, 2)
                gh.assert_not_called()

    def test_keeps_at_most_500_records_and_log_filters_by_repository(self):
        self.log.parent.mkdir(parents=True, mode=0o700)
        old = [json.dumps({"time": "2026-11-01T00:00:00Z", "repo": "0" * 16, "pr": n, "head": HEAD, "merge": MERGE,
                           "kinds": ["docs"]}) for n in range(1, 501)]
        self.log.write_text("\n".join(old) + "\n")
        os.chmod(self.log, 0o600)
        self.assertEqual(self.record(self.merged())[0], 0)
        lines = self.log.read_text().splitlines()
        self.assertEqual(len(lines), 500)
        self.assertEqual(json.loads(lines[0])["pr"], 2)
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.assertEqual(self.am.main(["log", "--repo", "acme/demo"]), 0)
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertIn("#7", out.getvalue())

    def test_an_unsafe_log_is_refused_and_left_alone(self):
        self.log.parent.mkdir(parents=True, mode=0o700)
        self.log.write_text("not json\n")
        os.chmod(self.log, 0o600)
        code, out, _ = self.record(self.merged())
        self.assertEqual(code, 1, out)
        self.assertEqual(self.log.read_text(), "not json\n")


if __name__ == "__main__":
    unittest.main()
