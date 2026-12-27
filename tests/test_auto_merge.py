"""Tests for skills/review-gate/scripts/auto_merge.py and the user-scope line in review_config.py."""

import datetime
import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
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


import review_config  # noqa: E402  (the copy merge_check.py imports)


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
        (self.data / "host.md").write_text(self.user)
        return self.am.effective(repo, cwd=cwd or self.repo)

    def test_off_by_default_and_user_line_turns_it_on(self):
        self.assertEqual(self.effective(), ("off", "user"))
        self.user = "## Reviews\n- Auto-merge: on (2026-11-30)\n"
        self.assertEqual(self.effective(), ("on", "user"))

    def test_settings_user_scope_and_project_override(self):
        path = self.data / "settings.json"
        path.write_text(json.dumps({"schema": 1, "converted": "2026-12-01",
                                    "reviews": {"auto_merge": {"value": "on", "date": "2026-11-30"}}}))
        path.chmod(0o600)
        self.user = "## Reviews\n- Auto-merge: off (2026-11-30)\n"
        with mock.patch.object(self.am.settings, "_TEST_JSON_PATH", True):
            self.assertEqual(self.effective(), ("on", "user"))
            self.assertTrue(self.pp.set_setting(self.repo, "auto-merge", "off"))
            self.assertEqual(self.effective(), ("off", "project"))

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
        with mock.patch.object(self.am.dr, "read_data", side_effect=OSError("unreadable")), \
                mock.patch.object(self.am.dr, "consent_root", return_value=self.data):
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
        (self.data / "host.md").write_text(self.user)
        with mock.patch("os.getcwd", return_value=str(self.repo)), mock.patch("sys.stdout", out):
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

    def test_help_describes_the_comma_separated_kinds(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", out), self.assertRaises(SystemExit) as exit:
            self.am.main(["record", "--help"])
        self.assertEqual(exit.exception.code, 0)
        self.assertRegex(out.getvalue(), r"--kinds KINDS\s+comma-separated list")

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


# Shared binding fixtures (docs/specs/dashboard-metrics.md, "Repository binding"); test_merge_check.py stubs the
# binding and these drive it for real.
SCOPE = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0",
         "GIT_CONFIG_VALUE_0", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG", "XDG_CONFIG_HOME", "GIT_DIR", "GIT_WORK_TREE",
         "GIT_COMMON_DIR")
REWRITE = '[url "https://github.com/other/"]\n\tinsteadOf = https://github.com/acme/\n'


def make_checkout(root, url="https://github.com/acme/demo.git", push=None, extra=""):
    for folder in ("info", "objects", "refs/heads"):
        (root / ".git" / folder).mkdir(parents=True, exist_ok=True)
    (root / ".git/HEAD").write_text("ref: refs/heads/main\n")
    (root / ".git/config").write_text('[core]\n\tbare = false\n[remote "origin"]\n\turl = %s\n%s'
                                      '\tfetch = +refs/heads/*:refs/remotes/origin/*\n%s'
                                      % (url, '\tpushurl = %s\n' % push if push else '', extra))


class BindingCase(unittest.TestCase):
    """A temporary account, a fixture checkout and an environment with no Git scope variable and the test's HOME."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.home = account(self, self.base / "home")
        self.data = self.home / ".finolabs/vibecode"
        self.data.mkdir(parents=True)
        self.addCleanup(mock.patch.stopall)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("GIT_") and k not in ("XDG_CONFIG_HOME", "FNL_METRICS", "FNL_STATE_DIR")}
        env["HOME"] = str(self.home)
        mock.patch.dict(os.environ, env, clear=True).start()
        self.am = module("auto_merge_binding", SCRIPTS / "auto_merge.py")
        self.repo = self.base / "demo"
        make_checkout(self.repo)
        self.git = self.am.trusted_git()

    def need_git(self):
        if self.git is None:
            self.skipTest("the platform's fixed git (%s) is absent or not trusted here" % self.am.git_candidate())

    def system_rewrites(self):
        done = subprocess.run([self.git, "config", "--system", "--get-regexp", "insteadof"], capture_output=True,
                              text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(self.home)}, check=False)
        return bool(done.stdout.strip())

    def bound(self, cwd=None):
        return self.am.merge_binding("acme/demo", str(cwd or self.repo))


class MergeBindingTest(BindingCase):
    def test_fixture_checkouts(self):
        self.need_git()
        if self.system_rewrites():
            self.skipTest("the system git config rewrites URLs (git config --system --get-regexp insteadof)")
        self.assertTrue(self.bound())
        self.assertTrue(self.am.merge_binding("ACME/Demo", str(self.repo)))
        cases = {
            "local insteadOf": lambda: make_checkout(self.repo, extra=REWRITE),
            "global insteadOf": lambda: (self.home / ".gitconfig").write_text(REWRITE),
            "xdg-path insteadOf": lambda: ((self.home / ".config/git").mkdir(parents=True, exist_ok=True),
                                           (self.home / ".config/git/config").write_text(REWRITE)),
            "push url elsewhere": lambda: make_checkout(self.repo, push="https://github.com/acme/fork.git"),
            "another repository": lambda: make_checkout(self.repo, url="https://github.com/acme/other.git"),
        }
        for name, prepare in cases.items():
            with self.subTest(name):
                make_checkout(self.repo)
                for path in (self.home / ".gitconfig", self.home / ".config/git/config"):
                    if path.exists():
                        path.unlink()
                prepare()
                self.assertFalse(self.bound())
        outside = self.base / "plain"
        outside.mkdir()
        self.assertFalse(self.bound(outside))

    def test_scope_variables_refuse_before_any_git(self):
        for name in SCOPE:
            with self.subTest(name), mock.patch.dict(os.environ, {name: "x"}), \
                    mock.patch.object(self.am.subprocess, "run", side_effect=AssertionError("git ran")) as run, \
                    mock.patch.object(self.am.store, "identity", side_effect=AssertionError("read")) as ident:
                self.assertFalse(self.bound())
                run.assert_not_called()
                ident.assert_not_called()

    def test_a_checkout_local_git_never_runs(self):
        marker = self.base / "ran"
        script = "#!/bin/sh\necho x > %s\nexit 0\n" % marker
        outside = self.base / "outbin"
        for folder in (self.repo, self.repo / "sub", outside):
            folder.mkdir(exist_ok=True)
            (folder / "git").write_text(script)
            os.chmod(folder / "git", 0o755)
        (self.repo / "linkbin").symlink_to(outside)
        here = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, here)
        rest = "/usr/bin:/bin"
        for entries in ([str(self.repo / "sub")], ["sub"], ["."], [""], [str(self.repo / "linkbin")]):
            with self.subTest(entries=entries), mock.patch.dict(os.environ, {"PATH": ":".join(entries + [rest])}):
                self.assertEqual(self.bound(), self.git is not None and not self.system_rewrites())
                self.assertFalse(marker.exists())
                self.assertEqual(self.am.trusted_git(), self.git)
                self.assertIn(self.am.git_candidate(), (self.am.GIT_DARWIN, self.am.GIT_OTHER))

    def test_binding_origin_environment_is_exact(self):
        answer = subprocess.CompletedProcess([], 0, stdout="https://github.com/acme/demo.git\n", stderr="")
        with mock.patch.dict(os.environ, {"GIT_TRACE2_EVENT": "/tmp/x", "SECRET_LIKE": "y"}), \
                mock.patch.object(self.am.subprocess, "run", return_value=answer) as run:
            self.assertEqual(self.am.binding_origin(self.repo, "/fixed/git"), ("acme", "demo"))
        self.assertEqual(run.call_count, 2)
        for call, mode in zip(run.call_args_list, ([], ["--push"])):
            self.assertEqual(call.args[0], ["/fixed/git", "-c", "core.fsmonitor=false", "-C", str(self.repo), "remote",
                                            "get-url", *mode, "--all", "origin"])
            self.assertEqual(call.kwargs["env"], {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "GIT_TRACE2": "0",
                                                  "GIT_TRACE2_EVENT": "0", "GIT_TRACE2_PERF": "0"})

    def test_trace2_targets_in_the_global_config_write_nothing(self):
        self.need_git()
        if self.system_rewrites():
            self.skipTest("the system git config rewrites URLs")
        traces = [self.base / name for name in ("event", "normal", "perf")]
        (self.home / ".gitconfig").write_text("[trace2]\n\teventTarget = %s\n\tnormalTarget = %s\n\tperfTarget = %s\n"
                                              % tuple(traces))
        self.assertEqual(self.am.binding_origin(self.repo, self.git), ("acme", "demo"))
        self.assertTrue(self.bound())
        for path in traces:
            self.assertFalse(path.exists(), path)

    def test_both_writers_agree_on_every_fixture(self):
        sys.path.insert(0, str(SCRIPTS))
        import fnl_metrics
        import merge_check
        fnl_metrics.write_consent(90)
        state = self.data / "state"

        def written():
            lines = []
            for path in state.glob("events-*.jsonl"):
                lines += [json.loads(line) for line in path.read_text().splitlines()]
                path.unlink()
            return lines

        fixtures = {"plain": lambda: None, "local insteadOf": lambda: make_checkout(self.repo, extra=REWRITE),
                    "global insteadOf": lambda: (self.home / ".gitconfig").write_text(REWRITE),
                    "push elsewhere": lambda: make_checkout(self.repo, push="https://github.com/acme/fork.git"),
                    "another repository": lambda: make_checkout(self.repo, url="https://github.com/acme/other.git"),
                    # PR 423 follow-up: the XDG global rewrite and a folder that is not a checkout, as in
                    # MergeBindingTest; a prepare that returns a folder runs both writers there.
                    "xdg-path insteadOf": lambda: ((self.home / ".config/git").mkdir(parents=True, exist_ok=True),
                                                   (self.home / ".config/git/config").write_text(REWRITE)),
                    "not a checkout": lambda: (self.base / "plain").mkdir(exist_ok=True) or self.base / "plain"}
        for name, prepare in fixtures.items():
            with self.subTest(name):
                make_checkout(self.repo)
                for path in (self.home / ".gitconfig", self.home / ".config/git/config"):
                    if path.exists():
                        path.unlink()
                cwd = prepare()
                cwd = cwd if isinstance(cwd, Path) else self.repo  # a prepare that writes a file returns its size
                with mock.patch("os.getcwd", return_value=str(cwd)):
                    merge_check.record_gate("acme/demo", "7", True, [], ["code", "security"], "plain",
                                            {"comments": []}, lambda _: True)
                    self.am.record_merge("acme/demo", 7, "owner")
                events = written()
                self.assertIn(len(events), (0, 2), events)
                if events:
                    self.assertEqual(sorted(e["event"] for e in events), ["merge", "merge_gate"])
                    self.assertEqual({e["repo"] for e in events}, {fnl_metrics.repo_code(self.repo)})
                expected = name == "plain" and self.git is not None and not self.system_rewrites()
                self.assertEqual(bool(events), expected)


class TrustedGitTest(BindingCase):
    def candidate(self, path):
        return mock.patch.object(self.am, "git_candidate", return_value=str(path))

    def executable(self, folder, mode=0o755):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "git"
        path.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(path, mode)
        return path

    def test_user_owned_candidates_are_never_chosen(self):
        for path in (self.executable(self.base / "bin"), Path("/opt/homebrew/bin/git")):
            with self.subTest(path=str(path)), self.candidate(path):
                self.assertIsNone(self.am.trusted_git())
        for platform in ("darwin", "linux"):
            with mock.patch.object(sys, "platform", platform):
                self.assertNotIn("homebrew", self.am.git_candidate())

    def test_each_unsafe_candidate_is_refused(self):
        ancestors = [*reversed(self.base.parents), self.base]
        if any(os.lstat(p).st_mode & 0o022 or stat.S_ISLNK(os.lstat(p).st_mode)
               or os.lstat(p).st_uid not in (0, os.getuid()) for p in ancestors):
            self.skipTest("the temporary folder's ancestors are writable by others or not owned by root or this user")
        good = self.executable(self.base / "good")
        os.chmod(self.base / "good", 0o755)
        with mock.patch.object(self.am, "TRUSTED_OWNERS", frozenset((0, os.getuid()))):
            with self.candidate(good):
                self.assertEqual(self.am.trusted_git(), str(good))  # the control: only the defect below refuses
            link = self.base / "good/link-git"
            link.symlink_to(good)
            group = self.executable(self.base / "group", 0o775)
            world = self.executable(self.base / "world", 0o757)
            plain = self.base / "good/plain"
            plain.write_text("x")
            os.chmod(plain, 0o644)
            writable_dir = self.executable(self.base / "wdir")
            os.chmod(self.base / "wdir", 0o775)
            (self.base / "linkdir").symlink_to(self.base / "good")
            for path in (link, group, world, plain, writable_dir, self.base / "linkdir/git"):
                with self.subTest(path=str(path)), self.candidate(path):
                    self.assertIsNone(self.am.trusted_git())
            if os.geteuid() == 0:
                other = self.executable(self.base / "other")
                os.chown(other, 12345, 12345)
                with self.candidate(other), mock.patch.object(self.am, "TRUSTED_OWNERS", frozenset((0,))):
                    self.assertIsNone(self.am.trusted_git())

    def test_macos_never_returns_the_usr_bin_launcher(self):
        def root_owned(path):
            mode = (stat.S_IFREG | 0o755) if str(path).endswith("/git") else (stat.S_IFDIR | 0o755)
            return os.stat_result((mode, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(self.am.os, "lstat", side_effect=root_owned):
            self.assertEqual(self.am.trusted_git(), self.am.GIT_DARWIN)
            self.assertNotEqual(self.am.trusted_git(), "/usr/bin/git")
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(self.am.os, "lstat", side_effect=root_owned):
            self.assertEqual(self.am.trusted_git(), "/usr/bin/git")

    def test_a_failing_candidate_runs_no_git(self):
        with self.candidate(self.executable(self.base / "bin")), \
                mock.patch.object(self.am.subprocess, "run", side_effect=AssertionError("git ran")) as run:
            self.assertFalse(self.bound())
            run.assert_not_called()


class MergeEventTest(BindingCase):
    """`record` (via=auto) and `merged` (via=owner) write one `merge` usage event with consent."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(SCRIPTS))
        import fnl_metrics
        self.fm = fnl_metrics
        self.fm.write_consent(90)
        self.state = self.data / "state"
        self.log = self.data / "state/auto-merge/merges.jsonl"
        mock.patch("os.getcwd", return_value=str(self.repo)).start()

    def merges(self):
        lines = []
        for path in self.state.glob("events-*.jsonl"):
            lines += [json.loads(line) for line in path.read_text().splitlines()]
        return [e for e in lines if e["event"] == "merge"]

    def run_main(self, *argv):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            code = self.am.main(list(argv))
        return code, out.getvalue()

    def merged(self, *extra):
        return self.run_main("merged", "--repo", "acme/demo", "--pr", "7", *extra)

    def test_merged_records_via_owner_with_only_the_two_git_calls(self):
        self.need_git()
        if self.system_rewrites():
            self.skipTest("the system git config rewrites URLs")
        seen = []
        original = self.am.subprocess.run

        def spy(argv, *args, **kwargs):
            seen.append(list(argv))
            return original(argv, *args, **kwargs)
        with mock.patch.object(self.am, "gh", side_effect=AssertionError("gh")), \
                mock.patch.object(self.am.subprocess, "run", side_effect=spy):
            code, out = self.merged()
        self.assertEqual((code, out), (0, "Recorded the merge of #7.\n"))
        self.assertEqual(seen, [[self.git, "-c", "core.fsmonitor=false", "-C", str(self.repo), "remote", "get-url",
                                 *mode, "--all", "origin"] for mode in ([], ["--push"])])
        [event] = self.merges()
        self.assertEqual((event["pr"], event["via"], event["sid"], event["repo"]),
                         (7, "owner", "cli", self.fm.repo_code(self.repo)))
        self.assertFalse(self.log.exists())

    def test_merged_refuses_bad_arguments(self):
        for argv in (["merged", "--repo", "acme/demo"], ["merged", "--repo", "acme/demo", "--pr", "0"],
                     ["merged", "--repo", "acme/demo", "--pr", "x"], ["merged", "--repo", "acme/demo", "--pr", "²"],
                     ["merged", "--repo", "acme", "--pr", "7"], ["merged", "--pr", "7"],
                     ["merged", "--repo", "acme/demo", "--pr", "7", "--head", HEAD]):
            with self.subTest(argv=argv), mock.patch.object(self.am, "record_merge") as record:
                self.assertEqual(self.run_main(*argv)[0], 2)
                record.assert_not_called()

    def test_nothing_without_consent_or_with_an_unsafe_month_file(self):
        import time
        refusal = (0, "Not recorded: metrics are off or this checkout is not acme/demo.\n")
        (self.state / "consent.json").unlink()
        with mock.patch.object(self.am, "merge_binding", side_effect=AssertionError("binding")):
            self.assertEqual(self.merged(), refusal)
        self.fm.write_consent(90)
        month = self.state / ("events-%s.jsonl" % self.fm.now().strftime("%Y-%m"))
        other = self.base / "other.jsonl"
        other.write_text("")
        os.chmod(other, 0o600)
        with mock.patch.object(self.am, "merge_binding", return_value=True):
            os.mkfifo(month, 0o600)
            started = time.monotonic()
            self.assertEqual(self.merged(), refusal)
            self.assertLess(time.monotonic() - started, 5)
            month.unlink()
            os.link(other, month)
            self.assertEqual(self.merged(), refusal)
            self.assertEqual(other.read_text(), "")
            month.unlink()
            with mock.patch.object(self.am, "merge_binding", return_value=False):
                self.assertEqual(self.merged(), refusal)
        self.assertEqual(self.merges(), [])

    def test_record_writes_via_auto_and_repeats_are_kept_as_lines(self):
        answer = {"state": "MERGED", "headRefOid": HEAD, "mergeCommit": {"oid": MERGE}}
        with mock.patch.object(self.am, "merge_binding", return_value=True), \
                mock.patch.object(self.am, "gh", return_value=json.dumps(answer)):
            for _ in range(2):
                code, out = self.run_main("record", "--repo", "acme/demo", "--pr", "7", "--head", HEAD,
                                          "--kinds", "code,security")
                self.assertEqual(code, 0, out)
                self.assertTrue(out.startswith("Auto-merged #7"), out)
            self.assertEqual(self.merged()[0], 0)
        self.assertEqual([(e["pr"], e["via"]) for e in self.merges()], [(7, "auto"), (7, "auto"), (7, "owner")])

    def test_record_output_is_unchanged_when_recording_fails(self):
        answer = {"state": "MERGED", "headRefOid": HEAD, "mergeCommit": {"oid": MERGE}}
        with mock.patch.object(self.am, "merge_binding", side_effect=RuntimeError("boom")), \
                mock.patch.object(self.am, "gh", return_value=json.dumps(answer)):
            code, out = self.run_main("record", "--repo", "acme/demo", "--pr", "7", "--head", HEAD,
                                      "--kinds", "code,security")
        self.assertEqual(code, 0)
        self.assertEqual(out, "Auto-merged #7 at %s as %s (reviews: code, security).\n" % (HEAD[:12], MERGE[:12]))
        self.assertEqual(self.merges(), [])


if __name__ == "__main__":
    unittest.main()
