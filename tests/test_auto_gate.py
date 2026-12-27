"""Auto gate state safety, with a synthetic account home only."""

# select-tests: reads scripts/*
import ast
import builtins
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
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

    def test_branch_names_follow_git_ref_format(self):
        for name, valid in (("feature/topic", True), ("good./topic", True), ("/topic", False),
                            (".topic", False), ("feature/.topic", False), ("HEAD", False)):
            with self.subTest(name=name):
                result = subprocess.run(["git", "check-ref-format", "--branch", name], cwd=self.repo,
                                        env={"PATH": os.defpath, "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1"},
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
                self.assertEqual(result.returncode == 0, valid)
                self.assertEqual(self.gate.bucket(self.repo, name) is not None, valid)
                (self.repo / ".git/HEAD").write_text(f"ref: refs/heads/{name}\n")
                bucket = self.gate.bucket(self.repo)
                (self.repo / ".git/HEAD").write_text("ref: refs/heads/main\n")
                self.assertEqual(bucket is not None, valid)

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
        self.gate.write_decision(self.key, "handoff")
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

    def test_legacy_count_remains_readable_but_only_decision_opens_starts(self):
        self.gate.write_decision(self.key, "handoff")
        original = self.read()
        decided = datetime.fromisoformat(original["decided"])
        self.path.write_text(json.dumps({**original, "denied": decided.isoformat(), "denial_count": 3}))
        with mock.patch.object(self.gate, "datetime", wraps=datetime) as clock:
            clock.now.return_value = decided + timedelta(days=13)
            self.assertTrue(self.gate.start_allowed(self.key))
            clock.now.return_value = decided + timedelta(days=14)
            self.assertFalse(self.gate.start_allowed(self.key))
        self.gate.write_decision(self.key, "keep")
        self.assertEqual(self.read().keys(), {"decision", "decided"})
        self.assertTrue(self.gate.start_allowed(self.key))
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_role_state_is_private_and_bounded(self):
        with mock.patch.object(self.gate, "RECORD_CAP", 2), self.gate.role_state(create=True) as folder:
            for i in range(3):
                self.gate.save_role(folder, "turn", self.gate.digest(str(i)),
                                    {"minor": [self.gate.digest(str(i)), 1]})
            names = os.listdir(folder)
            self.assertEqual(len(names), 2)
            self.assertEqual(os.fstat(folder).st_mode & 0o777, 0o700)
            for name in names:
                self.assertEqual(os.stat(name, dir_fd=folder).st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                with mock.patch.object(self.gate, "RECORD_LIMIT", 100):
                    self.gate.save_role(folder, "turn", self.gate.digest("big"),
                                        {"made": [self.gate.digest(str(i)) for i in range(10)]})
            self.assertEqual(os.listdir(folder), names)

    def test_run_cap_evicts_expired_records(self):
        day = 24 * 60 * 60 * 1000000
        checkout = self.gate.checkout(self.repo)
        with mock.patch.object(self.gate, "RECORD_CAP", 2), mock.patch.object(self.gate, "clock") as clock:
            clock.return_value = day
            for ident in ("first", "second"):
                self.gate.open_run(ident, checkout.branch(), checkout.identity, True)
            clock.return_value = 2 * day - 1
            with self.assertRaisesRegex(ValueError, "state is full"):
                self.gate.open_run("next", checkout.branch(), checkout.identity, True)
            clock.return_value = 2 * day
            self.gate.open_run("next", checkout.branch(), checkout.identity, True)
            with self.gate.role_state() as folder:
                runs = list(self.gate.run_records(folder))
        self.assertEqual(sorted(run["opened"] for run in runs), [day, 2 * day])

    def test_turn_accepts_a_markdown_count_and_refuses_malformed_counts(self):
        with self.gate.role_state(create=True) as folder:
            key = self.gate.digest("turn")
            for count in (0, 12000, 12001):
                state = {"markdown_chars": count}
                self.gate.save_role(folder, "turn", key, state)
                self.assertEqual(self.gate.read_role(folder, "turn", key), state)
            for count in (-1, True, "12000", 12.5, None, 2**63):
                with self.subTest(count=count), self.assertRaisesRegex(ValueError, "invalid role state"):
                    self.gate.save_role(folder, "turn", key, {"markdown_chars": count})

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
                    self.gate.start_allowed(self.key)
                self.assertEqual(self.path.read_bytes(), data)
        self.path.unlink()
        target = self.home / "target"
        target.write_text("{}")
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            self.gate.start_allowed(self.key)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ValueError):
            self.gate.start_allowed(self.key)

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
            self.gate.start_allowed(self.key)
        self.assertFalse((self.repo / (self.key + ".json")).exists())


SYSTEM_PYTHON = "/usr/bin/python3"


def hook_modules():
    """Every script a host manifest or `launch_hook.sh` runs, with the modules in `scripts/` that they import."""
    scripts = ROOT / "scripts"
    names = {path.stem for path in scripts.glob("*_hook.py")}  # setup installs some of these outside the manifests
    for manifest in ROOT.glob(".*-plugin/hooks.json"):
        names.update(re.findall(r"/scripts/(\w+)\.py", manifest.read_text()))
    pending = sorted(names)
    while pending:
        for node in ast.walk(ast.parse((scripts / (pending.pop() + ".py")).read_text())):
            found = ([alias.name for alias in node.names] if isinstance(node, ast.Import) else
                     [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            new = {name for name in found if (scripts / (name + ".py")).is_file()} - names
            names |= new
            pending += sorted(new)
    return sorted(names)


def evaluated_unions(source):
    """Lines with a `|` between types that Python 3.9 would evaluate: an annotation without the future import, or
    any other expression, such as an alias, that joins a built-in type or None."""
    tree = ast.parse(source)
    lazy = any(isinstance(node, ast.ImportFrom) and node.module == "__future__"
               and any(alias.name == "annotations" for alias in node.names) for node in tree.body)

    def unions(node):
        return [part for part in ast.walk(node) if isinstance(part, ast.BinOp) and isinstance(part.op, ast.BitOr)]

    def typed(node):
        return (isinstance(node, ast.Constant) and node.value is None
                or isinstance(node, ast.Name) and isinstance(getattr(builtins, node.id, None), type)
                or isinstance(node, ast.Subscript) and typed(node.value))

    annotations = [part for node in ast.walk(tree) for part in (getattr(node, "annotation", None), getattr(node, "returns", None))
                   if part is not None]
    inside = {id(part) for annotation in annotations for part in unions(annotation)}
    lines = {part.lineno for part in unions(tree) if id(part) not in inside and (typed(part.left) or typed(part.right))}
    if not lazy:
        lines |= {part.lineno for annotation in annotations for part in unions(annotation)}
    return sorted(lines)


class OldestPythonTest(unittest.TestCase):
    def test_hook_scripts_evaluate_no_type_union(self):
        modules = hook_modules()
        self.assertLessEqual({"auto_gate_hook", "auto_gate", "auto_gate_bash", "shell_writes", "session_start"}, set(modules))
        found = {name: lines for name in modules
                 if (lines := evaluated_unions((ROOT / "scripts" / (name + ".py")).read_text()))}
        self.assertEqual(found, {})

    def test_the_union_check_separates_evaluated_from_lazy(self):
        future = "from __future__ import annotations\n"
        for source, lines in (("x: int | None = None", [1]), ("def f(a: 'int | None', b: str | Path): pass", [1]),
                              ("def f() -> tuple | None: pass", [1]), ("Alias = list[int] | None", [1]),
                              (future + "Alias = Path | None", [2]), (future + "x: int | None = None", []),
                              ("flags = os.O_RDONLY | os.O_NOFOLLOW", []), ("x: 'int | None' = None", [])):
            with self.subTest(source=source):
                self.assertEqual(evaluated_unions(source), lines)

    def test_hook_scripts_import_on_the_system_python(self):
        try:
            version = subprocess.run([SYSTEM_PYTHON, "-I", "-c", "import sys; print(sys.version_info[:2] == (3, 9))"],
                                     capture_output=True, text=True, timeout=30, env={})
        except OSError:
            version = None
        if version is None or version.stdout.strip() != "True":
            self.skipTest("no Python 3.9 at " + SYSTEM_PYTHON)
        code = ("import importlib, sys\nsys.path.insert(0, sys.argv[1])\nfor name in sys.argv[2:]:\n"
                "    try:\n        importlib.import_module(name)\n"
                "    except Exception as error:\n        print(name, type(error).__name__)\n")
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([SYSTEM_PYTHON, "-I", "-B", "-c", code, str(ROOT / "scripts"), *hook_modules()],
                                    capture_output=True, text=True, timeout=60, cwd=home, env={"HOME": home})
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr[-500:])
