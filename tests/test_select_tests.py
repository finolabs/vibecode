"""Test selection from the diff on a synthetic repository."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'select_tests.py'
spec = importlib.util.spec_from_file_location('package_select_tests', SCRIPT)
select_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(select_tests)


class SelectTestsTest(unittest.TestCase):
    def test_repository_inventory_tests_follow_new_and_changed_files(self):
        doc, script = "fixture-new.md", "fixture_new.py"
        cases = {
            f"skills/setup/references/{doc}": "tests.test_token_budget",
            f"scripts/{script}": "tests.test_help_map",
            f"skills/setup/scripts/{script}": "tests.test_help_map",
            f"docs/specs/{doc}": "tests.test_spec_status",
        }
        modules = select_tests.test_modules(ROOT)
        inventory_tests = set(cases.values())
        for path, expected in cases.items():
            with self.subTest(path=path):
                chosen, _ = select_tests.selected(ROOT, [path], modules=modules, index={})
                self.assertEqual(set(chosen) & inventory_tests, {expected})

    def test_all_prints_every_module_even_above_the_report_limit(self):
        modules = [f"tests.test_example_{i:03d}" for i in range(151)]
        out = io.StringIO()
        with mock.patch.object(select_tests, "test_modules", return_value=dict.fromkeys(modules)), \
                mock.patch.object(select_tests, "changed_files", side_effect=AssertionError("read diff")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(select_tests.main(["--all"]), 0)
        names, commands = out.getvalue().strip().split("\n\n")
        self.assertEqual(names.splitlines(), modules)
        self.assertEqual(commands.splitlines(), ["python3 -m unittest " + " ".join(modules[i:i + 2])
                                                for i in range(0, len(modules), 2)])

    def test_large_selection_keeps_full_commands_available(self):
        reasons = {f"tests.test_synthetic_module_{i:03d}": {"demo.py"} for i in range(80)}
        short = self.synthetic_selection(reasons, [])
        self.assertLessEqual(len(short[1].encode()), 4096)
        full = self.synthetic_selection(reasons, [], "--full")
        self.assertEqual(short[0], full[0])
        self.assertGreater(len(full[1].encode()), 4096)
        self.assertEqual(set(full[1].split("\n\n")[0].splitlines()), set(reasons))
        self.assertTrue(short[1].startswith("selected: 80 test modules"))
        self.assertTrue(short[1].rstrip().endswith("use --full."))

    def test_large_selection_preserves_every_missing_test_name(self):
        unnamed = [f"demo/changed_path_{i:03d}_needs_coverage.py" for i in range(100)]
        default = self.synthetic_selection({}, unnamed)
        full = self.synthetic_selection({}, unnamed, "--full")
        self.assertGreater(len(default[1].encode()), 4096)
        self.assertEqual(default[0], full[0])
        self.assertEqual(default[1].splitlines()[1:], full[1].splitlines())
        self.assertEqual(full[1].count("no test names:"), len(unnamed))

    def synthetic_selection(self, reasons, unnamed, *args):
        out = io.StringIO()
        with mock.patch.multiple(select_tests, changed_files=lambda *_: ["demo.py"],
                                 selected=lambda *_: (reasons, unnamed), direct_modules=lambda *_: set(reasons),
                                 class_hints=lambda *_: []), \
                contextlib.redirect_stdout(out):
            code = select_tests.main(args)
        return code, out.getvalue()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        home = Path(self.tmp.name) / 'home'
        home.mkdir()
        # A synthetic environment: only the names git needs, never the caller's values beyond PATH.
        self.env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(home),
                    'GIT_CONFIG_NOSYSTEM': '1', 'LC_ALL': 'C'}
        files = {
            'scripts/alpha.py': 'A = 1\n',
            'skills/fnl-one/references/terms.md': 'terms\n',
            'skills/fnl-two/references/terms.md': 'terms\n',
            'docs/notes.md': 'notes\n',
            'docs/orphan.md': 'nobody reads this\n',
            'tests/__init__.py': '',
            'tests/test_alpha.py': 'import alpha\n',
            'tests/test_shared_copy.py': "Path('skills/fnl-two/references/terms.md').read_text()\n",
            'tests/test_notes.py': "(ROOT / 'docs/notes.md').read_text()\n",
            'tests/test_other.py': "print('unrelated')\n",
        }
        for relative, text in files.items():
            path = self.repo / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git('init', '-q', '-b', 'main')
        self.git('add', '.')
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com',
                 'commit', '-qm', 'Create fixture')

    def git(self, *argv):
        return subprocess.run(['git', *argv], cwd=self.repo, env=self.env, capture_output=True,
                              text=True, check=True).stdout

    def select(self, *argv):
        return subprocess.run([sys.executable, '-I', str(SCRIPT), '--base', 'main', *argv], cwd=self.repo,
                              env=self.env, capture_output=True, text=True)

    def test_direct_name_selects_the_module(self):
        (self.repo / 'scripts/alpha.py').write_text('A = 2\n')
        (self.repo / 'docs/notes.md').write_text('changed\n')
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        listed = done.stdout.split('\n\n')[0].splitlines()
        self.assertEqual(listed, ['tests.test_alpha', 'tests.test_notes'])

    def test_cli_puts_importers_and_users_before_mentions(self):
        self.commit({
            'skills/fnl-one/scripts/alpha.py': 'A = 1\n',
            'tests/test_loaded.py': (
                'from importlib.util import spec_from_file_location\n'
                "SCRIPT = ROOT / 'skills/fnl-one/scripts/alpha.py'\n"
                "spec_from_file_location('fixture', SCRIPT)\n"
            ),
            'tests/test_run.py': (
                'import subprocess, sys\n'
                "SCRIPT = ROOT / 'scripts' / 'alpha.py'\n"
                'subprocess.run([sys.executable, SCRIPT])\n'
            ),
            'tests/test_a_mention.py': (
                '"""Example: import alpha."""\n'
                '# scripts/alpha.py documents this expectation.\n'
                "EXPECTED = ['alpha', 'alpha.py']\n"
            ),
        })
        (self.repo / 'scripts/alpha.py').write_text('A = 2\n')
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:3], ['tests.test_alpha', 'tests.test_loaded', 'tests.test_run'])
        self.assertIn('Run the first list while working. The full suite covers the rest.', lines)
        mentions = lines.index('Mention only:')
        self.assertEqual(lines[mentions + 1], 'tests.test_a_mention')
        self.assertEqual([line for line in lines[:mentions] if line.startswith('python3 -m unittest ')],
                         ['python3 -m unittest tests.test_alpha tests.test_loaded', 'python3 -m unittest tests.test_run'])
        self.assertEqual(
            select_tests.select(self.repo, ['scripts/alpha.py'])[0],
            ['tests.test_a_mention', 'tests.test_alpha', 'tests.test_loaded', 'tests.test_run'],
        )

    def test_qualified_and_listed_imports_name_the_module(self):
        found = select_tests.patterns('scripts/alpha.py')
        for text in ('import scripts.alpha\n', 'from scripts.alpha import main\n', 'import beta, alpha\n',
                     'import beta as b, scripts.alpha as a\n', 'from alpha import main\n'):
            with self.subTest(text=text):
                self.assertTrue(any(p.search(text) for p in found))
        for text in ('import alphabet\n', 'from scripts.alphas import x\n', 'import beta, alphanumeric\n'):
            with self.subTest(text=text):
                self.assertFalse(any(p.search(text) for p in found))

    def test_a_deleted_test_module_is_not_scheduled(self):
        (self.repo / 'tests/test_other.py').unlink()
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn('tests.test_other', done.stdout)

    def test_shared_copy_counts_as_every_copy(self):
        # Mid-edit: only one copy changed; the module names the other copy's path.
        (self.repo / 'skills/fnl-one/references/terms.md').write_text('more terms\n')
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split('\n\n')[0].splitlines(), ['tests.test_shared_copy'])

    def test_a_declared_folder_selects_the_module(self):
        (self.repo / 'tests/test_folder.py').write_text("# select-tests: reads docs/\nROOT = 'built at run time'\n")
        (self.repo / 'tests/test_bad_marker.py').write_text("# select-tests: reads ../\n# select-tests: reads /\n")
        self.git('add', '.')
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com', 'commit', '-qm', 'Add')
        (self.repo / 'docs/orphan.md').write_text('read through the folder\n')
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split('\n\n')[0].splitlines(), ['tests.test_folder'])
        # A marker matches a whole folder prefix only, and only on a line of its own.
        self.assertEqual(select_tests.READS.findall("x = 1  # select-tests: reads docs/\n"), [])
        self.assertEqual(select_tests.READS.findall("# select-tests: reads docs\n"), [])
        # A marker covers every copy: a change to one copy selects a module reading another copy's folder.
        (self.repo / 'tests/test_folder.py').write_text("# select-tests: reads skills/fnl-two/\n")
        self.git('add', '.')
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com', 'commit', '-qm', 'Marker')
        (self.repo / 'docs/orphan.md').write_text('nobody reads this\n')
        (self.repo / 'skills/fnl-one/references/terms.md').write_text('changed copy\n')
        done = self.select()
        self.assertIn('tests.test_folder', done.stdout.split('\n\n')[0].splitlines())
        for bad in ("../", "./", "docs/../", "/etc/"):
            self.assertEqual(select_tests.READS.findall(f"# select-tests: reads {bad}\n"), [], bad)
        self.assertEqual(select_tests.READS.findall("# select-tests: reads skills/setup/\n"), ["skills/setup/"])

    def test_unnamed_change_is_reported(self):
        (self.repo / 'docs/orphan.md').write_text('still nobody\n')
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('no test names: docs/orphan.md', done.stdout.splitlines())
        self.assertNotIn('tests.test_other', done.stdout)

    def test_changed_test_module_selects_itself(self):
        (self.repo / 'tests/test_other.py').write_text("print('changed')\n")
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split('\n\n')[0].splitlines(), ['tests.test_other'])

    def test_groups_hold_at_most_two_modules(self):
        for relative in ('scripts/alpha.py', 'skills/fnl-one/references/terms.md', 'docs/notes.md',
                         'tests/test_other.py'):
            (self.repo / relative).write_text('changed\n')
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        groups = [line for line in done.stdout.splitlines() if line.startswith('python3 -m unittest ')]
        self.assertEqual(groups, ['python3 -m unittest tests.test_alpha tests.test_notes',
                                  'python3 -m unittest tests.test_other tests.test_shared_copy'])
        self.assertEqual(select_tests.groups(['a', 'b', 'c']), [['a', 'b'], ['c']])

    def test_no_change_prints_nothing_to_run(self):
        done = self.select()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), 'no changed files')

    HINT = 'While fixing, rerun only the classes'

    def commit(self, files):
        for relative, text in files.items():
            (self.repo / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / relative).write_text(text)
        self.git('add', '.')
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com', 'commit', '-qm', 'Fixture')

    def hints(self, *argv):
        """The class commands under the hint heading; the module commands above it must be there either way."""
        done = self.select(*argv)
        self.assertEqual(done.returncode, 0, done.stderr)
        modules, _, rest = done.stdout.partition(self.HINT)
        self.assertIn('python3 -m unittest tests.test_alpha', modules)
        return rest.splitlines()[1:]

    ALPHA = ("LIMIT = 1\n\n\ndef parse(text):\n    value = text.strip()\n\n    return value\n\n\n"
             "@staticmethod\ndef render(value):\n    return value\n\n\n"
             "class Store:\n    def load(self):\n        return 1\n")
    TESTS = ("import unittest\nimport alpha\nfrom tests.alpha_helper import built\n\n\n"
             "def shown(value):\n    return alpha.render(value)\n\n\n"
             "class ParseTest(unittest.TestCase):\n    def test_a(self):\n        alpha.parse('x')\n\n\n"
             "class StrictParseTest(ParseTest):\n    strict = True\n\n\n"
             "class RenderTest(unittest.TestCase):\n    def test_b(self):\n        shown(1)\n\n\n"
             "class StoreTest(unittest.TestCase):\n    def test_c(self):\n        built().load()\n\n\n"
             "class Mixin:\n    def check(self):\n        alpha.parse('y')\n")

    def classes_fixture(self):
        self.commit({'scripts/alpha.py': self.ALPHA, 'tests/test_alpha.py': self.TESTS,
                     'tests/alpha_helper.py': 'import alpha\n\n\ndef built():\n    return alpha.Store()\n'})

    def edit(self, old, new, path='scripts/alpha.py'):
        text = (self.repo / path).read_text()
        self.assertEqual(text.count(old), 1, old)
        (self.repo / path).write_text(text.replace(old, new))

    def test_a_changed_function_suggests_the_classes_that_name_it(self):
        self.classes_fixture()
        # A subclass reruns its ancestor's tests; a class that is no test case is never listed.
        for old, new in (('text.strip()', 'text.rstrip()'), ('    value = text.strip()\n', '')):
            with self.subTest(new=new):
                self.edit(old, new)
                self.assertEqual(self.hints(),
                                 ['python3 -m unittest tests.test_alpha.ParseTest tests.test_alpha.StrictParseTest'])
                (self.repo / 'scripts/alpha.py').write_text(self.ALPHA)

    def test_a_helper_function_carries_the_name_to_its_callers(self):
        self.classes_fixture()
        self.edit('@staticmethod\n', '')  # a decorator belongs to its function
        self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.RenderTest'])
        (self.repo / 'scripts/alpha.py').write_text(self.ALPHA)
        self.edit('return 1', 'return 2')
        self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.StoreTest'])

    def test_a_module_whose_every_class_matches_is_named_whole_beside_a_narrower_one(self):
        self.classes_fixture()
        self.commit({'tests/test_other.py': "import unittest\nimport alpha\n\n\nclass OtherTest(unittest.TestCase):\n"
                                            "    def test_d(self):\n        alpha.render(2)\n"})
        self.edit('@staticmethod\n', '')
        self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.RenderTest',
                                        'python3 -m unittest tests.test_other'])

    def test_a_helper_is_followed_through_each_import_form(self):
        body = 'class StoreTest(unittest.TestCase):\n    def test_c(self):\n        {call}.load()\n'
        for line, call in (('from tests.alpha_helper import built as make', 'make()'),
                           ('from .alpha_helper import built as make', 'make()'),
                           ('from tests import alpha_helper as h', 'h.built()'),
                           ('from . import alpha_helper', 'alpha_helper.built()'),
                           ('import tests.alpha_helper as h', 'h.built()'),
                           ('from alpha import Store as Shop', 'Shop()')):
            with self.subTest(line=line):
                self.classes_fixture()
                self.commit({'tests/test_alpha.py': f'import unittest\nimport alpha\n{line}\n\n\n' + body.format(call=call)
                             + '\n\nclass OtherTest(unittest.TestCase):\n    def test_d(self):\n        pass\n'})
                self.edit('return 1', 'return 2')
                self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.StoreTest'])
                self.git('reset', '-q', '--hard', 'HEAD~2')

    def test_a_class_inherits_through_every_mixin(self):
        self.classes_fixture()
        self.commit({'tests/test_alpha.py': "import unittest\nimport alpha\n\n\nclass Outer:\n    def test_a(self):\n"
                                            "        alpha.parse('x')\n\n\nclass Inner(Outer):\n    pass\n\n\n"
                                            "class DeepTest(Inner, unittest.TestCase):\n    pass\n\n\n"
                                            "class OtherTest(unittest.TestCase):\n    def test_d(self):\n        pass\n"})
        self.edit('strip', 'rstrip')
        self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.DeepTest'])

    def test_the_limit_counts_functions_not_names(self):
        def source(classes, methods, value):
            return '\n\n'.join(f'class C{c}:\n' + '\n'.join(f'    def m{m}(self):\n        return {value}\n' for m in range(methods))
                               for c in range(classes))
        tests = ("import unittest\nimport alpha\n\n\nclass ATest(unittest.TestCase):\n    def test_a(self):\n        alpha.C0()\n"
                 "\n\nclass BTest(unittest.TestCase):\n    def test_b(self):\n        pass\n")
        # Four methods in two classes are four functions; six methods of one name are six.
        for classes, methods, hinted in ((2, 2, True), (5, 1, True), (6, 1, False), (2, 3, False)):
            with self.subTest(classes=classes, methods=methods):
                self.commit({'scripts/alpha.py': source(classes, methods, 1), 'tests/test_alpha.py': tests})
                (self.repo / 'scripts/alpha.py').write_text(source(classes, methods, 2))
                self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.ATest'] if hinted else [])

    def test_the_limit_counts_same_named_files_apart_and_copies_once(self):
        tests = ("import unittest\nimport alpha\n\n\nclass ATest(unittest.TestCase):\n    def test_a(self):\n        alpha.parse()\n"
                 "\n\nclass BTest(unittest.TestCase):\n    def test_b(self):\n        pass\n")
        for copied, hinted in ((True, ['python3 -m unittest tests.test_alpha.ATest']), (False, [])):
            with self.subTest(copied=copied):
                paths = [f'skills/s{n}/scripts/alpha.py' for n in range(6)]
                for path in paths:
                    (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
                note = '' if copied else '# package {}\n'
                self.commit({'tests/test_alpha.py': tests, **{path: note.format(n) + 'def parse():\n    return 1\n' for n, path in enumerate(paths)}})
                for path in paths:
                    self.edit('return 1', 'return 2', path)
                self.assertEqual(self.hints(), hinted)

    def test_a_property_getter_and_setter_count_apart(self):
        def source(properties, value):
            return 'class Store:\n' + '\n'.join(
                f'    @property\n    def p{n}(self):\n        return {value}\n\n    @p{n}.setter\n    def p{n}(self, new):\n        self.x = {value}\n'
                for n in range(properties))
        tests = self.TESTS.replace('from tests.alpha_helper import built\n', '').replace('built()', 'alpha.Store()')
        for properties, hinted in ((2, True), (3, False)):
            with self.subTest(properties=properties):
                self.commit({'scripts/alpha.py': source(properties, 1), 'tests/test_alpha.py': tests})
                (self.repo / 'scripts/alpha.py').write_text(source(properties, 2))
                self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.StoreTest'] if hinted else [])

    def hints_for(self, body, helpers=None):
        """The hints for a change of alpha.parse when `body` follows the imports of tests/test_alpha.py."""
        self.classes_fixture()
        other = '\n\nclass OtherTest(unittest.TestCase):\n    def test_d(self):\n        pass\n'
        self.commit({'tests/test_alpha.py': 'import unittest\nimport alpha\n' + body + other, **(helpers or {})})
        self.edit('strip', 'rstrip')
        found = self.hints()
        self.git('reset', '-q', '--hard', 'HEAD~2')
        return found

    CASE = '\n\nclass ATest({}):\n    def test_a(self):\n        {}\n'

    def test_every_way_to_reach_the_function_names_the_class(self):
        a = 'python3 -m unittest tests.test_alpha.ATest'
        case, build = self.CASE, 'import alpha\n\n\ndef build():\n    return alpha.parse(1)\n'
        ways = {
            'same-named helpers': ('from tests import first, second\n' + case.format('unittest.TestCase', 'first.build()'),
                                   {'tests/first.py': build, 'tests/second.py': 'def build():\n    return 1\n'}),
            'a helper of a helper': ('from tests import second\n' + case.format('unittest.TestCase', 'second.make()'),
                                     {'tests/first.py': build, 'tests/second.py': 'from tests.first import build as b\n\n\ndef make():\n    b()\n'}),
            'a decorator': ('\n\n@' + 'alpha.parse' + case.format('unittest.TestCase', 'pass')[1:], None),
            'an assignment': ('run = alpha.parse\n' + case.format('unittest.TestCase', 'run(1)'), None),
            'a module of the same name in a folder': (case.format('unittest.TestCase', 'alpha.parse(1)'),
                                                      {'tests/z/test_alpha.py': 'import unittest\n', 'tests/z/alpha_helper.py': 'import alpha\n'}),
            'a base from a helper file': ('from tests import first\n' + case.format('first.Base', 'pass'),
                                          {'tests/first.py': 'import unittest\nimport alpha\n\n\nclass Base(unittest.TestCase):\n'
                                                             '    def setUp(self):\n        alpha.parse(1)\n'}),
        }
        for name, (body, helpers) in ways.items():
            with self.subTest(name=name):
                self.assertEqual(self.hints_for(body, helpers), [a])

    def test_code_the_script_does_not_follow_keeps_the_modules(self):
        case = self.CASE.format('unittest.TestCase', 'alpha.parse(1)')
        ways = {
            'a rebound class': case + '\n\nclass BTest(ATest):\n    pass\n\n\nclass ATest(BTest):\n    pass\n',
            'a class bound again': case + '\n\nSavedTest = ATest\nATest = object\n',
            'an import-time branch': "if __name__ != '__main__':\n" + case.strip('\n').replace('\n', '\n    ').join(['    ', '\n']) + case,
            'a deep condition': 'if ' + '+'.join(['alpha.parse'] * 400) + ':\n    pass\n' + case,
            'a base nobody defines': self.CASE.format('Somewhere', 'alpha.parse(1)'),
            'a module fixture': '\n\ndef setUpModule():\n    alpha.parse(1)\n',
            'a module statement': 'calls = []\ncalls.append(alpha.parse)\n' + case,
            'a conditional class': 'if alpha:\n' + case.strip('\n').replace('\n', '\n    ').join(['    ', '\n']),
        }
        for name, body in ways.items():
            with self.subTest(name=name):
                self.assertEqual(self.hints_for(body), [])

    def test_a_failing_suggestion_leaves_the_module_list(self):
        output = io.StringIO()
        with mock.patch.object(select_tests, 'changed_files', return_value=['scripts/select_tests.py']), \
                mock.patch.object(select_tests, 'class_hints', side_effect=PermissionError('synthetic')), \
                mock.patch.object(select_tests.os, 'getcwd', return_value=str(ROOT)), \
                contextlib.redirect_stdout(output):
            self.assertEqual(select_tests.main([]), 0)
        self.assertIn('python3 -m unittest ', output.getvalue())
        self.assertNotIn(self.HINT, output.getvalue())

    def test_a_nested_class_attribute_keeps_the_modules(self):
        self.classes_fixture()
        source = 'class Store:\n    class Row:\n        size = 1\n\n    def load(self):\n        return 1\n'
        self.commit({'scripts/alpha.py': source})
        self.edit('size = 1', 'size = 2')
        self.assertEqual(self.hints(), [])

    def test_the_object_reads_never_contact_a_remote(self):
        with mock.patch.object(select_tests.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
            select_tests.git_text(self.repo, 'cat-file', 'blob', 'HEAD:a')
        environment = run.call_args.kwargs['env']
        self.assertEqual((environment['GIT_NO_LAZY_FETCH'], environment['GIT_ALLOW_PROTOCOL']), ('1', ''))

    def test_no_configured_git_filter_or_diff_driver_runs_for_the_classes(self):
        self.classes_fixture()
        self.edit('strip', 'rstrip')
        merge_base = self.git('rev-parse', 'HEAD').strip()
        ran = self.repo / 'ran'
        (self.repo / '.gitattributes').write_text('*.py filter=spy diff=spy\n')
        for key in ('filter.spy.clean', 'filter.spy.smudge', 'diff.spy.command', 'diff.spy.textconv'):
            self.git('config', key, f"touch '{ran}'; cat")
        with mock.patch.object(select_tests.run_env, 'environment', return_value=self.env):
            self.assertEqual(select_tests.changed_functions(merge_base, self.repo, 'scripts/alpha.py'),
                             {((self.repo / 'scripts/alpha.py').read_text(), '', 'parse', 0)})
        self.assertFalse(ran.exists())

    def test_a_changed_test_class_suggests_itself(self):
        self.classes_fixture()
        self.edit("shown(1)", "shown(2)", 'tests/test_alpha.py')
        self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.RenderTest'])

    def test_a_change_the_functions_do_not_hold_keeps_the_modules(self):
        self.classes_fixture()
        many = ''.join(f'def f{i}():\n    return 1\n\n\n' for i in range(6))
        cases = {
            'a module constant': ('scripts/alpha.py', self.ALPHA.replace('LIMIT = 1', 'LIMIT = 2')),
            'a class attribute': ('scripts/alpha.py', self.ALPHA.replace('class Store:\n', 'class Store:\n    size = 1\n\n')),
            'a removed function': ('scripts/alpha.py', self.ALPHA.replace('@staticmethod\ndef render(value):\n    return value', '')),
            'a constant beside a function': ('scripts/alpha.py', self.ALPHA.replace('LIMIT = 1', 'LIMIT = 2').replace('strip', 'rstrip')),
            'a syntax error': ('scripts/alpha.py', self.ALPHA.replace('def parse(text):', 'def parse(text:')),
            'many functions': ('scripts/alpha.py', self.ALPHA + '\n\n' + many),
            'a function no class names': ('scripts/alpha.py', self.ALPHA + '\n\ndef unseen():\n    return 1\n'),
            'every class': ('scripts/alpha.py', self.ALPHA.replace('strip', 'rstrip').replace('return 1', 'return 2')
                            .replace('    return value\n\n\nclass', '    return [value]\n\n\nclass')),
            'an unreadable test module': ('tests/test_alpha.py', 'import alpha\nclass (\n'),
        }
        for name, (path, text) in cases.items():
            with self.subTest(name=name):
                before = (self.repo / path).read_text()
                (self.repo / path).write_text(text)
                if name == 'a removed function':  # its old name still points at the class that calls it
                    self.assertEqual(self.hints(), ['python3 -m unittest tests.test_alpha.RenderTest'])
                else:
                    self.assertEqual(self.hints(), [])
                (self.repo / path).write_text(before)

    def test_a_file_that_is_not_python_keeps_the_modules_it_selects(self):
        self.classes_fixture()
        self.commit({'tests/test_alpha.py': self.TESTS + "\n\nNOTES = 'docs/notes.md'\n"})
        self.edit('strip', 'rstrip')
        self.assertEqual(len(self.hints()), 1)
        (self.repo / 'docs/notes.md').write_text('changed\n')
        self.assertEqual(self.hints(), [])
        # A changed file the module does not read leaves its suggestion alone.
        (self.repo / 'docs/notes.md').write_text('notes\n')
        (self.repo / 'docs/orphan.md').write_text('changed\n')
        self.assertEqual(len(self.hints()), 1)

    def test_git_runs_with_fixed_argv_and_no_shell(self):
        reply = subprocess.CompletedProcess([], 0, stdout='scripts/alpha.py\n', stderr='')
        with mock.patch.object(select_tests.subprocess, 'run', return_value=reply) as run:
            self.assertEqual(select_tests.changed_files('origin/main', self.repo), ['scripts/alpha.py'])
        argv = run.call_args.args[0]
        self.assertEqual(argv, ['git', 'diff', '--name-only', '--merge-base', 'origin/main', '--'])
        self.assertFalse(run.call_args.kwargs.get('shell', False))

    def test_option_shaped_base_is_refused(self):
        done = self.select('--base=--output=x')
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, '')

    def test_selection_at_a_commit_reads_that_tree_not_the_working_folder(self):
        # The merge check picks a pull request's modules at its head, whatever the clone has checked out.
        self.git('switch', '-q', '-c', 'feature')
        (self.repo / 'tests/test_beta.py').write_text('import alpha\n')
        (self.repo / 'skills/fnl-one/references/terms.md').write_text('changed terms\n')
        self.git('add', '.')
        self.git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.com', 'commit', '-qm', 'Add beta')
        head = self.git('rev-parse', 'HEAD').strip()
        self.git('switch', '-q', 'main')
        self.assertFalse((self.repo / 'tests/test_beta.py').exists())
        reasons, unnamed = select_tests.selected_at(self.repo, head, ['scripts/alpha.py',
                                                                      'skills/fnl-one/references/terms.md'])
        self.assertEqual(sorted(reasons), ['tests.test_alpha', 'tests.test_beta', 'tests.test_shared_copy'])
        self.assertEqual(unnamed, [])
        self.assertEqual(sorted(select_tests.modules_at(self.repo, head)),
                         ['tests.test_alpha', 'tests.test_beta', 'tests.test_notes', 'tests.test_other',
                          'tests.test_shared_copy'])

    def test_selection_at_a_commit_the_clone_lacks_raises(self):
        with self.assertRaises(ValueError):
            select_tests.selected_at(self.repo, 'c' * 40, ['scripts/alpha.py'])

    def test_skill_copy_matches(self):
        for copy in (ROOT / 'skills/verify/scripts/select_tests.py', ROOT / 'skills/review-gate/scripts/select_tests.py'):
            self.assertEqual(copy.read_bytes(), SCRIPT.read_bytes())


if __name__ == '__main__':
    unittest.main()
