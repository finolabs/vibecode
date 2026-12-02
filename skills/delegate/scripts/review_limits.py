"""Read review limits from the canonical host config."""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr


def host_text():
    """Never honor a repository or environment host-config override."""
    try:
        if dr.consent_root() is None:
            return ""
        return dr.read_data("host.md", 262144).decode("utf-8")
    except (OSError, UnicodeError, ValueError):
        return ""


def review_limit(text, name, default, minimum=0, maximum=None):
    """Take one valid limit line under one `## Reviews` heading, outside fences."""
    key = f"- {name}:"
    sections, active, fence = [], None, None
    for line in text.splitlines():
        mark = re.match(r"^\s*(`{3,}|~{3,})", line)
        if mark:
            if fence is None:
                fence = mark[1]
            elif mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and line.strip() == mark[1]:
                fence = None
            continue
        if fence is not None:
            continue
        if re.match(r"^#{1,2} ", line):
            active = [] if line.strip() == "## Reviews" else None
            if active is not None:
                sections.append(active)
        elif active is not None and line.startswith(key):
            active.append(line)
    if len(sections) != 1 or len(sections[0]) != 1:
        return default
    match = re.fullmatch(re.escape(key) + r" ([0-9]+)\s*", sections[0][0])
    if not match:
        return default
    try:
        limit = int(match[1])
    except ValueError:
        return default
    return limit if limit >= minimum and (maximum is None or limit <= maximum) else default


def rework_limit(text):
    return review_limit(text, "Rework limit", 2, minimum=2, maximum=4)
