"""Auto gate state safety, with a synthetic account home only."""

import hashlib
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts/auto_gate.py"


def make_repository(repo, branch="main"):
    (repo / ".git").mkdir(parents=True)
    (repo / ".git/HEAD").write_text("ref: refs/heads/%s\n" % branch)


def make_worktree(repo, path, head):
    """A linked worktree as git lays it out: <common>/worktrees/<name> with `commondir` and `HEAD`."""
    admin = repo / ".git/worktrees" / path.name
    admin.mkdir(parents=True)
    (admin / "commondir").write_text("../..\n")
    (admin / "HEAD").write_text(head)
    path.mkdir()
    (path / ".git").write_text("gitdir: %s\n" % admin)
    return admin


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class AutoGateStateTest(unittest.TestCase):
    def test_helper_is_shipped(self):
        self.assertTrue(HELPER.is_file(), "shared auto gate helper is not implemented")

    def setUp(self):
        spec = importlib.util.spec_from_file_location("gate_test", HELPER)
        self.gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.gate)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "repo"
        make_repository(self.repo)
        self.key = self.gate.bucket(self.repo)
        patch = mock.patch.object(self.gate.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home)))
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = self.home / ".finolabs/vibecode/state/auto-gate"
        self.path = self.folder / (self.key + ".json")

    def read(self):
        with self.gate.state_folder() as folder:
            return self.gate.read_state(folder, self.key)

    def test_repository_key_realpath_walk_and_no_git(self):
        nested = self.repo / "nested"
        nested.mkdir()
        link = self.home / "linked"
        link.symlink_to(nested, target_is_directory=True)
        common = hashlib.sha256(os.fsencode(self.repo / ".git")).hexdigest()[:12]
        self.assertEqual(self.gate.repository_key(link), common)
        self.assertEqual(self.gate.bucket(link), common + "-" + digest("refs/heads/main"))
        self.assertIsNone(self.gate.repository_key(self.home))
        make_repository(nested)
        self.assertNotEqual(self.gate.bucket(nested), self.key)

    def test_bucket_is_common_folder_and_branch(self):
        common = hashlib.sha256(os.fsencode(self.repo / ".git")).hexdigest()[:12]
        same = make_worktree(self.repo, self.home / "same", "ref: refs/heads/main\n")
        make_worktree(self.repo, self.home / "other", "ref: refs/heads/feature/x\n")
        self.assertEqual(self.gate.bucket(self.home / "same"), self.key)
        self.assertEqual(self.gate.bucket(self.home / "other"), common + "-" + digest("refs/heads/feature/x"))
        self.assertEqual(self.gate.bucket(self.repo, "feature/x"), self.gate.bucket(self.home / "other"))
        self.assertEqual(self.gate.bucket(self.home / "same", "feature/x"), self.gate.bucket(self.home / "other"))
        for name in ("", "-x", "a..b", "a b", "x.lock", "a\x01"):
            with self.subTest(name=name):
                self.assertIsNone(self.gate.bucket(self.repo, name))
        (same / "HEAD").write_text("0" * 40 + "\n")
        self.assertIsNone(self.gate.bucket(self.home / "same"))
        self.assertEqual(self.gate.bucket(self.home / "same", "y"), common + "-" + digest("refs/heads/y"))

    def test_hostile_git_files_make_no_decision(self):
        admin = make_worktree(self.repo, self.home / "wt", "ref: refs/heads/main\n")
        wt = self.home / "wt"
        cases = {
            "detached": lambda: (admin / "HEAD").write_text("0" * 40 + "\n"),
            "oversized HEAD": lambda: (admin / "HEAD").write_text("ref: refs/heads/" + "x" * 1100 + "\n"),
            "control HEAD": lambda: (admin / "HEAD").write_text("ref: refs/heads/a\x1bb\n"),
            "missing commondir": lambda: (admin / "commondir").unlink(),
            "commondir elsewhere": lambda: (admin / "commondir").write_text(str(self.home) + "\n"),
            "gitdir elsewhere": lambda: (wt / ".git").write_text("gitdir: %s\n" % (self.repo / ".git")),
            "gitdir control": lambda: (wt / ".git").write_text("gitdir: %s\x07\n" % admin),
            "symlinked HEAD": lambda: ((admin / "HEAD").unlink(), (admin / "HEAD").symlink_to(self.repo / ".git/HEAD")),
            "symlinked .git": lambda: ((wt / ".git").unlink(), (wt / ".git").symlink_to(self.repo / ".git")),
            "group-writable HEAD": lambda: (admin / "HEAD").chmod(0o664),
            "world-writable commondir": lambda: (admin / "commondir").chmod(0o646),
            "group-writable .git file": lambda: (wt / ".git").chmod(0o660),
            "group-writable admin folder": lambda: admin.chmod(0o770),
            "world-writable common folder": lambda: ((self.repo / ".git").chmod(0o757),
                                                     self.addCleanup((self.repo / ".git").chmod, 0o755)),
        }
        for name, spoil in cases.items():
            with self.subTest(case=name):
                spoil()
                self.assertIsNone(self.gate.bucket(wt))
                self.assertIsNone(self.gate.bucket(wt, "x") if name != "detached" else None)
                shutil.rmtree(wt)
                shutil.rmtree(admin)
                (self.repo / ".git").chmod(0o755)
                admin = make_worktree(self.repo, wt, "ref: refs/heads/main\n")
        self.assertEqual(self.gate.bucket(wt), self.key)

    def test_lifetime_retirement_and_cap(self):
        self.folder.mkdir(parents=True, mode=0o700)
        repository = self.key.split("-")[0]
        old = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
        recent = datetime.now(timezone.utc) - timedelta(days=13)
        expired = self.folder / (repository + "-" + "e" * 12 + ".json")
        expired.write_text(json.dumps({"denied": old}))
        legacy = self.folder / (repository + ".json")
        legacy.write_text(json.dumps({"denied": old}))
        other = self.folder / ("f" * 12 + "-" + "e" * 12 + ".json")
        other.write_text(json.dumps({"denied": old}))
        for i in range(self.gate.CAP):
            (self.folder / ("%s-%012x.json" % (repository, i))).write_text(
                json.dumps({"denied": (recent + timedelta(seconds=i)).isoformat()}))
        self.assertEqual(self.gate.claim_denial(self.key), "deny")
        names = {p.name for p in self.folder.iterdir()}
        ours = [n for n in names if n.startswith(repository + "-")]
        self.assertEqual(len(ours), self.gate.CAP)
        self.assertIn(self.key + ".json", names)
        self.assertNotIn(expired.name, names)
        self.assertNotIn("%s-%012x.json" % (repository, 0), names)
        self.assertIn(legacy.name, names)  # the 8-hour format is not read
        self.assertIn(other.name, names)  # another repository's files wait for its own writer
        self.gate.write_decision(self.key, "keep")
        self.assertEqual(len([n for n in os.listdir(self.folder) if n.startswith(repository + "-")]), self.gate.CAP)

    def test_denial_needs_retirement_and_proven_room(self):
        self.folder.mkdir(parents=True, mode=0o700)
        with mock.patch.object(self.gate, "retire", side_effect=OSError("synthetic")):
            self.assertIsNone(self.gate.claim_denial(self.key))
        self.assertFalse(self.path.exists())
        repository = self.key.split("-")[0]
        for i in range(self.gate.CAP):  # unsafe files stay, so no room can be proved
            (self.folder / ("%s-%012x.json" % (repository, i))).write_text("{")
        self.assertIsNone(self.gate.claim_denial(self.key))
        self.assertFalse(self.path.exists())
        self.gate.write_decision(self.key, "keep")  # a decision is still written
        self.assertTrue(self.path.exists())

    def test_new_decision_clears_denials_and_expired_state_denies_again(self):
        self.assertEqual(self.gate.claim_denial(self.key), "deny")
        self.gate.write_decision(self.key, "keep")
        self.assertEqual(self.read().keys(), {"decision", "decided"})
        self.assertEqual(self.read()["decision"], "keep")
        self.assertIsNone(self.gate.claim_denial(self.key))
        self.assertTrue(self.gate.in_lifetime(
            {"denied": (datetime.now(timezone.utc) - timedelta(days=13)).isoformat()}))
        old = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
        self.path.write_text(json.dumps({"decision": "handoff", "decided": old, "denied": old}))
        self.assertEqual(self.gate.claim_denial(self.key), "deny")
        state = self.read()
        self.assertEqual(state["decision"], "handoff")
        self.assertEqual(state["decided"], old)
        self.assertNotEqual(state["denied"], old)
        self.assertEqual(state["denial_count"], 1)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_handoff_expires_independently_of_its_denials(self):
        self.gate.write_decision(self.key, "handoff")
        state = self.read()
        decided = datetime.fromisoformat(state["decided"])
        near_expiry = decided + timedelta(days=13)
        with mock.patch.object(self.gate, "datetime", wraps=datetime) as clock:
            clock.now.return_value = near_expiry
            self.assertIsNone(self.gate.claim_denial(self.key))
            self.assertEqual(self.gate.claim_denial(self.key, host_write=True), "deny-handoff")
            self.assertEqual(self.read(), {**state, "denied": near_expiry.isoformat(), "denial_count": 1})
            clock.now.return_value = decided + timedelta(days=14)
            self.assertEqual(self.gate.claim_denial(self.key), "deny")
            self.assertEqual(self.read(), {**state, "denied": near_expiry.isoformat(), "denial_count": 2})

    def test_decoy_home_and_state_environment_ignored(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.repo), "FNL_STATE_DIR": str(self.repo),
                                          "XDG_STATE_HOME": str(self.repo)}, clear=True):
            self.gate.write_decision(self.key, "handoff")
        self.assertTrue(self.path.is_file())
        self.assertFalse((self.repo / ".finolabs").exists())

    def test_writer_retries_lock_contention_only(self):
        with mock.patch.object(self.gate.time, "sleep") as sleep, mock.patch.object(
                self.gate.fcntl, "flock", side_effect=[BlockingIOError(), BlockingIOError(), None]) as lock:
            self.gate.write_decision(self.key, "keep")
        self.assertEqual(lock.call_count, 3)
        self.assertEqual(sleep.call_args_list, [mock.call(0.05), mock.call(0.05)])
        self.assertEqual(self.read()["decision"], "keep")

    def test_writer_lock_retry_is_bounded(self):
        with mock.patch.object(self.gate.time, "sleep") as sleep, mock.patch.object(
                self.gate.fcntl, "flock", side_effect=BlockingIOError()) as lock:
            with self.assertRaises(BlockingIOError):
                self.gate.write_decision(self.key, "keep")
        self.assertEqual(lock.call_count, 3)
        self.assertEqual(sleep.call_args_list, [mock.call(0.05)] * 2)
        self.assertFalse(self.path.exists())

    def test_hook_takes_blocking_lock_and_propagates_failure(self):
        with mock.patch.object(self.gate.fcntl, "flock", side_effect=OSError()) as lock:
            with self.assertRaises(OSError):
                self.gate.claim_denial(self.key)
        lock.assert_called_once_with(mock.ANY, self.gate.fcntl.LOCK_EX)
        self.assertFalse(self.path.exists())

    def test_exclusive_publish_loser_preserves_winner(self):
        with self.gate.state_folder() as folder:
            state = {"denied": datetime.now(timezone.utc).isoformat()}
            self.assertTrue(self.gate.write_state(folder, self.key, state, exclusive=True))
            self.assertFalse(self.gate.write_state(folder, self.key, {"denied": "other"}, exclusive=True))
            self.assertEqual(self.gate.read_state(folder, self.key), state)

    def test_unsafe_or_malformed_files_refused(self):
        with self.gate.state_folder():
            pass
        for data in (b"{", b"{}", b"[]", b"x" * 4097, b'{"decision":"other","decided":"bad"}',
                     b'{"denied":"bad"}', b'{"denied":"2026-01-01T00:00:00"}'):
            with self.subTest(data=data[:40]):
                self.path.write_bytes(data)
                with self.assertRaises((ValueError, TypeError)):
                    self.gate.claim_denial(self.key)
                self.assertEqual(self.path.read_bytes(), data)
        self.path.unlink()
        target = self.home / "target"
        target.write_text("{}")
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            self.gate.claim_denial(self.key)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ValueError):
            self.gate.claim_denial(self.key)

    def test_denial_count_must_be_bounded_integer_with_timestamp(self):
        with self.gate.state_folder():
            pass
        denied = datetime.now(timezone.utc).isoformat()
        for state in [{"denied": denied, "denial_count": value} for value in (-1, 0, 4, True, 1.0, "2", None)] + [
                {"decision": "keep", "decided": denied, "denial_count": 1}]:
            with self.subTest(state=state):
                self.path.write_text(json.dumps(state))
                with self.assertRaises(ValueError):
                    self.read()
                self.assertEqual(json.loads(self.path.read_text()), state)
        for count in (1, 2, 3):
            state = {"denied": denied, "denial_count": count}
            self.path.write_text(json.dumps(state))
            self.assertEqual(self.read(), state)

    def test_symlinked_folder_refused(self):
        self.folder.parent.mkdir(parents=True)
        self.folder.symlink_to(self.repo, target_is_directory=True)
        with self.assertRaises(OSError):
            self.gate.claim_denial(self.key)
        self.assertFalse((self.repo / (self.key + ".json")).exists())
