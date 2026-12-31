# Plugin token budget

Status: draft; baseline measured 08/12/2026; targets set (baseline plus 10%); CI enforces the ceilings through `tests/test_token_budget.py`

The 0.4.0 token pillar starts with this measurement. Its ceilings are this baseline plus 10% (see Targets), and CI enforces them. The baseline is the shipping tree at `21a5377d`, not the end state in [Advisor goal and verify](advisor-goal-and-verify.md). The pinned tree already lacks the removed skill names, still ships `checks`, and still ships the `navigator` agent. Its description contributes 64.25 on Claude Code.

## Method

Every number below uses decoded characters divided by 4, as in `test_session_start_load_is_measured_from_the_files` in `tests/test_manifests.py` (PR 467). Keep quarter units and do not round to hundreds. Count the description value only, with enclosing double quotes removed, and exclude skills marked `disable-model-invocation: true` from the model-invocable subtotal. A skill body is everything after the closing frontmatter delimiter. Read references and ranked files in full, including whitespace. Count hook stdout including its final newline where present. For structured hook output, distinguish model-facing text from the JSON envelope.

To repeat the original baseline, use a clean checkout of `21a5377d`. See [Targets](#targets) for the files and scenario totals re-measured at later revisions. Read its manifests and follow their hook paths. For each startup handler, use the existing manifest test's isolated subprocess pattern with a temporary empty home as both the working directory and the home returned by `pwd.getpwuid`, a synthetic account record, a literal minimal environment, `-I -S`, and `{}` on stdin. Use each manifest's handler arguments and capture only the stdout length. Replace only `update_check.py`'s detached fetch with a no-op so the hook still evaluates its local notice branches without using the network. CI supplies a synthetic installed version to exercise the upgrade-notes notice in the empty-home profile. No account data, user config or host run is needed. Use the same count on fixed hook strings and the scenario paths below.

```python
from pathlib import Path

def size(text):
    return len(text) / 4

p = Path("skills/coding-router/SKILL.md")
_, header, body = p.read_text(encoding="utf-8").split("---", 2)
description = next(line.removeprefix("description: ").strip('"')
                   for line in header.splitlines()
                   if line.startswith("description: "))
print(size(description), size(body))
```

## Session start by host

These are plugin-owned payload subtotals, not measured host token usage. The Codex subtotal assumes trusted hooks. The Antigravity subtotal includes the plugin's static rule.

| Surface | Claude Code | Codex | Antigravity | Ceiling |
| --- | ---: | ---: | ---: | ---: |
| 15 model-invocable skill descriptions | 1,127 | 1,127 | 1,127 | 1,239.7 |
| 3 native agent descriptions | 258.75 | Not wired | Not wired | 284.625 |
| `session_start.py` stdout | 977 | 977 | No hook | 1,074.7 |
| `update_check.py` stdout | 43.5 | 43.5 | No hook | 47.85 |
| `metrics_hook.py` startup stdout | 0 | 0 | Not bundled as a hook | 0 |
| `proof_nudge.py start` stdout | 0 | Not declared | Not declared | 0 |
| Static rule `rules/AGENTS.md`, counted only when loaded separately | Included in hook | Included in hook | 775.75 | 853.325 |
| **Measured subtotal** | **2,406.25** | **2,147.50** | **1,902.75** | **2,646.875 / 2,362.25 / 2,093.025** |

- **Claude Code.** `.claude-plugin/plugin.json` uses default discovery under `skills/` and `agents/` and points to `.claude-plugin/hooks.json`. Its `startup` event runs the router and status hook, the update hook, async metrics and the proof startup marker. The marker is silent at startup. The 43.5 is the upgrade-notes reminder, not a newer-release notice. The older test sums the first three numeric Claude Code rows only, giving 2,362.75 before rounding to about 2,400.
- **Codex.** `.codex-plugin/plugin.json` points to `skills/` and `.codex-plugin/hooks.json`, with no native agent registration. The catalog metadata mentions agents, but the review routes use separate runs. The trusted startup wiring runs the same router and update hooks plus async metrics. With no hook trust, the measured declared skill-description subtotal alone is 1,127. Live injection of the update notice is unverified.
- **Antigravity.** `.antigravity-plugin/plugin.json` relies on layout discovery for the skills and the always-on rule, and declares no startup hooks or native agents. The rule is the entire startup instruction file, with no status block. The separately installed opt-in metrics hook emits an empty JSON object (0.75 stdout, including its newline) for the host protocol, not instruction text. Its optional project-progress notice goes to stderr.
- **Not measurable from the pinned files.** Whether Codex and Antigravity enforce the five user-only flags the same way as Claude Code is unverified. Those five description strings measure 399.25 in aggregate and are not in the subtotals. The files do not establish if or how hosts render names, catalog and interface text, hook envelopes or other host framing into the model prompt. Local state can change the startup payload (assignments, quota, ledger, away overlays, saved handovers, context snapshots and cached release notices). The profile here measures none of that state. A real hook payload can also supply a valid session ID, adding 12.25 for that one line, which the empty event does not. When configured and due, the bundled async metrics hook emits the fixed project-progress notice (48.75 stdout including newline) on Claude Code and Codex, outside the empty profile.

After compaction, `session_start.py` caps stdout at 9,500 UTF-8 bytes. Claude Code can cut the hook above about 10,000 characters, and Codex spills at 2,500 tokens (UTF-8 bytes divided by four). The 4,701-character budget for the optional stored-output list grows to 4,781 characters with a saved handover to cover the 80-character code prompt. With no saved handover, the 37-character notice brings that path's ceiling to 4,738 characters. A shorter title reminder saves 52 bytes when there is a saved handover. The compact output drops the list first to make room for a saved handover. See [compact re-injection](compaction-steward.md#2-re-injection).

## Per-prompt and per-tool hooks

No bundled hook adds model-facing text on every prompt or on every tool call. These hooks are eligible repeatedly, but each message has a trigger. The table gives the largest fixed message or a labeled fixed portion, not the sum of mutually exclusive variants.

| Host and event | Hook | Largest text payload | Ceiling | When it can print |
| --- | --- | ---: | ---: | --- |
| Codex prompt | `compact_nudge.py --host codex` | 31 | 34.1 | One fixed handover reminder per threshold cycle after hook trust. |
| Claude Code prompt | `open_dispatch_nudge.py` | 38 fixed | 41.8 | Overdue or ended dispatches without outcomes. Count and up to five IDs are variable. Five synthetic IDs and a count of five give a 66.5 payload. |
| Claude Code prompt | `session_title_hook.py` | 0 fixed | — | Emits only the queued title as `sessionTitle`, with no context message. |
| Claude Code prompt and matched tools | `metrics_hook.py` | 42 | 46.2 | Prompt handling is silent. The router reminder is limited to an eligible first edit without a router receipt (62.5 stdout with JSON). |
| Codex matched tools | `metrics_hook.py --host codex` | 0 | — | No tool-event message on Codex. |
| Claude Code after Bash | `merge_notice_hook.py` | 104.5 | 114.95 | The manual cleanup variant after a recognized successful merge is longest (125 stdout with JSON). |
| Claude Code auto gate | `auto_gate_hook.py` | 92.25 | 92.25 | The subagent Skill denial is longest, including the planning handoff option. |
| Claude Code before a question | `away_gate_hook.py` | 38 | 41.8 | Denial during a live away lease (66.5 stdout with JSON). |
| Claude Code before Bash, opt-in installation | `heavy_gate_hook.py` | 54 | 59.4 | Denial of an unwrapped heavy job (82 stdout with JSON). |
| Antigravity, opt-in pre-invocation hook | `compact_stop_hook.py` | 25.75 | 28.325 | User-facing stop message only when the size rule trips, not recurring model context. |

Stop, permission-request and compaction events are not prompt or tool-call instruction loads. The Antigravity metrics protocol reply is also not model instructions.

## Task scenarios

These totals count unique plugin files for the stated path, once per path. `SKILL.md` entries count bodies only. The order follows the procedure and groups related loads. Conditional entries are measured but not added to the total. Project files, host config, generated review packets, source and diff reads, script output, startup loads, and repeated reads are outside these incremental totals.

### Small fix through `coding-router`

A single bounded behavior fix at MIN depth with the `none` adapter, clear acceptance, a targeted regression check and no handoff. The baseline ends at local proof, before a commit or review gate. Those steps are still required when their triggers apply.

| File under `skills/` | Size | Ceiling | Load |
| --- | ---: | ---: | --- |
| `coding-router/SKILL.md` | 2,352.25 | — | Route and choose depth |
| `coding-router/references/proportion.md` | 302 | — | Before selecting the workflow |
| `coding-router/references/workflows/none.md` | 1,114.5 | — | Selected adapter |
| `checks/SKILL.md` | 1,355.75 | — | Targeted proof |
| `checks/references/proportion.md` | 708 | — | Choose test level and scope |
| **Scenario total** | **5,832.5** | **6,415.75** |  |
| `coding-router/references/workflows/speckit.md` | 1,719.75 | 1,891.725 | Conditional, replaces `none.md` in a Spec Kit project |
| `coding-router/references/workflows/mattpocock.md` | 657.25 | 722.975 | Conditional, replaces `none.md` with this workflow pack |
| `coding-router/references/workflows/superpowers.md` | 597.5 | 657.25 | Conditional, replaces `none.md` with this workflow pack |
| `coding-router/references/decisions.md` | 170 | 187 | Conditional, if producing a spec or plan |
| `coding-router/references/checkpoint.md` | 245.25 | 269.775 | Conditional, if repeated failures or another checkpoint trigger change the route |
| `coding-router/references/pr-marker.md` | 373.75 | 411.125 | Conditional, if opening a pull request |
| `checks/references/checks.md` | 2,344.25 | 2,578.675 | Conditional, if using a stored check list |
| `checks/references/ci.md` | 1,463.25 | 1,609.575 | Conditional, if using the cloud workflow |
| `tidy/SKILL.md` | 1,561.5 | 1,717.65 | Conditional read if title guidance is not in context |
| `tidy/references/titles.md` | 1,493.5 | 1,642.85 | Conditional with the title procedure |
| `commit-messages/SKILL.md` | 1,173.25 | 1,290.575 | Conditional, when committing |
| `commit-messages/references/branches.md` | 1,354 | 1,489.4 | Conditional, for branch operations |
| `review-gate/SKILL.md` | 2,274.75 | 2,502.225 | Conditional at the review step |
| `review-gate/references/routing-and-posting.md` | 4,835.25 | 5,318.775 | Conditional with review routing |
| `review-gate/references/reviewers.md` | 2,643.75 | 2,908.125 | Conditional with review routing |
| `review-gate/references/convergence.md` | 942.5 | 1,036.75 | Conditional before reviewing or briefing |
| `security-review-gate/SKILL.md` | 1,428.5 | 1,571.35 | Conditional on a sensitive boundary, outside this MIN fixture |
| `ui-review-gate/SKILL.md` | 2,709 | 2,979.9 | Conditional on user-facing UI, outside this fixture |

### Delegated code review through `delegate`, then `review-gate`

One Codex headless code-review leg for an existing pull request. The coordinator has host config, uses the handoff template and title guidance, and accepts a directly posted review. This is not the entire merge gate for a code pull request. It excludes the separate security leg, rework, parallel siblings and merging.

| File under `skills/` | Size | Ceiling | Load |
| --- | ---: | ---: | --- |
| `delegate/SKILL.md` | 730.75 | — | Delegation procedure |
| `delegate/references/entry.md` | 582.75 | — | Before dispatch |
| `delegate/references/delegation-mode.md` | 679 | — | Mode |
| `delegate/references/loop.md` | 1,880.5 | — | Grade through record |
| `delegate/references/grade.md` | 831.25 | — | Grade |
| `delegate/references/route.md` | 3,673.25 | — | Route, reachability and quota |
| `delegate/references/capabilities-and-budget.md` | 353.75 | — | Capabilities and budget |
| `delegate/references/models.md` | 4,691.5 | — | Model and effort matrix |
| `delegate/references/agents.md` | 1,272 | — | Common dispatch contract |
| `delegate/references/agents/codex.md` | 1,409.75 | — | Selected family |
| `delegate/references/budget-and-liveness.md` | 501.5 | — | Cap and check deadline |
| `delegate/references/where-files-go.md` | 303.5 | — | Brief and log placement |
| `delegate/references/ledger.md` | 3,682 | — | Start and finish |
| `delegate/references/accept.md` | 857.25 | — | Posted-review acceptance exception |
| `handoff/SKILL.md` | 1,037 | — | Selected brief procedure |
| `handoff/references/brief-template.md` | 1,099 | — | Before drafting |
| `tidy/SKILL.md` | 1,561.5 | — | Title and dispatch naming procedure |
| `tidy/references/titles.md` | 1,493.5 | — | Run name |
| `review-gate/SKILL.md` | 2,274.75 | — | Review gate |
| `review-gate/references/routing-and-posting.md` | 4,835.25 | — | Route, packet and posting |
| `review-gate/references/reviewers.md` | 2,643.75 | — | Reviewer selection and scope |
| `review-gate/references/convergence.md` | 942.5 | — | Before writing the review brief |
| `review-gate/references/posting-setup.md` | 1,222.25 | — | Posting path |
| `review-gate/references/rework.md` | 258.75 | — | Existing pull request round-cap rules |
| `checks/SKILL.md` | 1,355.75 | — | Before accepting delegated work. The posted review needs no separate check receipt. |
| **Scenario total** | **40,172.75** | **44,190.025** |  |
| `delegate/references/agents/claude-code.md` | 1,242.5 | 1,366.75 | Conditional, replaces the Codex family file |
| `delegate/references/agents/antigravity.md` | 3,330.25 | 3,663.275 | Conditional, replaces the Codex family file |
| `delegate/references/agents/zcode.md` | 1,082.75 | 1,191.025 | Conditional if an approved route selects this family instead |
| `delegate/references/host-template.md` | 3,798.25 | 4,178.075 | Conditional if the host config is missing |
| `delegate/references/dispatch.md` | 1,603.5 | 1,763.85 | Conditional for quota fallback, parallel, heavy or interrupted work |
| `delegate/references/parallel-dispatch.md` | 2,118.75 | 2,330.625 | Conditional for parallel dispatch and pool or slot handling |
| `delegate/references/heavy-jobs.md` | 349.5 | 384.45 | Conditional for heavy jobs |
| `delegate/references/handover-after-an-interrupted-run.md` | 64.5 | 70.95 | Conditional for interruption |
| `delegate/references/route-judgment.md` | 555.75 | 611.325 | Conditional for unresolved route judgment |
| `delegate/references/coordinator-sessions.md` | 1,372 | 1,509.2 | Conditional for a spec run with one app session per task |
| `review-gate/references/merge-check.md` | 4,498 | 4,947.8 | Conditional for merge checking, batching, review carry or relay authority checks |
| `checks/references/proportion.md` | 708 | 778.8 | Conditional if selecting tests |
| `checks/references/accepting.md` | 1,043.25 | 1,147.575 | Conditional for a verification receipt instead of posted-review acceptance |
| `checks/references/judgments.md` | 840.5 | 924.55 | Conditional for semantic verification |
| `tidy/references/context-pressure.md` | 1,587 | 1,745.7 | Conditional on context pressure or a handover |
| `tidy/references/handover.md` | 959.25 | 959.25 | Conditional when saving or continuing a handover, including the delivery check |

### Release pass through `versioning`

Prepare the plugin release proposal and release pull request, including its README checklist and upgrade-note entry. Stop before tagging or publishing. Release-specific product docs and review of the release pull request itself are outside this versioning load.

| File under `skills/` | Size | Ceiling | Load |
| --- | ---: | ---: | --- |
| `versioning/SKILL.md` | 1,777.75 | — | Release procedure |
| `plugin-packaging/references/readme.md` | 3,372.25 | — | Required checklist for this plugin |
| `update/references/upgrades.json` | 10,101.5 | — | Required upgrade-note review for this plugin |
| **Scenario total** | **15,251.5** | **16,776.65** |  |
| `plugin-packaging/SKILL.md` | 2,131.5 | 2,344.65 | Conditional if packaging work is needed beyond the checklist |
| `commit-messages/SKILL.md` | 1,173.25 | 1,290.575 | Conditional for release commits or maintaining a release branch |
| `commit-messages/references/branches.md` | 1,354 | 1,489.4 | Conditional when creating or feeding a maintenance branch |
| `tidy/SKILL.md` | 1,561.5 | 1,717.65 | Conditional after the authorized release completes |
| `tidy/references/handover.md` | 959.25 | 959.25 | Conditional when saving the release handover, including the delivery check |
| `tidy/references/knowledge.md` | 1,058 | 1,163.8 | Conditional for decision and lesson writeback |
| `tidy/references/titles.md` | 1,493.5 | 1,642.85 | Conditional for rename or retirement |
| `tidy/references/context-pressure.md` | 1,587 | 1,745.7 | Conditional when passing work to a fresh session or writer |

## Ten largest loadable files

Full-file sizes from the shipped instruction surfaces (`skills/*/SKILL.md`, files under `skills/*/references/`, `agents/*.md`, and `rules/AGENTS.md`). This list excludes executable helpers and repository documentation that is not packaged as an instruction surface.

| File | Size |
| --- | ---: |
| `skills/help/references/map.md` | 12,745.5 |
| `skills/update/references/upgrades.json` | 10,101.5 |
| `skills/setup/references/check.md` | 6,640.5 |
| `skills/review-gate/references/routing-and-posting.md` | 4,835.25 |
| `skills/delegate/references/models.md` | 4,691.5 |
| `skills/review-gate/references/merge-check.md` | 4,498 |
| `skills/delegate/references/host-template.md` | 3,798.25 |
| `skills/delegate/references/ledger.md` | 3,682 |
| `skills/delegate/references/route.md` | 3,673.25 |
| `skills/setup/references/matrix.md` | 3,607.25 |

## Targets

Each ceiling is this baseline plus 10% headroom (owner decision 08/12/2026). Raising a ceiling is a visible number change in the pull request that needs it. The baseline of `delegate/references/heavy-jobs.md` was re-measured after pull request 494 grew the file (09/12/2026), from 142.75 to 349.5, and its ceiling is now 384.45. `review-gate/references/convergence.md` (pull request 504) and `ui-review-gate/SKILL.md` (pull request 506) were re-measured on 09/12/2026, from 493.5 to 598.25 and from 2,408.5 to 2,709, and their ceilings are now 658.075 and 2,979.9; the delegated code review scenario total moves from 38,979.75 to 39,084.5 and its ceiling to 42,992.95. The review rounds first slice (`docs/specs/review-rounds.md`) re-measured `review-gate/references/convergence.md`, `routing-and-posting.md` and `merge-check.md` on 09/12/2026, from 598.25 to 942.5, from 4,091.25 to 4,835.25 and from 3,930.25 to 4,498, and their ceilings are now 1,036.75, 5,318.775 and 4,947.8; the delegated code review scenario total moves from 39,084.5 to 40,172.75 and its ceiling to 44,190.025.

For 0.4.1, the auto gate ceiling stays at 66.275 tokens. The longest denial is now 58.25 tokens and names both branch-specific commands. The handoff denial names the keep and reason required before retrying. The quota exception upgrade note raises the release scenario ceiling from 16,792.6 to 16,848.25. The host Markdown role moves the Matt Pocock and Superpowers adapter ceilings to their measured sizes of 724.25 and 661.0.

Restoring the routing conditions raises the small fix ceiling from 6,707.75 to 6,735.75 and the delegated code review ceiling from 44,300.5 to 44,375.25. Both ceilings match their measured scenario sizes.

With the Git setup upgrade note shortened, the release scenario measures 16,852.5 tokens. Its ceiling rises from 16,848.25 to 16,852.5.

The 0.4.2 compaction upgrade notes bring the release scenario measurement and ceiling to 16,995.25 tokens.

The 0.4.4 note on the Default setup raises the release scenario ceiling from 17,219.5 to 17,248.5.

The 0.4.4 note on ledger cause words raises it from 17,248.5 to 17,284.25, after the note on additional installs was shortened. The combined delegated code review scenario measures 44,413.25 tokens, and its ceiling matches that measurement.

The owner-approved try-before-asking rule raises ceilings to the measured sizes: `session_start.py` stdout from 1,074.7 to 1,091.25 (with the output-health warning), the Antigravity `rules/AGENTS.md` from 853.325 to 886.75, the small fix scenario from 6,735.75 to 6,807.0, the delegated code review scenario from 44,413.25 to 44,508.0, `decisions.md` from 187 to 217.75, and the two compaction cases from 1,095.5 and 1,096.0 to 1,183.25 and 1,183.75. `COMPACT_CHAR_LIMIT` grows by the 351 characters of the new line, from 4,350 to 4,701, so the stored-output list keeps its rows.

With the 0.4.4 matrix default upgrade notes in the same release entry, the combined release scenario measures 17,391.75 tokens. Its ceiling matches that measurement.

The two 0.4.5 upgrade notes bring the release scenario measurement and ceiling to 17,492.5 tokens.

## CI follow-up

Done: `tests/test_token_budget.py` states each ceiling as a literal number next to its baseline. It covers the session-start rows and per-host subtotals, the hook messages in the table above, the three scenario totals and each conditional scenario file. It does not assert the unverified or not measurable surfaces listed above, Codex's silent tool events or the ten largest files. It measures the per-prompt and per-tool hook messages from their source constants, not at the sites that print them, so text a hook adds where it prints is not counted. The original follow-up: add `tests/test_token_budget.py`, reusing the character-count method of `tests/test_manifests.py`, where the character-count method already lives. Compare the scoped per-host startup, hook message and scenario counts against the ceilings using pinned synthetic fixtures and explicit conditional paths. Failure output should name the surface, measured count and limit. Do not turn an unverified host surface into a numeric assertion or use a live account to get a passing number.


## Consolidated review (0.4.9)

The tables above record the original design baselines. Current calls use `/review`, which routes to code, security, UI and docs references, with a separate pull request reference. `tests/test_token_budget.py` keeps the earlier ceilings and adds comparisons against the observed loads at `07cb5f77`. The web UI examples use responsive and accessibility modes. The screen improvement takes the Polish route.

| Load | Before | After |
| --- | ---: | ---: |
| Claude Code session start | 2,486.50 | 2,337.00 |
| Codex session start | 2,281.25 | 2,136.50 |
| Antigravity session start | 2,045.50 | 1,900.75 |
| Code review of a pull request | 13,826.75 | 13,813.75 |
| Code and security review | 15,243.75 | 15,175.75 |
| UI review | 7,663.25 | 7,458.50 |
| Improve a screen | 11,196.50 | 10,809.00 |
