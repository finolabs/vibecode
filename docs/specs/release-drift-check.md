# Release drift check

Status: approved by the owner, 23/12/2026; reduced to one table per version with a new rule text the same day (owner: "Rút gọn"). Target: 0.4.3.

## Goal

A release cannot reach `main` while a place that describes the product still describes the old behaviour. Today the drift review before a tag is a table the coordinator fills by judgment, against a fixed list of surfaces, and nothing checks it. This spec turns the list into one a script derives from each merged pull request, and makes the release pull request fail its checks while any listed place has no row.

## Evidence

- `skills/delegate/references/host-template.md` last changed on 18/12/2026. It had no place for several installs of one family, for which build each install runs, or for the offered-model check of 0.4.2. No drift table named it, because it is not on the list in [docs/rules/conventions.md](../rules/conventions.md) "Docs that describe the product". A machine's `host.md` built from it drifted for seven weeks (fixed by hand on 23/12/2026; template fixed in #678).
- The 0.4.2 drift review (`docs/specs/release-0.4.2.md`) has 13 rows per merged pull request, most of them `—`. A dash records no reason, so a missed place and a place checked and found unaffected look the same.
- The diagram rule ([docs/rules/conventions.md](../rules/conventions.md) "Diagrams that describe the product") is advisory. The 0.4.2 diagrams needed a pull request of their own (#675) and a UI review at the last step, found only when the hosted merge check asked for it.
- `scripts/related_places.py` already derives, for one change, the places that name a changed skill, script or rule and were not touched. It runs only when someone remembers to run it before a pull request is ready.

## Places

The script lists these fixed surfaces once for the whole version, from the previous tag to the release branch head:

   - `README.md`: skill table, setup table, release and install text, diagram alt text and links.
   - `skills/help/references/skills/<name>.md` for each skill a pull request of the version changed, `skills/help/references/map.md`, `tips.md`, `troubleshooting.md`.
   - `skills/setup/references/check.md`.
   - `skills/update/references/upgrades.json`.
   - `PRIVACY.md`, `docs/how-it-compares.md`.
   - New: `skills/delegate/references/host-template.md`.
   - New: the instruction templates setup writes for users, `skills/setup/references/instructions/contract-template.md` and `work-tracking-block.md`.
   - New: `rules/AGENTS.md` and the `## Agent skills` block of `CLAUDE.md`.
   - New: each diagram in `docs/diagrams/`, its light and dark file as one place (the diagram rule keeps its own pull request; this only lists the rows).
Every place needs a row, whether or not a pull request of the version changed it.

Related places that `related_places.py` finds are not listed here. The author already runs it before a pull request is ready and names each place in its body (`CLAUDE.md` "Checks before committing").

## Rows

The release record (`docs/specs/release-X.Y.Z.md`) keeps its `## Drift review` section, one table for the version, columns `Place` and `Result`. A result is one of:

- `changed in #<number>`: that pull request of the version updated it;
- `checked: <reason>`: read against the change and still true, with the reason in a few words;
- `deferred by the owner: <reason>`: only with the owner's words, as for diagrams today.

A bare `—` no longer counts as a result.

## Enforcer

- `scripts/drift_check.py --base <previous tag> --record docs/specs/release-X.Y.Z.md`, a maintainer script beside `related_places.py`. It reads local Git only, recognizing standard pull request merge subjects and squash merge subjects ending in `(#N)` along first-parent history. A direct commit on that line whose subject ends in ` (#N)` counts as the squash merge of #N, so the drift check requires records for its changes. It makes no network call and changes nothing. It prints one line per missing or malformed row (`missing #<n> <place>`) and exits 1 when there is one, else prints `drift ok (<pull requests>, <rows>)` and exits 0.
- `.github/workflows/validate.yml`, job `checks`: on a pull request into `main` whose head branch is `dev/vX.Y.Z`, run the script with the previous tag and that version's record. The required `validate` check passes only when `checks` succeeds, so a missing row blocks the merge. Other pull requests skip the step.
- `coding-router` `references/version-flow.md`: in the `version-test` stage, the coordinator runs the script and fills the rows before the release pull request is marked ready (advisory; the check above is the gate).

Not in scope: a gate in `release_stage.py` for other repositories. The list of places is this repository's own rule; other repositories keep their own release checklists.

## Rule text

Replacement for the last sentence of [docs/rules/conventions.md](../rules/conventions.md) "Docs that describe the product":

> Before a release, `scripts/drift_check.py` lists the places on this list, the host config template, the instruction templates setup writes, `rules/AGENTS.md`, the `## Agent skills` block and the diagrams, once for the whole version. The release record's drift review holds one row for each, marked changed with its pull request, checked with a reason, or deferred by the owner; a bare dash does not count (enforcer: `drift_check.py` in the `checks` job of a release pull request into `main`). Related places that `related_places.py` finds stay with each pull request, as "Checks before committing" says.

## Acceptance

1. On the 0.4.2 range (`v0.4.1..v0.4.2`) with the current record, the script reports the dashes as malformed and lists `skills/delegate/references/host-template.md` as missing, and asks for at most 60 rows.
2. On a synthetic repository with two merged pull requests and one complete table, it prints `drift ok` and exits 0; removing one row makes it exit 1 with that row's `missing` line.
3. A pull request into `main` from a `dev/v*` branch with a missing row fails `checks`; a pull request from any other branch does not run the step.
4. `related_places.py` keeps its current behaviour for a single change.
5. The help map, `troubleshooting.md` and the release section of `README.md` name the new check.

## Tests

One new module `tests/test_drift_check.py` on synthetic repositories built at run time; the existing `tests/test_related_places.py` if the shared code moves.

## Why one table per version

The first build asked for a table per pull request with every related place. On `v0.4.1..v0.4.2` that was 4,120 rows for 12 pull requests, 3,618 of them derived. Nobody can check that many, so they would be filled without reading, the fault this check is meant to end.
