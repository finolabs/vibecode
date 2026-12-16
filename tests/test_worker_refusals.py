"""Coordinator-only scripts refuse in worker mode at their command-line entry (docs/specs/worker-mode.md B1)."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import post_review  # noqa: E402
import run_env  # noqa: E402

DISPATCH = "d20990101-000000-abcd"
MESSAGE = "coordinator-only; report to the coordinator"
DELEGATE = ROOT / "skills/delegate/scripts"
GATE = ROOT / "skills/review-gate/scripts"
# Each refusing entry with an argv that reaches its check; the copies elsewhere are byte-identical (CI copy groups).
REFUSED = {
    "ledger start": (DELEGATE / "ledger.py", ["start", "--project", "p", "--task", "t", "--kind", "implement",
                                              "--grade", "easy", "--agent", "claude", "--budget", "5", "--level", "1"]),
    "ledger finish": (DELEGATE / "ledger.py", ["finish", DISPATCH, "--outcome", "accepted"]),
    "ledger bind-head": (DELEGATE / "ledger.py", ["bind-head", "--agent", "claude"]),
    "delegate_env": (ROOT / "scripts/delegate_env.py", []),
    "route_pick": (DELEGATE / "route_pick.py", []),
    "review_route": (ROOT / "scripts/review_route.py", []),
    "merge_check": (GATE / "merge_check.py", []),
    "auto_merge": (GATE / "auto_merge.py", []),
    "quota_probe read": (ROOT / "scripts/quota_probe.py", ["read", "--family", "claude"]),
    "context_snapshot probe": (ROOT / "scripts/context_snapshot.py", ["probe"]),
    "handover_state write": (ROOT / "scripts/handover_state.py", ["write", "--session", "s"]),
    "handover_state check": (ROOT / "scripts/handover_state.py", ["check", "--session", "s"]),
    "afk": (DELEGATE / "afk.py", []),
    "post_review": (ROOT / "scripts/post_review.py", ["1"]),
}


class WorkerRefusalTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)

    def run_script(self, path, argv, role):
        # A synthetic environment: the two worker-mode names and an empty temporary home, nothing inherited. The
        # account database's home is the same temporary folder, so the data root (and any ledger read) is synthetic.
        env = {"FNL_DISPATCH_ID": DISPATCH, "FNL_RUN_ROLE": role, "HOME": self.home.name}
        launcher = ("import pwd, runpy, sys\n"
                    "home, script = sys.argv[1:3]\n"
                    "real = pwd.getpwuid\n"
                    "pwd.getpwuid = lambda uid: pwd.struct_passwd((*real(uid)[:5], home, real(uid)[6]))\n"
                    "sys.argv = [script, *sys.argv[3:]]\n"
                    "runpy.run_path(script, run_name='__main__')\n")
        return subprocess.run([sys.executable, "-I", "-c", launcher, self.home.name, str(path), *argv], env=env,
                              cwd=self.home.name, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)

    def test_worker_mode_refuses_at_entry(self):
        for name, (path, argv) in REFUSED.items():
            with self.subTest(name):
                done = self.run_script(path, argv, "worker")
                self.assertEqual(done.returncode, run_env.WORKER_REFUSED)
                self.assertEqual(done.stderr.strip(), MESSAGE)
                self.assertEqual(done.stdout, "")

    def test_coordinator_mode_does_not_refuse(self):
        for name, (path, argv) in REFUSED.items():
            with self.subTest(name):
                help_argv = argv[:1] + ["--help"] if argv[:1] and not argv[0].isdigit() else ["--help"]
                done = self.run_script(path, help_argv, "coordinator")
                self.assertNotEqual(done.returncode, run_env.WORKER_REFUSED)
                self.assertNotIn(MESSAGE, done.stderr)

    def test_helper_acts_only_in_worker_mode(self):
        self.assertIsNone(run_env.refuse_in_worker_mode({"FNL_DISPATCH_ID": DISPATCH, "FNL_RUN_ROLE": "coordinator"}))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            run_env.refuse_in_worker_mode({"FNL_DISPATCH_ID": DISPATCH, "FNL_RUN_ROLE": "worker"})
        self.assertEqual(raised.exception.code, run_env.WORKER_REFUSED)
        self.assertEqual(stderr.getvalue().strip(), MESSAGE)


class PostReviewWorkerTests(unittest.TestCase):
    def ledger(self, kind, *extra):
        lines = [{"event": "start", "id": DISPATCH, "kind": kind}, {"event": "start", "id": "d20990101-000000-ffff",
                                                                    "kind": "review"}, *extra]
        return ("\n".join(json.dumps(line) for line in lines) + "\n").encode("utf-8")

    def test_review_dispatch_reads_the_start_kind(self):
        for kind, expected in (("review", True), ("implement", False), ("advise", False)):
            with self.subTest(kind), mock.patch.object(post_review.dr, "read_data", return_value=self.ledger(kind)):
                self.assertEqual(post_review.review_dispatch(DISPATCH), expected)

    def test_review_dispatch_must_be_open_and_unique(self):
        # Review round 1 of pull request 535: a closed or duplicated review start does not post.
        for name, raw in (("closed", self.ledger("review", {"event": "finish", "id": DISPATCH})),
                          ("duplicate", self.ledger("review", {"event": "start", "id": DISPATCH, "kind": "review"})),
                          ("missing", self.ledger("review").replace(DISPATCH.encode(), b"d20990101-000000-eeee"))):
            with self.subTest(name), mock.patch.object(post_review.dr, "read_data", return_value=raw):
                self.assertFalse(post_review.review_dispatch(DISPATCH))
        with mock.patch.object(post_review.dr, "read_data", return_value=b"{not json\n"):
            with self.assertRaises(ValueError):
                post_review.review_dispatch(DISPATCH)  # main() turns any error into the refusal
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, {"FNL_DISPATCH_ID": DISPATCH, "FNL_RUN_ROLE": "worker"}), \
                mock.patch.object(post_review.dr, "read_data", side_effect=OSError("synthetic")), \
                contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            post_review.main([])
        self.assertEqual((raised.exception.code, stderr.getvalue().strip()), (run_env.WORKER_REFUSED, MESSAGE))

    def test_worker_mode_posts_only_for_a_review_dispatch(self):
        worker = {"FNL_DISPATCH_ID": DISPATCH, "FNL_RUN_ROLE": "worker"}
        for kind, code in (("implement", run_env.WORKER_REFUSED), ("review", 2)):
            stderr = io.StringIO()
            with self.subTest(kind), mock.patch.dict(os.environ, worker), \
                    mock.patch.object(post_review.dr, "read_data", return_value=self.ledger(kind)), \
                    contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
                post_review.main([])  # no PR number: past the gate, argparse exits 2
            self.assertEqual(raised.exception.code, code)
            self.assertEqual(MESSAGE in stderr.getvalue(), kind != "review")


if __name__ == "__main__":
    unittest.main()
