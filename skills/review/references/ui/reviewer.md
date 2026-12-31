# UI reviewer

Who runs it: `review_route.py --kind ui` names the family that owns the `ui-review` role of the assignment matrix, when that family is present, available and not the author, or is the author's with a higher model pinned for `ui-review` (pass `--level`); otherwise it routes the UI review as a code review (script). The user assigns the role in `/setup delegation`. A `models` rule `for ui-review` chooses that family's model, and `route_pick.py pick --kind ui-review --level <1-5>` takes it too.

**Advisory (agent judgment):** Assign the role to a family with a model strong at interpreting images. Confirm the routed reviewer can open the captures, including on the code-review fallback. A source-only reviewer cannot give a visual verdict.
