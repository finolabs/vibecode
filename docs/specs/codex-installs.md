# Extra Codex installs

Status: accepted; 01/12/2026. Owner request: ship in 0.3.5. Rule amendment approved by the owner on 01/12/2026 ("Duyệt, 4 mỗi family": four per family).

## Problem

An extra Claude Code install (a command such as `claudework`: a shell function that sets `CLAUDE_CONFIG_DIR`) is first-class: the assignment matrix accepts `claude<suffix>`, the quota probe reads each listed Claude config folder under the user's own label, and `ledger.py start --install` records the install. An extra Codex install (a command such as `codexfinos`: a shell function that sets `CODEX_HOME` to a second folder, logged into another account) has none of this. `codex<suffix>` makes the whole matrix invalid, and the quota probe runs `codex app-server` only for the default install, so routing cannot tell two Codex accounts apart.

## Decision

Treat `codex<suffix>` exactly as `claude<suffix>` is treated, nothing more.

Spread runs across installs (owner decision, 07/12/2026, replacing the decision of 03/12/2026 that the runs of a family share one install in the order of the matrix lines): new runs of a family, parallel ones and reviews included, are spread across its installs whose matrix lines match apart from their roles, so each stays under its 5-hour limit. Each new run goes to the install with the most 5-hour quota left in its cached reading, then the one with fewer open dispatches in the ledger, then line order; a missing or stale reading sorts after known ones. An install out of quota, below its weekly floor or under a confirmed limit stop is skipped; running work finishes where it started; an install the user names wins; a role stays with its holder unless that install is out of quota, and then passes to the next install of the family with an identical line. The full rule is stated only in the delegate rule (`skills/delegate/references/parallel-dispatch.md`, last section). Enforcer: `route_pick.py` orders the candidates from cached state only (no new reading, no network call); dispatching in that order is advisory.

## Acceptance

- AC1: `## Assignment matrix` accepts an agent named `codex` plus 1 to 20 lowercase letters or digits (`codexfinos`; 20 is the length of a quota label, so every Codex helper has its own quota key), in every copy of `assignments.py`; `codex-x`, `codexFinos` and a 21-character suffix still make the matrix invalid.
- AC2: `review_config.family_of('codexfinos')` is `codex`, so roles, review routing, parallel slots and merge independence count it as the Codex family.
- AC3: `ledger.py start --install codexfinos` is accepted and recorded, and `--install codex-finos` refused, as for Claude installs; `delegate_env.py --family codex --codex-home <folder>` sets `CODEX_HOME` explicitly to that folder under the same directory checks as `--claude-config-dir`, refuses it for another family, and never passes `CODEX_HOME` through as an approved name. A shell function such as `codexfinos` sets `CODEX_HOME` itself and runs through the user's zsh, as `claudework` does.
- AC6a: `matrix_setup.py choices` offers one `codex<name>` helper per `~/.codex-<name>` folder, and `candidates` lists `codex<suffix>` programs on `PATH`.
- AC4: `quota_setup.py preview --agents codex --codex-home 'finos:/abs/path'` applies the same checks as `--claude-config` (absolute, owned by the user, not a symlink, not group- or world-writable, outside every git work tree, a label of 1 to 20 lowercase letters, digits or dashes, at most four Codex installs in all, the default `~/.codex` added as `default` when not listed and counted, apart from the four Claude installs) and records one `- Codex home: <label>: <path>` line per home.
- AC5: `quota_probe.py read --family codex` runs `codex app-server` (same three messages) once per recorded home, with `CODEX_HOME` set to that folder and left unset for the default home, caching each reading under its label; `Quota codex/<label>:` status lines follow, and route picking reads `codex<suffix>`'s own label as it does for `claude<suffix>`.
- AC6: `/setup` asks about extra Codex commands where it asks about extra Claude Code commands (delegation agents and quota).
- AC7: the product docs listed under "Docs that describe the product" in [CLAUDE.md](../../CLAUDE.md) "Versions" describe the above.

## Rule change (gate)

The quota probe's scoped exception in `CLAUDE.md` listed `codex app-server` for the default install only. The owner approved the amendment below on 01/12/2026, with four installs per family; it lands in the same pull request as the code.

Amended "Commands" bullet, Codex clause (the rest unchanged):

> and `codex app-server` limited to the `initialize` and `initialized` messages and the `account/rateLimits/read` request, ignoring every request the server sends, once for the default install and once per Codex home folder the user listed (owner decision, 01/12/2026; design in `docs/specs/codex-installs.md`; each absolute, owned by the user, not a symlink, not group- or world-writable and outside every git work tree, at most four Codex installs in all, the default included, counted apart from the Claude ones, cached under the user's own labels; `CODEX_HOME` is set explicitly to each listed folder and left unset for the default install, whose folder and login the program resolves itself).

"Execution" and "Data" bullets: unchanged (the same executable, the same limits; the labels are already "the user's own labels").

[PRIVACY.md](../../PRIVACY.md) "Quota probe", second paragraph, amended:

> That section lists selected agents, confirmed absolute executable and interpreter paths, labelled Claude config folders, labelled Codex home folders and any weekly floor you set per install (a family, your label and a percent). For the default Claude Code install, `CLAUDE_CONFIG_DIR` is left unset so the program resolves its own folder and login; it is set only to config folders the user listed. The same holds for Codex with `CODEX_HOME` and the Codex home folders the user listed: at most four Codex installs in all, the default included, counted apart from the four Claude installs. Each install starts with its usual configuration, including hooks, plugins and servers.

## Not changed

No new command, network call, stored field or hook. The default install keeps working with no new setup step; an existing `## Quota probe` section without `Codex home` lines reads as the default home alone.

## Review round 1 (01/12/2026)

The Codex code and security reviews of PR 420 asked for these, now part of the acceptance:

- One key per install: the default Codex home is exactly `~/.codex` (checked with no-follow, so a symlink is refused) under the label `default`, and no other label names it; `codex` reads `Quota codex/default`, `codex<suffix>` reads `Quota codex/<suffix>`, and `codexdefault` reads nothing. Claude keys keep their earlier form.
- Removed or rebound installs: `quota_setup.py apply` deletes the cached readings and backoff of every label it removes or points at another folder, and any in-flight reading; a reading in flight rechecks the recorded installs before it writes; `read --family` prunes labels that are no longer recorded before it reserves or writes, so the four-install cap never discards the cache; `status` lists only recorded installs. No path, digest or account id is stored.
- Evidence for every install: `status` lists a recorded Claude or Codex install with no reading as `unverified (no reading)`, and `review_route.py` counts a family as out only when every recorded install has a fresh depleted reading (`merge_check.py` already did).
- A reading checks only its own folder: one broken extra folder no longer fails the other installs; the count and labels of the whole map are still checked when the section is read.
- Legacy rows: a `## Delegate environment` row `- codex: CODEX_HOME` (which once passed the variable through unchecked) no longer makes the section invalid for every family; for Codex it now selects the inherited folder through the checked `--codex-home` form, and other families ignore it. A `## Quota probe` section with no `Codex home` lines still reads as the default home alone.

## Review round 2 (01/12/2026)

- Review routing with a matrix in force: a Claude or Codex family reviews only through its own matrix lines that fit the level, and is available when one of them has quota on its own install; a healthy default home with no matrix line never makes Codex available (`review_route.review_blocked`, which now holds the per-install key mapping `route_pick` uses).
- Setup and readings: `apply` drops the readings of removed or rebound labels before it publishes the new section, under the state lock every cache writer takes, and a failed invalidation leaves the section unchanged; a reading in flight keeps its reservation until its child exits and stores nothing for an install that changed.
- One coherent view: `quota_probe.status_snapshot()` reads the recorded installs before and after the cache and returns nothing as evidence when they differ; `merge_check.py`'s same-family fallback takes its lines and recorded installs from that one snapshot.
- A missing default folder no longer fails the listed extras; the same folder under two spellings is one install (a later label naming an earlier one's folder is refused); a symlink at `~/.codex` itself is refused.
- Names: a Codex suffix is 1 to 20 characters, the length of a quota label, so every Codex helper has its own quota key.
- The session-start quota word is per recorded install: the family is `out` only when every recorded install is out.
- Legacy rows: the `- codex: CODEX_HOME` migration acts only on an active row of the parsed `## Delegate environment` section (never a comment or another section), and a repeated or conflicting Codex row makes the section invalid.
- `CLAUDE.md` already states the default-install exception ("left unset for the default install, whose folder and login the program resolves itself"); `PRIVACY.md` now spells out that a section with no `Codex home` lines checks no folder, and how setup withdrawal differs from `FNL_QUOTA_PROBE=off`.

## Review round 3 and the routing resolver (01/12/2026)

PR 418's routing resolver (`quota_probe.quota_state`, `docs/specs/routing-resolver.md`) merged first, so this pull request takes it as the one quota decision and drops its own (`status_snapshot`, the `quota_view` and `session_start` changes, the merge-check changes). The same-family fallback needs a live successful reading of every expected install from the last 15 minutes, read after the host config last changed, so a rebound home's older reading is no evidence there. This pull request keeps install identity and lifecycle:

- Keys: `review_route.install_labels` maps `codex` to `default` and `codex<suffix>` to `<suffix>` beside the Claude mapping; `codexdefault` is reserved.
- Review eligibility: with a matrix in force, a Claude or Codex family is judged only on its matrix lines that fit the level; with none, it is out, so family selection and the follow-up picker agree.
- Launch admission: each reading's process starts inside the state lock, after the reservation and the recorded installs are checked again; setup apply takes the same lock while it invalidates and publishes, so a withdrawal or rebind applied before the launch starts no process, and a result for an install that changed is never stored.
- SessionStart reads the recorded installs, the cache and the status lines under a shared lock, so a setup change cannot pair a rebound install with its previous home's reading.
- Folder identities come from folders that pass the no-follow checks; a missing or broken folder names no install and never fails another one, at setup or at read time.

