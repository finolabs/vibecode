#!/usr/bin/env python3
"""Print the budget and run form for one task, with the tier and effort of its resolved line.

Takes the task's kind and grade, and the tier and effort of the first candidate
`decision_matrix.py resolve` (or `route_pick.py pick`) printed for it: the
resolver is the one source of models, efforts and order (docs/specs/
decision-matrix.md part G2), so this script holds no tier or effort table and
no family order. It prints one line: the tier and effort it was given, the
budget and how the run starts, both from the grade. A frontier tier or an
effort above `medium` adds `reason=required`: the dispatch line and the ledger
label must say why (owner decision, 30/11/2026). The script runs no model,
reads no file and makes no network call; the model is the resolved line's, so
the line says `model=coordinator`.

Usage:
  route_task.py --kind <kind> --grade <grade> --tier <tier> --effort <effort>

with the words of KINDS, GRADES, TIERS and EFFORTS below; the tier and the
effort are the resolved line's.

Exits 0 with the line, 2 on an invalid argument.
"""

import argparse
import sys

KINDS = ("implement", "review", "advise", "committee")
GRADES = ("easy", "medium", "hard", "very-hard", "ultra-hard")
TIERS = ("fast", "strong", "frontier")
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # the resolver's common scale (`scale=`)

# `delegate` "Decision matrix": grade -> (budget, runs as) for implementation.
RUN_FORM = {
    "easy": ("20", "headless"),
    "medium": ("30-45", "headless"),
    "hard": ("60-90", "headless"),
    "very-hard": ("90-per-sub-run", "session"),
    "ultra-hard": ("90-per-sub-run", "session"),
}
# `delegate` "Budget and liveness" for the other kinds.
BUDGET = {"review": "30", "advise": "15-30", "committee": "30-45"}


def route(kind, grade, tier, effort):
    """The fields of the route line, in print order."""
    budget, runs_as = RUN_FORM[grade]
    if kind != "implement":
        budget, runs_as = BUDGET[kind], "fresh-context"
    fields = {"kind": kind, "grade": grade, "tier": tier, "effort": effort, "budget-min": budget, "runs-as": runs_as}
    if kind != "implement":
        fields["agent-rule"] = "not-the-implementer"
    if tier == "frontier" or effort != "medium":
        fields["reason"] = "required"
    fields["model"] = "coordinator"
    return fields


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--grade", required=True, choices=GRADES)
    parser.add_argument("--tier", required=True, choices=TIERS, help="the resolved first candidate's model tier")
    parser.add_argument("--effort", required=True, choices=EFFORTS, help="the resolved first candidate's scale word")
    args = parser.parse_args(argv)
    fields = route(args.kind, args.grade, args.tier, args.effort)
    print("route " + " ".join(f"{key}={value}" for key, value in fields.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
