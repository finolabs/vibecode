# Frozen copy of the reader functions of skills/setup/scripts/checkup.py at commit e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for tests/test_settings_parity.py (docs/specs/settings-file.md part 8.3); not imported by product code.
import datetime
import json
import math
import os
import re
import shlex
import stat
import sys
from pathlib import Path

import data_root
import data_root as dr


def unfenced(text):
    """Keep line numbers; recognize both Markdown fence characters."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if match:
            mark = match[1]
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not line.strip()[len(mark):].strip():
                fence = None
            continue
        if fence is None:
            yield number, line


def instruction_consent(text):
    sections, active = [], None
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    for _, line in unfenced(text):
        if re.match(r"^#{1,2} ", line):
            active = [] if line.strip() == "## Instruction check" else None
            if active is not None:
                sections.append(active)
        elif active is not None:
            active.append(line)
    if len(sections) != 1:
        return False
    values = [line.strip() for line in sections[0] if re.match(r"^- Instruction check:", line)]
    return len(values) == 1 and bool(re.fullmatch(r"- Instruction check: on(?:[ .].*)?", values[0]))


def item(check, status, reason):
    return {"check": check, "status": status, "reason": reason}


def project_tracking(text, root):
    """Diagnose the ledger join from the repository's approved settings file without exporting values."""
    import project_progress as pp
    rows = []
    try:
        pp.host_section(text)
    except ValueError:
        rows.append(item('project progress', 'unverified', 'invalid Project progress section'))
    state, stored = pp.store.settings_state(root)
    if state != 'unset' and state != 'approved':
        # The approved ledger alias is unknown, so the folder-name heuristic would guess: report setup instead.
        rows.append(item('project settings', 'unverified', 'project settings need setup again'))
        return rows
    settings = pp.repository_settings({}, root, stored)
    try:
        raw = dr.read_data('ledger.jsonl', 16 * 1024 * 1024).decode('utf-8')
        names = set()
        for line in raw.splitlines():
            if len(line) > 4096:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get('event') == 'start' and isinstance(row.get('project'), str):
                names.add(row['project'])
        folder = root.name.lower()
        resembles = any(min(len(folder), len(name)) >= 4 and
                        (folder in name.lower() or name.lower() in folder) for name in names)
        if 'Ledger project' not in settings and root.name not in names and resembles:
            rows.append(item('ledger-project mismatch', 'unverified',
                             'no ledger runs match the folder name; similar project names exist; set a ledger entry to confirm association'))
    except (OSError, ValueError, UnicodeError):
        pass
    return rows
