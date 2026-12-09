#!/usr/bin/env python3
"""Rule 1 brief lint. Diagnostics contain only rule identifiers and line numbers."""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import secret_patterns as sp
from review_limits import fix_now_cap, host_text

HEADINGS = ('Task', 'Checkout', 'Context', 'Relevant files', 'Current state', 'What was tried',
            'Acceptance criteria', 'Tests to run', 'Constraints', 'Budget', 'Report')
ENV_RULE = ('never print, dump, log or assert on the process environment or any credential; '
            'tests build a synthetic environment and compare only variable names')
# The worker rule (docs/specs/worker-mode.md A3), matched with case and backticks ignored; the template's
# "unless the brief says otherwise" lets a review brief keep the line and say otherwise in its task.
WORKER_RULE = ('a delegated run does not run merge_check.py, gh pr or post reviews; '
               'pushing and gates stay with the coordinator')
# The foreground rule (docs/specs/worker-mode.md A3), matched the same way: a headless run that ends its turn with a
# background command running exits, and the command and the uncommitted work die with it.
FOREGROUND_RULE = ('in a delegated run, run every command in the foreground. never start a background command or '
                   'end your turn while one runs. commit before you report.')
HEADING = re.compile(r'^#{1,6}[ \t]+')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
REVIEW = re.compile(r'(?<![a-z0-9])review(?![a-z0-9])', re.I)
ADVICE = re.compile(r'(?<![a-z0-9])advi(?:ce|sor)(?![a-z0-9])', re.I)
DISPOSITION = re.compile(r'^(?:#{3,6}[ \t]+)?(?:\*\*)?(fix[ -]now|defer|reject):?(?:\*\*)?:?$', re.I)
# Reported, never refused: a brief written before 0.4.0 has no level line (docs/specs/review-convergence.md).
WARNINGS = {'rule_7_test_level'}
LIST_ITEM = re.compile(r'^( {0,3})(?:[-+*]|[0-9]+[.)])[ \t]+\S')


def visible_lines(lines):
    """Keep line numbers while excluding examples in fenced blocks."""
    fence = None
    for line in lines:
        mark = FENCE.match(line)
        if fence is None and mark is None:
            yield line
        else:
            yield ''
            if fence is None:
                fence = mark[1]
            elif mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not mark[2].strip():
                fence = None


def fix_now_count(lines):
    count, fix_now, content_indent = 0, False, None
    for line in lines:
        heading = HEADING.match(line)
        if heading and len(heading[0].rstrip()) <= 2:
            break
        group = DISPOSITION.fullmatch(line.rstrip())
        if group or heading:
            fix_now = bool(group and group[1].lower() in ('fix now', 'fix-now'))
            content_indent = None
        elif fix_now and (item := LIST_ITEM.match(line)):
            if content_indent is None or len(item[1]) < content_indent:
                content_indent = item.end() - 1
                count += 1
    return count


def test_level_ok(lines):
    """One `Level: 0` to `Level: 4` line in "Tests to run"; levels 3 and 4 also say why, at what cost and until when."""
    section = tests_section(lines)
    levels = [line[len('Level:'):].strip() for line in section if line.startswith('Level:')]
    if len(levels) != 1 or levels[0] not in ('0', '1', '2', '3', '4'):
        return False
    return levels[0] < '3' or all(any(re.match(name + r':[ \t]*\S', line) for line in section)
                                  for name in ('Question', 'Cost', 'Stop'))


def tests_section(lines):
    section = []
    for line in lines[lines.index('## Tests to run') + 1:]:
        if re.match(r'#{1,2}[ \t]', line):
            break
        section.append(line)
    return section


def final_verify_ok(lines):
    """The worker's last step runs verify_claim.py (docs/specs/worker-mode.md A3); level 0 needs none."""
    section = tests_section(lines)
    return any(line.strip() == 'Level: 0' for line in section) or any('verify_claim.py' in line for line in section)


def lint(text, filename=''):
    hits = sp.findings(text)
    text = text.removeprefix('\ufeff')
    lines = text.splitlines()
    errors = [('rule_1_heading', 1) for name in HEADINGS if '## ' + name not in lines]
    constraints = text.split('## Constraints\n', 1)[-1].split('\n## ', 1)[0] if '## Constraints\n' in text else ''
    if ENV_RULE not in ' '.join(constraints.split()):
        errors.append(('rule_1_environment', next((i for i, line in enumerate(lines, 1)
                                                  if line == '## Constraints'), 1)))
    flat = ' '.join(constraints.replace('`', '').lower().split())
    at = next((i for i, line in enumerate(lines, 1) if line == '## Constraints'), 1)
    errors.extend((rule, at) for rule, text in (('rule_1_worker', WORKER_RULE), ('rule_1_foreground', FOREGROUND_RULE))
                  if text not in flat)
    lines = list(visible_lines(lines))
    title = next((line for line in lines if HEADING.match(line)), '')
    rework = 'rework' in title.lower() or 'rework' in filename.lower()
    if rework:
        if '## Dispositions' not in lines:
            errors.append(('rule_5_dispositions', 1))
        else:
            index = lines.index('## Dispositions') + 1
            if fix_now_count(lines[index:]) > fix_now_cap(host_text()):
                errors.append(('rule_5_dispositions', index))
    if (rework or REVIEW.search(title) or REVIEW.search(filename)) and '## Proportion' not in lines:
        errors.append(('rule_6_proportion', 1))
    if '## Tests to run' in lines and not test_level_ok(lines):
        errors.append(('rule_7_test_level', lines.index('## Tests to run') + 1))
    advice_or_review = not rework and any(p.search(t) for p in (REVIEW, ADVICE) for t in (title, filename))
    if '## Tests to run' in lines and not advice_or_review and not final_verify_ok(lines):
        errors.append(('rule_8_final_verify', lines.index('## Tests to run') + 1))
    batch_line = next((i for i, line in enumerate(lines, 1) if line.rstrip() == 'Batch: mechanical'), None)
    if batch_line is not None:
        for label, rule in (('Plan acknowledgment:', 'rule_b3_plan_acknowledgment'),
                            ('Pilot result and scale decision:', 'rule_b3_pilot_and_scale')):
            number, value = next(((i, line[len(label):].strip()) for i, line in enumerate(lines, 1)
                                  if line.startswith(label)), (batch_line, ''))
            if not value:
                errors.append((rule, number))
    errors.extend(('rule_4_secret', hit['line']) for hit in hits)
    return sorted(set(errors), key=lambda e: (e[1], e[0]))


def main():
    try:
        if len(sys.argv) != 2:
            raise ValueError()
        path = Path(sys.argv[1])
        with path.open('rb') as stream:
            raw = stream.read(sp.MAX_BYTES + 1)
        if len(raw) > sp.MAX_BYTES or b'\0' in raw:
            raise ValueError()
        errors = lint(raw.decode('utf-8'), path.name)
    except (OSError, ValueError, UnicodeError):
        errors = [('rule_1_unreadable', 1)]
    for rule, line in errors:
        print(f"{'warning ' if rule in WARNINGS else ''}{rule} line={line}")
    return 1 if any(rule not in WARNINGS for rule, _ in errors) else 0


if __name__ == '__main__':
    raise SystemExit(main())
