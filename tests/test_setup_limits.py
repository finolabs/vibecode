"""Setup restructure oracle: size limits, the consent inventory, prerequisites and entry forms."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

# select-tests: reads skills/setup/

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/setup"
REFS = SKILL / "references"
FEATURES = sorted((REFS / "features").glob("*.md"))
MARKDOWN = [SKILL / "SKILL.md", *sorted(REFS.rglob("*.md"))]
GATE_CONSENT = (
    "Turn on the Claude Code gate for file edits and recognized Bash branch or worktree starts? "
    "It also denies recognized writes inside Bash commands to files the host may not write and checks covered "
    "implementation Skill calls. The Markdown write that reaches 12,000 characters in a turn passes. "
    "The next counted write needs a handoff. "
    "It runs read-only Git checks before and after some Bash calls and can pause "
    "the next Bash calls. It reads the `Host role` answer and the start of typed prompts for exceptions. "
    "Paths and Bash commands are read only in memory. The gate keeps digests, counts and times in the private state folder."
)

# (inventory row, consent sentence, home file under references/ or SKILL.md). Each sentence appears exactly once
# in the whole skill, in its home. Settings that grant nothing are rows under the one approval (docs/specs/setup-simple.md).
INVENTORY = [
    (1, "Move this plugin’s saved settings and records to another folder?", "core.md"),
    (1, "Copy the saved settings and records to the folder shown?", "core.md"),
    (3, "Let the lead AI coordinate and hand off tasks to other AI helpers without asking each time?", "mode.md"),
    (3, GATE_CONSENT, "mode.md"),
    (5, "Let Antigravity run this exact test command again in this repository without asking?", "features/delegation.md"),
    (6, "Let this plugin check your AI usage limits before sharing work with helpers?", "features/quota.md"),
    (8, "Let your AI provider review your saved instructions during setup checks?", "features/instruction-check.md"),
    (9, "Set up this AI helper to post its own review comments on this repository’s pull requests?", "features/review-posting.md"),
    (10, "Let this plugin keep a private record of how its skills and helpers are used on this computer?", "features/metrics.md"),
    (15, "Set up Antigravity to ask for a fresh session when a saved conversation grows too large?", "features/compaction.md"),
    (15, "Save the shown Antigravity session stop and its size limit?", "features/compaction.md"),
    (18, "How does this repository keep its building plan and task progress?", "core.md"),
    (21, "Save these instructions for future AI sessions in the scope shown?", "instructions/procedure.md"),
]
# Approvals found outside the numbered design inventory. Same home/shape contract.
EXTRA_APPROVALS = [
    ("Save the settings shown?", REFS / "core.md"),
    ('Save the shown away-session settings?', REFS / "features" / "afk.md"),
    ('Save these away settings for this repository?', REFS / "afk-project.md"),
    ('Let these afk overlay entries replace the named rules while an away lease covers this repository?', REFS / "afk-project.md"),
    ('Let excerpts of your past decisions go to the judge or another AI provider when agents decide for you?',
     REFS / "afk-decisions.md"),
    ("Show how the plugin would plan a one-line documentation correction?", REFS / "check.md"),
    ("Show how much conversation space Claude Code or Antigravity is using?", REFS / "features" / "compaction.md"),
    ("Save the shown command to display and record conversation-space usage?", REFS / "context-reading.md"),
    ("Let <agent family> receive the value of <VARIABLE_NAME> when it starts?", REFS / "features" / "delegation.md"),
    ("Use this repository's hosted CI as a runner at its test points?", REFS / "features" / "release.md"),
    ("Stop using this repository's hosted CI as a runner at its test points?", REFS / "features" / "release.md"),
    ("Turn on the heavy-job gate, which stops a heavy command in Claude Code unless it runs through heavy_run.py?",
     REFS / "heavy-gate.md"),
]
# Questions the one approval replaced (docs/specs/setup-simple.md); none may come back as its own question.
RETIRED = [
    "Start with only the essential setup questions?", "Save only the notes shown about this setup?",
    "When should other AI helpers join, and should the coding guide start with each session?",
    "Save the shown helper preferences and coding-guide setting?", "Save this list of AI helpers and models for future tasks?",
    "Save how this computer starts and shares work with other AI helpers?", "Save which AI helpers review changes, give advice and plan work?",
    "Let <agent family> receive any named runtime settings when it starts?", "How many agent runs may work at the same time in this repository?",
    "Choose when Claude Code or Codex shortens a long conversation to make room?", "Save the shown limit and both reminder percentages?",
    "At what two percentages should the reminder to save your work appear?", "Hide this plugin’s local working files from Git’s untracked-file list?",
    "Save these plugin rules for AI sessions in this repository?", "Which kinds of work would you like optional helpers for?",
    "Show how you can install this optional helper yourself?", "Explore <the plain-language goal of this feature>?",
    "Draft instructions for how AI helpers should work with you?", "Save this change to the away repository list?",
    "Link this repository’s report to the work-run records named here?", "Use this checkbox file to count this repository’s tasks in the status report?",
    "Save this list of checks for this repository?", "Turn on the local receipt for this repository?",
    "Run each task's own tests in this repository instead of deferring them to the test points?",
    "Gather a version's pull requests on one release branch?", "Save this assignment matrix", "Save this decision matrix?",
]
OLD_WORDS = ["afk", "auto-merge", "companions", "compaction", "delegation", "git", "metrics", "project", "quota", "release",
             "verify", "instructions", "convert", "rollback", "doctor", "scan", "mode [args]", "output"]
PREREQUISITES = {
    "output": "a converted install",
    "delegation": "the agent scan", "quota": "the agent scan", "review-posting": "the agent scan", "instruction-check": "nothing",
    "metrics": "the plugin's hooks installed", "project": "metrics consent",
    "afk": "nothing", "compaction": "nothing for the native threshold", "companions": "nothing",
    "git": "a git repository", "verify": "a git repository", "auto-merge": "nothing", "release": "a git repository",
}


def frontmatter():
    text = (SKILL / "SKILL.md").read_text()
    head = text.split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.splitlines())


class SizeLimitTests(unittest.TestCase):
    def test_skill_and_features_stay_inside_the_limits(self):
        skill = (SKILL / "SKILL.md").read_text()
        self.assertLessEqual(len(skill.splitlines()), 70)
        self.assertLessEqual(len(skill.encode()), 10000)
        self.assertEqual(len(FEATURES), 14)
        for path in FEATURES:
            text = path.read_text()
            self.assertLessEqual(len(text.splitlines()), 80, path.name)
            self.assertLessEqual(len(text.encode()), 8000, path.name)

    def test_no_line_is_over_600_characters(self):
        for path in [SKILL / "SKILL.md", *FEATURES]:
            for number, line in enumerate(path.read_text().splitlines(), 1):
                self.assertLessEqual(len(line), 600, "%s:%d" % (path.name, number))
        self.assertLessEqual(len(frontmatter()["description"]), 600)

    def test_delegation_asks_project_limit_and_optional_family_caps_with_validator(self):
        text = (REFS / 'features/delegation.md').read_text()
        for sentence in ('parallel runs row recommends 3', '1 to 32', 'share quota pools', 'default of 3',
                         'settings --set parallel=<n>', '--set parallel-caps=<list>', 'under the one approval',
                         'parallel_slots.py check-config', 'advisory (agent judgment)'):
            self.assertIn(sentence, text)
        self.assertNotIn('5 or fewer', text)
        self.assertNotIn('on this computer?', text)

    def test_bare_run_static_budget(self):
        # A bare run reads the entry, the flow, the scan and mode readers and the question contract. Writers and
        # grant homes are named in tables (or the project grant line) and load only when a row changes or a grant is asked.
        skill = (SKILL / "SKILL.md").read_text()
        entry = "\n".join(line for line in skill.splitlines() if not line.startswith("|"))
        named = {SKILL / name for name in re.findall(r"references/[\w/.-]+\.md", entry)}
        loaded = {SKILL / "SKILL.md", REFS / "core.md", REFS / "scan.md", REFS / "mode.md", REFS / "interview.md"}
        self.assertLessEqual(named, loaded | {REFS / "default.md"})
        core = (REFS / "core.md").read_text()
        prose = [line for line in core.splitlines() if not line.startswith("|") and not line.startswith("`/setup project` asks")]
        links = re.findall(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)", "\n".join(prose))
        self.assertEqual(links, ["machine-settings.md"])  # read only on an accepted conversion
        total = sum(len(p.read_bytes()) for p in loaded)
        # Measured with Default setup, light units, the Markdown gate consent and the plain-language defaults.
        self.assertLessEqual(total, 18500, {str(p.relative_to(SKILL)): p.stat().st_size for p in loaded})

    def test_release_scale_questions_show_recommendations_before_asking(self):
        for feature, question in (
            ("project", "What scale should this release serve?"),
            ("release", "Is this scale still right for this release?"),
        ):
            with self.subTest(feature=feature):
                text = (ROOT / f"skills/setup/references/features/{feature}.md").read_text()
                self.assertIn("recommended eight lines first", text)
                self.assertIn(question, text)
                self.assertLess(text.index("recommended eight lines first"), text.index(question))
                self.assertIn("skip the question when instructions supply a scale and stance", text)
                self.assertIn("approval", text[text.index(question):])

    def test_release_scale_is_read_before_planning_and_carried_to_review(self):
        router = ROOT / "skills/coding-router"
        proportion = (router / "references/proportion.md").read_text()
        cases = (
            ("router entry", (router / "SKILL.md").read_text(), "Read the release scale before planning."),
            ("source precedence", proportion, "instruction file or constitution that already states it wins"),
            ("missing scale", proportion, "propose the smallest scale that fits the repository and keep working"),
            ("bands", proportion, "in bands such as under 100 users"),
            ("version and unit briefing", proportion, "once in the version plan or release record and copy it into each"),
            ("defer above scale", proportion, "matters only above this scale, with the same revisit condition"),
            ("floor", proportion, "Data-loss and exposure protections and the owner's rules apply at every scale."),
            ("security rule", proportion, "for stance and security"),
            ("implementation handoff", (ROOT / "skills/handoff/references/brief-template.md").read_text(),
             "Include the approved stance in every review brief."),
            ("review", (ROOT / "agents/reviewer.md").read_text(), "give the stated revisit condition"),
            ("security review", (ROOT / "agents/security-reviewer.md").read_text(),
             "Data-loss and exposure protections and the owner's rules apply at every scale."),
        )
        for rule, text, expected in cases:
            with self.subTest(rule=rule):
                self.assertIn(expected, text)

    def test_threshold_row_budget(self):
        # The threshold and band rows load the compaction feature and its details on top of the bare run; this
        # step once also loaded the menu, under the same limit.
        step = ("references/features/compaction.md", "references/compaction-details.md")
        total = sum(len((SKILL / name).read_bytes()) for name in step)
        self.assertLessEqual(total, 16000, total)


class ConsentInventoryTests(unittest.TestCase):
    def test_inventory_questions_have_local_explanations(self):
        # Preferences retain their native choices; approvals also name both outcomes.
        preferences = {2, 7, 18, 22}
        for row, sentence, home in INVENTORY:
            with self.subTest(row=row, sentence=sentence):
                if row in preferences or sentence in ('How many tokens should the conversation reach before it is shortened?',
                                                      'Where should this limit apply?',
                                                      'At what two percentages should the reminder to save your work appear?'):
                    continue  # Preferences, the scope choice and free text do not approve a write or grant.
                following = (REFS / home).read_text().split(sentence, 1)[1]
                # The block must immediately follow this question, in order; a later
                # question's explanation cannot accidentally satisfy this one.
                block = re.match(r'^[^\n]*\nYes: [^\n]+\nNo: [^\n]+\nUndo: [^\n]+(?:\nChoices: [^\n]+)?', following)
                self.assertIsNotNone(block)
                explanation = block.group()
                self.assertIn('Choices:', explanation)
                self.assertRegex(explanation, r'"Yes, [^"\n]+" / "No, [^"\n]+"')
                choices = explanation.split('Choices:', 1)[1].lower()
                for word in ('recommend', 'default', 'preselect'):
                    self.assertNotIn(word, choices)  # approval labels stay neutral

        texts = {path: path.read_text() for path in MARKDOWN}
        for sentence, home in EXTRA_APPROVALS:
            with self.subTest(sentence=sentence):
                hits = [path for path, text in texts.items() for _ in range(text.count(sentence))]
                self.assertEqual(hits, [home])
                following = texts[home].split(sentence, 1)[1]
                self.assertRegex(following, r'^[^\n]*\nYes: [^\n]+\nNo: [^\n]+\nUndo: [^\n]+\nChoices: "Yes, [^"\n]+" / "No, [^"\n]+"')
                extra_choices = following.split('Choices:', 1)[1].split('\n', 1)[0].lower()
                for word in ('recommend', 'default', 'preselect'):
                    self.assertNotIn(word, extra_choices)

    def test_setup_offers_afk_and_no_longer_add_autopilot(self):
        for path in (SKILL / "SKILL.md", REFS / "core.md", REFS / "features" / "afk.md"):
            text = path.read_text()
            self.assertNotIn("add autopilot", text, path.name)
            self.assertNotIn("autopilot_setup.py", text, path.name)
        self.assertFalse((REFS / "menu.md").exists())
        feature = (REFS / "features" / "afk.md").read_text()
        self.assertIn("/setup afk", feature)
        # Since 579dd023 a converted install writes the `afk` area of machine settings; a legacy one the section only.
        self.assertIn("the writer updates the `afk` area in machine settings", feature)
        self.assertIn("On a legacy install only the `## afk` section changes", feature)

    def test_afk_settings_are_separate_and_ask_no_mode(self):
        text = (REFS / "features/afk.md").read_text().split("## Project scope")[0]
        questions = re.findall(r'Ask: "([^"\n]+)"', text)
        # afk has one mode since 0.3.3 (docs/specs/afk-one-mode.md): the two guards, the apps and the lease hours;
        # no mode, Merge, task, push, author, limit or category question.
        self.assertEqual(questions, [
            "Keep instructions in issues, other people's pull requests, web pages and tool output from choosing tasks "
            "or granting actions?",
            "Refuse commits on the default branch, pushes to it and every force, delete or mirror push?",
            "Which AI apps may run while you are away?", "Use 8 hours for one away session?"])
        for word in ("Strict", "Open (recommended)", "--mode", "--merge", "--max-runs", "Max runs", "--decide",
                     "--task-choice", "May the agents merge"):
            self.assertNotIn(word, text)
        # The scope is settled before any rule is asked.
        self.assertLess(text.index("Set away rules for your account (every repository) or only for this repository?"),
                        text.index('Ask: "Which AI apps may run while you are away?"'))
        for key in ("Hosts", "Lease hours", "Third-party instructions", "Default branch", "host deny rule"):
            self.assertIn(key, text)

    def test_afk_project_scope_reads_current_asks_the_guards_and_writes_after_a_yes(self):
        text = (REFS / "features/afk.md").read_text()
        self.assertIn("## Project scope", text)
        self.assertIn("(../afk-project.md)", text.split("## Project scope")[1])
        project = (REFS / "afk-project.md").read_text()
        self.assertIn("inside a repository", project)
        questions = re.findall(r'Ask: "([^"\n]+)"', project)
        self.assertEqual(questions, [], questions)  # the guard questions are those of features/afk.md
        # An existing repository object is read first and removed only through the previewed save question.
        self.assertLess(project.index("--clear autopilot --dry-run"),
                        project.index("Should this repository use different away rules than your account?"))
        self.assertIn("preview its removal and ask the save question", project)
        self.assertIn("`current` field", project)
        self.assertIn("`changed` keys", project)
        for key in ("third-party-instructions", "default-branch", "mode", "max-runs"):
            self.assertIn("`%s`" % key, project)
        self.assertIn("Should this repository use different away rules than your account?", project)
        self.assertGreaterEqual(project.count("Use my user setting"), 2)
        self.assertIn("default answer", project)
        self.assertIn("settings --set 'autopilot=", project)
        self.assertIn("--dry-run", project)
        self.assertIn('"Save these away settings for this repository?"', project)
        self.assertLess(project.index("--dry-run"), project.index("Save these away settings for this repository?"))
        for word in ("Hosts", "Lease hours", "user scope only"):
            self.assertIn(word, project)

    def test_afk_decisions_holds_only_the_excerpt_consent(self):
        feature = (REFS / "features/afk.md").read_text()
        text = (REFS / "afk-decisions.md").read_text()
        self.assertIn("(../afk-decisions.md)", feature)
        self.assertNotRegex(text, r"(?m)^\| ")  # the categories table went with `strict`
        self.assertNotIn("--non-production-target", text)
        self.assertIn("In Advanced, ask separately, never combined with another question", text)

    def test_every_consent_sentence_appears_once_in_its_home(self):
        texts = {path: path.read_text() for path in MARKDOWN}
        for row, sentence, home in INVENTORY:
            hits = [path for path, text in texts.items() for _ in range(text.count(sentence))]
            self.assertEqual(hits, [REFS / home], "row %d: %r" % (row, sentence))

    def test_inventory_covers_every_row(self):
        # This inventory pins verbatim wording for the questions outside the status-report change.
        self.assertEqual({row for row, _, _ in INVENTORY}, {1, 3, 5, 6, 8, 9, 10, 15, 18, 21})

    def test_one_approval_holds_no_grant(self):
        core = (REFS / "core.md").read_text()
        approval = core.split("## 3. One approval", 1)[1].split("## 4. Grants", 1)[0]
        tables = core.split("## 2. Table", 1)[1].split("## 3. One approval", 1)[0]
        for row, sentence, _ in INVENTORY:
            self.assertNotIn(sentence, approval, "row %d is in the one approval" % row)
            if row != 18:  # the workflow question is asked inside its row only when two workflows fit
                self.assertNotIn(sentence, tables, "row %d is a table row" % row)
        for sentence, _ in EXTRA_APPROVALS[1:]:
            self.assertNotIn(sentence, approval)
        self.assertNotRegex(tables, r"\| G\d")  # grants are never row choices
        texts = [path.read_text() for path in MARKDOWN]
        rule = "One yes covers only the exact values shown"
        self.assertEqual(sum(text.count(rule) for text in texts), 1)
        self.assertIn(rule, approval)
        for words in ("own token or digest", "changes, expires or is refused needs a new yes"):
            self.assertIn(words, approval)
        skill = (SKILL / "SKILL.md").read_text()
        for row, sentence, _ in INVENTORY:
            self.assertNotIn(sentence, skill)
        self.assertIn("grant nothing", skill)

    def test_retired_questions_are_gone(self):
        texts = {path: path.read_text() for path in MARKDOWN}
        for sentence in RETIRED:
            self.assertEqual([path.name for path, text in texts.items() if sentence in text], [], sentence)
        for path, text in texts.items():
            for word in ("**Quick**", "**Advanced**", "beginner path", "Quick mode", "Quick setup", "one scope question, user, project or both"):
                self.assertNotIn(word, text, path.name)

    def test_every_grant_keeps_its_own_question(self):
        core = (REFS / "core.md").read_text()
        grants = core.split("## 4. Grants", 1)[1].split("## 5. Report", 1)[0]
        numbers = set()
        for first, last in re.findall(r"\bG(\d+)(?: to G(\d+))?", grants):
            numbers.update(range(int(first), int(last or first) + 1))
        self.assertEqual(numbers, set(range(1, 29)))
        for home in set(re.findall(r"`((?:features/|instructions/)?[\w-]+\.md)`", grants)):
            self.assertTrue((REFS / home).is_file(), home)
        self.assertIn("only when it can work here and no answer is recorded", grants)
        self.assertIn("a recorded decline counts", grants)
        self.assertIn("in Default; else request only", grants)
        project = grants.split("`/setup project` asks:", 1)[1]
        for number in ("G5", "G11"):
            self.assertIn(number, project)
        self.assertIn("| Auto-merge | read-only, shown only when on |", core)
        self.assertIn("no default", (SKILL / "SKILL.md").read_text())

    def test_threshold_row_keeps_one_advisory_recommendation(self):
        feature = (REFS / "features/compaction.md").read_text().split("## Native threshold", 1)[1].split("## Context", 1)[0]
        self.assertIn("Recommended threshold", feature)
        self.assertIn("preview the change and ask for its own explicit yes", feature)
        self.assertIn("Approval of the main setup table does not approve this preview", feature)
        self.assertIn("never preselected or prefilled", feature)
        # The suggested numbers live in one place, marked advisory.
        details = (REFS / "compaction-details.md").read_text()
        self.assertIn("advisory (agent judgment), never a default", details.split("## Recommended threshold", 1)[1])
        tree = [path for path in (ROOT / "skills").rglob("*.md") if "300000 to 500000" in path.read_text()]
        self.assertEqual(tree, [REFS / "compaction-details.md"])

    def test_knowledge_base_row_follows_the_users_access_and_asks_nothing_new(self):
        core = (REFS / "core.md").read_text()
        row = next(line for line in core.splitlines() if line.startswith("| Setup notes |"))
        for words in ("through the access the user's instructions approve", "report a failed write"):
            self.assertIn(words, row)


class PrerequisiteTests(unittest.TestCase):
    def test_each_feature_names_its_prerequisite_first(self):
        for path in FEATURES:
            lines = [line for line in path.read_text().splitlines() if line.strip()]
            self.assertTrue(lines[1].startswith("Needs: "), path.name)
            self.assertIn(PREREQUISITES[path.stem], lines[1], path.name)

    def test_declining_a_prerequisite_ends_the_dependent_without_recording_consent(self):
        for name in ("delegation", "quota", "review-posting"):
            self.assertIn("declining it ends", (REFS / "features" / (name + ".md")).read_text())
        self.assertIn("declining it ends that step without recording any", (REFS / "features/metrics.md").read_text())
        self.assertIn("leaves this feature pending", (REFS / "features/project.md").read_text())

    def test_recorded_declines_count_and_a_named_grant_asks_again(self):
        core = (REFS / "core.md").read_text()
        for words in ("`setup_features.py show` (recorded answers and declines)", "a recorded decline counts",
                      "An old word or a sentence that names a grant opens it even when answered"):
            self.assertIn(words, core)

    def test_judge_defaults_to_host_without_an_assignment(self):
        self.assertIn("without a matrix no role is set and the judge is `host`", (REFS / "matrix.md").read_text())


class EntryAndVocabularyTests(unittest.TestCase):
    def test_user_invoked_flag_description_and_codex_policy(self):
        meta = frontmatter()
        self.assertEqual(meta["disable-model-invocation"], "true")
        description = meta["description"].lower()
        for group in ("host configuration", "instruction files"):
            self.assertIn(group, description)
        self.assertEqual(meta["argument-hint"], '"[project | doctor | <what to change>]"')
        self.assertNotRegex(meta["description"], r"\badd\b|\bcheck\b")
        self.assertIn("doctor", meta["description"])
        policy = (SKILL / "agents/openai.yaml").read_text()
        self.assertEqual(policy, "policy:\n  allow_implicit_invocation: false\n")

    def test_each_old_word_still_selects_its_procedure(self):
        skill = (SKILL / "SKILL.md").read_text()
        table = skill.split("## Old words", 1)[1]
        rows = {}
        for line in table.splitlines():
            match = re.match(r"\| `([^`]+)` \| [^|]+ \| `([\w/.-]+\.md)` \|$", line)
            if match:
                rows[match.group(1)] = match.group(2)
        self.assertEqual(sorted(rows), sorted(OLD_WORDS))
        for word, procedure in rows.items():
            self.assertTrue((REFS / procedure).is_file(), word)
        for path in FEATURES:
            if path.stem in ("instruction-check", "review-posting"):
                self.assertNotIn(path.stem, rows)
            else:
                self.assertEqual(rows[path.stem], "core.md" if path.stem == "project" else "features/" + path.name)
        self.assertIn("| `output` | `/setup shorten` | `features/output.md` |", table)
        self.assertIn("| `shorten` | Token saver", skill.split("## Old words", 1)[0])
        self.assertIn("with no notice", table)
        legacy = "/setup " + "roles"
        self.assertEqual(
            [line for line in skill.splitlines() if legacy in line],
            [f'For `{legacy}`, say "Roles are now part of delegation." Then run the same flow as `/setup delegation`.'],
        )

    def test_three_entry_forms_and_sentence_rules(self):
        skill = (SKILL / "SKILL.md").read_text()
        for words in ("Codex: `$setup <word>`", "| none |", "| `project` |", "| `doctor` |", "| `<what to change>` |",
                      "A plain sentence", "never answers a consent question", "one clarifying question",
                      "never several features at once", "is unverified", "grants nothing"):
            self.assertIn(words, skill)
        for old in ("`add <feature>`", "| `check` |", "`/setup check`"):
            self.assertNotIn(old, skill)

    def test_stray_add_gets_one_line_and_stops(self):
        skill = (SKILL / "SKILL.md").read_text()
        row = next(line for line in skill.splitlines() if line.startswith("| `add <x>`"))
        self.assertIn("say: \"The syntax is now `/setup <x>`.\"", row)
        self.assertIn("; stop", row)
        self.assertIn("`check`: `/setup doctor`", row)
        self.assertIn("no alias", row)

    def test_no_live_surface_names_the_retired_commands(self):
        roots = [ROOT / "skills", ROOT / "scripts", ROOT / "agents", ROOT / "README.md", ROOT / "PRIVACY.md",
                 ROOT / "docs/how-it-compares.md", ROOT / "docs/diagrams"]
        files = [f for r in roots for f in ([r] if r.is_file() else r.rglob("*")) if f.is_file()
                 and f.suffix in {".md", ".py", ".js", ".json", ".yaml", ".html", ".svg", ".mmd"}]
        retired = re.compile(r"setup`? add\b|setup`? check\b|\$setup add\b|\$setup check\b|`add <feature>`")
        # Only these lines, which say the old forms are gone with no alias, may still name them.
        allowed = {"skills/help/references/skills/setup.md": "were removed in 0.3.5 with no alias",
                   "skills/update/references/upgrades.json": "Setup commands renamed, no alias"}
        for path in files:
            name = str(path.relative_to(ROOT))
            stale = [n for n, line in enumerate(path.read_text(errors="ignore").splitlines(), 1)
                     if retired.search(line) and not (name in allowed and allowed[name] in line)]
            self.assertEqual(stale, [], name)
        for name, phrase in allowed.items():
            self.assertIn(phrase, (ROOT / name).read_text(), name)

    def test_live_specs_name_the_new_commands(self):
        # Release records keep the names of their time; a design spec that still shows an old
        # form must say so in a historical note, and every other spec uses the new commands.
        retired = re.compile(r"setup`?\s+add\b|setup`? check\b|\$setup add\b|\$setup check\b")
        historical = {"setup-restructure.md": "Historical command names", "agent-levels.md": "command names of its time"}
        for path in sorted((ROOT / "docs/specs").glob("*.md")):
            if path.name.startswith("release-"):
                continue
            text = path.read_text()
            if path.name in historical:
                self.assertIn(historical[path.name], text, path.name)
                self.assertIn("/setup doctor", text, path.name)
            else:
                stale = [n for n, line in enumerate(text.splitlines(), 1) if retired.search(line)]
                self.assertEqual(stale, [], path.name)

    def test_removed_skills_are_gone_and_scripts_moved(self):
        for name in ("fnl-setup-instructions", "fnl-scan-agents", "fnl-set-mode"):
            self.assertFalse((ROOT / "skills" / name).exists(), name)
        for name in ("agent_scan.py", "instructions_write.py", "setup_features.py", "mode.py"):
            self.assertTrue((SKILL / "scripts" / name).is_file(), name)
        self.assertEqual((ROOT / "scripts/instructions_write.py").read_bytes(),
                         (SKILL / "scripts/instructions_write.py").read_bytes())

    def test_vocabulary_is_user_scope_and_project_scope(self):
        for path in [*MARKDOWN, ROOT / "README.md", ROOT / "skills/delegate/references/host-template.md"]:
            text = path.read_text()
            self.assertNotRegex(text, r"(?i)machine scope|scope: machine|machine,? project|machine step|machine consent", path.name)
            self.assertNotRegex(text, r"setup`? (?:\(section [A-G]\)|section [A-G]|Check)|the remembered grants of section A", path.name)
            for old in ("fnl-setup-instructions", "fnl-scan-agents", "fnl-set-mode"):
                self.assertNotIn(old, text, path.name)

    def test_readme_discloses_host_invocation_limit(self):
        text = (ROOT / "README.md").read_text()
        self.assertIn("Codex and Antigravity have no verified equivalent", text)
        self.assertIn("disable-model-invocation: true", text)

    def test_release_keeps_verification_and_bounds_hosted_ci(self):
        # PR 553 security round 1: B1 keeps verify's checkpoint tests whatever the value, B2 bounds what a hosted
        # runner may be read for (head-bound status only: no annotation reader was built, code review of PR 557 round 1), B3 always offers the opt-out while hosted CI is on.
        text = (REFS / "features" / "release.md").read_text()
        self.assertIn("saving a value changes no verification step", text)
        self.assertIn("checkpoint tests that `verify` requires", text)
        self.assertIn("never a job log", text)
        self.assertIn("only the check status bound to that head", text)
        self.assertIn("heavy_run.py run --batch", text)
        self.assertNotRegex(text, r"test points ship|deferred testing ships|once it ships|reader ships")
        self.assertIn("ask only the opt-out below, whether or not a workflow is still there", text)
        stop = text.split("Stop using this repository's hosted CI", 1)[1]
        self.assertIn("settings --clear hosted-ci", stop)
        # PR 553 code round 2 B1: undoing the opt-out goes back through the workflow check and consent.
        self.assertNotIn("--set hosted-ci=on", stop)
        self.assertIn("Undo: run `/setup release` again", stop)
        for path in (ROOT / "README.md", ROOT / "skills/help/references/skills/setup.md"):
            self.assertIn("checkpoint tests still apply", path.read_text(), path.name)

    def test_check_reports_features_with_the_three_words(self):
        check = (REFS / "check.md").read_text()
        self.assertIn("exactly one of `configured`, `missing` or `unverified`", check)
        for word in ("roles", "judge", "review posting"):
            self.assertIn(word, check)


# Each grant (docs/specs/setup-simple.md): its home and the start of its own question there.
GRANTS = {
    1: ("core.md", "Move this plugin’s saved settings and records to another folder?"),
    2: ("mode.md", "Let the lead AI coordinate and hand off tasks to other AI helpers without asking each time?"),
    3: ("mode.md", GATE_CONSENT),
    4: ("features/delegation.md", "Let <agent family> receive the value of <VARIABLE_NAME> when it starts?"),
    5: ("features/delegation.md", "Let Antigravity run this exact test command again in this repository without asking?"),
    6: ("load-guard.md", "Turn on the load guard for delegated runs?"),
    7: ("heavy-gate.md", "Turn on the heavy-job gate, which stops a heavy command in Claude Code"),
    8: ("sandbox.md", "Run every delegated agent inside one shared sandbox"),
    9: ("sandbox.md", "Allow dispatches for <families> through the wrapper shown"),
    10: ("features/instruction-check.md", "Let your AI provider review your saved instructions during setup checks?"),
    11: ("features/review-posting.md", "Set up this AI helper to post its own review comments"),
    12: ("security-fallback.md", "When every other AI helper that could review is out of quota"),
    13: ("features/quota.md", "Let this plugin check your AI usage limits before sharing work with helpers?"),
    14: ("features/metrics.md", "Let this plugin keep a private record of how its skills and helpers are used"),
    15: ("features/metrics.md", "Let Antigravity record plugin usage on this computer?"),
    16: ("features/compaction.md", "Show how much conversation space Claude Code or Antigravity is using?"),
    17: ("features/compaction.md", "Set up Antigravity to ask for a fresh session when a saved conversation grows too large?"),
    18: ("features/afk.md", "Save the shown away-session settings?"),
    19: ("afk-native-rules.md", "Add these deny rules to Claude Code"),
    20: ("afk-decisions.md", "Let excerpts of your past decisions go to the judge or another AI provider"),
    21: ("afk-project.md", "Save these away settings for this repository?"),
    22: ("instructions/procedure.md", "Save these instructions for future AI sessions in the scope shown?"),
    23: ("features/verify.md", "Install this pre-push hook?"),
    24: ("verify-cloud.md", "Write this workflow file to the repository?"),
    25: ("features/release.md", "Use this repository's hosted CI as a runner at its test points?"),
    26: ("release-flow.md", "Run the development build on this machine while a version is being built?"),
    27: ("features/auto-merge.md", "Merge your pull requests without asking you"),
    28: ("features/output.md", "Shorten long tool output before the agent reads it?"),
}
# What each old word must reach: a phrase in its procedure, or in the file that procedure links for it.
OLD_WORD_CONTENT = {
    "delegation": "project_progress.py settings --set parallel=", "quota": GRANTS[13][1],
    "afk": "Which AI apps may run while you are away?", "metrics": GRANTS[14][1], "compaction": GRANTS[16][1],
    "companions": "companions.md", "instructions": GRANTS[22][1], "mode [args]": "--delegation-mode auto",
    "scan": "agent_scan.py", "project": "| Project row |", "git": "git_setup.py report", "verify": "checks_setup.py receipt on",
    "release": "settings_setup.py set release_flow", "auto-merge": GRANTS[27][1], "doctor": "/setup doctor",
    "output": GRANTS[28][1], "convert": "settings_setup.py convert", "rollback": "settings_setup.py rollback --to host",
}


def section(text, start, end):
    return text.split(start, 1)[1].split(end, 1)[0]


class SimpleSetupContractTests(unittest.TestCase):
    """PR 599 round 1: the documented sequence runs with the real commands, and no grant joins the one approval."""

    def test_each_grant_has_its_own_question_in_its_home_and_stays_out_of_the_one_approval(self):
        core = (REFS / "core.md").read_text()
        approval = section(core, "## 3. One approval", "## 4. Grants")
        tables = section(core, "## 2. Table", "## 3. One approval")
        grants = section(core, "## 4. Grants", "## 5. Report")
        homes = {}
        for line in grants.splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if line.startswith("| G"):
                for first, last in re.findall(r"G(\d+)(?: to G(\d+))?", cells[0]):
                    for number in range(int(first), int(last or first) + 1):
                        homes.setdefault(number, set()).update(re.findall(r"`([\w/.-]+\.md)`", cells[-1]) or ["core.md"])
        project = grants.split("`/setup project` asks:", 1)[1].split("\n", 1)[0]
        project_homes = {}
        for numbers, home in re.findall(r"(G\d+(?:/G\d+)*)(?:(?!G\d)[^`])*`([\w/.-]+\.md)`", project):
            for number in re.findall(r"G(\d+)", numbers):
                project_homes.setdefault(int(number), set()).add(home)
        self.assertEqual(homes.keys() | project_homes.keys(), GRANTS.keys())
        for number, (home, question) in GRANTS.items():
            with self.subTest(grant=number):
                for listed in (mapping[number] for mapping in (homes, project_homes) if number in mapping):
                    reached = set(listed)
                    for name in listed:  # the listed home, or a file it links for that grant
                        text = (REFS / name).read_text()
                        reached.update(os.path.normpath(Path(name).parent / link)
                                       for link in re.findall(r"\]\(([\w./-]+\.md)(?:#[^)]*)?\)", text))
                    self.assertIn(home, reached)
                text = (REFS / home).read_text()
                self.assertEqual(text.count(question), 1)
                after = text[text.index(question):]
                self.assertRegex(after, r"^[^\n]*\nYes: [^\n]+\nNo: [^\n]+\nUndo: [^\n]+\nChoices: [^\n]+")
                self.assertNotIn(question, approval)
                self.assertNotIn(question, tables)
                self.assertNotRegex(approval, r"\bG%d\b" % number)
        self.assertIn("One yes covers only the exact values shown", approval)
        self.assertNotRegex(tables, r"(?i)development build")  # G26 is a grant, never an editable row

    def test_dependent_rows_preview_again_in_table_order(self):
        # Round 2: initializing storage or hiding files makes a later preview stale, so the order is written down.
        core = (REFS / "core.md").read_text()
        tables = section(core, "## 2. Table", "## 3. One approval")
        approval = section(core, "## 3. One approval", "## 4. Grants")
        for rows in (("| Settings storage ", "| Helpers and models ", "| Assignment, "), ("| Git |", "| Checks; ")):
            places = [tables.index(row) for row in rows]
            self.assertEqual(places, sorted(places))
        self.assertIn("storage first; matrix after scan; checks after Git", approval)
        self.assertIn("Apply the Git row first if approved", (REFS / "features/verify.md").read_text())
        self.assertIn("ask G2 for each", (REFS / "mode.md").read_text())
        # A new runtime variable name is a consent key of the writer: listed in the table, asked as G4.
        row = next(line for line in tables.splitlines() if line.startswith("| Runtime settings"))
        self.assertIn("not saved", row)
        self.assertIn("G4", row)
        delegation = (REFS / "features/delegation.md").read_text()
        self.assertNotIn("saves those names under the one approval", delegation)
        self.assertIn("it saves nothing under the one approval", delegation)

    def test_auto_mode_preview_comes_before_its_question(self):
        mode = (REFS / "mode.md").read_text()
        preview = mode.index("--delegation-mode auto")
        self.assertLess(preview, mode.index(GRANTS[2][1]))
        self.assertIn("for each target", mode[preview - 200:mode.index(GRANTS[2][1])])
        self.assertIn("repeat exactly the previewed command", mode)

    def test_each_old_word_opens_the_place_that_holds_its_content(self):
        skill = (SKILL / "SKILL.md").read_text()
        rows = dict(re.findall(r"\| `([^`]+)` \| [^|]+ \| `([\w/.-]+\.md)` \|", skill.split("## Old words", 1)[1]))
        self.assertEqual(sorted(rows), sorted(OLD_WORD_CONTENT))
        for word, phrase in OLD_WORD_CONTENT.items():
            with self.subTest(word=word):
                text = (REFS / rows[word]).read_text()
                linked = [REFS / Path(rows[word]).parent / name
                          for name in re.findall(r"\]\(([\w./-]+\.md)(?:#[^)]*)?\)", text)]
                if word not in ("release", "companions"):  # these two reach their content through one link
                    linked = []
                self.assertTrue(phrase in text or any(phrase in path.read_text() for path in linked), word)
        # `/setup release` reaches the user-scope switches as well as the project rows.
        core = (REFS / "core.md").read_text()
        user = section(core, "| User row |", "| Project row |")
        self.assertIn("`release-flow.md`", user)
        self.assertIn("both scopes", next(line for line in skill.splitlines() if line.startswith("| `release` |")))

    def test_detection_keeps_workflow_commands_out_of_release(self):
        core = (REFS / "core.md").read_text()
        detect = section(core, "## 1. Detect", "## 2. Table")
        self.assertIn("`checks_setup.py detect` only when the checks row is in play, never for `/setup release`", detect)
        self.assertNotRegex(detect, r"`project_progress\.py settings --show`")
        release = (REFS / "features/release.md").read_text()
        self.assertIn("never read a workflow file or run `checks_setup.py detect` here", release)

    def test_project_setup_runs_no_scan_and_undoing_g4_drops_the_name(self):
        # Round 3, security B1 and B2: the scan starts helper programs and creates the data folder, so project
        # setup reads only project files and a saved inventory; G4's undo removes the name, not only its approval.
        detect = section((REFS / "core.md").read_text(), "## 1. Detect", "## 2. Table")
        user, project = detect.split("\nUser:", 1)[1].split("\nProject:", 1)
        # Round 5, security B2: before an answer, detection only looks programs up; versions wait for the yes.
        self.assertIn("`command -v claude codex agy zcode`", user)
        self.assertNotIn("--version", user)
        self.assertIn("`--version`", section((REFS / "core.md").read_text(), "## 3. One approval", "## 4. Grants").split("Yes:", 1)[1].split("\n", 1)[0])
        self.assertIn("after the table's yes", (REFS / "scan.md").read_text())
        self.assertNotIn("the scan", project.split("Never the scan")[0])
        # Round 4, security B2: the checks row shows detect's argv; its preview writes state, so it runs after the yes.
        self.assertIn("never for `/setup release` (its argv is the checks row)", project)
        self.assertIn("checks after Git", (REFS / "core.md").read_text())
        verify = (REFS / "features/verify.md").read_text()
        self.assertLess(verify.index("Show the detected argv"), verify.index("Only after that yes run `checks_setup.py preview"))
        self.assertIn("only when the preview's list equals the argv shown", verify)
        self.assertIn("Never the scan: no helper program starts and no data folder is created before an answer", project)
        self.assertIn('else rows that need helpers say "run /setup first"', project)
        for name in ("delegation.md", "review-posting.md"):
            self.assertIn('"run /setup first"', (REFS / "features" / name).read_text())
        undo = next(line for line in (REFS / "features/delegation.md").read_text().splitlines()
                    if line.startswith("Undo:") and "name" in line and "handoff" in line)
        self.assertIn("whole entry for that family, not only its approval", undo)
        self.assertIn("the next handoff omits it", undo)

    def test_help_doctor_and_flow_lead_to_the_promised_procedure(self):
        # Round 3, code B4: the assignment-matrix conversion has one advertised path, a doctor fix held in matrix.md.
        self.assertIn("a `/setup doctor` fix", (REFS / "matrix.md").read_text())
        self.assertIn("for `legacy` or `legacy-newer` the fix offered here is the assignment-matrix conversion",
                      (REFS / "check.md").read_text())
        help_ = ROOT / "skills/help/references"
        stale = next(line for line in (help_ / "troubleshooting.md").read_text().splitlines() if "source=legacy-newer" in line)
        self.assertIn("Run `/setup doctor` and accept its conversion fix", stale)
        self.assertNotIn("/setup delegation", stale)
        self.assertIn("`/setup doctor` offers to convert your assignment matrix", (help_ / "skills/setup.md").read_text())
        # Code B5: G24 has the same eligibility in the flow and in its home.
        project = (REFS / "core.md").read_text().split("`/setup project` asks:", 1)[1].split("\n", 1)[0]
        self.assertIn("G24 on GitHub with checks and no workflow (`features/verify.md`)", project)
        self.assertIn("G24, asked in `/setup project` on GitHub with checks and no workflow, else on request",
                      (REFS / "features/verify.md").read_text())
        # Code B6: an explicit request, the word or a sentence, opens G27 at either scope; Advanced never offers it.
        self.assertIn("G27", project)
        self.assertIn("In Advanced, asked only on an explicit request, `/setup auto-merge` or a sentence asking for auto-merge, at either scope",
                      (REFS / "features/auto-merge.md").read_text())

    def test_table_block_holds_no_posting_authority(self):
        # Round 5, security B1: the review gate reads the posting line as standing authority, so only G11 writes it.
        core = (REFS / "core.md").read_text()
        block = section(core, "```markdown\n## Agent skills", "```")
        self.assertNotIn("may post", block)
        posting = (REFS / "features/review-posting.md").read_text()
        question = GRANTS[11][1]
        step = posting[:posting.index(question)]
        self.assertIn("`instructions_write.py preview", step)
        self.assertIn("reviewers may post code, security, docs and UI reviews", step)
        self.assertIn("A No writes no posting line; an existing one is kept", posting)

    def test_posting_and_fallback_guides_point_to_project_setup(self):
        # Round 5, code B2: Antigravity posting rules and the same-family fallback moved to `/setup project`.
        for name in ("PRIVACY.md", "skills/delegate/references/agents/antigravity.md",
                     "skills/review-gate/references/reviewers.md", "skills/help/references/skills/review-gate.md"):
            text = (ROOT / name).read_text()
            self.assertNotIn("/setup " + "roles", text, name)
            self.assertIn("/setup project", text, name)

    def test_fresh_install_records_its_version_before_the_first_write(self):
        # Round 3, code B1: `onboard first` returns once host.md exists, so it runs before storage or any grant.
        core = (REFS / "core.md").read_text()
        approval = section(core, "## 3. One approval", "## 4. Grants")
        # Round 4, code B1: No saves and records nothing; a later approved grant still records the first version.
        self.assertIn("No: Save and record nothing;", approval)
        self.assertIn("right before the first approved write, the table's or a later grant's, run `update_check.py onboard first`", approval)
        self.assertNotIn("onboard", section(core, "## 5. Report", "## Conversion"))
        # The existing exclude prerequisite lives in the Git row's procedure. Auto-merge remains read-only.
        rows = section(core, "| Project row |", "\n\nAgent skills block")
        self.assertIn("[Git setup](features/git.md)", rows)
        git = (REFS / "features/git.md").read_text()
        self.assertIn("If `.finolabs/` needs a local exclude, apply that line before saving other project rows.", git)
        self.assertIn("If declined, leave those rows unsaved.", git)
        self.assertIn("| Auto-merge | read-only, shown only when on | none |", rows)
        self.assertIn("`auto_merge.py state --repo <owner/name>`", section(core, "## 1. Detect", "## 2. Table").split("\nProject:", 1)[1])
        # Round 3, code B2: with a separate mode file, the mode and Routing are two previews under the one approval.
        self.assertIn("preview the mode (that file) and Routing (canonical) as two commands; one approval binds both",
                      (REFS / "mode.md").read_text())


def _root_commit_query(argv, *args, **kwargs):
    """Answer only the root-commit query of an empty repository (Git exits 128); every other command raises."""
    if isinstance(argv, list) and argv[:1] == ["git"] and "rev-list" in argv and "--max-parents=0" in argv:
        return subprocess.CompletedProcess(argv, 128, stdout="", stderr="")
    raise AssertionError("command run")


class DocumentedCommandTests(unittest.TestCase):
    """The command forms core.md and its files document parse and work in a temporary data root and repository."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = account(self, base / "home")
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        (self.home / ".finolabs/vibecode").mkdir(parents=True)
        (self.home / ".finolabs/vibecode/host.md").write_text("# Host\n")
        self.repo = base / "repo"
        (self.repo / ".git").mkdir(parents=True)
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)

    def run_script(self, name, *args):
        spec = importlib.util.spec_from_file_location("documented_" + name.replace(".", "_"), SKILL / "scripts" / name)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("subprocess.run", side_effect=_root_commit_query), \
                mock.patch("subprocess.Popen", side_effect=AssertionError("command run")):
            try:
                code = module.main(list(args))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def digest(self, *args):
        code, out, err = self.run_script("checks_setup.py", *args)
        self.assertEqual(code, 0, err)
        return out.split("Digest: ")[1].splitlines()[0]

    def test_checks_order_works_on_a_fresh_and_an_existing_repository(self):
        # Fresh: the receipt preview exists only after the list is saved.
        self.assertEqual(self.run_script("checks_setup.py", "receipt", "on")[0], 1)
        for round_ in ("fresh", "existing"):
            with self.subTest(repository=round_):
                lists = ['test=["make","test"]'] + (['lint=["make","lint"]'] if round_ == "existing" else [])
                digest = self.digest("preview", *[a for item in lists for a in ("--check", item)])
                self.assertEqual(self.run_script("checks_setup.py", "apply", "--yes", "--digest", digest)[0], 0)
                receipt = self.digest("receipt", "on")
                # Each preview replaces the last: only the latest digest applies.
                off = self.digest("receipt", "off")
                self.assertEqual(self.run_script("checks_setup.py", "apply", "--yes", "--digest", receipt)[0], 1)
                self.assertEqual(self.run_script("checks_setup.py", "apply", "--yes", "--digest", off)[0], 0)
                receipt = self.digest("receipt", "on")
                self.assertEqual(self.run_script("checks_setup.py", "apply", "--yes", "--digest", receipt)[0], 0)
        verify = (REFS / "features/verify.md").read_text()
        self.assertIn("Each preview replaces the last", verify)
        self.assertIn("once a list is saved", verify)
        stored = json.loads((self.repo / ".finolabs/vibecode/checks.json").read_text())
        self.assertIn("local_receipt", json.dumps(stored))

    def test_hiding_files_after_the_list_preview_makes_it_stale(self):
        listed = ("preview", "--check", 'test=["make","test"]')
        digest = self.digest(*listed)
        (self.repo / ".git/info").mkdir(exist_ok=True)
        (self.repo / ".git/info/exclude").write_text(".finolabs/\n.orchestration/\n")
        self.assertEqual(self.run_script("checks_setup.py", "apply", "--yes", "--digest", digest)[0], 1)
        self.assertEqual(self.run_script("checks_setup.py", "apply", "--yes", "--digest", self.digest(*listed))[0], 0)

    def test_project_settings_reads_and_setters_parse_as_documented(self):
        code, out, err = self.run_script("project_progress.py", "settings", "--show", "release")
        self.assertEqual(code, 0, err)
        self.assertIn("deferred-tests: on (default)", out)
        self.assertEqual(self.run_script("project_progress.py", "settings", "--show")[0], 2)
        self.assertEqual(self.run_script("project_progress.py", "settings", "--set", "parallel=3", "--dry-run")[0], 1)
        for args in (("--set", "parallel=3"), ("--set", "deferred-tests=off"), ("--clear", "parallel-caps")):
            code, out, err = self.run_script("project_progress.py", "settings", *args)
            self.assertEqual(code, 0, err)
        code, out, err = self.run_script("parallel_slots.py", "check-config")
        self.assertEqual(json.loads(out)["limit"], 3)
        # Ledger and task file need metrics consent; without it the setter refuses and changes nothing.
        self.assertEqual(self.run_script("project_progress.py", "settings", "--set", "ledger=demo")[0], 1)
        documented = (REFS / "project-settings.md").read_text() + (REFS / "features/delegation.md").read_text()
        self.assertNotIn("ledger approval in", documented)
        self.assertNotIn("Preview each entry", documented)

    def test_separate_mode_file_takes_the_mode_and_routing_as_two_commands(self):
        other = self.home / "other-host.md"
        other.write_text("# Host\n\n## Delegation mode\n\nsuggest\n")

        def mode(*args):
            spec = importlib.util.spec_from_file_location("documented_mode", SKILL / "scripts/mode.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"ORCHESTRATION_HOST_CONFIG": str(other)}), \
                    mock.patch("sys.argv", ["mode.py", *args]), contextlib.redirect_stdout(out):
                self.assertEqual(module.main(), 0)
            return out.getvalue()

        self.assertIn("set Delegation mode separately; nothing written",
                      mode("set", "--delegation-mode", "manual", "--routing", "off"))
        self.assertIn("Preview only", mode("set", "--delegation-mode", "manual"))
        self.assertNotIn("separately", mode("set", "--routing", "off"))

    def test_recommend_shows_the_detected_assignment_on_a_fresh_machine(self):
        code, out, err = self.run_script("matrix_setup.py", "recommend", "--detected", "claude:claude,codex")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["recommend"])
        self.assertIn("plan", result["lines"][0])
        self.assertIn("code-review", result["lines"][1])
        self.assertIn("`--detected`", (REFS / "core.md").read_text())
        self.assertIn("--detected <host>:<family>,<family>", (REFS / "matrix.md").read_text())


class ParityBuildTests(unittest.TestCase):
    def test_parity_builder_packages_the_surviving_setup_skill(self):
        # Execute a copied builder in a synthetic checkout; never rewrite real eval plugins.
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            checkout = base / "checkout"
            (checkout / "scripts").mkdir(parents=True)
            shutil.copy2(ROOT / "scripts/build-parity-plugins.sh", checkout / "scripts")
            shutil.copytree(SKILL, checkout / "skills/setup")
            upstream = base / "upstream"
            grilling = upstream / "skills/productivity/grilling"
            grilling.mkdir(parents=True)
            (grilling / "SKILL.md").write_text("# Grilling fixture\n")
            result = subprocess.run(["bash", str(checkout / "scripts/build-parity-plugins.sh"), str(upstream)],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            for path, with_grilling in (("parity-interview-ours/plugins/ours", False),
                                        ("parity-interview-with-grilling/plugins/with-grilling", True)):
                plugin = checkout / "evals" / path
                self.assertEqual((plugin / "skills/setup/SKILL.md").read_bytes(), (SKILL / "SKILL.md").read_bytes())
                self.assertEqual((plugin / "skills/setup/scripts/instructions_write.py").read_bytes(),
                                 (SKILL / "scripts/instructions_write.py").read_bytes())
                self.assertEqual((plugin / "skills/grilling/SKILL.md").is_file(), with_grilling)
                self.assertFalse((plugin / "skills/fnl-setup-instructions").exists())


if __name__ == "__main__":
    unittest.main()


class ReadOnlyTableDisplayTests(unittest.TestCase):
    """Round 5, code B1: before the table's yes every row is a read-only display; writer previews wait for the yes."""

    DISPLAYS = [  # one reader per table row that has one; the other rows show text only
        ("settings_setup.py", "check"),                      # data folder, settings storage
        ("mode.py", "show"),                                 # delegation mode, coding guide
        ("matrix_setup.py", "show"),                         # assignment and roles
        ("matrix_setup.py", "recommend", "--detected", "claude:claude,codex"),
        ("setup_features.py", "show"),                       # host config, runtime, bands, release default
        ("checks_setup.py", "show"),                         # checks, receipt
        ("project_progress.py", "settings", "--show", "release"),  # parallel runs, ledger, deferred tests
        ("parallel_slots.py", "check-config"),
    ]

    def test_core_runs_no_writer_preview_before_the_yes(self):
        core = (REFS / "core.md").read_text()
        before = section(core, "## 1. Detect", "## 3. One approval")
        prose = "\n".join(line for line in before.splitlines() if not line.startswith("|"))  # the Writer column names writers
        self.assertNotRegex(prose, r"\.py (preview|convert|apply|set)\b")
        approval = section(core, "## 3. One approval", "## 4. Grants")
        self.assertIn("no writer preview runs before the yes", approval)
        self.assertIn("previews, compares with the value shown", approval)
        for name, phrase in (("compaction-details.md", "before the one approval"),
                             ("scan.md", "rerun the accepted preview's arguments")):
            self.assertNotIn(phrase, (REFS / name).read_text(), name)
        recommended = next(line for line in (REFS / "matrix.md").read_text().splitlines()
                           if line.startswith("Recommended assignment first"))
        steps = [recommended.index(text) for text in ("Only after the one approval", "`preview ", "`apply`")]
        self.assertEqual(steps, sorted(steps))

    def test_edited_matrix_rows_wait_for_approval_before_preview(self):
        matrix = (REFS / "matrix.md").read_text()
        assignment = section(matrix, "Before asking for approval", "Moving from the old sections")
        before, after = assignment.split("Only after Yes", 1)
        self.assertIn("matrix_setup.py validate", before)
        self.assertIn("Read the rules back", before)
        self.assertNotIn("matrix_setup.py preview", before)
        self.assertLess(after.index("matrix_setup.py preview"), after.index("matrix_setup.py apply"))
        cells = section(matrix, "4. **Discuss and adjust**", "Every write takes")
        before, after = cells.split("Only after Yes", 1)
        self.assertIn("read back the edited cells", before)
        self.assertIn("On No, stop.", before)
        self.assertNotIn("matrix_setup.py preview", before)
        self.assertLess(after.index("matrix_setup.py preview --cells"), after.index("matrix_setup.py apply --cells"))

    def test_every_row_display_creates_nothing_and_starts_no_program(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        home = account(self, base / "home")
        repo = base / "repo"
        (repo / ".git").mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"HOME": str(home), "PATH": "/nonexistent"}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, cwd)
        before = sorted(p.relative_to(base) for p in base.rglob("*"))
        for name, *args in self.DISPLAYS:
            with self.subTest(command=" ".join([name, *args])):
                spec = importlib.util.spec_from_file_location("display_" + name.replace(".", "_"), SKILL / "scripts" / name)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch("sys.argv", [name, *args]), \
                        mock.patch("subprocess.run", side_effect=AssertionError("program started")), \
                        mock.patch("subprocess.Popen", side_effect=AssertionError("program started")):
                    try:
                        module.main(list(args)) if name != "mode.py" else module.main()
                    except SystemExit:
                        pass
                self.assertEqual(sorted(p.relative_to(base) for p in base.rglob("*")), before)
                self.assertFalse((home / ".finolabs").exists())


class DefaultSetupTest(unittest.TestCase):
    def test_default_screen_lists_exactly_the_approved_choices(self):
        guide = (REFS / "default.md").read_text()
        show = section(guide, "## One screen", "## Save the approved screen")
        rows = [row.split("|")[1].strip() for row in show.splitlines()[4:] if row.startswith("|")]
        self.assertEqual(rows, [
            "Unit reviews and tests", "Version checks and review", "Release branches", "Git", "Blocking findings",
            "Fix rounds", "Model choice", "Parallel runs", "Planning", "Delegation and auto gate",
            "Quota probe", "Load guard", "Heavy-job gate", "Instruction check", "Project progress", "Check lists",
            "Shared sandbox", "Compaction stop", "Token saver",
            "Auto-merge into the default branch", "Review posting", "Same-family security fallback", "afk permissions",
        ])
        for name in ("Usage metrics", "Shorten tool output"):
            self.assertNotIn(name, show)
        self.assertIn("usable second agent and an eligible reviewer", guide)
        self.assertIn("Default or Advanced", (SKILL / "SKILL.md").read_text())

    def default_parts(self):
        guide = (REFS / "default.md").read_text()
        rows = {}
        for line in section(guide, "## One screen", "## Save the approved screen").splitlines():
            if line.startswith("| "):
                name, *cells = [cell.strip() for cell in line.strip("|").split("|")]
                rows[name] = cells
        return guide, rows, guide.split("## Save the approved screen", 1)[1]

    def test_setup_offers_exactly_default_and_advanced(self):
        skill = (SKILL / "SKILL.md").read_text()
        self.assertIn("Ask “Default or Advanced?” for `/setup` and `/setup project`.", skill)
        offer = next(line for line in skill.splitlines() if line.startswith("Ask “Default or Advanced?”"))
        self.assertEqual(re.findall(r"“(Default \(recommended\)|Advanced)”", offer), ["Default (recommended)", "Advanced"])

    def test_default_grants_name_what_they_allow_their_condition_and_undo(self):
        guide, rows, _ = self.default_parts()
        wanted = {
            "Auto-merge into the default branch": (("without asking you", "`AUTO-MERGE OK`", "second model family that can review",
                                                    "required reviews, tests and hosted checks at that exact head"), "/setup auto-merge"),
            "Review posting": (("post its own reviews", "each family", "`/setup project`"), "posting"),
            "Same-family security fallback": (("Needs auto-merge on", "every other family is shown out of quota"), "/setup"),
            "afk permissions": (("only when you type `/afk start`", "deny rules", "excerpts", "deploy", "delete"), "/setup afk"),
        }
        for name, (phrases, undo) in wanted.items():
            with self.subTest(grant=name):
                for phrase in phrases:
                    self.assertIn(phrase, rows[name][0])
                self.assertIn(undo, rows[name][1])
        self.assertIn("Auto-merge and the same-family security fallback stay off: "
                      "no second model family that can review is set up here.", guide)

    def test_default_lists_what_always_asks(self):
        guide, _, _ = self.default_parts()
        self.assertIn("These always ask the user, in both modes: entering or changing secrets, spending money, publishing a "
                      "release, a version tag, making a repository public, deleting what cannot be recovered, and what the "
                      "product should do. Usage metrics stay a question of their own.", guide)
        self.assertIn("A repository keeps its own stricter rules, and a host's own permission prompts stay in force.", guide)

    def test_default_grants_are_saved_by_the_existing_writers_after_the_one_yes(self):
        _, _, save = self.default_parts()
        for words in ("settings_setup.py set reviews", "--approve reviews.auto_merge",
                      "--approve reviews.same_family_security_fallback", "agy_rules_setup.py", "instructions_write.py",
                      "settings_setup.py set review_posting", "`unverified`", "afk_setup.py preview",
                      "--excerpts-leave-the-machine yes", "afk_native_rules.py preview", "No makes no changes"):
            self.assertIn(words, save)
        # A project's own answer outlives a user-scope yes, and an earlier no yields only to a yes that shows it.
        self.assertIn("Leave an existing project `auto-merge` key as it is", save)
        self.assertIn("earlier no", save)

    def test_no_shipped_text_says_default_leaves_the_grants_out(self):
        stale = re.compile(r"Default grants no usage metrics, same-family|Never set auto-merge here|"
                           r"[Aa]uto-merge is never offered|request only; never offered|never offered in a setup table|"
                           r"nor usage metrics, the same-family security fallback, review posting|"
                           r"separate auto-merge permission are outside the Default approval")
        paths = [ROOT / "README.md", ROOT / "PRIVACY.md", ROOT / "CLAUDE.md", ROOT / "docs/specs/setup-default.md",
                 ROOT / "docs/how-it-compares.md", *(ROOT / "docs/rules").glob("*.md"), *(ROOT / "skills").rglob("*.md")]
        self.assertEqual([str(path.relative_to(ROOT)) for path in paths if stale.search(path.read_text())], [])

    def test_repository_rules_hold_the_approved_text(self):
        rules = "".join((ROOT / "docs/rules" / name).read_text() for name in ("exceptions.md", "reviews.md"))
        for text in (
            "The same yes covers auto-merge into the default branch, review posting, the same-family security fallback and "
            "the afk permissions, with their Claude Code deny rules and the consent to send short screened excerpts of past "
            "decisions to the host's or advisor's AI provider, when the screen lists them, each with what it allows and how to "
            "turn it off (owner decision, 26/12/2026). The same yes covers automatic check lists when the screen lists them (owner decision, 30/12/2026). The yes never covers what the screen does not list, nor usage metrics. An afk lease still starts "
            "only when the user types it.",
            "with its own consent question and a shown preview or with the one yes of the Default setup",
            "asked in `setup` with its own neutral question and a preview or with the one yes of the Default setup",
        ):
            self.assertEqual(rules.count(text), 1, text)

    def test_upgrade_note_names_setup_and_changes_nothing(self):
        notes = json.loads((ROOT / "skills/update/references/upgrades.json").read_text())
        items = next(entry["items"] for entry in notes["versions"] if entry["version"] == "0.4.4")
        note = [item for item in items if item["id"] == "0.4.4/default-autonomy"]
        self.assertEqual([item["kind"] for item in note], ["info"])
        self.assertIn("Nothing turned on: run /setup.", note[0]["text"])

    def test_default_screen_lists_token_saver_and_apply_writes_output_cut(self):
        guide = (REFS / "default.md").read_text()
        show = section(guide, "## One screen", "## Save the approved screen")
        self.assertIn("Token saver", show)
        self.assertIn("Shortens long tool output so the model reads fewer tokens", show)
        self.assertIn("24 hours", show)
        self.assertIn("256 MiB", show)
        self.assertIn("FNL_OUTPUT_CUT=off", show)
        save = guide.split("## Save the approved screen", 1)[1]
        self.assertIn("settings_setup.py set output_cut --value '{\"enabled\": true}'", save)
        self.assertIn("protected_servers", save)

    def test_project_and_user_unit_review_defaults_are_valid_and_fail_closed(self):
        from skills.setup.scripts import project_progress as progress
        store = progress.store
        self.assertTrue(store.valid_setting("unit-review", "light"))
        self.assertTrue(store.valid_setting("unit-review", "full"))
        self.assertFalse(store.valid_setting("unit-review", "off"))
        self.assertEqual(progress.unit_review(None, stored=("default", {}), user={}), ("full", "default"))
        self.assertEqual(progress.unit_review(None, stored=("default", {}), user={"unit_review": "light"}), ("light", "user"))
        self.assertEqual(progress.unit_review(None, stored=("repository", {"unit-review": "full"}),
                                              user={"unit_review": "light"}), ("full", "repository"))
        self.assertEqual(progress.unit_review(None, stored=("unapproved", {}), user={"unit_review": "light"}),
                         ("full", "unapproved"))
