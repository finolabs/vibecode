#!/usr/bin/env python3
"""Check the release record's drift rows against locally merged pull requests."""
import argparse
from collections import Counter
from itertools import groupby
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from select_tests import git_text, tree_files

AGENT_SKILLS = 'CLAUDE.md: ## Agent skills'
FIXED = {
    'README.md',
    'skills/help/references/map.md',
    'skills/help/references/tips.md',
    'skills/help/references/troubleshooting.md',
    'skills/setup/references/check.md',
    'skills/update/references/upgrades.json',
    'PRIVACY.md',
    'docs/how-it-compares.md',
    'skills/delegate/references/host-template.md',
    'skills/setup/references/instructions/contract-template.md',
    'skills/setup/references/instructions/work-tracking-block.md',
    'rules/AGENTS.md',
    AGENT_SKILLS,
}

MERGE_SUBJECT = re.compile(r'Merge pull request #([1-9][0-9]*)(?: from .+)?')
SQUASH_SUBJECT = re.compile(r'.+ \(#([1-9][0-9]*)\)')
RESULT = re.compile(r'(?:checked|deferred by the owner):\s*(.*)')
CHANGED = re.compile(r'changed in #([1-9][0-9]*)')
SEPARATOR = re.compile(r':?-{3,}:?')
DIAGRAM = re.compile(r'(docs/diagrams/[^/]+?)(?:-light|-dark)?\.html')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')


def read_git(*args):
    value = git_text('.', *args)
    if value is None:
        raise ValueError('could not read the Git comparison')
    return value


def commit(ref):
    return read_git('rev-parse', '--verify', '--end-of-options', f'{ref}^{{commit}}').strip()


def release_tip(head, record):
    """Follow a release PR's merge into main to the release branch tip."""
    version = re.fullmatch(r'release-(\d+\.\d+\.\d+)\.md', record.name)
    if version:
        parents, subject = read_git('show', '-s', '--format=%P%x09%s', head).rstrip('\n').split('\t', 1)
        if (len(parents.split()) == 2 and MERGE_SUBJECT.fullmatch(subject)
                and subject.endswith(f'/dev/v{version[1]}')):
            return parents.split()[1]
    return head


def merged_prs(base, head):
    if git_text('.', 'merge-base', '--is-ancestor', base, head) is None:
        raise ValueError('base must be an ancestor of the release head')
    history = read_git('log', '--first-parent', '--format=%H%x09%P%x09%s', f'{base}..{head}')
    seen = set()
    for line in history.splitlines():
        merge, parents, subject = line.split('\t', 2)
        parents = parents.split()
        pattern = SQUASH_SUBJECT if len(parents) == 1 else MERGE_SUBJECT
        match = pattern.fullmatch(subject) if parents else None
        if match:
            number = match[1]
            if number in seen or len(parents) > 2:
                raise ValueError(f'ambiguous merge for #{number}')
            seen.add(number)
            yield number, parents[0], merge


def diagram_place(path):
    match = DIAGRAM.fullmatch(path)
    return f'{match[1]}.html' if match else path


def agent_skills_block(text):
    section = re.search(r'^## Agent skills[ \t]*\n(.*?)(?=^#{1,2} |\Z)', text, re.M | re.S)
    return section[1].strip() if section else ''


def places(first, merge):
    paths = read_git('diff', '--name-only', '-z', '--no-renames', first, merge, '--').strip('\0')
    changed = set(paths.split('\0')) if paths else set()
    if 'CLAUDE.md' in changed:
        before = git_text('.', 'show', f'{first}:CLAUDE.md') or ''
        after = git_text('.', 'show', f'{merge}:CLAUDE.md') or ''
        if agent_skills_block(before) != agent_skills_block(after):
            changed.add(AGENT_SKILLS)
    return {diagram_place(path) for path in changed}


def table_cells(line):
    line = line.strip()
    if not line.startswith('|') or not line.endswith('|'):
        return []
    return [cell.strip().replace(r'\|', '|') for cell in re.split(r'(?<!\\)\|', line[1:-1])]


def drift_cells(text):
    """Yield table cells inside the drift section, excluding fenced examples."""
    section = False
    fence = None
    for line in text.splitlines():
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            yield []
            continue
        if re.match(r'^#{1,2}\s', line):
            if section:
                break
            section = line.rstrip() == '## Drift review'
        if section:
            yield table_cells(line)


def drift_rows(text):
    tables = []
    legacy = set()
    for is_table, block in groupby(drift_cells(text), bool):
        if not is_table:
            continue
        header = next(block)
        if header not in (['Place', 'Result'], ['Surface', 'Result']):
            continue
        separators = next(block, [])
        if len(separators) != 2 or not all(SEPARATOR.fullmatch(cell) for cell in separators):
            continue
        if header[0] == 'Surface':
            # Collapse repeated invalid rows from the old per-PR format.
            legacy.update(cells[0].strip('`') for cells in block if cells[0])
        else:
            tables.append([(diagram_place(cells[0].strip('`')), cells[1] if len(cells) == 2 else '')
                           for cells in block])
    rows = [row for table in tables for row in table]
    return rows, legacy, len(tables) == 1


def valid_result(result, place, prs):
    changed = CHANGED.fullmatch(result)
    if changed:
        return place in prs.get(changed[1], ())
    reason = RESULT.fullmatch(result)
    return bool(reason and any(character.isalnum() for character in reason[1]))


def check(base, head, record):
    prs = {number: places(first, merge) for number, first, merge in merged_prs(base, head)}
    changed = set().union(*prs.values())
    skills = {path.split('/')[1] for path in changed if path.startswith('skills/') and path.count('/') >= 2}
    required = FIXED | {f'skills/help/references/skills/{name}.md' for name in skills}
    required.update(diagram_place(path) for path in tree_files('.', head) if DIAGRAM.fullmatch(path))

    rows, legacy, single_table = drift_rows(record)
    counts = Counter(place for place, _ in rows)
    valid = {place for place, result in rows
             if single_table and place and counts[place] == 1 and valid_result(result, place, prs)}
    expected = required | counts.keys() | legacy
    missing = (expected - valid) | legacy
    # Number the version's places in sorted order, even when only a few are missing.
    for number, place in enumerate(sorted(expected), 1):
        if place in missing:
            print(f'missing #{number} {place or "(empty place)"}')
    if missing:
        return 1
    print(f'drift ok ({len(prs)}, {len(valid)})')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--base', required=True, help='previous release tag')
    parser.add_argument('--record', required=True, type=Path, help='release record Markdown')
    parser.add_argument('--head', default='HEAD', help='release branch tip (default: HEAD)')
    args = parser.parse_args(argv)
    try:
        head = release_tip(commit(args.head), args.record)
        return check(commit(args.base), head, args.record.read_text(encoding='utf-8'))
    except ValueError as error:
        print(f'drift_check: {error}', file=sys.stderr)
    except OSError:
        print('drift_check: could not read the release record', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
