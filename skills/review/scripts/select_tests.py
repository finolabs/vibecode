#!/usr/bin/env python3
"""List the test modules that read a file changed since a base, grouped two per command.

Usage, from the repository root: select_tests.py [--base <ref>] [--full] or select_tests.py --all
The default base is origin/main. --all lists the full suite without reading a diff.

A module reads a changed file when its text names the file's path, its file name (Python
files) or its module name in an import or a quoted string. A changed file counts as changing
every copy of it: a file of the same name in another `scripts/` or `references/` folder. A
changed test module selects itself. A module that builds paths at run time declares the folders it
reads with a line `# select-tests: reads <folder>/`; a changed file under that folder selects it.
In a declaration, `*/` matches one folder, `**/` matches zero or more folders, and a final
`*` or `*.ext` matches files directly in the resulting folder.
A changed file no module names prints as
`no test names: <path>`. The only commands run are `git diff --name-only`, `git merge-base` and
`git cat-file blob`, with a fixed argv and no shell; no test runs. Untracked files are not seen.
Advisory: the text match is a heuristic, so a module that builds a path at run time can be missed.
The command shows direct users first, followed by modules whose only match is a mention.
Imported, `selected_at` makes the same selection against a commit's tree, read from local objects with
`git ls-tree` and `git cat-file --batch` (the merge check and the review brief read a pull request's head this way).

When every change that selected a module lies inside at most five functions, the test classes that
name one of them follow under their own heading, to rerun while fixing; a module whose every class does
is named whole. Naming spreads by word: what mentions a function in the module or in a `tests/` file it
mentions (a helper, an imported name, a base class) is as good as that function, so a class too many is
likelier than one too few; a class that reaches a function only through other source code is not listed.
A module selected by anything else (a change outside a function, another file type), in which no class names
them or in which the spread reaches code this script does not follow is only in the list above. The suggestion is a static approximation for reruns while fixing, never proof: classes
that code builds or changes while it is imported are not followed.
"""
import argparse
import ast
import builtins
import difflib
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_env
from report_output import LIMIT as REPORT_LIMIT, bounded_lines

COPY_FOLDERS = ('scripts', 'references')
SKIP_FOLDERS = {'node_modules', '__pycache__'}
GROUP_SIZE = 2
FEW_FUNCTIONS = 5
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFS = (*FUNCTIONS, ast.ClassDef)
WHOLE_MODULE = {'setUpModule', 'tearDownModule', 'load_tests'}
# Neither variable lets a partial clone contact its remote for an object it lacks (older git knows only the second).
OFFLINE = {'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': ''}
SEGMENT = r'(?!\.{1,2}/)[A-Za-z0-9._-]+'
READ_FOLDER = rf'(?:{SEGMENT}|\*\*?)/'
READS = re.compile(rf'^# select-tests: reads ({SEGMENT}/(?:{READ_FOLDER})*(?:\*(?:\.[A-Za-z0-9]+)?)?)[ \t]*$', re.M)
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


def read_patterns(text):
    for selector in READS.findall(text):
        glob = re.escape(selector).replace(r'\*\*/', r'(?:[^/]+/)*').replace(r'\*', r'[^/]*')
        yield re.compile(r'\A' + glob + ('' if selector.endswith('/') else r'\Z'))


def selected(root, changed, modules=None, index=None):
    """Return ({module name: changed paths that selected it}, changed paths no module names). `modules` and `index`
    default to the working folder's test modules and copy index; `selected_at` passes a commit's."""
    modules = test_modules(root) if modules is None else modules
    index = copy_index(root) if index is None else index
    reads = {name: tuple(read_patterns(text)) for name, text in modules.items()}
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
        hits.update(name for name, folders in reads.items()
                    if any(folder.match(copy) for folder in folders for copy in every))
        for name in hits:
            chosen.setdefault(name, []).append(path)
        if not hits:
            unnamed.append(path)
    return chosen, unnamed


def direct_references(text):
    """Find module names and path strings used by imports, file reads and script runners."""
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError, RecursionError):
        return set(), set()
    bindings, imports, paths = {}, set(), set()
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    bindings.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
            imports.update(alias.name for alias in node.names)

    def strings(expr):
        pending, seen = [expr], set()
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.value
            if isinstance(node, ast.Name):
                pending.extend(bindings.get(node.id, ()))
            pending.extend(ast.iter_child_nodes(node))

    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, 'attr', getattr(node.func, 'id', ''))
        if name in {'import_module', '__import__', 'run_module'}:
            for arg in node.args[:1]:
                imports.update(strings(arg))
        if isinstance(node.func, ast.Attribute) and name in {'open', 'read_bytes', 'read_text'}:
            paths.update(strings(node.func.value))
        positions = USE_ARGUMENTS.get(name)
        if positions is not None:
            position, keyword = positions
            args = node.args[position:position + 1]
            args += [arg.value for arg in node.keywords if arg.arg == keyword]
            for arg in args:
                paths.update(strings(arg))
    return {name.rsplit('.', 1)[-1] for name in imports}, paths


USE_ARGUMENTS = {
    'open': (0, 'file'),
    'spec_from_file_location': (1, 'location'),
    'SourceFileLoader': (1, 'path'),
    'run_path': (0, 'path_name'),
    'Popen': (0, 'args'),
    'run': (0, 'args'),
    'call': (0, 'args'),
    'check_call': (0, 'args'),
    'check_output': (0, 'args'),
    'run_script': (0, 'script'),
    'run_cli': (0, 'script'),
}


def direct_modules(reasons, modules, index):
    """Classify CLI results without changing the full text-based selection."""
    direct = set()
    for module, changed in reasons.items():
        text = modules[module]
        imports, strings = direct_references(text)
        reads = tuple(read_patterns(text))
        for path in changed:
            pure = PurePosixPath(path)
            every = copies(path, index)
            path_patterns = [pattern for copy in every for pattern in patterns(copy)[:2 if pure.suffix == '.py' else 1]]
            if (path == f"tests/{module.removeprefix('tests.')}.py"
                    or pure.suffix == '.py' and pure.stem in imports
                    or any(folder.match(copy) for copy in every for folder in reads)
                    or any(pattern.search(value) for pattern in path_patterns for value in strings)):
                direct.add(module)
                break
    return direct


COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
TEST_FILE = re.compile(r'tests/test_[^/]*\.py')


def tree_files(root, commit):
    """{path: blob id} of the regular files in a commit's tree, read from local objects only; ValueError when the
    clone cannot list it. Links and submodules are left out."""
    if not COMMIT.fullmatch(commit or ''):
        raise ValueError('bad commit')
    env = run_env.environment()
    env.update(OFFLINE)
    try:
        done = subprocess.run(['git', 'ls-tree', '-r', '-z', '--full-tree', commit], cwd=root, capture_output=True,
                              timeout=60, check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('git ls-tree failed') from None
    if done.returncode:
        raise ValueError('the clone does not hold ' + commit[:12])
    files = {}
    for entry in done.stdout.split(b'\0'):
        meta, tab, name = entry.partition(b'\t')
        fields = meta.split(b' ')
        if tab and len(fields) == 3 and fields[0] in (b'100644', b'100755') and fields[1] == b'blob':
            files[name.decode('utf-8', 'replace')] = fields[2].decode('ascii')
    return files


def blob_texts(root, blobs):
    """{path: text} for {path: blob id}, read in one `git cat-file --batch`; ValueError when it fails."""
    if not blobs:
        return {}
    env = run_env.environment()
    env.update(OFFLINE)
    ids = list(dict.fromkeys(blobs.values()))
    try:
        done = subprocess.run(['git', 'cat-file', '--batch'], cwd=root, input=''.join(i + '\n' for i in ids).encode(),
                              capture_output=True, timeout=120, check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('git cat-file failed') from None
    if done.returncode:
        raise ValueError('git cat-file failed')
    out, at, texts = done.stdout, 0, {}
    for blob in ids:
        end = out.index(b'\n', at)
        header = out[at:end].split(b' ')
        if len(header) != 3 or header[0].decode('ascii', 'replace') != blob or header[1] != b'blob':
            raise ValueError('object missing')
        size = int(header[2])
        texts[blob] = out[end + 1:end + 1 + size].decode('utf-8', 'replace')
        at = end + 1 + size + 1
    return {path: texts[blob] for path, blob in blobs.items()}


def index_of(paths):
    """The copy index (`copy_index`) of a list of repository paths."""
    index = {}
    for path in sorted(paths):
        pure = PurePosixPath(path)
        if any(part.startswith('.') or part in SKIP_FOLDERS for part in pure.parts[:-1]):
            continue
        if pure.parent.name in COPY_FOLDERS:
            index.setdefault(pure.name, []).append(path)
    return index


def modules_at(root, commit, files=None):
    """{module name: text} of the test modules in a commit's tree."""
    files = tree_files(root, commit) if files is None else files
    texts = blob_texts(root, {path: blob for path, blob in files.items() if TEST_FILE.fullmatch(path)})
    return {f'tests.{PurePosixPath(path).stem}': text for path, text in sorted(texts.items())}


def selected_at(root, commit, changed):
    """`selected` against a commit's tree instead of the working folder (the merge check reads a pull request's head
    this way); ValueError when the clone cannot read that tree."""
    files = tree_files(root, commit)
    return selected(root, changed, modules_at(root, commit, files), index_of(files))


def git_text(root, *argv):
    """The output of a read-only git command, or None on any failure."""
    env = run_env.environment()
    env.update(OFFLINE)
    try:
        done = subprocess.run(['git', *argv], cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              timeout=60, check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def changed_functions(merge_base, root, path):
    """{(file text, class or '', function, which of that name)} for every function of a module or of its top-level classes that holds a
    changed line of a Python file, on both sides of the change; the text stands for the file, so identical copies
    count once. None when a changed line is outside them or the file cannot be read. Both texts are raw (the blob and
    the file), so no git filter or diff driver runs."""
    current = Path(root) / path
    if not path.endswith('.py') or current.is_symlink():
        return None
    before = git_text(root, 'cat-file', 'blob', f'{merge_base}:{path}')
    try:
        after = current.read_text(encoding='utf-8')
        texts = [before.splitlines(), after.splitlines()]
        trees = [ast.parse('\n'.join(text)).body for text in texts]
    except (AttributeError, OSError, RecursionError, SyntaxError, ValueError):
        return None
    found = set()
    for tag, *spans in difflib.SequenceMatcher(None, *texts, autojunk=False).get_opcodes():
        for text, tree, span in () if tag == 'equal' else zip(texts, trees, (spans[:2], spans[2:])):
            for number in range(span[0] + 1, span[1] + 1):
                if not text[number - 1].strip():
                    continue
                owner = holder(tree, number)
                inner = holder(owner.body, number) if isinstance(owner, ast.ClassDef) else owner
                if not isinstance(inner, FUNCTIONS) or inner is owner and owner.name.startswith('__'):
                    return None
                twins = [node for node in (tree if inner is owner else owner.body) if getattr(node, 'name', None) == inner.name]
                found.add((after, '' if inner is owner else owner.name, inner.name, twins.index(inner)))
    return found


def first_line(node):
    return min([node.lineno, *(item.lineno for item in getattr(node, 'decorator_list', ()))])


def holder(body, number):
    """The function or class of `body` that holds line `number`, its decorators included, or None."""
    return next((node for node in body if isinstance(node, DEFS) and first_line(node) <= number <= node.end_lineno), None)


def statements(text):
    """[(top-level statement, its words)], decorators included."""
    lines = text.split('\n')
    return [(node, set(re.findall(r'\w+', '\n'.join(lines[first_line(node) - 1:node.end_lineno])))) for node in ast.parse(text).body]


def command_line(test):
    """Whether a condition is exactly `__name__ == '__main__'`."""
    return (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
            and getattr(test.left, 'id', None) == '__name__' and getattr(test.comparators[0], 'value', None) == '__main__')


def bound(node, words):
    """The names `node`, a statement that mentions one of `words`, makes as good as that word; None when unknown."""
    if isinstance(node, DEFS):
        return {node.name}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {item.asname or item.name for item in node.names if words & {item.asname, *item.name.split('.')}}
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        stores = [item for item in ast.walk(node) if isinstance(getattr(item, 'ctx', None), ast.Store)]
        if all(isinstance(item, (ast.Name, ast.Tuple, ast.List)) for item in stores):
            return {item.id for item in stores if isinstance(item, ast.Name)}
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return set()  # a docstring
    if isinstance(node, ast.If) and not node.orelse and command_line(node.test):
        return set()  # the module's own command line
    return None


def test_cases(classes):
    """{class name: True for a test case, False for another class, None when that is unknown}."""
    known = {}
    for node in classes:
        known[node.name] = None if node.name in known else False
    unclear = {name for name, value in known.items() if value is None}
    for _ in known:
        before = dict(known)
        for node in classes:
            if node.name in unclear:
                continue
            bases = [getattr(base, 'attr', getattr(base, 'id', '')) for base in node.bases]
            kinds = [True if base.endswith('TestCase') else known[base] if base in known else
                     False if hasattr(builtins, base) else None for base in bases]
            known[node.name] = True if True in kinds else None if None in kinds else False
        if known == before:
            break
    return known


def test_classes(root, module, names):
    """The module's test classes that name one of `names`, or the module itself when all of them do; empty when none
    does, the module cannot be read or the names reach code whose effect is unknown."""
    folder = Path(root) / 'tests'
    files = {}
    for path in sorted(folder.rglob('*.py')):
        if not path.is_symlink() and path.is_file():
            files.setdefault(path.parent.name if path.stem == '__init__' else path.stem, []).append(path)
    start = folder / f"{module.split('.', 1)[1]}.py"
    sources, pending = {}, [start]
    try:
        while pending:
            path = pending.pop()
            if path not in sources:
                text = path.read_text(encoding='utf-8')
                sources[path] = statements(text)
                pending.extend(item for stem in set(re.findall(r'\w+', text)) & set(files) for item in files[stem])
    except (OSError, RecursionError, SyntaxError, ValueError):
        return []
    own = sources[start]
    every = [item for source in sources.values() for item in source]
    words, size = set(names), 0
    while len(words) > size:
        size = len(words)
        for node, said in every:
            if said & words:
                more = bound(node, words)
                if more is None:
                    return []
                words |= more
    known = test_cases([node for node, _ in every if isinstance(node, ast.ClassDef)])
    imported = {item.asname or item.name for node, _ in own if isinstance(node, ast.ImportFrom) for item in node.names}
    mine = [node.name for node, _ in own if isinstance(node, ast.ClassDef)]
    bindings = [name for node, said in own if said & words for name in bound(node, words)]
    if words & WHOLE_MODULE or any(bindings.count(name) > 1 for name in mine) or any(known.get(name, False) is not False for name in words & imported) \
            or any(known[name] is None for name in mine if name in words):
        return []
    cases = [name for name in mine if known[name]]
    hits = [name for name in cases if name in words]
    return [module] if hits == cases and hits else [f'{module}.{name}' for name in hits]


def class_hints(base, root, reasons):
    """The test names to rerun while fixing, one list per module whose changes touch few functions; empty when that
    is every selected module whole."""
    merge_base = (git_text(root, 'merge-base', base, 'HEAD') or '').split('\n')[0]
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', merge_base):
        return []
    touched = {path: changed_functions(merge_base, root, path) for path in sorted({p for paths in reasons.values() for p in paths})}
    hints = []
    for module, paths in sorted(reasons.items()):
        found = [touched[path] for path in paths]
        if None in found or not 0 < len(set().union(*found)) <= FEW_FUNCTIONS:
            continue
        # A method of a class in `tests/` is reached by running the class, whatever the method is called.
        names = {name for path in paths for _, owner, function, _ in touched[path]
                 for name in ((owner,) if owner and path.startswith('tests/') else (owner, function))
                 if name and not name.startswith('__')}
        hints.append(test_classes(root, module, names))
    hints = [names for names in hints if names]
    return [] if hints == [[module] for module in sorted(reasons)] else hints


def groups(modules):
    return [modules[i:i + GROUP_SIZE] for i in range(0, len(modules), GROUP_SIZE)]


def main(argv=None):
    parser = argparse.ArgumentParser(description='List test modules that read files changed since a base.')
    parser.add_argument('--base', default='origin/main')
    parser.add_argument('--full', action='store_true', help='print every module and suggested command')
    parser.add_argument('--all', action='store_true', help='list the full suite without reading a diff')
    args = parser.parse_args(argv)
    root = os.getcwd()
    if args.all:
        modules = sorted(test_modules(root))
        if modules:
            print(*modules, sep='\n')
            print()
            for group in groups(modules):
                print('python3 -m unittest ' + ' '.join(group))
        return 0
    if not REF.fullmatch(args.base) or '..' in args.base:
        print('select_tests: refused base', file=sys.stderr)
        return 2
    try:
        changed = changed_files(args.base, root)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        print('select_tests: git diff failed; run from the repository root with a known base', file=sys.stderr)
        return 2
    if not changed:
        print('no changed files')
        return 0
    texts, index = test_modules(root), copy_index(root)
    reasons, unnamed = selected(root, changed, texts, index)
    modules = sorted(reasons)
    direct = direct_modules(reasons, texts, index)
    mentions = sorted(reasons.keys() - direct)
    items = [(name, False) for name in sorted(direct)]
    if direct:
        items.append(('', False))
        items.extend(('python3 -m unittest ' + ' '.join(group), False) for group in groups(sorted(direct)))
    if modules:
        if not direct:
            items.append(('No direct test modules.', False))
        items.extend([('', False), ('Run the first list while working. The full suite covers the rest.', True)])
    if mentions:
        items.extend([('', False), ('Mention only:', True)])
        items.extend((name, False) for name in mentions)
        items.append(('', False))
        items.extend(('python3 -m unittest ' + ' '.join(group), False) for group in groups(mentions))
    items.extend((f'no test names: {path}', True) for path in unnamed)
    try:
        hints = class_hints(args.base, root, {module: reasons[module] for module in direct}) if direct else []
    except Exception:  # noqa: BLE001 - the suggestion is optional: whatever stops it leaves the module list as the answer
        hints = []
    if hints:
        items.append(('', False))
        items.append(('While fixing, rerun only the classes that name the changed functions; '
                      'run the modules once at the end:', False))
        items.extend(('python3 -m unittest ' + ' '.join(names), False) for names in hints)
    if not args.full and sum(len(line.encode()) + 1 for line, _ in items) > REPORT_LIMIT:
        items.insert(0, (f'selected: {len(modules)} test modules; {len(unnamed)} paths without named tests', True))
    for line in bounded_lines(items, full=args.full):
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
