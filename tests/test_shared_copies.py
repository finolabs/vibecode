"""Exercise the exact copy groups CI executes after setup relocation."""
import ast
import filecmp
from pathlib import Path
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]


def ci_copy_groups():
    workflow = (ROOT / ".github/workflows/validate.yml").read_text()
    step = workflow.split("- name: Copies of shared skill files match\n", 1)[1].split("      - ", 1)[0]
    source = textwrap.dedent(step.split("python3 - <<'PY'\n", 1)[1].rsplit("          PY", 1)[0])
    tree = ast.parse(source)
    return ast.literal_eval(next(node.value for node in tree.body if isinstance(node, ast.Assign)
                                 and any(isinstance(t, ast.Name) and t.id == "groups" for t in node.targets)))


class SharedCopiesTest(unittest.TestCase):
    def test_every_ci_group_exists_and_matches(self):
        groups = ci_copy_groups()
        self.assertTrue(groups)
        for group in groups:
            self.assertGreaterEqual(len(group), 2)
            for name in group:
                with self.subTest(path=name):
                    self.assertTrue((ROOT / name).is_file(), name)
                    self.assertTrue(filecmp.cmp(ROOT / group[0], ROOT / name, shallow=False), name)

    def test_dark_settings_copy_group_stays_self_contained(self):
        primary = "scripts/settings.py"
        skill_folders = [f"skills/{skill}/scripts" for skill in
                         ("verify", "delegate", "handoff", "review-gate", "setup", "status", "tidy", "update", "coding-router")]
        expected = [primary, *(f"{folder}/settings.py" for folder in skill_folders)]
        self.assertEqual([group for group in ci_copy_groups() if primary in group], [expected])
        for folder in skill_folders:
            for dependency in ("data_root", "git_metadata", "run_env"):
                with self.subTest(folder=folder, dependency=dependency):
                    self.assertTrue((ROOT / folder / f"{dependency}.py").is_file())

    def test_ci_lists_every_surviving_copy_of_shared_scripts(self):
        groups = ci_copy_groups()
        self.assertIn(["scripts/instructions_write.py", "skills/setup/scripts/instructions_write.py"], groups)
        for group in groups:
            source = ROOT / group[0]
            if source.parent != ROOT / "scripts":
                continue
            copies = {str(p.relative_to(ROOT)) for p in (ROOT / "skills").rglob(source.name)}
            if copies:
                with self.subTest(script=source.name):
                    expected = {str(source.relative_to(ROOT)), *copies}
                    self.assertEqual([set(g) for g in groups if str(source.relative_to(ROOT)) in g], [expected])

    def test_machine_settings_writer_is_only_imported_by_setup_commands(self):
        setup_commands = {
            "afk_setup", "agent_processes", "agent_scan", "compact_setup", "compact_stop_setup",
            "heavy_gate_setup", "load_guard_setup", "matrix_setup", "mode", "project_progress",
            "quota_setup", "sandbox_setup", "settings_setup", "setup_features",
        }
        for folder in [ROOT / "scripts", *(ROOT / "skills").glob("*/scripts")]:
            for path in folder.glob("*.py"):
                source = path.read_text()
                if "settings_writer" not in source:
                    continue
                for node in ast.walk(ast.parse(source)):
                    direct = isinstance(node, ast.Import) and any(a.name == "settings_writer" for a in node.names)
                    named = isinstance(node, ast.ImportFrom) and node.module == "settings_writer"
                    if direct or named:
                        with self.subTest(path=path.relative_to(ROOT), line=node.lineno):
                            if path == ROOT / "skills/setup/scripts/checkup.py":
                                self.assertTrue(named)
                                self.assertLessEqual({a.name for a in node.names}, {"BACKUPS", "conversion_backup_name"})
                            else:
                                self.assertIn(path.stem, setup_commands)


if __name__ == "__main__":
    unittest.main()
