#!/usr/bin/env python3
"""The one answer to "what would this install really run": model, effort, quota pool and quota state per assignment line.

Thin wrappers over the resolver's legacy reader, `decision_matrix.py` (docs/specs/decision-matrix.md part G1): the
functions others import (`runs`, `options`, `choice`, `install_labels`) and the `MATRIX` table stay here, read from
the resolver and its defaults file, until the last reader of part G2 moves (spec pull request 5 removes them).
`route_pick.py` prints `runs`, `review_route.py` routes reviews on it and `merge_check.py`'s fallback evidence reads its
quota pools, so none of them predicts another (docs/specs/higher-model-reviews.md part F).
It uses only the host text and cached quota status lines it is given.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import decision_matrix as dm

# The owner's model and effort matrix (owner decision, 01/12/2026), read from the resolver's defaults file: kind ->
# family -> the (model, effort) of each level 1-5. A view for the readers that still import it, not a second table.
MATRIX = {kind: {family: {level: tuple(cell) for level, cell in enumerate(rows, 1)} for family, rows in table.items()}
          for kind, table in dm.D["kinds"].items()}
for _alias, _target in dm.D["kind_alias"].items():
    MATRIX[_alias] = MATRIX[_target]
ORCHESTRATOR_NEON, ORCHESTRATOR_CARBON = MATRIX["implement"]["antigravity"][4][0], MATRIX["implement"]["antigravity"][5][0]
LUNA, CARBON = dm.LUNA, dm.CARBON
VISUAL_TYPES = tuple(dm.VISUAL["types"])
EXCLUDED, FRONTIER, SUFFIX = dm.UNAVAILABLE, dm.FRONTIER, dm.SUFFIX
EFFORTS, TOP, LEVEL_FLOOR = dm.SCALE, dm.TOP, dm.LEVEL_FLOOR
EXTRA_KINDS = ("mechanical", "base-merge")
DISPLAY = dm.DISPLAY
coordinator = dm.host_coordinator
unreachable = dm.unreachable
quota_pool = dm.quota_pool
below_floor = dm.below_floor
install_labels = dm.install_labels
cell = dm.legacy_cell
capped = dm.capped
choice = dm.legacy_choice
line_of = dm.line_of


model_state = dm.model_state
Run = dm.Run


def _pooled(found):
    for run in found:
        run.pool = quota_pool(run.family, run.model) if run.model is not None else None
    return found


def options(agent, entry, kind, level, work_type=None, retry=False):
    """`decision_matrix.legacy_options`: the runs one line offers, in order, each with its quota pool."""
    return _pooled(dm.legacy_options(agent, entry, kind, level, work_type, retry))


def option_state(lines, run, configured=None):
    """The quota state of one run on its own install; an unreadable status excludes nothing."""
    return dm.quota_of(lines, run.agent, run.model, configured)


def runs(text, lines, kind, level, work_type=None, dispatcher=None, retry=False, configured=None, *, author=None):
    """`decision_matrix.legacy_runs`: assignment lines in matrix order, the runnable plan holder or pinned review holder
    first, an out holder handing off to its first eligible twin; no spread (owner decision, 08/12/2026)."""
    return _pooled(dm.legacy_runs(text, lines, kind, level, work_type, dispatcher, retry, configured, author=author))


def independent_review(text, source, lines, kind, level, authors, dispatcher=None, configured=None,
                       open_runs=dict, retry=False):
    """One level-bound review query for both routers, with all authors excluded."""
    ctx = dm.Context(text, source.data, source.state, dispatcher, lines, open_runs,
                     authors=dict.fromkeys(authors))
    return dm.independent_review(ctx, source, "review." + kind, level, configured=configured, retry=retry)
