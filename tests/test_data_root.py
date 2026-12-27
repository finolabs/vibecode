"""Data-root trust and relocation regressions using synthetic account homes."""

import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import pwd
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_shared_copies import ci_copy_groups

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import data_root as dr
import fnl_metrics as fm


class DataRootTest(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.gettempdir()).resolve()
        # Relocation itself must still enforce real ancestors, including on hosts whose temp dir is shared.
        if any(p.stat().st_mode & 0o022 or (p / ".git").exists() for p in (base, *base.parents)):
            base = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library/Caches"
            if not base.is_dir():
                base = ROOT.parent
        self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        patcher = mock.patch.object(pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.default = self.home / ".finolabs/vibecode"
        self.target = self.home / "moved"
        self.pointer = self.default / "root.json"
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "FNL_STATE_DIR": "",
            "XDG_STATE_HOME": "", "XDG_CONFIG_HOME": "", "ORCHESTRATION_HOST_CONFIG": ""}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def pointer_to(self, root=None, identity="test-root"):
        self.default.mkdir(parents=True, exist_ok=True)
        state = self.default / "state"
        state.mkdir(exist_ok=True)
        (state / "consent.json").write_text('{"retention_days":30,"date":"2026-01-01"}')
        self.target.mkdir(exist_ok=True, mode=0o700)
        (self.target / ".root-id").write_text("test-root")
        self.pointer.write_text(json.dumps({"root": str(root or self.target), "id": identity}))

    def invalid(self):
        self.assertEqual(dr.data_root(), (self.default, "invalid"))
        self.assertIsNone(dr.consent_root())
        self.assertIsNone(fm.read_consent())
        import mode
        self.assertEqual(mode.effective(keys=("auto_gate",)), {"auto_gate": "off"})
        with self.assertRaises((OSError, ValueError)):
            with dr.data_folder("state/quota", create=True):
                pass

    def test_default_without_pointer(self):
        self.assertEqual(dr.data_root(), (self.default, "default"))
        self.assertEqual(dr.consent_root(), self.default)

    def test_group_writable_home_without_pointer(self):
        self.home.chmod(0o775)
        self.assertEqual(dr.data_root(), (self.default, "default"))

    def test_valid_pointer(self):
        self.pointer_to()
        self.assertEqual(dr.data_root(), (self.target, "relocated"))

    def test_relative_pointer_root(self):
        self.pointer_to("relative")
        self.invalid()

    def test_symlink_pointer(self):
        self.pointer_to()
        saved = self.home / "saved"
        self.pointer.rename(saved)
        self.pointer.symlink_to(saved)
        self.invalid()

    def test_foreign_pointer(self):
        self.pointer_to()
        original = os.fstat
        inode = self.pointer.stat().st_ino
        def foreign(fd):
            value = original(fd)
            return SimpleNamespace(st_mode=value.st_mode, st_size=value.st_size,
                                   st_uid=os.getuid() + 1) if value.st_ino == inode else value
        with mock.patch.object(os, "fstat", side_effect=foreign):
            self.invalid()

    def test_oversized_pointer(self):
        self.pointer_to()
        self.pointer.write_bytes(b" " * 1025)
        self.invalid()

    def test_truncated_pointer(self):
        self.pointer_to()
        self.pointer.write_text('{"root":')
        self.invalid()

    def test_non_json_pointer(self):
        self.pointer_to()
        self.pointer.write_text("not json")
        self.invalid()

    def test_mismatched_id(self):
        self.pointer_to(identity="other")
        self.invalid()

    def test_symlink_root(self):
        self.pointer_to()
        other = self.home / "other"
        self.target.rename(other)
        self.target.symlink_to(other, target_is_directory=True)
        self.invalid()

    def test_group_writable_root(self):
        self.pointer_to()
        self.target.chmod(0o770)
        self.invalid()

    def test_root_inside_git_work_tree(self):
        self.pointer_to()
        (self.home / ".git").write_text("gitdir: ignored")
        self.invalid()

    def test_writable_ancestor(self):
        self.pointer_to()
        self.home.chmod(0o770)
        self.addCleanup(self.home.chmod, 0o700)
        self.invalid()

    def test_foreign_ancestor(self):
        self.pointer_to()
        original = os.fstat
        inode = self.home.parent.stat().st_ino
        def foreign(fd):
            value = original(fd)
            return SimpleNamespace(st_mode=value.st_mode, st_uid=os.getuid() + 1) if value.st_ino == inode else value
        with mock.patch.object(os, "fstat", side_effect=foreign):
            self.invalid()

    def test_environment_cannot_supply_consent(self):
        decoy = self.home / "decoy"
        decoy.mkdir()
        (decoy / "consent.json").write_text('{"retention_days":90,"date":"2026-01-01"}')
        with mock.patch.dict(os.environ, {"FNL_STATE_DIR": str(decoy), "HOME": str(decoy),
                "XDG_STATE_HOME": str(decoy), "XDG_CONFIG_HOME": str(decoy),
                "ORCHESTRATION_HOST_CONFIG": str(decoy / "host.md")}):
            self.assertIsNone(fm.read_consent())
            self.assertEqual(dr.data_root(), (self.default, "default"))
            with dr.data_folder("state/quota", create=True) as folder:
                dr.atomic_write(folder, "marker", b"canonical")
        self.assertTrue((self.default / "state/quota/marker").exists())
        self.assertFalse((decoy / "marker").exists())

    def test_relocated_consent_and_opt_ins_ignore_old_folder(self):
        self.pointer_to()
        self.target.joinpath("host.md").write_text("## Auto gate\non\n## Routing\noff\n## Delegation mode\nauto\n## Instruction check\n- Instruction check: on\n")
        self.default.joinpath("host.md").write_text("## Auto gate\noff\n## Routing\non\n")
        import mode
        with mock.patch.dict(os.environ, {"ORCHESTRATION_HOST_CONFIG": str(self.default / "host.md")}, clear=True):
            self.assertEqual(mode.effective(keys=("auto_gate", "routing")), {"auto_gate": "on", "routing": "off"})
            fm.write_consent(90)
            self.assertIsNotNone(fm.read_consent())
            self.assertEqual(json.loads((self.default / "state/consent.json").read_text())["retention_days"], 30)
            self.target.joinpath("host.md").write_text("## Auto gate\noff\n")
            self.default.joinpath("host.md").write_text("## Auto gate\non\n")
            self.assertEqual(mode.effective(keys=("auto_gate",)), {"auto_gate": "off"})

    def test_invalid_pointer_does_not_reactivate_old_consent(self):
        fm.write_consent(90)
        self.pointer_to(identity="mismatch")
        self.invalid()

    def test_unsafe_consent_component(self):
        outside = self.home / "outside"
        outside.mkdir()
        outside.joinpath("consent.json").write_text('{"retention_days":90,"date":"2026-01-01"}')
        self.default.mkdir(parents=True)
        self.default.joinpath("state").symlink_to(outside, target_is_directory=True)
        self.assertIsNone(fm.read_consent())

    def location(self):
        spec = importlib.util.spec_from_file_location("data_location", ROOT / "skills/setup/scripts/data_location.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def seed_move(self):
        self.default.mkdir(parents=True)
        for name in ("host.md", "ledger.jsonl", "state/consent.json", "state/deep/item", "logs/run", "bin/tool", "tmp/skip"):
            path = self.default / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        (self.default / "state/link").symlink_to(self.default / "host.md")
        os.mkfifo(self.default / "state/pipe")
        self.default.joinpath("logs/link").symlink_to(self.default / "state", target_is_directory=True)

    def test_move_preview_digest_and_copy_without_deleting(self):
        self.seed_move()
        move = self.location()
        before = sorted(str(p) for p in self.home.rglob("*"))
        target, files, digest = move.preview(self.target)
        self.assertEqual(before, sorted(str(p) for p in self.home.rglob("*")))
        self.assertEqual(set(files), {"host.md", "ledger.jsonl", "state/consent.json", "state/deep/item", "logs/run", "bin/tool"})
        move.apply(target, digest, yes=True)
        self.assertEqual(dr.data_root(), (target, "relocated"))
        for name in files:
            self.assertEqual((target / name).read_bytes(), (self.default / name).read_bytes())
            self.assertEqual((target / name).stat().st_mode & 0o777, 0o600)
        for path in target.rglob("*"):
            if path.is_dir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertFalse((target / "tmp").exists())
        self.assertFalse((target / "state/link").exists())
        self.assertTrue((self.default / "tmp/skip").exists())

    def test_move_requires_yes_and_digest_without_writes(self):
        self.seed_move()
        move = self.location()
        _, _, expected = move.preview(self.target)
        for digest, yes in ((expected[:8], True), (expected[:63], True), (expected + "a", True), ("g" * 64, True), (None, True), ("a" * 8, True), ("bad", True), ("a" * 64, False)):
            with self.subTest(digest=digest, yes=yes), self.assertRaises(ValueError):
                move.apply(self.target, digest, yes)
            self.assertFalse(self.target.exists())
            self.assertFalse(self.pointer.exists())

    def test_digest_binds_target_and_contents(self):
        self.seed_move()
        move = self.location()
        _, _, digest = move.preview(self.target)
        with self.assertRaises(ValueError):
            move.apply(self.home / "different", digest, True)
        self.default.joinpath("host.md").write_text("changed")
        with self.assertRaises(ValueError):
            move.apply(self.target, digest, True)
        self.assertFalse(self.target.exists())

    def test_move_refuses_nonempty_target(self):
        self.seed_move()
        self.target.mkdir()
        (self.target / "existing").touch()
        with self.assertRaises(ValueError):
            self.location().preview(self.target)
        self.assertFalse(self.pointer.exists())

    def test_move_leaves_coinciding_project_settings_at_the_checkout(self):
        move = self.location()
        checkout = self.home / "dotfiles"
        checkout.mkdir()
        (checkout / ".git").mkdir()
        with mock.patch.object(pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(checkout))):
            source = dr.default_root()
            source.mkdir(parents=True)
            (source / "host.md").write_text("## Reviews\n- Rework limit: 3\n")
            project = source / "settings.json"
            project.write_bytes(b'{"project":"synthetic"}')
            self.assertEqual(move.settings.collision(source), move.settings.CONFIRMED)
            with mock.patch.object(move, "settings_bytes", side_effect=AssertionError("read project file")):
                _, files, token = move.preview(self.target)
                self.assertNotIn("settings.json", files)
                output = io.StringIO()
                argv = ["data_location.py", "apply", "--to", str(self.target), "--yes", "--digest", token]
                with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
                    self.assertEqual(move.main(), 0)
            self.assertIn("Keep any project settings.json", output.getvalue())
            self.assertIn("data-location pointer", output.getvalue())
            self.assertIn("old copies of the files listed in the preview", output.getvalue())
            self.assertEqual(dr.data_root(), (self.target, "relocated"))
            self.assertFalse((self.target / "settings.json").exists())
            self.assertEqual(project.read_bytes(), b'{"project":"synthetic"}')
            self.assertEqual(move.settings.rework_limit(), 3)

    def test_move_refuses_an_indeterminate_repository_identity(self):
        move = self.location()
        checkout = self.home / "dotfiles"
        checkout.mkdir()
        (checkout / ".git").write_text("not a gitdir\n")
        with mock.patch.object(pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(checkout))):
            source = dr.default_root()
            source.mkdir(parents=True)
            (source / "host.md").write_text("## Reviews\n- Rework limit: 3\n")
            (source / "settings.json").write_bytes(b'{"project":"synthetic"}')
            self.assertEqual(move.settings.collision(source), move.settings.INDETERMINATE)
            with self.assertRaisesRegex(ValueError, "^data root identity unknown$"):
                move.preview(self.target)
            self.assertEqual(dr.data_root()[0], source)

    def test_copy_change_never_publishes_pointer(self):
        self.seed_move()
        move = self.location()
        _, _, digest = move.preview(self.target)
        original = move.file_hash
        def change(folder, name, output=None):
            if output is not None:
                self.default.joinpath("host.md").write_text("changed during copy")
            return original(folder, name, output)
        with mock.patch.object(move, "file_hash", side_effect=change), self.assertRaises(ValueError):
            move.apply(self.target, digest, True)
        self.assertFalse(self.pointer.exists())

    def test_settings_relocation_refuses_changed_file_before_creating_target(self):
        self.seed_move()
        path = self.default / "settings.json"
        raw = b'{"schema":1,"converted":"2026-11-01","reviews":{"auto_merge":{"value":"on","date":"2026-11-01"}}}'
        move = self.location()
        foreign = self.home / "separate-settings"
        foreign.write_bytes(raw)
        foreign.chmod(0o600)
        for fault, word in (("0644", "file"), ("0640", "file"), ("symlink", "file"), ("directory", "file"),
                            ("fifo", "file"),
                            ("unknown-key", "unknown-key"), ("unsupported", "unsupported")):
            with self.subTest(fault=fault):
                path.write_bytes(raw)
                path.chmod(0o600)
                _, _, token = move.preview(self.target)
                if fault in ("0644", "0640"):
                    path.chmod(int(fault, 8))
                elif fault == "symlink":
                    path.unlink()
                    path.symlink_to(foreign)
                elif fault == "directory":
                    path.unlink()
                    path.mkdir()
                elif fault == "fifo":
                    path.unlink()
                    os.mkfifo(path)
                else:
                    data = json.loads(raw)
                    if fault == "unknown-key":
                        data["reviews"]["auto_merge"]["foreign"] = 2
                    else:
                        data["schema"] = 2
                    path.write_text(json.dumps(data))
                for action in (lambda: move.preview(self.target), lambda: move.apply(self.target, token, True)):
                    snap = move.settings.load(canonical_only=True)
                    self.assertFalse(move.settings.auto_merge(snap))
                    with self.assertRaisesRegex(ValueError, "settings file refused: " + word):
                        action()
                    self.assertFalse(move.settings.auto_merge(move.settings.load(canonical_only=True)))
                self.assertFalse(self.pointer.exists())
                self.assertFalse(self.target.exists())
                path.rmdir() if path.is_dir() else path.unlink()

    def test_late_settings_refusal_leaves_new_and_existing_targets_unchanged(self):
        self.seed_move()
        move = self.location()
        path = self.default / "settings.json"
        path.write_bytes(b'{"schema":1,"converted":"2026-11-01"}')
        copy_files = move.copy_files
        def change_after_copy(*args):
            copy_files(*args)
            path.chmod(0o640)

        for exists in (False, True):
            with self.subTest(existing=exists):
                path.chmod(0o600)
                if exists:
                    self.target.mkdir()
                    self.target.chmod(0o755)
                _, _, token = move.preview(self.target)
                with mock.patch.object(move, "copy_files", side_effect=change_after_copy):
                    with self.assertRaisesRegex(ValueError, "settings file refused: file"):
                        move.apply(self.target, token, True)
                self.assertEqual(dr.data_root(), (self.default, "default"))
                self.assertEqual(self.target.exists(), exists)
                self.assertEqual(list(self.home.glob(".move-*")), [])
                if exists:
                    self.assertEqual(list(self.target.iterdir()), [])
                    self.assertEqual(self.target.stat().st_mode & 0o777, 0o755)

    def test_move_refuses_foreign_owner_on_the_open_settings_descriptor(self):
        self.seed_move()
        move = self.location()
        path = self.default / "settings.json"
        path.write_bytes(b'{"schema":1,"converted":"2026-11-01",'
                         b'"reviews":{"auto_merge":{"value":"on","date":"2026-11-01"}}}')
        path.chmod(0o600)
        _, _, token = move.preview(self.target)
        settings_stat = path.stat()
        original_fstat = os.fstat
        def foreign_owner(fd):
            info = original_fstat(fd)
            if os.path.samestat(info, settings_stat):
                fields = list(info)
                fields[4] = os.getuid() + 1
                return os.stat_result(fields)
            return info
        with mock.patch.object(os, "fstat", side_effect=foreign_owner):
            with self.assertRaisesRegex(ValueError, "settings file refused: file"):
                move.apply(self.target, token, True)
            self.assertFalse(move.settings.auto_merge())
        self.assertFalse(self.target.exists())
        self.assertFalse(self.pointer.exists())

    def test_relocation_serializes_settings_writes_through_pointer_publication(self):
        move = self.location()
        import settings_writer as writer

        self.default.mkdir(parents=True)
        (self.default / "host.md").write_text("## Reviews\n- Rework limit: 2\n")
        writer.transact("convert", token=writer.transact("convert").token)
        change = dict(area="reviews", value={"rework_limit": 4})
        write_token = writer.transact("set", **change).token
        _, _, move_token = move.preview(self.target)
        publish_settings = writer.publish
        def while_writing(*args):
            with self.assertRaises(BlockingIOError):
                move.apply(self.target, move_token, True)
            self.assertFalse(self.target.exists())
            publish_settings(*args)

        with mock.patch.object(writer, "publish", side_effect=while_writing):
            writer.transact("set", token=write_token, **change)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            move.apply(self.target, move_token, True)
        _, _, move_token = move.preview(self.target)
        change["value"] = {"rework_limit": 3}
        write_token = writer.transact("set", **change).token
        publish_pointer = dr.write_pointer
        def while_moving(*args):
            with self.assertRaises(BlockingIOError):
                writer.transact("set", token=write_token, **change)
            for folder in (self.default, self.target):
                self.assertEqual(json.loads((folder / "settings.json").read_bytes())["reviews"]["rework_limit"], 4)
            publish_pointer(*args)

        # Pause a second writer after opening the old root and before it takes the lock.
        open_root = dr.root_folder
        @contextlib.contextmanager
        def moved_after_open(**kwargs):
            with open_root(**kwargs) as folder:
                with mock.patch.object(dr, "root_folder", open_root), \
                        mock.patch.object(dr, "write_pointer", side_effect=while_moving):
                    move.apply(self.target, move_token, True)
                    yield folder
        with mock.patch.object(dr, "root_folder", moved_after_open):
            with self.assertRaisesRegex(ValueError, "data root moved"):
                writer.transact("set", token=write_token, **change)
        self.assertEqual(dr.data_root(), (self.target, "relocated"))
        self.assertEqual(move.settings.rework_limit(), 4)

    def test_move_preserves_getters_and_both_rollback_targets(self):
        move = self.location()
        import settings_writer as writer
        from tests import test_settings_parity as parity
        from tests.test_settings_states import HOST_ON

        self.default.mkdir(parents=True)
        host = self.default / "host.md"
        host.write_text((parity.FIXTURES / "legacy/template.md").read_text() + "\n" + HOST_ON)
        matrix = b'{"synthetic":"matrix bytes"}\n'
        (self.default / "decision-matrix.json").write_bytes(matrix)
        def getters():
            day = datetime.date.today()
            answers = {name: parity.outcome(read) for name, _, read in parity.LegacyParity.views(self, day)}
            snap = move.settings.load(canonical_only=True)
            for name in ("model_cells", "matrix_allowed_models", "matrix_posting_summary", "matrix_inventory",
                         "quota_doctor", "quota_revision", "afk_preview", "afk_upgrade"):
                answers[name] = getattr(move.settings, name)(snap)
            return answers

        original = getters()
        writer.transact("convert", token=writer.transact("convert").token)
        converted = getters()
        change = dict(area="reviews", value={"auto_merge": {"value": "off", "date": "2026-12-01"},
                                              "rework_limit": 4})
        writer.transact("set", token=writer.transact("set", **change).token, **change)
        updated = getters()
        self.assertNotEqual(converted, updated)
        before = (self.default / "settings.json").read_bytes()
        _, files, token = move.preview(self.target)
        self.assertIn("decision-matrix.json", files)
        move.apply(self.target, token, True)
        self.assertEqual((self.target / "settings.json").read_bytes(), before)
        self.assertEqual((self.target / "decision-matrix.json").read_bytes(), matrix)
        self.assertEqual(getters(), updated)
        backups = self.target / writer.BACKUPS
        latest = sorted(backups.glob("*-settings.json"))[-1]
        conversion = next(backups.glob("*-host.md"))
        for target, expected in ((latest.name, converted), (conversion.name, original)):
            with self.subTest(backup=target):
                plan = writer.transact("rollback", target=target)
                self.assertEqual(plan.target, target)
                self.assertEqual(plan.after["reviews"]["rework_limit"], 3)
                self.assertEqual(plan.after["reviews"]["auto_merge"]["value"], "on")
                if target == latest.name:
                    self.assertIn("reviews.auto_merge", plan.consent)
                shown = io.StringIO()
                with contextlib.redirect_stdout(shown):
                    writer.display(plan, plan.consent)
                area_lines = shown.getvalue().split("Effective machine settings by area:\n", 1)[1]
                declared = {line.split(": ", 1)[0]: json.loads(line.split(" -> ", 1)[1])
                            for line in area_lines.split("Proposed settings:", 1)[0].splitlines()}
                writer.transact("rollback", token=plan.token, approvals=plan.consent, target=target)
                live = move.settings.load(canonical_only=True)
                document = live.data if live.converted else json.loads(
                    move.settings.build_conversion(live.host().encode(), datetime.date.today())[0])
                self.assertEqual(declared, json.loads(json.dumps(writer.rollback_answers(document))))
                actual = getters()
                for name, answer in expected.items():
                    with self.subTest(getter=name):
                        # Legacy provenance names physical line numbers; rollback may rearrange sections.
                        if target == conversion.name and name in ("review settings", "routing review settings",
                                                                 "heavy limits", "load guard reading"):
                            self.assertEqual(actual[name][1][0], answer[1][0])
                        else:
                            self.assertEqual(actual[name], answer)
        self.assertFalse((self.target / "settings.json").exists())
        self.assertEqual((self.default / "settings.json").read_bytes(), before)

    def test_qualifying_quota_reading_survives_actual_move(self):
        move = self.location()
        import quota_probe as quota
        import settings_writer as writer
        from tests.test_settings_states import DIGEST, HOST_ON, PROGRAM

        self.default.mkdir(parents=True)
        host = self.default / "host.md"
        program = self.home / "claude"
        program.write_text("#!/bin/sh\nexit 1\n")
        program.chmod(0o700)
        config = self.home / "claudealt"
        config.mkdir()
        digest = hashlib.sha256(str(program).encode()).hexdigest()
        host.write_text(HOST_ON.replace(PROGRAM, str(program)).replace(DIGEST, digest)
                        .replace("/opt/synthetic/old", str(config)))
        applied = quota.timestamp("2026-12-08T11:00:00.800000Z")
        with mock.patch.object(writer, "now", return_value=applied):
            writer.transact("convert", token=writer.transact("convert").token)
        measured = applied + quota.timedelta(seconds=1)
        entry = {"measured": quota.stamp(measured), "source": "claude-usage",
                 "groups": [quota.group("week-all", "weekly", .01, quota.stamp(measured + quota.timedelta(days=1)))]}
        backoff = {"error": "", "retry_after": quota.stamp(measured + quota.timedelta(minutes=15))}
        with quota.state_folder(create=True, writer=True) as folder:
            quota.write_json(folder, "quota.json", {"claude": {"claudealt": entry}})
            quota.write_json(folder, "backoff.json", {"claude": {"claudealt": backoff}})
        def evidence():
            # The move preserves the quota record. Program lookup is a separate runtime check.
            with mock.patch.object(quota, "checked_executable", return_value=[str(program)]):
                result = quota.live_evidence(measured)
            self.assertTrue(quota.live_out(result, "claude"))
            self.assertEqual(result["config_changed"], applied)
            return result

        before = evidence()
        host.write_text(host.read_text() + "\n## Quota probe\n- Quota probe: off\n")
        self.assertEqual(evidence(), before)
        _, _, token = move.preview(self.target)
        move.apply(self.target, token, True)
        self.assertEqual(dr.data_root(), (self.target, "relocated"))
        self.assertEqual(evidence(), before)

    def test_instruction_payload_uses_relocated_consent(self):
        self.pointer_to()
        self.default.joinpath("host.md").write_text("## Instruction check\n- Instruction check: on\n")
        self.target.joinpath("host.md").write_text("## Instruction check\n- Instruction check: off\n")
        spec = importlib.util.spec_from_file_location("root_checkup", ROOT / "skills/setup/scripts/checkup.py")
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        with mock.patch.object(check, "instruction_scan", return_value=({}, [], {})) as scan, mock.patch.object(
                check, "judge_payload", return_value="allowed"), mock.patch.dict(os.environ, {
                    "ORCHESTRATION_HOST_CONFIG": str(self.default / "host.md")}):
            self.assertEqual(check.collect(payload=True), "")
            scan.assert_not_called()
            self.target.joinpath("host.md").write_text("## Instruction check\n- Instruction check: on\n")
            self.assertEqual(check.collect(payload=True), "allowed")
            self.pointer.write_text("invalid")
            self.assertEqual(check.collect(payload=True), "")

    def test_gate_state_follows_relocation(self):
        self.pointer_to()
        import auto_gate
        with mock.patch.dict(os.environ, {"FNL_STATE_DIR": str(self.default / "state"), "HOME": str(self.default)}):
            auto_gate.write_decision("a" * 12 + "-" + "b" * 12, "keep")
        self.assertTrue((self.target / "state/auto-gate" / ("a" * 12 + "-" + "b" * 12 + ".json")).is_file())
        self.assertFalse((self.default / "state/auto-gate").exists())

    def test_foreign_root(self):
        self.pointer_to()
        original = os.fstat
        inode = self.target.stat().st_ino
        def foreign(fd):
            value = original(fd)
            return SimpleNamespace(st_mode=value.st_mode, st_uid=os.getuid() + 1) if value.st_ino == inode else value
        with mock.patch.object(os, "fstat", side_effect=foreign):
            self.invalid()

    def test_missing_or_symlinked_root_id(self):
        self.pointer_to()
        marker = self.target / ".root-id"
        marker.unlink()
        self.invalid()
        outside = self.home / "identity"
        outside.write_text("test-root")
        marker.symlink_to(outside)
        self.invalid()

    def test_revoke_uses_canonical_consent_with_event_override(self):
        self.pointer_to()
        fm.write_consent(90)
        decoy = self.home / "events"
        decoy.mkdir()
        (decoy / "consent.json").write_text("keep decoy unchanged")
        spec = importlib.util.spec_from_file_location("root_usage", ROOT / "skills/status/scripts/usage.py")
        usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(usage)
        with mock.patch.dict(os.environ, {"FNL_STATE_DIR": str(decoy)}), mock.patch("builtins.print"):
            usage.cmd_consent(SimpleNamespace(revoke=True, yes=True))
        self.assertIsNone(fm.read_consent())
        self.assertEqual((decoy / "consent.json").read_text(), "keep decoy unchanged")

    def test_invalid_root_consent_commands_exit_with_one_error_and_no_writes(self):
        self.pointer_to(identity="mismatch")
        spec = importlib.util.spec_from_file_location("root_usage_invalid", ROOT / "skills/status/scripts/usage.py")
        usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(usage)
        before = {p.relative_to(self.home): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        for revoke in (True, False):
            with self.subTest(revoke=revoke), mock.patch("builtins.print") as output:
                with self.assertRaises(SystemExit) as error:
                    usage.cmd_consent(SimpleNamespace(revoke=revoke, retention=30, yes=True))
                self.assertEqual(str(error.exception), "consent: invalid data root; nothing recorded")
                output.assert_not_called()
            self.assertEqual(before, {p.relative_to(self.home): p.read_bytes() for p in self.home.rglob("*") if p.is_file()})

    def test_revoke_without_state_is_idempotent(self):
        spec = importlib.util.spec_from_file_location("root_usage_empty", ROOT / "skills/status/scripts/usage.py")
        usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(usage)
        with mock.patch("builtins.print"):
            usage.cmd_consent(SimpleNamespace(revoke=True, yes=True))
            usage.cmd_consent(SimpleNamespace(revoke=True, yes=True))
        self.assertFalse(self.default.exists())

    def test_move_makes_existing_empty_target_private(self):
        self.seed_move()
        self.target.mkdir(mode=0o755)
        self.target.chmod(0o755)
        move = self.location()
        _, _, digest = move.preview(self.target)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o755)
        move.apply(self.target, digest, True)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o700)

    def test_invalid_pointer_stops_update_network_and_worker(self):
        self.pointer_to(identity="mismatch")
        (self.default / "state/update-check.json").write_text('{"checked_at":0,"tag":"9.0.0"}')
        import update_check
        with mock.patch.object(update_check, "fetch") as fetch, mock.patch.object(
                update_check, "start_fetch") as spawn, mock.patch.dict(os.environ, {
                    "FNL_STATE_DIR": str(self.default / "state"), "FNL_UPDATE_CHECK": ""}):
            update_check.run(["--fetch"])
            update_check.run([])
            fetch.assert_not_called()
            spawn.assert_not_called()
            self.assertIsNone(update_check.cache())

    def test_invalid_pointer_denies_ledger_read_and_append(self):
        self.pointer_to(identity="mismatch")
        old = self.default / "ledger.jsonl"
        old.write_text("old ledger must not be read")
        spec = importlib.util.spec_from_file_location("root_ledger", ROOT / "skills/delegate/scripts/ledger.py")
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        with mock.patch.dict(os.environ, {"ORCHESTRATION_LEDGER": str(old), "HOME": str(self.default),
                                         "XDG_STATE_HOME": str(self.default)}):
            with self.assertRaises(ValueError):
                ledger.load()
            with self.assertRaises(ValueError):
                ledger.append({"event": "start"})
        self.assertEqual(old.read_text(), "old ledger must not be read")


COPIES = ["scripts/data_root.py",
          "skills/coding-router/scripts/data_root.py",
          "skills/delegate/scripts/data_root.py",
          "skills/handoff/scripts/data_root.py",
          "skills/review-gate/scripts/data_root.py",
          "skills/setup/scripts/data_root.py",
          "skills/status/scripts/data_root.py",
          "skills/tidy/scripts/data_root.py",
          "skills/verify/scripts/data_root.py",
          "skills/update/scripts/data_root.py",
          "skills/advisor/scripts/data_root.py"]


class DataRootCopiesTest(unittest.TestCase):
    def test_every_copy_is_identical_and_listed_in_ci(self):
        actual = {str(p.relative_to(ROOT)) for base in (ROOT / "scripts", ROOT / "skills") for p in base.rglob("data_root.py")}
        self.assertEqual(actual, set(COPIES))
        self.assertEqual(next(group for group in ci_copy_groups() if "scripts/data_root.py" in group), COPIES)
        for name in COPIES:
            self.assertEqual((ROOT / name).read_bytes(), (ROOT / COPIES[0]).read_bytes())

    def test_no_alternative_data_paths(self):
        import ast
        import re
        scripts = [*(ROOT / "scripts").glob("*.py"), *(ROOT / "skills").glob("*/scripts/*.py")]
        scratch_functions = {"skills/verify/scripts/checks.py": (None, "merge_tree_run"),
                             "skills/review-gate/scripts/merge_check.py": (None, "release_objects"),
                             "skills/setup/scripts/git_setup.py": ("Repository", "ignored_after")}
        bad = []
        for path in scripts:
            if path.name == "data_root.py":
                continue
            source = path.read_text()
            allowed = set()
            if path.name == "fnl_metrics.py":
                # Events/dashboard compatibility only; temporary atomic files stay beside their destination; the one off rule
                # and purge name the override (dashboard-metrics.md).
                for node in ast.parse(source).body:
                    if isinstance(node, ast.FunctionDef) and node.name in {"state_dir", "atomic_write", "command_writes_off", "prune"}:
                        allowed.update(range(node.lineno, node.end_lineno + 1))
                    if isinstance(node, ast.Import) and any(a.name == "tempfile" for a in node.names):
                        allowed.add(node.lineno)
            if path.name == "run_env.py":
                # The off rule's copy and the refusal to forward the override name it (dashboard-metrics.md).
                for node in ast.parse(source).body:
                    if isinstance(node, ast.FunctionDef) and node.name in {"_metrics_off", "validate_name"}:
                        allowed.update(range(node.lineno, node.end_lineno + 1))
            if path.name == "delegate_env.py":
                # A legacy saved row naming the override is skipped, never forwarded (dashboard-metrics.md, P3).
                for node in ast.parse(source).body:
                    if isinstance(node, ast.FunctionDef) and node.name == "parse_section":
                        allowed.update(range(node.lineno, node.end_lineno + 1))
            if path.name == "settings.py":
                # The dark reader moved the same skip. Permit only its legacy compatibility check.
                lines = source.splitlines()
                for node in ast.parse(source).body:
                    if isinstance(node, ast.FunctionDef) and node.name == "_legacy_delegate_environment":
                        allowed.update(n for n in range(node.lineno, node.end_lineno + 1)
                                       if lines[n - 1].strip() == "if name == 'FNL_STATE_DIR':")
            if path.name == "review_carry.py":
                # An empty git repository that lasts one check and holds no plugin data (review-carry.md E).
                for node in ast.parse(source).body:
                    if (isinstance(node, ast.FunctionDef) and node.name == "carried_heads"
                            or isinstance(node, ast.Import) and any(a.name == "tempfile" for a in node.names)):
                        allowed.update(range(node.lineno, node.end_lineno + 1))
            scratch = set()
            if target := scratch_functions.get(path.relative_to(ROOT).as_posix()):
                # The isolated merge tree and scratch Git repositories hold no plugin data. Only the import and
                # one TemporaryDirectory call may name tempfile; both data-path rules stay in force.
                owner, function = target
                nodes = ast.parse(source).body
                for node in nodes:
                    if isinstance(node, ast.Import) and any(a.name == "tempfile" for a in node.names):
                        scratch.update(range(node.lineno, node.end_lineno + 1))
                if owner is not None:
                    nodes = [member for node in nodes if isinstance(node, ast.ClassDef) and node.name == owner
                             for member in node.body]
                for node in nodes:
                    if isinstance(node, ast.FunctionDef) and node.name == function:
                        for inner in ast.walk(node):
                            if (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute)
                                    and inner.func.attr == "TemporaryDirectory"
                                    and isinstance(inner.func.value, ast.Name) and inner.func.value.id == "tempfile"):
                                scratch.update(range(inner.lineno, inner.end_lineno + 1))
                                break
            for line, text in enumerate(source.splitlines(), 1):
                if line in allowed:
                    continue
                temp_uses = len(re.findall(r"\btempfile\b", text))
                if (re.search(r"\.finolabs/vibecode|FNL_STATE_DIR", text)
                        or (temp_uses and (line not in scratch or temp_uses > 1))):
                    bad.append((str(path.relative_to(ROOT)), line))
        self.assertEqual(bad, [])
