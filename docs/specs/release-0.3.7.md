# Release 0.3.7: scope

Status: accepted; release pull request, to be set to released once tagged; a real upgrade from 0.3.6 on a user's machine remains unverified.

## What shipped

| Pull request | Change |
| --- | --- |
| 456 | Start `0.3.7-dev` on the default branch and record v0.3.6 as released. |
| 457 | Start the hosted merge check without `pull_request_target`. Let the Antigravity CLI post a review from a brief file. |
| 458 | Record the owner decision that the shared sandbox may reach `github.com` when the user lists it. |
| 459 | Let a sandboxed run push with the login `gh` holds, after its own setup question. Let a Codex run that saves its session start in the sandbox. |
| 460 | Read the repository's Git configuration as Git does when the wrapper sends SSH addresses over HTTPS. |
| 461 | Make the official release the default of `/update`, with the development build as `/update dev`. |

## Drift review

Checked every pull request from 456 through 461 against the current files. Where a pull request needs no edit on a surface, the row says why.

| Surface | Result |
| --- | --- |
| README install commands | 461 put the release tag in the Antigravity and `npx skills add` addresses. Moved to v0.3.7 here. `readme_check.py` refused such an address; corrected here, with a test. |
| README skill table | Corrected here: the `update` row says it installs the official release, with `dev` for the development build. No skill was added. |
| README setup table | Corrected here: `delegation` names the separate push question of 459. |
| README release section and documented release | Added 0.3.7 here and linked this record. |
| README image alt text and diagram sources | No edit: none shows the sandbox's hosts, the source of an update or the hosted check. |
| Help pages for `delegate`, `setup`, `review-gate` and `update` | Updated in 457, 459 and 461. Corrected here: with a catalog that has not moved, `/update` leaves the installed plugin as it is. |
| Other help pages | No edit: the skills they describe did not change. |
| `skills/help/references/map.md` | Updated in 457 and 461 for the scripts they change or add. |
| `skills/help/references/tips.md` and `troubleshooting.md` | Updated in 459 and 461. 457 changes a workflow example, which `review-gate` explains where it gives it. |
| `skills/setup/references/check.md` | No edit: the sandbox rows report the same facts, and no hook was added. |
| `skills/update/references/upgrades.json` | Updated in 459 and 461. Added here for 457: a copied hosted check needs another trigger. 460 needs no user action. |
| `PRIVACY.md` | Updated in 458 for the push host. Added here: the lookup of 461 through the user's own `gh`, which runs before the yes to install, and the brief file that 457 copies into the private review draft. The draft still goes only to the same pull request comment. 456, 459 and 460 add no other data flow. |
| `docs/how-it-compares.md` | No edit: it compares one policy with each host's own sandbox and names no host list. |
| Specs index and linked specs | Updated in the feature pull requests. Added this record here. |
| Changelog | Moved all entries to the dated 0.3.7 section and updated both compare links. |
| Plugin manifests and catalog | Set the three top-level versions here. The description already matches the shipped skills. |

## Owner decisions

- 04/12/2026: Fix the defects found right after 0.3.6: the hosted check's trigger and the Antigravity CLI's posting (457), Codex runs that save their session and pushing from the sandbox (459, 460).
- 04/12/2026: A delegated run may push to `github.com` from the shared sandbox when the user lists it (458, 459).
- 04/12/2026: `/update` installs the official release by default, and whoever wants the development build chooses it (461).

## The upgrade

- From 0.3.6 or earlier, the update itself still runs the old `/update`. On Claude Code and Codex, a plugin whose source follows `main` gets the development build once more; run `/update` again afterwards, or switch by hand with the commands in `skills/update/references/hosts.md`. On Antigravity the old `/update` installs nothing: run `agy plugin install https://github.com/finolabs/vibecode/tree/v0.3.7` yourself.
- On Claude Code and Codex, `/update` installs 0.3.7 once the catalog pins it. Until then it leaves the installed plugin as it is.
- With the shared sandbox on, run `/setup delegation` again to choose whether delegated runs may push.
- A repository that copied the hosted merge check replaces its `pull_request_target` trigger as `skills/review-gate/references/merge-check.md` says.

## Known follow-ups

- Unverified: `/update` from start to end by a user, a real upgrade from 0.3.6, the shared sandbox and the load guard on Linux, and a wrapped Claude Code run that posts a review.
- 459, 460: a run that may push can push to any repository the `gh` login can write. Git settings outside the repository's own `config`, and a rule that names one whole address, stay the user's.
- `log_scan.py` reports a `key` inside a name such as `space-grotesk-…`, because its `sk-` prefix has no word boundary, and reports constants in printed source code as an environment dump.
- From 0.3.6 and still open: the Antigravity desktop app stays outside the sandbox; `afk.py check` reads a brief's prose as commands; the heavy-job gate counts a redirection as a test module; the low-risk lane evaluation needs a second look against review kinds.
