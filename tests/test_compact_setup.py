"""Compaction writer acceptance; synthetic account and host files only."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/setup/scripts/compact_setup.py"
spec = importlib.util.spec_from_file_location("compact_setup", SCRIPT)
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)


class CompactSetupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.home = account(self, base / "home")
        # Test-only seam: the system temporary ancestor (/tmp is sticky and
        # world-writable on Linux) would be refused; every check on the
        # synthetic tree itself stays in force.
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
        self.claude = self.home / ".claude"
        self.codex = self.home / ".codex"
        self.claude.mkdir(mode=0o700)
        self.codex.mkdir(mode=0o700)
        self.target = self.claude / "settings.json"
        self.target.write_text('{"first": 1, "autoCompactWindow": 200000, "last": true}\n')
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "CODEX_HOME": str(self.codex)}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.plan = self.home / ".finolabs/vibecode/state/compact/preview.json"
        # Project, local and managed settings come only from a synthetic repository and file.
        self.repo = base / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.managed = base / "managed-settings.json"
        for patch in (mock.patch.object(cs.os, "getcwd", return_value=str(self.repo)),
                      mock.patch.object(cs, "managed_settings", return_value=[("managed", self.managed)])):
            patch.start()
            self.addCleanup(patch.stop)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", [str(SCRIPT), *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cs.main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def preview(self, host="claude", *extra):
        args = extra or ("--tokens", "150000")
        code, out, err = self.run_cli("preview", "--host", host, *args)
        self.assertEqual(code, 0, err)
        self.assertIn("Digest: ", out)
        return out.split("Digest: ")[1].splitlines()[0]

    def apply(self, digest):
        code, out, err = self.run_cli("apply", "--digest", digest, "--yes")
        self.assertEqual(code, 0, err)
        self.assertFalse(self.plan.exists())
        return out

    def refuse(self, *args):
        code, out, err = self.run_cli(*args)
        self.assertNotEqual(code, 0)
        self.assertEqual(len(err.splitlines()), 1, err)
        return out + err

    def snapshot(self):
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def test_preview_changes_only_private_plan(self):
        before = self.snapshot()
        self.preview()
        after = self.snapshot()
        after.pop(str(self.plan.relative_to(self.home)))
        self.assertEqual(before, after)
        self.assertEqual(stat.S_IMODE(self.plan.stat().st_mode), 0o600)

    def test_preview_and_save_bands_with_threshold(self):
        host = self.home / ".finolabs/vibecode/host.md"
        host.parent.mkdir(parents=True)
        original = "## Compaction stop\nEnabled: yes\nLimit bytes: 50000\n"
        host.write_text(original)
        before = self.target.read_bytes()
        code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000",
                                      "--bands", "70", "88")
        self.assertEqual(code, 0, err)
        self.assertIn("Nudge bands: 70 88", out)
        digest = out.split("Digest: ")[1].splitlines()[0]
        self.refuse("apply", "--digest", digest)
        self.assertEqual(host.read_text(), original)
        self.assertEqual(self.target.read_bytes(), before)
        self.apply(digest)
        self.assertIn("Nudge bands: 70 88", host.read_text())
        self.assertIn("Limit bytes: 50000", host.read_text())
        self.assertEqual(json.loads(self.target.read_bytes())["autoCompactWindow"], 150000)

    def test_bands_alone_keep_an_explicit_native_auto_value(self):
        # PR 599 round 3, code B3: saving only the bands leaves every native setting, `auto` included, as it is.
        host = self.home / ".finolabs/vibecode/host.md"
        host.parent.mkdir(parents=True)
        host.write_text("## Compaction stop\nEnabled: yes\n")
        native = '{"autoCompactWindow": "auto", "modelSettings": {"m": {"autoCompactWindow": "auto"}}}\n'
        self.target.write_text(native)
        code, out, err = self.run_cli("preview", "--host", "claude", "--bands", "70", "88")
        self.assertEqual(code, 0, err)
        self.assertIn("Native compaction settings: unchanged", out)
        self.assertNotIn("Target: " + str(self.target), out)
        self.apply(out.split("Digest: ")[1].splitlines()[0])
        self.assertIn("Nudge bands: 70 88", host.read_text())
        self.assertEqual(self.target.read_text(), native)
        self.assertEqual([p.name for p in self.claude.iterdir()], ["settings.json"])  # no backup either
        # With neither bands nor a threshold choice, preview still refuses.
        self.refuse("preview", "--host", "claude")
        for extra in (("--clear-model-overrides",), ("--model", "m")):
            self.refuse("preview", "--host", "claude", "--bands", "70", "88", *extra)
        details = (SCRIPT.parents[1] / "references/compaction-details.md").read_text()
        self.assertIn("run `preview --host <claude|codex> --bands <first> <second>` without `--tokens` or `--off`", details)

    def test_codex_save_rechecks_host_and_preserves_examples(self):
        host = self.home / ".finolabs/vibecode/host.md"
        host.parent.mkdir(parents=True)
        example = "~~~\n## Compaction stop\nNudge bands: 61 78\n~~~\n"
        host.write_text(example)
        args = ("codex", "--tokens", "150000", "--bands", "50", "99")
        digest = self.preview(*args)
        host.write_text(example + "## Other\nKeep this edit.\n")
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertFalse((self.codex / "config.toml").exists())
        self.apply(self.preview(*args))
        self.assertTrue(host.read_text().startswith(example + "## Other\nKeep this edit.\n"))
        self.assertIn("## Compaction stop\n\nNudge bands: 50 99", host.read_text())

    def test_converted_band_preview_binds_the_rebuilt_native_window_output(self):
        machine = self.home / ".finolabs/vibecode/settings.json"
        machine.parent.mkdir(parents=True, exist_ok=True)
        machine.write_text('{"schema":1,"converted":"2026-11-01"}')
        machine.chmod(0o600)
        token = self.preview("claude", "--tokens", "150000", "--bands", "70", "88")
        before = self.snapshot()
        original = cs.transform

        def drift(*args):
            raw, change = original(*args)
            return raw + b" ", change

        with mock.patch.object(cs, "transform", side_effect=drift):
            self.assertIn("preview stale", self.refuse("apply", "--digest", token, "--yes"))
        self.assertEqual(self.snapshot(), before)

    def test_refuse_invalid_bands_before_saving_preview(self):
        for pair in (("70", "70"), ("88", "70"), ("49", "88"), ("70", "100"), ("70.5", "88")):
            with self.subTest(pair=pair):
                self.refuse("preview", "--host", "codex", "--tokens", "150000", "--bands", *pair)
                self.assertFalse(self.plan.exists())

    def test_claude_preserves_keys_order_and_backup_mode(self):
        before = self.target.read_bytes()
        self.target.chmod(0o640)
        self.apply(self.preview())
        self.assertEqual(self.target.read_text(), '{\n  "first": 1,\n  "autoCompactWindow": 150000,\n  "last": true\n}\n')
        backup, = self.claude.glob("settings.json.bak-*")
        self.assertEqual(backup.read_bytes(), before)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o640)

    def test_backup_never_overwritten(self):
        self.apply(self.preview())
        backup, = self.claude.glob("*.bak-*")
        before = backup.read_bytes()
        self.apply(self.preview("claude", "--tokens", "180000"))
        self.assertEqual(backup.read_bytes(), before)
        self.assertTrue(Path(str(backup) + "-1").exists())

    def test_codex_insert_replace_remove_preserves_other_bytes(self):
        target = self.codex / "config.toml"
        original = b'# untouched\r\nmodel = "example"\r\n[features]\r\nflag = true\r\n'
        target.write_bytes(original)
        self.apply(self.preview("codex"))
        expected = original.replace(b'[features]', b'model_auto_compact_token_limit = 150000\r\n[features]')
        self.assertEqual(target.read_bytes(), expected)
        self.apply(self.preview("codex", "--tokens", "200000"))
        self.assertEqual(target.read_bytes(), expected.replace(b'150000', b'200000'))
        self.apply(self.preview("codex", "--off"))
        self.assertEqual(target.read_bytes(), original)

    def test_codex_no_table_and_missing_file(self):
        target = self.codex / "config.toml"
        self.apply(self.preview("codex"))
        self.assertEqual(target.read_bytes(), b'model_auto_compact_token_limit = 150000\n')
        target.write_bytes(b'model = "example"')
        self.apply(self.preview("codex"))
        self.assertEqual(target.read_bytes(), b'model = "example"\nmodel_auto_compact_token_limit = 150000\n')

    def test_codex_replacement_preserves_trailing_comment(self):
        target = self.codex / "config.toml"
        for parser in (cs.tomllib, None):
            for ending in (b"\n", b"\r\n", b""):
                with self.subTest(parser=parser, ending=ending), mock.patch.object(cs, "tomllib", parser):
                    original = b'# before\nmodel_auto_compact_token_limit = 200000 \t# keep # comment' + ending
                    target.write_bytes(original)
                    self.apply(self.preview("codex"))
                    self.assertEqual(target.read_bytes(), original.replace(b'200000', b'150000'))

    def test_off_and_no_difference(self):
        self.apply(self.preview("claude", "--off"))
        self.assertEqual(json.loads(self.target.read_bytes()), {"first": 1, "last": True})
        for host in ("claude", "codex"):
            before = self.snapshot()
            out = self.apply(self.preview(host, "--off"))
            self.assertIn("No difference.", out)
            self.assertEqual(before, self.snapshot())

    def test_same_value_does_not_rewrite_or_create_backup(self):
        cases = (("claude", self.target, b'{"autoCompactWindow":200000,"other":true}'),
                 ("codex", self.codex / "config.toml",
                  b'"model_auto_compact_token_limit"=200_000 \t# keep\r\n'))
        for host, target, raw in cases:
            with self.subTest(host=host):
                target.write_bytes(raw)
                before = self.snapshot()
                info = target.stat()
                code, out, err = self.run_cli("preview", "--host", host, "--tokens", "200000")
                self.assertEqual(code, 0, err)
                self.assertIn("No difference.", out)
                self.assertIn("(not needed)", out)
                digest = out.split("Digest: ")[1].splitlines()[0]
                with mock.patch.object(cs, "write_target", side_effect=AssertionError("unexpected write")):
                    self.assertIn("No difference.", self.apply(digest))
                self.assertEqual(self.snapshot(), before)
                self.assertEqual((target.stat().st_ino, target.stat().st_mtime_ns),
                                 (info.st_ino, info.st_mtime_ns))

    def test_prefix_digest(self):
        digest = self.preview()
        before = self.snapshot()
        self.refuse("apply", "--digest", digest[:12], "--yes")
        self.assertEqual(before, self.snapshot())

    def test_missing_yes(self):
        digest = self.preview()
        before = self.snapshot()
        self.refuse("apply", "--digest", digest)
        self.assertEqual(before, self.snapshot())

    def test_expired_preview(self):
        with mock.patch("time.time", return_value=100000):
            digest = self.preview()
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertTrue(self.plan.exists())

    def test_edited_plan(self):
        digest = self.preview()
        saved = json.loads(self.plan.read_bytes())
        saved["plan"]["tokens"] = 250000
        self.plan.write_text(json.dumps(saved))
        self.refuse("apply", "--digest", digest, "--yes")

    def test_unreadable_plan(self):
        digest = self.preview()
        self.plan.unlink()
        self.plan.mkdir()
        self.refuse("apply", "--digest", digest, "--yes")

    def test_changed_target(self):
        digest = self.preview()
        self.target.write_text('{"changed":true}')
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertFalse(list(self.claude.glob("*.bak-*")))

    def test_symlink_target(self):
        original = self.claude / "original.json"
        self.target.rename(original)
        self.target.symlink_to(original)
        self.refuse("preview", "--host", "claude", "--tokens", "150000")

    def test_symlink_component(self):
        alias = self.home / "alias"
        alias.symlink_to(self.claude, target_is_directory=True)
        self.refuse("preview", "--host", "claude", "--folder", str(alias), "--tokens", "150000")

    def test_group_writable_folder(self):
        self.claude.chmod(0o770)
        self.refuse("preview", "--host", "claude", "--tokens", "150000")

    def test_git_work_tree(self):
        (self.home / ".git").write_text("gitdir: elsewhere")
        self.refuse("preview", "--host", "claude", "--tokens", "150000")

    def test_out_of_range_and_noninteger(self):
        for host, values in (("claude", (99999, 1000001, "1.5")), ("codex", (999, 10000001, "true"))):
            for value in values:
                with self.subTest(host=host, value=value):
                    self.refuse("preview", "--host", host, "--tokens", str(value))
        self.assertFalse(self.plan.exists())

    def test_invalid_json(self):
        self.target.write_text('{invalid private-content')
        out = self.refuse("preview", "--host", "claude", "--off")
        self.assertNotIn("private-content", out)
        self.assertFalse(self.plan.exists())

    def test_nonobject_json(self):
        self.target.write_text('["private-content"]')
        self.refuse("preview", "--host", "claude", "--off")
        self.assertFalse(self.plan.exists())

    def test_antigravity(self):
        before = self.snapshot()
        out = self.refuse("preview", "--host", "antigravity", "--off")
        self.assertIn("no documented setting; /compact only", out)
        self.assertEqual(before, self.snapshot())

    def test_environment_names_only(self):
        names = ("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "DISABLE_AUTO_COMPACT")
        with mock.patch.dict(os.environ, dict.fromkeys(names, "private-env-value")):
            code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000")
        self.assertEqual(code, 0, err)
        for name in names:
            self.assertIn(name, out)
        self.assertNotIn("private-env-value", out)
        self.assertNotIn('"first"', out)
        self.assertIn("sessions started afterwards", out)

    def test_claude_per_model_override_warns_without_exposing_contents(self):
        warning = "Warning: modelSettings contains a per-model autoCompactWindow that overrides the top-level setting."
        for tokens in (("--tokens", "150000"), ("--tokens", "200000"), ("--off",)):
            with self.subTest(tokens=tokens):
                models = {"other-model": {"other": True},
                          "private-model": {"autoCompactWindow": "private-value", "other": True},
                          "another-model": {"autoCompactWindow": 987654}}
                self.target.write_text(json.dumps({"autoCompactWindow": 200000, "modelSettings": models}))
                before = self.target.read_bytes()
                code, out, err = self.run_cli("preview", "--host", "claude", *tokens)
                self.assertEqual(code, 0, err)
                self.assertIn(warning, out)
                self.assertEqual(self.target.read_bytes(), before)
                digest = out.split("Digest: ")[1].splitlines()[0]
                applied = self.apply(digest)
                self.assertIn(warning, applied)
                for output in (out, applied):
                    self.assertNotIn("private-model", output)
                    self.assertNotIn("private-value", output)
                    self.assertNotIn("987654", output)
                expected = {"modelSettings": models}
                if tokens[0] == "--tokens":
                    expected["autoCompactWindow"] = int(tokens[1])
                self.assertEqual(json.loads(self.target.read_bytes()), expected)

    def test_claude_clear_model_overrides_removes_only_the_per_model_window(self):
        models = {"other-model": {"other": True},
                  "private-model": {"autoCompactWindow": "private-value", "other": True},
                  "another-model": {"autoCompactWindow": 987654}}
        for tokens in (("--tokens", "150000"), ("--tokens", "200000"), ("--off",)):
            with self.subTest(tokens=tokens):
                self.target.write_text(json.dumps({"autoCompactWindow": 200000, "modelSettings": models}))
                code, out, err = self.run_cli("preview", "--host", "claude", *tokens, "--clear-model-overrides")
                self.assertEqual(code, 0, err)
                self.assertIn("Per-model autoCompactWindow: removed from 2 model setting(s)", out)
                self.assertNotIn("Warning: modelSettings", out)
                applied = self.apply(out.split("Digest: ")[1].splitlines()[0])
                for output in (out, applied):
                    self.assertNotIn("private-model", output)
                    self.assertNotIn("private-value", output)
                    self.assertNotIn("987654", output)
                expected = {"modelSettings": {"other-model": {"other": True}, "private-model": {"other": True},
                                              "another-model": {}}}
                if tokens[0] == "--tokens":
                    expected["autoCompactWindow"] = int(tokens[1])
                self.assertEqual(json.loads(self.target.read_bytes()), expected)
        # Without overrides the flag changes nothing; without the flag the preview says how to clear them.
        self.target.write_text(json.dumps({"autoCompactWindow": 150000}))
        code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000", "--clear-model-overrides")
        self.assertIn("No difference.", out)
        self.target.write_text(json.dumps({"modelSettings": models}))
        code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000")
        self.assertIn("2 model setting(s); preview again with --clear-model-overrides", out)
        self.refuse("preview", "--host", "codex", "--tokens", "150000", "--clear-model-overrides")

    def test_claude_preview_warns_when_auto_compaction_is_off_anywhere(self):
        for label, path in (("user", self.target), ("project", self.repo / ".claude/settings.json"),
                            ("local", self.repo / ".claude/settings.local.json"), ("managed", self.managed)):
            with self.subTest(source=label):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"autoCompactEnabled": False, "zq-key": "zq-value"}))
                code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000")
                self.assertEqual(code, 0, err)
                self.assertIn(f"Warning: autoCompactEnabled is false in {label} settings, so the window shown "
                              "here does nothing until auto-compaction is on.", out)
                self.assertNotIn("zq-", out)
                path.write_text(json.dumps({"autoCompactEnabled": True}) if path == self.target else "{}")
        code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000")
        self.assertNotIn("autoCompactEnabled", out)
        # Environment variables are named, never valued.
        with mock.patch.dict(os.environ, {"DISABLE_AUTO_COMPACT": "zq-value",
                                          "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "zq-value"}):
            code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000")
        for name in ("DISABLE_AUTO_COMPACT", "CLAUDE_CODE_AUTO_COMPACT_WINDOW"):
            self.assertIn(f"Warning: {name} is set", out)
        self.assertNotIn("zq-", out)

    def test_conflicts_read_only_the_compaction_keys(self):
        files = [("user", b'{"autoCompactWindow": 300000, "x": "private"}'), ("local", b'{"autoCompactEnabled": false}'),
                 ("project", b"not json"), ("managed", b"[]")]
        self.assertEqual(cs.auto_compact_conflicts(files, {"DISABLE_AUTO_COMPACT": "private"}),
                         (True, ["autoCompactEnabled is false in local settings", "DISABLE_AUTO_COMPACT is set"]))
        self.assertEqual(cs.auto_compact_conflicts([("user", b'{"modelSettings": {"m": {"autoCompactWindow": 1}}}')], {}),
                         (True, []))
        self.assertEqual(cs.auto_compact_conflicts([], {}), (False, []))

    def test_claude_only_per_model_threshold_keys_warn(self):
        for models in (None, [], "private-value", {"private-model": None},
                       {"private-model": {"other": {"autoCompactWindow": 123456}}}):
            with self.subTest(models=models):
                self.target.write_text(json.dumps({"modelSettings": models}))
                code, out, err = self.run_cli("preview", "--host", "claude", "--tokens", "150000")
                self.assertEqual(code, 0, err)
                self.assertNotIn("Warning:", out)

    def test_multiple_folders_preflight_all_before_writing(self):
        extra = self.home / "extra"
        extra.mkdir(mode=0o700)
        other = extra / "settings.json"
        other.write_text('{}')
        digest = self.preview("claude", "--folder", str(self.claude), "--folder", str(extra), "--tokens", "150000")
        other.write_text('[]')
        before = self.snapshot()
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertEqual(before, self.snapshot())

    def test_codex_multiline_strings_and_table_keys_untouched(self):
        target = self.codex / "config.toml"
        original = b'note = """\n[not_a_table]\nmodel_auto_compact_token_limit = 77\n"""\n[real]\nmodel_auto_compact_token_limit = 88\n'
        target.write_bytes(original)
        self.apply(self.preview("codex"))
        self.assertEqual(target.read_bytes(), original.replace(b'[real]', b'model_auto_compact_token_limit = 150000\n[real]'))

    def test_codex_invalid_toml(self):
        (self.codex / "config.toml").write_text('model = [private-content')
        self.refuse("preview", "--host", "codex", "--tokens", "150000")

    def test_json_duplicate_and_nonfinite_values_refused(self):
        for raw in ('{"other": 1e400}', '{"other": NaN}', '{"other": 1, "other": 2}'):
            with self.subTest(raw=raw):
                self.target.write_text(raw)
                self.refuse("preview", "--host", "claude", "--tokens", "150000")
                self.assertEqual(self.target.read_text(), raw)

    def test_deep_json_and_plan_refused_on_one_line(self):
        self.target.write_text('[' * 1500 + '0' + ']' * 1500)
        self.refuse("preview", "--host", "claude", "--tokens", "150000")
        self.target.write_text('{}')
        digest = self.preview()
        self.plan.write_text('[' * 1500 + '0' + ']' * 1500)
        self.refuse("apply", "--digest", digest, "--yes")

    def test_codex_integer_literals_without_tomllib(self):
        target = self.codex / "config.toml"
        with mock.patch.object(cs, "tomllib", None):
            for literal in ("0x30d40", "0o606500", "0b110000110101000000", "200_000"):
                with self.subTest(literal=literal):
                    target.write_text('model_auto_compact_token_limit = ' + literal + '\n[features]\nflag = true\n')
                    self.apply(self.preview("codex"))
                    self.assertEqual(target.read_text(), 'model_auto_compact_token_limit = 150000\n[features]\nflag = true\n')
            target.write_text('model_auto_compact_token_limit = 0x30d40\n')
            self.apply(self.preview("codex", "--off"))
            self.assertEqual(target.read_bytes(), b'')
            code, out, err = self.run_cli("preview", "--host", "codex", "--off")
            self.assertEqual(code, 0, err)
            self.assertIn("TOML parse check skipped", out)
            target.write_text('model_auto_compact_token_limit = "private-content"\n')
            self.refuse("preview", "--host", "codex", "--tokens", "150000")

    def test_target_permissions_and_wrong_owner(self):
        self.target.chmod(0o660)
        self.refuse("preview", "--host", "claude", "--tokens", "150000")
        self.target.chmod(0o600)
        real_fstat = os.fstat
        def foreign_file(fd):
            info = real_fstat(fd)
            if stat.S_ISREG(info.st_mode):
                values = list(info)
                values[4] = os.getuid() + 1
                return os.stat_result(values)
            return info
        with mock.patch.object(os, "fstat", side_effect=foreign_file):
            self.refuse("preview", "--host", "claude", "--tokens", "150000")

    def test_symlink_replacement_after_preview(self):
        digest = self.preview()
        original = self.claude / "original.json"
        self.target.rename(original)
        self.target.symlink_to(original)
        before = original.read_bytes()
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertEqual(original.read_bytes(), before)
        self.assertFalse(list(self.claude.glob("*.bak-*")))

    def test_toml_fallback_refuses_ambiguous_key_forms(self):
        target = self.codex / "config.toml"
        forms = ('"\\u006dodel_auto_compact_token_limit" = 200000\n',
                 'model_auto_compact_token_limit.child = 1\n',
                 '[other]\nx = 1\n[model_auto_compact_token_limit]\ny = 2\n')
        with mock.patch.object(cs, "tomllib", None):
            for raw in forms:
                with self.subTest(raw=raw):
                    target.write_text(raw)
                    self.refuse("preview", "--host", "codex", "--tokens", "150000")
                    self.assertEqual(target.read_text(), raw)

    def test_nonprivate_plan_refused(self):
        digest = self.preview()
        self.plan.chmod(0o644)
        self.refuse("apply", "--digest", digest, "--yes")

    # Project scope: one repository's untracked .claude/settings.local.json.
    def project(self, *args):
        return self.preview("claude", "--project", str(self.repo), *(args or ("--tokens", "400000")))

    def write_index(self, *paths):
        entries = b""
        for path in paths:
            entry = b"\0" * 60 + struct.pack(">H", len(path)) + path
            entries += entry + b"\0" * (((62 + len(path)) // 8 + 1) * 8 - len(entry))
        (self.repo / ".git/index").write_bytes(b"DIRC" + struct.pack(">II", 2, len(paths)) + entries + b"\0" * 20)

    def test_project_scope_creates_only_the_local_file(self):
        before = self.snapshot()
        digest = self.project()
        self.assertFalse((self.repo / ".claude").exists())  # preview writes nothing in the repository
        self.write_index(b"README.md")
        out = self.apply(digest)
        local = self.repo / ".claude/settings.local.json"
        self.assertIn("Updated: " + str(local), out)
        self.assertEqual(json.loads(local.read_text()), {"autoCompactWindow": 400000})
        self.assertEqual(stat.S_IMODE(local.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.repo / ".claude").stat().st_mode), 0o700)
        self.assertEqual(before, self.snapshot())  # the user-scope settings are untouched
        self.assertEqual(sorted(p.name for p in (self.repo / ".claude").iterdir()), ["settings.local.json"])

    def test_project_scope_preserves_keys_backs_up_and_removes(self):
        (self.repo / ".claude").mkdir(mode=0o755)
        local = self.repo / ".claude/settings.local.json"
        local.write_text('{"permissions": {"allow": []}, "autoCompactWindow": 300000}\n')
        code, out, err = self.run_cli("preview", "--host", "claude", "--project", str(self.repo), "--tokens", "450000")
        self.assertEqual(code, 0, err)
        for words in ("Scope: this repository on this machine", "autoCompactWindow: 300000 -> 450000", "Exists: yes"):
            self.assertIn(words, out)
        self.apply(out.split("Digest: ")[1].splitlines()[0])
        self.assertEqual(json.loads(local.read_text()), {"permissions": {"allow": []}, "autoCompactWindow": 450000})
        backup, = (self.repo / ".claude").glob("settings.local.json.bak-*")
        self.assertIn("300000", backup.read_text())
        self.apply(self.project("--off"))
        self.assertEqual(json.loads(local.read_text()), {"permissions": {"allow": []}})

    def test_project_scope_warns_from_the_target_repository(self):
        # Review of PR 339: the off-switch warning reads the --project repository, not the working folder's.
        (self.repo / ".claude").mkdir(mode=0o700)
        (self.repo / ".claude/settings.json").write_text(json.dumps({"autoCompactEnabled": False}))
        code, out, err = self.run_cli("preview", "--host", "claude", "--project", str(self.repo), "--tokens", "450000")
        self.assertEqual(code, 0, err)
        self.assertIn("does nothing until auto-compaction is on", out)

    def test_project_scope_off_without_folder_creates_nothing(self):
        self.assertIn("No difference.", self.apply(self.project("--off")))
        self.assertFalse((self.repo / ".claude").exists())

    def test_project_scope_refusals(self):
        sub = self.repo / "sub"
        sub.mkdir()
        cases = (("--host", "codex", "--project", str(self.repo), "--tokens", "150000"),
                 ("--host", "claude", "--project", str(self.repo), "--folder", str(self.claude), "--tokens", "150000"),
                 ("--host", "claude", "--project", str(sub), "--tokens", "150000"),
                 ("--host", "claude", "--project", "repo", "--tokens", "150000"),
                 ("--host", "claude", "--project", str(self.home), "--tokens", "150000"))
        for args in cases:
            with self.subTest(args=args):
                self.refuse("preview", *args)
        self.assertFalse(self.plan.exists())

    def test_project_scope_refuses_a_tracked_or_unreadable_index_and_unsafe_folder(self):
        self.write_index(b".Claude/Settings.Local.json")
        self.assertIn("tracked by Git", self.refuse("preview", "--host", "claude", "--project", str(self.repo),
                                                    "--tokens", "150000"))
        (self.repo / ".git/index").write_bytes(b"not an index")
        self.refuse("preview", "--host", "claude", "--project", str(self.repo), "--tokens", "150000")
        (self.repo / ".git/index").unlink()
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude").chmod(0o777)
        self.refuse("preview", "--host", "claude", "--project", str(self.repo), "--tokens", "150000")
        (self.repo / ".claude").rmdir()
        (self.repo / ".claude").symlink_to(self.claude, target_is_directory=True)
        self.refuse("preview", "--host", "claude", "--project", str(self.repo), "--tokens", "150000")

    def test_project_scope_refuses_a_file_that_appeared_or_a_tracked_file_at_apply(self):
        digest = self.project()
        (self.repo / ".claude").mkdir(mode=0o700)
        (self.repo / ".claude/settings.local.json").write_text("{}")
        self.refuse("apply", "--digest", digest, "--yes")
        (self.repo / ".claude/settings.local.json").unlink()
        digest = self.project()
        self.write_index(b".claude/settings.local.json")
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertFalse((self.repo / ".claude/settings.local.json").exists())

    def test_plan_scope_is_part_of_the_digest(self):
        digest = self.project()
        saved = json.loads(self.plan.read_bytes())
        saved["plan"]["scope"] = "user"
        self.plan.write_text(json.dumps(saved))
        self.plan.chmod(0o600)
        self.refuse("apply", "--digest", digest, "--yes")
        self.assertFalse((self.repo / ".claude").exists())

    # Per-model value: --model <id> writes modelSettings.<id>.autoCompactWindow.
    def test_model_sets_a_new_entry_and_keeps_every_other_key(self):
        out = self.run_cli("preview", "--host", "claude", "--model", "model-a.5[1m]", "--tokens", "500000")[1]
        self.assertIn("modelSettings.model-a.5[1m].autoCompactWindow: absent -> 500000", out)
        self.apply(out.split("Digest: ")[1].splitlines()[0])
        self.assertEqual(self.target.read_text(), '{\n  "first": 1,\n  "autoCompactWindow": 200000,\n  "last": true,\n'
                         '  "modelSettings": {\n    "model-a.5[1m]": {\n      "autoCompactWindow": 500000\n    }\n  }\n}\n')
        backup, = self.claude.glob("settings.json.bak-*")

    def test_model_replaces_and_removes_with_empty_entry_cleanup(self):
        self.target.write_text(json.dumps({"autoCompactWindow": 200000, "modelSettings": {
            "model-a": {"autoCompactWindow": 300000}, "model-b": {"autoCompactWindow": 400000, "effort": "x"}}}))
        out = self.run_cli("preview", "--host", "claude", "--model", "model-b", "--tokens", "450000")[1]
        self.assertIn("modelSettings.model-b.autoCompactWindow: 400000 -> 450000", out)
        self.apply(out.split("Digest: ")[1].splitlines()[0])
        self.assertEqual(list(json.loads(self.target.read_text())["modelSettings"]["model-b"]),
                         ["autoCompactWindow", "effort"])
        self.apply(self.preview("claude", "--model", "model-b", "--off"))
        self.apply(self.preview("claude", "--model", "model-a", "--off"))
        self.assertEqual(json.loads(self.target.read_text()),
                         {"autoCompactWindow": 200000, "modelSettings": {"model-b": {"effort": "x"}}})

    def test_model_no_difference(self):
        self.target.write_text(json.dumps({"modelSettings": {"model-a": {"autoCompactWindow": 300000}}}))
        before = self.target.read_bytes()
        for args in (("--tokens", "300000"), ("--off",)):
            model = "model-a" if args[0] == "--tokens" else "model-b"
            with self.subTest(args=args):
                out = self.run_cli("preview", "--host", "claude", "--model", model, *args)[1]
                self.assertIn("No difference.", out)
                self.assertIn("No difference.", self.apply(out.split("Digest: ")[1].splitlines()[0]))
                self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(list(self.claude.glob("*.bak-*")), [])

    def test_model_refusals(self):
        for args in (("--host", "codex", "--model", "model-a", "--tokens", "150000"),
                     ("--host", "claude", "--model", "model-a", "--clear-model-overrides", "--tokens", "150000"),
                     *(("--host", "claude", "--model", bad, "--tokens", "150000")
                       for bad in ("Model-a", "m" * 65, "model/a", "model a", "", "-model", "model\n"))):
            with self.subTest(args=args):
                self.refuse("preview", *args)
        self.assertFalse(self.plan.exists())
        for data in ({"modelSettings": ["model-a"]}, {"modelSettings": None}, {"modelSettings": {"model-a": 5}}):
            with self.subTest(data=data):
                self.target.write_text(json.dumps(data))
                self.refuse("preview", "--host", "claude", "--model", "model-a", "--tokens", "150000")

    def test_model_in_plan_is_checked_at_apply(self):
        digest = self.preview("claude", "--model", "model-a", "--tokens", "150000")
        saved = json.loads(self.plan.read_bytes())
        self.assertEqual(saved["plan"]["model"], "model-a")
        for model in ("model-b", None):
            with self.subTest(model=model):
                saved["plan"]["model"] = model
                self.plan.write_text(json.dumps(saved))
                self.plan.chmod(0o600)
                self.refuse("apply", "--digest", digest, "--yes")
        # A plan without the key, or with an invalid id under a matching digest, is refused.
        for change in ("drop", "Bad/Id"):
            with self.subTest(change=change):
                plan = dict(saved["plan"])
                if change == "drop":
                    del plan["model"]
                else:
                    plan["model"] = change
                self.plan.write_text(json.dumps({"plan": plan, "digest": cs.digest(plan)}))
                self.plan.chmod(0o600)
                self.refuse("apply", "--digest", cs.digest(plan), "--yes")
        self.assertNotIn("model-a", self.target.read_text())

    def test_model_prints_other_models_only_as_a_count(self):
        self.target.write_text(json.dumps({"modelSettings": {
            "private-model": {"autoCompactWindow": "private-value"}, "another-model": {"autoCompactWindow": 987654},
            "model-a": {"autoCompactWindow": 300000}}}))
        code, out, err = self.run_cli("preview", "--host", "claude", "--model", "model-a", "--tokens", "150000")
        self.assertEqual(code, 0, err)
        self.assertIn("Per-model autoCompactWindow: 2 other model setting(s) keep their own value.", out)
        applied = self.apply(out.split("Digest: ")[1].splitlines()[0])
        for output in (out, applied, err):
            for word in ("private-model", "private-value", "another-model", "987654"):
                self.assertNotIn(word, output)

    def test_model_with_project_scope(self):
        digest = self.project("--model", "model-a", "--tokens", "450000")
        self.assertEqual(json.loads(self.plan.read_bytes())["plan"]["scope"], "project")
        self.apply(digest)
        local = self.repo / ".claude/settings.local.json"
        self.assertEqual(json.loads(local.read_text()), {"modelSettings": {"model-a": {"autoCompactWindow": 450000}}})
        self.apply(self.project("--model", "model-a", "--off"))
        self.assertEqual(json.loads(local.read_text()), {"modelSettings": {}})


if __name__ == "__main__":
    unittest.main()
