#!/usr/bin/env python3
"""Read-only upgrade-note checks and the legacy host settings Check reports.

`upgrade_state.py <state>` exits 0 when done, 1 when open, 3 when not applicable and 2 when unknown.
It reads the canonical machine settings, host prose, decision matrix and, for `repo-checks`, the
current repository's approved check list. It prints nothing, writes nothing and makes no network call.
"""

import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr  # noqa: E402

DONE, OPEN, UNKNOWN, NOT_APPLICABLE = 0, 1, 2, 3
LIMIT = 262144
GLOBAL_LINE = re.compile(r"(?:- )?(?:Ledger project|Task file):")
PARALLEL_LINE = re.compile(r"- Parallel (?:dispatches|per family):")
# Fixed names only; Check never prints a value from these sections or lines.
LEGACY = (("## Checks", "heading", "Checks"),
          ("## Project settings", "heading", "Project settings"),
          ("## Project labels", "heading", "Project labels"),
          ("Ledger project:/Task file: lines", "line", GLOBAL_LINE),
          ("Parallel lines in ## Limits", "line", PARALLEL_LINE))


def unfenced(text):
    """Lines outside fenced examples, which can neither opt in nor count as legacy."""
    fence = None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None:
            yield line


def headings(text):
    return {line[3:].strip() for line in unfenced(text) if line.startswith("## ")}


def legacy(text):
    """Fixed names of the retired host.md sections and lines still present."""
    found, titles = [], headings(text)
    lines = list(unfenced(text))
    for name, kind, pattern in LEGACY:
        if (pattern in titles) if kind == "heading" else any(pattern.match(line) for line in lines):
            found.append(name)
    return found


def host_text():
    try:
        return dr.read_data("host.md", LIMIT).decode("utf-8")
    except FileNotFoundError:
        return ""


def repo_checks():
    import checks_list as cl
    import project_progress as pp
    found = pp.find_root(os.getcwd())
    if found is None:
        return NOT_APPLICABLE
    checks, reason = cl.checks_for(pp.repository_code(found), root=found)
    return DONE if checks and not reason else OPEN


def state(name):
    if name == "repo-checks":
        return repo_checks()
    if dr.consent_root() is None:
        return UNKNOWN
    if name == "settings-file":
        import settings
        snap = settings.load(canonical_only=True)
        if snap.converted:
            # Done only when every area reads from settings.json and host.md holds no moved section.
            if snap.source in ("missing", "invalid", "unsupported"):
                return OPEN
            return OPEN if any(line.startswith("stale section:") for line in settings.show(snap)) else DONE
        if snap.error is not None and not isinstance(snap.error, FileNotFoundError):
            return UNKNOWN
        return OPEN if any(snap.state(area) == "legacy" for area in settings.AREAS) else NOT_APPLICABLE
    if name in {"afk", "afk-decisions", "afk-section"}:
        import settings as machine_settings
        snap = machine_settings.load(canonical_only=True)
        present, excerpts = machine_settings.afk_upgrade(snap)
        if name == "afk":
            return DONE if present else OPEN
        if name == "afk-decisions":
            return DONE if excerpts else OPEN
        if "Autopilot" in headings(snap.host()):
            return OPEN
        return DONE if present else NOT_APPLICABLE
    text = host_text()
    titles = headings(text)
    if name == "decision-matrix":
        # 0.4.0: open while the assignment matrix still routes (or changed after conversion), done once the file
        # routes or a newer version wrote it, not applicable with neither.
        found = matrix_state(text)
        return {"matrix": DONE, "unsupported": DONE, "none": NOT_APPLICABLE}.get(found, OPEN)
    if name in ("matrix", "roles-retired", "levels-retired", "levels") and matrix_state(text) == "matrix":
        # A converted machine has completed these migrations, also once the old section is removed.
        return DONE
    absent = dict(zip(("no-checks-section", "no-project-settings", "no-project-labels",
                       "no-global-lines", "no-parallel-lines"), (key for key, _, _ in LEGACY)))
    if name in absent:
        return OPEN if absent[name] in legacy(text) else DONE
    if name == "matrix":
        old = {"Agent roles", "Agent levels"} & titles
        if old:
            return OPEN
        return DONE if "Assignment matrix" in titles else NOT_APPLICABLE
    if name == "roles-retired":
        # Since 0.2.6 only the assignment matrix sets roles and the judge; `## Agent roles` is never read.
        if "Agent roles" not in titles:
            return DONE
        import assignments
        matrix = assignments.parse(text)
        return DONE if matrix.state == "valid" and matrix.consent == "yes" else OPEN
    if name == "levels-retired":
        # Since 0.3.1 only the assignment matrix sets levels; `## Agent levels` is read only by `matrix_setup.py migrate`.
        if "Agent levels" not in titles:
            return DONE
        import assignments
        matrix = assignments.parse(text)
        return DONE if matrix.state == "valid" and matrix.consent == "yes" else OPEN
    if name == "levels":
        # `## Agent levels` no longer counts (0.3.1): levels are recorded only in the assignment matrix.
        return DONE if "Assignment matrix" in titles else OPEN
    return UNKNOWN


def matrix_state(text):
    """The resolver's source state (part E7) of `decision-matrix.json` against this host config."""
    import decision_matrix as dm
    raw, refused = dm.read_file()
    return dm.source_state(text, raw, refused=refused).state


def main(argv=None):
    """Several states combine: unknown wins, then open; done unless every one is not applicable."""
    argv = sys.argv[1:] if argv is None else argv
    try:
        if not 1 <= len(argv) <= 8:
            return UNKNOWN
        states = [state(name) for name in argv]
    except Exception:
        return UNKNOWN
    for code in (UNKNOWN, OPEN):
        if code in states:
            return code
    return NOT_APPLICABLE if set(states) == {NOT_APPLICABLE} else DONE


if __name__ == "__main__":
    sys.exit(main())
