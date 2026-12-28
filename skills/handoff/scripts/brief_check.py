#!/usr/bin/env python3
"""Rule 1 brief lint. Diagnostics contain only rule identifiers and line numbers."""
import json
import re
import shlex
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import secret_patterns as sp
from review_limits import fix_now_cap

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
PLACEHOLDER = re.compile(r'(?<![\w\\\]])\[([A-Za-z][^\s\[\]]*[ \t]+[^\s\[\]][^\[\]]*)\](?![(:\[])')
REVIEW = re.compile(r'(?<![a-z0-9])review(?![a-z0-9])', re.I)
ADVICE = re.compile(r'(?<![a-z0-9])advi(?:ce|sor)(?![a-z0-9])', re.I)
DISPOSITION = re.compile(r'^(?:#{3,6}[ \t]+)?(?:\*\*)?(fix[ -]now|defer|reject):?(?:\*\*)?:?$', re.I)
# Reported, never refused: a brief written before 0.4.0 has no level line (docs/specs/review-convergence.md), and one
# from an older coordinator has no round line (docs/specs/review-rounds.md 5.4); a review brief without the generated
# brief's Need section or a test-module count in its budget warns (docs/specs/review-scope.md E2).
WARNINGS = {'rule_7_test_level', 'rule_8_round', 'rule_9_need', 'rule_9_budget', 'rule_8_verify_options',
            'rule_8_test_group', 'rule_1_location'}
MODULE_COUNT = re.compile(r'\b[0-9]+ test modules?\b', re.I)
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


# The final step (docs/specs/worker-mode.md A3): a clause that runs verify_claim.py, with no negation before the mention.
RUN_WORD = re.compile(r'\b(?:run|runs|python3?(?:\.[0-9]+)?)\b', re.I)
NEGATION = re.compile(r"\b(?:not|never|no|don't|without|skip|instead)\b", re.I)
CLAUSE = re.compile(r'[.;:,!?](?:\s|$)')


def runs_verify(line, fenced):
    """A line that runs verify_claim.py: a command in a fenced block, or a clause outside one that says to run it."""
    text = line.replace('`', '')
    at = text.find('verify_claim.py')
    if at < 0:
        return False
    if fenced:
        return not text.lstrip().startswith('#')
    clause = CLAUSE.split(text[:at])[-1]
    return RUN_WORD.search(clause) is not None and NEGATION.search(clause) is None


def final_verify_ok(lines, raw):
    """The worker's last step runs verify_claim.py (docs/specs/worker-mode.md A3); level 0 and a section that starts
    with `None.` need none. `lines` are the visible lines, `raw` the same lines with fenced blocks kept."""
    start = lines.index('## Tests to run') + 1
    end = start + len(tests_section(lines))
    first = next((line.strip() for line in raw[start:end] if line.strip()), '')
    if first.startswith('None.') or any(line.strip() == 'Level: 0' for line in lines[start:end]):
        return True
    return any(runs_verify(raw[i], lines[i] != raw[i]) for i in range(start, end))


VERIFY_OPTIONS = re.compile(r"(?<!\S)--(brief|base|head|complete-host)(?==|\s|$)")


def verify_option_warnings(lines, raw):
    for i, line in enumerate(raw):
        if not runs_verify(line, lines[i] != line):
            continue
        command = line
        end = i
        while raw[end].rstrip().endswith("\\") and end + 1 < len(raw):
            end += 1
            command += " " + raw[end]
        options = set(VERIFY_OPTIONS.findall(command.split("verify_claim.py", 1)[1].replace("`", "")))
        if "complete-host" not in options and not {"brief", "base", "head"} <= options:
            yield "rule_8_verify_options", i + 1


def receipt_test_warnings(raw):
    """Find unittest groups in inline or fenced JSON receipt examples."""
    decoder = json.JSONDecoder()
    text = '\n'.join(raw)
    for match in re.finditer(r'"tests"\s*:\s*(?=\[)', text):
        try:
            groups, _ = decoder.raw_decode(text, match.end())
        except ValueError:
            continue
        if any(isinstance(argv, list) and len(argv) > 5 and argv[0] in ('python3', 'python')
               and argv[1:3] == ['-m', 'unittest']
               and all(isinstance(arg, str) and re.fullmatch(r'[\w.]+', arg) for arg in argv[3:])
               for argv in groups):
            yield 'rule_8_test_group', text.count('\n', 0, match.start()) + 1


POST_SCRIPT = re.compile(r'''(?:^|[ /`"'])post_review\.py(?=[ \t`"']|$)''')
POST_FILE = re.compile(r'''(?<!\S)--body-file(?:=|\s+)("[^"]*"|'[^']*'|(?:\\.|[^\s`'"])+)''')
SHELL_FENCES = {'', 'sh', 'shell', 'bash', 'zsh'}


def post_file_errors(lines):
    """Posting with --body-file takes a private absolute path. Check literal paths without echoing them."""
    fence, language = None, ''
    for i, line in enumerate(lines):
        if mark := FENCE.match(line):
            if fence is None:
                fence, language = mark[1], mark[2].strip()
            elif mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not mark[2].strip():
                fence = None
            continue
        if (fence and language not in SHELL_FENCES) or line.lstrip().startswith('#'):
            continue
        script = POST_SCRIPT.search(line)
        if script is None:
            continue
        command, end = line[script.end():], i
        while command.rstrip().endswith('\\') and end + 1 < len(lines):
            end += 1
            command = command.rstrip()[:-1] + ' ' + lines[end]
        match = POST_FILE.search(command)
        if match is None:
            continue
        try:
            name, = shlex.split(match[1])
            if name.startswith(('$', '~', '<')):  # Shell expansions and documented placeholders are not literal paths.
                continue
            path = Path(name)
            unsafe = (not path.is_absolute() or any((parent / '.git').exists()
                      for spelling in (path, path.resolve()) for parent in spelling.parents))
        except (OSError, ValueError, RuntimeError):
            continue
        if unsafe:
            yield 'rule_11_post_body_file', i + 1


KIND_HEADING = re.compile(r'###[ \t]+(code|security|docs|ui)[ \t]*')


def record_keys(lines):
    """Per line, (its `#`/`##` section, the kind of the `### <kind>` heading it sits under or None). A generated brief
    keeps one round record per kind this way (docs/specs/review-scope.md E1); a heading of another kind ends it."""
    section, kind, keys = None, None, []
    for line in lines:
        if re.match(r'#{1,2}[ \t]', line):
            section, kind = line.rstrip(), None
        elif HEADING.match(line):
            match = KIND_HEADING.fullmatch(line.rstrip())
            kind = match[1] if match else None
        keys.append((section, kind))
    return keys


def round_record_errors(lines, keep, delta, delta_line):
    """Rule 8 for one round record: the lines `keep(index)` selects, with or without its delta section."""
    errors = []

    def fields(label):
        return [(i, line[len(label):].strip()) for i, line in enumerate(lines, 1)
                if keep(i - 1) and line.startswith(label)]

    rounds = fields('Round:')
    if len(rounds) != 1 or not re.fullmatch(r'[1-9][0-9]{0,3}', rounds[0][1]):
        errors.append(('rule_8_round', rounds[-1][0] if rounds else 1))
        number = 1
    else:
        number = int(rounds[0][1])
    scopes = fields('Scope:')
    narrowed = fields('Reviewed head:') + fields('Shared base:')
    if scopes:
        reason = re.fullmatch(r'whole \((.+)\)', scopes[0][1])
        whole = len(scopes) == 1 and reason and reason[1].strip()
        if not whole or narrowed or delta:
            errors.append(('rule_8_scope', scopes[-1][0]))
    elif narrowed or delta:
        complete = (delta and all(len(fields(label)) == 1 for label in ('Reviewed head:', 'Shared base:'))
                    and all(re.fullmatch(r'[0-9a-f]{40}', value) for _, value in narrowed))
        if not complete or number < 2:
            errors.append(('rule_8_scope', narrowed[0][0] if narrowed else delta_line))
    else:
        errors.append(('rule_8_scope', 1))
    return errors


def review_round_errors(lines):
    """Rule 8 for a review brief (docs/specs/review-rounds.md 5.4): one `Round: <n>` line (missing or invalid warns and
    reads as round 1); either one `Scope: whole (<reason>)` line, or, from round 2, `Reviewed head:` and `Shared base:`
    with 40-hex SHAs and a `## Delta` section; and `## Earlier findings` in both shapes (it may say none). A brief whose
    record lines sit under `### <kind>` headings (the generated brief, one record per kind) is checked per kind, its
    delta being that kind's `### <kind>` under `## Delta`; a brief without them keeps the single-record check."""
    keys = record_keys(lines)
    labels = ('Round:', 'Scope:', 'Reviewed head:', 'Shared base:')
    kinds = {keys[i][1] for i, line in enumerate(lines) if line.startswith(labels)}
    if not kinds - {None}:
        delta_line = lines.index('## Delta') + 1 if '## Delta' in lines else 1
        errors = round_record_errors(lines, lambda i: True, '## Delta' in lines, delta_line)
    else:
        errors = []
        if None in kinds:
            errors.append(('rule_8_scope', next(i for i, line in enumerate(lines, 1)
                                                if line.startswith(labels) and keys[i - 1][1] is None)))
        for kind in sorted(kinds - {None}):
            deltas = [i for i, line in enumerate(lines, 1) if keys[i - 1] == ('## Delta', kind)
                      and KIND_HEADING.fullmatch(line.rstrip())]
            errors += round_record_errors(lines, lambda i, kind=kind: keys[i][1] == kind, bool(deltas),
                                          deltas[0] if deltas else 1)
    if '## Earlier findings' not in lines:
        errors.append(('rule_8_earlier_findings', 1))
    return errors


def review_brief_warnings(lines):
    """Rule 9 (warnings only): a review brief has a `## Need` section and a `## Budget` section naming a test-module
    count (docs/specs/review-scope.md E2)."""
    warnings = []
    if '## Need' not in lines:
        warnings.append(('rule_9_need', 1))
    budget = []
    if '## Budget' in lines:
        for line in lines[lines.index('## Budget') + 1:]:
            if re.match(r'#{1,2}[ \t]', line):
                break
            budget.append(line)
    if not any(MODULE_COUNT.search(line) for line in budget):
        warnings.append(('rule_9_budget', lines.index('## Budget') + 1 if '## Budget' in lines else 1))
    return warnings


UNIT_KINDS = frozenset(('code', 'docs', 'ui'))
STAGE_KINDS = {
    'build': frozenset(), 'unit-review': UNIT_KINDS, 'unit-merge': frozenset(),
    'test-fix': UNIT_KINDS, 'security-fix': UNIT_KINDS,
    'version-test': frozenset(('code',)), 'version-security': UNIT_KINDS | {'security'},
    'release': frozenset(), 'unknown': frozenset(),
}


def review_stage_errors(lines):
    stages = [(i, line[len('Stage:'):].strip()) for i, line in enumerate(lines, 1) if line.startswith('Stage:')]
    if not stages:
        return []
    at, stage = stages[-1]
    if len(stages) != 1 or stage not in STAGE_KINDS:
        return [('rule_10_stage', at)]
    allowed = STAGE_KINDS[stage]
    if allowed == UNIT_KINDS and lines[at:at + 1] == ['Router adds security.']:
        allowed = allowed | {'security'}  # The generated brief records the PR's explicit router add.
    kinds = {m[1] for line in lines if (m := KIND_HEADING.fullmatch(line.rstrip()))}
    return [('rule_10_stage', at)] if kinds - allowed else []


def lint(text, filename=''):
    hits = sp.findings(text)
    text = text.removeprefix('\ufeff')
    lines = text.splitlines()
    raw, lines = lines, list(visible_lines(lines))
    text = '\n'.join(lines)
    errors = [('rule_1_heading', 1) for name in HEADINGS if '## ' + name not in lines]
    constraints = text.split('## Constraints\n', 1)[-1].split('\n## ', 1)[0] if '## Constraints\n' in text else ''
    if ENV_RULE not in ' '.join(constraints.split()):
        errors.append(('rule_1_environment', next((i for i, line in enumerate(lines, 1)
                                                  if line == '## Constraints'), 1)))
    flat = ' '.join(constraints.replace('`', '').lower().split())
    at = next((i for i, line in enumerate(lines, 1) if line == '## Constraints'), 1)
    errors.extend((rule, at) for rule, text in (('rule_1_worker', WORKER_RULE), ('rule_1_foreground', FOREGROUND_RULE))
                  if text not in flat)
    references = {' '.join(m[1].casefold().split()) for line in lines
                  if (m := re.match(r'^ {0,3}\[([^\[\]]+)\]:[ \t]*\S', line))}
    errors.extend(('rule_1_placeholder', i) for i, line in enumerate(lines, 1)
                  if any(' '.join(m[1].casefold().split()) not in references for m in PLACEHOLDER.finditer(line)))
    title = next((line for line in lines if HEADING.match(line)), '')
    rework = 'rework' in title.lower() or 'rework' in filename.lower()
    if rework:
        if '## Dispositions' not in lines:
            errors.append(('rule_5_dispositions', 1))
        else:
            index = lines.index('## Dispositions') + 1
            if fix_now_count(lines[index:]) > fix_now_cap():
                errors.append(('rule_5_dispositions', index))
    if (rework or REVIEW.search(title) or REVIEW.search(filename)) and '## Proportion' not in lines:
        errors.append(('rule_6_proportion', 1))
    if not rework and (REVIEW.search(title) or REVIEW.search(filename)):
        errors.extend(review_round_errors(lines))
        errors.extend(review_brief_warnings(lines))
        errors.extend(review_stage_errors(lines))
    if '## Tests to run' in lines and not test_level_ok(lines):
        errors.append(('rule_7_test_level', lines.index('## Tests to run') + 1))
    advice_or_review = not rework and any(p.search(t) for p in (REVIEW, ADVICE) for t in (title, filename))
    if '## Tests to run' in lines and not advice_or_review and not final_verify_ok(lines, raw):
        errors.append(('rule_8_final_verify', lines.index('## Tests to run') + 1))
    errors.extend(verify_option_warnings(lines, raw))
    errors.extend(receipt_test_warnings(raw))
    errors.extend(post_file_errors(raw))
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


def git_file(path):
    with path.open('rb') as stream:
        return stream.read(4096).decode('utf-8').strip()


def misplaced(path):
    """Whether the brief is inside a Git checkout but outside the briefs folder of that checkout and of the main one
    (`delegate` "Where files go"). It reads only Git's own files; a checkout it cannot read counts as none."""
    try:
        path = path.resolve()
        root = next((folder for folder in path.parents if (folder / '.git').exists()), None)
        if root is None:
            return False
        roots, link = [root], root / '.git'
        if link.is_file():
            admin = root / git_file(link).removeprefix('gitdir:').strip()
            if (admin / 'commondir').is_file():
                roots.append((admin / git_file(admin / 'commondir')).resolve().parent)
        # A repository that still has only the older `.orchestration/` folder keeps using it.
        return not any(path.is_relative_to(base / ('.finolabs' if (base / '.finolabs').is_dir()
                                                   or not (base / '.orchestration').is_dir() else '.orchestration')
                                           / 'briefs') for base in roots)
    except (OSError, ValueError, RuntimeError):
        return False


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
        if misplaced(path):
            errors.append(('rule_1_location', 1))
    except (OSError, ValueError, UnicodeError):
        errors = [('rule_1_unreadable', 1)]
    for rule, line in errors:
        print(f"{'warning ' if rule in WARNINGS else ''}{rule} line={line}")
    return 1 if any(rule not in WARNINGS for rule, _ in errors) else 0


if __name__ == '__main__':
    raise SystemExit(main())
