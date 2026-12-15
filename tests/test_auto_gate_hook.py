"""Exercise actual hook stdout and exits, using only a synthetic account home."""

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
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
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n")
        self.folder = self.home / ".finolabs/vibecode/state/auto-gate"
        self.common = hashlib.sha256(os.fsencode(self.repo / ".git")).hexdigest()[:12]
        self.key = self.branch_key("x")
        self.state = self.folder / (self.key + ".json")
        self.env = {"HOME": str(self.home / "decoy"), "ORCHESTRATION_HOST_CONFIG": str(self.config),
                    "FNL_STATE_DIR": str(self.home / "decoy"), "XDG_STATE_HOME": str(self.home / "decoy"),
                    "CLAUDE_PLUGIN_ROOT": str(ROOT)}
        self.payload = self.file_call(self.repo / "synthetic.txt")
        self.setup = 'sys.path.insert(0, ' + repr(str(ROOT / 'scripts')) + ')'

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

    def assert_exhausted(self, output):
        self.assertEqual(len(output.splitlines()), 1)
        self.assertEqual(json.loads(output), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": "Auto gate: No keep or handoff decision recorded for this branch after three denials."}})

    def assert_handoff_deny(self, output):
        self.assert_deny(output)
        reason = json.loads(output)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("handed off", reason)
        self.assertIn("record.py keep --branch <name>", reason)
        self.assertIn("reason", reason)
        self.assertIn("repeat the same call", reason.lower())
        self.assertIn("retry without", reason.lower())

    def assert_handoff_exhausted(self, output):
        self.assertEqual(len(output.splitlines()), 1)
        self.assertEqual(json.loads(output), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": "Auto gate: Three denials. No keep recorded after the handoff for this branch."}})

    def test_each_write_tool_denies_three_times_then_adds_context(self):
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                self.state.unlink(missing_ok=True)
                payload = self.file_call(self.repo / "synthetic.txt", tool)
                for _ in range(3):
                    self.assert_deny(self.run_hook(payload))
                capped = self.state.read_bytes()
                for _ in range(2):
                    self.assert_exhausted(self.run_hook(payload))
                    self.assertEqual(self.state.read_bytes(), capped)
        self.assertFalse((self.home / "decoy").exists())

    def test_denial_explains_retry_and_names_both_branch_commands(self):
        decision = json.loads(self.run_hook())["hookSpecificOutput"]
        reason = decision["permissionDecisionReason"]
        self.assertTrue(reason.startswith("A retry without a recorded decision is denied. "), reason)
        self.assertIn("ledger.py start --kind implement --branch <name> --checkout <path>", reason)
        self.assertIn("record.py keep --branch <name>", reason)
        self.assertIn("Repeat the same call after recording the decision.", reason)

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

    def test_stale_decision_and_denial_deny_again(self):
        old = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
        recent = datetime.now(timezone.utc).isoformat()
        self.seed(json.dumps({"decision": "keep", "decided": old, "denied": recent, "denial_count": 2}))
        self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook())
        self.seed(json.dumps({"decision": "keep", "decided": old, "denied": old, "denial_count": 3}))
        for _ in range(3):
            self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook())

    def test_legacy_state_honors_decision_or_counts_one_denial(self):
        recent = datetime.now(timezone.utc).isoformat()
        self.seed(json.dumps({"decision": "keep", "decided": recent}))
        self.assertEqual(self.run_hook(), "")
        self.seed(json.dumps({"decision": "handoff", "decided": recent}))
        self.assertEqual(self.run_hook(self.bash("git switch -c x")), "")
        self.assert_handoff_deny(self.run_hook())
        for count in ({}, {"denial_count": 1}):
            with self.subTest(count=count):
                self.seed(json.dumps({"denied": recent, **count}))
                self.assert_deny(self.run_hook())
                self.assertEqual(json.loads(self.state.read_text()), {"denied": recent, "denial_count": 2})
                self.assert_deny(self.run_hook())
                self.assert_exhausted(self.run_hook())

    def test_file_calls_use_the_enclosing_checkout_of_the_target(self):
        worktree = self.repo / ".finolabs/worktrees/fixture"
        worktree.parent.mkdir(parents=True)
        make_worktree(self.repo, worktree, "ref: refs/heads/fixture-worktree\n")
        self.run_writer("keep")
        target = worktree / "new/folders/fixture.txt"
        self.assert_deny(self.run_hook(self.file_call(target)))
        self.assertNotIn("denial_count", json.loads(self.state.read_text()))
        branch_state = self.folder / (self.branch_key("fixture-worktree") + ".json")
        self.assertEqual(json.loads(branch_state.read_text())["denial_count"], 1)
        self.assertEqual(self.run_hook(self.file_call(self.repo / "fixture.txt", cwd=worktree)), "")

        link = self.repo / "fixture-link"
        link.symlink_to(target)
        self.assert_deny(self.run_hook(self.file_call(link)))
        folder_link = self.repo / "fixture-folder-link"
        folder_link.symlink_to(worktree, target_is_directory=True)
        self.assert_deny(self.run_hook(self.file_call(folder_link / "new/fixture.txt")))
        self.assert_exhausted(self.run_hook(self.file_call(target)))

    def test_file_calls_without_a_valid_checkout_target_allow(self):
        for target in (self.home / "outside.txt", "relative.txt", None, 42, str(self.repo / "x") + "\0", "/" * 4097):
            with self.subTest(target=target):
                self.assertEqual(self.run_hook(self.file_call(target)), "")
        notebook = json.loads(self.file_call(self.repo / "fixture.txt"))
        notebook["tool_name"] = "NotebookEdit"
        self.assertEqual(self.run_hook(json.dumps(notebook)), "")
        self.assertFalse(self.folder.exists())

    def test_file_exemptions_use_resolved_target_under_its_checkout_root(self):
        for folder in ("briefs", "notes", "logs"):
            (self.repo / ".finolabs" / folder).mkdir(parents=True)
        source = self.repo / "fixture.py"
        source.touch()
        link = self.repo / ".finolabs/briefs/link.py"
        link.symlink_to(source)
        for after_handoff in (False, True):
            with self.subTest(after_handoff=after_handoff):
                if after_handoff:
                    self.run_writer("implement")
                for folder in ("briefs", "notes", "logs"):
                    self.assertEqual(self.run_hook(self.file_call(self.repo / ".finolabs" / folder / "new/x.md")), "")
                deny = self.assert_handoff_deny if after_handoff else self.assert_deny
                for target in (self.repo / ".finolabs/other/x", link):
                    deny(self.run_hook(self.file_call(target)))
                self.assertEqual(json.loads(self.state.read_text())["denial_count"], 2)

    def test_file_target_branch_and_content_stay_out_of_gate_state_and_output(self):
        branch = "synthetic-private-branch"
        target = self.repo / "synthetic-private-file"
        content = "synthetic-private-content"
        (self.repo / ".git/HEAD").write_text("ref: refs/heads/" + branch + "\n")
        target.write_text(content)
        payload = self.file_call(target)
        event = json.loads(payload)
        event["tool_input"]["content"] = content
        payload = json.dumps(event)
        setup = self.setup + f"""
import os, sys
def check_open(event, args):
    if event == "open" and args[0] == {str(target)!r}:
        os._exit(99)
sys.addaudithook(check_open)
"""
        self.run_writer("implement")
        outputs = [self.run_hook(payload, setup=setup) for _ in range(4)]
        for output in outputs[:3]:
            self.assert_handoff_deny(output)
        self.assert_handoff_exhausted(outputs[3])
        [state] = self.folder.iterdir()
        for value in (str(target), target.name, branch, content):
            self.assertNotIn(value, state.name + state.read_text() + "".join(outputs))

    def test_subagent_bypasses_handoff_only_and_shares_the_undecided_count(self):
        target = self.repo / "fixture.txt"
        subagent = self.file_call(target, agent_id="synthetic-agent")
        desktop = self.file_call(target, agent_type="synthetic-profile")
        self.assert_deny(self.run_hook(subagent))
        self.assert_deny(self.run_hook(desktop))
        self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook(subagent))
        self.run_writer("implement")
        self.assertEqual(self.run_hook(subagent), "")
        self.assert_handoff_deny(self.run_hook(desktop))
        for invalid in ("", 42):
            self.assert_handoff_deny(self.run_hook(self.file_call(target, agent_id=invalid)))
        self.assertEqual(self.run_hook(subagent), "")

    def test_malformed_and_oversized_state_allow(self):
        recent = datetime.now(timezone.utc).isoformat()
        invalid_count = json.dumps({"decision": "keep", "decided": recent, "denied": recent, "denial_count": 4})
        for data in ("{", "{}", "null", "x" * 4097, '{"denied":"bad"}', invalid_count):
            with self.subTest(data=data[:40]):
                self.seed(data)
                self.assertEqual(self.run_hook(), "")
                self.assertEqual(self.state.read_text(), data)

    def test_symlinked_folder_allows(self):
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        self.folder.symlink_to(self.repo, target_is_directory=True)
        self.assertEqual(self.run_hook(), "")
        self.assertFalse((self.repo / self.state.name).exists())

    def test_symlinked_file_and_fifo_allow(self):
        self.folder.mkdir(parents=True, mode=0o700)
        self.state.symlink_to(self.config)
        self.assertEqual(self.run_hook(), "")
        self.state.unlink()
        os.mkfifo(self.state)
        self.assertEqual(self.run_hook(), "")

    def test_foreign_owned_file_allows(self):
        self.seed('{"denied":"2000-01-01T00:00:00+00:00"}')
        info = self.state.stat()
        setup = self.setup + f'''
import os
from types import SimpleNamespace
original = os.fstat
def foreign_state(fd):
    info = original(fd)
    if (info.st_dev, info.st_ino) == {(info.st_dev, info.st_ino)!r}:
        return SimpleNamespace(st_uid=os.getuid() + 1, st_mode=info.st_mode, st_size=info.st_size)
    return info
os.fstat = foreign_state
'''
        self.assertEqual(self.run_hook(setup=setup), "")

    def test_unreadable_state_allows(self):
        if os.getuid() == 0:
            self.skipTest("root bypasses mode-bit read restrictions")
        self.seed('{"denied":"2000-01-01T00:00:00+00:00"}')
        self.state.chmod(0)
        self.addCleanup(self.state.chmod, 0o600)
        self.assertEqual(self.run_hook(), "")

    def test_unwritable_folder_allows(self):
        self.folder.mkdir(parents=True, mode=0o700)
        self.folder.chmod(0o500)
        self.addCleanup(self.folder.chmod, 0o700)
        self.assertEqual(self.run_hook(), "")
        self.assertFalse(self.state.exists())

    def test_failed_publish_or_readback_allows(self):
        for function in ("write_state", "read_state"):
            setup = self.setup + '\nimport auto_gate\n'
            if function == "read_state":
                setup += 'original = auto_gate.read_state\ncalls = 0\ndef fail(*a):\n global calls\n calls += 1\n if calls > 1: raise PermissionError()\n return original(*a)\nauto_gate.read_state = fail'
            else:
                setup += 'def fail(*a, **k): raise PermissionError()\nauto_gate.write_state = fail'
            self.assertEqual(self.run_hook(setup=setup), "")

    def test_lock_or_update_failure_allows_without_consuming_next_denial(self):
        self.assert_deny(self.run_hook())
        saved = self.state.read_bytes()
        for target in ("auto_gate.fcntl.flock", "auto_gate.write_state"):
            with self.subTest(target=target):
                setup = self.setup + f'\nimport auto_gate\ndef fail(*a, **k): raise OSError()\n{target} = fail'
                self.assertEqual(self.run_hook(setup=setup), "")
                self.assertEqual(self.state.read_bytes(), saved)
        self.assert_deny(self.run_hook())
        self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook())

    def test_parallel_writes_claim_exactly_three_denials(self):
        for stale in (False, True):
            if stale:
                self.seed('{"denied":"2000-01-01T00:00:00+00:00"}')
            with ThreadPoolExecutor(max_workers=8) as pool:
                outputs = list(pool.map(lambda _: self.run_hook(), range(8)))
            denials = [output for output in outputs if '"permissionDecision"' in output]
            self.assertEqual(len(denials), 3)
            for output in denials:
                self.assert_deny(output)
            for output in outputs:
                if output not in denials:
                    self.assert_exhausted(output)
            self.assertEqual(json.loads(self.state.read_bytes())["denial_count"], 3)

    def test_alarm_allows_a_held_state_lock(self):
        self.folder.mkdir(parents=True, mode=0o700)
        fd = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.assertEqual(self.run_hook(), "")
            self.assertFalse(self.state.exists())
        finally:
            os.close(fd)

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

    def test_bash_start_of_work_denies_until_branch_limit(self):
        # The claim is for the literal new branch; the fixture checkout is on x, so a file write there shares it.
        for command, branch in (
                ("git worktree add -b x p", "x"), ("cd r && git switch -c x", "x"), ("git checkout -B x", "x"),
                ("git switch --create x; git status", "x"), ("cd 'r' && git checkout -b feature/x ;", "feature/x"),
                ('"g"it switch -c x', "x"), ("git switch -c 'a&&b' origin/main;", "a&&b"),
                ("cd r; git checkout -q -b x", "x"), ("git switch --create=x", "x"),
                ("git status\ngit checkout -b x", "x"), ("git checkout -b x 2>&1 | tail -1", "x"),
                ("git switch -c x 2>/dev/null", "x"), ('git -C r -C "$DIR" worktree add -b x p', "x"),
                ("git -C r worktree add -B x p", "x"), ("git checkout -b x || true", "x"),
                ("git checkout -b x # comment", "x"), (">out git worktree <in add -b x p", "x"),
                ("git switch \\\n-c x", "x"), ("true &\\\n& git worktree add -b x p", "x"),
                ('git checkout -b x "$(printf main)"', "x"),
                ("cat <<'EOF'; git checkout -b x\ngit checkout -B ignored\nEOF", "x"),
                ("git checkout -b x <<EOF\nbody\nEOF", "x"), ("cat <<EOF\nbody\nEOF\ngit checkout -b x", "x"),
                ("echo hi; git switch -c x\necho 'unterminated", "x"),
                ("git switch -c a..b; git switch -c x", "x"), ("git switch -c x{1,2} || git checkout -b x", "x"),
                ("git switch -c 'x{1,2}'", "x{1,2}")):
            with self.subTest(command=command):
                self.clear()
                self.assert_deny(self.run_hook(self.bash(command)))
                self.assertEqual([p.name for p in self.folder.iterdir()], [self.branch_key(branch) + ".json"])
                self.assert_deny(self.run_hook(self.bash(command)))
                self.assert_deny(self.run_hook() if branch == "x" else self.run_hook(self.bash(command)))
                self.assert_exhausted(self.run_hook(self.bash(command)))
                self.assert_no_command_text(command)
                for path in self.folder.iterdir():
                    self.assertNotIn(("refs/heads/" + branch).encode(), path.read_bytes())

    def test_bash_start_without_a_literal_branch_makes_no_decision(self):
        for command in ("git worktree add --reason='a b' -f p main", "git worktree add --detach p",
                        'git -C r -C "$DIR" worktree add p', "git -C r worktree add p", ">out git worktree <in add p",
                        "true &\\\n& git worktree add p", 'git checkout -b "$(printf x)" "$(printf main)"',
                        'git worktree add "$(case x in x) echo p;; esac)"', 'git switch --create="${BRANCH:-x}" -q',
                        'git switch -c "$B"', 'git checkout -b "x$y"', "git switch -c $B", "git switch -c a..b",
                        "git switch -c x{1,2}", "git checkout -b x{a..b}", "git worktree add -b x p{1,2}"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command)), "")
                self.assertFalse(self.folder.exists())

    def test_bash_claim_for_a_new_branch_then_writes_in_its_worktree(self):
        # A dispatch records the branch first. The start passes and a host write needs a keep.
        admin = self.repo / ".git/worktrees/p"
        admin.mkdir(parents=True)
        (admin / "commondir").write_text("../..\n")
        (admin / "HEAD").write_text("ref: refs/heads/y\n")
        worktree = self.home / "p"
        worktree.mkdir()
        (worktree / ".git").write_text("gitdir: %s\n" % admin)
        self.run_writer("implement", extra=["--branch", "y"])
        self.assertEqual(self.run_hook(self.bash("git worktree add -b y p")), "")
        write = self.file_call(worktree / "synthetic.txt", cwd=worktree)
        self.assert_handoff_deny(self.run_hook(write))
        self.run_writer("keep", extra=["--branch", "y"])
        self.assertEqual(self.run_hook(write), "")
        # Another branch gets its own count; linked worktrees share a branch's count.
        for _ in range(3):
            self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook())
        (admin / "HEAD").write_text("ref: refs/heads/z\n")
        self.assert_deny(self.run_hook(write))
        self.assert_deny(self.run_hook(write))
        (self.repo / ".git/HEAD").write_text("ref: refs/heads/z\n")
        self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook(write))
        self.assertEqual(len(list(self.folder.iterdir())), 3)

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

    def test_bash_and_file_denials_share_one_count(self):
        for first, second in ((self.bash("git worktree add -b x p"), self.payload),
                              (self.payload, self.bash("git worktree add -b x p"))):
            with self.subTest(first=first[:40]):
                self.state.unlink(missing_ok=True)
                self.assert_deny(self.run_hook(first))
                self.assert_deny(self.run_hook(second))
                self.assert_deny(self.run_hook(first))
                self.assert_exhausted(self.run_hook(second))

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
        self.assertEqual([p.name for p in self.folder.iterdir()], [self.state.name])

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
        self.assertEqual(len(entries), 1)
        event, group = entries[0]
        self.assertEqual((event, group["matcher"]), ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash|Monitor"))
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
        result = self.keep("--reason", "hard-grade", "--branch", "feature/kept")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        line = self.ledger_lines()[-1]
        self.assertEqual(set(line), {"event", "ts", "project", "kind", "level", "tasks", "reason", "route_by", "head",
                                     "branch", "checkout_id", "coord_session"})
        self.assertEqual((line["event"], line["kind"], line["level"], line["tasks"], line["reason"], line["route_by"]),
                         ("keep", "implement", 2, 1, "hard-grade", "table"))
        self.assertEqual(line["branch"], self.branch_key("feature/kept").split("-")[1])
        self.assertIsNone(line["head"])  # the fixture checkout has no commit
        state = self.folder / (self.branch_key("feature/kept") + ".json")
        self.assertEqual(json.loads(state.read_text())["decision"], "keep")
        self.assertFalse(self.state.exists())
        self.routed_config("codex")
        result = self.keep("--reason", "needs-context", "--missing", "live-state")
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
        result = self.keep("--reason", "hard-grade")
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
        result = self.keep_raw("--tasks", "1", "--level", "1", "--reason", "brief-costs-more")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: codex \S+\nkeep receipt: tasks=1 reason=brief-costs-more "
                                        r"route_by=table\n\Z")
        self.assertTrue(self.state.exists())
        self.clear()
        for args in (("--tasks", "2", "--level", "1"), ("--tasks", "1", "--level", "2")):
            with self.subTest(args=args):
                result = self.keep_raw(*args, "--reason", "brief-costs-more")
                self.assertEqual(result.returncode, 2)
                self.assertIn("record: keep refused", result.stderr)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(len(self.ledger_lines()), 1)

    def test_keep_against_another_family_route_is_refused(self):
        self.routed_config("codex")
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
        for args in (("--reason", "needs-context", "--missing", "too-large"), ("--reason", "never-delegated"),
                     ("--reason", "user-choice", "--route-by", "user"), ("--reason", "needs-context", "--missing", "too-large", "--kind", "advisor")):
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
        result = self.keep("--reason", "hard-grade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: claude \S+\nkeep receipt: tasks=1 reason=hard-grade route_by=table\n\Z")
        self.assertTrue(self.state.exists())
        result = self.keep("--reason", "hard-grade", "--coordinator", "codex")
        self.assertEqual(result.returncode, 2)

    def test_keep_compares_the_exact_coordinator_install(self):
        from tests.test_route_pick import MACHINE
        self.config.write_text("## Delegation mode\nauto\n## Auto gate\non\n\n" + MACHINE + "## Assignment matrix\n\n"
                               "- Consent: yes (2026-11-09)\n- Judge: host\n- claudealt: levels 1-5\n"
                               "- claude: levels 1-5\n- codex: levels 1-5\n\n")
        result = self.keep("--reason", "hard-grade")
        self.assertEqual(result.returncode, 2)
        self.assertRegex(result.stderr, r"\Arecord: keep refused: the route picks claudealt \S+;")
        self.assertFalse(self.folder.exists())
        result = self.keep_tasks(2, "--reason", "needs-context", "--missing", "too-large")
        self.assertEqual(result.returncode, 2)
        self.assertIn("route picks another install", result.stderr)
        self.assertFalse(self.folder.exists())
        result = self.keep("--reason", "hard-grade", "--coordinator-install", "claudealt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: claudealt \S+\nkeep receipt: tasks=1 reason=hard-grade route_by=table\n\Z")
        self.assertTrue(self.state.exists())

    def test_keep_routing_error_fails_open_with_warning(self):
        self.routed_config("codex")
        result = self.keep("--reason", "hard-grade", setup="import route_pick\ndef fail(*a, **k): raise OSError()\n"
                                                           "route_pick.answer = fail")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "record: keep route unavailable; recorded without the route check\n")
        self.assertEqual(result.stdout, "keep receipt: tasks=1 reason=hard-grade route_by=table\n")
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
        result = self.keep_tasks(2, "--reason", "needs-context", "--missing", "too-large")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "record: keep refused: under Delegation mode auto the route picks another "
                                        "install, so keep at most one task; dispatch the others with ledger.py start\n")
        self.assertFalse(self.folder.exists())

    def test_keep_count_cap_follows_the_canonical_mode_the_gate_reads(self):
        # Canonical host config says auto; the ordinary config override says suggest. The cap and the
        # decision writer read the same canonical mode, so the keep is refused and nothing is recorded.
        self.routed_config("codex")
        override = self.home / "override.md"
        override.write_text(self.config.read_text().replace("## Delegation mode\nauto", "## Delegation mode\nsuggest"))
        self.env["ORCHESTRATION_HOST_CONFIG"] = str(override)
        result = self.keep_tasks(2, "--reason", "needs-context", "--missing", "too-large")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("route picks another install", result.stderr)
        self.assertFalse(self.folder.exists())
        # The environment may only turn the gate off: then no decision is written either way.
        self.env["FNL_DELEGATION_MODE"] = "suggest"
        result = self.keep_tasks(2, "--reason", "needs-context", "--missing", "too-large")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.folder.exists())

    def test_keep_count_cap_allows_one_task_user_choice_own_family_and_suggest(self):
        cases = (("codex", "auto", 1, ("--reason", "needs-context", "--missing", "too-large")),
                 ("codex", "auto", 3, ("--reason", "user-choice", "--route-by", "user")),
                 ("claude", "auto", 3, ("--reason", "hard-grade")),
                 ("codex", "suggest", 3, ("--reason", "needs-context", "--missing", "too-large")))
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
            args = ["keep", "--tasks", "1", "--reason", "needs-context", "--missing", "too-large", "--level", "2"]
        else:
            script = folder / "ledger.py"
            args = ["start", "--project", "fixture", "--task", "fixture", "--kind", kind,
                    "--grade", "easy", "--agent", "subagent", "--budget", "5", "--level", "1"]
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
            self.assertEqual(result.stdout.splitlines()[-1], "keep receipt: tasks=1 reason=needs-context route_by=table")
        else:
            self.assertRegex(result.stdout, r"^d\d{8}-\d{6}-[0-9a-f]{4}\n$")
        return result.stdout

    def test_handoff_opens_start_and_level_one_keep_opens_host_write(self):
        self.run_writer("implement", extra=["--branch", "x"])
        self.assertEqual(self.run_hook(self.bash("git switch -c x")), "")
        self.assert_handoff_deny(self.run_hook())
        self.routed_config("codex")
        result = self.keep_raw("--branch", "x", "--tasks", "1", "--level", "1", "--reason", "brief-costs-more")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\Akeep route: codex \S+\nkeep receipt: tasks=1 reason=brief-costs-more "
                                        r"route_by=table\n\Z")
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(self.run_hook(self.bash("git switch -c x")), "")

    def test_latest_decision_resets_the_denial_count(self):
        self.assert_deny(self.run_hook())
        self.run_writer("keep")
        self.assertEqual(self.run_hook(), "")
        self.run_writer("implement")
        for count in (1, 2):
            self.assert_handoff_deny(self.run_hook())
            self.assertEqual(json.loads(self.state.read_text())["denial_count"], count)
        self.run_writer("implement")
        state = json.loads(self.state.read_text())
        self.assertEqual(state.keys(), {"decision", "decided"})
        for count in (1, 2, 3):
            self.assert_handoff_deny(self.run_hook())
            after = json.loads(self.state.read_text())
            if count == 1:
                denied = after["denied"]
            self.assertEqual(after, {**state, "denied": denied, "denial_count": count})
        self.assert_handoff_exhausted(self.run_hook())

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
                dispatch = self.run_writer("implement", extra=["--branch", branch, "--checkout", str(target)]).strip()
                start = json.loads(ledger.read_text().splitlines()[-1])
                self.assertIsNone(start["checkout_instance"])
                self.assertIsNone(start["head0"])
                if parent_exists:
                    self.assertEqual(start["checkout_id"], hashlib.sha256(os.fsencode(target.resolve())).hexdigest())
                    self.assertEqual(self.run_hook(self.bash(f"git worktree add -b {branch} '{target}'")), "")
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
        self.assert_deny(self.run_hook())
        saved = self.state.read_bytes()
        setup = 'import auto_gate\ndef fail(*a, **k): raise PermissionError()\nauto_gate.write_state = fail'
        output = self.run_writer("keep", setup, extra=["--branch", "x"])
        self.assertTrue(output.startswith("keep route: "), output)
        self.assertEqual(self.state.read_bytes(), saved)
        self.assert_deny(self.run_hook())
        self.assert_deny(self.run_hook())
        self.assert_exhausted(self.run_hook())
        self.assert_exhausted(self.run_hook())

    def test_live_away_lease_has_no_effect_on_gate(self):
        from tests.test_afk import ORIGIN_CONFIG, SCRIPT, SETUP

        self.config.write_text(self.config.read_text() + "\n" + SETUP)
        (self.repo / ".git/config").write_text(ORIGIN_CONFIG)
        (self.repo / ".git/refs/heads").mkdir(parents=True)

        def calls():
            self.run_writer("implement", extra=["--branch", "x"])
            decision = json.loads(self.state.read_text())
            outputs = [self.run_hook() for _ in range(4)]
            capped = json.loads(self.state.read_text())
            self.assertEqual({k: capped[k] for k in decision}, decision)
            self.assertEqual(capped["denial_count"], 3)
            self.run_writer("keep", extra=["--branch", "x"])
            return outputs + [self.run_hook()]

        without = calls()
        self.state.unlink()
        result = subprocess.run([sys.executable, "-I", "-c", BOOT.format(setup=""), str(self.home),
                                 str(SCRIPT), "start"], cwd=self.repo, env=self.env, capture_output=True,
                                text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertIn("afk started\n", result.stdout)
        self.assertIn("Covered by this lease: yes\n", result.stdout)
        self.assertEqual(calls(), without)
        for output in without[:3]:
            self.assert_handoff_deny(output)
        self.assert_handoff_exhausted(without[3])
        self.assertEqual(without[4], "")

    def test_writers_only_write_when_gate_enabled(self):
        for config, env in (("## Delegation mode\nauto\n", {}),
                            ("## Delegation mode\nmanual\n## Auto gate\non\n", {}),
                            ("## Delegation mode\nauto\n## Auto gate\non\n", {"FNL_AUTO_GATE": "off"})):
            self.config.write_text(config)
            self.env.update(env)
            self.run_writer("keep")
            self.run_writer("implement")
            self.assertFalse(self.state.exists())
