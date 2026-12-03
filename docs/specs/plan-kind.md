# A `plan` kind of work in the assignment matrix

Status: implemented; in 0.3.5: the `plan` role, `route_pick.py --kind plan` ordering, the setup question and the Spec Kit adapter line; live-host routing remains unverified.

This document extends [assignment-matrix.md](assignment-matrix.md) and [matrix-models.md](matrix-models.md). Where they disagree, this document wins.

## Why

The matrix routes work by level, by "works on" type and, through `models` rules, by kind (`implement` and the role names). Nothing covers planning, so a user who wants one helper (for example a second Claude Code install on a frontier model) to take the Spec Kit planning phases can only write that as prose in the host config, which no script reads.

## Owner decision (30/11/2026)

Add a routable `plan` kind now, beside an advisory host-config line for the same preference. `plan` covers the Spec Kit planning phases: specify, clarify, plan, tasks, analyze and checklist.

## Design

1. **A role, not a "works on" type.** `plan` joins `ROLES` in `assignments.py` (every copy), so it is also a kind a `models` rule can name (`for plan`).
   - A "works on" type filters candidates: `route_pick.py --type <t>` lists only agents whose line names the type, and types describe what implementation work touches (frontend, video), not a phase of the workflow. A planning phase can touch any type.
   - A role names one owner at most, which is the preference the owner stated: one helper first, the others as fallback. It reuses the role grammar, the duplicate-role check, the setup role question and `models` rules unchanged.
2. **Ordering.** `route_pick.py pick --kind plan` puts the surviving agent that holds the `plan` role first; every other survivor keeps line order. A dropped holder (level outside its range, out of quota, unreachable, author family) prints its usual `drop` line and the rest stay in line order, so the fallback needs no extra rule. Without a holder the answer is the same as for any other kind. `--kind` still never filters candidates, and no other kind changes order: generalising "the role holder first" to the review and advisor kinds is left out, because their consumers (`review_route.py`, `advisor`) already read the role holder themselves (superseded in part on 04/12/2026: a review role's holder goes first when its line pins the model of that review, [higher-model-reviews.md](higher-model-reviews.md) part F).
3. **Setup.** `/setup roles` (and `/setup delegation`) asks `plan` with `ui-review` in the second role call. Its recommendation differs from the review roles: planning gains nothing from a second family, so it recommends the chosen helper with the strongest planning model, whatever its family, another install of the coordinator's family included. The session-start `Roles:` line is unchanged: `plan` is not a review role.
4. **Use.** `coding-router`'s Spec Kit adapter and `delegate` "Route" say to run `route_pick.py pick --kind plan --level <n>` before handing a planning phase to another agent. The coordinator still owns the artifacts, asks clarify's questions through the user and accepts every result. Advisory (agent judgment); the script only orders candidates and grants nothing.

## Compatibility

A matrix without `plan` reads and routes as before. An older install that shares the host config treats a matrix with an unrecognized role (`plan`, `ui-review` or `docs-review`) as invalid and loses all matrix routing. Update every install that shares the config before saving the new roles.

## Tests

`tests/test_assignments.py` (role, rules, duplicate holder), `tests/test_route_pick.py` (`PlanKindTest`: holder first, other kinds unchanged, dropped holder, no holder, the command line) and `tests/test_matrix_setup.py` (the role list in `choices`).
