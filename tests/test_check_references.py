"""Tests for scripts/check-references.py: a clean tree passes, each planted break is caught."""

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The skills and aliases removed in 0.4.0 (docs/specs/advisor-goal-and-verify.md part F).
REMOVED = ("ask", "brb", "gtg", "pause", "restore-point", "session-hygiene")
CHECKER = "scripts/check-references.py"

# (file, text to replace, replacement, expected message fragment)
BREAKS = [
    ("scripts/mode.py", '"suggest"', '"manual"', "mode.py copies differ"),
    ("skills/setup/scripts/mode.py", '"suggest"', '"manual"', "mode.py copies differ"),
    ("skills/status/SKILL.md", '"Budget and liveness"', '"Budget and live"',
     '`delegate` has no section "Budget and live"'),
    ("skills/delegate/SKILL.md", "`handoff`: write", "`fnl-handof`: write",
     "unknown skill or agent `fnl-handof`"),
    ("skills/delegate/SKILL.md", "`handoff`: write", "`fnl-handoff`: write",
     "older name `fnl-handoff`; use `handoff`"),
    ("skills/delegate/references/host-template.md", '"Where files go"', '"Where file go"',
     '`delegate` has no section "Where file go"'),
    ("skills/tidy/SKILL.md", "(references/titles.md)", "(references/title.md)",
     "link target references/title.md does not exist"),
    ("skills/tidy/SKILL.md", "(references/titles.md)", "(../delegate/SKILL.md)",
     "link target ../delegate/SKILL.md leaves its skill folder"),
    ("skills/delegate/references/ledger.md", "--rework-rounds 1", "--rework 1",
     "ledger.py has no option --rework"),
    ("skills/delegate/references/ledger.md", "--reason fallback-quota", "--reason fallback-quotas",
     "--reason fallback-quotas is not one of"),
    ("skills/delegate/references/ledger.md", "--reason fallback-quota", "--reason FALLBACK",
     "--reason FALLBACK is not one of"),
    ("skills/delegate/references/dispatch.md", "## Heavy-job lock", "## Heavy job lock",
     '`dispatch.md` has no section "Heavy-job lock"'),
    ("skills/delegate/references/ledger.md", 'python3 -I "$L" open', 'python3 -I "$L" opn',
     "ledger.py has no subcommand opn"),
    ("skills/delegate/references/ledger.md", 'python3 -I "$L" open', 'python3 -I "$L" open --outcome accepted',
     "ledger.py open takes no option --outcome"),
    ("skills/delegate/references/ledger.md", "--model gpt-6.1-sol", "--model gpt-6.1-sol --rework-rounds 1",
     "ledger.py start takes no option --rework-rounds"),
    ("skills/status/SKILL.md", "`python3 -I <ledger.py> open --project <this repository's ledger project>`", "`python3 -I <ledger.py> opn --project <this repository's ledger project>`",
     "ledger.py has no subcommand opn"),
    ("skills/advisor/SKILL.md", "`--kind advise`", "`--kind advice`",
     "--kind advice is not one of"),
    ("skills/delegate/references/route-judgment.md", "`--route-by table`", "`--route-by tables`",
     "--route-by tables is not one of"),
    ("skills/delegate/references/host-template.md", "its shared sandbox form (`agents/claude-code.md`)",
     "its shared sandbox form (`agents/claude-code.md`, `--max-turnz`)",
     "--max-turnz is not described in agents/claude-code.md"),
    ("skills/delegate/SKILL.md", '`verify` "Accepting someone else\'s work"', '`verify` "No such heading"',
     '`verify` has no section "No such heading"'),
    ("skills/status/SKILL.md", '`delegate` "Ledger"', "`delegate`'s \"Nope\"",
     '`delegate` has no section "Nope"'),
    ("skills/delegate/references/ledger.md", 'python3 -I "$L" open', "python3 -I $L open --outcom accepted",
     "ledger.py has no option --outcom"),
    ("skills/delegate/references/models.md", None, None,
     "needs a line"),
]

FENCED_HEADING = ("skills/status/SKILL.md", '`delegate` "Ledger"', '`handoff` "Budget"',
                  '`handoff` has no section "Budget"')


# A prose line that names the script in one span and a subcommand in another.
TWO_SPANS = ("skills/delegate/references/ledger.md", "Record every dispatch with `scripts/ledger.py`",
             "Record every dispatch with `scripts/ledger.py` (`ledger.py summary` reports it)")


class CheckReferencesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        tracked = subprocess.run(
            ["git", "ls-files", "-z", "--", "skills", "agents", "rules", "scripts", "docs",
             ".codex-plugin", ".antigravity-plugin", ":(top,glob)*.md", "LICENSE"],
            cwd=ROOT, check=True, capture_output=True,
        ).stdout
        for name in os.fsdecode(tracked).split("\0"):
            source = ROOT / name
            if not source.is_file():
                continue
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        subprocess.run(["git", "add", "."], cwd=self.root, check=True, capture_output=True)

    def tearDown(self):
        self.dir.cleanup()

    def check(self):
        return subprocess.run([sys.executable, "-I", str(self.root / CHECKER), str(self.root)],
                              capture_output=True, text=True)

    def test_setup_retired_names_have_bounded_historical_allowance(self):
        spec = importlib.util.spec_from_file_location("references", ROOT / CHECKER)
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        replacements = {
            "fnl-setup-instructions": "/setup instructions",
            "fnl-scan-agents": "/setup scan",
            "fnl-set-mode": "/setup mode",
        }
        for old, replacement in replacements.items():
            for relative, allowed in (
                ("docs/specs/setup-restructure.md", True),
                ("docs/specs/agent-roles.md", True),
                ("docs/specs/agent-scan-and-consolidation.md", True),
                ("docs/specs/release-0.1.8.md", True),
                ("docs/specs/work-tracking.md", True),
                ("docs/specs/new-feature.md", False),
                ("README.md", False),
                ("skills/help/references/map.md", False),
                ("skills/setup/SKILL.md", False),
            ):
                with self.subTest(name=old, file=relative):
                    path = self.root / relative
                    original = path.read_text() if path.exists() else None
                    path.write_text(f"Historical command: `{old}`\n")
                    problems = []
                    try:
                        checker.check_names_and_sections(self.root, [path], problems)
                    finally:
                        if original is None:
                            path.unlink()
                        else:
                            path.write_text(original)
                    self.assertEqual(not problems, allowed, problems)
            for mapping, allowed in ((f"`{old}` → `{replacement}`", True),
                                     (f"`{old}`", False),
                                     (f"`{old}` → `/setup wrong`", False)):
                with self.subTest(mapping=mapping):
                    path = self.root / "CHANGELOG.md"
                    original = path.read_text()
                    path.write_text("## [Unreleased]\n\n### Removed\n\n- " + mapping + "\n")
                    problems = []
                    try:
                        checker.check_names_and_sections(self.root, [path], problems)
                    finally:
                        path.write_text(original)
                    self.assertEqual(not problems, allowed, problems)

    def test_unquoted_setup_retirements_are_caught_on_current_surfaces(self):
        for suffix in ("setup-instructions", "scan-agents", "set-mode"):
            old = "fnl-" + suffix
            for relative in ("README.md", ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json",
                             "docs/diagrams/skills-architecture-light.html",
                             "docs/diagrams/skills-architecture-dark.html"):
                with self.subTest(name=old, file=relative):
                    path = self.root / relative
                    original = path.read_text()
                    path.write_text(original + "\nUse " + old + " to configure setup.\n")
                    try:
                        result = self.check()
                    finally:
                        path.write_text(original)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn("retired skill name " + old, result.stdout)

    def test_fixture_copies_tracked_working_tree_files_only(self):
        ignored = ("scratch.md", "skills/scratch.md")
        (self.root / ".git/info/exclude").write_text("\n".join(ignored) + "\n")
        for name in ignored:
            (self.root / name).write_text("Local notes\n")
        (self.root / "README.md").write_text("Tracked edit\n")
        fixture = CheckReferencesTest()
        with mock.patch(__name__ + ".ROOT", self.root):
            fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.assertEqual((fixture.root / "README.md").read_text(), "Tracked edit\n")
        for name in ignored:
            self.assertFalse((fixture.root / name).exists(), name)

    def test_clean_tree_passes(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_script_path_beside_a_subcommand_span_passes(self):
        rel, old, new = TWO_SPANS
        path = self.root / rel
        path.write_text(path.read_text().replace(old, new, 1))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_an_fnl_alias_folder_is_refused(self):
        alias = self.root / "skills/fnl-pause"
        alias.mkdir()
        (alias / "SKILL.md").write_text("---\nname: fnl-pause\n---\nDependency: `pause`.\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("skills/fnl-pause: the fnl- aliases were removed in 0.3.2", result.stdout)

    def test_removed_skill_list_names_each_removed_skill(self):
        spec = importlib.util.spec_from_file_location("references", ROOT / CHECKER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(set(module.REMOVED_SKILLS), set(REMOVED))
        for name in REMOVED:
            with self.subTest(name=name):
                self.assertTrue(module.REMOVED_USE.search("Use `" + name + "` here."))
                self.assertTrue(module.REMOVED_USE.search("Run /" + name + " first."))
                self.assertFalse(module.REMOVED_USE.search("Use `" + name + "-later` or " + name + " in prose."))
                self.assertTrue(module.REMOVED_USE.search("Run /finolabs-vibecode:" + name + "."))
                self.assertTrue(module.REMOVED_USE.search("Then type /" + name + ", or $" + name + "!"))
                self.assertTrue(module.REMOVED_USE.search("See `skills/help/references/skills/" + name + ".md`."))
                self.assertFalse(module.REMOVED_USE.search("Keep `" + name + ".py` and scripts/" + name + ".py; see "
                                                           "example.com/" + name + " or the " + name + "d run."))

    def test_removed_command_before_punctuation_and_help_page_path_are_refused(self):
        path = self.root / "skills/advisor/SKILL.md"
        path.write_text(path.read_text() + "\nRun /finolabs-vibecode:pause.\n"
                        "Read `skills/help/references/skills/restore-point.md` first.\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("SKILL.md:", result.stdout)
        self.assertIn("removed skill name pause", result.stdout)
        self.assertIn("removed skill name restore-point", result.stdout)

    def test_ordinary_prose_with_removed_words_passes(self):
        path = self.root / "skills/advisor/SKILL.md"
        path.write_text(path.read_text() + "\nAsk before you pause. Run `pause.py start` from scripts/pause.py, "
                        "then ask/answer; see https://example.com/ask and a restore-point-like snapshot.\n")
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_each_removed_skill_folder_is_refused(self):
        for name in REMOVED:
            folder = self.root / "skills" / name
            folder.mkdir()
            (folder / "SKILL.md").write_text("---\nname: " + name + "\n---\nGone.\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        for name in REMOVED:
            self.assertIn(f"skills/{name}: removed in 0.4.0", result.stdout)

    def test_each_removed_skill_name_is_refused_in_current_docs(self):
        path = self.root / "skills/advisor/SKILL.md"
        path.write_text(path.read_text() + "".join("\nUse `" + name + "` here.\n" for name in REMOVED))
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        for name in REMOVED:
            self.assertIn("removed skill name " + name, result.stdout)

    def test_removed_skill_names_pass_when_marked_removed_or_in_prose(self):
        path = self.root / "skills/advisor/SKILL.md"
        path.write_text(path.read_text() + "".join(
            "\nThe `" + name + "` skill was removed in 0.4.0.\nUse `" + name + "-later` or " + name + " in prose.\n"
            for name in REMOVED))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_the_checks_skill_renamed_verify_is_refused(self):
        # `checks` was renamed `verify` in 0.4.0 with no alias; its folder and its skill uses are refused.
        folder = self.root / "skills/checks"
        folder.mkdir()
        (folder / "SKILL.md").write_text("---\nname: checks\n---\nGone.\n")
        path = self.root / "skills/advisor/SKILL.md"
        path.write_text(path.read_text() + "\nInvoke `checks` first.\nRun /setup checks.\n"
                        "Run skills/checks/scripts/checks.py.\nRead `skills/help/references/skills/checks.md`.\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("skills/checks: renamed verify in 0.4.0", result.stdout)
        self.assertEqual(result.stdout.count("renamed skill name checks; use verify"), 4, result.stdout)

    def test_checks_as_a_word_a_script_or_stored_data_passes(self):
        path = self.root / "skills/advisor/SKILL.md"
        path.write_text(path.read_text() + "\nRun the checks with `checks.py run`; it reads `checks.json` and "
                        "state/checks-receipts. The `checks` job runs in CI.\n"
                        "The `checks` skill was renamed `verify` in 0.4.0.\n")
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_spec_can_cite_a_named_rule_in_root_claude_instructions(self):
        rules = self.root / "CLAUDE.md"
        with rules.open("a", encoding="utf-8") as instructions:
            instructions.write("\nProduct docs (owner decision, 01/01/2026): Keep docs current.\n")
        spec = self.root / "docs/specs/example.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text('See `CLAUDE.md` "Product docs".\n')
        subprocess.run(["git", "add", str(rules), str(spec)], cwd=self.root, check=True)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_skill_lists_match_folders(self):
        for relative in ("README.md", "skills/help/references/map.md"):
            path = self.root / relative
            original = path.read_text()
            for replacement, expected in (("", "skill folder advisor missing from skill list"),
                                          ("| `fnl-missing` | Missing. |", "listed skill fnl-missing has no folder")):
                with self.subTest(file=relative, replacement=replacement):
                    row = next(line for line in original.splitlines() if line.startswith("| `advisor` |"))
                    path.write_text(original.replace(row, replacement, 1))
                    try:
                        result = self.check()
                    finally:
                        path.write_text(original)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn(expected, result.stdout)

    def test_retired_names_fail_outside_released_sections_and_mapping(self):
        for suffix in ("committee", "coordinator-sessions", "knowledge"):
            for relative in ("scripts/session_start.py", "skills/advisor/SKILL.md", "CHANGELOG.md"):
                with self.subTest(name=suffix, file=relative):
                    path = self.root / relative
                    original = path.read_text()
                    line = "\nRetired: fnl-" + suffix + "\n"
                    path.write_text(original.replace("## [Unreleased]", "## [Unreleased]" + line, 1)
                                    if relative == "CHANGELOG.md" else original + line)
                    try:
                        result = self.check()
                    finally:
                        path.write_text(original)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn("retired skill name fnl-" + suffix, result.stdout)

    def test_retired_names_pass_in_dated_releases_only(self):
        path = self.root / "CHANGELOG.md"
        original = path.read_text()
        for date, expected in ((" - 2026-11-01", 0), ("", 1)):
            with self.subTest(date=date):
                path.write_text(original + "\n## [0.1.4]" + date
                                + "\n\nRetired: `fnl-" + "committee`\n")
                result = self.check()
                self.assertEqual(result.returncode, expected, result.stdout)

    def test_retired_name_mapping_passes_in_unreleased(self):
        path = self.root / "CHANGELOG.md"
        text = path.read_text()
        path.write_text(text.replace("### Changed", "### Changed\n\n- `fnl-" + "committee` → `advisor`", 1))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_retired_agents_are_allowed_only_in_history_or_migration_mapping(self):
        for suffix, replacement in (("verifier", "verification"), ("steward", "tidy")):
            name, target = "fnl-" + suffix, replacement
            for relative in ("docs/specs/agent-roles.md", "docs/specs/compaction-steward.md",
                             "README.md", "skills/help/references/map.md", "skills/setup/SKILL.md"):
                with self.subTest(name=name, file=relative):
                    path = self.root / relative
                    original = path.read_text()
                    path.write_text(original + f"\nRetired: `{name}`\n")
                    try:
                        result = self.check()
                    finally:
                        path.write_text(original)
                    if relative.startswith("docs/specs/"):
                        self.assertEqual(result.returncode, 0, result.stdout)
                    else:
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn(f"unknown skill or agent `{name}`", result.stdout)
            path = self.root / "CHANGELOG.md"
            original = path.read_text()
            for text, expected in (
                    (original + f"\n## [0.1.4] - 2026-11-01\n\nRetired: `{name}`\n", 0),
                    (original.replace("## [Unreleased]\n", f"## [Unreleased]\n\n### Changed\n\n- `{name}` → `{target}`\n", 1), 0),
                    (original.replace("## [Unreleased]\n", f"## [Unreleased]\n\n### Changed\n\n- `{name}`\n", 1), 1)):
                with self.subTest(name=name, changelog=text[-80:]):
                    path.write_text(text)
                    try:
                        result = self.check()
                    finally:
                        path.write_text(original)
                    self.assertEqual(result.returncode, expected, result.stdout)

    def test_untracked_retired_names_do_not_fail(self):
        for ignored in (False, True):
            with self.subTest(ignored=ignored):
                if ignored:
                    (self.root / ".gitignore").write_text("local-context.md\n")
                (self.root / "local-context.md").write_text("`fnl-" + "committee`\n")
                result = self.check()
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_listed_install_name_is_refused_without_echoing_it(self):
        spec = importlib.util.spec_from_file_location("references", ROOT / CHECKER)
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        word = "claudeexample"
        (self.root / "notes.md").write_text("Use `claudealt`.\nRun `ClaudeExample --x` or codexalt.\n")
        subprocess.run(["git", "add", "notes.md"], cwd=self.root, check=True, capture_output=True)
        problems = []
        checker.check_install_names(self.root, problems)
        self.assertEqual(problems, [])
        checker.PRIVATE_INSTALL_DIGESTS = frozenset({hashlib.sha256(word.encode()).hexdigest()})
        checker.check_install_names(self.root, problems)
        self.assertEqual(problems, ["notes.md:2: a real install name; use a synthetic one"])
        self.assertNotIn(word, problems[0].lower())

    def test_each_break_is_caught(self):
        for rel, old, new, message in BREAKS + [FENCED_HEADING]:
            with self.subTest(file=rel, message=message):
                path = self.root / rel
                original = path.read_text()
                if old is None:
                    match = re.search(r"Review by (\d{4})-(\d{2})-(\d{2})\.", original)
                    self.assertIsNotNone(match, "the review-by date no longer matches")
                    old = match.group(0)
                    year, month, day = match.groups()
                    new = f"Review by {day}/{month}/{year}."
                self.assertIn(old, original, "the planted break no longer matches the file")
                path.write_text(original.replace(old, new, 1))
                try:
                    result = self.check()
                finally:
                    path.write_text(original)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stdout)


if __name__ == "__main__":
    unittest.main()
