"""Rule and line diagnostics never echo a brief match."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import brief_check
from tests.data_root_fixture import account

WORKER_LINE = ('- A delegated run does not run `merge_check.py`, `gh pr` or post reviews; pushing and gates stay with '
               'the coordinator unless the brief says otherwise.')
FOREGROUND_LINE = ('- In a delegated run, run every command in the foreground. Never start a background command '
                   'or end your turn while one runs. Commit before you report.')
VERIFY_LINE = 'Last step, once, after your final commit: `python3 -I checks/scripts/verify_claim.py --brief b.json --base BASE --head HEAD`.'


class BriefCheckTest(unittest.TestCase):
    def brief(self):
        body = {'Constraints': brief_check.ENV_RULE + '\n' + WORKER_LINE + '\n' + FOREGROUND_LINE,
                'Tests to run': 'Level: 1\n' + VERIFY_LINE,
                'Budget': '- At most 4 test modules, only through heavy_run.py.'}
        return '\n'.join('## ' + name + '\n' + body.get(name, 'none') for name in brief_check.HEADINGS) + '\n## Need\nnone'

    def test_verify_command_warns_for_missing_required_options(self):
        short = self.brief().replace(VERIFY_LINE, 'Run verify_claim.py --ledger-id demo.')
        self.assertEqual([rule for rule, _ in brief_check.lint(short)], ['rule_8_verify_options'])
        full = short.replace('--ledger-id demo', '--brief=b.json --base BASE --head HEAD --ledger-id demo')
        self.assertEqual(brief_check.lint(full), [])
        continued = full.replace('--base BASE --head HEAD', '--base BASE ' + chr(92) + '\n  --head HEAD')
        self.assertEqual(brief_check.lint(continued), [])

    def test_receipt_example_warns_for_more_than_two_unittest_modules(self):
        tests = [["python3", "-m", "unittest", "tests.test_alpha", "tests.test_beta"],
                 ["python3", "scripts/check-references.py", ".", "arg1", "arg2", "arg3"]]

        def brief(groups):
            example = json.dumps({"scope": ["target.txt"], "tests": groups, "criteria": []}, indent=2)
            return self.brief().replace(VERIFY_LINE, "```json\n" + example + "\n```\n" + VERIFY_LINE)

        self.assertEqual(brief_check.lint(brief(tests)), [])
        tests[0].append("tests.test_gamma")
        text = brief(tests)
        line = next(i for i, value in enumerate(text.splitlines(), 1) if '"tests":' in value)
        self.assertEqual(brief_check.lint(text), [('rule_8_test_group', line)])
        self.assertIn('rule_8_test_group', brief_check.WARNINGS)

    def test_posting_body_file_cannot_be_relative_or_inside_a_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            checkout = root / 'work tree'
            checkout.mkdir()
            (checkout / '.git').write_text('gitdir: ../admin\n')
            prefix = 'python3 -I "$REVIEW_GATE_DIR/scripts/post_review.py" 7'
            for index, (suffix, reject) in enumerate((
                    ('--body-file .finolabs/briefs/review.md', True),
                    (f'--body-file="{checkout}/nested/review.md"', True),
                    (f'--body-file \\\n  "{checkout}/review.md"', True),
                    (f'--body-file "{root}/private/body.md"', False),
                    ('--body-brief review.md', False))):
                with self.subTest(index=index, reject=reject):
                    for start, end in (('Run `', '`.'), ('```sh\n', '\n```')):
                        text = f'{self.brief()}\n{start}{prefix} {suffix}{end}\n'
                        line = next(i for i, line in enumerate(text.splitlines(), 1) if 'post_review.py' in line)
                        self.assertEqual(brief_check.lint(text), [('rule_11_post_body_file', line)] if reject else [])

    def test_missing_heading_and_rule_refuse(self):
        self.assertEqual(brief_check.lint(self.brief()), [])
        self.assertIn(('rule_1_heading', 1), brief_check.lint(self.brief().replace('## Task', 'Task')))
        self.assertIn('rule_1_environment', [e[0] for e in brief_check.lint(self.brief().replace('never print', 'print'))])

    def test_review_kinds_must_fit_the_declared_release_stage(self):
        for stage, kind, accepted in ((None, 'security', True), ('unit-review', 'code', True),
                                      ('unit-review', 'security', False), ('test-fix', 'security', False),
                                      ('security-fix', 'docs', True), ('version-test', 'security', False),
                                      ('version-security', 'security', True), ('version-security', 'ui', True),
                                      ('unknown', 'code', False)):
            with self.subTest(stage=stage, kind=kind):
                text = '# Review brief\n' + (f'Stage: {stage}\n' if stage else '') + self.brief()
                text += f'\n## Scope\n### {kind}\nScope: whole (round 1)\n## Depth\n### {kind}\nRound: 1\n'
                text += '## Proportion\nSmall change\n## Earlier findings\nNone\n'
                errors = brief_check.lint(text)
                self.assertEqual(errors, [] if accepted else [('rule_10_stage', 2)])
                if stage == 'unit-review' and kind == 'security':
                    self.assertEqual(brief_check.lint(text.replace('Stage: unit-review\n',
                                                                   'Stage: unit-review\nRouter adds security.\n')), [])

    def test_unfilled_placeholder_is_refused_but_bracketed_syntax_is_allowed(self):
        for content, rule in (
            ('- [ ] [Checkable criterion]', 'rule_1_placeholder'),
            ('Plan acknowledgment: [Who reviewed the plan]', 'rule_1_placeholder'),
            ('[Read the docs](guide.md), [x], [word], and `list[str]`', None),
            ('[Read the docs][project guide] or [Project guide]\n\n[project guide]: guide.md', None),
            ('Use `tuple[str, int]` or the literal \\[bracketed example].', None),
        ):
            with self.subTest(content=content):
                brief = self.brief() + '\n' + content
                self.assertEqual(brief_check.lint(brief), [(rule, len(brief.splitlines()))] if rule else [])

    def test_fenced_mechanical_marker_is_ignored_and_fenced_label_is_not_evidence(self):
        base = self.brief() + '\n```md\nBatch: mechanical\nPlan acknowledgment: [Example only]\n```'
        self.assertEqual(brief_check.lint(base), [])
        actual = base + '\nBatch: mechanical\nPilot result and scale decision: Proceed.'
        self.assertEqual(brief_check.lint(actual), [('rule_b3_plan_acknowledgment', len(base.splitlines()) + 1)])

    def test_mechanical_batch_requires_both_fields(self):
        base = self.brief() + '\nBatch: mechanical\n'
        marker_line = len(base.splitlines())
        plan = 'Plan acknowledgment: Coordinator reviewed the steps.\n'
        pilot = 'Pilot result and scale decision: Two units passed. Proceed with the rest.\n'
        for fields, expected in (
            (pilot, [('rule_b3_plan_acknowledgment', marker_line)]),
            ('Plan acknowledgment: \t\n' + pilot, [('rule_b3_plan_acknowledgment', marker_line + 1)]),
            (plan, [('rule_b3_pilot_and_scale', marker_line)]),
            (plan + 'Pilot result and scale decision: \t\n', [('rule_b3_pilot_and_scale', marker_line + 2)]),
            (plan + pilot, []),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(brief_check.lint(base + fields), expected)
                self.assertEqual(self.check_file('brief.md', base + fields, ''),
                                 (int(bool(expected)), [rule for rule, _ in expected]))

    def test_tests_to_run_names_one_level(self):
        why = '\nQuestion: does the agent update the page?\nCost: 1 USD\nStop: after one pass'
        for tests, accepted in (
            ('Level: 0', True), ('Level: 2\npython3 -m unittest tests.test_a', True),
            ('Level: 3' + why, True), ('Level: 4' + why, True),
            ('none', False), ('Level: 5', False), ('Level: high', False), ('Level: 1\nLevel: 2', False), ('Level: 1\nLevel: 2 at most', False),
            ('```\nLevel: 1\n```', False), ('Level: 3', False),
            ('Level: 3' + why.replace('1 USD', ''), False), ('Level: 4' + why.split('\nStop')[0], False),
        ):
            with self.subTest(tests=tests):
                found = [rule for rule, _ in brief_check.lint(self.brief().replace('Level: 1', tests))]
                self.assertEqual(found, [] if accepted else ['rule_7_test_level'])

    def test_missing_level_warns_and_still_accepts(self):
        old = self.brief().replace('Level: 1', 'none')
        self.assertEqual(self.check_file('brief.md', old, ''), (0, ['warning']))
        self.assertEqual(self.check_file('brief.md', old.replace('## Task', 'Task'), ''), (1, ['rule_1_heading', 'warning']))

    def check_file(self, name, text, host):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_text(text)
            output = io.StringIO()
            with mock.patch('data_root.consent_root', return_value=Path(folder)), \
                 mock.patch('data_root.data_root', return_value=(Path(folder), 'default')), \
                 mock.patch('data_root.read_data', return_value=host.encode()), \
                 mock.patch.object(sys, 'argv', ['brief_check.py', str(path)]), contextlib.redirect_stdout(output):
                code = brief_check.main()
        return code, [line.split()[0] for line in output.getvalue().splitlines()]

    def test_a_brief_outside_the_briefs_folders_warns(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            main, tree, old = base / 'main', base / 'main/.finolabs/worktrees/unit', base / 'old'
            admin = main / '.git/worktrees/unit'
            for made in (admin, tree, old / '.git', old / '.orchestration'):
                made.mkdir(parents=True)
            (admin / 'commondir').write_text('../..\n')
            (tree / '.git').write_text(f'gitdir: {admin}\n')
            for path, warned in ((main / '.finolabs/briefs/a.md', False), (tree / '.finolabs/briefs/deep/a.md', False),
                                 (old / '.orchestration/briefs/a.md', False), (base / 'outside/a.md', False),
                                 (main / 'a.md', True), (main / '.finolabs/a.md', True), (tree / 'docs/a.md', True),
                                 (main / '.orchestration/briefs/a.md', True), (old / 'briefs/a.md', True)):
                with self.subTest(path=str(path.relative_to(base))):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    for text, code in ((self.brief(), 0), (self.brief().replace('## Task', 'Task'), 1)):
                        path.write_text(text)
                        output = io.StringIO()
                        with mock.patch.object(sys, 'argv', ['brief_check.py', str(path)]), \
                                contextlib.redirect_stdout(output):
                            self.assertEqual(brief_check.main(), code)
                        self.assertEqual('warning rule_1_location line=1' in output.getvalue(), warned)
                        self.assertNotIn(folder, output.getvalue())
            (tree / 'docs/a.md').write_text(self.brief())
            linked = main / '.finolabs/briefs/link.md'
            linked.symlink_to(tree / 'docs/a.md')
            self.assertTrue(brief_check.misplaced(linked))

    def test_review_and_rework_require_their_sections(self):
        round_fields = 'Round: 1\nScope: whole (first-round)\n## Earlier findings\nnone\n'
        for name, title, sections, rules in (
            ('brief.md', '# Rework brief\n', '## Proportion\n', ['rule_5_dispositions']),
            ('rework_brief.md', '', '## Dispositions\n', ['rule_6_proportion']),
            ('review_brief.md', '', '```md\n## Proportion\n```\n' + round_fields, ['rule_6_proportion']),
            ('brief.md', '# Code review\n', '## Proportion\n' + round_fields, []),
        ):
            with self.subTest(name=name, title=title):
                self.assertEqual(self.check_file(name, title + self.brief() + '\n' + sections, ''),
                                 (int(bool(rules)), rules))

    def test_review_brief_is_whole_or_narrowed_with_earlier_findings(self):
        head, base = 'a' * 40, 'b' * 40
        whole = 'Round: 1\nScope: whole (first-round)\n'
        narrowed = f'Round: 2\nReviewed head: {head}\nShared base: {base}\n## Delta\nnone\n'
        threshold = '## Proportion\nCritical and High block; Medium and Low are Deferrable.\n'
        earlier = '## Earlier findings\nnone\n'
        for fields, rules in (
            (whole + earlier, []),
            (narrowed + earlier, []),
            (whole + 'Scope: whole (second)\n' + earlier, ['rule_8_scope']),
            ('Round: 2\nScope: whole ( )\n' + earlier, ['rule_8_scope']),
            (whole + f'Reviewed head: {head}\n' + earlier, ['rule_8_scope']),
            (narrowed.replace('Round: 2', 'Round: 1') + earlier, ['rule_8_scope']),
            (narrowed.replace(base, base[:12]) + earlier, ['rule_8_scope']),
            (narrowed.replace('## Delta\nnone\n', '') + earlier, ['rule_8_scope']),
            ('Round: 2\n' + earlier, ['rule_8_scope']),
            (whole, ['rule_8_earlier_findings']),
            (narrowed, ['rule_8_earlier_findings']),
        ):
            with self.subTest(fields=fields):
                text = '# Code review\n' + self.brief() + '\n' + threshold + fields
                self.assertEqual(self.check_file('brief.md', text, ''), (int(bool(rules)), rules))
        no_threshold = '# Code review\n' + self.brief() + '\n' + whole + earlier
        self.assertEqual(self.check_file('brief.md', no_threshold, ''), (1, ['rule_6_proportion']))
        rework = '# Rework brief\n' + self.brief() + '\n## Dispositions\n' + threshold
        self.assertEqual(self.check_file('brief.md', rework, ''), (0, []))

    def test_a_brief_for_several_kinds_keeps_one_round_record_per_kind(self):
        # Code B2 of PR 526: the generated brief has one record per kind, each under its `### <kind>` heading.
        head, base = 'a' * 40, 'b' * 40
        start = '# Code review\n' + self.brief() + '\n## Proportion\nnone\n'
        earlier = '## Earlier findings\nnone\n'

        def brief(code_scope, security_scope, delta=''):
            return (start + '## Scope\n### code\n- `"x.py"`\n' + code_scope + '### security\n- `"x.py"`\n'
                    + security_scope + '### Commits, in order\n- none\n' + delta
                    + '## Depth\n### code\nRound: {}\n### security\nRound: 1\n' + earlier)
        whole = 'Scope: whole (round 1)\n'
        narrowed = f'Reviewed head: {head}\nShared base: {base}\n'
        code_delta = '## Delta\n### code\n```diff\n+one\n```\n'
        for text, rules in (
            (brief(whole, whole).format(1), []),
            (brief(narrowed, whole, code_delta).format(2), []),
            (brief(narrowed, whole).format(2), ['rule_8_scope']),  # the narrowed kind has no delta of its own
            (brief(whole, whole, code_delta).format(1), ['rule_8_scope']),  # a whole kind with a delta
            (brief(whole, whole).format(1) + 'Round: 1\n', ['rule_8_scope']),  # a record outside every kind
            (brief(whole, whole + whole).format(1), ['rule_8_scope']),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.check_file('brief.md', text, ''), (int(bool(rules)), rules))

    def test_a_review_brief_without_need_or_a_test_module_budget_warns(self):
        # docs/specs/review-scope.md E2: warnings only, never a failure.
        fields = '## Proportion\nnone\nRound: 1\nScope: whole (first-round)\n## Earlier findings\nnone\n'
        review = '# Code review\n' + self.brief() + '\n' + fields
        self.assertEqual(self.check_file('brief.md', review, ''), (0, []))
        no_need = review.replace('\n## Need\nnone', '')
        self.assertEqual(self.check_file('brief.md', no_need, ''), (0, ['warning']))
        self.assertIn(('rule_9_need', 1), brief_check.lint(no_need))
        no_count = review.replace('At most 4 test modules', 'Keep it short')
        self.assertEqual(self.check_file('brief.md', no_count, ''), (0, ['warning']))
        self.assertIn('rule_9_budget', [rule for rule, _ in brief_check.lint(no_count)])
        self.assertEqual(self.check_file('brief.md', no_need.replace('At most 4 test modules', 'Short'), ''),
                         (0, ['warning', 'warning']))
        implement = '# Add the parser\n' + self.brief().replace('\n## Need\nnone', '')
        self.assertEqual(self.check_file('brief.md', implement, ''), (0, []))

    def test_missing_round_warns_and_reads_as_round_one(self):
        start = '# Code review\n' + self.brief() + '\n## Proportion\nnone\n## Earlier findings\nnone\n'
        self.assertEqual(self.check_file('brief.md', start + 'Scope: whole (first-round)\n', ''), (0, ['warning']))
        self.assertIn(('rule_8_round', 1), brief_check.lint(start + 'Scope: whole (first-round)\n'))
        self.assertIn(('rule_8_round', len(start.splitlines()) + 1),
                      brief_check.lint(start + 'Round: 02\nScope: whole (first-round)\n'))
        narrowed = f'Reviewed head: {"a" * 40}\nShared base: {"b" * 40}\n## Delta\nnone\n'
        self.assertEqual(self.check_file('brief.md', start + narrowed, ''), (1, ['warning', 'rule_8_scope']))

    def test_fix_now_cap_counts_only_fix_now_items(self):
        for count, host, rules in (
            (5, '', []),
            (6, '', ['rule_5_dispositions']),
            (3, '## Reviews\n- Fix-now cap: 2\n', ['rule_5_dispositions']),
        ):
            with self.subTest(count=count, host=host):
                text = (self.brief() + '\n## Dispositions\n### Fix now\n'
                        + ''.join(f'{i}. Finding\n   - Evidence\n' for i in range(1, count + 1))
                        + '### Defer\n- Follow-up\n### Reject\n- Reason\n## Proportion\n')
                self.assertEqual(self.check_file('rework.md', text, host), (int(bool(rules)), rules))

    def test_settings_fix_now_cap_rules_and_wrapper(self):
        import review_limits

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = account(self, Path(tmp.name)) / ".finolabs/vibecode"
        root.mkdir(parents=True)
        (root / "host.md").write_text("## Reviews\n- Fix-now cap: 5\n")
        path = root / "settings.json"
        text = ("# Rework brief\n" + self.brief() + "\n## Proportion\nnone\n"
                "## Dispositions\n### Fix now\n- First\n- Second\n")
        with mock.patch.object(review_limits.settings, "_TEST_JSON_PATH", True):
            for cap in (1, 2):
                with self.subTest(cap=cap):
                    path.write_text(json.dumps({"schema": 1, "converted": "2026-12-01",
                                                "reviews": {"rework_limit": 3, "fix_now_cap": cap}}))
                    path.chmod(0o600)
                    self.assertEqual(review_limits.review_settings(), ({"Rework limit": 3, "Fix-now cap": cap, "Review test modules": 4, "PR size limit": 1500}, {}))
                    self.assertEqual(review_limits.rework_limit(), 3)
                    self.assertEqual(review_limits.fix_now_cap(), cap)
                    self.assertEqual([rule for rule, _ in brief_check.lint(text)],
                                     ["rule_5_dispositions"] if cap == 1 else [])

    def test_one_reader_keeps_the_review_limit_bounds(self):
        import review_limits
        huge = '9' * 5000  # more digits than int() converts
        for host, rework, cap, lines in (
            ('', 4, 5, {}),
            ('## Reviews\n- Rework limit: 03\n- Fix-now cap: 0\n', 3, 0, {'Rework limit': 2, 'Fix-now cap': 3}),
            ('## Reviews\n- Rework limit: 5\n- Fix-now cap: 1234567\n', 4, 1234567, {'Fix-now cap': 3}),
            (f'## Reviews\n- Rework limit: 1\n- Fix-now cap: {huge}\n', 4, 5, {}),
            ('## Reviews\n- Fix-now cap: 4\n- Fix-now cap: 3\n', 4, 5, {}),
            ('## Reviews\n- Fix-now cap: -1\n- Rework limit: four\n', 4, 5, {}),
            ('## Reviews\n- Fix-now cap: 4\n## Reviews\n- Rework limit: 3\n', 4, 5, {}),
            ('## Reviews\n```\n- Fix-now cap: 4\n```\n- Rework limit: 4 \n', 4, 5, {'Rework limit': 5}),
        ):
            with self.subTest(host=host[:60]):
                self.assertEqual(review_limits.review_settings(host),
                                 ({'Rework limit': rework, 'Fix-now cap': cap, 'Review test modules': 4,
                                   'PR size limit': 1500}, lines))
                self.assertEqual((review_limits.rework_limit(host), review_limits.fix_now_cap(host)), (rework, cap))

    def test_review_brief_settings_default_and_bounds(self):
        import review_limits
        for host, modules, size in (
            ('', 4, 1500),
            ('## Reviews\n- Review test modules: 6\n- PR size limit: 2000\n', 6, 2000),
            ('## Reviews\n- Review test modules: 0\n- PR size limit: 100\n', 0, 100),
            ('## Reviews\n- Review test modules: 21\n- PR size limit: 99\n', 4, 1500),
            ('## Reviews\n- Review test modules: many\n- PR size limit: -5\n', 4, 1500),
        ):
            with self.subTest(host=host[:60]):
                self.assertEqual((review_limits.review_test_modules(host), review_limits.pr_size_limit(host)),
                                 (modules, size))

    def test_repeated_private_markers_lint_in_bounded_time(self):
        from tests.scan_timing import timed_scan
        marker = '-----' + 'BEGIN '
        text = self.brief() + '\n' + (marker * (1024 * 1024 // len(marker) + 1))[:1024 * 1024]
        errors = timed_scan(self, lambda: bool(brief_check.lint(text)))
        self.assertFalse(errors, 'unexpected lint findings; content suppressed')

    def test_bom_and_unsupported_controls_vocabulary(self):
        for char, accepted in (('\ufeff', True), ('\ufeff\ufeff', False),
                               ('\u200d', False), ('\x85', False)):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'brief.md'
                path.write_text(char + self.brief())
                output = io.StringIO()
                with mock.patch.object(sys, 'argv', ['brief_check.py', str(path)]), contextlib.redirect_stdout(output):
                    code = brief_check.main()
                self.assertEqual(code, 0 if accepted else 1)
                self.assertEqual(output.getvalue(), '' if accepted else 'rule_1_unreadable line=1\n')
        with self.assertRaises(ValueError):
            brief_check.lint(self.brief() + '\ufeff')

    def test_template_and_constraint_extension(self):
        text = (ROOT / 'skills/handoff/references/brief-template.md').read_text().split('```\n', 1)[1].split('\n```', 1)[0]
        self.assertEqual({rule for rule, _ in brief_check.lint(text)}, {'rule_1_placeholder'})
        self.assertIn('never read env or credential files; ' + brief_check.ENV_RULE, text)
        self.assertIn('Write to no knowledge store, including native memory and file-backed stores.', text)
        self.assertIn('Put decisions and lessons in your report for the coordinator.', text)
        loop = (ROOT / 'skills/delegate/references/loop.md').read_text()
        self.assertIn('even when writing the brief by hand', loop)

    def test_the_worker_rule_is_required_in_constraints(self):
        # docs/specs/worker-mode.md A3: the template's line, case, backticks and wrapping aside.
        text = (ROOT / 'skills/handoff/references/brief-template.md').read_text()
        self.assertIn(WORKER_LINE, text)
        missing = self.brief().replace(WORKER_LINE, '')
        self.assertIn('rule_1_worker', [rule for rule, _ in brief_check.lint(missing)])
        wrapped = self.brief().replace(WORKER_LINE, WORKER_LINE.replace('`', '').replace('; pushing', ';\n  Pushing'))
        self.assertEqual(brief_check.lint(wrapped), [])
        elsewhere = missing.replace('## Task\nnone', '## Task\n' + WORKER_LINE)
        self.assertIn('rule_1_worker', [rule for rule, _ in brief_check.lint(elsewhere)])

    def test_the_foreground_rule_is_required_in_constraints(self):
        # docs/specs/worker-mode.md A3: the template's line, wrapping aside; anywhere else it does not count.
        self.assertIn(FOREGROUND_LINE, (ROOT / 'skills/handoff/references/brief-template.md').read_text())
        missing = self.brief().replace(FOREGROUND_LINE, '')
        self.assertEqual([rule for rule, _ in brief_check.lint(missing)], ['rule_1_foreground'])
        self.assertEqual(brief_check.lint(self.brief().replace('. Never start', '.\n  Never start')), [])
        elsewhere = missing.replace('## Task\nnone', '## Task\n' + FOREGROUND_LINE)
        self.assertEqual([rule for rule, _ in brief_check.lint(elsewhere)], ['rule_1_foreground'])

    def test_an_implementation_brief_ends_its_tests_with_verify_claim(self):
        # docs/specs/worker-mode.md A3: advice, review and level 0 briefs may omit the final step; rework may not.
        missing = self.brief().replace(VERIFY_LINE, '')
        self.assertIn('rule_8_final_verify', [rule for rule, _ in brief_check.lint(missing)])
        self.assertEqual(brief_check.lint(missing.replace('Level: 1', 'Level: 0')), [])
        for name, title in (('advice.md', ''), ('brief.md', '# Code review of PR 7\n'), ('brief.md', '# Advisor run\n')):
            with self.subTest(name=name, title=title):
                self.assertNotIn('rule_8_final_verify', [r for r, _ in brief_check.lint(title + missing, name)])
        rework = brief_check.lint('# Rework round 1\n' + missing, 'brief.md')
        self.assertIn('rule_8_final_verify', [rule for rule, _ in rework])

    def test_only_an_instruction_to_run_verify_claim_counts_as_the_final_step(self):
        # Review round 1 of pull request 535: a negated or passing mention does not count, a fenced command does, and a
        # section that starts with `None.` needs no final step.
        missing = self.brief().replace(VERIFY_LINE, '')
        for line, counts in (
                ('Do not run `verify_claim.py`; the coordinator runs it.', False),
                ('Never run verify_claim.py here.', False),
                ('See verify_claim.py for details.', False),
                ('```sh\npython3 -I checks/scripts/verify_claim.py --brief b.json\n```', True),
                ('```sh\n# verify_claim.py comes later\n```', False),
                ('Finally, run `verify_claim.py` once.', True)):
            with self.subTest(line=line):
                rules = [r for r, _ in brief_check.lint(missing.replace('Level: 1\n', 'Level: 1\n' + line + '\n'))]
                self.assertEqual('rule_8_final_verify' in rules, not counts)
        none = missing.replace('Level: 1\n', 'None. Do not run any test or verify_claim.py.\nLevel: 1\n')
        self.assertNotIn('rule_8_final_verify', [r for r, _ in brief_check.lint(none)])

    def test_additional_secret_words_are_refused_without_echoing_values(self):
        for word in ('PASSWD', 'PASSPHRASE', 'SESSIONID', 'COOKIES'):
            text = self.brief() + '\n' + 'SERVICE_' + word + '=' + 'fixture' * 4
            self.assertEqual(brief_check.lint(text), [('rule_4_secret', len(text.splitlines()))])

    def test_secret_diagnostic_contains_only_rule_and_line(self):
        planted = 'sk' + '-' + 'fixture' * 4
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'brief.md'
            text = self.brief() + '\n' + planted
            path.write_text(text)
            output = io.StringIO()
            with mock.patch.object(sys, 'argv', ['brief_check.py', str(path)]), contextlib.redirect_stdout(output):
                self.assertEqual(brief_check.main(), 1)
            self.assertEqual(output.getvalue(), f'rule_4_secret line={len(text.splitlines())}\n')


if __name__ == '__main__':
    unittest.main()
