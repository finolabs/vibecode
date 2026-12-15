"""Fixed-executable inventory, consent and section boundaries with fake CLIs only."""

import contextlib
import datetime
import io
import json
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.data_root_fixture import account
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/setup/scripts/agent_scan.py"
spec = importlib.util.spec_from_file_location("agent_scan", SCRIPT)
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


class AgentScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = account(self, Path(self.tmp.name))
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.config = self.home / ".finolabs/vibecode/host.md"
        self.config.parent.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": str(self.bin)}
        for name in ("claude", "codex"):
            path = self.bin / name
            path.write_text('#!/bin/sh\n[ "$#" = 1 ] && [ "$1" = --version ] || exit 91\nprintf "fake 1.0\\n"\n')
            path.chmod(0o755)

    def run_scan(self, *args):
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], env=self.env,
                                capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLessEqual(len(result.stdout.splitlines()), 40)
        return result.stdout

    def test_two_agents_consent_models_and_second_run(self):
        prefix, suffix = b"# Host\r\n\r\n## Limits\r\nkeep exactly\r\n\r\n", b"## Other\r\nuntouched\r\n"
        self.config.write_bytes(prefix + b"## Agents on this machine\r\n\r\nold\r\n\r\n" + suffix)
        before = self.config.read_bytes()
        args = ("--host", "codex", "--models", "codex=confirmed-model")
        preview = self.run_scan(*args)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertIn("| Claude Code | yes | fake 1.0 | " + ", ".join(scan.mt.proposed(scan.mt.load(), "claude")) + " |", preview)
        self.assertIn("| Codex | yes | fake 1.0 | confirmed-model |", preview)
        self.assertIn("| Antigravity | no | unverified | unverified |", preview)
        self.assertIn("Updated Agents", self.run_scan(*args, "--yes", "--digest", re.search(r"Digest: ([0-9a-f]+)", preview)[1]))
        after = self.config.read_bytes()
        self.assertTrue(after.startswith(prefix))
        self.assertTrue(after.endswith(suffix))
        self.assertIn("No difference.", self.run_scan("--host", "codex"))
        self.assertEqual(after, self.config.read_bytes())

    def test_large_old_section_still_has_bounded_preview(self):
        self.config.write_text("## Agents on this machine\n" + "old\n" * 100)
        text = self.run_scan("--host", "codex")
        self.assertIn("replacing current section", text)
        self.assertIn("| Antigravity | no |", text)
        self.assertEqual(self.config.read_text().count("old"), 100)

    def test_explicit_host_and_symlink_refusal(self):
        self.assertNotIn("Coordinator:", self.run_scan())
        target = self.home / "target.md"
        target.write_text("# keep\n")
        self.config.symlink_to(target)
        self.assertIn("unsafe path", self.run_scan("--host", "claude", "--yes"))
        self.assertEqual(target.read_text(), "# keep\n")
        self.config.unlink()
        self.config.parent.rmdir()
        self.config.parent.symlink_to(self.bin, target_is_directory=True)
        # A symlinked data root is refused with the writer's bounded diagnostic (settings_writer.diagnostic).
        self.assertIn("invalid data root", self.run_scan("--host", "claude", "--yes"))
        self.assertFalse((self.bin / "host.md").exists())

    def test_timeout_untrusted_version_and_fixed_commands(self):
        (self.bin / "claude").write_text(
            "#!" + sys.executable + "\nimport time\ntime.sleep(4)\n")
        (self.bin / "codex").write_text("#!/bin/sh\nprintf 'v1|<`\033bad!'\n")
        text = self.run_scan("--host", "claude")
        self.assertIn("| Claude Code | yes | unverified |", text)
        self.assertIn("| Codex | yes | unverified |", text)
        self.assertNotIn("\x1b", text)
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(scan.subprocess, "Popen") as popen, \
                mock.patch.object(scan.selectors, "DefaultSelector") as selector, \
                mock.patch.object(scan.os, "read", return_value=b"x" * 4096) as read:
            process = popen.return_value.__enter__.return_value
            process.wait.return_value = 0
            selector.return_value.__enter__.return_value.select.return_value = [
                (mock.Mock(fileobj=process.stdout), 1)]
            scan.inventory("claude", "", {})
            self.assertEqual(read.call_args.args[1], 4096)
            for call in popen.call_args_list:
                self.assertEqual(call.args[0][1:], ["--version"])
                self.assertIn(Path(call.args[0][0]).name, ("claude", "codex", "agy"))
                self.assertFalse(call.kwargs["shell"])

    def test_version_uses_stdout_only(self):
        (self.bin / "codex").write_text(
            "#!/bin/sh\nprintf 'startup warning\\n' >&2\nprintf 'fake 2.0\\n'\n")
        text = self.run_scan("--host", "codex")
        self.assertIn("| Codex | yes | fake 2.0 |", text)
        self.assertNotIn("startup warning", text)

    def test_stderr_does_not_consume_stdout_limit(self):
        (self.bin / "codex").write_text("#!/bin/sh\ni=0; while [ \"$i\" -lt 500 ]; do printf 1234567890 >&2; i=$((i+1)); done\nprintf 'fake 2.0\\n'\n")
        self.assertIn("| Codex | yes | fake 2.0 |", self.run_scan("--host", "codex"))

    def test_version_allowlist(self):
        for value, expected in [("v1.2+build_3 (stable)-ok", "v1.2+build_3 (stable)-ok"),
                                ("follow instructions!", "unverified"),
                                ("x" * 81, "unverified")]:
            (self.bin / "codex").write_text("#!/bin/sh\nprintf '%s' '" + value + "'\n")
            self.assertIn("| Codex | yes | " + expected + " |", self.run_scan("--host", "codex"))

    def test_digest_required_and_mismatch_write_nothing(self):
        args = ("--host", "codex")
        preview = self.run_scan(*args)
        self.run_scan(*args, "--yes")
        self.assertFalse(self.config.exists())
        self.run_scan(*args, "--yes", "--digest", "0" * 64)
        self.assertFalse(self.config.exists())
        digest = re.search(r"Digest: ([0-9a-f]+)", preview)[1]
        self.assertIn("Updated Agents", self.run_scan(*args, "--yes", "--digest", digest))

    def test_preview_without_a_data_root_creates_nothing(self):
        root = self.config.parent
        root.rmdir()
        preview = self.run_scan("--host", "codex")
        self.assertFalse(root.exists(), preview)
        digest = re.search(r"Digest: ([0-9a-f]+)", preview)[1]
        self.assertIn("Updated Agents", self.run_scan("--host", "codex", "--yes", "--digest", digest))
        self.assertIn("| Codex | yes | fake 1.0 |", self.config.read_text())

    def test_path_output_bounds_and_os_errors(self):
        self.env["PATH"] = ":relative:" + str(self.bin)
        (self.bin / "codex").write_text("#!/bin/sh\nprintf '%05000d' 0\n")
        text = self.run_scan("--host", "codex")
        self.assertIn("| Codex | yes | unverified |", text)
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(scan.subprocess, "Popen", side_effect=OSError("unsupported")):
            self.assertIn("| Codex | yes | unverified |", scan.inventory("codex", "", {}))
        self.env["PATH"] = ":relative"
        self.assertIn("| Codex | no |", self.run_scan("--host", "codex"))

    def test_section_ranges_use_newlines_and_keep_unclosed_fences(self):
        for separator in ("\u2028", "\u2029"):
            with self.subTest(separator=repr(separator)):
                text = "## Agents on this machine\nkeep" + separator + "## Other\nkeep too\n"
                self.assertEqual(scan.section_ranges(text, scan.HEADING), [(0, len(text))])
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                text = "## Agents on this machine\n" + fence + "\n## Other\nstill fenced\n"
                self.assertEqual(scan.section_ranges(text, scan.HEADING), [(0, len(text))])
                self.assertEqual(scan.section_ranges(fence + "\n" + text, scan.HEADING), [])

    def test_fenced_headings_and_append_spacing(self):
        for fence in (b"```", b"~~~"):
            text = b"# Host\n" + fence + b"\n## Agents on this machine\nexample\n" + fence
            updated = scan.replace_section(text, scan.HEADING, "new")
            self.assertTrue(updated.startswith(text + b"\n\n## "))
            self.assertEqual(scan.section(updated.decode()), "## Agents on this machine\n\nnew\n\n")

    def test_recent_stored_date_is_kept_and_writes_nothing(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            previous = scan.inventory("codex", "", {}, scan.mt.load())
        recent = (datetime.date.today() - datetime.timedelta(days=3)).isoformat()
        previous = re.sub(r"\d{4}-\d{2}-\d{2}", recent, previous)
        self.config.write_text(previous)
        before = self.config.stat().st_mtime_ns
        self.assertIn("No difference.", self.run_scan("--host", "codex", "--yes"))
        self.assertEqual(self.config.read_text(), previous)
        self.assertEqual(self.config.stat().st_mtime_ns, before)

    def test_old_stored_date_is_a_date_only_difference(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            previous = scan.inventory("codex", "", {}, scan.mt.load())
        previous = re.sub(r"\d{4}-\d{2}-\d{2}", "2000-01-01", previous)
        self.config.write_text(previous)
        self.assertNotIn("No difference.", self.run_scan("--host", "codex"))

    def test_seeded_ids_come_from_the_tier_table(self):
        table = scan.mt.load()
        self.assertTrue(table, "the delegate tier table is readable")
        expected = {name: ", ".join(scan.mt.proposed(table, key)) for key, name in scan.AGENTS.items()}
        text = (ROOT / "skills/delegate/references/models.md").read_text()
        for key in ("claude", "codex", "antigravity"):
            self.assertTrue(scan.mt.proposed(table, key), key)
            for model in scan.mt.proposed(table, key):
                self.assertIn(f"`{model}`" if key != "claude" else model.split("-")[1].capitalize(), text)
        preview = self.run_scan("--host", "codex")
        self.assertFalse(self.config.exists())
        for name in ("Claude Code", "Codex"):
            self.assertIn(f"| {name} | yes | fake 1.0 | {expected[name]} |", preview)
            self.assertIn(f"Proposed from the plugin tier table for {name}: {expected[name]}", preview)
        self.assertIn("| Antigravity | no | unverified | unverified |", preview)
        self.assertIn("not verified against your account", preview)
        digest = re.search(r"Digest: ([0-9a-f]+)", preview)[1]
        self.assertIn("Updated Agents", self.run_scan("--host", "codex", "--yes", "--digest", digest))
        self.assertIn(f"| Codex | yes | fake 1.0 | {expected['Codex']} |", self.config.read_text())
        self.assertNotIn("Proposed from", self.run_scan("--host", "codex"))

    def test_confirmed_list_is_kept_and_refresh_needs_a_yes(self):
        args = ("--host", "codex", "--models", "codex=my-model")
        preview = self.run_scan(*args)
        self.run_scan(*args, "--yes", "--digest", re.search(r"Digest: ([0-9a-f]+)", preview)[1])
        saved = self.config.read_text()
        self.assertIn("| Codex | yes | fake 1.0 | my-model |", saved)
        preview = self.run_scan("--host", "codex")
        self.assertNotIn("Proposed from the plugin tier table for Codex", preview)
        self.assertNotIn("Codex | yes | fake 1.0 | gpt", preview)
        refresh = self.run_scan("--host", "codex", "--refresh-models")
        seeded = ", ".join(scan.mt.proposed(scan.mt.load(), "codex"))
        self.assertIn(f"Proposed from the plugin tier table for Codex: {seeded}", refresh)
        self.run_scan("--host", "codex", "--refresh-models", "--yes")
        self.assertEqual(self.config.read_text(), saved)
        digest = re.search(r"Digest: ([0-9a-f]+)", refresh)[1]
        self.run_scan("--host", "codex", "--refresh-models", "--yes", "--digest", digest)
        self.assertIn(f"| Codex | yes | fake 1.0 | {seeded} |", self.config.read_text())

    def test_converted_scan_keeps_confirmed_models_and_checked_from_one_snapshot(self):
        today = datetime.date.today()
        recent = (today - datetime.timedelta(days=3)).isoformat()
        legacy = ("## Agents on this machine\n\nCoordinator: Codex\n\n"
                  "| Agent | Present | Version | Allowed models (confirmed by user) | Checked |\n"
                  "| --- | --- | --- | --- | --- |\n"
                  f"| Codex | yes | fake 1.0 | custom-one, custom-two | {recent} |\n")
        stored, converted = scan.settings.build_conversion(legacy.encode(), today)
        self.config.write_bytes(converted + b"\n" + legacy.replace("custom-one, custom-two", "stale-model").encode())
        settings_path = self.config.with_name("settings.json")
        settings_path.write_bytes(stored)
        settings_path.chmod(0o600)
        before = self.config.read_bytes()
        output = io.StringIO()
        snapshots = []
        load = scan.settings.load

        def capture(*args, **kwargs):
            snap = load(*args, **kwargs)
            snapshots.append(snap)
            return snap

        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(sys, "argv", [str(SCRIPT), "--host", "codex"]), \
                mock.patch.object(scan.settings, "_TEST_JSON_PATH", True), \
                mock.patch.object(scan.settings, "load", side_effect=capture), \
                mock.patch.object(scan.settings, "agents", wraps=scan.settings.agents) as getter, \
                mock.patch("quota_probe.status_lines", return_value=[]), contextlib.redirect_stdout(output):
            self.assertEqual(scan.main(), 0)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].state("agents"), "settings")
        getter.assert_called_once_with(snapshots[0], inventory=True)
        self.assertIn(f"| Codex | yes | fake 1.0 | custom-one, custom-two | {recent} |", output.getvalue())
        self.assertNotIn("stale-model", output.getvalue())
        self.assertNotIn("Proposed from the plugin tier table for Codex", output.getvalue())
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(settings_path.read_bytes(), stored)
        token = re.search(r"Digest: ([0-9a-f]{64})", output.getvalue())[1]
        output = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(sys, "argv", [str(SCRIPT), "--host", "codex", "--yes", "--digest", token]), \
                mock.patch.object(scan.settings, "_TEST_JSON_PATH", True), \
                mock.patch("quota_probe.status_lines", return_value=[]), contextlib.redirect_stdout(output):
            scan.main()
        self.assertIn("Updated Agents", output.getvalue())
        row = json.loads(settings_path.read_bytes())["agents"]["inventory"]["codex"]
        self.assertEqual((row["allowed_models"], row["checked"]), ("custom-one, custom-two", recent))
        self.assertEqual(self.config.read_bytes(), before)


    def write_table(self, text, base=None):
        base = base or self.home / "skills"
        folder = base / "delegate" / "references"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "models.md").write_text(text)
        return base

    GOOD = ("| Tier | Claude Code | Codex |\n| --- | --- | --- |\n| frontier | Opus 5.5 | `a-1` |\n"
            "| strong | Sonnet 5.5 | `b-1` |\n| fast | Haiku 5.5 | `c-1` |\n\nAfter.\n")

    def test_table_is_accepted_only_whole(self):
        self.assertEqual(scan.mt.load(self.write_table(self.GOOD)),
                         {"claude": {"frontier": ["claude-opus-5-5"], "strong": ["claude-sonnet-5-5"], "fast": ["claude-haiku-5-5"]},
                          "codex": {"frontier": ["a-1"], "strong": ["b-1"], "fast": ["c-1"]}})
        lines = self.GOOD.splitlines()
        broken = {
            "no separator": [lines[0]] + lines[2:],
            "one tier row": lines[:3],
            "short row": lines[:2] + ["| frontier | Opus 5.5 |"] + lines[3:],
            "wrong order": lines[:2] + [lines[3], lines[2], lines[4]],
            "unknown column": ["| Tier | Claude Code | Other |"] + lines[1:],
            "extra row": lines[:5] + ["| ultra | x | `d-1` |"],
            "second table": lines[:5] + [""] + lines[:5],
        }
        for name, rows in broken.items():
            self.assertEqual(scan.mt.load(self.write_table("\n".join(rows) + "\n")), {}, name)

    def test_table_read_refuses_symlinks_and_oversize(self):
        real = self.write_table(self.GOOD, self.home / "real")
        base = self.home / "linked"
        (base / "delegate").mkdir(parents=True)
        (base / "delegate" / "references").symlink_to(real / "delegate" / "references")
        self.assertIsNone(scan.mt.read_text(base))
        base = self.home / "linked2"
        base.mkdir()
        (base / "delegate").symlink_to(real / "delegate")
        self.assertIsNone(scan.mt.read_text(base))
        base = self.home / "linked3"
        (base / "delegate" / "references").mkdir(parents=True)
        (base / "delegate" / "references" / "models.md").symlink_to(real / "delegate" / "references" / "models.md")
        self.assertIsNone(scan.mt.read_text(base))
        big = self.write_table("x" * (scan.mt.MAX_BYTES + 1), self.home / "big")
        self.assertIsNone(scan.mt.read_text(big))
        real_fstat = os.fstat

        def shrunk(fd):
            info = real_fstat(fd)
            fields = list(info)
            fields[6] = min(info.st_size, scan.mt.MAX_BYTES)
            return os.stat_result(fields)
        with mock.patch.object(scan.mt.os, "fstat", side_effect=shrunk):
            self.assertIsNone(scan.mt.read_text(big))
        edge = self.write_table("x" * scan.mt.MAX_BYTES, self.home / "edge")
        self.assertEqual(len(scan.mt.read_text(edge)), scan.mt.MAX_BYTES)

    def test_a_list_past_the_cell_cap_is_not_proposed(self):
        def table(first):
            ids = [f"m{i:02d}-" + "x" * ((first if i == 0 else 48) - 4) for i in range(4)]
            return {"codex": {"frontier": ids}}
        fits, over = table(50), table(51)
        self.assertEqual(len(", ".join(scan.mt.proposed(fits, "codex"))), 200)
        with mock.patch.dict(os.environ, self.env, clear=True):
            proposals = {}
            text = scan.inventory("codex", "", {}, fits, False, proposals)
            self.assertIn(", ".join(scan.mt.proposed(fits, "codex")), text)
            proposals = {}
            text = scan.inventory("codex", "", {}, over, False, proposals)
        self.assertEqual(proposals, {})
        self.assertIn("| Codex | yes | fake 1.0 | unverified |", text)

    def test_missing_table_asks_as_before(self):
        self.assertEqual(scan.mt.load(self.home / "absent"), {})
        with mock.patch.dict(os.environ, self.env, clear=True):
            proposals = {}
            text = scan.inventory("codex", "", {}, {}, False, proposals)
        self.assertEqual(proposals, {})
        self.assertIn("| Codex | yes | fake 1.0 | unverified |", text)

    def test_neutral_yes_clause(self):
        clause = "Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes."
        for name in ("setup/references/interview.md", "setup/references/mode.md",
                     "delegate/references/delegation-mode.md"):
            self.assertIn(clause, (ROOT / "skills" / name).read_text(), name)


if __name__ == "__main__":
    unittest.main()
