"""The three host manifests agree, and the plugin description meets the catalog standard."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFESTS = [ROOT / d / "plugin.json" for d in (".claude-plugin", ".codex-plugin", ".antigravity-plugin")]
def user_only(name):
    return "\ndisable-model-invocation: true\n" in (ROOT / "skills" / name / "SKILL.md").read_text().split("---", 2)[1]


def alias_target(name):
    """The skill a thin alias loads, or None for a skill with rules of its own."""
    text = (ROOT / "skills" / name / "SKILL.md").read_text()
    found = re.search(r"Dependency: `([a-z][a-z-]*)`\.", text)
    return found.group(1) if found and "This alias holds no rules of its own." in text else None


def final_target(name):
    return alias_target(name) or name


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.docs = [json.loads(p.read_text()) for p in MANIFESTS]

    def test_claude_command_hooks_use_plugin_paths_and_continue_on_failure(self):
        manifest = self.docs[0]
        config = json.loads((ROOT / manifest["hooks"]).read_text())
        prefix = "${CLAUDE_PLUGIN_ROOT}/scripts/"
        for event, groups in config["hooks"].items():
            for group in groups:
                for hook in group["hooks"]:
                    with self.subTest(event=event, matcher=group.get("matcher"), hook=hook):
                        self.assertEqual(hook["type"], "command")
                        self.assertEqual(hook["command"], prefix + "launch_hook.sh")
                        args = hook["args"]
                        self.assertRegex(args[0], r"^\$\{CLAUDE_PLUGIN_ROOT\}/scripts/[a-z_]+\.py$")
                        self.assertTrue((ROOT / "scripts" / Path(args[0]).name).is_file())
                        self.assertEqual(hook.get("onFailure"), "continue")

    def test_claude_command_hook_inventory_is_preserved(self):
        config = json.loads((ROOT / self.docs[0]["hooks"]).read_text())
        actual = [
            (event, group.get("matcher"), Path(hook["args"][0]).name, tuple(hook["args"][1:]),
             hook.get("timeout"), hook.get("async"))
            for event, groups in config["hooks"].items()
            for group in groups
            for hook in group["hooks"]
        ]
        self.assertCountEqual(actual, [
            ("SessionStart", "startup|resume|clear|compact", "session_start.py", ("--output-cut-health",), 10, None),
            ("SessionStart", "startup", "update_check.py", (), 5, None),
            ("SessionStart", None, "metrics_hook.py", (), 10, True),
            ("SessionStart", None, "proof_nudge.py", ("start",), 5, None),
            ("PostToolUse", "Skill|Agent|Edit|Write|NotebookEdit|Bash", "metrics_hook.py", (), 5, True),
            ("PostToolUse", "Bash", "merge_notice_hook.py", (), 5, None),
            ("PostToolUse", "Bash|AskUserQuestion|Write|Edit|MultiEdit|NotebookEdit", "auto_gate_hook.py", (), 5, None),
            ("PostToolUseFailure", "Bash|Write|Edit|MultiEdit|NotebookEdit", "auto_gate_hook.py", (), 5, None),
            ("UserPromptSubmit", None, "auto_gate_hook.py", (), 5, None),
            ("UserPromptSubmit", None, "quota_turn_hook.py", (), 5, None),
            ("PostToolUse", "^(Bash|Read|WebFetch|mcp__.+__.+)$", "output_cut_hook.py", (), 5, None),
            ("UserPromptSubmit", None, "metrics_hook.py", (), 5, True),
            ("UserPromptSubmit", None, "open_dispatch_nudge.py", (), 5, None),
            ("UserPromptSubmit", None, "session_title_hook.py", (), 3, None),
            ("Stop", None, "proof_nudge.py", (), 5, None),
            ("Stop", None, "afk_stop_hook.py", (), 5, None),
            ("PermissionRequest", None, "afk_permit_hook.py", (), 5, None),
            ("PreCompact", None, "precompact.py", (), 5, None),
            ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash|Monitor|Skill|AskUserQuestion", "auto_gate_hook.py", (), 5, None),
            ("PreToolUse", "AskUserQuestion|mcp__ccd_turn__wrap_up", "away_gate_hook.py", (), 5, None),
            ("PreToolUse", "Bash|Monitor", "run_name_gate.py", (), 5, None),
            ("StopFailure", None, "quota_limit_hook.py", (), 5, None),
        ])

    def test_only_the_inventoried_hook_configurations_ship(self):
        for manifest, path in zip(self.docs[:2], MANIFESTS):
            self.assertEqual((ROOT / manifest["hooks"]).resolve(), path.with_name("hooks.json"))
        self.assertNotIn("hooks", self.docs[2])
        self.assertFalse((ROOT / ".antigravity-plugin/hooks.json").exists())
        self.assertFalse((ROOT / "hooks/hooks.json").exists())
        self.assertFalse((ROOT / "hooks.json").exists())

    def test_exec_launcher_ignores_path_and_preserves_argv_and_stdin(self):
        config = json.loads((ROOT / self.docs[0]["hooks"]).read_text())
        hook = config["hooks"]["SessionStart"][0]["hooks"][0]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            scripts = folder / "plugin with ' quote" / "scripts"
            scripts.mkdir(parents=True)
            launcher = scripts / "launch_hook.sh"
            source = ROOT / "scripts/launch_hook.sh"
            launcher.write_bytes(source.read_bytes())
            launcher.chmod(source.stat().st_mode & 0o777)
            fake = folder / "python3"
            fake.write_text("#!/bin/sh\nexit 7\n")
            fake.chmod(0o700)
            script = scripts / "session_start.py"
            script.write_text("import json, sys\nprint(json.dumps([sys.flags.isolated, sys.argv[1:], input()]))\n")
            argv = [s.replace("${CLAUDE_PLUGIN_ROOT}", str(scripts.parent)) for s in [hook["command"], *hook["args"]]]
            result = subprocess.run([*argv, "one argument"], env={"PATH": str(folder)}, cwd=folder,
                                    input="synthetic\n", capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [1, [*hook["args"][1:], "one argument"], "synthetic"])
            script.write_text("raise SystemExit(2)\n")
            failed = subprocess.run(argv, env={"PATH": str(folder)}, cwd=folder,
                                    input=b"", capture_output=True, timeout=5)
            self.assertEqual((failed.returncode, failed.stdout, failed.stderr), (0, b"", b""))

    def test_plugin_ships_no_symlink(self):
        # Codex loads no hook, and prints nothing, when the plugin folder holds a symlink.
        tracked = subprocess.run(["git", "ls-files", "-s"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        self.assertTrue(tracked)
        self.assertEqual([line for line in tracked.splitlines() if line.startswith("120000")], [])

    def test_root_heavy_run_forwards_arguments_and_exit_status(self):
        root, target = (subprocess.run([sys.executable, "-I", str(ROOT / path), "run", "--no-such-option"],
                                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
                        for path in ("scripts/heavy_run.py", "skills/delegate/scripts/heavy_run.py"))
        self.assertNotEqual(target.returncode, 0)
        self.assertEqual((root.returncode, root.stdout, root.stderr), (target.returncode, target.stdout, target.stderr))
        imported = subprocess.run([sys.executable, "-c", "import heavy_run; print(heavy_run.__file__, heavy_run.main)"],
                                  cwd=ROOT / "scripts", capture_output=True, text=True, timeout=30)
        self.assertIn(str(ROOT / "skills/delegate/scripts/heavy_run.py"), imported.stdout, imported.stderr)

    def test_exec_launcher_refuses_symlink_and_script_outside_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            scripts = folder / "plugin" / "scripts"
            scripts.mkdir(parents=True)
            launcher = scripts / "launch_hook.sh"
            launcher.write_bytes((ROOT / "scripts/launch_hook.sh").read_bytes())
            launcher.chmod(0o700)
            local = scripts / "local.py"
            local.write_text("print('ran')\n")
            link = scripts / "link.py"
            link.symlink_to(local)
            outside = folder / "outside.py"
            outside.write_bytes(local.read_bytes())

            for target, expected in ((local, b"ran\n"), (link, b""), (outside, b""),
                                     (scripts / ".." / ".." / outside.name, b"")):
                with self.subTest(target=target):
                    result = subprocess.run([launcher, target], env={}, capture_output=True, timeout=5)
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, expected, b""))

    def test_exec_launcher_drops_loader_variable_names(self):
        loader_names = ("LD_PRELOAD", "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH")
        synthetic = dict.fromkeys(loader_names, "")
        synthetic["FNL_TEST_KEEP"] = "synthetic"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            launcher = folder / "launch_hook.sh"
            launcher.write_bytes((ROOT / "scripts/launch_hook.sh").read_bytes())
            launcher.chmod(0o700)
            script = folder / "probe.py"
            script.write_text("import json, os, sys\n"
                              "print(json.dumps([key for key in sys.argv[1:] if key in os.environ]))\n")
            result = subprocess.run([launcher, script, *synthetic], env=synthetic,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout), ["FNL_TEST_KEEP"])

    def test_name_version_and_description_match_across_hosts(self):
        for key in ("name", "version", "description"):
            self.assertEqual(len({d[key] for d in self.docs}), 1, key)

    def test_starter_text_uses_current_setup_commands(self):
        for path, doc in zip(MANIFESTS, self.docs):
            text = json.dumps(doc)
            for suffix in ("setup-instructions", "scan-agents", "set-mode"):
                self.assertNotIn("fnl-" + suffix, text, str(path))
        for prefix, doc in zip(("$", "/"), self.docs[1:]):
            self.assertIn(prefix + "setup scan", json.dumps(doc))
            self.assertIn(prefix + "setup mode", json.dumps(doc))

    def test_skill_counts_are_computed_from_the_folders(self):
        # The one place a skill count is checked: the manifests' descriptions and README state it,
        # every other text names no number, so adding a skill folder changes only those files.
        skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
        user_only = sum(1 for path in skills
                        if "\ndisable-model-invocation: true\n" in path.read_text().split("---", 2)[1])
        total, model = len(skills), len(skills) - user_only
        for path, doc in zip(MANIFESTS, self.docs):
            found = re.findall(r"\b(\d+) skills the model calls, (\d+) commands you type\b", doc["description"])
            self.assertEqual(found, [(str(model), str(user_only))], str(path))
        readme = (ROOT / "README.md").read_text()
        self.assertEqual(re.findall(r"\b(\d+) skill folders\b", readme), [str(total)])
        self.assertIn(f"**{total} skill folders**: {model} model-invoked skills and {user_only} marked user-only",
                      readme)
        self.assertEqual(re.findall(r"\b(\d+) alias folders\b", readme), [])

    def test_older_fnl_names_are_removed(self):
        # The fnl- aliases of the renamed skills were removed in 0.3.2 (owner decision, 16/11/2026).
        self.assertEqual(sorted(p.name for p in (ROOT / "skills").glob("fnl-*")), [])

    def test_no_alias_or_removed_skill_ships(self):
        # Owner decision 05/12/2026 (docs/specs/advisor-goal-and-verify.md): the four alias names and the unused
        # pause and restore-point skills were removed in 0.4.0, with no alias.
        aliases = [p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md") if alias_target(p.parent.name)]
        self.assertEqual(aliases, [])
        for gone in ("ask", "brb", "gtg", "session-hygiene", "pause", "restore-point"):
            self.assertFalse((ROOT / "skills" / gone).exists(), gone)
        # `checks` was renamed `verify` in 0.4.0, with no alias either.
        self.assertFalse((ROOT / "skills/checks").exists())
        self.assertIn("name: verify\n", (ROOT / "skills/verify/SKILL.md").read_text())

    def test_agents_match_the_folders(self):
        agents = {p.stem for p in (ROOT / "agents").glob("*.md")}
        # The navigator agent was retired in 0.4.0 (folded into `/advisor goal`).
        self.assertEqual(agents, {"reviewer", "security-reviewer"})
        readme = (ROOT / "README.md").read_text()
        ask = (ROOT / "skills/help/references/map.md").read_text()
        display = (ROOT / "agents/openai.yaml").read_text()
        for agent in agents:
            for public_text in (readme, ask, display):
                self.assertIn(agent, public_text)
        self.assertNotIn("navigator", display)
        for manifest in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json"):
            self.assertNotIn("navigator", (ROOT / manifest).read_text())

    def test_afk_is_the_user_only_away_skill_and_autopilot_is_gone(self):
        path = ROOT / "skills/afk/SKILL.md"
        _, frontmatter, body = path.read_text().split("---", 2)
        fields = dict(line.split(": ", 1) for line in frontmatter.strip().splitlines())
        self.assertEqual(fields["name"], path.parent.name)
        self.assertEqual(fields["disable-model-invocation"], "true")
        self.assertEqual(fields["argument-hint"], '"[start [hours]|stop|repos]"')
        self.assertIsNone(alias_target("afk"))
        self.assertIn("scripts/afk.py", body)
        # The old names are dropped, with no alias.
        for gone in ("autopilot", "fnl-autopilot", "fnl-afk", "fnl-brb", "brb"):
            self.assertFalse((ROOT / "skills" / gone / "SKILL.md").exists(), gone)

    def test_help_has_no_older_name_in_the_readme_intro(self):
        intro = (ROOT / "README.md").read_text().split("## Skills", 1)[0]
        for spelled in ("`ask`", "/ask", "$ask"):
            self.assertNotIn(spelled, intro)

    def test_verification_alias_is_gone_and_verify_is_model_invoked(self):
        self.assertFalse((ROOT / "skills/verification").exists())
        self.assertFalse((ROOT / "skills/fnl-verification").exists())
        main = (ROOT / "skills/verify/SKILL.md").read_text().split("---", 2)[1]
        self.assertIn("name: verify", main)
        self.assertNotIn("disable-model-invocation", main)

    def test_status_is_model_invoked_for_project_progress(self):
        self.assertFalse(user_only("status"))
        frontmatter = (ROOT / "skills/status/SKILL.md").read_text().split("---", 2)[1]
        self.assertIn("status report", frontmatter)
        self.assertIn("what is blocking", frontmatter)

    def test_afk_and_help_descriptions_are_valid_yaml_scalars(self):
        # A plain YAML scalar cannot contain ": "; the unquoted descriptions that already ship are older.
        for name in ("afk", "help"):
            text = (ROOT / "skills" / name / "SKILL.md").read_text()
            line = next(l for l in text.split("---", 2)[1].splitlines() if l.startswith("description: "))
            value = line[len("description: "):]
            if not (value.startswith('"') and value.endswith('"')):
                self.assertNotIn(": ", value, name)

    def test_model_invocable_skill_descriptions_stay_within_320_characters(self):
        # Every model-invocable description is loaded in every session (pack review of 17/11/2026, item 6).
        for path in sorted((ROOT / "skills").glob("*/SKILL.md")):
            head = path.read_text().split("---", 2)[1]
            if "disable-model-invocation: true" in head:
                continue
            line = next(l for l in head.splitlines() if l.startswith("description: "))
            with self.subTest(skill=path.parent.name):
                self.assertLessEqual(len(line[len("description: "):]), 320)

    def test_session_start_load_is_measured_from_the_files(self):
        # The product philosophy (05/12/2026) publishes the load at session start, not a skill count:
        # model-invocable skill descriptions, agent descriptions and the default session-start text,
        # characters / 4, rounded to hundreds, as the manifests and README state it.
        chars = 0
        for path in [*sorted((ROOT / "skills").glob("*/SKILL.md")), *sorted((ROOT / "agents").glob("*.md"))]:
            head = path.read_text().split("---", 2)[1]
            if "\ndisable-model-invocation: true\n" in head:
                continue
            line = next(l for l in head.splitlines() if l.startswith("description: "))
            chars += len(line[len("description: "):].strip('"'))
        # The hook finds account state through the password database, not HOME, so the child sees an empty
        # account only when that lookup points at the temporary folder too (review of PR 467).
        child = ("import pwd, runpy, sys\n"
                 "home, scripts, script = sys.argv[1:4]\n"
                 "real = pwd.getpwuid\n"
                 "pwd.getpwuid = lambda uid: pwd.struct_passwd((*real(uid)[:5], home, real(uid)[6]))\n"
                 "sys.path.insert(0, scripts)\n"
                 "sys.argv = [script]\n"
                 "runpy.run_path(script, run_name='__main__')\n")
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "PATH": os.environ.get("PATH", ""), "CLAUDE_PLUGIN_ROOT": str(ROOT)}
            done = subprocess.run([sys.executable, "-I", "-c", child, home, str(ROOT / "scripts"),
                                   str(ROOT / "scripts/session_start.py")], input="{}",
                                  capture_output=True, text=True, env=env, cwd=home, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = done.stdout
        self.assertTrue(out.strip())
        tokens = round((chars + len(out)) / 4, -2)
        stated = f"about {int(tokens):,} tokens at session start"
        for path, doc in zip(MANIFESTS, self.docs):
            self.assertIn(stated, doc["description"], str(path))
        self.assertIn(f"On Claude Code, at session start it loads about {int(tokens):,} tokens", (ROOT / "README.md").read_text())

    def test_description_length_fits_the_catalog_standard(self):
        # The shared catalog (finolabs/plugins) lists 120-160 characters and repeats them exactly.
        n = len(self.docs[0]["description"])
        self.assertTrue(120 <= n <= 160, n)


if __name__ == "__main__":
    unittest.main()
