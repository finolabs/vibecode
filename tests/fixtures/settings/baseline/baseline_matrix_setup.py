# Frozen matrix_setup.py and assignments.py reader functions from e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for settings parity; not imported by product code.
import re
from types import SimpleNamespace


def headings(text):
    """Offsets and titles of level-one and level-two headings outside code fences, and whether a fence stays open."""
    found, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None  # a line with anything after the run, such as an info string, does not close a fence
        elif fence is None and re.match(r'^#{1,2} ', line):
            found.append((offset, line.strip()))
        offset += len(line)
    return found, fence is not None


am = SimpleNamespace(headings=headings)


FAMILIES = {'Claude Code': 'claude', 'Codex': 'codex', 'Antigravity': 'antigravity', 'ZCode': 'zcode'}


def sections(text, title):
    """Offsets (start, end) of every real section with this title; refuse an open fence."""
    found, unclosed = am.headings(text)
    if unclosed:
        raise ValueError('ambiguous host section')
    spans = []
    for index, (start, name) in enumerate(found):
        if name == title:
            spans.append((start, found[index + 1][0] if index + 1 < len(found) else len(text)))
    return spans


def unfenced(body):
    """Lines of a section body outside code fences; only a bare closing fence closes one, as in `assignments.py`."""
    fence = None
    for line in body.splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None
        elif fence is None:
            yield line


def inventory_rows(text):
    """Coordinator family and {family: (present, checked)} from the canonical inventory; ValueError when ambiguous."""
    spans = sections(text, '## Agents on this machine')
    if len(spans) > 1:
        raise ValueError('duplicate inventory')
    if not spans:
        return None, None
    coordinator, rows, seen = None, {}, set()
    for line in unfenced(text[spans[0][0]:spans[0][1]]):
        match = re.fullmatch(r'Coordinator: (.+)', line.strip())
        if match:
            coordinator = FAMILIES.get(match[1].strip())
            continue
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if len(cells) != 5 or cells[0] not in FAMILIES:
            continue
        family = FAMILIES[cells[0]]
        present = {'yes': True, 'no': False}.get(cells[1], 'unverified')
        rows[family] = ('unverified', None) if family in seen else (present, cells[4])
        seen.add(family)
    return coordinator, rows


def posting_summary(text):
    """Family and state words from `## Review posting`; nothing else from that section is printed."""
    words = []
    for start, end in sections(text, '## Review posting')[:1]:
        for line in unfenced(text[start:end]):
            match = re.match(r'- (claude|codex|antigravity): (yes|no|unverified)\b', line)
            if match:
                words.append(f'{match[1]} {match[2]}')
    return ', '.join(words) or 'not recorded'


def allowed_models(text):
    """Model patterns recorded in `## Agents on this machine`; the fourth table column, comma separated."""
    allowed = []
    for start, end in sections(text, '## Agents on this machine')[:1]:
        for line in unfenced(text[start:end]):
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            if len(cells) >= 5 and not set(cells[3]) <= set('- '):
                allowed.extend(item.strip() for item in cells[3].split(','))
    return allowed
