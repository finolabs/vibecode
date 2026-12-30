"""Package G documentation and script-launch acceptance oracles."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]


# Exact argv shapes for existing mechanical workers, scoped to file and function.
# A mention of git, __file__, REFRESH or --version grants no exemption.
MECHANICAL = {
    ('record.py', 'git'): ("['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=" + '/' + "dev/null', '-c', 'core.untrackedCache=false', '-C', str(checkout), *args]", 'child_environment()'),
    # Host-role observation permits only local status, HEAD and ignore queries without locks or lazy fetches.
    ('auto_gate_bash.py', 'git'): (
        "[program, '--no-optional-locks', '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false', "
        "'-c', 'core.hooksPath=/dev/null', '-C', os.fspath(checkout.root), *args]", 'env'),
    ('instructions_write.py', 'git_top'): ("['git', 'rev-parse', '--show-toplevel']", 'env'),
    ('nav_state.py', 'collect_git_evidence'): ("[git, '-c', 'log.showSignature=false', '-c', 'core.fsmonitor=false', '-C', os.path.abspath(repo_root), 'log', '--no-show-signature', '--no-color', '--no-ext-diff', '--no-textconv', '--format=%H%x09%s', f'--since={since}']", 'env'),
    ('post_review.py', 'gh_call'): ('[executable, *args]', 'gh_environment()'),
    # Read process working folders with a fixed system tool and locale.
    ('ledger.py', 'process_cwd_reason'): ("[lsof, '-nP', '-d', 'cwd', '-F0n']", "{'LC_ALL': 'C'}"),
    ('ledger.py', 'spawn_cleanup'): ("[sys.executable, '-I', str(Path(__file__).resolve()), 'clean-worktrees', '--background', '--checkout', target]", None),
    ('merge_notice_hook.py', 'start_cleanup'): ("[sys.executable, '-I', str(LEDGER), 'clean-worktrees', '--background', '--checkout', cwd]", None),
    # The shadow event drain after a dispatch ends: a fixed worker with an empty environment (docs/specs/advisor-goal-and-verify.md).
    ('delegate_env.py', 'start_event_drain'): ("[sys.executable, '-I', str(script), ident]", '{}'),
    ('update_check.py', 'start_fetch'): ("[sys.executable, '-I', str(Path(__file__).resolve()), '--fetch']", None),
    ('check-references.py', 'documents'): ("['git', 'ls-files', '--cached', '-z', '--', ':(glob)skills/*/**/*.md', ':(glob)agents/*.md', ':(glob)rules/*.md', ':(glob)*.md', ':(glob)docs/**/*.md']", None),
    ('check-references.py', 'check_skill_inventory'): ("['git', 'ls-files', '--cached', '-z']", None),
    ('check-references.py', 'check_install_names'): ("['git', 'ls-files', '--cached', '-z']", None),
    ('review_pr.py', 'run_gh'): ("['gh', *args]", None),
    ('auto_merge.py', 'gh'): ("['gh', *args]", None),
    ('merge_check.py', 'checkout_origin'): ("['git', '-c', 'core.fsmonitor=false', '-C', str(root), 'remote', 'get-url', *mode, '--all', 'origin']", 'env'),
    # The merge binding: the fixed trusted Git, never a PATH search (docs/specs/dashboard-metrics.md).
    ('auto_merge.py', 'binding_origin'): ("[git, '-c', 'core.fsmonitor=false', '-C', str(root), 'remote', 'get-url', *mode, '--all', 'origin']", 'env'),
    # The recorded, owner-checked `srt` before a wrapped run, with the run's own allowlisted environment.
    ('sandbox_policy.py', 'probe'): ('[srt, *args]', 'env'),
    # The self-test of a wrapped Claude run: the run's own program and allowlisted environment, fixed arguments.
    ('sandbox_self_test.py', 'output'): ('argv', 'env'),
    # The doctor imports the auto gate with the hook launcher's Python and a fixed environment.
    ('checkup.py', 'auto_gate_evidence'): (
        '[python, "-I", "-B", "-c", GATE_LOAD, str(scripts)]',
        '{"HOME": str(dr.account_home()), "PATH": "/usr/bin:/bin"}'),
    # A fixed system program with an empty environment: no Python call removes a macOS access list.
    ('sandbox_policy.py', 'unlock'): ("['/bin/chmod', '-h', '-N', str(path)]", '{}'),
    # Exclude a newly created output store from Time Machine on macOS.
    ('output_store.py', 'open_store'): ('["/usr/bin/tmutil", "addexclusion", str(path / STORE)]', '{}'),
    ('agent_scan.py', 'inventory'): ("[executable, '--version']", None),
    ('test_summary.py', '_git'): ("['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=" + '/' + "dev/null', '-c', 'core.untrackedCache=false', '-C', str(checkout), *args]", 'record.child_environment()'),
    # Worktree inspection skips optional index writes and lazy fetches, including in dry runs.
    ('worktree_sweep.py', 'git'): ("['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=" + '/' + "dev/null', '-c', 'core.untrackedCache=false', *settings, '-C', str(checkout), *args]", '{**child_environment(), "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}'),
    # The one lookup that sees HOME: the global ignore file, read with a fixed argv.
    ('worktree_sweep.py', 'excludes_file'): ("['git', 'config', '--global', '--null', '--path', '--get', 'core.excludesFile']", 'env'),
    ('worktree_sweep.py', 'run_gh'): ("['gh', *args]", 'env'),
    # A fixed argv in an empty repository of its own, with an environment built from PATH alone (docs/specs/review-carry.md E).
    ('review_carry.py', 'run'): ("['git', f'--git-dir={self.folder}', '-c', 'core.commitGraph=false', *argv]", 'self.env'),
    # The route note's bounded reads: the same empty repository and environment as review carry (docs/specs/route-evidence.md C).
    ('merge_check.py', 'route_git'): ("['git', f'--git-dir={objects.folder}', '-c', 'core.commitGraph=false', *argv]", 'objects.env'),
    # Lightweight CI's fixed local Git query, with PATH and HOME only (2fd4d5d2).
    ('checks_list.py', 'git_query'): ("['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=" + '/' + "dev/null', '-C', str(root), *args]", 'env'),
    # The up-to-date doctor's read-only `gh api` GET (b78dcea7).
    ('uptodate_doctor.py', 'run_gh'): ('["gh", "api", *args]', None),
    # The A/B helper: Git on the owner's checkout for its export (docs/specs/ab-eval.md).
    ('ab_eval.py', 'git'): ("['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=" + '/' + "dev/null', '-C', str(folder), *args]", 'env'),
}
OWN_ENV = {'quota_probe.py', 'agent_processes.py'}


def expression(source):
    return ast.dump(ast.parse(source, mode='eval').body) if source is not None else None


def unsafe_launches(source, filename=''):
    """Inspect launch ASTs and env bindings; unknown launches fail closed."""
    tree = ast.parse(source)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    comprehensions = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    parents, aliases = {}, {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module in {'subprocess', 'os', 'run_env'}:
            for alias in node.names:
                aliases[alias.asname or alias.name] = node.module + '.' + alias.name

    def target(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return target(node.value) + '.' + node.attr
        return ''

    def scope(node):
        while node in parents and not isinstance(node, functions):
            node = parents[node]
        return node

    def binding_scope(node, walrus=False):
        while node in parents:
            parent = parents[node]
            # Defaults and decorators belong to the surrounding scope.
            if isinstance(parent, functions + (ast.ClassDef,)) and node in parent.body:
                return parent
            if isinstance(parent, ast.Lambda) and node is parent.body:
                return parent
            if isinstance(parent, comprehensions) and not walrus:
                return parent
            node = parent
        return node

    bindings, redirects = {}, {}
    for node, parent in parents.items():
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            value = parent.value if isinstance(parent, ast.Assign) else None
            names = (node.id,)
        elif isinstance(node, ast.arg):
            names, value = (node.arg,), None
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = tuple(alias.asname or alias.name.split('.')[0] for alias in node.names)
            value = None
        elif isinstance(node, functions + (ast.ClassDef, ast.ExceptHandler, getattr(ast, 'pattern', ()))):
            name = getattr(node, 'name', None) or getattr(node, 'rest', None)
            names, value = (name,) if name else (), None
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            block = binding_scope(node)
            for name in node.names:
                redirects[block, name] = node
            continue
        else:
            continue
        block = (parents[parent] if isinstance(node, ast.arg)
                 else binding_scope(node, walrus=isinstance(parent, ast.NamedExpr)))
        for name in names:
            bindings.setdefault((block, name), []).append(value)

    def environment_call(env):
        if not isinstance(env, ast.Call):
            return False
        if target(env.func) == 'run_env.environment':
            return True
        if filename in {'run_env.py', 'delegate_env.py'} and target(env.func) == 'environment':
            builder = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'environment'), None)
            return builder is not None and (filename == 'run_env.py' or any(
                isinstance(n, ast.Return) and isinstance(n.value, ast.Call)
                and target(n.value.func) == 'run_env.environment' for n in ast.walk(builder)))
        return False

    def enclosing_functions(block):
        while block is not tree:
            block = binding_scope(block)
            if block is tree or isinstance(block, functions):
                yield block

    def closure_environment(call, block, name):
        if binding_scope(call) is not block or (block, name) in bindings or (block, name) in redirects:
            return False
        for outer in enclosing_functions(block):
            if (outer, name) in redirects or (outer is tree and (tree, '*') in bindings):
                return False
            values = bindings.get((outer, name))
            if values is None:
                continue
            # Writes through global or nonlocal can also change the captured value.
            for (writer, written_name), declaration in redirects.items():
                if written_name != name or (writer, name) not in bindings:
                    continue
                if isinstance(declaration, ast.Global):
                    if outer is tree:
                        return False
                elif outer is next((scope for scope in enclosing_functions(writer)
                                    if scope is not tree and (scope, name) in bindings
                                    and (scope, name) not in redirects), None):
                    return False
            # A closure may run after any of the enclosing assignments.
            return all(environment_call(value) for value in values)
        return False

    bad = []
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = target(call.func)
        if not (name in {'subprocess.run', 'subprocess.Popen', 'subprocess.call',
                         'subprocess.check_call', 'subprocess.check_output',
                         'subprocess.getoutput', 'subprocess.getstatusoutput', 'os.system', 'os.popen'}
                or name.startswith(('os.exec', 'os.spawn'))):
            continue
        block = scope(call)
        function = block.name if isinstance(block, functions) else ''
        env = next((k.value for k in call.keywords if k.arg == 'env'), None)
        expected = MECHANICAL.get((filename, function))
        command = ast.dump(call.args[0]) if call.args else None
        mechanical = (expected is not None and command == expression(expected[0])
                      and (ast.dump(env) if env is not None else None) == expression(expected[1]))
        # execve's environment is positional, unlike subprocess's env keyword.
        if name in {'os.execve', 'os.execvpe'} and len(call.args) >= 3:
            env = call.args[2]
        helper = False
        if isinstance(env, ast.Name):
            # Keep the existing last-assignment rule for launches in the assigning scope.
            local = [node for node in ast.walk(block) if isinstance(node, ast.Assign)
                     and node.lineno < call.lineno and scope(node) is block
                     and any(isinstance(t, ast.Name) and t.id == env.id for t in node.targets)]
            if local:
                env = max(local, key=lambda n: n.lineno).value
            else:
                helper = closure_environment(call, block, env.id)
                env = None
        helper = helper or environment_call(env)
        own = ((filename, function) == ('quota_probe.py', 'command')
               and env is not None and ast.dump(env) == expression('environment(agent, launch, folder)'))
        # The context probe reuses the quota probe's allowlisted environment builder unchanged.
        own |= ((filename, function) == ('context_snapshot.py', 'run_program')
                and env is not None and ast.dump(env) == expression('qp.environment(host, launch, folder)'))
        own |= ((filename, function) == ('agent_processes.py', '_run')
                and isinstance(env, ast.Dict) and {k.value for k in env.keys if isinstance(k, ast.Constant)} == {'PATH', 'LC_ALL'}
                and len(env.keys) == 2)
        shell = any(k.arg == 'shell' and not (isinstance(k.value, ast.Constant) and k.value.value is False)
                    for k in call.keywords)
        if shell or not (mechanical or helper or own):
            bad.append(call.lineno)
    return bad


# The review gate keeps its pre-release byte limit. All documents use the general line limits.
SIZE_LIMITS = {
    'skills/coding-router/SKILL.md': 10306,  # Measured with the expanded host Markdown role and release advisories.
    'skills/review-gate/SKILL.md': 11750,
}


class RunHygieneTest(unittest.TestCase):
    def test_log_size_rule_names_both_limits_together(self):
        spec = (ROOT / 'docs/specs/run-hygiene.md').read_text()
        self.assertIn('(over 8 MiB or the 250,000-pair per-pass limit)', spec)

    def test_scripts_start_delegates_and_tests_only_through_run_env(self):
        paths = [*(ROOT / 'scripts').glob('*.py'), *(ROOT / 'skills').glob('*/scripts/*.py')]
        for path in paths:
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertEqual(unsafe_launches(path.read_text(), path.name), [])

    def test_launch_oracle_catches_new_dynamic_and_literal_commands(self):
        for source in ("import subprocess\nsubprocess.run(['codex','exec'])",
                       "import subprocess\ndef test(argv):\n subprocess.Popen(argv)",
                       "import os\nos.system('python -m unittest')"):
            self.assertTrue(unsafe_launches(source))
        self.assertEqual(unsafe_launches('import run_env,subprocess\nsubprocess.run(argv,env=run_env.environment())'), [])

    def test_launch_oracle_rejects_substring_baits_and_aliases(self):
        for command in ("['codex', '--version']", "['python', 'git']", "[REFRESH, 'codex']",
                        "['python', __file__]", "['sh', '-c', 'gh']"):
            self.assertTrue(unsafe_launches('import subprocess\nsubprocess.run(' + command + ')'))
        for source in ("from subprocess import Popen as start\nstart(argv)",
                       "import subprocess as sp\nsp.run(argv)",
                       "from os import execve as start\nstart(path, argv, inherited)",
                       "import os\nos.execve(path, argv, inherited)",
                       "import run_env, subprocess\ndef bad(argv):\n env = inherited\n subprocess.run(argv, env=env)\ndef unrelated():\n return run_env.environment()"):
            self.assertTrue(unsafe_launches(source))

    def test_launch_oracle_accepts_environment_from_enclosing_scopes(self):
        assignment = 'env = run_env.environment()\n'
        launch = 'subprocess.run(argv, env=env)\n'
        imports = 'import run_env, subprocess\n'
        for source in (
            'def outer():\n ' + assignment + ' def inner():\n  ' + launch,
            'def outer():\n ' + assignment + ' def middle():\n  async def inner():\n   ' + launch,
            assignment + 'def outer():\n def inner():\n  ' + launch,
            'def outer():\n ' + assignment + ' def inner():\n  ' + launch + ' ' + assignment,
            'def outer():\n def inner():\n  ' + launch + ' ' + assignment,
            'def outer():\n env = inherited\n def inner():\n  ' + assignment + '  ' + launch + '  env = inherited\n',
        ):
            with self.subTest(source=source):
                self.assertEqual(unsafe_launches(imports + source), [])

    def test_launch_oracle_rejects_unsafe_enclosing_environment_bindings(self):
        assignment = ' env = run_env.environment()\n'
        launch = '  subprocess.run(argv, env=env)\n'
        outer = 'def outer():\n'
        inner = ' def inner():\n'
        for source in (
            outer + ' env = inherited\n' + assignment + inner + launch,
            outer + assignment + inner + launch + ' env = inherited\n',
            outer + ' env = os.environ\n' + inner + launch,
            outer + assignment + ' def inner(env):\n' + launch,
            'def outer(env):\n' + assignment + inner + launch,
            assignment.lstrip() + outer + ' env = inherited\n' + inner + launch,
            outer + inner + launch,
            outer + assignment + inner + '  nonlocal env\n' + launch,
            outer + assignment + inner + launch + '  env = inherited\n',
            outer + assignment + inner + launch + ' def reset():\n  nonlocal env\n  env = inherited\n',
        ):
            with self.subTest(source=source):
                self.assertTrue(unsafe_launches('import os, run_env, subprocess\n' + source))
        for binding in ('for env in entries: pass', 'with manager() as env: pass',
                        'env, other = entries', 'del env', 'env |= other', 'import other as env'):
            with self.subTest(binding=binding):
                self.assertTrue(unsafe_launches('import run_env, subprocess\n' + outer + assignment
                                                + inner + launch + ' ' + binding + '\n'))

    def test_mechanical_allowlist_is_scoped_and_exact(self):
        for (filename, function), (argv, env) in MECHANICAL.items():
            source = 'import subprocess\ndef ' + function + '():\n subprocess.run(' + argv
            source += (', env=' + env if env else '') + ')'
            self.assertEqual(unsafe_launches(source, filename), [])
            self.assertTrue(unsafe_launches(source, 'unknown.py'))
            changed = source.replace('subprocess.run(' + argv, "subprocess.run(['codex', 'exec']")
            self.assertTrue(unsafe_launches(changed, filename))
        for source, filename in (("import subprocess\ndef command():\n subprocess.Popen(argv)", 'quota_probe.py'),
                                 ("import subprocess\ndef _run():\n subprocess.Popen(argv)", 'agent_processes.py')):
            self.assertTrue(unsafe_launches(source, filename))

    def test_scoped_exceptions_build_their_own_allowlisted_environments(self):
        self.assertEqual(OWN_ENV, {'quota_probe.py', 'agent_processes.py'})
        paths = [*(ROOT / 'scripts').glob('*.py'), *(ROOT / 'skills').glob('*/scripts/*.py')]
        checked = set()
        for path in paths:
            if path.name not in OWN_ENV:
                continue
            checked.add(path.name)
            tree = ast.parse(path.read_text())
            with self.subTest(path=str(path.relative_to(ROOT))):
                if path.name == 'quota_probe.py':
                    builder = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'environment')
                    # Execute only the builder with synthetic dependencies. It cannot
                    # access the process environment, account files or real data roots.
                    namespace = {'Path': Path, 'SYSTEM_PATH': '/' + 'synthetic/bin',
                                 'dr': SimpleNamespace(account_home=lambda: Path('/' + 'synthetic/home')),
                                 'os': SimpleNamespace(getuid=lambda: 123),
                                 'pwd': SimpleNamespace(getpwuid=lambda uid: SimpleNamespace(pw_name='fixture'))}
                    exec(compile(ast.Module(body=[builder], type_ignores=[]), '<synthetic-builder>', 'exec'), namespace)
                    launch = ['/synthetic/bin/claude']
                    expected = {'HOME', 'PATH', 'USER', 'LANG', 'FNL_METRICS', 'FNL_UPDATE_CHECK', 'FNL_AFK_STOP', 'FNL_AFK_PERMIT', 'FNL_PROOF_NUDGE'}
                    self.assertEqual(set(namespace['environment']('claude', launch)), expected)
                    self.assertEqual(set(namespace['environment']('claude', launch, '/synthetic/config')),
                                     expected | {'CLAUDE_CONFIG_DIR'})
                else:
                    builder = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_run')
                    launch = next(n for n in ast.walk(builder) if isinstance(n, ast.Call)
                                  and ast.unparse(n.func) == 'subprocess.Popen')
                    env = next(k.value for k in launch.keywords if k.arg == 'env')
                    self.assertEqual(set(ast.literal_eval(env)), {'PATH', 'LC_ALL'})
        self.assertEqual(checked, OWN_ENV)

    def test_setup_individual_neutral_consent_names_only(self):
        text = (ROOT / 'skills/setup/references/features/delegation.md').read_text()
        for expected in ('it saves nothing under the one approval', 'names only, never values',
                         'KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL, SESSIONID or SESSID anywhere',
                         'PASS, PASSWD, PASSPHRASE, AUTH, COOKIE, COOKIES, SESSION or PRIVATE as a complete',
                         'underscore-delimited part', 'ask G4 separately',
                         'Let <agent family> receive the value of <VARIABLE_NAME> when it starts?', 'neutral Yes and No with none preselected',
                         'only an explicit Yes', '; approved: yes'):
            self.assertIn(expected, text)

    def test_lesson_report_and_every_dispatch_family(self):
        lesson = (ROOT / 'skills/tidy/SKILL.md').read_text()
        self.assertIn('Corrected-lesson example: on 2026-11-07 a delegated test assertion dumped the process environment', lesson)
        references = ROOT / 'skills/delegate/references'
        agents = '\n'.join(path.read_text() for path in [references / 'agents.md', *sorted((references / 'agents').glob('*.md'))])
        for family, name in (('claude', 'claude-code'), ('codex', 'codex'), ('antigravity', 'antigravity')):
            # The one launch form, in this order on one line; only optional `[--flag <value>]` parts may sit between.
            form = (rf'`python3 -I <wrapper> --family {family} --dispatch-id <id> --hard-cap-minutes <minutes>'
                    r'(?: \[[^\]\n]*\])* --brief-file <brief-file> --save-log -- ')
            self.assertRegex((references / f'agents/{name}.md').read_text(), form)
        for expected in ('brief_check.py', 'agybird runner', 'environment-only',
                         'in-session subagents are not covered', 'never by a hook'):
            self.assertIn(expected, agents)
        for path in (ROOT / 'scripts').glob('*hook*.py'):
            self.assertNotIn('delegate_env', path.read_text())

    def test_new_script_copies_are_explicit_ci_groups(self):
        from tests.test_shared_copies import ci_copy_groups
        groups = ci_copy_groups()
        # handoff, status and coding-router ship run_env.py with the settings reader since 514a307a.
        for name, skills in {'run_env.py': ['delegate', 'verify', 'setup', 'update', 'handoff', 'review-gate', 'status',
                                            'tidy', 'coding-router'],
                             'delegate_env.py': ['delegate'], 'log_scan.py': ['delegate'],
                             'secret_patterns.py': ['delegate', 'handoff'],
                             'brief_check.py': ['handoff']}.items():
            self.assertIn([f'scripts/{name}', *[f'skills/{s}/scripts/{name}' for s in skills]], groups)

    def test_brief_check_copies_match(self):
        self.assertTrue((ROOT / 'scripts/brief_check.py').read_bytes()
                        == (ROOT / 'skills/handoff/scripts/brief_check.py').read_bytes(),
                        'brief_check.py copies differ')

    def test_touched_skill_documents_respect_setup_size_limits(self):
        # Apply the spec's limits to touched skill bodies, feature docs and new reference text. The full paths let
        # `select_tests.py` choose this module when one of them changes.
        for relative in ('skills/setup/SKILL.md', 'skills/delegate/SKILL.md', 'skills/handoff/SKILL.md', 'skills/tidy/SKILL.md', 'skills/verify/SKILL.md', 'skills/setup/references/features/delegation.md',
                         'skills/plugin-packaging/SKILL.md', 'skills/plugin-packaging/references/directories.md',
                         'skills/plugin-packaging/references/directory-anthropic.md', 'skills/open-source-review/SKILL.md',
                         'skills/open-source-review/references/repository-settings.md',
                         'skills/open-source-review/references/plugin-packages.md',
                         'skills/open-source-review/references/community-files.md',
                         'skills/status/SKILL.md', 'skills/review-gate/SKILL.md', 'skills/coding-router/SKILL.md'):
            path = ROOT / relative
            text = path.read_text()
            skill = path.name == 'SKILL.md'
            size = SIZE_LIMITS.get(relative, 10000 if skill else 8000)
            self.assertLessEqual(len(text.encode()), size, relative)
            self.assertLessEqual(len(text.splitlines()), 70 if skill else 80, relative)
            self.assertTrue(all(len(line) <= 600 for line in text.splitlines()), relative)


if __name__ == '__main__':
    unittest.main()
