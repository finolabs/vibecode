"""Compaction nudge: synthetic homes, settings, transcripts and environments only."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import compact_nudge as cn

SESSION = "00000000-0000-4000-8000-0000000000b2"
SECRET = "SYNTHETIC-CONTENT-7f3a"
WINDOW = 1000000


MESSAGE = ("Save the tidy handover and write back decisions and lessons. "
           "Continue your work and let Codex compact automatically.\n")


class ConfiguredBands:
    def check_bands(self, first, second):
        for percent, prints in ((first - 1, False), (first, True), (second, False),
                                (first - 1, False), (first, True), (first - 1, False)):
            used = percent * self.band_base // 100
            self.turn(used)
            self.assertEqual(self.run_hook(), MESSAGE if prints else "")

    def test_custom_bands_from_canonical_section(self):
        config = self.home / ".finolabs/vibecode/host.md"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text("## Other\nNudge bands: 60 75\n## Compaction stop\n"
                          "```\nNudge bands: 60 77\n```\nNudge bands: 70 88\n")
        self.check_bands(70, 88)

    def test_custom_bands_from_settings(self):
        from tests.settings_e2a_fixture import stored_settings
        root = self.home / ".finolabs/vibecode"
        with stored_settings(root, compaction_stop={"enabled": False, "nudge_bands": [70, 88]}):
            self.check_bands(70, 88)

    def test_an_override_or_a_symlink_cannot_supply_the_bands(self):
        config = self.home / ".finolabs/vibecode/host.md"
        config.parent.mkdir(parents=True)
        decoy = self.base / "other-host.md"
        decoy.write_text("## Compaction stop\nNudge bands: 70 88\n")
        self.turn(self.band_base * 70 // 100)
        self.assertEqual(self.run_hook(env={"ORCHESTRATION_HOST_CONFIG": str(decoy)}), "")
        config.symlink_to(decoy)
        self.check_bands(85, 95)

    def test_missing_invalid_or_unreadable_setting_uses_both_defaults(self):
        config = self.home / ".finolabs/vibecode/host.md"
        config.parent.mkdir(parents=True, exist_ok=True)
        for value in (None, "88 70", "88 88", "49 88", "70 100", "70.5 88", "70", "unreadable"):
            with self.subTest(value=value):
                if value == "unreadable":
                    config.unlink()
                    config.mkdir()
                elif value is not None:
                    config.write_text(f"## Compaction stop\nNudge bands: {value}\n")
                self.check_bands(85, 95)


class ManifestTest(unittest.TestCase):
    def test_nudge_has_its_own_codex_group_and_is_absent_on_claude(self):
        self.assertNotIn("compact_nudge.py", (ROOT / ".claude-plugin/hooks.json").read_text())
        path = ROOT / ".antigravity-plugin/hooks.json"
        if path.exists():
            self.assertNotIn("compact_nudge.py", path.read_text())
        codex = json.loads((ROOT / ".codex-plugin/hooks.json").read_text())["hooks"]
        mine = [(event, g) for event, groups in codex.items() for g in groups
                if any("compact_nudge.py" in h["command"] for h in g["hooks"])]
        self.assertEqual([event for event, _ in mine], ["UserPromptSubmit"])
        group = mine[0][1]
        self.assertEqual(len(group["hooks"]), 1)
        self.assertNotIn("matcher", group)
        self.assertIn("compact_nudge.py\" --host codex", group["hooks"][0]["command"])
        self.assertTrue(group["hooks"][0]["command"].endswith("; exit 0"))
        self.assertFalse(group["hooks"][0].get("async", False))

class CodexNudgeTest(ConfiguredBands, unittest.TestCase):
    """--host codex: two integers of the latest token_count event, one config.toml key."""

    band_base = WINDOW * 9 // 10

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = account(self, self.base / "home")
        self.codex = self.home / ".codex"
        day = self.codex / "sessions" / "2026" / "11" / "15"
        day.mkdir(parents=True)
        self.transcript = day / ("rollout-2026-11-15T00-00-00-" + SESSION + ".jsonl")
        patch = mock.patch.dict(os.environ, {}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def turn(self, used, window=WINDOW, path=None, text=SECRET):
        usage = {"input_tokens": used - 10, "cached_input_tokens": 3, "output_tokens": 10,
                 "reasoning_output_tokens": 2, "total_tokens": used}
        with open(path or self.transcript, "a") as stream:
            stream.write(json.dumps({"type": "response_item", "payload": {"type": "message", "content": text}}) + "\n")
            stream.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {
                "total_token_usage": usage, "last_token_usage": usage, "model_context_window": window},
                "rate_limits": {"note": text}}}) + "\n")
            stream.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": None}}) + "\n")

    def config(self, text):
        (self.codex / "config.toml").write_text(text)

    def run_hook(self, transcript=None, env=None, argv=("--host", "codex")):
        event = {"hook_event_name": "UserPromptSubmit", "session_id": SESSION, "cwd": str(self.base),
                 "transcript_path": str(transcript or self.transcript), "prompt": SECRET, "turn_id": "t1"}
        out = []
        real_write = os.write

        def write(fd, data):
            if fd == 1:
                out.append(data)
                return len(data)
            return real_write(fd, data)

        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()))
        with mock.patch.dict(os.environ, env or {}), mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(os, "write", side_effect=write):
            self.assertEqual(cn.main(argv), 0)
        return b"".join(out).decode()

    def test_worker_mode_prints_nothing(self):
        self.turn(900000)
        self.assertEqual(self.run_hook(env={"FNL_DISPATCH_ID": "d20261209-101500-a1b2", "FNL_RUN_ROLE": "worker"}), "")

    def test_default_threshold_is_nine_tenths_of_the_window(self):
        # Threshold 900000: 85% = 765000. Passing the old second band stays silent.
        for used, expected in ((764999, ""), (765000, MESSAGE), (800000, ""),
                               (855000, ""), (100000, ""), (765000, MESSAGE)):
            with self.subTest(used=used):
                self.turn(used)
                self.assertEqual(self.run_hook(), expected)

    def test_configured_limit_wins_only_below_the_default(self):
        self.config('model_auto_compact_token_limit = 500000\n[profiles.big]\nmodel_auto_compact_token_limit = 10000\n')
        self.turn(425000)
        self.assertEqual(self.run_hook(), MESSAGE)
        self.config("model_auto_compact_token_limit = 5000000\n")
        self.turn(764999)
        self.assertEqual(self.run_hook(), "")
        self.turn(765000)
        self.assertEqual(self.run_hook(), MESSAGE)
        self.turn(855000)
        self.assertEqual(self.run_hook(), "")
        self.config("model_auto_compact_token_limit = 400000\n")
        self.assertEqual(self.run_hook(), "")

    def test_bad_config_prints_nothing(self):
        for text in ("model_auto_compact_token_limit = 'x'\n", "not = = toml\n", "model_auto_compact_token_limit = 5\n"):
            with self.subTest(text=text):
                self.config(text)
                self.turn(890000)
                self.assertEqual(self.run_hook(), "")

    def test_codex_home_variable_and_paths_outside_sessions(self):
        other = self.base / "other-codex"
        (other / "sessions").mkdir(parents=True)
        moved = other / "sessions" / "rollout.jsonl"
        self.turn(765000, path=moved)
        self.assertEqual(self.run_hook(transcript=moved), "")
        self.assertEqual(self.run_hook(transcript=moved, env={"CODEX_HOME": str(other)}), MESSAGE)
        claude = self.home / ".claude" / "projects"
        claude.mkdir(parents=True)
        self.turn(765000, path=claude / "x.jsonl")
        self.assertEqual(self.run_hook(transcript=claude / "x.jsonl"), "")

    def test_symlink_content_and_off_switch(self):
        self.turn(765000)
        link = self.transcript.parent / "link.jsonl"
        link.symlink_to(self.transcript)
        self.assertEqual(self.run_hook(transcript=link), "")
        self.assertEqual(self.run_hook(env={"FNL_COMPACT_NUDGE": "off"}), "")
        out = self.run_hook()
        self.assertEqual(out, MESSAGE)
        self.assertNotIn(SECRET, out)
        mark = self.home / ".finolabs/vibecode/state/compaction-nudge" / cn.hashlib.sha256(SESSION.encode()).hexdigest()[:16]
        self.assertEqual(mark.read_text(), str(self.band_base * 100 + 85))

    def test_unknown_arguments_and_claude_shape_print_nothing(self):
        self.turn(765000)
        self.assertEqual(self.run_hook(argv=("--host", "antigravity")), "")
        self.assertEqual(self.run_hook(argv=("--host",)), "")
        self.assertEqual(self.run_hook(argv=()), "")
        self.transcript.write_text(json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 765000}}}) + "\n")
        self.assertEqual(self.run_hook(), "")

    def test_failed_mark_write_and_unsafe_mark_suppress_output(self):
        self.turn(765000)
        with mock.patch("data_root.atomic_write", side_effect=OSError("synthetic")):
            self.assertEqual(self.run_hook(), "")
        folder = self.home / ".finolabs/vibecode/state/compaction-nudge"
        name = cn.hashlib.sha256(SESSION.encode()).hexdigest()[:16]
        (folder / name).symlink_to(self.transcript)
        self.assertEqual(self.run_hook(), "")

    def test_only_tail_and_integer_counts_are_used(self):
        self.turn(765000)
        with self.transcript.open("ab") as stream:
            stream.write(b"x" * cn.TAIL + b"\n")
        self.assertEqual(self.run_hook(), "")
        self.turn(900000, window="1000000")
        self.assertEqual(self.run_hook(), "")
        self.turn(765000)
        self.assertEqual(self.run_hook(), MESSAGE)

    def test_hook_command_exits_zero_silently(self):
        command = json.loads((ROOT / ".codex-plugin/hooks.json").read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        for raw in (b"", b"{bad\xff", b"[]", json.dumps({"session_id": SESSION, "transcript_path": 5}).encode()):
            with self.subTest(raw=raw[:10]):
                result = subprocess.run(["sh", "-c", command], input=raw, capture_output=True, timeout=10,
                                        env={"PATH": os.defpath, "PLUGIN_ROOT": str(ROOT), "HOME": str(self.home)})
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))


if __name__ == "__main__":
    unittest.main()
