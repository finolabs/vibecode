# Frozen reader functions from scripts/sandbox_policy.py at e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for settings parity; not imported by product code.
import datetime
import os
from pathlib import Path
import re
import data_root as dr
import baseline_load_guard_config as load_guard_config


SECTION = '## Sandbox'


HOST = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]')


API_HOST = 'api.github.com'


def switched_off():
    return os.environ.get('FNL_SHARED_SANDBOX', '').lower() == 'off'


def folders(value):
    """Literal absolute folders only: no pattern, no relative part, and nothing host.md would not read back as it is
    (a line separator, a space at the end, a comment mark)."""
    result = value.split(', ')
    for folder in result:
        path = Path(folder)
        if (not path.is_absolute() or '..' in path.parts or str(path) != folder or not folder.isprintable()
                or folder != folder.strip() or '<!--' in folder or '-->' in folder):
            raise ValueError('refused folder')
        literal(folder)
    return result


def literal(path):
    """`srt` reads these characters as a pattern, so a path that holds one could widen the policy."""
    if re.search(r'[*?\[\]\x00-\x1f\x7f]', str(path)):
        raise ValueError('refused path')
    return path


ROW = re.compile(r'- (Shared sandbox|srt|Network|Extra writable|Extra read-denied|Antigravity desktop): (.+)')


def reading(text):
    """The `## Sandbox` settings as a dict when on, else None; a malformed section is off."""
    try:
        _, entries = load_guard_config.heavy_jobs(text, SECTION)
        values = {}
        for line in entries.values():
            if not line.strip():
                continue
            match = ROW.fullmatch(line)
            if not match or match[1] in values:
                raise ValueError('invalid sandbox section')
            values[match[1]] = match[2]
        state = re.fullmatch(r'on(?: \((\d{4}-\d{2}-\d{2})\))?', values.get('Shared sandbox', ''))
        program = re.fullmatch(r'(/.+), version (\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?)', values.get('srt', ''))
        if not state or not program:
            return None
        if state[1]:
            datetime.date.fromisoformat(state[1])
        hosts = values.get('Network', API_HOST).split(', ')
        if not all(HOST.fullmatch(host) for host in hosts):
            raise ValueError('refused host')
        [srt] = folders(program[1])
        desktop = folders(values['Antigravity desktop']) if 'Antigravity desktop' in values else []
        if desktop and [Path(item).name for item in desktop] != ['node', 'desktop.mjs']:
            raise ValueError('refused desktop command')
        return {'srt': Path(srt), 'version': program[2], 'hosts': hosts, 'desktop': desktop,
                'writable': folders(values['Extra writable']) if 'Extra writable' in values else [],
                'read_denied': folders(values['Extra read-denied']) if 'Extra read-denied' in values else []}
    except ValueError:
        return None


def malformed(text):
    """Whether host.md has a Sandbox section that neither `reading` can use nor says off, so that runs start without
    it."""
    try:
        heading, entries = load_guard_config.heavy_jobs(text, SECTION)
        states = [line for line in entries.values() if line.startswith('- Shared sandbox:')]
        off = states == ['- Shared sandbox: off'] and all(map(ROW.fullmatch, filter(str.strip, entries.values())))
        present = heading is not None
    except ValueError:
        present, off = re.search(r'^## Sandbox\s*$', text, re.M) is not None, False
    return present and not off and reading(text) is None


def configuration():
    if switched_off():
        return None
    try:
        return reading(dr.read_data('host.md', load_guard_config.LIMIT).decode())
    except (OSError, ValueError):
        return None
