#!/usr/bin/env python3
"""List the test modules that read a file changed since a base, grouped two per command.

Usage, from the repository root: select_tests.py [--base <ref>]   (default origin/main)

A module reads a changed file when its text names the file's path, its file name (Python
files) or its module name in an import or a quoted string. A changed file counts as changing
every copy of it: a file of the same name in another `scripts/` or `references/` folder. A
changed test module selects itself. A module that builds paths at run time declares the folders it
reads with a line `# select-tests: reads <folder>/`; a changed file under that folder selects it.
A changed file no module names prints as
`no test names: <path>`. The only command run is `git diff` (the changed names, then each changed
Python file's text), with a fixed argv and no shell; no test runs. Untracked files are not seen.
Advisory: the text match is a heuristic, so a module that builds a path at run time can be missed.

When every change that selected a module lies inside at most five functions, the test classes that
name one of them (directly, or through a helper function of the module or of a `tests/` file it
imports) follow under their own heading, to rerun while fixing; a module whose every class does is
named whole. A changed test class names itself. A module selected by anything else (a change outside a
function, another file type) or in which no class names them is only in the list above.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_env

COPY_FOLDERS = ('scripts', 'references')
SKIP_FOLDERS = {'node_modules', '__pycache__'}
GROUP_SIZE = 2
FEW_FUNCTIONS = 5
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
SEGMENT = r'(?!\.{1,2}/)[A-Za-z0-9._-]+'
READS = re.compile(r'^# select-tests: reads (' + SEGMENT + r'/(?:' + SEGMENT + r'/)*)[ \t]*$', re.M)
REF = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/@{}^~-]{0,199}')


def changed_files(base, root):
    argv = ['git', 'diff', '--name-only', '--merge-base', base, '--']
    done = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=60, check=False, env=run_env.environment())
    if done.returncode:
        raise RuntimeError('git diff failed')
    return [line for line in done.stdout.splitlines() if line]


def test_modules(root):
    folder = Path(root) / 'tests'
    if not folder.is_dir():
        return {}
    return {f'tests.{path.stem}': path.read_text(encoding='utf-8', errors='replace')
            for path in sorted(folder.glob('test_*.py')) if path.is_file()}


def copy_index(root):
    """Map a file name to the relative paths of same-named files in copy folders."""
    index = {}
    for current, folders, files in os.walk(root):
        folders[:] = [f for f in folders if not f.startswith('.') and f not in SKIP_FOLDERS]
        if os.path.basename(current) not in COPY_FOLDERS:
            continue
        for name in files:
            relative = os.path.relpath(os.path.join(current, name), root).replace(os.sep, '/')
            index.setdefault(name, []).append(relative)
    return index


def copies(path, index):
    pure = PurePosixPath(path)
    if pure.parent.name not in COPY_FOLDERS:
        return [path]
    return sorted({path, *index.get(pure.name, [])})


def patterns(path):
    pure = PurePosixPath(path)
    found = [re.compile(r'(?<![\w./-])' + re.escape(path) + r'(?![\w-])')]
    if pure.suffix == '.py':
        stem = re.escape(pure.stem)
        found.append(re.compile(r'(?<![\w-])' + re.escape(pure.name) + r'(?!\w)'))
        # `import a.stem`, `from a.stem import x` and each member of `import x, a.stem as y`.
        member = r'(?:\w+\.)*' + stem + r'(?![\w.])'
        found.append(re.compile(r'^[ \t]*from[ \t]+' + member, re.M))
        found.append(re.compile(r'^[ \t]*import[ \t]+(?:[\w.]+(?:[ \t]+as[ \t]+\w+)?[ \t]*,[ \t]*)*' + member, re.M))
        found.append(re.compile(r'''['"]''' + stem + r'''['"]'''))
    return found


def select(root, changed):
    """Return (sorted module names, changed paths no module names)."""
    reasons, unnamed = selected(root, changed)
    return sorted(reasons), unnamed


def selected(root, changed):
    """Return ({module name: changed paths that selected it}, changed paths no module names)."""
    modules = test_modules(root)
    index = copy_index(root)
    chosen, unnamed = {}, []
    for path in changed:
        pure = PurePosixPath(path)
        hits = set()
        if (pure.parent.as_posix() == 'tests' and pure.name.startswith('test_') and pure.suffix == '.py'
                and f'tests.{pure.stem}' in modules):  # a deleted module is never scheduled
            hits.add(f'tests.{pure.stem}')
        every = copies(path, index)
        checks = [p for copy in every for p in patterns(copy)]
        hits.update(name for name, text in modules.items() if any(c.search(text) for c in checks))
        hits.update(name for name, text in modules.items()
                    if any(copy.startswith(folder) for folder in READS.findall(text) for copy in every))
        for name in hits:
            chosen.setdefault(name, []).append(path)
        if not hits:
            unnamed.append(path)
    return chosen, unnamed


def changed_definitions(base, root, path):
    """Names of the top-level functions and classes (outside `tests/`, of the methods too) that hold every changed
    line of a Python file, on both sides of the diff; None when a changed line is outside them or it cannot be read."""
    if not path.endswith('.py'):
        return None
    argv = ['git', '-c', 'diff.suppressBlankEmpty=false', 'diff', '--no-color', '--no-ext-diff', '--no-textconv', '--no-renames', '--unified=1000000',
            '--merge-base', base, '--', ':(literal)' + path]
    try:
        done = subprocess.run(argv, cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              timeout=60, check=False, env=run_env.environment())
    except (OSError, subprocess.SubprocessError):
        return None
    _, hunk, body = done.stdout.partition('\n@@ ')
    if done.returncode or not hunk:
        return None
    sides = {'-': ([], []), '+': ([], [])}  # side: (its lines, the numbers of its changed lines)
    for line in body.split('\n')[1:]:
        for sign, (text, numbers) in sides.items():
            if line[:1] in (' ', sign):
                text.append(line[1:])
                if line[0] == sign and line[1:].strip():
                    numbers.append(len(text))
    names = set()
    for text, numbers in sides.values():
        try:
            nodes = [node for node in ast.parse('\n'.join(text)).body if isinstance(node, DEFS)]
        except (SyntaxError, ValueError):
            return None
        for number in numbers:
            owner = next((node for node in nodes if holds(node, number)), None)
            if owner is None:
                return None
            names.add(owner.name)
            if isinstance(owner, ast.ClassDef) and not path.startswith('tests/'):
                names.update(node.name for node in owner.body if isinstance(node, DEFS) and holds(node, number)
                             and not node.name.startswith('__'))
    return names


def holds(node, number):
    return min([node.lineno, *(item.lineno for item in node.decorator_list)]) <= number <= node.end_lineno


def test_classes(root, module, names):
    """The module's test classes that are in `names` or name one of them, themselves or through a helper or an
    ancestor, or the module itself when all of them do; empty when none does or the module cannot be read."""
    folder = Path(root) / 'tests'
    try:
        text = (folder / f"{module.split('.', 1)[1]}.py").read_text(encoding='utf-8')
        helpers = [folder / f'{stem}.py' for stem in re.findall(r'^[ \t]*from[ \t]+tests\.(\w+)[ \t]+import', text, re.M)]
        sources = [text, *(path.read_text(encoding='utf-8') for path in helpers if path.is_file())]
        functions, classes = {}, {}
        for source in reversed(sources):  # the module's own definitions win
            lines = source.split('\n')
            for node in ast.parse(source).body:
                if isinstance(node, DEFS):
                    table = classes if isinstance(node, ast.ClassDef) and source is text else functions
                    table[node.name] = (node, '\n'.join(lines[node.lineno - 1:node.end_lineno]))
    except (OSError, SyntaxError, ValueError):
        return []

    def says(text, words):
        return any(re.search(r'\b' + re.escape(word) + r'\b', text) for word in words)
    words, size = set(names), 0
    while len(words) > size:
        size = len(words)
        words.update(name for name, (_, body) in functions.items() if says(body, words))

    def family(name):
        """The class and its ancestors in this module, or None when it is no test class."""
        node = classes[name][0]
        bases = [base.id if isinstance(base, ast.Name) else '<elsewhere>' for base in node.bases]
        found, test = [name], any(base not in classes and base != 'object' for base in bases)
        for base in bases:
            if base in classes and base != name:
                more = family(base)
                found, test = found + (more or [base]), test or more is not None
        return found if test else None
    families = {name: family(name) for name in classes}
    runnable = [name for name, line in families.items() if line]
    hits = [name for name in runnable if any(says(classes[item][1], words) for item in families[name])]
    return [module] if hits == runnable and hits else [f'{module}.{name}' for name in hits]


def class_hints(base, root, reasons):
    """The test names to rerun while fixing, one list per module whose changes touch few functions; empty when that
    is every selected module whole."""
    touched = {path: changed_definitions(base, root, path) for path in sorted({p for paths in reasons.values() for p in paths})}
    hints = []
    for module, paths in sorted(reasons.items()):
        found = [touched[path] for path in paths]
        names = set().union(*(item or () for item in found))
        if any(item is None for item in found) or not 0 < len(names) <= FEW_FUNCTIONS:
            continue
        hints.append(test_classes(root, module, names))
    hints = [names for names in hints if names]
    return [] if hints == [[module] for module in sorted(reasons)] else hints


def groups(modules):
    return [modules[i:i + GROUP_SIZE] for i in range(0, len(modules), GROUP_SIZE)]


def main(argv=None):
    parser = argparse.ArgumentParser(description='List test modules that read files changed since a base.')
    parser.add_argument('--base', default='origin/main')
    args = parser.parse_args(argv)
    if not REF.fullmatch(args.base) or '..' in args.base:
        print('select_tests: refused base', file=sys.stderr)
        return 2
    root = os.getcwd()
    try:
        changed = changed_files(args.base, root)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        print('select_tests: git diff failed; run from the repository root with a known base', file=sys.stderr)
        return 2
    if not changed:
        print('no changed files')
        return 0
    reasons, unnamed = selected(root, changed)
    modules = sorted(reasons)
    for name in modules:
        print(name)
    for path in unnamed:
        print(f'no test names: {path}')
    if modules:
        print()
        for group in groups(modules):
            print('python3 -m unittest ' + ' '.join(group))
    hints = class_hints(args.base, root, reasons)
    if hints:
        print()
        print('While fixing, rerun only the classes that name the changed functions; run the modules once at the end:')
        for names in hints:
            print('python3 -m unittest ' + ' '.join(names))
    return 0


if __name__ == '__main__':
    sys.exit(main())
