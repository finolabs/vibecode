#!/usr/bin/env python3
"""Read review roles and posting state from canonical host.md; never write settings.

Setup alone writes these sections after confirmation. Invalid sections grant no
roles or posting capability. Dates describe checks, not permission or access.
"""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
import data_root
import settings
from review_limits import host_text

FAMILIES = ("claude", "codex", "antigravity", "zcode")
ROLES = ("code review", "security review", "judge")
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
    return settings.agents(settings.snapshot_for(text))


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
    return settings.review_posting(settings.snapshot_for(text), today)


def posting_states(text, today=None):
    """`read_posting`, with `yes` for each family that has proved it: its accepted review in the local ledger recorded
    a posted comment (`ledger.py finish --review-url`). A recorded `no` stays."""
    posting = read_posting(text, today)
    return {**posting, **{family: "yes" for family in posted_families() if posting.get(family) != "no"}}


def posted_families():
    """Families with an accepted, posted review in the local ledger; an unreadable ledger or line proves nothing."""
    try:
        text = data_root.read_data("ledger.jsonl", 16 * 1024 * 1024).decode()
    except (OSError, ValueError):
        return set()
    starts, found = {}, set()
    for line in text.split("\n"):
        if '"review' not in line:  # a review start holds the kind, its finish the comment fields
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            continue
        if record.get("event") == "start" and record.get("kind") == "review":
            agent = record.get("agent")
            starts[record["id"]] = record.get("coordinator", "claude") if agent == "subagent" else agent
        elif (record.get("event") == "finish" and record.get("outcome") == "accepted"
              and record.get("review_posted") is True and record.get("review_comments")
              and record.get("accept_unverified") is not True):
            agent = starts.get(record["id"])
            found.update(family for family in FAMILIES if isinstance(agent, str) and agent.startswith(family))
    return found


def security_fallback(text, today=None):
    return settings.security_fallback(settings.snapshot_for(text), today)


def auto_merge(text, today=None):
    return settings.auto_merge(settings.snapshot_for(text), today)
