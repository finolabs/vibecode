# Frozen reader functions from scripts/delegate_env.py at e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for settings parity; not imported by product code.
import re
import run_env


FAMILIES = ('claude', 'codex', 'antigravity', 'zcode')


def parse_section(text, family):
    """(approved names for `family`, whether the active section holds the legacy `- codex: CODEX_HOME` row)."""
    if family not in FAMILIES:
        raise ValueError('refused family')
    # Documentation is never an opt-in; unterminated comments fail closed.
    parts, position = [], 0
    while True:
        start = text.find('<!--', position)
        if start < 0:
            parts.append(text[position:])
            break
        parts.append(text[position:start])
        end = text.find('-->', start + 4)
        if end < 0:
            raise ValueError('invalid environment section')
        position = end + 3
    text = ''.join(parts)
    if '-->' in text:
        raise ValueError('invalid environment section')
    # A fenced example is documentation too: its lines are neither headings nor rows (an unclosed fence runs to the
    # end, so nothing after it is read as a setting).
    lines, fence = [], None
    for line in text.splitlines():
        marker = re.match(r' {0,3}(`{3,}|~{3,})', line)
        if fence is None and marker:
            fence = marker[1]
        elif fence is not None and marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) \
                and not line.strip()[len(marker[1]):].strip():
            fence = None
        elif fence is None:
            lines.append(line)
            continue
        lines.append('')
    headings = [i for i, line in enumerate(lines) if line.rstrip() == '## Delegate environment']
    if not headings:
        return [], False
    if len(headings) != 1:
        raise ValueError('duplicate section')
    begin = headings[0] + 1
    end = next((i for i in range(begin, len(lines)) if lines[i].startswith('## ')), len(lines))
    names = {f: [] for f in FAMILIES}
    empty, legacy = set(), False
    for line in lines[begin:end]:
        if not line.strip():
            continue
        match = re.fullmatch(r'- (claude|codex|antigravity|zcode): ([A-Z][A-Z0-9_]{0,63}|none)(; approved: yes)?', line)
        if not match:
            raise ValueError('invalid environment section')
        agent, name, approval = match.groups()
        if agent == 'codex' and name == 'CODEX_HOME':
            if legacy or 'codex' in empty:
                raise ValueError('duplicate environment name')
            legacy = True  # legacy pass-through row: `environment` migrates it to the checked folder form
            continue
        if name == 'none':
            if agent in empty or names[agent] or approval:
                raise ValueError('duplicate environment name')
            empty.add(agent)
            continue
        if name == 'FNL_STATE_DIR':
            continue  # legacy row saved before 0.3.5: never forwarded (the child gets FNL_METRICS=off), others still apply
        run_env.validate_name(name)
        if agent in empty or name in names[agent] or name in (*run_env.BASE_NAMES, 'CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
            raise ValueError('duplicate environment name')
        if run_env.SENSITIVE.search(name) and not approval:
            raise ValueError('missing individual approval')
        names[agent].append(name)
    if legacy and 'codex' in empty:
        raise ValueError('duplicate environment name')
    return names[family], legacy
