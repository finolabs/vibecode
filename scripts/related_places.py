#!/usr/bin/env python3
"""List related places to check before marking a pull request ready.

From the checkout, compare HEAD with its merge base and search the committed
text with a line-by-line regex. This maintainer report is advisory.
"""
import argparse
from itertools import islice
from pathlib import Path, PurePosixPath
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from select_tests import blob_texts, git_text, tree_files

HOST_FILES = {'CLAUDE.md', 'rules/AGENTS.md'}
TEXT_FOLDERS = {'agents', 'docs', 'hooks', 'rules', 'scripts', 'skills'}
TEXT_SUFFIXES = {'.md', '.py', '.json', '.js', '.sh', '.yaml', '.yml', '.toml'}
SKILL_REFERENCE = re.compile(r'''
    (?:`[/$]?|(?<![\w./:$-])(?:/|(?=finolabs-vibecode:)))
    (?:finolabs-vibecode:)?([\w-]+)
    (?=$|[\s`"'),;!?\]}>]|\.(?![\w./]))
''', re.VERBOSE)
ROW_LIMIT = 60
LINE_LIMIT = 8


def host_file(path):
    return path in HOST_FILES or PurePosixPath(path).name == 'SKILL.md'


def in_scope(path):
    file = PurePosixPath(path)
    return host_file(path) or (file.suffix in TEXT_SUFFIXES
                               and (len(file.parts) == 1 or file.parts[0] in TEXT_FOLDERS))


def snapshot(base):
    head = (git_text('.', 'rev-parse', '--verify', 'HEAD^{commit}') or '').strip()
    if not head:
        raise ValueError('missing HEAD')
    _, changed, files = comparison(base, head)
    blobs = {path: blob for path, blob in files.items() if in_scope(path)}
    return changed, blobs, blob_texts('.', blobs)


def comparison(base, head):
    ancestor = (git_text('.', 'merge-base', '--', base, head) or '').strip()
    if not ancestor:
        raise ValueError('missing merge base')
    paths = git_text('.', 'diff', '--name-only', '-z', '--no-ext-diff', '--no-textconv',
                     '--no-renames', ancestor, head, '--')
    if paths is None:
        raise ValueError('diff unavailable')
    changed = set(paths.rstrip('\0').split('\0')) if paths else set()
    return ancestor, changed, tree_files('.', head)


def matching_lines(words, content):
    matches = (str(number) for number, line in enumerate(content.splitlines(), 1) if words.search(line))
    return ', '.join(islice(matches, LINE_LIMIT))


def print_section(title, rows):
    print(f'\n{title}')
    for row in rows[:ROW_LIMIT]:
        print(row)
    if len(rows) > ROW_LIMIT:
        print(f'{len(rows) - ROW_LIMIT} more places omitted ({ROW_LIMIT}-row limit). Try a narrower --words pattern.')


def changed_skills(changed):
    return {path.split('/')[1] for path in changed if path.startswith('skills/') and path.count('/') >= 2}


def related_places(changed, blobs, texts, words):
    """Return word matches (with copies), skill links, and host entry files."""
    skills = changed_skills(changed)
    matches, links = {}, []
    for path, content in sorted(texts.items()):
        if path in changed:
            continue
        if not host_file(path):
            key = (PurePosixPath(path).name, blobs[path])
            if key in matches:
                matches[key][1].append(path)
            else:
                lines = matching_lines(words, content)
                if lines:
                    matches[key] = (lines, [path])
        if path.startswith('skills/') and path.split('/')[1] not in skills:
            linked = skills.intersection(SKILL_REFERENCE.findall(content))
            if linked:
                links.append((path, linked))

    hosts = {path for path in texts.keys() | changed if host_file(path)}
    return matches, links, hosts


def report(changed, blobs, texts, words):
    matches, links, hosts = related_places(changed, blobs, texts, words)
    rows = [f'{path}: {lines}' + (f' (identical copies: {", ".join(copies)})' if copies else '')
            for lines, (path, *copies) in matches.values()]
    print_section('Untouched places with matching words', rows)
    print_section('Places in untouched skills that reference touched skills',
                  [f'{path}: references {", ".join(sorted(linked))}' for path, linked in links])
    print('\nFiles hosts read first')
    for path in sorted(hosts):
        status = 'changed' if path in changed else 'untouched'
        lines = matching_lines(words, texts.get(path, ''))
        print(f'{path}: {status}' + (f' (lines {lines})' if lines else ''))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--base', required=True, help='base commit or ref')
    parser.add_argument('--words', required=True, help='regex for the words of the changed rule')
    args = parser.parse_args(argv)
    try:
        words = re.compile(args.words)
    except (re.error, OverflowError, RecursionError):
        parser.error('--words is an invalid regex')
    try:
        changed, blobs, texts = snapshot(args.base)
    except ValueError:
        print('related_places: could not read the Git comparison', file=sys.stderr)
        return 1
    report(changed, blobs, texts, words)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
