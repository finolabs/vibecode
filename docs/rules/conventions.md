# Naming, product docs and related places

The full text of the conventions that `CLAUDE.md` gives in short, with their dates and enforcers. This file governs.

## Skill and agent names

- Every skill lives in `skills/<name>/SKILL.md`; the folder name equals the `name` field, and the name carries no prefix, so it stays short and easy to remember (owner decision, 11/11/2026, replacing the rule of 01/11/2026 that every name starts with `fnl-`; on Claude Code the plugin namespace `/finolabs-vibecode:<name>` avoids collisions). The older `fnl-<name>` aliases are retired (owner decision, 16/11/2026, replacing the rule of 11/11/2026 that each skill kept its older name as a thin, user-only alias in `skills/fnl-<name>/SKILL.md`): no `skills/fnl-*` folder ships, and a user types the current name (enforcer: `check-references.py` and `tests/test_manifests.py`). The agents lose the prefix too (`reviewer`, `security-reviewer`; owner decision, 16/11/2026; the `navigator` agent was retired into `/advisor goal`, owner decision, 05/12/2026, `docs/specs/advisor-goal-and-verify.md`); the `fnl-review` and `fnl-router` markers keep their names. Skills refer to each other by their current names.

## Install names

- Install names in examples, tests and specs are synthetic (`claude<suffix>`, `codex<suffix>` with made-up suffixes such as `claudealt` or `codexalt`); a real user's install names never appear (owner decision, 07/12/2026; enforcer: `check-references.py`, which keeps only SHA-256 digests of the names it refuses).

## Docs that describe the product

Docs that describe the product (owner decision, 17/11/2026): a pull request that changes what a user sees or does (a skill's behavior, a setup question, a hook, a command, an upgrade step) updates, in the same pull request, every one of these that the change touches: `README.md` (skill and setup tables, the release section, alt text), `skills/help/references/skills/<name>.md` for each affected skill, `skills/help/references/map.md`, `tips.md` and `troubleshooting.md`, `skills/setup/references/check.md` (what Check reports and which hooks run automatically), `skills/update/references/upgrades.json` (a note when the user must or may act), `PRIVACY.md` and `docs/how-it-compares.md`. Before a release (owner decision, 23/12/2026), `scripts/drift_check.py` lists the places on this list, the host config template, the instruction templates setup writes, `rules/AGENTS.md`, the `## Agent skills` block and the diagrams, once for the whole version. The release record's drift review holds one row for each, marked changed with its pull request, checked with a reason, or deferred by the owner; a bare dash does not count (enforcer: `drift_check.py` in the `checks` job of a release pull request into `main`). Related places that `related_places.py` finds stay with each pull request, as "Checks before committing" says.

## Diagrams that describe the product

Diagrams that describe the product (owner decision, 09/12/2026; design in `docs/specs/review-scope.md` part B): feature pull requests leave `docs/diagrams/` and the light and dark `assets/*.png` renders embedded in `README.md` unchanged. When a feature changes what a diagram shows, add a row to the release record's drift review naming the diagram and what no longer matches. Before tagging, merge one pull request that updates all listed, undeferred diagrams against the repository at that time, limited to those diagrams, their published renders, and the alt text and links that describe them. The release waits until each diagram drift row is closed by that merge or deferred by the owner. The diagram pull request needs docs and UI reviews under the usual review and carry rules (enforcer: review gate, release drift review and agent judgment for scope and release readiness, advisory; `merge_check.py` for review kinds and carry, and for a non-blocking `note` when another pull request changes `docs/diagrams/`).

## Related places

- A change to a skill, hook, script or rule follows the relations between the skills (owner decision, 16/12/2026): before a pull request is marked ready, run `python3 scripts/related_places.py --base <base> --words '<the words of the changed rule>'`. It derives the relations from the repository's text and lists the related places the change did not touch, with the files every host reads first. The pull request body names each of them as changed, or as checked with the reason (enforcer: the script lists the places; checking them is agent judgment, advisory).
