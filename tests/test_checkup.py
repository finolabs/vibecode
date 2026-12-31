"""Bounded, read-only evidence for setup Check mode, using only fake host data."""

import datetime
import io
import importlib.util
import json
import os
import struct
import hashlib
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests.data_root_fixture import account
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/setup/scripts/checkup.py"
spec = importlib.util.spec_from_file_location("checkup", SCRIPT)
checkup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checkup)


class CheckupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # macOS's temporary directory may itself have symlinked ancestors.
        self.base = Path(self.tmp.name).resolve()
        self.home = self.base / "home"
        self.repo = self.base / "repo"
        self.bin = self.base / "bin"
        for path in (self.home, self.repo, self.bin):
            path.mkdir()
        account(self, self.home)
        self.env = {"HOME": str(self.home), "PATH": str(self.bin)}
        self.write(self.repo / ".git/info/exclude", ".finolabs/\n")

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def tree(self):
        return {str(p.relative_to(self.base)): (p.lstat().st_mode, p.lstat().st_mtime_ns,
                os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
                for p in self.base.rglob("*")}

    def run_check(self, *args):
        before = self.tree()
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], cwd=self.repo,
                                env=self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(before, self.tree(), "Check must not change the fixture tree")
        return result.stdout

    def data(self):
        return json.loads(self.run_check("--json"))

    def setup_item(self, name):
        return next(row for row in self.data()["setup"] if row["check"] == name)

    def test_doctor_reports_repo_registry_count_stale_and_unreadable_state(self):
        self.assertEqual(self.setup_item("repository registry")["reason"], "0 repositories")
        key = hashlib.sha256(str(self.repo).encode()).hexdigest()
        registry = self.write(self.home / ".finolabs/vibecode/repositories.json", json.dumps({
            "version": 1, "repositories": {key: {"name": self.repo.name, "checkout": str(self.repo),
                                                  "coordinator": None}}}))
        registry.chmod(0o600)
        self.assertEqual(self.setup_item("repository registry")["reason"], "1 repositories")
        (self.repo / ".git").rename(self.repo / "git-moved")
        self.assertIn("identity mismatch", self.setup_item("repository registry")["reason"])
        registry.chmod(0o644)
        self.assertIn("unreadable", self.setup_item("repository registry")["reason"])

    def agy_rules(self, *allow, extra=None):
        settings = {"permissions": {"allow": list(allow), **(extra or {})}}
        return self.write(self.home / ".gemini/antigravity-cli/settings.json", json.dumps(settings))

    def posting_rows(self):
        return [row for row in self.data()["setup"] if row["check"] == "antigravity posting rule"]

    def test_an_old_standing_relay_line_is_reported_for_removal(self):
        name = "standing relay line"
        self.write(self.repo / "CLAUDE.md", "## Reviews\n\nReviewers post their own reviews, replacing the standing relay.\n"
                                            "```\nStanding relay (owner): an example\n```\n")
        self.assertEqual([row for row in self.data()["setup"] if row["check"] == name], [])
        self.write(self.repo / "AGENTS.md", "## Reviews\n\n- **Standing relay** (owner, 2026-11-02): synthetic rule\n")
        row = self.setup_item(name)
        self.assertEqual(row["status"], "outdated")
        self.assertIn("AGENTS.md", row["reason"])
        self.assertIn("/setup instructions", row["reason"])
        self.assertNotIn("synthetic rule", row["reason"])

    def test_dispatch_rules_warn_for_present_families_without_current_rules(self):
        import claude_rules_setup
        home = self.home / '.claude'
        home.mkdir(exist_ok=True)
        current = ['Bash(synthetic current rule)']
        with mock.patch.object(checkup.shutil, 'which', side_effect=lambda name:
                               '/synthetic/bin/codex' if name == 'codex' else None), \
                mock.patch.object(claude_rules_setup, 'rules', return_value=current), \
                mock.patch.object(claude_rules_setup, 'dispatch_family', return_value='codex'):
            [row] = checkup.dispatch_rule_evidence(home, 'on')
            self.assertEqual(row['status'], 'warn')
            self.assertIn('codex', row['reason'])
            self.assertIn('/setup delegation', row['reason'])
            self.assertNotIn('antigravity', row['reason'])
            self.write(home / 'settings.json', json.dumps({'permissions': {'allow': current}}))
            [row] = checkup.dispatch_rule_evidence(home, 'on')
            self.assertEqual(row['status'], 'ok')

    def test_dispatch_rules_are_stale_when_sandbox_is_off(self):
        wrapper = ROOT / 'skills/delegate/scripts/delegate_env.py'
        child = '/synthetic/bin/codex exec'
        rules = [f'Bash(python3 -I {wrapper} --family codex --dispatch-id * -- {child} *)',
                 f'Bash(python3 -I {wrapper} --dispatch-id * --family codex -- {child} *)']
        self.write(self.home / '.claude/settings.json', json.dumps({'permissions': {'allow': rules}}))
        row = self.setup_item('claude dispatch rules')
        self.assertEqual(row['status'], 'warn')
        self.assertIn('0 current, 2 stale', row['reason'])
        self.assertIn('claude_rules_setup.py remove', row['reason'])
        self.assertNotIn(str(wrapper), row['reason'])

    def test_antigravity_posting_rule_to_a_moved_script_is_reported_without_paths(self):
        """A `post_review.py` allow-rule from before a rename points at nothing (owner, 28/11/2026): report only."""
        stale = self.base / "old-checkout/skills/review/scripts/post_review.py"
        secret_rule = "command(python3 -I /synthetic/private/tool.py)"
        settings = self.agy_rules(f"command(python3 -I {stale})", secret_rule, "command(git status)")
        before = settings.read_bytes()
        [row] = self.posting_rows()
        self.assertEqual(row["status"], "warn")
        self.assertEqual(row["reason"], "1 post_review.py rule points to no script of this install; "
                         "/setup project, review posting, replaces it")
        text = self.run_check()
        for leaked in (str(stale), "/synthetic/private", "git status"):
            self.assertNotIn(leaked, text)
        self.assertNotIn("/", row["reason"].replace("/setup", ""))
        self.assertEqual(settings.read_bytes(), before)

    def test_doctor_previews_moved_review_script_paths_without_writing(self):
        old = "skills/review-gate/scripts/"
        settings = self.agy_rules(f"command(python3 -I /synthetic/old/{old}post_review.py extra-argument)")
        before = settings.read_bytes()
        rows = checkup.review_path_evidence(
            f"## Reviews\n- Check: /synthetic/old/{old}merge_check.py extra-argument",
            [("Antigravity settings", settings)],
        )
        self.assertEqual([row["reason"] for row in rows], [
            "host config line 2: use skills/review/scripts/merge_check.py; offer after approval",
            "Antigravity settings allow rule 1: use skills/review/scripts/post_review.py; offer after approval",
        ])
        self.assertEqual(settings.read_bytes(), before)

    def test_antigravity_posting_rule_to_this_install_is_ok(self):
        current = (ROOT / "skills/review/scripts/post_review.py").resolve()
        self.agy_rules(f"command(python3 -I {current})", f"command(python3 -I {self.base}/gone/post_review.py)")
        [row] = self.posting_rows()
        self.assertEqual((row["status"], row["reason"]),
                         ("warn", "1 post_review.py rule points to no script of this install; "
                                  "/setup project, review posting, replaces it"))
        self.agy_rules(f"command(python3 -I {current})")
        [row] = self.posting_rows()
        self.assertEqual((row["status"], row["reason"]), ("ok", "1 post_review.py rule points to this install"))

    def test_no_settings_or_no_posting_rule_adds_no_row_and_bad_settings_are_unverified(self):
        self.assertEqual(self.posting_rows(), [])
        self.agy_rules("command(git status)", extra={"deny": ["command(python3 post_review.py)"]})
        self.assertEqual(self.posting_rows(), [])
        self.write(self.home / ".gemini/antigravity-cli/settings.json", "{not json")
        [row] = self.posting_rows()
        self.assertEqual((row["status"], row["reason"]), ("unverified", "Antigravity settings unreadable"))
        self.write(self.home / ".gemini/antigravity-cli/settings.json", json.dumps({"permissions": {"allow": "x"}}))
        [row] = self.posting_rows()
        self.assertEqual(row["status"], "unverified")

    def install_claude(self):
        self.write(self.bin / "claude", "#!/bin/sh\nexit 91\n").chmod(0o755)
        root = self.home / ".claude/plugins/cache/example/finolabs-vibecode/1.0.0"
        self.write(root / ".claude-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": "1.0.0",
            "hooks": "./.claude-plugin/hooks.json"}))
        self.write(root / ".claude-plugin/hooks.json", json.dumps({"hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": "never run"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "never run"}]}]}}))
        self.write(self.home / ".claude/plugins/installed_plugins.json", json.dumps({
            "plugins": {"finolabs-vibecode@example": [{"installPath": str(root)}]}}))
        return root

    def folder_marketplace(self, claude_home, version):
        """A directory marketplace: Claude loads the plugin in place, the registry keeps a stale snapshot."""
        live = self.base / "live-checkout"
        self.write(live / ".claude-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": version}))
        self.write(claude_home / "plugins/known_marketplaces.json", json.dumps({
            "example": {"source": {"source": "directory", "path": str(live)},
                        "installLocation": str(live)}}))
        return live

    def plugin_row(self, host="claude"):
        return next(r for r in self.data()["hosts"][host] if r["check"] == "plugin")

    def test_folder_marketplace_that_disagrees_with_the_registry_stays_unverified(self):
        self.install_claude()
        self.folder_marketplace(self.home / ".claude", "2.0.0-dev")
        row = self.plugin_row()
        self.assertEqual(row["status"], "unverified")
        self.assertIn("folder marketplace declares version 2.0.0-dev", row["reason"])
        self.assertIn("registry records 1.0.0", row["reason"])
        hooks = next(r for r in self.data()["hosts"]["claude"] if r["check"] == "hooks")
        self.assertIn("no explicit hook file", hooks["reason"])

    def test_hooks_row_names_the_folder_source_when_the_folder_declares_hooks(self):
        self.install_claude()
        live = self.folder_marketplace(self.home / ".claude", "2.0.0")
        self.write(live / ".claude-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": "2.0.0", "hooks": "./.claude-plugin/hooks.json"}))
        self.write(live / ".claude-plugin/hooks.json", json.dumps({"hooks": {
            "SessionStart": [{"hooks": []}], "Stop": [{"hooks": []}]}}))
        hooks = next(r for r in self.data()["hosts"]["claude"] if r["check"] == "hooks")
        self.assertIn("folder hook file", hooks["reason"])

    def test_folder_marketplace_with_matching_registry_version_adds_no_registry_note(self):
        self.install_claude()
        self.folder_marketplace(self.home / ".claude", "1.0.0")
        self.assertNotIn("registry records", self.plugin_row()["reason"])

    def test_folder_marketplace_with_unreadable_manifest_stays_unverified_not_missing(self):
        self.install_claude()
        live = self.folder_marketplace(self.home / ".claude", "2.0.0")
        (live / ".claude-plugin/plugin.json").write_text("not json")
        row = self.plugin_row()
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["reason"], "install recorded; version 1.0.0")

    def test_folder_marketplace_symlinked_manifest_is_unverified(self):
        self.install_claude()
        live = self.folder_marketplace(self.home / ".claude", "2.0.0")
        manifest = live / ".claude-plugin/plugin.json"
        target = self.base / "linked-manifest.json"
        manifest.rename(target)
        manifest.symlink_to(target)
        self.assertEqual(checkup.read_json(manifest), ("unverified", {}))
        self.assertIsNone(checkup.folder_install(self.home / ".claude/plugins", ["example"]))

    def test_shared_plugin_folder_is_read_only_if_its_target_is_safe(self):
        shared = self.base / "shared-build"
        self.write(shared / ".codex-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": "1.0.0"}))
        link = self.home / ".codex/plugins/cache/example/finolabs-vibecode"
        link.parent.mkdir(parents=True)
        link.symlink_to(shared)
        self.assertIn("version 1.0.0", self.plugin_row("codex")["reason"])
        for mode in (0o775, 0o757):
            shared.chmod(mode)
            self.assertIn("plugin folder link refused", self.plugin_row("codex")["reason"])
        link.unlink()
        link.symlink_to(self.base / "missing")
        self.assertIn("plugin folder link refused", self.plugin_row("codex")["reason"])

    def test_doctor_compares_each_recorded_plugin_version(self):
        self.install_claude()
        current = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["version"]
        for folder, manifest, value in (
            (".codex", ".codex-plugin", current),
            ("alternate", ".codex-plugin", "0.1.0"),
            (".gemini/config", ".antigravity-plugin", None),
        ):
            self.write(self.home / folder / "plugins/finolabs-vibecode" / manifest / "plugin.json",
                       json.dumps({"name": "finolabs-vibecode", "version": value}))
        self.write(self.home / ".finolabs/vibecode/host.md",
                   "## Quota probe\n- Quota probe: on\n- Date: 2026-11-01\n- Agents: codex\n"
                   f"- Codex home: default: {self.home / '.codex'}\n"
                   f"- Codex home: extra: {self.home / 'alternate'}\n")
        row = self.setup_item("install versions")
        for expected in (".claude: 1.0.0 (ahead)", f".codex: {current} (same)",
                         "extra: 0.1.0 (behind)", ".gemini: unknown (unknown)",
                         "2 installs differ; run /update in each"):
            self.assertIn(expected, row["reason"])

    def test_doctor_reports_a_stale_heavy_gate_for_each_claude_install(self):
        import heavy_gate_setup as gate
        install = self.install_claude()
        scripts = install / "scripts"
        launcher = self.write(scripts / "launch_hook.sh", "")
        hook = self.write(scripts / gate.HOOK, "")
        other = install.with_name("0.9.0") / "scripts"
        self.write(other / launcher.name, "")
        old_hook = self.write(other / hook.name, "")
        settings = self.home / ".claude/settings.json"

        def use(path):
            self.write(settings, json.dumps({"hooks": {"PreToolUse": [gate.group(gate.handler(path))]}}))

        use(hook)
        self.assertFalse(any(row["check"] == "heavy-job gate" for row in self.data()["setup"]))
        use(old_hook)
        self.assertIn("different plugin copy", self.setup_item("heavy-job gate")["reason"])
        same = self.base / "other" / "1.0.0" / "scripts"
        self.write(same / launcher.name, "")
        use(self.write(same / hook.name, ""))
        self.assertFalse(any(row["check"] == "heavy-job gate" for row in self.data()["setup"]))
        use(hook)
        launcher.unlink()
        row = self.setup_item("heavy-job gate")
        self.assertIn("file missing", row["reason"])
        self.assertIn("heavy_gate_setup.py preview --on", row["reason"])

    def test_claude_config_dir_selects_the_home_the_session_uses(self):
        other = self.home / ".claude-elsewhere"
        root = other / "plugins/cache/example/finolabs-vibecode/3.0.0"
        self.write(root / ".claude-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": "3.0.0"}))
        self.write(other / "plugins/installed_plugins.json", json.dumps({
            "plugins": {"finolabs-vibecode@example": [{"installPath": str(root)}]}}))
        self.write(self.bin / "claude", "#!/bin/sh\nexit 91\n").chmod(0o755)
        self.env["CLAUDE_CONFIG_DIR"] = str(other)
        self.assertIn("version 3.0.0", self.plugin_row()["reason"])
        self.env["CLAUDE_CONFIG_DIR"] = "relative/path"
        self.assertNotIn("version 3.0.0", self.plugin_row()["reason"])

    def test_other_claude_homes_are_listed_by_folder_name_with_recorded_version(self):
        for name, version in ((".claude-work", "0.5.0"), (".claude-omni", None)):
            home = self.home / name
            if version:
                root = home / "plugins/cache/example/finolabs-vibecode" / version
                self.write(root / ".claude-plugin/plugin.json", json.dumps({
                    "name": "finolabs-vibecode", "version": version}))
                self.write(home / "plugins/installed_plugins.json", json.dumps({
                    "plugins": {"finolabs-vibecode@example": [{"installPath": str(root)}]}}))
            else:
                (home / "plugins").mkdir(parents=True)
        row = self.setup_item("other claude homes")
        self.assertIn(".claude-work: version 0.5.0", row["reason"])
        self.assertIn(".claude-omni: no install record", row["reason"])
        self.assertNotIn(str(self.home), row["reason"])

    def test_other_claude_homes_are_found_among_hundreds_of_home_entries(self):
        for number in range(150):
            (self.home / f"d{number:03}").mkdir()
        root = self.home / ".claude-work/plugins/cache/example/finolabs-vibecode/0.5.0"
        self.write(root / ".claude-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": "0.5.0"}))
        self.write(self.home / ".claude-work/plugins/installed_plugins.json", json.dumps({
            "plugins": {"finolabs-vibecode@example": [{"installPath": str(root)}]}}))
        self.assertIn(".claude-work: version 0.5.0", self.setup_item("other claude homes")["reason"])

    def test_sibling_folders_without_plugins_and_symlinks_are_not_listed(self):
        (self.home / ".claude-science").mkdir()
        (self.home / ".claude-real/plugins").mkdir(parents=True)
        (self.home / ".claude-link").symlink_to(self.home / ".claude-real")
        row = self.setup_item("other claude homes")
        self.assertIn(".claude-real: no install record", row["reason"])
        self.assertNotIn("science", row["reason"])
        self.assertNotIn("link", row["reason"])

    def test_default_home_is_listed_when_the_selected_home_is_elsewhere(self):
        self.install_claude()
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        self.env["CLAUDE_CONFIG_DIR"] = str(elsewhere)
        self.assertIn(".claude: version 1.0.0", self.setup_item("other claude homes")["reason"])

    def test_claude_config_dir_also_selects_the_instruction_file(self):
        other = self.home / ".claude-elsewhere"
        self.write(other / "CLAUDE.md", "Use coding-router first.\n")
        self.env["CLAUDE_CONFIG_DIR"] = str(other)
        row = next(r for r in self.data()["hosts"]["claude"] if r["check"] == "instructions")
        self.assertEqual(row["status"], "ok")

    def other_install(self, name):
        family = "claude" if name.startswith(".claude") else "codex"
        root = self.home / name / "plugins/cache/example/finolabs-vibecode/0.5.0"
        self.write(root / f".{family}-plugin/plugin.json", json.dumps({"name": "finolabs-vibecode", "version": "0.5.0"}))
        if family == "claude":
            self.write(self.home / name / "plugins/installed_plugins.json", json.dumps({
                "plugins": {"finolabs-vibecode@example": [{"installPath": str(root)}]}}))

    def test_each_other_install_with_the_plugin_needs_its_own_instructions(self):
        for name in (".claude-alt", ".claude-bare", ".codex-alt", ".codex-bare"):
            self.other_install(name)
        (self.home / ".codex-unused").mkdir()
        self.write(self.home / ".claude-alt/CLAUDE.md", "Load coding-router first.\n")
        self.write(self.home / ".codex-alt/AGENTS.md", "Be brief.\n")
        row = self.setup_item("other installs' instructions")
        self.assertEqual(row["status"], "missing")
        for text in (".claude-alt: ok", ".claude-bare: no user file", ".codex-alt: no coding-router line",
                     ".codex-bare: no user file"):
            self.assertIn(text, row["reason"])
        self.assertNotIn("unused", row["reason"])
        self.assertNotIn(str(self.home), row["reason"])

    def test_an_install_that_names_only_a_retired_skill_is_not_ok(self):
        self.other_install(".claude-alt")
        self.write(self.home / ".claude-alt/CLAUDE.md", "Load the `fnl-coding-router` skill first.\n")
        row = self.setup_item("other installs' instructions")
        self.assertEqual(row["status"], "missing")
        self.assertIn(".claude-alt: names retired skills", row["reason"])
        self.write(self.home / ".claude-alt/CLAUDE.md", "Load `finolabs-vibecode:coding-router` first.\n")
        self.assertEqual(self.setup_item("other installs' instructions")["status"], "ok")

    def test_one_user_file_linked_into_another_install_counts(self):
        self.other_install(".codex-alt")
        self.write(self.home / ".codex/AGENTS.md", "Load coding-router first.\n")
        (self.home / ".codex-alt/AGENTS.md").symlink_to(self.home / ".codex/AGENTS.md")
        self.assertEqual(self.setup_item("other installs' instructions")["status"], "ok")

    def test_old_auto_instructions_report_fixed_remedy_for_each_install(self):
        self.other_install(".codex-alt")
        pointer = "Load coding-router first.\n\n"
        retired = (
            "Under Delegation mode `auto`, apply delegate before code, with a one-line reason per kept task.",
            "In auto, apply `delegate` \"Keep or hand off\" for each implementation task before any write.",
        )
        for line in retired:
            with self.subTest(line=line):
                self.write(self.home / ".claude/CLAUDE.md", pointer + line + " FIXTURE PRIVATE PROSE\n")
                self.write(self.home / ".codex-alt/AGENTS.md", pointer + line + " FIXTURE PRIVATE PROSE\n")
                data = self.data()
                current = next(r for r in data["hosts"]["claude"] if r["check"] == "instructions")
                other = next(r for r in data["setup"] if r["check"] == "other installs' instructions")
                self.assertEqual(current["status"], "outdated")
                self.assertEqual(other["status"], "outdated")
                for row in (current, other):
                    self.assertIn("/setup instructions", row["reason"])
                    self.assertNotIn("FIXTURE PRIVATE PROSE", row["reason"])
        current_text = (pointer + "Under Delegation mode `auto` the host writes the spec, routes and accepts.\n"
                        "\nIn `suggest`, keep a task with a one-line reason when the user declines a handoff.\n"
                        "\n```md\n" + retired[0] + "\n```\n")
        self.write(self.home / ".claude/CLAUDE.md", current_text)
        self.write(self.home / ".codex-alt/AGENTS.md", current_text)
        self.assertEqual(next(r for r in self.data()["hosts"]["claude"] if r["check"] == "instructions")["status"], "ok")
        self.assertEqual(self.setup_item("other installs' instructions")["status"], "ok")

    def test_a_load_limit_that_differs_from_the_host_config_is_reported(self):
        self.write(self.home / ".finolabs/vibecode/host.md", "# Host\n\n## Heavy jobs\n- Load limit: 30.01\n")
        self.write(self.home / ".claude/CLAUDE.md", "Run tests when the one-minute load average is at or below 30.\n")
        self.write(self.home / ".codex/AGENTS.md", "Run tests when the one-minute load average is at or below 25.\n")
        self.assertEqual([r["file"] for r in self.instruction_rows("I21")], ["~/.codex/AGENTS.md"])

    def test_a_load_average_poll_interval_is_not_a_limit(self):
        self.write(self.home / ".claude/CLAUDE.md",
                   "It reads the one-minute load average every 15 seconds.\n")
        self.assertEqual(self.instruction_rows("I21"), [])

    def test_other_claude_homes_row_absent_without_any_extra_home(self):
        self.assertFalse(any(r["check"] == "other claude homes" for r in self.data()["setup"]))

    def test_plugin_enablement_states_are_home_labels_and_inert_facts_only(self):
        for name, plugins in ((".claude", {"finolabs-vibecode@one": True}),
                              (".claude-work", {"finolabs-vibecode@another": False}),
                              (".claude-other", {"finolabs-vibecode-extra@one": True})):
            (self.home / name / "plugins").mkdir(parents=True)
            self.write(self.home / name / "settings.json", json.dumps({
                "enabledPlugins": {**plugins, "PRIVATE-other@market": True},
                "PRIVATE-setting": "PRIVATE-project-path"}))
        for args in ((), ("--json",)):
            output = self.run_check(*args)
            self.assertNotIn("PRIVATE", output)
        row = self.setup_item("claude plugin enablement")
        self.assertEqual(row, {"check": "claude plugin enablement", "status": "ok",
                              "reason": ".claude: enabled; .claude-other: absent; .claude-work: disabled"})

    def test_plugin_enablement_missing_invalid_or_unsafe_settings_are_unverified(self):
        path = self.home / ".claude/settings.json"
        self.assertEqual(self.setup_item("claude plugin enablement")["reason"], ".claude: unverified")
        for text in ("PRIVATE malformed", "[]", '{"enabledPlugins": []}',
                     '{"enabledPlugins": {"finolabs-vibecode@one": "PRIVATE"}}',
                     '{"enabledPlugins": {"finolabs-vibecode@one": 1}}',
                     '{"enabledPlugins": {"finolabs-vibecode@one": true, "finolabs-vibecode@two": false}}'):
            with self.subTest(text=text):
                self.write(path, text)
                row = self.setup_item("claude plugin enablement")
                self.assertEqual(row["status"], "unverified")
                self.assertEqual(row["reason"], ".claude: unverified")
        path.unlink()
        path.symlink_to(self.write(self.base / "outside-settings.json", "PRIVATE"))
        self.assertEqual(self.setup_item("claude plugin enablement")["reason"], ".claude: unverified")

    def test_plugin_enablement_absent_key_and_unreadable_file(self):
        path = self.write(self.home / ".claude/settings.json", "{}")
        self.assertEqual(self.setup_item("claude plugin enablement")["reason"], ".claude: absent")
        original = checkup.open_safe
        def denied(target, directory=False):
            if Path(target) == path:
                raise PermissionError("synthetic denial")
            return original(target, directory=directory)
        with mock.patch.object(checkup, "open_safe", side_effect=denied):
            rows = checkup.claude_plugin_enablement(self.home, self.home / ".claude")
        self.assertEqual(rows[0]["reason"], ".claude: unverified")

    def test_plugin_enablement_selected_home_keeps_default_and_hides_external_path(self):
        self.write(self.home / ".claude/settings.json", '{"enabledPlugins": {"finolabs-vibecode@one": true}}')
        other = self.base / "PRIVATE-project"
        self.write(other / "settings.json", '{"enabledPlugins": {"finolabs-vibecode@two": false}}')
        self.env["CLAUDE_CONFIG_DIR"] = str(other)
        row = self.setup_item("claude plugin enablement")
        self.assertEqual(row["reason"], ".claude: enabled; selected home: disabled")
        self.assertNotIn("PRIVATE", json.dumps(row))

    def inventory(self, date, names=("Claude Code", "Codex", "Antigravity", "ZCode")):
        return "## Agents on this machine\n\nCoordinator: Codex\n\n" + "\n".join(
            f"| {name} | yes | fake | unverified | {date} |"
            for name in names) + "\n"

    def ledger_entry(self, name):
        """Set this repository's ledger name in its own approved settings file, as the setter does."""
        import project_store as store
        store.write_setting(self.repo, 'ledger', name)

    def test_limits_report_effective_values_and_sources(self):
        # In process: a patched core count does not reach the child process that `run_check` starts.
        def limits():
            with mock.patch.object(os, "cpu_count", return_value=15), mock.patch.dict(os.environ, self.env, clear=True):
                return checkup.effective_limits(self.repo)

        defaults = limits()["values"]
        self.assertEqual(defaults, {
            "Load limit": {"value": 25, "source": "15 logical cores"},
            "Memory minimum GB": {"value": 4, "source": "built-in default"},
            "Unit test memory minimum GB": {"value": 1.5, "source": "built-in default"},
            "Unit test memory ceiling GB": {"value": 2, "source": "built-in default"},
            "Wait cap minutes": {"value": 40, "source": "built-in default"},
            "Rework limit": {"value": 4, "source": "built-in default"},
            "Fix-now cap": {"value": 5, "source": "built-in default"},
            "Parallel limit": {"value": 3, "source": "built-in default"},
            "Load guard": {"value": "off", "source": "built-in default"},
            "Light slots": {"value": 5, "source": "15 logical cores"},
            "Light load": {"value": 15, "source": "15 logical cores"},
            "Review test modules": {"value": 4, "source": "built-in default"},
            "PR size limit": {"value": 1500, "source": "built-in default"},
        })
        self.write(self.home / ".finolabs/vibecode/host.md",
                   "## Heavy jobs\n- Load limit: 12\n- Memory minimum GB: 6.5\n- Wait cap minutes: 21\n"
                   "- Wait cap minutes: 0\n- Load guard: on\n- Unit test memory minimum GB: 1.25\n"
                   "## Reviews\n- Rework limit: 3\n- Fix-now cap: 4\n")
        override = self.write(self.base / "override.md", "## Heavy jobs\n- Load limit: 55\n")
        self.env["ORCHESTRATION_HOST_CONFIG"] = str(override)
        import project_store as store
        store.write_setting(self.repo, "parallel", "6")
        block = limits()
        configured = block["values"]
        self.assertEqual(configured, {
            "Load limit": {"value": 12, "source": "host config line 2"},
            "Memory minimum GB": {"value": 6.5, "source": "host config line 3"},
            "Unit test memory minimum GB": {"value": 1.25, "source": "host config line 7"},
            "Unit test memory ceiling GB": {"value": 2, "source": "built-in default"},
            "Wait cap minutes": {"value": 21, "source": "host config line 4"},
            "Rework limit": {"value": 3, "source": "host config line 9"},
            "Fix-now cap": {"value": 4, "source": "host config line 10"},
            "Parallel limit": {"value": 6, "source": "project settings (.finolabs/vibecode/settings.json)"},
            "Load guard": {"value": "on", "source": "host config line 6"},
            "Light slots": {"value": 5, "source": "15 logical cores"},
            "Light load": {"value": 12, "source": "host config line 2, capped by load limit"},
            "Review test modules": {"value": 4, "source": "built-in default"},
            "PR size limit": {"value": 1500, "source": "built-in default"},
        })
        text = "\n".join(checkup.limit_lines(block))
        for name, reading in configured.items():
            value = reading["value"]
            rendered = format(value, "g") if isinstance(value, (int, float)) else value
            self.assertIn(f"{name}={rendered} ({reading['source']})", text)
        # The printed report carries the same block; only the core count is this machine's own.
        printed = self.run_check()
        self.assertIn("\nlimits: ", printed)
        for name, reading in self.data()["limits"]["values"].items():
            if "logical core" not in reading["source"]:
                self.assertEqual(reading, configured[name])
            value = reading["value"]
            rendered = format(value, "g") if isinstance(value, (int, float)) else value
            self.assertIn(f"{name}={rendered} ({reading['source']})", printed)

    def test_settings_limits_report_machine_provenance_and_defaults(self):
        import settings

        data_root = self.home / ".finolabs/vibecode"
        self.write(data_root / "host.md", "## Reviews\n- Rework limit: 4\n- Fix-now cap: 7\n"
                   "## Heavy jobs\n- Load limit: 12\n")
        path = self.write(data_root / "settings.json", json.dumps({
            "schema": 1, "converted": "2026-12-01", "reviews": {"rework_limit": 3},
            "heavy_jobs": {"limits": {"load": 18, "light_slots": 1}, "load_guard": {"enabled": True}},
        }))
        path.chmod(0o600)
        with mock.patch.object(settings, "_TEST_JSON_PATH", True), mock.patch.object(os, "cpu_count", return_value=8), \
                mock.patch.dict(os.environ, self.env, clear=True):
            values = checkup.effective_limits(self.repo)["values"]
        self.assertEqual(values["Rework limit"], {"value": 3, "source": "machine settings"})
        self.assertEqual(values["Fix-now cap"], {"value": 5, "source": "built-in default"})
        self.assertEqual(values["Load limit"], {"value": 18, "source": "machine settings"})
        self.assertEqual(values["Light slots"], {"value": 1, "source": "machine settings"})
        self.assertEqual(values["Light load"], {"value": 8, "source": "8 logical cores"})
        self.assertEqual(values["Load guard"], {"value": "on", "source": "machine settings"})

    def test_duplicate_heavy_sections_keep_last_valid_floor_and_disable_load_guard(self):
        self.write(self.home / ".finolabs/vibecode/host.md",
                   "## Heavy jobs\n- Load guard: on\n- Unit test memory minimum GB: 1\n"
                   "## Heavy jobs\n- Unit test memory minimum GB: 1.5\n- Unit test memory minimum GB: 99\n"
                   "- Unit test memory ceiling GB: 3\n- Unit test memory ceiling GB: 5\n")
        values = self.data()["limits"]["values"]
        self.assertEqual(values["Unit test memory minimum GB"], {"value": 1.5, "source": "host config line 5"})
        self.assertEqual(values["Load guard"], {"value": "off", "source": "built-in default"})
        self.assertEqual(values["Unit test memory ceiling GB"], {"value": 3, "source": "host config line 7"})

    def test_load_guard_row_comes_from_the_dispatch_reader(self):
        # The doctor shows what delegate_env.py would do with the same text.
        for text, reading in (
                ("## Heavy jobs\n- Load guard: off\n", {"value": "off", "source": "host config line 2"}),
                ("## Heavy jobs\n- Load guard: on\n- Load guard: on\n", {"value": "off", "source": "built-in default"}),
                ("## Heavy jobs\n- Load guard: on\n- Load guard limit: 0\n",
                 {"value": "off", "source": "built-in default"}),
                ("## Heavy jobs\n```md\n- Load guard: on\n```\n", {"value": "off", "source": "built-in default"}),
                ("# Host\n## Heavy jobs\n\n- Load guard: on\n- Load guard minutes: 2\n",
                 {"value": "on", "source": "host config line 4"})):
            with self.subTest(text=text):
                self.write(self.home / ".finolabs/vibecode/host.md", text)
                self.assertEqual(self.data()["limits"]["values"]["Load guard"], reading)

    def test_only_approved_in_checkout_check_scripts_can_warn_of_a_load_gate(self):
        import checks_list as cl
        import project_store as store
        for name, script in (
                ("uptime.sh", "uptime\n"),
                ("sysctl.py", "reading = 'vm.loadavg'\n"),
                ("number.js", "const MAX_LOAD = 12;\n"),
                ("normal.sh", "python3 -m unittest tests.test_x\n")):
            self.write(self.repo / name, script)
        outside = self.write(self.base / "outside.sh", "uptime\n")
        (self.repo / "linked.sh").symlink_to(outside)
        raw = cl.render_project([
            ["shell", ["./uptime.sh"]], ["kernel", ["python3", "-I", "sysctl.py"]],
            ["threshold", ["node", "number.js"]], ["normal", ["./normal.sh"]],
            ["outside", [str(outside)]], ["link", ["./linked.sh"]],
        ], False)
        self.write(self.repo / ".finolabs/vibecode/checks.json", raw.decode())
        self.assertEqual(self.data()["limits"]["wrapper_warnings"], [])
        identity = store.identity_digest(self.repo)
        cl.write_approved(identity[:8], hashlib.sha256(raw).hexdigest(), identity)
        self.assertEqual(self.data()["limits"]["wrapper_warnings"], ["shell", "kernel", "threshold"])
        self.assertIn("\nlimits warning: possible load gate in approved check wrappers: shell, kernel, threshold\n",
                      self.run_check())

    def test_doctor_warns_only_for_an_approved_list_without_tests(self):
        import checks_list as cl
        import project_store as store

        identity = store.identity_digest(self.repo)
        raw = cl.render_project([["test", ["npm", "run", "lint"]]], False)
        path = self.write(self.repo / ".finolabs/vibecode/checks.json", raw.decode())
        self.assertNotIn("no recognized test command", self.run_check())
        cl.write_approved(identity[:8], hashlib.sha256(raw).hexdigest(), identity)
        self.assertIn("no recognized test command", self.run_check())
        raw = cl.render_project([["verify", ["go", "test", "./..."]]], False)
        path.write_bytes(raw)
        cl.write_approved(identity[:8], hashlib.sha256(raw).hexdigest(), identity)
        self.assertNotIn("no recognized test command", self.run_check())

    def test_host_settings_are_never_read_and_ledger_mismatch_never_shows_values(self):
        host = self.home / '.finolabs/vibecode/host.md'
        import project_progress as pp
        code = pp.repository_code(self.repo)
        self.write(host, '## Project progress\n- Ledger project: PRIVATE repo other\n- Task file: PRIVATE.md\n'
                        '## Project settings\n- %s ledger: PRIVATE repo other\n- aaaaaaaa unknown: PRIVATE\n' % code)
        self.write(host.with_name('ledger.jsonl'), json.dumps(dict(event='start', project='PRIVATE repo other')) + '\n')
        output = self.run_check('--json')
        self.assertNotIn('PRIVATE', output)
        rows = json.loads(output)['setup']
        self.assertFalse(any(r['check'] in ('project settings', 'deprecated ledger', 'deprecated tasks') for r in rows))
        self.assertTrue(any(r['check'] == 'ledger-project mismatch' for r in rows))
        before = host.read_bytes()
        self.ledger_entry('PRIVATE repo other')
        self.assertEqual(host.read_bytes(), before)
        self.assertFalse(any(r['check'] == 'ledger-project mismatch' for r in self.data()['setup']))

    def test_ledger_mismatch_requires_similar_project_and_no_entry(self):
        host = self.home / '.finolabs/vibecode/host.md'
        import project_store as store
        for names, entry, expected in [
                ([], None, False), (['unrelated'], None, False),
                (['PRIVATE-REPO'], None, True), (['REPO'], None, True),
                (['rep'], None, False), (['repo', 'PRIVATE-REPO'], None, False),
                (['PRIVATE-REPO'], 'missing-alias', False)]:
            with self.subTest(names=names, entry=entry):
                store.write_setting(self.repo, 'ledger', entry)
                self.write(host.with_name('ledger.jsonl'), ''.join(
                    json.dumps(dict(event='start', project=name)) + '\n' for name in names))
                rows = self.data()['setup']
                self.assertEqual(any(r['check'] == 'ledger-project mismatch' for r in rows), expected)
        # Substring in the other direction also qualifies, with a four-character minimum.
        store.write_setting(self.repo, 'ledger', None)
        self.repo = self.repo.rename(self.repo.with_name('private-repo-worktree'))
        self.write(host.with_name('ledger.jsonl'), json.dumps(dict(event='start', project='PRIVATE-REPO')) + '\n')
        self.assertTrue(any(r['check'] == 'ledger-project mismatch' for r in self.data()['setup']))

    def test_broken_settings_report_setup_again_and_skip_the_folder_heuristic(self):
        host = self.home / '.finolabs/vibecode/host.md'
        import project_store as store
        store.write_setting(self.repo, 'ledger', 'PRIVATE alias')
        self.write(host.with_name('ledger.jsonl'), json.dumps(dict(event='start', project='PRIVATE-REPO')) + '\n')
        self.assertFalse(any(r['check'] in ('ledger-project mismatch', 'project settings')
                             for r in self.data()['setup']))
        settings = self.repo / '.finolabs/vibecode/settings.json'
        settings.write_bytes(settings.read_bytes() + b' ')
        output = self.run_check('--json')
        self.assertNotIn('PRIVATE', output)
        rows = json.loads(output)['setup']
        self.assertFalse(any(r['check'] == 'ledger-project mismatch' for r in rows))
        found = [r for r in rows if r['check'] == 'project settings']
        self.assertEqual(found, [checkup.item('project settings', 'unverified', 'project settings need setup again')])

    def test_invalid_progress_section_preserves_checkup_report(self):
        for text in ('## Project progress\n## Project progress\n',
                     '## Project progress\n```markdown\nPRIVATE unfinished\n'):
            with self.subTest(text=text):
                self.write(self.home / '.finolabs/vibecode/host.md', text)
                report = self.data()
                rows = report['setup']
                self.assertTrue(any(r['check'] == 'project progress' and 'invalid' in r['reason'] for r in rows))
                self.assertTrue(any(r['check'] == 'host config' for r in rows))
                self.assertNotIn('inspection unavailable', json.dumps(report))
                self.assertNotIn('PRIVATE', json.dumps(report))

    def test_missing_stale_recent_and_invalid_inventory(self):
        self.assertEqual(self.setup_item("agents inventory")["status"], "missing")
        config = self.home / ".finolabs/vibecode/host.md"
        today = datetime.date.today()
        self.write(config, self.inventory((today - datetime.timedelta(days=31)).isoformat()))
        row = self.setup_item("agents inventory")
        self.assertEqual(row["status"], "missing")
        self.assertIn("stale", row["reason"])
        config.write_text(self.inventory((today - datetime.timedelta(days=30)).isoformat()))
        self.assertEqual(self.setup_item("agents inventory")["status"], "ok")
        config.write_text(self.inventory("unverified"))
        self.assertEqual(self.setup_item("agents inventory")["status"], "unverified")
        # An inventory written before ZCode existed has three rows and stays valid.
        config.write_text(self.inventory(today.isoformat(), ("Claude Code", "Codex", "Antigravity")))
        self.assertEqual(self.setup_item("agents inventory")["status"], "ok")
        config.write_text(self.inventory(today.isoformat(), ("Claude Code", "Codex", "ZCode")))
        self.assertEqual(self.setup_item("agents inventory")["status"], "unverified")
        config.unlink()
        outside = self.write(self.base / "outside.md", self.inventory(today.isoformat()))
        config.symlink_to(outside)
        self.assertEqual(self.setup_item("agents inventory")["status"], "unverified")

    def test_retired_pointers_in_user_and_project_context(self):
        for suffix, path in (("committee", self.home / ".claude/CLAUDE.md"),
                             ("coordinator-sessions", self.home / ".codex/AGENTS.override.md"),
                             ("knowledge", self.repo / "AGENTS.md"),
                             ("setup-instructions", self.home / ".claude/CLAUDE.md"),
                             ("scan-agents", self.home / ".codex/AGENTS.md"),
                             ("set-mode", self.repo / "AGENTS.md")):
            with self.subTest(name=suffix):
                self.write(path, "Use fnl-" + suffix + ".\n")
                row = self.setup_item("retired skill pointers")
                self.assertEqual(row["status"], "missing")
                self.assertIn("fnl-" + suffix, row["reason"])
                path.unlink()
        self.assertEqual(self.setup_item("retired skill pointers")["status"], "ok")


    def test_retired_skill_mentions_only_flag_instruction_lines(self):
        old = "fnl-" + "knowledge"
        alias = "restore-point"
        self.write(self.repo / "AGENTS.md", f"- 2026-11-02: /{old} was replaced by /help.\n"
                   f"`{alias}` was replaced by /help.\n"
                   f"- 2026-11-03: We used ${old} for review.\n"
                   f"A guide might use `{alias}` in an example.\n")
        data = self.data()
        self.assertFalse(any(r["check"] == "old skill names" for r in data["setup"]))
        self.assertEqual(next(r for r in data["setup"] if r["check"] == "retired skill pointers")["status"], "ok")
        self.assertFalse([row for row in self.instruction_rows("I14") if row["status"] == "warn"])

        self.write(self.repo / "AGENTS.md", f"/{old}\nRun `{alias}`.\nInvoke ${old} next.\n")
        self.assertIn(old, self.setup_item("retired skill pointers")["reason"])
        self.assertIn(alias, self.setup_item("old skill names")["reason"])
        self.assertEqual({row["line"] for row in self.instruction_rows("I14")}, {1, 2, 3})

    def test_old_fnl_skill_names_are_listed_with_their_new_names(self):
        # The fnl- names were removed in 0.3.2, so a file that names one points at nothing.
        self.write(self.repo / "AGENTS.md", "Use fnl-coding-router, then fnl-ask.\nfnl-review markers stay.\n")
        self.write(self.home / ".claude/CLAUDE.md", "Use fnl-ask for help.\n")
        row = self.setup_item("old skill names")
        self.assertEqual(row["status"], "missing")
        for pair in ("fnl-coding-router -> coding-router", "fnl-ask -> help"):
            self.assertIn(pair, row["reason"])
        self.assertIn("instruction files must use the new names (old names no longer load)", row["reason"])
        self.assertNotIn("fnl-review ", row["reason"])
        rows = [r for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name"]
        self.assertEqual(sorted((r["file"], r["line"], r["status"]) for r in rows),
                         [("AGENTS.md", 1, "warn"), ("AGENTS.md", 1, "warn"), ("~/.claude/CLAUDE.md", 1, "warn")])
        self.assertIn("fnl-coding-router: use coding-router", {r["reason"] for r in rows})
        (self.repo / "AGENTS.md").unlink()
        (self.home / ".claude/CLAUDE.md").unlink()
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "old skill names"])

    def test_renamed_names_cover_every_removed_alias(self):
        # The fnl- aliases were removed in 0.3.2; every older name still maps to the skill files must use.
        self.assertEqual(list((ROOT / "skills").glob("fnl-*")), [])
        self.assertEqual(len(checkup.RENAMED), 35)
        for old in ("review-gate", "security-review-gate", "ui-review-gate"):
            self.assertEqual(checkup.RENAMED[old], "review")
        self.assertTrue({"fnl-setup", "fnl-ask", "fnl-gtg", "session-hygiene", "autopilot", "brb"} <= set(checkup.RENAMED))
        # Skills removed in 0.4.0 have no successor; plain ask and pause stay out as everyday words.
        for gone in ("gtg", "restore-point", "fnl-gtg", "fnl-pause", "fnl-restore-point"):
            self.assertEqual(checkup.RENAMED[gone], checkup.GONE)
        self.assertNotIn("ask", checkup.RENAMED)
        self.assertNotIn("pause", checkup.RENAMED)
        self.assertEqual(checkup.RENAMED["fnl-security-reviewer"], "security-reviewer")
        # The navigator agent and role were retired in 0.4.0; both names point at the advisor's goal mode.
        self.assertEqual((checkup.RENAMED["navigator"], checkup.RENAMED["fnl-navigator"]), ("advisor", "advisor"))
        self.assertFalse((ROOT / "agents/navigator.md").exists())
        self.assertTrue((ROOT / "agents/security-reviewer.md").is_file())
        self.assertEqual((checkup.RENAMED["session-hygiene"], checkup.RENAMED["fnl-session-hygiene"]), ("tidy", "tidy"))
        self.assertEqual((checkup.RENAMED["autopilot"], checkup.RENAMED["fnl-autopilot"]), ("afk", "afk"))
        for old, new in checkup.RENAMED.items():
            if new == checkup.GONE:
                continue
            self.assertTrue((ROOT / "skills" / new / "SKILL.md").is_file() or (ROOT / "agents" / (new + ".md")).is_file(), new)

    def test_session_hygiene_and_autopilot_are_listed_with_tidy_and_afk(self):
        self.write(self.repo / "AGENTS.md", "Invoke session-hygiene, then fnl-session-hygiene.\nRun /autopilot start.\n")
        row = self.setup_item("old skill names")
        self.assertEqual(row["status"], "missing")
        for pair in ("session-hygiene -> tidy", "fnl-session-hygiene -> tidy", "autopilot -> afk"):
            self.assertIn(pair, row["reason"])
        self.assertIn("instruction files must use the new names (old names no longer load)", row["reason"])
        rows = {r["reason"] for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name"}
        self.assertEqual(rows, {"session-hygiene: use tidy", "fnl-session-hygiene: use tidy", "autopilot: use afk"})
        # A skill removed in 0.4.0 is listed with no replacement.
        self.write(self.repo / "AGENTS.md", "Type /gtg before a restart; run /restore-point first.\n")
        rows = {r["reason"] for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name"}
        self.assertEqual(rows, {"gtg: removed in 0.4.0", "restore-point: removed in 0.4.0"})
        # tidy and afk themselves are not old names.
        self.write(self.repo / "AGENTS.md", "Invoke tidy; type /afk start.\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "old skill names"])

    def test_the_checks_skill_is_listed_as_verify_in_its_explicit_forms(self):
        # `checks` was renamed `verify` in 0.4.0; a command, the backticked name or a script path names it.
        self.write(self.repo / "AGENTS.md", "Invoke `checks` before done.\nRun /checks.\n"
                   "Run python3 plugin/skills/checks/scripts/checks.py run.\n")
        row = self.setup_item("old skill names")
        self.assertEqual(row["status"], "missing")
        self.assertIn("checks -> verify", row["reason"])
        rows = [r for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name"]
        self.assertEqual(sorted(r["line"] for r in rows), [1, 2, 3])
        self.assertEqual({r["reason"] for r in rows}, {"checks: use verify"})
        self.assertEqual(checkup.RENAMED["fnl-checks"], "verify")
        # The plain word, the stored data names and the new name are not old names.
        self.write(self.repo / "AGENTS.md", "Run the checks; keep .finolabs/vibecode/checks.json and "
                   "state/checks-receipts.\nInvoke `verify`; run /setup verify.\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "old skill names"])

    def test_the_old_setup_checks_step_points_to_setup_verify_in_both_views(self):
        self.write(self.repo / "AGENTS.md", "Run /setup checks.\nThen $finolabs-vibecode:setup checks.\n")
        row = self.setup_item("old skill names")
        self.assertEqual(row["status"], "missing")
        self.assertIn("setup checks -> /setup verify", row["reason"])
        rows = [r for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name"]
        self.assertEqual(sorted(r["line"] for r in rows), [1, 2])
        self.assertEqual({r["reason"] for r in rows}, {"setup checks: use /setup verify"})
        # The new step and the setup command alone are not old names.
        self.write(self.repo / "AGENTS.md", "Run /setup verify, or /setup.\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "old skill names"])

    def test_an_explicit_retired_ask_or_pause_command_is_listed_in_both_views(self):
        self.write(self.repo / "AGENTS.md", "Run /pause before a restart.\nUse $ask for plugin help.\n"
                   "Type /finolabs-vibecode:pause. Then $finolabs-vibecode:ask.\n")
        row = self.setup_item("old skill names")
        self.assertEqual(row["status"], "missing")
        self.assertIn("ask -> help", row["reason"])
        self.assertIn("pause: removed in 0.4.0", row["reason"])
        self.assertIn("instruction files must use the new names", row["reason"])
        self.assertIn("remove the entries removed in 0.4.0: they have no replacement", row["reason"])
        rows = sorted((r["line"], r["reason"]) for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name")
        self.assertEqual(rows, [(1, "pause: removed in 0.4.0"), (2, "ask: use help"),
                                (3, "ask: use help"), (3, "pause: removed in 0.4.0")])
        # With only removed skills, the summary asks for removal, not new names.
        self.write(self.repo / "AGENTS.md", "Run /pause before a restart.\n")
        reason = self.setup_item("old skill names")["reason"]
        self.assertNotIn("must use the new names", reason)
        self.assertIn("remove the entries removed in 0.4.0: they have no replacement", reason)
        # Ordinary prose that uses the words is not a command.
        self.write(self.repo / "AGENTS.md", "Ask before you pause a job. Pause, then ask; and/or ask. See docs/ask and "
                   "scripts/pause.py, https://example.com/ask, a /paused run and $asking.\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "old skill names"])
        self.assertFalse([r for r in self.instruction_rows("I14") if r["pattern"] == "old-skill-name"])

    def test_delegation_never_set_up_is_reported_not_failed(self):
        config = self.home / ".finolabs/vibecode/host.md"
        self.write(config, "## Delegation mode\n- suggest\n\n## Routing\n- on\n")
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "ok")
        self.assertTrue(row["reason"].startswith("delegation not set up; /setup delegation sets it up"))
        self.assertNotIn("required headings absent", row["reason"])
        # Set up, then a section lost: missing, naming the heading.
        self.write(config, "\n".join("## " + h for h in sorted(checkup.HEADINGS - {"Codex"})) + "\n")
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "missing")
        self.assertIn("required headings absent: Codex", row["reason"])

    def test_leftover_legacy_host_settings_have_one_row_with_the_fix(self):
        config = self.home / ".finolabs/vibecode/host.md"
        self.write(config, "## Checks\n- repo: zq-check\n\n## Project progress\n- Ledger project: zq-name\n")
        row = self.setup_item("legacy host settings")
        self.assertEqual(row["status"], "missing")
        self.assertEqual(row["reason"], "no longer read: ## Checks, Ledger project:/Task file: lines; set again per "
                         "repository (/setup project), then delete by hand")
        self.assertNotIn("zq-", json.dumps(self.data()))
        self.write(config, "## Routing\n- on\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "legacy host settings"])

    def test_agent_roles_beside_a_matrix_is_named_in_the_legacy_row(self):
        config = self.home / ".finolabs/vibecode/host.md"
        matrix = "## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5; roles code-review\n"
        self.write(config, "## Agent roles\n- judge: zq-value\n\n" + matrix)
        row = self.setup_item("legacy host settings")
        self.assertEqual(row, {"check": "legacy host settings", "status": "missing", "reason":
                               "no longer read: ## Agent roles beside the matrix; the matrix holds roles and the judge, "
                               "so delete Agent roles by hand"})
        self.write(config, "## Checks\n- repo: zq-check\n\n## Agent roles\n- judge: jev\n\n" + matrix)
        self.assertEqual(self.setup_item("legacy host settings")["reason"],
                         "no longer read: ## Checks, ## Agent roles beside the matrix; set again per repository "
                         "(/setup project), then delete by hand; the matrix holds roles and "
                         "the judge, so delete Agent roles by hand")
        self.assertNotIn("zq-", json.dumps(self.data()))
        # Without a matrix the host config row reports it with the conversion, not this row.
        self.write(config, "## Agent roles\n- judge: jev\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "legacy host settings"])

    def test_agent_levels_beside_a_matrix_is_named_in_the_legacy_row(self):
        config = self.home / ".finolabs/vibecode/host.md"
        matrix = "## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n- codex: levels 1-5; roles code-review\n"
        self.write(config, "## Agent levels\n- Consent: yes (2026-10-01)\n- zqagent: levels 1-2\n\n" + matrix)
        row = self.setup_item("legacy host settings")
        self.assertEqual(row, {"check": "legacy host settings", "status": "missing", "reason":
                               "no longer read: ## Agent levels beside the matrix; the matrix holds levels, "
                               "so delete Agent levels by hand"})
        self.assertNotIn("zqagent", json.dumps(self.data()))
        # A fenced example is not a section; without a matrix the host config row reports it instead.
        self.write(config, "```\n## Agent levels\n```\n\n" + matrix)
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "legacy host settings"])
        self.write(config, "## Agent levels\n- Consent: no\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "legacy host settings"])

    def test_route_judgment_is_named_in_the_legacy_row_with_migrate(self):
        config = self.home / ".finolabs/vibecode/host.md"
        self.write(config, "## Route judgment\n- Judge: zq-judge\n- Instruction check: on\n")
        row = self.setup_item("legacy host settings")
        self.assertEqual(row, {"check": "legacy host settings", "status": "missing", "reason":
                               "no longer read: ## Route judgment; /setup delegation (migrate) moves its "
                               "Instruction check line and removes it"})
        self.assertNotIn("zq-", json.dumps(self.data()))
        self.write(config, "```\n## Route judgment\n```\n## Instruction check\n- Instruction check: on\n")
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "legacy host settings"])

    def test_codex_handover_band_shows_the_effective_value(self):
        for pair, expected in ((None, "85%"), ("70 88", "70%"), ("98 60", "85%")):
            with self.subTest(pair=pair):
                if pair:
                    self.write(self.home / ".finolabs/vibecode/host.md", f"## Compaction stop\nNudge bands: {pair}\n")
                self.assertIn("Codex handover band=" + expected, self.setup_item("effective settings")["reason"])

    def test_contradictory_compaction_settings_get_a_row_with_names_only(self):
        settings = self.home / ".claude/settings.json"
        self.write(settings, json.dumps({"autoCompactWindow": 400000, "theme": "zq-theme"}))
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "compaction settings"])
        self.write(self.repo / ".claude/settings.local.json", json.dumps({"autoCompactEnabled": False}))
        self.env["DISABLE_AUTO_COMPACT"] = "zq-value"
        row = self.setup_item("compaction settings")
        self.assertEqual(row["status"], "missing")
        self.assertEqual(row["reason"], "a compaction window is set, but autoCompactEnabled is false in local "
                         "settings; DISABLE_AUTO_COMPACT is set; turn auto-compaction on or remove the window")
        self.assertNotIn("zq-", json.dumps(self.data()))
        # Without a window there is nothing to contradict.
        settings.unlink()
        self.assertFalse([r for r in self.data()["setup"] if r["check"] == "compaction settings"])

    def test_quota_config_names_each_broken_family_without_running_anything(self):
        import quota_probe
        config = self.home / ".finolabs/vibecode/host.md"
        self.assertIsNone(checkup.quota_config())
        self.write(config, "## Quota probe\n- Quota probe: on\n- Date: 2026-11-01\n- Agents: agy, codex\n")
        with mock.patch.object(quota_probe, "checked_executable",
                               side_effect=[quota_probe.ProgramRefused("command missing"),
                                            quota_probe.ProgramRefused("mode")]) as checked, \
                mock.patch.object(quota_probe.subprocess, "run") as run, \
                mock.patch.object(quota_probe.subprocess, "Popen") as popen:
            self.assertEqual(checkup.quota_config(), ("config: agy command missing, codex mode", True))
        run.assert_not_called()
        popen.assert_not_called()
        self.assertEqual([c.args[0] for c in checked.call_args_list], ["agy", "codex"])
        self.write(config, "## Quota probe\n- Quota probe: off\n")
        self.assertIsNone(checkup.quota_config())

    def test_doctor_explains_a_valid_version_bound_desktop_node(self):
        import sandbox_policy
        import settings
        node = str(self.base / "Cellar/node/1.2.3/bin/node")
        sandbox = {"srt": Path("/synthetic/bin/srt"), "version": "1.0.0",
                   "desktop": [node, "/synthetic/bin/runner"]}
        with mock.patch.object(settings, "load"), mock.patch.object(settings, "sandbox", return_value=sandbox), \
                mock.patch.object(sandbox_policy, "every_writable", return_value=[]), \
                mock.patch.object(sandbox_policy, "check_srt"), \
                mock.patch.object(sandbox_policy, "check_desktop"), \
                mock.patch.object(sandbox_policy, "PLATFORMS", {sys.platform}):
            _, rows = checkup.sandbox_evidence()
        self.assertEqual(rows[0]["status"], "unverified")
        self.assertIn("versioned paths are expected for Antigravity desktop Node", rows[0]["reason"])
        self.assertIn("run /setup delegation after a package update moves it", rows[0]["reason"])

    def test_doctor_reports_a_missing_version_bound_desktop_node(self):
        import sandbox_policy
        import settings
        node = str(self.base / "Cellar/node/1.2.3/bin/node")
        sandbox = {"srt": Path("/synthetic/bin/srt"), "version": "1.0.0",
                   "desktop": [node, "/synthetic/bin/runner"]}
        with mock.patch.object(settings, "load"), mock.patch.object(settings, "sandbox", return_value=sandbox), \
                mock.patch.object(sandbox_policy, "every_writable", return_value=[]), \
                mock.patch.object(sandbox_policy, "check_srt"), \
                mock.patch.object(sandbox_policy, "check_desktop", side_effect=ValueError), \
                mock.patch.object(sandbox_policy, "PLATFORMS", {sys.platform}):
            _, rows = checkup.sandbox_evidence()
        self.assertEqual(rows[0]["status"], "missing")
        self.assertIn("the recorded Antigravity desktop command is missing or no longer passes its path checks", rows[0]["reason"])
        self.assertIn("/setup delegation", rows[0]["reason"])
        self.assertNotIn("after a package update", rows[0]["reason"])
        self.assertNotIn("tied to one package version", rows[0]["reason"])

    def test_missing_host_config(self):
        self.assertEqual(self.setup_item("host config")["status"], "missing")

    def test_instruction_length_is_measured_without_content(self):
        self.write(self.repo / "AGENTS.md", "A synthetic instruction.\n" * 201)
        rows = self.data().get("instructions", {}).get("results", [])
        self.assertTrue(any(r["id"] == "I1" and r["status"] == "fail"
                            and r["file"] == "AGENTS.md" and r["line"] == 201
                            and r["pattern"] == "line-limit" for r in rows))

    def test_missing_agent_skills_block(self):
        self.write(self.repo / "AGENTS.md", "# Project\n")
        self.assertEqual(self.setup_item("agent skills")["status"], "missing")

    def test_required_headings_and_override(self):
        config = self.write(self.base / "custom.md", "## Limits\n## Coordinators and reach\n")
        self.env["ORCHESTRATION_HOST_CONFIG"] = str(config)
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "missing")
        self.assertIn("Briefs folder", row["reason"])
        self.assertNotIn("Agent roles", row["reason"])
        for heading in checkup.MACHINE_HEADINGS:
            self.assertNotIn(heading, row["reason"])
        config.write_text("\n".join("## " + h for h in sorted(checkup.HEADINGS)))
        self.assertEqual(self.setup_item("host config")["status"], "ok")
        template = (ROOT / "skills/delegate/references/host-template.md").read_text()
        self.assertEqual(checkup.HEADINGS, set(re.findall(r"^## (.+)$", template, re.M)) - {"Effort preference", "ZCode", "Machine rules", "Plugin builds"})
        self.assertNotIn("ZCode", checkup.HEADINGS)  # host configs written before ZCode stay complete
        self.assertNotIn("Limits", checkup.HEADINGS)  # retired in 0.2.5: a host config without it is complete
        config.write_text("\n".join("## " + h for h in sorted(checkup.HEADINGS)) + "\n## Machine rules\n")
        self.assertEqual(self.setup_item("host config")["status"], "ok")
        for heading in ("Briefs folder", "Dispatch marker"):
            with self.subTest(heading=heading):
                config.write_text("\n".join("## " + h for h in sorted(checkup.HEADINGS - {heading})))
                row = self.setup_item("host config")
                self.assertEqual(row["status"], "missing")
                self.assertEqual(row["reason"], "required headings absent: " + heading)

    def test_prose_only_host_config_is_complete(self):
        """Settings-file parts 5 and 8.2: a new install with no machine sections reads as defaults."""
        config = self.home / ".finolabs/vibecode/host.md"
        prose = "# Host\n\nKeep this.\n\n" + "\n".join("## " + h for h in sorted(checkup.HEADINGS)) + "\n"
        self.write(config, prose)
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "ok")
        self.assertTrue(row["reason"].startswith("required headings present; values not validated"))
        self.assertFalse(checkup.HEADINGS & checkup.MACHINE_HEADINGS)
        for heading in sorted(checkup.MACHINE_HEADINGS):
            with self.subTest(heading=heading):
                self.write(config, prose + "## " + heading + "\n")
                self.assertEqual(self.setup_item("host config")["status"], "ok")
        # Machine sections alone still show that delegation was set up, so the prose sections are reported.
        self.write(config, "## Coordinators and reach\n")
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "missing")
        # The matrix state follows the headings list (checkup reports the assignment matrix since 0.4.0).
        self.assertTrue(row["reason"].startswith("required headings absent: " + ", ".join(sorted(checkup.HEADINGS))))

    def test_settings_heading_check_uses_areas_not_stale_markdown_or_override(self):
        import settings

        root = self.home / ".finolabs/vibecode"
        prose = ("## Briefs folder\n## Dispatch marker\n## Claude Code\n## Codex\n## Antigravity\n")
        stale = prose + "## Review posting\n"
        self.write(root / "host.md", stale)
        document = {"schema": 1, "converted": "2026-12-01", "reach": {}, "instruction_check": {},
                    "delegate_environment": {}}
        path = root / "settings.json"
        with mock.patch.object(settings, "_TEST_JSON_PATH", True):
            for present in (False, True):
                if present:
                    document["review_posting"] = {}
                    self.write(root / "host.md", prose)
                self.write(path, json.dumps(document)).chmod(0o600)
                snap = settings.load(canonical_only=True)
                row = checkup.heading_check("ok", "## Unrelated override\n", snap)
                # An absent area is the machine settings row's finding, never a missing host heading.
                self.assertEqual(row, {"check": "host config", "status": "ok",
                                       "reason": "required headings present; values not validated"})

    def test_a_converted_file_without_the_two_unused_areas_is_complete(self):
        class Snap:
            source, converted, coinciding, collision = "settings", False, False, None
            absent = {"agent_snapshot", "setup_features"}

            def state(self, area):
                return "missing" if area in self.absent else "settings"

        snap = Snap()
        row = checkup.settings_evidence(snap)
        self.assertEqual(row["status"], "ok", row)
        self.assertNotIn("missing", row["reason"])
        self.assertNotIn("rollback", row["reason"])
        snap.absent = snap.absent | {"delegation"}  # an area the plugin reads still counts
        row = checkup.settings_evidence(snap)
        self.assertEqual(row["status"], "missing", row)
        self.assertIn("settings missing: delegation", row["reason"])

    def test_assignment_matrix_states_and_fixed_reasons(self):
        config = self.home / ".finolabs/vibecode/host.md"
        legacy = "\n".join("## " + h for h in sorted(checkup.HEADINGS)) + "\n"
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: jev\n"
                  "- codex: levels 1-5; roles code-review\n- claudezz: levels 2-4; roles navigator\n")
        present = "required headings present; values not validated; assignments: "
        self.write(config, legacy)
        row = self.setup_item("host config")
        self.assertEqual(row, {"check": "host config", "status": "ok", "reason": present +
                               "matrix absent; roles unset, judge host"})
        # Retired 13/11/2026: a legacy roles section without a matrix sets nothing and points to the conversion.
        self.write(config, legacy + "## Agent roles\n- code review: codex\n- judge: jev\n")
        self.assertEqual(self.setup_item("host config"), {"check": "host config", "status": "missing", "reason": present +
                         "roles: missing; matrix absent and Agent roles no longer read, so roles are unset and the "
                         "judge is host; /setup delegation (migrate) converts it"})
        self.write(config, legacy + matrix)
        self.assertEqual(self.setup_item("host config"), {"check": "host config", "status": "ok", "reason": present +
                         "matrix valid; 2 agents; judge host (jev retired); roles assigned: code-review, advisor; "
                         "navigator retired, read as advisor"})
        # Retired 15/11/2026 (0.3.1): a legacy levels section sets no levels; beside a matrix the legacy row names it.
        self.write(config, legacy + "## Agent levels\n" + matrix)
        self.assertEqual(self.setup_item("host config")["reason"],
                         present + "matrix valid; 2 agents; judge host (jev retired); roles assigned: code-review, advisor; "
                         "navigator retired, read as advisor")
        self.write(config, legacy + "## Agent levels\n- Consent: yes (2026-10-01)\n- codex: levels 1-4\n")
        self.assertEqual(self.setup_item("host config"), {"check": "host config", "status": "missing", "reason": present +
                         "levels: missing; matrix absent and Agent levels no longer read, so levels are unset and the "
                         "judge is host; /setup delegation (migrate) converts it"})
        self.write(config, legacy + "## Agent roles\n- judge: jev\n## Agent levels\n- Consent: no\n")
        self.assertIn("matrix absent and Agent roles and Agent levels no longer read, so roles and levels are unset",
                      self.setup_item("host config")["reason"])
        # Invalid, even with a valid legacy section: unset, with each fixed reason and never the offending text.
        self.write(config, legacy + matrix + "- gemini: levels 1-2\n- codex: levels 1-5\n")
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "missing")
        self.assertIn("assignments: matrix invalid (unknown agent, duplicate agent); roles and judge unset, "
                      "reviews not routed, judge falls to the host model", row["reason"])
        self.assertNotIn("gemini", json.dumps(self.data()))
        # Without its own yes consent: unset as well.
        self.write(config, legacy + "## Assignment matrix\n- Consent: no\n- Judge: host\n")
        row = self.setup_item("host config")
        self.assertEqual(row["status"], "missing")
        self.assertIn("assignments: matrix without consent; roles and judge unset", row["reason"])

    def test_doctor_previews_the_borrowed_review_without_writing(self):
        from tests.decision_matrix_fixture import host
        config = self.home / ".finolabs/vibecode/host.md"
        self.write(config, host(["claude: levels 1-5; roles code-review", "codexalt: levels 3-3"]))
        row, = [row for row in self.data()["setup"] if row["check"] == "review level gaps"]
        self.assertIn("author=claude code/docs/ui L2 -> L3 codexalt gpt-6.2-sol effort=medium", row["reason"])
        self.assertNotIn("code/docs/ui L3 -> L3", row["reason"])
        self.write(config, "## Assignment matrix\n- broken row\n")
        self.assertNotIn("review level gaps", [row["check"] for row in self.data()["setup"]])

    def test_e2a_doctor_reader_views_from_settings(self):
        from tests.settings_e2a_fixture import stored_settings
        root = self.home / ".finolabs/vibecode"
        malformed = "## Project progress\n## Project progress\n"
        self.write(root / "host.md", malformed + "## Instruction check\n- Instruction check: off\n")
        warning = checkup.item("project progress", "unverified", "invalid Project progress section")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIn(warning, checkup.project_tracking(malformed, self.repo))
            self.assertFalse(checkup.instruction_consent())
            with stored_settings(root, project_progress={"enabled": True}, instruction_check={"enabled": True},
                                 heavy_jobs={"limits": {"load": 33}, "load_guard": {"enabled": True}}):
                self.assertNotIn(warning, checkup.project_tracking(malformed, self.repo))
                self.assertTrue(checkup.instruction_consent())
                values = checkup.effective_limits(self.repo)["values"]
                self.assertEqual(values["Load limit"], {"value": 33.0, "source": "machine settings"})
                self.assertEqual(values["Load guard"], {"value": "on", "source": "machine settings"})

    def test_a_decision_matrix_in_force_replaces_the_legacy_roles(self):
        """Part E7: with `decision-matrix.json` in force, doctor never reports the legacy roles as effective."""
        from tests.decision_matrix_fixture import machine, reach
        config = self.home / ".finolabs/vibecode/host.md"
        legacy = "\n".join("## " + h for h in sorted(checkup.HEADINGS - {"Agents on this machine",
                                                                         "Coordinators and reach"})) + "\n"
        self.write(config, legacy + machine() + reach())
        matrix = self.home / ".finolabs/vibecode/decision-matrix.json"
        self.write(matrix, (ROOT / "tests/fixtures/decision-matrix-example.json").read_text())
        matrix.chmod(0o600)
        reason = self.setup_item("host config")["reason"]
        self.assertIn("assignments: decision-matrix.json in force; the assignment matrix and its roles are not read",
                      reason)
        self.assertNotIn("roles unset", reason)

    def test_doctor_names_routed_installs_missing_a_config_folder(self):
        from tests.decision_matrix_fixture import host

        config = self.home / ".finolabs/vibecode/host.md"
        routed = host(["claude: levels 1-5", "claudealt: levels 1-5",
                       "codex: levels 1-5", "codexalt: levels 1-5"])
        self.write(config, routed)
        quota = self.setup_item("quota")
        self.assertEqual(quota["status"], "missing")
        self.assertIn("claudealt", quota["reason"])
        self.assertIn("codexalt", quota["reason"])
        self.assertIn("/setup quota", quota["reason"])

        alternate = self.home / "alternate"
        alternate.mkdir(mode=0o700)
        self.write(config, routed + "## Quota probe\n- Quota probe: on\n- Date: 2026-11-01\n- Agents: codex\n"
                   f"- Codex home: default: {self.home / '.codex'}\n"
                   f"- Codex home: alt: {alternate}\n")
        quota = self.setup_item("quota")
        self.assertIn("claudealt", quota["reason"])
        self.assertNotIn("codexalt", quota["reason"])

    def test_template_keeps_prose_sections_and_points_to_the_settings_file(self):
        template = (ROOT / "skills/delegate/references/host-template.md").read_text()
        headings = re.findall(r"^## (.+)$", template, re.M)
        expected = ['Machine rules', 'Effort preference', 'Briefs folder', 'Plugin builds', 'Dispatch marker',
                    'Claude Code', 'Codex', 'Antigravity', 'ZCode']
        self.assertEqual(headings, expected)
        self.assertTrue(all('`' not in heading and len(heading) <= 60 for heading in headings))
        self.assertIn('`settings.json` beside this file', template)
        self.assertIn('A new install starts with this prose and no machine sections', template)
        self.assertIn('keeps those sections in its own `host.md`', template)
        self.assertNotIn('## Assignment matrix', template)
        self.assertFalse(checkup.instruction_consent(template))

    def test_effective_settings_and_enforcement_limits(self):
        self.env.update(FNL_DELEGATION_MODE="auto", FNL_ROUTING="off")
        self.assertIn("delegation mode=auto; routing=off", self.setup_item("effective settings")["reason"])
        rows = self.data()["hosts"]
        for host, expected in (("claude", "continuation reminders"), ("codex", "user trust"),
                               ("agy", "static always-on rule")):
            row = next(r for r in rows[host] if r["check"] == "mode enforcement")
            self.assertEqual(row["status"], "unverified")
            self.assertIn(expected, row["reason"])

    def fake_python(self, body):
        # macOS checks a new executable at its first run, so one run with a guard argument happens here, untimed.
        path = self.write(self.base / "python3", '#!/bin/sh\n[ "$1" = "--fnl-warm" ] && exit 0\n' + body)
        path.chmod(0o755)
        subprocess.run([str(path), "--fnl-warm"], check=True, timeout=30)
        return str(path)

    def test_the_gate_check_uses_the_launchers_interpreters_in_its_order(self):
        launcher = (ROOT / "scripts/launch_hook.sh").read_text()
        self.assertEqual(re.search(r"for python in (.+); do", launcher)[1].split(), list(checkup.HOOK_PYTHONS))
        for path in (checkup.SYSTEM_PYTHON, checkup.MACOS_FOLDER, checkup.TOOLS_PYTHON):
            self.assertIn(path, launcher)
        present = self.fake_python("exit 0\n")
        with mock.patch.object(checkup, "HOOK_PYTHONS", (str(self.base / "absent"), present, "/synthetic/later")):
            self.assertEqual(checkup.hook_python(), present)
        with mock.patch.multiple(checkup, HOOK_PYTHONS=(present,), SYSTEM_PYTHON=present, MACOS_FOLDER=str(self.base)):
            for tools, expected in ((str(self.base / "absent"), None), (present, present)):
                with self.subTest(tools=tools), mock.patch.object(checkup, "TOOLS_PYTHON", tools):
                    self.assertEqual(checkup.hook_python(), expected)
            with mock.patch.multiple(checkup, MACOS_FOLDER=str(self.base / "absent"), TOOLS_PYTHON=str(self.base / "absent")):
                self.assertEqual(checkup.hook_python(), present)

    def test_the_gate_row_is_ok_only_when_the_gate_loads(self):
        no_decision = "the gate makes no decision"
        for body, status, words in (
            ("echo 3.9.6\nexit 1\n", "missing", ("Python 3.9.6", no_decision)),
            ("exit 1\n", "missing", ("does not run", no_decision)),
            ("echo 3.9.6\nexec sleep 30\n", "unverified", ("did not finish",)),
            ("echo 3.9.6\necho loaded\n", "ok", ("Python 3.9.6",)),
        ):
            with self.subTest(body=body), mock.patch.object(checkup, "HOOK_PYTHONS", (self.fake_python(body),)), \
                    mock.patch.object(checkup, "GATE_SECONDS", 0.5):
                [row] = checkup.auto_gate_evidence("on")
                self.assertEqual((row["check"], row["status"]), ("auto gate", status), row["reason"])
                for word in words:
                    self.assertIn(word, row["reason"])
                short = row["reason"].replace(str(self.base / "python3"), "/opt/homebrew/bin/python3")
                self.assertLessEqual(len(short), checkup.REASON_LIMIT)
        with mock.patch.object(checkup, "HOOK_PYTHONS", ()):
            [row] = checkup.auto_gate_evidence("on")
        self.assertEqual(row["status"], "missing")
        self.assertIn("no Python", row["reason"])
        self.assertIn(no_decision, row["reason"])
        self.assertEqual(checkup.auto_gate_evidence("off"), [])

    def test_the_gate_check_loads_the_real_gate_and_writes_nothing(self):
        self.assertFalse([row for row in self.data()["setup"] if row["check"] == "auto gate"])
        self.write(self.home / ".finolabs/vibecode/host.md", "## Auto gate\n\non\n\n## Delegation mode\n\nauto\n")
        # The account fixture rewrites direct runs of sys.executable, so a wrapper starts it.
        python = self.fake_python(f'exec {shlex.quote(sys.executable)} "$@"\n')
        with mock.patch.object(checkup, "HOOK_PYTHONS", (python,)):
            [row] = checkup.auto_gate_evidence("on")
        self.assertEqual(row["status"], "ok", row["reason"])
        broken = self.base / "plugin/scripts"
        self.write(broken / "auto_gate_hook.py", "")
        self.write(broken / "auto_gate.py", "raise TypeError('synthetic')\n")
        before = self.tree()
        with mock.patch.object(checkup, "HOOK_PYTHONS", (python,)):
            [row] = checkup.auto_gate_evidence("on", broken)
        self.assertEqual(row["status"], "missing")
        self.assertIn("Python " + ".".join(map(str, sys.version_info[:3])), row["reason"])
        self.assertNotIn("synthetic", row["reason"])
        self.assertEqual(self.tree(), before)
        self.assertEqual(checkup.auto_gate_evidence("on", self.base / "none")[0]["status"], "unverified")
        # The doctor's own row, in process so the wrapper is the interpreter it finds, whatever Python runs the tests.
        with mock.patch.object(checkup, "HOOK_PYTHONS", (python,)), mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(Path, "cwd", return_value=self.repo):
            [row] = [r for r in checkup.collect()["setup"] if r["check"] == "auto gate"]
        self.assertEqual(row["status"], "ok", row["reason"])

    def test_load_guard_state_uses_only_canonical_consent_and_the_off_switch(self):
        self.env['ORCHESTRATION_HOST_CONFIG'] = str(self.write(self.base / 'decoy.md', '## Heavy jobs\n- Load guard: on\n'))
        self.assertIn('load guard=off', self.setup_item('effective settings')['reason'])
        root = self.home / '.finolabs/vibecode'
        self.write(root / 'host.md', '## Heavy jobs\n- Load guard: on\n')
        on, off = {"value": "on", "source": "host config line 2"}, {"value": "off", "source": "built-in default"}
        # The limits row and the effective settings row come from the same reader and never disagree.
        for env, state, row in (({}, 'on', on), ({'FNL_LOAD_GUARD': 'OFF'}, 'off', off)):
            with self.subTest(env=env):
                self.env.pop('FNL_LOAD_GUARD', None)
                self.env.update(env)
                data = self.data()
                reason = next(item for item in data['setup'] if item['check'] == 'effective settings')['reason']
                self.assertIn(f'load guard={state}', reason)
                self.assertEqual(data['limits']['values']['Load guard'], row)
        del self.env['FNL_LOAD_GUARD']
        self.write(root / 'root.json', '{}')
        data = self.data()
        self.assertIn('load guard=off', next(item for item in data['setup'] if item['check'] == 'effective settings')['reason'])
        self.assertEqual(data['limits']['values']['Load guard'], off)

    def test_unverified_runtime_never_becomes_ok(self):
        self.install_claude()
        self.write(self.home / ".claude/CLAUDE.md", "Start coding with coding-router.\n")
        data = self.data()
        for rows in data["hosts"].values():
            for row in rows:
                if row["check"] in {"runtime", "compaction"}:
                    self.assertEqual(row["status"], "unverified")
        self.assertEqual(data["setup"][-1]["status"], "unverified")
        self.assertIn("not proof that it runs", data["principle"])
        rows = {r["check"]: r for r in data["hosts"]["claude"]}
        self.assertEqual(rows["plugin"]["status"], "ok")
        self.assertIn("1.0.0", rows["plugin"]["reason"])
        self.assertEqual(rows["hooks"]["status"], "ok")
        self.assertIn("declarations only", rows["hooks"]["reason"])

    def test_cache_is_not_an_install_record(self):
        root = self.install_claude()
        (self.home / ".claude/plugins/installed_plugins.json").unlink()
        row = self.data()["hosts"]["claude"][1]
        self.assertEqual(row["status"], "unverified")
        self.assertIn("1.0.0", row["reason"])
        self.write(root / ".claude-plugin/hooks.json", '{"hooks":{"SessionStart":[]}}')
        self.assertEqual(self.data()["hosts"]["claude"][2]["status"], "missing")

    def test_precompact_declaration_never_proves_delivery(self):
        root = self.install_claude()
        path = root / ".claude-plugin/hooks.json"
        config = json.loads(path.read_text())
        for declared in (False, True):
            with self.subTest(declared=declared):
                if declared:
                    config["hooks"]["PreCompact"] = [{"hooks": [{"type": "command", "command": "never run"}]}]
                path.write_text(json.dumps(config))
                row = self.data()["hosts"]["claude"][2]
                self.assertEqual(row["status"], "ok")
                self.assertIn("PreCompact declared" if declared else "PreCompact not declared (optional)", row["reason"])
                self.assertIn("delivery unverified", row["reason"])

    def test_session_title_declaration_never_proves_delivery(self):
        root = self.install_claude()
        path = root / ".claude-plugin/hooks.json"
        config = json.loads(path.read_text())
        shipped = json.loads((ROOT / ".claude-plugin/hooks.json").read_text())
        config["hooks"]["UserPromptSubmit"] = [None, {"hooks": "bad"}]
        for declared in (False, True):
            if declared:
                config["hooks"]["UserPromptSubmit"].extend(shipped["hooks"]["UserPromptSubmit"])
            path.write_text(json.dumps(config))
            row = self.data()["hosts"]["claude"][2]
            self.assertEqual(row["status"], "ok")
            self.assertIn("session title hook declared" if declared else "session title hook not declared", row["reason"])
            self.assertIn("delivery unverified", row["reason"])

    def test_antigravity_hook_support_stays_unverified(self):
        self.write(self.home / ".gemini/config/hooks.json", json.dumps({
            "finolabs-vibecode": {"SessionStart": [{"type": "command", "command": "never run"}]}}))
        row = self.data()["hosts"]["agy"][2]
        self.assertEqual(row["status"], "unverified")
        self.assertIn("SessionStart", row["reason"])
        self.assertIn("Stop/PreCompact support unverified", row["reason"])

    def test_manifest_cannot_redirect_hook_reads_outside_plugin(self):
        root = self.install_claude()
        self.write(root / ".claude-plugin/plugin.json", json.dumps({
            "name": "finolabs-vibecode", "version": "1.0.0", "hooks": "../../hooks.json"}))
        row = self.data()["hosts"]["claude"][2]
        self.assertEqual(row["status"], "unverified")
        self.assertIn("outside inspected metadata", row["reason"])

    def test_symlinked_file_and_directory_not_followed(self):
        outside = self.write(self.base / "outside/AGENTS.md", "## Agent skills\nfnl-coding-router\n")
        (self.repo / "AGENTS.md").symlink_to(outside)
        self.assertEqual(self.setup_item("agent skills")["status"], "unverified")
        (self.home / ".codex").symlink_to(outside.parent, target_is_directory=True)
        self.assertEqual(self.data()["hosts"]["codex"][3]["status"], "unverified")
        with mock.patch("os.read", side_effect=AssertionError("must not read target")):
            self.assertEqual(checkup.read(self.repo / "AGENTS.md"), ("unverified", ""))

    def test_only_known_metadata_is_read_and_no_writes(self):
        self.install_claude()
        self.write(self.home / ".env", "never read this")
        self.write(self.home / ".aws/credentials", "never read this")
        before = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        self.run_check()
        self.assertEqual(before, {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()})
        self.assertEqual(checkup.read(self.home / ".env")[0], "unverified")
        self.assertEqual(checkup.read(self.home / ".aws/credentials")[0], "unverified")

    def test_exit_zero_on_bad_metadata_arguments_and_inspection_error(self):
        self.write(self.home / ".claude/plugins/installed_plugins.json", "invalid json")
        self.run_check()
        self.run_check("--unknown")
        with mock.patch.object(checkup, "collect", side_effect=OSError), \
                mock.patch.object(sys, "argv", [str(SCRIPT)]), mock.patch("builtins.print"):
            self.assertEqual(checkup.main(), 0)

    def test_output_cap_and_json_parity(self):
        self.install_claude()
        text = self.run_check("--full")
        self.assertLessEqual(len(text.splitlines()), 40)
        data = self.data()
        expected = [data["principle"]]
        for host, rows in [*data["hosts"].items(), ("setup", data["setup"])]:
            expected.extend(f'{host} / {r["check"]}: {r["status"]} - {r["reason"]}' for r in rows
                            if host == "setup" or r["check"] not in {"runtime", "compaction"})
        limits = checkup.limit_lines(data["limits"])
        expected.extend(limits)
        # The instruction block gets what is left of forty lines, at most twelve findings.
        expected.extend(checkup.instruction_lines(data["instructions"], max(1, min(12, 40 - len(expected) - 1))))
        self.assertEqual(text.splitlines(), expected)
        for rows in [*data["hosts"].values(), data["setup"]]:
            self.assertTrue(all(r["status"] in {"ok", "missing", "unverified", "default", "relocated", "invalid"} for r in rows))

    def test_short_report_folds_ok_rows_and_names_every_check(self):
        self.install_claude()
        text, full, data = self.run_check(), self.run_check("--full"), self.data()
        self.assertLess(len(text.encode()), min(4096, len(full.encode())))
        for host, rows in [*data["hosts"].items(), ("setup", data["setup"])]:
            for row in rows:
                if host != "setup" and row["check"] in {"runtime", "compaction"}:
                    continue
                name = f'{host} / {row["check"]}'
                self.assertIn(name, text)
                if row["status"] != "ok":
                    self.assertIn(f'{name}: {row["status"]} - {row["reason"][:checkup.REASON_LIMIT].rstrip()}', text)

    def test_legacy_host_config_does_not_supply_consent(self):
        headings = "\n".join("## " + h for h in sorted(checkup.HEADINGS))
        legacy = self.write(self.home / ".config/finolabs-vibecode/host.md", headings)
        self.env.pop("XDG_CONFIG_HOME", None)
        self.assertEqual(self.setup_item("host config")["status"], "missing")
        self.write(self.home / ".finolabs/vibecode/host.md", "## Coordinators and reach\n")
        self.assertEqual(self.setup_item("host config")["status"], "missing")
        legacy.unlink()

    def test_review_adoption_inside_the_generated_paragraph(self):
        skill = (ROOT / "skills/setup/references/core.md").read_text()
        paragraph = next(line for line in skill.splitlines() if line.startswith("This repository uses the finolabs-vibecode skills."))
        self.write(self.repo / "AGENTS.md", "## Agent skills\n\n" + paragraph + "\n")
        self.assertEqual(self.setup_item("review adoption")["status"], "ok")

    def test_review_posting_authority_requires_the_clause_in_agent_skills(self):
        adoption = 'Pull requests follow `review` "Pull requests"'
        clause = "reviewers may post code, security, docs and UI reviews"
        for suffix, expected in (
            (".\n", "missing"),
            (f".\n\n## Examples\n\n{adoption}; {clause}.\n", "missing"),
            (f"; {clause}.\n", "ok"),
        ):
            with self.subTest(expected=expected, suffix=suffix):
                self.write(self.repo / "AGENTS.md", f"## Agent skills\n\nUses finolabs-vibecode.\n{adoption}{suffix}")
                rows = {row["check"]: row["status"] for row in self.data()["setup"]}
                self.assertEqual(rows["review adoption"], "ok")
                self.assertEqual(rows.get("review posting authority"), expected)

    def test_repo_adoption_and_user_instruction_pointers(self):
        self.write(self.repo / "CLAUDE.md", "## Agent skills\n\nUses finolabs-vibecode.\n"
                   "Pull requests follow `review` \"Pull requests\".\n")
        self.assertEqual(self.setup_item("agent skills")["status"], "ok")
        self.assertEqual(self.setup_item("review adoption")["status"], "ok")
        custom = self.base / "custom-codex"
        self.env["CODEX_HOME"] = str(custom)
        self.write(custom / "AGENTS.md", "Start coding work with coding-router.\n")
        self.assertEqual(self.data()["hosts"]["codex"][3]["status"], "ok")

    def test_symlinked_path_folder_is_unverified(self):
        target = self.base / "real-bin"
        target.mkdir()
        (self.bin / "linked").symlink_to(target, target_is_directory=True)
        self.env["PATH"] = str(self.bin / "linked")
        self.assertEqual(self.data()["hosts"]["claude"][0]["status"], "unverified")

    def test_worktree_common_exclude(self):
        (self.repo / ".git/info/exclude").unlink()
        (self.repo / ".git/info").rmdir()
        (self.repo / ".git").rmdir()
        common = self.base / "main/.git"
        worktree = common / "worktrees/check"
        self.write(worktree / "commondir", "../..\n")
        self.write(common / "info/exclude", ".finolabs/\n")
        self.write(self.repo / ".git", "gitdir: " + str(worktree) + "\n")
        self.assertEqual(self.setup_item("local exclude")["status"], "ok")

    def index(self, *names):
        data = b"DIRC" + struct.pack(">II", 2, len(names))
        for name in sorted(names):
            raw = name.encode()
            entry = b"\0" * 60 + struct.pack(">H", len(raw)) + raw + b"\0"
            data += entry + b"\0" * (-len(entry) % 8)
        path = self.repo / ".git/index"
        path.write_bytes(data + hashlib.sha1(data).digest())

    def instruction_rows(self, ident=None, pattern=None):
        rows = self.data()["instructions"]["results"]
        return [r for r in rows if (ident is None or r["id"] == ident)
                and (pattern is None or r["pattern"] == pattern)]

    def test_payload_instruction_files_use_account_home_not_environment(self):
        self.consent()
        self.write(self.home / ".claude/CLAUDE.md", "ACCOUNT INSTRUCTION\n")
        decoy = self.base / "decoy"
        self.write(decoy / ".claude/CLAUDE.md", "DECOY INSTRUCTION\n")
        self.env["HOME"] = str(decoy)
        payload = self.run_check("--judge-payload")
        self.assertIn("ACCOUNT INSTRUCTION", payload)
        self.assertNotIn("DECOY INSTRUCTION", payload)

    def consent(self, text="## Instruction check\n- Instruction check: on\n"):
        return self.write(self.home / ".finolabs/vibecode/host.md", text)

    def clean_instruction(self):
        return "# Project\n## Commands\nBuild: `build`\nTest: `test`\nLint: `lint`\nOne test: `test unit`\n"

    def test_all_script_items_have_clean_results(self):
        self.index("AGENTS.md")
        self.write(self.repo / "AGENTS.md", self.clean_instruction())
        self.write(self.repo / "CLAUDE.md", "@AGENTS.md\n")
        rows = self.instruction_rows()
        self.assertEqual({r["id"] for r in rows}, {"I" + str(n) for n in range(1, 15)})
        for ident in range(1, 15):
            self.assertTrue(any(r["id"] == "I" + str(ident) and r["status"] == "ok" for r in rows))
        self.assertEqual([r["pattern"] for r in rows if r["status"] != "ok"], ["custom-byte-limit", "command-execution"])

    def test_i1_exact_thresholds(self):
        path = self.repo / "AGENTS.md"
        for count, expected in ((150, "ok"), (151, "warn"), (200, "warn"), (201, "fail")):
            with self.subTest(count=count):
                self.write(path, "Short line.\n" * count)
                rows = self.instruction_rows("I1")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["status"], expected)

    def test_i2_codex_chain_override_and_nested_cwd(self):
        self.write(self.home / ".codex/AGENTS.md", "normal " * 6000)
        override = self.write(self.home / ".codex/AGENTS.override.md", "x" * 16000)
        self.write(self.repo / "AGENTS.md", "y" * 16000)
        nested = self.repo / "part"
        self.write(nested / "AGENTS.override.md", "z" * 769)
        self.write(nested / "AGENTS.md", "ignored " * 8000)
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(Path, "cwd", return_value=nested):
            data = checkup.collect()
        row = next(r for r in data["instructions"]["results"] if r["pattern"] == "codex-chain")
        self.assertEqual(row["status"], "fail")
        self.assertIn("32769 bytes", row["reason"])
        override.write_text("x" * 15999)
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(Path, "cwd", return_value=nested):
            data = checkup.collect()
        self.assertEqual(next(r for r in data["instructions"]["results"] if r["pattern"] == "codex-chain")["status"], "ok")
        self.env["CODEX_HOME"] = "relative-codex"
        self.assertEqual(self.instruction_rows("I2", "codex-chain")[0]["status"], "ok")
        self.env["CODEX_HOME"] = str(self.base / "custom")
        self.write(self.base / "custom/AGENTS.md", "c" * 17000)
        self.assertEqual(self.instruction_rows("I2", "codex-chain")[0]["status"], "fail")

    def test_i3_antigravity_limits_includes_and_estimate(self):
        self.write(self.home / ".gemini/GEMINI.md", "@[rule](config/rules/large.md)\n")
        self.write(self.home / ".gemini/config/rules/large.md", "---\ntrigger: manual\n---\n" + "a" * 24000)
        rows = self.instruction_rows("I3", "antigravity-file-size")
        self.assertEqual({r["file"] for r in rows}, {"~/.gemini/GEMINI.md", "~/.gemini/config/rules/large.md"})
        for n in range(4):
            self.write(self.repo / f".agents/rules/r{n}.md", "---\ntrigger: always_on\n---\n" + "b" * 21000)
        row = self.instruction_rows("I3", "antigravity-token-estimate")[0]
        self.assertEqual(row["status"], "warn")
        self.assertIn("80000 bytes estimates 20000 tokens", row["reason"])

    def test_i4_refuses_outside_includes_without_opening_or_exporting(self):
        outside = self.write(self.base / "outside/AGENTS.md", "FORBIDDEN OUTSIDE CONTENT")
        (self.repo / "linked").symlink_to(outside.parent, target_is_directory=True)
        targets = [str(outside), "~/AGENTS.md", "../outside/AGENTS.md", "linked/AGENTS.md"]
        self.write(self.repo / "CLAUDE.md", "\n".join("@" + target for target in targets))
        self.consent()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(Path, "cwd", return_value=self.repo), \
                mock.patch.object(checkup, "read", wraps=checkup.read) as reader:
            data = checkup.collect()
        self.assertNotIn(outside, [c.args[0] for c in reader.call_args_list])
        rows = [r for r in data["instructions"]["results"] if r["pattern"] == "outside-root"]
        self.assertEqual(len(rows), 4)
        self.assertEqual([r["line"] for r in rows], [1, 2, 3, 4])
        for output in (self.run_check(), self.run_check("--json"), self.run_check("--judge-payload")):
            for value in [*targets, "FORBIDDEN OUTSIDE CONTENT"]:
                self.assertNotIn(value, output)

    def test_i4_include_names_fences_hosts_missing_and_depth(self):
        self.write(self.repo / "CLAUDE.md", "```\n@../outside/AGENTS.md\n```\n"
                   "~~~text\n@/outside/AGENTS.md\n~~~\n@notes" ".md\n@missing/AGENTS.md\n@a/CLAUDE.md\n@a/CLAUDE.md\n")
        for n in range(1, 6):
            self.write(self.repo.joinpath(*(["a"] * n), "CLAUDE.md"), "@a/CLAUDE.md\n" if n < 5 else "Fifth level.\n")
        self.write(self.home / ".codex/AGENTS.md", "@AGENTS.override.md\n")
        self.write(self.repo / ".agents/rules/example.md", "---\ntrigger: manual\n---\n@GEMINI" ".md\n")
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(Path, "cwd", return_value=self.repo), \
                mock.patch.object(checkup, "read", wraps=checkup.read) as reader:
            data = checkup.collect()
        rows = [r for r in data["instructions"]["results"] if r["id"] == "I4"]
        self.assertNotIn("outside-root", {r["pattern"] for r in rows})
        for pattern in ("include-name", "include-target", "include-depth", "include-syntax"):
            self.assertIn(pattern, {r["pattern"] for r in rows})
        paths = [c.args[0] for c in reader.call_args_list]
        self.assertEqual(paths.count(self.repo / "a/CLAUDE.md"), 1)
        self.assertNotIn(self.repo / "notes.md", paths)
        self.assertNotIn(self.repo.joinpath(*(["a"] * 5), "CLAUDE.md"), paths)
        self.assertEqual(len([r for r in rows if r["pattern"] == "include-depth"]), 1)

    def test_i5_duplicates_and_explicit_source(self):
        line = "A sufficiently long synthetic instruction shared between two files."
        self.write(self.repo / "CLAUDE.md", line + "\n")
        other = self.write(self.repo / "AGENTS.md", line + "\n")
        rows = self.instruction_rows("I5", "duplicate-line")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["line"], 1)
        self.assertNotIn(line, self.run_check("--json"))
        other.write_text("<!-- Source: CLAUDE.md -->\n" + line + "\n")
        self.assertEqual(self.instruction_rows("I5")[0]["status"], "ok")

    def synthetic_secrets(self):
        return [
            ("private-key-header", "-----BEGIN " + "PRIVATE KEY-----"),
            ("access-key-id", "AK" + "IA" + "Q" * 16),
            ("github-token", "gh" + "p_" + "x" * 24),
            ("github-token", "github_" + "pat_" + "x" * 24),
            ("api-key", "s" + "k-" + "x" * 20),
            ("slack-token", "xo" + "xb-" + "x" * 20),
            ("slack-token", "xo" + "xp-" + "x" * 20),
            ("secret-assignment", "password" + " = " + "x" * 8),
            ("secret-assignment", '"token"' + ': "' + "x" * 8 + '"'),
            ("encoded-assignment", "data: " + "Q" * 40),
        ]

    def test_i6_secret_patterns_backups_and_report_hygiene(self):
        for pattern, value in self.synthetic_secrets():
            with self.subTest(pattern=pattern):
                path = self.write(self.repo / "AGENTS.md", "safe line\n" + value + "\n")
                rows = self.instruction_rows("I6")
                self.assertEqual([(r["pattern"], r["line"], r["file"]) for r in rows], [(pattern, 2, "AGENTS.md")])
                for output in (self.run_check(), self.run_check("--json")):
                    self.assertNotIn(value, output)
                path.unlink()
        backup = self.write(self.repo / "AGENTS.md.bak-test", "NEVER\n" * 201 + self.synthetic_secrets()[2][1])
        self.write(self.repo / "AGENTS.md", self.clean_instruction())
        rows = self.instruction_rows()
        self.assertEqual({r["id"] for r in rows if r["file"] == backup.name}, {"I6"})

    def test_i7_paths_only_in_tracked_project_files(self):
        paths = ["/" + "Users/example/private", "/" + "home/example/private", "C:" + "\\example\\private"]
        self.index("AGENTS.md")
        self.write(self.repo / "AGENTS.md", "\n".join(paths))
        self.write(self.repo / "CLAUDE.md", "\n".join(paths))
        self.write(self.home / ".claude/CLAUDE.md", "\n".join(paths))
        rows = self.instruction_rows("I7")
        self.assertEqual([(r["file"], r["line"]) for r in rows], [("AGENTS.md", n) for n in (1, 2, 3)])
        for output in (self.run_check(), self.run_check("--json")):
            for value in paths:
                self.assertNotIn(value, output)

    def test_i8_reports_missing_companion_then_accepts_the_import(self):
        self.assertFalse(self.instruction_rows("I8", "missing-claude-companion"))
        self.write(self.repo / "AGENTS.md", self.clean_instruction())
        [row] = self.instruction_rows("I8", "missing-claude-companion")
        self.assertEqual((row["file"], row["status"]), ("CLAUDE.md", "warn"))
        self.assertIn("/setup instructions", row["reason"])
        target = self.write(self.repo / "CLAUDE.md", "```markdown\n" "@AGENTS.md\n```\n")
        [row] = self.instruction_rows("I8", "missing-claude-import")
        self.assertIn("@AGENTS.md", row["reason"])
        target.write_text("@AGENTS.md\n")
        self.assertFalse([row for row in self.instruction_rows("I8") if row["status"] == "warn"])

    def test_i8_local_ignore_and_native_suppression(self):
        self.index("AGENTS.md")
        self.write(self.repo / "AGENTS.md", self.clean_instruction())
        self.write(self.repo / "CLAUDE.local.md", "Local only.")
        ignore = self.write(self.repo / ".gitignore", "CLAUDE.local.md\n")
        self.assertEqual(self.instruction_rows("I8", "local-ignore")[0]["status"], "ok")
        [row] = self.instruction_rows("I8", "native-agents-suppressed")
        self.assertIn("AGENTS.md is not loaded by Claude Code", row["reason"])
        self.assertIn("/setup instructions", row["reason"])
        self.assertFalse(self.instruction_rows("I8", "missing-claude-companion"))
        target = self.write(self.repo / "CLAUDE.md", "@AGENTS.md\n")
        self.assertFalse([row for row in self.instruction_rows("I8") if row["status"] == "warn"])
        target.unlink()
        self.index("AGENTS.md", "CLAUDE.local.md")
        self.assertEqual(self.instruction_rows("I8", "local-ignore")[0]["status"], "warn")
        self.index("AGENTS.md")
        ignore.write_text("CLAUDE.local.md\n!CLAUDE.local.md\n")
        self.assertEqual(self.instruction_rows("I8", "local-ignore")[0]["status"], "unverified")

    def test_i9_commands_presence(self):
        path = self.write(self.repo / "AGENTS.md", "# Commands\nBuild, test and lint.\n")
        self.assertEqual(self.instruction_rows("I9")[0]["pattern"], "project-commands")
        path.write_text(self.clean_instruction())
        self.assertTrue(any(r["status"] == "ok" for r in self.instruction_rows("I9")))
        path.write_text("`build` `test` `lint` `test unit`\n")
        self.assertTrue(any(r["status"] == "ok" for r in self.instruction_rows("I9")))

    def test_i10_vague_lines_once_per_line(self):
        self.write(self.repo / "AGENTS.md", "Be careful and use best practices.\nDo it properly for clean code.\n")
        rows = self.instruction_rows("I10")
        self.assertEqual([r["line"] for r in rows], [1, 2])
        self.assertTrue(all(r["pattern"] == "vague-phrase" for r in rows))

    def test_i11_emphasis_threshold(self):
        path = self.write(self.repo / "AGENTS.md", "CRITICAL MUST ALWAYS NEVER IMPORTANT\n")
        self.assertEqual(self.instruction_rows("I11")[0]["status"], "ok")
        path.write_text(path.read_text() + "MUST\nMUST\n")
        rows = self.instruction_rows("I11")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["pattern"], rows[0]["line"]), ("emphasis-count", 2))

    def test_i12_trigger_contract_and_nested_files(self):
        path = self.repo / ".agents/rules/example.md"
        for content, expected in (("", "rule-trigger"), ("trigger: other", "rule-trigger"),
                                  ("trigger: model_decision", "rule-description"),
                                  ("trigger: glob", "rule-globs")):
            self.write(path, "---\n" + content + "\n---\n")
            self.assertEqual(self.instruction_rows("I12")[0]["pattern"], expected)
        for content in ("trigger: always_on", "trigger: manual", "trigger: model_decision\ndescription: Purpose",
                        "trigger: glob\nglobs: '*.py'", "trigger: glob\nglob: '*.py'"):
            self.write(path, "---\n" + content + "\n---\n")
            self.assertEqual(self.instruction_rows("I12")[0]["status"], "ok")
        self.write(self.home / ".gemini/config/rules/nested/rule.md", "---\ntrigger: manual\n---\n")
        self.write(self.repo / "nested/GEMINI.md", "Instructions.\n")
        self.write(self.repo / "AGENTS.override.md", self.clean_instruction())
        rows = self.instruction_rows("I12")
        self.assertEqual(len([r for r in rows if r["pattern"] == "nested-instruction"]), 2)
        self.assertEqual(len([r for r in rows if r["pattern"] == "codex-override"]), 1)

    def test_i13_mtime_and_maintainer_comments(self):
        path = self.write(self.repo / "AGENTS.md", "<!-- Maintainer: review periodically -->\nMaintainer: review periodically\n")
        old = datetime.datetime.now().timestamp() - 91 * 86400
        os.utime(path, (old, old))
        rows = self.instruction_rows("I13")
        self.assertEqual({r["pattern"] for r in rows}, {"file-age", "maintainer-note"})
        self.assertEqual(next(r for r in rows if r["pattern"] == "maintainer-note")["line"], 2)
        self.assertIn("mtime", next(r for r in rows if r["pattern"] == "file-age")["reason"])

    def test_i14_retired_check_keeps_its_id(self):
        for suffix in ("knowledge", "setup-instructions", "scan-agents", "set-mode"):
            for path in (self.repo / "AGENTS.md", self.home / ".claude/CLAUDE.md"):
                with self.subTest(name=suffix, file=str(path)):
                    self.write(path, "Use fnl-" + suffix + ".\n")
                    rows = self.instruction_rows("I14")
                    label = "AGENTS.md" if path.parent == self.repo else "~/.claude/CLAUDE.md"
                    self.assertEqual([(r["file"], r["line"], r["pattern"]) for r in rows],
                                     [(label, 1, "retired-skill")])
                    path.write_text("Use fnl-" + suffix + "-extra.\n")
                    self.assertFalse([r for r in self.instruction_rows("I14") if r["pattern"] == "retired-skill"])
                    path.unlink()

    def test_payload_consent_is_separate_scoped_and_fail_closed(self):
        self.write(self.repo / "AGENTS.md", "SAFE LINE\n")
        self.assertEqual(self.run_check("--judge-payload"), "")
        for content in ("## Instruction check\n- Instruction check: off\n", "## Instruction check\n- Routing: on\n",
                        "## Other\n- Instruction check: on\n", "## Route judgment\n- Instruction check: on\n", "## Instruction check\n```\n- Instruction check: on\n```\n",
                        "## Instruction check\n- Instruction check: on\n- Instruction check: off\n"):
            self.consent(content)
            self.assertEqual(self.run_check("--judge-payload"), "")
        config = self.consent()
        self.assertIn("SAFE LINE", self.run_check("--judge-payload"))
        config.unlink()
        outside = self.write(self.base / "config.md", "## Instruction check\n- Instruction check: on\n")
        config.symlink_to(outside)
        self.assertEqual(self.run_check("--judge-payload"), "")
        config.unlink()
        self.write(self.home / ".config/finolabs-vibecode/host.md", outside.read_text())
        self.assertEqual(self.run_check("--judge-payload"), "")
        self.consent("## Instruction check\n- Instruction check: off\n")
        self.assertEqual(self.run_check("--judge-payload"), "")
        self.env["ORCHESTRATION_HOST_CONFIG"] = str(outside)
        self.assertEqual(self.run_check("--judge-payload"), "")

    def test_payload_filters_whole_secret_file_paths_backups_local_and_scan(self):
        self.consent()
        self.write(self.repo / "AGENTS.md", "SAFE FROM CLEAN FILE\n/" + "home/example/private\n")
        self.write(self.repo / "CLAUDE.md", "OMIT WHOLE FILE\n" + self.synthetic_secrets()[2][1])
        self.write(self.repo / "AGENTS.md.bak-test", "OMIT BACKUP\n")
        self.write(self.repo / "CLAUDE.local.md", "OMIT LOCAL\n")
        self.write(self.home / ".gemini/GEMINI.md", "## Agents on this machine\nOMIT SCAN\n## Actual instructions\nSAFE AFTER SCAN\n")
        payload = self.run_check("--judge-payload")
        self.assertIn("SAFE FROM CLEAN FILE", payload)
        self.assertIn("SAFE AFTER SCAN", payload)
        for omitted in ("OMIT", "private", self.synthetic_secrets()[2][1], "I6", "secret-looking"):
            self.assertNotIn(omitted, payload)

    def test_payload_caps_characters_and_utf8_bytes(self):
        self.consent()
        self.write(self.repo / "AGENTS.md", ("界" * 400 + "\n") * 100)
        payload = self.run_check("--judge-payload")
        self.assertLessEqual(len(payload.encode("utf-8")), 8192)
        self.assertTrue(all(len(line) <= 300 for line in payload.splitlines()))
        self.assertTrue(payload.endswith("[truncated]\n"))

    def test_discovery_bounds_and_output_budget(self):
        self.write(self.repo / "AGENTS.md", "a" * (checkup.MAX_BYTES + 1))
        self.assertEqual(self.instruction_rows("I4", "safe-read")[0]["status"], "unverified")
        self.write(self.repo / "AGENTS.md", "Be careful.\n" * 200)
        for n in range(70):
            self.write(self.repo / f".agents/rules/r{n:02}.md", "---\ntrigger: manual\n---\n")
        data = self.data()["instructions"]
        self.assertEqual(data["files"], 64)
        self.assertTrue(any(r["pattern"] == "discovery-limit" for r in data["results"]))
        output = self.run_check()
        self.assertLessEqual(len(output.splitlines()), 40)
        block = output[output.index("\ninstructions:") + 1:].splitlines()
        self.assertLessEqual(len(block), 13)
        self.assertIn("more; use --json", block[-1])
        self.assertTrue(block[1].startswith("I1: warn"))


    def scan_direct(self):
        return checkup.instruction_scan(self.home, self.home / ".codex", self.repo,
                                        self.repo, self.repo / ".git")

    def test_review_consent_comments_and_suffixes(self):
        self.write(self.repo / "AGENTS.md", "SAFE LINE\n")
        for value in ("on", "on. The user approved, on 2026-01-01, this check.", "on approved"):
            with self.subTest(value=value):
                self.consent("## Instruction check\n- Instruction check: " + value + "\n")
                self.assertIn("SAFE LINE", self.run_check("--judge-payload"))
        for content in ("- Instruction check: off", "- Instruction check: only",
                        "<!--\n- Instruction check: on\n-->",
                        "- Instruction check: on\n- Instruction check: on",
                        "~~~\n- Instruction check: on\n~~~"):
            with self.subTest(content=content):
                self.consent("## Instruction check\n" + content + "\n")
                self.assertEqual(self.run_check("--judge-payload"), "")
        config = self.consent()
        config.write_bytes(b"\xff")
        self.assertEqual(self.run_check("--judge-payload"), "")

    def test_review_directory_limit_only_affects_discovery(self):
        self.write(self.repo / "AGENTS.md", self.clean_instruction())
        self.write(self.repo / "CLAUDE.md", "@AGENTS.md\n")
        for n in range(200):
            (self.repo / f"dir{n:03}").mkdir()
        rows = self.scan_direct()[0]["results"]
        for ident in (1, 7, 8, 10, 11, 13, 14):
            with self.subTest(ident=ident):
                self.assertTrue(all(r["status"] == "ok" for r in rows if r["id"] == f"I{ident}"))
        self.assertEqual({r["id"] for r in rows if r["reason"] == "directory limit"}, {"I4", "I6", "I12"})

    def test_review_secret_shapes_never_leave_file(self):
        samples = [key + " = " + "x" * 8 for key in
                   ("DB_PASSWORD", "DB_PASSWD", "client_secret", "GITHUB_TOKEN", "service_api_key",
                    "service_apikey", "credential_value", "prefixtokensuffix")]
        samples += ["Authorization: " + "Bearer " + "x" * 20,
                    "https://" + "user:pass" + "@" + "host/path"]
        samples += ["gh" + suffix + "_" + "x" * 24 for suffix in "osur"]
        samples += ["digest" + separator + "ab" * 16 for separator in (" = ", ": ", ' "')]
        self.consent()
        for value in samples:
            with self.subTest(shape=value[:12]):
                self.write(self.repo / "AGENTS.md", "OMIT WHOLE FILE\n" + value + "\n")
                block, files, _ = self.scan_direct()
                self.assertTrue(any(r["id"] == "I6" and r["status"] == "fail" for r in block["results"]))
                self.assertEqual(checkup.judge_payload(files), "")
                for output in (json.dumps(block), "\n".join(checkup.instruction_lines(block))):
                    self.assertNotIn(value, output)
                    self.assertNotIn("OMIT WHOLE FILE", output)

    def test_review_duplicate_performance(self):
        text = "".join(f"Synthetic instruction number {n:04}: keep the fixture deterministic.\n" for n in range(3000))
        self.write(self.repo / "AGENTS.md", text)
        self.write(self.repo / "CLAUDE.md", text)
        start = time.perf_counter()
        block = self.scan_direct()[0]
        elapsed = time.perf_counter() - start
        print(f"duplicate performance: {elapsed:.3f}s")
        self.assertLess(elapsed, 2)
        self.assertEqual(sum(r["pattern"] == "duplicate-line" for r in block["results"]), 3000)

    def test_review_expansion_performance_and_cap(self):
        self.write(self.repo / "GEMINI.md", "@[rule](.agents/rules/r0.md)\n" * 60)
        for n in range(4):
            text = f"@[rule](r{n + 1}.md)\n" * 60 if n < 3 else "Leaf content.\n" * 60
            self.write(self.repo / f".agents/rules/r{n}.md", "---\ntrigger: manual\n---\n" + text)
        start = time.perf_counter()
        block = self.scan_direct()[0]
        elapsed = time.perf_counter() - start
        print(f"expansion performance: {elapsed:.3f}s")
        self.assertLess(elapsed, 2)
        rows = [r for r in block["results"] if r["pattern"] == "expansion-limit"]
        self.assertEqual({r["id"] for r in rows}, {"I3", "I4"})
        self.assertTrue(all(r["status"] == "unverified" for r in rows))

    def test_review_text_groups_counts_and_omits_permanent_rows(self):
        self.write(self.repo / "AGENTS.md", "Be careful.\n" * 200 + "MUST " * 6)
        block = self.scan_direct()[0]
        lines = checkup.instruction_lines(block)
        vague = [line for line in lines if line.startswith("I10:")]
        self.assertEqual(len(vague), 1)
        self.assertIn("count=200", vague[0])
        self.assertTrue(any(line.startswith("I11:") for line in lines))
        self.assertEqual(sum(r["id"] == "I10" for r in block["results"]), 200)
        self.assertNotIn("custom-byte-limit", "\n".join(lines))
        self.assertNotIn("command-execution", "\n".join(lines))
        output = self.run_check()
        print(f"sample output: {len(output.splitlines())} lines")
        self.assertLessEqual(len(output.splitlines()), 40)

    def test_review_i9_root_import_wrapper(self):
        self.write(self.repo / "AGENTS.md", self.clean_instruction())
        wrapper = self.write(self.repo / "CLAUDE.md", "\n" + "@" + "AGENTS.md\n\nClaude Code: use the configured hooks.\n")
        self.assertFalse(self.instruction_rows("I9", "project-commands"))
        self.write(self.repo / "AGENTS.md", "No commands here.\n")
        self.assertEqual([r["file"] for r in self.instruction_rows("I9", "project-commands")], ["AGENTS.md"])
        wrapper.write_text("@AGENTS.md\nAdditional project instructions.\n")
        self.assertEqual(len(self.instruction_rows("I9", "project-commands")), 2)

    def test_review_machine_path_urls(self):
        line = "https://example.invalid" + "/home/" + "guide"
        self.assertIsNone(checkup.MACHINE_PATH.search(line))
        self.write(self.repo / "AGENTS.md", line + "\n")
        self.index("AGENTS.md")
        self.assertFalse(self.instruction_rows("I7", "machine-path"))
        self.consent()
        self.assertIn(line, self.run_check("--judge-payload"))

    def test_review_nonprintable_labels(self):
        for control in (chr(0x85), chr(0x7f)):
            path = self.write(self.repo / ("bad" + control) / "AGENTS.md", "Be careful.\n")
            self.write(self.repo / "CLAUDE.md", "@" + path.relative_to(self.repo).as_posix() + "\n")
            block = self.scan_direct()[0]
            nested = [r for r in block["results"] if r["pattern"] == "nested-instruction"]
            self.assertTrue(nested)
            self.assertTrue(all(r["file"] == "<instruction file>" for r in nested))

    def test_review_payload_evidence_locations(self):
        self.consent()
        self.write(self.repo / "AGENTS.md", "First line\nSecond line\n" + "z" * 400 + "\n")
        payload = self.run_check("--judge-payload")
        self.assertTrue(payload.startswith("AGENTS.md:1: First line\nAGENTS.md:2: Second line\n"))
        self.assertIn("AGENTS.md:3: ", payload)
        self.assertTrue(all(len(line) <= 300 for line in payload.splitlines()))

    def test_review_check_steps_are_sequential(self):
        text = (ROOT / "skills/setup/references/check.md").read_text().split("## Settings")[0]
        self.assertEqual(re.findall(r"^(\d+)\. ", text, re.M), ["1", "2", "3", "4", "5"])

    def test_low_long_identifier_secret_is_filtered(self):
        self.consent()
        self.write(self.repo / "AGENTS.md", "x" * 41 + "_token = " + "q" * 8 + "\n")
        block, files, _ = self.scan_direct()
        self.assertTrue(any(r["pattern"] == "secret-assignment" for r in block["results"]))
        self.assertEqual(checkup.judge_payload(files), "")

    def test_low_additional_machine_homes_are_filtered(self):
        self.consent()
        self.index("AGENTS.md")
        for value in ("/var/" + "home/demo/x", "/usr/" + "home/demo/x", "/" + "root/x", "~demo/x"):
            with self.subTest(path=value):
                self.write(self.repo / "AGENTS.md", value + "\n")
                block, files, _ = self.scan_direct()
                self.assertTrue(any(r["id"] == "I7" and r["pattern"] == "machine-path"
                                    for r in block["results"]))
                self.assertEqual(checkup.judge_payload(files), "")
        for value in ("/rooted/x", "https://example.org/var/" + "home/x"):
            self.assertIsNone(checkup.MACHINE_PATH.search(value))

    def test_rework_machine_path_punctuation(self):
        samples = ["file://" + "/Us" "ers/" + "fixture/x",
                   "dir:" + "/ho" "me/" + "fixture/x",
                   "a," + "/ho" "me/" + "fixture/y",
                   "<code>" + "/Us" "ers/" + "fixture/</code>",
                   "{" + "/ho" "me/" + "fixture/z}"]
        self.consent()
        self.index("AGENTS.md")
        for value in samples:
            with self.subTest(shape=samples.index(value)):
                self.assertIsNotNone(checkup.MACHINE_PATH.search(value))
                self.write(self.repo / "AGENTS.md", value + "\n")
                block, files, _ = self.scan_direct()
                self.assertTrue(any(r["id"] == "I7" and r["pattern"] == "machine-path"
                                    for r in block["results"]))
                self.assertEqual(checkup.judge_payload(files), "")
                self.assertNotIn(value, json.dumps(block))
        self.assertIsNone(checkup.MACHINE_PATH.search("https://example.org" + "/ho" "me/x"))

    def test_rework_indented_consent_is_off(self):
        self.write(self.repo / "AGENTS.md", "SAFE LINE\n")
        for indent in (" ", "    ", "\t"):
            self.consent("## Instruction check\n" + indent + "- Instruction check: on\n")
            self.assertEqual(self.run_check("--judge-payload"), "")

    def test_rework_additional_secret_shapes(self):
        samples = ["np" + "m_" + "x" * 36, "gl" + "pat-" + "x" * 20,
                   "AI" + "za" + "x" * 35,
                   "sk_" + "live_" + "x" * 24, "rk_" + "live_" + "x" * 24,
                   "ey" + "J" + "x" * 7 + "." + "y" * 10 + "." + "z" * 10,
                   "DB_" + "PASS = '" + "x" * 8 + "'",
                   "SERVICE_" + 'PASS: "' + "x" * 8 + '"']
        for value in samples:
            with self.subTest(shape=samples.index(value)):
                self.write(self.repo / "AGENTS.md", "OMIT WHOLE FILE\n" + value + "\n")
                block, files, _ = self.scan_direct()
                self.assertTrue(any(r["id"] == "I6" and r["status"] == "fail"
                                    for r in block["results"]))
                self.assertEqual(checkup.judge_payload(files), "")
                self.assertNotIn(value, json.dumps(block))
                self.assertNotIn(value, "\n".join(checkup.instruction_lines(block)))

    def test_rework_hex_revision_exclusions(self):
        for word in ("sha", "commit", "rev", "hash"):
            for count in (32, 40, 64):
                with self.subTest(word=word, count=count):
                    self.write(self.repo / "AGENTS.md", word + " api_key = " + "a" * count + "\n")
                    rows = self.scan_direct()[0]["results"]
                    self.assertEqual(any(r["pattern"] == "hex-assignment" for r in rows), count != 40)
        self.write(self.repo / "AGENTS.md", "api_key = " + "a" * 40 + "\n")
        self.assertTrue(any(r["pattern"] == "hex-assignment" for r in self.scan_direct()[0]["results"]))

    def test_rework_long_line_collect_and_payload(self):
        value = ("a_" + "password") * 26215
        value = value[:262144]
        self.assertEqual(len(value), 262144)
        self.write(self.repo / "AGENTS.md", value)
        self.consent()
        start = time.perf_counter()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(Path, "cwd", return_value=self.repo):
            data = checkup.collect()
            with mock.patch.object(sys, "argv", [str(SCRIPT), "--judge-payload"]), mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(checkup.main(), 0)
                self.assertEqual(output.getvalue(), "")
        elapsed = time.perf_counter() - start
        print(f"long-line collect and payload: {elapsed:.3f}s")
        self.assertLess(elapsed, 2)
        rows = [r for r in data["instructions"]["results"] if r["pattern"] == "line-too-long"]
        self.assertEqual({r["id"] for r in rows}, {"I1", "I6"})
        self.assertTrue(all(r["status"] == "unverified" and r["reason"] == "line too long" for r in rows))
        self.assertNotIn(value, json.dumps(data))

    def test_rework_long_lines_skip_all_patterns(self):
        shapes = {
            "private-key-header": "-----BEGIN " + "A " * 100000,
            "access-key-id": "AK" + "IA" + "A" * 200000,
            "github-token": "github_" + "pat_" + "_" * 200000,
            "api-key": "s" + "k-" + "-" * 200000,
            "slack-token": "xo" + "xb-" + "-" * 200000,
            "bearer-token": "Authorization: " + " " * 200000,
            "url-credentials": "a" * 200000 + "://",
            "hex-assignment": "a" * 200000 + "!",
            "encoded-assignment": ": " + "A" * 200000,
            "npm-token": "np" + "m_" + "x" * 200000,
            "gitlab-token": "gl" + "pat-" + "x" * 200000,
            "google-api-key": "AI" + "za" + "x" * 200000,
            "stripe-key": "sk_" + "live_" + "x" * 200000,
            "jwt": "ey" + "J" + "x" * 200000 + ".",
            "machine-path": "/ho" "me/" + "x" * 200000,
        }
        for name, value in shapes.items():
            with self.subTest(pattern=name):
                self.write(self.repo / "AGENTS.md", "SAFE BUT OMIT\n" + value[:200000])
                self.write(self.repo / "AGENTS.md.bak-test", value[:200000])
                start = time.process_time()  # CPU time: other test modules may run beside this one
                block, files, _ = self.scan_direct()
                self.assertEqual(checkup.judge_payload(files), "")
                elapsed = time.process_time() - start
                print(f"long-line {name}: {elapsed:.4f}s")
                self.assertLess(elapsed, 0.1)
                rows = [r for r in block["results"] if r["pattern"] == "line-too-long"]
                self.assertEqual({(r["id"], r["file"]) for r in rows},
                                 {("I1", "AGENTS.md"), ("I6", "AGENTS.md"), ("I6", "AGENTS.md.bak-test")})

    def test_include_cycle_counted_once_across_entry_points(self):
        for name, target in (("a", "b"), ("b", "a"), ("c", "d"), ("d", "c")):
            self.write(self.repo / f".agents/rules/{name}.md",
                       f"---\ntrigger: manual\n---\n@[rule]({target}.md)\n")
        rows = [r for r in self.scan_direct()[0]["results"] if r["pattern"] == "include-cycle"]
        self.assertEqual(len(rows), 2)

    def test_rework_dense_include_performance(self):
        text = "---\ntrigger: manual\n---\n" + "".join(f"@[rule](r{n:02}.md)\n" for n in range(58))
        for n in range(58):
            self.write(self.repo / f".agents/rules/r{n:02}.md", text)
        start = time.perf_counter()
        block = self.scan_direct()[0]
        elapsed = time.perf_counter() - start
        print(f"dense include: {elapsed:.3f}s")
        self.assertLess(elapsed, 1)
        self.assertEqual(block["files"], 58)
        self.assertTrue(any(r["pattern"] == "include-cycle" for r in block["results"]))


class NativeWindowsMessageTest(unittest.TestCase):
    """Issue 193: without pwd, setup doctor and scan print one plain line and exit 1, no traceback."""

    def test_check_and_scan_print_one_line_without_pwd(self):
        for script in (SCRIPT, ROOT / "skills/setup/scripts/agent_scan.py"):
            code = ("import runpy, sys; sys.modules['pwd'] = None; sys.argv = [%r]; "
                    "runpy.run_path(%r, run_name='__main__')" % (str(script), str(script)))
            result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1, script.name)
            self.assertNotIn("Traceback", result.stderr, script.name)
            self.assertIn("on Windows run it under WSL", result.stderr, script.name)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1, script.name)


if __name__ == "__main__":
    unittest.main()
