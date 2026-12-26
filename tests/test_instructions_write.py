"""instructions_write.py acceptance; synthetic account, repository and files only."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/instructions_write.py"
COPY = ROOT / "skills/setup/scripts/instructions_write.py"
AGENTS_IMPORT = "@AGENTS.md\n"
spec = importlib.util.spec_from_file_location("instructions_write", SCRIPT)
iw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iw)


class InstructionsWriteTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.home = account(self, base / "home")
        ancestors = {p.stat().st_ino for p in base.parents if p.stat().st_mode & 0o022}
        original = os.fstat

        def fstat(fd):
            info = original(fd)
            if info.st_ino in ancestors and stat.S_ISDIR(info.st_mode):
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info
        patch = mock.patch.object(os, "fstat", side_effect=fstat)
        patch.start()
        self.addCleanup(patch.stop)
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.repo = base / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True, env=dict(os.environ))
        self.outside = base / "outside"
        self.outside.mkdir()
        self.content = base / "draft.md"
        self.content.write_text("# Contract\n\nUse small steps.\n")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        self.plans = self.home / ".finolabs/vibecode/state/instructions"

    def test_other_existing_installs_are_targets_and_links_or_new_folders_are_not(self):
        for name in (".claude-alt", ".codex-alt"):
            (self.home / name).mkdir()
        draft = self.home / "draft.md"
        draft.write_text("text\n")
        (self.home / ".codex-link").symlink_to(self.home / ".codex-alt")
        for target, code in ((".claude-alt/CLAUDE.md", 0), (".codex-alt/AGENTS.md", 0), (".codex-alt/config.toml", 1),
                             (".claude-alt/AGENTS.md", 1), (".codex-link/AGENTS.md", 1), (".claude-new/CLAUDE.md", 1)):
            with self.subTest(target=target):
                self.assertEqual(self.run_cli("preview", "--target", str(self.home / target),
                                              "--content-file", str(draft))[0], code)

    def record(self, claude=(), codex=(), *, raw=None):
        """Synthetic canonical machine settings that record these install folders."""
        root = self.home / ".finolabs/vibecode"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root.parent.chmod(0o700)
        entries = lambda folders: [{"label": f"alt{number}", "folder": str(folder)} for number, folder in enumerate(folders)]
        area = {"enabled": True, "date": "2026-12-01", "agents": ["claude", "codex"], "claude_configs": entries(claude),
                "codex_homes": [{"label": "default", "folder": str(self.home / ".codex")}, *entries(codex)]}
        path = root / "settings.json"
        path.write_text(json.dumps({"schema": 1, "converted": "2026-12-01", "quota_probe": area}) if raw is None else raw)
        path.chmod(0o600)
        return path

    def test_recorded_installs_with_any_folder_name_are_written_after_approval(self):
        claude, codex = self.home / ".claudealt", self.home / ".codexalt"
        for folder in (claude, codex):
            folder.mkdir()
        self.record([claude], [codex])
        for target in (claude / "CLAUDE.md", codex / "AGENTS.md", codex / "AGENTS.override.md"):
            with self.subTest(target=target.name):
                digest, _ = self.preview(target)
                self.assertFalse(target.exists())
                self.assertEqual(self.apply(digest)[0], 1)
                self.assertEqual(self.apply(digest, "--yes")[0], 0)
                self.assertEqual(target.read_text(), self.content.read_text())

    def test_a_legacy_host_config_records_installs_too(self):
        claude = self.home / ".claudealt"
        claude.mkdir()
        self.record().unlink()
        host = self.home / ".finolabs/vibecode/host.md"
        host.write_text(f"## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-01\n- Agents: claude\n- Claude config: alt: {claude}\n")
        host.chmod(0o600)
        self.preview(claude / "CLAUDE.md")

    def test_other_folders_and_file_names_stay_refused_beside_recorded_installs(self):
        claude, codex, other = self.home / ".claudealt", self.home / ".codexalt", self.home / ".codexother"
        nested, link = self.home / "nested/.claudealt", self.home / ".claudelink"
        for folder in (claude, codex, other, nested):
            folder.mkdir(parents=True)
        link.symlink_to(claude)
        gone, outside = self.home / ".claudegone", self.outside / ".codexalt"
        outside.mkdir()
        self.record([claude, nested, link, gone], [codex, outside])
        self.preview(claude / "CLAUDE.md")
        for target in (other / "AGENTS.md", claude / "AGENTS.md", claude / "settings.json", codex / "CLAUDE.md",
                       codex / "config.toml", codex / "rules/AGENTS.md", nested / "CLAUDE.md", link / "CLAUDE.md",
                       gone / "CLAUDE.md", outside / "AGENTS.md"):
            with self.subTest(target=str(target.relative_to(self.home.parent))):
                self.refused("preview", "--target", str(target), "--content-file", str(self.content))

    def test_a_recorded_folder_owned_by_another_user_is_refused(self):
        claude = self.home / ".claudealt"
        claude.mkdir()
        self.record([claude])
        real = os.lstat

        def lstat(path, **options):
            info = real(path, **options)
            if str(path) != str(claude):
                return info
            fields = list(info)
            fields[4] += 1
            return os.stat_result(fields)
        with mock.patch.object(os, "lstat", side_effect=lstat):
            self.refused("preview", "--target", str(claude / "CLAUDE.md"), "--content-file", str(self.content))

    def test_unusable_settings_and_overrides_record_no_install(self):
        claude = self.home / ".claudealt"
        claude.mkdir()
        target = ("preview", "--target", str(claude / "CLAUDE.md"), "--content-file", str(self.content))
        self.refused(*target)
        self.record(raw="{")
        self.refused(*target)
        path = self.record([claude])
        path.chmod(0o644)
        self.refused(*target)
        path.chmod(0o600)
        digest, _ = self.preview(claude / "CLAUDE.md")
        self.record()
        self.refused("apply", "--digest", digest, "--yes")
        self.assertEqual(list(claude.iterdir()), [])
        override = self.outside / "host.md"
        override.write_text(f"## Quota probe\n\n- Quota probe: on\n- Date: 2026-12-01\n- Agents: claude\n- Claude config: alt: {claude}\n")
        with mock.patch.dict(os.environ, {"ORCHESTRATION_HOST_CONFIG": str(override), "CLAUDE_CONFIG_DIR": str(claude),
                                          "HOME": str(self.outside)}):
            self.refused(*target)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", [str(SCRIPT), *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = iw.main()
        return code, out.getvalue(), err.getvalue()

    def preview(self, target, content=None, *extra):
        code, out, err = self.run_cli("preview", "--target", str(target), "--content-file", str(content or self.content), *extra)
        self.assertEqual(code, 0, err)
        return out.split("Digest: ")[1].splitlines()[0], out

    def apply(self, digest, *extra):
        return self.run_cli("apply", "--digest", digest, *extra)

    def refused(self, *args):
        code, _, err = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("refused", err)
        return err

    def test_preview_shows_diff_and_full_digest_and_writes_nothing(self):
        target = self.repo / "AGENTS.md"
        digest, out = self.preview(target)
        self.assertEqual(len(digest), 64)
        self.assertIn("+Use small steps.", out)
        self.assertFalse(target.exists())
        plan = self.plans / (digest + ".json")
        self.assertEqual(stat.S_IMODE(plan.stat().st_mode), 0o600)

    def test_project_companion_preview_and_separate_approval(self):
        source = self.repo / "AGENTS.md"
        source.write_text("Run tests.\n")
        source_digest, _ = self.preview(source)
        target = self.repo / "CLAUDE.md"
        draft = self.content.with_name("companion.md")
        draft.write_text("")
        digest, out = self.preview(target, draft)
        self.assertIn("+" + AGENTS_IMPORT, out)
        self.assertFalse(target.exists())
        self.assertEqual(self.apply(source_digest, "--yes")[0], 0)
        self.assertFalse(target.exists())
        self.assertNotEqual(self.apply(digest)[0], 0)
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(), AGENTS_IMPORT)
        self.assertFalse((self.repo / "GEMINI.md").exists())

    def test_project_companion_offers_import_in_existing_file(self):
        (self.repo / "AGENTS.md").write_text("Run tests.\n")
        target = self.repo / "CLAUDE.md"
        existing = "Claude Code: use the configured hooks.\n"
        target.write_text(existing)
        self.content.write_text(existing)
        digest, out = self.preview(target)
        self.assertIn("+" + AGENTS_IMPORT, out)
        self.assertEqual(target.read_text(), existing)
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(), AGENTS_IMPORT + "\n" + existing)
        self.content.write_text(target.read_text())
        code, out, err = self.run_cli("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertEqual((code, out, err), (0, "No difference.\n", ""))

    def test_project_companion_refuses_import_inside_code_or_comment(self):
        (self.repo / "AGENTS.md").write_text("Run tests.\n")
        target = self.repo / "CLAUDE.md"
        for draft in (f"```markdown\n{AGENTS_IMPORT}```\n", f"~~~~markdown\n~~~\n{AGENTS_IMPORT}~~~~\n",
                      f"    {AGENTS_IMPORT}", f"\t{AGENTS_IMPORT}", f"<!--\n{AGENTS_IMPORT}-->\n"):
            with self.subTest(draft=draft):
                self.content.write_text(draft)
                err = self.refused("preview", "--target", str(target), "--content-file", str(self.content))
                self.assertIn("@AGENTS.md must be on its own line outside", err)
        self.assertFalse(target.exists())

    def test_project_companion_refuses_copied_source_rules(self):
        source = self.repo / "AGENTS.md"
        first_copied = "Run the targeted tests before updating the review notes and recording the result."
        source.write_text(f"# Project\n\n- Keep review notes.\n- {first_copied}\n")
        self.content.write_text(f"{AGENTS_IMPORT}\n{first_copied}\nKeep review notes.\n")
        target = self.repo / "CLAUDE.md"
        err = self.refused("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertEqual(err, "Instructions write refused: the CLAUDE.md companion copies a rule from "
                              f"AGENTS.md: {first_copied[:80]}\n")
        self.assertFalse(target.exists())

    def test_project_companion_refuses_non_utf8_source(self):
        source = self.repo / "AGENTS.md"
        source.write_text("Run tests.\n")
        target = self.repo / "CLAUDE.md"
        digest, _ = self.preview(target)
        source.write_bytes(b"\xff")
        for args in (("preview", "--target", str(target), "--content-file", str(self.content)),
                     ("apply", "--digest", digest, "--yes")):
            with self.subTest(command=args[0]):
                err = self.refused(*args)
                self.assertEqual(err, "Instructions write refused: AGENTS.md is not UTF-8 text\n")
        self.assertFalse(target.exists())

    def test_project_companion_rechecks_source_at_apply(self):
        source = self.repo / "AGENTS.md"
        source.write_text("Run tests.\n")
        target = self.repo / "CLAUDE.md"
        self.content.write_text(AGENTS_IMPORT + "\nClaude Code: enable the configured hooks.\n")
        digest, _ = self.preview(target)
        source.write_text(source.read_text() + "Claude Code: enable the configured hooks.\n")
        err = self.refused("apply", "--digest", digest, "--yes")
        self.assertIn("copies a rule from AGENTS.md", err)
        self.assertFalse(target.exists())

    def test_user_claude_preview_keeps_existing_behavior(self):
        (self.repo / "AGENTS.md").write_text(self.content.read_text())
        self.content.write_text(f"```markdown\n{AGENTS_IMPORT}```\n" + self.content.read_text())
        target = self.home / ".claude/CLAUDE.md"
        digest, _ = self.preview(target)
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(), self.content.read_text())

    def test_preview_warns_when_a_build_owns_the_target(self):
        target = self.repo / "AGENTS.md"
        header = "<!-- GeNeRaTeD FrOm rules/shared.md by build.sh. -->"
        target.write_text(header + "\n")
        digest, out = self.preview(target)
        self.assertIn(header, out)
        self.assertIn("Edit the source instead", out)
        self.assertIn("next build", out)
        self.assertNotEqual(self.apply(digest)[0], 0)
        self.assertEqual(target.read_text(), header + "\n")
        target.write_text("\n" * 10 + header + "\n")
        self.assertNotIn("Edit the source instead", self.preview(target)[1])

    def test_apply_writes_new_file_owner_only_without_backup(self):
        target = self.repo / "AGENTS.md"
        digest, _ = self.preview(target)
        code, out, err = self.apply(digest, "--yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(target.read_text(), self.content.read_text())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual([p.name for p in self.repo.iterdir() if ".bak-" in p.name], [])
        self.assertFalse((self.plans / (digest + ".json")).exists())

    def test_apply_requires_yes_and_full_digest(self):
        digest, _ = self.preview(self.repo / "AGENTS.md")
        self.refused("apply", "--digest", digest)
        self.refused("apply", "--digest", digest[:12], "--yes")
        self.refused("apply", "--digest", "0" * 64, "--yes")
        self.assertFalse((self.repo / "AGENTS.md").exists())

    def test_backups_never_overwrite(self):
        target = self.repo / "AGENTS.md"
        for number in range(3):
            target.write_text("old %d\n" % number)
            self.content.write_text("new %d\n" % number)
            digest, _ = self.preview(target)
            self.assertEqual(self.apply(digest, "--yes")[0], 0)
        names = sorted(p.name for p in self.repo.iterdir() if ".bak-" in p.name)
        day = time.strftime("%Y%m%d")
        self.assertEqual(names, ["AGENTS.md.bak-" + day, "AGENTS.md.bak-%s-2" % day, "AGENTS.md.bak-%s-3" % day])
        self.assertEqual([(self.repo / n).read_text() for n in names], ["old 0\n", "old 1\n", "old 2\n"])
        for name in names:
            self.assertEqual(stat.S_IMODE((self.repo / name).stat().st_mode), 0o600)

    def test_existing_mode_is_kept(self):
        target = self.repo / "AGENTS.md"
        target.write_text("old\n")
        target.chmod(0o644)
        digest, _ = self.preview(target)
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)

    def test_refuses_symlink_target(self):
        real = self.outside / "real.md"
        real.write_text("keep\n")
        link = self.repo / "AGENTS.md"
        link.symlink_to(real)
        self.refused("preview", "--target", str(link), "--content-file", str(self.content))
        self.assertEqual(real.read_text(), "keep\n")

    def test_refuses_parent_traversal_before_normalising(self):
        link = self.repo / "link"
        link.symlink_to(self.outside, target_is_directory=True)
        for target in (link / ".." / "AGENTS.md", self.repo / ".." / "repo" / "AGENTS.md"):
            with self.subTest(target=target):
                self.refused("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertFalse((self.repo / "AGENTS.md").exists())
        self.assertFalse(self.plans.exists())

    def test_refuses_project_target_reached_through_symlink(self):
        link = self.outside / "repo-link"
        link.symlink_to(self.repo, target_is_directory=True)
        for target in (link / "AGENTS.md", Path(os.path.relpath(link / "AGENTS.md", self.repo))):
            with self.subTest(target=target):
                self.refused("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertFalse((self.repo / "AGENTS.md").exists())
        self.assertFalse(self.plans.exists())

    def test_relative_project_targets_still_work(self):
        for target, draft in (("AGENTS.md", "Run tests.\n"), ("./CLAUDE.md", AGENTS_IMPORT),
                              ("CLAUDE.local.md", "Use local hooks.\n")):
            self.content.write_text(draft)
            digest, _ = self.preview(target)
            self.assertEqual(self.apply(digest, "--yes")[0], 0)
            self.assertEqual((self.repo / target).read_text(), draft)

    def test_refuses_symlink_created_after_preview(self):
        target = self.repo / "AGENTS.md"
        digest, _ = self.preview(target)
        real = self.outside / "real.md"
        real.write_text("keep\n")
        target.symlink_to(real)
        self.refused("apply", "--digest", digest, "--yes")
        self.assertEqual(real.read_text(), "keep\n")

    def test_refuses_symlinked_user_folder(self):
        (self.home / ".claude").symlink_to(self.outside)
        self.refused("preview", "--target", str(self.home / ".claude/CLAUDE.md"), "--content-file", str(self.content))
        digest, _ = self.preview(self.home / ".codex/AGENTS.md")
        (self.home / ".codex").symlink_to(self.outside)
        self.refused("apply", "--digest", digest, "--yes")
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_refuses_targets_outside_the_closed_list(self):
        sub = self.repo / "docs"
        sub.mkdir()
        for target in (self.repo / "README.md", sub / "AGENTS.md", self.outside / "AGENTS.md",
                       self.home / ".claude" / "settings.json", self.home / ".bashrc",
                       self.repo / ".git" / "AGENTS.md", self.home / "CLAUDE.md"):
            err = self.refused("preview", "--target", str(target), "--content-file", str(self.content))
            self.assertIn("allowed list", err, str(target))

    def test_refuses_project_file_outside_a_repository(self):
        os.chdir(self.outside)
        err = self.refused("preview", "--target", str(self.outside / "AGENTS.md"), "--content-file", str(self.content))
        self.assertIn("allowed list", err)

    def test_user_level_targets_are_allowed(self):
        for rel in (".claude/CLAUDE.md", ".codex/AGENTS.md", ".codex/AGENTS.override.md", ".gemini/GEMINI.md",
                    ".gemini/AGENTS.md", ".agents/instructions.md"):
            digest, _ = self.preview(self.home / rel)
            self.assertEqual(self.apply(digest, "--yes")[0], 0, rel)
            self.assertTrue((self.home / rel).is_file())

    def test_codex_home_override_cannot_expand_allowed_targets(self):
        custom = self.outside / "codex"
        for configured in (str(custom), "relative/" + "codex", str(self.home / ".codex")):
            with mock.patch.dict(os.environ, {"CODEX_HOME": configured}):
                self.refused("preview", "--target", str(custom / "AGENTS.md"),
                             "--content-file", str(self.content))
                digest, _ = self.preview(self.home / ".codex" / "AGENTS.md")
                self.assertEqual(self.apply(digest, "--yes")[0], 0)
                (self.home / ".codex" / "AGENTS.md").unlink()
        self.assertFalse(custom.exists())

    def test_codex_home_override_cannot_redirect_a_stored_preview(self):
        target = self.home / ".codex" / "AGENTS.md"
        digest, _ = self.preview(target)
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.outside / "codex")}):
            self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(), self.content.read_text())
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_antigravity_global_rules_are_allowed(self):
        target = self.home / ".gemini" / "config" / "rules" / "vibecode.md"
        digest, _ = self.preview(target)
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(), self.content.read_text())

    def test_preview_refuses_fifo_without_waiting_for_a_writer(self):
        target = self.repo / "AGENTS.md"
        os.mkfifo(target, 0o600)
        real_open = os.open
        def checked_open(path, flags, *args, **kwargs):
            if path == target.name:
                # Refuse before opening in a regressed implementation, avoiding a hung test.
                self.assertTrue(flags & os.O_NONBLOCK)
            return real_open(path, flags, *args, **kwargs)
        with mock.patch.object(iw.os, "open", side_effect=checked_open):
            err = self.refused("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertIn("not a regular file", err)
        self.assertFalse(self.plans.exists())

    def test_default_codex_and_antigravity_target_lists_remain_closed(self):
        for target in (self.home / ".codex" / "config.toml", self.home / ".codex" / "nested" / "AGENTS.md",
                       self.home / ".gemini" / "config" / "rules" / "nested" / "rule.md",
                       self.home / ".gemini" / "config" / "rules" / "rule.txt"):
            self.refused("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertFalse(self.plans.exists())

    def test_content_fifo_is_refused_before_timeout(self):
        fifo = self.outside / ("content" + ".fifo")
        os.mkfifo(fifo, 0o600)
        target = self.repo / ("AGENTS" + ".md")
        for script in (SCRIPT, COPY):
            with self.subTest(script=script.relative_to(ROOT)):
                try:
                    result = subprocess.run(
                        [sys.executable, "-I", str(script), "preview", "--target", str(target),
                         "--content-file", str(fifo)],
                        cwd=self.repo, env={"PATH": os.defpath, "HOME": str(self.home)},
                        capture_output=True, timeout=3, check=False)
                except subprocess.TimeoutExpired:
                    self.fail("content FIFO blocked preview")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"content file is not a regular file", result.stderr)
        self.assertFalse(target.exists())
        self.assertFalse(self.plans.exists())

    def test_antigravity_rules_symlink_is_refused(self):
        rules = self.home / ".gemini/config/rules"
        rules.parent.mkdir(parents=True)
        rules.symlink_to(self.outside)
        self.refused("preview", "--target", str(rules / "rule.md"), "--content-file", str(self.content))
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_refuses_digest_mismatch(self):
        target = self.repo / "AGENTS.md"
        digest, _ = self.preview(target)
        plan = self.plans / (digest + ".json")
        data = json.loads(plan.read_text())
        data["content"] = "tampered\n"
        plan.write_text(json.dumps(data))
        os.chmod(plan, 0o600)
        err = self.refused("apply", "--digest", digest, "--yes")
        self.assertIn("differs", err)
        self.assertFalse(target.exists())

    def test_refuses_when_file_changed_after_preview(self):
        target = self.repo / "AGENTS.md"
        target.write_text("old\n")
        digest, _ = self.preview(target)
        target.write_text("edited meanwhile\n")
        err = self.refused("apply", "--digest", digest, "--yes")
        self.assertIn("changed after", err)
        self.assertEqual(target.read_text(), "edited meanwhile\n")

    def test_plan_expires_after_sixty_minutes(self):
        target = self.repo / "AGENTS.md"
        digest, _ = self.preview(target)
        with mock.patch.object(iw.time, "time", return_value=time.time() + 3601):
            err = self.refused("apply", "--digest", digest, "--yes")
        self.assertIn("60 minutes", err)
        self.assertFalse(target.exists())

    def test_refuses_plan_with_open_mode(self):
        digest, _ = self.preview(self.repo / "AGENTS.md")
        os.chmod(self.plans / (digest + ".json"), 0o644)
        self.refused("apply", "--digest", digest, "--yes")

    def test_content_file_must_be_regular_text(self):
        link = self.outside / "link.md"
        link.symlink_to(self.content)
        self.refused("preview", "--target", str(self.repo / "AGENTS.md"), "--content-file", str(link))
        binary = self.outside / "bin.md"
        binary.write_bytes(b"a\x00b")
        self.refused("preview", "--target", str(self.repo / "AGENTS.md"), "--content-file", str(binary))

    def test_no_difference_stores_no_plan(self):
        target = self.repo / "AGENTS.md"
        target.write_text(self.content.read_text())
        code, out, _ = self.run_cli("preview", "--target", str(target), "--content-file", str(self.content))
        self.assertEqual((code, out.strip()), (0, "No difference."))

    def test_block_replaces_only_that_section(self):
        target = self.repo / "AGENTS.md"
        target.write_text("# Repo\n\nBuild with make.\n\n## Agent skills\n\nold text\n\n## Notes\n\nkeep me\n")
        block = self.outside / "block.md"
        block.write_text("## Agent skills\n\nnew text\n")
        digest, _ = self.preview(target, block, "--block", "Agent skills")
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(),
                         "# Repo\n\nBuild with make.\n\n## Agent skills\n\nnew text\n\n## Notes\n\nkeep me\n")

    def test_block_appends_when_missing_and_rejects_bad_blocks(self):
        target = self.repo / "CLAUDE.md"
        target.write_text("# Repo\n")
        block = self.outside / "block.md"
        block.write_text("## Work tracking\n\nThis repository uses work records.\n")
        digest, _ = self.preview(target, block, "--block", "Work tracking")
        self.assertEqual(self.apply(digest, "--yes")[0], 0)
        self.assertEqual(target.read_text(), "# Repo\n\n## Work tracking\n\nThis repository uses work records.\n")
        for heading, text in (("Other", "## Other\n"), ("Work tracking", "## Agent skills\n"),
                              ("Work tracking", "## Work tracking\n## Extra\n")):
            block.write_text(text)
            self.refused("preview", "--target", str(target), "--content-file", str(block), "--block", heading)

    def test_block_refuses_duplicate_sections(self):
        target = self.repo / "AGENTS.md"
        target.write_text("## Agent skills\na\n## Agent skills\nb\n")
        block = self.outside / "block.md"
        block.write_text("## Agent skills\nc\n")
        self.refused("preview", "--target", str(target), "--content-file", str(block), "--block", "Agent skills")

    def test_skill_copy_matches(self):
        self.assertEqual(SCRIPT.read_bytes(), COPY.read_bytes())


if __name__ == "__main__":
    unittest.main()
