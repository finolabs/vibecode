"""Compaction nudge: synthetic homes, settings, transcripts and environments only."""
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import compact_nudge as cn
import compact_setup
import data_root as dr

SESSION = "00000000-0000-4000-8000-0000000000b2"
SECRET = "SYNTHETIC-CONTENT-7f3a"
WINDOW = 1000000


def message(percent, size="1M", base=None):
    return cn.MESSAGE.format(percent, size, base or cn.THRESHOLD)


class ConfiguredBands:
    def check_bands(self, first, second):
        for percent, prints in ((first - 1, False), (first, True), (second - 1, False),
                                (second, True), (second, False), (first, True), (first - 1, False)):
            used = percent * self.band_base // 100
            self.turn(used)
            self.assertEqual(self.run_hook(), message(percent, cn.size(self.band_base)) if prints else "")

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


class CompactNudgeTest(ConfiguredBands, unittest.TestCase):
    band_base = WINDOW

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = account(self, self.base / "home")
        self.config = self.home / ".claude"
        self.projects = self.config / "projects" / "-synthetic-repo"
        self.projects.mkdir(parents=True)
        self.repo = self.base / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.managed = self.base / "managed" / "managed-settings.json"
        for patch in (mock.patch.dict(os.environ, {}, clear=True),
                      mock.patch.object(compact_setup, "managed_settings",
                                        return_value=[("managed", self.managed)])):
            patch.start()
            self.addCleanup(patch.stop)
        self.transcript = self.projects / (SESSION + ".jsonl")
        self.settings("user", {"autoCompactWindow": WINDOW})

    def settings(self, scope, data):
        path = {"user": self.config / "settings.json", "project": self.repo / ".claude/settings.json",
                "local": self.repo / ".claude/settings.local.json", "managed": self.managed}[scope]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def turn(self, used, path=None, text=SECRET, model=None):
        usage = {"input_tokens": used // 2, "cache_creation_input_tokens": 1,
                 "cache_read_input_tokens": used - used // 2 - 2, "output_tokens": 1}
        entry = {"type": "assistant", "sessionId": SESSION, "cwd": str(self.repo),
                 "message": {"role": "assistant", "content": [{"type": "text", "text": text}], "usage": usage}}
        if model is not None:
            entry["message"]["model"] = model
        with open(path or self.transcript, "a") as stream:
            stream.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
            stream.write(json.dumps(entry) + "\n")

    def run_hook(self, transcript=None, env=None, events=None):
        event = {"hook_event_name": "UserPromptSubmit", "session_id": SESSION, "cwd": str(self.repo),
                 "transcript_path": str(transcript or self.transcript), "prompt": SECRET}
        out = []
        real_write = os.write

        def write(fd, data):
            if fd == 1:
                out.append(data)
                if events is not None:
                    events.append("print")
                return len(data)
            return real_write(fd, data)

        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()))
        with mock.patch.dict(os.environ, env or {}), mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(os, "write", side_effect=write):
            self.assertEqual(cn.main(), 0)
        return b"".join(out).decode()

    def mark_folder(self):
        return self.home / ".finolabs/vibecode/state/compaction-nudge"

    def mark(self, session=SESSION):
        return self.mark_folder() / cn.hashlib.sha256(session.encode()).hexdigest()[:16]

    # Bands and reset

    def test_bands_print_once_each_and_reset_after_a_drop(self):
        for used, expected in ((849999, ""), (850000, message(85)), (890000, ""), (949999, ""),
                               (950000, message(95)), (990000, ""),
                               (100000, ""), (849999, ""), (850000, message(85)), (950000, message(95))):
            with self.subTest(used=used):
                self.turn(used)
                self.assertEqual(self.run_hook(), expected)

    def test_message_is_fixed_and_names_tidy(self):
        self.turn(860000)
        output = self.run_hook()
        self.assertEqual(output, message(86))
        self.assertIn("run tidy now", output)
        self.assertTrue(output.isascii())

    def test_off_switch_prints_nothing(self):
        self.turn(950000)
        self.assertEqual(self.run_hook(env={"FNL_COMPACT_NUDGE": "off"}), "")
        self.assertFalse(self.mark().exists())

    def test_worker_mode_prints_nothing(self):
        # docs/specs/worker-mode.md A2: a delegated run gets no nudge and no mark; a partial signal changes nothing.
        self.turn(950000)
        self.assertEqual(self.run_hook(env={"FNL_DISPATCH_ID": "d20261209-101500-a1b2", "FNL_RUN_ROLE": "worker"}), "")
        self.assertFalse(self.mark().exists())
        self.assertEqual(self.run_hook(env={"FNL_RUN_ROLE": "worker"}), message(95))

    # Transcript reading

    def test_symlinked_transcript_prints_nothing(self):
        for target in (self.base / "outside.jsonl", self.projects / "real.jsonl"):
            with self.subTest(target=target.name):
                self.turn(950000, target)
                link = self.projects / ("link-" + target.name)
                link.symlink_to(target)
                self.assertEqual(self.run_hook(link), "")
        self.assertFalse(self.mark().exists())

    def test_path_outside_projects_prints_nothing(self):
        for path in (self.base / "other" / "x.jsonl", self.config / "x.jsonl", self.home / "projects" / "x.jsonl"):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                self.turn(950000, path)
                self.assertEqual(self.run_hook(path), "")
        self.assertEqual(self.run_hook(self.projects / ".." / ".." / "x.jsonl"), "")

    def test_config_dir_variable_selects_the_projects_folder(self):
        other = self.base / "work-config"
        (other / "projects/p").mkdir(parents=True)
        (other / "settings.json").write_text(json.dumps({"autoCompactWindow": WINDOW}))
        self.turn(950000)
        self.assertEqual(self.run_hook(env={"CLAUDE_CONFIG_DIR": str(other)}), "")
        inside = other / "projects/p" / "t.jsonl"
        self.turn(950000, inside)
        self.assertEqual(self.run_hook(inside, env={"CLAUDE_CONFIG_DIR": str(other)}), message(95))

    def test_large_file_is_read_only_at_its_tail(self):
        self.turn(950000)  # only at the head, beyond the tail window
        filler = json.dumps({"type": "user", "message": {"role": "user", "content": "x" * 1000}}) + "\n"
        with open(self.transcript, "a") as stream:
            stream.write(filler * (10 * 1024 * 1024 // len(filler) + 1))
        self.assertGreater(self.transcript.stat().st_size, 10 * 1024 * 1024)
        real_read, sizes = os.read, []

        def read(fd, n):
            data = real_read(fd, n)
            sizes.append(len(data))
            return data

        with mock.patch.object(os, "read", side_effect=read):
            self.assertEqual(self.run_hook(), "")
        self.assertLessEqual(sum(sizes), cn.TAIL + 4096)  # the tail plus the small synthetic settings file
        tail = cn.transcript_tail(str(self.transcript), self.config / "projects")
        self.assertLessEqual(len(tail), cn.TAIL)
        self.turn(860000)
        self.assertEqual(self.run_hook(), message(86))

    def test_content_beside_usage_never_reaches_output_or_mark(self):
        self.turn(930000, text=SECRET)
        output = self.run_hook()
        self.assertEqual(output, message(93))
        self.assertNotIn(SECRET, output)
        self.assertEqual(self.mark().read_text(), "85")
        self.assertNotIn(SECRET.encode(), b"".join(p.read_bytes() for p in self.mark_folder().iterdir()))

    def test_invalid_usage_shapes_are_skipped(self):
        bad = [{"type": "assistant", "message": {"usage": {"input_tokens": "900000", "output_tokens": 1,
                                                            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}},
               {"type": "assistant", "message": {"usage": {"input_tokens": -1, "output_tokens": 1,
                                                            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}},
               {"type": "assistant", "message": {"usage": {"input_tokens": 900000}}},
               {"type": "user", "message": {"usage": {"input_tokens": 900000, "output_tokens": 0,
                                                      "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}},
               {"type": "assistant", "message": "text"}]
        with open(self.transcript, "w") as stream:
            for entry in bad:
                stream.write(json.dumps(entry) + "\n")
            stream.write("{not json\n")
        self.assertEqual(self.run_hook(), "")
        self.turn(850000)
        with open(self.transcript, "a") as stream:
            stream.write(json.dumps(bad[0]))  # an incomplete last line is ignored
        self.assertEqual(self.run_hook(), message(85))

    # Threshold resolution

    def threshold(self, env=None, model=None, window=None, used=WINDOW):
        environ = env or {}
        found = cn.base(environ, cn.settings_values(cn.settings_files(environ, str(self.repo)), model), window, used)
        return found[0] if found is not None else None

    def test_threshold_precedence(self):
        self.assertEqual(self.threshold(), WINDOW)
        self.settings("project", {"autoCompactWindow": 600000})
        self.assertEqual(self.threshold(), 600000)
        self.settings("local", {"autoCompactWindow": 500000})
        self.assertEqual(self.threshold(), 500000)
        self.settings("managed", {"autoCompactWindow": 400000})
        self.assertEqual(self.threshold(), 400000)
        self.assertEqual(self.threshold({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}), 300000)

    def test_no_window_prints_nothing_until_the_host_default_is_recorded(self):
        (self.config / "settings.json").unlink()
        self.assertIsNone(self.threshold())
        self.turn(990000)
        self.assertEqual(self.run_hook(), "")

    def test_auto_compaction_off(self):
        for env in ({"DISABLE_AUTO_COMPACT": "1"}, {"DISABLE_AUTO_COMPACT": "true"}):
            with self.subTest(env=env):
                self.assertIsNone(self.threshold(env))
        self.assertEqual(self.threshold({"DISABLE_AUTO_COMPACT": "0"}), WINDOW)
        self.settings("user", {"autoCompactWindow": WINDOW, "autoCompactEnabled": False})
        self.assertIsNone(self.threshold())
        self.turn(990000)
        self.assertEqual(self.run_hook(), "")
        # The most specific file that sets it wins.
        self.settings("local", {"autoCompactEnabled": True})
        self.assertEqual(self.threshold(), WINDOW)
        self.settings("managed", {"autoCompactEnabled": False})
        self.assertIsNone(self.threshold())

    def test_override_percent_lowers_the_threshold(self):
        self.assertEqual(self.threshold({"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}), 500000)
        for value in ("0", "150", "abc", "50%", "-5", ""):
            with self.subTest(value=value):
                self.assertEqual(self.threshold({"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": value}), WINDOW)
        self.turn(430000)
        self.assertEqual(self.run_hook(env={"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}), message(86, "500K"))

    def test_invalid_values_are_ignored(self):
        self.settings("project", "{not json")
        for value in ("big", -5, True, 10 ** 12, 999, 1.5e6, None, [WINDOW]):
            with self.subTest(value=value):
                self.settings("local", {"autoCompactWindow": value})
                self.assertEqual(self.threshold(), WINDOW)
        for value in ("big", "-5", "1e6", "999", "99999999999"):
            with self.subTest(env=value):
                self.assertEqual(self.threshold({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": value}), WINDOW)
        self.settings("local", {"autoCompactEnabled": "false"})
        self.assertEqual(self.threshold(), WINDOW)

    # Per-model threshold

    def model_threshold(self, model, env=None):
        return self.threshold(env, model)

    def test_per_model_value_wins_within_a_file_for_that_model_only(self):
        self.settings("user", {"autoCompactWindow": WINDOW,
                               "modelSettings": {"model-a": {"autoCompactWindow": 500000}}})
        self.assertEqual(self.model_threshold("model-a"), 500000)
        self.assertEqual(self.model_threshold("model-b"), WINDOW)
        self.assertEqual(self.model_threshold(None), WINDOW)

    def test_file_order_wins_over_per_model(self):
        self.settings("user", {"autoCompactWindow": 700000,
                               "modelSettings": {"model-a": {"autoCompactWindow": 500000}}})
        self.settings("local", {"autoCompactWindow": 600000})
        self.assertEqual(self.model_threshold("model-a"), 600000)  # measured on Claude Code
        self.settings("local", {"modelSettings": {"model-b": {"autoCompactWindow": 300000}}})
        self.assertEqual(self.model_threshold("model-b"), 300000)
        self.assertEqual(self.model_threshold("model-a"), 500000)
        self.settings("local", {"modelSettings": {"model-a": {"autoCompactWindow": 300000}}})
        self.assertEqual(self.model_threshold("model-a"), 300000)

    def test_environment_variable_still_wins(self):
        self.settings("user", {"autoCompactWindow": WINDOW,
                               "modelSettings": {"model-a": {"autoCompactWindow": 500000}}})
        self.assertEqual(self.model_threshold("model-a", {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}), 300000)
        self.assertEqual(self.model_threshold("model-a", {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}), 250000)
        self.assertIsNone(self.model_threshold("model-a", {"DISABLE_AUTO_COMPACT": "1"}))

    def test_invalid_per_model_values_fall_back_to_the_top_level(self):
        for entry in ({"autoCompactWindow": "500000"}, {"autoCompactWindow": 999}, {"autoCompactWindow": True},
                      {"other": 1}, "500000", [500000], None):
            with self.subTest(entry=entry):
                self.settings("user", {"autoCompactWindow": WINDOW, "modelSettings": {"model-a": entry}})
                self.assertEqual(self.model_threshold("model-a"), WINDOW)
        self.settings("user", {"autoCompactWindow": WINDOW, "modelSettings": ["model-a"]})
        self.assertEqual(self.model_threshold("model-a"), WINDOW)

    def test_model_id_from_the_transcript_selects_the_per_model_value(self):
        self.settings("user", {"autoCompactWindow": WINDOW,
                               "modelSettings": {"model-a": {"autoCompactWindow": 500000}}})
        self.turn(430000, model="model-a")
        self.assertEqual(self.run_hook(), message(86, "500K"))
        self.turn(860000, model="model-b")  # another model: top-level window, 86% again but band unchanged
        self.assertEqual(self.run_hook(), "")
        self.turn(960000, model="model-b")
        self.assertEqual(self.run_hook(), message(96))

    def test_dots_and_brackets_are_literal_key_characters(self):
        model = "model-a.5[1m]"
        self.settings("user", {"autoCompactWindow": WINDOW,
                               "modelSettings": {model: {"autoCompactWindow": 500000},
                                                 "model-a": {"autoCompactWindow": 200000},
                                                 "model-a.5": {"autoCompactWindow": 300000}}})
        self.assertEqual(self.model_threshold(model), 500000)
        self.turn(430000, model=model)
        self.assertEqual(self.run_hook(), message(86, "500K"))

    def test_invalid_model_ids_fall_back_to_the_top_level(self):
        for model in ("Model-a", "m" * 65, "model/a", "model a", 5, ["model-a"], "-model", ""):
            with self.subTest(model=model):
                self.settings("user", {"autoCompactWindow": WINDOW,
                                       "modelSettings": {str(model): {"autoCompactWindow": 500000}}})
                self.transcript.write_text("")
                self.turn(450000, model=model)
                self.assertEqual(cn.used_tokens(self.transcript.read_bytes()), (450000, None))
                self.assertEqual(self.run_hook(), "")
        self.assertEqual(cn.used_tokens(b""), None)
        self.transcript.write_text("")
        self.turn(450000, model="m" * 64)
        self.assertEqual(cn.used_tokens(self.transcript.read_bytes()), (450000, "m" * 64))

    def test_entry_without_model_works_as_before(self):
        self.turn(860000)
        self.assertEqual(cn.used_tokens(self.transcript.read_bytes()), (860000, None))
        self.assertEqual(self.run_hook(), message(86))

    def test_model_id_never_reaches_output_or_mark(self):
        model = "synthetic-model-9z4"
        self.settings("user", {"autoCompactWindow": WINDOW,
                               "modelSettings": {model: {"autoCompactWindow": 500000}}})
        self.turn(460000, model=model)
        stderr = io.StringIO()
        with mock.patch.object(sys, "stderr", stderr):
            output = self.run_hook()
        self.assertEqual(output, message(92, "500K"))
        self.assertNotIn(model, output + stderr.getvalue())
        self.assertNotIn(model.encode(), b"".join(p.read_bytes() for p in self.mark_folder().iterdir()))
        self.assertNotIn(model, " ".join(os.listdir(self.mark_folder())))

    # Base: the user's own threshold, else the context window (owner decision, 28/11/2026)

    def snapshot(self, window, session=SESSION):
        import context_snapshot as cs
        cs.store(cs.filename(session), 1000, window, "2.1.332", "claude")

    def test_auto_per_model_means_no_user_threshold(self):
        # /autocompact auto saves "auto": the host's tuned window, not the top-level value.
        self.settings("user", {"autoCompactWindow": 700000,
                               "modelSettings": {"model-a": {"autoCompactWindow": "auto"}}})
        self.assertIsNone(self.threshold(model="model-a"))
        self.assertEqual(self.threshold(model="model-a", window=WINDOW), WINDOW)
        self.assertEqual(self.threshold(model="model-b", window=WINDOW), 700000)
        self.settings("user", {"autoCompactWindow": "auto"})
        self.assertEqual(self.threshold(window=WINDOW), WINDOW)
        self.assertIsNone(self.threshold())

    def test_auto_in_a_more_specific_file_wins_over_a_user_value(self):
        self.settings("user", {"autoCompactWindow": 700000})
        self.settings("local", {"modelSettings": {"model-a": {"autoCompactWindow": "auto"}}})
        self.assertEqual(self.threshold(model="model-a", window=WINDOW), WINDOW)
        self.assertEqual(self.threshold(model="model-b", window=WINDOW), 700000)
        self.assertEqual(self.threshold({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}, "model-a", WINDOW), 300000)

    def test_no_user_threshold_uses_the_window_and_the_override_percent(self):
        (self.config / "settings.json").unlink()
        self.assertIsNone(self.threshold())
        self.assertEqual(cn.base({}, [], WINDOW, 500000), (WINDOW, cn.WINDOW))
        self.assertEqual(cn.base({}, [(None, 700000)], WINDOW, 1000), (700000, cn.THRESHOLD))
        self.assertEqual(cn.base({"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}, [], WINDOW, 1000), (500000, cn.THRESHOLD))
        self.assertIsNone(cn.base({"DISABLE_AUTO_COMPACT": "1"}, [], WINDOW, 1000))

    def test_owner_case_auto_on_a_1m_window_waits_for_the_first_band_of_the_window(self):
        self.settings("user", {"autoCompactWindow": 700000,
                               "modelSettings": {"model-a": {"autoCompactWindow": "auto"}}})
        self.turn(575000, model="model-a")
        self.assertEqual(self.run_hook(), "")  # no window known: silent, never uses the top-level 700K
        self.snapshot(WINDOW)
        self.assertEqual(self.run_hook(), "")
        self.turn(850000, model="model-a")
        self.assertEqual(self.run_hook(), message(85, "1M", cn.WINDOW))

    # Assumed base under "auto" (owner decision, 03/12/2026)

    def assumed(self, percent):
        return message(percent, "400K", cn.ASSUMED)

    def test_auto_prints_before_the_host_compacts_with_the_window_known_or_not(self):
        for name, data in (("auto", {"autoCompactWindow": "auto"}), ("unset", {})):
            for window in (None, WINDOW):
                with self.subTest(setting=name, window=window):
                    self.settings("user", data)
                    shutil.rmtree(self.home / ".finolabs/vibecode/state/context", ignore_errors=True)
                    if window:
                        self.snapshot(window)
                    for used, expected in ((339999, ""), (340000, self.assumed(85)), (350000, ""),
                                           (380000, self.assumed(95)), (386000, ""), (30000, "")):
                        self.turn(used)
                        self.assertEqual(self.run_hook(), expected, used)

    def test_a_session_past_the_assumed_size_is_measured_against_its_window(self):
        self.settings("user", {"autoCompactWindow": "auto"})
        self.snapshot(WINDOW)
        for used, expected in ((399999, self.assumed(99)), (400000, ""), (849999, ""),
                               (850000, message(85, "1M", cn.WINDOW)), (950000, message(95, "1M", cn.WINDOW)),
                               (50000, ""), (340000, self.assumed(85))):
            self.turn(used)
            self.assertEqual(self.run_hook(), expected, used)

    def test_the_mark_at_the_change_of_base(self):
        # The nine cases of the spec's table: the mark left by the assumed base, then the window's band.
        for before, expected in ((100000, (None, 86, 97)), (350000, (None, None, 97)), (390000, (None, 86, None))):
            for window, percent, mark in zip((WINDOW, 460000, 410000), expected, ("0", "85", "95")):
                with self.subTest(before=before, window=window):
                    session = f"{before}-{window}"
                    printed = [cn.decide(session, used, cn.base({}, [], window, used)[0])
                               for used in (before, 400000, 400000)]
                    self.assertEqual(printed[1:], [percent, None])
                    stored = self.mark(session)
                    self.assertEqual(stored.read_text() if stored.exists() else "0", mark)

    def test_past_the_assumed_size_with_an_unknown_window_prints_nothing(self):
        self.settings("user", {"autoCompactWindow": "auto"})
        for used in (400000, 900000):
            self.turn(used)
            self.assertEqual(self.run_hook(), "")

    def test_assumed_size_replaces_only_a_larger_or_unknown_window(self):
        for window, expected in ((200000, (200000, cn.WINDOW)), (400000, (400000, cn.WINDOW)),
                                 (400001, (400000, cn.ASSUMED)), (None, (400000, cn.ASSUMED))):
            with self.subTest(window=window):
                self.assertEqual(cn.base({}, [], window, 100000), expected)

    def test_assumed_size_yields_to_a_threshold_the_percent_and_the_off_switch(self):
        self.assertEqual(cn.base({}, [(None, 700000)], WINDOW, 100000), (700000, cn.THRESHOLD))
        self.assertEqual(cn.base({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "900000"}, [(None, "auto")], WINDOW, 100000),
                         (900000, cn.THRESHOLD))
        percent = "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"
        self.assertEqual(cn.base({percent: "70"}, [(None, "auto")], WINDOW, 100000), (700000, cn.THRESHOLD))
        self.assertIsNone(cn.base({percent: "70"}, [(None, "auto")], None, 100000))
        for value in ("0", "101", "x"):
            with self.subTest(value=value):
                self.assertEqual(cn.base({percent: value}, [(None, "auto")], WINDOW, 100000), (400000, cn.ASSUMED))
        self.assertIsNone(cn.base({"DISABLE_AUTO_COMPACT": "1"}, [(None, "auto")], WINDOW, 350000))
        self.assertIsNone(cn.base({}, [(False, "auto")], WINDOW, 350000))

    def test_window_from_a_1m_model_id_and_its_canonical_key(self):
        self.settings("user", {"modelSettings": {"model-a": {"autoCompactWindow": "auto"}}})
        self.turn(860000, model="model-a[1m]")
        self.assertEqual(self.run_hook(), message(86, "1M", cn.WINDOW))
        # The canonical key also matches the [1m] spelling, as Claude Code documents.
        self.settings("user", {"modelSettings": {"model-a": {"autoCompactWindow": 500000}}})
        self.assertEqual(self.threshold(model="model-a[1m]"), 500000)

    def test_a_rejected_snapshot_leaves_the_window_unknown(self):
        self.settings("user", {"autoCompactWindow": "auto"})
        self.snapshot(WINDOW)
        snapshot, = (self.home / ".finolabs/vibecode/state/context").glob("*.json")
        snapshot.write_text("{")
        for used, expected in ((340000, self.assumed(85)), (400000, ""), (800000, "")):
            self.turn(used)
            self.assertEqual(self.run_hook(), expected, used)

    def test_window_snapshot_of_another_session_is_not_used(self):
        self.settings("user", {})
        self.snapshot(WINDOW, session="00000000-0000-4000-8000-0000000000c3")
        self.turn(900000, model="model-a")
        self.assertEqual(self.run_hook(), "")
        self.snapshot(WINDOW)
        self.assertEqual(self.run_hook(), message(90, "1M", cn.WINDOW))

    def test_message_names_the_base_size(self):
        for tokens, text in ((700000, "700K"), (1000000, "1M"), (1500000, "1.5M"), (350500, "350K"), (999, "999")):
            with self.subTest(tokens=tokens):
                self.assertEqual(cn.size(tokens), text)
        self.settings("user", {"autoCompactWindow": 700000})
        self.turn(595000)
        output = self.run_hook()
        self.assertEqual(output, message(85, "700K"))
        self.assertTrue(output.startswith("Context is at 85% of the 700K auto-compact threshold."))
        self.assertTrue(output.isascii())

    def test_settings_symlink_is_not_read(self):
        real = self.base / "real-settings.json"
        real.write_text(json.dumps({"autoCompactWindow": 200000}))
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.local.json").symlink_to(real)
        self.assertEqual(self.threshold(), WINDOW)

    # Mark

    def test_mark_is_written_before_the_print(self):
        events = []
        real = dr.atomic_write

        def write(folder, name, data):
            real(folder, name, data)
            events.append("mark")

        self.turn(850000)
        with mock.patch.object(dr, "atomic_write", side_effect=write):
            self.assertEqual(self.run_hook(events=events), message(85))
        self.assertEqual(events, ["mark", "print"])
        info = self.mark().lstat()
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
        self.assertEqual(self.mark().read_text(), "85")

    def test_unwritable_mark_prints_nothing(self):
        self.turn(950000)
        with mock.patch.object(dr, "atomic_write", side_effect=OSError("synthetic")):
            self.assertEqual(self.run_hook(), "")
        self.assertFalse(self.mark().exists())

    def test_existing_mark_from_the_previous_defaults_still_allows_the_new_bands(self):
        self.turn(850000)
        self.run_hook()
        self.mark().write_text("80")
        self.assertEqual(self.run_hook(), message(85))
        self.turn(950000)
        self.assertEqual(self.run_hook(), message(95))
        self.assertEqual(self.run_hook(), "")

    def test_unsafe_mark_prints_nothing(self):
        self.turn(950000)
        self.assertEqual(self.run_hook(), message(95))
        self.mark().chmod(0o644)
        self.turn(100000)
        self.turn(950000)
        self.assertEqual(self.run_hook(), "")

    def test_mark_resets_on_a_drop(self):
        self.turn(900000)
        self.assertEqual(self.run_hook(), message(90))
        self.turn(200000)
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(self.mark().read_text(), "0")
        self.turn(860000)
        self.assertEqual(self.run_hook(), message(86))

    def test_eviction_keeps_at_most_200_marks_oldest_first(self):
        with dr.data_folder(cn.FOLDER, create=True, private=True) as folder:
            for index in range(cn.MAX_MARKS):
                dr.atomic_write(folder, f"{index:016x}", b"1")
        for index in range(cn.MAX_MARKS):
            os.utime(self.mark_folder() / f"{index:016x}", (1000000 + index, 1000000 + index))
        self.turn(850000)
        self.assertEqual(self.run_hook(), message(85))
        names = {p.name for p in self.mark_folder().iterdir()}
        self.assertEqual(len(names), cn.MAX_MARKS)
        self.assertNotIn(f"{0:016x}", names)
        self.assertIn(f"{1:016x}", names)
        self.assertIn(self.mark().name, names)


class ManifestTest(unittest.TestCase):
    def test_nudge_has_its_own_group_and_always_exits_zero(self):
        groups = json.loads((ROOT / ".claude-plugin/hooks.json").read_text())["hooks"]["UserPromptSubmit"]
        mine = [g for g in groups if any("compact_nudge.py" in h["args"][0] for h in g["hooks"])]
        self.assertEqual(len(mine), 1)
        self.assertEqual(len(mine[0]["hooks"]), 1)
        self.assertNotIn("matcher", mine[0])
        hook = mine[0]["hooks"][0]
        self.assertEqual(hook["onFailure"], "continue")
        self.assertEqual(hook["args"], ["${CLAUDE_PLUGIN_ROOT}/scripts/compact_nudge.py"])
        self.assertFalse(hook.get("async", False))
        for group in groups:
            if group is not mine[0]:
                self.assertFalse(any("compact_nudge.py" in h["args"][0] for h in group["hooks"]))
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

    def test_script_exits_zero_silently_on_any_input(self):
        hook = json.loads((ROOT / ".claude-plugin/hooks.json").read_text())["hooks"]["UserPromptSubmit"][-1]["hooks"][0]
        with tempfile.TemporaryDirectory() as tmp:
            home = account(self, Path(tmp) / "home")
            for raw in (b"", b"{malformed\xff", b"x" * (2 * 1024 * 1024), b"[]",
                        json.dumps({"session_id": SESSION, "transcript_path": 5}).encode()):
                with self.subTest(size=len(raw)):
                    result = subprocess.run([sys.executable, "-I", hook["args"][0].replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT))], input=raw, capture_output=True, timeout=10,
                                            env={"PATH": os.defpath, "CLAUDE_PLUGIN_ROOT": str(ROOT),
                                                 "HOME": str(home)})
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

    def test_any_exception_in_main_exits_zero(self):
        with mock.patch.object(cn, "threshold", side_effect=RuntimeError("synthetic")), \
                mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(
                    {"session_id": SESSION, "transcript_path": "/x"}).encode()))), \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(cn, "settings_files", return_value=[]):
            self.assertEqual(cn.main(), 0)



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
        # threshold 900000: 85% = 765000, 95% = 855000
        for used, expected in ((764999, ""), (765000, message(85, "900K")), (800000, ""),
                               (855000, message(95, "900K")), (100000, ""), (765000, message(85, "900K"))):
            with self.subTest(used=used):
                self.turn(used)
                self.assertEqual(self.run_hook(), expected)

    def test_configured_limit_wins_only_below_the_default(self):
        self.config('model_auto_compact_token_limit = 500000\n[profiles.big]\nmodel_auto_compact_token_limit = 10000\n')
        self.turn(425000)
        self.assertEqual(self.run_hook(), message(85, "500K"))
        self.config("model_auto_compact_token_limit = 5000000\n")
        self.turn(855000)
        self.assertEqual(self.run_hook(), message(95, "900K"))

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
        self.assertEqual(self.run_hook(transcript=moved, env={"CODEX_HOME": str(other)}), message(85, "900K"))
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
        self.assertEqual(out, message(85, "900K"))
        self.assertNotIn(SECRET, out)
        mark = self.home / ".finolabs/vibecode/state/compaction-nudge" / cn.hashlib.sha256(SESSION.encode()).hexdigest()[:16]
        self.assertEqual(mark.read_text(), "85")

    def test_unknown_arguments_and_claude_shape_print_nothing(self):
        self.turn(765000)
        self.assertEqual(self.run_hook(argv=("--host", "antigravity")), "")
        self.assertEqual(self.run_hook(argv=("--host",)), "")
        self.transcript.write_text(json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 765000}}}) + "\n")
        self.assertEqual(self.run_hook(), "")

    def test_hook_command_exits_zero_silently(self):
        command = json.loads((ROOT / ".codex-plugin/hooks.json").read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        for raw in (b"", b"{bad\xff", b"[]", json.dumps({"session_id": SESSION, "transcript_path": 5}).encode()):
            with self.subTest(raw=raw[:10]):
                result = subprocess.run(["sh", "-c", command], input=raw, capture_output=True, timeout=10,
                                        env={"PATH": os.defpath, "PLUGIN_ROOT": str(ROOT), "HOME": str(self.home)})
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))


if __name__ == "__main__":
    unittest.main()
