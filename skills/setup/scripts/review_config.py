#!/usr/bin/env python3
"""Read review roles and posting state from canonical host.md; never write settings.

Setup alone writes these sections after confirmation. Invalid sections grant no
roles or posting capability. Dates describe checks, not permission or access.
"""
import datetime
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
from review_limits import host_text

FAMILIES = ("claude", "codex", "antigravity", "zcode")
ROLES = ("code review", "security review", "navigator", "judge")
AGENTS = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


def section(text, heading, maximum=10):
    """Ignore fenced examples; refuse duplicate headings and oversized sections."""
    visible, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            continue
        if match:
            fence = match[1]
        else:
            visible.append(line)
    if fence:
        return None
    text = "\n".join(visible)
    parts = re.split(r"^## ([^\r\n]+?)[ \t]*\r?$", text, flags=re.M)
    found = [parts[i + 1] for i in range(1, len(parts), 2) if parts[i] == heading]
    if len(found) != 1:
        return None
    lines = found[0].strip().splitlines()
    return lines if len(lines) <= maximum else None


def machine_families(text):
    lines = section(text, "Agents on this machine", 30)
    if lines is None:
        return set(), set()
    seen, present = set(), set()
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] not in AGENTS:
            continue
        family = AGENTS[cells[0]]
        if family in seen or len(cells) != 5 or cells[1] not in {"yes", "no", "unverified"}:
            return set(), set()
        seen.add(family)
        if cells[1] == "yes":
            present.add(family)
    return seen, present


def present_families(text):
    return machine_families(text)[1]


def facts(text, source=None):
    """The resolver's closed facts (`decision_matrix.py summary`, part G1) and its source. `source` is the resolver's
    source state for this host text (`decision_matrix.load_source`); without it, the host text alone decides (no file),
    so a caller that holds only a synthetic text never reads the data root's matrix file."""
    import decision_matrix as dm  # the resolver imports this module, so it is loaded on first use
    source = source or dm.source_state(text, None)
    return dm.closed_facts(dm.Context(text, source.data, source.state), source), source


def review_families(text, source=None):
    """Present families that may review: while the resolver routes (a confirmed matrix file or a usable legacy
    section), only those with an install or agent line there (an extra command, `claude<suffix>`, `codex<suffix>` or
    `zcode<suffix>`, is its prefix's family); a present family without one never reviews. Otherwise every present
    family."""
    present = present_families(text)
    found, _ = facts(text, source)
    if not found["routes"]:
        return present
    return present & found["lined"]


def usable(matrix):
    """A present matrix counts only when it is valid and its own consent is yes; otherwise roles and judge are unset."""
    return matrix.state == "valid" and matrix.consent == "yes"


def matrix_agents(text, source=None):
    """Number of agent lines (or a confirmed file's installs) while the resolver routes; None otherwise."""
    found, _ = facts(text, source)
    return found["agents"] if found["routes"] else None


def matrix_state(text, source=None):
    """`absent` (no file and no section) leaves roles unset (the no-roles default), `valid` lets the resolver's source
    alone decide, `unset` means nothing may be routed (an unusable section, or a rejected file without a usable one)."""
    found, source = facts(text, source)
    return "valid" if found["routes"] else "absent" if source.state == "none" else "unset"


def family_of(agent):
    """The family of one matrix agent name: an extra command (`claude<suffix>`, `codex<suffix>`, `zcode<suffix>`) is its prefix's family."""
    return next(f for f in FAMILIES if agent.startswith(f))


def read_roles(text, source=None):
    """Roles and the judge come only from the resolver's source while it routes: a role is the install family of its
    row's first candidate, in the legacy reader the role holder's; the retired `## Agent roles` section is never read."""
    import decision_matrix as dm
    found, _ = facts(text, source)
    if not found["routes"]:
        return {"judge": "host"}
    rows = {row: role.replace("-", " ") for role, row in dm.ROLE_ROWS.items()}
    return {"judge": found["judge"], **{rows[row]: family for row, family in found["roles"].items()}}


def read_posting(text, today=None):
    """Grammar: '- <family>: <state> (checked YYYY-MM-DD)'; whole-section fallback."""
    today = today or datetime.date.today()
    lines = section(text, "Review posting")
    result = {}
    if lines is None:
        return result
    for line in lines:
        match = re.fullmatch(r"- (claude|codex|antigravity|zcode): (yes|no|unverified) \(checked (\d{4}-\d{2}-\d{2})\)", line)
        if not match or match[1] in result:
            return {}
        family, value, checked = match.groups()
        try:
            date = datetime.date.fromisoformat(checked)
        except ValueError:
            return {}
        if date > today:
            return {}
        result[family] = value
    return result


SECURITY_FALLBACK = re.compile(r"- Same-family security fallback: (yes|no) \((\d{4}-\d{2}-\d{2})\)")


def security_fallback(text, today=None):
    """True only when `## Reviews` holds exactly one `- Same-family security fallback: yes (YYYY-MM-DD)` line with a
    real date not in the future (owner decision 17/11/2026). `no`, a malformed or duplicate line, or no section is False.
    The choice lets merge_check.py's same-family fallback run outside an away lease; it grants nothing by itself."""
    today = today or datetime.date.today()
    lines = section(text, "Reviews", 30)
    if lines is None:
        return False
    found = [line for line in lines if line.startswith("- Same-family security fallback:")]
    if len(found) != 1:
        return False
    match = SECURITY_FALLBACK.fullmatch(found[0].rstrip())
    if not match:
        return False
    try:
        date = datetime.date.fromisoformat(match[2])
    except ValueError:
        return False
    return match[1] == "yes" and date <= today


AUTO_MERGE = re.compile(r"- Auto-merge: (on|off) \((\d{4}-\d{2}-\d{2})\)")


def auto_merge(text, today=None):
    """True only when `## Reviews` holds exactly one `- Auto-merge: on (YYYY-MM-DD)` line with a real date not in the
    future (owner decisions 30/11/2026, docs/specs/auto-merge.md). `off`, a malformed or duplicate line, or no section
    is False. The user-scope value only; `auto_merge.py` lets an approved project value override it."""
    today = today or datetime.date.today()
    lines = section(text, "Reviews", 30)
    if lines is None:
        return False
    found = [line for line in lines if line.startswith("- Auto-merge:")]
    if len(found) != 1:
        return False
    match = AUTO_MERGE.fullmatch(found[0].rstrip())
    if not match:
        return False
    try:
        date = datetime.date.fromisoformat(match[2])
    except ValueError:
        return False
    return match[1] == "on" and date <= today
