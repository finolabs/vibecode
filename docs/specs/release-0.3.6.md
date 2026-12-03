# Release 0.3.6: scope

Status: accepted; release pull request, to be set to released once tagged; a real upgrade from 0.3.5 on a user's machine remains unverified.

## What shipped

| Pull request | Change |
| --- | --- |
| 436 | Start `0.3.6-dev` on the default branch and record v0.3.5 as released. |
| 437 | Record the shared sandbox spec: one `srt` policy for every delegated run. |
| 438 | Record the shared sandbox as the fourteenth scoped exception in `CLAUDE.md` and `PRIVACY.md`. |
| 439 | Close the low review follow-ups of 0.3.5: scorecard dates, quota attribution, repeated JSON keys, NUL bytes in commit headers, test fixtures. |
| 440 | Fix the quota-evidence edge cases left from the routing resolver. |
| 441 | Keep one reader per host config value. `/setup doctor` shows the limits the enforcers use. |
| 442 | Split the merge check's tests by topic. `select_tests.py` also suggests test classes for a small change. |
| 443 | Record the review carry rule and spec. |
| 444 | Run delegated children inside the opt-in shared sandbox, or refuse them. |
| 445 | Record the assumed base of the compaction nudge under `auto`. |
| 446 | Count a review at a later head when only base merges that change nothing of the pull request lie between. |
| 447 | Measure the compaction nudge against an assumed 400K under `auto` on Claude Code. |
| 448 | Use one install of a family at a time. |
| 449 | Update the Claude models in the delegate table: Fable 5.2, and Mythos 5.2 by pin only. |
| 450 | Count a higher model's review of its own family. Route Fable to levels 4 and 5 and Mythos to level 5 on Claude installs. |
| 451 | Route a review to the higher model that holds its role, through one shared model-choice module. |
| 452 | Set up the shared sandbox from `/setup delegation`, with a preview, a check and one confirmed Antigravity desktop command. |
| 453 | Give Claude Code, Codex and the Antigravity CLI their launch forms inside the sandbox, `gh` and posting included, each with a recorded real run. |
| 454 | Close small follow-ups: a posted review needs its head, review routing says why it cannot route, and a delegated run gets its own line while the user is away. |

## Drift review

Checked every pull request from 436 through 454 against the current files. Where a pull request needs no edit on a surface, the row says why.

| Surface | Result |
| --- | --- |
| README skill table and first check | Updated in 446 and 450 for review evidence. No skill was added, so the count stays 26. The other changes do not change what a skill is for. |
| README setup table | Updated in 452 for the sandbox question. The other changes add no setup question. |
| README compaction, hosts and metrics | Updated in 447 and 454 for the assumed base. No metric or host declaration changed. |
| README release section and documented release | Added 0.3.6 here and linked this record. |
| README image alt text | No edit: the images show the default route, another family's review, which 450 and 451 keep. None shows a sandbox or a nudge base. |
| Help page for `delegate` | Updated in 448, 450, 451, 452 and 453. 449 needs no text there: the page names no model version. |
| Help page for `review-gate` | Updated in 446, 450 and 451. 454 only turns a lost record into a refusal, which the page's existing finish step already avoids. |
| Help pages for `checks`, `setup` and `tidy` | Updated in 442, 452 and 447. 441 changed values that `/setup doctor` prints, not how to use it. |
| Other help pages | No edit: `afk`, `advisor`, `handoff`, `coding-router`, `status`, `update` and the rest describe behavior that did not change. 454 corrects `advisor`'s own procedure, not its page. |
| `skills/help/references/map.md` | Updated in 441, 442, 444, 446, 447, 451 and 452 for the scripts they add or change. |
| `skills/help/references/tips.md` | Updated in 452 and 453 for the sandbox. Added here for 446: merge the base without a new review. |
| `skills/help/references/troubleshooting.md` | Updated in 452 and 453 for the sandbox. Added here for 446, 449 and 454: a review that stops counting after a base merge, a pin on a model that was replaced, and a review finish without its head. |
| `skills/setup/references/check.md` | Updated in 452 for the sandbox rows. 441 changed the reader behind existing rows, which the page does not describe. |
| `skills/update/references/upgrades.json` | Covered 447, 450, 451, 452 and 453 (the sandbox has one note). Added here for 446, 448 and 449. The others need no user action. |
| `PRIVACY.md` | Updated in 438, 444, 447, 450, 451, 452 and 453. Corrected here, with the fourteenth exception in `CLAUDE.md`, for the system `chmod` call of 453. The review carry of 446 compares local Git objects only. The other changes add no data flow or retention. |
| `docs/how-it-compares.md` | Updated in 450, 451, 452 and 453. The other changes do not change the host comparison. |
| Diagram sources | No edit: they show another family's review as the default, the delegation sequence through `delegate_env.py` and generic proof. None names a model version, a sandbox or the nudge's base. |
| Specs index and linked specs | Updated in the feature pull requests. Added this record here. |
| Changelog | Moved all entries to the dated 0.3.6 section and updated both compare links. 436, 437, 443 and 445 are bookkeeping or design already covered by the matching change. |
| Plugin manifests and catalog | Set the three top-level versions here. The description already matches the shipped skills. |

## Owner decisions

- 02/12/2026: Adopt the open source `srt` as the one sandbox for delegated runs, opt-in, installed by the user (437).
- 03/12/2026: While the sandbox is on, a covered run is wrapped or refused, and refused on Linux until a recorded Linux run. An Antigravity desktop run starts only as the exact command the user confirmed (444, 452).
- 03/12/2026: Let a review carry over base merges that change nothing of the pull request (443, 446). Use one install of a family at a time (448). Assume 400K for the nudge under `auto` (445, 447).
- 03/12/2026: Put Fable 5.2 and Mythos 5.2 in the table, and let a higher model review a lower model of its own family, security reviews included (449, 450). On 04/12/2026: let the holder of a review role keep that review when its pinned model ranks higher (451).
- 04/12/2026: Nothing in the sandbox may stop what an away run does today, `gh` above all (453). Ship the whole sandbox in 0.3.6, off by default, on the condition that Claude Code passes a real run inside it. All three agents do.
- 04/12/2026: Tag and publish 0.3.6 while the owner is away, under a live afk lease.

## The upgrade

- On Codex, open `/hooks` in a new session after the refresh and trust the plugin's hooks again.
- The shared sandbox is optional and macOS only. Install `srt` with the command `/setup delegation` prints, then read its preview: it names every folder and host a run may use. Other versions of the agents than those in `/setup doctor` may behave differently.
- With no compaction number of your own on Claude Code, the reminder now comes at 80% and 90% of 400K. Save a number with `/autocompact <tokens>` or `/setup compaction` to change that.
- A repository that runs `merge_check.py` as a hosted status needs the default branch's full history and the pull request's head objects for a review to carry. Without them it asks for a new review, as before.
- Record the model with `ledger.py bind-head --model <full id>` when a higher model of the same family should review the change.
- `ledger.py finish` refuses `--review-url` without `--head`. Scripts that omitted the head must add it.

## Known follow-ups

- A real upgrade from 0.3.5 on a user's machine remains unverified. So do the load guard on Linux, the shared sandbox on Linux, and live host UI checks.
- 444 to 453: the Antigravity desktop app stays outside the sandbox. A run inside it can reach services that listen on the user's machine, as it can without the sandbox.
- 453: a process that a sandboxed run leaves behind could rewrite the one kept file after it was put back; whether `srt` 0.0.83 ends such processes is not established. A file flag or access list the user set on that file is cleared. `pin_settings` also rewrites a `--settings` argument after the agent's own `--`.
- From pull request 414 (0.3.5): an approved project setting is specific to a checkout. A separate clone without it reads the user scope.
- Revisit the low-risk lane evaluation in `evals/quality-review-gate-low-risk-lane/` against review kinds.
- `afk.py check` reads a brief's prose as commands, so a sentence such as "...; security approved" answers `floor`. The advisor text says to reword it (454).
- Since 2026-12-03 every `pull_request_target` run of this repository's `Merge check` workflow ends in `startup_failure`, with no change to its triggers; the cause is not established. The `workflow_run` and `issue_comment` triggers still post the status, so it is late, not missing, after a push.
- The heavy-job gate counts a redirection (`2>&1`, `> file`) as a test module, so two modules with redirected output are refused. Two corrections in 454 each left a gap and were taken out. Run two modules without a redirection, or through `heavy_run.py`.
