"""Tests for skills/delegate/scripts/ledger.py, run through its CLI."""

import importlib.util
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tests import quota_fixture
from tests.data_root_fixture import account
from tests.merge_check_fixture import owner_answer
from unittest import mock

LEDGER = Path(__file__).resolve().parent.parent / "skills/delegate/scripts/ledger.py"
START = ["start", "--project", "demo", "--task", "add parser", "--kind", "implement",
         "--grade", "medium", "--agent", "codex", "--model", "m1", "--budget", "40", "--level", "2"]
UNVERIFIED = ("--accept-unverified", "--unverified-cause", "nothing-to-test", "--reason", "Synthetic fixture")


# What a start prints for a checkout in no Git repository.
NO_LOG = ("ledger: no private run-log folder for this checkout (it needs this repository's main checkout); "
          "launch this run without --save-log\n")

# FNL_WORKTREE_CLEAN=manual keeps start and finish from spawning a detached cleaner that writes into the
# temporary state folder while tearDown removes it (the race test_ledger_worktree_clean.py also avoids).
class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = account(self, Path(self.dir.name) / "home")
        self.path = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.path.parent.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "ORCHESTRATION_LEDGER": str(self.path), "FNL_WORKTREE_CLEAN": "manual"}

    def tearDown(self):
        self.dir.cleanup()

    def run_ledger(self, *args, check=True):
        result = subprocess.run([sys.executable, "-I", str(LEDGER), *args],
                                capture_output=True, text=True, env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def large_ledger(self, *, finished=False, blocked=False):
        records = []
        started = datetime.now(timezone.utc)
        for index in range(80):
            dispatch = f"fixture-{index:03d}"
            records.append(dict(event="start", id=dispatch, ts=started.isoformat(timespec="seconds"),
                                project="demo", task="measure café output length", budget_min=40,
                                kind="implement", grade="medium", agent="codex",
                                model=f"synthetic-model-{index:03d}", reason="routing"))
            if finished:
                records.append(dict(event="finish", id=dispatch, ts=(started + timedelta(minutes=1)).isoformat(timespec="seconds"),
                                    outcome="error" if blocked else "accepted", rework_rounds=0))
            elif blocked:
                records.append(dict(event="ended", id=dispatch, ts=(started + timedelta(minutes=1)).isoformat(timespec="seconds"), exit=7))
        self.path.write_text("".join(json.dumps(row) + "\n" for row in records))

    def test_finish_records_only_supported_blocked_causes(self):
        dispatch = self.run_ledger(*START).stdout.strip()
        for outcome, cause in (('error', 'login'), ('blocked', 'other')):
            result = self.run_ledger('finish', dispatch, '--outcome', outcome, '--blocked-by', cause, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(self.records()), 1)
        self.run_ledger('finish', dispatch, '--outcome', 'blocked', '--blocked-by', 'login')
        self.assertEqual(self.records()[-1]['blocked_by'], 'login')

    def test_finish_records_a_quota_end_only_beside_accepted_or_rejected(self):
        dispatch = self.run_ledger(*START).stdout.strip()
        refused = self.run_ledger("finish", dispatch, "--outcome", "quota", "--ended-on-quota", check=False)
        self.assertIn("--ended-on-quota goes only with --outcome accepted or rejected", refused.stderr)
        self.assertEqual(len(self.records()), 1)
        self.run_ledger("finish", dispatch, "--outcome", "accepted", "--accept-unverified", "--unverified-cause", "nothing-to-test", "--reason", "posted",
                        "--ended-on-quota")
        self.assertIs(self.records()[-1]["ended_on_quota"], True)
        dispatch = self.run_ledger(*START).stdout.strip()
        self.run_ledger("finish", dispatch, "--outcome", "rejected", "--cause", "other")
        self.assertNotIn("ended_on_quota", self.records()[-1])

    def test_branch_without_checkout_refuses_a_checkout_on_another_branch(self):
        repo = Path(self.dir.name).resolve() / "branch-repo"
        env = {**self.env, "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        git = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)
        repo.mkdir()
        git("init", "-q", "-b", "main")
        git("-c", "user.name=Synthetic Author", "-c", "user.email=author@example.com", "commit", "--allow-empty",
            "-qm", "Base")
        def start(*args):
            return subprocess.run([sys.executable, "-I", str(LEDGER), *START, *args], cwd=repo, env=env,
                                  capture_output=True, text=True)
        refused = start("--branch", "feature/synthetic")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--checkout", refused.stderr)
        self.assertNotIn("feature/synthetic", refused.stderr)
        self.assertFalse(self.path.exists())
        # The documented flow (the future worktree), an explicit current checkout and its own branch all still start.
        worktree = repo.parent / "future"
        for args in (("--branch", "feature/synthetic", "--checkout", str(worktree)),
                     ("--branch", "feature/synthetic", "--checkout", "."), ("--branch", "main"), ()):
            with self.subTest(args=args[:1] + args[2:3]):
                done = start(*args)
                self.assertEqual(done.returncode, 0, done.stderr)
        identity = lambda path: hashlib.sha256(os.fsencode(path)).hexdigest()
        self.assertEqual([record["checkout_id"] for record in self.records()],
                         [identity(worktree), identity(repo), identity(repo), identity(repo)])
        git("checkout", "-q", "--detach")
        self.assertNotEqual(start("--branch", "main").returncode, 0)

    def test_future_worktree_receipt_binds_the_repository_path_and_branch(self):
        repo = Path(self.dir.name).resolve() / "repo"
        repo.mkdir()
        env = {**self.env, "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

        def git(path, *args):
            return subprocess.run(["git", *args], cwd=path, env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()

        git(repo, "init", "-qb", "main")
        git(repo, "-c", "user.name=Synthetic Author", "-c", "user.email=author@example.com",
            "commit", "--allow-empty", "-qm", "Base")
        head = git(repo, "rev-parse", "HEAD")
        criteria = repo.parent / "criteria.json"
        criteria.write_text("[]")

        def verify_and_finish(dispatch, path):
            receipt = subprocess.run([sys.executable, "-I", str(LEDGER.parent / "record.py"), "verify",
                                      "--id", dispatch, "--head", head, "--tests", "passed", "--mechanical", "passed",
                                      "--criteria-file", str(criteria), "--checkout", str(path)],
                                     env=env, capture_output=True, text=True)
            self.assertEqual(receipt.returncode, 0, receipt.stderr)
            return self.run_ledger("finish", dispatch, "--outcome", "accepted", "--checkout", str(path), check=False)

        for parent in (repo, repo / "missing" / "nested"):
            with self.subTest(existing_parent=parent == repo):
                worktree = parent / "future"
                branch = "feature/existing" if parent == repo else "feature/missing"
                start = subprocess.run([sys.executable, "-I", str(LEDGER), *START, "--branch", branch,
                                        "--checkout", str(worktree)], cwd=repo, env=env, capture_output=True, text=True)
                self.assertEqual(start.returncode, 0, start.stderr)
                dispatch = start.stdout.strip()
                self.assertIsNone(self.records()[-1]["checkout_instance"])
                self.assertNotEqual(verify_and_finish(dispatch, repo).returncode, 0)

                parent.mkdir(parents=True, exist_ok=True)
                git(repo, "init", "-qb", branch, str(worktree))
                git(worktree, "fetch", "-q", str(repo), head)
                git(worktree, "reset", "-q", "--hard", head)
                self.assertNotEqual(verify_and_finish(dispatch, worktree).returncode, 0)
                git(repo, "worktree", "add", "-qb", "wrong/" + branch, str(worktree.with_name("wrong")))
                worktree.rename(worktree.with_name("unrelated"))
                git(repo, "worktree", "move", str(worktree.with_name("wrong")), str(worktree))
                self.assertNotEqual(verify_and_finish(dispatch, worktree).returncode, 0)
                git(worktree, "switch", "-qc", branch)
                finish = verify_and_finish(dispatch, worktree)
                self.assertEqual(finish.returncode, 0, finish.stderr)
                self.assertEqual(self.records()[-1]["verified_head"], head)

    def test_scan_message_follows_a_successful_append(self):
        spec = importlib.util.spec_from_file_location('fixture_ledger', LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        args = ledger.build_parser().parse_args(['finish', 'fixture', '--outcome', 'rejected', '--cause', 'other', '--retro'])
        records = ({'fixture': {'agent': 'codex', 'kind': 'implement'}}, {})
        for error in (OSError('fixture failure'), None):
            warning = io.StringIO()
            def append(record):
                self.assertEqual(warning.getvalue(), '')
                if error:
                    raise error
            with mock.patch.object(ledger, 'load', return_value=records), \
                    mock.patch.object(ledger, 'finish_evidence', return_value={}), \
                    mock.patch.object(ledger, 'append', side_effect=append), contextlib.redirect_stderr(warning):
                if error:
                    with self.assertRaises(OSError):
                        ledger.finish_locked(args, 'findings')
                else:
                    ledger.finish_locked(args, 'findings')
            self.assertEqual(warning.getvalue(), '' if error else 'ledger: recorded; log_scan: findings\n')

    def test_large_open_and_summary_show_a_verdict_and_keep_full_output(self):
        for args, finished, prefix in ((("open",), False, "ledger: 80 open dispatches"),
                                      (("summary",), True, "ledger: 80 finished dispatches"),
                                      (("summary", "--scorecard"), True, "ledger: 80 finished dispatches")):
            with self.subTest(args=args):
                self.large_ledger(finished=finished)
                short = self.run_ledger(*args)
                self.assertLessEqual(len((short.stdout + short.stderr).encode()), 4096)
                full = self.run_ledger(*args, "--full")
                self.assertGreater(len(full.stdout.encode()), 4096)
                visible = short.stdout.splitlines()
                self.assertTrue(visible[0].startswith(prefix))
                omitted = len(full.stdout.splitlines()) - sum(line in full.stdout.splitlines() for line in visible)
                self.assertEqual(visible[-1], f"{omitted} items omitted; use --full.")
                if args[0] == "summary":
                    self.assertEqual(self.run_ledger(*args, "--json").stdout,
                                     self.run_ledger(*args, "--json", "--full").stdout)

    def test_open_and_summary_keep_all_blockers_when_they_exceed_the_budget(self):
        for command, marker in (("open", "ended exit=7"), ("summary", "synthetic-model-")):
            with self.subTest(command=command):
                self.large_ledger(finished=command == "summary", blocked=True)
                default = self.run_ledger(command)
                full = self.run_ledger(command, "--full")
                self.assertGreater(len(default.stdout.encode()), 4096)
                blockers = [line for line in full.stdout.splitlines() if marker in line]
                self.assertEqual(len(blockers), 80)
                for line in blockers:
                    self.assertIn(line, default.stdout.splitlines())
                self.assertEqual(default.returncode, full.returncode)

    def test_start_help_has_a_short_default_and_a_full_form(self):
        short = self.run_ledger("start", "--help")
        self.assertLessEqual(len((short.stdout + short.stderr).encode()), 4096)
        self.assertTrue(short.stdout.rstrip().endswith("use --full."))
        full = self.run_ledger("start", "--full", "--help")
        self.assertGreater(len(full.stdout.encode()), 4096)
        self.assertIn("decision-matrix row implement.<shape>", " ".join(full.stdout.split()))
        self.assertEqual(full.stdout, self.run_ledger("start", "--help", "--full").stdout)

    def test_log_scan_records_only_status_and_preserves_head_and_receipt_gate(self):
        logs = Path(self.dir.name).resolve() / '.finolabs' / 'logs'
        logs.mkdir(parents=True, mode=0o700)
        path = logs / 'run.log'
        import importlib.util
        spec = importlib.util.spec_from_file_location('hygiene_ledger', LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import log_scan
        for raw, status in ((b'ordinary output', 'no_findings'),
                            (('sk' + '-' + 'fixture' * 4).encode(), 'findings'),
                            (b'\x00fixture', 'not_scanned')):
            path.write_bytes(raw)
            dispatch = self.run_ledger(*START).stdout.strip()
            args = ledger.build_parser().parse_args(['finish', dispatch, '--outcome', 'accepted',
                '--head', 'a' * 40, '--log-path', str(path), '--accept-unverified', '--unverified-cause', 'nothing-to-test', '--reason', 'Synthetic fixture'])
            output, warning = io.StringIO(), io.StringIO()
            with mock.patch.object(log_scan, 'run_log_folder', return_value=logs), \
                    mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(warning):
                args.func(args)
            self.assertEqual(output.getvalue(), '')
            unverified = 'ledger: warning: accepted without a verify receipt; run verify_claim.py with --ledger-id '
            lines = [line for line in warning.getvalue().splitlines() if not line.startswith(unverified)]
            self.assertEqual(lines, [] if status == 'no_findings' else ['ledger: recorded; log_scan: ' + status])
            done = self.records()[-1]
            self.assertEqual(done['log_scan'], status)
            self.assertEqual(done['head'], 'a' * 40)
            self.assertNotIn('fixturefixture', self.path.read_text())
        dispatch = self.run_ledger(*START).stdout.strip()
        args = ledger.build_parser().parse_args(['finish', dispatch, '--outcome', 'accepted',
                                                '--log-path', str(path), '--head', 'a' * 40])
        count = len(self.records())
        with mock.patch.object(log_scan, 'run_log_folder', return_value=logs), self.assertRaises(SystemExit), \
                mock.patch.dict(os.environ, {'FNL_WORKTREE_CLEAN': 'manual'}):
            args.func(args)
        self.assertEqual(len(self.records()), count)

    def test_open_log_folder_refusal_names_the_fix_and_keeps_the_mode(self):
        logs = Path(self.dir.name).resolve() / '.finolabs' / 'logs'
        logs.mkdir(parents=True, mode=0o700)
        path = logs / 'run.log'
        path.write_text('ordinary')
        logs.chmod(0o755)
        spec = importlib.util.spec_from_file_location('hygiene_ledger', LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import log_scan
        args = ledger.build_parser().parse_args(['finish', 'missing', '--outcome', 'error', '--cause', 'other', '--log-path', str(path)])
        with mock.patch.object(log_scan, 'run_log_folder', return_value=logs), \
                mock.patch.object(ledger, 'load') as load, self.assertRaises(SystemExit) as stopped, \
                mock.patch.dict(os.environ, {'FNL_WORKTREE_CLEAN': 'manual'}):
            args.func(args)
        load.assert_not_called()
        self.assertEqual(stopped.exception.code, 'ledger: log refused; ' + log_scan.FOLDER_REFUSED)
        self.assertNotIn(str(logs), stopped.exception.code)
        self.assertEqual(logs.stat().st_mode & 0o777, 0o755)
        path.unlink()
        logs.chmod(0o700)
        alias = logs / 'alias.log'
        alias.symlink_to(logs / 'gone.log')
        args = ledger.build_parser().parse_args(['finish', 'missing', '--outcome', 'error', '--cause', 'other', '--log-path', str(alias)])
        with mock.patch.object(log_scan, 'run_log_folder', return_value=logs), self.assertRaises(SystemExit) as stopped, \
                mock.patch.dict(os.environ, {'FNL_WORKTREE_CLEAN': 'manual'}):
            args.func(args)
        self.assertEqual(stopped.exception.code, ledger.LOG_REFUSED)
        self.assertNotIn(str(logs), stopped.exception.code)

    def test_log_path_refuses_outside_symlink_hardlink_and_scans_before_ledger_read(self):
        logs = Path(self.dir.name).resolve() / '.finolabs' / 'logs'
        logs.mkdir(parents=True, mode=0o700)
        path = logs / 'run.log'
        path.write_text('ordinary')
        alias = logs / 'alias.log'
        alias.symlink_to(path)
        outside = Path(self.dir.name).resolve() / 'outside.log'
        outside.write_text('ordinary')
        spec = importlib.util.spec_from_file_location('hygiene_ledger', LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import log_scan
        for bad in (alias, outside):
            args = ledger.build_parser().parse_args(['finish', 'missing', '--outcome', 'error', '--cause', 'other', '--log-path', str(bad)])
            with mock.patch.object(log_scan, 'run_log_folder', return_value=logs), \
                    mock.patch.object(ledger, 'load') as load, self.assertRaises(SystemExit), \
                    mock.patch.dict(os.environ, {'FNL_WORKTREE_CLEAN': 'manual'}):
                args.func(args)
            load.assert_not_called()
        alias.unlink()
        os.link(path, alias)
        args = ledger.build_parser().parse_args(['finish', 'missing', '--outcome', 'error', '--cause', 'other', '--log-path', str(path)])
        with mock.patch.object(log_scan, 'run_log_folder', return_value=logs), self.assertRaises(SystemExit), \
                mock.patch.dict(os.environ, {'FNL_WORKTREE_CLEAN': 'manual'}):
            args.func(args)

    def test_low_oversized_ledger_has_one_error_line(self):
        with self.path.open("wb") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        for args in (("summary",), ("finish", "missing", "--outcome", "accepted", *UNVERIFIED), ("open",)):
            with self.subTest(command=args[0]):
                result = self.run_ledger(*args, check=False)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "ledger: unsafe file\n")
                self.assertEqual(result.stdout, "")

    def records(self):
        return [json.loads(line) for line in self.path.read_text().split("\n") if line]

    def set_mode(self, mode):
        (self.path.parent / "host.md").write_text(f"## Delegation mode\n\n{mode}\n")

    def test_manual_refuses_cross_family_without_user_route(self):
        self.set_mode("manual")
        result = self.run_ledger(*START, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "Delegation mode is manual: another agent family needs --route-by user\n")
        self.assertFalse(self.path.exists())

    def test_manual_accepts_user_route_and_own_family(self):
        self.set_mode("manual")
        self.run_ledger(*START, "--route-by", "user")
        for agent, coordinator in (("claude", "claude"), ("claude-session", "claude"), ("codex", "codex")):
            with self.subTest(agent=agent, coordinator=coordinator):
                args = [agent if a == "codex" else a for a in START]
                self.run_ledger(*args, "--coordinator", coordinator)
        self.assertEqual(len(self.records()), 4)

    def test_nonmanual_and_unresolved_modes_allow_dispatch(self):
        for mode in ("suggest", "auto", "invalid", None):
            with self.subTest(mode=mode):
                host = self.path.parent / "host.md"
                if mode is None:
                    host.unlink(missing_ok=True)
                else:
                    self.set_mode(mode)
                self.run_ledger(*START)
        self.assertEqual(len(self.records()), 4)

    def test_manual_environment_override_is_honoured(self):
        self.set_mode("suggest")
        self.env["FNL_DELEGATION_MODE"] = "manual"
        result = self.run_ledger(*START, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.path.exists())

    def test_missing_route_script_refuses_before_write(self):
        """The 08/12/2026 owner decision (routing from code) requires a routing result before any write."""
        self.set_mode("manual")
        scripts = Path(self.dir.name) / "scripts"
        scripts.mkdir()
        for name in ("ledger.py", "data_root.py", "run_env.py", "run_names.py"):
            shutil.copy(LEDGER.parent / name, scripts / name)
        result = subprocess.run([sys.executable, "-I", str(scripts / "ledger.py"), *START],
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ledger: refused: routing query failed; rerun route_pick.py before dispatching\n")
        self.assertFalse(self.path.exists())
        self.assertFalse((self.path.parent / "state").exists())

    def test_the_five_grades_are_accepted_and_an_ultra_hard_run_is_summarised(self):
        ids = {}
        for grade in ("easy", "medium", "hard", "very-hard", "ultra-hard"):
            args = [a if a != "medium" else grade for a in START]
            ids[grade] = self.run_ledger(*args).stdout.strip()
        self.assertNotEqual(self.run_ledger(*[a if a != "medium" else "extreme" for a in START], check=False).returncode, 0)
        result = self.run_ledger("finish", ids["ultra-hard"], "--outcome", "accepted", *UNVERIFIED)  # a summary counts finished runs only
        self.assertIn("ledger: warning: accepted without a verify receipt; run verify_claim.py with --ledger-id " + ids["ultra-hard"], result.stderr)
        rows = json.loads(self.run_ledger("summary", "--json").stdout)
        self.assertEqual([(r["grade"], r["n"]) for r in rows], [("ultra-hard", 1)])
        self.assertIn("ultra-hard", self.run_ledger("summary").stdout)

    def test_start_budget_range(self):
        for value in ("241", "0", "-1"):
            with self.subTest(value=value):
                args = START.copy()
                args[args.index("--budget") + 1] = value
                result = self.run_ledger(*args, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("budget must be between 1 and 240 minutes", result.stderr)
                self.assertFalse(self.path.exists())
        for value in ("1", "240"):
            with self.subTest(value=value):
                args = START.copy()
                args[args.index("--budget") + 1] = value
                self.run_ledger(*args)
                self.assertEqual(json.loads(self.path.read_text().splitlines()[-1])["budget_min"], int(value))

    def test_start_writes_a_start_line_and_prints_its_id(self):
        dispatch_id = self.run_ledger(*START).stdout.strip()
        [rec] = self.records()
        self.assertEqual(rec["event"], "start")
        self.assertEqual(rec["id"], dispatch_id)
        self.assertEqual(rec["budget_min"], 40)
        self.assertEqual(rec["reason"], "routing")
        self.assertEqual(rec["route_by"], "table")

    def test_start_prints_the_run_label_on_stderr_and_only_the_id_on_stdout(self):
        from tests.test_review_route import host
        for agent, model, prefix in (("codex", "gpt-6.1-sol", "▣ sol"), ("claude", "claude-opus-5-5", "◑ opus"),
                                     ("antigravity", "gemini-3-flash", "▽ flash"),
                                     ("antigravity", "gemini-3.8-flash-high", "▽ flash"),
                                     ("antigravity", "gemini-4-argon-medium", "▽ argon"),
                                     ("antigravity", "claude-opus-5-5-low", "▽ opus"),
                                     ("claude", "claude-sonnet-5-5-xhigh", "◔ sonnet"),
                                     ("codex", None, "▢ codex")):
            family = "claude" if agent == "subagent" else agent
            (self.path.parent / "host.md").write_text(host(present=(family,)))
            argv = ["start", "--project", "demo", "--task", "PR 7  code review", "--kind", "review", "--review-kind", "code",
                    "--grade", "easy", "--author", "codex" if family == "claude" else "claude",
                    "--coordinator", "claude", "--agent", agent, "--reason", "routing", "--route-by", "table",
                    "--budget", "5", "--level", "1"] + (["--model", model] if model else [])
            result = self.run_ledger(*argv, "--checkout", str(self.home))
            self.assertRegex(result.stdout, r"^d\d{8}-\d{6}-[0-9a-f]{4}\n$")
            self.assertEqual(result.stderr, f"label: {prefix}: PR 7 code review · demo\n" + NO_LOG)

    def test_start_hashes_session_environment(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = "abc-123"
        result = self.run_ledger(*START)
        [rec] = self.records()
        self.assertEqual(rec["coord_session"], hashlib.sha256(b"abc-123").hexdigest()[:12])
        self.assertRegex(rec["coord_session"], r"^[0-9a-f]{12}$")
        self.assertNotIn("abc-123", self.path.read_text() + result.stdout + result.stderr)

    def test_start_records_null_when_session_unknown_or_unusable(self):
        for value in (None, "", "a" * 129, "bad session", "bad/session", "bad\n", "\u00e9", "bad.session"):
            if value is None:
                self.env.pop("CLAUDE_CODE_SESSION_ID", None)
            else:
                self.env["CLAUDE_CODE_SESSION_ID"] = value
            result = self.run_ledger(*START, "--checkout", str(self.home))
            self.assertIsNone(self.records()[-1]["coord_session"])
            self.assertEqual(result.stderr, "label: ▢ codex: add parser · demo\n" + NO_LOG)

    def test_start_accepts_session_boundaries(self):
        for value in ("A", "Z9_-" * 32):
            self.env["CLAUDE_CODE_SESSION_ID"] = value
            self.run_ledger(*START)
            self.assertEqual(self.records()[-1]["coord_session"],
                             hashlib.sha256(value.encode()).hexdigest()[:12])

    def test_the_session_id_is_never_a_command_line_option(self):
        result = self.run_ledger("start", "--help")
        self.assertNotIn("--session", result.stdout)

    def test_open_and_summary_read_mixed_session_records(self):
        old = self.run_ledger(*START).stdout.strip()
        [legacy] = self.records()
        legacy.pop("coord_session", None)
        self.path.write_text(json.dumps(legacy) + "\n")
        self.env["CLAUDE_CODE_SESSION_ID"] = "abc-123"
        new = self.run_ledger(*START).stdout.strip()
        self.assertIn("coord_session", self.records()[-1])
        opened = self.run_ledger("open")
        self.assertEqual(opened.stderr, "")
        for dispatch in (old, new):
            self.assertIn(dispatch, opened.stdout)
            self.run_ledger("finish", dispatch, "--outcome", "error", "--cause", "other")
        summary = self.run_ledger("summary", "--json")
        self.assertEqual(summary.stderr, "")
        [row] = json.loads(summary.stdout)
        self.assertEqual((row["n"], row["error"]), (2, 2))
        self.assertEqual(self.run_ledger("open").stdout, "")

    def test_finish_binds_implementation_head_to_start_agent(self):
        dispatch_id = self.run_ledger(*START).stdout.strip()
        invalid = self.run_ledger("finish", dispatch_id, "--outcome", "accepted", "--head", "invalid", check=False)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(len(self.records()), 1)
        self.run_ledger("finish", dispatch_id, "--outcome", "accepted", "--head", "a" * 40,
                        "--accept-unverified", "--unverified-cause", "nothing-to-test", "--reason", "Head binding fixture")
        finish = self.records()[-1]
        self.assertEqual((finish["head"], finish["agent"]), ("a" * 40, "codex"))
        self.assertEqual(finish["log_scan"], "not_scanned")

    def test_review_dispatch_cannot_claim_implementation_head(self):
        dispatch_id = self.start_kind("review")
        self.run_ledger("finish", dispatch_id, "--outcome", "accepted", "--head", "a" * 40,
                        "--accept-unverified", "--unverified-cause", "nothing-to-test", "--reason", "Head binding fixture")
        finish = self.records()[-1]
        # The reviewed head is kept apart: it never binds authorship for review routing.
        self.assertEqual(finish["reviewed_head"], "a" * 40)
        self.assertNotIn("head", finish)
        self.assertNotIn("agent", finish)
        advise = self.run_ledger(*["advise" if a == "implement" else a for a in START]).stdout.strip()
        result = self.run_ledger("finish", advise, "--outcome", "rejected", "--cause", "other", "--head", "a" * 40, check=False)
        self.assertIn("only implementation and review dispatches", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.records()[-1]["event"], "start")

    # A review dispatch is accepted on its posted review, not on a test receipt.

    REVIEW_URL = "https://github.com/example-org/demo-app/pull/12#issuecomment-345678"

    def start_kind(self, kind, review_kind="code"):
        args = [kind if a == "implement" else a for a in START]
        if kind == "review":
            from tests.test_route_pick import MACHINE
            (self.path.parent / "host.md").write_text(MACHINE)
            args += ["--author", "claude", "--review-kind", review_kind]
        return self.run_ledger(*args).stdout.strip()

    def test_a_task_label_with_unicode_line_separators_still_finishes(self):
        # Round 17 of PR 418: a raw U+2028, U+2029 or U+0085 in a label stays inside its one record.
        args = list(START)
        args[args.index("--task") + 1] = "label\u2028with\u2029separators\u0085"
        dispatch = self.run_ledger(*args).stdout.strip()
        self.run_ledger("finish", dispatch, "--outcome", "rejected", "--cause", "other", "--reason", "Synthetic fixture")
        self.assertEqual([(r["event"], r["id"]) for r in self.records()][-2:], [("start", dispatch), ("finish", dispatch)])

    def test_accepted_review_without_observed_model_can_be_retried(self):
        for url in ((), ("--review-url", self.REVIEW_URL)):
            with self.subTest(url=url):
                dispatch = self.start_kind("review")
                finish = ("finish", dispatch, "--outcome", "accepted", "--head", "b" * 40, *url)
                before = self.path.read_bytes()
                result = self.run_ledger(*finish, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--actual-model", result.stderr)
                self.assertEqual(self.path.read_bytes(), before)
                self.run_ledger(*finish, "--actual-model", "gpt-6.2-sol")

    def test_review_accept_needs_no_receipt_and_records_a_given_url_as_a_flag(self):
        plain = self.start_kind("review")
        result = self.run_ledger("finish", plain, "--outcome", "accepted", "--head", "b" * 40,
                                 "--actual-model", "gpt-6.2-sol")
        self.assertIn("ledger: warning: review accepted without --review-url", result.stderr)
        finish = self.records()[-1]
        self.assertEqual(finish["evidence_model"], "gpt-6.2-sol")
        self.assertEqual((finish["outcome"], finish["reviewed_head"]), ("accepted", "b" * 40))
        self.assertNotIn("review_posted", finish)
        self.assertNotIn("accept_unverified", finish)
        posted = self.start_kind("review")
        self.run_ledger("finish", posted, "--outcome", "accepted", "--head", "b" * 40,
                                 "--review-url", self.REVIEW_URL, "--actual-model", "gpt-6.2-sol")
        finish = self.records()[-1]
        self.assertIs(finish["review_posted"], True)
        self.assertNotIn("issuecomment", self.path.read_text())  # the URL itself is never stored
        # Round-3 review of PR 418: only each comment's number is kept, so each counted marker ties to this dispatch.
        self.assertEqual(finish["review_comments"], [345678])
        both = self.start_kind("review")
        result = self.run_ledger("finish", both, "--outcome", "accepted", "--head", "b" * 40,
                                 "--actual-model", "gpt-6.2-sol", "--review-url", self.REVIEW_URL,
                                 "--review-url", self.REVIEW_URL.replace("345678", "345679"))
        self.assertNotIn("--actual-model", result.stderr)
        self.assertEqual(self.records()[-1]["review_comments"], [345678, 345679])
        [row] = json.loads(self.run_ledger("summary", "--json").stdout)
        self.assertEqual((row["kind"], row["accepted"], row["accepted_unverified"]), ("review", 1, 0))

    def test_host_subagent_review_start_and_finish(self):
        from tests.test_review_route import HostSubagentRouteTest, host_quota
        spec = importlib.util.spec_from_file_location("subagent_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import route_pick
        host = HostSubagentRouteTest
        (self.path.parent / "host.md").write_text(host.MACHINE)
        args = ledger.build_parser().parse_args([
            *START, "--kind", "review", "--review-kind", "code", "--agent", "subagent",
            "--coordinator", "codex", "--author", "claude", "--model", host.MODEL, "--level", "3"])
        with mock.patch.object(os, "environ", self.env), \
                mock.patch.object(route_pick.dm, "live_quota", return_value=(host_quota(), {})), \
                contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()):
            args.func(args)
        dispatch = output.getvalue().strip()
        self.run_ledger("finish", dispatch, "--outcome", "accepted", "--head", "b" * 40,
                        "--review-url", self.REVIEW_URL, "--actual-model", host.MODEL)
        start, finish = self.records()
        self.assertEqual((start["agent"], start["coordinator"], start["install"], start["family"], start["quota"]),
                         ("subagent", "codex", "codex", "codex", "codex"))
        self.assertEqual((finish["reviewed_head"], finish["review_comments"], finish["evidence_family"],
                          finish["evidence_model"]), ("b" * 40, [345678], "codex", host.MODEL))

    def test_subagent_implementation_is_refused_before_append(self):
        result = self.run_ledger(*START, "--agent", "subagent", "--coordinator", "claude", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("a subagent cannot dispatch implementation", result.stderr)
        self.assertFalse(self.path.exists())

    def test_actual_model_is_not_required_on_rejected_reviews_or_implementations(self):
        for kind, outcome in (("review", "rejected"), ("implement", "accepted")):
            with self.subTest(kind=kind, outcome=outcome):
                dispatch = self.start_kind(kind)
                args = (["--accept-unverified", "--unverified-cause", "nothing-to-test"] if outcome == "accepted"
                        else ["--cause", "other"])
                result = self.run_ledger("finish", dispatch, "--outcome", outcome, "--reason", "Synthetic fixture", *args)
                self.assertNotIn("--actual-model", result.stderr)

    def test_an_unverified_review_accept_still_records_its_posted_review(self):
        # 0.3.6 follow-up folded into 0.3.5: --accept-unverified once dropped --review-url on a review dispatch.
        review = self.start_kind("review")
        self.run_ledger("finish", review, "--outcome", "accepted", *UNVERIFIED,
                        "--head", "b" * 40, "--review-url", self.REVIEW_URL)
        finish = self.records()[-1]
        self.assertIs(finish["accept_unverified"], True)
        self.assertIs(finish["review_posted"], True)
        self.assertEqual(finish["review_comments"], [345678])

    def test_a_review_url_without_its_head_is_refused_before_anything_is_written(self):
        review = self.start_kind("review")
        before = sorted(self.path.parent.rglob("*")), self.path.read_bytes()
        headless = self.run_ledger("finish", review, "--outcome", "accepted", "--review-url", self.REVIEW_URL, check=False)
        self.assertNotEqual(headless.returncode, 0)
        self.assertIn("--review-url needs --head", headless.stderr)
        self.assertEqual((sorted(self.path.parent.rglob("*")), self.path.read_bytes()), before)

    def test_review_url_is_pattern_checked_and_only_for_an_accepted_review(self):
        review = self.start_kind("review")
        for bad in ("http://github.com/example-org/demo-app/pull/12#issuecomment-345678",
                    "https://github.com.example/example-org/demo-app/pull/12#issuecomment-345678",
                    "https://github.com/example-org/demo-app/pull/12",
                    "https://github.com/example-org/demo-app/issues/12#issuecomment-345678",
                    "https://github.com/example-org/demo-app/pull/12#issuecomment-345678 extra",
                    "https://github.com/example-org/demo-app/pull/12#issuecomment-345678\n"):
            with self.subTest(url=bad):
                result = self.run_ledger("finish", review, "--outcome", "accepted", "--head", "b" * 40, "--review-url", bad,
                                         check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid review URL", result.stderr)
        rejected = self.run_ledger("finish", review, "--outcome", "rejected", "--cause", "other", "--head", "b" * 40, "--review-url", self.REVIEW_URL,
                                   check=False)
        self.assertIn("only with an accepted review", rejected.stderr)
        implement = self.run_ledger(*START).stdout.strip()
        other = self.run_ledger("finish", implement, "--outcome", "accepted", "--head", "b" * 40, "--review-url", self.REVIEW_URL,
                                *UNVERIFIED, check=False)
        self.assertIn("only with an accepted review", other.stderr)
        self.assertEqual([r["event"] for r in self.records()], ["start", "start"])

    def accept_review(self, dispatch, comments, *args):
        urls = [a for n in comments for a in ("--review-url", self.REVIEW_URL.replace("345678", str(n)))]
        return self.run_ledger("finish", dispatch, "--outcome", "accepted", "--head", "b" * 40, *urls,
                               "--actual-model", "gpt-6.2-sol", *args, check=False)

    def test_a_review_missing_a_comment_link_is_refused_and_can_be_finished_again(self):
        for review_kind, comments, missing in (("both", (1,), "1 more"), ("code,security,docs", (1,), "1 more"),
                                               ("security,docs", (1, 1), "1 more")):
            for args in ((), tuple(UNVERIFIED)):
                with self.subTest(review_kind=review_kind, args=args):
                    review = self.start_kind("review", review_kind)
                    before = self.path.read_bytes()
                    refused = self.accept_review(review, comments, *args)
                    self.assertNotEqual(refused.returncode, 0)
                    self.assertEqual(self.path.read_bytes(), before)
                    for text in (missing, *review_kind.replace("both", "code,security").split(","),
                                 "one --review-url per comment"):
                        self.assertIn(text, refused.stderr)
                    done = self.accept_review(review, (1, 2), *args)
                    self.assertEqual(done.returncode, 0, done.stderr)

    def test_enough_links_or_no_recorded_kinds_finish_as_before(self):
        for review_kind, comments in (("code", (1,)), ("code,docs", (1,)), ("both", (1, 2, 3)), ("both", ()),
                                      (None, (1,))):
            with self.subTest(review_kind=review_kind, comments=comments):
                review = self.start_kind("review", review_kind or "both")
                if review_kind is None:  # a start written before routed kinds were recorded
                    rows = self.records()
                    del rows[-1]["review_kinds"]
                    rows[-1].get("pick_query", {}).pop("review_kind", None)
                    self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                done = self.accept_review(review, comments)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_other_kinds_still_need_a_receipt_to_be_accepted(self):
        for kind in ("implement", "advise", "committee"):
            with self.subTest(kind=kind):
                dispatch = self.start_kind(kind)
                done = self.run_ledger("finish", dispatch, "--outcome", "accepted", check=False)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("passing verify receipt", done.stderr)
                self.assertEqual(self.records()[-1]["event"], "start")

    def test_reason_goes_with_any_outcome_and_is_kept_only_as_a_digest(self):
        for outcome in ("rejected", "error", "cancelled", "stalled"):
            with self.subTest(outcome=outcome):
                dispatch = self.run_ledger(*START).stdout.strip()
                cause = ("--cause", "other") if outcome in ("rejected", "error") else ()
                self.run_ledger("finish", dispatch, "--outcome", outcome, *cause, "--reason", "Synthetic reason text")
                finish = self.records()[-1]
                self.assertEqual(finish["reason_id"], hashlib.sha256(b"Synthetic reason text").hexdigest())
                self.assertNotIn("accept_unverified", finish)
        review = self.start_kind("review")
        self.run_ledger("finish", review, "--outcome", "accepted", "--reason", "Synthetic reason text",
                        "--actual-model", "gpt-6.2-sol")
        self.assertEqual(len(self.records()[-1]["reason_id"]), 64)
        self.assertNotIn("Synthetic reason text", self.path.read_text())
        dispatch = self.run_ledger(*START).stdout.strip()
        for bad in (" ", "x" * 4097):
            result = self.run_ledger("finish", dispatch, "--outcome", "rejected", "--cause", "other", "--reason", bad, check=False)
            self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.records()[-1]["event"], "start")

    def test_open_lists_unfinished_runs_with_age_against_budget(self):
        dispatch_id = self.run_ledger(*START).stdout.strip()
        out = self.run_ledger("open").stdout
        self.assertIn(dispatch_id, out)
        self.assertIn("/40 min", out)
        self.run_ledger("finish", dispatch_id, "--outcome", "accepted", *UNVERIFIED)
        self.assertEqual(self.run_ledger("open").stdout, "")

    def test_open_can_be_limited_to_one_project(self):
        mine = self.run_ledger(*START).stdout.strip()
        other = self.run_ledger(*[("other" if value == "demo" else value) for value in START]).stdout.strip()
        everything = self.run_ledger("open").stdout
        self.assertIn(mine, everything)
        self.assertIn(other, everything)
        scoped = self.run_ledger("open", "--project", "demo").stdout
        self.assertIn(mine, scoped)
        self.assertNotIn(other, scoped)
        self.assertEqual(self.run_ledger("open", "--project", "nothing").stdout, "")

    def test_finish_needs_a_start_and_happens_once(self):
        missing = self.run_ledger("finish", "d-missing", "--outcome", "accepted", *UNVERIFIED, check=False)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("no start line", missing.stderr)
        dispatch_id = self.run_ledger(*START).stdout.strip()
        self.run_ledger("finish", dispatch_id, "--outcome", "accepted", *UNVERIFIED, "--rework-rounds", "1")
        again = self.run_ledger("finish", dispatch_id, "--outcome", "rejected", "--cause", "other", check=False)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already has a finish line", again.stderr)

    def test_start_rejects_unknown_choices(self):
        bad = self.run_ledger(*[a if a != "codex" else "nobody" for a in START], check=False)
        self.assertNotEqual(bad.returncode, 0)

    def test_route_by_is_groupable_without_changing_default_summary(self):
        for route, rework in (("judge", 0), ("judge", 1), ("table", 0)):
            dispatch_id = self.run_ledger(*START, "--route-by", route).stdout.strip()
            self.run_ledger("finish", dispatch_id, "--outcome", "accepted", *UNVERIFIED, "--rework-rounds", str(rework))
        spec = importlib.util.spec_from_file_location("judge_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        with mock.patch.dict(os.environ, self.env):
            rows = ledger.summary_rows(keys=("route_by",))
            self.assertEqual([(r["route_by"], r["n"], r["first_pass"]) for r in rows],
                             [("judge", 2, .5), ("table", 1, 1)])
            with self.assertRaises(ValueError):
                ledger.summary_rows(keys=("task",))
        self.assertEqual(ledger.SUMMARY_KEYS, ("agent", "model", "kind", "grade"))
        [default] = json.loads(self.run_ledger("summary", "--json").stdout)
        self.assertNotIn("route_by", default)
        self.assertEqual(default["n"], 3)

    def test_summary_counts_first_pass_and_fallbacks(self):
        first = self.run_ledger(*START).stdout.strip()
        second = self.run_ledger(*START, "--reason", "fallback-quota").stdout.strip()
        self.run_ledger("finish", first, "--outcome", "accepted", *UNVERIFIED)
        self.run_ledger("finish", second, "--outcome", "accepted", *UNVERIFIED, "--rework-rounds", "2")
        row = self.run_ledger("summary").stdout.splitlines()[1].split()
        self.assertEqual(row[:5], ["codex", "m1", "implement", "medium", "2"])
        self.assertEqual(row[5:9], ["50%", "100%", "0", "1"])

    def test_summary_json_reports_the_same_counts_with_quota_and_error(self):
        ids = [self.run_ledger(*START).stdout.strip() for _ in range(3)]
        self.run_ledger("finish", ids[0], "--outcome", "accepted", *UNVERIFIED)
        self.run_ledger("finish", ids[1], "--outcome", "quota")
        self.run_ledger("finish", ids[2], "--outcome", "error", "--cause", "other")
        [row] = json.loads(self.run_ledger("summary", "--json").stdout)
        self.assertEqual((row["agent"], row["kind"], row["n"], row["quota"], row["error"]), ("codex", "implement", 3, 1, 1))
        self.assertAlmostEqual(row["first_pass"], 1 / 3)

    def test_deferred_runs_never_ran_and_stay_out_of_the_summary(self):
        """A desktop `blocked` envelope is not run yet: no quality, failure or quota data (owner, 28/11/2026)."""
        ids = [self.run_ledger(*START).stdout.strip() for _ in range(3)]
        self.run_ledger("finish", ids[0], "--outcome", "accepted", *UNVERIFIED)
        self.run_ledger("finish", ids[1], "--outcome", "deferred")
        self.run_ledger("finish", ids[2], "--outcome", "deferred")
        [row] = json.loads(self.run_ledger("summary", "--json").stdout)
        self.assertEqual((row["n"], row["accepted"], row["quota"], row["error"]), (1, 1, 0, 0))
        self.assertEqual((row["closed_late"], row["cancelled"]), (0, 0))  # a deferred run is not one closed late
        self.assertNotIn(ids[1], self.run_ledger("open").stdout)

    def test_only_deferred_runs_leave_no_summary_row(self):
        self.run_ledger("finish", self.run_ledger(*START).stdout.strip(), "--outcome", "deferred")
        self.assertEqual(json.loads(self.run_ledger("summary", "--json").stdout), [])

    def test_summary_without_finished_runs_says_so(self):
        self.run_ledger(*START)
        self.assertIn("no finished dispatches", self.run_ledger("summary").stdout)

    def test_malformed_lines_are_skipped(self):
        self.path.write_text("not json\n")
        result = self.run_ledger("open")
        self.assertIn("malformed line 1", result.stderr)

    def test_json_lines_that_are_not_objects_are_skipped(self):
        self.path.write_text('["start"]\n42\n')
        result = self.run_ledger("open")
        self.assertIn("malformed line 1", result.stderr)
        self.assertIn("malformed line 2", result.stderr)

    def test_objects_that_are_not_records_are_skipped(self):
        self.path.write_text('{}\n{"id": "d1"}\n{"event": "start", "id": "d2"}\n{"event": "finish", "id": "d3"}\n')
        for command in ("open", "summary"):
            result = self.run_ledger(command)
            self.assertEqual(result.returncode, 0, result.stderr)
            for n in (1, 2, 3, 4):
                self.assertIn(f"malformed line {n}", result.stderr)

    def test_accepted_refuses_without_receipt_and_does_not_finish(self):
        dispatch = self.run_ledger(*START).stdout.strip()
        done = self.run_ledger("finish", dispatch, "--outcome", "accepted", check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("passing verify receipt", done.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_head_binding_cannot_bypass_receipt_gate(self):
        dispatch = self.run_ledger(*START).stdout.strip()
        done = self.run_ledger("finish", dispatch, "--outcome", "accepted",
                               "--head", "a" * 40, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("passing verify receipt", done.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_head_binding_accepts_matching_receipt_and_refuses_another_head(self):
        checkout = Path(self.dir.name) / "checkout"
        checkout.mkdir()
        def git(*args):
            return subprocess.run(["git", "-C", str(checkout), *args], capture_output=True,
                                  text=True, check=True).stdout.strip()
        git("init", "-q")
        git("config", "user.name", "Synthetic Author")
        git("config", "user.email", "author@example.com")
        git("commit", "--allow-empty", "-qm", "Create fixture")
        head = git("rev-parse", "HEAD")
        dispatch = self.run_ledger(*START, "--checkout", str(checkout)).stdout.strip()
        criteria = Path(self.dir.name) / "criteria.json"
        criteria.write_text("[]")
        done = subprocess.run([sys.executable, "-I", str(LEDGER.parent / "record.py"),
            "verify", "--id", dispatch, "--head", head, "--tests", "passed", "--mechanical", "passed",
            "--criteria-file", str(criteria), "--checkout", str(checkout)],
            capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        mismatch = self.run_ledger("finish", dispatch, "--outcome", "accepted", "--head", "0" * 40,
                                   "--checkout", str(checkout), check=False)
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertIn("passing verify receipt", mismatch.stderr)
        self.assertEqual(len(self.records()), 1)
        self.run_ledger("finish", dispatch, "--outcome", "accepted", "--head", head,
                        "--checkout", str(checkout))
        finish = self.records()[-1]
        self.assertEqual((finish["head"], finish["verified_head"], finish["agent"]),
                         (head, head, "codex"))
        self.assertFalse(finish["accept_unverified"])

    def test_matching_head_receipt_passes_but_stale_failed_or_other_checkout_refuses(self):
        checkout = Path(self.dir.name) / "checkout"
        checkout.mkdir()
        def git(*args):
            return subprocess.run(["git", "-C", str(checkout), *args], capture_output=True,
                                  text=True, check=True).stdout.strip()
        git("init", "-q")
        git("config", "user.name", "Synthetic Author")
        git("config", "user.email", "author@example.com")
        (checkout / "file").write_text("before")
        git("add", ".")
        git("commit", "-qm", "Create fixture")
        head = git("rev-parse", "HEAD")
        dispatch = self.run_ledger(*START, "--checkout", str(checkout)).stdout.strip()
        record = LEDGER.parent / "record.py"
        criteria = Path(self.dir.name) / "criteria.json"
        criteria.write_text("[]")
        def receipt(mechanical="passed"):
            done = subprocess.run([sys.executable, "-I", str(record), "verify", "--id", dispatch,
                "--head", git("rev-parse", "HEAD"), "--tests", "passed", "--mechanical", mechanical,
                "--criteria-file", str(criteria), "--checkout", str(checkout)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
        def finish(path=checkout):
            return self.run_ledger("finish", dispatch, "--outcome", "accepted", "--checkout", str(path), check=False)
        receipt("failed")
        self.assertNotEqual(finish().returncode, 0)
        receipt()
        self.assertNotEqual(finish(LEDGER.parents[3]).returncode, 0)
        (checkout / "file").write_text("after")
        git("commit", "-qam", "Change fixture")
        self.assertNotEqual(finish().returncode, 0)
        receipt()
        self.assertEqual(finish().returncode, 0)
        self.assertEqual(self.records()[-1]["verified_head"], git("rev-parse", "HEAD"))
        self.assertNotEqual(head, self.records()[-1]["verified_head"])

    def test_escape_requires_reason_and_is_private_and_counted(self):
        dispatch = self.run_ledger(*START).stdout.strip()
        for args in [("--accept-unverified",), ("--accept-unverified", "--unverified-cause", "nothing-to-test", "--reason", " ")]:
            done = self.run_ledger("finish", dispatch, "--outcome", "accepted", *args, check=False)
            self.assertNotEqual(done.returncode, 0)
        self.run_ledger("finish", dispatch, "--outcome", "accepted", "--accept-unverified", "--unverified-cause", "nothing-to-test", "--reason", "No runnable checks")
        rec = self.records()[-1]
        self.assertTrue(rec["accept_unverified"])
        self.assertEqual(len(rec["reason_id"]), 64)
        self.assertNotIn("No runnable checks", self.path.read_text())
        [row] = json.loads(self.run_ledger("summary", "--json").stdout)
        self.assertEqual(row["accepted_unverified"], 1)

    def test_all_other_outcomes_need_no_verification(self):
        for outcome in ("rejected", "timeout", "stalled", "error", "blocked", "needs-permission", "quota", "cancelled"):
            dispatch = self.run_ledger(*START).stdout.strip()
            cause = ("--cause", "other") if outcome in ("rejected", "error", "blocked", "needs-permission") else ()
            self.run_ledger("finish", dispatch, "--outcome", outcome, *cause)
            self.assertNotIn("accept_unverified", self.records()[-1])

    # The routing query's record: --install, --work-type, --level and pick_rank.

    def test_base_merge_start_and_finish_use_the_routed_author(self):
        from tests.test_route_pick import BASE_MERGE_MATRIX, host

        (self.path.parent / "host.md").write_text(host(BASE_MERGE_MATRIX))
        argv = ("start", "--project", "demo", "--task", "sync branch", "--kind", "implement",
                "--grade", "easy", "--level", "1", "--pick-kind", "base-merge", "--budget", "5")
        codex = ("--agent", "codex", "--install", "codexalt", "--model", "gpt-6.1-terra")
        for flags, reason in (
            (codex, "base-merge requires --author"),
            ((*codex, "--author", "codex", "--author", "claude"), "requires a single author family"),
            (("--author", "codex", "--agent", "claude", "--model", "claude-haiku-5-5"), "not the author family"),
            ((*codex[:-1], "gpt-6.2-astra", "--author", "codex"), "model not listed for codexalt"),
            ((*codex, "--author", "codex", "--effort", "high"), "effort not listed for codexalt"),
        ):
            with self.subTest(reason=reason):
                refused = self.run_ledger(*argv, *flags, check=False)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(reason, refused.stderr)
                self.assertFalse(self.path.exists())

        dispatch = self.run_ledger(*argv, *codex, "--author", "codex", "--effort", "low").stdout.strip()
        start = self.records()[-1]
        self.assertEqual((start["pick_result"], start["pick_rank"]), (["codexalt"], 1))
        head = "a" * 40
        self.run_ledger("finish", dispatch, "--outcome", "accepted", "--head", head,
                        *UNVERIFIED)
        finish = self.records()[-1]
        self.assertEqual((finish["agent"], finish["head"]), ("codex", head))

    def test_base_merge_cannot_start_without_a_pick(self):
        refused = self.run_ledger(*START, "--pick-kind", "base-merge", "--author", "codex", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("base-merge requires an assignment matrix", refused.stderr)
        self.assertFalse(self.path.exists())

    def write_matrix_host(self):
        from tests.test_route_pick import host, MATRIX
        matrix = MATRIX.replace("works on image-generation, transcription, frontend",
                                "works on image-generation, transcription, frontend; roles code-review")
        (self.path.parent / "host.md").write_text(host(matrix))

    def start_picked(self, agent, model, *extra, check=True):
        argv = ["start", "--project", "demo", "--task", "add page", "--kind", "implement", "--grade", "hard",
                "--agent", agent, "--model", model, "--budget", "30", "--work-type", "frontend", "--level", "3", *extra]
        return self.run_ledger(*argv, check=check)

    def test_every_kind_requires_a_level(self):
        base = START[:-2]
        for kind in ("implement", "review", "advise", "committee"):
            argv = [kind if arg == "implement" else arg for arg in base]
            with self.subTest(kind=kind):
                result = self.run_ledger(*argv, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--level", result.stderr)
        self.assertFalse(self.path.exists())

    def test_every_kind_requires_a_level_with_a_usable_matrix(self):
        self.write_matrix_host()
        base = START[:-2]
        for kind in ("implement", "review", "advise", "committee"):
            argv = [kind if arg == "implement" else arg for arg in base]
            with self.subTest(kind=kind):
                result = self.run_ledger(*argv, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--level", result.stderr)
                self.assertFalse(self.path.exists())

    def test_user_choice_cannot_override_a_routed_model(self):
        self.write_matrix_host()
        result = self.run_ledger(*START, "--level", "1", "--agent", "claude",
                                 "--model", "claude-fable-5", "--reason", "user-choice", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertRegex(result.stderr, r"claude claude-")
        self.assertFalse(self.path.exists())

    def test_a_usable_matrix_with_no_eligible_runner_does_not_allow_a_start(self):
        self.write_matrix_host()
        result = self.run_ledger(*START, "--level", "3", "--work-type", "video", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no eligible", result.stderr)
        self.assertFalse(self.path.exists())

    def gateway_matrix(self, *, local=False):
        from tests.decision_matrix_fixture import machine
        (self.path.parent / 'host.md').write_text(machine(present=('claude', 'codex')))
        path = self.path.parent / 'decision-matrix.json'
        candidates = [
            {'install': 'claudegw', 'model': 'vendor-test', 'effort': 'medium'},
            {'install': 'claudealt', 'model': 'vendor-test', 'effort': 'medium'},
            {'install': 'codex', 'model': 'gpt-6.2-sol', 'effort': 'medium'},
        ]
        path.write_text(json.dumps({'schema': 1, 'consent': '2026-12-07', 'installs': {
            'claudegw': {'levels': [1, 5], 'gateway': ['vendor-test'], **({'local': True} if local else {})},
            'claudealt': {'levels': [1, 5], 'gateway': ['vendor-test']},
            'codex': {'levels': [1, 5]},
        }, 'rows': {'implement.feature': {'1-4': candidates, '5': {'plan': True, 'run': candidates}}}}))
        path.chmod(0o600)

    def gateway_start(self, project, install='claudegw', *, check=True):
        family, model = ('codex', 'gpt-6.2-sol') if install == 'codex' else ('claude', 'vendor-test')
        return self.run_ledger(*START, '--project', project, '--agent', family, '--install', install,
                               '--model', model, '--effort', 'medium', check=check)

    def test_remote_gateway_allows_two_open_dispatches(self):
        self.gateway_matrix()
        first = self.gateway_start('first').stdout.strip()
        second = self.gateway_start('first', check=False)
        self.assertEqual(second.returncode, 0, second.stderr)
        records = self.records()
        self.assertEqual([row['id'] for row in records], [first, second.stdout.strip()])
        self.assertTrue(all(row['gateway'] is True and row['family'] == 'unknown' and 'local' not in row
                            for row in records))

    def test_local_gateway_start_is_machine_wide_until_finish_or_staleness(self):
        self.gateway_matrix(local=True)
        first = self.gateway_start('first').stdout.strip()
        refused = self.gateway_start('second', check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertEqual(refused.stdout, '')
        self.assertEqual(refused.stderr, f'ledger: refused: local gateway install claudegw has an open dispatch {first}\n')
        self.assertEqual(len(self.records()), 1)
        self.assertIs(self.records()[0]['local'], True)
        self.gateway_start('second', 'claudealt')
        self.gateway_start('first', 'codex')
        self.gateway_start('second', 'codex')
        self.run_ledger('finish', first, '--outcome', 'cancelled')
        second = self.gateway_start('second').stdout.strip()
        rows = self.records()
        rows[-1]['ts'] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        self.assertEqual(rows[-1]['id'], second)
        self.path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.gateway_start('third')

    def test_concurrent_starts_of_one_local_gateway_append_only_one_dispatch(self):
        from concurrent.futures import ThreadPoolExecutor
        self.gateway_matrix(local=True)
        with ThreadPoolExecutor(max_workers=2) as workers:
            starts = [workers.submit(self.gateway_start, project, check=False) for project in ('first', 'second')]
            winner, refused = sorted((start.result() for start in starts), key=lambda result: result.returncode)
        self.assertEqual((winner.returncode, refused.returncode), (0, 1))
        ident = winner.stdout.strip()
        self.assertEqual(refused.stderr, f'ledger: refused: local gateway install claudegw has an open dispatch {ident}\n')
        self.assertEqual([row['id'] for row in self.records()], [ident])

    def borrowed_review_matrix(self, selected=3, security_effort="high"):
        from tests.decision_matrix_fixture import machine
        (self.path.parent / "host.md").write_text(machine(present=("claude", "codex")))
        author = [{"install": "claude", "model": "claude-sonnet-5-5", "effort": "low"}]
        def row(effort):
            return {f"1-{selected - 1}": author, str(selected): [
                {"install": "codexalt", "model": "gpt-6.2-sol", "effort": effort}],
                ("5" if selected == 4 else "4-5"): author}
        data = {"schema": 1, "consent": "2026-12-07", "installs": {
            "claude": {"levels": [1, 5]}, "codexalt": {"levels": [selected, selected]}},
            "rows": {"review.code": row("high"), "review.security": row(security_effort)}}
        path = self.path.parent / "decision-matrix.json"
        path.write_text(json.dumps(data))
        path.chmod(0o600)
        return [*START, "--kind", "review", "--review-kind", "code", "--pick-kind", "code-review",
                "--author", "claude", "--selected-level", "3", "--install", "codexalt",
                "--model", "gpt-6.2-sol", "--effort", "high"]

    def test_advise_start_keeps_a_named_install_through_a_recent_block(self):
        from tests.decision_matrix_fixture import machine
        (self.path.parent / "host.md").write_text(machine(present=("claude", "codex")))
        path = self.path.parent / "decision-matrix.json"
        path.write_text(json.dumps({"schema": 1, "consent": "2026-12-07", "installs": {
            "claude": {"levels": [1, 5]}, "codexalt": {"levels": [1, 5]}},
            "rows": {"advisor": {"1-5": [{"install": "codexalt", "model": "gpt-6.2-sol", "effort": "medium"}]}}}))
        path.chmod(0o600)
        argv = [*START, "--kind", "advise", "--coordinator", "claude", "--install", "codexalt",
                "--model", "gpt-6.2-sol", "--effort", "medium"]
        dispatch = self.run_ledger(*argv).stdout.strip()
        self.run_ledger("finish", dispatch, "--outcome", "blocked", "--blocked-by", "login")
        refused = self.run_ledger(*argv, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("recent run blocked (login)", refused.stderr)
        self.assertEqual(len(self.records()), 2)
        self.run_ledger(*argv, "--named", "codexalt")
        self.assertEqual((self.records()[-1]["event"], self.records()[-1]["install"]), ("start", "codexalt"))

    def test_borrowed_start_records_exact_confirmed_cell_and_original_level(self):
        args = self.borrowed_review_matrix()
        self.run_ledger(*args, "--review-kind", "docs")
        record, = self.records()
        self.assertEqual((record["grade"], record["level"], record["install"], record["model"], record["effort"]),
                         ("medium", 2, "codexalt", "gpt-6.2-sol", "high"))
        self.assertEqual((record["row"], record["row_rank"], record["pick_rank"], record["pick_result"]),
                         ("review.code", 1, 1, ["codexalt"]))
        query = record["pick_query"]
        self.assertEqual((query["review_kind"], query["kind"], query["author"]), ("docs", "code-review", "claude"))
        self.assertEqual((query["requested_level"], query["selected_level"], query["nearest_level"],
                          query["route_reason"]), (2, 3, True, "independence-level-band"))

    def test_borrowed_pick_ranks_the_selected_row_from_one_snapshot(self):
        argv = self.borrowed_review_matrix()
        path = self.path.parent / "decision-matrix.json"
        data = json.loads(path.read_text())
        row = data["rows"]["review.code"]
        row["3"] = [*row["1-2"], *row["3"]]  # The first configured tuple is the author's.
        path.write_text(json.dumps(data))
        spec = importlib.util.spec_from_file_location("borrowed_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import decision_matrix as dm
        args = ledger.build_parser().parse_args([*argv, "--checkout", str(self.home)])
        with mock.patch.object(os, "environ", self.env), \
                mock.patch.object(dm, "load_source", wraps=dm.load_source) as snapshot, \
                mock.patch.object(dm, "rank_of", wraps=dm.rank_of) as rank:
            fields, _ = ledger.pick_fields(args)
        snapshot.assert_called_once()
        rank.assert_called_once()
        self.assertEqual(rank.call_args.args[2:], ("review.code", 3, "codexalt", "gpt-6.2-sol", "high"))
        self.assertEqual((fields["level"], fields["row_rank"], fields["pick_rank"]), (2, 2, 1))

    def test_borrowed_start_refuses_a_missing_picker_survivor_before_append(self):
        argv = self.borrowed_review_matrix()
        spec = importlib.util.spec_from_file_location("refused_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import route_pick
        args = ledger.build_parser().parse_args([*argv, "--checkout", str(self.home)])
        empty = route_pick.Pick("valid", None, 3, "code-review")
        with mock.patch.object(os, "environ", self.env), \
                mock.patch.object(route_pick, "pick", return_value=empty) as pick, self.assertRaises(SystemExit):
            args.func(args)
        self.assertEqual(pick.call_args.args[2], 3)
        self.assertFalse(self.path.exists())

    def test_wrapper_launches_the_cell_recorded_by_start(self):
        args = self.borrowed_review_matrix()
        import delegate_env
        import log_scan
        ident = self.run_ledger(*args).stdout.strip()
        command = ["codexalt", "exec", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=high"]
        argv = ["delegate_env.py", "--family", "codex", "--", *command]
        logs = self.home / ".finolabs/logs"
        with mock.patch.object(os, "environ", {**self.env, "FNL_DISPATCH_ID": ident}), \
                mock.patch.object(sys, "argv", argv), mock.patch.object(log_scan, "run_log_folder", return_value=logs), \
                mock.patch.object(subprocess, "call", return_value=0) as child:
            self.assertEqual(delegate_env.main(), 0)
            self.assertEqual(child.call_args.args[0], command)
        start, ended = self.records()
        self.assertEqual((ended["event"], ended["id"], ended["exit"]), ("ended", start["id"], 0))

    def test_forged_or_changed_review_selection_refuses_before_append(self):
        args = self.borrowed_review_matrix()
        for flags in (("--agent", "claude"), ("--install", "codex"), ("--model", "gpt-6.2-astra"),
                      ("--effort", "medium"), ("--selected-level", "1"), ("--pick-kind", "docs-review"),
                      ("--author", "unknown")):
            with self.subTest(flags=flags):
                self.assertNotEqual(self.run_ledger(*args, *flags, check=False).returncode, 0)
                self.assertFalse(self.path.exists())
        self.borrowed_review_matrix(selected=4)  # The same tuple is now available only at a different level.
        self.assertNotEqual(self.run_ledger(*args, check=False).returncode, 0)
        self.assertFalse(self.path.exists())
        (self.path.parent / "decision-matrix.json").write_text("{")
        self.assertNotEqual(self.run_ledger(*args, check=False).returncode, 0)
        self.assertFalse(self.path.exists())

    def test_borrowed_combined_review_requires_compatible_cells(self):
        args = [*self.borrowed_review_matrix(), "--review-kind", "both", "--pick-kind", "security-review"]
        self.borrowed_review_matrix(security_effort="medium")
        refused = self.run_ledger(*args, check=False)
        self.assertIn("need separate review dispatches", refused.stderr)
        self.assertFalse(self.path.exists())
        self.borrowed_review_matrix()
        self.run_ledger(*args)
        query = self.records()[0]["pick_query"]
        self.assertEqual((query["review_kind"], query["kind"], query["selected_level"]), ("both", "security-review", 3))

    def test_review_without_an_explicit_pick_kind_still_routes(self):
        self.write_matrix_host()
        argv = ["review" if arg == "implement" else arg for arg in START]
        result = self.run_ledger(*argv, "--level", "3", "--author", "claude", "--review-kind", "code",
                                 "--model", "gpt-6.2-sol", check=False)
        self.assertEqual(result.returncode, 0)
        record = self.records()[-1]
        self.assertEqual(record.get("pick_query", {}).get("kind"), "code-review")

    def test_review_requires_an_author_and_the_routed_family(self):
        self.write_matrix_host()
        for agent, model, authors in (("codex", "gpt-6.2-sol", []),
                                     ("claude", "claude-sonnet-5-5", ["--author", "antigravity"])):
            with self.subTest(agent=agent):
                result = self.run_ledger(*START, "--kind", "review", "--review-kind", "code", "--level", "3",
                                         "--agent", agent, "--model", model, *authors, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("assigned this review to codex" if authors else "requires --author", result.stderr)
                self.assertFalse(self.path.exists())

    def exception_gh(self, comments, login="owner", head="a" * 40, owner_file=None):
        """A fake gh on a synthetic PATH: the pull request view and the host CLI's login (docs/specs/review-scope.md D)."""
        folder = Path(self.dir.name) / "bin"
        folder.mkdir(exist_ok=True)
        state = Path(self.dir.name) / "gh.json"
        pr = {"headRefOid": head, "comments": comments}
        state.write_text(json.dumps({"pr": pr, "login": login,
                                     "graph": owner_answer({**pr, "state": "OPEN"}, owner_file)}))
        fake = folder / "gh"
        fake.write_text(f"#!{sys.executable}\n" + f"""import json, sys
state = json.load(open({str(state)!r}))
args = sys.argv[1:]
if args[:2] == ["pr", "view"] and args[2] == "7" and args[3:5] == ["--repo", "owner/demo"]:
    print(json.dumps(state["pr"]))
elif args == ["api", "user", "--jq", ".login"] and state["login"]:
    print(state["login"])
elif args[:2] == ["api", "graphql"]:
    print(json.dumps(state["graph"]))
else:
    sys.exit(1)
""")
        fake.chmod(0o700)
        self.env["PATH"] = f"{folder}{os.pathsep}{os.defpath}"

    def test_an_owner_exception_lets_its_family_start_that_review(self):
        # docs/specs/review-scope.md D3: the route assigns codex; the owner's exception names claude for code.
        self.write_matrix_host()
        head = "a" * 40

        def note(cid, reviewer="claude", at=head, who="owner", kind="code"):
            return {"body": f"<!-- fnl-exception kind={kind} head={at} reviewer={reviewer} -->", "author": {"login": who},
                    "includesCreatedEdit": False, "url": f"https://github.com/owner/demo/pull/7#issuecomment-{cid}"}
        argv = [*START, "--kind", "review", "--level", "3", "--author", "antigravity", "--agent", "claude",
                "--model", "claude-sonnet-5-5"]
        refused = self.run_ledger(*argv, "--review-kind", "code", check=False)
        self.assertIn("assigned this review to codex", refused.stderr)  # no exception: as today
        exception = ["--review-kind", "code", "--exception", "301", "--pr", "7", "--repo", "owner/demo"]
        for comments, login, extra, reason in (
            ([note(301, who="org-admin")], "owner", exception, "no owner exception by the host CLI's login"),
            ([note(301)], None, exception, "no owner exception by the host CLI's login"),
            ([note(301, at="b" * 40)], "owner", exception, "names kind code, head bbbbbbbbbbbb and family claude"),
            ([note(301, kind="security")], "owner", exception, "names kind security"),
            ([note(301)], "owner", exception[:-4], "needs --kind review, one --review-kind, --pr and --repo"),
            ([note(301)], "owner", ["--review-kind", "both", *exception[2:]], "one --review-kind"),
        ):
            with self.subTest(reason=reason, login=login):
                self.exception_gh(comments, login)
                result = self.run_ledger(*argv, *extra, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertFalse(self.path.exists())
        self.exception_gh([note(301, reviewer="antigravity")])
        result = self.run_ledger(*[a if a != "claude" else "antigravity" for a in argv[:-2]], "--model", "default",
                                 *exception, check=False)
        self.assertNotIn("names an author family", result.stderr)  # Q7, owner decision 10/12/2026
        # docs/specs/hosted-exceptions.md rule 6: the owner file on the default branch names another ID, then this one.
        self.exception_gh([note(301)], owner_file="1002\n")
        result = self.run_ledger(*argv, *exception, check=False)
        self.assertIn("comment 301 is no owner exception", result.stderr)
        self.exception_gh([note(301)], owner_file="1001\n")
        self.run_ledger(*argv, *exception)
        record = self.records()[-1]
        self.assertEqual((record["exception"], record["pick_query"]["review_kind"]), (301, "code"))

    def test_a_review_of_two_author_families_routes_to_a_third(self):
        # A pull request with claude and codex commits: neither author family may review it, a third one does.
        self.write_matrix_host()
        argv = [*START, "--kind", "review", "--review-kind", "code", "--level", "3", "--author", "codex", "--author", "claude",
                "--author", "codex"]
        for agent, model in (("claude", "claude-sonnet-5-5"), ("codex", "gpt-6.2-sol")):
            with self.subTest(agent=agent):
                refused = self.run_ledger(*argv, "--agent", agent, "--model", model, check=False)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("assigned this review to antigravity", refused.stderr)
                self.assertFalse(self.path.exists())
        import review_route
        output = io.StringIO()
        with mock.patch.object(os, "environ", self.env), \
                mock.patch.object(review_route, "author_evidence", return_value=(("claude", "codex"), {})), \
                contextlib.redirect_stdout(output):
            self.assertEqual(review_route.main(["--base", "a" * 40, "--kind", "code", "--level", "3"]), 0)
        family, _, _, install, model, *options = output.getvalue().splitlines()[0].split()
        self.assertEqual((family, install), ("antigravity", "antigravity"))
        flags = dict(option.split("=", 1) for option in options)
        start = [*argv, "--agent", family, "--install", install, "--selected-level", flags["selected-level"],
                 "--pick-kind", flags["pick-kind"], "--effort", flags["effort"]]
        self.run_ledger(*start, "--model", model)
        refused = self.run_ledger(*start, "--model", "synthetic-wrong-model", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(f"--install {install} --model {model}", refused.stderr)
        query = self.records()[-1]["pick_query"]
        self.assertEqual((query["author"], query["authors"]), ("claude", ["claude", "codex"]))
        self.assertEqual(self.records()[-1]["pick_result"], ["antigravity"])

    def test_a_single_author_keeps_the_old_record_and_old_records_still_read(self):
        self.write_matrix_host()
        argv = [*START, "--kind", "review", "--review-kind", "code", "--level", "3", "--agent", "codex",
                "--model", "gpt-6.2-sol"]
        self.run_ledger(*argv, "--author", "claude", "--author", "claude")
        query = self.records()[-1]["pick_query"]
        self.assertEqual(query["author"], "claude")
        self.assertNotIn("authors", query)
        # A record written before --author could repeat (a string `author`, no `authors`) reads beside the new form.
        start = self.records()[-1]
        new = dict(start, id=start["id"][:-1] + ("0" if start["id"][-1] != "0" else "1"))
        new["pick_query"] = dict(start["pick_query"], authors=["claude", "codex"])
        with self.path.open("a") as handle:
            handle.write(json.dumps(new) + "\n")
        spec = importlib.util.spec_from_file_location("multi_author_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        with mock.patch.dict(os.environ, self.env):
            starts, _ = ledger.load()
        self.assertEqual({r["pick_query"]["author"] for r in starts.values()}, {"claude"})
        self.assertEqual(len(starts), 2)
        self.run_ledger("summary")

    def test_an_invalid_matrix_refuses_without_writing(self):
        (self.path.parent / "host.md").write_text("## Assignment matrix\n- broken row\n")
        result = self.run_ledger(*START, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.path.exists())

    def test_a_review_start_requires_a_review_kind_and_records_the_given_one(self):
        self.write_matrix_host()
        args = [*START, "--kind", "review", "--author", "claude", "--level", "3", "--model", "gpt-6.2-sol"]
        refused = self.run_ledger(*args, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("a review requires --review-kind (code, security, docs, ui, both or a list)", refused.stderr)
        self.assertFalse(self.path.exists())
        self.run_ledger(*args, "--review-kind", "code")
        self.assertEqual(self.records()[-1]["pick_query"]["review_kind"], "code")
        # The routed kinds are recorded for post_review.py and merge_check.py (docs/specs/review-scope.md I6).
        self.assertEqual(self.records()[-1]["review_kinds"], ["code"])
        for value in ("code,ui", "code,code", "lint", "code,"):
            with self.subTest(value=value):
                result = self.run_ledger(*args, "--review-kind", value, check=False)
                self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.records()), 1)

    def test_requested_review_kind_controls_fallback_and_pick(self):
        self.write_matrix_host()
        args = [*START, "--kind", "review", "--review-kind", "code", "--author", "claude", "--level", "3",
                "--model", "gpt-6.2-sol"]
        for extra in (["--pick-kind", "docs-review"], ["--review-kind", "security"],
                      ["--review-kind", "docs", "--pick-kind", "docs-review"]):
            with self.subTest(extra=extra):
                result = self.run_ledger(*args, *extra, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.path.exists())
        self.run_ledger(*args, "--review-kind", "docs")
        query = self.records()[-1]["pick_query"]
        self.assertEqual((query["review_kind"], query["kind"]), ("docs", "code-review"))

    def test_a_higher_model_review_binds_the_install_and_model_from_its_row(self):
        from tests.test_route_pick import host
        matrix = ("## Assignment matrix\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                  "- claude: levels 1-5\n- claudealt: levels 1-5; model claude-fable-5; roles code-review\n"
                  "- codex: levels 1-5\n")
        (self.path.parent / "host.md").write_text(host(matrix))
        args = [*START, "--kind", "review", "--review-kind", "code", "--author", "claude",
                "--author-model", "claude-opus-5-5",
                "--level", "4", "--agent", "claude"]
        for install, model in (("claude", "claude-fable-5"), ("claudealt", "claude-opus-5-5")):
            failed = self.run_ledger(*args, "--install", install, "--model", model, check=False)
            self.assertIn("differs from the assigned higher-model review", failed.stderr)
            self.assertFalse(self.path.exists())
        self.run_ledger(*args, "--install", "claudealt", "--model", "claude-fable-5")

    def test_combined_review_uses_the_security_pick_only_when_the_rows_combine(self):
        from tests.test_route_pick import host
        matrix = ("## Assignment matrix\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                  "- codex: levels 1-5; roles code-review, security-review\n- claude: levels 1-5\n")
        config = self.path.parent / "host.md"
        config.write_text(host(matrix))
        args = [*START, "--kind", "review", "--author", "antigravity", "--review-kind", "both",
                "--model", "gpt-6.2-sol"]
        self.run_ledger(*args)
        self.assertEqual(self.records()[-1]["pick_query"]["kind"], "security-review")
        config.write_text(host(matrix.replace(", security-review", "").replace(
            "claude: levels 1-5", "claude: levels 1-5; roles security-review")))
        refused = self.run_ledger(*args, check=False)
        self.assertIn("need separate review dispatches", refused.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_one_dispatch_carries_every_kind_its_family_reviews_in_one_pass(self):
        # docs/specs/review-scope.md I6: one dispatch, several kinds, recorded so each marker counts for its kind only.
        from tests.test_route_pick import host
        matrix = ("## Assignment matrix\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                  "- codex: levels 1-5; roles code-review, security-review\n- claude: levels 1-5\n")
        config = self.path.parent / "host.md"
        config.write_text(host(matrix))
        args = [*START, "--kind", "review", "--author", "antigravity", "--model", "gpt-6.2-sol"]
        self.run_ledger(*args, "--review-kind", "docs,security,code")
        record = self.records()[-1]
        self.assertEqual((record["review_kinds"], record["pick_query"]["review_kind"], record["pick_query"]["kind"]),
                         (["code", "security", "docs"], "docs,security,code", "security-review"))
        config.write_text(host(matrix.replace(", security-review", "").replace(
            "claude: levels 1-5", "claude: levels 1-5; roles security-review")))
        refused = self.run_ledger(*args, "--review-kind", "code,security,docs", check=False)
        self.assertIn("code and security and docs need separate review dispatches", refused.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_the_code_and_docs_group_left_beside_a_separate_security_run_starts(self):
        # Code review B4 of PR 552: the group `review_route.py` emits is one the ledger accepts.
        from tests.test_route_pick import host
        matrix = ("## Assignment matrix\n- Consent: yes (2026-11-09)\n- Judge: host\n- claude: levels 1-5\n"
                  "- codex: levels 1-5; model gpt-6.2-astra; roles security-review\n"
                  "- codexalt: levels 1-5; model gpt-6.2-sol; roles code-review, docs-review\n")
        (self.path.parent / "host.md").write_text(host(matrix))
        args = [*START, "--kind", "review", "--author", "claude", "--install", "codexalt", "--model", "gpt-6.2-sol"]
        self.run_ledger(*args, "--review-kind", "code,docs")
        self.assertEqual(self.records()[-1]["review_kinds"], ["code", "docs"])
        refused = self.run_ledger(*args, "--review-kind", "code,security,docs", check=False)
        self.assertIn("need separate review dispatches", refused.stderr)

    def test_named_install_cannot_stand_in_for_a_different_agent_family(self):
        self.write_matrix_host()
        result = self.run_ledger(*START, "--level", "3", "--agent", "codex",
                                 "--install", "claude", "--model", "claude-opus-5-5", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.path.exists())

    def test_pick_rank_one_records_fields_and_prints_no_warning(self):
        self.write_matrix_host()
        result = self.start_picked("claude", "claude-opus-5-6", "--checkout", str(self.home))
        self.assertRegex(result.stdout, r"^d\d{8}-\d{6}-[0-9a-f]{4}\n$")
        self.assertEqual(result.stderr, "label: ◑ opus: add page · demo\n" + NO_LOG)
        rec = self.records()[-1]
        self.assertEqual((rec["work_type"], rec["level"], rec["pick_rank"]), ("frontend", 3, 1))
        self.assertNotIn("install", rec)

    def test_install_is_compared_in_place_of_the_agent(self):
        from tests.test_route_pick import MATRIX, host
        (self.path.parent / "host.md").write_text(host(MATRIX.replace("levels 1-5; works on frontend, design",
                                                                    "levels 1-5; works on design")))
        result = self.start_picked("claude-session", "claude-opus-5-5", "--install", "claudealt")
        self.assertIn("label: ◑ opus: add page · claudealt · demo\n", result.stderr)
        rec = self.records()[-1]
        self.assertEqual((rec["agent"], rec["install"], rec["pick_rank"]), ("claude-session", "claudealt", 1))
        other = self.start_picked("claude", "claude-sonnet-5-5", "--install", "claudealt", check=False)
        self.assertNotEqual(other.returncode, 0)
        self.assertIn("claudealt claude-opus-5-5", other.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_later_survivor_records_rank_and_user_choice_reason(self):
        self.write_matrix_host()
        result = self.start_picked("codex", "gpt-6.2-sol", "--reason", "user-choice")
        self.assertIn("off the preferred order: rank 2", result.stderr)
        rec = self.records()[-1]
        self.assertEqual((rec["pick_rank"], rec["reason"]), (2, "user-choice"))

    def test_a_codex_install_is_recorded(self):
        result = self.start_picked("codex", "gpt-5.5", "--install", "codexalt")
        self.assertEqual(result.returncode, 0)
        rec = self.records()[-1]
        self.assertEqual((rec["agent"], rec["install"]), ("codex", "codexalt"))
        bad = self.run_ledger(*START, "--install", "codex-alt", check=False)
        self.assertEqual(bad.returncode, 2)

    def test_pick_rank_uses_the_dispatching_coordinator(self):
        from tests.test_route_pick import host
        (self.path.parent / "host.md").write_text(host(agy="no"))
        argv = ["start", "--project", "demo", "--task", "t", "--kind", "implement", "--grade", "easy", "--budget", "5",
                "--agent", "antigravity", "--model", "gemini-helium-medium", "--work-type", "transcription",
                "--level", "2"]
        self.run_ledger(*argv, "--coordinator", "codex")
        self.assertEqual(self.records()[-1]["pick_rank"], 2)
        refused = self.run_ledger(*argv, "--coordinator", "claude", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("unreachable from claude", refused.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_pick_rank_matches_the_printed_replacement_of_an_excluded_pin(self):
        from tests.test_route_pick import host
        (self.path.parent / "host.md").write_text(host(
            "## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
            "- antigravity: levels 1-5; works on frontend; model gemini-4-argon-high\n\n"))
        result = self.start_picked("antigravity", "gemini-helium-medium")
        self.assertNotIn("off the preferred", result.stderr)
        self.assertEqual(self.records()[-1]["pick_rank"], 1)
        pinned = self.start_picked("antigravity", "gemini-4-argon-high", check=False)
        self.assertNotEqual(pinned.returncode, 0)
        self.assertIn("antigravity gemini-helium-medium", pinned.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_no_pick_rank_without_a_matrix(self):
        self.run_ledger(*START)
        rec = self.records()[-1]
        self.assertEqual(rec["level"], 2)
        self.assertEqual(rec["pick_result"], [])
        self.assertNotIn("pick_rank", rec)

    def test_an_unreadable_matrix_source_refuses_instead_of_allowing_no_preference(self):
        host = self.path.parent / "host.md"
        other = self.path.parent / "other.md"
        other.write_text("not the canonical host file")
        host.symlink_to(other)
        refused = self.run_ledger(*START, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("routing query failed", refused.stderr)
        self.assertFalse(self.path.exists())

    def test_a_failed_pick_refuses_without_writing_a_dispatch(self):
        self.write_matrix_host()
        spec = importlib.util.spec_from_file_location("pick_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import route_pick
        args = ledger.build_parser().parse_args(["start", "--project", "demo", "--task", "add page", "--kind", "advise",
                                                 "--grade", "hard", "--agent", "claude", "--budget", "30",
                                                 "--work-type", "frontend", "--level", "3"])
        output = io.StringIO()
        with mock.patch.object(route_pick, "pick", side_effect=RuntimeError("synthetic")), \
                mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(output), \
                self.assertRaises(SystemExit) as refused:
            args.func(args)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(len(str(refused.exception).splitlines()), 1)
        self.assertIn("routing query failed", str(refused.exception))
        self.assertFalse(self.path.exists())

    def test_the_recorded_query_is_the_one_the_coordinator_ran(self):
        # AC7 (docs/specs/routing-resolver.md decision 11): a review start records its own routing query, author
        # included, and ranks the dispatch within that query's survivors, not within an implement query.
        self.write_matrix_host()
        argv = ["start", "--project", "demo", "--task", "review 7", "--kind", "review", "--review-kind", "code",
                "--grade", "hard", "--agent", "codex", "--model", "gpt-6.2-sol", "--budget", "30", "--level", "3"]
        self.run_ledger(*argv, "--pick-kind", "code-review", "--author", "claude")
        rec = self.records()[-1]
        # No --coordinator: the record says claude, and the query uses route_pick.py's own default, as the
        # coordinator's own `route_pick.py pick` without the option does (code review of PR 418).
        self.assertEqual(rec["coordinator"], "claude")
        self.assertEqual(rec["pick_query"], {"kind": "code-review", "review_kind": "code", "work_type": None, "level": 3, "author": "claude",
                                             "coordinator": None, "retry": False, "requested_level": 3,
                                             "selected_level": 3, "nearest_level": False, "route_reason": "assigned",
                                             "selected_effort": "medium"})
        self.assertNotIn("claude", rec["pick_result"])
        self.assertIn("codex", rec["pick_result"])
        self.run_ledger(*argv, "--pick-kind", "code-review", "--author", "claude", "--author-model", "claude-haiku-5-5")
        self.assertEqual(self.records()[-1]["pick_query"]["author_model"], "claude-haiku-5-5")
        self.assertIn("claude", self.records()[-1]["pick_result"])
        import route_pick
        with mock.patch.dict(os.environ, self.env):
            expected = route_pick.rank(route_pick.pick((self.path.parent / "host.md").read_text(), None, 3,
                                                       author="claude", dispatcher=None, kind="code-review"),
                                       "codex", "gpt-6.2-sol")
        self.assertEqual(rec["pick_rank"], expected[0])
        self.run_ledger("start", "--project", "demo", "--task", "plan", "--kind", "advise", "--grade", "easy",
                        "--agent", "codex", "--model", "gpt-6.1-terra", "--budget", "5", "--level", "2", "--retry")
        self.assertEqual(self.records()[-1]["pick_query"]["kind"], "advisor")
        self.assertTrue(self.records()[-1]["pick_query"]["retry"])

    def test_start_records_head0_and_keep_lines_load_quietly(self):
        # docs/specs/route-evidence.md part B: a start records the checkout's head; keep lines and older starts
        # without head0 load without a malformed warning and change no summary.
        repo = Path(self.dir.name).resolve() / "repo"
        repo.mkdir()
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        git = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                                           env=env).stdout.strip()
        git("init", "-q")
        git("config", "user.name", "Synthetic Author")
        git("config", "user.email", "author@example.com")
        git("commit", "--allow-empty", "-qm", "Base")
        head = git("rev-parse", "HEAD")
        self.run_ledger(*START, "--checkout", str(repo))
        self.assertEqual(self.records()[-1]["head0"], head)
        self.run_ledger(*START, "--checkout", str(Path(self.dir.name)))
        self.assertIsNone(self.records()[-1]["head0"])
        for branch in ("fix/\u00e4nderung", "fix/a+b"):  # names the gate accepts but refs/ ASCII paths do not
            git("checkout", "-qb", branch)
            git("commit", "--allow-empty", "-qm", branch)
            self.run_ledger(*START, "--checkout", str(repo))
            self.assertEqual(self.records()[-1]["head0"], git("rev-parse", "HEAD"))
        git("pack-refs", "--all")
        self.run_ledger(*START, "--checkout", str(repo))
        self.assertEqual(self.records()[-1]["head0"], git("rev-parse", "HEAD"))
        git("checkout", "-q", head)
        before = self.run_ledger("open").stdout
        with self.path.open("a") as stream:
            stream.write(json.dumps({"event": "keep", "ts": "2026-12-15T00:00:00+00:00", "project": "demo",
                                     "kind": "implement", "level": 1, "tasks": 1, "reason": "brief-costs-more",
                                     "route_by": "table", "head": head, "branch": "0" * 12,
                                     "checkout_id": None, "coord_session": None}) + "\n")
            stream.write(json.dumps({"event": "start", "id": "d20261201-000000-0000", "ts": "2026-12-01T00:00:00+00:00",
                                     "project": "demo", "task": "old", "kind": "implement", "grade": "easy",
                                     "agent": "codex", "model": "m1", "reason": "routing"}) + "\n")
        result = self.run_ledger("open")
        self.assertNotIn("malformed", result.stderr)
        self.assertIn("d20261201-000000-0000", result.stdout)
        self.assertEqual(result.stdout.count("\n"), before.count("\n") + 1)

    def test_start_branch_is_validated_and_never_stored(self):
        result = self.run_ledger(*START, "--branch", "a..b", check=False)
        self.assertEqual(result.returncode, 2)
        self.run_ledger(*START, "--branch", "feature/synthetic", "--checkout", ".")
        self.assertNotIn("feature/synthetic", self.path.read_text())

    def test_bind_head_binds_the_current_head_for_review_routing(self):
        # AC4: a desktop or local session binds its head without hand-written implement records.
        repo = Path(self.dir.name).resolve() / "repo"
        repo.mkdir()
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        git = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                                           env=env).stdout.strip()
        git("init", "-q")
        git("config", "user.name", "Synthetic Author")
        git("config", "user.email", "author@example.com")
        git("commit", "--allow-empty", "-qm", "Base")
        base = git("rev-parse", "HEAD")
        git("commit", "--allow-empty", "-qm", "Change\n\nCo-Authored-By: Claude Opus 5.5 <noreply@example.com>")
        head = git("rev-parse", "HEAD")
        result = self.run_ledger("bind-head", "--agent", "claude-session", "--checkout", str(repo))
        self.assertEqual(result.stdout, f"bound {head[:12]} to claude\n")
        rec = self.records()[-1]
        self.assertEqual((rec["event"], rec["head"], rec["agent"]), ("bind", head, "claude-session"))
        self.assertRegex(rec["checkout_id"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.run_ledger("open").returncode, 0)
        self.assertNotIn("malformed", self.run_ledger("open").stderr)
        # The head is read without starting git (security review of PR 418). Loading the ledger puts its own folder
        # on the path, so review_route resolves when this test runs alone (round 21 of PR 418).
        spec = importlib.util.spec_from_file_location("bind_ledger", LEDGER)
        ledger_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger_module)
        import review_route
        ledger = self.path.read_text()
        self.assertEqual(review_route.author_families(repo, ledger, base=base), ("claude",))
        # docs/specs/higher-model-reviews.md part C: the trailer raises the rank, only `--model` completes it.
        self.assertNotIn("model", rec)
        self.assertEqual(review_route.author_evidence(repo, ledger, base=base)[1], {"claude": (3, False)})
        self.run_ledger("bind-head", "--agent", "claude-session", "--model", "claude-sonnet-5-5", "--checkout", str(repo))
        self.assertEqual(self.records()[-1]["model"], "claude-sonnet-5-5")
        self.assertEqual(review_route.author_evidence(repo, self.path.read_text(), base=base)[1], {"claude": (3, True)})
        self.assertNotEqual(self.run_ledger("bind-head", "--agent", "claude", "--model", "two words", "--checkout", str(repo),
                                            check=False).returncode, 0)
        args = ledger_module.build_parser().parse_args(["bind-head", "--agent", "codex", "--checkout", str(repo)])
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()) as output, \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("git forbidden")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("git forbidden")):
            args.func(args)
        self.assertEqual(output.getvalue(), f"bound {head[:12]} to codex\n")
        self.assertEqual(self.records()[-1]["checkout_id"], rec["checkout_id"])
        # Round-2 review of PR 418: past the readers' cumulative budget the bind refuses and writes nothing.
        count = len(self.records())
        with mock.patch.dict(os.environ, self.env), mock.patch.object(review_route, "MAX_LOOKUP_BYTES", 0), \
                mock.patch.dict(review_route.spent, {"bytes": 0}), self.assertRaises(SystemExit) as refusal:
            args.func(args)
        self.assertIn("bind-head refused", str(refusal.exception))
        self.assertEqual(len(self.records()), count)
        refused = self.run_ledger("bind-head", "--agent", "claude", "--checkout", self.dir.name, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertNotEqual(self.run_ledger("bind-head", "--agent", "human", "--checkout", str(repo),
                                            check=False).returncode, 0)

    def test_new_options_reject_values_outside_their_lists(self):
        for extra in (["--install", "Claude Work"], ["--install", "other"], ["--work-type", "cooking"],
                      ["--level", "0"], ["--level", "6"]):
            with self.subTest(extra=extra):
                result = self.run_ledger(*START, *extra, check=False)
                self.assertEqual(result.returncode, 2)
        self.assertFalse(self.path.exists())
        spec = importlib.util.spec_from_file_location("lists_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        import assignments
        self.assertEqual(ledger.WORK_TYPES, list(assignments.TYPES))
        self.assertEqual(ledger.INSTALL.pattern, assignments.NAME.pattern)

    def write_starts(self, entries):
        lines = []
        for n, (agent, extra) in enumerate(entries):
            rec = {"event": "start", "id": f"d{n}", "ts": "2026-11-10T01:00:00+00:00", "project": "demo",
                   "task": "t", "kind": "implement", "grade": "hard", "agent": agent, "model": "m",
                   "reason": "routing", **extra}
            lines.append(json.dumps(rec))
        self.path.write_text("\n".join(lines) + "\n")

    def test_summary_shows_rank_shares_over_ranked_dispatches_only(self):
        self.write_starts([("codex", {"pick_rank": 1}), ("codex", {"pick_rank": 1}), ("codex", {"pick_rank": 2}),
                           ("codex", {"pick_rank": 0}), ("codex", {}), ("codex", {"work_type": "frontend"}),
                           ("claude-session", {"install": "claudealt", "pick_rank": 1}),
                           ("antigravity", {}), ("antigravity", {})])
        output = self.run_ledger("summary").stdout.splitlines()
        self.assertEqual(output[0], "ledger: no finished dispatches match")
        start = output.index("preferred order (shares over dispatches with a pick rank)")
        rows = {line.split()[0]: line.split()[1:] for line in output[start + 2:]}
        self.assertEqual(rows["codex"], ["4", "50%", "25%", "25%", "2"])
        self.assertEqual(rows["claudealt"], ["1", "100%", "0%", "0%", "0"])
        self.assertEqual(rows["antigravity"], ["0", "-", "-", "-", "2"])
        self.assertEqual(self.run_ledger("summary", "--json").stdout, "[]\n")

    def test_summary_of_older_records_is_unchanged(self):
        self.write_starts([("codex", {}), ("codex", {"work_type": "frontend", "level": 3})])
        self.assertEqual(self.run_ledger("summary").stdout, "ledger: no finished dispatches match\n")
        self.run_ledger("finish", "d0", "--outcome", "rejected", "--cause", "other")
        output = self.run_ledger("summary").stdout
        self.assertNotIn("preferred order", output)
        self.assertEqual(len(output.splitlines()), 2)


class LedgerLocationTest(unittest.TestCase):
    """The default file: the finolabs home, or the older XDG file while only that one exists."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.home = Path(self.dir.name) / "home"
        self.xdg = Path(self.dir.name) / "xdg"
        self.home.mkdir()
        account(self, self.home)
        env = {k: v for k, v in os.environ.items() if k != "ORCHESTRATION_LEDGER"}
        self.env = {**env, "HOME": str(self.home), "XDG_STATE_HOME": str(self.xdg), "FNL_WORKTREE_CLEAN": "manual"}

    def start(self):
        return subprocess.run([sys.executable, "-I", str(LEDGER), *START], capture_output=True, text=True, env=self.env, check=True)

    def test_a_new_machine_writes_to_the_finolabs_home_in_private_folders(self):
        self.start()
        ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.assertTrue(ledger.is_file())
        self.assertFalse(self.xdg.exists())
        for folder in (self.home / ".finolabs", self.home / ".finolabs/vibecode"):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700, folder)

    def test_an_existing_older_ledger_cannot_redirect_storage(self):
        old = self.xdg / "finolabs-vibecode/ledger.jsonl"
        old.parent.mkdir(parents=True)
        old.write_text("")
        self.start()
        self.assertEqual(old.read_text(), "")
        self.assertTrue((self.home / ".finolabs").exists())
        new = self.home / ".finolabs/vibecode/ledger.jsonl"
        new.parent.mkdir(parents=True, exist_ok=True)
        new.write_text("")
        self.start()
        self.assertEqual(len(new.read_text().splitlines()), 1)
        self.assertEqual(old.read_text(), "")


class AwayLedgerTest(unittest.TestCase):
    """Away decisions: decision, question_denied and decision_review lines beside dispatch history."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.home = account(self, Path(self.dir.name) / "home")
        self.path = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.path.parent.mkdir(parents=True)
        spec = importlib.util.spec_from_file_location("away_ledger", LEDGER)
        self.ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ledger)

    DISPATCHES = [
        {"event": "start", "id": "d1", "ts": "2026-11-09T01:00:00+00:00", "project": "demo", "task": "parser",
         "kind": "implement", "grade": "medium", "agent": "codex", "model": "m1", "reason": "routing", "route_by": "table"},
        {"event": "finish", "id": "d1", "ts": "2026-11-09T01:30:00+00:00", "outcome": "accepted", "rework_rounds": 0},
        {"event": "start", "id": "d2", "ts": "2026-11-09T02:00:00+00:00", "project": "demo", "task": "advice",
         "kind": "advise", "grade": "easy", "agent": "claude", "model": "m2", "reason": "routing", "route_by": "table"},
        {"event": "finish", "id": "d2", "ts": "2026-11-09T02:10:00+00:00", "outcome": "rejected", "rework_rounds": 1},
    ]
    AWAY = [
        {"event": "decision", "id": "q20261109-010000-aaaa", "ts": "2026-11-09T01:00:00+00:00", "project": "demo",
         "lease_start": 1000.0, "rung": "table", "settled": "yes", "by": "jev", "of": 3, "probability": 0.6, "precedents": 2,
         "topic": "schema"},
        {"event": "decision", "id": "q20261109-010000-aaaa", "ts": "2026-11-09T01:01:00+00:00", "project": "demo",
         "lease_start": 1000.0, "rung": "advisor", "settled": "yes", "by": "codex", "option": 2, "of": 3,
         "dispatch": "d20261109-010100-abcd", "model": "m1", "precedents": 2, "topic": "schema"},
        {"event": "decision", "id": "q20261109-020000-bbbb", "ts": "2026-11-09T02:00:00+00:00", "project": "demo",
         "lease_start": 1000.0, "rung": "table", "settled": "yes", "by": "host-small", "of": 2, "probability": 0.9,
         "precedents": 0, "topic": "naming"},
        {"event": "decision", "id": "q20261109-030000-cccc", "ts": "2026-11-09T03:00:00+00:00", "project": "demo",
         "lease_start": 1000.0, "rung": "park", "settled": "yes", "by": "claude", "precedents": 0, "topic": "deploy"},
        {"event": "decision", "id": "q20261110-010000-dddd", "ts": "2026-11-10T01:00:00+00:00", "project": "demo",
         "lease_start": 9000.0, "rung": "host", "settled": "yes", "by": "claude", "option": 1, "of": 2, "model": "m3",
         "precedents": 1, "topic": "tests"},
        {"event": "question_denied", "ts": "2026-11-09T01:05:00+00:00", "lease_start": 1000.0},
        {"event": "question_denied", "ts": "2026-11-09T01:06:00+00:00", "lease_start": 1000.0},
        {"event": "decision_review", "id": "q20261109-010000-aaaa", "ts": "2026-11-09T09:00:00+00:00", "verdict": "kept"},
        {"event": "decision_review", "id": "q20261109-010000-aaaa", "ts": "2026-11-09T09:05:00+00:00", "verdict": "reversed"},
        {"event": "decision_review", "id": "q20261109-020000-bbbb", "ts": "2026-11-09T09:06:00+00:00", "verdict": "kept"},
    ]

    def write(self, records, extra=""):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in records) + extra)
        self.path.chmod(0o600)

    def run_quiet(self, function, *args, **kwargs):
        errors, output = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(output):
            value = function(*args, **kwargs)
        return value, output.getvalue(), errors.getvalue()

    def test_load_keeps_its_two_maps_and_skips_away_lines_silently(self):
        self.write(self.DISPATCHES)
        before, _, _ = self.run_quiet(self.ledger.load)
        self.write(self.DISPATCHES[:2] + self.AWAY + self.DISPATCHES[2:])
        after, _, errors = self.run_quiet(self.ledger.load)
        self.assertIsInstance(after, tuple)
        self.assertEqual(len(after), 2)
        self.assertEqual(after, before)
        self.assertEqual(errors, "")
        # A truly malformed line still reports, and an away line missing its fields is no dispatch.
        self.write(self.DISPATCHES + self.AWAY, extra="{broken\n")
        after, _, errors = self.run_quiet(self.ledger.load)
        self.assertEqual(after, before)
        self.assertEqual(errors, "ledger: skipping malformed line %d\n" % (len(self.DISPATCHES + self.AWAY) + 1))

    def test_away_reader_returns_only_the_three_new_event_types(self):
        self.write(self.DISPATCHES + self.AWAY + [{"event": "decision"}, {"event": "other"}], extra="{broken\n")
        records, _, errors = self.run_quiet(self.ledger.load_away)
        self.assertEqual(errors, "")
        self.assertEqual(records, self.AWAY)
        self.path.unlink()
        self.assertEqual(self.ledger.load_away(), [])

    def test_dispatch_summary_numbers_are_unchanged_by_away_lines(self):
        self.write(self.DISPATCHES)
        rows = self.ledger.summary_rows()
        picks = self.ledger.pick_rows()
        self.write(self.AWAY[:3] + self.DISPATCHES + self.AWAY[3:])
        self.assertEqual(self.ledger.summary_rows(), rows)
        self.assertEqual(self.ledger.pick_rows(), picks)
        args = self.ledger.build_parser().parse_args(["summary", "--json"])
        _, output, _ = self.run_quiet(args.func, args)
        self.assertEqual(json.loads(output), json.loads(json.dumps(rows)))

    def test_away_section_per_lease(self):
        self.write(self.DISPATCHES + self.AWAY)
        leases = self.ledger.away_rows()
        self.assertEqual([lease["lease_start"] for lease in leases], [1000.0, 9000.0])
        first, second = leases
        self.assertEqual(first["decisions"], 3)
        # A table weighs the options and never decides: a decision with only a table has no deciding rung.
        self.assertEqual(first["by_rung"], {"advisor": 1, "park": 1})
        self.assertEqual(first["by_advisor"], {"codex m1": 1})
        self.assertEqual(first["table_p"], {"n": 2, "min": 0.6, "median": 0.75, "max": 0.9})
        self.assertEqual((first["parked"], first["denied"]), (1, 2))
        # The later review of one id replaces the earlier one: one reversed of two reviewed.
        self.assertEqual((first["reviewed"], first["reversed"]), (2, 1))
        self.assertEqual(first["no_precedent"], 2)
        self.assertEqual((second["decisions"], second["by_rung"], second["denied"], second["reviewed"]),
                         (1, {"host": 1}, 0, 0))
        args = self.ledger.build_parser().parse_args(["summary"])
        _, output, _ = self.run_quiet(args.func, args)
        self.assertIn("away decisions per lease", output)
        self.assertIn("advisor 1, park 1", output)
        self.assertIn("table top p: n 2", output)
        self.assertIn("reversed 1 of 2 reviewed", output)
        for word in ("schema", "naming"):
            self.assertNotIn(word, output)  # topic labels stay in the ledger file

    def test_away_section_reads_a_legacy_jev_probability(self):
        # Leases before 0.3.0 logged the top probability under rung `jev`; the table spread still counts it.
        legacy = {"event": "decision", "id": "q20261110-020000-eeee", "ts": "2026-11-10T02:00:00+00:00",
                  "project": "demo", "lease_start": 9000.0, "rung": "jev", "settled": "no", "by": "jev",
                  "probability": 0.5, "precedents": 0, "topic": "legacy"}
        self.write(self.DISPATCHES + self.AWAY + [legacy])
        second = self.ledger.away_rows()[1]
        self.assertEqual(second["table_p"], {"n": 1, "min": 0.5, "median": 0.5, "max": 0.5})
        self.assertEqual(second["by_rung"], {"host": 1})

    def test_summary_with_only_away_lines_prints_both_sections_honestly(self):
        self.write(self.AWAY)
        args = self.ledger.build_parser().parse_args(["summary"])
        _, output, _ = self.run_quiet(args.func, args)
        self.assertIn("ledger: no finished dispatches match", output)
        self.assertIn("away decisions per lease", output)


class StaleLedgerTest(unittest.TestCase):
    """`stale` previews open records past their budget and `stale --close --digest` closes exactly those."""

    def setUp(self):
        scratch = Path(__file__).resolve().parent.parent / ".finolabs" / "tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.dir = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.dir.cleanup)
        base = Path(self.dir.name).resolve()
        base.chmod(0o755)
        self.home = account(self, base / "home")
        self.path = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.path.parent.mkdir(parents=True, mode=0o700)
        self.home.joinpath(".finolabs").chmod(0o700)
        self.logs = base / "alt" / ".finolabs" / "logs"
        spec = importlib.util.spec_from_file_location("stale_ledger", LEDGER)
        self.ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ledger)
        import log_scan
        patch = mock.patch.object(log_scan, "run_log_folder", return_value=self.logs)
        patch.start()
        self.addCleanup(patch.stop)
        # `stale` acts on this repository's ledger project; these tests stand in a checkout named `demo`.
        self.resolve = self.ledger.this_project
        patch = mock.patch.object(self.ledger, "this_project", return_value="demo")
        self.project = patch.start()
        self.addCleanup(patch.stop)

    def start(self, ident, minutes_ago, budget, project="demo"):
        from datetime import datetime, timedelta, timezone
        ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
        return {"event": "start", "id": ident, "ts": ts, "project": project, "task": "t", "kind": "implement",
                "grade": "easy", "coordinator": "claude", "agent": "codex", "model": "m", "reason": "routing",
                "budget_min": budget}

    def write(self, records):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in records))
        self.path.chmod(0o600)

    def log(self, ident, text):
        self.logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.logs.chmod(0o700)
        (self.logs / (ident + ".log")).write_text(text)

    def records(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def finishes(self):
        return {r["id"]: r for r in self.records() if r["event"] == "finish"}

    def stale(self, *argv):
        args = self.ledger.build_parser().parse_args(["stale", *argv])
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                args.func(args)
            except (SystemExit, ValueError) as error:
                code = error.code if isinstance(error, SystemExit) else 1
        return code, out.getvalue(), err.getvalue()

    def preview_digest(self):
        code, out, err = self.stale()
        self.assertEqual(code, 0, err)
        return out, [line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("Digest: ")][0]

    def test_inside_budget_and_finished_records_are_never_listed_or_closed(self):
        done = {"event": "finish", "id": "d20261101-000000-dddd", "ts": "2026-11-01T01:00:00+00:00",
                "outcome": "rejected", "rework_rounds": 0}
        self.write([self.start("d20261101-000000-aaaa", 1500, 30), self.start("d20261101-000000-bbbb", 10, 30),
                    self.start("d20261101-000000-cccc", 500, None), self.start("d20261101-000000-dddd", 900, 30),
                    done])
        out, digest = self.preview_digest()
        self.assertIn("d20261101-000000-aaaa", out)
        for ident in ("bbbb", "cccc", "dddd"):
            self.assertNotIn("d20261101-000000-" + ident, out)
        self.assertEqual(len(self.records()), 5)  # the preview writes no ledger line
        code, _, err = self.stale("--close", "--digest", digest[:12])
        self.assertEqual(code, 0, err)
        self.assertEqual(set(self.finishes()), {"d20261101-000000-aaaa", "d20261101-000000-dddd"})

    # Scope: `stale` sees only this repository's project unless --all-projects widens the preview.

    MINE, OTHER = "d20261101-000000-a101", "d20261101-000000-a102"

    def write_two_projects(self):
        self.write([self.start(self.MINE, 1500, 30), self.start(self.OTHER, 1500, 30, project="other-app")])

    def test_stale_previews_and_closes_only_this_repositorys_project(self):
        self.write_two_projects()
        out, digest = self.preview_digest()
        self.assertIn(self.MINE, out)
        self.assertNotIn(self.OTHER, out)
        self.assertNotIn("other-app", out)
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        self.assertEqual(set(self.finishes()), {self.MINE})

    def test_all_projects_widens_the_preview_with_a_warning_and_binds_the_scope(self):
        self.write_two_projects()
        code, out, err = self.stale("--all-projects")
        self.assertEqual(code, 0, err)
        self.assertIn(self.ledger.ALL_PROJECTS_WARNING, out)
        self.assertIn(self.MINE, out)
        self.assertIn(self.OTHER, out)
        self.assertIn("stale --close --all-projects --digest", out)
        digest = [line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("Digest: ")][0]
        before = self.path.read_bytes()
        code, _, _ = self.stale("--close", "--digest", digest)  # the scope is part of what the digest binds
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.stale("--close", "--all-projects", "--digest", digest)[0], 0)
        self.assertEqual(set(self.finishes()), {self.MINE, self.OTHER})

    def test_a_one_project_preview_closes_only_from_that_project(self):
        self.write_two_projects()
        _, digest = self.preview_digest()
        before = self.path.read_bytes()
        code, _, _ = self.stale("--close", "--all-projects", "--digest", digest)
        self.assertNotEqual(code, 0)
        self.project.return_value = "other-app"  # the same preview, closed from another repository's checkout
        code, _, _ = self.stale("--close", "--digest", digest)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.project.return_value = "demo"
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        self.assertEqual(set(self.finishes()), {self.MINE})

    def test_an_unresolved_project_refuses_without_all_projects(self):
        self.write_two_projects()
        self.project.return_value = None
        code, out, _ = self.stale()
        self.assertNotEqual(code, 0)
        self.assertNotIn("Digest:", out)
        with self.assertRaises(ValueError) as refused:
            self.ledger.stale_preview()
        self.assertIn("--all-projects", str(refused.exception))
        self.assertEqual(self.stale("--all-projects")[0], 0)

    def test_the_project_resolves_as_status_does_from_the_checkout_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder).resolve() / "demo-repo"
            (repo / "sub").mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
            self.assertEqual(self.resolve(cwd=str(repo / "sub")), "demo-repo")
            self.assertIsNone(self.resolve(cwd=folder))  # outside any repository

    # The dispatch wrapper's `ended` line: read by load, open and stale, never a finish, ignored by summary.

    def ended(self, ident, code):
        return {"event": "ended", "id": ident, "ts": "2026-11-01T00:00:00+00:00", "exit": code}

    def test_ended_lines_fill_their_own_map_and_are_never_finishes(self):
        ident = "d20261101-000000-c001"
        self.write([self.start(ident, 30, 60), self.ended(ident, "load_guard"), {"event": "ended", "id": ident},
                    self.ended(ident, "other")])
        err, ended = io.StringIO(), {}
        with contextlib.redirect_stderr(err):
            starts, finishes = self.ledger.load(ended)
            plain = self.ledger.load()
        self.assertEqual((set(starts), finishes), ({ident}, {}))
        self.assertEqual(ended[ident]["exit"], "load_guard")
        self.assertEqual(plain, (starts, finishes))  # callers that pass no map see the two maps unchanged
        self.assertNotIn("malformed line 2", err.getvalue())
        self.assertIn("malformed line 3", err.getvalue())  # an ended line without its keys is still malformed
        self.assertIn("malformed line 4", err.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.ledger.cmd_open(self.ledger.build_parser().parse_args(["open"]))
        [line] = out.getvalue().splitlines()
        self.assertTrue(line.startswith(ident))
        self.assertTrue(line.endswith("ended exit=load_guard"))

    def test_summary_ignores_ended_lines(self):
        done, running = "d20261101-000000-c002", "d20261101-000000-c003"
        finish = {"event": "finish", "id": done, "ts": "2026-11-02T00:00:00+00:00", "outcome": "rejected",
                  "rework_rounds": 0}
        self.write([self.start(done, 3000, 30), self.ended(done, 0), finish,
                    self.start(running, 3000, 30), self.ended(running, 1)])
        [row] = self.ledger.summary_rows()
        self.assertEqual((row["n"], row["accepted"], row["error"]), (1, 0, 0))

    def test_an_ended_run_is_due_without_waiting_for_twice_its_budget(self):
        ids = {name: "d20261101-000000-" + name for name in ("c101", "c102", "c103", "c104")}
        self.write([self.start(ids["c101"], 1500, 800), self.ended(ids["c101"], 3),    # ended nonzero: error
                    self.start(ids["c102"], 1500, 800), self.ended(ids["c102"], 0),    # ended 0: cancelled
                    self.start(ids["c103"], 1500, 800),                                # no ended line: waits 2x budget
                    self.start(ids["c104"], 120, 30), self.ended(ids["c104"], 1)])     # ended, under 24 hours
        self.log(ids["c101"], "exit=0\n")  # the ended line wins; the log is not read
        out, digest = self.preview_digest()
        listed = {ident for ident in ids.values() if ident in out}
        self.assertEqual(listed, {ids["c101"], ids["c102"]})
        self.assertIn("ended exit=3  -> error", out)
        self.assertIn("ended exit=0  -> cancelled", out)
        [clean] = [line for line in out.splitlines() if line.startswith(ids["c102"])]
        self.assertIn(f"no verdict; first try: ledger.py finish {ids['c102']} --outcome <verdict>", clean)
        [failed] = [line for line in out.splitlines() if line.startswith(ids["c101"])]
        self.assertNotIn("finish", failed)
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        finishes = self.finishes()
        self.assertEqual(set(finishes), {ids["c101"], ids["c102"]})
        self.assertEqual(finishes[ids["c101"]]["outcome"], "error")
        self.assertEqual(finishes[ids["c102"]]["outcome"], "cancelled")
        self.assertIn("run ended exit 0; no verdict recorded", finishes[ids["c102"]]["note"])
        self.assertTrue(self.ledger.closed_late(finishes[ids["c102"]]))  # in no failure rate
        for finish in finishes.values():
            self.assertNotEqual(finish["outcome"], "accepted")

    def test_older_than_hours_lowers_the_floor_for_an_ended_run_even_inside_its_budget(self):
        ident = "d20261101-000000-c201"
        self.write([self.start(ident, 120, 600), self.ended(ident, 1)])
        code, out, _ = self.stale()
        self.assertEqual(code, 0)
        self.assertNotIn(ident, out)
        code, out, err = self.stale("--older-than-hours", "1")
        self.assertEqual(code, 0, err)
        self.assertIn(ident, out)
        digest = [line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("Digest: ")][0]
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        self.assertEqual(self.finishes()[ident]["outcome"], "error")

    def test_nothing_past_budget_prints_so_and_writes_no_preview(self):
        self.write([self.start("d20261101-000000-bbbb", 10, 30)])
        code, out, _ = self.stale()
        self.assertEqual(code, 0)
        self.assertIn("no open records past the stale threshold", out)
        self.assertNotIn("Digest:", out)

    def test_by_default_a_record_is_stale_past_twice_its_budget_and_at_least_24_hours(self):
        ids = {name: "d20261101-000000-" + name for name in ("a001", "a002", "a003", "a004", "a005", "a006")}
        self.write([self.start(ids["a001"], 120, 30),     # past its budget, under 24 hours: open
                    self.start(ids["a002"], 1500, 30),    # past 24 hours and twice its budget: stale
                    self.start(ids["a003"], 1500, 800),   # past 24 hours, under twice its budget: open
                    self.start(ids["a004"], 1700, 800),   # past both: stale
                    self.start(ids["a005"], 1500, None),  # no usable budget, past 24 hours: stale
                    self.start(ids["a006"], 1000, None)])  # no usable budget, under 24 hours: open
        out, digest = self.preview_digest()
        listed = {ident for ident in ids.values() if ident in out}
        self.assertEqual(listed, {ids["a002"], ids["a004"], ids["a005"]})
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        self.assertEqual(set(self.finishes()), {ids["a002"], ids["a004"], ids["a005"]})

    def test_older_than_hours_sets_the_threshold_but_never_reaches_inside_a_budget(self):
        ids = {name: "d20261101-000000-" + name for name in ("b001", "b002", "b003", "b004")}
        self.write([self.start(ids["b001"], 120, 30),     # past one hour and its budget: stale
                    self.start(ids["b002"], 50, 30),      # under one hour: open
                    self.start(ids["b003"], 90, 100),     # past one hour, inside its budget: open
                    self.start(ids["b004"], 90, None)])   # no usable budget, past one hour: stale
        code, out, err = self.stale("--older-than-hours", "1")
        self.assertEqual(code, 0, err)
        listed = {ident for ident in ids.values() if ident in out}
        self.assertEqual(listed, {ids["b001"], ids["b004"]})
        digest = [line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("Digest: ")][0]
        # The close rechecks each record against the threshold the preview used, not the default.
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        self.assertEqual(set(self.finishes()), {ids["b001"], ids["b004"]})

    def test_older_than_hours_is_bounded_and_belongs_to_the_preview(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30)])
        for value in ("0", "-1", "8761", "x"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    self.ledger.build_parser().parse_args(["stale", "--older-than-hours", value])
        _, digest = self.preview_digest()
        before = self.path.read_bytes()
        code, _, _ = self.stale("--close", "--digest", digest, "--older-than-hours", "1")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_preview_lists_id_age_and_label_only(self):
        start = self.start("d20261101-000000-aaaa", 1500, 30)
        start.update(project="demo", task="003 T101", model="synthetic-model")
        self.write([start])
        out, _ = self.preview_digest()
        [line] = [line for line in out.splitlines() if line.startswith("d20261101-000000-aaaa")]
        self.assertIn("demo: 003 T101", line)
        self.assertNotIn("synthetic-model", out)

    def test_session_start_counts_stale_closed_records_as_closed(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30), self.start("d20261101-000000-bbbb", 10, 30)])
        _, digest = self.preview_digest()
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        sys.path.insert(0, str(LEDGER.parents[3] / "scripts"))
        import session_start
        demo = Path(self.dir.name).resolve() / "demo"
        (demo / ".git").mkdir(parents=True)
        with mock.patch("os.getcwd", return_value=str(demo)):
            self.assertEqual(session_start.open_dispatches(), "1 open in this project")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.ledger.cmd_open(self.ledger.build_parser().parse_args(["open"]))
        self.assertEqual([line.split()[0] for line in out.getvalue().splitlines()], ["d20261101-000000-bbbb"])

    def test_digest_mismatch_writes_nothing(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30)])
        _, digest = self.preview_digest()
        wrong = ("0" if digest[0] != "0" else "1") + digest[1:12]
        before = self.path.read_bytes()
        code, _, _ = self.stale("--close", "--digest", wrong)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)
        code, _, _ = self.stale("--close", "--digest", digest[:6])  # too short to identify a preview
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_close_without_a_preview_writes_nothing(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30)])
        before = self.path.read_bytes()
        code, _, _ = self.stale("--close", "--digest", "a" * 12)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_expired_preview_writes_nothing(self):
        import time as clock
        self.write([self.start("d20261101-000000-aaaa", 1500, 30)])
        _, digest = self.preview_digest()
        before = self.path.read_bytes()
        later = clock.time() + 3601
        with mock.patch.object(self.ledger.time, "time", return_value=later):
            code, _, _ = self.stale("--close", "--digest", digest)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_log_named_with_the_documented_slug_is_found(self):
        ident = "d20261101-000000-e002"
        self.write([self.start(ident, 1500, 45)])
        self.log(ident + "-add-parser", "output\nexit=1\n")
        out, _ = self.preview_digest()
        self.assertIn("exit=1  -> error", out)

    def test_a_held_finish_lock_ends_in_a_bounded_refusal(self):
        import fcntl, time
        self.write([self.start("d20261101-000000-e004", 1500, 45)])
        with self.ledger.dr.data_folder(self.ledger.FINISH_LOCK, create=True, private=True) as folder:
            other = os.open(".", os.O_RDONLY, dir_fd=folder)
            try:
                fcntl.flock(other, fcntl.LOCK_EX)
                started = time.monotonic()
                with mock.patch.object(self.ledger, "LOCK_WAIT", 0.3), self.assertRaises(SystemExit):
                    with self.ledger.finish_lock():
                        pass
                self.assertLess(time.monotonic() - started, 5)
            finally:
                os.close(other)
        with self.ledger.finish_lock():
            pass

    def test_close_reads_open_state_under_the_finish_lock(self):
        ident = "d20261101-000000-e003"
        self.write([self.start(ident, 1500, 45)])
        _, digest = self.preview_digest()
        held, real_lock, real_load = [], self.ledger.finish_lock, self.ledger.load

        @contextlib.contextmanager
        def lock():
            with real_lock():
                held.append(True)
                yield
                held.pop()

        def load(*args):
            self.assertTrue(held, "close read the open state outside the finish lock")
            return real_load(*args)

        with mock.patch.object(self.ledger, "finish_lock", lock), mock.patch.object(self.ledger, "load", load):
            self.ledger.stale_close(digest)
        self.assertEqual(self.finishes()[ident]["outcome"], "cancelled")

    def test_each_outcome_follows_the_log_and_none_is_accepted(self):
        ids = {name: "d20261101-000000-" + name for name in ("e001", "e000", "eeee", "ffff")}
        self.write([self.start(ident, 1500, 45) for ident in ids.values()])
        self.log(ids["e001"], "lots of output\nexit=1\n")
        self.log(ids["e000"], "x" * 500 + "\nexit=0\n")
        self.log(ids["eeee"], "still running, no exit line\n")
        out, digest = self.preview_digest()
        self.assertIn("exit=1", out)
        self.assertIn("no end recorded, log: none  -> cancelled", out)
        self.assertIn(f"exit=0  -> cancelled, no verdict; first try: ledger.py finish {ids['e000']}", out)
        self.assertIn("exit=1  -> error", out)
        code, _, err = self.stale("--close", "--digest", digest)
        self.assertEqual(code, 0, err)
        finishes = self.finishes()
        self.assertEqual(finishes[ids["e001"]]["outcome"], "error")
        self.assertEqual(finishes[ids["e000"]]["outcome"], "cancelled")  # its log says exit 0: ended well, no verdict
        self.assertIn("no verdict recorded", finishes[ids["e000"]]["note"])
        self.assertEqual(finishes[ids["eeee"]]["outcome"], "stalled")
        self.assertEqual(finishes[ids["ffff"]]["outcome"], "cancelled")
        for finish in finishes.values():
            self.assertIn("closed late", finish["note"])
            self.assertNotEqual(finish["outcome"], "accepted")
            self.assertNotIn("verified_head", finish)
            self.assertNotIn("accept_unverified", finish)
            self.assertNotIn("still running", json.dumps(finish))  # no log content is stored
        self.assertNotIn("still running", out)

    def test_the_exit_line_is_read_only_from_the_last_64_bytes(self):
        ident = "d20261101-000000-e002"
        self.write([self.start(ident, 1500, 45)])
        self.log(ident, "exit=1\n" + "y" * 100 + "\n")
        _, digest = self.preview_digest()
        self.stale("--close", "--digest", digest)
        self.assertEqual(self.finishes()[ident]["outcome"], "stalled")

    def test_a_symlinked_log_is_refused_and_its_record_left_open(self):
        ident = "d20261101-000000-e003"
        self.write([self.start(ident, 1500, 45), self.start("d20261101-000000-aaaa", 1500, 45)])
        self.log("other", "exit=1\n")
        (self.logs / (ident + ".log")).symlink_to(self.logs / "other.log")
        out, digest = self.preview_digest()
        self.assertIn("log: refused  -> left open", out)
        self.stale("--close", "--digest", digest)
        self.assertEqual(set(self.finishes()), {"d20261101-000000-aaaa"})

    def test_a_second_close_with_the_same_digest_writes_nothing(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30)])
        _, digest = self.preview_digest()
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        before = self.path.read_bytes()
        code, _, _ = self.stale("--close", "--digest", digest)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_record_finished_after_the_preview_is_not_closed_twice(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30), self.start("d20261101-000000-bbbb", 1500, 30)])
        _, digest = self.preview_digest()
        with self.path.open("a") as stream:
            stream.write(json.dumps({"event": "finish", "id": "d20261101-000000-aaaa", "ts": "2026-11-10T00:00:00+00:00",
                                     "outcome": "rejected", "rework_rounds": 0}) + "\n")
        self.assertEqual(self.stale("--close", "--digest", digest)[0], 0)
        finishes = [r for r in self.records() if r["event"] == "finish"]
        self.assertEqual(sorted(r["id"] for r in finishes),
                         ["d20261101-000000-aaaa", "d20261101-000000-bbbb"])

    def test_load_and_pause_status_see_closed_records_as_closed(self):
        self.write([self.start("d20261101-000000-aaaa", 1500, 30), self.start("d20261101-000000-bbbb", 10, 30)])
        _, digest = self.preview_digest()
        self.stale("--close", "--digest", digest)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            starts, finishes = self.ledger.load()
        self.assertEqual(err.getvalue(), "")  # finish lines written here are well formed
        self.assertEqual(set(starts), {"d20261101-000000-aaaa", "d20261101-000000-bbbb"})
        self.assertEqual(set(finishes), {"d20261101-000000-aaaa"})
        sys.path.insert(0, str(LEDGER.parent))
        import pause
        rows = pause.open_dispatches()
        self.assertEqual([row[0] for row in rows], ["d20261101-000000-bbbb"])


class LedgerReviewFixesTest(unittest.TestCase):
    """Defects found in the 14/11/2026 ledger data review (backlog section P)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.base = Path(self.dir.name).resolve()
        self.home = account(self, self.base / "home")
        self.path = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.path.parent.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "FNL_WORKTREE_CLEAN": "manual"}
        spec = importlib.util.spec_from_file_location("review_fixes_ledger", LEDGER)
        self.ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ledger)
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def run_ledger(self, *args, cwd=None, check=True):
        result = subprocess.run([sys.executable, "-I", str(LEDGER), *args], capture_output=True, text=True,
                                env=self.env, cwd=cwd)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def write(self, records):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in records))
        self.path.chmod(0o600)

    def records(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def pair(self, ident, minutes, kind="implement", **finish):
        start = {"event": "start", "id": ident, "ts": "2026-11-10T01:00:00+00:00", "project": "demo", "task": "t",
                 "kind": kind, "grade": "medium", "agent": "codex", "model": "m1", "reason": "routing",
                 "route_by": "table", "budget_min": 30}
        done = {"event": "finish", "id": ident, "ts": "2026-11-10T01:%02d:00+00:00" % minutes, "outcome": "accepted",
                "rework_rounds": 0, "tests": "passed", "note": "", "log_scan": "not_scanned", **finish}
        return [start, done]

    def git(self, *args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                       check=True, capture_output=True)

    # 1. Log location, refusal reason, empty log.
    def test_finish_accepts_a_log_in_the_main_checkout_from_a_linked_worktree(self):
        main, tree = self.base / "main", self.base / "tree"
        main.mkdir()
        self.git("init", "-q", cwd=main)
        self.git("commit", "-q", "--allow-empty", "-m", "init", cwd=main)
        self.git("worktree", "add", "-q", str(tree), cwd=main)
        logs = main / ".finolabs" / "logs"
        logs.mkdir(parents=True, mode=0o700)
        (main / ".finolabs").chmod(0o700)
        log = logs / "run.log"
        log.write_text("ordinary output\n")
        log.chmod(0o600)
        for extra in ([], ["--checkout", str(tree)]):
            with self.subTest(extra=extra):
                ident = self.run_ledger(*START, cwd=tree).stdout.strip()
                self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--log-path", str(log), *extra, cwd=tree)
                self.assertEqual(self.records()[-1]["log_scan"], "no_findings")

    def test_a_refused_log_gets_one_fixed_reason_line_without_the_path(self):
        ident = self.run_ledger(*START, cwd=self.base).stdout.strip()
        outside = self.base / "outside.log"
        outside.write_text("ordinary\n")
        result = self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--log-path", str(outside), cwd=self.base,
                                 check=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, self.ledger.LOG_REFUSED + "\n")
        self.assertNotIn(str(outside), result.stderr)
        self.assertIn(".finolabs/logs", self.ledger.LOG_REFUSED)

    def test_an_empty_log_is_not_scanned(self):
        logs = self.base / ".finolabs" / "logs"
        logs.mkdir(parents=True, mode=0o700)
        log = logs / "run.log"
        log.write_bytes(b"")
        log.chmod(0o600)
        ident = self.run_ledger(*START, cwd=self.base).stdout.strip()
        result = self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--log-path", str(log), cwd=self.base)
        self.assertEqual(self.records()[-1]["log_scan"], "not_scanned")
        self.assertIn("ledger: recorded; log_scan: not_scanned", result.stderr)

    # 2. Dispatch ids never repeat.
    def test_two_starts_in_the_same_second_with_the_same_token_get_different_ids(self):
        from datetime import datetime as real

        class Fixed(real):
            @classmethod
            def now(cls, tz=None):
                return real(2026, 11, 7, 17, 11, 43, tzinfo=tz)

        args = self.ledger.build_parser().parse_args(START)
        ids = []
        with mock.patch.object(self.ledger, "datetime", Fixed), \
                mock.patch.object(self.ledger.secrets, "token_hex", side_effect=["cf30", "cf30", "cf31"]):
            for _ in range(2):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                    args.func(args)
                ids.append(output.getvalue().strip())
        self.assertEqual(ids, ["d20261107-171143-cf30", "d20261107-171143-cf31"])
        self.assertEqual([r["id"] for r in self.records()], ids)

    # 3. Closed-late cancelled records and the text table.
    def test_closed_late_cancelled_records_stay_out_of_the_rates_and_medians(self):
        self.write(self.pair("d1", 10) + self.pair("d2", 50, outcome="quota") + self.pair("d3", 20, outcome="error")
                   + self.pair("d4", 30, outcome="cancelled", note="stopped by the user")
                   + self.pair("d5", 59, outcome="cancelled", note="closed late by ledger stale: no log")
                   + self.pair("d6", 58, outcome="cancelled", note="closed late by the coordinator: timed out"))
        [row] = self.ledger.summary_rows()
        self.assertEqual((row["n"], row["closed_late"], row["cancelled"]), (4, 2, 1))
        self.assertEqual(row["accepted"], 1 / 4)
        self.assertEqual(row["median_min"], 25)
        text = self.run_ledger("summary").stdout.splitlines()
        self.assertEqual(text[0].split()[-3:], ["quota", "error", "cancelled"])
        self.assertEqual(text[1].split()[-3:], ["1", "1", "1"])
        self.assertIn("closed late as cancelled, left out of the rates and medians: 2", text)

    # 4. Field validation.
    def test_rework_rounds_above_the_limit_need_a_reason(self):
        ident = self.run_ledger(*START).stdout.strip()
        refused = self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--rework-rounds", "6", check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("--rework-rounds above 4 needs a --reason", refused.stderr)
        negative = self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--rework-rounds", "-1", check=False)
        self.assertEqual(negative.returncode, 1)
        self.assertEqual(len(self.records()), 1)
        self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--rework-rounds", "3", "--reason", "Synthetic loop")
        self.assertEqual(self.records()[-1]["rework_rounds"], 3)

    def test_rework_limit_comes_from_the_recorded_setting(self):
        host = self.path.parent / "host.md"
        for text, limit in (("## Reviews\n\n- Rework limit: 3\n", 3), ("## Reviews\n- Rework limit: 2\n", 2),
                            ("## Reviews\n- Rework limit: 5\n", 4), ("## Reviews\n- Rework limit: 1\n", 4),
                            ("## Reviews\n- Rework limit: 3\n- Rework limit: 2\n", 4),
                            ("## Other\n- Rework limit: 2\n", 4), ("## Reviews\n```\n- Rework limit: 2\n```\n", 4),
                            ("## Reviews\n- Rework limit: three\n", 4), ("", 4)):
            with self.subTest(text=text):
                host.write_text(text)
                ident = self.run_ledger(*START).stdout.strip()
                over = self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--rework-rounds", str(limit + 1),
                                       check=False)
                self.assertEqual(over.returncode, 1)
                self.assertIn(f"--rework-rounds above {limit} needs a --reason", over.stderr)
                self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--rework-rounds", str(limit))
                self.assertEqual(self.records()[-1]["rework_rounds"], limit)

    def test_settings_rework_limit_controls_finish_validation(self):
        import settings

        (self.path.parent / "host.md").write_text("## Reviews\n- Rework limit: 4\n")
        path = self.path.parent / "settings.json"
        path.write_text(json.dumps({"schema": 1, "converted": "2026-12-01", "reviews": {"rework_limit": 2}}))
        path.chmod(0o600)
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            self.assertEqual(self.ledger.rework_limit(), 2)
            for rounds in (2, 3):
                args = self.ledger.build_parser().parse_args(
                    ["finish", "d20261110-010000-0000", "--outcome", "rejected", "--cause", "other", "--rework-rounds", str(rounds)])
                if rounds == 2:
                    self.ledger.validate_finish(args)
                else:
                    with self.assertRaisesRegex(SystemExit, "above 2 needs a --reason"):
                        self.ledger.validate_finish(args)

    def test_accepted_with_failed_tests_is_refused(self):
        ident = self.run_ledger(*START).stdout.strip()
        refused = self.run_ledger("finish", ident, "--outcome", "accepted", "--tests", "failed",
                                  *UNVERIFIED, check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("cannot have --tests failed", refused.stderr)
        self.assertEqual(len(self.records()), 1)

    def test_a_routed_table_model_needs_no_explicit_matrix_pin(self):
        from tests.test_route_pick import host, MATRIX
        matrix = MATRIX.replace("works on image-generation, transcription, frontend",
                                "works on image-generation, transcription, frontend; roles code-review")
        (self.path.parent / "host.md").write_text(host(matrix))
        routed = self.run_ledger(*START, "--model", "gpt-6.1-terra", cwd=self.home)
        self.assertNotIn("warning", routed.stderr)
        self.assertEqual(self.records()[-1]["model"], "gpt-6.1-terra")

    def test_a_project_label_other_than_the_resolved_project_warns_and_still_records(self):
        import project_store
        args = self.ledger.build_parser().parse_args(START)
        found = ("found", mock.Mock(checkout=self.base, main=Path("lab")))
        for values, warned in (({"ledger": "lab"}, True), ({"ledger": "demo"}, False), ({}, True)):
            with self.subTest(values=values), \
                    mock.patch.object(project_store, "identity", return_value=found), \
                    mock.patch.object(project_store, "settings_state", return_value=("approved", values)):
                errors = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                    args.func(args)
                self.assertEqual("ledger: warning: project label differs from this repository's ledger project (lab)"
                                 in errors.getvalue().splitlines(), warned)
        self.assertEqual(len(self.records()), 3)

    # 5. Acceptance flags.
    def test_summary_flags_accepted_findings_and_reviews_without_a_url(self):
        self.write(self.pair("d1", 10, log_scan="findings") + self.pair("d2", 10, kind="review")
                   + self.pair("d3", 10, kind="review", review_posted=True))
        rows = self.ledger.summary_rows()
        self.assertEqual(sum(r["accepted_findings"] for r in rows), 1)
        self.assertEqual(sum(r["review_unposted"] for r in rows), 1)
        text = self.run_ledger("summary").stdout
        self.assertIn("flag: 1 accepted runs had log scan findings", text)
        self.assertIn("flag: 1 review acceptances have no --review-url", text)

    # 6. Retroactive records.
    def test_retro_records_are_marked_and_left_out_of_medians(self):
        ident = self.run_ledger(*START).stdout.strip()
        self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "other", "--retro")
        self.assertIs(self.records()[-1]["retro"], True)
        self.write(self.pair("d1", 10) + self.pair("d2", 30) + self.pair("d3", 0, retro=True))
        [row] = self.ledger.summary_rows()
        self.assertEqual((row["n"], row["retro"], row["median_min"]), (3, 1, 20))
        self.write(self.pair("d3", 0, retro=True))
        [only] = self.ledger.summary_rows()
        self.assertIsNone(only["median_min"])
        self.assertIn("retroactive records, left out of the medians: 1", self.run_ledger("summary").stdout)


def at(hm, day=10):
    return f"2026-11-{day:02d}T{hm}:00+00:00"


def z(hm, day=10):
    return f"2026-11-{day:02d}T{hm}:00Z"


def snap(measured, pools):
    return {"measured": measured, "pools": {k: {"remaining": r, "reset": t} for k, (r, t) in pools.items()}}


def mstart(ident, hm="01:00", day=10, **fields):
    rec = {"event": "start", "id": ident, "ts": at(hm, day), "project": "demo", "task": "t-" + ident,
           "kind": "implement", "grade": "medium", "agent": "claude", "model": "claude-sonnet-5-5",
           "reason": "routing", "route_by": "table", "budget_min": 30}
    rec.update(fields)
    return rec


def mfinish(ident, hm="01:30", day=10, **fields):
    rec = {"event": "finish", "id": ident, "ts": at(hm, day), "outcome": "accepted", "rework_rounds": 0,
           "tests": "passed", "note": "", "log_scan": "not_scanned"}
    rec.update(fields)
    return rec


def measured_pair(ident, day=10, first=0.62, last=0.58, start_measured="00:59", finish_measured="01:20",
                  start_reset="05:00", finish_reset="05:00", finish_at="01:30", pool="session/5h", **fields):
    s = mstart(ident, day=day, quota_start=snap(z(start_measured, day), {pool: (first, z(start_reset, day))}), **fields)
    f = mfinish(ident, finish_at, day=day,
                quota_finish=snap(z(finish_measured, day), {pool: (last, z(finish_reset, day))}))
    return [s, f]


class DashboardMetricsLedgerTest(unittest.TestCase):
    """P1 of docs/specs/dashboard-metrics.md: effort, quota snapshots, display names and the two readers."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.home = account(self, Path(self.dir.name).resolve() / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.path = self.root / "ledger.jsonl"
        self.root.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                    "FNL_WORKTREE_CLEAN": "manual"}
        spec = importlib.util.spec_from_file_location("metrics_ledger", LEDGER)
        self.ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ledger)
        spec = importlib.util.spec_from_file_location("quota_probe", LEDGER.parent / "quota_probe.py")
        self.qp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.qp)
        modules = mock.patch.dict(sys.modules, {"quota_probe": self.qp})
        modules.start()
        self.addCleanup(modules.stop)
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def run_ledger(self, *args, check=True):
        result = subprocess.run([sys.executable, "-I", str(LEDGER), *args], capture_output=True, text=True,
                                env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def write(self, records, extra_lines=()):
        lines = [json.dumps(r) for r in records] + list(extra_lines)
        self.path.write_text("".join(line + "\n" for line in lines))
        self.path.chmod(0o600)

    def records(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def live(self, data):
        """The recorded installs and what each answers in this process."""
        answers = {(agent, label): self.qp.Reply("read", "", entry["measured"], entry["groups"])
                   for agent, entries in data.items() for label, entry in entries.items()}
        for name, value in (("canonical_config", {agent: {"configs": dict.fromkeys(entries)} for agent, entries in data.items()}),
                            ("read_installs", None)):
            patch = mock.patch.object(self.qp, name, **({"return_value": value} if value is not None else {
                "side_effect": lambda wanted: {pair: answers[pair] for pair in wanted}}))
            patch.start()
            self.addCleanup(patch.stop)

    def machine(self, answers, text=""):
        """The recorded installs and what each answers in a child process."""
        (self.root / "host.md").write_text(text + "\n## Quota probe\n- Quota probe: on\n- Date: 2026-12-01\n"
                                           "- Agents: codex, claude\n- Claude config: default: /opt/synthetic/claude\n")
        (self.root / "host.md").chmod(0o600)
        quota_fixture.replies(self.home, answers)

    @staticmethod
    def entry(source, groups, measured="2026-11-10T00:59:00Z"):
        return {"measured": measured, "source": source,
                "groups": [{"name": n, "window": w, "remaining_fraction": r, "reset_time": t} for n, w, r, t in groups]}

    def claude_entry(self, fraction=0.62, measured="2026-11-10T00:59:00Z"):
        return self.entry("claude-usage", [("session", "5h", fraction, "2026-11-10T05:00:00Z"),
                                           ("week-all", "weekly", 0.8, "2026-11-14T00:00:00Z")], measured)

    # Effort flag.
    def test_effort_is_stored_for_every_value_refused_outside_and_absent_without_flag(self):
        # The spec's eight values, written out so a word dropped from the parser's enum fails here.
        fixed = ("low", "medium", "high", "xhigh", "max", "planner", "app", "none")
        for value in fixed:
            self.run_ledger(*START, "--effort", value)
            self.assertEqual(self.records()[-1]["effort"], value)
        refused = self.run_ledger(*START, "--effort", "turbo", check=False)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("invalid choice", refused.stderr)
        self.run_ledger(*START)
        self.assertNotIn("effort", self.records()[-1])
        self.assertEqual(len(self.records()), len(fixed) + 1)

    # Quota snapshots.
    def test_start_warns_at_coordinators_lowest_live_pool_only(self):
        warning = "Save the handover now:"
        self.assertNotIn(warning, self.run_ledger(*START, "--coordinator", "codex").stderr)
        for fraction in (0.07, 0.05, 0.04):
            self.machine({"codex/default": quota_fixture.groups("codex", 0.8, fraction)})
            result = self.run_ledger(*START, "--agent", "zcode", "--coordinator", "codex")
            self.assertEqual(result.stderr.count(warning), int(fraction < 0.05))
        self.assertIn("handover_state.py write --repo . --session", result.stderr)
        self.assertIn("--host codex", result.stderr)
        self.assertNotIn(warning, self.run_ledger(*START, "--coordinator", "claude").stderr)

    def test_quota_snapshot_per_family_and_none_where_no_single_reading(self):
        agy = self.entry("agy-usage", [("gemini", "5h", 0.5, "2026-11-10T05:00:00Z"),
                                       ("claude-gpt", "weekly", 0.9, "2026-11-14T00:00:00Z")])
        codex = self.entry("codex-rate-limits", [("codex", "5h", 0.3, "2026-11-10T04:00:00Z")])
        self.live({"claude": {"default": self.claude_entry(), "alt": self.claude_entry(0.1)},
                    "codex": {"default": codex}, "agy": {"default": agy}})
        snapshot = self.ledger.quota_snapshot
        self.assertEqual(snapshot("claude", None, "m"), {
            "measured": "2026-11-10T00:59:00Z",
            "pools": {"session/5h": {"remaining": 0.62, "reset": "2026-11-10T05:00:00Z"},
                      "week-all/weekly": {"remaining": 0.8, "reset": "2026-11-14T00:00:00Z"}}})
        self.assertEqual(snapshot("subagent", "claudealt", "m")["pools"]["session/5h"]["remaining"], 0.1)
        self.assertEqual(snapshot("codex", None, "m")["pools"], {"codex/5h": {"remaining": 0.3,
                                                                              "reset": "2026-11-10T04:00:00Z"}})
        self.assertEqual(set(snapshot("antigravity", None, "gemini-4-hydrogen")["pools"]),
                         {"gemini/5h", "claude-gpt/weekly"})
        self.assertIsNone(snapshot("zcode", None, "m"))
        self.assertIsNone(snapshot("claude", "claudeother", "m"))  # no label for that account
        self.assertIsNone(snapshot("nobody", None, "m"))

    def test_codex_named_install_reads_only_its_own_label(self):
        snapshot = self.ledger.quota_snapshot
        default = self.entry("codex-rate-limits", [("codex", "5h", 0.3, "2026-11-10T04:00:00Z")])
        spare = self.entry("codex-rate-limits", [("codex", "5h", 0.7, "2026-11-10T04:30:00Z")])
        self.live({"codex": {"default": default, "spare": spare}})
        self.assertEqual(snapshot("codex", None, "m")["pools"]["codex/5h"]["remaining"], 0.3)
        self.assertEqual(snapshot("codex", "codex", "m")["pools"]["codex/5h"]["remaining"], 0.3)
        self.assertEqual(snapshot("codex", "codexspare", "m")["pools"]["codex/5h"],
                         {"remaining": 0.7, "reset": "2026-11-10T04:30:00Z"})
        self.live({"codex": {"default": default}})
        self.assertIsNone(snapshot("codex", "codexspare", "m"))  # never the default login's reading
        self.assertEqual(self.ledger.quota_labels("codex", "codexdefault"), ())
        self.assertNotEqual(self.ledger.quota_account("codex", "codexspare"), self.ledger.quota_account("codex", None))

    def test_claude_label_aliases_are_each_read_alone_and_both_present_is_none(self):
        snapshot = self.ledger.quota_snapshot
        for label in ("default", "claude"):
            self.live({"claude": {label: self.claude_entry(0.4)}})
            self.assertEqual(snapshot("claude", None, "m")["pools"]["session/5h"]["remaining"], 0.4, label)
            self.assertEqual(snapshot("claude", "claude", "m")["pools"]["session/5h"]["remaining"], 0.4, label)
        for label in ("alt", "claudealt"):
            self.live({"claude": {label: self.claude_entry(0.3)}})
            self.assertEqual(snapshot("claude-session", "claudealt", "m")["pools"]["session/5h"]["remaining"], 0.3)
        self.live({"claude": {"default": self.claude_entry(), "claude": self.claude_entry()}})
        self.assertIsNone(snapshot("claude", None, "m"))
        self.live({"claude": {"alt": self.claude_entry(), "claudealt": self.claude_entry()}})
        self.assertIsNone(snapshot("claude", "claudealt", "m"))

    def test_a_label_two_installs_can_own_gives_neither_a_snapshot(self):
        # `claudealt` is install claudealt's full name and install claudeclaudealt's short alias.
        snapshot = self.ledger.quota_snapshot
        self.live({"claude": {"claudealt": self.claude_entry(0.3), "claudeclaudealt": self.claude_entry(0.5)}})
        self.assertIsNone(snapshot("claude", "claudeclaudealt", "m"))
        self.assertIsNone(snapshot("claude", "claudealt", "m"))
        self.live({"claude": {"claudealt": self.claude_entry(0.3)}})
        self.assertEqual(snapshot("claude", "claudealt", "m")["pools"]["session/5h"]["remaining"], 0.3)
        with mock.patch.object(self.qp, "canonical_config", side_effect=ValueError):
            self.assertIsNone(snapshot("claude", "claudealt", "m"))  # an unreadable config never binds a label

    def test_the_default_accounts_labels_never_bind_another_install(self):
        # PR 424 round 3: with only the default login recorded, `claudedefault` and `claudeclaude` (whose
        # short labels are the default account's own) get no snapshot; the default account keeps its own.
        snapshot = self.ledger.quota_snapshot
        for label in ("default", "claude"):
            self.live({"claude": {label: self.claude_entry(0.4)}})
            self.assertEqual(snapshot("claude", None, "m")["pools"]["session/5h"]["remaining"], 0.4, label)
            self.assertIsNone(snapshot("claude", "claude" + label, "m"), label)

    def test_a_legacy_ledger_others_can_read_gets_no_quota_snapshot(self):
        self.live({"claude": {"default": self.claude_entry()}})
        self.write([])
        self.path.chmod(0o644)
        from tests.test_route_pick import MACHINE
        (self.root / "host.md").write_text(MACHINE)
        start = ["start", "--project", "demo", "--task", "t", "--kind", "review", "--review-kind", "code",
                 "--author", "codex", "--grade", "easy", "--agent", "claude", "--budget", "10", "--level", "1"]
        first = self.run_ledger(*start).stdout.strip()
        self.assertEqual(self.records()[-1]["id"], first)
        self.assertNotIn("quota_start", self.records()[-1])
        self.run_ledger("finish", first, "--outcome", "rejected", "--cause", "other")
        self.assertEqual(self.records()[-1]["event"], "finish")
        self.assertNotIn("quota_finish", self.records()[-1])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)  # an existing layout is left as it is

    def test_repeated_pool_keys_unknown_windows_and_the_eight_pool_bound(self):
        groups = [("other", "weekly", 0.5, "2026-11-14T00:00:00Z"), ("other", "weekly", 0.2, "2026-11-15T00:00:00Z"),
                  ("gemini", "weekly", 0.4, "2026-11-15T00:00:00Z"), ("gemini", "weekly", 0.4, "2026-11-14T00:00:00Z"),
                  ("argon", "unknown", 0.1, "2026-11-14T00:00:00Z")]
        self.live({"agy": {"default": self.entry("agy-usage", groups)}})
        pools = self.ledger.quota_snapshot("antigravity", None, "gemini-4-hydrogen")["pools"]
        self.assertEqual(pools, {"other/weekly": {"remaining": 0.2, "reset": "2026-11-15T00:00:00Z"},
                                 "gemini/weekly": {"remaining": 0.4, "reset": "2026-11-14T00:00:00Z"}})
        many = [(name, window, 0.5, "2026-11-10T05:00:00Z") for name in ("gemini", "argon", "claude-gpt", "other")
                for window in ("5h", "weekly", "unknown")] * 6
        self.live({"agy": {"default": self.entry("agy-usage", many[:64])}})
        pools = self.ledger.quota_snapshot("antigravity", None, "gemini-4-hydrogen")["pools"]
        self.assertEqual(len(pools), 8)
        self.assertTrue(self.ledger.valid_snapshot({"measured": "2026-11-10T00:59:00Z", "pools": pools}, "agy"))

    def test_stored_times_are_reserialized_not_copied(self):
        entry = self.entry("claude-usage", [("session", "5h", 0.5, "2026-11-10T05:00:00.000+00:00")],
                           measured="2026-11-10T00:59:00+00:00")
        self.live({"claude": {"default": entry}})
        result = self.ledger.quota_snapshot("claude", None, "m")
        self.assertEqual(result["measured"], "2026-11-10T00:59:00Z")
        self.assertEqual(result["pools"]["session/5h"]["reset"], "2026-11-10T05:00:00Z")

    def test_valid_snapshot_refuses_every_shape_it_does_not_write(self):
        good = snap("2026-11-10T00:59:00Z", {"session/5h": (0.5, "2026-11-10T05:00:00Z")})
        valid = self.ledger.valid_snapshot
        self.assertTrue(valid(good, "claude"))
        pool = good["pools"]["session/5h"]
        bad = [
            {**good, "extra": 1}, {"measured": good["measured"]}, {"pools": good["pools"]},
            {**good, "pools": {"session/5h": {**pool, "extra": 1}}},
            {**good, "pools": {"session/5h": {"remaining": 0.5}}},
            {**good, "pools": {"gemini/5h": pool}}, {**good, "pools": {"session/daily": pool}},
            {**good, "pools": {"session": pool}}, {**good, "pools": {}},
            {**good, "pools": {"session/5h": {**pool, "remaining": True}}},
            {**good, "pools": {"session/5h": {**pool, "remaining": float("nan")}}},
            {**good, "pools": {"session/5h": {**pool, "remaining": 1.5}}},
            {**good, "pools": {"session/5h": {**pool, "remaining": -0.1}}},
            {**good, "pools": {"session/5h": {**pool, "reset": "2026-11-10T05:00:00+01:00"}}},
            {**good, "pools": {"session/5h": {**pool, "reset": "2026-11-10T05:00:00+00:00"}}},
            {**good, "measured": "yesterday"}, {**good, "measured": 5}, "text", None,
            {**good, "pools": {f"{n}/{w}": pool for n in ("gemini", "argon", "claude-gpt", "other")
                               for w in ("5h", "weekly")} | {"x/5h": pool}},
        ]
        for value in bad:
            self.assertFalse(valid(value, "claude"), value)
        nine = {"measured": good["measured"], "pools": {f"other/{w}{i}": pool for i in range(9) for w in ("5h",)}}
        self.assertFalse(valid(nine, "agy"))

    def test_quota_finish_is_written_at_finish_and_never_for_retro(self):
        from tests.test_route_pick import MACHINE
        self.machine({"claude/default": quota_fixture.groups("claude", 0.62, 0.8)}, MACHINE)
        start = ["start", "--project", "demo", "--task", "t", "--kind", "review", "--review-kind", "code",
                 "--author", "codex", "--grade", "easy", "--agent", "claude", "--budget", "10", "--level", "1"]
        first = self.run_ledger(*start).stdout.strip()
        self.assertEqual(self.records()[-1]["quota_start"]["pools"]["session/5h"]["remaining"], 0.62)
        self.run_ledger("finish", first, "--outcome", "rejected", "--cause", "other")
        self.assertIn("quota_finish", self.records()[-1])
        second = self.run_ledger(*start).stdout.strip()
        self.run_ledger("finish", second, "--outcome", "rejected", "--cause", "other", "--retro")
        self.assertNotIn("quota_finish", self.records()[-1])

    def test_old_lines_load_and_summary_rows_is_unchanged_by_the_new_keys(self):
        new = measured_pair("d1", effort="medium") + measured_pair("d2", day=11)
        old = [{k: v for k, v in r.items() if k not in ("effort", "quota_start", "quota_finish")} for r in new]
        self.write(old)
        before = (self.ledger.load(), self.ledger.summary_rows())
        self.write(new)
        starts, finishes = self.ledger.load()
        self.assertEqual((set(starts), set(finishes)), (set(before[0][0]), set(before[0][1])))
        self.assertEqual(self.ledger.summary_rows(), before[1])

    # Display names.
    def test_display_model_shows_routing_table_ids_only(self):
        show = self.ledger.display_model
        (self.root / "host.md").write_text("## Assignment matrix\n- claude: model acme-roadmap\n")
        import route_pick
        import review_config
        with mock.patch.object(route_pick, "host_text") as host, mock.patch.object(review_config, "host_text") as cfg:
            for model, shown in (("claude-sonnet-5-5", "claude-sonnet-5-5"),
                                 ("gemini-4-hydrogen-medium", "gemini-4-hydrogen"),
                                 ("gpt-6.2-sol-high", "gpt-6.2-sol"),
                                 ("gemini-pro-orchestrator-neon", "gemini-pro-orchestrator-neon"),
                                 ("gemini-pro-orchestrator", "gemini-pro-orchestrator"),
                                 ("app", "app"), ("default", "default"), ("acme-roadmap", "other"),
                                 ("customer-x-q4", "other"), ("anything goes", "other"), ("a" * 65, "other"),
                                 ("<b>claude</b>", "other"), ("/tmp/claude-opus-5-5", "other"), (5, "other"),
                                 (None, "other"), ("claude-sonnet-5-5\n", "other")):
                self.assertEqual(show(model), shown, model)
        host.assert_not_called()
        cfg.assert_not_called()
        # The catalog's model list, through the resolver (decision-matrix.md part G2); without it, `other`.
        self.assertEqual(show("claude-fable-5-2"), "claude-fable-5-2")
        with mock.patch.dict(sys.modules, {"decision_matrix": None}):
            self.assertEqual(show("claude-sonnet-5-5"), "other")

    def test_display_runner_is_the_agent_word_never_the_install(self):
        runner = self.ledger.display_runner
        self.assertEqual(runner({"agent": "claude", "install": "claudeacmeproject"}), "claude")
        self.assertEqual(runner({"agent": "zcode", "install": "zcodeclient"}), "zcode")
        self.assertEqual(runner({"agent": "codex"}), "codex")

    # Reader boundary and reader input.
    def test_zcode_does_not_overlap_another_familys_quota(self):
        self.write(measured_pair("claude") + [mstart("zcode", "01:10", agent="zcode")])
        self.assertEqual(self.ledger.quota_rows()["measured"], 1)

    def test_invalid_records_are_left_out_and_invalid_starts_still_overlap(self):
        bad_starts = [mstart("b1", install="/tmp/acme"), mstart("b2", agent="acme"), mstart("b3", kind="deploy"),
                      mstart("b4", ts=5), mstart("b5", ts="nope"), mstart("b6", ts="2026-11-10T01:00:00+01:00"),
                      mstart("b7", model=5)]
        bad_finishes = [("f1", {"ts": "nope"}), ("f2", {"ts": at("00:10", 2)}), ("f3", {"outcome": "won"}),
                        ("f4", {"rework_rounds": "2"}), ("f5", {"rework_rounds": 1.5}), ("f6", {"rework_rounds": True}),
                        ("f7", {"rework_rounds": -1}), ("f8", {"rework_rounds": 1000})]
        records = []
        for i, s in enumerate(bad_starts):
            s["ts"] = s["ts"] if s["ts"] != at("01:00") else at("01:00", 20 + i)
            records += [s, mfinish(s["id"], day=20 + i)]
        for i, (ident, fields) in enumerate(bad_finishes):
            records += [mstart(ident, day=1 + i), mfinish(ident, day=1 + i, **fields)]
        self.write(records + measured_pair("ok", day=15))
        cards = self.ledger.scorecard_rows()
        self.assertEqual(sum(r["runs"] for r in cards), 1)
        quota = self.ledger.quota_rows()
        self.assertEqual(quota["measured"] + sum(quota["unmeasured"].values()), 1)
        self.assertEqual(quota["unmeasured"]["overlap"], 1)  # b4 and b5 have no time: they overlap every dispatch
        for neighbour in (mstart("n", "01:10", day=15, agent="acme"), mstart("n", "01:10", day=15, install="/x"),
                          mstart("n", day=15, ts="nope")):
            self.write(measured_pair("ok", day=15) + [neighbour])
            self.assertEqual(self.ledger.quota_rows()["unmeasured"]["overlap"], 1, neighbour)
        self.write(measured_pair("ok", day=15) + [mstart("n", "01:10", day=15, kind="deploy")])
        self.assertEqual(self.ledger.quota_rows()["unmeasured"]["overlap"], 1)
        self.write(measured_pair("ok", day=15))
        self.assertEqual(self.ledger.quota_rows()["measured"], 1)

    def test_unreadable_lines_never_raise_and_block_every_measurement(self):
        lines = []
        for ident in ([1], {"a": 1}, 7, None):
            lines += [json.dumps(mstart("x", day=20) | {"id": ident}), json.dumps(mfinish("x", day=20) | {"id": ident})]
        for event in (["start"], {"e": 1}, 3, None):
            lines.append(json.dumps(mstart("y", day=21) | {"event": event}))
        lines.append(json.dumps({k: v for k, v in mstart("y", day=21).items() if k != "event"}))
        lines += [json.dumps([mstart("z", day=22)]), "{not json"]
        harmless = [json.dumps({"event": "ended", "id": "e", "ts": at("01:00"), "exit": 0}),
                    json.dumps({"event": "question_denied", "ts": at("01:00"), "lease_start": 1}),
                    json.dumps({"event": "bind", "ts": at("01:00"), "head": "a" * 40, "agent": "codex"})]
        with mock.patch.object(self.ledger, "load", side_effect=AssertionError("load")) as load:
            self.write(measured_pair("ok"), harmless)
            self.assertEqual(self.ledger.quota_rows()["unreadable"], 0)
            self.assertEqual(self.ledger.quota_rows()["measured"], 1)
            self.write(measured_pair("ok"), lines + harmless)
            quota = self.ledger.quota_rows()
            self.assertEqual(quota["unreadable"], len(lines))
            self.assertEqual((quota["measured"], quota["unmeasured"]["overlap"]), (0, 1))
            self.assertEqual(sum(r["runs"] for r in self.ledger.scorecard_rows()), 1)
            for line in lines:
                self.write(measured_pair("ok"), [line])
                quota = self.ledger.quota_rows()
                self.assertEqual((quota["unreadable"], quota["unmeasured"]["overlap"]), (1, 1), line)
                self.assertEqual(sum(r["runs"] for r in self.ledger.scorecard_rows()), 1, line)
        load.assert_not_called()

    # Scorecard.
    def test_scorecard_groups_levels_efforts_and_small(self):
        records = []
        for i in range(5):
            records += [mstart(f"a{i}", day=1 + i, effort="medium", level=2, task="same"),
                        mfinish(f"a{i}", day=1 + i, rework_rounds=i % 2)]
        records += [mstart("g", grade="hard"), mfinish("g"),
                    mstart("u", day=11), mfinish("u", day=11),
                    mstart("p", day=12, effort="app"), mfinish("p", day=12),
                    mstart("n", day=13, effort="none"), mfinish("n", day=13),
                    mstart("w", day=14, effort="warp"), mfinish("w", day=14, outcome="rejected"),
                    mstart("late", day=15), mfinish("late", day=15, outcome="cancelled", note="closed late by ledger stale"),
                    mstart("def", day=16), mfinish("def", day=16, outcome="deferred"),
                    mstart("open", day=17)]
        self.write(records)
        rows = self.ledger.scorecard_rows()
        top = rows[0]
        self.assertEqual({k: top[k] for k in ("kind", "level", "runner", "model", "effort", "runs", "small")},
                         {"kind": "implement", "level": 2, "runner": "claude", "model": "claude-sonnet-5-5",
                          "effort": "medium", "runs": 5, "small": False})
        self.assertEqual((top["first_pass"], top["rework"]), (0.6, 0.4))
        by_effort = {(r["level"], r["effort"]): r["runs"] for r in rows}
        # `g` falls back to its grade (hard, level 3); `u` has no effort and `w` one outside the enum: both `unset`.
        self.assertEqual(by_effort, {(2, "medium"): 5, (3, "unset"): 1, (2, "unset"): 2, (2, "app"): 1,
                                     (2, "none"): 1})
        self.assertTrue(all(r["small"] for r in rows[1:]))

    def test_escalation_by_effort_and_model_within_seven_days_and_one_task(self):
        records = [mstart("d1", effort="low", task="x"), mfinish("d1"),
                   mstart("e1", day=11, effort="high", task="x"),  # more effort, unfinished: counts
                   mstart("d2", day=1, effort="high", task="y"), mfinish("d2", day=1),
                   mstart("e2", day=2, effort="high", task="y", model="claude-opus-5-5"),  # another model
                   mstart("d3", day=1, effort="low", task="z"), mfinish("d3", day=1),
                   mstart("e3", day=9, effort="max", task="z"),  # 8 days later
                   mstart("d4", day=20, effort="low", task="v"), mfinish("d4", day=20),
                   mstart("e4", day=21, effort="max", task="other"),  # another task
                   mstart("d5", day=22, effort="low", task="w"), mfinish("d5", day=22),
                   mstart("e5", day=23, effort="low", task="w")]  # same effort and model
        self.write(records)
        rows = self.ledger.scorecard_rows()
        self.assertEqual(sum(r["escalations"] for r in rows), 2)
        low = next(r for r in rows if r["effort"] == "low")
        self.assertEqual((low["runs"], low["escalations"]), (4, 1))

    def test_escalation_near_the_datetime_limit_does_not_overflow(self):
        # PR 424 review: `begun + 7 days` overflowed for a start within seven days of datetime.max.
        late = lambda ident, day: {**mstart(ident, effort="low", task="late"), "ts": f"9999-12-{day}T00:00:00+00:00"}
        self.write([late("d1", 28), {**mfinish("d1"), "ts": "9999-12-28T01:00:00+00:00"},
                    {**late("e1", 30), "effort": "high"}])
        rows = self.ledger.scorecard_rows()
        self.assertEqual([(r["runs"], r["escalations"]) for r in rows], [(1, 1)])

    def test_model_and_runner_keys_merge_rows(self):
        self.write([mstart("a", model="claude-opus-5-5-high", install="claudeacme"), mfinish("a"),
                    mstart("b", day=11, model="claude-opus-5-5"), mfinish("b", day=11)])
        self.assertEqual(len(self.ledger.scorecard_rows()), 2)
        rows = self.ledger.scorecard_rows(model_key=self.ledger.display_model, runner_key=self.ledger.display_runner)
        self.assertEqual([(r["runner"], r["model"], r["runs"]) for r in rows], [("claude", "claude-opus-5-5", 2)])

    # Quota rows.
    def reasons(self, records):
        self.write(records)
        result = self.ledger.quota_rows()
        return result["measured"], {k: v for k, v in result["unmeasured"].items() if v}

    def test_each_unmeasured_reason_and_a_measured_pair(self):
        self.assertEqual(self.reasons(measured_pair("m")), (1, {}))
        self.assertEqual(self.reasons([mstart("x"), mfinish("x")]), (0, {"no_snapshot": 1}))
        self.assertEqual(self.reasons(measured_pair("x", agent="zcode")), (0, {"no_snapshot": 1}))
        self.assertEqual(self.reasons(measured_pair("x", finish_measured="00:59")), (0, {"no_later_reading": 1}))
        self.assertEqual(self.reasons(measured_pair("x", finish_measured="01:40")), (0, {"no_later_reading": 1}))
        self.assertEqual(self.reasons(measured_pair("x", start_measured="00:20")), (0, {"stale": 1}))
        self.assertEqual(self.reasons(measured_pair("x", start_measured="01:05")), (0, {"stale": 1}))
        self.assertEqual(self.reasons(measured_pair("x", finish_reset="05:03")), (0, {"window_reset": 1}))
        self.assertEqual(self.reasons(measured_pair("x", finish_reset="05:02")), (1, {}))
        self.assertEqual(self.reasons(measured_pair("x") + [mstart("o", "01:10")]), (0, {"overlap": 1}))

    def test_expired_readings_are_stale(self):
        late = measured_pair("x", finish_measured="05:10", finish_at="05:20")
        self.assertEqual(self.reasons(late), (0, {"stale": 1}))
        self.assertEqual(self.reasons(measured_pair("x", start_reset="06:30", finish_reset="06:30")), (0, {"stale": 1}))

    def test_antigravity_pool_by_model_and_no_weekly_for_five_hours(self):
        agy = dict(agent="antigravity", model="gemini-4-hydrogen-medium")
        self.assertEqual(self.reasons(measured_pair("x", pool="gemini/5h", **agy)), (1, {}))
        pair = measured_pair("x", pool="gemini/5h", **agy)
        pair[1]["quota_finish"] = snap(z("01:20"), {"gemini/weekly": (0.5, "2026-11-14T00:00:00Z")})
        self.assertEqual(self.reasons(pair), (0, {"no_snapshot": 1}))
        self.write(measured_pair("x", pool="gemini/5h", **agy))
        self.assertEqual(self.ledger.quota_rows()["rows"][0]["pool"], "gemini/5h")

    def test_overlap_by_account_and_with_finished_neighbours(self):
        mine = measured_pair("m", install="claudealt")
        self.assertEqual(self.reasons(mine + [mstart("o", "01:10", install="claudealt")]), (0, {"overlap": 1}))
        self.assertEqual(self.reasons(mine + [mstart("o", "01:10")]), (1, {}))
        self.assertEqual(self.reasons(mine + [mstart("o", "01:10", agent="codex")]), (1, {}))
        base = measured_pair("m")
        # A finished neighbour is a dispatch too; with no readings of its own it counts as `no_snapshot`.
        self.assertEqual(self.reasons(base + [mstart("o", "00:30"), mfinish("o", "01:10")]),
                         (0, {"no_snapshot": 1, "overlap": 1}))
        self.assertEqual(self.reasons(base + [mstart("o", "00:10"), mfinish("o", "00:50")]), (1, {"no_snapshot": 1}))
        self.assertEqual(self.reasons(base + [mstart("o", "01:25"), mfinish("o", "01:28")]), (1, {"no_snapshot": 1}))

    def test_claude_aliases_overlap_by_account_not_label(self):
        # Two claudealt starts whose readings came from the `alt` and the `claudealt` label are one account.
        self.live({"claude": {"alt": self.claude_entry()}})
        first = self.ledger.quota_snapshot("claude", "claudealt", "m")
        self.live({"claude": {"claudealt": self.claude_entry(0.5, "2026-11-10T01:20:00Z")}})
        last = self.ledger.quota_snapshot("claude", "claudealt", "m")
        pair = [mstart("m", install="claudealt", quota_start=first), mfinish("m", quota_finish=last)]
        self.assertEqual(self.reasons(pair), (1, {}))
        self.assertEqual(self.reasons(pair + [mstart("o", "01:10", install="claudealt")]), (0, {"overlap": 1}))
        self.assertEqual(self.reasons(pair + [mstart("o", "01:10", install="claude")]), (1, {}))

    def test_drops_negative_kept_and_even_median(self):
        records = []
        for day, (first, last) in enumerate(((0.62, 0.58), (0.5, 0.48), (0.4, 0.45), (0.9, 0.8)), 1):
            records += measured_pair(f"d{day}", day=day, first=first, last=last, effort="medium")
        self.write(records)
        result = self.ledger.quota_rows()
        row = result["rows"][0]
        # Drops 4.0, 2.0, -5.0, 10.0: the median of an even count is the mean of the middle two.
        self.assertEqual((row["pairs"], row["median_pp"], row["small"], row["effort"]), (4, 3.0, True, "medium"))
        self.write(measured_pair("neg", first=0.4, last=0.45))
        self.assertEqual(self.ledger.quota_rows()["rows"][0]["median_pp"], -5.0)

    def test_summary_scorecard_and_quota_json_shapes(self):
        self.write(measured_pair("m", effort="medium"))
        cards = json.loads(self.run_ledger("summary", "--scorecard", "--json").stdout)
        self.assertEqual(list(cards[0]), ["kind", "level", "runner", "model", "effort", "runs", "first_pass", "rework",
                                          "escalations", "small", "row", "family"])
        quota = json.loads(self.run_ledger("summary", "--quota", "--json").stdout)
        self.assertEqual(set(quota), {"rows", "measured", "unmeasured", "unreadable"})
        self.assertEqual(list(quota["rows"][0]), ["family", "pool", "model", "effort", "pairs", "median_pp", "small"])
        self.assertEqual(set(quota["unmeasured"]),
                         {"no_snapshot", "no_later_reading", "stale", "window_reset", "overlap"})
        self.assertIn("measured 1 of 1 finished runs", self.run_ledger("summary", "--quota").stdout)
        self.assertIn("implement", self.run_ledger("summary", "--scorecard").stdout)
        self.assertEqual(self.run_ledger("summary", "--scorecard", "--quota", check=False).returncode, 2)


if __name__ == "__main__":
    unittest.main()
