"""Exercise actual hook stdout and exits, using only a synthetic account home."""

import hashlib
import json
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic

from tests.test_auto_gate import make_worktree

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "scripts/auto_gate_hook.py"
# Run the shipped script under -I, replacing only the account lookup. No production
# state-path override exists; settings are resolved by the shipped settings.py.
BOOT = '''import pwd, runpy, sys
from types import SimpleNamespace
account_home = sys.argv.pop(1)
import os
real_getpwuid = pwd.getpwuid
pwd.getpwuid = lambda uid: SimpleNamespace(pw_dir=account_home)
sys.dont_write_bytecode = True
script = sys.argv.pop(1)
{setup}
sys.argv[0] = script
runpy.run_path(script, run_name="__main__")
'''


class AutoGateHookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "repo"
        # The fixture checkout is on branch x, the name most start commands below create, so a Bash claim for x and a
        # file write in the checkout share one bucket.
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / ".git/HEAD").write_text("ref: refs/heads/x\n")
        self.config = self.home / ".finolabs/vibecode/host.md"
        self.config.parent.mkdir(parents=True)
        self.init_git(self.repo)
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.folder = self.home / ".finolabs/vibecode/state/auto-gate"
        self.common = hashlib.sha256(os.fsencode(self.repo / ".git")).hexdigest()[:12]
        self.key = self.branch_key("x")
        self.state = self.folder / (self.key + ".json")
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home / "decoy"), "ORCHESTRATION_HOST_CONFIG": str(self.config),
                    "FNL_STATE_DIR": str(self.home / "decoy"), "XDG_STATE_HOME": str(self.home / "decoy"),
                    "CLAUDE_PLUGIN_ROOT": str(ROOT)}
        self.payload = self.file_call(self.repo / "synthetic.txt")
        self.setup = 'sys.path.insert(0, ' + repr(str(ROOT / 'scripts')) + ')'

    def init_git(self, repo):
        subprocess.run(["/usr/bin/git", "init", "-q", str(repo)], check=True,
                       env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, capture_output=True)

    def file_call(self, path, tool="Write", cwd=None, **event):
        field = "notebook_path" if tool == "NotebookEdit" else "file_path"
        tool_input = {} if path is None else {field: str(path) if isinstance(path, Path) else path}
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(cwd or self.repo),
                           "tool_input": tool_input, **event})

    def branch_key(self, name):
        return self.common + "-" + hashlib.sha256(("refs/heads/" + name).encode()).hexdigest()[:12]

    def clear(self):
        for path in self.folder.glob("*.json"):
            path.unlink()

    def run_hook(self, payload=None, setup=None):
        result = subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=self.setup if setup is None else setup),
                                 str(self.home), str(HOOK)],
                                input=self.payload if payload is None else payload, env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def seed(self, data):
        self.folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.state.write_text(data)

    def assert_deny(self, output):
        self.assertEqual(len(output.splitlines()), 1)
        decision = json.loads(output)["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny")

    def decoy_config(self, source):
        self.config.unlink()
        decoy = self.repo / "decoy"
        config = decoy / ".finolabs/vibecode/host.md"
        config.parent.mkdir(parents=True)
        config.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.env["HOME"] = str(decoy)
        if source == "override":
            self.env["ORCHESTRATION_HOST_CONFIG"] = str(config)
        else:
            self.env.pop("ORCHESTRATION_HOST_CONFIG", None)
        if source == "xdg":
            config.rename(decoy / "host.md")
            self.env["XDG_CONFIG_HOME"] = str(self.repo)
            legacy = self.repo / "finolabs-vibecode"
            legacy.mkdir()
            (decoy / "host.md").rename(legacy / "host.md")

    def test_decoy_override_cannot_opt_in_hook(self):
        self.decoy_config("override")
        self.assertEqual(self.run_hook(), "")
        self.assertFalse(self.folder.exists())

    def test_decoy_home_cannot_opt_in_hook(self):
        self.decoy_config("home")
        self.assertEqual(self.run_hook(), "")
        self.assertFalse(self.folder.exists())

    def test_decoy_xdg_cannot_opt_in_hook(self):
        self.decoy_config("xdg")
        self.assertEqual(self.run_hook(), "")
        self.assertFalse(self.folder.exists())

    def test_decoy_override_cannot_opt_in_writers(self):
        self.decoy_config("override")
        for kind in ("keep", "implement"):
            with self.subTest(kind=kind):
                self.run_writer(kind)
                self.assertFalse(self.folder.exists())

    def test_decoy_home_cannot_opt_in_writers(self):
        self.decoy_config("home")
        for kind in ("keep", "implement"):
            with self.subTest(kind=kind):
                self.run_writer(kind)
                self.assertFalse(self.folder.exists())

    def test_decoy_xdg_cannot_opt_in_writers(self):
        self.decoy_config("xdg")
        for kind in ("keep", "implement"):
            with self.subTest(kind=kind):
                self.run_writer(kind)
                self.assertFalse(self.folder.exists())

    def test_off_values_allow_before_file_access(self):
        for value in ("off", "0", "false", "no", "OFF", "False", "NO"):
            with self.subTest(value=value):
                self.env["FNL_AUTO_GATE"] = value
                self.assertEqual(self.run_hook(setup='import os\nos.open = lambda *a, **k: os._exit(99)'), "")
        self.assertFalse(self.folder.exists())

    def test_non_write_tools_and_bad_input_allow_without_state(self):
        payloads = ["", "{", "[]", "null", "{}", "x" * 65537,
                    '{"tool_name":"Write"}', '{"tool_name":"Write","cwd":7}']
        # A malformed file-tool event (wrong event kind, missing or non-object tool_input) spends no denial.
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            payloads += [json.dumps({"tool_name": tool, "cwd": str(self.repo), "tool_input": {}}),
                         json.dumps({"hook_event_name": "PostToolUse", "tool_name": tool, "cwd": str(self.repo),
                                     "tool_input": {}}),
                         json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(self.repo)})]
            payloads += [json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(self.repo),
                                     "tool_input": bad}) for bad in (None, "x", 7, ["file_path"])]
        payloads += [json.dumps({"hook_event_name": "PreToolUse", "tool_name": t, "cwd": str(self.repo)}) for t in ("Read", "Bash", "Glob")]
        payloads += [json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo), "tool_input": {"command": c}})
                     for c in (7, None, ["git", "worktree", "add", "p"])]
        for payload in payloads:
            with self.subTest(payload=payload[:60]):
                self.assertEqual(self.run_hook(payload), "")
        self.assertFalse(self.folder.exists())

    def test_config_opt_in_and_effective_auto_both_required(self):
        for text, env in (
            ("## Delegation mode\nauto\n", {}),
            ("## Delegation mode\nauto\n## Auto gate\noff\n", {}),
            ("## Delegation mode\nmanual\n## Auto gate\non\n", {}),
            ("## Delegation mode\nsuggest\n## Auto gate\non\n", {}),
            ("## Delegation mode\nauto\n", {"FNL_AUTO_GATE": "on"}),
            ("## Delegation mode\nauto\n## Auto gate\non\n", {"FNL_DELEGATION_MODE": "manual"}),
        ):
            with self.subTest(text=text, env=env):
                self.config.write_text(text)
                self.env.pop("FNL_AUTO_GATE", None)
                self.env.pop("FNL_DELEGATION_MODE", None)
                self.env.update(env)
                self.assertEqual(self.run_hook(), "")
                self.assertFalse(self.folder.exists())

    def test_auto_gate_uses_one_legacy_snapshot_during_an_interleaved_write(self):
        before = "## Delegation mode\nmanual\n## Auto gate\non\n"
        after = "## Delegation mode\nauto\n## Auto gate\noff\n"
        self.config.write_text(before)
        setup = self.setup + f"""
import settings
from pathlib import Path
from types import SimpleNamespace
from time import monotonic
real_load = settings.load
real_delegation = settings.delegation
reads = []

def load(*args, **kwargs):
    reads.append(None)
    if len(reads) != 1:
        print("auto gate loaded a second snapshot", file=sys.stderr)
    return real_load(*args, **kwargs)

def delegation(*args, **kwargs):
    answer = real_delegation(*args, **kwargs)
    if kwargs.get("keys") == ("auto_gate",):
        Path({str(self.config)!r}).write_text({after!r})
    return answer

settings.load = load
settings.delegation = delegation
"""
        self.assertEqual(self.run_hook(setup=setup), "")
        self.assertEqual(self.config.read_text(), after)
        self.assertFalse(self.folder.exists())

    def test_auto_gate_uses_one_converted_snapshot_during_an_interleaved_write(self):
        path = self.config.with_name("settings.json")
        doc = {"schema": 1, "converted": "2026-11-01", "delegation": {"auto_gate": "on", "mode": "manual"}}
        self.config.write_text("## Machine settings\n")
        path.write_text(json.dumps(doc))
        path.chmod(0o600)
        doc["delegation"] = {"auto_gate": "off", "mode": "auto"}
        setup = self.setup + f"""
import settings
from pathlib import Path
from types import SimpleNamespace
from time import monotonic
settings._TEST_JSON_PATH = True
real_delegation = settings.delegation
def interleave(snap, **options):
    result = real_delegation(snap, **options)
    if options.get("keys") == ("auto_gate",):
        Path({str(path)!r}).write_text({json.dumps(doc)!r})
    return result
settings.delegation = interleave
"""
        self.assertEqual(self.run_hook(setup=setup), "")
        self.assertEqual(json.loads(path.read_text()), doc)
        self.assertFalse(self.folder.exists())

    def test_unsafe_canonical_config_allows_without_state(self):
        # Give the dispatch a readable, matrix-free routing input. The hook and
        # both writers still read the real fixture when deciding auto-gate state.
        routing_setup = "import route_pick\nroute_pick.host_text = lambda: ''"
        for data in (b"x" * 262145, b"\xff", b"## Auto gate\non\n## Auto gate\non\n"):
            with self.subTest(data=data[:20]):
                self.config.write_bytes(data)
                self.assertEqual(self.run_hook(), "")
                self.run_writer("keep")
                self.run_writer("implement", setup=routing_setup)
                self.assertFalse(self.folder.exists())
        self.config.unlink()
        target = self.home / "target.md"
        target.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.config.symlink_to(target)
        self.assertEqual(self.run_hook(), "")
        self.config.unlink()
        os.mkfifo(self.config)
        self.assertEqual(self.run_hook(), "")
        self.assertFalse(self.folder.exists())

    def test_symlinked_canonical_config_folder_allows(self):
        target = self.home / "config"
        self.config.parent.rename(target)
        self.config.parent.symlink_to(target, target_is_directory=True)
        self.assertEqual(self.run_hook(), "")
        self.run_writer("keep", rejected=True)  # no keep line, so no decision and no receipt
        self.run_writer("implement", rejected=True)
        self.assertFalse(self.folder.exists())

    def test_foreign_canonical_component_allows(self):
        components = (self.home, self.home / ".finolabs", self.config.parent, self.config)
        for component in components:
            setup = self.setup + "\n" + f'''import os
from types import SimpleNamespace
original = os.fstat
inode = os.stat({str(component)!r}).st_ino
def foreign(fd):
 info = original(fd)
 if info.st_ino == inode:
  return SimpleNamespace(st_uid=os.getuid() + 1, st_mode=info.st_mode, st_size=info.st_size)
 return info
os.fstat = foreign
'''
            with self.subTest(component=component):
                self.assertEqual(self.run_hook(setup=setup), "")
                self.assertFalse(self.folder.exists())

    def test_large_first_event_does_not_consume_deny(self):
        self.assertEqual(self.run_hook(" " * 65536 + self.payload), "")
        self.assertFalse(self.folder.exists())
        self.assert_deny(self.run_hook())

    def test_writer_lock_contention_retries(self):
        setup = '''import auto_gate
original = auto_gate.fcntl.flock
calls = 0
def contend(*args):
 global calls
 calls += 1
 if calls < 3: raise BlockingIOError()
 return original(*args)
auto_gate.fcntl.flock = contend
'''
        for kind in ("keep", "implement"):
            with self.subTest(kind=kind):
                self.state.unlink(missing_ok=True)
                self.run_writer(kind, setup)
                self.assertTrue(self.state.exists())
                self.assertEqual(self.run_hook(self.bash("git switch -c x")), "")

    def test_alarm_api_failure_allows(self):
        self.assertEqual(self.run_hook(setup="import signal\ndef fail(*a): raise OSError()\nsignal.alarm = fail"), "")

    def test_only_gate_environment_is_resolved(self):
        setup = self.setup + '\nimport os\noriginal = os.environ\nclass GateEnvironment(dict):\n def __contains__(self, key):\n  if key == "FNL_ROUTING": os._exit(99)\n  return super().__contains__(key)\n def get(self, key, default=None):\n  if key == "FNL_ROUTING": os._exit(99)\n  return super().get(key, default)\nos.environ = GateEnvironment(original)'
        self.assert_deny(self.run_hook(setup=setup))

    def test_no_repository_allows(self):
        self.assertEqual(self.run_hook(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(self.home)})), "")
        self.assertFalse(self.folder.exists())

    def test_file_calls_without_a_valid_checkout_target_allow(self):
        for target in (self.home / "outside.txt", "relative.txt", None, 42, str(self.repo / "x") + "\0", "/" * 4097):
            with self.subTest(target=target):
                self.assertEqual(self.run_hook(self.file_call(target)), "")
        notebook = json.loads(self.file_call(self.repo / "fixture.txt"))
        notebook["tool_name"] = "NotebookEdit"
        self.assertEqual(self.run_hook(json.dumps(notebook)), "")
        self.assertFalse(self.folder.exists())

    def test_alarm_allows_a_hung_input(self):
        proc = subprocess.Popen([sys.executable, "-I", "-c", BOOT.format(setup=self.setup),
                                 str(self.home), str(HOOK)], env=self.env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.assertEqual(proc.wait(timeout=4), 0)
            self.assertEqual(proc.stdout.read(), b"")
            self.assertEqual(proc.stderr.read(), b"")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()

    def bash(self, command):
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo), "tool_input": {"command": command}})

    def assert_no_command_text(self, command):
        for path in self.home.rglob("*"):
            if path.is_file() and not path.is_symlink():
                self.assertNotIn(command.encode(), path.read_bytes(), path)

    def test_bash_start_denials_never_open_a_start(self):
        # A deny leaves no state; a decision must name the literal new branch.
        for command, branch in (
                ("git worktree add -b x p", "x"), ("cd r && git switch -c x", "x"), ("git checkout -B x", "x"),
                ("git switch --create x; git status", "x"), ("cd 'r' && git checkout -b feature/x ;", "feature/x"),
                ('"g"it switch -c x', "x"), ("git switch -c 'a&&b' origin/main;", "a&&b"),
                ("cd r; git checkout -q -b x", "x"), ("git switch --create=x", "x"),
                ("git status\ngit checkout -b x", "x"), ("git checkout -b x 2>&1 | tail -1", "x"),
                ("git switch -c x 2>/dev/null", "x"),
                ("git -C . worktree add -B x p", "x"), ("git checkout -b x || true", "x"),
                ("git checkout -b x # comment", "x"), (">.finolabs/out git worktree <in add -b x p", "x"),
                ("git switch \\\n-c x", "x"), ("true &\\\n& git worktree add -b x p", "x"),
                ('git checkout -b x "$(printf main)"', "x"),
                ("cat <<'EOF'; git checkout -b x\ngit checkout -B ignored\nEOF", "x"),
                ("git checkout -b x <<EOF\nbody\nEOF", "x"), ("cat <<EOF\nbody\nEOF\ngit checkout -b x", "x"),
                ("echo hi; git switch -c x\necho 'unterminated", "x"),
                ("git switch -c a..b; git switch -c x", "x"), ("git switch -c x{1,2} || git checkout -b x", "x"),
                ("git switch -c 'x{1,2}'", "x{1,2}")):
            with self.subTest(command=command):
                for _ in range(4):
                    self.assert_deny(self.run_hook(self.bash(command)))
                self.assertFalse(self.folder.exists())
                current = json.dumps({"decision": "keep", "decided": datetime.now(timezone.utc).isoformat()})
                self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                state = self.folder / (self.branch_key(branch) + ".json")
                state.write_text(current)
                self.assertEqual(self.run_hook(self.bash(command)), "")
                self.assert_no_command_text(command)
                state.unlink()
                self.folder.rmdir()

    def test_bash_start_uses_handoff_for_the_named_checkout(self):
        other = self.home / "other repo"
        self.init_git(other)
        (other / ".git/HEAD").write_text("ref: refs/heads/other\n")
        other_common = hashlib.sha256(os.fsencode(other / ".git")).hexdigest()[:12]
        other_key = other_common + "-" + self.key.split("-", 1)[1]
        event = self.bash(shlex.join(["git", "-C", str(other), "worktree", "add", "-b", "x", "p"]))
        handoff = json.dumps({"decision": "handoff", "decided": datetime.now(timezone.utc).isoformat()})
        self.folder.mkdir(parents=True, mode=0o700)
        (self.folder / (other_key + ".json")).write_text(handoff)
        self.assertEqual(self.run_hook(event), "")
        self.clear()
        self.seed(handoff)
        self.assert_deny(self.run_hook(event))

    def test_bash_start_resolves_repeated_checkout_paths_in_order(self):
        other = self.home / "other"
        self.init_git(other)
        (other / "sub").mkdir()
        commands = ("git -C .. -C other/sub switch -c x",
                    "git -C / -C " + shlex.quote(str(other)) + " checkout -b x")
        for command in commands:
            with self.subTest(command=command):
                self.assert_deny(self.run_hook(self.bash(command)))
        self.assertFalse(self.folder.exists())
        other_common = hashlib.sha256(os.fsencode(other / ".git")).hexdigest()[:12]
        other_key = other_common + "-" + self.key.split("-", 1)[1]
        self.folder.mkdir(parents=True, mode=0o700)
        (self.folder / (other_key + ".json")).write_text(
            json.dumps({"decision": "keep", "decided": datetime.now(timezone.utc).isoformat()})
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command)), "")

    def test_bash_start_with_unresolved_checkout_has_no_decision(self):
        (self.repo / "~").mkdir()
        (self.repo / "*").mkdir()
        (self.repo / "file").touch()
        for path in ('$DIR', '"$DIR"', '"$(pwd)"', '`pwd`', '~', '*', '..', 'file',
                     'missing', 'missing -C .', 'missing -C ' + shlex.quote(str(self.repo))):
            with self.subTest(path=path):
                self.assertEqual(self.run_hook(self.bash(f"git -C {path} worktree add -b x p")), "")
        self.assertFalse(self.folder.exists())

    def test_bash_start_without_a_literal_branch_makes_no_decision(self):
        for command in ("git worktree add --reason='a b' -f p main", "git worktree add --detach p",
                        'git -C r -C "$DIR" worktree add p', "git -C r worktree add p", ">.finolabs/out git worktree <in add p",
                        "true &\\\n& git worktree add p", 'git checkout -b "$(printf x)" "$(printf main)"',
                        'git worktree add "$(case x in x) echo p;; esac)"', 'git switch --create="${BRANCH:-x}" -q',
                        'git switch -c "$B"', 'git checkout -b "x$y"', "git switch -c $B", "git switch -c a..b",
                        "git switch -c x{1,2}", "git checkout -b x{a..b}", "git worktree add -b x p{1,2}"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command)), "")
                self.assertFalse(self.folder.exists())

    def test_no_decision_on_detached_head_unreadable_git_or_worker_mode(self):
        (self.repo / ".git/HEAD").write_text("0" * 40 + "\n")
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(self.run_hook(self.bash("git switch -c y")), "")
        (self.repo / ".git/HEAD").write_text("ref: refs/heads/" + "x" * 1100 + "\n")
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(self.run_hook(self.bash("git switch -c y")), "")
        self.assertFalse(self.folder.exists())
        (self.repo / ".git/HEAD").write_text("ref: refs/heads/x\n")
        self.env["FNL_RUN_ROLE"] = "worker"
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(self.run_hook(self.bash("git switch -c x")), "")
        self.assertFalse(self.folder.exists())
        del self.env["FNL_RUN_ROLE"]
        self.assert_deny(self.run_hook())

    def test_bash_other_commands_allow_without_state(self):
        for command in (
            "git commit -m \"git worktree add x\"", "echo 'git checkout -b x'",
            "echo git worktree add", 'echo "&&" git checkout -b x',
            "cat <<EOF\ngit switch -c x\nEOF", "cat <<'EOF'\n'\n; git switch -c x\nEOF",
            "cat <<-EOF\n\tgit switch -c x\n\tEOF",
            "cat <<A <<'B'\nA\ngit switch -c x\nB",
            "cat <\\\n<EOF\ngit switch -c x\nEOF",
            "cat <<EOF\ncontinued \\\nEOF\ngit switch -c x\nEOF",
            "# git switch -c x", "echo x # ; git switch -c x",
            "eval git checkout -b x", "sh -c 'git checkout -b x'", "bash -lc 'git checkout -b x'",
            "A=b git checkout -b x", "$GIT worktree add p", 'git "$verb" add p', 'git switch "-$flag" x',
            "git worktree $(printf add) p", "git worktree add p --$OPT",
            "/usr/bin/git checkout -b x", "git wt add p", "git worktree list", "git status",
            "git switch main", "git checkout main", "git checkout -- file", "git checkout x -- -b",
            "git -C --help worktree add p", "git -C '' worktree add p", "git -C r -c k=v worktree add p",
            "git worktree add -h", "git worktree add --help", "git switch --help -c x", "git checkout -b x -h",
            "git help worktree", "git worktree help add", "git checkout -b", "git switch -c",
            "git checkout -b -q", "git checkout -b ''", "git checkout -b x -- f", "git worktree add -- p",
            "git switch --orphan x", "git checkout -qb x", "git checkout -bx", "git worktree add",
            "git worktree add p main extra", "git switch -c x a b", "git checkout -b x -B y",
            "git worktree add --unknown p", "git worktree add -b x", "git switch -c x -",
            "if true; then git switch -c x; fi", "if if true; then :; fi; then git switch -c x; fi",
            "i\\\nf true; then git switch -c x; fi",
            "for x in one two; do git switch -c x; done", "while git switch -c x; do :; done",
            "{ git switch -c x; }", "(git switch -c x)", "echo $(git switch -c x)",
            'echo "$(true; git switch -c x)"', "echo `true; git switch -c x`",
            "echo $(cat <<EOF\n)\ngit switch -c x\nEOF\n)",
            "f() { true; git switch -c x; }", "function f { true; git switch -c x; }",
            "coproc name { true; git switch -c x; }", "case x in x) true; git switch -c x;; esac",
            "! git switch -c x", "time git switch -c x", "git checkout -b x &",
            "git checkout -b x\r", "git checkout -b x\x0b", "git checkout -b 'x",
            "echo 'unterminated\ngit switch -c x", "git switch -c x <<EOF\nbody",
            "cat <<EOF\ngit switch -c x", "",
        ):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command)), "")
                self.assertFalse(self.folder.exists())

    def test_bash_decision_in_window_and_bad_input_allow(self):
        self.seed(json.dumps({"decision": "keep", "decided": datetime.now(timezone.utc).isoformat()}))
        self.assertEqual(self.run_hook(self.bash("git switch -c x")), "")
        self.state.unlink()
        for payload in (json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git switch -c x"}}),
                        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": "r", "tool_input": {"command": "git switch -c x"}}),
                        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo), "tool_input": "git switch -c x"}),
                        json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo),
                                    "tool_input": {"command": "git switch -c " + "x" * 70000}})):
            with self.subTest(payload=payload[:60]):
                self.assertEqual(self.run_hook(payload), "")
        self.assertFalse(self.state.exists())

    def test_bash_mode_comes_only_from_canonical_config(self):
        decoy = self.home / "decoy-host.md"
        decoy.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        command = self.bash("git switch -c x")
        for text, env in (("## Delegation mode\nsuggest\n## Auto gate\non\n", {"ORCHESTRATION_HOST_CONFIG": str(decoy)}),
                          ("## Delegation mode\nsuggest\n## Auto gate\non\n", {"FNL_DELEGATION_MODE": "auto"}),
                          ("## Auto gate\non\n", {"FNL_DELEGATION_MODE": "auto"}),
                          ("## Delegation mode\nauto\n## Auto gate\non\n", {"FNL_DELEGATION_MODE": "suggest"}),
                          ("## Delegation mode\nauto\n## Auto gate\non\n", {"FNL_DELEGATION_MODE": "nonsense"})):
            with self.subTest(text=text, env=env):
                self.config.write_text(text)
                self.env.pop("FNL_DELEGATION_MODE", None)
                self.env.pop("ORCHESTRATION_HOST_CONFIG", None)
                self.env.update(env)
                self.assertEqual(self.run_hook(command), "")
                self.assertEqual(self.run_hook(), "")
                self.assertFalse(self.folder.exists())
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.env["FNL_DELEGATION_MODE"] = "auto"
        self.assert_deny(self.run_hook(command))

    def test_bash_claim_follows_the_working_folder_not_the_target(self):
        outside = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.home),
                              "tool_input": {"command": "cd repo && git switch -c x"}})
        self.assertEqual(self.run_hook(outside), "")
        self.assertFalse(self.folder.exists())
        sub = self.repo / "sub"
        sub.mkdir()
        other = self.home / "other"
        (other / ".git").mkdir(parents=True)
        inside = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(sub),
                             "tool_input": {"command": "cd %s && git switch -c x" % other}})
        self.assert_deny(self.run_hook(inside))
        self.assertFalse(self.folder.exists())
        now = datetime.now(timezone.utc).isoformat()
        self.seed(json.dumps({"decision": "keep", "decided": now}))
        self.assertEqual(self.run_hook(inside), "")

    def test_script_outside_plugin_root_makes_no_decision(self):
        for value in (None, str(self.home)):
            with self.subTest(root=value):
                if value is None:
                    self.env.pop("CLAUDE_PLUGIN_ROOT", None)
                else:
                    self.env["CLAUDE_PLUGIN_ROOT"] = value
                self.assertEqual(self.run_hook(setup=self.setup + '\nimport os\nos.open = lambda *a, **k: os._exit(99)'), "")
        self.assertFalse(self.folder.exists())
        copy = self.home / "scripts"
        copy.mkdir()
        for name in ("auto_gate_hook.py", "auto_gate.py", "mode.py", "data_root.py"):
            (copy / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        self.env["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
        result = subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=""), str(self.home),
                                 str(copy / "auto_gate_hook.py")], input=self.payload, env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(self.folder.exists())

    def test_bash_operands_allow_expansion_but_not_empty_literals(self):
        for command in ('git worktree add -b x "${P}"', "git switch -c 'a$b'", 'git switch -c x "$START"'):
            with self.subTest(command=command):
                self.clear()
                self.assert_deny(self.run_hook(self.bash(command)))
        self.clear()
        for command in ('git worktree add ""', "git worktree add -b x ''",
                        'git worktree add p ""', 'git switch -c x ""', "git checkout -b x ''"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command)), "")
                self.assertFalse(self.state.exists())

    def test_bash_unsupported_link_beside_a_start_denies(self):
        for command in ("git switch --orphan y && git switch -c x", "git checkout -b x -h; git switch -c y",
                        "eval true && git switch -c x", "sh -c 'true'; git checkout -b x",
                        "$GIT checkout -b x || git switch -c y", "git checkout -- f && git switch -c x",
                        "git switch -c x && git checkout -qb y", "git worktree -h | git switch -c x",
                        "if true; then git switch -c inside; fi; git switch -c outside",
                        "f() { true; git switch -c inside; }; git switch -c outside",
                        "case y in y) git switch -c inside;; esac\ngit switch -c outside"):
            with self.subTest(command=command):
                self.clear()
                self.assert_deny(self.run_hook(self.bash(command)))

    def test_large_hostile_commands_finish_within_script_limit(self):
        from scripts.auto_gate_hook import starts_work

        for command in ("'" * (60 * 1024), ";" * (60 * 1024), "<<" * (30 * 1024)):
            start = monotonic()
            self.assertFalse(starts_work(command))
            self.assertLess(monotonic() - start, 2)

    def test_bash_ordinary_link_beside_a_start_denies(self):
        for command in ("cd r && git status && git switch -c x", "echo hi; git checkout -b x",
                        "git switch main && git switch -c x", "git worktree list && git worktree add -b x p",
                        "git fetch origin && git switch -c x origin/main", "git checkout main; git checkout -b x"):
            with self.subTest(command=command):
                self.clear()
                self.assert_deny(self.run_hook(self.bash(command)))

    def test_bash_event_with_keys_outside_the_bash_tool_allows(self):
        # Native Monitor input is never classified, even if the command would start work.
        monitor = json.loads(self.bash("git worktree add p"))
        monitor["tool_name"] = "Monitor"
        for tool_input in ({"command": "git worktree add p"}, {"command": "git worktree add p", "timeout_ms": 1000}):
            self.assertEqual(self.run_hook(json.dumps(dict(monitor, tool_input=tool_input))), "")
            self.assertFalse(self.state.exists())
        for extra in ({"timeout_ms": 1000}, {"persistent": True}, {"ws": {"url": "ws://h"}}, {"other": 1}):
            with self.subTest(extra=extra):
                payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo),
                                      "tool_input": dict({"command": "git switch -c x"}, **extra)})
                self.assertEqual(self.run_hook(payload), "")
                self.assertFalse(self.folder.exists())
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo), "tool_input": {
            "command": "git switch -c x", "description": "d", "timeout": 1000, "run_in_background": False}})
        self.assert_deny(self.run_hook(payload))

    def test_manifest_matches_bash_and_native_monitor_and_continues_on_failure(self):
        manifest = json.loads((ROOT / ".claude-plugin/hooks.json").read_text())["hooks"]
        entries = [(event, group) for event, groups in manifest.items() for group in groups
                   if any("auto_gate_hook.py" in hook.get("command", "") + json.dumps(hook.get("args", []))
                          for hook in group["hooks"])]
        self.assertCountEqual([(event, group.get("matcher")) for event, group in entries], [
            ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash|Monitor|Skill|AskUserQuestion"),
            ("PostToolUse", "Bash|AskUserQuestion|Write|Edit|MultiEdit|NotebookEdit"),
            ("PostToolUseFailure", "Bash|Write|Edit|MultiEdit|NotebookEdit"),
            ("UserPromptSubmit", None),
        ])
        for _, group in entries:
            self.assertEqual([hook.get("onFailure") for hook in group["hooks"]], ["continue"])

    def manifest_hook(self):
        hooks = json.loads((ROOT / ".claude-plugin/hooks.json").read_text())["hooks"]["PreToolUse"]
        entry = [group for group in hooks if any("auto_gate_hook.py" in json.dumps(hook.get("args", []))
                                                 for hook in group["hooks"])]
        self.assertEqual(len(entry), 1)
        self.assertNotIn("metrics_hook.py", json.dumps(entry))
        return entry[0]["hooks"][0]

    def test_manifest_launch_ignores_path_and_repository_copies(self):
        # Exec form through the shared launcher (docs/specs/hook-launch-boundary.md): no shell, no PATH lookup.
        hook = self.manifest_hook()
        self.assertEqual(hook["command"], "${CLAUDE_PLUGIN_ROOT}/scripts/launch_hook.sh")
        self.assertEqual(hook["args"], ["${CLAUDE_PLUGIN_ROOT}/scripts/auto_gate_hook.py"])
        if not any(os.access(p, os.X_OK) for p in ("/opt/homebrew/bin/python3", "/usr/local/bin/python3",
                                                     "/usr/bin/python3")):
            self.skipTest("no interpreter from the fixed list on this machine")
        # A synthetic plugin root whose script only writes a marker, so no real state is read.
        plugin = self.home / "plugin"
        (plugin / "scripts").mkdir(parents=True)
        launcher = plugin / "scripts/launch_hook.sh"
        launcher.write_bytes((ROOT / "scripts/launch_hook.sh").read_bytes())
        launcher.chmod(0o700)
        (plugin / "scripts/auto_gate_hook.py").write_text(
            "import pathlib, sys\npathlib.Path(%r).write_text(sys.executable)\n" % str(self.home / "plugin-ran"))
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts/auto_gate_hook.py").write_text(
            "import pathlib\npathlib.Path(%r).touch()\n" % str(self.home / "repo-ran"))
        shims = self.home / "bin"
        shims.mkdir()
        for name in ("python3", "python", "sh", "uname", "test"):
            shim = shims / name
            shim.write_text("#!/bin/sh\n: > %s\n" % (self.home / ("path-ran-" + name)))
            shim.chmod(0o755)
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin), "PATH": str(shims) + ":/usr/bin:/bin", "HOME": str(self.home)}
        argv = [arg.replace("${CLAUDE_PLUGIN_ROOT}", str(plugin)) for arg in [hook["command"], *hook["args"]]]
        result = subprocess.run(argv, input=self.bash("git switch -c x"), cwd=self.repo,
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertTrue((self.home / "plugin-ran").exists())
        self.assertTrue(os.path.isabs((self.home / "plugin-ran").read_text()))
        self.assertFalse((self.home / "repo-ran").exists())
        self.assertEqual(sorted(p.name for p in self.home.iterdir() if p.name.startswith("path-ran")), [])

    def test_bash_start_allows_when_gate_off(self):
        command = self.bash("git worktree add -b x p")
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\noff\n")
        self.assertEqual(self.run_hook(command), "")
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.env["FNL_AUTO_GATE"] = "off"
        self.assertEqual(self.run_hook(command), "")
        self.assertFalse(self.folder.exists())

    def routed_config(self, first):
        from tests.test_route_pick import MACHINE
        lines = {"codex": "- codex: levels 1-5", "claude": "- claude: levels 1-5"}
        other = "claude" if first == "codex" else "codex"
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n\n" + MACHINE + "## Assignment matrix\n\n"
                               "- Consent: yes (2026-11-09)\n- Judge: host\n" + lines[first] + "\n" + lines[other] + "\n\n")

    def keep(self, *args, setup=""):
        folder = ROOT / "skills/delegate/scripts"
        setup = 'sys.path.insert(0, ' + repr(str(folder)) + ')\n' + setup
        return subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=setup), str(self.home),
                               str(folder / "record.py"), "keep", "--tasks", "1", "--level", "2", *args],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=5)

    def keep_raw(self, *args):
        folder = ROOT / "skills/delegate/scripts"
        setup = 'sys.path.insert(0, ' + repr(str(folder)) + ')'
        return subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=setup), str(self.home),
                               str(folder / "record.py"), "keep", *args],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=5)

    def ledger_lines(self):
        path = self.home / ".finolabs/vibecode/ledger.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_keep_line_holds_exactly_the_part_b_fields(self):
        self.routed_config("claude")
        result = self.keep("--reason", "never-delegated", "--branch", "feature/kept")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        line = self.ledger_lines()[-1]
        self.assertEqual(set(line), {"event", "ts", "project", "kind", "level", "tasks", "reason", "route_by", "head",
                                     "branch", "checkout_id", "coord_session"})
        self.assertEqual((line["event"], line["kind"], line["level"], line["tasks"], line["reason"], line["route_by"]),
                         ("keep", "implement", 2, 1, "never-delegated", "table"))
        self.assertEqual(line["branch"], self.branch_key("feature/kept").split("-")[1])
        self.assertIsNone(line["head"])  # the fixture checkout has no commit
        state = self.folder / (self.branch_key("feature/kept") + ".json")
        self.assertEqual(json.loads(state.read_text())["decision"], "keep")
        self.assertFalse(self.state.exists())
        self.routed_config("codex")
        result = self.keep("--reason", "needs-context", "--missing", "live-state", "--kind", "advisor")
        self.assertEqual(result.returncode, 0, result.stderr)
        line = self.ledger_lines()[-1]
        self.assertEqual((line["reason"], line["missing"], line["branch"]),
                         ("needs-context", "live-state", self.key.split("-")[1]))
        self.assertTrue(self.state.exists())
        # A refused keep writes neither the decision nor the line.
        self.clear()
        count = len(self.ledger_lines())
        self.assertEqual(self.keep("--reason", "hard-grade", "--branch", "other").returncode, 2)
        self.assertEqual(len(self.ledger_lines()), count)
        self.assertEqual(list(self.folder.iterdir()), [])
        # No written file holds a branch name, a path or the command; the metrics event keeps its fields.
        for path in (self.home / ".finolabs").rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                for text in (b"feature/kept", os.fsencode(self.repo), b"record.py"):
                    self.assertNotIn(text, data, path)
        sys.path.insert(0, str(ROOT / "scripts"))
        import fnl_metrics
        self.assertEqual(set(fnl_metrics.SCHEMA["kept"]), {"tasks", "reason", "route_by"})

    def test_failed_keep_line_writes_no_decision_and_no_receipt(self):
        self.routed_config("claude")
        (self.home / ".finolabs/vibecode/ledger.jsonl").mkdir(parents=True)  # the line cannot be appended
        result = self.keep("--reason", "never-delegated")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("keep receipt", result.stdout)
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        self.assertFalse(self.state.exists())

    def test_needs_context_requires_one_missing_word(self):
        for args in (("--reason", "needs-context"), ("--reason", "hard-grade", "--missing", "too-large"),
                     ("--reason", "needs-context", "--missing", "other"), ("--reason", "never-delegated", "--branch", "a b")):
            with self.subTest(args=args):
                result = self.keep(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertFalse(self.folder.exists())
                self.assertEqual(self.ledger_lines(), [])

    def test_brief_costs_more_is_accepted_for_one_level_1_task_only(self):
        self.routed_config("codex")
        self.env["FNL_AUTO_GATE"] = "off"
        result = self.keep_raw("--tasks", "1", "--level", "1", "--reason", "brief-costs-more")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: codex \S+\nkeep receipt: tasks=1 reason=brief-costs-more "
                                        r"route_by=table\n\Z")
        self.assertFalse(self.state.exists())
        for args in (("--tasks", "2", "--level", "1"), ("--tasks", "1", "--level", "2")):
            with self.subTest(args=args):
                result = self.keep_raw(*args, "--reason", "brief-costs-more")
                self.assertEqual(result.returncode, 2)
                self.assertIn("record: keep refused", result.stderr)
        self.assertFalse(self.folder.exists())
        self.assertEqual(len(self.ledger_lines()), 1)

    def test_keep_against_another_family_route_is_refused(self):
        self.routed_config("codex")
        self.env["FNL_AUTO_GATE"] = "off"
        for reason in ("hard-grade", "brief-costs-more", "no-delegate", "user-choice"):
            with self.subTest(reason=reason):
                result = self.keep("--reason", reason)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertRegex(result.stderr, r"\Arecord: keep refused: the route picks codex \S+; hand off, or keep "
                                                 r"with needs-context, never-delegated or user-choice --route-by user\n\Z")
                self.assertFalse(self.folder.exists())

    def test_keep_override_with_allowed_reason_writes_decision(self):
        self.routed_config("codex")
        for args in (("--reason", "never-delegated"), ("--reason", "user-choice", "--route-by", "user"),
                     ("--reason", "needs-context", "--missing", "too-large", "--kind", "advisor")):
            with self.subTest(args=args):
                self.state.unlink(missing_ok=True)
                result = self.keep(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                route, receipt = result.stdout.splitlines()
                self.assertRegex(route, r"\Akeep route: codex \S+\Z")
                by = "user" if "user" in args else "table"
                self.assertEqual(receipt, "keep receipt: tasks=1 reason=%s route_by=%s" % (args[1], by))
                self.assertEqual(json.loads(self.state.read_text())["decision"], "keep")

    def test_keep_on_own_family_route_is_allowed(self):
        self.routed_config("claude")
        result = self.keep("--reason", "never-delegated")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: claude \S+\nkeep receipt: tasks=1 reason=never-delegated route_by=table\n\Z")
        self.assertTrue(self.state.exists())
        result = self.keep("--reason", "user-choice", "--coordinator", "codex")
        self.assertEqual(result.returncode, 2)

    def test_keep_compares_the_exact_coordinator_install(self):
        from tests.test_route_pick import MACHINE
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n\n" + MACHINE + "## Assignment matrix\n\n"
                               "- Consent: yes (2026-11-09)\n- Judge: host\n- claudealt: levels 1-5\n"
                               "- claude: levels 1-5\n- codex: levels 1-5\n\n")
        result = self.keep("--reason", "user-choice")
        self.assertEqual(result.returncode, 2)
        self.assertRegex(result.stderr, r"\Arecord: keep refused: the route picks claudealt \S+\.")
        self.assertIn("the owner types /delegate host and the task", result.stderr)
        self.assertFalse(self.folder.exists())
        result = self.keep_tasks(2, "--reason", "never-delegated")
        self.assertEqual(result.returncode, 2)
        self.assertIn("route picks another install", result.stderr)
        self.assertFalse(self.folder.exists())
        result = self.keep("--reason", "user-choice", "--coordinator-install", "claudealt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: claudealt \S+\nkeep receipt: tasks=1 reason=user-choice route_by=table\n\Z")
        self.assertTrue(self.state.exists())

    def test_keep_routing_error_fails_open_with_warning(self):
        self.routed_config("codex")
        result = self.keep("--reason", "never-delegated", setup="import route_pick\ndef fail(*a, **k): raise OSError()\n"
                                                           "route_pick.answer = fail")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "record: keep route unavailable; recorded without the route check\n")
        self.assertEqual(result.stdout, "keep receipt: tasks=1 reason=never-delegated route_by=table\n")
        self.assertTrue(self.state.exists())

    def test_keep_requires_level(self):
        folder = ROOT / "skills/delegate/scripts"
        result = subprocess.run([sys.executable, "-I", str(folder / "record.py"), "keep", "--tasks", "1",
                                 "--reason", "needs-context", "--missing", "too-large"], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--level", result.stderr)

    def keep_tasks(self, tasks, *args):
        folder = ROOT / "skills/delegate/scripts"
        setup = 'sys.path.insert(0, ' + repr(str(folder)) + ')'
        return subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=setup), str(self.home),
                               str(folder / "record.py"), "keep", "--tasks", str(tasks), "--level", "2", *args],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=5)

    def test_keep_of_many_tasks_against_another_family_is_refused_under_auto(self):
        self.routed_config("codex")
        result = self.keep_tasks(2, "--reason", "never-delegated")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("the route picks another install. Keep at most one task.", result.stderr)
        self.assertIn("ledger.py start --kind implement", result.stderr)
        self.assertIn("the owner types /delegate host and the task", result.stderr)
        self.assertFalse(self.folder.exists())

    def test_keep_count_cap_follows_the_canonical_mode_the_gate_reads(self):
        # Canonical host config says auto; the ordinary config override says suggest. The cap and the
        # decision writer read the same canonical mode, so the keep is refused and nothing is recorded.
        self.routed_config("codex")
        override = self.home / "override.md"
        override.write_text(self.config.read_text().replace("## Delegation mode\nauto", "## Delegation mode\nsuggest"))
        self.env["ORCHESTRATION_HOST_CONFIG"] = str(override)
        result = self.keep_tasks(2, "--reason", "never-delegated")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("route picks another install", result.stderr)
        self.assertFalse(self.folder.exists())
        # The environment may only turn the gate off: then no decision is written either way.
        self.env["FNL_DELEGATION_MODE"] = "suggest"
        result = self.keep_tasks(2, "--reason", "never-delegated")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.folder.exists())

    def test_keep_count_cap_allows_one_task_user_choice_own_family_and_suggest(self):
        cases = (("codex", "auto", 1, ("--reason", "never-delegated")),
                 ("codex", "auto", 3, ("--reason", "user-choice", "--route-by", "user")),
                 ("claude", "auto", 3, ("--reason", "never-delegated")),
                 ("codex", "suggest", 3, ("--reason", "never-delegated")))
        for first, mode, tasks, args in cases:
            with self.subTest(first=first, mode=mode, tasks=tasks):
                self.state.unlink(missing_ok=True)
                self.routed_config(first)
                if mode != "auto":
                    self.config.write_text(self.config.read_text().replace("## Delegation mode\nauto",
                                                                           "## Delegation mode\n" + mode))
                result = self.keep_tasks(tasks, *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines()[-1], "keep receipt: tasks=%d reason=%s route_by=%s"
                                 % (tasks, args[1], "user" if "user" in args else "table"))

    def test_keep_kind_is_validated_against_route_pick_kinds(self):
        result = self.keep_tasks(1, "--reason", "needs-context", "--missing", "too-large", "--kind", "nonsense")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--kind", result.stderr)
        self.assertFalse(self.folder.exists())
        import importlib.util
        sys.path.insert(0, str(ROOT / "skills/delegate/scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "skills/delegate/scripts"))
        import route_pick
        for skill in ("delegate", "coding-router", "verify", "review-gate"):
            spec = importlib.util.spec_from_file_location("record_" + skill.replace("-", "_"),
                                                          ROOT / "skills" / skill / "scripts/record.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(tuple(module.KEEP_KINDS), tuple(route_pick.am.KINDS + route_pick.EXTRA_KINDS), skill)

    def router(self, skill):
        folder = ROOT / "skills" / skill / "scripts"
        setup = 'sys.path.insert(0, ' + repr(str(folder)) + ')'
        return subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=setup), str(self.home),
                               str(folder / "record.py"), "router", "--depth", "NORMAL", "--trigger", "none"],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=5)

    def test_router_prints_the_decide_first_line_only_under_auto(self):
        receipt = "router receipt: depth=NORMAL trigger=none\n"
        line = ("Delegation mode auto: run delegate keep-or-hand-off now, before reading code; "
                "context you build by reading is not a reason to keep.\n")
        for skill in ("coding-router", "delegate"):
            with self.subTest(skill=skill):
                result = self.router(skill)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, receipt + line, ""))
        self.config.write_text("## Delegation mode\nsuggest\n")
        self.assertEqual(self.router("coding-router").stdout, receipt)
        self.config.write_text("## Delegation mode\nauto\n")
        for skill in ("verify", "review-gate"):  # no mode.py in these folders: nothing extra
            with self.subTest(skill=skill):
                result = self.router(skill)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, receipt, ""))

    def run_writer(self, kind="keep", setup="", rejected=False, extra=()):
        folder = ROOT / "skills/delegate/scripts"
        if kind == "keep":
            script = folder / "record.py"
            args = ["keep", "--tasks", "1", "--reason", "never-delegated", "--level", "2"]
        else:
            script = folder / "ledger.py"
            args = ["start", "--project", self.repo.name, "--task", "fixture", "--kind", kind,
                    "--grade", "easy", "--agent", "claude", "--budget", "5", "--level", "1"]
        if kind == "review":
            from tests.test_route_pick import MACHINE
            self.config.write_text(self.config.read_text() + "\n" + MACHINE)
            args += ["--author", "codex", "--review-kind", "code"]
        setup = 'sys.path.insert(0, ' + repr(str(folder)) + ')\n' + setup
        result = subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=setup),
                                 str(self.home), str(script), *args, *extra], cwd=self.repo,
                                env={**self.env, "ORCHESTRATION_LEDGER": str(self.home / "ledger.jsonl"),
                                     "FNL_WORKTREE_CLEAN": "manual"},
                                capture_output=True, text=True, timeout=5)
        if rejected:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("keep line could not be written" if kind == "keep" else "routing query failed", result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stderr, r"\A(label: [^\n]+\n)?"
                                        r"(record: keep route unavailable; recorded without the route check\n)?"
                                        r"(record: keep line not recorded in the ledger\n)?\Z")
        if kind == "keep":
            self.assertEqual(result.stdout.splitlines()[-1], "keep receipt: tasks=1 reason=never-delegated route_by=table")
        else:
            self.assertRegex(result.stdout, r"^d\d{8}-\d{6}-[0-9a-f]{4}\n$")
        return result.stdout

    def test_handoff_before_worktree_creation_binds_the_receipt_to_that_checkout(self):
        def git(*args):
            result = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True,
                                    env=self.env, check=True, timeout=5)
            return result.stdout.strip()

        def script(name, *args):
            folder = ROOT / "skills/delegate/scripts"
            setup = f"sys.path.insert(0, {str(folder)!r})"
            return subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=setup), str(self.home),
                                   str(folder / name), *args], cwd=self.repo, capture_output=True, text=True,
                                  env={**self.env, "ORCHESTRATION_LEDGER": str(ledger), "FNL_WORKTREE_CLEAN": "manual"},
                                  timeout=5)

        git("init", "-q")
        git("-c", "user.name=Synthetic Author", "-c", "user.email=author@example.com",
            "-c", "core.hooksPath=/dev/null", "commit", "--allow-empty", "-qm", "Create fixture")
        head = git("rev-parse", "HEAD")
        ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        criteria = self.home / "criteria.json"
        criteria.write_text("[]")
        for parent_exists in (True, False):
            with self.subTest(parent_exists=parent_exists):
                branch = "existing-parent" if parent_exists else "missing-parent"
                target = (self.home if parent_exists else self.home / "missing") / branch
                event = self.bash(shlex.join(["git", "worktree", "add", "-b", branch, str(target)]))
                if parent_exists:
                    denial = self.run_hook(event)
                    self.assert_deny(denial)
                    self.assertIn("ledger.py start --kind implement --branch <name> --checkout <path>", denial)
                dispatch = self.run_writer("implement", extra=["--branch", branch, "--checkout", str(target)]).strip()
                start = json.loads(ledger.read_text().splitlines()[-1])
                self.assertIsNone(start["checkout_instance"])
                self.assertIsNone(start["head0"])
                if parent_exists:
                    self.assertEqual(start["checkout_id"], hashlib.sha256(os.fsencode(target.resolve())).hexdigest())
                    self.assertEqual(self.run_hook(event), "")
                target.parent.mkdir(exist_ok=True)
                git("worktree", "add", "-b", branch, str(target))

                def receipt(checkout):
                    result = script("record.py", "verify", "--id", dispatch, "--head", head, "--tests", "passed",
                                    "--mechanical", "passed", "--criteria-file", str(criteria),
                                    "--checkout", str(checkout))
                    self.assertEqual(result.returncode, 0, result.stderr)

                def finish(checkout=target):
                    return script("ledger.py", "finish", dispatch, "--outcome", "accepted", "--head", head,
                                  "--checkout", str(checkout))

                receipt(self.repo)
                for checkout in (target, self.repo):
                    rejected = finish(checkout)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn("passing verify receipt", rejected.stderr)
                receipt(target)
                result = finish()
                if parent_exists:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    final = json.loads(ledger.read_text().splitlines()[-1])
                    self.assertEqual((final["outcome"], final["verified_head"]), ("accepted", head))
                else:
                    self.assertIsNone(start["checkout_id"])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("passing verify receipt", result.stderr)

    def test_review_dispatch_writes_no_decision(self):
        self.run_writer("review")
        self.assertFalse(self.state.exists())
        self.assert_deny(self.run_hook())

    def test_writer_failures_preserve_output_and_exit(self):
        setup = 'import auto_gate\ndef fail(*a): raise PermissionError()\nauto_gate.write_decision = fail'
        self.run_writer("keep", setup)
        self.run_writer("implement", setup)
        self.assertFalse(self.state.exists())

    def test_keep_route_still_prints_when_gate_state_write_fails(self):
        self.routed_config("claude")
        self.seed(json.dumps({"decision": "handoff", "decided": datetime.now(timezone.utc).isoformat()}))
        saved = self.state.read_bytes()
        setup = 'import auto_gate\ndef fail(*a, **k): raise PermissionError()\nauto_gate.write_state = fail'
        output = self.run_writer("keep", setup, extra=["--branch", "x"])
        self.assertTrue(output.startswith("keep route: "), output)
        self.assertEqual(self.state.read_bytes(), saved)
        self.assert_deny(self.run_hook())
        self.assert_deny(self.run_hook())

    def test_writers_only_write_when_gate_enabled(self):
        for config, env in (("## Delegation mode\nauto\n", {}),
                            ("## Delegation mode\nmanual\n## Auto gate\non\n", {}),
                            ("## Delegation mode\nauto\n## Auto gate\non\n", {"FNL_AUTO_GATE": "off"})):
            self.config.write_text(config)
            self.env.update(env)
            self.run_writer("keep")
            self.run_writer("implement")
            self.assertFalse(self.state.exists())


class HostRoleGateTest(unittest.TestCase):
    """Exercise the standalone hook against real Git checkouts and synthetic host settings."""

    # select-tests: reads scripts/auto_gate_bash.py
    # select-tests: reads scripts/host_write_policy.py
    # select-tests: reads scripts/shell_writes.py
    # select-tests: reads docs/specs/host-role-gate.md
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.repo = self.home / "main-fixture"
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "CLAUDE_PLUGIN_ROOT": str(ROOT)}
        self.config = self.home / ".finolabs/vibecode/host.md"
        self.config.parent.mkdir(parents=True)
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.state = self.home / ".finolabs/vibecode/state/host-role-gate"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "fixture-main")
        (self.repo / ".gitignore").write_text("ignored/\nAGENTS.override.md\n")
        (self.repo / "tracked.txt").write_text("original\n")
        (self.repo / "existing.csv").write_text("x,y\n")
        (self.repo / "documents").mkdir()
        (self.repo / "documents/README.txt").write_text("Fixture delivery folder\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial fixture")
        self.worktree = self.home / "linked-fixture"
        self.git("worktree", "add", "-qb", "fixture-linked", str(self.worktree))

    def git(self, *args, cwd=None):
        proc = subprocess.run(
            ["/usr/bin/git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
             "-c", "core.hooksPath=/dev/null", *args],
            cwd=cwd or self.repo, env=self.env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(proc.returncode, 0, (args, proc.stderr, proc.stdout))
        return proc.stdout.strip()

    def argv(self, script, setup=""):
        bootstrap = f"sys.path.insert(0, {str(script.parent)!r})\n" + setup
        return [sys.executable, "-I", "-c", BOOT.format(setup=bootstrap), str(self.home), str(script)]

    def run_script(self, name, *args, cwd=None, setup=""):
        script = ROOT / "skills/delegate/scripts" / name
        return subprocess.run([*self.argv(script, setup), *args], cwd=cwd or self.repo,
                              env=self.env, capture_output=True, text=True, timeout=8)

    def payload(self, tool, data, *, cwd=None, kind="PreToolUse", turn="fixture-turn-1", ident="fixture-call", **values):
        return json.dumps({"hook_event_name": kind, "tool_name": tool, "cwd": str(cwd or self.repo),
                           "tool_input": data, "session_id": "fixture-session", "prompt_id": turn,
                           "tool_use_id": ident, **values})

    def hook(self, payload, setup="", script=None):
        proc = subprocess.run(self.argv(script or getattr(self, 'hook_path', HOOK), setup), input=payload, env=self.env,
                              capture_output=True, text=True, timeout=5)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        return json.loads(proc.stdout)["hookSpecificOutput"] if proc.stdout else {}

    def file(self, path, *, tool="Write", data=None, **options):
        return self.hook(self.file_event(path, tool=tool, data=data, **options))

    def file_event(self, path, *, tool="Write", data=None, **options):
        field = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return self.payload(tool, {field: str(path), **(data or {})}, **options)

    def complete_file(self, path, *, response=None, **options):
        self.assertEqual(self.file(path, **options), {})
        self.assertEqual(self.file(path, kind="PostToolUse", tool_response=response, **options), {})

    def bash(self, command, *, setup="", **options):
        return self.hook(self.payload("Bash", {"command": command}, **options), setup)

    def execute_bash(self, command, *, cwd=None):
        return subprocess.run(["/bin/bash", "-c", command], cwd=cwd or self.repo, env=self.env,
                              capture_output=True, text=True, timeout=5, check=True)

    def prompt(self, text, *, turn="fixture-turn-1"):
        self.assertEqual(self.hook(self.payload(None, {}, kind="UserPromptSubmit", turn=turn, prompt=text)), {})

    def deny(self, output):
        self.assertEqual(output.get("permissionDecision"), "deny", output)
        return output["permissionDecisionReason"]

    def test_path_policy_all_file_tools_and_bash_in_main_and_worktree(self):
        allowed = (".finolabs/anything.json", "packages/docs/specs/overview.md", ".specify/memory/architecture.md",
                   "notes/adr/0001.md", "decisions/design.md", "docs/context/terms.md", "docs/CONTEXT.md",
                   "ignored/draft.py", "README.md", "CHANGELOG.md", "docs/file.md", "specs/plan.md", "specs/tasks.md",
                   "specs/research.md", "specs/data-model.md", "specs/quickstart.md", "specs/contracts/tracked.md",
                   "specs/CLAUDE.md", ".finolabs/AGENTS.md", "ignored/AGENTS.override.md",
                   ".finolabs/agents/example.md", "ignored/rules/example.md")
        denied = ("src/module.py", "docs/entry.mdx", "specs/ui.html", "samples/voice.wav", "samples/video.mp4",
                  "data/new.csv", "specs/rules/extra.md", "specs/SKILL.md", "skills/example/scripts/run.py")
        for root in (self.repo, self.worktree):
            for index, name in enumerate((*allowed, *denied)):
                target = root / name
                tool = ("Write", "Edit", "MultiEdit", "NotebookEdit")[index % 4]
                with self.subTest(checkout=root.name, name=name, tool=tool):
                    file_result = self.file(target, tool=tool, cwd=self.repo)
                    shell_result = self.bash("printf example > " + shlex.quote(str(target)), cwd=self.repo,
                                             ident=f"{root.name}-{index}")
                    if name in allowed:
                        self.assertEqual(file_result, {})
                        self.assertEqual(shell_result, {})
                    else:
                        self.deny(file_result)
                        self.deny(shell_result)
            self.deny(self.bash("git -C " + shlex.quote(str(root)) + " apply sample.patch"))
        self.assertEqual(self.file(self.home / "outside.py"), {})

    def markdown_count(self, turn="fixture-turn-1"):
        token = hashlib.sha256(("fixture-session\0" + turn).encode()).hexdigest()
        path = self.state / f"turn-{token}.json"
        return json.loads(path.read_text()).get("markdown_chars", 0) if path.exists() else 0

    def test_markdown_turn_counts_new_text_and_allows_the_crossing_call(self):
        existing = self.repo / "existing.md"
        existing.write_text("original")
        self.complete_file(self.repo / "draft.md", data={"content": "é" * 4000})
        self.complete_file(existing, tool="Edit",
                           data={"old_string": "original" * 1000, "new_string": "a" * 4000})
        self.complete_file(self.repo / "specs/plan.md", tool="MultiEdit",
                           data={"edits": [{"new_string": "b" * 2000}, {"new_string": "c" * 1999}]})
        self.assertEqual(self.markdown_count(), 11999)
        last = self.repo / "specs/tasks.md"
        self.complete_file(last, data={"content": "ok"})
        self.assertEqual(self.markdown_count(), 12001)
        reason = self.deny(self.file(last, data={"content": "more"}))
        self.assertIn("written text", reason)
        self.assertIn("ledger.py start --kind implement", reason)
        self.assertIn("/delegate host", reason)
        self.assertEqual(self.deny(self.bash("printf more >> specs/tasks.md")), reason)
        for name in ("CLAUDE.md", "AGENTS.md", "work/agents/CLAUDE.md", "work/rules/AGENTS.md",
                     "specs/spec.md", "work/decisions/record.md", ".finolabs/brief.md"):
            with self.subTest(name=name):
                self.complete_file(self.repo / name, data={"content": "a" * 12000})
                self.assertEqual(self.bash("printf allowed > " + name, ident=name), {})
        self.assertEqual(self.markdown_count(), 12001)
        self.complete_file(last, data={"content": "next"}, turn="fresh")
        self.assertEqual(self.markdown_count("fresh"), 4)

    def test_contract_markdown_uses_turn_budget_in_any_case(self):
        for folder in ("contracts", "Contracts", "CONTRACTS"):
            path = f"specs/x/{folder}/y.md"
            with self.subTest(folder=folder):
                self.complete_file(self.repo / path, data={"content": "a" * 12000}, turn=folder)
                self.assertEqual(self.markdown_count(folder), 12000)
                reason = self.deny(self.file(self.repo / path, data={"content": "more"}, turn=folder))
                self.assertEqual(self.deny(self.bash("printf more >> " + path, turn=folder)), reason)

    def test_markdown_crossing_write_can_exceed_the_shell_input_bound(self):
        path = self.repo / "long.md"
        data = {"content": "a" * 70_000}
        self.complete_file(path, data=data)
        self.assertEqual(self.markdown_count(), 70_000)
        self.assertIn("12,000 Markdown characters", self.deny(self.file(path, data=data)))

    def test_large_file_completion_counts_up_to_four_mib(self):
        path = self.repo / "draft.md"
        data = {"old_string": "match", "new_string": "y" * 6000, "replace_all": True}
        for size, expected in ((4 * 1024 * 1024, 0), (600 * 1024, 12000)):
            with self.subTest(size=size):
                original = "match and match" + "x" * size
                path.write_text(original)
                self.assertEqual(self.file(path, tool="Edit", data=data), {})
                path.write_text(original.replace("match", data["new_string"]))
                response = {"oldString": "match", "originalFile": original}
                self.assertEqual(self.file(path, tool="Edit", data=data, kind="PostToolUse",
                                           tool_response=response), {})
                self.assertEqual(self.markdown_count(), expected)
        self.assertIn("12,000 Markdown characters", self.deny(self.file(path)))
        self.assertEqual(self.file(path, data={"content": "x" * (600 * 1024)}), {})

    def test_file_call_without_tool_use_id_counts_once(self):
        path = self.repo / "draft.md"
        for kind in ("PreToolUse", "PostToolUse", "PostToolUse"):
            event = json.loads(self.file_event(path, kind=kind, data={"content": "x" * 12000}))
            del event["tool_use_id"]
            self.assertEqual(self.hook(json.dumps(event)), {})
        self.assertEqual(self.markdown_count(), 12000)
        self.assertIn("12,000 Markdown characters", self.deny(self.file(path)))

    def test_new_skill_rule_and_agent_markdown_are_held_but_existing_files_count(self):
        held = ("skills/example/SKILL.md", "specs/rules/x.md", ".clinerules/x.md",
                "nested/.github/instructions/x.instructions.md", ".github/agents/x.md", ".cursor/rules/x.md")
        ordinary = (".claude/commands/x.md", ".github/prompts/x.prompt.md")
        for name in (*held, *ordinary):
            with self.subTest(name=name):
                path = self.repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                command = "printf xyz >> " + name
                if name in held:
                    self.deny(self.file(path, data={"content": "abc"}))
                    self.deny(self.bash(command, ident=name))
                    path.write_text("original")
                self.complete_file(path, data={"content": "abc"})
                self.assertEqual(self.bash(command, ident=name), {})
                self.execute_bash(command)
                self.assertEqual(self.bash(command, ident=name, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 6 * (len(held) + len(ordinary)))

    def test_failed_and_unexecuted_file_calls_do_not_charge_the_turn(self):
        path = self.repo / "draft.md"
        failed = {"tool": "Edit", "data": {"old_string": "x", "new_string": "y" * 7000}, "ident": "failed"}
        abandoned = {"data": {"content": "z" * 7000}, "ident": "abandoned"}
        self.assertEqual(self.file(path, **failed), {})
        self.assertEqual(self.file(path, kind="PostToolUseFailure", **failed), {})
        self.assertEqual(self.file(path, **abandoned), {})
        self.assertFalse(path.exists())
        self.assertEqual(self.markdown_count(), 0)
        self.complete_file(path, data={"content": "a" * 7000}, ident="successful")
        self.assertEqual(self.markdown_count(), 7000)
        self.assertEqual(self.file(path, kind="PostToolUse", data={"content": "a" * 7000}, ident="successful"), {})
        self.assertEqual(self.markdown_count(), 7000)

    def test_replace_all_counts_every_replacement_from_the_edit_result(self):
        path = self.repo / "draft.md"
        original = "match and match and match"
        path.write_text(original)
        data = {"old_string": "match", "new_string": "é" * 4000, "replace_all": True}
        self.assertEqual(self.file(path, tool="Edit", data=data), {})
        path.write_text(original.replace("match", data["new_string"]))
        response = {"filePath": str(path), "oldString": "match", "originalFile": original, "replaceAll": True}
        self.assertEqual(self.file(path, tool="Edit", data=data, kind="PostToolUse", tool_response=response), {})
        self.assertEqual(self.markdown_count(), 12000)
        self.assertIn("12,000 Markdown characters", self.deny(self.file(path, data={"content": "blocked"})))

    def test_bash_charges_growth_once_for_literal_and_opaque_writes(self):
        existing = self.repo / "clean.md"
        existing.write_text("old")
        self.git("add", "clean.md")
        self.git("commit", "-qm", "Track existing Markdown")
        command = "fixture-script"
        self.assertEqual(self.bash(command), {})
        existing.write_text("old plus")
        (self.repo / "draft.md").write_text("new")
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 8)
        shrink = "printf a > draft.md"
        self.assertEqual(self.bash(shrink), {})
        self.execute_bash(shrink)
        self.assertEqual(self.bash(shrink, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 8)
        partial = "printf xy >> draft.md"
        self.assertEqual(self.bash(partial), {})
        self.execute_bash(partial)
        self.assertEqual(self.bash(partial, kind="PostToolUseFailure"), {})
        self.assertEqual(self.markdown_count(), 10)
        self.complete_file(existing, data={"content": "x" * 11989})
        command = "printf left >> clean.md && printf right > other.md"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 12008)
        reason = self.deny(self.bash("printf blocked >> clean.md"))
        opaque = "fixture-script"
        self.assertEqual(self.bash(opaque), {})
        existing.write_text("A write with no literal target")
        self.assertEqual(self.bash(opaque, kind="PostToolUse")["additionalContext"], reason)
        self.assertEqual(self.bash("printf allowed > AGENTS.md"), {})
        self.assertEqual(self.deny(self.bash("printf blocked >> clean.md")), reason)
        self.assertEqual(self.markdown_count(), 12008)

    def test_host_and_subagent_share_the_turns_markdown_allowance(self):
        agent = {"agent_id": "fixture-agent"}
        doc = self.repo / "shared.md"
        self.complete_file(doc, data={"content": "x" * 6000}, **agent)
        command = "printf text > shared.md"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 6004)
        command = "fixture-script"
        self.assertEqual(self.bash(command, **agent), {})
        doc.write_text("textmore")
        self.assertEqual(self.bash(command, kind="PostToolUse", **agent), {})
        self.assertEqual(self.markdown_count(), 6008)
        self.complete_file(doc, data={"content": "y" * 5992})
        self.assertEqual(self.markdown_count(), 12000)
        reason = self.deny(self.bash("printf more >> shared.md", **agent))
        self.assertIn("12,000 Markdown characters", reason)
        self.assertIn("12,000 Markdown characters", self.deny(self.file(doc, data={"content": "blocked"})))

    def test_dispatched_subagent_markdown_is_unlimited_and_does_not_charge_host(self):
        agent = {"agent_id": "fixture-agent"}
        self.historical_subagent_handoff()
        path = self.repo / "shared.md"
        command = "printf more >> shared.md"
        opaque = "fixture-script"
        for host_count in (0, 12000):
            with self.subTest(host_count=host_count):
                self.complete_file(path, data={"content": "x" * 12000}, **agent)
                self.assertEqual(self.bash(command, **agent), {})
                self.execute_bash(command)
                self.assertEqual(self.bash(command, kind="PostToolUse", **agent), {})
                self.assertEqual(self.bash(opaque, **agent), {})
                path.write_text(path.read_text() + "opaque")
                self.assertEqual(self.bash(opaque, kind="PostToolUse", **agent), {})
                self.assertEqual(self.markdown_count(), host_count)
                if not host_count:
                    self.complete_file(path, data={"content": "y" * 12000})
        for options in ({}, agent):
            self.assertIn("12,000 Markdown characters", self.deny(self.file(self.worktree / path.name, **options)))
        self.assertIn("12,000 Markdown characters", self.deny(self.file(path)))

    def test_moving_git_and_counted_markdown_run_in_separate_calls(self):
        (self.repo / "a.md").write_text("tracked")
        self.git("add", "a.md")
        self.git("commit", "-qm", "Track fixture document")
        for mover, target in (("git stash -q", "a.md"), ("git mv a.md b.md", "b.md")):
            with self.subTest(mover=mover):
                write = f"printf more >> {target}"
                self.assertIn("moving Git command in its own Bash call", self.deny(self.bash(f"{mover} && {write}")))
                self.assertEqual(self.bash(mover), {})
                if mover.startswith("git mv"):
                    self.execute_bash(mover)
                self.assertEqual(self.bash(write), {})
                self.execute_bash(write)
                self.assertEqual(self.bash(write, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 8)

    def test_plain_markdown_copy_and_move_do_not_charge_the_turn(self):
        path = self.repo / "original.md"
        path.write_text("x" * 13000)
        self.git("add", path.name)
        self.git("commit", "-qm", "Track fixture document")
        for command in ("cp original.md copied.md", "mv copied.md moved.md"):
            self.assertEqual(self.bash(command), {})
            self.execute_bash(command)
            self.assertEqual(self.bash(command, kind="PostToolUse"), {})
            self.assertEqual(self.markdown_count(), 0)
        self.complete_file(path, data={"content": "y" * 12000})
        (self.worktree / "SKILL.md").write_text("x" * 13000)
        instruction = shlex.quote(str(self.worktree / "SKILL.md"))
        for command in ("cp moved.md after-limit.md", "mv after-limit.md renamed.md",
                        f"cp {instruction} instruction-copy.md"):
            self.assertEqual(self.bash(command), {})
            self.execute_bash(command)
            self.assertEqual(self.bash(command, kind="PostToolUse"), {})
            self.assertEqual(self.markdown_count(), 12000)
        self.deny(self.bash("cp moved.md SKILL.md"))
        self.deny(self.bash("printf text >> moved.md"))

    def test_markdown_transfers_from_uncounted_sources_charge_destination_growth(self):
        sources = (self.repo / ".finolabs/notes.md", self.repo / "specs/notes.md",
                   self.repo / "ignored/notes.md", self.repo / "ignored/SKILL.md", self.home / "outside.md")
        for index, source in enumerate(sources):
            source.parent.mkdir(parents=True, exist_ok=True)
            for verb in ("cp", "mv"):
                with self.subTest(source=source.name, directory=source.parent.name, verb=verb):
                    turn = f"{index}-{verb}"
                    dest = self.repo / f"{turn}.md"
                    dest.write_text("old")
                    source.write_text("x" * 13)
                    self.complete_file(self.repo / "draft.md", turn=turn, data={"content": "y" * 11995})
                    command = f"{verb} {shlex.quote(str(source))} {dest.name}"
                    self.assertEqual(self.bash(command, turn=turn), {})
                    self.execute_bash(command)
                    self.assertEqual(self.bash(command, turn=turn, kind="PostToolUse"), {})
                    self.assertEqual(self.markdown_count(turn), 12005)
                    source.write_text("z" * 14)
                    denied = f"{verb} {shlex.quote(str(source))} {turn}-blocked.md"
                    self.assertIn("12,000 Markdown characters", self.deny(self.bash(denied, turn=turn)))
                    self.assertEqual(self.markdown_count(turn), 12005)

    def test_uncounted_transfer_past_limit_with_exception_or_subagent_handoff(self):
        self.complete_file(self.repo / "draft.md", data={"content": "x" * 12000})
        (self.home / "outside.md").write_text("outside")
        source = shlex.quote(str(self.home / "outside.md"))
        self.prompt("/delegate host update the fixture")
        command = f"cp {source} host-copy.md"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 12007)

        self.historical_subagent_handoff()
        agent = {"agent_id": "fixture-agent"}
        command = f"mv {source} agent-move.md"
        self.assertEqual(self.bash(command, **agent), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse", **agent), {})
        self.assertEqual(self.markdown_count(), 12007)

    def test_parallel_literal_bash_calls_account_for_their_own_targets(self):
        left = "printf left > left.md"
        right = "printf right > right.md"
        self.complete_file(self.repo / "draft.md", data={"content": "a" * 11996})
        # Both Bash calls start before the first completion takes the turn to the limit.
        for ident, command in (("left", left), ("right", right)):
            self.assertEqual(self.bash(command, ident=ident), {})
        for command in (left, right):
            self.execute_bash(command)
        for ident, command in (("left", left), ("right", right)):
            self.assertEqual(self.bash(command, ident=ident, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 12005)

    def test_literal_shell_writes_and_spec_redirect_use_the_shipped_reader(self):
        source = self.repo / "src/module.py"
        source.parent.mkdir()
        source.write_text("assert True\n")
        heredoc = ("python3 - <<'PY'\nfrom pathlib import Path\n"
                   "path = Path('src/module.py')\ntext = path.read_text()\n"
                   "assert 'True' in text\npath.write_text(text.replace('True', 'False'))\nPY\n")
        for command in (heredoc, "sed -i.bak 's/True/False/' src/module.py", "git apply example.patch",
                        "git apply --cached example.patch", "git apply --stat --apply example.patch"):
            with self.subTest(command=command):
                self.assertTrue(self.deny(self.bash(command)).startswith("Host role:"))
                self.assertEqual(source.read_text(), "assert True\n")

        spec = self.repo / "specs/spec.md"
        spec.parent.mkdir()
        command = "cat > specs/spec.md <<'MD'\n# Example spec\nMD\n"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(spec.read_text(), "# Example spec\n")

    def test_git_setup_apply_can_commit_the_previewed_ignore_removal_in_a_linked_checkout(self):
        ignore = self.worktree / '.gitignore'
        ignore.write_text('specs/\n')
        self.git('commit', '-qam', 'Hide fixture specs', cwd=self.worktree)
        self.git('config', '--local', 'user.name', 'Fixture', cwd=self.worktree)
        self.git('config', '--local', 'user.email', 'fixture@example.com', cwd=self.worktree)
        specs = self.worktree / 'specs'
        specs.mkdir()
        (specs / 'plan.md').write_text('Fixture plan\n')
        (specs / 'source.py').write_text('# Fixture source\n')
        self.complete_file(self.worktree / 'draft.md', data={'content': 'x' * 12000})
        self.assertEqual(self.markdown_count(), 12000)
        script = self.git_setup_fixture()

        def run(*args):
            return subprocess.run([*self.argv(script), *args], cwd=self.worktree, env=self.env,
                                  capture_output=True, text=True, check=True, timeout=10).stdout

        choices = ('--only', 'ignore:1')
        digest = next(line.split()[1] for line in run('preview', *choices).splitlines() if line.startswith('Digest: '))
        args = ('apply', *choices, '--yes', '--digest', digest)
        command = shlex.join(['python3', '-I', str(script), *args])
        self.assertEqual(self.bash(command, cwd=self.worktree), {})
        self.assertIn('Git: applied.', run(*args))
        self.assertEqual(self.bash(command, cwd=self.worktree, kind='PostToolUse'), {})
        self.assertEqual(self.markdown_count(), 12000)
        self.assertEqual(ignore.read_text(), '')
        self.assertEqual(self.git('log', '-1', '--format=%s', cwd=self.worktree), 'Unignore shared project files')
        self.deny(self.bash('printf change > .gitignore', cwd=self.worktree))

    def git_setup_fixture(self):
        # The gate also observes checkouts named by Bash operands. Keep the plugin outside any checkout.
        plugin = self.home / 'fixture-plugin'
        for relative in ('scripts', 'skills/setup/scripts'):
            (plugin / relative).mkdir(parents=True)
            for source in (ROOT / relative).glob('*.py'):
                shutil.copyfile(source, plugin / relative / source.name)
        self.hook_path = plugin / 'scripts/auto_gate_hook.py'
        self.env['CLAUDE_PLUGIN_ROOT'] = str(plugin)
        return plugin / 'skills/setup/scripts/git_setup.py'

    def test_other_host_commands_cannot_write_gitignore_even_when_it_is_ignored(self):
        script = self.git_setup_fixture()
        self.git('rm', '-q', '.gitignore')
        self.git('commit', '-qm', 'Remove fixture ignore')
        (self.repo / '.git/info/exclude').write_text('.gitignore\n')
        ignore = self.repo / '.gitignore'
        ignore.write_text('# existing\n')
        self.deny(self.file(ignore))
        self.deny(self.bash('printf change > .gitignore'))
        outsider = self.home / script.name
        outsider.symlink_to(script)
        tail = ' apply --yes --digest ' + '0' * 64
        real = 'python3 -I ' + shlex.quote(str(script))
        for index, command in enumerate(('python3 -I ' + shlex.quote(str(outsider)) + tail,
                                         real + tail.replace('apply', 'preview'), real + tail + '; fixture-noop')):
            options = {'turn': f'fixture-turn-{index}', 'ident': f'unapproved-{index}'}
            self.prompt('Check ignore behavior', turn=options['turn'])
            self.assertEqual(self.bash(command, **options), {})
            ignore.write_text(f'# observed change {index}\n')
            result = self.bash(command, kind='PostToolUse', **options)
            self.assertIn('Bash changed a file', result['additionalContext'])

    def test_minor_edit_shares_two_calls_across_tools_and_is_turn_scoped(self):
        first = self.repo / "existing.csv"
        second = self.repo / "another.docx"
        second.touch()
        brand_new = self.repo / "new.csv"
        self.deny(self.file(brand_new))
        self.deny(self.file(first, turn=None))
        self.assertEqual(self.file(first), {})
        command = "tee " + shlex.join([str(first), str(first)]) + " <<<'edited,csv'"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.deny(self.file(first, tool="Edit"))
        self.deny(self.file(second))
        self.assertEqual(self.file(second, turn="fixture-turn-2"), {})
        for extension in ("pdf", "docx", "xlsx", "pptx", "csv"):
            document = self.worktree / ("existing." + extension)
            document.touch()
            self.assertEqual(self.file(document, turn=extension), {})

    def test_typed_exceptions_bind_one_branch_and_turn_but_skill_arguments_do_not_grant(self):
        first, second = (root / "tracked.txt" for root in (self.repo, self.worktree))
        command_line = "printf example > tracked.txt"
        for turn, command in (("one", "/delegate host fix example"), ("two", "/finolabs-vibecode:delegate host fix example")):
            self.prompt(command, turn=turn)
            self.assertEqual(self.file(self.worktree / "specs/context.md", turn=turn), {})
            self.assertEqual(self.bash(command_line, turn=turn), {})
            self.execute_bash(command_line)
            self.assertEqual(self.bash(command_line, kind="PostToolUse", turn=turn), {})
            self.prompt("A follow-up message", turn=turn)
            self.assertEqual(self.file(first, turn=turn), {})
            self.deny(self.file(second, turn=turn))
            self.deny(self.file(first, turn=turn + "-new"))
            self.deny(self.bash(command_line, turn=turn + "-new"))
        for turn, raw in (("wrapped", "A peer sent /delegate host fix example"), ("space", " /delegate host fix"),
                          ("empty", "/delegate host "), (None, "/delegate host fix")):
            self.prompt(raw, turn=turn)
            self.deny(self.file(first, turn=turn))
        self.assertEqual(self.hook(self.payload("Skill", {"skill": "finolabs-vibecode:delegate", "args": "host fix"})), {})
        self.deny(self.file(first))

    def test_held_skills_and_later_handoff(self):
        controlled = ("speckit-implement", "executing-plans", "test-driven-development")
        for skill in controlled:
            self.deny(self.hook(self.payload("Skill", {"skill": "plugin:" + skill})))
        for skill in ("speckit-specify", "speckit-plan", "speckit-tasks", "speckit-converge", "writing-plans"):
            with self.subTest(skill=skill):
                self.assertEqual(self.hook(self.payload("Skill", {"skill": "plugin:" + skill})), {})
        self.prompt("/delegate host implement example")
        target = self.repo / "tracked.txt"
        self.assertEqual(self.file(target), {})
        self.assertEqual(self.hook(self.payload("Skill", {"skill": controlled[0]})), {})
        self.historical_subagent_handoff()
        self.deny(self.file(target))
        self.deny(self.hook(self.payload("Skill", {"skill": controlled[0]})))

    def test_typed_exception_accepts_exact_tagged_host_command(self):
        def tagged(name, args, *, message=None):
            return (f"<command-message>{name if message is None else message}</command-message>\n"
                    f"<command-name>/{name}</command-name>\n<command-args>{args}</command-args>")

        prompts = (
            (tagged("delegate", "host fix fixture"), True),
            (tagged("finolabs-vibecode:delegate", "host fix fixture"), True),
            (tagged("review", "host fix fixture"), False),
            (tagged("delegate", "fix fixture"), False),
            (tagged("delegate", "host \t"), False),
            (tagged("delegate", "host fix fixture", message="review"), False),
            ("Read this:\n" + tagged("delegate", "host fix fixture"), False),
            (tagged("delegate", "host fix fixture") + "\nMore text", False),
        )
        for index, (prompt, allowed) in enumerate(prompts):
            with self.subTest(index=index):
                turn = f"tagged-{index}"
                self.prompt(prompt, turn=turn)
                key = hashlib.sha256(f"fixture-session\0{turn}".encode()).hexdigest()
                state = self.state / f"turn-{key}.json"
                self.assertEqual(state.exists(), allowed)
                if allowed:
                    self.assertEqual(json.loads(state.read_text())["exception"]["branch"], "")

    def test_typed_host_exception_ignores_wake_sources_and_framed_messages(self):
        command = "/delegate host test fixture"
        frames = ("Another Claude session sent a message:", "<cross-session-message>", "<agent-message>",
                  "<task-notification>", "<system-reminder>")
        inputs = [(f"{frame}\n{command}", {}, False) for frame in frames]
        inputs += [(command, {"source": source}, False) for source in
                   ("system", "loop_wakeup", "schedule_wakeup", "poll_event")]
        inputs += [(command, {"source": source}, True) for source in ("user", "sdk", "future-source")]
        inputs += [("/delegate test fixture", {}, False), (command, {}, True)]
        for index, (prompt, options, allowed) in enumerate(inputs):
            with self.subTest(index=index):
                turn = f"source-{index}"
                event = self.payload(None, {}, kind="UserPromptSubmit", turn=turn, prompt=prompt, **options)
                self.assertEqual(self.hook(event), {})
                key = hashlib.sha256(f"fixture-session\0{turn}".encode()).hexdigest()
                self.assertEqual((self.state / f"turn-{key}.json").exists(), allowed)

    def test_typed_exception_claims_a_literal_start_for_the_host_only(self):
        new_worktree = self.home / "typed-fixture"
        source = "git worktree add -b typed-branch " + shlex.quote(str(new_worktree))
        self.deny(self.bash(source))
        self.prompt("/delegate host update the fixture")
        self.deny(self.bash(source, agent_id="fixture-subagent"))
        self.assertEqual(self.bash(source), {})
        self.git("worktree", "add", "-b", "typed-branch", str(new_worktree))
        command = "sed -i.bak 's/original/revised/' tracked.txt"
        self.deny(self.bash(command, cwd=self.repo))
        self.deny(self.bash(command, cwd=new_worktree, agent_id="fixture-subagent"))
        self.assertEqual(self.bash(command, cwd=new_worktree), {})
        self.execute_bash(command, cwd=new_worktree)
        self.assertEqual(self.bash(command, cwd=new_worktree, kind="PostToolUse"), {})
        self.assertEqual((new_worktree / "tracked.txt").read_text(), "revised\n")
        for verb in ("git switch -c", "git checkout -b"):
            with self.subTest(verb=verb):
                self.deny(self.bash(f"{verb} other-branch"))
                self.prompt("/delegate host switch the fixture", turn=verb)
                self.assertEqual(self.bash(f"{verb} other-branch", turn=verb), {})

    def test_typed_exception_can_retry_a_failed_start_and_then_covers_one_branch(self):
        self.prompt("/delegate host update the fixture")
        failed = "git switch -c missing-branch no-such-start-point"
        retry = "git switch -c working-branch"
        self.assertEqual(self.bash(failed, ident="first-start"), {})
        self.deny(self.bash(retry, ident="second-start"))
        self.assertEqual(self.bash(failed, ident="wrong-call", kind="PostToolUseFailure"), {})
        self.deny(self.bash(retry, ident="second-start"))
        with self.assertRaises(AssertionError):
            self.git("switch", "-c", "missing-branch", "no-such-start-point")

        self.assertEqual(self.bash(failed, ident="first-start", kind="PostToolUseFailure"), {})
        self.assertEqual(self.bash(retry, ident="second-start"), {})
        self.git("switch", "-c", "working-branch")
        self.assertEqual(self.bash(retry, ident="second-start", kind="PostToolUse"), {})
        self.assertEqual(self.file(self.repo / "tracked.txt"), {})
        self.deny(self.file(self.worktree / "tracked.txt"))
        self.deny(self.bash("git switch -c third-branch"))
        self.deny(self.file(self.repo / "tracked.txt", turn="different-turn"))
        self.git("switch", "fixture-main")
        self.git("branch", "-D", "working-branch")
        self.deny(self.bash("git switch -c third-branch"))

    def test_typed_exception_stays_bound_when_the_start_call_renames_the_branch(self):
        self.prompt("/delegate host update the fixture")
        command = (
            "git switch -c started && "
            "git -c user.name=Fixture -c user.email=noreply@example.com "
            "-c core.hooksPath=/dev/null commit --allow-empty -qm 'Fixture change' && "
            "git branch -m started kept"
        )
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.git("branch", "--show-current"), "kept")
        self.assertEqual(self.git("branch", "--list", "started"), "")
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.deny(self.bash("git switch -c second-branch"))

    def test_typed_exception_binds_before_a_start_call_can_change_refs(self):
        commands = [
            *(f"git branch {flag} fixture-branch" for flag in
              ("-m", "-M", "-c", "-C", "-d", "-D", "-qm",
               "--move", "--copy", "--delete", "--force --copy")),
            "git -C . update-ref -d refs/heads/fixture-branch",
            "command git symbolic-ref HEAD refs/heads/fixture-branch",
        ]
        for index, companion in enumerate(commands):
            with self.subTest(companion=companion):
                turn = f"ref-change-{index}"
                self.prompt("/delegate host update the fixture", turn=turn)
                command = f"git switch -c fixture-branch && {companion}"
                self.assertEqual(self.bash(command, turn=turn), {})
                token = hashlib.sha256(f"fixture-session\0{turn}".encode()).hexdigest()
                exception = json.loads((self.state / f"turn-{token}.json").read_text())["exception"]
                self.assertTrue(exception["branch"])
                self.assertNotIn("start", exception)

    def test_typed_exception_requires_separate_calls_for_branch_start_and_held_write(self):
        start = "git switch -c fixture-new"
        write = "printf x > LICENSE"
        self.prompt("/delegate host update the fixture")
        key = hashlib.sha256(b"fixture-session\0fixture-turn-1").hexdigest()
        state = self.state / f"turn-{key}.json"
        before = state.read_bytes()

        self.assertEqual(self.deny(self.bash(f"{start} && {write}")),
                         "Host role: Start the branch in its own Bash call, then write the file in the next call.")
        self.assertEqual(state.read_bytes(), before)

        self.assertEqual(self.bash(start), {})
        self.execute_bash(start)
        self.assertEqual(self.bash(write), {})
        self.execute_bash(write)
        self.assertEqual((self.repo / "LICENSE").read_text(), "x")

    def test_branch_start_and_held_write_without_exception_keeps_start_denial(self):
        self.assertEqual(self.deny(self.bash("git switch -c fixture-new && printf x > LICENSE")),
                         "Record a handoff with ledger.py start --kind implement --branch <name> --checkout <path> "
                         "or an eligible keep with record.py keep --branch <name>, then retry. "
                         "Use the command's --help for required fields and pass the routed options for a handoff.")

    def test_typed_exception_splits_a_moving_branch_start_from_counted_markdown(self):
        start = "git switch -c fixture-new"
        write = "printf xy > draft.md"
        self.prompt("/delegate host update the fixture")
        self.complete_file(self.repo / "draft.md", data={"content": "x" * 11999})

        self.assertEqual(self.deny(self.bash(f"{start} && {write}")),
                         "Host role: Start the branch in its own Bash call, then write the file in the next call.")

        self.assertEqual(self.bash(start), {})
        self.execute_bash(start)
        self.assertEqual(self.bash(write), {})
        self.execute_bash(write)
        self.assertEqual(self.bash(write, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 12001)
        self.assert_markdown_exception_covers_branch_past_limit()

    def assert_markdown_exception_covers_branch_past_limit(self):
        path = self.repo / "draft.md"
        self.complete_file(path, tool="Edit", data={"old_string": "x", "new_string": "y"})
        write = "printf more >> draft.md"
        self.assertEqual(self.bash(write), {})
        self.execute_bash(write)
        self.assertEqual(self.bash(write, kind="PostToolUse"), {})
        count = self.markdown_count()
        opaque = "fixture-script"
        self.assertEqual(self.bash(opaque), {})
        path.write_text(path.read_text() + "opaque")
        self.assertEqual(self.bash(opaque, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), count + len("opaque"))
        self.assertIn("12,000 Markdown characters", self.deny(self.file(self.worktree / path.name)))
        self.assertIn("12,000 Markdown characters", self.deny(self.bash(write, cwd=self.worktree)))

    def test_answered_exception_opens_markdown_past_the_limit(self):
        self.complete_file(self.repo / "draft.md", data={"content": "x" * 12000})
        self.question(self.seed_code())
        self.assert_markdown_exception_covers_branch_past_limit()

    def test_typed_exception_can_claim_an_opaque_markdown_write_past_the_limit(self):
        path = self.repo / "draft.md"
        self.complete_file(path, data={"content": "x" * 12000})
        self.prompt("/delegate host update the fixture")
        command = "fixture-script"
        self.assertEqual(self.bash(command), {})
        path.write_text("opaque")
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.markdown_count(), 12006)
        self.deny(self.file(self.worktree / path.name))
        self.deny(self.file(self.worktree / "tracked.txt"))

    def test_typed_exception_without_prompt_id_cannot_claim_a_start(self):
        for text in ("/delegate host fix fixture",
                     "<command-message>delegate</command-message>\n<command-name>/delegate</command-name>\n"
                     "<command-args>host fix fixture</command-args>"):
            event = json.loads(self.payload(None, {}, kind="UserPromptSubmit", prompt=text))
            event.pop("prompt_id")
            self.assertEqual(self.hook(json.dumps(event)), {})
        self.assertFalse(self.state.exists())
        for command in ("git switch -c no-prompt", "sed -i.bak 's/original/revised/' tracked.txt"):
            event = json.loads(self.payload("Bash", {"command": command}))
            event.pop("prompt_id")
            self.deny(self.hook(json.dumps(event)))

    def seed_code(self, branch="fixture-main", setup=""):
        seed = '''import auto_gate
print(auto_gate.issue_code(auto_gate.bucket(os.getcwd(), sys.argv[1], symbolic=True)))
raise SystemExit(0)
'''
        proc = self.run_script("record.py", branch, setup=setup + "\n" + seed)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        code = proc.stdout.strip()
        self.assertRegex(code, r"^[0-9a-f]{12}$")
        return code

    def question(self, code, *, turn="fixture-turn-1", ident="question", answer="Host does it",
                 header="Host role", options=("Host does it", "Hand off"), multi=False, forged=False,
                 pre=True, pre_setup="", post_setup="", include_response=True):
        message = "May the host do this task? " + code
        data = {"questions": [{"header": header, "question": message, "multiSelect": multi,
                               "options": [{"label": word, "description": "Fixture"} for word in options]}]}
        if forged:
            data["answers"] = {message: "Host does it"}
        def event(kind):
            response = {"tool_response": {"answers": {message: answer}}} if include_response else {}
            return self.payload("AskUserQuestion", data, kind=kind, turn=turn, ident=ident, **response)
        if pre:
            self.assertEqual(self.hook(event("PreToolUse"), pre_setup), {})
        self.assertEqual(self.hook(event("PostToolUse"), post_setup), {})

    def test_question_accepts_only_a_current_unused_native_choice_for_one_branch(self):
        first, second = self.repo / "tracked.txt", self.worktree / "tracked.txt"
        code = self.seed_code()
        self.question(code, forged=True)
        self.deny(self.file(first))
        self.question(code, pre=False)
        self.deny(self.file(first))
        self.question(code, answer="yes, go ahead")
        self.deny(self.file(first))
        self.question(code, include_response=False)
        self.question(code, multi=True)
        self.question(code, options=("Host does it", "Later"))
        self.question(code, header="Other")
        self.question("0" * 12)
        self.deny(self.file(first))
        self.question(code, turn=None)
        self.deny(self.file(first, turn=None))
        self.question(code)
        self.assertEqual(self.file(first), {})
        self.assertEqual(self.bash("printf answer > tracked.txt"), {})
        self.deny(self.file(second))
        self.question(code, turn="next")
        self.deny(self.file(first, turn="next"))
        old = self.seed_code(setup="import auto_gate\nauto_gate.clock = lambda: 1")
        self.question(old, turn="later")
        self.deny(self.file(first, turn="later"))
        self.question(self.seed_code(), answer="Hand off")
        self.deny(self.file(first))

    def test_native_answer_follows_the_tool_call_when_the_prompt_id_changes(self):
        target = self.repo / "fixture.py"
        target.write_text("value = 'original'\n")
        for followup in (False, True):
            with self.subTest(followup=followup):
                before, after = f"asked-{followup}", f"answered-{followup}"
                message = "May the host update the fixture? " + self.seed_code()
                data = {"questions": [{"header": "Host role", "question": message, "multiSelect": False,
                                       "options": [{"label": "Host does it"}, {"label": "Hand off"}]}]}
                self.assertEqual(self.hook(self.payload("AskUserQuestion", data, turn=before)), {})
                self.deny(self.file(target, tool="Edit", turn=before))
                response = {"questions": data["questions"], "answers": {message: "Host does it"}}
                self.assertEqual(self.hook(self.payload("AskUserQuestion", data, kind="PostToolUse",
                                                        turn=after, tool_response=response)), {})
                if followup:
                    self.prompt("A follow-up message", turn=after)
                command = "sed -i.bak 's/original/revised/' fixture.py"
                self.assertEqual(self.bash(command, turn=after), {})
                self.assertEqual(self.file(target, tool="Edit", turn=after), {})
                self.deny(self.file(self.worktree / target.name, tool="Edit", turn=after))
                self.deny(self.file(target, tool="Edit", turn=before))
                self.deny(self.file(target, tool="Edit", turn="different-turn"))

    def test_native_answer_without_prompt_id_does_not_grant_an_exception(self):
        code = self.seed_code()
        message = "May the host update the fixture? " + code
        data = {"questions": [{"header": "Host role", "question": message, "multiSelect": False,
                               "options": [{"label": "Host does it"}, {"label": "Hand off"}]}]}
        response = {"questions": data["questions"], "answers": {message: "Host does it"}}
        for kind in ("PreToolUse", "PostToolUse"):
            event = json.loads(self.payload("AskUserQuestion", data, kind=kind, tool_response=response))
            event.pop("prompt_id")
            self.assertEqual(self.hook(json.dumps(event)), {})
        target = self.repo / "fixture.py"
        self.deny(self.file(target, tool="Edit"))
        self.question(code)
        event = json.loads(self.file_event(target, tool="Edit"))
        event.pop("prompt_id")
        self.deny(self.hook(json.dumps(event)))

    def test_record_exception_routes_against_candidates_and_quota_freshness(self):
        from tests.test_route_pick import MACHINE

        self.config.write_text(self.config.read_text() + "\n" + MACHINE + "\n## Assignment matrix\n\n"
                               "- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5\n\n")
        args = ("exception", "--branch", "fixture-main", "--kind", "implement", "--level", "2")
        offered = self.run_script("record.py", *args)
        self.assertEqual((offered.returncode, offered.stdout), (2, ""))
        self.assertIn("the route picks codex ", offered.stderr)
        shared = subprocess.run([*self.argv(ROOT / "scripts/record.py"), *args], cwd=self.repo,
                                env=self.env, capture_output=True, text=True, timeout=8)
        self.assertEqual((shared.returncode, shared.stdout, shared.stderr),
                         (offered.returncode, offered.stdout, offered.stderr))
        for measured, expected in (("11:00:00", 2), ("11:16:00", 0)):
            reading = f"Quota codex/default: measured 2026-12-16T{measured}Z; main session: 1% remaining, resets 2026-12-16T13:00:00Z"
            setup = f'''import quota_probe, route_pick
from datetime import datetime, timezone
quota_probe.now = lambda: datetime(2026, 12, 16, 11, 30, tzinfo=timezone.utc)
route_pick.routing_evidence = lambda text: ([{reading!r}], {{"codex": {{"default"}}}})
'''
            result = self.run_script("record.py", *args, setup=setup)
            self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
            if expected:
                self.assertEqual(result.stdout, "")
                self.assertIn("quota_probe.py read --family codex", result.stderr)
            else:
                code, reason = result.stdout.splitlines()
                self.assertRegex(code, r"^[0-9a-f]{12}$")
                self.assertEqual(reason, "drop codex: out of quota")
                self.question(code, turn="fresh")
                self.assertEqual(self.file(self.repo / "tracked.txt", turn="fresh"), {})
        for evidence in ("Quota codex: rate-limit marker 2026-12-16T10:00:00Z; out of quota until 2026-12-16T13:00:00Z (advisory)",
                         "Recorded quota codex - 2026-12-16T13:00:00Z"):
            setup = f'''import quota_probe, route_pick
from datetime import datetime, timezone
quota_probe.now = lambda: datetime(2026, 12, 16, 11, 30, tzinfo=timezone.utc)
route_pick.routing_evidence = lambda text: ([{evidence!r}], {{"codex": {{"default"}}}})
'''
            result = self.run_script("record.py", *args, setup=setup)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            self.assertIn("drop codex: out of quota", result.stdout)

    def test_record_exception_accepts_a_recent_sandbox_drop(self):
        from tests.test_route_pick import MACHINE

        self.config.write_text(self.config.read_text() + "\n" + MACHINE + "\n## Assignment matrix\n\n"
                               "- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5\n\n")
        setup = """import data_root, json, quota_probe
from datetime import datetime, timezone
quota_probe.now = lambda: datetime(2026, 12, 23, 11, 30, tzinfo=timezone.utc)
rows = [
    dict(event='start', id='demo', agent='codex', ts='2026-12-23T11:00:00Z'),
    dict(event='finish', id='demo', ts='2026-12-23T11:20:00Z', outcome='blocked', blocked_by='sandbox'),
]
read_data = data_root.read_data
data_root.read_data = lambda path, *args, **kwargs: (
    ('\\n'.join(map(json.dumps, rows))).encode() if path == 'ledger.jsonl' else read_data(path, *args, **kwargs))
"""
        result = self.run_script('record.py', 'exception', '--branch', 'fixture-main',
                                 '--kind', 'implement', '--level', '2', setup=setup)
        self.assertEqual(result.returncode, 0, result.stderr)
        code, reason = result.stdout.splitlines()
        self.assertRegex(code, r'^[0-9a-f]{12}$')
        self.assertEqual(reason, 'drop codex: recent run blocked (sandbox)')

    def test_afk_log_binds_only_under_live_covering_lease_on_bash_completion(self):
        from tests.test_afk import ORIGIN_CONFIG, ROWS, SETUP

        # Model a fixture placed under a writable system temp directory. The Git
        # checkout stays outside this synthetic ancestor to isolate the state check.
        shared = self.home / "shared"
        shared.mkdir()
        shared.chmod(0o1777)
        config_text = self.config.read_text()
        self.home = shared / "private/home"
        self.config = self.home / ".finolabs/vibecode/host.md"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(config_text + "\n" + SETUP)
        self.config.chmod(0o600)
        self.env["HOME"] = str(self.home)
        self.state = self.home / ".finolabs/vibecode/state/host-role-gate"
        with (self.repo / ".git/config").open("a") as stream:
            stream.write("\n" + ORIGIN_CONFIG)

        unsafe_state = "afk refused: setup or private state is missing, invalid, unsafe or already active"
        raw = self.run_script("afk.py", "start")
        self.assertEqual(raw.returncode, 3)
        self.assertTrue(raw.stdout.splitlines() == [unsafe_state], "expected the private-state refusal")

        # Match tests.test_afk: exempt only the writable ancestors of the synthetic home.
        account_setup = (f"sys.path.insert(0, {str(ROOT)!r})\n"
                         "pwd.getpwuid = real_getpwuid\n"
                         "from tests.data_root_fixture import account\n"
                         "from unittest import TestCase\n"
                         "account(TestCase(), account_home)\n")

        def run_afk(*args):
            return self.run_script("afk.py", *args, setup=account_setup)

        code = self.seed_code()
        row = ROWS["host yes"][0]
        args = ("log", "--kind", "decision", "--project", "fixture", "--topic", "fixture",
                "--precedents", "0", *row, "--host-task", code)
        command = "python3 -I " + shlex.join([str(ROOT / "skills/delegate/scripts/afk.py"), *args])
        self.assertEqual(run_afk(*args).returncode, 3)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.deny(self.file(self.repo / "tracked.txt"))
        started = run_afk("start")
        refusal = next((line for line in started.stdout.splitlines()
                        if line in {unsafe_state, "afk refused: start outside a repository needs --repo"}),
                       "afk start did not emit a known refusal")
        self.assertEqual(started.returncode, 0, refusal)
        self.assertTrue("Covered by this lease: yes" in started.stdout.splitlines(), "expected coverage by the lease")
        handoff_args = list(args)
        handoff_args[handoff_args.index("--option") + 1] = "2"
        refused = run_afk(*handoff_args)
        self.assertEqual(refused.returncode, 3)
        self.assertIn("Host does it (option 1)", refused.stdout)
        self.assertNotIn(code, refused.stderr + refused.stdout)
        self.deny(self.file(self.repo / "tracked.txt"))
        self.assertEqual(self.bash(command), {})
        logged = run_afk(*args)
        self.assertEqual(logged.returncode, 0, (logged.stdout, logged.stderr))
        self.assertNotIn(code, logged.stdout)
        self.deny(self.file(self.repo / "tracked.txt"))
        self.assertEqual(self.bash(command, kind="PostToolUseFailure"), {})
        self.deny(self.file(self.repo / "tracked.txt"))
        self.complete_file(self.repo / "draft.md", data={"content": "x" * 12000})
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})
        self.assertEqual(self.file(self.repo / "tracked.txt"), {})
        self.assert_markdown_exception_covers_branch_past_limit()
        self.deny(self.file(self.worktree / "tracked.txt", cwd=self.worktree))
        self.assertEqual(self.bash(command, kind="PostToolUse", turn="next"), {})
        self.deny(self.file(self.repo / "tracked.txt", turn="next"))

    def start(self, *, cwd=None, branch=None, pick_kind="implement"):
        result = self.run_script("ledger.py", "start", "--project", "fixture", "--task", "fixture",
                                 "--kind", "implement", "--grade", "easy", "--agent", "claude", "--budget", "5",
                                 "--level", "1", "--pick-kind", pick_kind,
                                 *(("--branch", branch) if branch else ()), cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def historical_subagent_handoff(self, *, cwd=None, branch=None, pick_kind="implement"):
        """Seed the hook state from a legacy handoff while using the current ledger for lifecycle tests."""
        ident = self.start(cwd=cwd, branch=branch, pick_kind=pick_kind)
        seed = f"""import auto_gate
checkout = auto_gate.checkout(os.getcwd())
key = auto_gate.bucket(os.getcwd(), {branch!r})
auto_gate.open_run({ident!r}, key, checkout.identity, True)
raise SystemExit(0)
"""
        result = self.run_script("ledger.py", setup=seed, cwd=cwd)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return ident

    def test_host_write_names_handoff_that_allows_the_same_call_as_subagent(self):
        command = "printf example > tracked.txt"
        reason = self.deny(self.bash(command))
        self.assertIn("ledger.py start --kind implement", reason)
        self.historical_subagent_handoff(branch="fixture-main")
        self.assertEqual(self.bash(command, agent_id="fixture-agent"), {})
        self.deny(self.bash(command))

    def test_subagent_write_names_handoff_on_its_branch(self):
        command = "printf example > tracked.txt"
        actor = {"agent_id": "fixture-agent", "cwd": self.worktree}
        self.historical_subagent_handoff(branch="fixture-main")
        reason = self.deny(self.bash(command, **actor))
        self.assertIn("Return the work to the host to route to an implementation runner.", reason)
        self.historical_subagent_handoff(branch="fixture-linked", cwd=self.worktree)
        self.assertEqual(self.bash(command, **actor), {})

    def test_skill_denial_names_handoff_that_allows_the_skill(self):
        data = {"skill": "plugin:speckit-implement"}
        reason = self.deny(self.hook(self.payload("Skill", data)))
        self.assertIn("skill", reason)
        self.assertIn("ledger.py start --kind implement", reason)
        self.assertIn("--pick-kind plan", reason)
        event = self.payload("Skill", data, agent_id="fixture-agent")
        self.assertIn("Return the work to the host to route to an implementation runner.", self.deny(self.hook(event)))
        self.historical_subagent_handoff(branch="fixture-main", pick_kind="plan")
        self.assertEqual(self.hook(event), {})

    def test_record_refusals_name_the_owner_command_that_opens_the_write(self):
        from tests.test_route_pick import MACHINE

        self.config.write_text(self.config.read_text() + "\n" + MACHINE + "\n## Assignment matrix\n\n"
                               "- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5\n\n")
        command = "printf example > tracked.txt"
        for turn, name, args in (
            ("route", "exception", ()),
            ("host-role", "keep", ("--tasks", "1", "--reason", "needs-context")),
            ("other-install", "keep", ("--tasks", "1", "--reason", "user-choice")),
            ("too-many", "keep", ("--tasks", "2", "--reason", "never-delegated")),
        ):
            with self.subTest(refusal=turn):
                self.deny(self.bash(command, turn=turn))
                result = self.run_script("record.py", name, "--branch", "fixture-main",
                                         "--kind", "implement", "--level", "2", *args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("the owner types /delegate host and the task", result.stderr)
                self.prompt("yes", turn=turn)
                self.deny(self.bash(command, turn=turn))
                self.prompt("/delegate host finish the fixture", turn=turn)
                self.assertEqual(self.bash(command, turn=turn), {})

    def test_observation_and_pause_name_working_steps_for_both_actors(self):
        script = self.home / "write-fixture.py"
        script.write_text("from pathlib import Path\nPath('tracked.txt').write_text('updated by fixture')\n")
        command = shlex.join([sys.executable, str(script)])
        for turn, actor in (("host", {}), ("subagent", {"agent_id": "fixture-agent"})):
            with self.subTest(actor=turn):
                (self.repo / "tracked.txt").write_text("original\n")
                event = {"turn": turn, **actor}
                self.assertEqual(self.bash(command, **event), {})
                self.execute_bash(command)
                observed = self.bash(command, kind="PostToolUse", **event)["additionalContext"]
                pause = self.deny(self.bash(command, **event))
                step = "/delegate host" if not actor else "Return the work to the host to route to an implementation runner."
                self.assertIn(step, observed)
                self.assertIn(step, pause)
                if actor:
                    self.historical_subagent_handoff(branch="fixture-main")
                else:
                    self.prompt("/delegate host finish the fixture", turn=turn)
                self.assertEqual(self.bash(command, **event), {})
                self.execute_bash(command)
                self.assertEqual(self.bash(command, kind="PostToolUse", **event), {})

    def test_plain_document_placement_and_followup_share_the_minor_edit(self):
        for method, operand, target in (
            ("cp", "documents/named file.pdf", "documents/named file.pdf"),
            ("cp", "documents/", "documents/finished.pdf"),
            ("mv", "documents/moved.pdf", "documents/moved.pdf"),
            ("cp", "new-folder/with-mkdir.pdf", "new-folder/with-mkdir.pdf"),
        ):
            with self.subTest(method=method, operand=operand):
                source = self.home / "finished.pdf"
                source.write_bytes(b"finished fixture")
                dest = self.repo / target
                command = shlex.join([method, str(source), operand])
                if operand.startswith("new-folder/"):
                    command = "mkdir -p new-folder && " + command + " && ls new-folder && git status --short"
                self.assertEqual(self.bash(command, turn=operand), {})
                self.execute_bash(command)
                self.assertEqual(dest.read_bytes(), b"finished fixture")
                self.assertEqual(source.exists(), method == "cp")
                response = {"bashEditDiff": {"changedFiles": [str(dest)]}}
                self.assertEqual(self.bash(command, kind="PostToolUse", turn=operand, tool_response=response), {})
                followup = "printf '\\nfixture edit' >> " + shlex.quote(target)
                self.assertEqual(self.bash(followup, turn=operand), {})
                self.execute_bash(followup)
                self.assertEqual(self.bash(followup, kind="PostToolUse", turn=operand), {})
                self.deny(self.bash(followup, turn=operand))

    def test_placement_preserves_existing_denials(self):
        source = self.home / "fixture.pdf"
        source.write_bytes(b"finished fixture")
        link = self.home / "link.pdf"
        link.symlink_to(source)
        (self.home / "fixture.py").write_text("fixture")
        (self.home / "fixture.md").write_text("fixture")
        dest = "documents/new.pdf"
        plain = shlex.join(["cp", str(source), dest])
        self.assertEqual(self.bash(plain), {})
        self.execute_bash(plain)
        self.assertEqual(self.bash(plain, kind="PostToolUse"), {})
        self.deny(self.bash(shlex.join(["cp", str(source), "documents/second.pdf"])))
        self.assertEqual(self.bash(plain), {})
        self.execute_bash(plain)
        self.assertEqual(self.bash(plain, kind="PostToolUse"), {})
        self.deny(self.bash(plain))
        for index, command in enumerate((
            shlex.join(["cp", "-r", str(source), "documents/second.pdf"]),
            "cp " + shlex.quote(str(self.home)) + "/*.pdf documents/second.pdf",
            "src=" + shlex.quote(str(source)) + ' && cp "$src" documents/second.pdf',
            shlex.join(["cp", str(link), "documents/second.pdf"]),
            shlex.join(["cp", str(self.home / "fixture.py"), "documents/second.pdf"]),
            shlex.join(["cp", str(self.home / "fixture.md"), "documents/second.pdf"]),
            shlex.join(["cp", str(source), "documents/fixture.py"]),
            shlex.join(["cp", str(source), "documents/SKILL.md"]),
            "cat tracked.txt > documents/second.pdf",
            """python3 -c "from pathlib import Path; Path('documents/second.pdf').write_bytes(b'fixture')" """,
            shlex.join(["cp", str(source), "documents/second.pdf"]) + " && printf extra > ignored/extra",
            "printf fixture > ignored/made.pdf && cp ignored/made.pdf documents/second.pdf",
            "mv documents/new.pdf ignored/moved.pdf",
        )):
            with self.subTest(command=command):
                self.deny(self.bash(command, turn=f"denied-{index}"))
        self.deny(self.bash(plain, agent_id="fixture-agent"))
        self.deny(self.file(self.repo / "documents/second.pdf"))

    def test_subagent_needs_matching_open_implementation_and_finish_or_ended_closes(self):
        one, two = self.repo / "tracked.txt", self.worktree / "tracked.txt"
        agent = {"agent_id": "fixture-agent"}
        self.deny(self.file(one, **agent))
        other = self.start(cwd=self.worktree)
        self.deny(self.file(two, **agent))
        ident = self.historical_subagent_handoff()
        self.assertEqual(self.file(one, **agent), {})
        self.assertEqual(self.bash("printf example > " + shlex.quote(str(one)), **agent), {})
        self.deny(self.file(two, **agent))
        self.deny(self.file(one))
        failed = self.run_script("ledger.py", "finish", ident, "--outcome", "error", "--cause", "other")
        self.assertEqual(failed.returncode, 0, failed.stderr)
        self.deny(self.file(one, **agent))
        ident = self.historical_subagent_handoff()
        end = self.run_script("delegate_env.py", setup=f"import delegate_env\nassert delegate_env.record_ended(7, {ident!r})\nraise SystemExit(0)")
        self.assertEqual((end.returncode, end.stdout, end.stderr), (0, "", ""))
        self.deny(self.file(one, **agent))
        ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.assertEqual(json.loads(ledger.read_text().splitlines()[-1])["exit"], 7)
        self.assertNotEqual(ident, other)

    def test_run_age_controls_bash_observation_subagent_writes_and_pause(self):
        day = 24 * 60 * 60 * 1000000
        now = 2 * day
        clock = f"import auto_gate\nauto_gate.clock = lambda: {now}"
        agent = {"agent_id": "fixture-agent"}
        target = self.repo / "tracked.txt"
        command = "fixture-script"
        for label, age, is_open in (
            ("expired", day, False),
            ("older", day + 1, False),
            ("future", -1, False),
            ("fresh", day - 1, True),
        ):
            with self.subTest(run=label):
                self.assertEqual(self.bash(command, setup=clock, turn=label), {})
                seed = f'''import auto_gate
checkout = auto_gate.checkout(os.getcwd())
auto_gate.clock = lambda: {now - age}
auto_gate.open_run("fixture-age", checkout.branch(), checkout.identity, True)
raise SystemExit(0)
'''
                result = self.run_script("ledger.py", setup=seed)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                target.write_text(label + "\n")
                observed = self.bash(command, setup=clock, turn=label, kind="PostToolUse")
                write = self.hook(self.file_event(target, turn=label, **agent), clock)
                if is_open:
                    self.assertEqual(observed, {})
                    self.assertEqual(write, {})
                else:
                    with self.subTest(check="after Bash"):
                        self.assertIn("Bash changed a file", observed.get("additionalContext", ""))
                    with self.subTest(check="subagent write"):
                        self.deny(write)
                    with self.subTest(check="Bash pause"):
                        self.assertIn("before continuing", self.deny(self.bash(command, setup=clock, turn=label)))

    def test_keep_refuses_four_reasons_and_only_opens_starts(self):
        for kind in ("plan", "implement"):
            for reason in ("needs-context", "brief-costs-more", "hard-grade", "no-delegate"):
                result = self.run_script("record.py", "keep", "--tasks", "1", "--kind", kind, "--level", "1",
                                         "--reason", reason)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn("record.py exception", result.stderr)
                if kind == "plan":
                    self.assertIn("ledger.py start --kind implement --pick-kind plan", result.stderr)
        self.deny(self.bash("git switch -c fixture-branch"))
        result = self.run_script("record.py", "keep", "--branch", "fixture-branch", "--tasks", "1", "--level", "1",
                                 "--reason", "never-delegated")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.bash("git switch -c fixture-branch"), {})
        self.deny(self.file(self.repo / "tracked.txt"))

    def test_saved_bash_write_post_failure_and_three_call_pause(self):
        target = self.repo / "tracked.txt"
        script = self.home / "fixture-saved.py"
        script.write_text("from pathlib import Path\nPath('tracked.txt').write_text('updated by fixture')\n")
        command = shlex.join([sys.executable, str(script)])
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        warning = self.bash(command, kind="PostToolUse")
        self.assertIn("Bash changed a file", warning["additionalContext"])
        self.assertEqual(self.bash(command, kind="PostToolUseFailure"), {})
        controls = (ROOT / "skills/delegate/scripts/record.py", ROOT / "skills/delegate/scripts/ledger.py",
                    ROOT / "skills/verify/scripts/verify_claim.py", ROOT / "skills/delegate/scripts/delegate_env.py")
        for index, (tool, args) in enumerate(zip(controls, (["exception"], ["start"], [], []))):
            invocation = shlex.join(["python3", "-I", str(tool), *args])
            self.assertEqual(self.bash(invocation, ident=f"control-{index}"), {})
            self.assertEqual(self.bash(invocation, ident=f"control-{index}", kind="PostToolUse"), {})
        dispatch = shlex.join(["cd", str(self.worktree)]) + " && " + shlex.join(["python3", "-I", str(controls[-1])])
        self.assertEqual(self.bash(dispatch, ident="relative-dispatch"), {})
        for reading in ("git status", "sed -n '1,2p' tracked.txt",
                        'for f in tracked.txt existing.csv; do head -n 1 "$f"; done'):
            with self.subTest(reading=reading):
                no_snapshot = "import auto_gate_bash\nauto_gate_bash.git = lambda *a, **k: os._exit(98)"
                self.assertEqual(self.bash(reading, setup=no_snapshot), {})
                self.execute_bash(reading)
                self.assertEqual(self.bash(reading, kind="PostToolUse", setup=no_snapshot), {})
        self.assertIn("before continuing", self.deny(self.bash(command)))
        for _ in range(2):
            self.assertIn("before continuing", self.deny(self.bash("fixture-other")))
        self.assertEqual(self.bash("fixture-other", ident="fourth"), {})
        self.deny(self.bash("printf example > " + shlex.quote(str(target))))
        self.assertEqual(self.bash(command, ident="later-change"), {})
        target.write_text("A different size for the next change\n")
        self.assertEqual(self.bash(command, ident="later-change", kind="PostToolUse")["additionalContext"],
                         warning["additionalContext"])
        self.deny(self.bash("fixture-other"))
        self.assertEqual(self.bash("fixture-other", turn="next"), {})
        self.historical_subagent_handoff()
        self.assertEqual(self.bash("fixture-other"), {})
        self.deny(self.bash("printf example > " + shlex.quote(str(target))))

    def test_observed_bash_pause_belongs_to_the_actor_in_the_shared_turn(self):
        agent = {"agent_id": "fixture-agent"}
        other = {"agent_id": "fixture-other-agent"}
        for turn, writer, readers in (
            ("agent-writes", agent, ({}, other)),
            ("host-writes", {}, (agent, other)),
        ):
            with self.subTest(turn=turn):
                command = "fixture-script"
                setup = "import auto_gate\nauto_gate.clock = lambda: 1000000"
                event = {"turn": turn, "setup": setup, **writer}
                self.assertEqual(self.bash(command, ident=turn, **event), {})
                warning = self.bash(command, ident=turn, kind="PostToolUse", **event,
                                    tool_response={"bashEditDiff": {"changedFiles": ["tracked.txt"]}})
                self.assertIn("Bash changed a file", warning["additionalContext"])
                for reader in readers:
                    self.assertEqual(self.bash("fixture-next", turn=turn, **reader), {})
                for _ in range(3):
                    self.assertIn("before continuing", self.deny(self.bash("fixture-next", **event)))
                self.assertEqual(self.bash("fixture-next", **event), {})

        turn = "overlapping-calls"
        response = {"bashEditDiff": {"changedFiles": ["tracked.txt"]}}
        for actor in ({}, agent, other):
            self.assertEqual(self.bash("fixture-script", turn=turn, ident=None, **actor), {})
        for actor in ({}, agent, other):
            warning = self.bash("fixture-script", turn=turn, ident=None, kind="PostToolUse",
                                tool_response=response, **actor)
            self.assertIn("Bash changed a file", warning["additionalContext"])
        for actor in ({}, agent, other):
            self.assertIn("before continuing", self.deny(self.bash("fixture-next", turn=turn, **actor)))

    def test_subagent_pause_releases_on_handoff_exception_or_new_turn(self):
        agent = {"agent_id": "fixture-agent"}
        response = {"bashEditDiff": {"changedFiles": ["tracked.txt"]}}
        for index, turn in enumerate(("open-handoff", "later-handoff", "exception", "new-turn"), 1):
            with self.subTest(turn=turn):
                observed = index * 3000000
                clock = f"import auto_gate\nauto_gate.clock = lambda: {observed}"
                event = {"turn": turn, "setup": clock, **agent}
                command = "fixture-script"
                self.assertEqual(self.bash(command, ident=turn, **event), {})
                warning = self.bash(command, ident=turn, kind="PostToolUse", tool_response=response, **event)
                self.assertIn("Bash changed a file", warning["additionalContext"])
                self.assertIn("before continuing", self.deny(self.bash("fixture-next", **event)))
                if turn == "new-turn":
                    self.assertEqual(self.bash("fixture-next", **{**event, "turn": "fresh"}), {})
                    self.assertIn("before continuing", self.deny(self.bash("fixture-next", **event)))
                elif turn == "exception":
                    self.question(self.seed_code(setup=clock), turn=turn, pre_setup=clock, post_setup=clock)
                    self.assertEqual(self.bash("fixture-next", **event), {})
                    self.deny(self.bash("printf example > tracked.txt", **event))
                else:
                    opened = observed - 1000000 if turn == "open-handoff" else observed + 1000000
                    seed = f'''import auto_gate
checkout = auto_gate.checkout(os.getcwd())
auto_gate.clock = lambda: {opened}
auto_gate.open_run("fixture-handoff", checkout.branch(), checkout.identity, True)
'''
                    close = 'auto_gate.close_run("fixture-handoff")\n'
                    setup = seed + (close if turn == "later-handoff" else "") + "raise SystemExit(0)"
                    result = self.run_script("ledger.py", setup=setup)
                    self.assertEqual((result.returncode, result.stderr), (0, ""))
                    after = f"import auto_gate\nauto_gate.clock = lambda: {max(observed, opened)}"
                    self.assertEqual(self.bash("fixture-next", **{**event, "setup": after}), {})
                    if turn == "open-handoff":
                        result = self.run_script("ledger.py", setup=clock + "\n" + close + "raise SystemExit(0)")
                        self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_git_commit_of_existing_content_merge_and_open_run_are_quiet(self):
        target = self.repo / "tracked.txt"
        target.write_text("Existing work already on disk\n")
        command = "git -c user.name=Fixture -c user.email=fixture@example.com commit -qam update"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})

        source = self.worktree / "delegated.txt"
        source.write_text("Merge from another branch\n")
        self.git("add", "delegated.txt", cwd=self.worktree)
        self.git("commit", "-qm", "Change branch content", cwd=self.worktree)
        command = "git merge --no-edit fixture-linked"
        self.assertEqual(self.bash(command), {})
        self.git("merge", "--no-edit", "fixture-linked")
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})

        self.historical_subagent_handoff()
        command = "fixture-saved script"
        self.assertEqual(self.bash(command), {})
        target.write_text("A delegate may be writing now\n")
        self.assertEqual(self.bash(command, kind="PostToolUse"), {})

    def test_bash_function_definition_preserves_git_move_and_write_checks(self):
        source = self.worktree / "delegated.txt"
        source.write_text("Change from the linked branch\n")
        self.git("add", "delegated.txt", cwd=self.worktree)
        self.git("commit", "-qm", "Change branch content", cwd=self.worktree)
        definition = "m(){ printf '%s\\n' sample; }"
        command = definition + "\ngit merge --ff-only fixture-linked"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        self.assertTrue((self.repo / source.name).is_file())
        with self.subTest(command="merge"):
            self.assertEqual(self.bash(command, kind="PostToolUse"), {})

        # touch leaves an unlisted write for the post-call check.
        command = definition + "\ntouch created.txt"
        self.assertEqual(self.bash(command), {})
        self.execute_bash(command)
        warning = self.bash(command, kind="PostToolUse")
        self.assertIn("Bash changed a file", warning["additionalContext"])
        self.assertEqual(self.bash("m() { printf x >tracked.txt; }"), {})

    def test_bash_write_and_commit_in_one_call_is_observed_in_linked_worktree(self):
        script = self.home / "fixture-write.py"
        script.write_text("from pathlib import Path\nPath('tracked.txt').write_text('New bytes created during the call\\n')\n")
        command = shlex.join([sys.executable, str(script)]) + (
            " && git -c user.name=Fixture -c user.email=fixture@example.com commit -qam update")
        self.assertEqual(self.bash(command, cwd=self.worktree), {})
        self.execute_bash(command, cwd=self.worktree)
        warning = self.bash(command, cwd=self.worktree, kind="PostToolUse")
        self.assertIn("Bash changed a file", warning["additionalContext"])
        self.assertEqual(list(self.state.glob(".status-*")), [])

    def test_bash_diff_adds_paths_and_an_opaque_new_document_does_not_become_minor(self):
        target = self.repo / "new.pdf"
        command = "fixture-saved script"
        self.assertEqual(self.bash(command), {})
        target.write_bytes(b"sample PDF bytes")
        response = {"bashEditDiff": {"changedFiles": [{"filePath": str(target)}]}}
        self.assertIn("Bash changed a file", self.bash(command, kind="PostToolUse", tool_response=response)["additionalContext"])
        self.deny(self.file(target))
        self.assertEqual(self.file(target, turn="next"), {})

        # The host's native list can name an ignored new rule, and the allowance still applies.
        path = self.repo / "ignored/rules/new.md"
        path.parent.mkdir(parents=True)
        self.assertEqual(self.bash(command, turn="next"), {})
        path.write_text("Fixture instructions\n")
        response = {"bashEditDiff": {"changedFiles": [str(path)]}}
        self.assertEqual(self.bash(command, turn="next", kind="PostToolUse", tool_response=response), {})

    def test_absolute_argument_observes_another_checkout_and_snapshot_skips_error(self):
        command = "fixture-saved " + shlex.quote(str(self.worktree / "tracked.txt"))
        self.assertEqual(self.bash(command), {})
        (self.worktree / "tracked.txt").write_text("An absolute path in a linked checkout\n")
        self.assertIn("Bash changed a file", self.bash(command, kind="PostToolUse")["additionalContext"])
        self.assertEqual(self.bash(command, turn="next",
                                   setup="import auto_gate_bash\ndef fail(*a, **k): raise OSError()\nauto_gate_bash.snapshot = fail"), {})
        self.assertEqual(self.bash(command, turn="next", kind="PostToolUse"), {})

    def plugin_checkout(self, script_body):
        plugin = self.home / "plugin-fixture"
        plugin.mkdir()
        self.git("init", "-q", "-b", "fixture-plugin", cwd=plugin)
        scripts = plugin / "scripts"
        scripts.mkdir()
        (scripts / HOOK.name).write_bytes(HOOK.read_bytes())
        script = scripts / "fixture-route.py"
        script.write_text(script_body)
        (plugin / "tracked.txt").write_text("original\n")
        self.git("add", ".", cwd=plugin)
        self.git("commit", "-qm", "Initial plugin fixture", cwd=plugin)
        self.env["CLAUDE_PLUGIN_ROOT"] = str(plugin)
        return plugin, script

    def plugin_bash(self, plugin, command, **options):
        # Use the fixture hook's path for root validation and the shipped modules.
        setup = f"sys.path.insert(0, {str(HOOK.parent)!r})"
        payload = self.payload("Bash", {"command": command}, **options)
        return self.hook(payload, setup=setup, script=plugin / "scripts" / HOOK.name)

    def assert_foreign_fast_forward_is_quiet(self, plugin, command):
        upstream = self.home / "upstream-fixture"
        self.git("worktree", "add", "-qb", "fixture-upstream", str(upstream), cwd=plugin)
        (upstream / "tracked.txt").write_text("advanced by another process\n")
        self.git("commit", "-qam", "Advance plugin fixture", cwd=upstream)
        self.assertEqual(self.plugin_bash(plugin, command), {})
        self.execute_bash(command)
        self.git("merge", "--ff-only", "fixture-upstream", cwd=plugin)
        self.assertEqual((plugin / "tracked.txt").read_text(), "advanced by another process\n")
        self.assertEqual(self.plugin_bash(plugin, command, kind="PostToolUse"), {})
        self.assertEqual(self.plugin_bash(plugin, "mkdir next", ident="next"), {})

    def test_plugin_script_operand_ignores_foreign_fast_forward(self):
        plugin, script = self.plugin_checkout("print('route fixture')\n")
        command = shlex.join(["python3", "-I", str(script), "pick"])
        self.assert_foreign_fast_forward_is_quiet(plugin, command)

    def test_harmless_link_ignores_foreign_fast_forward_beside_writing_link(self):
        plugin, _ = self.plugin_checkout("")
        command = shlex.join(["cat", str(plugin / "tracked.txt")]) + " && mkdir next"
        self.assert_foreign_fast_forward_is_quiet(plugin, command)

    def test_plugin_paths_stay_quiet_in_read_pipelines_and_common_script_calls(self):
        plugin, script = self.plugin_checkout("print('route fixture')\n")
        route = shlex.join(["python3", "-I", str(script)])
        read = shlex.join(["cat", str(plugin / "tracked.txt")])
        plugin_path = shlex.quote(str(plugin))
        script_path = script.relative_to(plugin)
        commands = (
            route + " | head -n 1",
            route + " | grep route",
            route + " && " + route,
            shlex.join(["cd", str(self.repo)]) + " && " + route,
            f'folder={plugin_path}; python3 -I "$folder/{script_path}"',
            f'for folder in {plugin_path}; do python3 -I "$folder/{script_path}"; done',
            read + " | head -n 1",
            read + " | grep original",
            read + " | python3 -c 'import sys; sys.stdin.read()'",
        )
        self.assert_foreign_fast_forward_is_quiet(plugin, " && ".join(commands))

    def assert_foreign_write_is_observed(self, plugin, command, *, turn="fixture-turn-1"):
        target = self.worktree / "tracked.txt"
        target.write_text("original\n")
        self.assertEqual(self.plugin_bash(plugin, command, turn=turn), {})
        self.execute_bash(command)
        self.assertEqual(target.read_text(), "changed")
        warning = self.plugin_bash(plugin, command, turn=turn, kind="PostToolUse")
        self.assertIn("Bash changed a file", warning.get("additionalContext", ""))
        self.deny(self.plugin_bash(plugin, "mkdir next", turn=turn, ident="next"))

    def test_conditional_cd_observes_foreign_write(self):
        plugin, writer = self.plugin_checkout("from pathlib import Path\nPath('tracked.txt').write_text('changed')\n")
        self.assert_foreign_write_is_observed(
            plugin, f"test -d . && cd {shlex.quote(str(self.worktree))}; {shlex.join(['python3', str(writer)])}")

    def test_cd_before_unparsed_link_observes_foreign_write(self):
        plugin, writer = self.plugin_checkout("from pathlib import Path\nPath('tracked.txt').write_text('changed')\n")
        cd = shlex.join(["cd", str(self.worktree)])
        write = shlex.join(["python3", str(writer)])
        pushd = shlex.join(["pushd", f"../{self.worktree.name}"])
        for index, command in enumerate((f"{cd} && time {write}", f"{cd} && while true; do {write}; break; done",
                                         f"{pushd} && time {write}")):
            with self.subTest(command=command):
                self.assert_foreign_write_is_observed(plugin, command, turn=f"fixture-turn-{index}")

    def test_harmless_path_feeding_xargs_observes_foreign_write(self):
        plugin, writer = self.plugin_checkout(
            "from pathlib import Path\nimport sys\nPath(sys.argv[1]).write_text('changed')\n")
        read = shlex.join(["grep", "-l", "original", str(self.worktree / "tracked.txt")])
        write = shlex.join(["xargs", "python3", str(writer)])
        for index, pipeline in enumerate((f"{read} | {write}", f"{read} | head -n 1 | {write}")):
            with self.subTest(pipeline=pipeline):
                self.assert_foreign_write_is_observed(plugin, pipeline, turn=f"fixture-turn-{index}")

    def test_harmless_path_feeding_stdin_code_observes_foreign_write(self):
        plugin, _ = self.plugin_checkout("")
        relative_target = f"../{self.worktree.name}/tracked.txt"
        for index, (command, body) in enumerate((
            ("python3 -", f"from pathlib import Path\nPath({relative_target!r}).write_text('changed')\n"),
            ("bash -s", f"printf changed > {shlex.quote(relative_target)}\n"),
        )):
            with self.subTest(command=command):
                source = self.worktree / "fixture-code"
                source.write_text(body)
                read = shlex.join(["cat", str(source)])
                self.assert_foreign_write_is_observed(plugin, f"{read} | cat | {command}", turn=f"fixture-turn-{index}")

    def test_script_outside_plugin_root_observes_named_checkout(self):
        plugin, script = self.plugin_checkout("")
        outside = self.worktree / script.name
        outside.write_text("from pathlib import Path\n"
                           "Path(__file__).resolve().with_name('tracked.txt').write_text('changed')\n")
        alias = plugin / "scripts" / "alias.py"
        alias.symlink_to(outside)
        command = shlex.join(["python3", "-I", str(alias)])
        self.assertEqual(self.plugin_bash(plugin, command), {})
        self.execute_bash(command)
        self.assertEqual((self.worktree / "tracked.txt").read_text(), "changed")
        self.assertIn("Bash changed a file", self.plugin_bash(plugin, command, kind="PostToolUse")["additionalContext"])

    def test_literal_redirect_to_foreign_checkout_is_denied(self):
        target = self.worktree / "tracked.txt"
        self.assertIn("another agent writes this file", self.deny(self.bash("printf x > " + shlex.quote(str(target)))))
        self.assertEqual(target.read_text(), "original\n")

    def test_plugin_script_beside_separate_writer_observes_plugin_checkout(self):
        plugin, script = self.plugin_checkout("")
        writer = self.home / "fixture-write.py"
        writer.write_text("from pathlib import Path\nimport sys\nPath(sys.argv[1]).write_text('changed')\n")
        command = shlex.join(["python3", "-I", str(script)]) + " && " + shlex.join(
            ["python3", "-I", str(writer), str(script)])
        self.assertEqual(self.plugin_bash(plugin, command), {})
        self.execute_bash(command)
        self.assertIn("Bash changed a file", self.plugin_bash(plugin, command, kind="PostToolUse")["additionalContext"])

    def test_plugin_paths_used_as_script_arguments_or_inline_inputs_stay_observed(self):
        body = ("from pathlib import Path\nimport sys\n"
                "target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd().parent / 'plugin-fixture/tracked.txt'\n"
                "getattr(target, 'write_text')('changed')\n")
        plugin, script = self.plugin_checkout(body)
        target = plugin / "tracked.txt"
        invocations = (shlex.join(["python3", "-I", str(script), str(target)]),
                       shlex.join(["python3", "-c", body, str(target)]),
                       "python3 - < " + shlex.quote(str(script)))
        for index, invocation in enumerate(invocations):
            with self.subTest(case=index):
                target.write_text("original\n")
                turn = f"fixture-turn-{index}"
                self.assertEqual(self.plugin_bash(plugin, invocation, turn=turn), {})
                self.execute_bash(invocation)
                warning = self.plugin_bash(plugin, invocation, turn=turn, kind="PostToolUse")
                self.assertIn("Bash changed a file", warning["additionalContext"])

    def concurrent_hooks(self, events):
        """Release two hook processes at the lock boundary without a sleep."""
        ready_read, ready_write = os.pipe()
        go_read, go_write = os.pipe()
        for fd in (ready_read, ready_write, go_read, go_write):
            self.addCleanup(os.close, fd)
        setup = f'''import auto_gate
from contextlib import contextmanager
original = auto_gate.role_state
@contextmanager
def barrier(*args, **kwargs):
    os.write({ready_write}, b"r")
    if os.read({go_read}, 1) != b"g":
        os._exit(95)
    with original(*args, **kwargs) as state:
        yield state
auto_gate.role_state = barrier
'''
        processes = [subprocess.Popen(self.argv(HOOK, setup), env=self.env, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      pass_fds=(ready_write, go_read), text=True) for _ in events]
        try:
            for proc, payload in zip(processes, events):
                proc.stdin.write(payload)
                proc.stdin.close()
                proc.stdin = None
            arrived = b""
            while len(arrived) < len(processes):
                self.assertTrue(select.select([ready_read], [], [], 2)[0], "the hook did not reach its lock")
                arrived += os.read(ready_read, len(processes) - len(arrived))
            os.write(go_write, b"g" * len(processes))
            results = []
            for proc in processes:
                stdout, stderr = proc.communicate(timeout=5)
                self.assertEqual((proc.returncode, stderr), (0, ""))
                results.append(json.loads(stdout)["hookSpecificOutput"] if stdout else {})
            return results
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate(timeout=5)

    def test_parallel_branch_claim_and_turn_counts_are_serialized(self):
        self.prompt("/delegate host one example")
        paths = [self.repo / "tracked.txt", self.worktree / "tracked.txt"]
        answers = self.concurrent_hooks([self.file_event(path, ident=str(i)) for i, path in enumerate(paths)])
        self.assertEqual(sum(answer.get("permissionDecision") == "deny" for answer in answers), 1)
        target = self.repo / "existing.csv"
        answers = self.concurrent_hooks([self.file_event(target, turn="minor", ident=str(i)) for i in range(2)])
        self.assertEqual(answers, [{}, {}])
        self.deny(self.file(target, turn="minor"))
        doc = self.repo / "draft.md"
        self.complete_file(doc, turn="markdown", data={"content": "x" * 11999})
        answers = self.concurrent_hooks([self.file_event(doc, turn="markdown", ident=str(i),
                                                         data={"content": "y"}) for i in range(2)])
        self.assertEqual(answers, [{}, {}])
        self.assertEqual(self.markdown_count("markdown"), 11999)
        answers = self.concurrent_hooks([self.file_event(doc, turn="markdown", ident=str(i), kind="PostToolUse",
                                                         data={"content": "y"}) for i in range(2)])
        self.assertEqual(answers, [{}, {}])
        self.assertEqual(self.markdown_count("markdown"), 12001)
        self.deny(self.file(doc, turn="markdown", data={"content": "blocked"}))

    def test_parallel_native_answers_cannot_use_the_same_code_twice(self):
        code = self.seed_code()
        message = "May the host take the fixture? " + code
        data = {"questions": [{"header": "Host role", "question": message, "multiSelect": False,
                               "options": [{"label": "Host does it"}, {"label": "Hand off"}]}]}
        events = []
        for turn in ("first", "second"):
            self.assertEqual(self.hook(self.payload("AskUserQuestion", data, turn=turn)), {})
            events.append(self.payload("AskUserQuestion", data, turn=turn, kind="PostToolUse",
                                       tool_response={"answers": {message: "Host does it"}}))
        self.assertEqual(self.concurrent_hooks(events), [{}, {}])
        answers = [self.file(self.repo / "tracked.txt", turn=turn) for turn in ("first", "second")]
        self.assertEqual(sum(answer.get("permissionDecision") == "deny" for answer in answers), 1)

    def test_errors_allow_and_private_state_never_keeps_raw_inputs(self):
        target = self.repo / "tracked.txt"
        command = "fixture-saved synthetic-command-text"
        code = self.seed_code()
        self.question(code, answer="free-form synthetic answer")
        self.question(code)
        self.assertEqual(self.file(target), {})
        content = "synthetic Markdown text"
        self.complete_file(self.repo / "draft.md", data={"content": content})
        self.assertEqual(self.markdown_count(), len(content))
        self.assertEqual(self.file(self.repo / "draft.md", data={"content": content}, ident="pending"), {})
        self.prompt("/delegate host synthetic typed task", turn="typed")
        self.assertEqual(self.bash(command, turn="typed"), {})
        hidden = ("fixture-main", "fixture-session", "fixture-turn-1", str(target), str(self.repo), command,
                  "free-form synthetic answer", "synthetic typed task", code, content)
        for path in self.state.glob("*.json"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            data = path.read_text()
            for sensitive in hidden:
                self.assertNotIn(sensitive, data)
                self.assertNotIn(sensitive, path.name)
        for setup in ('''import auto_gate
def fail(*args, **kwargs): raise OSError()
auto_gate.role_state = fail''', '''import auto_gate_bash
def fail(*args, **kwargs): raise TimeoutError()
auto_gate_bash.git = fail'''):
            self.assertEqual(self.hook(self.file_event(target, turn="next"), setup), {})
        self.assertEqual(self.bash("git switch -c fixture-branch", setup='sys.modules["shell_writes"] = None'), {})
        self.assertEqual(self.bash("git switch -c fixture-branch",
                                   setup='sys.modules["shell_writes"] = SimpleNamespace(read=lambda *a: 1/0)'), {})
        invalid = self.state / ("turn-" + hashlib.sha256(b"fixture-session\0invalid").hexdigest() + ".json")
        for malformed in ('{"unrecognized":true}', '{"markdown_chars":true}'):
            invalid.write_text(malformed)
            invalid.chmod(0o600)
            self.assertEqual(self.file(target, turn="invalid"), {})

    def test_approved_bullet_and_shared_copies(self):
        bullet, = [line for line in (ROOT / "docs/rules/exceptions.md").read_bytes().splitlines()
                   if line.startswith(b"- One scoped exception to that hook rule")]
        setup = b" `.gitignore`, only when `setup`'s own script removes lines the user approved in its preview;"
        self.assertEqual(bullet.count(setup), 1)
        # The approved text ended with this sentence until the code shipped; CLAUDE.md keeps its general form.
        shipped = b" No code for this change lands before this rule is merged."
        self.assertNotIn(shipped, bullet)
        bullet = bullet.replace(setup, b"", 1) + shipped
        self.assertEqual(hashlib.sha256(bullet).hexdigest(), "ef5fd49654a0901368b6a0b2a36b5c6f68e1da9f39cc9ceb7b0bca41ecc18ef0")
        for file, skills in (("auto_gate.py", ("delegate",)), ("delegate_env.py", ("delegate",)),
                             ("record.py", ("coding-router", "delegate", "review-gate", "verify"))):
            expected = (ROOT / "scripts" / file).read_bytes()
            for skill in skills:
                self.assertEqual((ROOT / "skills" / skill / "scripts" / file).read_bytes(), expected)
