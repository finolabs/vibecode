#!/usr/bin/env python3
"""Check the release record's drift rows against locally merged pull requests."""
import argparse
from collections import Counter, defaultdict
from difflib import unified_diff
from pathlib import Path, PurePosixPath
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from related_places import changed_skills, comparison, in_scope, related_places
from select_tests import blob_texts, git_text, tree_files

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
SETTING_KEY = r"""["']([A-Za-z][\w -]*)["']"""
SETTING_FIELDS = re.compile(SETTING_KEY + r'\s*:|^\s*([A-Za-z][\w.-]*)\s*=')
SETTING_ACCESS = r'(?:\.get\(|\[)\s*' + SETTING_KEY
SETTINGS_ACCESS = re.compile(r'\b(?:settings|project_settings|machine_settings)' + SETTING_ACCESS)
SCHEMA_ACCESS = re.compile(r'\b\w+' + SETTING_ACCESS)
TEMPLATE_FIELD = re.compile(r'^\s*- ([A-Za-z][\w -]*):')
RESULT = re.compile(r'(?:checked|deferred by the owner):\s*(.*)')
CHANGED = re.compile(r'changed in #([1-9][0-9]*)')
SEPARATOR = re.compile(r':?-{3,}:?')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')


def read_git(*args):
    value = git_text('.', *args)
    if value is None:
        raise ValueError('could not read the Git comparison')
    return value


def commit(ref):
    return read_git('rev-parse', '--verify', '--end-of-options', f'{ref}^{{commit}}').strip()


def release_tip(head, record):
    """A published tag may point to the release PR's merge into main."""
    version = re.fullmatch(r'release-(\d+\.\d+\.\d+)\.md', record.name)
    if version:
        parents, subject = read_git('show', '-s', '--format=%P%x09%s', head).rstrip('\n').split('\t', 1)
        if (len(parents.split()) == 2 and MERGE_SUBJECT.fullmatch(subject)
                and subject.endswith(f'/dev/v{version[1]}')
                and git_text('.', 'rev-parse', '--verify', f'refs/tags/v{version[1]}^{{commit}}') == head + '\n'):
            return parents.split()[1]
    return head


def merged_prs(base, head):
    if git_text('.', 'merge-base', '--is-ancestor', base, head) is None:
        raise ValueError('base must be an ancestor of the release head')
    history = read_git('log', '--first-parent', '--merges', '--reverse', '--format=%P%x09%s', f'{base}..{head}')
    seen = set()
    for line in history.splitlines():
        parents, subject = line.split('\t', 1)
        match = MERGE_SUBJECT.fullmatch(subject)
        if match:
            number = match[1]
            if number in seen or len(parents.split()) != 2:
                raise ValueError(f'ambiguous merge for #{number}')
            seen.add(number)
            yield number, parents.split()


def settings_file(path):
    return PurePosixPath(path).stem in {'settings', 'settings_writer', 'config', 'host-template', 'project-settings'}


def settings_keys(changed, before, after):
    """Take key names from added and removed settings fields and accesses."""
    names = set()
    for path in changed:
        schema = settings_file(path)
        access = SCHEMA_ACCESS if schema else SETTINGS_ACCESS
        patch = unified_diff(before.get(path, '').splitlines(), after.get(path, '').splitlines(), n=0)
        for line in patch:
            if not line.startswith(('+', '-')) or line.startswith(('+++ ', '--- ')):
                continue
            names.update(access.findall(line[1:]))
            if schema:
                names.update(quoted or assigned for quoted, assigned in SETTING_FIELDS.findall(line[1:]))
                if path.endswith('.md'):
                    names.update(TEMPLATE_FIELD.findall(line[1:]))
    return names


def agent_skills_block(text):
    section = re.search(r'^## Agent skills[ \t]*\n(.*?)(?=^#{1,2} |\Z)', text, re.M | re.S)
    return section[1].strip() if section else ''


def places(first, head):
    base, changed, files = comparison(first, head)
    skills = changed_skills(changed)
    candidates = {path for path in changed if path.endswith('.py') or settings_file(path)}
    before_paths = candidates | ({'CLAUDE.md'} & changed)
    before = (blob_texts('.', {path: blob for path, blob in tree_files('.', base).items() if path in before_paths})
              if before_paths else {})
    blobs = {path: blob for path, blob in files.items() if in_scope(path)}
    contents = blob_texts('.', blobs)
    outside_scope = {path: files[path] for path in candidates - blobs.keys() if path in files}
    names = skills | settings_keys(candidates, before, contents | blob_texts('.', outside_scope))
    for path in changed:
        file = PurePosixPath(path)
        if 'scripts' in file.parts[:-1]:
            names.update((file.name, file.stem))
    words = re.compile(r'(?<![\w-])(?:' + '|'.join(map(re.escape, sorted(names))) + r')(?![\w-])'
                       if names else r'(?!)')
    matches, links, hosts = related_places(changed, blobs, contents, words)
    required = FIXED | {f'skills/help/references/skills/{name}.md' for name in skills}
    required.update(path for path in files
                    if path.startswith('docs/diagrams/') and path.count('/') == 2 and path.endswith('.html'))
    required.update(path for _, paths in matches.values() for path in paths)
    required.update(path for path, _ in links)
    required.update(hosts)

    if ('CLAUDE.md' in changed
            and agent_skills_block(before.get('CLAUDE.md', '')) != agent_skills_block(contents.get('CLAUDE.md', ''))):
        changed.add(AGENT_SKILLS)
    return required - changed, changed


def table_cells(line):
    line = line.strip()
    if not line.startswith('|') or not line.endswith('|'):
        return []
    return [cell.strip().replace(r'\|', '|') for cell in re.split(r'(?<!\\)\|', line[1:-1])]


def drift_rows(text):
    """Read only the drift section; keep old Surface rows for diagnostics."""
    rows = defaultdict(list)
    section = False
    number = header = fence = None
    for line in text.splitlines():
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        if re.match(r'^#{1,2}\s', line):
            if section:
                break
            section = line.rstrip() == '## Drift review'
        if not section:
            continue
        if line.startswith('### '):
            match = re.fullmatch(r'### #([1-9][0-9]*)\s*', line)
            number = match[1] if match else None
            header = None
        cells = table_cells(line)
        if not number or not cells:
            header = None
            continue
        if cells in (['Place', 'Result'], ['Surface', 'Result']):
            header = cells[0]
        elif header in ('Place', 'Surface') and len(cells) == 2 and all(SEPARATOR.fullmatch(c) for c in cells):
            header = 'valid' if header == 'Place' else 'legacy'
        elif header in ('valid', 'legacy'):
            place = cells[0].replace('`', '')
            if place:
                rows[number].append((place, cells[1] if header == 'valid' and len(cells) == 2 else ''))
        else:
            header = None
    return rows


def valid_result(result, place, later):
    changed = CHANGED.fullmatch(result)
    if changed:
        return place in later.get(changed[1], ())
    reason = RESULT.fullmatch(result)
    return bool(reason and any(character.isalnum() for character in reason[1]))


def check(base, head, record):
    prs = [(number, *places(*parents)) for number, parents in merged_prs(base, head)]
    rows = drift_rows(record)
    missing = []
    checked = 0
    later = {}
    for number, required, changed in reversed(prs):
        entries = rows[number]
        counts = Counter(place for place, _ in entries)
        valid = {place for place, result in entries
                 if counts[place] == 1 and valid_result(result, place, later)}
        missing.extend((int(number), place) for place in (required | counts.keys()) - valid)
        checked += len(valid)
        later[number] = changed
    for number, place in sorted(missing):
        print(f'missing #{number} {place}')
    if missing:
        return 1
    print(f'drift ok ({len(prs)}, {checked})')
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
