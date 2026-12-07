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

    def test_aliases_load_their_final_target_and_never_call_a_user_only_one_through_the_skill_tool(self):
        # The Skill tool refuses a skill with disable-model-invocation, so an alias of one tells the agent to read it.
        aliases = [p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md") if alias_target(p.parent.name)]
        self.assertTrue({"ask", "brb", "gtg", "session-hygiene"} == set(aliases))
        for name in aliases:
            target = alias_target(name)
            body = (ROOT / "skills" / name / "SKILL.md").read_text().split("---", 2)[2]
            with self.subTest(alias=name):
                self.assertIsNone(alias_target(target), "no two-hop alias chains")
                if user_only(target):
                    self.assertIn(f"Dependency: `{target}`. `{target}` is user-only (`disable-model-invocation: true`), "
                                  "so the Skill tool refuses it: read "
                                  f"`{target}`'s `SKILL.md` in this plugin's skills folder and follow it with the same "
                                  "arguments; never call the Skill tool for it", body)
                    self.assertNotIn("Load and follow it", body)
                else:
                    self.assertIn(f"Dependency: `{target}`. Load and follow it with the same arguments", body)
                    self.assertNotIn("user-only", body)

    def test_agents_match_the_folders(self):
        agents = {p.stem for p in (ROOT / "agents").glob("*.md")}
        self.assertEqual(agents, {"reviewer", "security-reviewer", "navigator"})
        readme = (ROOT / "README.md").read_text()
        ask = (ROOT / "skills/help/references/map.md").read_text()
        display = (ROOT / "agents/openai.yaml").read_text()
        for agent in agents:
            for public_text in (readme, ask, display):
                self.assertIn(agent, public_text)

    def test_afk_is_the_user_only_away_skill_and_autopilot_is_gone(self):
        path = ROOT / "skills/afk/SKILL.md"
        _, frontmatter, body = path.read_text().split("---", 2)
        fields = dict(line.split(": ", 1) for line in frontmatter.strip().splitlines())
        self.assertEqual(fields["name"], path.parent.name)
        self.assertEqual(fields["disable-model-invocation"], "true")
        self.assertEqual(fields["argument-hint"], '"[start [hours]|stop]"')
        self.assertIsNone(alias_target("afk"))
        self.assertIn("scripts/afk.py", body)
        # The old name is dropped, with no alias; brb loads afk.
        for gone in ("autopilot", "fnl-autopilot", "fnl-afk", "fnl-brb"):
            self.assertFalse((ROOT / "skills" / gone / "SKILL.md").exists(), gone)
        self.assertEqual(alias_target("brb"), "afk")

    def test_session_hygiene_is_a_user_only_thin_alias_of_tidy(self):
        main = (ROOT / "skills/tidy/SKILL.md").read_text().split("---", 2)[1]
        self.assertIn("\nname: tidy\n", main)
        self.assertNotIn("disable-model-invocation", main)
        for alias in ("session-hygiene",):
            with self.subTest(alias=alias):
                self.assertTrue(user_only(alias))
                self.assertEqual(alias_target(alias), "tidy")
                body = (ROOT / "skills" / alias / "SKILL.md").read_text().split("---", 2)[2]
                self.assertIn("Dependency: `tidy`. Load and follow it with the same arguments", body)

    def test_gtg_is_a_user_only_thin_alias_of_pause(self):
        main = ROOT / "skills/pause/SKILL.md"
        alias = ROOT / "skills/gtg/SKILL.md"
        fields = {}
        for path in (main, alias):
            _, frontmatter, body = path.read_text().split("---", 2)
            fields[path.parent.name] = dict(line.split(": ", 1) for line in frontmatter.strip().splitlines())
            self.assertEqual(fields[path.parent.name]["name"], path.parent.name)
            self.assertEqual(fields[path.parent.name]["disable-model-invocation"], "true")
        self.assertEqual(fields["pause"]["argument-hint"], fields["gtg"]["argument-hint"])
        self.assertLess(len(main.read_text().splitlines()), 70)
        self.assertIn("Dependency: `pause`", alias.read_text())

    def test_ask_is_a_user_only_thin_alias_of_help(self):
        main = ROOT / "skills/help/SKILL.md"
        alias = ROOT / "skills/ask/SKILL.md"
        fields = {}
        for path in (main, alias):
            _, frontmatter, _ = path.read_text().split("---", 2)
            fields[path.parent.name] = dict(line.split(": ", 1) for line in frontmatter.strip().splitlines())
            self.assertEqual(fields[path.parent.name]["name"], path.parent.name)
            self.assertEqual(fields[path.parent.name]["disable-model-invocation"], "true")
        body = alias.read_text().split("---", 2)[2]
        self.assertIn("Dependency: `help`", body)
        self.assertIn("This alias holds no rules of its own.", body)
        self.assertFalse((alias.parent / "references").exists())
        self.assertIn("answers questions about this plugin", fields["help"]["description"])
        intro = (ROOT / "README.md").read_text().split("## Skills", 1)[0]
        for spelled in ("`ask`", "/ask", "$ask"):
            self.assertNotIn(spelled, intro)

    def test_verification_alias_is_gone_and_checks_is_model_invoked(self):
        self.assertFalse((ROOT / "skills/verification").exists())
        self.assertFalse((ROOT / "skills/fnl-verification").exists())
        main = (ROOT / "skills/checks/SKILL.md").read_text().split("---", 2)[1]
        self.assertIn("name: checks", main)
        self.assertNotIn("disable-model-invocation", main)

    def test_new_alias_and_pause_descriptions_are_valid_yaml_scalars(self):
        # A plain YAML scalar cannot contain ": "; the unquoted descriptions that already ship are older.
        for name in ("afk", "gtg", "pause", "help", "ask"):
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
